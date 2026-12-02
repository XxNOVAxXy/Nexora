"""Medición de tiempos por etapa de la extracción (solo log; no cambia lo que se hace)."""

from __future__ import annotations

import logging
import time
import unittest
import unittest.mock

from backend.app import tiempos
from backend.app.diagnostico import diagnosticar
from backend.app.reglas_extraccion import extraer_por_reglas, leer_documento
from backend.tests.pdf_ficticio import pdf_con_texto


class Tiempos(unittest.TestCase):
    def test_suma_etapas_y_escribe_una_linea(self) -> None:
        with self.assertLogs("nexora.tiempos", level=logging.INFO) as registros:
            with tiempos.medir_extraccion("prueba", archivo="poliza.pdf"):
                with tiempos.etapa("descarga"):
                    time.sleep(0.01)
                for _ in range(2):
                    with tiempos.etapa("ocr"):
                        time.sleep(0.005)
        resumen = tiempos.ultimo_resumen()
        self.assertEqual(resumen["flujo"], "prueba")
        self.assertEqual(list(resumen["etapas_ms"]), ["descarga", "ocr", "otros"])
        self.assertGreaterEqual(resumen["etapas_ms"]["descarga"], 9)
        self.assertGreaterEqual(resumen["etapas_ms"]["ocr"], 9)
        [linea] = registros.output
        self.assertIn("flujo=prueba", linea)
        self.assertIn("descarga_ms=", linea)
        self.assertIn("archivo=poliza.pdf", linea)

    def test_sin_medicion_no_hace_nada_y_anidada_se_suma(self) -> None:
        with tiempos.etapa("descarga"):
            pass  # fuera de una medición: no falla
        with self.assertLogs("nexora.tiempos", level=logging.INFO) as registros:
            with tiempos.medir_extraccion("externa"):
                with tiempos.medir_extraccion("interna"):
                    with tiempos.etapa("reglas"):
                        pass
        self.assertEqual(len(registros.output), 1)
        self.assertEqual(tiempos.ultimo_resumen()["flujo"], "externa")

    def test_un_error_no_se_traga(self) -> None:
        with self.assertRaises(ValueError):
            with tiempos.medir_extraccion("error"):
                with tiempos.etapa("descarga"):
                    raise ValueError("falla")

    def test_mide_lectura_tablas_diagnostico_y_reglas(self) -> None:
        pdf = pdf_con_texto()
        with tiempos.medir_extraccion("pdf"):
            diagnosticar(pdf, "application/pdf", "estado.pdf")
            lectura = leer_documento(pdf, "application/pdf", usar_ocr=False)
            extraer_por_reglas(pdf, "application/pdf", "estado.pdf", [], seccion=None, contable=True, lectura=lectura)
        etapas = tiempos.ultimo_resumen()["etapas_ms"]
        for nombre in ("diagnostico", "lectura_pdf", "tablas_pdf", "reglas"):
            self.assertIn(nombre, etapas)
        self.assertNotIn("ocr", etapas)


class IntentosGemini(unittest.TestCase):
    def test_cada_intento_por_modelo_queda_medido(self) -> None:
        from backend.app.gemini import GeminiRequestError, _con_reintentos

        def llamar(modelo: str) -> str:
            if modelo == "modelo-retirado":
                raise GeminiRequestError("El modelo de Gemini no esta disponible: modelo-retirado.", code="model_unavailable", status_code=502, retryable=False)
            return "ok"

        with self.assertLogs("nexora.gemini", level=logging.INFO) as registros, unittest.mock.patch.dict("os.environ", {"GEMINI_FALLBACK_MODELS": "modelo-bueno"}):
            self.assertEqual(_con_reintentos("modelo-retirado", llamar), ("ok", "modelo-bueno"))
        intentos = [linea for linea in registros.output if "Gemini intento" in linea]
        self.assertEqual(len(intentos), 2)
        self.assertIn("modelo=modelo-retirado intento=1", intentos[0])
        self.assertIn("resultado=model_unavailable", intentos[0])
        self.assertIn("modelo=modelo-bueno intento=1", intentos[1])
        self.assertIn("resultado=ok", intentos[1])
