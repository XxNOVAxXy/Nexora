"""usuarios_correo: login con correo (único), SuperAdmin y borrado lógico de usuarios (P-0)

Por qué: desde P-0 se inicia sesión con el correo, no con el nombre de usuario. El primer administrador es el
SuperAdmin (no se puede eliminar, dar de baja ni cambiarle el rol, y solo él administra a los administradores).
Eliminar un usuario es un borrado lógico: el renglón se queda para que la bitácora siga diciendo quién hizo cada cosa.

Cambios en <prefijo>usuarios:
  1. correo: se normaliza (sin espacios y en minúsculas; vacío = NULL). Si dos usuarios tenían el mismo correo, se
     queda con el más antiguo (id menor) y a los demás se les deja en NULL: siguen entrando con su nombre de usuario
     hasta que el administrador les capture un correo. Pasa a VARCHAR(191) (índice único en MySQL 5.6) y se le pone
     el índice único <prefijo>ix_usuarios_correo (varios NULL sí se permiten). Si algún correo pasa de 191
     caracteres, se detiene sin cambiar nada.
  2. superadmin (BOOLEAN, FALSE): se marca al primer administrador (el de id menor; activo si hay alguno).
  3. eliminado_en (DATETIME NULL): cuándo se eliminó (borrado lógico). Al eliminar, el correo queda en NULL para que
     se pueda volver a usar.
No borra datos de nadie. downgrade quita el índice y las dos columnas y regresa correo a VARCHAR(255).

Revision ID: 0007_usuarios_correo
Revises: 0006_indices_mysql56
Create Date: 2026-11-30
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

from backend.app.db import con_prefijo

revision: str = "0007_usuarios_correo"
down_revision: Union[str, None] = "0006_indices_mysql56"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLA = con_prefijo("usuarios")
INDICE = con_prefijo("ix_usuarios_correo")
SISTEMA = "sistema"
LARGO, LARGO_ANTERIOR = 191, 255
COMENTARIOS = {
    "correo": "Correo para iniciar sesión (único, sin espacios y en minúsculas); NULL en usuarios antiguos sin correo o eliminados",
    "correo_anterior": "Correo de contacto del usuario (opcional)",
    "superadmin": "El primer administrador: no se puede eliminar, dar de baja ni cambiarle el rol",
    "eliminado_en": "Borrado lógico: cuándo se eliminó (UTC). NULL = no eliminado",
}


def _literal(texto: str) -> str:
    return "'" + texto.replace("\\", "\\\\").replace("'", "''") + "'"


def _mysql() -> bool:
    return op.get_context().dialect.name in {"mysql", "mariadb"}


def _usa_comentarios() -> bool:
    """El script del DBA lleva comentarios (como instalacion_completa.sql); con conexión, solo si la tabla ya los usa."""
    if context.is_offline_mode():
        return True
    columnas = sa.inspect(op.get_bind()).get_columns(TABLA)
    return any(columna.get("comment") for columna in columnas)


def _comentario(clave: str, comentarios: bool) -> str:
    return f" COMMENT {_literal(COMENTARIOS[clave])}" if comentarios else ""


# --- 1. Correo ------------------------------------------------------------------------------------------------

def _normalizar_correos() -> None:
    op.execute(f"UPDATE {TABLA} SET correo = NULLIF(LOWER(TRIM(correo)), '') WHERE correo IS NOT NULL")
    if context.is_offline_mode():
        # Script del DBA (MySQL): el más antiguo conserva el correo; a los repetidos se les deja en NULL.
        op.execute(f"UPDATE `{TABLA}` AS repetido JOIN `{TABLA}` AS primero ON primero.correo = repetido.correo AND primero.id < repetido.id "
                   "SET repetido.correo = NULL")
        return
    conexion = op.get_bind()
    vistos: set[str] = set()
    repetidos: list[int] = []
    for usuario_id, correo in conexion.execute(sa.text(f"SELECT id, correo FROM {TABLA} WHERE correo IS NOT NULL ORDER BY id")):
        if correo in vistos:
            repetidos.append(int(usuario_id))
        vistos.add(correo)
    for usuario_id in repetidos:
        conexion.execute(sa.text(f"UPDATE {TABLA} SET correo = NULL WHERE id = :id"), {"id": usuario_id})
    largos = conexion.execute(sa.text(f"SELECT COUNT(*) FROM {TABLA} WHERE LENGTH(correo) > {LARGO}")).scalar()
    if largos:
        raise RuntimeError(f"{largos} correo(s) de {TABLA} pasan de {LARGO} caracteres: no se cambia nada. Corrígelos a mano y vuelve a correrla.")


def _cambiar_largo_correo(largo: int, comentarios: bool, clave_comentario: str) -> None:
    if _mysql():
        sentencia = f"ALTER TABLE `{TABLA}` MODIFY `correo` VARCHAR({largo}) NULL" + _comentario(clave_comentario, comentarios)
        if largo < LARGO_ANTERIOR:
            # Igual que la 0006: si algún correo no cabe, el script se detiene en vez de recortarlo.
            aviso = f"ERROR correo pasa de {largo}: no se cambio nada"
            op.execute(f"SET @nexora_paso = (SELECT IF(COUNT(*) = 0, {_literal(sentencia)}, {_literal(f'SELECT 1 FROM `{aviso}`')}) "
                       f"FROM `{TABLA}` WHERE CHAR_LENGTH(`correo`) > {largo})")
            op.execute("PREPARE nexora_paso FROM @nexora_paso")
            op.execute("EXECUTE nexora_paso")
            op.execute("DEALLOCATE PREPARE nexora_paso")
        else:
            op.execute(sentencia)
    elif op.get_context().dialect.name != "sqlite":
        # PostgreSQL. SQLite (solo pruebas) no respeta el largo de VARCHAR.
        op.alter_column(TABLA, "correo", type_=sa.String(largo), existing_type=sa.String(LARGO_ANTERIOR if largo == LARGO else LARGO), existing_nullable=True)


# --- 2. SuperAdmin --------------------------------------------------------------------------------------------

def _marcar_superadmin() -> None:
    condicion = f"rol = 'admin' AND usuario <> '{SISTEMA}'"
    if context.is_offline_mode():
        # Variables de sesión: MySQL no deja leer en un subquery la misma tabla que se actualiza.
        op.execute(f"SET @nexora_superadmin = (SELECT COALESCE((SELECT MIN(id) FROM `{TABLA}` WHERE {condicion} AND activo = TRUE), "
                   f"(SELECT MIN(id) FROM `{TABLA}` WHERE {condicion})))")
        op.execute(f"UPDATE `{TABLA}` SET superadmin = TRUE WHERE id = @nexora_superadmin")
        return
    conexion = op.get_bind()
    primero = conexion.execute(sa.text(f"SELECT MIN(id) FROM {TABLA} WHERE {condicion} AND activo = :si"), {"si": True}).scalar()
    if primero is None:
        primero = conexion.execute(sa.text(f"SELECT MIN(id) FROM {TABLA} WHERE {condicion}")).scalar()
    if primero is not None:
        conexion.execute(sa.text(f"UPDATE {TABLA} SET superadmin = :si WHERE id = :id"), {"si": True, "id": int(primero)})


def upgrade() -> None:
    comentarios = _usa_comentarios() and _mysql()
    _normalizar_correos()
    _cambiar_largo_correo(LARGO, comentarios, "correo")
    if _mysql():
        op.execute(f"ALTER TABLE `{TABLA}` ADD COLUMN `superadmin` BOOLEAN NOT NULL DEFAULT FALSE{_comentario('superadmin', comentarios)}, "
                   f"ADD COLUMN `eliminado_en` DATETIME NULL{_comentario('eliminado_en', comentarios)}")
    else:
        op.add_column(TABLA, sa.Column("superadmin", sa.Boolean(), nullable=False, server_default=sa.false()))
        op.add_column(TABLA, sa.Column("eliminado_en", sa.DateTime(), nullable=True))
    op.create_index(INDICE, TABLA, ["correo"], unique=True)
    _marcar_superadmin()


def downgrade() -> None:
    comentarios = _usa_comentarios() and _mysql()
    op.drop_index(INDICE, table_name=TABLA)
    op.drop_column(TABLA, "eliminado_en")
    op.drop_column(TABLA, "superadmin")
    _cambiar_largo_correo(LARGO_ANTERIOR, comentarios, "correo_anterior")
