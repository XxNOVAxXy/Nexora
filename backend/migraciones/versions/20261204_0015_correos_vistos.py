"""correos_vistos: qué correos ya abrió cada usuario en Nexora, para contar los pendientes

Por qué: la insignia de Correos y el punto rojo de cada correo contaban los «no leídos» del buzón (IMAP). Ahora cuentan
los correos PENDIENTES de revisar en Nexora: los que el usuario no ha abierto o que siguen «Sin extraer». «Abierto» es un
estado propio de Nexora, por usuario: no cambia las marcas de leído del buzón.

Crea <prefijo>correos_vistos: un renglón por (usuario, cuenta, correo) con la fecha en que lo abrió. ``message_id`` = ``*``
es un corte («Marcar todos como vistos»: lo recibido hasta esa fecha cuenta como visto); con ``usuario_id`` = -1, el corte
inicial de la cuenta, que Nexora pone la primera vez: los correos que ya existían empiezan como vistos. downgrade borra
la tabla (la insignia vuelve a contar todo como no visto hasta el siguiente corte).

Revision ID: 0015_correos_vistos
Revises: 0014_ia_proveedores
Create Date: 2026-12-04
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from backend.app.db import con_prefijo

revision: str = "0015_correos_vistos"
down_revision: Union[str, None] = "0014_ia_proveedores"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

VISTOS = con_prefijo("correos_vistos")
OPCIONES = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}


def upgrade() -> None:
    id_grande = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    op.create_table(
        VISTOS,
        sa.Column("id", id_grande, primary_key=True, autoincrement=True, comment="Identificador del renglón"),
        sa.Column("usuario_id", sa.BigInteger(), nullable=False,
                  comment="Usuario (id de usuarios); 0 = sin sesión (sistema); -1 = corte inicial de la cuenta"),
        sa.Column("cuenta", sa.String(64), nullable=False, comment="Cuenta de correo (huella del correo de la cuenta, como cuentaId)"),
        sa.Column("message_id", sa.String(255), nullable=False, comment="Message-ID del correo (o el id de Nexora si no trae); * = corte"),
        sa.Column("huella", sa.CHAR(64), nullable=False, comment="SHA-256 de message_id (para el índice único)"),
        sa.Column("visto", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP"),
                  comment="Cuándo lo abrió (o fecha del corte) (UTC)"),
        sa.UniqueConstraint("usuario_id", "cuenta", "huella", name=con_prefijo("uq_correos_vistos")),
        comment="Nexora: correos que cada usuario ya abrió en Nexora (no cambia el leído del buzón) y su corte «todos vistos»",
        **OPCIONES,
    )


def downgrade() -> None:
    op.drop_table(VISTOS)
