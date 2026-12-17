"""Punto 4: Configuración de IA con proveedor, API key, «Buscar modelos» (models.list filtrado por generateContent),
llamada mínima de prueba al elegir (estado y latencia guardados) y hasta 2 modelos de respaldo. Gemini SIMULADO."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.gemini import GeminiRequestError, GeminiSettings, descartar_modelo, rehabilitar_modelo
from backend.tests.gemini_falso import ServidorGeminiFalso

CLAVE = "AIzaClaveGuardada-1234567890"
OTRA = "AIzaClaveEscrita-0987654321"
MODELOS = [
    {"id": "gemini-3.5-flash-lite", "nombre": "Gemini 3.5 Flash Lite"},
    {"id": "gemini-3.8-flash", "nombre": "Gemini 3.8 Flash"},
    {"id": "gemini-2.5-flash-lite"},
    {"id": "text-embedding-004", "acciones": ["embedContent"]},
    {"id": "gemini-2.5-flash-preview-tts"},
    {"id": "gemini-2.5-flash-image"},
]
PDF = b"%PDF-1.4\nfalso\n%%EOF"
CLASIFICACION = '{"codigo": "EC", "confianza": 0.9, "aseguradora": "", "motivo": ""}'


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.directorio = tempfile.TemporaryDirectory()
        self.ajustes = GeminiSettings(Path(self.directorio.name) / "gemini.json")
        self.parche = patch.object(main, "gemini", self.ajustes)
        self.parche.start()
        self.servidor = ServidorGeminiFalso(modelos=MODELOS, respuesta=CLASIFICACION).__enter__()
        self.servidor.guion = {"gemini-3.5-flash-lite": [200], "gemini-3.8-flash": [200]}
        self.entorno = patch.dict(os.environ, {"GEMINI_BASE_URL": self.servidor.url, "GEMINI_FALLBACK_MODELS": "del-servidor",
                                               "GOOGLE_GEMINI_API_KEY": "", "GEMINI_API_KEY": ""})
        self.entorno.start()
        rehabilitar_modelo()
        self.api = TestClient(main.app)

    def tearDown(self) -> None:
        rehabilitar_modelo()
        self.entorno.stop()
        self.servidor.__exit__()
        self.parche.stop()
        self.directorio.cleanup()

    def guardar(self, **cuerpo):
        return self.api.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "gemini-3.5-flash-lite", **cuerpo})


class BuscarModelosTests(_Base):
    def test_con_la_key_escrita_solo_los_que_generan_texto_y_sin_guardar(self) -> None:
        r = self.api.post("/api/gemini/modelos/buscar", json={"proveedor": "gemini", "apiKey": OTRA})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([m["id"] for m in r.json()["modelos"]], ["gemini-2.5-flash-lite", "gemini-3.5-flash-lite", "gemini-3.8-flash"])
        self.assertEqual(r.json()["clave"], "escrita")
        self.assertEqual(self.servidor.peticiones[-1][2], OTRA)
        self.assertNotIn(OTRA, r.text)
        self.assertFalse(self.ajustes.path.exists())

    def test_con_la_key_guardada_marca_los_descartados(self) -> None:
        self.guardar()
        descartar_modelo("gemini-2.5-flash-lite", "404 no longer available")
        modelos = self.api.post("/api/gemini/modelos/buscar", json={}).json()["modelos"]
        self.assertEqual({m["id"]: m["descartado"] for m in modelos}, {"gemini-2.5-flash-lite": True, "gemini-3.5-flash-lite": False, "gemini-3.8-flash": False})
        self.assertEqual(self.servidor.peticiones[-1][2], CLAVE)
        # Con otra key escrita, los descartes de la guardada no aplican.
        otros = self.api.post("/api/gemini/modelos/buscar", json={"apiKey": OTRA}).json()["modelos"]
        self.assertFalse(any(m["descartado"] for m in otros))

    def test_llave_invalida_responde_el_motivo(self) -> None:
        self.servidor.estado_lista = 401
        r = self.api.post("/api/gemini/modelos/buscar", json={"apiKey": OTRA})
        self.assertNotEqual(r.status_code, 200)
        self.assertEqual(r.json()["detail"]["code"], "llave_invalida")
        self.assertNotIn(OTRA, r.text)

    def test_sin_key_y_proveedor_desconocido_dan_422(self) -> None:
        self.assertEqual(self.api.post("/api/gemini/modelos/buscar", json={}).status_code, 422)
        self.assertEqual(self.api.post("/api/gemini/modelos/buscar", json={"proveedor": "mistral", "apiKey": OTRA}).status_code, 422)
        self.assertEqual(self.guardar(proveedor="mistral").status_code, 422)


class PruebaAlElegirTests(_Base):
    def test_con_la_key_guardada_se_guarda_estado_y_latencia(self) -> None:
        self.guardar()
        self.servidor.guion["gemini-2.5-flash-lite"] = [404]
        self.assertTrue(self.api.post("/api/gemini/probar", json={"model": "gemini-3.8-flash"}).json()["ok"])
        self.assertFalse(self.api.post("/api/gemini/probar", json={"model": "gemini-2.5-flash-lite"}).json()["ok"])
        pruebas = self.api.get("/api/gemini/status").json()["pruebas"]
        self.assertTrue(pruebas["gemini-3.8-flash"]["ok"])
        self.assertIsInstance(pruebas["gemini-3.8-flash"]["latencia_ms"], int)
        self.assertEqual((pruebas["gemini-2.5-flash-lite"]["ok"], pruebas["gemini-2.5-flash-lite"]["codigo"]), (False, "model_unavailable"))
        self.assertNotIn(CLAVE, self.ajustes.path.read_text(encoding="utf-8"))

    def test_con_una_key_escrita_se_guarda_al_guardar_esa_key(self) -> None:
        self.guardar()
        self.assertTrue(self.api.post("/api/gemini/probar", json={"apiKey": OTRA, "model": "gemini-3.8-flash"}).json()["ok"])
        # Todavía es de otra key: no se muestra con la guardada.
        self.assertNotIn("gemini-3.8-flash", self.api.get("/api/gemini/status").json()["pruebas"])
        estado = self.api.post("/api/gemini/config", json={"apiKey": OTRA, "model": "gemini-3.8-flash"}).json()
        self.assertTrue(estado["pruebas"]["gemini-3.8-flash"]["ok"])
        self.assertNotIn("huella", estado["pruebas"]["gemini-3.8-flash"])


class RespaldosTests(_Base):
    def test_hasta_dos_distintos_del_principal(self) -> None:
        self.assertEqual(self.guardar(respaldos=["a", "b", "c"]).status_code, 422)
        self.assertEqual(self.guardar(respaldos=["gemini-3.5-flash-lite"]).status_code, 422)
        estado = self.guardar(respaldos=["gemini-3.8-flash", " gemini-flash-lite-latest "]).json()
        self.assertEqual(estado["respaldos"], ["gemini-3.8-flash", "gemini-flash-lite-latest"])
        # Sin respaldos en el cuerpo se conservan los guardados.
        self.assertEqual(self.api.post("/api/gemini/config", json={"model": "gemini-3.5-flash-lite"}).json()["respaldos"], ["gemini-3.8-flash", "gemini-flash-lite-latest"])

    def test_se_usan_los_respaldos_elegidos_y_no_los_del_servidor(self) -> None:
        self.guardar(respaldos=["gemini-3.8-flash"])
        self.servidor.guion = {"gemini-3.5-flash-lite": [404], "gemini-3.8-flash": [200]}
        self.ajustes.clasificar_documento(PDF, "application/pdf", "doc.pdf", [{"codigo": "EC", "nombre": "EC"}])
        self.assertEqual(self.servidor.llamadas_generar(), ["gemini-3.5-flash-lite", "gemini-3.8-flash"])

    def test_sin_respaldos_elegidos_no_hay_respaldo(self) -> None:
        self.guardar(respaldos=[])
        self.servidor.guion = {"gemini-3.5-flash-lite": [404]}
        with self.assertRaises(GeminiRequestError):
            self.ajustes.clasificar_documento(PDF, "application/pdf", "doc.pdf", [{"codigo": "EC", "nombre": "EC"}])
        self.assertEqual(self.servidor.llamadas_generar(), ["gemini-3.5-flash-lite"])


if __name__ == "__main__":
    unittest.main()
