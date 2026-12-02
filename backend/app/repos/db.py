"""Repositorios en base de datos: misma interfaz que los de JSON (``RepoDocumentos``, ``RepoEventos``, ``RepoEnvios``).

Se eligen con ``NEXORA_ALMACEN=db`` (ver ``almacenamiento.py``). Usan las 5 tablas del esquema tal como están; lo
que el esquema no tiene como columna se guarda así:

- documentos: los datos de la recepción sin columna propia (``attachment_id``, ``mime``, ``diagnostico``,
  ``bandeja``) van en la columna ``recepcion`` (JSON); ``datos`` queda solo para la extracción. ``estado`` sale de la bandeja (``captura_manual`` mientras está
  pendiente, ``extraido`` al resolverse, ``descartado``) y ``motivo`` es el código del diagnóstico o de la bandeja.
- eventos: ``resultado`` (ok | aviso | error) se deduce del código; ``origen`` y ``detalle`` van en sus columnas.
- envios: un renglón por intento; ``intento`` es su número dentro del documento (1, 2, 3…), así que volver a
  sincronizar actualiza el mismo renglón y no duplica. El detalle completo del intento sigue en el JSON de la
  extracción (fuente de lo que lee el resto del código).

Cada cuenta de correo (``email``) es un renglón de ``cuentas_correo``. Si no existe se crea a nombre del usuario
``sistema`` (inactivo, sin contraseña utilizable: nunca inicia sesión) con la credencial cifrada con Fernet.

Login (Alembic 0003): ``UsuariosDb`` y ``SesionesDb`` con el mismo formato que ``UsuariosJson`` y ``SesionesJson``.
Cada evento queda a nombre de quien hizo la petición (``eventos.usuario_id``) o, sin login, del usuario ``sistema``.
"""

from __future__ import annotations

import json
import logging
import secrets
import threading
from datetime import datetime
from typing import Any, Callable

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from ..contexto_usuario import USUARIO_SISTEMA, usuario_actual
from ..marca import NOMBRE_PRODUCTO
from ..db import CuentaCorreo, Documento, Envio, Evento, Sesion, Usuario, UsuarioPestana, a_iso, a_utc, ahora_utc
from ..seguridad import Cifrador, hash_contrasena
from .documentos import estado_y_motivo
from .eventos import CUENTA_ACCESO, ETAPAS, MAX_LISTADO, MAX_MENSAJE
from .usuarios import CAMPOS_SESION, UsuarioDuplicado, clave_correo, usuario_vacio

logger = logging.getLogger("nexora.repos.db")

# Claves del registro JSON que tienen columna propia en ``documentos``; el resto va en la columna ``recepcion``.
_CON_COLUMNA = {"message_id", "part_id", "nombre", "ruta", "sha256", "tamano", "recibido_en", "asunto", "remitente", "guardado_en", "actualizado"}

CODIGOS_OK = {"ok", "exito", "login_ok", "logout", "login_habilitado", "usuario_creado", "usuario_editado", "contrasena_cambiada", "doble_factor_activado",
              "cuenta_asignada", "perfil_editado", "correo_configurado", "correo_actualizado", "correo_cambiado"}
CODIGOS_AVISO = {"pdf_escaneado", "descartado", "omitido", "incierto", "requiere_revision", "sin_savedata", "no_existe", "original_no_guardado",
                 "reintento_programado", "reintento_en_espera", "estado_recuperado", "login_fallido", "login_deshabilitado", "configuracion_acceso",
                 "doble_factor_quitado", "codigo_respaldo_usado", "contrasena_restablecida", "usuario_desactivado"}

# resultado del intento (JSON) ↔ estado del renglón de envios (enviado | pendiente | error | incierto | no_enviado).
ESTADO_ENVIO = {"exito": "enviado", "en_curso": "pendiente", "error": "error", "incierto": "incierto", "no_existe": "no_enviado"}
RESULTADO_ENVIO = {estado: resultado for resultado, estado in ESTADO_ENVIO.items()}
_ORIGENES_ENVIO = {"automatico", "configurar", "manual"}


def resultado_de(codigo: str) -> str:
    """ok | aviso | error a partir del código del evento."""
    if codigo in CODIGOS_OK:
        return "ok"
    return "aviso" if codigo in CODIGOS_AVISO else "error"


def _texto(valor: Any, maximo: int) -> str | None:
    if valor is None:
        return None
    texto = str(valor)
    return texto[:maximo] if texto else None


# --- Cuentas de correo -----------------------------------------------------------------------------

