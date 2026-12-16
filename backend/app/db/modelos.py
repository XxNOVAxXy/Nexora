"""Modelos de las tablas, idénticos a ``docs/db/instalacion_completa.sql`` (nombres, tipos, nulos, índices y llaves).

Todas las tablas llevan el prefijo de ``NEXORA_PREFIJO_TABLAS`` (por defecto ``nexora_``: ``nexora_usuarios``...),
que sale de ``prefijo.py``; aquí solo se usa ``tabla("usuarios")``. Índices, restricciones únicas y llaves
foráneas también: ``nombre("fk_envios_usuario")`` → ``nexora_fk_envios_usuario``.

Solo tipos genéricos de SQLAlchemy, para que el mismo modelo sirva en MySQL y en PostgreSQL:
BIGINT → BigInteger (en SQLite de pruebas, Integer para que el id sea autoincremental), VARCHAR(n) → String(n),
CHAR(64) → CHAR(64), TEXT → Text, BOOLEAN → Boolean, DATETIME → DateTime (sin zona: siempre UTC), JSON → JSONNexora
(JSON nativo en MySQL 5.7+/PostgreSQL y LONGTEXT con serialización en Python en MySQL 5.6).

Estos modelos no crean ni cambian tablas: la estructura la llevan las migraciones de Alembic (``backend/migraciones``)
y los scripts SQL de ``docs/db``. La ``0002`` agrega ``documentos.recepcion``, ``eventos.origen`` y
``eventos.detalle``; la ``0003`` agrega el login (bloqueo y doble factor en ``usuarios`` y la tabla ``sesiones``);
la ``0004`` pone el prefijo a las tablas; la ``0005`` agrega ``usuario_pestanas`` (permisos por pestaña); la ``0008``
agrega ``conectores`` (a dónde se mandan los datos); la ``0009`` agrega ``cuerpos`` y ``cuerpo_versiones`` (la estructura
del cuerpo que se manda por cada tipo de documento, con sus versiones); la ``0010`` agrega ``tipos_siniestro`` y
``tipo_siniestro_versiones`` (catálogo de tipos de siniestro del «Aviso de siniestro» y la plantilla de cada uno); la
``0012`` agrega ``ia_llamadas`` (registro de cada llamada a la IA); la ``0013``, ``ia_modelos_descartados`` (modelos que
respondieron 404 o están retirados); la ``0014``, ``ia_proveedores`` (un renglón por proveedor de IA, uno solo activo); la
``0015``, ``correos_vistos`` (qué correos ya abrió cada usuario en Nexora, para contar los pendientes).

Fechas: todo se guarda en UTC. Los valores los pone siempre Python (``ahora_utc``) y, además, la conexión a MySQL
usa ``time_zone = '+00:00'`` para que los ``DEFAULT CURRENT_TIMESTAMP`` del esquema también queden en UTC.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .prefijo import NOMBRES_TABLAS, nombre, tabla
from .tipos import JSONNexora

# BIGINT AUTO_INCREMENT (PG: BIGSERIAL). SQLite solo autoincrementa INTEGER PRIMARY KEY.
IdGrande = BigInteger().with_variant(Integer(), "sqlite")
AHORA = text("CURRENT_TIMESTAMP")

__all__ = ["NOMBRES_TABLAS", "Base", "Conector", "Cuerpo", "CuerpoVersion", "CuentaCorreo", "Documento", "Envio", "Evento", "IaLlamada", "IaModeloDescartado", "IaProveedor", "CorreoVisto", "JSONNexora", "Sesion", "Usuario", "UsuarioPestana"]


class Base(DeclarativeBase):
    pass


class Usuario(Base):
    __tablename__ = tabla("usuarios")
    __table_args__ = (
        UniqueConstraint("usuario", name=nombre("uq_usuarios_usuario")),
        # Alembic 0007: se entra con el correo (único; varios NULL sí: usuarios antiguos sin correo o eliminados).
        Index(nombre("ix_usuarios_correo"), "correo", unique=True),
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True)
    usuario: Mapped[str] = mapped_column(String(80), nullable=False)
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    correo: Mapped[str | None] = mapped_column(String(191), nullable=True)  # Alembic 0007: sin espacios, en minúsculas
    hash_contrasena: Mapped[str] = mapped_column(String(255), nullable=False)
    rol: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'operador'"))
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    ultimo_acceso: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    creado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA)
    actualizado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, onupdate=func.now())
    # Alembic 0003 (login): intentos fallidos seguidos y bloqueo temporal.
    intentos_fallidos: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    bloqueado_hasta: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Doble factor (TOTP): secreto cifrado con NEXORA_LLAVE_CIFRADO, último paso usado (contra repetición) y
    # códigos de respaldo (solo su sha256; cada uno sirve una vez).
    totp_secreto: Mapped[str | None] = mapped_column(Text, nullable=True)
    totp_activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    totp_ultimo_paso: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    codigos_respaldo: Mapped[Any] = mapped_column(JSONNexora(), nullable=True)
    # Alembic 0007 (P-0): el primer administrador (no se elimina, no se da de baja, no cambia de rol) y borrado lógico.
    superadmin: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    eliminado_en: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CuentaCorreo(Base):
    __tablename__ = tabla("cuentas_correo")
    __table_args__ = (UniqueConstraint("usuario_id", "correo", name=nombre("uq_cuentas_usuario_correo")),)

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True)
    usuario_id: Mapped[int] = mapped_column(IdGrande, ForeignKey(f"{tabla('usuarios')}.id", name=nombre("fk_cuentas_usuario")), nullable=False)
    proveedor: Mapped[str] = mapped_column(String(10), nullable=False)
    # Alembic 0006: VARCHAR(191) para que el índice único quepa en MySQL 5.6 (767 bytes en utf8mb4).
    correo: Mapped[str] = mapped_column(String(191), nullable=False)
    servidor_imap: Mapped[str | None] = mapped_column(String(255), nullable=True)
    puerto_imap: Mapped[int | None] = mapped_column(Integer, nullable=True)
    credencial_cifrada: Mapped[str] = mapped_column(Text, nullable=False)
    automatico_activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    ultima_revision: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    creado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA)
    actualizado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, onupdate=func.now())


class Documento(Base):
    __tablename__ = tabla("documentos")
    __table_args__ = (
        UniqueConstraint("cuenta_id", "message_id", "part_id", name=nombre("uq_documentos_adjunto")),
        Index(nombre("ix_documentos_estado"), "estado"),
        Index(nombre("ix_documentos_sha256"), "sha256"),
        Index(nombre("ix_documentos_tipo"), "tipo", "aseguradora"),
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True)
    cuenta_id: Mapped[int] = mapped_column(IdGrande, ForeignKey(f"{tabla('cuentas_correo')}.id", name=nombre("fk_documentos_cuenta")), nullable=False)
    message_id: Mapped[str] = mapped_column(String(191), nullable=False)  # Alembic 0006: 191 (índice único en MySQL 5.6)
    part_id: Mapped[str] = mapped_column(String(100), nullable=False)
    remitente: Mapped[str | None] = mapped_column(String(255), nullable=True)
    asunto: Mapped[str | None] = mapped_column(String(500), nullable=True)
    fecha_correo: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    nombre_archivo: Mapped[str] = mapped_column(String(255), nullable=False)
    ruta_original: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    tamano_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tipo: Mapped[str | None] = mapped_column(String(10), nullable=True)
    aseguradora: Mapped[str | None] = mapped_column(String(150), nullable=True)
    estructura: Mapped[str | None] = mapped_column(String(150), nullable=True)
    version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    modo: Mapped[str | None] = mapped_column(String(10), nullable=True)
    estado: Mapped[str] = mapped_column(String(30), nullable=False, server_default=text("'leido'"))
    motivo: Mapped[str | None] = mapped_column(String(50), nullable=True)
    datos: Mapped[Any] = mapped_column(JSONNexora(), nullable=True)
    creado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA)
    actualizado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, onupdate=func.now())
    # Alembic 0002: datos de la recepción (attachment_id, mime, diagnostico, bandeja); ``datos`` queda para la extracción.
    recepcion: Mapped[Any] = mapped_column(JSONNexora(), nullable=True)


class Envio(Base):
    __tablename__ = tabla("envios")
    __table_args__ = (
        Index(nombre("ix_envios_documento"), "documento_id", "fecha"),
        Index(nombre("ix_envios_estado"), "estado"),
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True)
    documento_id: Mapped[int] = mapped_column(IdGrande, ForeignKey(f"{tabla('documentos')}.id", name=nombre("fk_envios_documento")), nullable=False)
    usuario_id: Mapped[int | None] = mapped_column(IdGrande, ForeignKey(f"{tabla('usuarios')}.id", name=nombre("fk_envios_usuario")), nullable=True)
    origen: Mapped[str] = mapped_column(String(15), nullable=False)
    estado: Mapped[str] = mapped_column(String(15), nullable=False)
    intento: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    codigo_http: Mapped[int | None] = mapped_column(Integer, nullable=True)
    respuesta: Mapped[str | None] = mapped_column(Text, nullable=True)
    datos_enviados: Mapped[Any] = mapped_column(JSONNexora(), nullable=True)
    fecha: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA)


class Evento(Base):
    __tablename__ = tabla("eventos")
    __table_args__ = (
        Index(nombre("ix_eventos_documento"), "documento_id", "fecha"),
        Index(nombre("ix_eventos_fecha"), "fecha"),
        Index(nombre("ix_eventos_codigo"), "codigo"),
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True)
    documento_id: Mapped[int | None] = mapped_column(IdGrande, ForeignKey(f"{tabla('documentos')}.id", name=nombre("fk_eventos_documento")), nullable=True)
    cuenta_id: Mapped[int | None] = mapped_column(IdGrande, ForeignKey(f"{tabla('cuentas_correo')}.id", name=nombre("fk_eventos_cuenta")), nullable=True)
    usuario_id: Mapped[int | None] = mapped_column(IdGrande, ForeignKey(f"{tabla('usuarios')}.id", name=nombre("fk_eventos_usuario")), nullable=True)
    etapa: Mapped[str] = mapped_column(String(15), nullable=False)
    resultado: Mapped[str] = mapped_column(String(10), nullable=False)
    codigo: Mapped[str | None] = mapped_column(String(50), nullable=True)
    mensaje: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    fecha: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA)
    # Alembic 0002.
    origen: Mapped[str | None] = mapped_column(String(15), nullable=True)
    detalle: Mapped[Any] = mapped_column(JSONNexora(), nullable=True)


class Sesion(Base):
    """Alembic 0003: sesiones del login. El navegador guarda el token en una cookie HttpOnly; aquí solo su sha256."""

    __tablename__ = tabla("sesiones")
    __table_args__ = (
        UniqueConstraint("token_hash", name=nombre("uq_sesiones_token")),
        Index(nombre("ix_sesiones_usuario"), "usuario_id"),
        Index(nombre("ix_sesiones_actividad"), "ultima_actividad"),
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    usuario_id: Mapped[int] = mapped_column(IdGrande, ForeignKey(f"{tabla('usuarios')}.id", name=nombre("fk_sesiones_usuario")), nullable=False)
    # activa | falta_codigo (falta el código de doble factor) | falta_configurar (debe activar el doble factor)
    estado: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'activa'"))
    creada: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA)
    ultima_actividad: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA)
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    agente: Mapped[str | None] = mapped_column(String(255), nullable=True)


class UsuarioPestana(Base):
    """Alembic 0005: qué pestañas ve cada operador (catálogo en ``src/compartido/pestanas.json``). Los administradores
    ven todas y no tienen renglones."""

    __tablename__ = tabla("usuario_pestanas")
    __table_args__ = (
        UniqueConstraint("usuario_id", "pestana", name=nombre("uq_usuario_pestanas")),
        Index(nombre("ix_usuario_pestanas_usuario"), "usuario_id"),
        {"comment": "Nexora: pestañas que ve cada operador (permisos por pestaña)"},
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True, comment="Identificador del renglón")
    usuario_id: Mapped[int] = mapped_column(IdGrande, ForeignKey(f"{tabla('usuarios')}.id", name=nombre("fk_usuario_pestanas_usuario"), ondelete="CASCADE"),
                                            nullable=False, comment="Operador al que se le da la pestaña (nexora_usuarios.id); los administradores ven todas")
    pestana: Mapped[str] = mapped_column(String(40), nullable=False,
                                         comment="Id de la pestaña del catálogo (src/compartido/pestanas.json): correos, extraccion, captura, envios, config.*, imap")
    creado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, comment="Cuándo se asignó (UTC)")


class Conector(Base):
    """Alembic 0008: conectores (pantalla Conectores, solo administradores), a dónde se mandan los datos de los documentos. La
    migración crea el conector «SaveData» de siempre. Los headers sensibles van cifrados con NEXORA_LLAVE_CIFRADO."""

    __tablename__ = tabla("conectores")
    __table_args__ = (
        UniqueConstraint("clave", name=nombre("uq_conectores_clave")),
        UniqueConstraint("nombre", name=nombre("uq_conectores_nombre")),
        {"comment": "Nexora: conectores, servicios que reciben los datos de los documentos (SaveData y otros)"},
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True, comment="Identificador del renglón")
    clave: Mapped[str] = mapped_column(String(40), nullable=False, comment="Id del conector en la API y en los tipos de documento (conector-savedata, conector-…)")
    nombre: Mapped[str] = mapped_column(String(80), nullable=False, comment="Nombre que se muestra (único, sin distinguir mayúsculas)")
    url: Mapped[str | None] = mapped_column(String(2000), nullable=True, comment="URL del servicio; NULL con usa_savedata_url = toma SAVEDATA_URL del backend")
    usa_savedata_url: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false(), comment="Solo SaveData: sin URL propia usa SAVEDATA_URL (se lee en cada envío)")
    metodo: Mapped[str] = mapped_column(String(6), nullable=False, server_default=text("'POST'"), comment="Método HTTP: POST, GET o PUT")
    headers: Mapped[Any] = mapped_column(JSONNexora(), nullable=True,
                                         comment="JSON (texto): headers [{clave, sensible, valor | valor_cifrado}]; los sensibles cifrados con NEXORA_LLAVE_CIFRADO")
    formato: Mapped[str] = mapped_column(String(4), nullable=False, server_default=text("'json'"), comment="Formato del cuerpo: json o xml")
    envolver: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false(), comment="Enviar el cuerpo serializado como texto dentro de un campo (así funciona SaveData)")
    campo_envoltura: Mapped[str] = mapped_column(String(60), nullable=False, server_default=text("'data'"), comment="Nombre del campo que lleva el cuerpo como texto")
    validar_code: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false(), comment="La respuesta JSON trae code: 200 éxito, 404 el registro ya no existe")
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true(), comment="Si se le envía (1) o está desactivado (0)")
    predeterminado: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false(), comment="El conector SaveData que crea la migración (configuración de siempre)")
    por_defecto: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false(),
                                              comment="El conector al que se envía cuando el tipo de documento no elige uno (solo uno en 1)")
    creado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, comment="Fecha de alta (UTC)")
    actualizado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, onupdate=func.now(), comment="Último cambio del renglón (UTC)")


class Cuerpo(Base):
    """Alembic 0009: por cada tipo de documento (de una cuenta), su conector y la versión activa de la estructura del cuerpo.
    Alembic 0016: en el Aviso de siniestro, además una por cada tipo de siniestro (``siniestro``; '' = la compartida)."""

    __tablename__ = tabla("cuerpos")
    __table_args__ = (
        UniqueConstraint("cuenta", "tipo_id", "siniestro", name=nombre("uq_cuerpos_tipo_siniestro")),
        Index(nombre("ix_cuerpos_conector"), "conector_id"),
        {"comment": "Nexora: estructura del cuerpo que se envía por cada tipo de documento (conector y versión activa)"},
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True, comment="Identificador del renglón")
    cuenta: Mapped[str] = mapped_column(String(191), nullable=False, comment="Correo de la cuenta dueña de los tipos de documento")
    tipo_id: Mapped[str] = mapped_column(String(40), nullable=False, comment="Id del tipo de documento (tipo-ec, tipo-…)")
    siniestro: Mapped[str] = mapped_column(String(40), nullable=False, server_default=text("''"),
                                           comment="Aviso de siniestro: clave del tipo de siniestro (sin-gmm…); vacío = la estructura del tipo de documento (compartida)")
    conector_id: Mapped[int | None] = mapped_column(IdGrande, ForeignKey(f"{tabla('conectores')}.id", name=nombre("fk_cuerpos_conector")), nullable=True,
                                                    comment="Conector al que se envían los documentos de este tipo (nexora_conectores.id); NULL = sin elegir")
    raiz_xml: Mapped[str] = mapped_column(String(60), nullable=False, server_default=text("'Documento'"), comment="Etiqueta raíz cuando el conector manda XML")
    version_activa: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="Número de la versión de la estructura que se usa al enviar (v1, v2…)")
    creado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, comment="Fecha de alta (UTC)")
    actualizado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, onupdate=func.now(), comment="Último cambio del renglón (UTC)")


class CuerpoVersion(Base):
    """Alembic 0009: cada versión guardada de la estructura del cuerpo (no se modifican: guardar crea la siguiente)."""

    __tablename__ = tabla("cuerpo_versiones")
    __table_args__ = (
        UniqueConstraint("cuerpo_id", "numero", name=nombre("uq_cuerpo_versiones")),
        {"comment": "Nexora: versiones de la estructura del cuerpo (propiedades, objetos, listas y de dónde sale cada valor)"},
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True, comment="Identificador del renglón")
    cuerpo_id: Mapped[int] = mapped_column(IdGrande, ForeignKey(f"{tabla('cuerpos')}.id", name=nombre("fk_cuerpo_versiones_cuerpo"), ondelete="CASCADE"), nullable=False,
                                           comment="Estructura a la que pertenece (nexora_cuerpos.id)")
    numero: Mapped[int] = mapped_column(Integer, nullable=False, comment="Número de versión: 1, 2, 3…")
    estructura: Mapped[Any] = mapped_column(JSONNexora(), nullable=False, comment="JSON (texto): árbol de propiedades y el origen de cada valor (campo, fijo o dato del sistema)")
    nota: Mapped[str | None] = mapped_column(String(300), nullable=True, comment="Qué cambió en esta versión")
    creado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, comment="Cuándo se guardó (UTC)")


class TipoSiniestro(Base):
    """Alembic 0010: catálogo de tipos de siniestro (Colisión, Sin clasificar…) de una cuenta, con su plantilla activa."""

    __tablename__ = tabla("tipos_siniestro")
    __table_args__ = (
        UniqueConstraint("cuenta", "clave", name=nombre("uq_tipos_siniestro_clave")),
        UniqueConstraint("cuenta", "nombre", name=nombre("uq_tipos_siniestro_nombre")),
        {"comment": "Nexora: catálogo de tipos de siniestro del Aviso de siniestro (palabras clave y plantilla vinculada)"},
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True, comment="Identificador del renglón")
    cuenta: Mapped[str] = mapped_column(String(191), nullable=False, comment="Correo de la cuenta dueña del catálogo")
    clave: Mapped[str] = mapped_column(String(40), nullable=False, comment="Id público del tipo de siniestro (sin-colision, sin-…)")
    nombre: Mapped[str] = mapped_column(String(80), nullable=False, comment="Nombre del tipo de siniestro (Colisión, Robo…)")
    palabras_clave: Mapped[Any] = mapped_column(JSONNexora(), nullable=False, comment="JSON (texto): palabras que lo detectan en el asunto o el cuerpo del correo")
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true(), comment="Si se usa para detectar (1) o está desactivado (0)")
    sistema: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false(), comment="1 = «Sin clasificar»: el que recibe los avisos sin tipo; no se desactiva")
    orden: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"), comment="Orden en pantalla")
    version_activa: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="Versión de la plantilla que se llena (v1, v2…); NULL = sin plantilla todavía")
    creado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, comment="Fecha de alta (UTC)")
    actualizado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, onupdate=func.now(), comment="Último cambio del renglón (UTC)")


class TipoSiniestroVersion(Base):
    """Alembic 0010: cada versión de la plantilla (campos) de un tipo de siniestro; una versión guardada no cambia."""

    __tablename__ = tabla("tipo_siniestro_versiones")
    __table_args__ = (
        UniqueConstraint("tipo_siniestro_id", "numero", name=nombre("uq_tipo_siniestro_versiones")),
        {"comment": "Nexora: versiones de la plantilla de cada tipo de siniestro (los campos que se llenan)"},
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True, comment="Identificador del renglón")
    tipo_siniestro_id: Mapped[int] = mapped_column(IdGrande, ForeignKey(f"{tabla('tipos_siniestro')}.id", name=nombre("fk_tipo_siniestro_versiones"), ondelete="CASCADE"),
                                                   nullable=False, comment="Tipo de siniestro al que pertenece (nexora_tipos_siniestro.id)")
    numero: Mapped[int] = mapped_column(Integer, nullable=False, comment="Número de versión: 1, 2, 3…")
    campos: Mapped[Any] = mapped_column(JSONNexora(), nullable=False, comment="JSON (texto): campos de la plantilla [{id, nombre, alcance, origen}]")
    origen: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'manual'"), comment="Quién la creó: ia (primer correo), manual o migrado")
    nota: Mapped[str | None] = mapped_column(String(300), nullable=True, comment="Qué cambió en esta versión")
    creado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, comment="Cuándo se guardó (UTC)")


class IaLlamada(Base):
    """Alembic 0012: un renglón por intento de llamada a la IA (también la prueba de conexión y la consulta de modelos).
    Nunca guarda el contenido de los documentos, los prompts, las respuestas ni la API key."""

    __tablename__ = tabla("ia_llamadas")
    __table_args__ = (
        Index(nombre("ix_ia_llamadas_fecha"), "fecha"),
        Index(nombre("ix_ia_llamadas_modelo"), "proveedor", "modelo", "fecha"),
        {"comment": "Nexora: registro de llamadas a la IA (un renglón por intento, sin contenido de documentos ni llaves)"},
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True, comment="Identificador del renglón")
    fecha: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, comment="Cuándo terminó el intento (UTC)")
    proveedor: Mapped[str] = mapped_column(String(20), nullable=False, comment="Proveedor de IA: gemini")
    modelo: Mapped[str] = mapped_column(String(100), nullable=False, comment="Modelo que se llamó (gemini-3.1-flash-lite…)")
    operacion: Mapped[str] = mapped_column(String(20), nullable=False, comment="extraccion, clasificacion, campo, estructura, prueba o modelos")
    intento: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"), comment="Número de intento con ese modelo: 1, 2, 3")
    milisegundos: Mapped[int] = mapped_column(Integer, nullable=False, comment="Duración del intento en milisegundos")
    resultado: Mapped[str] = mapped_column(String(10), nullable=False, comment="ok o error")
    codigo: Mapped[str | None] = mapped_column(String(40), nullable=True, comment="Código del error: authentication, model_unavailable, unavailable, quota, timeout…")
    estado_http: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="Estado HTTP que respondió el proveedor (401, 404, 429, 503…), si lo hubo")
    detalle: Mapped[Any] = mapped_column(JSONNexora(), nullable=True, comment="JSON (texto): tokens de entrada, salida y razonamiento. Nunca contenido ni la API key")


class IaModeloDescartado(Base):
    """Alembic 0013: modelos de IA que respondieron 404 o ya no están en la lista del proveedor: no se intentan en cada
    documento. Se borran al cambiar de API key o de proveedor; una prueba de conexión correcta quita el modelo."""

    __tablename__ = tabla("ia_modelos_descartados")
    __table_args__ = (
        UniqueConstraint("proveedor", "modelo", name=nombre("uq_ia_modelos_descartados")),
        {"comment": "Nexora: modelos de IA no disponibles (404 o retirados), se limpia al cambiar de llave o de proveedor"},
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True, comment="Identificador del renglón")
    proveedor: Mapped[str] = mapped_column(String(20), nullable=False, comment="Proveedor de IA: gemini")
    modelo: Mapped[str] = mapped_column(String(100), nullable=False, comment="Modelo que ya no se intenta (gemini-2.5-flash-lite…)")
    codigo: Mapped[str] = mapped_column(String(40), nullable=False, server_default=text("'model_unavailable'"),
                                        comment="Por qué: model_unavailable (respondió 404) o retirado (ya no está en la lista del proveedor)")
    motivo: Mapped[str | None] = mapped_column(String(300), nullable=True, comment="Mensaje del error, sin la API key")
    creado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, comment="Cuándo se descartó (UTC)")


class IaProveedor(Base):
    """Alembic 0014: un renglón por proveedor de IA (gemini, más adelante claude…). Solo uno está activo: el que usa la
    extracción. La API key va cifrada con Fernet (NEXORA_LLAVE_CIFRADO), nunca en texto plano."""

    __tablename__ = tabla("ia_proveedores")
    __table_args__ = (
        UniqueConstraint("proveedor", name=nombre("uq_ia_proveedores")),
        {"comment": "Nexora: proveedores de IA (uno solo activo), con su llave cifrada, modelo, respaldos y estado"},
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True, comment="Identificador del renglón")
    proveedor: Mapped[str] = mapped_column(String(20), nullable=False, comment="Proveedor de IA: gemini")
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false(), comment="El proveedor que usa la extracción (solo uno en 1)")
    habilitado: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false(), comment="Si la IA está encendida (0 tras «Desconectar»)")
    api_key_cifrada: Mapped[str | None] = mapped_column(Text, nullable=True, comment="API key cifrada con Fernet (NEXORA_LLAVE_CIFRADO); nunca en texto plano")
    modelo: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="Modelo principal (gemini-flash-lite-latest…)")
    respaldos: Mapped[Any] = mapped_column(JSONNexora(), nullable=True,
                                           comment="JSON (texto): hasta 2 modelos de respaldo, en orden; NULL = los del servidor (GEMINI_FALLBACK_MODELS)")
    estado: Mapped[str] = mapped_column(String(30), nullable=False, server_default=text("'sin_probar'"),
                                        comment="sin_probar, ok o llave_invalida (el proveedor respondió 401/403: aviso en pantalla)")
    estado_mensaje: Mapped[str | None] = mapped_column(String(300), nullable=True, comment="Motivo del estado, sin la API key")
    estado_fecha: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="Cuándo cambió el estado (UTC)")
    opciones: Mapped[Any] = mapped_column(JSONNexora(), nullable=True,
                                          comment="JSON (texto): otras opciones (comparar automáticamente, pruebas de cada modelo con la huella de la key)")
    creado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, comment="Cuándo se creó (UTC)")
    actualizado: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, comment="Último cambio (UTC)")


class CorreoVisto(Base):
    """Alembic 0015: qué correos ya abrió cada usuario en Nexora (estado propio de la app: no toca las marcas de leído del
    buzón). Un correo es pendiente si el usuario no lo ha abierto o si sigue «Sin extraer». Renglón por (usuario, cuenta,
    correo); ``message_id`` = ``*`` es el corte: lo recibido hasta esa fecha cuenta como visto («Marcar todos como
    vistos»; con ``usuario_id`` = -1, el corte inicial de la cuenta: los correos que ya existían al instalar el cambio)."""

    __tablename__ = tabla("correos_vistos")
    __table_args__ = (
        UniqueConstraint("usuario_id", "cuenta", "huella", name=nombre("uq_correos_vistos")),
        {"comment": "Nexora: correos que cada usuario ya abrió en Nexora (no cambia el leído del buzón) y su corte «todos vistos»"},
    )

    id: Mapped[int] = mapped_column(IdGrande, primary_key=True, autoincrement=True, comment="Identificador del renglón")
    usuario_id: Mapped[int] = mapped_column(BigInteger, nullable=False,
                                            comment="Usuario (id de usuarios); 0 = sin sesión (sistema); -1 = corte inicial de la cuenta")
    cuenta: Mapped[str] = mapped_column(String(64), nullable=False, comment="Cuenta de correo (huella del correo de la cuenta, como cuentaId)")
    message_id: Mapped[str] = mapped_column(String(255), nullable=False, comment="Message-ID del correo (o el id de Nexora si no trae); * = corte")
    huella: Mapped[str] = mapped_column(CHAR(64), nullable=False, comment="SHA-256 de message_id (para el índice único)")
    visto: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=AHORA, comment="Cuándo lo abrió (o fecha del corte) (UTC)")
