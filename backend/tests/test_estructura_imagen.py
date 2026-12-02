"""Conectores → «Cargar imagen»: la IA propone la estructura del cuerpo a partir de una captura. Gemini siempre simulado."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.gemini import FIRMA_PNG, MAX_IMAGEN_ESTRUCTURA, PROMPT_ESTRUCTURA, GeminiRequestError, GeminiSettings, GeminiUnavailableError, parse_estructura
from backend.app.multipart import archivo_multipart

# PNG ficticio con un marcador reconocible: así se comprueba que la imagen nunca llega a los logs ni al disco.
MARCADOR = b"MARCADOR-IMAGEN-SECRETA-123"
PNG = FIRMA_PNG + b"\0" * 32 + MARCADOR
RUTA = "/api/conectores/estructura-desde-imagen"
RESPUESTA_IA = json.dumps({"Nombre": "Ana Pérez", "Poliza": "P-001", "RFC": "XAXX010101000", "Tipo": ["Activo", "Baja"],
                           "Coberturas": [{"Nombre": "Robo", "Suma": 1000}, {"Nombre": "Choque", "Suma": 2000}]})
ESPERADA = {"Nombre": "", "Poliza": "", "RFC": "", "Tipo": [""], "Coberturas": [{"Nombre": "", "Suma": ""}]}


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.directorio = tempfile.TemporaryDirectory()
        self.addCleanup(self.directorio.cleanup)
        self.ruta = Path(self.directorio.name) / "gemini.json"
        self.ruta.write_text(json.dumps({"apiKey": "clave-de-prueba", "model": "modelo-principal", "enabled": True}), encoding="utf-8")
        self.gemini = GeminiSettings(self.ruta)
        for parche in (patch.object(main, "gemini", self.gemini), patch.dict(os.environ, {"GEMINI_FALLBACK_MODELS": "modelo-respaldo"}),
                       patch("backend.app.gemini.time.sleep")):
            parche.start()
            self.addCleanup(parche.stop)
        self.api = TestClient(main.app)

    def ia(self, *respuestas):
        """Gemini simulado: cada llamada devuelve (o lanza) la siguiente respuesta."""
        parche = patch("backend.app.gemini._call_gemini_sdk", side_effect=list(respuestas))
        llamada = parche.start()
        self.addCleanup(parche.stop)
        return llamada

    def subir(self, contenido: bytes = PNG, mime: str = "image/png", campo: str = "imagen"):
        return self.api.post(RUTA, files={campo: ("captura.png", contenido, mime)})


class GenerarEstructuraTests(_Base):
    def test_respuesta_valida_devuelve_solo_la_estructura_con_valores_vacios(self) -> None:
        llamada = self.ia(RESPUESTA_IA)
        respuesta = self.subir()
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        self.assertEqual(respuesta.json(), {"ejemplo": ESPERADA, "modelo": "modelo-principal"})
        # Imagen y tipo reales, el prompt de estructura y sin esquema fijo.
        api_key, modelo, datos, mime, _nombre, prompt, esquema = llamada.call_args.args
        self.assertEqual((api_key, modelo, datos, mime, prompt, esquema), ("clave-de-prueba", "modelo-principal", PNG, "image/png", PROMPT_ESTRUCTURA, None))

    def test_acepta_la_respuesta_entre_bloques_de_codigo(self) -> None:
        self.ia("```json\n" + RESPUESTA_IA + "\n```")
        self.assertEqual(self.subir().json()["ejemplo"], ESPERADA)

    def test_usa_los_reintentos_y_el_modelo_de_respaldo_de_la_extraccion(self) -> None:
        caida = GeminiRequestError("Gemini no esta disponible por ahora (503).", code="unavailable", status_code=503, retryable=True)
        llamada = self.ia(caida, caida, RESPUESTA_IA)
        respuesta = self.subir()
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        self.assertEqual(respuesta.json()["modelo"], "modelo-respaldo")
        self.assertEqual([c.args[1] for c in llamada.call_args_list], ["modelo-principal", "modelo-principal", "modelo-respaldo"])

    def test_respuesta_no_valida_da_un_error_claro_y_no_se_reintenta(self) -> None:
        for texto in ("esto no es JSON", "[1, 2]", "{\"Nombre\": "):
            with self.subTest(texto=texto):
                llamada = self.ia(texto)
                respuesta = self.subir()
                self.assertEqual(respuesta.status_code, 422, respuesta.text)
                detalle = respuesta.json()["detail"]
                self.assertEqual(detalle["code"], "estructura_invalida")
                self.assertIn("JSON", detalle["message"])
                self.assertEqual(llamada.call_count, 1)

    def test_imagen_sin_cuerpo_reconocible(self) -> None:
        self.ia("{}")
        respuesta = self.subir()
        self.assertEqual((respuesta.status_code, respuesta.json()["detail"]["code"]), (422, "estructura_vacia"))

    def test_ia_no_disponible_sin_configurar(self) -> None:
        self.ruta.write_text(json.dumps({"apiKey": "", "model": "m", "enabled": False}), encoding="utf-8")
        llamada = self.ia(RESPUESTA_IA)
        respuesta = self.subir()
        self.assertEqual(respuesta.status_code, 503)
        self.assertEqual(respuesta.json()["detail"]["code"], "ia_no_disponible")
        self.assertEqual(respuesta.json()["detail"]["message"], "La IA no está disponible. Puedes armar la estructura manualmente.")
        llamada.assert_not_called()

    def test_ia_no_disponible_por_caida_o_sin_red(self) -> None:
        for codigo in ("unavailable", "sin_red", "sdk_missing", "quota"):
            with self.subTest(codigo=codigo):
                error = GeminiRequestError("falla", code=codigo, status_code=503, retryable=False)
                self.ia(*[error] * 4)
                respuesta = self.subir()
                self.assertEqual((respuesta.status_code, respuesta.json()["detail"]["code"]), (503, "ia_no_disponible"))


class ValidacionDeLaImagenTests(_Base):
    def test_rechaza_lo_que_no_es_png_jpg_o_webp(self) -> None:
        llamada = self.ia(RESPUESTA_IA)
        for contenido, mime in ((b"%PDF-1.7 hola", "application/pdf"), (b"GIF89a....", "image/gif"), (b"texto", "image/png"), (PNG, "image/gif")):
            with self.subTest(mime=mime):
                respuesta = self.subir(contenido, mime)
                self.assertEqual((respuesta.status_code, respuesta.json()["detail"]["code"]), (415, "imagen_no_soportada"))
        llamada.assert_not_called()

    def test_acepta_jpg_y_webp_por_su_firma(self) -> None:
        self.ia(RESPUESTA_IA, RESPUESTA_IA)
        self.assertEqual(self.subir(bytes.fromhex("ffd8ffe0") + b"jpg", "image/jpeg").status_code, 200)
        self.assertEqual(self.subir(b"RIFF\0\0\0\0WEBPVP8 ", "image/webp").status_code, 200)

    def test_mas_de_5_mb_o_sin_imagen(self) -> None:
        llamada = self.ia(RESPUESTA_IA)
        grande = PNG + b"\0" * MAX_IMAGEN_ESTRUCTURA
        self.assertEqual(self.subir(grande).status_code, 413)
        self.assertEqual(self.subir(campo="otro").json()["detail"]["code"], "sin_imagen")
        self.assertEqual(self.api.post(RUTA, json={}).status_code, 422)
        llamada.assert_not_called()

    def test_la_imagen_no_se_guarda_ni_se_escribe_en_los_logs(self) -> None:
        raiz = Path(os.environ["NEXORA_DATOS_DIR"]).parent
        antes = {str(p): p.stat().st_size for p in raiz.rglob("*") if p.is_file()}
        self.ia(RESPUESTA_IA, "no es json")
        with self.assertLogs(level=logging.DEBUG) as registro:
            logging.getLogger("nexora").info("inicio")
            self.subir()
            self.subir()
        texto = "\n".join(registro.output)
        self.assertNotIn(MARCADOR.decode(), texto)
        self.assertNotIn("captura.png", texto)
        despues = {str(p): p.stat().st_size for p in raiz.rglob("*") if p.is_file()}
        nuevos = [ruta for ruta in despues if ruta not in antes]
        self.assertEqual([ruta for ruta in nuevos if MARCADOR in Path(ruta).read_bytes()], [])


class PiezasTests(unittest.TestCase):
    def test_parse_estructura_vacia_valores_y_limita(self) -> None:
        self.assertEqual(parse_estructura('{"A": {"B": [1, 2], "C": true, "D": null}}'), {"A": {"B": [""], "C": "", "D": ""}})
        profundo: dict = {}
        actual = profundo
        for _ in range(10):
            actual["x"] = {}
            actual = actual["x"]
        with self.assertRaises(GeminiRequestError) as error:
            parse_estructura(json.dumps(profundo))
        self.assertEqual(error.exception.code, "estructura_invalida")

    def test_sin_gemini_configurado_lanza_no_disponible(self) -> None:
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "g.json"
            ruta.write_text(json.dumps({"apiKey": "k", "enabled": False}), encoding="utf-8")
            with self.assertRaises(GeminiUnavailableError):
                GeminiSettings(ruta).estructura_desde_imagen(PNG, "image/png")

    def test_archivo_multipart(self) -> None:
        cuerpo = (b"--XYZ\r\nContent-Disposition: form-data; name=\"otro\"\r\n\r\nhola\r\n"
                  b"--XYZ\r\nContent-Disposition: form-data; name=\"imagen\"; filename=\"a.png\"\r\nContent-Type: image/png\r\n\r\n"
                  + PNG + b"\r\n--XYZ--\r\n")
        self.assertEqual(archivo_multipart("multipart/form-data; boundary=XYZ", cuerpo, "imagen"), (PNG, "image/png"))
        self.assertIsNone(archivo_multipart("multipart/form-data; boundary=XYZ", cuerpo, "falta"))
        self.assertIsNone(archivo_multipart("application/json", b"{}", "imagen"))
