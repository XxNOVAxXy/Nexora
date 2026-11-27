"""usuario_pestanas: qué pestañas ve cada operador (permisos por pestaña)

Por qué: hasta ahora solo había dos roles (admin y operador). Ahora el administrador marca, por usuario, qué pestañas
ve (Correos, Extracción, Captura manual, Envíos, cada sección de Configuración, Cuentas IMAP). El backend lo revisa
en cada endpoint (403 sin la pestaña). Los administradores ven todo y no tienen renglones aquí.

Crea la tabla <prefijo>usuario_pestanas (ya con el prefijo, igual que sus índices y llaves) y, para que nadie pierda
acceso, le da a cada operador que ya existe las pestañas que hoy ve por su rol: correos, extraccion, captura y envios.
No cambia ni borra nada de lo existente. downgrade borra la tabla (los operadores vuelven a verlo todo por rol).

Revision ID: 0005_usuario_pestanas
Revises: 0004_prefijo_tablas
Create Date: 2026-11-27
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from backend.app.db import con_prefijo

revision: str = "0005_usuario_pestanas"
down_revision: Union[str, None] = "0004_prefijo_tablas"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Lo que un operador veía por su rol antes de esta migración (fijo aquí: no depende del catálogo actual).
PESTANAS_DE_OPERADOR: tuple[str, ...] = ("correos", "extraccion", "captura", "envios")

TABLA = con_prefijo("usuario_pestanas")
USUARIOS = con_prefijo("usuarios")


def upgrade() -> None:
    id_grande = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    # InnoDB y utf8mb4 explícitos: la base del cliente puede tener otro juego de caracteres por omisión. Los
    # comentarios son los mismos de docs/db/instalacion_completa.sql (SQLite, en las pruebas, los ignora).
    op.create_table(
        TABLA,
        sa.Column("id", id_grande, primary_key=True, autoincrement=True, comment="Identificador del renglón"),
        sa.Column("usuario_id", id_grande, nullable=False, comment="Operador al que se le da la pestaña (nexora_usuarios.id); los administradores ven todas"),
        sa.Column("pestana", sa.String(40), nullable=False,
                  comment="Id de la pestaña del catálogo (src/compartido/pestanas.json): correos, extraccion, captura, envios, config.*, imap"),
        sa.Column("creado", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP"), comment="Cuándo se asignó (UTC)"),
        sa.ForeignKeyConstraint(["usuario_id"], [f"{USUARIOS}.id"], name=con_prefijo("fk_usuario_pestanas_usuario"), ondelete="CASCADE"),
        sa.UniqueConstraint("usuario_id", "pestana", name=con_prefijo("uq_usuario_pestanas")),
        comment="Nexora: pestañas que ve cada operador (permisos por pestaña)",
        mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index(con_prefijo("ix_usuario_pestanas_usuario"), TABLA, ["usuario_id"])
    for pestana in PESTANAS_DE_OPERADOR:
        op.execute(f"INSERT INTO {TABLA} (usuario_id, pestana) SELECT id, '{pestana}' FROM {USUARIOS} WHERE rol = 'operador'")


def downgrade() -> None:
    op.drop_index(con_prefijo("ix_usuario_pestanas_usuario"), table_name=TABLA)
    op.drop_table(TABLA)
