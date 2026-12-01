"""Compatibilidad con MySQL 5.6.23: índices dentro de 767 bytes y la migración 0006 (correo y message_id a 191).

Todo sobre SQLite en memoria (nunca la base real); el SQL de MySQL se revisa generándolo sin conexión (``--sql``).
"""

from __future__ import annotations

import io
import re
import unittest
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from backend.app.db import TABLA_VERSIONES, Base, JSONNexora, crear_motor, tabla

RAIZ = Path(__file__).resolve().parents[2]
ANTES = "0005_usuario_pestanas"
ESTA = "0006_indices_mysql56"
# MySQL 5.6 sin innodb_large_prefix: 767 bytes por columna de índice; utf8mb4 usa hasta 4 bytes por carácter.
MAXIMO_CARACTERES = 767 // 4


def configuracion(conexion: sa.Connection | None = None, salida: io.StringIO | None = None) -> Config:
    config = Config(str(RAIZ / "backend" / "alembic.ini"), output_buffer=salida)
    if conexion is not None:
        config.attributes["connection"] = conexion
    config.attributes["url"] = "mysql+pymysql://"
    return config


class IndicesCabenEnMysql56(unittest.TestCase):
    def test_ninguna_columna_de_un_indice_pasa_de_191(self) -> None:
        for modelo in Base.metadata.tables.values():
            indexadas = {c for i in modelo.indexes for c in i.columns}
            indexadas |= {c for r in modelo.constraints if isinstance(r, (sa.UniqueConstraint, sa.PrimaryKeyConstraint)) for c in r.columns}
            for columna in indexadas:
                largo = getattr(columna.type, "length", None)
                with self.subTest(columna=f"{modelo.name}.{columna.name}"):
                    self.assertFalse(isinstance(columna.type, (sa.Text, JSONNexora)), "TEXT/JSON no puede ir en un índice")
                    if largo is not None:
                        self.assertLessEqual(largo, MAXIMO_CARACTERES)

    def test_instalacion_completa_sin_tipos_ni_opciones_de_5_7(self) -> None:
        texto = (RAIZ / "docs" / "db" / "instalacion_completa.sql").read_text(encoding="utf-8")
        sin_comentarios = re.sub(r"--[^\n]*|'(?:[^']|'')*'", "", texto)
        self.assertNotRegex(sin_comentarios, r"\bJSON\b|ROW_FORMAT|RENAME INDEX|DATETIME\(\d")


class Migracion0006(unittest.TestCase):
    """Una base en la 0005 (como la tuya) con datos: la 0006 solo acorta las dos columnas."""

    def setUp(self) -> None:
        self.motor = crear_motor("sqlite://")
        with self.motor.begin() as conexion:
            command.upgrade(configuracion(conexion), ANTES)
            conexion.execute(sa.text(f"INSERT INTO {tabla('usuarios')} (id, usuario, nombre, hash_contrasena) VALUES (1, 'admin', 'A', 'x')"))

    def tearDown(self) -> None:
        self.motor.dispose()

    def agregar(self, correo: str, message_id: str) -> None:
        with self.motor.begin() as conexion:
            conexion.execute(sa.text(f"INSERT INTO {tabla('cuentas_correo')} (id, usuario_id, proveedor, correo, credencial_cifrada) "
                                     "VALUES (1, 1, 'gmail', :correo, 'c')"), {"correo": correo})
            conexion.execute(sa.text(f"INSERT INTO {tabla('documentos')} (id, cuenta_id, message_id, part_id, nombre_archivo, ruta_original, sha256) "
                                     "VALUES (7, 1, :mid, '1', 'a.pdf', 'r', :sha)"), {"mid": message_id, "sha": "a" * 64})
            conexion.execute(sa.text(f"INSERT INTO {tabla('eventos')} (documento_id, cuenta_id, etapa, resultado) VALUES (7, 1, 'lectura', 'ok')"))

    def version(self) -> str:
        with self.motor.connect() as conexion:
            return conexion.execute(sa.text(f"SELECT version_num FROM {TABLA_VERSIONES}")).scalar()

    def test_acorta_sin_perder_datos_ni_indices(self) -> None:
        self.agregar("a@example.com", "18c2f0a1b2c3d4e5")
        with self.motor.begin() as conexion:
            command.upgrade(configuracion(conexion), ESTA)
        self.assertEqual(self.version(), ESTA)
        with self.motor.connect() as conexion:
            self.assertEqual(conexion.execute(sa.text(f"SELECT correo FROM {tabla('cuentas_correo')}")).scalar(), "a@example.com")
            self.assertEqual(conexion.execute(sa.text(f"SELECT message_id FROM {tabla('documentos')}")).scalar(), "18c2f0a1b2c3d4e5")
            self.assertEqual(conexion.execute(sa.text(f"SELECT COUNT(*) FROM {tabla('eventos')} WHERE documento_id = 7")).scalar(), 1)
            inspector = sa.inspect(conexion)
            largos = {c["name"]: c["type"].length for c in inspector.get_columns(tabla("documentos")) if c["name"] == "message_id"}
            largos |= {c["name"]: c["type"].length for c in inspector.get_columns(tabla("cuentas_correo")) if c["name"] == "correo"}
            self.assertEqual(largos, {"message_id": 191, "correo": 191})
            self.assertEqual({u["name"] for u in inspector.get_unique_constraints(tabla("documentos"))}, {tabla("uq_documentos_adjunto")})
            self.assertEqual({u["name"] for u in inspector.get_unique_constraints(tabla("cuentas_correo"))}, {tabla("uq_cuentas_usuario_correo")})
        with self.motor.begin() as conexion:
            command.downgrade(configuracion(conexion), ANTES)
        self.assertEqual(self.version(), ANTES)

    def test_se_detiene_si_un_valor_no_cabe(self) -> None:
        largo = "x" * 190 + "@example.com"
        self.agregar(largo, "m1")
        with self.motor.begin() as conexion, self.assertRaisesRegex(RuntimeError, "pasan de 191 caracteres: no se cambia nada"):
            command.upgrade(configuracion(conexion), ESTA)
        self.assertEqual(self.version(), ANTES)
        with self.motor.connect() as conexion:
            self.assertEqual(conexion.execute(sa.text(f"SELECT correo FROM {tabla('cuentas_correo')}")).scalar(), largo)

    def test_sql_mysql_conserva_comentario_y_se_detiene_si_no_cabe(self) -> None:
        salida = io.StringIO()
        command.upgrade(configuracion(salida=salida), f"{ANTES}:{ESTA}", sql=True)
        sql = salida.getvalue()
        self.assertIn("ALTER TABLE `nexora_cuentas_correo` MODIFY `correo` VARCHAR(191) NOT NULL COMMENT ''Dirección de correo del buzón''", sql)
        self.assertIn("ALTER TABLE `nexora_documentos` MODIFY `message_id` VARCHAR(191) NOT NULL COMMENT ''Identificador del correo en el buzón''", sql)
        self.assertIn("WHERE CHAR_LENGTH(`correo`) > 191", sql)
        for aviso in re.findall(r"SELECT 1 FROM `([^`]+)`", sql):
            self.assertLessEqual(len(aviso), 64, "MySQL no acepta identificadores de más de 64 caracteres")
        self.assertNotRegex(sql, r"JSON_|RENAME INDEX|ROW_FORMAT")


if __name__ == "__main__":
    unittest.main()
