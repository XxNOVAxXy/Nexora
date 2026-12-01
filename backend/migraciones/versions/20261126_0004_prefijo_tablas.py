"""prefijo en tablas, índices, restricciones únicas y llaves foráneas (usuarios → nexora_usuarios, fk_... → nexora_fk_...)

Por qué: la base del cliente es compartida (unas 400 tablas propias); lo de Nexora debe distinguirse a simple vista
y no chocar con lo suyo (en MySQL el nombre de una llave foránea es único en toda la base). El prefijo sale de
NEXORA_PREFIJO_TABLAS (por defecto nexora_).

No copia ni borra datos en MySQL (compatible con 5.6, que no tiene RENAME INDEX):
  1. un único RENAME TABLE de las 6 tablas (atómico: se renombran todas o ninguna);
  2. se quitan todas las llaves foráneas (DROP FOREIGN KEY) para poder tocar sus índices;
  3. los índices (ix_) y las restricciones únicas (uq_, que en MySQL son índices) se quitan y se vuelven a crear con
     el nombre nuevo (DROP INDEX + ADD INDEX / ADD UNIQUE INDEX);
  4. cada llave foránea se vuelve a crear igual con el nombre nuevo. Si MySQL le había creado un índice implícito con
     el nombre de la llave (columna sin otro índice), ese índice también se quita y se crea con el nombre nuevo.
Los pasos 2 a 4 no son atómicos (MySQL no deshace DDL): respalda antes. downgrade regresa todos los nombres.

La tabla de versiones (alembic_version → nexora_alembic_version) no la renombra esta migración: Alembic la lee antes
de correr nada. Ver docs/db/LEEME.md (un solo RENAME TABLE antes de upgrade head).

Revision ID: 0004_prefijo_tablas
Revises: 0003_login
Create Date: 2026-11-26
"""
from __future__ import annotations

from typing import Callable, Sequence, Union

import sqlalchemy as sa
from alembic import context, op

from backend.app.db import NOMBRES_BASE, con_prefijo

revision: str = "0004_prefijo_tablas"
down_revision: Union[str, None] = "0003_login"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# La estructura tal como la dejó la 0003 (nombres sin prefijo). No depende de los modelos actuales.
INDICES: dict[str, tuple[str, ...]] = {
    "documentos": ("ix_documentos_estado", "ix_documentos_sha256", "ix_documentos_tipo"),
    "envios": ("ix_envios_documento", "ix_envios_estado"),
    "eventos": ("ix_eventos_documento", "ix_eventos_fecha", "ix_eventos_codigo"),
    "sesiones": ("ix_sesiones_usuario", "ix_sesiones_actividad"),
}
UNICAS: dict[str, tuple[str, ...]] = {
    "usuarios": ("uq_usuarios_usuario",),
    "cuentas_correo": ("uq_cuentas_usuario_correo",),
    "documentos": ("uq_documentos_adjunto",),
    "sesiones": ("uq_sesiones_token",),
}
# Columnas de cada índice/restricción única (la estructura que dejó la 0003; no depende de los modelos actuales).
COLUMNAS_UNICAS: dict[str, tuple[str, ...]] = {
    "uq_usuarios_usuario": ("usuario",),
    "uq_cuentas_usuario_correo": ("usuario_id", "correo"),
    "uq_documentos_adjunto": ("cuenta_id", "message_id", "part_id"),
    "uq_sesiones_token": ("token_hash",),
}
COLUMNAS_INDICES: dict[str, tuple[str, ...]] = {
    "ix_documentos_estado": ("estado",),
    "ix_documentos_sha256": ("sha256",),
    "ix_documentos_tipo": ("tipo", "aseguradora"),
    "ix_envios_documento": ("documento_id", "fecha"),
    "ix_envios_estado": ("estado",),
    "ix_eventos_documento": ("documento_id", "fecha"),
    "ix_eventos_fecha": ("fecha",),
    "ix_eventos_codigo": ("codigo",),
    "ix_sesiones_usuario": ("usuario_id",),
    "ix_sesiones_actividad": ("ultima_actividad",),
}
# (tabla, llave, columna, tabla a la que apunta). Todas apuntan a ``id``.
FORANEAS: tuple[tuple[str, str, str, str], ...] = (
    ("cuentas_correo", "fk_cuentas_usuario", "usuario_id", "usuarios"),
    ("documentos", "fk_documentos_cuenta", "cuenta_id", "cuentas_correo"),
    ("envios", "fk_envios_documento", "documento_id", "documentos"),
    ("envios", "fk_envios_usuario", "usuario_id", "usuarios"),
    ("eventos", "fk_eventos_documento", "documento_id", "documentos"),
    ("eventos", "fk_eventos_cuenta", "cuenta_id", "cuentas_correo"),
    ("eventos", "fk_eventos_usuario", "usuario_id", "usuarios"),
    ("sesiones", "fk_sesiones_usuario", "usuario_id", "usuarios"),
)