class CuentasDb:
    """email → ``cuentas_correo.id``. Crea la cuenta (y el usuario ``sistema``) la primera vez que se necesita."""

    def __init__(self, sesiones: sessionmaker[Session], cifrador: Cifrador, credencial_de: Callable[[str], str | None] = lambda _email: None,
                 proveedor: str = "imap") -> None:
        self.sesiones = sesiones
        self.cifrador = cifrador
        self.credencial_de = credencial_de
        self.proveedor = proveedor
        self._ids: dict[str, int] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _correo(email: str) -> str:
        return email.strip().lower()

    def _buscar(self, sesion: Session, correo: str) -> int | None:
        return sesion.scalars(select(CuentaCorreo.id).where(func.lower(func.trim(CuentaCorreo.correo)) == correo)
                              .order_by(CuentaCorreo.activo.desc(), CuentaCorreo.id)).first()

    def ids_de(self, email: str) -> list[int]:
        """Todas las cuentas con ese correo (la principal primero). Si hay más de una (p. ej. una creada a mano y otra
        por el proceso), los documentos de cualquiera de ellas son de esta cuenta: así nunca se "pierde" uno."""
        correo = self._correo(email)
        with self.sesiones.begin() as sesion:
            ids = list(sesion.scalars(select(CuentaCorreo.id).where(func.lower(func.trim(CuentaCorreo.correo)) == correo)
                                      .order_by(CuentaCorreo.activo.desc(), CuentaCorreo.id)))
        if len(ids) > 1:
            logger.warning("Hay %d renglones de cuentas_correo con el mismo correo (ids=%s); se usan todos", len(ids), ids)
        return ids

    def id_de(self, email: str, *, crear: bool = True) -> int | None:
        correo = self._correo(email)
        if correo in self._ids:
            return self._ids[correo]
        with self.sesiones.begin() as sesion:
            encontrado = self._buscar(sesion, correo)
        if encontrado is None and crear:
            encontrado = self._crear(correo, email)
        if encontrado is not None:
            self._ids[correo] = encontrado
        return encontrado

    def _crear(self, correo: str, email: str) -> int:
        with self._lock:
            for intento in range(2):
                try:
                    with self.sesiones.begin() as sesion:
                        existente = self._buscar(sesion, correo)
                        if existente is not None:
                            return existente
                        ahora = ahora_utc()
                        cuenta = CuentaCorreo(usuario_id=self._usuario_sistema(sesion), proveedor=self.proveedor, correo=correo,
                                              credencial_cifrada=self.cifrador.cifrar(self.credencial_de(email) or ""),
                                              automatico_activo=False, activo=True, creado=ahora, actualizado=ahora)
                        sesion.add(cuenta)
                        sesion.flush()
                        logger.info("Cuenta de correo registrada en la base id=%s", cuenta.id)
                        return cuenta.id
                except IntegrityError:
                    # Otro proceso la creó al mismo tiempo: se vuelve a buscar.
                    if intento:
                        raise
        raise RuntimeError("No se pudo registrar la cuenta de correo")  # pragma: no cover

    @staticmethod
    def _usuario_sistema(sesion: Session) -> int:
        existente = sesion.scalars(select(Usuario.id).where(Usuario.usuario == USUARIO_SISTEMA)).first()
        if existente is not None:
            return existente
        ahora = ahora_utc()
        # Inactivo y con una contraseña aleatoria que nadie conoce: no sirve para entrar.
        usuario = Usuario(usuario=USUARIO_SISTEMA, nombre=f"{NOMBRE_PRODUCTO} (proceso automatico)", correo=None, hash_contrasena=hash_contrasena(secrets.token_urlsafe(32)),
                          rol="operador", activo=False, creado=ahora, actualizado=ahora)
        sesion.add(usuario)
        sesion.flush()
        return usuario.id


def _id_documento(sesion: Session, cuenta_ids: list[int], message_id: str, part_id: str) -> int | None:
    return sesion.scalars(select(Documento.id).where(Documento.cuenta_id.in_(cuenta_ids), Documento.message_id == message_id, Documento.part_id == part_id)
                          .order_by(Documento.actualizado.desc(), Documento.id.desc())).first()


# --- Documentos ------------------------------------------------------------------------------------

def registro_desde_fila(fila: Documento) -> dict[str, Any]:
    """Renglón de ``documentos`` → registro con el mismo formato que ``DocumentosJson``."""
    registro = dict(fila.recepcion) if isinstance(fila.recepcion, dict) else {}
    registro.update(
        message_id=fila.message_id,
        part_id=fila.part_id,
        nombre=fila.nombre_archivo,
        ruta=fila.ruta_original or None,
        sha256=fila.sha256 or None,
        tamano=fila.tamano_bytes,
        recibido_en=a_iso(fila.fecha_correo),
        asunto=fila.asunto,
        remitente=fila.remitente,
        guardado_en=a_iso(fila.creado),
        actualizado=a_iso(fila.actualizado),
    )
    return registro


