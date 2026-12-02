"""Cliente IMAP de la cuenta de correo de Nexora (adaptación de ``singularity/backend/app/imap_service.py``).

Nexora lee el correo de UNA sola cuenta, siempre por IMAP (también Gmail, con una contraseña de aplicación). Del
proyecto anterior se toman la validación del servidor (nombre de host, puerto, SSL/STARTTLS, sin URLs y sin redes
privadas salvo las autorizadas), la conexión con ``imaplib`` y los ids estables con UIDVALIDITY + UID.

``ClienteImap`` tiene la interfaz que el ciclo automático y la API esperan (``profile``, ``buscar_ids``,
``get_message``, ``attachment``, ``list_messages``): así el ciclo automático, "Revisar ahora", la bandeja, la Bandeja
de captura manual, los reintentos y los envíos funcionan igual que cuando el correo se leía con la API de Gmail.

Ids de mensaje: ``imap<cuenta>.<uidvalidity>.<uid>`` en la Bandeja de entrada (INBOX) y
``imap<cuenta>.<uidvalidity>.<uid>.<carpeta>`` en otra carpeta, donde ``<carpeta>`` son 8 caracteres de la huella
del nombre de la carpeta (el nombre real se vuelve a buscar en el servidor).

La contraseña nunca se registra en logs ni se devuelve: se guarda cifrada con Fernet (``cuenta_correo``) y solo
viaja en memoria hasta ``login``. Los mensajes de error se arman sin ella.
"""

from __future__ import annotations

import base64
import email.utils
import hashlib
import html
import imaplib
import ipaddress
import logging
import mimetypes
import os
import re
import socket
import ssl
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email import policy
from email.header import decode_header, make_header
from email.message import Message
from email.parser import BytesParser
from typing import Any, Callable

from . import cuerpo_html
from .adjuntos import TIPOS_DOCUMENTALES, nombre_seguro
from .gmail import GmailNotConnectedError, validate_attachment_payload
from .tiempos import etapa

logger = logging.getLogger("nexora.imap")

SEGURIDADES = ("ssl", "starttls", "ninguna")
TIMEOUT_SEGUNDOS = 30
MAX_MENSAJE_BYTES = 30 * 1024 * 1024
MAX_EN_MEMORIA = 20
# Resúmenes de mensajes (sin los adjuntos): el contenido de un mensaje IMAP no cambia, se pide una sola vez.
MAX_RESUMENES = 500
# Al listar una carpeta se revisan los encabezados en lotes; como máximo ``MAX_ESCANEO`` por página.
LOTE_ENCABEZADOS = 50
MAX_ESCANEO = 500
MAX_CUERPO_TEXTO = 20_000
INBOX = "INBOX"
ID_IMAP = re.compile(r"^imap(\d{1,12})\.(\d{1,20})\.(\d{1,20})(?:\.([0-9a-f]{8}))?$")
MESES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# Carpetas especiales (RFC 6154) en el orden en que se muestran después de la Bandeja de entrada.
ESPECIALES = ("\\sent", "\\drafts", "\\all", "\\flagged", "\\important", "\\junk", "\\trash")
# El ciclo automático lee TODAS las carpetas (también Spam) menos Papelera, Borradores y Enviados.
EXCLUIDAS_LECTURA = {"trash", "drafts", "sent"}
# Servidores sin SPECIAL-USE (RFC 6154): las mismas carpetas se reconocen por su nombre (último tramo, sin mayúsculas).
NOMBRES_EXCLUIDOS = {
    "trash", "deleted", "deleted items", "deleted messages", "papelera", "elementos eliminados", "eliminados", "bin",
    "drafts", "draft", "borradores", "borrador",
    "sent", "sent items", "sent mail", "sent messages", "enviados", "elementos enviados", "correo enviado", "mensajes enviados",
}


class ImapError(RuntimeError):
    """Error de configuración o de la conversación con el servidor (mensaje para la persona, sin contraseña).

    ``codigo`` permite a la pantalla explicar el motivo: ``servidor_no_encontrado``, ``servidor_invalido``,
    ``red_privada``, ``carpeta``, ``historico``…"""

    def __init__(self, mensaje: str, codigo: str = "error") -> None:
        super().__init__(mensaje)
        self.codigo = codigo


class ImapSinConexion(GmailNotConnectedError):
    """No se pudo conectar o entrar al servidor IMAP (o no hay cuenta configurada): para el ciclo es como "sin
    conexión" (no gasta intentos). ``codigo``: ``sin_cuenta``, ``sin_conexion`` o ``credenciales``."""

    def __init__(self, mensaje: str, codigo: str = "sin_conexion") -> None:
        super().__init__(mensaje)
        self.codigo = codigo


def es_id_imap(message_id: str) -> bool:
    return bool(ID_IMAP.fullmatch(message_id or ""))


def cuenta_de_id(message_id: str) -> str | None:
    coincidencia = ID_IMAP.fullmatch(message_id or "")
    return coincidencia.group(1) if coincidencia else None


