"""Punto 7: el ciclo automático compara el mapeo manual (reglas) con la IA, guarda la comparación y decide el envío.

Gemini y SaveData son dobles de prueba; PDFs ficticios; carpetas temporales.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.automatico import ExtractorAutomatico
from backend.app.comparaciones import AlmacenComparaciones, comparar_campos, estado_fila, iguales, leer_fecha, leer_importe
from backend.app.extracciones import AlmacenExtracciones
from backend.app.gemini import GeminiSettings
from backend.app.originales import AlmacenOriginales
from backend.app.plantilla_campos import AlmacenPlantillas
from backend.app.recepcion import ServicioRecepcion
from backend.app.repos import DocumentosJson, EventosJson
from backend.app.savedata import ServicioEnvio
from backend.app.tipos_documento import AlmacenTipos, TipoRequest
from backend.tests.test_automatico import EMAIL, INICIO, GeminiFalso
from backend.tests.test_envio_automatico import URL, SaveDataFalso
from backend.tests.test_recepcion import GmailConArchivos
from backend.tests.test_reglas_sin_ia import LINEAS_AUTO, campos_auto, pdf_auto


# --- Normalización y reglas de diferencia ----------------------------------------------------------

class Normalizacion(unittest.TestCase):
    def test_importes_con_el_parser_de_la_validacion(self) -> None:
        for a, b in (("1,234.50", "1234.5"), ("$1,234.50", "1234.50"), ("$ 9,876.50", "9876.5"), ("1234", "1,234.00"), ("MXN 2,000.00", "$2,000")):
            with self.subTest(a=a, b=b):
                self.assertTrue(iguales(a, b))
        self.assertFalse(iguales("1,234.50", "1,234.51"))
        self.assertIsNone(leer_importe("123456"))  # un número suelto (folio) no es importe

    def test_fechas_por_dia_mes_y_anio(self) -> None:
        for valor in ("05/11/2026", "2026-11-05", "5 nov 2026", "5 de noviembre de 2026", "05-Nov-2026", "Nov 5, 2026", "5/11/2026", "2026-11-05T00:00:00"):
            with self.subTest(valor=valor):
                self.assertEqual(leer_fecha(valor).isoformat(), "2026-11-05")  # type: ignore[union-attr]
        self.assertTrue(iguales("05/11/2026", "5 nov 2026"))
        self.assertFalse(iguales("01/02/2026", "02/01/2026"))
        self.assertIsNone(leer_fecha("31/02/2026"))

    def test_textos_sin_mayusculas_acentos_espacios_ni_puntuacion(self) -> None:
        self.assertTrue(iguales("Cliente Ficticio, S.A. de C.V.", "CLIENTE FICTICIO SA DE CV"))
        self.assertTrue(iguales("José  Pérez", "jose perez"))
        self.assertTrue(iguales("XYZ-123-A", "xyz 123 a"))
        self.assertFalse(iguales("XYZ-123-A", "XYZ-123-B"))
        self.assertFalse(iguales("000123", "123"))

    def test_que_cuenta_como_diferencia(self) -> None:
        self.assertEqual([estado_fila("a", "A"), estado_fila("a", "b"), estado_fila("a", ""), estado_fila("", "b"), estado_fila("", "")],
                         ["coincide", "diferente", "solo_manual", "solo_ia", "vacio"])
        resultado = comparar_campos(["Placas", "Serie", "Marca", "Prima"], {"Placas": "XYZ-1", "Marca": "FICTICIA", "Prima": "$1,000.00"},
                                    {"Placas": "XYZ-2", "Serie": "S-9", "Prima": "1000", "Color": "ROJO"})
        self.assertEqual(resultado["diferencias"], ["Placas", "Serie"])  # diferente + solo IA de un campo mapeado
        self.assertEqual({f["campo"]: f["estado"] for f in resultado["filas"]}, {"Placas": "diferente", "Serie": "solo_ia", "Marca": "solo_manual", "Prima": "coincide"})
        # "Color" no está mapeado: no aparece como fila ni cuenta.
        self.assertNotIn("Color", [f["campo"] for f in resultado["filas"]])


# --- El ciclo ---------------------------------------------------------------------------------------

class GeminiConfigurable(GeminiFalso):
    """La IA devuelve los valores dados para los campos pedidos y sugiere "Color" (no mapeado)."""

    def __init__(self) -> None:
        super().__init__()
        self.valores = {"Número de póliza": "AUT-123456", "Placas": "XYZ-123-B", "Contratante": "CLIENTE FICTICIO SA DE CV"}
        self.comparar_auto = True

    def status(self) -> dict[str, Any]:
        return {"enabled": self.habilitado, "compararAuto": self.comparar_auto}

    def extract_document(self, data: bytes, mime_type: str, filename: str, forzar: bool = False, campos_solicitados: Any = (), tipo: Any = None) -> dict[str, Any]:
        self.llamadas.append(tuple(campos_solicitados))
        if self.fallar is not None:
            raise self.fallar
        return {"model": "gemini-ficticio", "resumen": {}, "transacciones": [],
                "resultados_campos": [{"nombre": n, "encontrado": n in self.valores, "valores": [], **({"valor_documento": self.valores[n]} if n in self.valores else {})}
                                      for n in campos_solicitados],
                "sugerencias_campos": [{"clave": "color", "nombre": "Color", "valores": [], "valor_documento": "ROJO"}]}


class Ciclo(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        raiz = Path(self.tmp.name)
        self.modo = patch.dict(os.environ, {"NEXORA_MODO_PREDETERMINADO": "manual"})
        self.modo.start()
        self.gmail = GmailConArchivos()
        self.gemini = GeminiConfigurable()
        self.savedata = SaveDataFalso()
        self.almacen = AlmacenExtracciones(raiz / "extracciones")
        self.comparaciones = AlmacenComparaciones(raiz / "comparaciones")
        plantillas = AlmacenPlantillas(raiz / "plantillas")
        self.tipos = AlmacenTipos(raiz / "tipos", plantillas)
        self.autos = next(tipo for tipo in self.tipos.leer(EMAIL) if tipo["codigo"] == "A")
        self.configurar_tipo()
        recepcion = ServicioRecepcion(DocumentosJson(raiz / "d"), EventosJson(raiz / "e"), AlmacenOriginales(raiz / "o"))
        self.extractor = ExtractorAutomatico(raiz / "automatico", self.gmail, self.gemini, self.almacen, reloj=lambda: INICIO, recepcion=recepcion, plantillas=plantillas,
                                             tipos=self.tipos, envios=ServicioEnvio(self.almacen, lambda: URL, cliente=self.savedata), comparaciones=self.comparaciones)
        with patch.object(ExtractorAutomatico, "revisar_ahora", return_value=True):
            self.extractor.configurar(EMAIL, True)
        self.extractor.configurar_envio(EMAIL, True, False)

    def tearDown(self) -> None:
        self.extractor.detener(espera=1)
        self.modo.stop()
        self.tmp.cleanup()

    def configurar_tipo(self, **cambios: Any) -> None:
        actual = self.tipos.obtener(EMAIL, self.autos["id"])
        self.tipos.guardar_tipo(EMAIL, TipoRequest.model_validate({**actual, "campos": campos_auto(), "seccion": {"nombre": "Coberturas"}, "modo": "manual", **cambios}), self.autos["id"])

    def recibir(self, message_id: str = "m1") -> dict[str, Any]:
        self.gmail.correo_con(message_id, [(f"a-{message_id}", pdf_auto(LINEAS_AUTO), "application/pdf", "poliza.pdf")], asunto="Envio de poliza de automovil")
        self.extractor.ejecutar_ciclo()
        return self.extractor.estado(EMAIL)["adjuntos"][f"{message_id}__1"]

    def comparacion(self, message_id: str = "m1") -> dict[str, Any]:
        guardada = self.comparaciones.obtener(EMAIL, message_id, "1")
        assert guardada is not None
        return guardada

    def test_si_difieren_por_defecto_se_envia_con_el_valor_manual_y_la_diferencia_queda_registrada(self) -> None:
        entrada = self.recibir()
        self.assertEqual(entrada["envio"]["estado"], "enviado")
        self.assertEqual(self.savedata.internos()[-1]["Datos"]["Placas"], "XYZ-123-A")  # el valor manual
        comparacion = self.comparacion()
        self.assertEqual((comparacion["origen"], comparacion["decision"], comparacion["si_difiere"], comparacion["diferencias"]),
                         ("automatico", "enviar_con_manual", "enviar_manual", ["Placas"]))
        fila = next(f for f in comparacion["filas"] if f["campo"] == "Placas")
        self.assertEqual((fila["manual"], fila["ia"], fila["estado"]), ("XYZ-123-A", "XYZ-123-B", "diferente"))
        self.assertEqual([s["nombre"] for s in comparacion["sugerencias"]], ["Color"])
        self.assertEqual(len(self.gemini.llamadas), 1)

    def test_tipo_con_detener_marca_para_revision_y_no_envia(self) -> None:
        self.configurar_tipo(si_difiere="revisar")
        entrada = self.recibir()
        self.assertEqual(entrada["envio"]["estado"], "requiere_revision")
        self.assertEqual(entrada["envio"]["motivos"], ["La IA difiere en: Placas"])
        self.assertEqual(self.savedata.recibidos, [])
        self.assertEqual(self.comparacion()["decision"], "detener")

    def test_si_coinciden_al_normalizar_se_envia_aunque_el_tipo_pida_detener(self) -> None:
        self.configurar_tipo(si_difiere="revisar")
        self.gemini.valores["Placas"] = "xyz 123 a"
        entrada = self.recibir()
        self.assertEqual(entrada["envio"]["estado"], "enviado")
        self.assertEqual((self.comparacion()["decision"], self.comparacion()["diferencias"]), ("sin_diferencias", []))

    def test_las_sugerencias_no_mapeadas_no_detienen(self) -> None:
        self.configurar_tipo(si_difiere="revisar")
        self.gemini.valores["Placas"] = "XYZ-123-A"
        self.assertEqual(self.recibir()["envio"]["estado"], "enviado")
        self.assertEqual(self.comparacion()["sugerencias"][0]["nombre"], "Color")

    def test_solo_ia_en_un_campo_mapeado_vacio_cuenta(self) -> None:
        self.configurar_tipo(si_difiere="revisar")
        self.gemini.valores.update({"Placas": "XYZ-123-A", "Número de serie": "SERIE-FICTICIA-1"})
        entrada = self.recibir()
        self.assertEqual((entrada["envio"]["estado"], entrada["envio"]["motivos"]), ("requiere_revision", ["La IA difiere en: Número de serie"]))

    def test_interruptor_global_apagado_no_compara(self) -> None:
        self.gemini.comparar_auto = False
        self.assertEqual(self.recibir()["envio"]["estado"], "enviado")
        self.assertEqual(self.gemini.llamadas, [])
        self.assertIsNone(self.comparaciones.obtener(EMAIL, "m1", "1"))

    def test_sin_ia_activa_no_compara(self) -> None:
        self.gemini.habilitado = False
        self.assertEqual(self.recibir()["envio"]["estado"], "enviado")
        self.assertIsNone(self.comparaciones.obtener(EMAIL, "m1", "1"))

    def test_si_la_ia_falla_la_comparacion_queda_no_disponible_y_el_envio_sigue(self) -> None:
        from backend.app.gemini import GeminiRequestError

        self.configurar_tipo(si_difiere="revisar")
        self.gemini.fallar = GeminiRequestError("Gemini no esta disponible por ahora (503).", code="unavailable", status_code=503, retryable=True)
        entrada = self.recibir()
        self.assertEqual((entrada["estado"], entrada["envio"]["estado"]), ("extraido", "enviado"))
        self.assertEqual((self.comparacion()["estado"], self.comparacion()["decision"]), ("no_disponible", "sin_comparar"))

    def test_tipo_en_modo_ia_no_se_compara(self) -> None:
        self.configurar_tipo(modo="ia")
        self.recibir()
        self.assertIsNone(self.comparaciones.obtener(EMAIL, "m1", "1"))

    def test_comparar_a_mano_tambien_queda_guardada(self) -> None:
        self.gemini.comparar_auto = False
        self.recibir()
        resultado = self.extractor.comparar(EMAIL, "m1", "1")
        self.assertEqual((resultado["origen"], resultado["diferencias"]), ("manual", ["Placas"]))
        self.assertEqual(self.comparacion()["origen"], "manual")


class Cache(unittest.TestCase):
    """Con el GeminiSettings real (solo se sustituye la llamada de red): el ciclo y «Comparar con IA» sobre el mismo
    documento hacen UNA sola llamada a Gemini."""

    def test_la_comparacion_manual_reutiliza_la_del_ciclo(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        raiz = Path(tmp.name)
        (raiz / "gemini.json").write_text(json.dumps({"apiKey": "AIzaFicticia-1234567890", "model": "gemini-ficticio", "enabled": True}), encoding="utf-8")
        gemini = GeminiSettings(raiz / "gemini.json")
        llamadas: list[str] = []

        def sdk(api_key: str, model: str, data: bytes, mime_type: str, filename: str, prompt: str | None = None, schema: Any = None) -> str:
            llamadas.append(getattr(schema, "__name__", ""))
            return json.dumps({"aseguradora": "", "datos": [], "filas": [], "notas": [],
                               "campos_solicitados": [{"nombre": "Placas", "encontrado": True, "valor_documento": "XYZ-123-B"}]})
        with patch.dict(os.environ, {"NEXORA_MODO_PREDETERMINADO": "manual"}), patch("backend.app.gemini._call_gemini_sdk", sdk):
            gmail = GmailConArchivos()
            almacen = AlmacenExtracciones(raiz / "extracciones")
            plantillas = AlmacenPlantillas(raiz / "plantillas")
            tipos = AlmacenTipos(raiz / "tipos", plantillas)
            autos = next(tipo for tipo in tipos.leer(EMAIL) if tipo["codigo"] == "A")
            tipos.guardar_tipo(EMAIL, TipoRequest.model_validate({**autos, "campos": campos_auto(), "seccion": {"nombre": "Coberturas"}, "modo": "manual"}), autos["id"])
            recepcion = ServicioRecepcion(DocumentosJson(raiz / "d"), EventosJson(raiz / "e"), AlmacenOriginales(raiz / "o"))
            extractor = ExtractorAutomatico(raiz / "automatico", gmail, gemini, almacen, reloj=lambda: INICIO, recepcion=recepcion, plantillas=plantillas, tipos=tipos,
                                            comparaciones=AlmacenComparaciones(raiz / "comparaciones"))
            with patch.object(ExtractorAutomatico, "revisar_ahora", return_value=True):
                extractor.configurar(EMAIL, True)
            gmail.correo_con("m1", [("a-m1", pdf_auto(LINEAS_AUTO), "application/pdf", "poliza.pdf")], asunto="Envio de poliza de automovil")
            extractor.ejecutar_ciclo()
            self.assertEqual(llamadas, ["DocumentoGenerico"])
            comparacion = extractor.comparar(EMAIL, "m1", "1")
            self.assertEqual(llamadas, ["DocumentoGenerico"])  # sin una segunda llamada
            self.assertEqual(comparacion["diferencias"], ["Placas"])
            extractor.detener(espera=1)


# --- API --------------------------------------------------------------------------------------------

class Api(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        parche = patch.object(main, "gemini", GeminiSettings(Path(self.tmp.name) / "gemini.json"))
        parche.start()
        self.addCleanup(parche.stop)
        self.api = TestClient(main.app)

    def test_interruptor_global_encendido_por_defecto_y_se_guarda(self) -> None:
        self.assertTrue(self.api.get("/api/gemini/status").json()["compararAuto"])
        r = self.api.put("/api/gemini/comparar-auto", json={"activo": False})
        self.assertEqual((r.status_code, r.json()["compararAuto"]), (200, False))
        self.assertFalse(main.gemini.comparar_auto())
        # Guardar la key después no lo enciende otra vez.
        self.api.post("/api/gemini/config", json={"apiKey": "AIzaFicticia-1234567890", "model": "m"})
        self.assertFalse(self.api.get("/api/gemini/status").json()["compararAuto"])

    def test_opcion_por_tipo_si_difiere(self) -> None:
        with tempfile.TemporaryDirectory() as directorio:
            tipos = AlmacenTipos(Path(directorio) / "tipos", AlmacenPlantillas(Path(directorio) / "plantillas"))
            autos = next(tipo for tipo in tipos.leer(EMAIL) if tipo["codigo"] == "A")
            self.assertEqual(autos["si_difiere"], "enviar_manual")
            guardado = tipos.guardar_tipo(EMAIL, TipoRequest.model_validate({**autos, "si_difiere": "revisar"}), autos["id"])
            self.assertEqual(guardado["si_difiere"], "revisar")
            # Sin la opción en la solicitud se conserva la que tenía.
            sin_opcion = {clave: valor for clave, valor in autos.items() if clave != "si_difiere"}
            self.assertEqual(tipos.guardar_tipo(EMAIL, TipoRequest.model_validate(sin_opcion), autos["id"])["si_difiere"], "revisar")
            with self.assertRaises(ValueError):
                TipoRequest.model_validate({**autos, "si_difiere": "otra"})


if __name__ == "__main__":
    unittest.main()