def columnas_desde_registro(registro: dict[str, Any], estado_previo: str | None) -> dict[str, Any]:
    """Registro (formato JSON) → valores de las columnas de ``documentos``."""
    estado, motivo = estado_y_motivo(registro, estado_previo)
    recepcion = {clave: valor for clave, valor in registro.items() if clave not in _CON_COLUMNA}
    clasificacion = registro.get("clasificacion") if isinstance(registro.get("clasificacion"), dict) else {}
    ahora = ahora_utc()
    columnas_clasificacion = {} if not clasificacion else {
        "tipo": _texto(clasificacion.get("tipo"), 10),
        "aseguradora": _texto(clasificacion.get("aseguradora"), 150),
        "estructura": _texto(clasificacion.get("estructura"), 150),
        "version": clasificacion.get("version") if isinstance(clasificacion.get("version"), int) else None,
        "modo": _texto(clasificacion.get("modo"), 10),
    }
    return {
        **columnas_clasificacion,
        "nombre_archivo": (str(registro.get("nombre") or ""))[:255],
        "ruta_original": (str(registro.get("ruta") or ""))[:500],
        "sha256": (str(registro.get("sha256") or ""))[:64],
        "tamano_bytes": registro.get("tamano") if isinstance(registro.get("tamano"), int) else None,
        "fecha_correo": a_utc(registro.get("recibido_en")),
        "asunto": _texto(registro.get("asunto"), 500),
        "remitente": _texto(registro.get("remitente"), 255),
        "estado": estado,
        "motivo": _texto(motivo, 50),
        "recepcion": recepcion,
        "creado": a_utc(registro.get("guardado_en")) or ahora,
        "actualizado": a_utc(registro.get("actualizado")) or ahora,
    }


class DocumentosDb:
    def __init__(self, sesiones: sessionmaker[Session], cuentas: CuentasDb) -> None:
        self.sesiones = sesiones
        self.cuentas = cuentas

    def _consulta(self, cuenta_ids: list[int], message_id: str, part_id: str) -> Any:
        return (select(Documento).where(Documento.cuenta_id.in_(cuenta_ids), Documento.message_id == message_id, Documento.part_id == part_id)
                .order_by(Documento.actualizado.desc(), Documento.id.desc()))

    def obtener(self, email: str, message_id: str, part_id: str) -> dict[str, Any] | None:
        cuenta_ids = self.cuentas.ids_de(email)
        if not cuenta_ids:
            return None
        with self.sesiones.begin() as sesion:
            fila = sesion.scalars(self._consulta(cuenta_ids, message_id, part_id)).first()
            return registro_desde_fila(fila) if fila else None

    def id_fila(self, email: str, message_id: str, part_id: str) -> int | None:
        """Id del renglón de ``documentos`` (para el diagnóstico)."""
        cuenta_ids = self.cuentas.ids_de(email)
        if not cuenta_ids:
            return None
        with self.sesiones.begin() as sesion:
            return _id_documento(sesion, cuenta_ids, message_id, part_id)

    def actualizar(self, email: str, message_id: str, part_id: str, cambio: Callable[[dict[str, Any] | None], dict[str, Any]]) -> dict[str, Any]:
        """Lee el renglón (bloqueado hasta terminar), aplica ``cambio`` y lo escribe en la misma transacción."""
        cuenta_id = self.cuentas.id_de(email)
        assert cuenta_id is not None
        for intento in range(2):
            cuenta_ids = self.cuentas.ids_de(email) or [cuenta_id]
            try:
                with self.sesiones.begin() as sesion:
                    fila = sesion.scalars(self._consulta(cuenta_ids, message_id, part_id).with_for_update()).first()
                    previo = registro_desde_fila(fila) if fila else None
                    nuevo = {**cambio(dict(previo) if previo else None), "message_id": message_id, "part_id": part_id}
                    valores = columnas_desde_registro(nuevo, fila.estado if fila else None)
                    if fila is None:
                        fila = Documento(cuenta_id=cuenta_id, message_id=message_id, part_id=part_id, **valores)
                        sesion.add(fila)
                    else:
                        valores.pop("creado")
                        for columna, valor in valores.items():
                            setattr(fila, columna, valor)
                    sesion.flush()
                    return registro_desde_fila(fila)
            except IntegrityError:
                # Lo insertó otro hilo al mismo tiempo (uq_documentos_adjunto): se repite sobre el renglón que ya existe.
                if intento:
                    raise
        raise RuntimeError("No se pudo guardar el documento")  # pragma: no cover

    def buscar_sha256(self, email: str, sha256: str) -> dict[str, Any] | None:
        cuenta_ids = self.cuentas.ids_de(email)
        if not cuenta_ids:
            return None
        with self.sesiones.begin() as sesion:
            fila = sesion.scalars(select(Documento).where(Documento.cuenta_id.in_(cuenta_ids), Documento.sha256 == sha256, Documento.ruta_original != "")
                                  .order_by(Documento.id)).first()
            return registro_desde_fila(fila) if fila else None

    def listar(self, email: str, *, bandeja: str | None = None) -> list[dict[str, Any]]:
        cuenta_ids = self.cuentas.ids_de(email)
        if not cuenta_ids:
            return []
        with self.sesiones.begin() as sesion:
            # Un mismo adjunto en dos cuentas con el mismo correo: se queda el más reciente.
            unicos: dict[tuple[str, str], dict[str, Any]] = {}
            for fila in sesion.scalars(select(Documento).where(Documento.cuenta_id.in_(cuenta_ids)).order_by(Documento.actualizado, Documento.id)):
                unicos[(fila.message_id, fila.part_id)] = registro_desde_fila(fila)
            registros = list(unicos.values())
        if bandeja is not None:
            registros = [registro for registro in registros if (registro.get("bandeja") or {}).get("estado") == bandeja]
        return registros

    # --- Solo para el importador: datos de la extracción en columnas propias -------------------------

    def anotar_extraccion(self, email: str, message_id: str, part_id: str, extraccion: dict[str, Any]) -> None:
        """Tipo, aseguradora, estructura y estado (extraido/enviado) de una extracción guardada en JSON."""
        self.cuentas.id_de(email)
        cuenta_ids = self.cuentas.ids_de(email)
        tipo_documento = extraccion.get("tipo_documento") or {}
        with self.sesiones.begin() as sesion:
            fila = sesion.scalars(self._consulta(cuenta_ids, message_id, part_id).with_for_update()).first()
            if fila is None:
                return
            fila.tipo = _texto(tipo_documento.get("codigo") or ("EC" if not tipo_documento else None), 10)
            fila.aseguradora = _texto(tipo_documento.get("aseguradora"), 150)
            fila.estructura = _texto(tipo_documento.get("estructura"), 150)
            fila.version = tipo_documento.get("estructura_version") if isinstance(tipo_documento.get("estructura_version"), int) else None
            if fila.estado not in {"captura_manual", "descartado"}:
                fila.estado = {"enviado": "enviado", "revisado": "extraido", "borrador": "extraido"}.get(str(extraccion.get("estado")), fila.estado)