def huella_carpeta(nombre: str) -> str:
    return hashlib.sha256(nombre.encode("utf-8")).hexdigest()[:8]


def decodificar_carpeta(nombre: str) -> str:
    """Nombre de carpeta en UTF-7 modificado de IMAP (RFC 3501): ``Env&AO0-os`` → ``Envíos``."""
    def _parte(coincidencia: re.Match[str]) -> str:
        texto = coincidencia.group(1)
        if not texto:
            return "&"
        texto = texto.replace(",", "/")
        try:
            return base64.b64decode(texto + "=" * (-len(texto) % 4)).decode("utf-16-be")
        except Exception:
            return coincidencia.group(0)
    return re.sub(r"&([A-Za-z0-9+,]*)-", _parte, nombre)


def citar(nombre: str) -> str:
    """Nombre de carpeta entre comillas para SELECT (espacios, corchetes, barras)."""
    return '"' + nombre.replace("\\", "\\\\").replace('"', '\\"') + '"'


def hosts_permitidos() -> set[str]:
    """Servidores en red privada autorizados (``NEXORA_IMAP_HOSTS_PERMITIDOS``), p. ej. un IMAP interno de la empresa."""
    return {valor.strip().lower().rstrip(".") for valor in os.getenv("NEXORA_IMAP_HOSTS_PERMITIDOS", "").split(",") if valor.strip()}


def validar_config(servidor: str, puerto: int, seguridad: str, *, resolver: Callable[[str, int], list[str]] | None = None) -> str:
    """Valida servidor, puerto y seguridad (como ``validate_config`` del proyecto anterior). Devuelve el host limpio."""
    host = str(servidor or "").strip().lower().rstrip(".")
    if not host or len(host) > 253 or any(caracter.isspace() for caracter in host):
        raise ImapError("El servidor IMAP no es valido.", "servidor_invalido")
    if "://" in host or "/" in host or "@" in host:
        raise ImapError("El servidor IMAP debe ser un nombre de host (imap.empresa.com), no una URL ni un correo.", "servidor_invalido")
    if seguridad not in SEGURIDADES:
        raise ImapError("La seguridad IMAP debe ser ssl, starttls o ninguna.", "servidor_invalido")
    if not isinstance(puerto, int) or not 1 <= puerto <= 65535:
        raise ImapError("El puerto IMAP no es valido (1 a 65535).", "servidor_invalido")
    resolver = resolver or _resolver
    try:
        direcciones = {ipaddress.ip_address(valor) for valor in resolver(host, puerto)}
    except (OSError, ValueError) as error:
        raise ImapError(f"Servidor no encontrado: no existe «{host}». Revisa el nombre del servidor.", "servidor_no_encontrado") from error
    if not direcciones:
        raise ImapError(f"Servidor no encontrado: «{host}» no tiene direcciones disponibles.", "servidor_no_encontrado")
    permitido = host in hosts_permitidos()
    for direccion in direcciones:
        restringida = direccion.is_private or direccion.is_loopback or direccion.is_link_local or direccion.is_reserved or direccion.is_multicast
        if restringida and not permitido and not (seguridad == "ninguna" and direccion.is_loopback):
            raise ImapError("El servidor IMAP apunta a una red privada no autorizada (agregalo a NEXORA_IMAP_HOSTS_PERMITIDOS).", "red_privada")
    if seguridad == "ninguna" and not all(direccion.is_loopback for direccion in direcciones):
        raise ImapError("IMAP sin cifrado solo se permite en este equipo (127.0.0.1). Usa SSL o STARTTLS.", "servidor_invalido")
    return host


def _resolver(host: str, puerto: int) -> list[str]:
    return [item[4][0] for item in socket.getaddrinfo(host, puerto, type=socket.SOCK_STREAM)]


def conectar_imaplib(host: str, puerto: int, seguridad: str) -> Any:
    """Conexión real con ``imaplib`` (en las pruebas se usa un servidor simulado)."""
    contexto = ssl.create_default_context()
    if seguridad == "ssl":
        return imaplib.IMAP4_SSL(host, puerto, ssl_context=contexto, timeout=TIMEOUT_SEGUNDOS)
    conexion = imaplib.IMAP4(host, puerto, timeout=TIMEOUT_SEGUNDOS)
    if seguridad == "starttls":
        conexion.starttls(ssl_context=contexto)
    return conexion


def _texto_encabezado(valor: Any) -> str:
    if not valor:
        return ""
    try:
        return str(make_header(decode_header(str(valor)))).strip()
    except Exception:
        return str(valor).strip()


def _bytes_de(datos: Any) -> bytes:
    for item in datos or []:
        if isinstance(item, tuple) and len(item) > 1 and isinstance(item[1], (bytes, bytearray)):
            return bytes(item[1])
    return b""


