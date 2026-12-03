"""Gemini lento: modelos que no existen (404) se descartan (y el descarte se guarda), espera por intento configurable y la lista
real de modelos en Configuración de IA. Gemini SIMULADO (nunca se llama a la API real)."""
from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from backend.app import gemini as modulo
from backend.app.gemini import GeminiRequestError, _con_reintentos, modelos_descartados, rehabilitar_modelo, timeout_ms
from backend.tests.test_gemini_config import CLAVE, _Base

FALLBACKS = {"GEMINI_FALLBACK_MODELS": "respaldo-bueno"}


def no_existe(modelo: str) -> GeminiRequestError:
    return GeminiRequestError(f"El modelo de Gemini no esta disponible: {modelo}.", code="model_unavailable", status_code=502, retryable=False)


class GeminiFalso:
    """``llamar(modelo)``: los modelos de ``retirados`` responden 404; los demás, ``ok``. Cuenta las llamadas."""

    def __init__(self, *retirados: str) -> None:
        self.retirados = set(retirados)
        self.llamadas: list[str] = []

    def __call__(self, modelo: str) -> str:
        self.llamadas.append(modelo)
        if modelo in self.retirados:
            raise no_existe(modelo)
        return "ok"


class Descartados(_Base):
    def test_un_modelo_404_no_se_reintenta_en_el_siguiente_documento(self) -> None:
        falso = GeminiFalso("retirado")
        with patch.dict(os.environ, FALLBACKS):
            self.assertEqual(_con_reintentos("retirado", falso), ("ok", "respaldo-bueno"))
            self.assertEqual(_con_reintentos("retirado", falso), ("ok", "respaldo-bueno"))
            self.assertEqual(_con_reintentos("retirado", falso), ("ok", "respaldo-bueno"))
        # Solo el primer documento probó el modelo retirado.
        self.assertEqual(falso.llamadas, ["retirado", "respaldo-bueno", "respaldo-bueno", "respaldo-bueno"])
        self.assertIn("retirado", modelos_descartados())

    def test_todos_descartados_falla_sin_llamar_a_la_api(self) -> None:
        falso = GeminiFalso("retirado", "respaldo-retirado")
        with patch.dict(os.environ, {"GEMINI_FALLBACK_MODELS": "respaldo-retirado"}):
            with self.assertRaises(GeminiRequestError):
                _con_reintentos("retirado", falso)
            llamadas = len(falso.llamadas)
            with self.assertRaises(GeminiRequestError) as capturado:
                _con_reintentos("retirado", falso)
        self.assertEqual(len(falso.llamadas), llamadas)
        self.assertEqual(capturado.exception.code, "model_unavailable")
        self.assertIn("Configuracion de IA", str(capturado.exception))

    def test_un_error_pasajero_no_descarta(self) -> None:
        def llamar(modelo: str) -> str:
            raise GeminiRequestError("Gemini no esta disponible por ahora (503).", code="unavailable", status_code=503, retryable=True)
        with patch.dict(os.environ, FALLBACKS), patch("backend.app.gemini.time.sleep"):
            with self.assertRaises(GeminiRequestError):
                _con_reintentos("pasajero", llamar)
        self.assertEqual(modelos_descartados(), {})

    def test_solo_otra_key_rehabilita_y_la_prueba_correcta_quita_ese_modelo(self) -> None:
        self.assertEqual(self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "modelo-a"}).status_code, 200)
        modulo.descartar_modelo("viejo", "404")
        modulo.descartar_modelo("otro", "404")
        with patch("backend.app.gemini._probar_sdk", lambda _k, _m: None):
            self.assertTrue(self.cliente.post("/api/gemini/probar", json={"apiKey": CLAVE, "model": "viejo"}).json()["ok"])
        self.assertEqual(set(modelos_descartados()), {"otro"})
        # La misma key (solo cambia el modelo): el descarte sigue.
        self.assertEqual(self.cliente.post("/api/gemini/config", json={"model": "nuevo"}).status_code, 200)
        self.assertEqual(set(modelos_descartados()), {"otro"})
        # Otra key: se vuelve a intentar todo.
        self.assertEqual(self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE + "-otra", "model": "nuevo"}).status_code, 200)
        self.assertEqual(modelos_descartados(), {})

    def test_la_prueba_con_un_modelo_que_no_existe_lo_descarta(self) -> None:
        def falla(_clave: str, modelo: str) -> None:
            raise no_existe(modelo)
        with patch("backend.app.gemini._probar_sdk", falla):
            # Con una key escrita que no es la guardada, el descarte no aplica (es de otra key).
            self.assertFalse(self.cliente.post("/api/gemini/probar", json={"apiKey": CLAVE, "model": "inexistente"}).json()["ok"])
            self.assertEqual(modelos_descartados(), {})
            self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "modelo-a"})
            self.assertFalse(self.cliente.post("/api/gemini/probar", json={"model": "inexistente"}).json()["ok"])
        self.assertIn("inexistente", modelos_descartados())


