"""La cuenta de correo de Nexora: UNA sola, leída por IMAP (también Gmail, con una contraseña de aplicación).

Dónde se guarda (sin cambiar el esquema):

- modo db: un renglón de ``cuentas_correo`` con ``proveedor='imap'`` y ``activo=1``; servidor y puerto en sus
  columnas. Contraseña y seguridad (``ssl``/``starttls``) van JUNTAS y cifradas con Fernet en ``credencial_cifrada``.
  El usuario de IMAP es el mismo correo.
- modo json: el archivo ``imap/cuentas.json`` (la contraseña, cifrada igual).

Documentos de antes (la cuenta de Gmail con OAuth o una cuenta anterior) nunca se pierden:

- Si el correo nuevo es el mismo, en la base se reutiliza el renglón de esa cuenta (pasa a ``imap``): sus documentos
  quedan ligados a la configuración nueva. En json los documentos ya se guardan por correo.
- Si es otro, la cuenta anterior queda como histórica: su renglón y sus documentos se conservan
  (``anteriores()`` la devuelve para la bitácora, la bandeja y los envíos).

La contraseña nunca sale de aquí salvo en ``privada`` (solo para conectar) y nunca se devuelve a la interfaz.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .extracciones import escribir_atomico
from .imap import ClienteImap, DatosCuentaImap, ImapError, ImapSinConexion, cuenta_de_id, es_id_imap
from .seguridad import Cifrador

logger = logging.getLogger("nexora.cuenta_correo")

SIN_CUENTA = "No hay una cuenta de correo configurada: un administrador la configura en Correos → Correo."


class CuentaCorreoRequest(BaseModel):
    """Lo que llena el administrador. ``contrasena`` vacía al editar = se conserva la guardada; nunca se devuelve
    (ni en errores de validación: ver ``main``)."""

    model_config = ConfigDict(extra="ignore")

    correo: str = Field(min_length=3, max_length=191)  # nexora_cuentas_correo.correo es VARCHAR(191) (índice único en MySQL 5.6)
    servidor: str = Field(min_length=1, max_length=253)
    seguridad: Literal["ssl", "starttls"] = "ssl"
    puerto: int = Field(ge=1, le=65535)
    contrasena: str | None = Field(default=None, max_length=1024, repr=False)

    @field_validator("correo")
    @classmethod
    def _correo(cls, valor: str) -> str:
        correo = valor.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", correo):
            raise ValueError("El correo no es valido.")
        return correo

    @field_validator("servidor")
    @classmethod
    def _servidor(cls, valor: str) -> str:
        return valor.strip().lower().rstrip(".")


def publica(cuenta: dict[str, Any] | None) -> dict[str, Any] | None:
    """Lo que puede ver la interfaz: sin contraseña ni credencial cifrada."""
    if cuenta is None:
        return None
    return {clave: cuenta.get(clave) for clave in ("id", "correo", "servidor", "puerto", "seguridad", "actualizado")}


def _credencial(cifrador: Cifrador, contrasena: str, seguridad: str) -> str:
    return cifrador.cifrar(json.dumps({"contrasena": contrasena, "seguridad": seguridad}))


def _descifrada(cifrador: Cifrador, credencial: str) -> dict[str, str]:
    datos = json.loads(cifrador.descifrar(credencial) or "{}")
    return datos if isinstance(datos, dict) else {}


def _privada(cuenta: dict[str, Any], datos: dict[str, str]) -> DatosCuentaImap:
    # El usuario de IMAP es el correo (las cuentas guardadas antes con otro usuario lo conservan).
    return DatosCuentaImap(id=str(cuenta["id"]), correo=cuenta["correo"], servidor=cuenta["servidor"], puerto=int(cuenta["puerto"]),
                           seguridad=datos.get("seguridad") or cuenta.get("seguridad") or "ssl", usuario=datos.get("usuario") or cuenta["correo"],
                           contrasena=datos.get("contrasena", ""))


def misma_cuenta(anterior: dict[str, Any] | None, nueva: dict[str, Any]) -> bool:
    """Mismo buzón (mismo correo en el mismo servidor): sus mensajes conservan sus ids."""
    return anterior is not None and anterior.get("correo") == nueva.get("correo") and anterior.get("servidor") == nueva.get("servidor")


class CuentaCorreoJson:
    """``{"schema": 2, "cuenta": {...}, "anteriores": [correos]}``. Lee también el formato de varias cuentas IMAP."""

    def __init__(self, ruta: Path, cifrador: Callable[[], Cifrador]) -> None:
        self.ruta = ruta
        self.cifrador = cifrador
        self._lock = threading.Lock()

    def _leer(self) -> dict[str, Any]:
        if not self.ruta.exists():
            return {}
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("El archivo de la cuenta de correo esta danado: no hay cuenta configurada")
            return {}
        if not isinstance(datos, dict):
            return {}
        if "cuenta" not in datos and isinstance(datos.get("cuentas"), list):
            # Formato anterior (varias cuentas IMAP): la primera activa es la cuenta; las demás, históricas.
            activas = [c for c in datos["cuentas"] if isinstance(c, dict) and c.get("activo", True)]
            return {"cuenta": activas[0] if activas else None, "anteriores": [c["correo"] for c in activas[1:] if c.get("correo")]}
        return datos

    def _completa(self, cuenta: dict[str, Any]) -> dict[str, Any]:
        try:
            seguridad = _descifrada(self.cifrador(), cuenta["credencial_cifrada"]).get("seguridad")
        except Exception:
            seguridad = None
        return {**cuenta, "seguridad": seguridad or cuenta.get("seguridad")}

    def leer(self) -> dict[str, Any] | None:
        cuenta = self._leer().get("cuenta")
        return publica(self._completa(cuenta)) if isinstance(cuenta, dict) else None

    def privada(self) -> DatosCuentaImap | None:
        cuenta = self._leer().get("cuenta")
        if not isinstance(cuenta, dict):
            return None
        return _privada(cuenta, _descifrada(self.cifrador(), cuenta["credencial_cifrada"]))

    def anteriores(self) -> list[str]:
        actual = (self._leer().get("cuenta") or {}).get("correo")
        return [correo for correo in dict.fromkeys(self._leer().get("anteriores") or []) if correo and correo != actual]

    def principal_anterior(self) -> str | None:
        """El correo del que venía Nexora: la cuenta configurada (en json no se sabe cuál era la de Gmail)."""
        cuenta = self._leer().get("cuenta")
        return cuenta.get("correo") if isinstance(cuenta, dict) else None

    def guardar(self, solicitud: CuentaCorreoRequest, contrasena: str) -> dict[str, Any]:
        cifrador = self.cifrador()
        from .db import a_iso, ahora_utc

        with self._lock:
            datos = self._leer()
            anterior = datos.get("cuenta") if isinstance(datos.get("cuenta"), dict) else None
            anteriores = list(datos.get("anteriores") or [])
            nueva = {"correo": solicitud.correo, "servidor": solicitud.servidor, "puerto": solicitud.puerto, "seguridad": solicitud.seguridad}
            if misma_cuenta(anterior, nueva):
                cuenta_id = str(anterior["id"])  # type: ignore[index]
            else:
                # Otro buzón: id nuevo, para que los mensajes de la cuenta anterior no se confundan con los nuevos.
                cuenta_id = str(int(datos.get("ultimo_id") or (anterior or {}).get("id") or 0) + 1)
                if anterior is not None and anterior.get("correo") != solicitud.correo:
                    anteriores.append(anterior["correo"])
            cuenta = {"id": cuenta_id, **nueva, "credencial_cifrada": _credencial(cifrador, contrasena, solicitud.seguridad), "actualizado": a_iso(ahora_utc())}
            anteriores = [correo for correo in dict.fromkeys(anteriores) if correo != solicitud.correo]
            escribir_atomico(self.ruta, {"schema": 2, "cuenta": cuenta, "anteriores": anteriores, "ultimo_id": max(int(cuenta_id), int(datos.get("ultimo_id") or 0))})
        return publica(cuenta)  # type: ignore[return-value]


class CuentaCorreoDb:
    """``cuentas_correo``: la cuenta es el renglón ``imap`` activo con servidor (a nombre del usuario ``sistema``
    o del operador que la tenga asignada)."""

    def __init__(self, sesiones: Any, cifrador: Cifrador) -> None:
        self.sesiones = sesiones
        self.cifrador = cifrador

    @staticmethod
    def _activa(sesion: Any) -> Any:
        from sqlalchemy import select

        from .db import CuentaCorreo

        return sesion.scalars(select(CuentaCorreo).where(CuentaCorreo.proveedor == "imap", CuentaCorreo.activo.is_(True), CuentaCorreo.servidor_imap.is_not(None))
                              .order_by(CuentaCorreo.actualizado.desc(), CuentaCorreo.id.desc())).first()

    def _dict(self, fila: Any) -> dict[str, Any]:
        from .db import a_iso

        try:
            seguridad = _descifrada(self.cifrador, fila.credencial_cifrada).get("seguridad")
        except Exception:
            seguridad = None
        return {"id": str(fila.id), "correo": fila.correo, "servidor": fila.servidor_imap, "puerto": fila.puerto_imap, "seguridad": seguridad,
                "actualizado": a_iso(fila.actualizado)}

    def leer(self) -> dict[str, Any] | None:
        with self.sesiones.begin() as sesion:
            fila = self._activa(sesion)
            return None if fila is None else publica(self._dict(fila))

    def privada(self) -> DatosCuentaImap | None:
        with self.sesiones.begin() as sesion:
            fila = self._activa(sesion)
            if fila is None:
                return None
            cuenta = {"id": fila.id, "correo": fila.correo, "servidor": fila.servidor_imap or "", "puerto": fila.puerto_imap or 993}
            return _privada(cuenta, _descifrada(self.cifrador, fila.credencial_cifrada))

    def anteriores(self) -> list[str]:
        """Correos de las demás cuentas registradas (la de Gmail de antes, cuentas IMAP anteriores): históricas."""
        from sqlalchemy import select

        from .db import CuentaCorreo

        with self.sesiones.begin() as sesion:
            actual = self._activa(sesion)
            correos = sesion.scalars(select(CuentaCorreo.correo).order_by(CuentaCorreo.id))
            clave = None if actual is None else actual.correo.strip().lower()
            return [correo for correo in dict.fromkeys(str(c).strip().lower() for c in correos) if correo and correo != clave]

    def principal_anterior(self) -> str | None:
        """El correo del que venía Nexora: la cuenta configurada o, la primera vez, la de Gmail."""
        from sqlalchemy import select

        from .db import CuentaCorreo

        with self.sesiones.begin() as sesion:
            actual = self._activa(sesion)
            if actual is not None:
                return actual.correo
            return sesion.scalars(select(CuentaCorreo.correo).where(CuentaCorreo.proveedor == "gmail")
                                  .order_by(CuentaCorreo.activo.desc(), CuentaCorreo.id)).first()

    def guardar(self, solicitud: CuentaCorreoRequest, contrasena: str) -> dict[str, Any]:
        from sqlalchemy import func, select

        from .db import CuentaCorreo, ahora_utc
        from .repos.db import CuentasDb

        with self.sesiones.begin() as sesion:
            ahora = ahora_utc()
            # El renglón de ese correo, si ya existe (la cuenta de Gmail de antes o una cuenta IMAP anterior): se
            # reutiliza para que sus documentos queden ligados a la configuración nueva.
            fila = sesion.scalars(select(CuentaCorreo).where(func.lower(func.trim(CuentaCorreo.correo)) == solicitud.correo)
                                  .order_by((CuentaCorreo.proveedor == "imap").desc(), CuentaCorreo.activo.desc(), CuentaCorreo.id)).first()
            if fila is None:
                fila = CuentaCorreo(usuario_id=CuentasDb._usuario_sistema(sesion), correo=solicitud.correo, automatico_activo=False, creado=ahora)
                sesion.add(fila)
            fila.proveedor = "imap"
            fila.servidor_imap = solicitud.servidor
            fila.puerto_imap = solicitud.puerto
            fila.credencial_cifrada = _credencial(self.cifrador, contrasena, solicitud.seguridad)
            fila.activo = True
            fila.actualizado = ahora
            sesion.flush()
            # Una sola cuenta: las demás cuentas IMAP quedan inactivas (históricas, con sus documentos).
            for otra in sesion.scalars(select(CuentaCorreo).where(CuentaCorreo.proveedor == "imap", CuentaCorreo.activo.is_(True), CuentaCorreo.id != fila.id)):
                otra.activo = False
                otra.actualizado = ahora
            return publica(self._dict(fila))  # type: ignore[return-value]


class ClienteCorreo:
    """El cliente de la cuenta configurada, con la interfaz de siempre (``profile``, ``buscar_ids``, ``get_message``,
    ``attachment``, ``list_messages``). Sin cuenta, todo responde "sin cuenta" (``ImapSinConexion``), como antes
    "Gmail no conectado". Al guardar otra configuración se llama a ``recargar``."""

    def __init__(self, repositorio: Callable[[], Any], fabrica: Callable[[DatosCuentaImap], Any] = ClienteImap) -> None:
        self._repositorio = repositorio
        self._fabrica = fabrica
        self._lock = threading.Lock()
        self._cliente: Any = None
        self._cargado = False

    def recargar(self) -> None:
        with self._lock:
            self._cliente = None
            self._cargado = False

    def _actual(self) -> Any:
        with self._lock:
            if not self._cargado:
                try:
                    datos = self._repositorio().privada()
                except Exception as error:
                    # Sin llave de cifrado (o dañada) no se puede leer la contraseña: es como no tener cuenta.
                    logger.warning("No se pudo leer la cuenta de correo (%s)", error.__class__.__name__)
                    datos = None
                self._cliente = None if datos is None else self._fabrica(datos)
                self._cargado = True
            cliente = self._cliente
        if cliente is None:
            raise ImapSinConexion(SIN_CUENTA, "sin_cuenta")
        return cliente

    def configurada(self) -> bool:
        try:
            self._actual()
            return True
        except ImapSinConexion:
            return False

    def cuenta_id(self) -> str | None:
        try:
            return str(self._actual().cuenta.id)
        except ImapSinConexion:
            return None

    def es_de_la_cuenta(self, message_id: str) -> bool:
        """El mensaje es de la cuenta configurada (y no de una anterior o de la cuenta de Gmail de antes)."""
        return es_id_imap(message_id) and cuenta_de_id(message_id) == self.cuenta_id()

    def profile(self) -> dict[str, Any]:
        return self._actual().profile()

    def buscar_ids(self, query: str, max_results: int = 100) -> list[str]:
        return self._actual().buscar_ids(query, max_results)

    def list_messages(self, folder: str = "inbox", max_results: int = 25, page_token: str | None = None, query: str | None = None,
                      candidato: Callable[[str, str], bool] | None = None) -> dict[str, Any]:
        return self._actual().list_messages(folder, max_results, page_token, query, candidato)

    def get_message(self, message_id: str) -> dict[str, Any]:
        return self._actual().get_message(message_id)

    def attachment(self, message_id: str, attachment_id: str) -> tuple[bytes, str, str]:
        return self._actual().attachment(message_id, attachment_id)

    def carpetas(self, *, recargar: bool = False) -> list[dict[str, Any]]:
        return self._actual().carpetas(recargar=recargar)

    def clear_cache(self) -> None:
        with self._lock:
            cliente = self._cliente
        if cliente is not None:
            cliente.clear_cache()


MENSAJES_ERROR = {
    "credenciales": "Usuario o contraseña incorrectos. En Gmail usa una contraseña de aplicación (no la contraseña normal de la cuenta).",
    "servidor_no_encontrado": "Servidor no encontrado: revisa el nombre del servidor (para Gmail, imap.gmail.com).",
}


def motivo(error: Exception, puerto: int | None = None, servidor: str | None = None) -> tuple[str, str]:
    """(código, mensaje para la persona) de un error de conexión, sin contraseñas."""
    codigo = getattr(error, "codigo", "error") if isinstance(error, (ImapError, ImapSinConexion)) else "error"
    host = str(servidor or "").strip().lower()
    if codigo == "servidor_no_encontrado" and host and re.fullmatch(r"[a-z0-9.-]{1,253}", host):
        return codigo, f"Servidor no encontrado: «{host}» no existe. Revisa el nombre del servidor (para Gmail, imap.gmail.com)."
    if codigo in MENSAJES_ERROR:
        return codigo, MENSAJES_ERROR[codigo]
    if codigo == "sin_conexion":
        return codigo, f"No se pudo conectar con el servidor{f' en el puerto {puerto}' if puerto else ''}: revisa el puerto y la seguridad (SSL/TLS usa 993; STARTTLS, 143)."
    return codigo, str(error)