# Tipos viejos o no estándar que mandan algunos clientes de correo (Outlook: image/x-png) → el tipo estándar.
ALIAS_TIPOS = {"image/x-png": "image/png", "image/pjpeg": "image/jpeg", "image/jpg": "image/jpeg", "application/x-pdf": "application/pdf"}
# Firma S/MIME (smime.p7s): no es un documento; ni siquiera se lista.
TIPOS_FIRMA = {"application/pkcs7-signature", "application/x-pkcs7-signature"}


def tipo_de(nombre: str, declarado: str) -> str:
    """Tipo del adjunto: el declarado (con su alias estándar) o, si es genérico (``application/octet-stream``), el de
    la extensión (un PDF que llega como octet-stream se reconoce por ``.pdf``)."""
    declarado = (declarado or "").lower()
    if declarado and declarado != "application/octet-stream":
        return ALIAS_TIPOS.get(declarado, declarado)
    return mimetypes.guess_type(nombre)[0] or declarado or "application/octet-stream"


def es_firma(parte: Message, nombre: str = "") -> bool:
    return parte.get_content_type().lower() in TIPOS_FIRMA or nombre.lower().endswith(".p7s")


def _nombre_y_tipo(parte: Message) -> tuple[str, str]:
    """Nombre saneado (sin saltos de línea ni rutas; RFC 2047/2231 decodificados) y tipo del adjunto."""
    declarado = parte.get_content_type()
    try:
        crudo = parte.get_filename()
    except Exception:
        crudo = None
    nombre = nombre_seguro(crudo, declarado)
    return nombre, tipo_de(nombre, declarado)


def _partes(mensaje: Message) -> list[tuple[str, Message]]:
    """Partes hoja del mensaje, numeradas (``part-1``…), igual que ``_parts`` del proyecto anterior."""
    return [(f"part-{indice}", parte) for indice, parte in enumerate(mensaje.walk(), start=1) if not parte.is_multipart()]


def _cuerpo_html(mensaje: Message) -> tuple[str | None, dict[str, Message]]:
    """(HTML del cuerpo, {cid: parte inline que el HTML usa}). Sin cuerpo HTML: (None, {})."""
    parte_html = None
    try:
        parte_html = mensaje.get_body(preferencelist=("html",))  # type: ignore[attr-defined]
    except Exception:
        parte_html = None
    if parte_html is None or parte_html.get_content_disposition() == "attachment":
        return None, {}
    try:
        html_texto = parte_html.get_content()
    except Exception:
        contenido = parte_html.get_payload(decode=True)
        html_texto = contenido.decode("utf-8", errors="replace") if isinstance(contenido, bytes) else ""
    referenciados = cuerpo_html.cids_referenciados(html_texto)
    inline: dict[str, Message] = {}
    for _parte_id, parte in _partes(mensaje):
        cid = cuerpo_html.normalizar_cid(str(parte.get("Content-ID") or ""))
        # Si el HTML la usa con cid: es parte del cuerpo aunque el cliente la marque como "attachment" (Outlook lo hace).
        if cid and cid in referenciados and parte.get_content_maintype() == "image":
            inline[cid] = parte
    return html_texto, inline


def _texto_plano(mensaje: Message) -> str:
    """Texto del correo para la vista de detalle: la parte de texto o, si no hay, el HTML sin etiquetas."""
    for preferencia in ("plain", "html"):
        try:
            parte = mensaje.get_body(preferencelist=(preferencia,))  # type: ignore[attr-defined]
        except Exception:
            parte = None
        if parte is None or parte.get_content_disposition() == "attachment":
            continue
        try:
            texto = str(parte.get_content())
        except Exception:
            contenido = parte.get_payload(decode=True)
            texto = contenido.decode("utf-8", errors="replace") if isinstance(contenido, bytes) else ""
        if preferencia == "html":
            # Sin <head>/<title>/<style>/<script>/<xml> ni comentarios (el XML de Outlook va en comentarios condicionales).
            sin_bloques = re.sub(r"(?is)<(head|title|script|style|xml)\b[^>]*>.*?</\1\s*>", " ", re.sub(r"(?s)<!--.*?-->", " ", texto))
            texto = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", sin_bloques)))
        return texto.strip()[:MAX_CUERPO_TEXTO]
    return ""


_LISTA = re.compile(rb'^\((?P<flags>[^)]*)\)\s+(?P<delim>NIL|"(?:[^"\\]|\\.)*")\s+(?P<nombre>.*)$', re.IGNORECASE)


def _carpetas_de(datos: Any) -> list[tuple[set[str], str]]:
    """Respuesta de LIST → [(atributos en minúsculas, nombre crudo de la carpeta)]."""
    salida: list[tuple[set[str], str]] = []
    for item in datos or []:
        if item is None:
            continue
        linea, literal = (item[0], item[1]) if isinstance(item, tuple) else (item, None)
        if isinstance(linea, str):
            linea = linea.encode("utf-8")
        coincidencia = _LISTA.match(bytes(linea).strip())
        if not coincidencia:
            continue
        crudo = bytes(literal) if isinstance(literal, (bytes, bytearray)) else coincidencia.group("nombre").strip()
        if literal is None and crudo.startswith(b'"') and crudo.endswith(b'"') and len(crudo) >= 2:
            crudo = re.sub(rb"\\(.)", rb"\1", crudo[1:-1])
        nombre = crudo.decode("utf-8", errors="replace")
        if nombre:
            salida.append(({atributo.lower() for atributo in coincidencia.group("flags").decode("ascii", "ignore").split()}, nombre))
    return salida


