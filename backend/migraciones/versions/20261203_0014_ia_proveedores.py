"""ia_proveedores: un renglón por proveedor de IA (uno solo activo), con su llave cifrada, modelo, respaldos y estado

Por qué: la configuración de la IA vivía en backend/data/gemini_settings.json, uno por servidor y solo para Gemini. En
la base queda junto a lo demás, lista para más de un proveedor, y guarda el estado de la llave: si el proveedor responde
401/403 queda «llave_invalida» y la pantalla muestra un aviso hasta que se corrija.

Crea <prefijo>ia_proveedores: proveedor (único), activo (solo uno en 1, lo cuida Nexora), habilitado, api_key_cifrada
(Fernet con NEXORA_LLAVE_CIFRADO, nunca en texto plano), modelo, respaldos (JSON), estado, estado_mensaje,
estado_fecha y opciones (JSON). Lo que no está en la base lo pasa Nexora la primera vez que arranca: el contenido de
backend/data/gemini_settings.json (la key ya cifrada, el modelo, los respaldos y las opciones) queda como el renglón
«gemini» activo y el archivo se renombra a gemini_settings.json.migrado (respaldo). downgrade borra la tabla (Nexora
vuelve a usar el archivo .migrado si se renombra a mano).

Revision ID: 0014_ia_proveedores
Revises: 0013_ia_modelos_descartados
Create Date: 2026-12-03
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from backend.app.db import JSONNexora, con_prefijo

revision: str = "0014_ia_proveedores"
down_revision: Union[str, None] = "0013_ia_modelos_descartados"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PROVEEDORES = con_prefijo("ia_proveedores")
OPCIONES = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}


def upgrade() -> None:
    id_grande = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    op.create_table(
        PROVEEDORES,
        sa.Column("id", id_grande, primary_key=True, autoincrement=True, comment="Identificador del renglón"),
        sa.Column("proveedor", sa.String(20), nullable=False, comment="Proveedor de IA: gemini"),
        sa.Column("activo", sa.Boolean(), nullable=False, server_default=sa.false(), comment="El proveedor que usa la extracción (solo uno en 1)"),
        sa.Column("habilitado", sa.Boolean(), nullable=False, server_default=sa.false(), comment="Si la IA está encendida (0 tras «Desconectar»)"),
        sa.Column("api_key_cifrada", sa.Text(), nullable=True, comment="API key cifrada con Fernet (NEXORA_LLAVE_CIFRADO); nunca en texto plano"),
        sa.Column("modelo", sa.String(100), nullable=True, comment="Modelo principal (gemini-flash-lite-latest…)"),
        sa.Column("respaldos", JSONNexora(), nullable=True,
                  comment="JSON (texto): hasta 2 modelos de respaldo, en orden; NULL = los del servidor (GEMINI_FALLBACK_MODELS)"),
        sa.Column("estado", sa.String(30), nullable=False, server_default=sa.text("'sin_probar'"),
                  comment="sin_probar, ok o llave_invalida (el proveedor respondió 401/403: aviso en pantalla)"),
        sa.Column("estado_mensaje", sa.String(300), nullable=True, comment="Motivo del estado, sin la API key"),
        sa.Column("estado_fecha", sa.DateTime(), nullable=True, comment="Cuándo cambió el estado (UTC)"),
        sa.Column("opciones", JSONNexora(), nullable=True,
                  comment="JSON (texto): otras opciones (comparar automáticamente, pruebas de cada modelo con la huella de la key)"),
        sa.Column("creado", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP"), comment="Cuándo se creó (UTC)"),
        sa.Column("actualizado", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP"), comment="Último cambio (UTC)"),
        sa.UniqueConstraint("proveedor", name=con_prefijo("uq_ia_proveedores")),
        comment="Nexora: proveedores de IA (uno solo activo), con su llave cifrada, modelo, respaldos y estado",
        **OPCIONES,
    )


def downgrade() -> None:
    op.drop_table(PROVEEDORES)
