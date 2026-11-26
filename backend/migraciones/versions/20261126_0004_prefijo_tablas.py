"""prefijo en las tablas: usuarios → nexora_usuarios, cuentas_correo → nexora_cuentas_correo, etc.

Por qué: la base del cliente es compartida (unas 400 tablas propias); las de Nexora deben distinguirse a simple vista
y no chocar con las suyas. El prefijo sale de ``NEXORA_PREFIJO_TABLAS`` (por defecto ``nexora_``).

Solo RENOMBRA: no copia ni borra datos. En MySQL es un único ``RENAME TABLE`` (atómico: se renombran las 6 o
ninguna); los índices, las restricciones únicas, los AUTO_INCREMENT y las llaves foráneas se quedan como están y
siguen apuntando a la tabla correcta (InnoDB las actualiza solo). Los nombres de índices y llaves no cambian.
``downgrade`` regresa los nombres originales.

La tabla de versiones (``alembic_version`` → ``nexora_alembic_version``) no la renombra esta migración: Alembic la
lee antes de correr nada. Ver ``docs/db/LEEME.md`` (un solo ``RENAME TABLE`` antes de ``upgrade head``).

Revision ID: 0004_prefijo_tablas
Revises: 0003_login
Create Date: 2026-11-26
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

from backend.app.db import NOMBRES_BASE, tabla

revision: str = "0004_prefijo_tablas"
down_revision: Union[str, None] = "0003_login"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _renombrar(pares: list[tuple[str, str]]) -> None:
    """Renombra cada (actual, nuevo). Con conexión, revisa antes: si una ya tiene el nombre nuevo se salta, y si
    existen las dos (otra tabla con ese nombre en la base) se detiene sin tocar nada."""
    if not context.is_offline_mode():
        existentes = set(sa.inspect(op.get_bind()).get_table_names())
        chocan = [nuevo for actual, nuevo in pares if actual in existentes and nuevo in existentes]
        if chocan:
            raise RuntimeError(f"Ya existen {', '.join(chocan)} y tambien la tabla con el nombre anterior: no se renombra nada. Revisa la base a mano.")
        faltan = [actual for actual, nuevo in pares if actual not in existentes and nuevo not in existentes]
        if faltan:
            raise RuntimeError(f"No existen las tablas {', '.join(faltan)}: no se renombra nada.")
        pares = [(actual, nuevo) for actual, nuevo in pares if actual in existentes]
    if not pares:
        return
    if op.get_context().dialect.name in {"mysql", "mariadb"}:
        op.execute("RENAME TABLE " + ", ".join(f"`{actual}` TO `{nuevo}`" for actual, nuevo in pares))
        return
    for actual, nuevo in pares:
        op.rename_table(actual, nuevo)


def upgrade() -> None:
    _renombrar([(nombre, tabla(nombre)) for nombre in NOMBRES_BASE if tabla(nombre) != nombre])


def downgrade() -> None:
    _renombrar([(tabla(nombre), nombre) for nombre in NOMBRES_BASE if tabla(nombre) != nombre])