class EsperaPorIntento(_Base):
    def test_30_segundos_por_omision_y_configurable(self) -> None:
        with patch.dict(os.environ, {"GEMINI_TIMEOUT_SEGUNDOS": ""}):
            self.assertEqual(timeout_ms(), 30_000)
        with patch.dict(os.environ, {"GEMINI_TIMEOUT_SEGUNDOS": "45"}):
            self.assertEqual(timeout_ms(), 45_000)
        with patch.dict(os.environ, {"GEMINI_TIMEOUT_SEGUNDOS": "no"}):
            self.assertEqual(timeout_ms(), 30_000)
        with patch.dict(os.environ, {"GEMINI_TIMEOUT_SEGUNDOS": "1"}):
            self.assertEqual(timeout_ms(), 5_000)

    def test_la_llamada_al_sdk_usa_la_espera_configurada(self) -> None:
        opciones: list[Any] = []

        class ClienteFalso:
            def __init__(self, api_key: str, http_options: Any) -> None:
                opciones.append(http_options)
                self.models = SimpleNamespace(generate_content=self._generar)

            @staticmethod
            def _generar(**_kwargs: Any) -> Any:
                raise RuntimeError("timed out")

        with patch.dict(os.environ, {"GEMINI_TIMEOUT_SEGUNDOS": "12"}), patch("google.genai.Client", ClienteFalso):
            with self.assertRaises(GeminiRequestError) as capturado:
                modulo._call_gemini_sdk(CLAVE, "modelo", b"%PDF-1.4 ficticio", "application/pdf", "doc.pdf")
        self.assertEqual(opciones[0].timeout, 12_000)
        self.assertEqual(capturado.exception.code, "timeout")


class ListaDeModelos(_Base):
    def test_lista_real_y_marca_los_que_no_existen(self) -> None:
        self.assertEqual(self.cliente.post("/api/gemini/config", json={"apiKey": CLAVE, "model": "gemini-nuevo"}).status_code, 200)
        modelos = [
            SimpleNamespace(name="models/gemini-nuevo", display_name="Gemini Nuevo", supported_actions=["generateContent", "countTokens"]),
            SimpleNamespace(name="models/gemini-respaldo", display_name="Gemini Respaldo", supported_actions=["generateContent"]),
            SimpleNamespace(name="models/text-embedding", display_name="Embedding", supported_actions=["embedContent"]),
        ]

        class ClienteFalso:
            def __init__(self, api_key: str, http_options: Any) -> None:
                self.models = SimpleNamespace(list=lambda: iter(modelos))

        modulo.descartar_modelo("gemini-nuevo", "404 de antes")
        with patch.dict(os.environ, {"GEMINI_FALLBACK_MODELS": "gemini-respaldo,gemini-retirado"}), patch("google.genai.Client", ClienteFalso):
            respuesta = self.cliente.get("/api/gemini/modelos")
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        cuerpo = respuesta.json()
        self.assertEqual([m["id"] for m in cuerpo["disponibles"]], ["gemini-nuevo", "gemini-respaldo"])  # sin el de embeddings
        self.assertEqual(cuerpo["modelos"], [{"id": "gemini-nuevo", "rol": "configurado", "existe": True, "descartado": True},
                                             {"id": "gemini-respaldo", "rol": "alternativa", "existe": True, "descartado": False},
                                             {"id": "gemini-retirado", "rol": "alternativa", "existe": False, "descartado": True}])
        # El que no está en la lista queda descartado (retirado). Estar en la lista NO rehabilita: Gemini lista modelos
        # que responden 404 a las keys nuevas.
        self.assertEqual(set(cuerpo["descartados"]), {"gemini-nuevo", "gemini-retirado"})
        self.assertEqual(cuerpo["timeout_segundos"], 30)
        self.assertNotIn(CLAVE, respuesta.text)

    def test_sin_key_guardada(self) -> None:
        self.assertEqual(self.cliente.get("/api/gemini/modelos").status_code, 422)

    def tearDown(self) -> None:
        rehabilitar_modelo()
        super().tearDown()


class CausaRealTests(unittest.TestCase):
    """La causa real de cada falla del SDK queda en el log y con su propio código (sin la API key)."""

    def traducir(self, error: Exception):
        from backend.app.gemini import _traducir_error_sdk
        with self.assertLogs("nexora.gemini", level="WARNING") as registros:
            traducido = _traducir_error_sdk(error, "modelo-x")
        return traducido, "\n".join(registros.output)

    def test_parametros_no_soportados_por_la_version_de_google_genai(self) -> None:
        for error in (TypeError("GenerateContentConfig.__init__() got an unexpected keyword argument 'response_mime_type'"),
                      ValueError("400 INVALID_ARGUMENT. Invalid JSON payload received. Unknown name \"responseSchema\"")):
            with self.subTest(error=str(error)):
                traducido, log = self.traducir(error)
                self.assertEqual(traducido.code, "parametros_no_soportados")
                self.assertIn("parametros_no_soportados", log)

    def test_cada_causa_con_su_codigo_y_la_clave_nunca_en_el_log(self) -> None:
        casos = {
            "429 RESOURCE_EXHAUSTED. quota exceeded": "quota",
            "503 UNAVAILABLE. This model is currently experiencing high demand.": "unavailable",
            "404 NOT_FOUND. This model models/gemini-2.5-flash-lite is no longer available to new users.": "model_unavailable",
            "400 INVALID_ARGUMENT. API key not valid: AIzaSyFALSA1234567890abcdef": "authentication",
            "The read operation timed out": "timeout",
        }
        for mensaje, codigo in casos.items():
            with self.subTest(codigo=codigo):
                traducido, log = self.traducir(RuntimeError(mensaje))
                self.assertEqual(traducido.code, codigo)
                self.assertIn(f"codigo={codigo}", log)
                self.assertNotIn("AIzaSyFALSA", log)

    def test_alternativas_por_omision_ya_no_son_los_modelos_retirados(self) -> None:
        from backend.app.gemini import _model_candidates
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GEMINI_FALLBACK_MODELS", None)
            candidatos = _model_candidates("gemini-3.1-flash-lite")
        self.assertEqual(candidatos[0], "gemini-3.1-flash-lite")
        self.assertNotIn("gemini-2.5-flash", candidatos)
        self.assertNotIn("gemini-2.5-flash-lite", candidatos)