Nombre = Callable[[str], str]


def _sin_cambio(nombre: str) -> str:
    return nombre


def _revisar_tablas(antes: Nombre, despues: Nombre) -> list[str]:
    """Con conexión: se detiene sin tocar nada si falta una tabla o si ya existe una con el nombre nuevo."""
    existentes = set(sa.inspect(op.get_bind()).get_table_names())
    chocan = [despues(base) for base in NOMBRES_BASE if antes(base) in existentes and despues(base) in existentes]
    if chocan:
        raise RuntimeError(f"Ya existen {', '.join(chocan)} y tambien la tabla con el nombre anterior: no se renombra nada. Revisa la base a mano.")
    faltan = [antes(base) for base in NOMBRES_BASE if antes(base) not in existentes]
    if faltan:
        raise RuntimeError(f"No existen las tablas {', '.join(faltan)}: no se renombra nada.")
    return sorted(existentes)


# --- MySQL / MariaDB: renombra en su lugar ----------------------------------------------------------------------

def _mysql_si_existe_el_indice(tabla: str, indice: str, sentencia: str) -> None:
    """Corre ``sentencia`` solo si ``tabla`` tiene el índice ``indice`` (SQL puro: sirve igual en el script del DBA)."""
    literal = sentencia.replace("'", "''")
    op.execute(f"SET @nexora_paso = (SELECT IF(COUNT(*) > 0, '{literal}', 'DO 0') FROM information_schema.statistics "
               f"WHERE table_schema = DATABASE() AND table_name = '{tabla}' AND index_name = '{indice}')")
    op.execute("PREPARE nexora_paso FROM @nexora_paso")
    op.execute("EXECUTE nexora_paso")
    op.execute("DEALLOCATE PREPARE nexora_paso")


def _columnas(nombres: tuple[str, ...]) -> str:
    return ", ".join(f"`{nombre}`" for nombre in nombres)


def _mysql(antes: Nombre, despues: Nombre) -> None:
    op.execute("RENAME TABLE " + ", ".join(f"`{antes(base)}` TO `{despues(base)}`" for base in NOMBRES_BASE))
    # Primero las llaves foráneas: si no, MySQL no deja quitar un índice que la llave esté usando.
    for base, llave, _columna, _destino in FORANEAS:
        op.execute(f"ALTER TABLE `{despues(base)}` DROP FOREIGN KEY `{antes(llave)}`")
    for base in NOMBRES_BASE:
        unicas = UNICAS.get(base, ())
        indices = INDICES.get(base, ())
        if not unicas and not indices:
            continue
        cambios = [f"DROP INDEX `{antes(indice)}`" for indice in (*unicas, *indices)]
        cambios += [f"ADD UNIQUE INDEX `{despues(indice)}` ({_columnas(COLUMNAS_UNICAS[indice])})" for indice in unicas]
        cambios += [f"ADD INDEX `{despues(indice)}` ({_columnas(COLUMNAS_INDICES[indice])})" for indice in indices]
        op.execute(f"ALTER TABLE `{despues(base)}` " + ", ".join(cambios))
    for base, llave, columna, _destino in FORANEAS:
        tabla = despues(base)
        _mysql_si_existe_el_indice(tabla, antes(llave),
                                  f"ALTER TABLE `{tabla}` DROP INDEX `{antes(llave)}`, ADD INDEX `{despues(llave)}` (`{columna}`)")
    for base, llave, columna, destino in FORANEAS:
        op.execute(f"ALTER TABLE `{despues(base)}` ADD CONSTRAINT `{despues(llave)}` FOREIGN KEY (`{columna}`) REFERENCES `{despues(destino)}` (`id`)")


