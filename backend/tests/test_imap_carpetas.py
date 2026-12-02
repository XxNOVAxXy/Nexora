"""El ciclo automático lee TODAS las carpetas del correo (también Spam), menos Papelera, Borradores y Enviados, y no
duplica un correo que aparece en varias carpetas (mismo Message-ID). Servidor IMAP SIMULADO y correos ficticios."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from backend.app.imap import ClienteImap, carpetas_de_lectura, huella_carpeta, normalizar_message_id
from backend.app.originales import AlmacenOriginales
from backend.app.recepcion import ServicioRecepcion
from backend.app.repos import DocumentosJson, EventosJson
from backend.tests.test_imap import CORREO, INICIO, PUBLICO, CicloImap, ServidorImapFalso, correo_ficticio, datos
from backend.tests.test_reglas_sin_ia import pdf_auto

SPAM = "[Gmail]/Spam"
PAPELERA = "[Gmail]/Papelera"
BORRADORES = "[Gmail]/Borradores"
TODOS = "[Gmail]/Todos"
TRABAJO = "Trabajo"
TRASH_SIN_ATRIBUTO = "Trash"


def con_message_id(crudo: bytes, message_id: str) -> bytes:
    return f"Message-ID: <{message_id}>\r\n".encode() + crudo


def agregar_carpeta(servidor: ServidorImapFalso, nombre: str, atributos: str = "\\HasNoChildren", validez: int = 500) -> None:
    servidor.carpetas[nombre] = {"validez": validez, "mensajes": {}, "leidos": set(), "atributos": atributos}


def correo(asunto: str, fecha: datetime, message_id: str) -> bytes:
    return con_message_id(correo_ficticio(asunto, fecha, pdf_auto()), message_id)


class CarpetasDeLectura(unittest.TestCase):
    def test_excluye_papelera_borradores_y_enviados(self) -> None:
        carpetas = [{"id": "INBOX", "especial": "inbox"}, {"id": SPAM, "especial": "junk"}, {"id": PAPELERA, "especial": "trash"},
                    {"id": BORRADORES, "especial": "drafts"}, {"id": "[Gmail]/Enviados", "especial": "sent"}, {"id": TRABAJO, "especial": None},
                    {"id": TRASH_SIN_ATRIBUTO, "especial": None}, {"id": "INBOX/Borradores", "especial": None}, {"id": "Elementos enviados", "especial": None}]
        self.assertEqual(carpetas_de_lectura(carpetas), ["INBOX", SPAM, TRABAJO])

    def test_con_carpeta_todos_solo_inbox_todos_y_spam(self) -> None:
        carpetas = [{"id": "INBOX", "especial": "inbox"}, {"id": TODOS, "especial": "all"}, {"id": "[Gmail]/Importantes", "especial": "important"},
                    {"id": SPAM, "especial": "junk"}, {"id": PAPELERA, "especial": "trash"}, {"id": TRABAJO, "especial": None}]
        self.assertEqual(carpetas_de_lectura(carpetas), ["INBOX", TODOS, SPAM])

    def test_normalizar_message_id(self) -> None:
        self.assertEqual(normalizar_message_id(" <ABC@Servidor.test>\r\n"), "abc@servidor.test")
        self.assertIsNone(normalizar_message_id(None))


class BuscarIds(unittest.TestCase):
    def setUp(self) -> None:
        self.servidor = ServidorImapFalso()
        agregar_carpeta(self.servidor, SPAM, "\\HasNoChildren \\Junk", 600)
        agregar_carpeta(self.servidor, PAPELERA, "\\HasNoChildren \\Trash", 601)
        agregar_carpeta(self.servidor, BORRADORES, "\\HasNoChildren \\Drafts", 602)
        agregar_carpeta(self.servidor, TRASH_SIN_ATRIBUTO, "\\HasNoChildren", 603)
        self.cliente = ClienteImap(datos(), conectar=self.servidor.conectar, resolver=PUBLICO)

    def ids(self) -> list[str]:
        return self.cliente.buscar_ids(f"in:inbox after:{int(INICIO.timestamp())}", 10)

    def test_lee_spam_y_carpetas_propias_pero_no_papelera_borradores_ni_enviados(self) -> None:
        self.servidor.mensajes[1] = correo("Poliza inbox", INICIO + timedelta(hours=1), "uno@ficticio.test")
        self.servidor.carpetas[SPAM]["mensajes"][5] = correo("Poliza spam", INICIO + timedelta(hours=3), "dos@ficticio.test")
        self.servidor.carpetas["Env&AO0-os"]["mensajes"][7] = correo("Poliza envios", INICIO + timedelta(hours=2), "tres@ficticio.test")
        for carpeta in (PAPELERA, BORRADORES, TRASH_SIN_ATRIBUTO, "[Gmail]/Enviados"):
            self.servidor.carpetas[carpeta]["mensajes"][9] = correo("No se lee", INICIO + timedelta(hours=4), f"{carpeta}@ficticio.test")
        ids = self.ids()
        self.assertEqual(len(ids), 3)
        # Más recientes primero, de todas las carpetas leídas.
        self.assertEqual([self.cliente.get_message(i)["subject"] for i in ids], ["Poliza spam", "Poliza envios", "Poliza inbox"])
        self.assertEqual(ids[-1], "imap1.777.1")
        # El adjunto de un correo de Spam se puede descargar con su id.
        adjunto = next(a for a in self.cliente.get_message(ids[0])["attachments"] if a["filename"].endswith(".pdf"))
        self.assertEqual(self.cliente.attachment(ids[0], adjunto["id"])[0][:5], b"%PDF-")

    def test_no_duplica_por_message_id(self) -> None:
        crudo = correo("Poliza", INICIO + timedelta(hours=1), "Mismo@Ficticio.test")
        self.servidor.mensajes[1] = crudo
        self.servidor.carpetas[SPAM]["mensajes"][3] = crudo
        self.servidor.carpetas["Env&AO0-os"]["mensajes"][4] = crudo
        # Se queda el de la Bandeja de entrada.
        self.assertEqual(self.ids(), ["imap1.777.1"])

    def test_gmail_con_todos_no_repite_lo_de_la_bandeja(self) -> None:
        agregar_carpeta(self.servidor, TODOS, "\\HasNoChildren \\All", 604)
        uno = correo("Poliza uno", INICIO + timedelta(hours=1), "uno@ficticio.test")
        dos = correo("Poliza dos (archivada)", INICIO + timedelta(hours=2), "dos@ficticio.test")
        self.servidor.mensajes[1] = uno
        self.servidor.carpetas[TODOS]["mensajes"].update({10: uno, 11: dos})
        self.servidor.carpetas["Env&AO0-os"]["mensajes"][4] = dos  # etiqueta: ya está en Todos, no se abre
        ids = self.ids()
        self.assertEqual(len(ids), 2)
        self.assertIn("imap1.777.1", ids)
        # Solo se buscó en Bandeja de entrada, Todos y Spam (la etiqueta propia ya está dentro de Todos).
        self.assertEqual(len(self.servidor.busquedas), 3)

    def test_gmail_todos_no_trae_enviados_ni_borradores_por_etiquetas(self) -> None:
        """Con X-GM-EXT-1 se piden las etiquetas: en «Todos» un enviado (\\Sent) o borrador (\\Draft) no se extrae."""
        self.servidor.capabilities = ("IMAP4REV1", "X-GM-EXT-1")
        agregar_carpeta(self.servidor, TODOS, "\\HasNoChildren \\All", 604)
        todos = self.servidor.carpetas[TODOS]
        todos["mensajes"].update({
            20: correo("Poliza recibida y archivada", INICIO + timedelta(hours=1), "recibida@ficticio.test"),
            21: correo("Poliza que yo envie", INICIO + timedelta(hours=2), "enviada@ficticio.test"),
            22: correo("Poliza en borrador", INICIO + timedelta(hours=3), "borrador@ficticio.test"),
        })
        todos["etiquetas"] = {20: '"\\\\Important"', 21: '"\\\\Sent"', 22: '"\\\\Draft"'}
        ids = self.ids()
        self.assertEqual([self.cliente.get_message(i)["subject"] for i in ids], ["Poliza recibida y archivada"])

    def test_todos_sin_etiquetas_excluye_marca_draft_y_lo_enviado_por_la_cuenta(self) -> None:
        """Sin X-GM-EXT-1: el borrador se reconoce por \\Draft y el enviado porque el remitente es la propia cuenta."""
        agregar_carpeta(self.servidor, TODOS, "\\HasNoChildren \\All", 604)
        todos = self.servidor.carpetas[TODOS]
        todos["mensajes"].update({
            30: correo("Poliza recibida", INICIO + timedelta(hours=1), "r@ficticio.test"),
            31: con_message_id(correo_ficticio("Poliza enviada", INICIO + timedelta(hours=2), pdf_auto(), remitente=CORREO), "e@ficticio.test"),
            32: correo("Poliza borrador", INICIO + timedelta(hours=3), "b@ficticio.test"),
        })
        todos["borradores"] = {32}
        ids = self.ids()
        self.assertEqual([self.cliente.get_message(i)["subject"] for i in ids], ["Poliza recibida"])

    def test_correo_sin_message_id_no_se_pierde(self) -> None:
        self.servidor.mensajes[1] = correo_ficticio("Sin id", INICIO + timedelta(hours=1), pdf_auto())
        self.servidor.carpetas[SPAM]["mensajes"][2] = correo_ficticio("Sin id spam", INICIO + timedelta(hours=2), pdf_auto())
        self.assertEqual(len(self.ids()), 2)


class CicloTodasLasCarpetas(CicloImap, unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self.armar(ServicioRecepcion(DocumentosJson(self.raiz / "d"), EventosJson(self.raiz / "e"), AlmacenOriginales(self.raiz / "o")))
        agregar_carpeta(self.servidor, SPAM, "\\HasNoChildren \\Junk", 600)
        agregar_carpeta(self.servidor, PAPELERA, "\\HasNoChildren \\Trash", 601)

    def tearDown(self) -> None:
        self.extractor.detener(espera=1)
        self.tmp.cleanup()

    def test_extrae_de_spam_y_no_duplica_al_moverlo_a_la_bandeja(self) -> None:
        crudo = con_message_id(correo_ficticio("Envio de poliza de automovil", self.ahora + timedelta(minutes=1), pdf_auto()), "movido@ficticio.test")
        self.servidor.carpetas[SPAM]["mensajes"][8] = crudo
        self.servidor.carpetas[PAPELERA]["mensajes"][9] = con_message_id(
            correo_ficticio("Envio de poliza de automovil", self.ahora + timedelta(minutes=2), pdf_auto()), "borrado@ficticio.test")
        self.ahora += timedelta(hours=1)
        resumen = self.extractor.ejecutar_ciclo()
        self.assertEqual((resumen["correos_encontrados"], resumen["extraidos"]), (1, 1))
        id_spam = f"imap1.600.8.{huella_carpeta(SPAM)}"
        self.assertEqual(self.recepcion.estado(self.recepcion.documentos.obtener(CORREO, id_spam, "2")), ("extraido", None))
        # La persona saca el correo de Spam a la Bandeja de entrada: mismo Message-ID, otro id IMAP.
        del self.servidor.carpetas[SPAM]["mensajes"][8]
        self.servidor.mensajes[3] = crudo
        self.ahora += timedelta(hours=1)
        resumen = self.extractor.ejecutar_ciclo()
        self.assertEqual(resumen["extraidos"], 0)
        self.assertIsNone(self.recepcion.documentos.obtener(CORREO, "imap1.777.3", "2"))
        self.assertEqual(resumen["ya_revisados"], 1)
