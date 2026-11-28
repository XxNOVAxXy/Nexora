"""Bloque 6: cambiar solo el modelo conserva la API key guardada (antes respondía 422)."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.gemini import GeminiSettings


CLAVE = "AIzaClaveDePrueba-1234567890"


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.directorio = tempfile.TemporaryDirectory()
        self.ruta = Path(self.directorio.name) / "gemini.json"
        self.parche = patch.object(main, "gemini", GeminiSettings(self.ruta))
        self.parche.start()
        # Sin archivo, GeminiSettings lee la key del entorno: se aísla para que la prueba no dependa del .env.
        self.entorno = patch.dict(os.environ, {"GOOGLE_GEMINI_API_KEY": "", "GEMINI_API_KEY": ""})
        self.entorno.start()
        self.cliente = TestClient(main.app)

    def tearDown(self) -> None:
        self.entorno.stop()
        self.parche.stop()
        self.directorio.cleanup()

    def guardado(self) -> dict[str, object]:
        return json.loads(self.ruta.read_text(encoding="utf-8"))


class CambioDeModeloTests(_Base):
    def test_cambiar_solo_el_modelo_no_da_422_y_conserva_la_key(self) -> None:
        self.assertEqual(self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "modelo-a"}).status_code, 200)
        # Así lo enviaba la interfaz antes de la corrección: apiKey vacía.
        for cuerpo in ({"apiKey": "", "model": "modelo-b"}, {"apiKey": "   ", "model": "modelo-c"}, {"apiKey": None, "model": "modelo-d"}, {"model": "modelo-e"}):
            with self.subTest(cuerpo=cuerpo):
                r = self.cliente.post("/api/gemini/config", json=cuerpo)
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual(r.json()["model"], cuerpo["model"])
                self.assertTrue(r.json()["enabled"])
                self.assertEqual(self.guardado()["apiKey"], CLAVE)

    def test_la_respuesta_nunca_expone_la_key(self) -> None:
        self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "modelo-a"})
        for r in (self.cliente.post("/api/gemini/config", json={"model": "modelo-b"}), self.cliente.get("/api/gemini/status")):
            self.assertNotIn(CLAVE, r.text)
            self.assertNotIn(CLAVE[:-4], r.text)
            self.assertEqual(r.json()["maskedKey"], f"....{CLAVE[-4:]}")

    def test_key_nueva_reemplaza_la_guardada(self) -> None:
        self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "modelo-a"})
        nueva = "AIzaOtraClaveDePrueba-0000"
        self.assertEqual(self.cliente.post("/api/gemini/config", json={"apiKey": f"  {nueva}  ", "model": "modelo-a"}).status_code, 200)
        self.assertEqual(self.guardado()["apiKey"], nueva)

    def test_key_demasiado_corta_da_422_claro_y_no_borra_la_guardada(self) -> None:
        self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "modelo-a"})
        r = self.cliente.post("/api/gemini/config", json={"apiKey": "corta", "model": "modelo-b"})
        self.assertEqual(r.status_code, 422)
        self.assertIn("demasiado corta", r.json()["detail"])
        self.assertEqual(self.guardado(), {"apiKey": CLAVE, "model": "modelo-a", "enabled": True})

    def test_sin_key_guardada_ni_enviada_da_422_controlado(self) -> None:
        r = self.cliente.post("/api/gemini/config", json={"model": "modelo-a"})
        self.assertEqual(r.status_code, 422)
        self.assertIsInstance(r.json()["detail"], str)
        self.assertFalse(self.ruta.exists())

    def test_modelo_vacio_da_422(self) -> None:
        self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "modelo-a"})
        self.assertEqual(self.cliente.post("/api/gemini/config", json={"model": "   "}).status_code, 422)
        self.assertEqual(self.guardado()["model"], "modelo-a")


class ProbarConexionTests(_Base):
    """Configuración de IA > «Probar conexión» (POST /api/gemini/probar). Nunca se contacta a Gemini real."""

    def probar(self, cuerpo: dict[str, object], *, fallo: Exception | None = None):
        llamadas: list[tuple[str, str]] = []

        def falso(api_key: str, model: str) -> None:
            llamadas.append((api_key, model))
            if fallo is not None:
                raise fallo
        with patch("backend.app.gemini._probar_sdk", falso):
            return self.cliente.post("/api/gemini/probar", json=cuerpo), llamadas

    def test_sin_key_escrita_prueba_la_guardada_y_no_guarda_nada(self) -> None:
        self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "modelo-a"})
        antes = self.guardado()
        r, llamadas = self.probar({"model": "modelo-b"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["ok"], r.json()["clave"], r.json()["modelo"]), (True, "guardada", "modelo-b"))
        self.assertIsInstance(r.json()["latencia_ms"], int)
        self.assertEqual(llamadas, [(CLAVE, "modelo-b")])
        self.assertEqual(self.guardado(), antes)
        self.assertNotIn(CLAVE, r.text)

    def test_con_key_escrita_prueba_esa_sin_guardarla(self) -> None:
        nueva = "AIzaClaveEscrita-0000000000"
        r, llamadas = self.probar({"apiKey": f"  {nueva} ", "model": "modelo-a"})
        self.assertEqual((r.status_code, r.json()["ok"], r.json()["clave"]), (200, True, "escrita"))
        self.assertEqual(llamadas, [(nueva, "modelo-a")])
        self.assertFalse(self.ruta.exists())
        self.assertNotIn(nueva, r.text)

    def test_key_invalida_responde_ok_false_con_el_motivo(self) -> None:
        from backend.app.gemini import GeminiRequestError, _traducir_error_sdk

        error = _traducir_error_sdk(Exception(f"403 PERMISSION_DENIED API key not valid: {CLAVE}"), "modelo-a")
        r, _ = self.probar({"apiKey": CLAVE, "model": "modelo-a"}, fallo=error)
        self.assertIsInstance(error, GeminiRequestError)
        self.assertEqual((r.status_code, r.json()["ok"], r.json()["codigo"]), (200, False, "authentication"))
        self.assertIn("no es valida", r.json()["mensaje"])
        self.assertNotIn(CLAVE, r.text)

    def test_errores_de_modelo_y_de_red_se_explican(self) -> None:
        from backend.app.gemini import _traducir_error_sdk

        self.assertEqual(_traducir_error_sdk(Exception("404 models/x is not found"), "x").code, "model_unavailable")
        self.assertEqual(_traducir_error_sdk(Exception("[Errno 11001] getaddrinfo failed"), "x").code, "sin_red")

    def test_sin_ninguna_key_da_422_y_no_llama(self) -> None:
        r, llamadas = self.probar({"model": "modelo-a"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(llamadas, [])

    def test_key_corta_da_422(self) -> None:
        r, llamadas = self.probar({"apiKey": "corta", "model": "modelo-a"})
        self.assertEqual((r.status_code, llamadas), (422, []))

    def test_guardar_conserva_las_demas_opciones(self) -> None:
        self.ruta.write_text(json.dumps({"apiKey": CLAVE, "model": "modelo-a", "enabled": True, "otra": 1}), encoding="utf-8")
        self.cliente.post("/api/gemini/config", json={"model": "modelo-b"})
        self.assertEqual(self.guardado()["otra"], 1)

    def test_status_indica_el_proveedor(self) -> None:
        self.assertEqual(self.cliente.get("/api/gemini/status").json()["proveedor"], "gemini")


if __name__ == "__main__":
    unittest.main()