# --- Eventos ---------------------------------------------------------------------------------------

class EventosDb:
    def __init__(self, sesiones: sessionmaker[Session], cuentas: CuentasDb, reloj: Callable[[], datetime] = ahora_utc) -> None:
        self.sesiones = sesiones
        self.cuentas = cuentas
        self.reloj = reloj

    def registrar(self, email: str, *, etapa: str, codigo: str, mensaje: str, message_id: str | None = None, part_id: str | None = None,
                  origen: str | None = None, detalle: dict[str, Any] | None = None) -> dict[str, Any]:
        evento = self.insertar(email, etapa=etapa, codigo=codigo, mensaje=mensaje, message_id=message_id, part_id=part_id, fecha=self.reloj(),
                               origen=origen, detalle=detalle)
        assert evento is not None
        return evento

    def insertar(self, email: str, *, etapa: str, codigo: str, mensaje: str, message_id: str | None, part_id: str | None, fecha: Any,
                 origen: str | None = None, detalle: dict[str, Any] | None = None, omitir_repetido: bool = False) -> dict[str, Any] | None:
        """Inserta un evento con su fecha. Con ``omitir_repetido`` (importador) no inserta uno idéntico ya existente."""
        if etapa not in ETAPAS:
            raise ValueError(f"Etapa desconocida: {etapa}")
        # Eventos del login (sin cuenta de correo): cuenta_id NULL.
        sin_cuenta = email in (None, "", CUENTA_ACCESO)
        cuenta_id = None if sin_cuenta else self.cuentas.id_de(email)
        momento = a_utc(fecha) or ahora_utc()
        codigo_texto = str(codigo)[:50]
        mensaje_texto = str(mensaje or "")[:min(MAX_MENSAJE, 1000)]
        cuenta_ids = [] if sin_cuenta else (self.cuentas.ids_de(email) or [cuenta_id])
        with self.sesiones.begin() as sesion:
            usuario_id = _id_usuario_actual(sesion)
            documento_id = _id_documento(sesion, cuenta_ids, message_id, part_id) if message_id and part_id and cuenta_ids else None
            if omitir_repetido:
                repetido = sesion.scalars(select(Evento.id).where(Evento.cuenta_id == cuenta_id, Evento.documento_id.is_(None) if documento_id is None else Evento.documento_id == documento_id,
                                                                  Evento.etapa == etapa, Evento.codigo == codigo_texto, Evento.fecha == momento, Evento.mensaje == mensaje_texto)).first()
                if repetido is not None:
                    return None
            fila = Evento(documento_id=documento_id, cuenta_id=cuenta_id, usuario_id=usuario_id, etapa=etapa, resultado=resultado_de(codigo_texto),
                          codigo=codigo_texto, mensaje=mensaje_texto, fecha=momento, origen=_texto(origen, 15), detalle=detalle or None)
            sesion.add(fila)
            sesion.flush()
            return {"id": str(fila.id), "fecha": a_iso(fila.fecha), "etapa": etapa, "codigo": codigo_texto, "mensaje": mensaje_texto,
                    "message_id": message_id, "part_id": part_id, "origen": fila.origen, "detalle": fila.detalle, "resultado": fila.resultado,
                    "usuario": usuario_actual().get("usuario")}

    def listar(self, email: str, *, message_id: str | None = None, part_id: str | None = None, etapa: str | None = None,
               desde: str | None = None, hasta: str | None = None, limite: int = 200) -> list[dict[str, Any]]:
        consulta = (select(Evento, Documento.message_id, Documento.part_id, Usuario.usuario).outerjoin(Documento, Evento.documento_id == Documento.id)
                    .outerjoin(Usuario, Evento.usuario_id == Usuario.id))
        if email in (None, "", CUENTA_ACCESO):
            consulta = consulta.where(Evento.cuenta_id.is_(None))
        else:
            cuenta_ids = self.cuentas.ids_de(email)
            if not cuenta_ids:
                return []
            consulta = consulta.where(Evento.cuenta_id.in_(cuenta_ids))
        if message_id is not None:
            consulta = consulta.where(Documento.message_id == message_id)
        if part_id is not None:
            consulta = consulta.where(Documento.part_id == part_id)
        if etapa is not None:
            consulta = consulta.where(Evento.etapa == etapa)
        if (inicio := a_utc(desde)) is not None:
            consulta = consulta.where(Evento.fecha >= inicio)
        if (fin := a_utc(hasta)) is not None:
            consulta = consulta.where(Evento.fecha <= fin)
        consulta = consulta.order_by(Evento.fecha.desc(), Evento.id.desc()).limit(max(1, min(limite, MAX_LISTADO)))
        with self.sesiones.begin() as sesion:
            return [{"id": str(fila.id), "fecha": a_iso(fila.fecha), "etapa": fila.etapa, "codigo": fila.codigo, "mensaje": fila.mensaje or "",
                     "message_id": mid, "part_id": pid, "origen": fila.origen, "detalle": fila.detalle, "resultado": fila.resultado, "usuario": nombre_usuario}
                    for fila, mid, pid, nombre_usuario in sesion.execute(consulta)]


