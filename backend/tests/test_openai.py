"""Proveedor «OpenAI» por HTTP directo (httpx), probado contra un servidor SIMULADO (``openai_falso``).

Cubre: «Buscar modelos» (solo GPT de texto sin fecha de retiro), prueba al elegir, extracción de PDF (input_file),
imagen (input_image) y texto del correo con salida JSON strict, «Cargar imagen» sin esquema, respuesta incompleta o
negativa, vacíos (``null`` y ``""`` no son datos), 401 (llave inválida), 403 (región: la llave NO se marca), 404
(respaldo), 429 por velocidad (reintentos) y por saldo (sin reintentos), 503, la etiqueta «Sin verificar con una llave
real», un solo proveedor activo, la llave cifrada, el registro de llamadas y que los logs no lleven la llave ni el
contenido. Nada de esto contacta a OpenAI; las llaves son de mentira.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main, openai_ia
from backend.app import gemini as modulo_gemini
from backend.app.cuerpo_html import construir
from backend.app.gemini import (
    ClasificacionDocumento,
    DocumentoGenerico,
    GeminiRequestError,
    GeminiSettings,
    StatementExtraction,
    configurar_eventos,
    configurar_registro,
    modelos_descartados,
    rehabilitar_modelo,
)
from backend.tests.openai_falso import ServidorOpenAIFalso, modelo

# Llaves DE MENTIRA (no son de nadie): solo tienen la forma sk-… para probar que se tapan.
LLAVE_FALSA = "sk-proj-LlaveDeMentira-0000000000abcd"
OTRA_FALSA = "sk-proj-OtraDeMentira-1111111111wxyz"
PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\nTEXTO-SECRETO-DEL-PDF\n%%EOF"
PNG = bytes.fromhex("89504e470d0a1a0a") + b"\x00\x00\x00\rIHDR-imagen-de-prueba"
GENERICO = json.dumps({"aseguradora": "Seguros Prueba", "datos": [{"nombre": "Póliza", "valor": "P-123"}], "filas": [], "campos_solicitados": [], "notas": []})
TIPO = {"codigo": "POL", "nombre": "Póliza", "seccion": ""}
MODELOS = [
    modelo("gpt-6.3-astra"),
    modelo("gpt-6.2-sol"),
    modelo("gpt-6-luna"),
    modelo("gpt-5-viejo", shutdown_date="2026-11-01"),
    modelo("gpt-realtime-6"),
    modelo("gpt-audio-6"),
    modelo("gpt-image-2"),
    modelo("text-embedding-4-large"),
    modelo("tts-2"),
    modelo("whisper-2"),
]


class _Registro:
    def __init__(self) -> None:
        self.llamadas: list[dict] = []

    def registrar(self, llamada: dict) -> None:
        self.llamadas.append(llamada)


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.directorio = tempfile.TemporaryDirectory()
        self.raiz = Path(self.directorio.name)
        self.ajustes = GeminiSettings(self.raiz / "gemini_settings.json")
        self.servidor = ServidorOpenAIFalso(modelos=MODELOS, respuesta=GENERICO).__enter__()
        self.servidor.guion = {"gpt-6-luna": [200], "gpt-6.2-sol": [200], "gpt-6.3-astra": [200]}
        self.entorno = patch.dict(os.environ, {"OPENAI_BASE_URL": self.servidor.url, "IA_ESPERAS_REINTENTO": "", "OPENAI_RAZONAMIENTO": "",
                                               "OPENAI_MAX_TOKENS": ""})
        self.entorno.start()
        self.registro = _Registro()
        configurar_registro(self.registro)
        self.eventos: list[tuple] = []
        self.eventos_antes = modulo_gemini._eventos
        configurar_eventos(lambda *evento: self.eventos.append(evento))
        rehabilitar_modelo(proveedor="openai")

    def tearDown(self) -> None:
        rehabilitar_modelo(proveedor="openai")
        configurar_registro(None)
        configurar_eventos(self.eventos_antes)
        self.entorno.stop()
        self.servidor.__exit__()
        self.directorio.cleanup()

    def guardar_openai(self, modelo_id: str = "gpt-6-luna", respaldos: list[str] | None = None) -> dict:
        return self.ajustes.save(LLAVE_FALSA, modelo_id, respaldos if respaldos is not None else [], proveedor="openai")

    def respuestas(self) -> list[dict]:
        return [cuerpo for cuerpo in self.servidor.cuerpos if "input" in cuerpo]


class EsquemaTests(unittest.TestCase):
    def revisar(self, nodo: object) -> None:
        if isinstance(nodo, dict):
            if nodo.get("type") == "object":
                self.assertIs(nodo["additionalProperties"], False)
                self.assertEqual(set(nodo["required"]), set(nodo.get("properties") or {}))
            self.assertNotIn("default", nodo)
            self.assertNotIsInstance(nodo.get("title"), str)
            for valor in nodo.values():
                self.revisar(valor)
        elif isinstance(nodo, list):
            for valor in nodo:
                self.revisar(valor)

    def test_esquemas_strict_de_todas_las_salidas(self) -> None:
        for esquema in (StatementExtraction, DocumentoGenerico, ClasificacionDocumento, modulo_gemini.CampoLlenado):
            with self.subTest(esquema=esquema.__name__):
                self.revisar(openai_ia.esquema_json(esquema))

    def test_los_nombres_de_campos_se_conservan_aunque_se_llamen_title_o_default(self) -> None:
        from pydantic import BaseModel

        class Raro(BaseModel):
            title: str = ""
            default: str = ""

        esquema = openai_ia.esquema_json(Raro)
        self.assertEqual(set(esquema["properties"]), {"title", "default"})
        self.assertEqual(set(esquema["required"]), {"title", "default"})
        self.assertEqual(openai_ia.nombre_esquema(Raro), "Raro")

    def test_null_y_espacios_cuentan_como_vacio(self) -> None:
        texto = openai_ia.normalizar_vacios('{"a": null, "b": "   ", "c": "x", "d": [null, {"e": null, "f": " y "}]}')
        self.assertEqual(json.loads(texto), {"b": "", "c": "x", "d": [{"f": " y "}]})
        self.assertEqual(openai_ia.normalizar_vacios("no es json"), "no es json")


class ListadoTests(_Base):
    def test_buscar_modelos_deja_solo_los_gpt_de_texto_sin_fecha_de_retiro(self) -> None:
        r = self.ajustes.buscar_modelos(OTRA_FALSA, proveedor="openai")
        self.assertEqual(r["proveedor"], "openai")
        self.assertEqual([m["id"] for m in r["modelos"]], ["gpt-6-luna", "gpt-6.2-sol", "gpt-6.3-astra"])
        [peticion] = [p for p in self.servidor.peticiones if p[0] == "GET"]
        self.assertEqual(peticion, ("GET", "/v1/models", f"Bearer {OTRA_FALSA}"))
        self.assertIsNone(self.ajustes._cargar("openai"), "buscar no guarda nada")
        self.assertEqual(self.registro.llamadas[-1]["proveedor"], "openai")

    def test_lista_con_llave_invalida_da_el_motivo(self) -> None:
        self.servidor.estado_lista = 401
        with self.assertRaises(GeminiRequestError) as error:
            self.ajustes.buscar_modelos(OTRA_FALSA, proveedor="openai")
        self.assertEqual(error.exception.code, "llave_invalida")
        self.assertIn("La llave que escribiste no es válida", str(error.exception))
        self.assertNotIn(OTRA_FALSA, str(error.exception))


class ExtraccionTests(_Base):
    def setUp(self) -> None:
        super().setUp()
        self.guardar_openai()

    def test_pdf_va_como_input_file_con_salida_json_strict(self) -> None:
        resultado = self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)
        self.assertEqual(resultado["model"], "gpt-6-luna")
        self.assertEqual(resultado["aseguradora"], "Seguros Prueba")
        [cuerpo] = self.respuestas()
        [mensaje] = cuerpo["input"]
        self.assertEqual(mensaje["role"], "user")
        archivo, texto = mensaje["content"]
        self.assertEqual(archivo, {"type": "input_file", "filename": "poliza.pdf",
                                   "file_data": "data:application/pdf;base64," + base64.b64encode(PDF).decode("ascii")})
        self.assertEqual(texto["type"], "input_text")
        formato = cuerpo["text"]["format"]
        self.assertEqual((formato["type"], formato["name"], formato["strict"]), ("json_schema", "DocumentoGenerico", True))
        self.assertFalse(formato["schema"]["additionalProperties"])
        self.assertEqual(cuerpo["max_output_tokens"], 32768)
        self.assertIs(cuerpo["store"], False, "la respuesta no se guarda en OpenAI")
        for ausente in ("temperature", "reasoning"):
            self.assertNotIn(ausente, cuerpo)
        self.assertEqual(self.servidor.peticiones[-1][2], f"Bearer {LLAVE_FALSA}")
        self.assertEqual(self.registro.llamadas[-1], {"proveedor": "openai", "modelo": "gpt-6-luna", "operacion": "extraccion", "intento": 1,
                                                      "milisegundos": self.registro.llamadas[-1]["milisegundos"], "resultado": "ok", "codigo": None,
                                                      "estado_http": None, "detalle": {"entrada": 321, "salida": 40, "razonamiento": 28}})

    def test_imagen_va_como_input_image(self) -> None:
        self.ajustes.extract_document(PNG, "image/png", "foto.png", tipo=TIPO)
        parte = self.respuestas()[0]["input"][0]["content"][0]
        self.assertEqual(parte, {"type": "input_image", "image_url": "data:image/png;base64," + base64.b64encode(PNG).decode("ascii")})

    def test_texto_del_correo_va_como_input_text(self) -> None:
        cuerpo_correo = construir("<p>Aviso de siniestro. Póliza P-123 de Seguros Prueba, inciso 1, asegurado Juan Pérez, fecha del siniestro 01/12/2026.</p>",
                                  encabezado={"De": "aviso@seguros.test", "Asunto": "Aviso"})
        self.assertIsNotNone(cuerpo_correo)
        self.ajustes.extract_document(cuerpo_correo, "text/html", "cuerpo.html", tipo={**TIPO, "solo_texto": True})
        partes = self.respuestas()[0]["input"][0]["content"]
        self.assertEqual([p["type"] for p in partes], ["input_text", "input_text"])
        self.assertIn("P-123", partes[0]["text"])

    def test_razonamiento_configurado_se_manda(self) -> None:
        with patch.dict(os.environ, {"OPENAI_RAZONAMIENTO": "low"}):
            self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)
        self.assertEqual(self.respuestas()[0]["reasoning"], {"effort": "low"})

    def test_vacios_en_campos_opcionales_no_cuentan_como_dato(self) -> None:
        self.servidor.respuesta = json.dumps({"aseguradora": None, "datos": [], "filas": [], "notas": [], "campos_solicitados": [
            {"nombre": "Inciso", "encontrado": True, "valor_documento": "   "},
            {"nombre": "Placas", "encontrado": True, "valor_documento": None},
            {"nombre": "Serie", "encontrado": True, "valor_documento": "ABC123"}]})
        resultado = self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", campos_solicitados=["Inciso", "Placas", "Serie"], tipo=TIPO)
        self.assertEqual(resultado["aseguradora"], "")
        encontrados = {campo["nombre"]: campo["encontrado"] for campo in resultado["resultados_campos"]}
        self.assertEqual(encontrados, {"Inciso": False, "Placas": False, "Serie": True})

    def test_cargar_imagen_sin_esquema_devuelve_la_estructura(self) -> None:
        self.servidor.respuesta = '{"poliza": {"numero": "123", "coberturas": [{"nombre": "x"}]}}'
        resultado = self.ajustes.estructura_desde_imagen(PNG, "image/png")
        self.assertEqual(resultado, {"ejemplo": {"poliza": {"numero": "", "coberturas": [{"nombre": ""}]}}, "modelo": "gpt-6-luna"})
        cuerpo = self.respuestas()[0]
        self.assertNotIn("text", cuerpo)
        self.assertEqual(cuerpo["input"][0]["content"][0]["type"], "input_image")
        self.assertEqual(self.registro.llamadas[-1]["operacion"], "estructura")

    def test_respuesta_cortada_por_max_output_tokens_no_se_usa_ni_se_reintenta(self) -> None:
        self.servidor.guion["gpt-6-luna"] = [("incompleta", "max_output_tokens")]
        with self.assertRaises(GeminiRequestError) as error:
            self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)
        self.assertEqual(error.exception.code, "respuesta_truncada")
        self.assertIn("OPENAI_MAX_TOKENS", str(error.exception))
        self.assertEqual(self.servidor.llamadas_respuestas(), ["gpt-6-luna"])

    def test_filtro_de_contenido_y_negativa_no_se_usan(self) -> None:
        for paso in (("incompleta", "content_filter"), ("negativa",)):
            with self.subTest(paso=paso):
                self.servidor.guion["gpt-6-luna"] = [paso]
                with self.assertRaises(GeminiRequestError) as error:
                    self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", forzar=True, tipo=TIPO)
                self.assertEqual(error.exception.code, "respuesta_incompleta")

    def test_la_cache_distingue_proveedor(self) -> None:
        self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)
        self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)
        self.assertEqual(len(self.respuestas()), 1)
        self.assertTrue(all(clave.startswith("gen:openai:") for clave in self.ajustes._cache))


class ErroresTests(_Base):
    def setUp(self) -> None:
        super().setUp()
        self.guardar_openai("gpt-6-luna", ["gpt-6.2-sol"])

    def extraer(self) -> dict:
        return self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)

    def test_401_es_llave_invalida_sin_reintentos_con_aviso_y_evento(self) -> None:
        self.servidor.guion["gpt-6-luna"] = [401]
        with self.assertRaises(GeminiRequestError) as error:
            self.extraer()
        self.assertEqual(error.exception.code, "llave_invalida")
        self.assertEqual(self.servidor.llamadas_respuestas(), ["gpt-6-luna"])
        estado = self.ajustes.status()
        self.assertEqual((estado["proveedor"], estado["estado"]), ("openai", "llave_invalida"))
        self.assertEqual(self.eventos[-1][0], "ia_llave_invalida")
        self.assertNotIn(LLAVE_FALSA, json.dumps(self.eventos, ensure_ascii=False))
        self.assertEqual(self.registro.llamadas[-1]["estado_http"], 401)

    def test_403_region_no_marca_la_llave_ni_pasa_al_respaldo(self) -> None:
        self.servidor.guion["gpt-6-luna"] = [403]
        with self.assertRaises(GeminiRequestError) as error:
            self.extraer()
        self.assertEqual(error.exception.code, "region_no_soportada")
        self.assertIn("país o región", str(error.exception))
        self.assertEqual(self.servidor.llamadas_respuestas(), ["gpt-6-luna"])
        self.assertEqual(self.ajustes.status()["estado"], "sin_probar", "la llave no se marca como inválida")
        self.assertFalse(any(evento[0] == "ia_llave_invalida" for evento in self.eventos))

    def test_404_descarta_el_modelo_y_usa_el_respaldo(self) -> None:
        self.servidor.guion["gpt-6-luna"] = [404]
        self.assertEqual(self.extraer()["model"], "gpt-6.2-sol")
        self.assertIn("gpt-6-luna", modelos_descartados("openai"))
        self.assertNotIn("gpt-6-luna", modelos_descartados("anthropic"))

    def test_429_por_velocidad_se_reintenta_con_espera_y_luego_el_respaldo(self) -> None:
        esperas: list[float] = []
        with patch.object(modulo_gemini, "_dormir", esperas.append):
            self.servidor.guion["gpt-6-luna"] = [429]
            resultado = self.extraer()
        self.assertEqual(resultado["model"], "gpt-6.2-sol")
        self.assertEqual(esperas, [1.0, 3.0, 8.0])
        self.assertEqual(self.servidor.llamadas_respuestas(), ["gpt-6-luna"] * 4 + ["gpt-6.2-sol"])
        self.assertEqual([ll["codigo"] for ll in self.registro.llamadas[:4]], ["quota"] * 4)

    def test_429_por_saldo_no_se_reintenta_ni_pasa_al_respaldo(self) -> None:
        for codigo in ("insufficient_quota", "credit_balance_exhausted", "project_spend_limit_exceeded"):
            with self.subTest(codigo=codigo):
                self.servidor.cuerpos.clear()
                self.servidor.peticiones.clear()
                self.servidor.guion["gpt-6-luna"] = [(429, codigo)]
                with self.assertRaises(GeminiRequestError) as error:
                    self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", forzar=True, tipo=TIPO)
                self.assertEqual(error.exception.code, "facturacion")
                self.assertFalse(error.exception.retryable)
                self.assertIn("facturación", str(error.exception))
                self.assertEqual(self.servidor.llamadas_respuestas(), ["gpt-6-luna"])

    def test_503_que_se_recupera_usa_el_mismo_modelo(self) -> None:
        self.servidor.guion["gpt-6-luna"] = [503, 200]
        self.assertEqual(self.extraer()["model"], "gpt-6-luna")
        self.assertEqual(self.servidor.llamadas_respuestas(), ["gpt-6-luna", "gpt-6-luna"])
        self.assertEqual(self.registro.llamadas[0]["codigo"], "unavailable")

    def test_400_parametro_rechazado_no_se_reintenta(self) -> None:
        self.servidor.guion["gpt-6-luna"] = [400]
        self.servidor.guion["gpt-6.2-sol"] = [400]
        with self.assertRaises(GeminiRequestError) as error:
            self.extraer()
        self.assertEqual(error.exception.code, "parametros_no_soportados")
        self.assertIn("parameter not supported", str(error.exception))


class PruebaAlElegirTests(_Base):
    def test_prueba_correcta_usa_salida_json_strict(self) -> None:
        r = self.ajustes.probar(OTRA_FALSA, "gpt-6-luna", proveedor="openai")
        self.assertTrue(r["ok"], r)
        [cuerpo] = self.respuestas()
        self.assertEqual(cuerpo["text"]["format"]["strict"], True)
        self.assertNotIn("temperature", cuerpo)

    def test_motivos_claros(self) -> None:
        casos = {
            401: ("llave_invalida", "La llave que escribiste no es válida"),
            403: ("region_no_soportada", "país o región"),
            404: ("model_unavailable", "no está disponible"),
            400: ("parametros_no_soportados", "rechazó un parámetro"),
            503: ("unavailable", "saturado"),
        }
        for estado, (codigo, texto) in casos.items():
            with self.subTest(estado=estado):
                self.servidor.guion["gpt-6-luna"] = [estado]
                r = self.ajustes.probar(OTRA_FALSA, "gpt-6-luna", proveedor="openai")
                self.assertEqual((r["ok"], r["codigo"]), (False, codigo))
                self.assertIn(texto, r["mensaje"])
                self.assertNotIn(OTRA_FALSA, r["mensaje"])


class EtiquetaSinVerificarTests(_Base):
    def test_sin_verificar_hasta_una_prueba_correcta_contra_la_api_real(self) -> None:
        self.guardar_openai()
        self.assertFalse(self.ajustes.status()["verificado"])
        self.assertTrue(self.ajustes.probar(None, "gpt-6-luna", proveedor="openai")["ok"])
        self.assertFalse(self.ajustes.status()["verificado"], "el servidor simulado no cuenta como llave real")
        with patch.object(openai_ia, "URL_OFICIAL", self.servidor.url):
            self.assertTrue(self.ajustes.probar(None, "gpt-6-luna", proveedor="openai")["ok"])
        estado = self.ajustes.status()
        self.assertTrue(estado["verificado"])
        self.assertEqual({p["id"]: p["verificado"] for p in estado["proveedores"]}, {"gemini": True, "anthropic": False, "openai": True})


class UnSoloActivoTests(_Base):
    def test_guardar_openai_lo_activa_y_los_demas_quedan_guardados_pero_inactivos(self) -> None:
        self.ajustes.save("AIzaClaveGemini-1234567890", "gemini-3.5-flash-lite", [], proveedor="gemini")
        estado = self.guardar_openai()
        self.assertEqual((estado["proveedor"], estado["activo"], estado["model"], estado["maskedKey"]), ("openai", True, "gpt-6-luna", "....abcd"))
        self.assertEqual({p["id"]: p["activo"] for p in estado["proveedores"]}, {"gemini": False, "anthropic": False, "openai": True})
        self.ajustes.save(None, "gemini-3.5-flash-lite", proveedor="gemini")
        self.assertEqual(self.ajustes.proveedor_activo(), "gemini")
        self.assertEqual(self.ajustes.status("openai")["model"], "gpt-6-luna", "la configuración de OpenAI se conserva")

    def test_la_key_de_openai_se_guarda_cifrada(self) -> None:
        self.guardar_openai()
        archivo = self.raiz / "ia_openai.json"
        self.assertNotIn(LLAVE_FALSA, archivo.read_text(encoding="utf-8"))
        guardado = json.loads(archivo.read_text(encoding="utf-8"))
        self.assertTrue(guardado["apiKeyCifrada"])
        self.assertTrue(guardado["activo"])
        self.assertEqual(self.ajustes._read("openai")["apiKey"], LLAVE_FALSA)

    def test_en_la_base_un_renglon_cifrado(self) -> None:
        from sqlalchemy.orm import sessionmaker

        from backend.app.db import Base, IaProveedor, crear_motor
        from backend.app.repos.ia import ProveedoresIaDb

        motor = crear_motor("sqlite://")
        Base.metadata.create_all(motor)
        try:
            ajustes = GeminiSettings(self.raiz / "no-se-usa.json", almacen=ProveedoresIaDb(sessionmaker(motor)))
            ajustes.save(LLAVE_FALSA, "gpt-6-luna", ["gpt-6.2-sol"], proveedor="openai")
            with sessionmaker(motor).begin() as sesion:
                [fila] = sesion.query(IaProveedor).all()
                self.assertEqual((fila.proveedor, fila.activo, fila.modelo, fila.respaldos), ("openai", True, "gpt-6-luna", ["gpt-6.2-sol"]))
                self.assertTrue(fila.api_key_cifrada)
                self.assertNotIn(LLAVE_FALSA, fila.api_key_cifrada)
            self.assertEqual(ajustes.status()["proveedor"], "openai")
        finally:
            motor.dispose()


class LogsTests(_Base):
    def test_los_logs_no_llevan_la_llave_ni_el_contenido(self) -> None:
        self.guardar_openai("gpt-6-luna", ["gpt-6.2-sol"])
        self.servidor.guion["gpt-6-luna"] = [401]
        with self.assertLogs("nexora", level=logging.DEBUG) as capturado:
            self.ajustes.probar(None, "gpt-6-luna", proveedor="openai")
            self.servidor.guion["gpt-6-luna"] = [200]
            self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)
        texto = "\n".join(capturado.output)
        for secreto in (LLAVE_FALSA, "TEXTO-SECRETO-DEL-PDF", base64.b64encode(PDF).decode("ascii"), "Seguros Prueba"):
            self.assertNotIn(secreto, texto)
        self.assertIn("request_id=req_falso_0001", texto)

    def test_una_llave_dentro_de_un_mensaje_de_error_se_tapa(self) -> None:
        self.assertEqual(modulo_gemini._sin_clave(f"Incorrect API key provided: {LLAVE_FALSA}."), "Incorrect API key provided: sk-***.")


class ApiTests(_Base):
    def setUp(self) -> None:
        super().setUp()
        self.parche = patch.object(main, "gemini", self.ajustes)
        self.parche.start()
        self.api = TestClient(main.app)

    def tearDown(self) -> None:
        self.parche.stop()
        super().tearDown()

    def test_flujo_de_configuracion_de_ia_con_openai(self) -> None:
        r = self.api.post("/api/gemini/modelos/buscar", json={"proveedor": "openai", "apiKey": LLAVE_FALSA})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(len(r.json()["modelos"]), 3)
        r = self.api.post("/api/gemini/probar", json={"proveedor": "openai", "apiKey": LLAVE_FALSA, "model": "gpt-6-luna"})
        self.assertTrue(r.json()["ok"], r.text)
        r = self.api.post("/api/gemini/config", json={"proveedor": "openai", "apiKey": LLAVE_FALSA, "model": "gpt-6-luna", "respaldos": ["gpt-6.2-sol"]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn(LLAVE_FALSA, r.text)
        self.assertEqual((r.json()["proveedor"], r.json()["verificado"], r.json()["respaldos"]), ("openai", False, ["gpt-6.2-sol"]))
        self.assertEqual(self.api.get("/api/gemini/status").json()["proveedor"], "openai")

    def test_cargar_imagen_con_region_no_soportada(self) -> None:
        self.guardar_openai()
        self.servidor.guion["gpt-6-luna"] = [403]
        r = self.api.post("/api/conectores/estructura-desde-imagen", files={"imagen": ("captura.png", PNG, "image/png")})
        self.assertEqual(r.status_code, 502, r.text)
        self.assertEqual(r.json()["detail"]["code"], "region_no_soportada")
        self.assertIn("región no soportada", r.json()["detail"]["message"])


if __name__ == "__main__":
    unittest.main()
