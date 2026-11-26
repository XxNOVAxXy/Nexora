"""Prefijo de tablas (NEXORA_PREFIJO_TABLAS) y la migración 0004 que renombra las tablas sin perder datos.

Todo sobre SQLite en memoria (nunca la base real); el SQL de MySQL se revisa generándolo sin conexión (``--sql``).
"""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet

from backend.app.db import NOMBRES_BASE, NOMBRES_TABLAS, PREFIJO_TABLAS, TABLA_VERSIONES, Base, Documento, Envio, Evento, crear_motor, tabla
from backend.app.db.prefijo import validar_prefijo
from backend.app.seguridad import Cifrador
from scripts.importar_json_a_db import FaltanTablas, importar

RAIZ = Path(__file__).resolve().parents[2]
ANTES = "0003_login"
HEAD = "0004_prefijo_tablas"


def configuracion(conexion: sa.Connection | None = None, salida: io.StringIO | None = None) -> Config:
    config = Config(str(RAIZ / "backend" / "alembic.ini"), output_buffer=salida)
    if conexion is not None:
        config.attributes["connection"] = conexion
    config.attributes["url"] = "mysql+pymysql://"
    return config


def tablas(conexion: sa.Connection) -> set[str]:
    return set(sa.inspect(conexion).get_table_names())


class Prefijo(unittest.TestCase):
    def test_por_defecto_nexora(self) -> None:
        self.assertEqual(PREFIJO_TABLAS, "nexora_")
        self.assertEqual(NOMBRES_TABLAS, ("nexora_usuarios", "nexora_cuentas_correo", "nexora_documentos", "nexora_envios", "nexora_eventos", "nexora_sesiones"))
        self.assertEqual(TABLA_VERSIONES, "nexora_alembic_version")

    def test_todos_los_modelos_y_llaves_usan_el_prefijo(self) -> None:
        self.assertEqual(sorted(Base.metadata.tables), sorted(NOMBRES_TABLAS))
        for modelo in Base.metadata.tables.values():
            for llave in modelo.foreign_keys:
                with self.subTest(llave=llave.constraint.name):
                    self.assertTrue(llave.column.table.name.startswith(PREFIJO_TABLAS))

    def test_prefijos_invalidos(self) -> None:
        for prefijo in ("Nexora_", "1x_", "nexora-", "nexora ", "x" * 41, "nexora_;drop"):
            with self.subTest(prefijo=prefijo), self.assertRaises(ValueError):
                validar_prefijo(prefijo)
        self.assertEqual(validar_prefijo("acme_"), "acme_")


class Migracion0004(unittest.TestCase):
    """Tu base: en la 0003, con datos ligados por llaves foráneas; upgrade head solo renombra."""

    def setUp(self) -> None:
        self.motor = crear_motor("sqlite://")
        with self.motor.begin() as conexion:
            command.upgrade(configuracion(conexion), ANTES)
            for sql in (
                "INSERT INTO usuarios (id, usuario, nombre, hash_contrasena) VALUES (1, 'sistema', 'S', 'x')",
                "INSERT INTO cuentas_correo (id, usuario_id, proveedor, correo, credencial_cifrada) VALUES (1, 1, 'gmail', 'a@example.com', 'c')",
                f"INSERT INTO documentos (id, cuenta_id, message_id, part_id, nombre_archivo, ruta_original, sha256) VALUES (7, 1, 'm1', '1', 'a.pdf', 'r', '{'a' * 64}')",
                "INSERT INTO envios (documento_id, usuario_id, origen, estado) VALUES (7, 1, 'manual', 'enviado')",
                "INSERT INTO eventos (documento_id, cuenta_id, etapa, resultado) VALUES (7, 1, 'lectura', 'ok')",
                f"INSERT INTO sesiones (token_hash, usuario_id) VALUES ('{'b' * 64}', 1)",
            ):
                conexion.execute(sa.text(sql))

    def tearDown(self) -> None:
        self.motor.dispose()

    def subir(self) -> None:
        with self.motor.begin() as conexion:
            command.upgrade(configuracion(conexion), "head")

    def test_renombra_sin_perder_datos_indices_ni_llaves(self) -> None:
        self.subir()
        with self.motor.connect() as conexion:
            self.assertEqual(tablas(conexion), {*NOMBRES_TABLAS, TABLA_VERSIONES})
            self.assertEqual(conexion.execute(sa.text(f"SELECT version_num FROM {TABLA_VERSIONES}")).scalar(), HEAD)
            for nombre in NOMBRES_TABLAS:
                with self.subTest(tabla=nombre):
                    self.assertEqual(conexion.execute(sa.text(f"SELECT COUNT(*) FROM {nombre}")).scalar(), 1)
            inspector = sa.inspect(conexion)
            self.assertEqual({i["name"] for i in inspector.get_indexes("nexora_documentos")}, {"ix_documentos_estado", "ix_documentos_sha256", "ix_documentos_tipo"})
            self.assertEqual({(f["name"], f["referred_table"]) for f in inspector.get_foreign_keys("nexora_eventos")},
                             {("fk_eventos_documento", "nexora_documentos"), ("fk_eventos_cuenta", "nexora_cuentas_correo"), ("fk_eventos_usuario", "nexora_usuarios")})
            self.assertEqual({f["referred_table"] for f in inspector.get_foreign_keys("nexora_sesiones")}, {"nexora_usuarios"})
        # Las llaves siguen funcionando: un envío a un documento que no existe se rechaza; uno real se acepta.
        with self.motor.begin() as conexion:
            conexion.execute(sa.insert(Envio).values(documento_id=7, origen="manual", estado="enviado"))
        with self.assertRaises(sa.exc.IntegrityError), self.motor.begin() as conexion:
            conexion.execute(sa.insert(Envio).values(documento_id=999, origen="manual", estado="enviado"))
        with self.motor.connect() as conexion:
            self.assertEqual(conexion.execute(sa.select(Documento.nombre_archivo).where(Documento.id == 7)).scalar(), "a.pdf")
            self.assertEqual(conexion.execute(sa.select(sa.func.count()).select_from(Evento)).scalar(), 1)

    def test_downgrade_regresa_los_nombres_originales(self) -> None:
        self.subir()
        with self.motor.begin() as conexion:
            command.downgrade(configuracion(conexion), ANTES)
        with self.motor.connect() as conexion:
            self.assertEqual(tablas(conexion), {*NOMBRES_BASE, TABLA_VERSIONES})
            self.assertEqual(conexion.execute(sa.text("SELECT COUNT(*) FROM documentos")).scalar(), 1)
            self.assertEqual({f["referred_table"] for f in sa.inspect(conexion).get_foreign_keys("envios")}, {"documentos", "usuarios"})
            self.assertEqual(conexion.execute(sa.text(f"SELECT version_num FROM {TABLA_VERSIONES}")).scalar(), ANTES)

    def test_si_ya_existe_una_tabla_con_el_nombre_nuevo_no_renombra_nada(self) -> None:
        with self.motor.begin() as conexion:
            conexion.execute(sa.text("CREATE TABLE nexora_envios (id INTEGER PRIMARY KEY)"))
        with self.assertRaisesRegex(RuntimeError, "nexora_envios"), self.motor.begin() as conexion:
            command.upgrade(configuracion(conexion), "head")
        with self.motor.connect() as conexion:
            self.assertTrue(set(NOMBRES_BASE) <= tablas(conexion))
            self.assertEqual(conexion.execute(sa.text(f"SELECT version_num FROM {TABLA_VERSIONES}")).scalar(), ANTES)


