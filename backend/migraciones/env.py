"""Entorno de Alembic: la URL sale de DATABASE_URL (.env), nunca de alembic.ini.

- La tabla de versiones lleva el prefijo de las tablas: ``nexora_alembic_version`` (``NEXORA_PREFIJO_TABLAS``).
- Las pruebas pasan su propia conexión en ``config.attributes["connection"]`` (SQLite en memoria) o una URL en
  ``config.attributes["database_url"]`` (SQLite en archivo temporal), para nunca tocar la base del .env.
- En línea, la versión se confirma con un commit explícito: la revisión previa de la tabla de versiones abre una
  transacción implícita y, sin el commit, Alembic no confirmaba el INSERT/UPDATE de la versión (MySQL sí aplicaba el DDL).
- Sin conexión (``--sql``, para generar los scripts de ``docs/db/actualizaciones``) basta el dialecto: se toma de
  ``-x url=...`` o de ``config.attributes["url"]`` y, si no hay, de DATABASE_URL.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context

from backend.app.config import settings
from backend.app.db import TABLA_VERSIONES, Base, crear_motor
from backend.app.db.prefijo import VERSIONES_BASE

config = context.config
target_metadata = Base.metadata
OPCIONES = {"target_metadata": target_metadata, "compare_type": True, "version_table": TABLA_VERSIONES}


def _revisiones_propias() -> set[str]:
    from alembic.script import ScriptDirectory

    return {revision.revision for revision in ScriptDirectory.from_config(config).walk_revisions()}


def _revisar_tabla_de_versiones_anterior(conexion: sa.Connection) -> None:
    """Antes de la 0004 la tabla de versiones se llamaba ``alembic_version``. Si esa tabla es de Nexora (tiene una de
    nuestras revisiones) y aún no existe la nueva, se detiene con el paso a seguir en vez de creer que la base está vacía.
    Una ``alembic_version`` con revisiones ajenas (de otro sistema en la misma base) no se toca ni se mira más."""
    if TABLA_VERSIONES == VERSIONES_BASE:
        return
    nombres = set(sa.inspect(conexion).get_table_names())
    if TABLA_VERSIONES in nombres or VERSIONES_BASE not in nombres:
        return
    version = conexion.execute(sa.text(f"SELECT version_num FROM {VERSIONES_BASE}")).scalar()
    if version in _revisiones_propias():
        raise SystemExit(
            f"La tabla de versiones de Nexora ahora se llama {TABLA_VERSIONES}, y esta base todavia usa {VERSIONES_BASE} "
            f"(version {version}). Renombrala una sola vez y vuelve a correr el comando:\n"
            f"    RENAME TABLE {VERSIONES_BASE} TO {TABLA_VERSIONES};      (PostgreSQL/SQLite: ALTER TABLE {VERSIONES_BASE} RENAME TO {TABLA_VERSIONES};)")


def run_migrations_offline() -> None:
    url = context.get_x_argument(as_dictionary=True).get("url") or config.attributes.get("url") or settings.database_url
    if not url:
        raise SystemExit("Falta DATABASE_URL en el .env (o -x url=mysql+pymysql:// para solo generar el SQL).")
    context.configure(url=url, literal_binds=True, **OPCIONES)
    with context.begin_transaction():
        context.run_migrations()


def _migrar(conexion: sa.Connection) -> None:
    _revisar_tabla_de_versiones_anterior(conexion)
    context.configure(connection=conexion, **OPCIONES)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    conexion = config.attributes.get("connection")
    if conexion is not None:
        _migrar(conexion)
        return
    url = config.attributes.get("database_url") or settings.database_url
    if not url:
        raise SystemExit("Falta DATABASE_URL en el .env.")
    motor = crear_motor(url)
    try:
        with motor.connect() as conexion:
            _migrar(conexion)
            # Si la revisión previa dejó abierta una transacción, Alembic no la confirma: se confirma aquí.
            conexion.commit()
    finally:
        motor.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
