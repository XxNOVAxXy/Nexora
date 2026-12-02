"""Acceso (login): interruptor "Habilitar login", usuarios, sesiones con cookie y bloqueo por intentos fallidos.

- Apagado (por defecto): Nexora funciona como siempre; todo queda a nombre del usuario ``sistema``.
- Encendido: sin sesión la API responde 401 (salvo la salud y el propio login; ver ``acceso_http``).
- Para encenderlo debe existir un administrador activo. Solo un administrador lo apaga, y queda en la bitácora.
- El ciclo automático no depende de ninguna sesión: sigue corriendo como ``sistema``.

Las contraseñas se guardan con argon2 (``seguridad.hash_contrasena``). La cookie lleva un token aleatorio; en el
almacén solo queda su sha256. La sesión vence tras ``minutos_inactividad`` sin actividad del usuario (15 por defecto)
y, aunque siga activa, a las ``horas_maximas`` de haberse abierto (tope absoluto, 8 h por defecto). Las consultas
automáticas del frontend (cabecera ``X-Nexora-Automatica: 1``) se validan pero no cuentan como actividad.

La configuración (encendido, minutos de inactividad, tope absoluto) va en ``backend/data/acceso/config.json`` en los dos modos, como
el resto de la configuración de Nexora. Los usuarios y sesiones van en JSON o en la base según ``NEXORA_ALMACEN``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Literal
from urllib.parse import quote

import pyotp
import segno
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .contexto_usuario import USUARIO_SISTEMA
from .marca import NOMBRE_PRODUCTO
from .extracciones import escribir_atomico
from . import pestanas as catalogo_pestanas
from .repos.usuarios import PestanasMemoria, RepoPestanas, RepoSesiones, RepoUsuarios, UsuarioDuplicado
from .seguridad import Cifrador, LlaveCifradoInvalida, hash_contrasena, verificar_contrasena

logger = logging.getLogger("nexora.acceso")

ROLES = ("admin", "operador")
MAX_INTENTOS = 5
MINUTOS_BLOQUEO = 15
# Sesión: se cierra tras N minutos sin actividad y, en todo caso, a las M horas de abrirse (tope absoluto).
MINUTOS_INACTIVIDAD = 15
MIN_MINUTOS, MAX_MINUTOS = 5, 240
HORAS_MAXIMAS = 8
MIN_HORAS, MAX_HORAS = 1, 72
MIN_CONTRASENA, MAX_CONTRASENA = 8, 128
# nexora_usuarios.correo es VARCHAR(191): índice único que cabe en MySQL 5.6 (767 bytes en utf8mb4).
MAX_CORREO = 191
# La última actividad se escribe como mucho una vez cada 15 s por sesión (no en cada petición).
SEGUNDOS_TOQUE = 15
MENSAJE_CREDENCIALES = "Correo o contraseña incorrectos."
MENSAJE_SOLO_SUPERADMIN = "Solo el SuperAdmin puede crear, editar o eliminar administradores."
# Tablero de usuarios: 10 por página por omisión.
POR_PAGINA, MAX_POR_PAGINA = 10, 100
MENSAJE_BLOQUEO = f"Demasiados intentos fallidos. Espera {MINUTOS_BLOQUEO} minutos e intenta de nuevo."
# Doble factor: nombre que muestra la app autenticadora y códigos de respaldo (10, de un solo uso, "abcd-efgh").
# Nombre que muestra la app autenticadora. Cambiarlo no afecta a quien ya activó el doble factor (el código solo
# depende del secreto); solo cambia la etiqueta de los que lo activen después.
EMISOR_TOTP = NOMBRE_PRODUCTO
CODIGOS_RESPALDO = 10
# QR del doble factor: PNG negro sobre blanco puro, corrección M, margen de 4 módulos (el mínimo del estándar), al menos
# 10 px por módulo (entero) y más de 320 px de lado. El frontend lo pinta con un número entero de píxeles del
# dispositivo por píxel del PNG (también a 125 % o 150 % de escala de Windows), sin filtros ni modo oscuro.
QR_MARGEN_MODULOS = 4
QR_PX_POR_MODULO_MINIMO = 10
QR_LADO_MINIMO_PX = 321


def uri_totp(secreto: str, cuenta: str) -> str:
    """``otpauth://totp/Emisor:cuenta?secret=…&issuer=Emisor`` (espacios como %20, nunca +).

    Sin algorithm, digits ni period: son los valores por omisión (SHA1, 6, 30 s) y quitarlos hace el QR menos denso.
    La @ del correo va tal cual (es válida en la ruta de la URI) por la misma razón."""
    emisor = quote(EMISOR_TOTP, safe="")
    return f"otpauth://totp/{emisor}:{quote(cuenta, safe='@')}?secret={secreto}&issuer={emisor}"


def qr_png(uri: str) -> str:
    """El QR de la URI como ``data:image/png;base64,…``."""
    qr = segno.make(uri, error="m", micro=False, boost_error=False)
    lado_modulos = qr.symbol_size(scale=1, border=QR_MARGEN_MODULOS)[0]
    escala = max(QR_PX_POR_MODULO_MINIMO, -(-QR_LADO_MINIMO_PX // lado_modulos))
    return qr.png_data_uri(scale=escala, border=QR_MARGEN_MODULOS, dark="#000000", light="#ffffff")


ALFABETO_RESPALDO = "abcdefghjkmnpqrstuvwxyz23456789"

EstadoSesion = Literal["activa", "falta_codigo", "falta_configurar"]


def _ahora() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(valor: datetime) -> str:
    return valor.astimezone(timezone.utc).isoformat(timespec="seconds")


def _desde_iso(valor: Any) -> datetime | None:
    if not valor:
        return None
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=timezone.utc)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_codigo(codigo: str) -> str:
    """sha256 de un código de respaldo sin guiones ni espacios y en minúsculas (así se escriba como se escriba)."""
    return hashlib.sha256(re.sub(r"[\s-]", "", codigo or "").lower().encode("utf-8")).hexdigest()


# --- Solicitudes -----------------------------------------------------------------------------------

_PATRON_USUARIO = re.compile(r"[a-z0-9][a-z0-9._-]{1,79}")


def validar_contrasena(contrasena: str, *iguales: str | None) -> str:
    """Entre 8 y 128 caracteres y distinta del usuario y del correo (``iguales``)."""
    if not MIN_CONTRASENA <= len(contrasena) <= MAX_CONTRASENA:
        raise ValueError(f"La contraseña debe tener entre {MIN_CONTRASENA} y {MAX_CONTRASENA} caracteres.")
    if any(igual and contrasena.strip().lower() == igual.strip().lower() for igual in iguales):
        raise ValueError("La contraseña no puede ser igual a tu usuario ni a tu correo.")
    return contrasena


def normalizar_correo(valor: str | None) -> str | None:
    """Sin espacios y en minúsculas; vacío = None. Así se guarda y así se compara (único sin distinguir mayúsculas)."""
    correo = (valor or "").strip().lower()
    if not correo:
        return None
    if len(correo) > MAX_CORREO:
        raise ValueError(f"El correo no puede pasar de {MAX_CORREO} caracteres.")
    if not re.fullmatch(r"[^@\s]+@[^@\s.]+(\.[^@\s.]+)+", correo):
        raise ValueError("El correo no es válido.")
    return correo


def correo_obligatorio(valor: str | None) -> str:
    correo = normalizar_correo(valor)
    if correo is None:
        raise ValueError("El correo es obligatorio: con él se inicia sesión.")
    return correo


class LoginRequest(BaseModel):
    """Se entra con el correo. ``usuario`` es el campo de antes de P-0: solo sirve a quien aún no tiene correo."""

    model_config = ConfigDict(extra="ignore")

    correo: str | None = Field(default=None, max_length=254)
    usuario: str | None = Field(default=None, max_length=254)
    contrasena: str = Field(min_length=1, max_length=MAX_CONTRASENA, repr=False)

    @property
    def identificador(self) -> str:
        return (self.correo or self.usuario or "").strip().lower()


class UsuarioNuevoRequest(BaseModel):
    """Alta (modal "Agregar usuario"): correo, nombre, rol, contraseña y estatus. El nombre de usuario (el de la
    bitácora) se arma solo a partir del correo si no se manda."""

    model_config = ConfigDict(extra="ignore")

    correo: str = Field(min_length=1, max_length=254)
    nombre: str = Field(min_length=1, max_length=150)
    rol: Literal["admin", "operador"] = "operador"
    contrasena: str = Field(min_length=1, max_length=MAX_CONTRASENA, repr=False)
    activo: bool = True
    usuario: str | None = Field(default=None, max_length=80)
    # Solo operadores. Sin indicar: las predeterminadas (Correos, Extracción, Captura manual y Envíos).
    pestanas: list[str] | None = Field(default=None, max_length=50)

    @field_validator("usuario")
    @classmethod
    def _usuario(cls, valor: str | None) -> str | None:
        usuario = (valor or "").strip().lower()
        if not usuario:
            return None
        if not _PATRON_USUARIO.fullmatch(usuario):
            raise ValueError("El usuario solo admite letras minúsculas, números, punto, guion y guion bajo (2 a 80).")
        if usuario == USUARIO_SISTEMA:
            raise ValueError("El usuario 'sistema' está reservado.")
        return usuario

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, valor: str) -> str:
        nombre = " ".join(valor.split())
        if not nombre:
            raise ValueError("Escribe el nombre.")
        return nombre

    @field_validator("correo")
    @classmethod
    def _correo(cls, valor: str) -> str:
        return correo_obligatorio(valor)


class UsuarioEdicionRequest(BaseModel):
    """Lo que se cambia de un usuario (lo que no venga se queda igual). ``contrasena`` vacía = no cambia."""

    model_config = ConfigDict(extra="ignore")

    nombre: str | None = Field(default=None, min_length=1, max_length=150)
    correo: str | None = Field(default=None, max_length=254)
    rol: Literal["admin", "operador"] | None = None
    activo: bool | None = None
    contrasena: str | None = Field(default=None, max_length=MAX_CONTRASENA, repr=False)
    # Pestañas que ve (solo operadores: un administrador ve todas).
    pestanas: list[str] | None = Field(default=None, max_length=50)

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, valor: str | None) -> str | None:
        return None if valor is None else (" ".join(valor.split()) or None)


class ContrasenaRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    contrasena: str = Field(min_length=1, max_length=MAX_CONTRASENA, repr=False)


class PerfilRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    nombre: str = Field(min_length=1, max_length=150)
    correo: str = Field(min_length=1, max_length=254)

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, valor: str) -> str:
        nombre = " ".join(valor.split())
        if not nombre:
            raise ValueError("Escribe tu nombre.")
        return nombre

    @field_validator("correo")
    @classmethod
    def _correo(cls, valor: str) -> str:
        return correo_obligatorio(valor)


class CambioContrasenaRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    actual: str = Field(min_length=1, max_length=MAX_CONTRASENA, repr=False)
    nueva: str = Field(min_length=1, max_length=MAX_CONTRASENA, repr=False)


class ConfigAccesoRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    habilitado: bool | None = None
    minutos_inactividad: int | None = Field(default=None, ge=MIN_MINUTOS, le=MAX_MINUTOS)
    horas_maximas: int | None = Field(default=None, ge=MIN_HORAS, le=MAX_HORAS)
    exigir_doble_factor: bool | None = None


class CodigoRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    codigo: str = Field(min_length=1, max_length=20, repr=False)


# --- Errores ---------------------------------------------------------------------------------------

class ErrorAcceso(Exception):
    def __init__(self, mensaje: str, *, codigo: str, estado_http: int) -> None:
        super().__init__(mensaje)
        self.codigo = codigo
        self.estado_http = estado_http


class CredencialesInvalidas(ErrorAcceso):
    def __init__(self) -> None:
        super().__init__(MENSAJE_CREDENCIALES, codigo="credenciales_invalidas", estado_http=401)


class UsuarioBloqueado(ErrorAcceso):
    def __init__(self) -> None:
        super().__init__(MENSAJE_BLOQUEO, codigo="bloqueado", estado_http=429)


# --- Configuración ---------------------------------------------------------------------------------

def _entero_en(valor: Any, minimo: int, maximo: int) -> bool:
    return isinstance(valor, int) and not isinstance(valor, bool) and minimo <= valor <= maximo


class ConfigAcceso:
    """``config.json``: ``minutos_inactividad`` (15), ``horas_maximas`` (8) y si el login está apagado por emergencia.

    El login está SIEMPRE encendido: ``habilitado`` es True salvo que ``scripts/acceso_emergencia.py apagar`` lo haya
    apagado (``apagado_emergencia``). Un ``habilitado: false`` guardado antes (cuando la pantalla tenía el interruptor)
    ya no apaga nada. Desde la API solo se puede encender (ver ``ServicioAcceso.guardar_config``).

    Antes de la Fase 1 la sesión solo tenía ``horas_inactividad``: ese valor se conserva como ``horas_maximas``.
    """

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta
        self._lock = threading.Lock()

    def leer(self) -> dict[str, Any]:
        datos: dict[str, Any] = {}
        if self.ruta.exists():
            try:
                datos = json.loads(self.ruta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                # Dañado: se usa el valor seguro (encendido) para no abrir Nexora sin querer. Para recuperar el
                # acceso: scripts/acceso_emergencia.py.
                logger.error("El archivo de configuracion del login esta danado: se trata como login encendido")
                datos = {}
        minutos = datos.get("minutos_inactividad")
        horas = datos.get("horas_maximas", datos.get("horas_inactividad"))
        return {
            "habilitado": not bool(datos.get("apagado_emergencia", False)),
            "minutos_inactividad": minutos if _entero_en(minutos, MIN_MINUTOS, MAX_MINUTOS) else MINUTOS_INACTIVIDAD,
            "horas_maximas": horas if _entero_en(horas, MIN_HORAS, MAX_HORAS) else HORAS_MAXIMAS,
            "exigir_doble_factor": bool(datos.get("exigir_doble_factor", False)),
            "actualizado": datos.get("actualizado"),
            "actualizado_por": datos.get("actualizado_por"),
        }

    def guardar(self, cambios: dict[str, Any], por: str) -> dict[str, Any]:
        with self._lock:
            actual = self.leer()
            nuevo = {**actual, **{k: v for k, v in cambios.items() if v is not None}, "actualizado": iso(_ahora()), "actualizado_por": por}
            # Apagar (habilitado False) solo llega aquí desde el script de emergencia.
            nuevo["apagado_emergencia"] = not nuevo["habilitado"]
            escribir_atomico(self.ruta, {"schema": 2, **{k: nuevo[k] for k in ("apagado_emergencia", "minutos_inactividad", "horas_maximas", "exigir_doble_factor", "actualizado", "actualizado_por")}})
            return self.leer()


# --- Servicio --------------------------------------------------------------------------------------

def usuario_publico(usuario: dict[str, Any]) -> dict[str, Any]:
    """Lo que ve la interfaz: nunca el hash, el secreto TOTP ni los códigos de respaldo."""
    bloqueado = _desde_iso(usuario.get("bloqueado_hasta"))
    return {
        "id": str(usuario.get("id")),
        "usuario": usuario.get("usuario"),
        "nombre": usuario.get("nombre"),
        "correo": usuario.get("correo"),
        "rol": usuario.get("rol"),
        "activo": bool(usuario.get("activo")),
        "ultimo_acceso": usuario.get("ultimo_acceso"),
        "creado": usuario.get("creado"),
        "bloqueado_hasta": usuario.get("bloqueado_hasta") if bloqueado and bloqueado > _ahora() else None,
        "doble_factor": bool(usuario.get("totp_activo")),
        "superadmin": bool(usuario.get("superadmin")),
    }


def _orden_id(usuario: dict[str, Any]) -> tuple[int, str]:
    valor = str(usuario.get("id") or "")
    return (int(valor), "") if valor.isdigit() else (2**62, valor)


RegistrarEvento = Callable[..., Any]


class ServicioAcceso:
    def __init__(self, usuarios: RepoUsuarios, sesiones: RepoSesiones, config: ConfigAcceso, registrar_evento: RegistrarEvento,
                 reloj: Callable[[], datetime] = _ahora, cifrador: Callable[[], Cifrador] | None = None, pestanas: RepoPestanas | None = None) -> None:
        self.usuarios = usuarios
        # Pestañas de cada operador (Fase 2). Sin almacén (pruebas sueltas): en memoria.
        self.pestanas: RepoPestanas = pestanas if pestanas is not None else PestanasMemoria()
        # Secreto TOTP cifrado con NEXORA_LLAVE_CIFRADO (se pide hasta que alguien activa el doble factor).
        self.cifrador = cifrador or (lambda: Cifrador(""))
        self.sesiones = sesiones
        self.config = config
        self._registrar = registrar_evento
        self.reloj = reloj
        # Intentos con usuarios que no existen: mismo bloqueo que con uno real (no se distingue si el usuario existe).
        self._desconocidos: OrderedDict[str, tuple[int, datetime | None]] = OrderedDict()
        self._lock = threading.Lock()
        self._hash_falso: str | None = None

    # --- Bitácora ------------------------------------------------------------------------------

    def evento(self, codigo: str, mensaje: str, **detalle: Any) -> None:
        try:
            self._registrar(None, etapa="login", codigo=codigo, mensaje=mensaje, origen="manual", detalle={k: v for k, v in detalle.items() if v is not None} or None)
        except Exception:
            logger.exception("No se pudo registrar el evento de acceso %s", codigo)

    # --- Configuración -------------------------------------------------------------------------

    def vigentes(self) -> list[dict[str, Any]]:
        """Los usuarios que no se han eliminado (borrado lógico)."""
        return [u for u in self.usuarios.listar() if not u.get("eliminado_en")]

    def hay_admin(self) -> bool:
        return any(u.get("rol") == "admin" and u.get("activo") for u in self.vigentes())

    # --- SuperAdmin ----------------------------------------------------------------------------

    def superadmin(self) -> dict[str, Any] | None:
        """El primer administrador. Lo marca la migración 0007 (o el alta del primer administrador); si no hay ninguno
        marcado (modo json o datos de antes de P-0), se marca aquí una vez el de id menor (activo si hay alguno)."""
        vigentes = self.vigentes()
        marcado = next((u for u in vigentes if u.get("superadmin")), None)
        if marcado is not None:
            return marcado
        admins = sorted((u for u in vigentes if u.get("rol") == "admin"), key=lambda u: (not u.get("activo"), _orden_id(u)))
        if not admins:
            return None
        return self.usuarios.actualizar(admins[0]["id"], {"superadmin": True}) or {**admins[0], "superadmin": True}

    def es_superadmin(self, actor: dict[str, Any]) -> bool:
        """Con el login apagado quien usa Nexora es ``sistema`` (sin contraseña de por medio): puede todo."""
        if actor.get("sistema"):
            return True
        primero = self.superadmin()
        return primero is not None and actor.get("id") is not None and str(primero["id"]) == str(actor["id"])

    def _solo_superadmin(self, actor: dict[str, Any]) -> None:
        if not self.es_superadmin(actor):
            raise ErrorAcceso(MENSAJE_SOLO_SUPERADMIN, codigo="solo_superadmin", estado_http=403)

    def _usuario_desde_correo(self, correo: str) -> str:
        """Nombre de usuario (el de la bitácora) a partir del correo: ana.lopez@x.com → ana.lopez (ana.lopez2 si ya existe)."""
        base = re.sub(r"[^a-z0-9._-]", "", correo.split("@", 1)[0].lower())
        base = re.sub(r"^[^a-z0-9]+", "", base)[:70]
        if len(base) < 2 or base == USUARIO_SISTEMA:
            base = f"usuario{base}" if base != USUARIO_SISTEMA else "sistema-1"
        candidato, numero = base, 1
        while self.usuarios.por_usuario(candidato) is not None:
            numero += 1
            candidato = f"{base}{numero}"
        return candidato

    @staticmethod
    def _error_duplicado(error: UsuarioDuplicado) -> ErrorAcceso:
        codigo = "correo_duplicado" if error.campo == "correo" else "usuario_duplicado"
        return ErrorAcceso(str(error), codigo=codigo, estado_http=409)

    def leer_config(self) -> dict[str, Any]:
        return {**self.config.leer(), "hay_admin": self.hay_admin()}

    def guardar_config(self, solicitud: ConfigAccesoRequest, actor: dict[str, Any]) -> dict[str, Any]:
        if actor.get("rol") != "admin":
            raise ErrorAcceso("Solo un administrador puede cambiar el acceso.", codigo="solo_admin", estado_http=403)
        actual = self.config.leer()
        if solicitud.habilitado is False:
            raise ErrorAcceso("El login siempre está encendido. Si nadie puede entrar, usa scripts/acceso_emergencia.py en el servidor.",
                              codigo="login_obligatorio", estado_http=409)
        if solicitud.habilitado and not actual["habilitado"] and not self.hay_admin():
            raise ErrorAcceso("Crea primero un usuario administrador activo: sin él nadie podría entrar.", codigo="falta_admin", estado_http=409)
        nuevo = self.config.guardar(solicitud.model_dump(), por=str(actor.get("usuario")))
        if solicitud.habilitado and not actual["habilitado"]:
            self.evento("login_habilitado", "Se habilitó el login.", usuario=actor.get("usuario"))
        if solicitud.exigir_doble_factor is not None and solicitud.exigir_doble_factor != actual["exigir_doble_factor"]:
            texto = "Doble factor obligatorio para todos: quien no lo tenga lo activará al entrar." if solicitud.exigir_doble_factor else "El doble factor deja de ser obligatorio."
            self.evento("configuracion_acceso", texto, usuario=actor.get("usuario"))
        if solicitud.minutos_inactividad is not None and solicitud.minutos_inactividad != actual["minutos_inactividad"]:
            self.evento("configuracion_acceso", f"La sesión se cierra tras {solicitud.minutos_inactividad} min sin actividad.", usuario=actor.get("usuario"))
        if solicitud.horas_maximas is not None and solicitud.horas_maximas != actual["horas_maximas"]:
            self.evento("configuracion_acceso", f"Duración máxima de la sesión: {solicitud.horas_maximas} h.", usuario=actor.get("usuario"))
        return {**nuevo, "hay_admin": self.hay_admin()}

    # --- Usuarios ------------------------------------------------------------------------------

    # --- Pestañas --------------------------------------------------------------------------------

    def _migrar_pestanas(self) -> None:
        """Modo json, la primera vez: cada operador que ya existe recibe las predeterminadas (igual que la 0005)."""
        if self.pestanas.inicializado():
            return
        asignaciones = {str(u["id"]): list(catalogo_pestanas.PREDETERMINADAS) for u in self.usuarios.listar() if u.get("rol") == "operador"}
        inicializar = getattr(self.pestanas, "inicializar", None)
        if inicializar is not None:
            inicializar(asignaciones)
        else:
            for usuario_id, ids in asignaciones.items():
                self.pestanas.fijar(usuario_id, ids)

    def pestanas_de(self, usuario: dict[str, Any] | None) -> list[str]:
        """Pestañas efectivas de un usuario: todas para un administrador (o ``sistema``)."""
        if usuario is None or usuario.get("rol") == "admin":
            return list(catalogo_pestanas.IDS)
        self._migrar_pestanas()
        return catalogo_pestanas.de_usuario(usuario, self.pestanas.de(str(usuario.get("id"))))

    def usuario_con_pestanas(self, usuario: dict[str, Any]) -> dict[str, Any]:
        return {**usuario_publico(usuario), "pestanas": self.pestanas_de(usuario)}

    @staticmethod
    def _validar_pestanas(ids: list[str]) -> list[str]:
        try:
            return catalogo_pestanas.normalizar(ids)
        except catalogo_pestanas.PestanaInvalida as error:
            raise ErrorAcceso(str(error), codigo="pestana_invalida", estado_http=422) from error

    # --- Usuarios (alta) -------------------------------------------------------------------------

    def crear_usuario(self, solicitud: UsuarioNuevoRequest, actor: dict[str, Any]) -> dict[str, Any]:
        # El primer administrador (el que se crea al habilitar el login) queda como SuperAdmin; después solo él crea
        # administradores.
        primero = solicitud.rol == "admin" and self.superadmin() is None
        if solicitud.rol == "admin" and not primero:
            self._solo_superadmin(actor)
        validar_contrasena(solicitud.contrasena, solicitud.correo, solicitud.usuario)
        if solicitud.rol == "admin" and solicitud.pestanas is not None:
            raise ErrorAcceso("Un administrador ve todas las pestañas: no se le asignan.", codigo="pestana_invalida", estado_http=422)
        pestanas = self._validar_pestanas(solicitud.pestanas) if solicitud.pestanas is not None else list(catalogo_pestanas.PREDETERMINADAS)
        if self.usuarios.por_correo(solicitud.correo) is not None:
            raise self._error_duplicado(UsuarioDuplicado("correo"))
        self._migrar_pestanas()
        ahora = iso(self.reloj())
        try:
            usuario = self.usuarios.crear({"usuario": solicitud.usuario or self._usuario_desde_correo(solicitud.correo), "nombre": solicitud.nombre,
                                           "correo": solicitud.correo, "rol": solicitud.rol, "activo": solicitud.activo or primero, "superadmin": primero,
                                           "hash_contrasena": hash_contrasena(solicitud.contrasena), "creado": ahora, "actualizado": ahora})
        except UsuarioDuplicado as error:
            raise self._error_duplicado(error) from error
        if usuario.get("rol") == "operador":
            self.pestanas.fijar(str(usuario["id"]), pestanas)
        tipo = "SuperAdmin" if primero else usuario["rol"]
        self.evento("usuario_creado", f"Usuario {usuario['usuario']} creado ({tipo}).", usuario=actor.get("usuario"), afectado=usuario["usuario"], correo=usuario.get("correo"))
        return self.usuario_con_pestanas(usuario)

    def listar_usuarios(self, pagina: int = 1, por_pagina: int = POR_PAGINA, buscar: str = "") -> dict[str, Any]:
        """Una página del tablero (sin los eliminados) y el total; ``buscar`` filtra por correo o nombre. El SuperAdmin
        se marca (se ve como "Administrador (SuperAdmin)")."""
        primero = self.superadmin()
        pagina, por_pagina = max(1, pagina), min(max(1, por_pagina), MAX_POR_PAGINA)
        filas, total = self.usuarios.buscar(buscar, (pagina - 1) * por_pagina, por_pagina)
        usuarios = [self.usuario_con_pestanas(u) | {"superadmin": primero is not None and str(primero["id"]) == str(u["id"])} for u in filas]
        return {"usuarios": usuarios, "total": total, "pagina": pagina, "por_pagina": por_pagina}

    def opciones_usuarios(self) -> list[dict[str, Any]]:
        """Todos los usuarios vigentes, solo id, nombre y correo (la lista para asignar cuentas de correo)."""
        return [{"id": str(u["id"]), "nombre": u.get("nombre"), "correo": u.get("correo"), "usuario": u.get("usuario")}
                for u in sorted(self.vigentes(), key=_orden_id)]

    def _obtener(self, usuario_id: str) -> dict[str, Any]:
        usuario = self.usuarios.obtener(usuario_id)
        if usuario is None or usuario.get("eliminado_en"):
            raise ErrorAcceso("No existe ese usuario.", codigo="no_existe", estado_http=404)
        return usuario

    def _otros_admins_activos(self, usuario_id: str) -> int:
        return sum(1 for u in self.vigentes() if u.get("rol") == "admin" and u.get("activo") and str(u.get("id")) != str(usuario_id))

    def _es_el_superadmin(self, usuario: dict[str, Any]) -> bool:
        primero = self.superadmin()
        return primero is not None and str(primero["id"]) == str(usuario.get("id"))

    def _proteger_admins(self, usuario: dict[str, Any], actor: dict[str, Any], rol_nuevo: str | None = None) -> None:
        """Tocar a un administrador (o volver administrador a alguien) es solo del SuperAdmin."""
        if usuario.get("rol") == "admin" or rol_nuevo == "admin":
            self._solo_superadmin(actor)

    def editar_usuario(self, usuario_id: str, solicitud: UsuarioEdicionRequest, actor: dict[str, Any]) -> dict[str, Any]:
        usuario = self._obtener(usuario_id)
        self._proteger_admins(usuario, actor, solicitud.rol)
        if self._es_el_superadmin(usuario):
            if solicitud.rol is not None and solicitud.rol != "admin":
                raise ErrorAcceso("Al SuperAdmin no se le puede cambiar el rol.", codigo="superadmin_protegido", estado_http=409)
            if solicitud.activo is False:
                raise ErrorAcceso("Al SuperAdmin no se le puede dar de baja.", codigo="superadmin_protegido", estado_http=409)
        cambios: dict[str, Any] = {}
        if solicitud.nombre is not None:
            cambios["nombre"] = solicitud.nombre
        if "correo" in solicitud.model_fields_set:
            try:
                cambios["correo"] = correo_obligatorio(solicitud.correo)
            except ValueError as error:
                raise ErrorAcceso(str(error), codigo="datos_invalidos", estado_http=422) from error
        if solicitud.rol is not None:
            cambios["rol"] = solicitud.rol
        if solicitud.activo is not None:
            cambios["activo"] = solicitud.activo
        if solicitud.contrasena:
            try:
                validar_contrasena(solicitud.contrasena, cambios.get("correo", usuario.get("correo")), usuario.get("usuario"))
            except ValueError as error:
                raise ErrorAcceso(str(error), codigo="datos_invalidos", estado_http=422) from error
            cambios.update({"hash_contrasena": hash_contrasena(solicitud.contrasena), "intentos_fallidos": 0, "bloqueado_hasta": None})
        if cambios.get("correo") and cambios["correo"] != usuario.get("correo"):
            otro = self.usuarios.por_correo(cambios["correo"])
            if otro is not None and str(otro["id"]) != str(usuario_id):
                raise self._error_duplicado(UsuarioDuplicado("correo"))
        quita_admin = usuario.get("rol") == "admin" and usuario.get("activo") and (cambios.get("rol", "admin") != "admin" or cambios.get("activo", True) is False)
        if quita_admin and self._otros_admins_activos(usuario_id) == 0:
            raise ErrorAcceso("No se puede quitar al último administrador activo: crea o activa otro primero.", codigo="ultimo_admin", estado_http=409)
        if quita_admin and str(actor.get("id")) == str(usuario_id):
            raise ErrorAcceso("No puedes quitarte a ti mismo el rol de administrador ni desactivarte: perderías el acceso a Usuarios. Pídeselo a otro administrador.",
                              codigo="propio_admin", estado_http=409)
        rol_final = cambios.get("rol", usuario.get("rol"))
        pestanas: list[str] | None = None
        if solicitud.pestanas is not None:
            if rol_final == "admin":
                raise ErrorAcceso("Un administrador ve todas las pestañas: no se le asignan.", codigo="pestana_invalida", estado_http=422)
            pestanas = self._validar_pestanas(solicitud.pestanas)
        elif usuario.get("rol") == "admin" and rol_final == "operador":
            # Deja de ser administrador: arranca con lo que ve un operador por omisión.
            self._migrar_pestanas()
            if not self.pestanas.de(usuario_id):
                pestanas = list(catalogo_pestanas.PREDETERMINADAS)
        if not cambios and pestanas is None:
            return self.usuario_con_pestanas(usuario)
        actualizado = usuario
        if cambios:
            try:
                actualizado = self.usuarios.actualizar(usuario_id, {**cambios, "actualizado": iso(self.reloj())}) or usuario
            except UsuarioDuplicado as error:
                raise self._error_duplicado(error) from error
        if pestanas is not None:
            self._migrar_pestanas()
            antes = self.pestanas_de(usuario) if usuario.get("rol") == "operador" else []
            self.pestanas.fijar(usuario_id, pestanas)
            if solicitud.pestanas is not None and antes != pestanas:
                self.evento("usuario_pestanas", f"Pestañas de {usuario['usuario']}: {', '.join(pestanas) or 'ninguna'}.", usuario=actor.get("usuario"),
                            afectado=usuario["usuario"])
        propio = str(actor.get("id")) == str(usuario_id)
        if cambios.get("activo") is False and usuario.get("activo"):
            # Baja: no puede entrar y se cierran sus sesiones (se puede reactivar).
            self.sesiones.borrar_de_usuario(usuario_id)
            self.evento("usuario_desactivado", f"Usuario {usuario['usuario']} dado de baja.", usuario=actor.get("usuario"), afectado=usuario["usuario"])
        elif cambios.get("activo") is True and not usuario.get("activo"):
            self.evento("usuario_reactivado", f"Usuario {usuario['usuario']} reactivado.", usuario=actor.get("usuario"), afectado=usuario["usuario"])
        if "hash_contrasena" in cambios:
            # Contraseña nueva: se cierran sus sesiones (si se la cambia uno mismo, menos la de ahora).
            self.sesiones.borrar_de_usuario(usuario_id, excepto=actor.get("token_hash") if propio else None)
            self.evento("contrasena_restablecida", f"Contraseña de {usuario['usuario']} cambiada desde Usuarios.", usuario=actor.get("usuario"),
                        afectado=usuario["usuario"])
        if cambios:
            partes = [f"{clave}={valor}" for clave, valor in cambios.items() if clave in {"rol", "activo", "correo"}]
            sufijo = f" ({', '.join(partes)})" if partes else ""
            self.evento("usuario_editado", f"Usuario {usuario['usuario']} editado{sufijo}.", usuario=actor.get("usuario"), afectado=usuario["usuario"])
        return self.usuario_con_pestanas(actualizado) | {"superadmin": self._es_el_superadmin(actualizado)}

    def eliminar_usuario(self, usuario_id: str, actor: dict[str, Any]) -> dict[str, Any]:
        """Borrado lógico: desaparece del tablero y no puede entrar; el renglón se queda para la bitácora. Su correo
        queda libre (se puede volver a usar) y se cierran sus sesiones."""
        usuario = self._obtener(usuario_id)
        if self._es_el_superadmin(usuario):
            raise ErrorAcceso("El SuperAdmin no se puede eliminar.", codigo="superadmin_protegido", estado_http=409)
        if str(actor.get("id")) == str(usuario_id):
            raise ErrorAcceso("No puedes eliminarte a ti mismo.", codigo="propio_usuario", estado_http=409)
        self._proteger_admins(usuario, actor)
        if usuario.get("activo"):
            # Primero se desactiva (sus sesiones se cierran ahí) y luego, si hace falta, se elimina.
            raise ErrorAcceso("Solo se puede eliminar un usuario inactivo: desactívalo primero.", codigo="usuario_activo", estado_http=409)
        ahora = iso(self.reloj())
        eliminado = self.usuarios.actualizar(usuario_id, {"eliminado_en": ahora, "activo": False, "correo": None, "superadmin": False, "actualizado": ahora}) or usuario
        self.sesiones.borrar_de_usuario(usuario_id)
        self.evento("usuario_eliminado", f"Usuario {usuario['usuario']} eliminado.", usuario=actor.get("usuario"), afectado=usuario["usuario"],
                    correo=usuario.get("correo"))
        return usuario_publico(eliminado)

    def restablecer_contrasena(self, usuario_id: str, solicitud: ContrasenaRequest, actor: dict[str, Any]) -> dict[str, Any]:
        """El administrador pone una contraseña nueva: desbloquea al usuario y cierra sus sesiones abiertas."""
        usuario = self._obtener(usuario_id)
        if str(actor.get("id")) != str(usuario_id):
            self._proteger_admins(usuario, actor)
        validar_contrasena(solicitud.contrasena, usuario["usuario"], usuario.get("correo"))
        actualizado = self.usuarios.actualizar(usuario_id, {"hash_contrasena": hash_contrasena(solicitud.contrasena), "intentos_fallidos": 0, "bloqueado_hasta": None,
                                                            "actualizado": iso(self.reloj())}) or usuario
        self.sesiones.borrar_de_usuario(usuario_id)
        self.evento("contrasena_restablecida", f"Contraseña de {usuario['usuario']} restablecida por un administrador.", usuario=actor.get("usuario"),
                    afectado=usuario["usuario"])
        return usuario_publico(actualizado)

    # --- Mi perfil -----------------------------------------------------------------------------

    def _propio(self, actor: dict[str, Any]) -> dict[str, Any]:
        if actor.get("sistema") or actor.get("id") is None:
            raise ErrorAcceso("Con el login apagado no hay perfil: enciéndelo con scripts/acceso_emergencia.py encender.", codigo="sin_perfil", estado_http=409)
        return self._obtener(str(actor["id"]))

    def perfil(self, actor: dict[str, Any]) -> dict[str, Any]:
        return usuario_publico(self._propio(actor))

    def editar_perfil(self, solicitud: PerfilRequest, actor: dict[str, Any]) -> dict[str, Any]:
        usuario = self._propio(actor)
        otro = self.usuarios.por_correo(solicitud.correo)
        if otro is not None and str(otro["id"]) != str(usuario["id"]):
            raise self._error_duplicado(UsuarioDuplicado("correo"))
        try:
            actualizado = self.usuarios.actualizar(usuario["id"], {"nombre": solicitud.nombre, "correo": solicitud.correo, "actualizado": iso(self.reloj())}) or usuario
        except UsuarioDuplicado as error:
            raise self._error_duplicado(error) from error
        self.evento("perfil_editado", "Perfil actualizado (nombre o correo).", usuario=usuario["usuario"])
        return usuario_publico(actualizado)

    def cambiar_contrasena(self, solicitud: CambioContrasenaRequest, actor: dict[str, Any]) -> dict[str, Any]:
        """Pide la contraseña actual (un error cuenta como intento fallido) y cierra las demás sesiones del usuario."""
        usuario = self._propio(actor)
        if not verificar_contrasena(usuario.get("hash_contrasena") or "", solicitud.actual):
            self.registrar_fallo(usuario, motivo="cambio_contrasena")
            raise ErrorAcceso("La contraseña actual no es correcta.", codigo="contrasena_actual", estado_http=422)
        validar_contrasena(solicitud.nueva, usuario["usuario"], usuario.get("correo"))
        if solicitud.nueva == solicitud.actual:
            raise ErrorAcceso("La contraseña nueva debe ser distinta de la actual.", codigo="misma_contrasena", estado_http=422)
        actualizado = self.usuarios.actualizar(usuario["id"], {"hash_contrasena": hash_contrasena(solicitud.nueva), "intentos_fallidos": 0,
                                                               "actualizado": iso(self.reloj())}) or usuario
        self.sesiones.borrar_de_usuario(usuario["id"], excepto=actor.get("token_hash"))
        self.evento("contrasena_cambiada", "El usuario cambió su contraseña.", usuario=usuario["usuario"])
        return usuario_publico(actualizado)

    # --- Doble factor (TOTP) -------------------------------------------------------------------

    def _cifrador(self) -> Any:
        try:
            return self.cifrador()
        except LlaveCifradoInvalida as error:
            raise ErrorAcceso("Para el doble factor hace falta NEXORA_LLAVE_CIFRADO en el .env (el secreto se guarda cifrado).", codigo="sin_llave",
                              estado_http=503) from error

    def _paso_valido(self, usuario: dict[str, Any], secreto_cifrado: str | None, codigo: str) -> int | None:
        """Paso de 30 s del código si es correcto (se acepta el anterior y el siguiente por desfase de reloj) y no se usó ya."""
        limpio = re.sub(r"\s", "", codigo or "")
        if not secreto_cifrado or not re.fullmatch(r"\d{6}", limpio):
            return None
        totp = pyotp.TOTP(self._cifrador().descifrar(secreto_cifrado))
        ahora = self.reloj()
        paso_actual = int(ahora.timestamp()) // totp.interval
        ultimo = usuario.get("totp_ultimo_paso")
        for paso in (paso_actual - 1, paso_actual, paso_actual + 1):
            if (ultimo is None or paso > int(ultimo)) and hmac.compare_digest(totp.at(paso * totp.interval), limpio):
                return paso
        return None

    @staticmethod
    def _codigos_nuevos() -> tuple[list[str], list[str]]:
        """(códigos para mostrar una sola vez, su sha256 para guardar)."""
        codigos = ["-".join("".join(secrets.choice(ALFABETO_RESPALDO) for _ in range(4)) for _ in range(2)) for _ in range(CODIGOS_RESPALDO)]
        return codigos, [hash_codigo(codigo) for codigo in codigos]

    def verificar_codigo(self, actor: dict[str, Any], codigo: str) -> tuple[dict[str, Any], str]:
        """Segundo paso del login: código de la app autenticadora o uno de respaldo (cada uno sirve una vez)."""
        if actor.get("sesion_estado") != "falta_codigo" or not actor.get("token_hash"):
            raise ErrorAcceso("Esta sesión no espera un código.", codigo="sin_codigo_pendiente", estado_http=409)
        usuario = self._obtener(str(actor["id"]))
        paso = self._paso_valido(usuario, usuario.get("totp_secreto"), codigo)
        cambios: dict[str, Any] = {"intentos_fallidos": 0, "ultimo_acceso": iso(self.reloj())}
        metodo = "app"
        if paso is not None:
            cambios["totp_ultimo_paso"] = paso
        else:
            restantes = list(usuario.get("codigos_respaldo") or [])
            huella = hash_codigo(codigo)
            if huella not in restantes:
                self.registrar_fallo(usuario, motivo="codigo")
                raise ErrorAcceso("Código incorrecto.", codigo="codigo_invalido", estado_http=401)
            restantes.remove(huella)
            cambios["codigos_respaldo"] = restantes
            metodo = "respaldo"
        self.usuarios.actualizar(usuario["id"], cambios)
        self.sesiones.actualizar(actor["token_hash"], {"estado": "activa", "ultima_actividad": iso(self.reloj())})
        if metodo == "respaldo":
            self.evento("codigo_respaldo_usado", f"Entró con un código de respaldo (le quedan {len(cambios['codigos_respaldo'])}).", usuario=usuario["usuario"])
        self.evento("login_ok", "Inicio de sesión con doble factor.", usuario=usuario["usuario"], doble_factor=metodo)
        return self._obtener(usuario["id"]), "activa"

    def iniciar_doble_factor(self, actor: dict[str, Any]) -> dict[str, Any]:
        """Paso 1 de la activación: secreto nuevo (guardado cifrado, aún sin activar), su QR y el texto para escribirlo a mano."""
        if actor.get("sesion_estado") == "falta_codigo":
            raise ErrorAcceso("Primero escribe el código de tu app autenticadora.", codigo="falta_codigo", estado_http=401)
        usuario = self._propio(actor)
        if usuario.get("totp_activo"):
            raise ErrorAcceso("El doble factor ya está activo. Quítalo primero si cambiaste de teléfono.", codigo="ya_activo", estado_http=409)
        secreto = pyotp.random_base32()
        self.usuarios.actualizar(usuario["id"], {"totp_secreto": self._cifrador().cifrar(secreto), "totp_activo": False, "totp_ultimo_paso": None})
        uri = uri_totp(secreto, usuario.get("correo") or usuario["usuario"])
        return {"secreto": secreto, "uri": uri, "qr": qr_png(uri)}

    def activar_doble_factor(self, actor: dict[str, Any], codigo: str) -> tuple[dict[str, Any], list[str]]:
        """Paso 2: con el primer código correcto queda activo. Devuelve los códigos de respaldo (se muestran una sola vez)."""
        if actor.get("sesion_estado") == "falta_codigo":
            raise ErrorAcceso("Primero escribe el código de tu app autenticadora.", codigo="falta_codigo", estado_http=401)
        usuario = self._propio(actor)
        if usuario.get("totp_activo"):
            raise ErrorAcceso("El doble factor ya está activo.", codigo="ya_activo", estado_http=409)
        if not usuario.get("totp_secreto"):
            raise ErrorAcceso("Empieza de nuevo: genera el código QR.", codigo="sin_secreto", estado_http=409)
        paso = self._paso_valido(usuario, usuario.get("totp_secreto"), codigo)
        if paso is None:
            raise ErrorAcceso("El código no coincide. Revisa la hora del teléfono y escribe el código que se ve ahora.", codigo="codigo_invalido", estado_http=422)
        codigos, huellas = self._codigos_nuevos()
        actualizado = self.usuarios.actualizar(usuario["id"], {"totp_activo": True, "totp_ultimo_paso": paso, "codigos_respaldo": huellas, "actualizado": iso(self.reloj())}) or usuario
        self.sesiones.borrar_de_usuario(usuario["id"], excepto=actor.get("token_hash"))
        if actor.get("sesion_estado") == "falta_configurar" and actor.get("token_hash"):
            self.sesiones.actualizar(actor["token_hash"], {"estado": "activa"})
            self.usuarios.actualizar(usuario["id"], {"ultimo_acceso": iso(self.reloj())})
            self.evento("login_ok", "Inicio de sesión (activó el doble factor).", usuario=usuario["usuario"], doble_factor="activado")
        self.evento("doble_factor_activado", "Doble factor activado.", usuario=usuario["usuario"])
        return usuario_publico(actualizado), codigos

    def _confirmar_contrasena(self, usuario: dict[str, Any], contrasena: str) -> None:
        if not verificar_contrasena(usuario.get("hash_contrasena") or "", contrasena):
            self.registrar_fallo(usuario, motivo="confirmar_contrasena")
            raise ErrorAcceso("La contraseña no es correcta.", codigo="contrasena_actual", estado_http=422)

    def regenerar_codigos(self, actor: dict[str, Any], contrasena: str) -> list[str]:
        usuario = self._propio(actor)
        if not usuario.get("totp_activo"):
            raise ErrorAcceso("Activa primero el doble factor.", codigo="sin_doble_factor", estado_http=409)
        self._confirmar_contrasena(usuario, contrasena)
        codigos, huellas = self._codigos_nuevos()
        self.usuarios.actualizar(usuario["id"], {"codigos_respaldo": huellas})
        self.evento("doble_factor_codigos", "Códigos de respaldo nuevos (los anteriores ya no sirven).", usuario=usuario["usuario"])
        return codigos

    def _limpiar_doble_factor(self, usuario_id: str) -> dict[str, Any] | None:
        return self.usuarios.actualizar(usuario_id, {"totp_secreto": None, "totp_activo": False, "totp_ultimo_paso": None, "codigos_respaldo": None,
                                                     "actualizado": iso(self.reloj())})

    def quitar_doble_factor(self, actor: dict[str, Any], contrasena: str) -> dict[str, Any]:
        usuario = self._propio(actor)
        if self.config.leer()["exigir_doble_factor"]:
            raise ErrorAcceso("El administrador exige doble factor a todos: no se puede quitar.", codigo="exigido", estado_http=409)
        self._confirmar_contrasena(usuario, contrasena)
        actualizado = self._limpiar_doble_factor(usuario["id"]) or usuario
        self.evento("doble_factor_quitado", "El usuario quitó su doble factor.", usuario=usuario["usuario"])
        return usuario_publico(actualizado)

    def quitar_doble_factor_de(self, usuario_id: str, actor: dict[str, Any]) -> dict[str, Any]:
        """El administrador lo quita (teléfono perdido): se cierran sus sesiones; si es obligatorio, lo activará al entrar."""
        usuario = self._obtener(usuario_id)
        if str(actor.get("id")) != str(usuario_id):
            self._proteger_admins(usuario, actor)
        actualizado = self._limpiar_doble_factor(usuario_id) or usuario
        self.sesiones.borrar_de_usuario(usuario_id)
        self.evento("doble_factor_quitado", f"Doble factor de {usuario['usuario']} quitado por un administrador.", usuario=actor.get("usuario"), afectado=usuario["usuario"])
        return usuario_publico(actualizado)

    # --- Inicio y cierre de sesión -------------------------------------------------------------

    def _verificar_falso(self, contrasena: str) -> None:
        """Mismo trabajo que con un usuario real (no se nota por el tiempo de respuesta si el usuario existe)."""
        if self._hash_falso is None:
            self._hash_falso = hash_contrasena(secrets.token_urlsafe(16))
        verificar_contrasena(self._hash_falso, contrasena)

    def _fallo_desconocido(self, clave: str, ahora: datetime) -> None:
        with self._lock:
            intentos, hasta = self._desconocidos.pop(clave, (0, None))
            if hasta and hasta > ahora:
                self._desconocidos[clave] = (intentos, hasta)
                raise UsuarioBloqueado()
            intentos += 1
            bloquear = intentos >= MAX_INTENTOS
            self._desconocidos[clave] = (0, ahora + timedelta(minutes=MINUTOS_BLOQUEO)) if bloquear else (intentos, None)
            while len(self._desconocidos) > 1000:
                self._desconocidos.popitem(last=False)
        if bloquear:
            self.evento("login_bloqueado", f"Bloqueo temporal de {MINUTOS_BLOQUEO} min tras {MAX_INTENTOS} intentos fallidos.", usuario="(desconocido)")
            raise UsuarioBloqueado()

    def _desconocido_bloqueado(self, clave: str, ahora: datetime) -> bool:
        with self._lock:
            _intentos, hasta = self._desconocidos.get(clave, (0, None))
            return bool(hasta and hasta > ahora)

    def registrar_fallo(self, usuario: dict[str, Any], motivo: str = "contrasena") -> None:
        """Un intento fallido más (contraseña o código). Al quinto: bloqueo temporal y se cierran sus sesiones."""
        ahora = self.reloj()
        intentos = int(usuario.get("intentos_fallidos") or 0) + 1
        if intentos >= MAX_INTENTOS:
            self.usuarios.actualizar(usuario["id"], {"intentos_fallidos": 0, "bloqueado_hasta": iso(ahora + timedelta(minutes=MINUTOS_BLOQUEO))})
            self.sesiones.borrar_de_usuario(usuario["id"])
            self.evento("login_bloqueado", f"Bloqueo temporal de {MINUTOS_BLOQUEO} min tras {MAX_INTENTOS} intentos fallidos.", usuario=usuario["usuario"], motivo=motivo)
            raise UsuarioBloqueado()
        self.usuarios.actualizar(usuario["id"], {"intentos_fallidos": intentos})
        self.evento("login_fallido", "Intento de inicio de sesión fallido.", usuario=usuario["usuario"], intento=intentos, motivo=motivo)

    def esta_bloqueado(self, usuario: dict[str, Any]) -> bool:
        hasta = _desde_iso(usuario.get("bloqueado_hasta"))
        return bool(hasta and hasta > self.reloj())

    def iniciar_sesion(self, solicitud: LoginRequest, *, ip: str | None = None, agente: str | None = None) -> tuple[str, dict[str, Any], str]:
        """(token, usuario, estado de la sesión). El mensaje de error nunca dice si el usuario existe."""
        ahora = self.reloj()
        clave = solicitud.identificador
        usuario = self._para_login(clave)
        if usuario is None:
            if self._desconocido_bloqueado(clave, ahora):
                self._verificar_falso(solicitud.contrasena)
                raise UsuarioBloqueado()
            self._verificar_falso(solicitud.contrasena)
            self._fallo_desconocido(clave, ahora)
            self.evento("login_fallido", "Intento de inicio de sesión fallido.", usuario="(desconocido)")
            raise CredencialesInvalidas()
        if self.esta_bloqueado(usuario):
            self._verificar_falso(solicitud.contrasena)
            raise UsuarioBloqueado()
        if not verificar_contrasena(usuario.get("hash_contrasena") or "", solicitud.contrasena):
            self.registrar_fallo(usuario)
            raise CredencialesInvalidas()
        if not usuario.get("activo"):
            # Contraseña correcta pero desactivado: mismo mensaje genérico.
            self.evento("login_fallido", "Intento de inicio de sesión de un usuario desactivado.", usuario=usuario["usuario"], motivo="desactivado")
            raise CredencialesInvalidas()
        estado = self.estado_inicial(usuario)
        cambios: dict[str, Any] = {"intentos_fallidos": 0, "bloqueado_hasta": None}
        if estado == "activa":
            cambios["ultimo_acceso"] = iso(ahora)
        usuario = self.usuarios.actualizar(usuario["id"], cambios) or usuario
        token = secrets.token_urlsafe(32)
        self.sesiones.crear({"token_hash": hash_token(token), "usuario_id": usuario["id"], "estado": estado, "creada": iso(ahora), "ultima_actividad": iso(ahora),
                             "ip": (ip or "")[:45] or None, "agente": (agente or "")[:255] or None})
        if estado == "activa":
            self.evento("login_ok", "Inicio de sesión.", usuario=usuario["usuario"], ip=ip)
        return token, usuario, estado

    def _para_login(self, clave: str) -> dict[str, Any] | None:
        """Se entra con el correo. Transición (usuarios de antes de P-0): quien aún no tiene correo puede seguir
        entrando con su nombre de usuario hasta que el administrador se lo capture; con correo, ya solo con el correo."""
        if not clave or clave == USUARIO_SISTEMA:
            return None
        if "@" in clave:
            usuario = self.usuarios.por_correo(clave)
        else:
            usuario = self.usuarios.por_usuario(clave)
            if usuario is not None and usuario.get("correo"):
                usuario = None
        return None if usuario is None or usuario.get("eliminado_en") else usuario

    def estado_inicial(self, usuario: dict[str, Any]) -> str:
        """Tras la contraseña: falta el código si tiene doble factor; falta activarlo si el admin lo exige; si no, activa."""
        if usuario.get("totp_activo"):
            return "falta_codigo"
        if self.config.leer()["exigir_doble_factor"]:
            return "falta_configurar"
        return "activa"

    def validar(self, token: str | None, *, renovar: bool = True) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """(usuario, sesión) si la cookie es de una sesión vigente; si venció, se borra. Ver ``comprobar``."""
        return self.comprobar(token, renovar=renovar)[0]

    def vencimiento(self, sesion: dict[str, Any], config: dict[str, Any] | None = None) -> datetime:
        """Cuándo vence la sesión: lo que llegue primero entre la inactividad y el tope absoluto desde que se abrió."""
        config = config or self.config.leer()
        ahora = self.reloj()
        ultima = _desde_iso(sesion.get("ultima_actividad")) or ahora
        creada = _desde_iso(sesion.get("creada")) or ultima
        return min(ultima + timedelta(minutes=config["minutos_inactividad"]), creada + timedelta(hours=config["horas_maximas"]))

    def comprobar(self, token: str | None, *, renovar: bool = True) -> tuple[tuple[dict[str, Any], dict[str, Any]] | None, str | None]:
        """((usuario, sesión) o None, motivo). ``motivo`` es ``"vencida"`` si la cookie era de una sesión que venció
        (por inactividad o por el tope absoluto) y se acaba de borrar; None en los demás casos.

        ``renovar=False`` (consultas automáticas del frontend): valida sin contar como actividad. La sesión que se
        devuelve lleva ``vence_en`` (segundos que le quedan) para la cabecera ``X-Nexora-Vence-En``."""
        if not token or len(token) > 200:
            return None, None
        token_hash = hash_token(token)
        sesion = self.sesiones.obtener(token_hash)
        if sesion is None:
            return None, None
        ahora = self.reloj()
        config = self.config.leer()
        if ahora >= self.vencimiento(sesion, config):
            self.sesiones.borrar(token_hash)
            return None, "vencida"
        usuario = self.usuarios.obtener(str(sesion.get("usuario_id")))
        if usuario is None or not usuario.get("activo") or usuario.get("eliminado_en") or self.esta_bloqueado(usuario):
            self.sesiones.borrar(token_hash)
            return None, None
        cambios: dict[str, Any] = {}
        ultima = _desde_iso(sesion.get("ultima_actividad")) or ahora
        if renovar and (ahora - ultima).total_seconds() >= SEGUNDOS_TOQUE:
            cambios["ultima_actividad"] = iso(ahora)
        # Si el admin enciende "exigir doble factor", quien ya estaba dentro sin él tiene que activarlo ya; si lo apaga, sigue.
        exigir = config["exigir_doble_factor"]
        if sesion.get("estado") == "activa" and exigir and not usuario.get("totp_activo"):
            cambios["estado"] = "falta_configurar"
        elif sesion.get("estado") == "falta_configurar" and (not exigir or usuario.get("totp_activo")):
            cambios["estado"] = "activa"
        if cambios:
            self.sesiones.actualizar(token_hash, cambios)
            sesion = {**sesion, **cambios}
        vence_en = max(0, int((self.vencimiento(sesion, config) - ahora).total_seconds()))
        return (usuario, {**sesion, "vence_en": vence_en}), None

    def cerrar_sesion(self, token: str | None) -> None:
        if not token:
            return
        token_hash = hash_token(token)
        sesion = self.sesiones.obtener(token_hash)
        if sesion is None:
            return
        self.sesiones.borrar(token_hash)
        usuario = self.usuarios.obtener(str(sesion.get("usuario_id")))
        self.evento("logout", "Cierre de sesión.", usuario=(usuario or {}).get("usuario"))

    def limpiar_sesiones(self) -> int:
        """Borra las sesiones sin actividad en los últimos ``minutos_inactividad`` (las que pasan el tope absoluto se
        borran en su siguiente petición)."""
        minutos = self.config.leer()["minutos_inactividad"]
        return self.sesiones.borrar_inactivas(iso(self.reloj() - timedelta(minutes=minutos)))