def _id_usuario_actual(sesion: Session) -> int:
    """Id de quien hace la petición; sin login (o en el ciclo automático), el del usuario ``sistema``."""
    actual = usuario_actual()
    if not actual.get("sistema") and str(actual.get("id") or "").isdigit():
        return int(actual["id"])
    return CuentasDb._usuario_sistema(sesion)


# --- Usuarios y sesiones del login ---------------------------------------------------------------

_FECHAS_USUARIO = ("ultimo_acceso", "creado", "actualizado", "bloqueado_hasta", "eliminado_en")
_COLUMNAS_USUARIO = {"usuario", "nombre", "correo", "rol", "activo", "hash_contrasena", "intentos_fallidos", "totp_secreto", "totp_activo", "totp_ultimo_paso",
                     "codigos_respaldo", "superadmin", *_FECHAS_USUARIO}


def _usuario_desde_fila(fila: Usuario) -> dict[str, Any]:
    return {"id": str(fila.id), "usuario": fila.usuario, "nombre": fila.nombre, "correo": fila.correo, "rol": fila.rol, "activo": bool(fila.activo),
            "hash_contrasena": fila.hash_contrasena, "ultimo_acceso": a_iso(fila.ultimo_acceso), "creado": a_iso(fila.creado), "actualizado": a_iso(fila.actualizado),
            "intentos_fallidos": int(fila.intentos_fallidos or 0), "bloqueado_hasta": a_iso(fila.bloqueado_hasta), "totp_secreto": fila.totp_secreto,
            "totp_activo": bool(fila.totp_activo), "totp_ultimo_paso": fila.totp_ultimo_paso,
            "codigos_respaldo": list(fila.codigos_respaldo) if isinstance(fila.codigos_respaldo, list) else None,
            "superadmin": bool(fila.superadmin), "eliminado_en": a_iso(fila.eliminado_en)}


def _columnas_usuario(datos: dict[str, Any]) -> dict[str, Any]:
    columnas = {clave: valor for clave, valor in datos.items() if clave in _COLUMNAS_USUARIO}
    if "correo" in columnas:
        columnas["correo"] = clave_correo(columnas["correo"]) or None
    for clave in _FECHAS_USUARIO:
        if clave in columnas:
            columnas[clave] = a_utc(columnas[clave])
    return columnas