def _encabezados_de(datos: Any) -> dict[str, dict[str, Any]]:
    """Respuesta de ``UID FETCH (UID FLAGS BODY.PEEK[HEADER.FIELDS (...)])`` → {uid: {asunto, remitente, flags}}."""
    salida: dict[str, dict[str, Any]] = {}
    ultimo: dict[str, Any] | None = None
    for item in datos or []:
        if isinstance(item, tuple):
            meta = bytes(item[0]) if isinstance(item[0], (bytes, bytearray)) else str(item[0]).encode()
            uid = re.search(rb"UID (\d+)", meta)
            if uid is None:
                ultimo = None
                continue
            encabezados = BytesParser(policy=policy.default).parsebytes(bytes(item[1]) if isinstance(item[1], (bytes, bytearray)) else b"", headersonly=True)
            ultimo = {"asunto": _texto_encabezado(encabezados.get("Subject")), "remitente": _texto_encabezado(encabezados.get("From")),
                      "message_id": normalizar_message_id(encabezados.get("Message-ID")), "fecha": _fecha_encabezado(encabezados.get("Date")), "flags": meta}
            salida[uid.group(1).decode()] = ultimo
        elif isinstance(item, (bytes, bytearray)) and ultimo is not None:
            # Algunos servidores mandan FLAGS después del literal.
            ultimo["flags"] = ultimo["flags"] + bytes(item)
    for valor in salida.values():
        flags = re.search(rb"FLAGS \(([^)]*)\)", valor["flags"])
        valor["leido"] = bool(flags and b"\\seen" in flags.group(1).lower())
        valor["borrador"] = bool(flags and b"\\draft" in flags.group(1).lower())
        # Gmail (X-GM-EXT-1): etiquetas del mensaje; en «Todos» un enviado lleva \Sent y un borrador \Draft.
        etiquetas = re.search(rb"X-GM-LABELS \(([^)]*)\)", valor["flags"])
        # Gmail las manda como ("\\Inbox" "\\Sent" Importante): entre comillas, la barra va escapada.
        valor["etiquetas"] = ({_etiqueta(e) for e in re.findall(rb'"(?:[^"\\]|\\.)*"|\S+', etiquetas.group(1))} if etiquetas else set())
        del valor["flags"]
    return salida


def _etiqueta(crudo: bytes) -> str:
    if len(crudo) >= 2 and crudo.startswith(b'"') and crudo.endswith(b'"'):
        # En una cadena entre comillas de IMAP solo se escapan \\ y \" (RFC 3501).
        crudo = re.sub(rb'\\([\\"])', rb"\1", crudo[1:-1])
    return crudo.decode("utf-8", "replace").lower()


def es_enviado_o_borrador(info: dict[str, Any], cuenta: str) -> bool:
    """En «Todos» (\\All) también están los enviados y los borradores: se reconocen por la marca \\Draft, por las
    etiquetas de Gmail (\\Sent, \\Draft) o, si el servidor no las da, porque el remitente es la propia cuenta (una
    copia enviada a uno mismo también llega a la Bandeja de entrada, que se lee primero)."""
    if info.get("borrador"):
        return True
    if (info.get("etiquetas") or set()) & {"\\sent", "\\draft", "\\drafts"}:
        return True
    remitente = email.utils.parseaddr(str(info.get("remitente") or ""))[1].strip().lower()
    return bool(remitente) and remitente == (cuenta or "").strip().lower()


def normalizar_message_id(valor: Any) -> str | None:
    """Message-ID del encabezado (``<abc@servidor>``) sin espacios ni ``<>`` y en minúsculas; None si no trae."""
    texto = re.sub(r"\s+", "", str(valor or "")).strip("<>").lower()
    return texto[:300] or None


def _fecha_encabezado(valor: Any) -> datetime | None:
    try:
        fecha = email.utils.parsedate_to_datetime(str(valor or ""))
    except (TypeError, ValueError, IndexError):
        return None
    return fecha.replace(tzinfo=timezone.utc) if fecha.tzinfo is None else fecha


