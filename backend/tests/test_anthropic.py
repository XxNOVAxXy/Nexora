"""Proveedor «Claude (Anthropic)» por HTTP directo (httpx), probado contra un servidor SIMULADO (``anthropic_falso``).

Cubre: «Buscar modelos» (paginación, solo activos con imagen y PDF), prueba al elegir, extracción de texto (cuerpo del
correo), imagen y PDF con salida JSON, «Cargar imagen», 401 (llave inválida), 404 (modelo no disponible → respaldo),
529/503 (reintentos con espera y respaldo), 400 (parámetro rechazado y versión de API no aceptada), la etiqueta «Sin
verificar con una llave real», un solo proveedor activo, la llave cifrada, el registro de llamadas y que los logs no
lleven la llave ni el contenido. Nada de esto contacta a Anthropic.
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

from backend.app import anthropic_ia, main
from backend.app import gemini as modulo_gemini
from backend.app.cuerpo_html import construir
from backend.app.gemini import GeminiRequestError, GeminiSettings, configurar_eventos, configurar_registro, modelos_descartados, rehabilitar_modelo
from backend.tests.anthropic_falso import ServidorAnthropicFalso, modelo

CLAVE = "sk-ant-api03-ClaveDePrueba-1234567890abcdef"
OTRA = "sk-ant-api03-OtraClave-0987654321zyxw"
PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\nTEXTO-SECRETO-DEL-PDF\n%%EOF"
PNG = bytes.fromhex("89504e470d0a1a0a") + b"\x00\x00\x00\rIHDR-imagen-de-prueba"
GENERICO = json.dumps({"aseguradora": "Seguros Prueba", "datos": [{"nombre": "Póliza", "valor": "P-123"}], "filas": [], "campos_solicitados": [], "notas": []})
TIPO = {"codigo": "POL", "nombre": "Póliza", "seccion": ""}
MODELOS = [
    modelo("claude-opus-5-5", "Claude Opus 5.5"),
    modelo("claude-sonnet-5-5", "Claude Sonnet 5.5"),
    modelo("claude-viejo", lifecycle="deprecated"),
    modelo("claude-sin-pdf", pdf=False),
    modelo("claude-sin-imagen", imagen=False),
    {**modelo("claude-sin-capacidades"), "capabilities": None},
    modelo("claude-haiku-5-5", "Claude Haiku 5.5"),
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
        self.servidor = ServidorAnthropicFalso(modelos=MODELOS, respuesta=GENERICO).__enter__()
        self.servidor.guion = {"claude-opus-5-5": [200], "claude-sonnet-5-5": [200], "claude-haiku-5-5": [200]}
        self.entorno = patch.dict(os.environ, {"ANTHROPIC_BASE_URL": self.servidor.url, "IA_ESPERAS_REINTENTO": "", "ANTHROPIC_VERSION": "",
                                               "ANTHROPIC_TEMPERATURA": ""})
        self.entorno.start()
        self.registro = _Registro()
        configurar_registro(self.registro)
        self.eventos: list[tuple] = []
        self.eventos_antes = modulo_gemini._eventos
        configurar_eventos(lambda *evento: self.eventos.append(evento))
        rehabilitar_modelo(proveedor="anthropic")

    def tearDown(self) -> None:
        rehabilitar_modelo(proveedor="anthropic")
        configurar_registro(None)
        configurar_eventos(self.eventos_antes)
        self.entorno.stop()
        self.servidor.__exit__()
        self.directorio.cleanup()

    def guardar_claude(self, modelo_id: str = "claude-opus-5-5", respaldos: list[str] | None = None) -> dict:
        return self.ajustes.save(CLAVE, modelo_id, respaldos if respaldos is not None else [], proveedor="anthropic")

    def mensajes(self) -> list[dict]:
        return [cuerpo for cuerpo in self.servidor.cuerpos if "messages" in cuerpo]


class ListadoTests(_Base):
    def test_buscar_modelos_pagina_y_deja_solo_los_activos_con_imagen_y_pdf(self) -> None:
        r = self.ajustes.buscar_modelos(OTRA, proveedor="anthropic")
        self.assertEqual(r["proveedor"], "anthropic")
        self.assertEqual([m["id"] for m in r["modelos"]], ["claude-haiku-5-5", "claude-opus-5-5", "claude-sonnet-5-5"])
        self.assertEqual(r["modelos"][1]["nombre"], "Claude Opus 5.5")
        gets = [p for p in self.servidor.peticiones if p[0] == "GET"]
        self.assertEqual(len(gets), 4, "7 modelos en páginas de 2: se siguen after_id/has_more")
        self.assertTrue(all(p[1] == "/v1/models" and p[2] == OTRA and p[3] == "2026-10-21" for p in gets))
        self.assertEqual(self.ajustes._cargar("anthropic"), None, "buscar no guarda nada")
        self.assertEqual(self.registro.llamadas[-1]["proveedor"], "anthropic")

    def test_lista_con_llave_invalida_da_el_motivo(self) -> None:
        self.servidor.estado_lista = 401
        with self.assertRaises(GeminiRequestError) as error:
            self.ajustes.buscar_modelos(OTRA, proveedor="anthropic")
        self.assertEqual(error.exception.code, "llave_invalida")
        self.assertIn("La llave que escribiste no es válida", str(error.exception))
        self.assertNotIn(OTRA, str(error.exception))


class ExtraccionTests(_Base):
    def setUp(self) -> None:
        super().setUp()
        self.guardar_claude()

    def test_pdf_va_como_bloque_document_base64_con_salida_json_y_sin_temperature(self) -> None:
        resultado = self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)
        self.assertEqual(resultado["model"], "claude-opus-5-5")
        self.assertIn("Seguros Prueba", json.dumps(resultado, ensure_ascii=False))
        [cuerpo] = self.mensajes()
        documento, texto = cuerpo["messages"][0]["content"]
        self.assertEqual(documento, {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                                    "data": base64.b64encode(PDF).decode("ascii")}})
        self.assertEqual(texto["type"], "text")
        formato = cuerpo["output_config"]["format"]
        self.assertEqual(formato["type"], "json_schema")
        self.assertFalse(formato["schema"]["additionalProperties"])
        self.assertTrue(all(defn.get("additionalProperties") is False for defn in formato["schema"]["$defs"].values()))
        self.assertNotIn("temperature", cuerpo, "2026-10-21 no acepta temperature: por omisión no se manda")
        self.assertEqual(cuerpo["max_tokens"], 16000)
        self.assertEqual(self.servidor.peticiones[-1][2:], (CLAVE, "2026-10-21"))
        self.assertEqual(self.registro.llamadas[-1], {"proveedor": "anthropic", "modelo": "claude-opus-5-5", "operacion": "extraccion", "intento": 1,
                                                      "milisegundos": self.registro.llamadas[-1]["milisegundos"], "resultado": "ok", "codigo": None,
                                                      "estado_http": None, "detalle": {"entrada": 321, "salida": 12}})

    def test_imagen_va_como_bloque_image(self) -> None:
        self.ajustes.extract_document(PNG, "image/png", "foto.png", tipo=TIPO)
        bloque = self.mensajes()[0]["messages"][0]["content"][0]
        self.assertEqual(bloque, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(PNG).decode("ascii")}})

    def test_texto_del_correo_va_como_bloque_de_texto(self) -> None:
        cuerpo_correo = construir("<p>Aviso de siniestro. Póliza P-123 de Seguros Prueba, inciso 1, asegurado Juan Pérez, fecha del siniestro 01/12/2026.</p>", encabezado={"De": "aviso@seguros.test", "Asunto": "Aviso"})
        self.assertIsNotNone(cuerpo_correo)
        self.ajustes.extract_document(cuerpo_correo, "text/html", "cuerpo.html", tipo={**TIPO, "solo_texto": True})
        bloques = self.mensajes()[0]["messages"][0]["content"]
        self.assertEqual([b["type"] for b in bloques], ["text", "text"])
        self.assertIn("P-123", bloques[0]["text"])

    def test_cargar_imagen_usa_claude_sin_esquema_y_devuelve_la_estructura(self) -> None:
        self.servidor.respuesta = '{"poliza": {"numero": "123", "coberturas": [{"nombre": "x"}]}}'
        resultado = self.ajustes.estructura_desde_imagen(PNG, "image/png")
        self.assertEqual(resultado, {"ejemplo": {"poliza": {"numero": "", "coberturas": [{"nombre": ""}]}}, "modelo": "claude-opus-5-5"})
        cuerpo = self.mensajes()[0]
        self.assertNotIn("output_config", cuerpo)
        self.assertEqual(cuerpo["messages"][0]["content"][0]["type"], "image")
        self.assertEqual(self.registro.llamadas[-1]["operacion"], "estructura")

    def test_respuesta_cortada_por_max_tokens_no_se_usa(self) -> None:
        self.servidor.guion["claude-opus-5-5"] = [("stop", "max_tokens")]
        with self.assertRaises(GeminiRequestError) as error:
            self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)
        self.assertEqual(error.exception.code, "respuesta_truncada")

    def test_la_cache_distingue_proveedor(self) -> None:
        self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)
        self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)
        self.assertEqual(len(self.mensajes()), 1, "el mismo documento con el mismo proveedor y modelo sale de la caché")
        self.assertTrue(all(clave.startswith("gen:anthropic:") for clave in self.ajustes._cache))


class ErroresTests(_Base):
    def setUp(self) -> None:
        super().setUp()
        self.guardar_claude("claude-opus-5-5", ["claude-sonnet-5-5"])

    def extraer(self) -> dict:
        return self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)

    def test_401_es_llave_invalida_sin_reintentos_con_aviso_y_evento(self) -> None:
        self.servidor.guion["claude-opus-5-5"] = [401]
        with self.assertRaises(GeminiRequestError) as error:
            self.extraer()
        self.assertEqual(error.exception.code, "llave_invalida")
        self.assertEqual(self.servidor.llamadas_mensajes(), ["claude-opus-5-5"], "401 no se reintenta ni pasa al respaldo")
        estado = self.ajustes.status()
        self.assertEqual((estado["proveedor"], estado["estado"]), ("anthropic", "llave_invalida"))
        self.assertEqual(self.eventos[-1][0], "ia_llave_invalida")
        self.assertEqual(self.eventos[-1][2]["proveedor"], "anthropic")
        self.assertNotIn(CLAVE, json.dumps(self.eventos, ensure_ascii=False))
        self.assertEqual(self.registro.llamadas[-1]["estado_http"], 401)

    def test_404_descarta_el_modelo_y_usa_el_respaldo(self) -> None:
        self.servidor.guion["claude-opus-5-5"] = [404]
        resultado = self.extraer()
        self.assertEqual(resultado["model"], "claude-sonnet-5-5")
        self.assertIn("claude-opus-5-5", modelos_descartados("anthropic"))
        self.assertNotIn("claude-opus-5-5", modelos_descartados("gemini"))

    def test_529_se_reintenta_con_espera_creciente_y_luego_el_respaldo(self) -> None:
        esperas: list[float] = []
        with patch.object(modulo_gemini, "_dormir", esperas.append):
            self.servidor.guion["claude-opus-5-5"] = [529]
            resultado = self.extraer()
        self.assertEqual(resultado["model"], "claude-sonnet-5-5")
        self.assertEqual(esperas, [1.0, 3.0, 8.0])
        self.assertEqual(self.servidor.llamadas_mensajes(), ["claude-opus-5-5"] * 4 + ["claude-sonnet-5-5"])
        self.assertEqual([ll["codigo"] for ll in self.registro.llamadas[:4]], ["unavailable"] * 4)
        self.assertEqual(self.registro.llamadas[0]["estado_http"], 529)

    def test_503_que_se_recupera_usa_el_mismo_modelo(self) -> None:
        self.servidor.guion["claude-opus-5-5"] = [503, 200]
        self.assertEqual(self.extraer()["model"], "claude-opus-5-5")
        self.assertEqual(self.servidor.llamadas_mensajes(), ["claude-opus-5-5", "claude-opus-5-5"])

    def test_400_parametro_rechazado_no_se_reintenta(self) -> None:
        self.servidor.guion["claude-opus-5-5"] = [400]
        self.servidor.guion["claude-sonnet-5-5"] = [400]
        with self.assertRaises(GeminiRequestError) as error:
            self.extraer()
        self.assertEqual(error.exception.code, "parametros_no_soportados")
        self.assertIn("invalid parameter", str(error.exception))


class PruebaAlElegirTests(_Base):
    def test_prueba_correcta_usa_los_mismos_parametros_que_la_extraccion(self) -> None:
        r = self.ajustes.probar(OTRA, "claude-opus-5-5", proveedor="anthropic")
        self.assertTrue(r["ok"], r)
        [cuerpo] = self.mensajes()
        self.assertEqual(cuerpo["output_config"]["format"]["type"], "json_schema")
        self.assertNotIn("temperature", cuerpo)

    def test_motivos_claros(self) -> None:
        casos = {
            401: ("llave_invalida", "La llave que escribiste no es válida"),
            404: ("model_unavailable", "no está disponible"),
            400: ("parametros_no_soportados", "rechazó un parámetro"),
            529: ("unavailable", "saturado"),
        }
        for estado, (codigo, texto) in casos.items():
            with self.subTest(estado=estado):
                self.servidor.guion["claude-opus-5-5"] = [estado]
                r = self.ajustes.probar(OTRA, "claude-opus-5-5", proveedor="anthropic")
                self.assertEqual((r["ok"], r["codigo"]), (False, codigo))
                self.assertIn(texto, r["mensaje"])
                self.assertNotIn(OTRA, r["mensaje"])

    def test_version_de_api_no_aceptada(self) -> None:
        with patch.dict(os.environ, {"ANTHROPIC_VERSION": "2099-01-01"}):
            r = self.ajustes.probar(OTRA, "claude-opus-5-5", proveedor="anthropic")
        self.assertEqual(r["codigo"], "version_api")
        self.assertIn("2099-01-01", r["mensaje"])
        self.assertEqual(self.servidor.peticiones[-1][3], "2099-01-01")

    def test_temperature_configurada_con_la_version_nueva_es_parametro_rechazado(self) -> None:
        with patch.dict(os.environ, {"ANTHROPIC_TEMPERATURA": "0"}):
            r = self.ajustes.probar(OTRA, "claude-opus-5-5", proveedor="anthropic")
        self.assertEqual(r["codigo"], "parametros_no_soportados")
        self.assertIn("temperature", r["mensaje"])

    def test_temperature_con_la_version_2023_06_01_si_se_manda(self) -> None:
        with patch.dict(os.environ, {"ANTHROPIC_TEMPERATURA": "0", "ANTHROPIC_VERSION": "2023-06-01"}):
            r = self.ajustes.probar(OTRA, "claude-opus-5-5", proveedor="anthropic")
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.mensajes()[-1]["temperature"], 0.0)
        self.assertEqual(self.servidor.peticiones[-1][3], "2023-06-01")


class EtiquetaSinVerificarTests(_Base):
    def test_sin_verificar_hasta_una_prueba_correcta_contra_la_api_real(self) -> None:
        self.guardar_claude()
        self.assertFalse(self.ajustes.status()["verificado"])
        self.assertTrue(self.ajustes.probar(None, "claude-opus-5-5", proveedor="anthropic")["ok"])
        self.assertFalse(self.ajustes.status()["verificado"], "el servidor simulado no cuenta como llave real")
        self.servidor.guion["claude-opus-5-5"] = [401]
        with patch.object(anthropic_ia, "URL_OFICIAL", self.servidor.url):
            self.assertFalse(self.ajustes.probar(None, "claude-opus-5-5", proveedor="anthropic")["ok"])
            self.assertFalse(self.ajustes.status()["verificado"], "una prueba fallida no la quita")
            self.servidor.guion["claude-opus-5-5"] = [200]
            self.assertTrue(self.ajustes.probar(None, "claude-opus-5-5", proveedor="anthropic")["ok"])
        estado = self.ajustes.status()
        self.assertTrue(estado["verificado"])
        self.assertEqual({p["id"]: p["verificado"] for p in estado["proveedores"]}, {"gemini": True, "anthropic": True, "openai": False})
        self.servidor.guion["claude-opus-5-5"] = [401]
        self.ajustes.probar(None, "claude-opus-5-5", proveedor="anthropic")
        self.assertTrue(self.ajustes.status()["verificado"], "ya verificado, no vuelve la etiqueta")


class UnSoloActivoTests(_Base):
    def test_guardar_claude_lo_activa_y_gemini_queda_guardado_pero_inactivo(self) -> None:
        self.ajustes.save("AIzaClaveGemini-1234567890", "gemini-3.5-flash-lite", [], proveedor="gemini")
        self.assertEqual(self.ajustes.proveedor_activo(), "gemini")
        estado = self.guardar_claude()
        self.assertEqual((estado["proveedor"], estado["activo"], estado["model"], estado["maskedKey"]), ("anthropic", True, "claude-opus-5-5", "....cdef"))
        self.assertEqual({p["id"]: p["activo"] for p in estado["proveedores"]}, {"gemini": False, "anthropic": True, "openai": False})
        gemini = self.ajustes.status("gemini")
        self.assertEqual((gemini["activo"], gemini["model"], gemini["configured"]), (False, "gemini-3.5-flash-lite", True))
        self.ajustes.save(None, "gemini-3.5-flash-lite", proveedor="gemini")
        self.assertEqual(self.ajustes.proveedor_activo(), "gemini")
        self.assertEqual(self.ajustes.status("anthropic")["model"], "claude-opus-5-5", "la configuración de Claude se conserva")

    def test_la_key_de_claude_se_guarda_cifrada(self) -> None:
        self.guardar_claude()
        archivo = self.raiz / "ia_anthropic.json"
        guardado = json.loads(archivo.read_text(encoding="utf-8"))
        self.assertNotIn(CLAVE, archivo.read_text(encoding="utf-8"))
        self.assertTrue(guardado["apiKeyCifrada"])
        self.assertTrue(guardado["activo"])
        self.assertEqual(self.ajustes._read("anthropic")["apiKey"], CLAVE)

    def test_el_documento_en_curso_conserva_el_proveedor_fijado(self) -> None:
        self.ajustes.save("AIzaClaveGemini-1234567890", "gemini-3.5-flash-lite", [], proveedor="gemini")
        with self.ajustes.fijar() as foto:
            self.guardar_claude()
            self.assertEqual(foto["proveedor"], "gemini")
            self.assertEqual(self.ajustes._vigente()["proveedor"], "gemini")
        self.assertEqual(self.ajustes._vigente()["proveedor"], "anthropic")


class BaseDeDatosTests(_Base):
    def test_un_renglon_por_proveedor_uno_solo_activo_y_las_notas_no_cambian_el_activo(self) -> None:
        from sqlalchemy.orm import sessionmaker

        from backend.app.db import Base, IaProveedor, crear_motor
        from backend.app.repos.ia import ProveedoresIaDb

        motor = crear_motor("sqlite://")
        Base.metadata.create_all(motor)
        try:
            repo = ProveedoresIaDb(sessionmaker(motor))
            ajustes = GeminiSettings(self.raiz / "no-se-usa.json", almacen=repo)
            ajustes.save("AIzaClaveGemini-1234567890", "gemini-3.5-flash-lite", [], proveedor="gemini")
            ajustes.save(CLAVE, "claude-opus-5-5", ["claude-sonnet-5-5"], proveedor="anthropic")
            # Una nota sobre el proveedor inactivo (p. ej. la prueba de su key) no lo vuelve activo.
            ajustes.marcar_llave_invalida("AIzaClaveGemini-1234567890", "401", proveedor="gemini")
            with repo.sesiones.begin() as sesion:
                filas = {f.proveedor: (f.activo, f.modelo, f.respaldos, f.estado, CLAVE in (f.api_key_cifrada or ""))
                         for f in sesion.query(IaProveedor).all()}
            self.assertEqual(filas, {"gemini": (False, "gemini-3.5-flash-lite", [], "llave_invalida", False),
                                     "anthropic": (True, "claude-opus-5-5", ["claude-sonnet-5-5"], "sin_probar", False)})
            self.assertEqual(ajustes.status()["proveedor"], "anthropic")
            self.assertFalse((self.raiz / "no-se-usa.json").exists())
        finally:
            motor.dispose()


class LogsTests(_Base):
    def test_los_logs_no_llevan_la_llave_ni_el_contenido(self) -> None:
        self.guardar_claude("claude-opus-5-5", ["claude-sonnet-5-5"])
        self.servidor.guion["claude-opus-5-5"] = [401]
        with self.assertLogs("nexora", level=logging.DEBUG) as capturado:
            self.ajustes.probar(None, "claude-opus-5-5", proveedor="anthropic")
            self.servidor.guion["claude-opus-5-5"] = [200]
            self.ajustes.extract_document(PDF, "application/pdf", "poliza.pdf", tipo=TIPO)
        texto = "\n".join(capturado.output)
        for secreto in (CLAVE, "TEXTO-SECRETO-DEL-PDF", base64.b64encode(PDF).decode("ascii"), "Seguros Prueba"):
            self.assertNotIn(secreto, texto)


class ApiTests(_Base):
    def setUp(self) -> None:
        super().setUp()
        self.parche = patch.object(main, "gemini", self.ajustes)
        self.parche.start()
        self.api = TestClient(main.app)

    def tearDown(self) -> None:
        self.parche.stop()
        super().tearDown()

    def test_flujo_de_configuracion_de_ia_con_claude(self) -> None:
        r = self.api.post("/api/gemini/modelos/buscar", json={"proveedor": "anthropic", "apiKey": CLAVE})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(len(r.json()["modelos"]), 3)
        r = self.api.post("/api/gemini/probar", json={"proveedor": "anthropic", "apiKey": CLAVE, "model": "claude-opus-5-5"})
        self.assertTrue(r.json()["ok"], r.text)
        r = self.api.post("/api/gemini/config", json={"proveedor": "anthropic", "apiKey": CLAVE, "model": "claude-opus-5-5", "respaldos": []})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn(CLAVE, r.text)
        self.assertEqual((r.json()["proveedor"], r.json()["verificado"]), ("anthropic", False))
        self.assertTrue(r.json()["pruebas"]["claude-opus-5-5"]["ok"], "la prueba hecha antes de guardar queda con la key")
        self.assertEqual(self.api.get("/api/gemini/status").json()["proveedor"], "anthropic")
        self.assertEqual(self.api.get("/api/gemini/status", params={"proveedor": "gemini"}).json()["proveedor"], "gemini")
        self.assertEqual(self.api.get("/api/gemini/status", params={"proveedor": "mistral"}).status_code, 422)

    def test_cargar_imagen_con_claude_y_motivo_de_version(self) -> None:
        self.guardar_claude()
        with patch.dict(os.environ, {"ANTHROPIC_VERSION": "2099-01-01"}):
            r = self.api.post("/api/conectores/estructura-desde-imagen", files={"imagen": ("captura.png", PNG, "image/png")})
        self.assertEqual(r.status_code, 502, r.text)
        self.assertEqual(r.json()["detail"]["code"], "version_api")
        self.assertIn("versión de API no aceptada", r.json()["detail"]["message"])


if __name__ == "__main__":
    unittest.main()
