"""conectores: a dónde se mandan los datos de los documentos (Configuración → Conectores)

Por qué: el destino de los datos ya no es solo SaveData. Cada conector es un servicio HTTP configurable: URL, método
(POST, GET o PUT), headers, formato del cuerpo (JSON o XML) y si el cuerpo va como texto dentro de un campo
({"data": "<json como string>"}), que es como funciona SaveData.

Crea la tabla <prefijo>conectores (ya con el prefijo, igual que sus restricciones únicas) y el conector «SaveData» con
la configuración de siempre: POST, JSON dentro de "data", validar el "code" de la respuesta y la URL de SAVEDATA_URL
(se lee del .env en cada envío, así que no hay que copiarla). Los headers sensibles se guardan cifrados con
NEXORA_LLAVE_CIFRADO dentro de la columna headers. Si Nexora tenía conectores en backend/data/conectores.json, los
pasa a esta tabla la primera vez que arranca con NEXORA_ALMACEN=db (y renombra el archivo a conectores.json.importado).
No cambia ni borra nada de lo existente. downgrade borra la tabla.

Revision ID: 0008_conectores
Revises: 0007_usuarios_correo
Create Date: 2026-12-01
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from backend.app.db import JSONNexora, con_prefijo

revision: str = "0008_conectores"
down_revision: Union[str, None] = "0007_usuarios_correo"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLA = con_prefijo("conectores")


def upgrade() -> None:
    mysql = op.get_context().dialect.name in {"mysql", "mariadb"}
    id_grande = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    ahora = sa.text("CURRENT_TIMESTAMP")
    ahora_al_cambiar = sa.text("CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP") if mysql else ahora
    # InnoDB y utf8mb4 explícitos; los comentarios son los de docs/db/instalacion_completa.sql (SQLite los ignora).
    op.create_table(
        TABLA,
        sa.Column("id", id_grande, primary_key=True, autoincrement=True, comment="Identificador del renglón"),
        sa.Column("clave", sa.String(40), nullable=False, comment="Id del conector en la API y en los tipos de documento (conector-savedata, conector-…)"),
        sa.Column("nombre", sa.String(80), nullable=False, comment="Nombre que se muestra (único, sin distinguir mayúsculas)"),
        sa.Column("url", sa.String(2000), nullable=True, comment="URL del servicio; NULL con usa_savedata_url = toma SAVEDATA_URL del backend"),
        sa.Column("usa_savedata_url", sa.Boolean(), nullable=False, server_default=sa.false(), comment="Solo SaveData: sin URL propia usa SAVEDATA_URL (se lee en cada envío)"),
        sa.Column("metodo", sa.String(6), nullable=False, server_default=sa.text("'POST'"), comment="Método HTTP: POST, GET o PUT"),
        sa.Column("headers", JSONNexora(), nullable=True, comment="JSON (texto): headers [{clave, sensible, valor | valor_cifrado}]; los sensibles cifrados con NEXORA_LLAVE_CIFRADO"),
        sa.Column("formato", sa.String(4), nullable=False, server_default=sa.text("'json'"), comment="Formato del cuerpo: json o xml"),
        sa.Column("envolver", sa.Boolean(), nullable=False, server_default=sa.false(), comment="Enviar el cuerpo serializado como texto dentro de un campo (así funciona SaveData)"),
        sa.Column("campo_envoltura", sa.String(60), nullable=False, server_default=sa.text("'data'"), comment="Nombre del campo que lleva el cuerpo como texto"),
        sa.Column("validar_code", sa.Boolean(), nullable=False, server_default=sa.false(), comment="La respuesta JSON trae code: 200 éxito, 404 el registro ya no existe"),
        sa.Column("activo", sa.Boolean(), nullable=False, server_default=sa.true(), comment="Si se le envía (1) o está desactivado (0)"),
        sa.Column("predeterminado", sa.Boolean(), nullable=False, server_default=sa.false(), comment="El conector SaveData que crea la migración (configuración de siempre)"),
        sa.Column("creado", sa.DateTime(), nullable=False, server_default=ahora, comment="Fecha de alta (UTC)"),
        sa.Column("actualizado", sa.DateTime(), nullable=False, server_default=ahora_al_cambiar, comment="Último cambio del renglón (UTC)"),
        sa.UniqueConstraint("clave", name=con_prefijo("uq_conectores_clave")),
        sa.UniqueConstraint("nombre", name=con_prefijo("uq_conectores_nombre")),
        comment="Nexora: conectores, servicios que reciben los datos de los documentos (SaveData y otros)",
        mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci",
    )
    # El conector SaveData de siempre (headers vacíos: la lista JSON "[]" sirve igual en LONGTEXT y en JSON nativo).
    op.execute(f"INSERT INTO {TABLA} (clave, nombre, url, usa_savedata_url, metodo, headers, formato, envolver, campo_envoltura, validar_code, activo, predeterminado) "
               "VALUES ('conector-savedata', 'SaveData', NULL, TRUE, 'POST', '[]', 'json', TRUE, 'data', TRUE, TRUE, TRUE)")


def downgrade() -> None:
    op.drop_table(TABLA)
