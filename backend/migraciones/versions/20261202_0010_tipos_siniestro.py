"""tipos_siniestro: catálogo de tipos de siniestro del «Aviso de siniestro», cada uno con su plantilla versionada

Por qué: la estructura de un aviso de siniestro es POR TIPO DE SINIESTRO (Colisión, Robo…), no por aseguradora. Cada
tipo del catálogo tiene su nombre, sus palabras clave para detectarlo en el asunto o el cuerpo del correo, si está
activo y la plantilla (los campos) que se llena; la plantilla se versiona (v1, v2…) como las demás estructuras.

Crea dos tablas (ya con el prefijo, igual que sus índices, restricciones y llaves):
  - <prefijo>tipos_siniestro: uno por cuenta y tipo de siniestro: clave, nombre, palabras clave (JSON; LONGTEXT en
    MySQL 5.6), activo, «sistema» (Sin clasificar), orden y la versión activa de su plantilla.
  - <prefijo>tipo_siniestro_versiones: cada versión de la plantilla (campos en JSON). Se borran en cascada con su tipo.
No cambia ni borra nada de lo existente. El catálogo inicial («Colisión» y «Sin clasificar») lo crea Nexora la primera
vez que lo lee por cuenta; si el tipo «Aviso de siniestro» ya tenía la estructura v1 del primer correo, la vincula a
«Colisión». downgrade borra las dos tablas.

Revision ID: 0010_tipos_siniestro
Revises: 0009_cuerpos
Create Date: 2026-12-02
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from backend.app.db import JSONNexora, con_prefijo

revision: str = "0010_tipos_siniestro"
down_revision: Union[str, None] = "0009_cuerpos"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TIPOS = con_prefijo("tipos_siniestro")
VERSIONES = con_prefijo("tipo_siniestro_versiones")
OPCIONES = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}


def upgrade() -> None:
    mysql = op.get_context().dialect.name in {"mysql", "mariadb"}
    id_grande = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    ahora = sa.text("CURRENT_TIMESTAMP")
    ahora_al_cambiar = sa.text("CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP") if mysql else ahora
    op.create_table(
        TIPOS,
        sa.Column("id", id_grande, primary_key=True, autoincrement=True, comment="Identificador del renglón"),
        sa.Column("cuenta", sa.String(191), nullable=False, comment="Correo de la cuenta dueña del catálogo"),
        sa.Column("clave", sa.String(40), nullable=False, comment="Id público del tipo de siniestro (sin-colision, sin-…)"),
        sa.Column("nombre", sa.String(80), nullable=False, comment="Nombre del tipo de siniestro (Colisión, Robo…)"),
        sa.Column("palabras_clave", JSONNexora(), nullable=False, comment="JSON (texto): palabras que lo detectan en el asunto o el cuerpo del correo"),
        sa.Column("activo", sa.Boolean(), nullable=False, server_default=sa.true(), comment="Si se usa para detectar (1) o está desactivado (0)"),
        sa.Column("sistema", sa.Boolean(), nullable=False, server_default=sa.false(), comment="1 = «Sin clasificar»: el que recibe los avisos sin tipo; no se desactiva"),
        sa.Column("orden", sa.Integer(), nullable=False, server_default=sa.text("0"), comment="Orden en pantalla"),
        sa.Column("version_activa", sa.Integer(), nullable=True, comment="Versión de la plantilla que se llena (v1, v2…); NULL = sin plantilla todavía"),
        sa.Column("creado", sa.DateTime(), nullable=False, server_default=ahora, comment="Fecha de alta (UTC)"),
        sa.Column("actualizado", sa.DateTime(), nullable=False, server_default=ahora_al_cambiar, comment="Último cambio del renglón (UTC)"),
        sa.UniqueConstraint("cuenta", "clave", name=con_prefijo("uq_tipos_siniestro_clave")),
        sa.UniqueConstraint("cuenta", "nombre", name=con_prefijo("uq_tipos_siniestro_nombre")),
        comment="Nexora: catálogo de tipos de siniestro del Aviso de siniestro (palabras clave y plantilla vinculada)",
        **OPCIONES,
    )
    op.create_table(
        VERSIONES,
        sa.Column("id", id_grande, primary_key=True, autoincrement=True, comment="Identificador del renglón"),
        sa.Column("tipo_siniestro_id", id_grande, nullable=False, comment="Tipo de siniestro al que pertenece (nexora_tipos_siniestro.id)"),
        sa.Column("numero", sa.Integer(), nullable=False, comment="Número de versión: 1, 2, 3…"),
        sa.Column("campos", JSONNexora(), nullable=False, comment="JSON (texto): campos de la plantilla [{id, nombre, alcance, origen}]"),
        sa.Column("origen", sa.String(20), nullable=False, server_default=sa.text("'manual'"), comment="Quién la creó: ia (primer correo), manual o migrado"),
        sa.Column("nota", sa.String(300), nullable=True, comment="Qué cambió en esta versión"),
        sa.Column("creado", sa.DateTime(), nullable=False, server_default=ahora, comment="Cuándo se guardó (UTC)"),
        sa.ForeignKeyConstraint(["tipo_siniestro_id"], [f"{TIPOS}.id"], name=con_prefijo("fk_tipo_siniestro_versiones"), ondelete="CASCADE"),
        sa.UniqueConstraint("tipo_siniestro_id", "numero", name=con_prefijo("uq_tipo_siniestro_versiones")),
        comment="Nexora: versiones de la plantilla de cada tipo de siniestro (los campos que se llenan)",
        **OPCIONES,
    )


def downgrade() -> None:
    op.drop_table(VERSIONES)
    op.drop_table(TIPOS)
