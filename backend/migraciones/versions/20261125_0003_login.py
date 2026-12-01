"""login: bloqueo y doble factor en usuarios, y la tabla sesiones

Por qué hace falta: la tabla ``usuarios`` ya tiene usuario, nombre, correo, hash, rol, activo y último acceso, pero
no tiene dónde contar los intentos fallidos (bloqueo temporal tras 5), ni dónde guardar el doble factor (secreto
TOTP cifrado, último código usado y códigos de respaldo). Las sesiones necesitan su propia tabla: la cookie solo
lleva un token aleatorio y aquí se guarda su sha256, el usuario y la última actividad (vencen por inactividad).

Solo agrega: columnas que admiten NULL o tienen DEFAULT y una tabla nueva. No cambia ni borra nada de lo
existente. En MySQL 5.6 ``codigos_respaldo`` es LONGTEXT (JSON serializado en Python). La tabla ``sesiones`` se crea
InnoDB y utf8mb4_unicode_ci. Aplicar: ``alembic -c backend/alembic.ini upgrade head``.

Revision ID: 0003_login
Revises: 0002_recepcion_origen_detalle
Create Date: 2026-11-25
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from backend.app.db import JSONNexora

revision: str = "0003_login"
down_revision: Union[str, None] = "0002_recepcion_origen_detalle"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("usuarios", sa.Column("intentos_fallidos", sa.Integer(), nullable=False, server_default=sa.text("0")))
    op.add_column("usuarios", sa.Column("bloqueado_hasta", sa.DateTime(), nullable=True))
    op.add_column("usuarios", sa.Column("totp_secreto", sa.Text(), nullable=True))
    op.add_column("usuarios", sa.Column("totp_activo", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("usuarios", sa.Column("totp_ultimo_paso", sa.BigInteger(), nullable=True))
    op.add_column("usuarios", sa.Column("codigos_respaldo", JSONNexora(), nullable=True))

    id_grande = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    ahora = sa.text("CURRENT_TIMESTAMP")
    op.create_table(
        "sesiones",
        sa.Column("id", id_grande, primary_key=True, autoincrement=True),
        sa.Column("token_hash", sa.CHAR(64), nullable=False),
        sa.Column("usuario_id", id_grande, nullable=False),
        sa.Column("estado", sa.String(20), nullable=False, server_default=sa.text("'activa'")),
        sa.Column("creada", sa.DateTime(), nullable=False, server_default=ahora),
        sa.Column("ultima_actividad", sa.DateTime(), nullable=False, server_default=ahora),
        sa.Column("ip", sa.String(45), nullable=True),
        sa.Column("agente", sa.String(255), nullable=True),
        sa.ForeignKeyConstraint(["usuario_id"], ["usuarios.id"], name="fk_sesiones_usuario"),
        sa.UniqueConstraint("token_hash", name="uq_sesiones_token"),
        mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index("ix_sesiones_usuario", "sesiones", ["usuario_id"])
    op.create_index("ix_sesiones_actividad", "sesiones", ["ultima_actividad"])


def downgrade() -> None:
    # Quita solo lo que agregó esta migración (las sesiones abiertas se pierden: todos vuelven a iniciar sesión).
    op.drop_index("ix_sesiones_actividad", table_name="sesiones")
    op.drop_index("ix_sesiones_usuario", table_name="sesiones")
    op.drop_table("sesiones")
    for columna in ("codigos_respaldo", "totp_ultimo_paso", "totp_activo", "totp_secreto", "bloqueado_hasta", "intentos_fallidos"):
        op.drop_column("usuarios", columna)
