"""indices_mysql56: correo y message_id a VARCHAR(191) para que sus índices únicos quepan en MySQL 5.6

Por qué: en MySQL 5.6 (sin innodb_large_prefix, que es lo de fábrica) una columna de un índice no puede pasar de
767 bytes; con utf8mb4 (4 bytes por carácter) eso es VARCHAR(191). Dos columnas de índices únicos eran VARCHAR(255):
<prefijo>cuentas_correo.correo (<prefijo>uq_cuentas_usuario_correo) y <prefijo>documentos.message_id
(<prefijo>uq_documentos_adjunto). Las demás columnas con índice ya caben (la más larga es aseguradora, VARCHAR(150)).

No pierde datos: antes de cambiar nada revisa que ningún valor pase de 191 caracteres y, si alguno pasa, se detiene sin
tocar la tabla (message_id siempre se valida a 128 como máximo). Conserva NOT NULL y el comentario de cada columna.
En una base nueva la 0001 ya crea las columnas con 191 y esta migración no cambia nada.
downgrade las regresa a VARCHAR(255) (en MySQL 5.6 sin large_prefix eso no se puede: el índice no cabría).

Revision ID: 0006_indices_mysql56
Revises: 0005_usuario_pestanas
Create Date: 2026-11-30
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

from backend.app.db import con_prefijo

revision: str = "0006_indices_mysql56"
down_revision: Union[str, None] = "0005_usuario_pestanas"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LARGO = 191
LARGO_ANTERIOR = 255
# (tabla, columna, comentario de docs/db/instalacion_completa.sql). Todas son NOT NULL.
COLUMNAS: tuple[tuple[str, str, str], ...] = (
    (con_prefijo("cuentas_correo"), "correo", "Dirección de correo del buzón"),
    (con_prefijo("documentos"), "message_id", "Identificador del correo en el buzón"),
)


def _literal(texto: str) -> str:
    return "'" + texto.replace("\\", "\\\\").replace("'", "''") + "'"


def _comentario(tabla: str, columna: str, por_omision: str) -> str | None:
    """Con conexión, el comentario que la columna tiene hoy (MODIFY lo borra si no se repite); sin conexión, el de
    instalacion_completa.sql."""
    if context.is_offline_mode():
        return por_omision
    for datos in sa.inspect(op.get_bind()).get_columns(tabla):
        if datos["name"] == columna:
            return datos.get("comment") or None
    raise RuntimeError(f"No existe la columna {tabla}.{columna}: no se cambia nada.")


def _revisar_largos(largo: int) -> None:
    """Con conexión: se detiene sin tocar nada si algún valor no cabe en ``largo`` caracteres."""
    if context.is_offline_mode():
        return
    conexion = op.get_bind()
    for tabla, columna, _comentario_columna in COLUMNAS:
        largos = conexion.execute(sa.select(sa.func.count()).select_from(sa.table(tabla, sa.column(columna)))
                                  .where(sa.func.length(sa.column(columna)) > largo)).scalar()
        if largos:
            raise RuntimeError(f"{largos} valor(es) de {tabla}.{columna} pasan de {largo} caracteres: no se cambia nada. Revisa la base a mano.")


def _mysql(largo: int) -> None:
    for tabla, columna, comentario in COLUMNAS:
        actual = _comentario(tabla, columna, comentario)
        sentencia = f"ALTER TABLE `{tabla}` MODIFY `{columna}` VARCHAR({largo}) NOT NULL" + (f" COMMENT {_literal(actual)}" if actual else "")
        # SQL puro, para que el script del DBA también se detenga: si algún valor no cabe, en vez del ALTER se consulta
        # una tabla que no existe y cuyo nombre es el aviso (MySQL 5.6 no deja usar SIGNAL en una sentencia preparada).
        aviso = f"ERROR {columna} pasa de {largo}: no se cambio nada"  # un identificador de MySQL es de 64 como máximo
        op.execute(f"SET @nexora_paso = (SELECT IF(COUNT(*) = 0, {_literal(sentencia)}, {_literal(f'SELECT 1 FROM `{aviso}`')}) "
                   f"FROM `{tabla}` WHERE CHAR_LENGTH(`{columna}`) > {largo})")
        op.execute("PREPARE nexora_paso FROM @nexora_paso")
        op.execute("EXECUTE nexora_paso")
        op.execute("DEALLOCATE PREPARE nexora_paso")


def _cambiar(largo: int, anterior: int) -> None:
    _revisar_largos(largo)
    dialecto = op.get_context().dialect.name
    if dialecto in {"mysql", "mariadb"}:
        _mysql(largo)
        return
    if dialecto == "sqlite":
        # SQLite (solo pruebas) no respeta el largo de VARCHAR; reconstruir la tabla chocaría con las llaves foráneas.
        return
    for tabla, columna, _comentario_columna in COLUMNAS:
        op.alter_column(tabla, columna, type_=sa.String(largo), existing_type=sa.String(anterior), existing_nullable=False)


def upgrade() -> None:
    _cambiar(LARGO, LARGO_ANTERIOR)


def downgrade() -> None:
    _cambiar(LARGO_ANTERIOR, LARGO)
