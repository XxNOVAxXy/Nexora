from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.filtro_estados import FIRMA_FILTRO, asunto_coincide, construir_query, normalizar_asunto, tiene_documento, tiene_pdf
from backend.app.preferencias import AlmacenClasificaciones, ConfiguracionCuenta

PDF = {"mimeType": "application/pdf", "filename": "EdoCta.pdf"}
IMAGEN = {"mimeType": "image/png", "filename": "promo.png"}
JPG = {"mimeType": "image/jpeg", "filename": "estado_octubre.jpg"}
OTRO = {"mimeType": "application/zip", "filename": "archivo.zip"}


class AsuntoTests(unittest.TestCase):
    def test_normaliza_mayusculas_acentos_y_signos(self) -> None:
        self.assertEqual(normalizar_asunto("  ESTADO DE CUENTA — Octubre!! "), "estado de cuenta octubre")
        self.assertEqual(normalizar_asunto("Edo. Cta. Sept"), "edo cta sept")
        self.assertEqual(normalizar_asunto("Resúmen de cuénta"), "resumen de cuenta")

    def test_asuntos_de_distintos_bancos_coinciden(self) -> None:
        casos = {
            "Tu Estado de Cuenta de octubre": "estado de cuenta",
            "ESTADO DE CUENTA": "estado de cuenta",
            "Edo. Cta. Septiembre 2026": "edo cta",
            "Tu EdoCta ya está disponible": "edocta",
            "Resumen de cuenta Mercado Pago": "resumen de cuenta",
            "Your account statement is ready": "statement",
            "Extracto mensual": "extracto",
        }
        for asunto, esperado in casos.items():
            with self.subTest(asunto=asunto):
                self.assertEqual(asunto_coincide(asunto), esperado)

    def test_asuntos_que_no_son_estados_de_cuenta(self) -> None:
        for asunto in ["Promoción exclusiva para ti", "Comprobante de transferencia", "Tu factura de octubre", "", "Estadounidense cuenta"]:
            with self.subTest(asunto=asunto):
                self.assertIsNone(asunto_coincide(asunto))

    def test_frase_completa_no_fragmentos_de_palabra(self) -> None:
        self.assertIsNone(asunto_coincide("Statements"))  # "statement" debe ser palabra completa
        self.assertIsNone(asunto_coincide("Extractora de jugos"))

    def test_tiene_pdf(self) -> None:
        self.assertTrue(tiene_pdf([IMAGEN, PDF]))
        self.assertTrue(tiene_pdf([{"mimeType": "application/octet-stream", "filename": "doc.PDF"}]))
        self.assertFalse(tiene_pdf([IMAGEN]))
        self.assertFalse(tiene_pdf([]))

    def test_tiene_documento_acepta_pdf_e_imagenes(self) -> None:
        self.assertTrue(tiene_documento([PDF]))
        self.assertTrue(tiene_documento([IMAGEN]))
        self.assertTrue(tiene_documento([JPG]))
        self.assertTrue(tiene_documento([{"mimeType": "image/webp", "filename": ""}]))
        self.assertTrue(tiene_documento([{"mimeType": "application/octet-stream", "filename": "foto.JPEG"}]))
        self.assertFalse(tiene_documento([OTRO, {"mimeType": "image/gif", "filename": "anim.gif"}]))
        self.assertFalse(tiene_documento([]))

    def test_query_de_gmail(self) -> None:
        query = construir_query("inbox")
        # Sin has:attachment ni filename:pdf: Gmail no cuenta las imágenes insertadas en el cuerpo como adjuntos.
        self.assertTrue(query.startswith("in:inbox subject:("))
        self.assertNotIn("filename:pdf", query)
        self.assertNotIn("has:attachment", query)
        self.assertIn('"estado de cuenta"', query)
        self.assertIn(" OR ", query)
        self.assertTrue(construir_query("trash").startswith("in:trash "))


class FakeGmail:
    def __init__(self) -> None:
        self.consultas: list[dict[str, Any]] = []

    def profile(self) -> dict[str, Any]:
        return {"email": "a@example.com"}

    def list_messages(self, folder: str, max_results: int, page_token: str | None = None, query: str | None = None, candidato: Any = None) -> dict[str, Any]:
        self.consultas.append({"folder": folder, "query": query, "candidato": candidato})
        mensajes = [
            {"id": "ok-bbva", "subject": "Tu estado de cuenta", "senderEmail": "avisos@bbva.mx", "attachments": [PDF]},
            {"id": "ok-mp", "subject": "Resumen de cuenta octubre", "senderEmail": "info@mercadopago.com", "attachments": [PDF]},
            {"id": "sin-frase", "subject": "Cuenta nueva: tu estado", "senderEmail": "x@banco.com", "attachments": [PDF]},
            {"id": "solo-imagen", "subject": "Estado de cuenta", "senderEmail": "x@banco.com", "attachments": [JPG]},
            {"id": "sin-documento", "subject": "Estado de cuenta", "senderEmail": "x@banco.com", "attachments": [OTRO]},
            {"id": "sin-adjuntos", "subject": "Estado de cuenta", "senderEmail": "x@banco.com", "attachments": []},
        ]
        return {"messages": mensajes, "nextPageToken": None}


class RutaEstadosTests(unittest.TestCase):
    def setUp(self) -> None:
        directorio = tempfile.TemporaryDirectory()
        self.addCleanup(directorio.cleanup)
        self.gmail = FakeGmail()
        reemplazos = {
            "correo": self.gmail,
            "configuracion": ConfiguracionCuenta(Path(directorio.name, "configuracion")),
            "clasificaciones": AlmacenClasificaciones(Path(directorio.name, "clasificaciones")),
        }
        for nombre, valor in reemplazos.items():
            parche = patch.object(main, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)
        self.api = TestClient(main.app)

    def test_por_defecto_filtra_por_asunto_y_documento_sin_remitentes_configurados(self) -> None:
        respuesta = self.api.get("/api/correo/mensajes").json()
        self.assertEqual(respuesta["filtro"], "estados")
        self.assertFalse(respuesta["sinRemitentes"])
        # Por IMAP se revisan primero asunto y remitente (sin descargar el correo) y después el documento.
        candidato = self.gmail.consultas[0]["candidato"]
        self.assertEqual(self.gmail.consultas[0]["folder"], "INBOX")
        self.assertTrue(candidato("Tu estado de cuenta", "avisos@bbva.mx"))
        self.assertFalse(candidato("Cuenta nueva: tu estado", "x@banco.com"))
        self.assertEqual([m["id"] for m in respuesta["messages"]], ["ok-bbva", "ok-mp", "solo-imagen"])
        self.assertEqual(respuesta["descartados"], 3)
        self.assertEqual(respuesta["firmaFiltro"], FIRMA_FILTRO)
        self.assertTrue(all(m["asuntoCoincide"] for m in respuesta["messages"]))
        self.assertEqual(respuesta["messages"][1]["terminoAsunto"], "resumen de cuenta")


if __name__ == "__main__":
    unittest.main()
