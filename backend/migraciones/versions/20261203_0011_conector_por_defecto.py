"""conector_por_defecto: el conector «Por defecto» (Conectores) y adiós a Configuración → SaveData

Por qué: el envío usa el conector marcado «Por defecto» (solo uno puede serlo); si no hay ninguno, el único conector
activo. La sección Configuración → SaveData (sucursal predeterminada y URL) desaparece: todo sale del conector.

Agrega a <prefijo>conectores la columna por_defecto (BOOL, 0 por omisión) y marca como «Por defecto» al conector
SaveData si está activo (así el envío sigue igual que antes: con varios conectores activos y el tipo sin conector
elegido, se usaba SaveData). Borra de <prefijo>usuario_pestanas la pestaña config.savedata, que ya no existe.
Lo que no está en la base lo pasa Nexora la primera vez que arranca: la sucursal predeterminada (que estaba en
backend/data/savedata_settings.json) queda como valor fijo «Sucursal» en la estructura del cuerpo de los tipos que
mandan a SaveData, y SAVEDATA_URL del .env queda escrita en la URL del conector SaveData; el archivo se renombra a
savedata_settings.json.migrado (respaldo). downgrade borra la columna (la pestaña borrada no regresa).

Revision ID: 0011_conector_por_defecto
Revises: 0010_tipos_siniestro
Create Date: 2026-12-03
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from backend.app.db import con_prefijo

revision: str = "0011_conector_por_defecto"
down_revision: Union[str, None] = "0010_tipos_siniestro"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONECTORES = con_prefijo("conectores")
PESTANAS = con_prefijo("usuario_pestanas")


def upgrade() -> None:
    op.add_column(CONECTORES, sa.Column("por_defecto", sa.Boolean(), nullable=False, server_default=sa.false(),
                                        comment="El conector al que se envía cuando el tipo de documento no elige uno (solo uno en 1)"))
    op.execute(f"UPDATE {CONECTORES} SET por_defecto = TRUE WHERE clave = 'conector-savedata' AND activo = TRUE")
    op.execute(f"DELETE FROM {PESTANAS} WHERE pestana = 'config.savedata'")


def downgrade() -> None:
    op.drop_column(CONECTORES, "por_defecto")