def carpetas_de_lectura(carpetas: list[dict[str, Any]]) -> list[str]:
    """Carpetas que lee el ciclo automático, la Bandeja de entrada primero: todas (también Spam) menos Papelera,
    Borradores y Enviados. Si la cuenta tiene una carpeta "Todos" (``\\All``, como "[Gmail]/Todos" en Gmail), las
    etiquetas y carpetas propias ya están dentro de ella: se leen solo Bandeja de entrada, Todos y Spam."""
    def excluida(item: dict[str, Any]) -> bool:
        nombre = decodificar_carpeta(str(item["id"])).replace("\\", "/").rsplit("/", 1)[-1].strip().lower()
        return (item.get("especial") or "") in EXCLUIDAS_LECTURA or (not item.get("especial") and nombre in NOMBRES_EXCLUIDOS)
    validas = [item for item in carpetas if item["id"] != INBOX and not excluida(item)]
    if any(item.get("especial") == "all" for item in validas):
        validas = [item for item in validas if item.get("especial") in ("all", "junk")]
    return [INBOX, *(item["id"] for item in validas)]


@dataclass
class DatosCuentaImap:
    id: str
    correo: str
    servidor: str
    puerto: int
    seguridad: str
    usuario: str
    contrasena: str = field(repr=False)  # nunca en repr ni en logs
    carpeta: str = INBOX