class UsuariosDb:
    """Tabla ``usuarios``. El usuario ``sistema`` (dueño de las cuentas sin asignar) no se lista ni se puede editar."""

    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self.sesiones = sesiones

    def listar(self) -> list[dict[str, Any]]:
        with self.sesiones.begin() as sesion:
            return [_usuario_desde_fila(fila) for fila in sesion.scalars(select(Usuario).where(Usuario.usuario != USUARIO_SISTEMA).order_by(Usuario.id))]

    @staticmethod
    def _fila(sesion: Session, usuario_id: str) -> Usuario | None:
        if not str(usuario_id).isdigit():
            return None
        fila = sesion.get(Usuario, int(usuario_id))
        return None if fila is None or fila.usuario == USUARIO_SISTEMA else fila

    def obtener(self, usuario_id: str) -> dict[str, Any] | None:
        with self.sesiones.begin() as sesion:
            fila = self._fila(sesion, usuario_id)
            return _usuario_desde_fila(fila) if fila else None

    def por_usuario(self, usuario: str) -> dict[str, Any] | None:
        buscado = usuario.strip().lower()
        if not buscado or buscado == USUARIO_SISTEMA:
            return None
        with self.sesiones.begin() as sesion:
            fila = sesion.scalars(select(Usuario).where(func.lower(Usuario.usuario) == buscado)).first()
            return _usuario_desde_fila(fila) if fila else None

    def por_correo(self, correo: str) -> dict[str, Any] | None:
        buscado = clave_correo(correo)
        if not buscado:
            return None
        with self.sesiones.begin() as sesion:
            fila = sesion.scalars(select(Usuario).where(Usuario.correo == buscado, Usuario.eliminado_en.is_(None), Usuario.usuario != USUARIO_SISTEMA)).first()
            return _usuario_desde_fila(fila) if fila else None

    def buscar(self, texto: str, desplazamiento: int, limite: int) -> tuple[list[dict[str, Any]], int]:
        """Una página del tablero en SQL (LIMIT/OFFSET): sin ``sistema`` ni eliminados, por id, y el total.
        ``texto`` se busca con LIKE en el correo y el nombre (sin distinguir mayúsculas; % y _ se toman literales)."""
        condiciones = [Usuario.usuario != USUARIO_SISTEMA, Usuario.eliminado_en.is_(None)]
        buscado = (texto or "").strip()
        if buscado:
            patron = "%" + buscado.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            condiciones.append(or_(Usuario.correo.ilike(patron, escape="\\"), Usuario.nombre.ilike(patron, escape="\\")))
        with self.sesiones.begin() as sesion:
            total = sesion.scalar(select(func.count()).select_from(Usuario).where(*condiciones)) or 0
            filas = sesion.scalars(select(Usuario).where(*condiciones).order_by(Usuario.id).offset(desplazamiento).limit(limite))
            return [_usuario_desde_fila(fila) for fila in filas], int(total)

    @staticmethod
    def _correo_ocupado(sesion: Session, correo: Any, excepto: int | None = None) -> bool:
        buscado = clave_correo(correo)
        if not buscado:
            return False
        consulta = select(Usuario.id).where(Usuario.correo == buscado)
        if excepto is not None:
            consulta = consulta.where(Usuario.id != excepto)
        return sesion.scalars(consulta).first() is not None

    @staticmethod
    def _duplicado(error: IntegrityError) -> UsuarioDuplicado:
        # Dos altas al mismo tiempo: el índice único decide. Por el nombre del índice se sabe cuál fue.
        return UsuarioDuplicado("correo" if "correo" in str(error.orig).lower() else "usuario")

    def crear(self, datos: dict[str, Any]) -> dict[str, Any]:
        ahora = ahora_utc()
        try:
            with self.sesiones.begin() as sesion:
                if sesion.scalars(select(Usuario.id).where(func.lower(Usuario.usuario) == str(datos["usuario"]).lower())).first() is not None:
                    raise UsuarioDuplicado("usuario")
                if self._correo_ocupado(sesion, datos.get("correo")):
                    raise UsuarioDuplicado("correo")
                fila = Usuario(**{"creado": ahora, "actualizado": ahora, **_columnas_usuario({**usuario_vacio(), **datos})})
                sesion.add(fila)
                sesion.flush()
                return _usuario_desde_fila(fila)
        except IntegrityError as error:
            raise self._duplicado(error) from error

    def actualizar(self, usuario_id: str, cambios: dict[str, Any]) -> dict[str, Any] | None:
        try:
            with self.sesiones.begin() as sesion:
                fila = self._fila(sesion, usuario_id)
                if fila is None:
                    return None
                if "correo" in cambios and self._correo_ocupado(sesion, cambios["correo"], excepto=fila.id):
                    raise UsuarioDuplicado("correo")
                for columna, valor in _columnas_usuario(cambios).items():
                    setattr(fila, columna, valor)
                fila.actualizado = a_utc(cambios.get("actualizado")) or ahora_utc()
                sesion.flush()
                return _usuario_desde_fila(fila)
        except IntegrityError as error:
            raise self._duplicado(error) from error


class PropietariosDb:
    """Dueño de cada cuenta: ``cuentas_correo.usuario_id`` del renglón principal de ese correo. El usuario
    ``sistema`` significa "sin asignar" (solo la ven los administradores)."""

    def __init__(self, sesiones: sessionmaker[Session], cuentas: CuentasDb) -> None:
        self.sesiones = sesiones
        self.cuentas = cuentas

    def propietario(self, correo: str) -> str | None:
        clave = correo.strip().lower()
        with self.sesiones.begin() as sesion:
            fila = sesion.execute(select(CuentaCorreo.usuario_id, Usuario.usuario).join(Usuario, CuentaCorreo.usuario_id == Usuario.id)
                                  .where(func.lower(func.trim(CuentaCorreo.correo)) == clave).order_by(CuentaCorreo.activo.desc(), CuentaCorreo.id)).first()
        if fila is None or fila[1] == USUARIO_SISTEMA:
            return None
        return str(fila[0])

    def asignar(self, correo: str, usuario_id: str | None) -> None:
        cuenta_id = self.cuentas.id_de(correo)
        with self.sesiones.begin() as sesion:
            fila = sesion.get(CuentaCorreo, cuenta_id)
            assert fila is not None
            fila.usuario_id = int(usuario_id) if usuario_id and str(usuario_id).isdigit() else CuentasDb._usuario_sistema(sesion)
            fila.actualizado = ahora_utc()

    def todos(self) -> dict[str, str]:
        salida: dict[str, str] = {}
        with self.sesiones.begin() as sesion:
            for correo, usuario_id, nombre in sesion.execute(select(CuentaCorreo.correo, CuentaCorreo.usuario_id, Usuario.usuario).join(Usuario, CuentaCorreo.usuario_id == Usuario.id)
                                                             .order_by(CuentaCorreo.activo, CuentaCorreo.id.desc())):
                # El renglón principal (activo, el de id menor) queda al final y manda.
                clave = str(correo).strip().lower()
                if nombre == USUARIO_SISTEMA:
                    salida.pop(clave, None)
                else:
                    salida[clave] = str(usuario_id)
        return salida


