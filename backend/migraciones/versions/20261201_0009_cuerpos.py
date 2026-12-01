"""cuerpos: estructura del cuerpo que se envía por cada tipo de documento, con versiones

Por qué: el mapeo manual ya no es una lista fija de campos. Por cada tipo de documento (EC, A, G, F, RF…) se elige su
conector y se arma la estructura del cuerpo (JSON o XML) que espera ese servicio: propiedades, objetos anidados y
listas, y de dónde sale cada valor (un campo extraído del documento, un valor fijo o un dato del sistema). Cada vez que
se guarda una estructura distinta se crea una versión nueva (v1, v2…), igual que las estructuras de campos.

Crea dos tablas (ya con el prefijo, igual que sus índices, restricciones y llaves):
  - <prefijo>cuerpos: una por cuenta y tipo de documento: su conector (llave a <prefijo>conectores), la etiqueta raíz
    para XML y la versión activa.
  - <prefijo>cuerpo_versiones: cada versión de la estructura (JSON; LONGTEXT en MySQL 5.6). Se borran en cascada con
    su renglón de cuerpos.
No cambia ni borra nada de lo existente. downgrade borra las dos tablas.

Revision ID: 0009_cuerpos
Revises: 0008_conectores
Create Date: 2026-12-01
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from backend.app.db import JSONNexora, con_prefijo

revision: str = "0009_cuerpos"
down_revision: Union[str, None] = "0008_conectores"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CUERPOS = con_prefijo("cuerpos")
VERSIONES = con_prefijo("cuerpo_versiones")
OPCIONES = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}


def upgrade() -> None:
    mysql = op.get_context().dialect.name in {"mysql", "mariadb"}
    id_grande = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    ahora = sa.text("CURRENT_TIMESTAMP")
    ahora_al_cambiar = sa.text("CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP") if mysql else ahora
    op.create_table(
        CUERPOS,
        sa.Column("id", id_grande, primary_key=True, autoincrement=True, comment="Identificador del renglón"),
        sa.Column("cuenta", sa.String(191), nullable=False, comment="Correo de la cuenta dueña de los tipos de documento"),
        sa.Column("tipo_id", sa.String(40), nullable=False, comment="Id del tipo de documento (tipo-ec, tipo-…)"),
        sa.Column("conector_id", id_grande, nullable=True, comment="Conector al que se envían los documentos de este tipo (nexora_conectores.id); NULL = sin elegir"),
        sa.Column("raiz_xml", sa.String(60), nullable=False, server_default=sa.text("'Documento'"), comment="Etiqueta raíz cuando el conector manda XML"),
        sa.Column("version_activa", sa.Integer(), nullable=True, comment="Número de la versión de la estructura que se usa al enviar (v1, v2…)"),
        sa.Column("creado", sa.DateTime(), nullable=False, server_default=ahora, comment="Fecha de alta (UTC)"),
        sa.Column("actualizado", sa.DateTime(), nullable=False, server_default=ahora_al_cambiar, comment="Último cambio del renglón (UTC)"),
        sa.ForeignKeyConstraint(["conector_id"], [f"{con_prefijo('conectores')}.id"], name=con_prefijo("fk_cuerpos_conector")),
        sa.UniqueConstraint("cuenta", "tipo_id", name=con_prefijo("uq_cuerpos_tipo")),
        comment="Nexora: estructura del cuerpo que se envía por cada tipo de documento (conector y versión activa)",
        **OPCIONES,
    )
    op.create_index(con_prefijo("ix_cuerpos_conector"), CUERPOS, ["conector_id"])
    op.create_table(
        VERSIONES,
        sa.Column("id", id_grande, primary_key=True, autoincrement=True, comment="Identificador del renglón"),
        sa.Column("cuerpo_id", id_grande, nullable=False, comment="Estructura a la que pertenece (nexora_cuerpos.id)"),
        sa.Column("numero", sa.Integer(), nullable=False, comment="Número de versión: 1, 2, 3…"),
        sa.Column("estructura", JSONNexora(), nullable=False, comment="JSON (texto): árbol de propiedades y el origen de cada valor (campo, fijo o dato del sistema)"),
        sa.Column("nota", sa.String(300), nullable=True, comment="Qué cambió en esta versión"),
        sa.Column("creado", sa.DateTime(), nullable=False, server_default=ahora, comment="Cuándo se guardó (UTC)"),
        sa.ForeignKeyConstraint(["cuerpo_id"], [f"{CUERPOS}.id"], name=con_prefijo("fk_cuerpo_versiones_cuerpo"), ondelete="CASCADE"),
        sa.UniqueConstraint("cuerpo_id", "numero", name=con_prefijo("uq_cuerpo_versiones")),
        comment="Nexora: versiones de la estructura del cuerpo (propiedades, objetos, listas y de dónde sale cada valor)",
        **OPCIONES,
    )


def downgrade() -> None:
    op.drop_table(VERSIONES)
    op.drop_index(con_prefijo("ix_cuerpos_conector"), table_name=CUERPOS)
    op.drop_table(CUERPOS)
