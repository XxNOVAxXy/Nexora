"""La cuenta de correo de Nexora (una sola, por IMAP) con un servidor IMAP SIMULADO (nunca uno real).

El servidor falso habla como ``imaplib`` (login, list, select, uid search/fetch, response) y tiene varias carpetas;
los correos son ficticios con PDFs generados aquí. La contraseña se cifra con Fernet; se revisa que nunca aparezca
en logs, respuestas, archivos ni en la bitácora.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import imaplib
import sqlalchemy as sa
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.app import acceso_http, main, pestanas
from backend.app.automatico import ExtractorAutomatico
from backend.app.cuenta_correo import ClienteCorreo, CuentaCorreoDb, CuentaCorreoJson, CuentaCorreoRequest
from backend.app.db import Base, CuentaCorreo, Documento, crear_motor, fabrica_sesiones
from backend.app.extracciones import AlmacenExtracciones, cuenta_id
from backend.app.imap import ClienteImap, DatosCuentaImap, ImapError, ImapSinConexion, decodificar_carpeta, es_id_imap, huella_carpeta, validar_config
from backend.app.originales import AlmacenOriginales
from backend.app.plantilla_campos import AlmacenPlantillas
from backend.app.recepcion import ServicioRecepcion
from backend.app.repos import DocumentosJson, EventosJson
from backend.app.repos.db import CuentasDb, DocumentosDb, EventosDb
from backend.app.seguridad import Cifrador, LlaveCifradoInvalida
from backend.app.tipos_documento import AlmacenTipos, TipoRequest
from backend.tests.pdf_ficticio import pdf_con_texto
from backend.tests.test_automatico import GeminiFalso
from backend.tests.test_reglas_sin_ia import LINEAS_AUTO, campos_auto, pdf_auto

CORREO = "polizas@empresa-ficticia.test"
CONTRASENA = "Contrasena-Ficticia-123"
LLAVE = Fernet.generate_key().decode()
INICIO = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
PUBLICO = lambda _host, _puerto: ["93.184.216.34"]  # noqa: E731  (una dirección pública; nunca se conecta: el servidor es simulado)
ENVIADOS = "[Gmail]/Enviados"
ENVIOS = "Env&AO0-os"  # "Envíos" en UTF-7 modificado


def correo_ficticio(asunto: str, fecha: datetime, adjunto: bytes | None, nombre: str = "poliza.pdf", remitente: str = "envios@aseguradora-ficticia.test") -> bytes:
    mensaje = EmailMessage()
    mensaje["From"] = f"Aseguradora Ficticia <{remitente}>"
    mensaje["To"] = CORREO
    mensaje["Subject"] = asunto
    mensaje["Date"] = format_datetime(fecha)
    mensaje.set_content("Correo ficticio para pruebas.")
    if adjunto is not None:
        mensaje.add_attachment(adjunto, maintype="application", subtype="pdf", filename=nombre)
    return mensaje.as_bytes()


def _sin_comillas(nombre: str) -> str:
    if len(nombre) >= 2 and nombre.startswith('"') and nombre.endswith('"'):
        return re.sub(r"\\(.)", r"\1", nombre[1:-1])
    return nombre


class ServidorImapFalso:
    """Lo mínimo de ``imaplib.IMAP4`` que usa ClienteImap, con carpetas."""

    def __init__(self) -> None:
        self.carpetas: dict[str, dict[str, Any]] = {
            "INBOX": {"validez": 777, "mensajes": {}, "leidos": set()},
            ENVIADOS: {"validez": 900, "mensajes": {}, "leidos": set(), "atributos": "\\HasNoChildren \\Sent"},
            ENVIOS: {"validez": 901, "mensajes": {}, "leidos": set(), "atributos": "\\HasNoChildren"},
        }
        self.logins: list[tuple[str, str]] = []
        self.busquedas: list[str] = []
        self.descargas: list[str] = []
        self.rechazar_login = False
        self.caido = False
        self.seleccionada = "INBOX"
        self.contrasena = CONTRASENA

    @property
    def mensajes(self) -> dict[int, bytes]:
        return self.carpetas["INBOX"]["mensajes"]

    @property
    def uidvalidity(self) -> int:
        return self.carpetas["INBOX"]["validez"]

    @uidvalidity.setter
    def uidvalidity(self, valor: int) -> None:
        self.carpetas["INBOX"]["validez"] = valor

    def conectar(self, host: str, puerto: int, seguridad: str) -> "ServidorImapFalso":
        if self.caido:
            raise OSError("conexion rechazada")
        self.ultimo = (host, puerto, seguridad)
        return self

    def login(self, usuario: str, contrasena: str) -> tuple[str, list[bytes]]:
        self.logins.append((usuario, contrasena))
        if self.rechazar_login or contrasena != self.contrasena:
            raise imaplib.IMAP4.error(f"[AUTHENTICATIONFAILED] usuario {usuario}")
        return "OK", [b"LOGIN completed"]

    def list(self) -> tuple[str, list[bytes]]:
        lineas = [b'(\\HasNoChildren) "/" "INBOX"', b'(\\Noselect \\HasChildren) "/" "[Gmail]"']
        for nombre, carpeta in self.carpetas.items():
            if nombre != "INBOX":
                lineas.append(f'({carpeta.get("atributos", "")}) "/" "{nombre}"'.encode())
        return "OK", lineas

    def select(self, carpeta: str, readonly: bool = False) -> tuple[str, list[bytes]]:
        nombre = _sin_comillas(carpeta)
        if nombre not in self.carpetas:
            return "NO", [b"no existe"]
        self.seleccionada = nombre
        return "OK", [str(len(self.carpetas[nombre]["mensajes"])).encode()]

    def response(self, codigo: str) -> tuple[str, list[bytes]]:
        validez = self.carpetas[self.seleccionada]["validez"]
        return (codigo, [str(validez).encode()]) if codigo == "UIDVALIDITY" else (codigo, [None])

    def uid(self, comando: str, *args: Any) -> tuple[str, list[Any]]:
        carpeta = self.carpetas[self.seleccionada]
        if comando == "search":
            self.busquedas.append(" ".join(str(a) for a in args if a))
            return "OK", [" ".join(str(uid) for uid in sorted(carpeta["mensajes"])).encode()]
        if comando == "fetch":
            uids, partes = str(args[0]), str(args[1])
            if partes == "(RFC822)":
                crudo = carpeta["mensajes"].get(int(uids))
                self.descargas.append(f"{self.seleccionada}:{uids}")
                return ("OK", [(b"1 (RFC822 {%d}" % len(crudo), crudo), b")"]) if crudo else ("OK", [None])
            assert "HEADER.FIELDS" in partes, partes
            respuesta: list[Any] = []
            for numero, uid in enumerate(uids.split(","), start=1):
                crudo = carpeta["mensajes"].get(int(uid))
                if crudo is None:
                    continue
                encabezados = re.split(rb"\r?\n\r?\n", crudo, maxsplit=1)[0] + b"\r\n\r\n"
                banderas = " ".join(([r"\Seen"] if int(uid) in carpeta["leidos"] else []) + ([r"\Draft"] if int(uid) in carpeta.get("borradores", set()) else []))
                etiquetas = f"X-GM-LABELS ({carpeta['etiquetas'][int(uid)]}) " if "X-GM-LABELS" in partes and int(uid) in carpeta.get("etiquetas", {}) else ""
                respuesta.append((f"{numero} ({etiquetas}UID {uid} FLAGS ({banderas}) BODY[HEADER.FIELDS (FROM SUBJECT DATE)] {{{len(encabezados)}}}".encode(), encabezados))
                respuesta.append(b")")
            return "OK", respuesta
        raise AssertionError(comando)

    def logout(self) -> None:
        return None


def datos(servidor: str = "imap.empresa-ficticia.test", seguridad: str = "ssl", contrasena: str = CONTRASENA, cuenta_id: str = "1") -> DatosCuentaImap:
    return DatosCuentaImap(id=cuenta_id, correo=CORREO, servidor=servidor, puerto=993, seguridad=seguridad, usuario=CORREO, contrasena=contrasena)


class Cliente(unittest.TestCase):
    def setUp(self) -> None:
        self.servidor = ServidorImapFalso()
        self.servidor.mensajes[41] = correo_ficticio("Envio de poliza de automovil", INICIO, pdf_auto())
        self.servidor.mensajes[42] = correo_ficticio("Boletin", INICIO + timedelta(hours=1), None)
        self.cliente = ClienteImap(datos(), conectar=self.servidor.conectar, resolver=PUBLICO)

    def test_interfaz_del_ciclo(self) -> None:
        self.assertEqual(self.cliente.profile(), {"email": CORREO})
        ids = self.cliente.buscar_ids(f"in:inbox after:{int(INICIO.timestamp())}", 10)
        self.assertEqual(ids, ["imap1.777.42", "imap1.777.41"])
        self.assertTrue(all(es_id_imap(valor) for valor in ids))
        self.assertEqual(self.servidor.busquedas[-1], "SINCE 20-Nov-2026")
        mensaje = self.cliente.get_message("imap1.777.41")
        self.assertEqual((mensaje["subject"], mensaje["receivedAt"]), ("Envio de poliza de automovil", "2026-11-20T12:00:00+00:00"))
        self.assertEqual((mensaje["sender"], mensaje["senderEmail"]), ("Aseguradora Ficticia", "envios@aseguradora-ficticia.test"))
        self.assertIn("Correo ficticio", mensaje["body"])
        [adjunto] = mensaje["attachments"]
        self.assertEqual((adjunto["filename"], adjunto["mimeType"]), ("poliza.pdf", "application/pdf"))
        data, mime, nombre = self.cliente.attachment("imap1.777.41", adjunto["id"])
        self.assertEqual((data[:5], mime, nombre), (b"%PDF-", "application/pdf", "poliza.pdf"))
        self.assertEqual(self.servidor.ultimo, ("imap.empresa-ficticia.test", 993, "ssl"))
        # El usuario de IMAP es el correo.
        self.assertEqual(self.servidor.logins[-1], (CORREO, CONTRASENA))

    def test_probar_conexion(self) -> None:
        self.assertEqual(self.cliente.probar()["mensajes"], 2)

    def test_contrasena_incorrecta_sin_repetirla(self) -> None:
        cliente = ClienteImap(datos(contrasena="otra-ficticia"), conectar=self.servidor.conectar, resolver=PUBLICO)
        with self.assertRaises(ImapSinConexion) as capturado:
            cliente.probar()
        self.assertEqual(capturado.exception.codigo, "credenciales")
        self.assertIn("Usuario o contraseña incorrectos", str(capturado.exception))
        self.assertNotIn("otra-ficticia", str(capturado.exception))
        self.assertNotIn("otra-ficticia", repr(datos(contrasena="otra-ficticia")))

    def test_sin_conexion_no_gasta_intentos(self) -> None:
        self.servidor.caido = True
        with self.assertRaises(ImapSinConexion) as capturado:
            self.cliente.buscar_ids("after:0")
        self.assertEqual(capturado.exception.codigo, "sin_conexion")

    def test_servidor_no_encontrado(self) -> None:
        def no_existe(_host: str, _puerto: int) -> list[str]:
            raise OSError("getaddrinfo failed")
        with self.assertRaises(ImapError) as capturado:
            ClienteImap(datos(servidor="imap.no-existe.test"), conectar=self.servidor.conectar, resolver=no_existe).probar()
        self.assertEqual(capturado.exception.codigo, "servidor_no_encontrado")

    def test_uidvalidity_distinto(self) -> None:
        self.servidor.uidvalidity = 778
        with self.assertRaises(ImapError):
            self.cliente.get_message("imap1.777.41")

    def test_mensaje_de_otra_cuenta_o_de_gmail_es_historico(self) -> None:
        for message_id in ("18c0ffee12345678", "imap9.777.41"):
            with self.assertRaises(ImapError) as capturado:
                self.cliente.get_message(message_id)
            self.assertEqual(capturado.exception.codigo, "historico")

    def test_validacion_del_servidor(self) -> None:
        with self.assertRaisesRegex(ImapError, "nombre de host"):
            validar_config("https://imap.empresa.test", 993, "ssl", resolver=PUBLICO)
        with self.assertRaisesRegex(ImapError, "red privada"):
            validar_config("imap.interno.test", 993, "ssl", resolver=lambda *_: ["10.0.0.5"])
        with patch.dict(os.environ, {"NEXORA_IMAP_HOSTS_PERMITIDOS": "imap.interno.test"}):
            self.assertEqual(validar_config("imap.interno.test", 993, "starttls", resolver=lambda *_: ["10.0.0.5"]), "imap.interno.test")
        with self.assertRaisesRegex(ImapError, "sin cifrado"):
            validar_config("imap.empresa.test", 143, "ninguna", resolver=PUBLICO)
        with self.assertRaisesRegex(ImapError, "puerto"):
            validar_config("imap.empresa.test", 0, "ssl", resolver=PUBLICO)

    def test_carpetas(self) -> None:
        carpetas = self.cliente.carpetas()
        self.assertEqual([(c["id"], c["nombre"], c["especial"]) for c in carpetas],
                         [("INBOX", "Bandeja de entrada", "inbox"), (ENVIADOS, "Enviados", "sent"), (ENVIOS, "Envíos", None)])
        self.assertEqual(decodificar_carpeta("Correo &AEA- casa &-"), "Correo @ casa &")

    def test_listado_por_carpeta_con_filtro_y_paginas(self) -> None:
        for uid in range(1, 8):
            self.servidor.mensajes[uid] = correo_ficticio(f"Estado de cuenta {uid}" if uid % 2 else f"Boletin {uid}", INICIO + timedelta(minutes=uid), pdf_con_texto())
        self.servidor.carpetas["INBOX"]["leidos"].add(7)
        candidato = lambda asunto, _remitente: asunto.startswith("Estado")  # noqa: E731
        primera = self.cliente.list_messages("INBOX", max_results=2, candidato=candidato)
        self.assertEqual([m["subject"] for m in primera["messages"]], ["Estado de cuenta 7", "Estado de cuenta 5"])
        self.assertEqual([m["unread"] for m in primera["messages"]], [False, True])
        # Solo se descargan completos los que pasan el filtro por encabezados.
        self.assertEqual(sorted(self.servidor.descargas), ["INBOX:5", "INBOX:7"])
        segunda = self.cliente.list_messages("INBOX", max_results=2, page_token=primera["nextPageToken"], candidato=candidato)
        self.assertEqual([m["subject"] for m in segunda["messages"]], ["Estado de cuenta 3", "Estado de cuenta 1"])
        # Lo ya descargado no se vuelve a pedir.
        self.cliente.list_messages("INBOX", max_results=2, candidato=candidato)
        self.assertEqual(len(self.servidor.descargas), 4)

    def test_mensajes_de_otra_carpeta(self) -> None:
        self.servidor.carpetas[ENVIADOS]["mensajes"][3] = correo_ficticio("Estado de cuenta reenviado", INICIO, pdf_con_texto())
        pagina = self.cliente.list_messages(ENVIADOS)
        [mensaje] = pagina["messages"]
        self.assertEqual(mensaje["id"], f"imap1.900.3.{huella_carpeta(ENVIADOS)}")
        self.assertIsNone(pagina["nextPageToken"])
        self.cliente.clear_cache()
        self.assertEqual(self.cliente.get_message(mensaje["id"])["subject"], "Estado de cuenta reenviado")
        data, _mime, _nombre = self.cliente.attachment(mensaje["id"], mensaje["attachments"][0]["id"])
        self.assertTrue(data.startswith(b"%PDF-"))
        with self.assertRaisesRegex(ImapError, "Sincronizar"):
            self.cliente.list_messages("No existe")


def solicitud(**cambios: Any) -> CuentaCorreoRequest:
    return CuentaCorreoRequest(**{"correo": CORREO, "servidor": "imap.empresa-ficticia.test", "puerto": 993, "seguridad": "ssl", **cambios})


class Almacen(unittest.TestCase):
    def test_json_cifra_la_contrasena_y_conserva_el_id(self) -> None:
        with tempfile.TemporaryDirectory() as directorio:
            ruta = Path(directorio) / "imap" / "cuentas.json"
            cuenta = CuentaCorreoJson(ruta, lambda: Cifrador(LLAVE))
            self.assertIsNone(cuenta.leer())
            publica = cuenta.guardar(solicitud(), CONTRASENA)
            self.assertNotIn("contrasena", publica)
            self.assertNotIn(CONTRASENA, ruta.read_text(encoding="utf-8"))
            self.assertEqual((cuenta.leer()["correo"], cuenta.leer()["seguridad"]), (CORREO, "ssl"))
            privada = cuenta.privada()
            self.assertEqual((privada.contrasena, privada.usuario), (CONTRASENA, CORREO))
            # Mismo buzón (otro puerto o contraseña): mismo id, los mensajes conservan sus ids.
            self.assertEqual(cuenta.guardar(solicitud(seguridad="starttls", puerto=143), "otra")["id"], publica["id"])
            self.assertEqual(cuenta.anteriores(), [])

    def test_json_otro_correo_queda_como_historico(self) -> None:
        with tempfile.TemporaryDirectory() as directorio:
            cuenta = CuentaCorreoJson(Path(directorio) / "c.json", lambda: Cifrador(LLAVE))
            primera = cuenta.guardar(solicitud(), CONTRASENA)
            segunda = cuenta.guardar(solicitud(correo="otra@empresa-ficticia.test"), CONTRASENA)
            self.assertNotEqual(primera["id"], segunda["id"])
            self.assertEqual(cuenta.anteriores(), [CORREO])
            self.assertEqual(cuenta.principal_anterior(), "otra@empresa-ficticia.test")
            # Volver al correo anterior lo saca de los históricos.
            cuenta.guardar(solicitud(), CONTRASENA)
            self.assertEqual(cuenta.anteriores(), ["otra@empresa-ficticia.test"])

    def test_json_lee_el_formato_de_varias_cuentas(self) -> None:
        with tempfile.TemporaryDirectory() as directorio:
            ruta = Path(directorio) / "c.json"
            credencial = Cifrador(LLAVE).cifrar(json.dumps({"usuario": "polizas", "contrasena": CONTRASENA, "seguridad": "ssl"}))
            ruta.write_text(json.dumps({"schema": 1, "cuentas": [
                {"id": "1", "correo": "vieja@empresa-ficticia.test", "servidor": "imap.x.test", "puerto": 993, "credencial_cifrada": credencial, "activo": False},
                {"id": "2", "correo": CORREO, "servidor": "imap.x.test", "puerto": 993, "credencial_cifrada": credencial, "activo": True},
                {"id": "3", "correo": "otra@empresa-ficticia.test", "servidor": "imap.x.test", "puerto": 993, "credencial_cifrada": credencial, "activo": True},
            ]}), encoding="utf-8")
            cuenta = CuentaCorreoJson(ruta, lambda: Cifrador(LLAVE))
            self.assertEqual((cuenta.leer()["id"], cuenta.privada().usuario), ("2", "polizas"))
            self.assertEqual(cuenta.anteriores(), ["otra@empresa-ficticia.test"])

    def test_json_sin_llave_da_error_claro(self) -> None:
        with tempfile.TemporaryDirectory() as directorio:
            cuenta = CuentaCorreoJson(Path(directorio) / "c.json", lambda: Cifrador(""))
            with self.assertRaisesRegex(LlaveCifradoInvalida, "NEXORA_LLAVE_CIFRADO"):
                cuenta.guardar(solicitud(), CONTRASENA)


class AlmacenDb(unittest.TestCase):
    """La cuenta en ``cuentas_correo`` y los documentos de la cuenta de Gmail de antes."""

    def setUp(self) -> None:
        self.motor = crear_motor("sqlite://")
        Base.metadata.create_all(self.motor)
        self.sesiones = fabrica_sesiones(self.motor)
        self.cuentas = CuentasDb(self.sesiones, Cifrador(LLAVE))
        self.documentos = DocumentosDb(self.sesiones, self.cuentas)
        self.cuenta = CuentaCorreoDb(self.sesiones, Cifrador(LLAVE))

    def tearDown(self) -> None:
        self.motor.dispose()

    def documento_de_gmail(self, correo: str) -> None:
        """Como en producción: la cuenta de Gmail (OAuth) con un documento ya guardado."""
        with self.sesiones.begin() as sesion:
            fila = CuentaCorreo(usuario_id=CuentasDb._usuario_sistema(sesion), proveedor="gmail", correo=correo, credencial_cifrada="x", activo=True)
            sesion.add(fila)
        self.documentos.actualizar(correo, "18c0ffee12345678", "1", lambda _previo: {"message_id": "18c0ffee12345678", "part_id": "1", "nombre": "estado.pdf",
                                                                                      "sha256": "0" * 64, "ruta": "x/estado.pdf"})

    def test_guarda_cifrado_en_cuentas_correo(self) -> None:
        publica = self.cuenta.guardar(solicitud(seguridad="starttls", puerto=143), CONTRASENA)
        with self.motor.connect() as conexion:
            fila = conexion.execute(sa.select(CuentaCorreo)).one()
        self.assertEqual((fila.proveedor, fila.correo, fila.servidor_imap, fila.puerto_imap), ("imap", CORREO, "imap.empresa-ficticia.test", 143))
        self.assertNotIn(CONTRASENA, fila.credencial_cifrada)
        self.assertEqual(json.loads(Cifrador(LLAVE).descifrar(fila.credencial_cifrada))["seguridad"], "starttls")
        self.assertEqual((publica["seguridad"], self.cuenta.privada().contrasena, self.cuenta.privada().usuario), ("starttls", CONTRASENA, CORREO))

    def test_mismo_correo_que_gmail_liga_sus_documentos(self) -> None:
        self.documento_de_gmail(CORREO)
        self.assertEqual(self.cuenta.principal_anterior(), CORREO)
        publica = self.cuenta.guardar(solicitud(), CONTRASENA)
        with self.motor.connect() as conexion:
            filas = conexion.execute(sa.select(CuentaCorreo.id, CuentaCorreo.proveedor)).all()
            documento = conexion.execute(sa.select(Documento.cuenta_id)).one()
        # El mismo renglón pasa a IMAP: el documento queda ligado a la configuración nueva.
        self.assertEqual(filas, [(int(publica["id"]), "imap")])
        self.assertEqual(documento.cuenta_id, int(publica["id"]))
        self.assertEqual([d["message_id"] for d in self.documentos.listar(CORREO)], ["18c0ffee12345678"])
        self.assertEqual(self.cuenta.anteriores(), [])

    def test_otro_correo_conserva_la_cuenta_de_gmail_como_historica(self) -> None:
        self.documento_de_gmail("rolando.ficticio@gmail.test")
        self.assertEqual(self.cuenta.principal_anterior(), "rolando.ficticio@gmail.test")
        self.cuenta.guardar(solicitud(), CONTRASENA)
        self.assertEqual(self.cuenta.anteriores(), ["rolando.ficticio@gmail.test"])
        self.assertEqual([d["message_id"] for d in self.documentos.listar("rolando.ficticio@gmail.test")], ["18c0ffee12345678"])
        self.assertEqual(self.cuenta.leer()["correo"], CORREO)

    def test_cambiar_de_correo_deja_una_sola_cuenta_activa(self) -> None:
        primera = self.cuenta.guardar(solicitud(), CONTRASENA)
        segunda = self.cuenta.guardar(solicitud(correo="otra@empresa-ficticia.test"), CONTRASENA)
        self.assertNotEqual(primera["id"], segunda["id"])
        with self.motor.connect() as conexion:
            activas = conexion.execute(sa.select(CuentaCorreo.correo).where(CuentaCorreo.activo.is_(True))).scalars().all()
        self.assertEqual(activas, ["otra@empresa-ficticia.test"])
        self.assertEqual(self.cuenta.anteriores(), [CORREO])
        # Volver al primero reutiliza su renglón.
        self.assertEqual(self.cuenta.guardar(solicitud(), CONTRASENA)["id"], primera["id"])


class CicloImap:
    """El ciclo automático de siempre, leyendo de IMAP (modo manual, reglas sin IA). Subclases: json y db."""

    def armar(self, recepcion: ServicioRecepcion) -> None:
        self.modo = patch.dict(os.environ, {"NEXORA_MODO_PREDETERMINADO": "manual"})
        self.modo.start()
        self.addCleanup(self.modo.stop)
        self.ahora = INICIO + timedelta(days=1)
        self.recepcion = recepcion
        self.servidor = ServidorImapFalso()
        self.cliente = ClienteImap(datos(), conectar=self.servidor.conectar, resolver=PUBLICO)
        self.gemini = GeminiFalso()
        self.almacen = AlmacenExtracciones(self.raiz / "extracciones")
        plantillas = AlmacenPlantillas(self.raiz / "plantillas")
        tipos = AlmacenTipos(self.raiz / "tipos", plantillas)
        autos = next(tipo for tipo in tipos.leer(CORREO) if tipo["codigo"] == "A")
        tipos.guardar_tipo(CORREO, TipoRequest.model_validate({**autos, "campos": campos_auto(), "seccion": {"nombre": "Coberturas"}}), autos["id"])
        self.extractor = ExtractorAutomatico(self.raiz / "automatico", self.cliente, self.gemini, self.almacen, reloj=lambda: self.ahora, recepcion=recepcion,
                                             plantillas=plantillas, tipos=tipos)
        with patch.object(ExtractorAutomatico, "revisar_ahora", return_value=True):
            self.extractor.configurar(CORREO, True)

    def llega(self, uid: int, adjunto: bytes | None, asunto: str = "Envio de poliza de automovil") -> None:
        self.servidor.mensajes[uid] = correo_ficticio(asunto, self.ahora + timedelta(minutes=uid), adjunto)

    def test_extrae_lo_que_llega_por_imap(self) -> None:
        self.llega(1, pdf_auto())
        self.llega(2, pdf_auto([l for l in LINEAS_AUTO if not l.startswith("Placas")]))
        self.ahora += timedelta(hours=1)
        resumen = self.extractor.ejecutar_ciclo()
        self.assertEqual((resumen["correos_encontrados"], resumen["extraidos"]), (2, 2))
        self.assertEqual(self.recepcion.estado(self.recepcion.documentos.obtener(CORREO, "imap1.777.1", "2")), ("extraido", None))
        self.assertEqual(self.recepcion.estado(self.recepcion.documentos.obtener(CORREO, "imap1.777.2", "2")), ("requiere_revision", "campos_faltantes"))
        self.assertEqual(self.gemini.llamadas, [])

    def test_sin_conexion_no_gasta_intentos_y_se_reintenta(self) -> None:
        self.llega(1, pdf_auto())
        self.ahora += timedelta(hours=1)
        self.servidor.caido = True
        self.assertEqual(self.extractor.ejecutar_ciclo()["resultado"], "error")
        self.servidor.caido = False
        self.assertEqual(self.extractor.ejecutar_ciclo()["extraidos"], 1)

    def test_cambio_de_cuenta_no_reprocesa_lo_anterior(self) -> None:
        """De la cuenta de Gmail a IMAP con el mismo correo: lo que ya estaba no se vuelve a extraer ni a enviar."""
        self.extractor._anotar(CORREO, "18c0ffee12345678__1", estado="pendiente", intentos=1, proximo_intento=(self.ahora + timedelta(minutes=5)).isoformat())
        self.llega(1, pdf_auto())  # ya estaba en el buzón (la cuenta de Gmail ya lo había visto)
        self.ahora += timedelta(hours=1)
        self.extractor.cambio_de_cuenta(CORREO, es_de_la_cuenta=lambda message_id: message_id.startswith("imap1."))
        estado = self.extractor._leer(CORREO)
        self.assertEqual(estado["activado_en"], self.ahora.isoformat(timespec="seconds"))
        self.assertEqual((estado["adjuntos"]["18c0ffee12345678__1"]["estado"], estado["adjuntos"]["18c0ffee12345678__1"]["causa"]), ("omitido", "cuenta_anterior"))
        self.ahora += timedelta(minutes=1)
        self.llega(2, pdf_auto())  # llega después del cambio
        self.ahora += timedelta(hours=1)
        resumen = self.extractor.ejecutar_ciclo()
        self.assertEqual((resumen["resultado"], resumen["extraidos"]), ("ok", 1))
        self.assertIsNone(self.recepcion.documentos.obtener(CORREO, "imap1.777.1", "2"))
        self.assertIsNotNone(self.recepcion.documentos.obtener(CORREO, "imap1.777.2", "2"))

    def test_otro_correo_hereda_activo_y_envio(self) -> None:
        nuevo = "otra@empresa-ficticia.test"
        self.extractor.cambio_de_cuenta(nuevo, es_de_la_cuenta=lambda _m: False, ajustes_de=CORREO)
        estado = self.extractor._leer(nuevo)
        self.assertTrue(estado["activo"])
        self.assertEqual(estado["activado_en"], self.ahora.isoformat(timespec="seconds"))


class CicloImapJson(CicloImap, unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self.armar(ServicioRecepcion(DocumentosJson(self.raiz / "d"), EventosJson(self.raiz / "e"), AlmacenOriginales(self.raiz / "o")))

    def tearDown(self) -> None:
        self.extractor.detener(espera=1)
        self.tmp.cleanup()


class CicloImapDb(CicloImap, unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self.motor = crear_motor("sqlite://")
        Base.metadata.create_all(self.motor)
        self.sesiones = fabrica_sesiones(self.motor)
        cuentas = CuentasDb(self.sesiones, Cifrador(LLAVE))
        # La cuenta ya configurada (como al guardarla en Correos → Correo): sus documentos se ligan a ella.
        CuentaCorreoDb(self.sesiones, Cifrador(LLAVE)).guardar(solicitud(), CONTRASENA)
        self.armar(ServicioRecepcion(DocumentosDb(self.sesiones, cuentas), EventosDb(self.sesiones, cuentas), AlmacenOriginales(self.raiz / "o")))

    def tearDown(self) -> None:
        self.extractor.detener(espera=1)
        self.motor.dispose()
        self.tmp.cleanup()

    def test_documento_ligado_a_la_cuenta_imap(self) -> None:
        self.llega(1, pdf_auto())
        self.ahora += timedelta(hours=1)
        self.extractor.ejecutar_ciclo()
        with self.sesiones() as sesion:
            documento = sesion.scalars(sa.select(Documento)).one()
            proveedor = sesion.scalars(sa.select(CuentaCorreo.proveedor).where(CuentaCorreo.id == documento.cuenta_id)).one()
        self.assertEqual((documento.message_id, proveedor), ("imap1.777.1", "imap"))


class Api(unittest.TestCase):
    """Endpoints con el main real; la cuenta en un archivo temporal y el servidor IMAP simulado."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.servidor = ServidorImapFalso()
        self.servidor.mensajes[5] = correo_ficticio("Estado de cuenta noviembre", INICIO, pdf_con_texto())
        self.servidor.mensajes[6] = correo_ficticio("Boletin semanal", INICIO + timedelta(hours=1), None)
        self.repo = CuentaCorreoJson(Path(self.tmp.name) / "imap.json", lambda: Cifrador(LLAVE))
        self.parches = [
            patch.object(main.repositorios, "cuenta_correo", self.repo),
            patch.object(main.correo, "_repositorio", lambda: self.repo),
            patch.object(ClienteImap.__init__, "__defaults__", (self.servidor.conectar, PUBLICO)),
            patch.object(main.automatico, "raiz", Path(self.tmp.name) / "automatico"),
        ]
        for parche in self.parches:
            parche.start()
        main.correo.recargar()
        self.api = TestClient(main.app)
        self.cuerpo = {"correo": CORREO, "servidor": "imap.empresa-ficticia.test", "puerto": 993, "seguridad": "ssl", "contrasena": CONTRASENA}

    def tearDown(self) -> None:
        for parche in reversed(self.parches):
            parche.stop()
        main.correo.recargar()
        main.automatico._cuenta_conocida = None
        self.tmp.cleanup()

    def guardar(self, **cambios: Any) -> Any:
        return self.api.put("/api/correo/configuracion", json={**self.cuerpo, **cambios})

    def test_sin_cuenta(self) -> None:
        self.assertEqual(self.api.get("/api/correo/estado").json(), {"connected": False, "configurada": False, "provider": "imap", "email": None})
        self.assertEqual(self.api.get("/api/correo/mensajes").status_code, 401)
        configuracion = self.api.get("/api/correo/configuracion").json()
        self.assertIsNone(configuracion["cuenta"])
        self.assertEqual((configuracion["ayuda"]["gmail"]["servidor"], configuracion["ayuda"]["gmail"]["puerto"]), ("imap.gmail.com", 993))

    def test_guardar_prueba_antes_y_nunca_devuelve_la_contrasena(self) -> None:
        with self.assertLogs("nexora", level=logging.DEBUG) as registros:
            malo = self.guardar(contrasena="equivocada-ficticia")
            self.assertEqual(malo.status_code, 422)
            self.assertEqual(malo.json()["detail"]["code"], "credenciales")
            self.assertIn("Usuario o contraseña incorrectos", malo.json()["detail"]["message"])
            self.assertNotIn("equivocada-ficticia", malo.text)
            self.assertIsNone(self.api.get("/api/correo/configuracion").json()["cuenta"])  # no se guardó
            with patch.object(ClienteImap.__init__, "__defaults__", (self.servidor.conectar, lambda *_: (_ for _ in ()).throw(OSError("sin dns")))):
                sin_servidor = self.guardar(servidor="imap.no-existe.test")
            self.assertEqual((sin_servidor.status_code, sin_servidor.json()["detail"]["code"]), (422, "servidor_no_encontrado"))
            self.assertIn("Servidor no encontrado", sin_servidor.json()["detail"]["message"])
            bueno = self.guardar()
            self.assertEqual(bueno.status_code, 200, bueno.text)
            self.assertEqual(bueno.json()["mensaje"], "Configuración guardada")
            self.assertNotIn("contrasena", bueno.json()["cuenta"])
        self.assertNotIn(CONTRASENA, "\n".join(registros.output))
        self.assertNotIn(CONTRASENA, (Path(self.tmp.name) / "imap.json").read_text(encoding="utf-8"))
        self.assertNotIn(CONTRASENA, self.api.get("/api/correo/configuracion").text)
        self.assertEqual(self.api.get("/api/correo/estado").json(), {"connected": True, "configurada": True, "provider": "imap", "email": CORREO, "cuentaId": cuenta_id(CORREO)})

    def test_editar_sin_contrasena_conserva_la_guardada(self) -> None:
        sin_contrasena = self.guardar(contrasena="")
        self.assertEqual((sin_contrasena.status_code, sin_contrasena.json()["detail"]["code"]), (422, "falta_contrasena"))
        self.assertEqual(self.guardar().status_code, 200)
        self.servidor.logins.clear()
        editado = self.guardar(contrasena=None, seguridad="starttls", puerto=143)
        self.assertEqual(editado.status_code, 200, editado.text)
        self.assertEqual(self.servidor.logins, [(CORREO, CONTRASENA)])
        self.assertEqual((editado.json()["cuenta"]["seguridad"], editado.json()["cuenta"]["puerto"]), ("starttls", 143))
        self.assertEqual(self.repo.privada().contrasena, CONTRASENA)

    def test_comprobar_conexion_sin_guardar(self) -> None:
        probar = lambda **cambios: self.api.post("/api/correo/probar", json={**self.cuerpo, **cambios})  # noqa: E731
        bien = probar()
        self.assertEqual(bien.status_code, 200, bien.text)
        self.assertEqual((bien.json()["ok"], bien.json()["mensaje"], bien.json()["mensajes"]), (True, "Conexión correcta", 2))
        self.assertIsNone(self.api.get("/api/correo/configuracion").json()["cuenta"])  # no guardó nada
        self.assertNotIn(CONTRASENA, bien.text)
        malo = probar(contrasena="equivocada-ficticia")
        self.assertEqual((malo.status_code, malo.json()["detail"]["code"]), (422, "credenciales"))
        self.assertTrue(malo.json()["detail"]["message"].startswith("Usuario o contraseña incorrectos"))
        self.assertNotIn("equivocada-ficticia", malo.text)

        def sin_dns(host: str, _puerto: int) -> list[str]:
            raise OSError("getaddrinfo failed")
        with patch.object(ClienteImap.__init__, "__defaults__", (self.servidor.conectar, sin_dns)):
            mal_escrito = probar(servidor="imap-gmail.com")
        self.assertEqual((mal_escrito.status_code, mal_escrito.json()["detail"]["code"]), (422, "servidor_no_encontrado"))
        self.assertTrue(mal_escrito.json()["detail"]["message"].startswith("Servidor no encontrado: «imap-gmail.com»"))
        # Con la cuenta guardada, la contraseña vacía usa la guardada.
        self.assertEqual(self.guardar().status_code, 200)
        self.assertEqual(probar(contrasena="").json()["mensaje"], "Conexión correcta")

    def test_error_de_validacion_no_repite_la_contrasena(self) -> None:
        respuesta = self.guardar(puerto=0)
        self.assertEqual(respuesta.status_code, 422)
        self.assertNotIn(CONTRASENA, respuesta.text)
        self.assertEqual(self.guardar(seguridad="ninguna").status_code, 422)

    def test_bitacora_con_quien_y_sin_contrasena(self) -> None:
        self.guardar()
        self.guardar(contrasena="", puerto=993, seguridad="ssl", servidor="imap.empresa-ficticia.test")
        self.guardar(correo="otra@empresa-ficticia.test")
        eventos = self.api.get("/api/eventos", params={"etapa": "configuracion"}).json()["eventos"]
        self.assertEqual([e["codigo"] for e in eventos], ["correo_cambiado", "correo_actualizado", "correo_configurado"])
        self.assertTrue(all(e["usuario"] == "sistema" for e in eventos))
        self.assertEqual(eventos[2]["detalle"]["cambios"], ["correo", "servidor", "puerto", "seguridad", "contrasena"])
        self.assertEqual(eventos[1]["detalle"]["cambios"], [])
        self.assertIn(CORREO, eventos[0]["mensaje"])
        self.assertNotIn(CONTRASENA, json.dumps(eventos))
        # Aparecen también en la bitácora completa del administrador.
        self.assertIn("correo_configurado", [e["codigo"] for e in self.api.get("/api/eventos").json()["eventos"]])

    def test_carpetas_sincronizar_mensajes_y_adjuntos(self) -> None:
        self.guardar()
        self.servidor.carpetas[ENVIADOS]["mensajes"][3] = correo_ficticio("Estado de cuenta reenviado", INICIO, pdf_con_texto())
        carpetas = self.api.get("/api/correo/carpetas").json()["carpetas"]
        self.assertEqual([c["nombre"] for c in carpetas], ["Bandeja de entrada", "Enviados", "Envíos"])
        listado = self.api.get("/api/correo/mensajes", params={"carpeta": "INBOX"}).json()
        self.assertEqual([m["subject"] for m in listado["messages"]], ["Estado de cuenta noviembre"])
        self.assertTrue(listado["messages"][0]["unread"])
        todos = self.api.get("/api/correo/mensajes", params={"carpeta": "INBOX", "filtro": "todos"}).json()
        self.assertEqual(len(todos["messages"]), 2)
        enviados = self.api.get("/api/correo/mensajes", params={"carpeta": ENVIADOS}).json()["messages"]
        mensaje = self.api.get(f"/api/correo/mensajes/{enviados[0]['id']}").json()
        self.assertEqual(mensaje["subject"], "Estado de cuenta reenviado")
        adjunto = self.api.get(f"/api/correo/mensajes/{mensaje['id']}/adjuntos/{mensaje['attachments'][0]['id']}")
        self.assertTrue(adjunto.content.startswith(b"%PDF-"))
        # Una carpeta nueva aparece al sincronizar.
        self.servidor.carpetas["Polizas"] = {"validez": 902, "mensajes": {}, "leidos": set()}
        self.assertNotIn("Polizas", [c["id"] for c in self.api.get("/api/correo/carpetas").json()["carpetas"]])
        self.assertIn("Polizas", [c["id"] for c in self.api.post("/api/correo/sincronizar").json()["carpetas"]])
        self.assertEqual(self.api.get("/api/correo/mensajes", params={"carpeta": "No existe"}).status_code, 404)
        # La bandeja y la captura manual funcionan con la cuenta.
        self.assertEqual(self.api.get("/api/bandeja").status_code, 200)

    def test_mensaje_de_la_cuenta_de_gmail_es_historico(self) -> None:
        self.guardar()
        respuesta = self.api.get("/api/correo/mensajes/18c0ffee12345678")
        self.assertEqual(respuesta.status_code, 410)
        self.assertIn("histórico", respuesta.json()["detail"])

    def test_cambiar_de_correo_copia_la_configuracion_y_conserva_el_historico(self) -> None:
        self.guardar()
        origen = main.settings.tipos_documento_path / f"{cuenta_id(CORREO)}.json"
        destino = main.settings.tipos_documento_path / f"{cuenta_id('otra@empresa-ficticia.test')}.json"
        origen.parent.mkdir(parents=True, exist_ok=True)
        origen.write_text('{"tipos": []}', encoding="utf-8")
        self.addCleanup(lambda: [ruta.unlink(missing_ok=True) for ruta in (origen, destino)])
        self.assertEqual(self.guardar(correo="otra@empresa-ficticia.test").status_code, 200)
        self.assertEqual(destino.read_text(encoding="utf-8"), '{"tipos": []}')
        self.assertEqual(self.repo.anteriores(), [CORREO])
        self.assertEqual(main._correos(), ["otra@empresa-ficticia.test", CORREO])

    def test_solo_administradores(self) -> None:
        for metodo in ("GET", "PUT"):
            self.assertEqual(acceso_http.nivel_de(metodo, "/api/correo/configuracion"), ("correo.cuenta",))
        self.assertEqual(acceso_http.nivel_de("POST", "/api/correo/probar"), ("correo.cuenta",))
        self.assertIn("correo.cuenta", pestanas.SOLO_ADMIN)
        self.assertFalse(acceso_http.permitido(("correo.cuenta",), "operador", pestanas.ASIGNABLES))
        self.assertTrue(acceso_http.permitido(acceso_http.nivel_de("GET", "/api/correo/mensajes"), "operador", ["correos"]))


class Proxy(unittest.TestCase):
    def test_sin_cuenta_es_sin_conexion(self) -> None:
        cliente = ClienteCorreo(lambda: type("Repo", (), {"privada": lambda self: None})())
        with self.assertRaises(ImapSinConexion) as capturado:
            cliente.profile()
        self.assertEqual(capturado.exception.codigo, "sin_cuenta")
        self.assertFalse(cliente.es_de_la_cuenta("imap1.777.1"))


if __name__ == "__main__":
    unittest.main()