def _sesion_desde_fila(fila: Sesion) -> dict[str, Any]:
    return {"token_hash": fila.token_hash, "usuario_id": str(fila.usuario_id), "estado": fila.estado, "creada": a_iso(fila.creada),
            "ultima_actividad": a_iso(fila.ultima_actividad), "ip": fila.ip, "agente": fila.agente}


class SesionesDb:
    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self.sesiones = sesiones

    def crear(self, sesion_nueva: dict[str, Any]) -> None:
        with self.sesiones.begin() as sesion:
            sesion.add(Sesion(token_hash=sesion_nueva["token_hash"], usuario_id=int(sesion_nueva["usuario_id"]), estado=sesion_nueva.get("estado") or "activa",
                              creada=a_utc(sesion_nueva.get("creada")) or ahora_utc(), ultima_actividad=a_utc(sesion_nueva.get("ultima_actividad")) or ahora_utc(),
                              ip=_texto(sesion_nueva.get("ip"), 45), agente=_texto(sesion_nueva.get("agente"), 255)))

    def obtener(self, token_hash: str) -> dict[str, Any] | None:
        with self.sesiones.begin() as sesion:
            fila = sesion.scalars(select(Sesion).where(Sesion.token_hash == token_hash)).first()
            return _sesion_desde_fila(fila) if fila else None

    def actualizar(self, token_hash: str, cambios: dict[str, Any]) -> None:
        with self.sesiones.begin() as sesion:
            fila = sesion.scalars(select(Sesion).where(Sesion.token_hash == token_hash)).first()
            if fila is None:
                return
            for clave, valor in cambios.items():
                if clave == "estado":
                    fila.estado = str(valor)
                elif clave in {"ultima_actividad", "creada"}:
                    setattr(fila, clave, a_utc(valor) or ahora_utc())
                elif clave in CAMPOS_SESION and clave not in {"token_hash", "usuario_id"}:
                    setattr(fila, clave, valor)

    def borrar(self, token_hash: str) -> None:
        with self.sesiones.begin() as sesion:
            sesion.execute(delete(Sesion).where(Sesion.token_hash == token_hash))

    def borrar_de_usuario(self, usuario_id: str, excepto: str | None = None) -> int:
        if not str(usuario_id).isdigit():
            return 0
        consulta = delete(Sesion).where(Sesion.usuario_id == int(usuario_id))
        if excepto is not None:
            consulta = consulta.where(Sesion.token_hash != excepto)
        with self.sesiones.begin() as sesion:
            return int(sesion.execute(consulta).rowcount or 0)

    def borrar_inactivas(self, antes_de: str) -> int:
        limite = a_utc(antes_de)
        if limite is None:
            return 0
        with self.sesiones.begin() as sesion:
            return int(sesion.execute(delete(Sesion).where(Sesion.ultima_actividad < limite)).rowcount or 0)


# --- Envíos ----------------------------------------------------------------------------------------

def _datos_enviados(cuerpo: Any) -> Any:
    """El cuerpo que se mandó a SaveData (texto JSON) como JSON; si no se puede leer, el texto tal cual."""
    if cuerpo is None:
        return None
    try:
        return json.loads(cuerpo)
    except (TypeError, ValueError):
        return {"cuerpo": str(cuerpo)}


def _accion(datos_enviados: Any) -> str:
    if isinstance(datos_enviados, dict) and datos_enviados.get("accion") in {"enviar", "eliminar"}:
        return str(datos_enviados["accion"])
    try:
        interno = json.loads(datos_enviados["data"])
    except (TypeError, ValueError, KeyError):
        return "enviar"
    return "eliminar" if isinstance(interno, dict) and interno.get("Eliminar") is True else "enviar"


