"""ia_modelos_descartados: modelos de IA que respondieron 404 o están retirados (persistente, no solo en memoria)

Por qué: un modelo que da 404 («no longer available to new users») o que ya no aparece en la lista del proveedor se
descartaba solo en memoria; al reiniciar el backend se volvía a intentar en cada documento (y a fallar).

Crea <prefijo>ia_modelos_descartados: un renglón por (proveedor, modelo) con el motivo y el código (model_unavailable o
retirado). Se borra al guardar otra API key o cambiar de proveedor; una prueba de conexión correcta con un modelo lo
quita. downgrade borra la tabla (los modelos se vuelven a probar).

Revision ID: 0013_ia_modelos_descartados
Revises: 0012_ia_llamadas
Create Date: 2026-12-03
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from backend.app.db import con_prefijo

revision: str = "0013_ia_modelos_descartados"
down_revision: Union[str, None] = "0012_ia_llamadas"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DESCARTADOS = con_prefijo("ia_modelos_descartados")
OPCIONES = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}


def upgrade() -> None:
    id_grande = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    op.create_table(
        DESCARTADOS,
        sa.Column("id", id_grande, primary_key=True, autoincrement=True, comment="Identificador del renglón"),
        sa.Column("proveedor", sa.String(20), nullable=False, comment="Proveedor de IA: gemini"),
        sa.Column("modelo", sa.String(100), nullable=False, comment="Modelo que ya no se intenta (gemini-2.5-flash-lite…)"),
        sa.Column("codigo", sa.String(40), nullable=False, server_default=sa.text("'model_unavailable'"),
                  comment="Por qué: model_unavailable (respondió 404) o retirado (ya no está en la lista del proveedor)"),
        sa.Column("motivo", sa.String(300), nullable=True, comment="Mensaje del error, sin la API key"),
        sa.Column("creado", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP"), comment="Cuándo se descartó (UTC)"),
        sa.UniqueConstraint("proveedor", "modelo", name=con_prefijo("uq_ia_modelos_descartados")),
        comment="Nexora: modelos de IA no disponibles (404 o retirados), se limpia al cambiar de llave o de proveedor",
        **OPCIONES,
    )


def downgrade() -> None:
    op.drop_table(DESCARTADOS)
