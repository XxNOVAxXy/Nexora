"""La versión de Alembic queda guardada (confirmada) tras ``upgrade`` y ``stamp`` por la ruta normal del comando.

Antes del arreglo, ``env.py`` abría una transacción implícita al revisar la tabla de versiones y nadie la confirmaba:
en MySQL el DDL se aplicaba (es autocommit) pero la fila de ``nexora_alembic_version`` se perdía al cerrar. Aquí se usa
un SQLite en un archivo temporal (nunca la base del .env) y la versión se lee desde una conexión nueva.
"""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from backend.app.db import TABLA_VERSIONES

RAIZ = Path(__file__).resolve().parents[2]


def _configuracion(url: str) -> Config:
    config = Config(str(RAIZ / "backend" / "alembic.ini"), output_buffer=io.StringIO())
    config.attributes["database_url"] = url
    return config


def _version_en_conexion_nueva(url: str) -> str | None:
    motor = sa.create_engine(url)
    try:
        with motor.connect() as conexion:
            if TABLA_VERSIONES not in sa.inspect(conexion).get_table_names():
                return None
            return conexion.execute(sa.text(f"SELECT version_num FROM {TABLA_VERSIONES}")).scalar()
    finally:
        motor.dispose()


class VersionConfirmada(unittest.TestCase):
    def setUp(self) -> None:
        self._directorio = tempfile.TemporaryDirectory()
        self.url = f"sqlite:///{Path(self._directorio.name, 'nexora.db').as_posix()}"
        self.config = _configuracion(self.url)
        self.head = ScriptDirectory.from_config(self.config).get_current_head()

    def tearDown(self) -> None:
        self._directorio.cleanup()

    def test_upgrade_guarda_la_version(self) -> None:
        command.upgrade(self.config, "head")
        self.assertEqual(_version_en_conexion_nueva(self.url), self.head)

    def test_upgrade_en_dos_pasos_guarda_cada_version(self) -> None:
        # La segunda corrida encuentra la tabla de versiones ya creada (la revisión previa abre la transacción).
        anterior = ScriptDirectory.from_config(self.config).get_revision(self.head).down_revision
        command.upgrade(self.config, anterior)
        self.assertEqual(_version_en_conexion_nueva(self.url), anterior)
        command.upgrade(self.config, "head")
        self.assertEqual(_version_en_conexion_nueva(self.url), self.head)

    def test_stamp_guarda_la_version(self) -> None:
        command.stamp(self.config, "head")
        self.assertEqual(_version_en_conexion_nueva(self.url), self.head)

    def test_stamp_sobre_una_version_existente_la_actualiza(self) -> None:
        anterior = ScriptDirectory.from_config(self.config).get_revision(self.head).down_revision
        command.upgrade(self.config, anterior)
        command.stamp(self.config, "head")
        self.assertEqual(_version_en_conexion_nueva(self.url), self.head)


if __name__ == "__main__":
    unittest.main()