# --- PostgreSQL: renombra en su lugar ---------------------------------------------------------------------------

def _postgresql(antes: Nombre, despues: Nombre) -> None:
    for base in NOMBRES_BASE:
        op.rename_table(antes(base), despues(base))
    for indices in INDICES.values():
        for indice in indices:
            op.execute(f'ALTER INDEX "{antes(indice)}" RENAME TO "{despues(indice)}"')
    restricciones = [(base, nombre) for base, nombres in UNICAS.items() for nombre in nombres] + [(base, llave) for base, llave, _c, _d in FORANEAS]
    for base, nombre in restricciones:
        op.execute(f'ALTER TABLE "{despues(base)}" RENAME CONSTRAINT "{antes(nombre)}" TO "{despues(nombre)}"')


# --- SQLite (solo pruebas): no renombra restricciones; copia cada tabla a una nueva y borra la anterior -----------

def _sqlite(antes: Nombre, despues: Nombre) -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    def traducir(actual: str) -> str:  # nombre reflejado (con el prefijo de origen) → nombre nuevo
        return despues(actual.removeprefix(antes("")))

    metadata = sa.MetaData()
    nuevas: dict[str, sa.Table] = {}
    indices: list[tuple[str, sa.Table, list[str]]] = []
    for base in NOMBRES_BASE:  # en orden: primero las tablas a las que otras apuntan
        vieja = sa.Table(antes(base), sa.MetaData(), autoload_with=bind)
        partes: list = [columna._copy() for columna in vieja.columns]
        partes += [sa.UniqueConstraint(*u["column_names"], name=traducir(u["name"])) for u in inspector.get_unique_constraints(antes(base))]
        for llave in inspector.get_foreign_keys(antes(base)):
            destino = next(b for b in NOMBRES_BASE if antes(b) == llave["referred_table"])
            partes.append(sa.ForeignKeyConstraint(llave["constrained_columns"], [f"{despues(destino)}.{c}" for c in llave["referred_columns"]],
                                                  name=traducir(llave["name"])))
        nueva = nuevas[base] = sa.Table(despues(base), metadata, *partes)
        nueva.create(bind)
        bind.execute(nueva.insert().from_select([c.name for c in vieja.columns], sa.select(vieja)))
        indices += [(traducir(i["name"]), nueva, i["column_names"]) for i in inspector.get_indexes(antes(base)) if not i.get("unique")]
    for base in reversed(NOMBRES_BASE):  # al revés: nadie apunta ya a la tabla que se borra
        op.drop_table(antes(base))
    for nombre, nueva, columnas in indices:
        sa.Index(nombre, *(nueva.c[c] for c in columnas)).create(bind)


def _cambiar(antes: Nombre, despues: Nombre) -> None:
    if not context.is_offline_mode():
        _revisar_tablas(antes, despues)
    dialecto = op.get_context().dialect.name
    if dialecto in {"mysql", "mariadb"}:
        _mysql(antes, despues)
    elif dialecto == "postgresql":
        _postgresql(antes, despues)
    elif dialecto == "sqlite":
        _sqlite(antes, despues)
    else:
        raise RuntimeError(f"La migracion 0004 no sabe renombrar en {dialecto}.")


def upgrade() -> None:
    _cambiar(_sin_cambio, con_prefijo)


def downgrade() -> None:
    _cambiar(con_prefijo, _sin_cambio)