class TablaDeVersionesAnterior(unittest.TestCase):
    """Bases migradas antes de la 0004: su tabla de versiones se llama ``alembic_version``."""

    def setUp(self) -> None:
        self.motor = crear_motor("sqlite://")
        with self.motor.begin() as conexion:
            command.upgrade(configuracion(conexion), ANTES)
            conexion.execute(sa.text(f"ALTER TABLE {TABLA_VERSIONES} RENAME TO alembic_version"))

    def tearDown(self) -> None:
        self.motor.dispose()

    def test_se_detiene_y_dice_que_renombrar(self) -> None:
        with self.assertRaises(SystemExit) as error, self.motor.begin() as conexion:
            command.upgrade(configuracion(conexion), "head")
        self.assertIn(f"RENAME TABLE alembic_version TO {TABLA_VERSIONES}", str(error.exception))
        with self.motor.connect() as conexion:
            self.assertTrue(set(NOMBRES_BASE) <= tablas(conexion))

    def test_tras_renombrarla_aplica_la_0004(self) -> None:
        with self.motor.begin() as conexion:
            conexion.execute(sa.text(f"ALTER TABLE alembic_version RENAME TO {TABLA_VERSIONES}"))
            command.upgrade(configuracion(conexion), "head")
        with self.motor.connect() as conexion:
            self.assertEqual(tablas(conexion), {*NOMBRES_TABLAS, TABLA_VERSIONES})

    def test_una_alembic_version_ajena_no_se_toca(self) -> None:
        # Otro sistema de la misma base con su propia alembic_version: Nexora la ignora y usa la suya.
        with self.motor.begin() as conexion:
            conexion.execute(sa.text("UPDATE alembic_version SET version_num = 'a1b2c3d4e5f6'"))
            conexion.execute(sa.text(f"CREATE TABLE {TABLA_VERSIONES} (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
            conexion.execute(sa.text(f"INSERT INTO {TABLA_VERSIONES} VALUES ('{ANTES}')"))
            command.upgrade(configuracion(conexion), "head")
        with self.motor.connect() as conexion:
            self.assertEqual(conexion.execute(sa.text("SELECT version_num FROM alembic_version")).scalar(), "a1b2c3d4e5f6")


class SqlMysql(unittest.TestCase):
    def generar(self, rango: str) -> str:
        salida = io.StringIO()
        command.upgrade(configuracion(salida=salida), rango, sql=True)
        return salida.getvalue()

    def test_0004_es_un_solo_rename_table_atomico(self) -> None:
        sql = self.generar(f"{ANTES}:{HEAD}")
        self.assertIn("RENAME TABLE " + ", ".join(f"`{n}` TO `{tabla(n)}`" for n in NOMBRES_BASE), sql)
        self.assertIn(f"UPDATE {TABLA_VERSIONES} SET version_num='{HEAD}'", sql)

    def test_desde_cero_crea_la_tabla_de_versiones_con_prefijo(self) -> None:
        sql = self.generar("head")
        self.assertIn(f"CREATE TABLE {TABLA_VERSIONES}", sql)
        self.assertNotIn("CREATE TABLE alembic_version", sql)


class ImportadorSinTablas(unittest.TestCase):
    def test_avisa_si_falta_aplicar_la_0004(self) -> None:
        motor = crear_motor("sqlite://")
        try:
            with motor.begin() as conexion:
                command.upgrade(configuracion(conexion), ANTES)
            with tempfile.TemporaryDirectory() as carpeta, self.assertRaisesRegex(FaltanTablas, "nexora_usuarios"):
                importar(motor, Cifrador(Fernet.generate_key().decode()), Path(carpeta))
        finally:
            motor.dispose()


if __name__ == "__main__":
    unittest.main()