class EnviosDb:
    def __init__(self, sesiones: sessionmaker[Session], cuentas: CuentasDb) -> None:
        self.sesiones = sesiones
        self.cuentas = cuentas

    @staticmethod
    def columnas(intento: dict[str, Any]) -> dict[str, Any]:
        origen = intento.get("origen") if intento.get("origen") in _ORIGENES_ENVIO else ("automatico" if intento.get("automatico") else "manual")
        respuesta = intento.get("respuesta") if intento.get("respuesta") not in (None, "") else intento.get("error")
        return {
            "origen": origen,
            "estado": ESTADO_ENVIO.get(str(intento.get("resultado")), "error"),
            "codigo_http": intento.get("http_status") if isinstance(intento.get("http_status"), int) else None,
            "respuesta": None if respuesta is None else str(respuesta),
            # Con conectores (Fase C3): la petición completa (método, URL, headers con sensibles ocultos y cuerpo).
            "datos_enviados": _datos_enviados(intento.get("cuerpo")) if not intento.get("peticion") else {
                "accion": intento.get("accion", "enviar"), "conector": intento.get("conector"), "version_cuerpo": intento.get("version_cuerpo"),
                "peticion": {**intento["peticion"], "cuerpo": intento.get("cuerpo")}},
            "fecha": a_utc(intento.get("iniciado_en")) or ahora_utc(),
        }

    def sincronizar(self, email: str, message_id: str, part_id: str, envios: list[dict[str, Any]]) -> None:
        self.sincronizar_contando(email, message_id, part_id, envios)

    def sincronizar_contando(self, email: str, message_id: str, part_id: str, envios: list[dict[str, Any]]) -> tuple[int, int]:
        """(nuevos, actualizados). Un documento que no está en la tabla ``documentos`` no se puede ligar: se omite."""
        cuenta_ids = self.cuentas.ids_de(email) or [self.cuentas.id_de(email)]
        with self.sesiones.begin() as sesion:
            documento_id = _id_documento(sesion, cuenta_ids, message_id, part_id)
            if documento_id is None:
                logger.warning("Envios sin documento en la base (se ligan al importar) message_id=%s part_id=%s", message_id, part_id)
                return 0, 0
            existentes = {fila.intento: fila for fila in sesion.scalars(select(Envio).where(Envio.documento_id == documento_id))}
            nuevos = actualizados = 0
            for numero, intento in enumerate(envios, start=1):
                if not isinstance(intento, dict):
                    continue
                valores = self.columnas(intento)
                fila = existentes.get(numero)
                if fila is None:
                    sesion.add(Envio(documento_id=documento_id, usuario_id=None, intento=numero, **valores))
                    nuevos += 1
                elif any(getattr(fila, columna) != valor for columna, valor in valores.items()):
                    for columna, valor in valores.items():
                        setattr(fila, columna, valor)
                    actualizados += 1
            return nuevos, actualizados

    def listar(self, email: str, message_id: str, part_id: str) -> list[dict[str, Any]]:
        cuenta_ids = self.cuentas.ids_de(email)
        if not cuenta_ids:
            return []
        with self.sesiones.begin() as sesion:
            documento_id = _id_documento(sesion, cuenta_ids, message_id, part_id)
            if documento_id is None:
                return []
            filas = sesion.scalars(select(Envio).where(Envio.documento_id == documento_id).order_by(Envio.intento, Envio.id)).all()
            return [{"id": str(fila.id), "intento": fila.intento, "accion": _accion(fila.datos_enviados), "resultado": RESULTADO_ENVIO.get(fila.estado, fila.estado),
                     "estado": fila.estado, "origen": fila.origen, "http_status": fila.codigo_http, "respuesta": fila.respuesta,
                     "cuerpo": None if fila.datos_enviados is None else json.dumps(fila.datos_enviados, ensure_ascii=False), "iniciado_en": a_iso(fila.fecha)}
                    for fila in filas]


class PestanasDb:
    """Tabla ``usuario_pestanas`` (migración 0005, que ya les dio a los operadores existentes sus pestañas)."""

    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self.sesiones = sesiones

    def inicializado(self) -> bool:
        return True

    def de(self, usuario_id: str) -> list[str]:
        if not str(usuario_id).isdigit():
            return []
        with self.sesiones.begin() as sesion:
            return list(sesion.scalars(select(UsuarioPestana.pestana).where(UsuarioPestana.usuario_id == int(usuario_id)).order_by(UsuarioPestana.id)))

    def fijar(self, usuario_id: str, pestanas: list[str]) -> None:
        if not str(usuario_id).isdigit():
            raise ValueError("Id de usuario inválido.")
        with self.sesiones.begin() as sesion:
            sesion.execute(delete(UsuarioPestana).where(UsuarioPestana.usuario_id == int(usuario_id)))
            sesion.add_all([UsuarioPestana(usuario_id=int(usuario_id), pestana=pestana, creado=ahora_utc()) for pestana in dict.fromkeys(pestanas)])

    def todas(self) -> dict[str, list[str]]:
        salida: dict[str, list[str]] = {}
        with self.sesiones.begin() as sesion:
            for usuario_id, pestana in sesion.execute(select(UsuarioPestana.usuario_id, UsuarioPestana.pestana).order_by(UsuarioPestana.usuario_id, UsuarioPestana.id)):
                salida.setdefault(str(usuario_id), []).append(pestana)
        return salida
