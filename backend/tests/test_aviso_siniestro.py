"""Aviso de siniestro: correos con los datos en el cuerpo HTML (sin PDF), con correos sintéticos.

Cubre: el tipo precargado (modo IA, sin campos), la detección por palabras clave configurables (asunto y cuerpo), los
PDF informativos que se ignoran por nombre, el PDF de aviso que gana al cuerpo, que a Gemini solo le llega el texto del
cuerpo, el cuerpo cifrado en disco y el único conector. El catálogo de tipos de siniestro (plantilla por TIPO DE
SINIESTRO, llenado por significado y v1 por tipo) está en ``test_catalogo_siniestros.py``.
Todos los datos son ficticios.
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from cryptography.fernet import Fernet
from google import genai
from google.genai import types

from backend.app import gemini as modulo_gemini
from backend.app import main
from backend.app.automatico import ExtractorAutomatico
from backend.app.cuerpo_html import ID_CUERPO, MARCA, MIME_CUERPO, NOMBRE_CUERPO, construir, entrada_listado
from backend.app.extracciones import AlmacenExtracciones
from backend.app.filtro_estados import es_candidato, marcar_informativos
from backend.app.gemini import DatoGenerico, DocumentoGenerico, _build_result_generico, _call_gemini_sdk, clave_campo
from backend.app.originales import AlmacenOriginales, OriginalSinCifrar
from backend.app.plantilla_campos import AlmacenPlantillas
from backend.app.recepcion import ServicioRecepcion
from backend.app.repos.documentos import DocumentosJson
from backend.app.repos.eventos import EventosJson
from backend.app.seguridad import Cifrador
from backend.app.tipos_documento import AlmacenTipos, TipoRequest, detectar_por_reglas
from backend.tests.pdf_ficticio import pdf_con_texto
from backend.tests.test_automatico import EMAIL, INICIO
from backend.tests.test_cuerpo_html import data_uri, imagen
from backend.tests.test_gemini_truncamiento import ClienteFalso, respuesta

LLAVE = Fernet.generate_key().decode("ascii")

# Aviso ficticio con etiquetas como las de los correos reales (sin datos de nadie).
ETIQUETAS = {
    "Número de Reporte asignado": "0000000001",
    "Póliza": "9999999999",
    "Inciso": "0001",
    "Fecha y hora de ocurrido": "01/01/2026 10:00",
    "Tipo de siniestro": "COLISION",
    "Nombre del Conductor": "PERSONA FICTICIA",
    "Vehículo": "AUTO DE PRUEBA 4P",
    "Modelo": "2026",
}
AVISO_HTML = ("<h2>Notificación de Siniestro</h2><p>Estimado Agente: le comunicamos que su cliente ha sufrido un siniestro.</p>"
              + "".join(f"<p>{etiqueta}: {valor}</p>" for etiqueta, valor in ETIQUETAS.items())
              + "<p>Aviso de privacidad: la información de este correo es confidencial.</p>")
ALERTA_HTML = ("<h3>Alerta siniestro</h3><table>" + "".join(f"<tr><td>{etiqueta}</td><td>{valor}</td></tr>" for etiqueta, valor in ETIQUETAS.items())
               + "</table>")


def cuerpo(html: str, asunto: str) -> bytes:
    documento = construir(html, encabezado={"De": "avisos@aseguradora-ficticia.test", "Asunto": asunto})
    assert documento is not None
    return documento


class CorreoFalso:
    """Correo con asunto, cuerpo (texto) y adjuntos, incluido el «Cuerpo del correo»."""

    def __init__(self) -> None:
        self.mensajes: dict[str, dict[str, Any]] = {}
        self.archivos: dict[tuple[str, str], tuple[bytes, str, str]] = {}

    def agregar(self, message_id: str, asunto: str, html: str | None, adjuntos: list[tuple[str, bytes, str]] = (), texto: str | None = None) -> None:
        lista = []
        for indice, (nombre, data, mime) in enumerate(adjuntos, start=1):
            self.archivos[(message_id, f"a{indice}")] = (data, mime, nombre)
            lista.append({"id": f"a{indice}", "filename": nombre, "mimeType": mime, "size": len(data), "partId": str(indice)})
        if html is not None:
            self.archivos[(message_id, ID_CUERPO)] = (cuerpo(html, asunto), MIME_CUERPO, NOMBRE_CUERPO)
            lista.append(entrada_listado(secundario=bool(adjuntos)))
        self.mensajes[message_id] = {"id": message_id, "subject": asunto, "senderEmail": "avisos@aseguradora-ficticia.test",
                                     "receivedAt": (INICIO + timedelta(minutes=5 + len(self.mensajes))).isoformat(), "attachments": lista,
                                     "body": texto if texto is not None else (html or "")}

    def profile(self) -> dict[str, Any]:
        return {"email": EMAIL}

    def buscar_ids(self, query: str, max_results: int = 100) -> list[str]:
        return list(self.mensajes)

    def get_message(self, message_id: str) -> dict[str, Any]:
        return self.mensajes[message_id]

    def attachment(self, message_id: str, attachment_id: str) -> tuple[bytes, str, str]:
        return self.archivos[(message_id, attachment_id)]


class GeminiDeEtiquetas:
    """Gemini falso con la forma real del resultado genérico: lee ``ETIQUETAS`` y responde lo que se le pide."""

    def __init__(self) -> None:
        self.llamadas: list[dict[str, Any]] = []
        self.clasificaciones = 0

    def status(self) -> dict[str, Any]:
        return {"enabled": True}

    def extract_document(self, data: bytes, mime_type: str, filename: str, forzar: bool = False, campos_solicitados: Any = (), tipo: dict[str, Any] | None = None) -> dict[str, Any]:
        tipo = tipo or {}
        self.llamadas.append({"filename": filename, "campos": list(campos_solicitados), "tipo": dict(tipo)})
        campos = list(campos_solicitados)
        por_clave = {clave_campo(etiqueta): valor for etiqueta, valor in ETIQUETAS.items()}
        extraido = DocumentoGenerico(
            aseguradora="Aseguradora Ficticia",
            datos=[DatoGenerico(nombre=f"{etiqueta}:", valor=valor) for etiqueta, valor in ETIQUETAS.items()],
            campos_solicitados=[{"nombre": nombre, "encontrado": clave_campo(nombre) in por_clave, "valor_documento": por_clave.get(clave_campo(nombre), "")}
                                for nombre in campos],
        )
        return _build_result_generico(filename, extraido, "gemini-falso", campos, tipo.get("seccion") or "", descubrir=bool(tipo.get("descubrir")) and not campos)

    def clasificar_documento(self, data: bytes, mime_type: str, filename: str, tipos: list[dict[str, Any]]) -> dict[str, Any]:
        self.clasificaciones += 1
        return {"codigo": "", "confianza": 0.1, "aseguradora": "", "motivo": "ficticio"}


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        raiz = Path(self.tmp.name)
        self.correo = CorreoFalso()
        self.gemini = GeminiDeEtiquetas()
        self.almacen = AlmacenExtracciones(raiz / "extracciones")
        plantillas = AlmacenPlantillas(raiz / "plantillas")
        self.tipos = AlmacenTipos(raiz / "tipos", plantillas)
        self.recepcion = ServicioRecepcion(DocumentosJson(raiz / "documentos"), EventosJson(raiz / "eventos", reloj=lambda: INICIO),
                                           AlmacenOriginales(raiz / "originales", lambda: Cifrador(LLAVE)), reloj=lambda: INICIO)
        self.extractor = ExtractorAutomatico(raiz / "automatico", self.correo, self.gemini, self.almacen, reloj=lambda: INICIO,
                                             plantillas=plantillas, tipos=self.tipos, recepcion=self.recepcion)
        self.addCleanup(lambda: self.extractor.detener(espera=1))
        with patch.object(ExtractorAutomatico, "revisar_ahora", return_value=True):
            self.extractor.configurar(EMAIL, True)

    def aviso(self) -> dict[str, Any]:
        tipo = self.tipos.por_codigo(EMAIL, "AS")
        assert tipo is not None
        return tipo

    def guardado(self, message_id: str, part_id: str = ID_CUERPO) -> dict[str, Any]:
        documento = self.almacen.obtener(EMAIL, message_id, part_id)
        assert documento is not None, f"{message_id}/{part_id} no se extrajo"
        return documento

    def descartes(self) -> dict[str, str]:
        return {clave: item.get("motivo") for clave, item in (self.extractor._leer(EMAIL).get("descartados") or {}).items()}


class TipoPrecargado(Base):
    def test_aviso_de_siniestro_nace_en_modo_ia_sin_campos_y_con_palabras_clave(self) -> None:
        tipo = self.aviso()
        # Sus campos están en la plantilla de cada tipo de siniestro (catálogo): el tipo de documento ya está listo.
        self.assertEqual((tipo["nombre"], tipo["modo"], tipo["campos"], tipo["configurado"], tipo["catalogo_siniestros"]), ("Aviso de siniestro", "ia", [], True, True))
        self.assertEqual(tipo["palabras_clave"], ["siniestro", "aviso de reporte", "alerta siniestro"])
        self.assertIn("Que sigue despues de tu siniestro", tipo["adjuntos_ignorados"])
        self.assertTrue(tipo["estructura_automatica"])

    def test_las_palabras_clave_se_editan_en_tipos_de_documento(self) -> None:
        tipo = self.aviso()
        solicitud = TipoRequest.model_validate({**tipo, "palabras_clave": [" Percance ", "percance", "", "Reporte de choque"]})
        self.tipos.guardar_tipo(EMAIL, solicitud, tipo["id"])
        tipos = self.tipos.leer(EMAIL)
        self.assertEqual(self.aviso()["palabras_clave"], ["Percance", "Reporte de choque"])
        self.assertEqual(detectar_por_reglas(tipos, remitente="x@y.test", asunto="Aviso de PERCANCE 12")["codigo"], "AS")
        self.assertIsNone(detectar_por_reglas(tipos, remitente="x@y.test", asunto="Siniestro 12"))
        # Editar otra cosa sin mandar palabras clave las conserva.
        sin_palabras = {clave: valor for clave, valor in self.aviso().items() if clave != "palabras_clave"}
        self.tipos.guardar_tipo(EMAIL, TipoRequest.model_validate({**sin_palabras, "color": "#111111"}), tipo["id"])
        self.assertEqual(self.aviso()["palabras_clave"], ["Percance", "Reporte de choque"])


class Deteccion(Base):
    def test_palabra_en_asunto_y_en_cuerpo_sin_distinguir_acentos(self) -> None:
        tipos = self.tipos.leer(EMAIL)
        por_asunto = detectar_por_reglas(tipos, remitente="a@b.test", asunto="Aviso de Reporte de SINIESTRO 04")
        self.assertEqual((por_asunto["codigo"], por_asunto["metodo"]), ("AS", "palabras"))
        self.assertIn("asunto", por_asunto["regla"])
        por_cuerpo = detectar_por_reglas(tipos, remitente="a@b.test", asunto="Nuestro ajustador está en camino", cuerpo="ALERTA SINIESTRO de su asegurado")
        self.assertEqual((por_cuerpo["codigo"], por_cuerpo["regla"]), ("AS", "alerta siniestro (cuerpo)"))
        self.assertIsNone(detectar_por_reglas(tipos, remitente="a@b.test", asunto="Hola", cuerpo="siniestralidad del ramo"))

    def test_el_filtro_de_candidatos_mira_asunto_y_cuerpo(self) -> None:
        palabras = self.tipos.palabras_clave(EMAIL)
        self.assertTrue(es_candidato("Se concluyó el servicio del siniestro 01", "x@y.test", palabras=palabras))
        self.assertTrue(es_candidato("Nuestro ajustador está en camino", "x@y.test", palabras=palabras, cuerpo="Alerta siniestro"))
        self.assertFalse(es_candidato("Nuestro ajustador está en camino", "x@y.test", palabras=palabras, cuerpo="Hola"))

    def test_marcar_informativos_y_el_cuerpo_deja_de_ser_secundario(self) -> None:
        adjuntos = [{"id": "a1", "filename": "Que sigue despues de tu siniestro.pdf", "mimeType": "application/pdf", "partId": "1"},
                    entrada_listado(secundario=True)]
        marcados = marcar_informativos(adjuntos, self.tipos.adjuntos_ignorados(EMAIL))
        self.assertTrue(marcados[0]["informativo"])
        self.assertFalse(marcados[1]["secundario"])
        con_aviso = marcar_informativos([{"id": "a2", "filename": "Aviso_Siniestro_1.pdf", "mimeType": "application/pdf", "partId": "2"}, *adjuntos],
                                        self.tipos.adjuntos_ignorados(EMAIL))
        self.assertTrue(con_aviso[-1]["secundario"])


class CicloConCuerpo(Base):
    def colision(self) -> dict[str, Any]:
        return next(item for item in self.extractor.siniestros.listar(EMAIL) if item["id"] == "sin-colision")

    def test_cuerpo_sin_pdf_crea_la_v1_del_tipo_de_siniestro_y_el_borrador(self) -> None:
        self.correo.agregar("m1", "Aviso de Reporte de Siniestro 0000000001", AVISO_HTML)
        resumen = self.extractor.ejecutar_ciclo()
        self.assertEqual(resumen["extraidos"], 1)
        # Gemini: un solo llamado, modo «descubrir», solo texto y sin campos pedidos.
        self.assertEqual(len(self.gemini.llamadas), 1)
        llamada = self.gemini.llamadas[0]
        self.assertEqual((llamada["campos"], llamada["tipo"].get("descubrir"), llamada["tipo"].get("solo_texto")), ([], True, True))
        # «COLISION» en el cuerpo: tipo de siniestro Colisión; su plantilla v1 usa las etiquetas del correo, editable.
        colision = self.colision()
        self.assertEqual([campo["nombre"] for campo in colision["campos"]], list(ETIQUETAS))
        self.assertEqual((colision["version_activa"], [v["numero"] for v in colision["versiones"]], colision["versiones"][0]["origen"]), (1, [1], "ia"))
        # El tipo de documento no cambia: la estructura es por tipo de siniestro, no del Aviso de siniestro.
        self.assertEqual(self.aviso()["campos"], [])
        # Borrador: los campos con sus valores, tipo detectado por palabra clave y sin «requiere revisión».
        documento = self.guardado("m1")
        valores = {campo["nombre"]: campo.get("valor") for campo in documento["campos_extra"]}
        self.assertEqual(valores, ETIQUETAS)
        detectado = documento["tipo_documento"]
        self.assertEqual((detectado["codigo"], detectado["metodo"], detectado["requiere_revision"], detectado["version_campos"]), ("AS", "palabras", False, 1))
        self.assertEqual(detectado["siniestro"], {"id": "sin-colision", "nombre": "Colisión", "metodo": "palabras", "regla": "colisión (cuerpo)", "version": 1})
        # El original (el cuerpo) está cifrado en disco.
        registro = self.recepcion.documentos.obtener(EMAIL, "m1", ID_CUERPO)
        self.assertTrue(registro["ruta"].endswith(".enc"))
        en_disco = (self.recepcion.originales.raiz / registro["ruta"]).read_bytes()
        self.assertNotIn(b"PERSONA FICTICIA", en_disco)
        self.assertTrue(self.recepcion.originales.leer(registro["ruta"]).startswith(MARCA))

    def test_los_logs_no_llevan_el_cuerpo(self) -> None:
        self.correo.agregar("m1", "Aviso de Reporte de Siniestro 0000000001", AVISO_HTML)
        with self.assertLogs("nexora", level="DEBUG") as registro:
            self.extractor.ejecutar_ciclo()
        salida = "\n".join(registro.output)
        for valor in ETIQUETAS.values():
            if len(valor) > 4:
                self.assertNotIn(valor, salida)
        self.assertNotIn("Estimado Agente", salida)

    def test_el_segundo_aviso_del_mismo_tipo_llena_la_plantilla_por_significado(self) -> None:
        self.correo.agregar("m1", "Aviso de Reporte de Siniestro 1", AVISO_HTML)
        self.extractor.ejecutar_ciclo()
        self.correo.agregar("m2", "Aviso de Reporte de Siniestro 2", AVISO_HTML)
        self.extractor.ejecutar_ciclo()
        segunda = self.gemini.llamadas[-1]
        self.assertEqual(segunda["campos"], list(ETIQUETAS))
        self.assertEqual((segunda["tipo"].get("descubrir"), segunda["tipo"].get("por_significado"), segunda["tipo"].get("solo_texto")), (None, True, True))
        self.assertEqual([v["numero"] for v in self.colision()["versiones"]], [1])
        self.assertEqual(self.guardado("m2")["tipo_documento"]["requiere_revision"], False)

    def test_sin_tipo_de_siniestro_va_a_sin_clasificar_con_su_propia_v1(self) -> None:
        self.correo.agregar("m1", "Aviso de Reporte de Siniestro 1", AVISO_HTML)
        self.extractor.ejecutar_ciclo()
        self.correo.agregar("m2", "Aviso de Reporte de Siniestro 2", AVISO_HTML.replace("COLISION", "ROBO"))
        self.extractor.ejecutar_ciclo()
        self.assertTrue(self.gemini.llamadas[-1]["tipo"].get("descubrir"))
        detectado = self.guardado("m2")["tipo_documento"]["siniestro"]
        self.assertEqual((detectado["id"], detectado["metodo"], detectado["version"]), ("sin-sin-clasificar", "sin_coincidencia", 1))
        catalogo = {item["id"]: item for item in self.extractor.siniestros.listar(EMAIL)}
        self.assertEqual(len(catalogo["sin-sin-clasificar"]["versiones"]), 1)
        self.assertEqual(len(catalogo["sin-colision"]["versiones"]), 1)

    def test_plantilla_configurada_se_respeta_y_los_datos_nuevos_con_valor_se_agregan_al_final(self) -> None:
        self.extractor.siniestros.nueva_version(EMAIL, "sin-colision", ["Número de Reporte asignado", "Dato que el correo no trae"])
        self.correo.agregar("m1", "Aviso de Reporte de Siniestro 1", AVISO_HTML)
        self.extractor.ejecutar_ciclo()
        self.assertEqual(self.gemini.llamadas[0]["campos"], ["Número de Reporte asignado", "Dato que el correo no trae"])
        documento = self.guardado("m1")
        nuevos = {etiqueta: valor for etiqueta, valor in ETIQUETAS.items() if etiqueta != "Número de Reporte asignado"}
        # La plantilla va primero, tal cual; los datos con valor que no tenía se agregan después (el vacío no se toca).
        self.assertEqual({campo["nombre"]: campo.get("valor") or "" for campo in documento["campos_extra"]},
                         {"Número de Reporte asignado": "0000000001", "Dato que el correo no trae": "", **nuevos})
        self.assertEqual((documento["tipo_documento"]["encontrados"], documento["tipo_documento"]["total_campos"]), (1 + len(nuevos), 2 + len(nuevos)))
        colision = self.extractor.siniestros.obtener(EMAIL, "sin-colision")
        self.assertEqual((colision["version_activa"], [campo["nombre"] for campo in colision["versiones"][-1]["campos"]]),
                         (2, ["Número de Reporte asignado", "Dato que el correo no trae", *nuevos]))
        self.assertEqual(colision["versiones"][-1]["origen"], "ia")
        self.assertEqual(self.aviso()["campos"], [])

    def test_palabra_solo_en_el_cuerpo(self) -> None:
        self.correo.agregar("m1", "Nuestro ajustador está en camino para asistirle", ALERTA_HTML)
        self.extractor.ejecutar_ciclo()
        detectado = self.guardado("m1")["tipo_documento"]
        self.assertEqual((detectado["codigo"], detectado["regla"]), ("AS", "alerta siniestro (cuerpo)"))

    def test_pdf_informativo_se_ignora_y_se_lee_el_cuerpo(self) -> None:
        self.correo.agregar("m1", "RV: Aviso de Reporte de Siniestro 3", AVISO_HTML,
                            [("Que sigue despues de tu siniestro.pdf", pdf_con_texto(["Folleto informativo"]), "application/pdf")])
        self.extractor.ejecutar_ciclo()
        self.assertEqual(self.guardado("m1")["tipo_documento"]["codigo"], "AS")
        self.assertIsNone(self.almacen.obtener(EMAIL, "m1", "1"))
        self.assertEqual(self.descartes().get("m1__1"), "adjunto_informativo")
        self.assertEqual([llamada["filename"] for llamada in self.gemini.llamadas], [NOMBRE_CUERPO])

    def test_pdf_de_aviso_gana_al_cuerpo(self) -> None:
        pdf = pdf_con_texto(["Aviso de Siniestro", *(f"{etiqueta}: {valor}" for etiqueta, valor in ETIQUETAS.items())])
        self.correo.agregar("m1", "Aviso de Siniestro: AUIN-0001 inciso 1", AVISO_HTML,
                            [("Aviso_Siniestro_0001.pdf", pdf, "application/pdf"), ("Que sigue despues de tu siniestro.pdf", pdf_con_texto(["Folleto"]), "application/pdf")])
        self.extractor.ejecutar_ciclo()
        self.assertEqual(self.guardado("m1", "1")["tipo_documento"]["codigo"], "AS")
        self.assertIsNone(self.almacen.obtener(EMAIL, "m1", ID_CUERPO))
        self.assertEqual([llamada["filename"] for llamada in self.gemini.llamadas], ["Aviso_Siniestro_0001.pdf"])

    def test_pdf_con_asunto_neutro_y_palabra_en_el_cuerpo_es_aviso_aunque_su_texto_parezca_de_autos(self) -> None:
        pdf = pdf_con_texto(["Conclusion del ajustador", "Automovil: AUTO DE PRUEBA", "Placas: XXX-000", "Numero de serie: 0000", "Numero de poliza: 123"])
        self.correo.agregar("m1", "RV: Conclusión Ajustador reporte 0001", ALERTA_HTML,
                            [("Conclusión Ajustador.pdf", pdf, "application/pdf"), ("Que sigue despues de tu siniestro.pdf", pdf_con_texto(["Folleto"]), "application/pdf")])
        self.extractor.ejecutar_ciclo()
        detectado = self.guardado("m1", "1")["tipo_documento"]
        self.assertEqual((detectado["codigo"], detectado["regla"]), ("AS", "alerta siniestro (cuerpo)"))
        self.assertEqual(self.descartes().get("m1__2"), "adjunto_informativo")

    def test_una_poliza_cuyo_correo_menciona_siniestro_sigue_siendo_poliza(self) -> None:
        pdf = pdf_con_texto(["Poliza de seguro de automovil", "Automovil: AUTO DE PRUEBA", "Placas: XXX-000", "Numero de serie: 0000",
                             "Numero de poliza: 123", "Vigencia desde: 01/01/2026"])
        self.correo.agregar("m1", "Tu póliza de auto", "<p>Gracias por tu compra. En caso de siniestro llama a la cabina.</p>",
                            [("poliza.pdf", pdf, "application/pdf")])
        self.extractor.ejecutar_ciclo()
        self.assertEqual(self.guardado("m1", "1")["tipo_documento"]["codigo"], "A")


class SoloTexto(unittest.TestCase):
    def test_del_cuerpo_solo_va_el_texto_nunca_las_imagenes(self) -> None:
        documento = construir(f"<p>Alerta siniestro. Póliza: 123 Inciso: 1</p><img src='{data_uri(imagen(200, 150))}'>")
        assert documento is not None
        json_vacio = DocumentoGenerico().model_dump_json()
        cliente = ClienteFalso(respuesta(json_vacio, types.FinishReason.STOP))
        with patch.object(genai, "Client", return_value=cliente):
            _call_gemini_sdk("k", "m", documento, MIME_CUERPO, NOMBRE_CUERPO, "prompt", DocumentoGenerico, solo_texto=True)
            _call_gemini_sdk("k", "m", documento, MIME_CUERPO, NOMBRE_CUERPO, "prompt", DocumentoGenerico)
        solo_texto, con_imagenes = (llamada["contents"] for llamada in cliente.llamadas)
        self.assertEqual(len(solo_texto), 2)  # texto + prompt
        self.assertIn("Alerta siniestro", solo_texto[0].text)
        self.assertEqual(len(con_imagenes), 3)  # los demás tipos siguen mandando las imágenes

    def test_el_prompt_por_significado_solo_con_plantilla(self) -> None:
        con = modulo_gemini._prompt_generico("Cuerpo del correo.html", "Aviso", "", ["Número de siniestro"], por_significado=True)
        self.assertIn("por su SIGNIFICADO", con)
        self.assertIn("nunca lo adivines", con)
        self.assertNotIn("SIGNIFICADO", modulo_gemini._prompt_generico("x.pdf", "Aviso", "", ["Número de siniestro"]))

    def test_el_prompt_pide_las_etiquetas_tal_cual(self) -> None:
        prompt = modulo_gemini._prompt_generico("Cuerpo del correo.html", "Aviso de siniestro", "", [], descubrir=True)
        self.assertIn("la etiqueta EXACTAMENTE como aparece", prompt)
        self.assertNotIn("EXACTAMENTE como aparece en el documento (sin", modulo_gemini._prompt_generico("x.pdf", "Aviso", "", []))


class Privacidad(unittest.TestCase):
    def test_sin_llave_el_cuerpo_no_se_guarda_en_claro(self) -> None:
        with tempfile.TemporaryDirectory() as directorio:
            raiz = Path(directorio)
            originales = AlmacenOriginales(raiz / "o", lambda: Cifrador(""))
            with self.assertRaises(OriginalSinCifrar):
                originales.guardar(EMAIL, cuerpo(AVISO_HTML, "Aviso"), ".html")
            recepcion = ServicioRecepcion(DocumentosJson(raiz / "d"), EventosJson(raiz / "e"), originales)
            registro = recepcion.recibir(EMAIL, message_id="m1", part_id=ID_CUERPO, data=cuerpo(AVISO_HTML, "Aviso"), mime_type=MIME_CUERPO, filename=NOMBRE_CUERPO)
            self.assertIsNone(registro.get("ruta"))
            self.assertEqual(list((raiz / "o").rglob("*.*")), [])
            codigos = [evento["codigo"] for evento in recepcion.eventos.listar(EMAIL, message_id="m1")]
            self.assertIn("original_no_guardado", codigos)
            # Un PDF sigue guardándose como siempre (sin cifrar).
            ruta, _sha, _nuevo = originales.guardar(EMAIL, pdf_con_texto(), ".pdf")
            self.assertTrue(ruta.endswith(".pdf"))


class UnicoConector(unittest.TestCase):
    def test_sin_conector_elegido_se_usa_el_por_defecto_o_el_unico_activo(self) -> None:
        uno = [{"id": "conector-x", "activo": True}, {"id": "conector-y", "activo": False, "por_defecto": True}]
        with patch.object(main.conectores, "_todos", return_value=uno):
            self.assertEqual(main.conectores.para_envio(), ("conector-x", None))
        dos = [{"id": "conector-x", "activo": True}, {"id": "conector-y", "activo": True}]
        with patch.object(main.conectores, "_todos", return_value=dos):
            clave, motivo = main.conectores.para_envio()
            self.assertIsNone(clave)
            self.assertIn("Por defecto", motivo)
        with patch.object(main.conectores, "_todos", return_value=[*dos[:1], {**dos[1], "por_defecto": True}]):
            self.assertEqual(main.conectores.para_envio(), ("conector-y", None))


if __name__ == "__main__":
    unittest.main()
