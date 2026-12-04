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
HEAD = "0004_prefijo_tablas"  # la migración que se prueba aquí (la 0005 crea otra tabla, ya con prefijo)
# Las tablas que renombra la 0004.
RENOMBRADAS = tuple(tabla(nombre) for nombre in NOMBRES_BASE)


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
        self.assertEqual(NOMBRES_TABLAS, ("nexora_usuarios", "nexora_cuentas_correo", "nexora_documentos", "nexora_envios", "nexora_eventos", "nexora_sesiones", "nexora_usuario_pestanas", "nexora_conectores", "nexora_cuerpos", "nexora_cuerpo_versiones", "nexora_tipos_siniestro", "nexora_tipo_siniestro_versiones", "nexora_ia_llamadas", "nexora_ia_modelos_descartados", "nexora_ia_proveedores", "nexora_correos_vistos"))
        self.assertEqual(TABLA_VERSIONES, "nexora_alembic_version")

    def test_todos_los_modelos_llaves_indices_y_unicas_usan_el_prefijo(self) -> None:
        self.assertEqual(sorted(Base.metadata.tables), sorted(NOMBRES_TABLAS))
        for modelo in Base.metadata.tables.values():
            for llave in modelo.foreign_keys:
                with self.subTest(llave=llave.constraint.name):
                    self.assertTrue(llave.column.table.name.startswith(PREFIJO_TABLAS))
                    self.assertRegex(llave.constraint.name, rf"^{PREFIJO_TABLAS}fk_")
            for indice in modelo.indexes:
                self.assertRegex(indice.name, rf"^{PREFIJO_TABLAS}ix_")
            for unica in (r for r in modelo.constraints if isinstance(r, sa.UniqueConstraint)):
                self.assertRegex(unica.name, rf"^{PREFIJO_TABLAS}uq_")
            # Ningún nombre pasa de 64 caracteres (límite de MySQL).
            nombres = [modelo.name, *(i.name for i in modelo.indexes), *(r.name for r in modelo.constraints if r.name)]
            self.assertLessEqual(max(map(len, nombres)), 64)

    def test_prefijos_invalidos(self) -> None:
        for prefijo in ("Nexora_", "1x_", "nexora-", "nexora ", "x" * 31, "nexora_;drop"):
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
            command.upgrade(configuracion(conexion), HEAD)

    def test_renombra_sin_perder_datos_indices_ni_llaves(self) -> None:
        self.subir()
        with self.motor.connect() as conexion:
            self.assertEqual(tablas(conexion), {*RENOMBRADAS, TABLA_VERSIONES})
            self.assertEqual(conexion.execute(sa.text(f"SELECT version_num FROM {TABLA_VERSIONES}")).scalar(), HEAD)
            for nombre in RENOMBRADAS:
                with self.subTest(tabla=nombre):
                    self.assertEqual(conexion.execute(sa.text(f"SELECT COUNT(*) FROM {nombre}")).scalar(), 1)
            inspector = sa.inspect(conexion)
            self.assertEqual({i["name"] for i in inspector.get_indexes("nexora_documentos") if not i.get("unique")},
                             {"nexora_ix_documentos_estado", "nexora_ix_documentos_sha256", "nexora_ix_documentos_tipo"})
            self.assertEqual({(f["name"], f["referred_table"]) for f in inspector.get_foreign_keys("nexora_eventos")},
                             {("nexora_fk_eventos_documento", "nexora_documentos"), ("nexora_fk_eventos_cuenta", "nexora_cuentas_correo"),
                              ("nexora_fk_eventos_usuario", "nexora_usuarios")})
            self.assertEqual({(u["name"], tuple(u["column_names"])) for u in inspector.get_unique_constraints("nexora_documentos")},
                             {("nexora_uq_documentos_adjunto", ("cuenta_id", "message_id", "part_id"))})
            self.assertEqual({(f["name"], f["referred_table"]) for f in inspector.get_foreign_keys("nexora_sesiones")}, {("nexora_fk_sesiones_usuario", "nexora_usuarios")})
            # Ningún índice, única ni llave conserva el nombre sin prefijo.
            for nombre in RENOMBRADAS:
                objetos = [*(i["name"] for i in inspector.get_indexes(nombre)), *(u["name"] for u in inspector.get_unique_constraints(nombre)),
                           *(f["name"] for f in inspector.get_foreign_keys(nombre))]
                with self.subTest(tabla=nombre):
                    self.assertTrue(objetos)
                    self.assertEqual([o for o in objetos if not o.startswith(PREFIJO_TABLAS)], [])
            # Los id siguen siendo autoincrementales y los datos y defaults se conservan.
            conexion.execute(sa.text("INSERT INTO nexora_usuarios (usuario, nombre, hash_contrasena) VALUES ('ana', 'Ana', 'x')"))
            self.assertEqual(conexion.execute(sa.text("SELECT id, rol, activo FROM nexora_usuarios WHERE usuario = 'ana'")).one(), (2, "operador", 1))
            conexion.rollback()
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
            inspector = sa.inspect(conexion)
            self.assertEqual({(f["name"], f["referred_table"]) for f in inspector.get_foreign_keys("envios")},
                             {("fk_envios_documento", "documentos"), ("fk_envios_usuario", "usuarios")})
            self.assertEqual({i["name"] for i in inspector.get_indexes("envios")}, {"ix_envios_documento", "ix_envios_estado"})
            self.assertEqual({u["name"] for u in inspector.get_unique_constraints("usuarios")}, {"uq_usuarios_usuario"})
            self.assertEqual(conexion.execute(sa.text(f"SELECT version_num FROM {TABLA_VERSIONES}")).scalar(), ANTES)

    def test_si_ya_existe_una_tabla_con_el_nombre_nuevo_no_renombra_nada(self) -> None:
        with self.motor.begin() as conexion:
            conexion.execute(sa.text("CREATE TABLE nexora_envios (id INTEGER PRIMARY KEY)"))
        with self.assertRaisesRegex(RuntimeError, "nexora_envios"), self.motor.begin() as conexion:
            command.upgrade(configuracion(conexion), HEAD)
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
            command.upgrade(configuracion(conexion), HEAD)
        self.assertIn(f"RENAME TABLE alembic_version TO {TABLA_VERSIONES}", str(error.exception))
        with self.motor.connect() as conexion:
            self.assertTrue(set(NOMBRES_BASE) <= tablas(conexion))

    def test_tras_renombrarla_aplica_la_0004(self) -> None:
        with self.motor.begin() as conexion:
            conexion.execute(sa.text(f"ALTER TABLE alembic_version RENAME TO {TABLA_VERSIONES}"))
            command.upgrade(configuracion(conexion), HEAD)
        with self.motor.connect() as conexion:
            self.assertEqual(tablas(conexion), {*RENOMBRADAS, TABLA_VERSIONES})

    def test_una_alembic_version_ajena_no_se_toca(self) -> None:
        # Otro sistema de la misma base con su propia alembic_version: Nexora la ignora y usa la suya.
        with self.motor.begin() as conexion:
            conexion.execute(sa.text("UPDATE alembic_version SET version_num = 'a1b2c3d4e5f6'"))
            conexion.execute(sa.text(f"CREATE TABLE {TABLA_VERSIONES} (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
            conexion.execute(sa.text(f"INSERT INTO {TABLA_VERSIONES} VALUES ('{ANTES}')"))
            command.upgrade(configuracion(conexion), HEAD)
        with self.motor.connect() as conexion:
            self.assertEqual(conexion.execute(sa.text("SELECT version_num FROM alembic_version")).scalar(), "a1b2c3d4e5f6")


class SqlMysql(unittest.TestCase):
    def generar(self, rango: str) -> str:
        salida = io.StringIO()
        command.upgrade(configuracion(salida=salida), rango, sql=True)
        return salida.getvalue()

    def test_0004_renombra_tablas_indices_unicas_y_llaves(self) -> None:
        sql = self.generar(f"{ANTES}:{HEAD}")
        self.assertIn("RENAME TABLE " + ", ".join(f"`{n}` TO `{tabla(n)}`" for n in NOMBRES_BASE), sql)
        self.assertIn("ALTER TABLE `nexora_documentos` DROP INDEX `uq_documentos_adjunto`, DROP INDEX `ix_documentos_estado`", sql)
        self.assertIn("ADD UNIQUE INDEX `nexora_uq_documentos_adjunto` (`cuenta_id`, `message_id`, `part_id`)", sql)
        self.assertIn("ADD INDEX `nexora_ix_documentos_estado` (`estado`)", sql)
        self.assertNotIn("RENAME INDEX", sql)
        self.assertIn("ALTER TABLE `nexora_envios` DROP FOREIGN KEY `fk_envios_usuario`", sql)
        self.assertIn("ALTER TABLE `nexora_envios` ADD CONSTRAINT `nexora_fk_envios_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `nexora_usuarios` (`id`)", sql)
        # El índice implícito de la llave (si MySQL lo creó) se quita y se crea con el nombre nuevo solo si existe.
        self.assertIn("AND table_name = 'nexora_envios' AND index_name = 'fk_envios_usuario'", sql)
        self.assertIn("DROP INDEX `fk_envios_usuario`, ADD INDEX `nexora_fk_envios_usuario` (`usuario_id`)", sql)
        # Solo las tablas que renombra la 0004 y lo que ya existía entonces: lo de migraciones posteriores (tablas o
        # índices nuevos, como el del correo de la 0007) nace ya con el prefijo.
        posteriores = {tabla("ix_usuarios_correo")}
        modelos = {r.name for nombre_tabla, t in Base.metadata.tables.items() if nombre_tabla in RENOMBRADAS for r in (*t.indexes, *t.constraints) if r.name} - posteriores
        for nombre in modelos:
            with self.subTest(nombre=nombre):
                self.assertIn(f"`{nombre}`", sql)
        self.assertEqual(sql.count("DROP FOREIGN KEY"), 8)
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