class ClienteImap:
    """Cliente IMAP de la cuenta de correo, con la interfaz que usan el ciclo automático y la API."""

    def __init__(self, cuenta: DatosCuentaImap, conectar: Callable[[str, int, str], Any] = conectar_imaplib,
                 resolver: Callable[[str, int], list[str]] | None = None) -> None:
        self.cuenta = cuenta
        self._conectar = conectar
        self._resolver = resolver
        self._lock = threading.Lock()
        self._cache: dict[str, bytes] = {}
        self._resumenes: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._carpetas: list[dict[str, Any]] | None = None

    # --- conexión ----------------------------------------------------------------------------------

    def _entrar(self) -> Any:
        host = validar_config(self.cuenta.servidor, self.cuenta.puerto, self.cuenta.seguridad, resolver=self._resolver)
        try:
            conexion = self._conectar(host, self.cuenta.puerto, self.cuenta.seguridad)
        except (OSError, ssl.SSLError, imaplib.IMAP4.error, TimeoutError) as error:
            raise ImapSinConexion(f"No se pudo conectar con {host} en el puerto {self.cuenta.puerto} ({error.__class__.__name__}): revisa el puerto y la seguridad.",
                                  "sin_conexion") from None
        try:
            conexion.login(self.cuenta.usuario, self.cuenta.contrasena)
        except imaplib.IMAP4.error:
            self._cerrar(conexion)
            # Sin repetir la respuesta del servidor (podría citar lo enviado).
            raise ImapSinConexion("Usuario o contraseña incorrectos: el servidor IMAP rechazó el correo o la contraseña.", "credenciales") from None
        return conexion

    def _seleccionar(self, conexion: Any, carpeta: str) -> str:
        """Abre la carpeta (solo lectura: nunca marca como leído) y devuelve su UIDVALIDITY."""
        estado, _datos = conexion.select(citar(carpeta), readonly=True)
        if estado != "OK":
            raise ImapError(f"No se pudo abrir la carpeta {decodificar_carpeta(carpeta)}.", "carpeta")
        validez = "0"
        respuesta = conexion.response("UIDVALIDITY")
        if respuesta and len(respuesta) > 1 and respuesta[1]:
            valor = respuesta[1][0] if isinstance(respuesta[1], list) else respuesta[1]
            validez = (valor.decode("ascii", "ignore") if isinstance(valor, bytes) else str(valor)) or "0"
        return re.sub(r"\D", "", validez) or "0"

    def _abrir(self, carpeta: str | None = None) -> tuple[Any, str]:
        conexion = self._entrar()
        try:
            return conexion, self._seleccionar(conexion, carpeta or self.cuenta.carpeta)
        except Exception:
            self._cerrar(conexion)
            raise

    @staticmethod
    def _cerrar(conexion: Any) -> None:
        try:
            conexion.logout()
        except Exception:
            pass

    def probar(self) -> dict[str, Any]:
        """Prueba de conexión: entra, abre la Bandeja de entrada y cuenta los mensajes."""
        with self._lock:
            conexion, validez = self._abrir()
            try:
                estado, datos = conexion.uid("search", None, "ALL")
                total = len((datos or [b""])[0].split()) if estado == "OK" else 0
            finally:
                self._cerrar(conexion)
        return {"ok": True, "mensajes": total, "carpeta": self.cuenta.carpeta, "uidvalidity": validez}

    # --- carpetas ----------------------------------------------------------------------------------

    def _listar_carpetas(self, conexion: Any) -> list[dict[str, Any]]:
        try:
            estado, datos = conexion.list()
        except imaplib.IMAP4.error as error:
            raise ImapError("El servidor IMAP no devolvio la lista de carpetas.", "carpeta") from error
        carpetas: list[dict[str, Any]] = [{"id": INBOX, "nombre": "Bandeja de entrada", "especial": "inbox"}]
        for atributos, nombre in (_carpetas_de(datos) if estado == "OK" else []):
            if nombre.upper() == INBOX or atributos & {"\\noselect", "\\nonexistent"}:
                continue
            especial = next((valor.lstrip("\\") for valor in ESPECIALES if valor in atributos), None)
            # En Gmail las carpetas del sistema cuelgan de "[Gmail]/" (o "[Google Mail]/"): se muestra solo su nombre.
            visible = re.sub(r"^\[(?:Gmail|Google Mail)\]/", "", decodificar_carpeta(nombre))
            carpetas.append({"id": nombre, "nombre": visible, "especial": especial})
        orden = {valor.lstrip("\\"): indice for indice, valor in enumerate(ESPECIALES)}
        carpetas[1:] = sorted(carpetas[1:], key=lambda c: (orden.get(c["especial"] or "", len(orden)), c["nombre"].lower()))
        return carpetas

    def carpetas(self, *, recargar: bool = False) -> list[dict[str, Any]]:
        """Carpetas de la cuenta (la Bandeja de entrada primero). Se guardan en memoria hasta "Sincronizar"."""
        if self._carpetas is not None and not recargar:
            return list(self._carpetas)
        with self._lock:
            conexion = self._entrar()
            try:
                self._carpetas = self._listar_carpetas(conexion)
            finally:
                self._cerrar(conexion)
        return list(self._carpetas)

    def _carpeta(self, carpeta: str) -> str:
        """Nombre real de una carpeta pedida por la interfaz (``inbox`` = INBOX); debe existir en la cuenta."""
        if not carpeta or carpeta.lower() == "inbox":
            return INBOX
        for recargar in (False, True):
            if any(item["id"] == carpeta for item in self.carpetas(recargar=recargar)):
                return carpeta
        raise ImapError("La carpeta no existe en la cuenta de correo; pulsa Sincronizar.", "carpeta")

    def _carpeta_de_huella(self, huella: str | None) -> str:
        if not huella:
            return INBOX
        for recargar in (False, True):
            carpeta = next((item["id"] for item in self.carpetas(recargar=recargar) if huella_carpeta(item["id"]) == huella), None)
            if carpeta is not None:
                return carpeta
        raise ImapError("La carpeta de este mensaje ya no existe en la cuenta de correo.", "carpeta")

    def _id(self, validez: str, uid: str, carpeta: str) -> str:
        sufijo = "" if carpeta == INBOX else f".{huella_carpeta(carpeta)}"
        return f"imap{self.cuenta.id}.{validez}.{uid}{sufijo}"

    # --- interfaz del ciclo automático y la API ---------------------------------------------------

    def profile(self) -> dict[str, Any]:
        return {"email": self.cuenta.correo}

    def buscar_ids(self, query: str, max_results: int = 100) -> list[str]:
        """Correos de TODAS las carpetas que se leen (``carpetas_de_lectura``: también Spam; nunca Papelera,
        Borradores ni Enviados), los más recientes primero. Un mismo correo en varias carpetas (mismo Message-ID, p. ej.
        Bandeja de entrada y "Todos" en Gmail) aparece una sola vez, con el id de la primera carpeta (la Bandeja de
        entrada antes que las demás). De la consulta (sintaxis de Gmail) solo se usa ``after:<segundos>`` (SINCE); los
        filtros de asunto y remitente se aplican después, igual que siempre."""
        desde = re.search(r"after:(\d+)", query or "")
        criterio = "ALL"
        if desde:
            dia = datetime.fromtimestamp(int(desde.group(1)), tz=timezone.utc)
            criterio = f"SINCE {dia.day:02d}-{MESES[dia.month - 1]}-{dia.year}"
        encontrados: list[tuple[datetime | None, int, str]] = []
        vistos: set[str] = set()
        with self._lock:
            conexion = self._entrar()
            try:
                self._carpetas = self._listar_carpetas(conexion)
                todos = {item["id"] for item in self._carpetas if item.get("especial") == "all"}
                gmail = any(str(c).upper() == "X-GM-EXT-1" for c in getattr(conexion, "capabilities", ()) or ())
                partes = f"(UID FLAGS{' X-GM-LABELS' if gmail else ''} BODY.PEEK[HEADER.FIELDS (MESSAGE-ID DATE FROM)])"
                for carpeta in carpetas_de_lectura(self._carpetas):
                    try:
                        validez = self._seleccionar(conexion, carpeta)
                    except ImapError:
                        if carpeta == INBOX:
                            raise
                        logger.warning("No se pudo abrir una carpeta IMAP al buscar correos nuevos; se omite")
                        continue
                    estado, datos = conexion.uid("search", None, criterio)
                    if estado != "OK":
                        if carpeta == INBOX:
                            raise ImapError("El servidor IMAP no respondio la busqueda.")
                        continue
                    uids = [uid.decode("ascii", "ignore") for uid in (datos or [b""])[0].split()][-max_results:]
                    for inicio in range(0, len(uids), LOTE_ENCABEZADOS):
                        lote = uids[inicio:inicio + LOTE_ENCABEZADOS]
                        estado, datos = conexion.uid("fetch", ",".join(lote), partes)
                        encabezados = _encabezados_de(datos) if estado == "OK" else {}
                        for uid in lote:
                            info = encabezados.get(uid) or {}
                            # Borradores en cualquier carpeta; enviados solo se cuelan por «Todos».
                            if info.get("borrador") or (carpeta in todos and es_enviado_o_borrador(info, self.cuenta.correo)):
                                continue
                            rfc = info.get("message_id")
                            if rfc is not None:
                                if rfc in vistos:
                                    continue
                                vistos.add(rfc)
                            encontrados.append((info.get("fecha"), len(encontrados), self._id(validez, uid, carpeta)))
            finally:
                self._cerrar(conexion)
        minimo = datetime.min.replace(tzinfo=timezone.utc)
        # Más recientes primero; a igual fecha (o sin fecha), el orden del servidor de más nuevo a más viejo.
        encontrados.sort(key=lambda item: (item[0] or minimo, item[1]), reverse=True)
        return [message_id for _fecha, _orden, message_id in encontrados][:max_results]

    def list_messages(self, folder: str = "inbox", max_results: int = 25, page_token: str | None = None, query: str | None = None,
                      candidato: Callable[[str, str], bool] | None = None) -> dict[str, Any]:
        """Una página de la carpeta, los más recientes primero, y el token de la siguiente (posición en la carpeta).

        Primero se leen solo los encabezados (asunto y remitente, en lotes); ``candidato(asunto, remitente)`` decide
        cuáles valen la pena. Solo esos se descargan completos para conocer sus adjuntos (una vez: el contenido de un
        mensaje IMAP no cambia). ``query`` (sintaxis de Gmail) no se usa: el filtro lo hace ``candidato``.
        """
        carpeta = self._carpeta(folder)
        inicio = int(page_token) if page_token and page_token.isdigit() else 0
        with self._lock:
            conexion, validez = self._abrir(carpeta)
            try:
                estado, datos = conexion.uid("search", None, "ALL")
                if estado != "OK":
                    raise ImapError("El servidor IMAP no respondio la busqueda.")
                uids = [uid.decode("ascii", "ignore") for uid in reversed((datos or [b""])[0].split())]
                mensajes: list[dict[str, Any]] = []
                posicion = inicio
                while posicion < len(uids) and len(mensajes) < max_results and posicion - inicio < MAX_ESCANEO:
                    lote = uids[posicion:posicion + LOTE_ENCABEZADOS]
                    estado, datos = conexion.uid("fetch", ",".join(lote), "(UID FLAGS BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                    encabezados = _encabezados_de(datos) if estado == "OK" else {}
                    for uid in lote:
                        posicion += 1
                        info = encabezados.get(uid)
                        if info is None or (candidato is not None and not candidato(info["asunto"], info["remitente"])):
                            continue
                        message_id = self._id(validez, uid, carpeta)
                        try:
                            resumen = self._resumen(message_id, lambda: self._descargar(conexion, uid))
                        except ImapError as error:
                            logger.warning("No se pudo leer un mensaje IMAP de la carpeta (%s)", error.codigo)
                            continue
                        mensajes.append({**resumen, "unread": not info["leido"], "labels": [] if info["leido"] else ["UNREAD"]})
                        if len(mensajes) >= max_results:
                            break
            finally:
                self._cerrar(conexion)
        return {"messages": mensajes, "nextPageToken": str(posicion) if posicion < len(uids) else None}

    @staticmethod
    def _descargar(conexion: Any, uid: str) -> bytes:
        estado, datos = conexion.uid("fetch", uid, "(RFC822)")
        crudo = _bytes_de(datos) if estado == "OK" else b""
        if not crudo:
            raise ImapError("No se encontro el mensaje en el servidor IMAP.")
        if len(crudo) > MAX_MENSAJE_BYTES:
            raise ImapError("El mensaje IMAP supera el limite permitido.")
        return crudo

    def _crudo(self, message_id: str) -> bytes:
        coincidencia = ID_IMAP.fullmatch(message_id or "")
        if not coincidencia:
            raise ImapError("Este documento es de la cuenta de Gmail anterior (histórico): ya no se puede leer del correo.", "historico")
        if coincidencia.group(1) != str(self.cuenta.id):
            raise ImapError("Este documento es de una cuenta de correo anterior (histórico): ya no se puede leer del correo.", "historico")
        if message_id in self._cache:
            return self._cache[message_id]
        carpeta = self._carpeta_de_huella(coincidencia.group(4))
        with self._lock:
            conexion, validez = self._abrir(carpeta)
            try:
                if validez != coincidencia.group(2):
                    raise ImapError("La carpeta cambio en el servidor (UIDVALIDITY distinto): el mensaje ya no se puede ubicar.")
                crudo = self._descargar(conexion, coincidencia.group(3))
            finally:
                self._cerrar(conexion)
        if len(self._cache) >= MAX_EN_MEMORIA:
            self._cache.pop(next(iter(self._cache)))
        self._cache[message_id] = crudo
        return crudo

    def _resumen(self, message_id: str, crudo: Callable[[], bytes]) -> dict[str, Any]:
        if message_id in self._resumenes:
            self._resumenes.move_to_end(message_id)
            return self._resumenes[message_id]
        resumen = self._resumen_de(message_id, BytesParser(policy=policy.default).parsebytes(crudo()))
        self._resumenes[message_id] = resumen
        while len(self._resumenes) > MAX_RESUMENES:
            self._resumenes.popitem(last=False)
        return resumen

    def get_message(self, message_id: str) -> dict[str, Any]:
        return self._resumen(message_id, lambda: self._crudo(message_id))

    def _resumen_de(self, message_id: str, mensaje: Message) -> dict[str, Any]:
        remitente = _texto_encabezado(mensaje.get("From"))
        nombre, direccion_remitente = email.utils.parseaddr(remitente)
        fecha = None
        try:
            fecha = email.utils.parsedate_to_datetime(str(mensaje.get("Date") or ""))
        except (TypeError, ValueError):
            fecha = None
        if fecha is not None and fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        cuerpo, inline = _cuerpo_html(mensaje)
        del_cuerpo = {id(parte) for parte in inline.values()}
        adjuntos = []
        for indice, (parte_id, parte) in enumerate(_partes(mensaje), start=1):
            # Las partes sin nombre solo se listan si son adjuntos declarados o documentos (PDF o imagen); el texto y
            # el HTML del cuerpo no son adjuntos.
            if not parte.get_filename() and parte.get_content_disposition() != "attachment" and parte.get_content_type().lower() not in TIPOS_DOCUMENTALES:
                continue
            # Las imágenes inline que el HTML usa con cid: son parte del cuerpo del correo, no adjuntos sueltos.
            if id(parte) in del_cuerpo:
                continue
            nombre_adjunto, tipo = _nombre_y_tipo(parte)
            if es_firma(parte, nombre_adjunto):
                continue
            contenido = parte.get_payload(decode=True)
            adjuntos.append({"id": parte_id, "filename": nombre_adjunto, "mimeType": tipo,
                             "size": len(contenido) if isinstance(contenido, bytes) else 0, "partId": str(indice)})
        if cuerpo is not None and self._documento_cuerpo(mensaje) is not None:
            from .filtro_estados import es_documento_extraible

            adjuntos.append(cuerpo_html.entrada_listado(secundario=any(es_documento_extraible(a) for a in adjuntos), tamano=len(cuerpo.encode("utf-8"))))
        texto = _texto_plano(mensaje)
        return {"id": message_id, "threadId": message_id, "subject": _texto_encabezado(mensaje.get("Subject")), "sender": nombre or direccion_remitente or remitente,
                "senderEmail": direccion_remitente or remitente, "to": _texto_encabezado(mensaje.get("To")),
                "receivedAt": None if fecha is None else fecha.astimezone(timezone.utc).isoformat(timespec="seconds"), "attachments": adjuntos,
                "snippet": " ".join(texto.split())[:160], "body": texto, "unread": False, "labels": [],
                "rfcMessageId": normalizar_message_id(mensaje.get("Message-ID"))}

    def _documento_cuerpo(self, mensaje: Message) -> bytes | None:
        html_texto, inline = _cuerpo_html(mensaje)
        if html_texto is None:
            return None
        partes = {cid: (parte.get_payload(decode=True) or b"", parte.get_content_type()) for cid, parte in inline.items()}
        return cuerpo_html.construir(html_texto, partes, {"De": _texto_encabezado(mensaje.get("From")), "Asunto": _texto_encabezado(mensaje.get("Subject")),
                                                          "Fecha": str(mensaje.get("Date") or "") or None})

    def attachment(self, message_id: str, attachment_id: str) -> tuple[bytes, str, str]:
        with etapa("descarga"):
            crudo = self._crudo(message_id)
        mensaje = BytesParser(policy=policy.default).parsebytes(crudo)
        if attachment_id == cuerpo_html.ID_CUERPO:
            documento = self._documento_cuerpo(mensaje)
            if documento is None:
                raise ImapError("El cuerpo del correo no tiene información útil (texto o imágenes).")
            return documento, cuerpo_html.MIME_CUERPO, cuerpo_html.NOMBRE_CUERPO
        parte = next((item for parte_id, item in _partes(mensaje) if parte_id == attachment_id), None)
        if parte is None:
            raise ImapError("El adjunto no existe en el mensaje IMAP.")
        contenido = parte.get_payload(decode=True)
        if not isinstance(contenido, bytes) or not contenido:
            raise ImapError("El adjunto IMAP esta vacio.")
        nombre, tipo = _nombre_y_tipo(parte)
        # Un PDF anunciado que no empieza con %PDF- se rechaza (422), igual que antes con Gmail.
        datos, tipo = validate_attachment_payload(cuerpo_html.neutralizar_adjunto(contenido), tipo, nombre)
        return datos, tipo, nombre

    def clear_cache(self) -> None:
        self._cache.clear()
        self._resumenes.clear()
        self._carpetas = None
