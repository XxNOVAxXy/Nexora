"""Bloque 6: cambiar solo el modelo conserva la API key guardada (antes respondía 422)."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.gemini import GeminiSettings, rehabilitar_modelo
from backend.app.seguridad import Cifrador


CLAVE = "AIzaClaveDePrueba-1234567890"
LLAVE = Fernet.generate_key().decode()


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.directorio = tempfile.TemporaryDirectory()
        self.ruta = Path(self.directorio.name) / "gemini.json"
        self.parche = patch.object(main, "gemini", GeminiSettings(self.ruta, cifrador=lambda: Cifrador(LLAVE)))
        self.parche.start()
        # Sin archivo, GeminiSettings lee la key del entorno: se aísla para que la prueba no dependa del .env.
        self.entorno = patch.dict(os.environ, {"GOOGLE_GEMINI_API_KEY": "", "GEMINI_API_KEY": ""})
        self.entorno.start()
        # Los modelos descartados ahora persisten: cada prueba empieza y termina sin ninguno.
        rehabilitar_modelo()
        self.cliente = TestClient(main.app)

    def tearDown(self) -> None:
        rehabilitar_modelo()
        self.entorno.stop()
        self.parche.stop()
        self.directorio.cleanup()

    def guardado(self) -> dict[str, object]:
        """Lo que hay en el archivo, con la key descifrada en ``apiKey``. La key nunca está en texto plano."""
        texto = self.ruta.read_text(encoding="utf-8")
        crudo = json.loads(texto)
        self.assertNotIn("apiKey", crudo)
        valores = {clave: valor for clave, valor in crudo.items() if clave != "apiKeyCifrada"}
        if crudo.get("apiKeyCifrada"):
            self.assertNotIn(Cifrador(LLAVE).descifrar(crudo["apiKeyCifrada"]), texto)
            valores["apiKey"] = Cifrador(LLAVE).descifrar(crudo["apiKeyCifrada"])
        return valores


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

    def test_sin_key_escrita_prueba_la_guardada_y_solo_guarda_estado_y_latencia(self) -> None:
        self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "modelo-a"})
        antes = self.guardado()
        r, llamadas = self.probar({"model": "modelo-b"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["ok"], r.json()["clave"], r.json()["modelo"]), (True, "guardada", "modelo-b"))
        self.assertIsInstance(r.json()["latencia_ms"], int)
        self.assertEqual(llamadas, [(CLAVE, "modelo-b")])
        despues = self.guardado()
        prueba = despues.pop("pruebas")["modelo-b"]
        # La prueba correcta con la key guardada deja la llave en «ok» (sin aviso de llave inválida).
        self.assertEqual((despues.pop("estado"), despues.pop("estadoMensaje")), ("ok", None))
        despues.pop("estadoFecha")
        self.assertEqual(despues, antes)
        self.assertEqual((prueba["ok"], prueba["latencia_ms"]), (True, r.json()["latencia_ms"]))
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
        self.assertEqual((r.status_code, r.json()["ok"], r.json()["codigo"]), (200, False, "llave_invalida"))
        self.assertIn("La llave que escribiste no es válida", r.json()["mensaje"])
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


class LlaveCifradaTests(_Base):
    """Punto 1: la API key va cifrada con NEXORA_LLAVE_CIFRADO; la de texto plano se migra."""

    def test_guardar_cifra_la_key(self) -> None:
        self.assertEqual(self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "modelo-a"}).status_code, 200)
        texto = self.ruta.read_text(encoding="utf-8")
        self.assertNotIn(CLAVE, texto)
        self.assertNotIn(CLAVE[4:-4], texto)
        self.assertEqual(self.guardado()["apiKey"], CLAVE)
        self.assertTrue(self.cliente.get("/api/gemini/status").json()["configured"])

    def test_migra_la_key_en_texto_plano_sin_perderla(self) -> None:
        self.ruta.write_text(json.dumps({"apiKey": CLAVE, "model": "modelo-a", "enabled": True, "compararAuto": False}), encoding="utf-8")
        self.assertTrue(main.gemini.migrar_llave())
        self.assertNotIn(CLAVE, self.ruta.read_text(encoding="utf-8"))
        self.assertEqual(self.guardado(), {"apiKey": CLAVE, "model": "modelo-a", "enabled": True, "compararAuto": False})
        estado = self.cliente.get("/api/gemini/status").json()
        self.assertEqual((estado["enabled"], estado["maskedKey"]), (True, f"....{CLAVE[-4:]}"))
        # Ya migrada: no se repite.
        self.assertFalse(main.gemini.migrar_llave())

    def test_leer_la_key_en_texto_plano_tambien_la_migra(self) -> None:
        self.ruta.write_text(json.dumps({"apiKey": CLAVE, "model": "modelo-a", "enabled": True}), encoding="utf-8")
        self.assertTrue(self.cliente.get("/api/gemini/status").json()["configured"])
        self.assertNotIn(CLAVE, self.ruta.read_text(encoding="utf-8"))

    def test_sin_llave_de_cifrado_no_guarda_la_key(self) -> None:
        sin_llave = GeminiSettings(self.ruta, cifrador=lambda: Cifrador(""))
        with patch.object(main, "gemini", sin_llave):
            r = self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "modelo-a"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["detail"]["code"], "sin_llave")
        self.assertFalse(self.ruta.exists())
        self.assertNotIn(CLAVE, r.text)

    def test_sin_llave_la_key_vieja_sigue_funcionando_en_texto_plano(self) -> None:
        self.ruta.write_text(json.dumps({"apiKey": CLAVE, "model": "modelo-a", "enabled": True}), encoding="utf-8")
        sin_llave = GeminiSettings(self.ruta, cifrador=lambda: Cifrador(""))
        self.assertFalse(sin_llave.migrar_llave())
        self.assertTrue(sin_llave.status()["enabled"])

    def test_otra_llave_de_cifrado_deja_la_ia_sin_configurar(self) -> None:
        self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "modelo-a"})
        otra = GeminiSettings(self.ruta, cifrador=lambda: Cifrador(Fernet.generate_key().decode()))
        self.assertEqual((otra.status()["configured"], otra.status()["maskedKey"]), (False, None))


if __name__ == "__main__":
    unittest.main()
