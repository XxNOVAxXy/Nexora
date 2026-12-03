"""ia_llamadas: registro de cada llamada a la IA (proveedor, modelo, milisegundos, resultado y código de error)

Por qué: la bitácora de eventos solo guarda el resultado final de cada documento, ya con los reintentos y los modelos
de respaldo; el tiempo de cada intento solo salía en la consola. Sin eso no se puede medir la confiabilidad de cada
modelo (tasa de éxito, tiempo promedio, 503 / 404 / tiempo agotado).

Crea <prefijo>ia_llamadas: un renglón por intento (también la prueba de conexión y la consulta de modelos). Nunca guarda
el contenido de los documentos, los prompts, las respuestas ni la API key: solo proveedor, modelo, operación, número de
intento, milisegundos, resultado, código de error, estado HTTP y, en ``detalle`` (JSON como LONGTEXT en MySQL 5.6),
los tokens usados. downgrade borra la tabla (es solo un registro).

Revision ID: 0012_ia_llamadas
Revises: 0011_conector_por_defecto
Create Date: 2026-12-03
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from backend.app.db import JSONNexora, con_prefijo

revision: str = "0012_ia_llamadas"
down_revision: Union[str, None] = "0011_conector_por_defecto"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LLAMADAS = con_prefijo("ia_llamadas")
OPCIONES = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}


def upgrade() -> None:
    id_grande = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    op.create_table(
        LLAMADAS,
        sa.Column("id", id_grande, primary_key=True, autoincrement=True, comment="Identificador del renglón"),
        sa.Column("fecha", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP"), comment="Cuándo terminó el intento (UTC)"),
        sa.Column("proveedor", sa.String(20), nullable=False, comment="Proveedor de IA: gemini"),
        sa.Column("modelo", sa.String(100), nullable=False, comment="Modelo que se llamó (gemini-3.1-flash-lite…)"),
        sa.Column("operacion", sa.String(20), nullable=False, comment="extraccion, clasificacion, campo, estructura, prueba o modelos"),
        sa.Column("intento", sa.Integer(), nullable=False, server_default=sa.text("1"), comment="Número de intento con ese modelo: 1, 2, 3"),
        sa.Column("milisegundos", sa.Integer(), nullable=False, comment="Duración del intento en milisegundos"),
        sa.Column("resultado", sa.String(10), nullable=False, comment="ok o error"),
        sa.Column("codigo", sa.String(40), nullable=True, comment="Código del error: authentication, model_unavailable, unavailable, quota, timeout…"),
        sa.Column("estado_http", sa.Integer(), nullable=True, comment="Estado HTTP que respondió el proveedor (401, 404, 429, 503…), si lo hubo"),
        sa.Column("detalle", JSONNexora(), nullable=True, comment="JSON (texto): tokens de entrada, salida y razonamiento. Nunca contenido ni la API key"),
        comment="Nexora: registro de llamadas a la IA (un renglón por intento, sin contenido de documentos ni llaves)",
        **OPCIONES,
    )
    # Fuera de create_table: así el orden del script SQL generado es siempre el mismo.
    op.create_index(con_prefijo("ix_ia_llamadas_fecha"), LLAMADAS, ["fecha"])
    op.create_index(con_prefijo("ix_ia_llamadas_modelo"), LLAMADAS, ["proveedor", "modelo", "fecha"])


def downgrade() -> None:
    op.drop_table(LLAMADAS)
