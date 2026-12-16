"""Los modelos coinciden EXACTAMENTE con docs/db/instalacion_completa.sql, y las migraciones con los modelos.

El script SQL se lee y se compara columna por columna (tipo, longitud, nulos, default), con sus restricciones
únicas, llaves foráneas e índices; además, cada tabla y columna lleva su comentario y la tabla de versiones queda
marcada con la última migración. Si cambias la estructura: migración nueva + script nuevo (scripts/generar_sql_bd.py)
+ instalacion_completa.sql actualizado. Alembic se prueba sobre SQLite en memoria (nunca la base real).
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory

from backend.app.db import NOMBRES_BASE, NOMBRES_TABLAS, PREFIJO_TABLAS, TABLA_VERSIONES, TABLAS_NUEVAS, Base, JSONNexora, crear_motor
from scripts import generar_sql_bd

RAIZ = Path(__file__).resolve().parents[2]
ESQUEMA = RAIZ / "docs" / "db" / "instalacion_completa.sql"
HEAD = "0016_cuerpos_por_siniestro"
# Las tablas que creó el script a mano (baseline): ningún downgrade las borra. ``sesiones`` (0003) sí se quita al bajar de la 0003.
TABLAS_BASELINE = ("usuarios", "cuentas_correo", "documentos", "envios", "eventos")
VERSION = f"SELECT version_num FROM {TABLA_VERSIONES}"

TIPOS = {"BIGINT": sa.BigInteger, "VARCHAR": sa.String, "CHAR": sa.CHAR, "TEXT": sa.Text, "BOOLEAN": sa.Boolean,
         "DATETIME": sa.DateTime, "INT": sa.Integer, "JSON": sa.JSON, "LONGTEXT": JSONNexora}


COMENTARIO = r"COMMENT\s*=?\s*'((?:[^']|'')*)'"


def leer_esquema(texto: str | None = None) -> dict[str, dict]:
    """{tabla: {columnas: [(nombre, tipo, longitud, nulo, default, comentario)], unicas, foraneas, indices, primaria, opciones}}."""
    sql = texto if texto is not None else ESQUEMA.read_text(encoding="utf-8")
    sql = re.sub(r"^\s*--[^\n]*", "", sql, flags=re.M).replace("`", "")
    tablas: dict[str, dict] = {}
    for nombre, cuerpo, opciones in re.findall(r"CREATE TABLE (\w+) \((.*?)\n\)([^;]*);", sql, flags=re.S):
        tabla = {"columnas": [], "unicas": {}, "foraneas": {}, "indices": {}, "primaria": None, "opciones": opciones.strip()}
        for linea in (parte.strip().rstrip(",") for parte in cuerpo.strip().split("\n")):
            if not linea:
                continue
            if linea.startswith("CONSTRAINT"):
                if unica := re.match(r"CONSTRAINT\s+(\w+)\s+UNIQUE\s*\(([^)]*)\)", linea):
                    tabla["unicas"][unica[1]] = [c.strip() for c in unica[2].split(",")]
                elif foranea := re.match(r"CONSTRAINT\s+(\w+)\s+FOREIGN KEY\s*\((\w+)\)\s+REFERENCES\s+(\w+)\s*\((\w+)\)", linea):
                    tabla["foraneas"][foranea[1]] = (foranea[2], f"{foranea[3]}.{foranea[4]}")
                elif primaria := re.match(r"CONSTRAINT\s+(\w+)\s+PRIMARY KEY\s*\((\w+)\)", linea):
                    tabla["primaria"] = primaria[2]
                else:
                    raise AssertionError(f"Restriccion no reconocida: {linea}")
                continue
            comentario = re.search(COMENTARIO, linea)
            columna = re.match(r"(\w+)\s+([A-Z]+)(?:\((\d+)\))?\s*(.*)$", re.sub(COMENTARIO, "", linea))
            assert columna, linea
            resto = columna[4]
            nulo = not ("NOT NULL" in resto or "PRIMARY KEY" in resto)
            default = re.search(r"DEFAULT (\S+)", resto)
            tabla["columnas"].append((columna[1], columna[2], int(columna[3]) if columna[3] else None, nulo, default[1] if default else None,
                                      comentario[1] if comentario else None))
        tablas[nombre] = tabla
    for nombre, tabla, columnas in re.findall(r"CREATE (?:UNIQUE )?INDEX\s+(\w+)\s+ON\s+(\w+)\s*\(([^)]*)\);", sql):
        tablas[tabla]["indices"][nombre] = [c.strip() for c in columnas.split(",")]
    return tablas


class InstalacionCompleta(unittest.TestCase):
    def setUp(self) -> None:
        self.texto = ESQUEMA.read_text(encoding="utf-8")
        self.esquema = leer_esquema(self.texto)

    def test_tabla_de_versiones_marcada_con_la_ultima_migracion(self) -> None:
        ultima = ScriptDirectory.from_config(Config(str(RAIZ / "backend" / "alembic.ini"))).get_current_head()
        self.assertEqual(ultima, HEAD)
        self.assertEqual(self.esquema[TABLA_VERSIONES]["primaria"], "version_num")
        insertadas = re.findall(rf"INSERT INTO `?{TABLA_VERSIONES}`? \(`?version_num`?\) VALUES \('(\w+)'\);", self.texto)
        self.assertEqual(insertadas, [ultima], "instalacion_completa.sql debe quedar marcada con la ultima migracion")
        self.assertIn(f"-- Versión de la estructura: {ultima}", self.texto)

    def test_comentarios_utf8mb4_e_innodb_en_cada_tabla(self) -> None:
        self.assertIn("SET NAMES utf8mb4;", self.texto)
        sin_comentarios = re.sub(r"--[^\n]*|'(?:[^']|'')*'", "", self.texto)
        self.assertNotRegex(sin_comentarios, r"CREATE DATABASE|\bUSE\s|\bDROP\s|\bALTER\s", "se corre dentro de la base del cliente: solo crea lo de Nexora")
        for nombre, tabla in self.esquema.items():
            with self.subTest(tabla=nombre):
                self.assertTrue(nombre.startswith("nexora_"))
                self.assertRegex(tabla["opciones"], r"^ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_\w+ COMMENT='[^']{10,}'$")
                sin_comentario = [c[0] for c in tabla["columnas"] if not (c[5] or "").strip()]
                self.assertEqual(sin_comentario, [], "cada columna lleva su comentario en espanol")

    def test_scripts_de_actualizacion_al_dia(self) -> None:
        # Una migración nueva sin su script (o un script editado a mano) hace fallar esta prueba.
        pendientes = [str(ruta.relative_to(RAIZ)) for ruta in generar_sql_bd.desactualizados()]
        self.assertEqual(pendientes, [], "corre: python scripts/generar_sql_bd.py")
        nombres = sorted(ruta.name for ruta in generar_sql_bd.ACTUALIZACIONES.glob("*.sql"))
        self.assertEqual(nombres, ["0001_baseline.sql", "0002_recepcion_origen_detalle.sql", "0003_login.sql", "0004_prefijo_tablas.sql", "0005_usuario_pestanas.sql",
                                   "0006_indices_mysql56.sql", "0007_usuarios_correo.sql", "0008_conectores.sql", "0009_cuerpos.sql", "0010_tipos_siniestro.sql",
                                   "0011_conector_por_defecto.sql", "0012_ia_llamadas.sql", "0013_ia_modelos_descartados.sql", "0014_ia_proveedores.sql", "0015_correos_vistos.sql",
                                   "0016_cuerpos_por_siniestro.sql"])
        for ruta in generar_sql_bd.ACTUALIZACIONES.glob("*.sql"):
            texto = ruta.read_text(encoding="utf-8")
            with self.subTest(script=ruta.name):
                for clave in ("Qué cambia:", "Fecha de la migración:", "Aplica sobre:", f"debe decir {ruta.stem}", "SET NAMES utf8mb4;"):
                    self.assertIn(clave, texto)

    def test_cambiar_el_prefijo_de_la_instalacion(self) -> None:
        otro = leer_esquema(generar_sql_bd.con_prefijo(self.texto, "acme_"))
        self.assertEqual(sorted(otro), sorted([f"acme_{nombre}" for nombre in (*NOMBRES_BASE, *TABLAS_NUEVAS)] + ["acme_alembic_version"]))
        self.assertEqual(otro["acme_envios"]["foraneas"], {"acme_fk_envios_documento": ("documento_id", "acme_documentos.id"),
                                                           "acme_fk_envios_usuario": ("usuario_id", "acme_usuarios.id")})
        self.assertEqual(sorted(otro["acme_envios"]["indices"]), ["acme_ix_envios_documento", "acme_ix_envios_estado"])
        self.assertEqual(list(otro["acme_usuarios"]["unicas"]), ["acme_uq_usuarios_usuario"])
        self.assertNotIn("nexora_", generar_sql_bd.con_prefijo(self.texto, "acme_").lower().replace("nexora_llave", ""))

    def test_indices_unicas_y_llaves_con_prefijo(self) -> None:
        for nombre, tabla in self.esquema.items():
            if nombre == TABLA_VERSIONES:
                continue
            with self.subTest(tabla=nombre):
                self.assertEqual([n for n in tabla["indices"] if not n.startswith(f"{PREFIJO_TABLAS}ix_")], [])
                self.assertEqual([n for n in tabla["unicas"] if not n.startswith(f"{PREFIJO_TABLAS}uq_")], [])
                self.assertEqual([n for n in tabla["foraneas"] if not n.startswith(f"{PREFIJO_TABLAS}fk_")], [])
                self.assertTrue(tabla["indices"] or tabla["unicas"] or tabla["foraneas"])


class ModelosIgualAlEsquema(unittest.TestCase):
    def setUp(self) -> None:
        self.esquema = leer_esquema()
        self.esquema.pop(TABLA_VERSIONES)

    def test_mismas_tablas(self) -> None:
        self.assertEqual(sorted(self.esquema), sorted(NOMBRES_TABLAS))
        self.assertEqual(sorted(Base.metadata.tables), sorted(NOMBRES_TABLAS))

    def test_columnas_tipos_longitudes_nulos_y_defaults(self) -> None:
        for nombre, tabla in self.esquema.items():
            modelo = Base.metadata.tables[nombre]
            with self.subTest(tabla=nombre):
                self.assertEqual([c[0] for c in tabla["columnas"]], [c.name for c in modelo.columns], "mismas columnas y en el mismo orden")
            for columna, tipo, longitud, nulo, default, _comentario in tabla["columnas"]:
                definida = modelo.columns[columna]
                with self.subTest(tabla=nombre, columna=columna):
                    self.assertIsInstance(definida.type, TIPOS[tipo])
                    if tipo in {"VARCHAR", "CHAR"}:
                        self.assertEqual(definida.type.length, longitud)
                    self.assertEqual(definida.nullable, nulo)
                    if columna == "id":
                        self.assertTrue(definida.primary_key and definida.autoincrement)
                        continue
                    self.assertEqual(definida.server_default is not None, default is not None, "default del servidor")
                    if default is not None:
                        esperado = {"TRUE": "true", "FALSE": "false"}.get(default, default)
                        texto = str(getattr(definida.server_default.arg, "text", definida.server_default.arg)).lower()
                        self.assertIn(esperado.lower().strip("'"), texto)

    def test_unicas_foraneas_e_indices(self) -> None:
        for nombre, tabla in self.esquema.items():
            modelo = Base.metadata.tables[nombre]
            with self.subTest(tabla=nombre):
                unicas = {r.name: [c.name for c in r.columns] for r in modelo.constraints if isinstance(r, sa.UniqueConstraint)}
                self.assertEqual(unicas, tabla["unicas"])
                foraneas = {f.constraint.name: (f.parent.name, f.target_fullname) for f in modelo.foreign_keys}
                self.assertEqual(foraneas, tabla["foraneas"])
                indices = {i.name: [c.name for c in i.columns] for i in modelo.indexes}
                self.assertEqual(indices, tabla["indices"])

    def test_solo_tipos_genericos(self) -> None:
        # Nada de tipos de un dialecto (mysql.TINYINT, postgresql.JSONB...): el mismo modelo sirve en MySQL y PostgreSQL.
        # JSONNexora es el tipo portable propio: elige el tipo del dialecto dentro de load_dialect_impl.
        for tabla in Base.metadata.tables.values():
            for columna in tabla.columns:
                tipos = [columna.type, *getattr(columna.type, "_variant_mapping", {}).values()]
                for tipo in tipos:
                    with self.subTest(columna=f"{tabla.name}.{columna.name}"):
                        if isinstance(tipo, JSONNexora):
                            continue
                        self.assertTrue(type(tipo).__module__.startswith("sqlalchemy.sql"), type(tipo).__module__)


def configuracion_alembic(conexion: sa.Connection) -> Config:
    config = Config(str(RAIZ / "backend" / "alembic.ini"))
    config.attributes["connection"] = conexion
    return config


class MigracionBaseline(unittest.TestCase):
    def setUp(self) -> None:
        self.motor = crear_motor("sqlite://")

    def tearDown(self) -> None:
        self.motor.dispose()

    def test_en_base_vacia_crea_lo_mismo_que_los_modelos(self) -> None:
        with self.motor.begin() as conexion:
            command.upgrade(configuracion_alembic(conexion), "head")
            diferencias = compare_metadata(MigrationContext.configure(conexion, opts={"compare_type": True, "version_table": TABLA_VERSIONES}), Base.metadata)
            self.assertEqual(diferencias, [])
            self.assertEqual(conexion.execute(sa.text(VERSION)).scalar(), HEAD)

    def test_con_tablas_existentes_no_recrea_ni_borra(self) -> None:
        Base.metadata.create_all(self.motor)
        with self.motor.begin() as conexion:
            conexion.execute(sa.text("INSERT INTO nexora_usuarios (usuario, nombre, hash_contrasena) VALUES ('u', 'U', 'x')"))
        with self.motor.begin() as conexion:
            with self.assertRaisesRegex(RuntimeError, "stamp head"):
                command.upgrade(configuracion_alembic(conexion), "head")
        with self.motor.connect() as conexion:
            self.assertEqual(conexion.execute(sa.text("SELECT COUNT(*) FROM nexora_usuarios")).scalar(), 1)

    def test_stamp_solo_marca_la_version(self) -> None:
        Base.metadata.create_all(self.motor)
        with self.motor.begin() as conexion:
            conexion.execute(sa.text("INSERT INTO nexora_usuarios (usuario, nombre, hash_contrasena) VALUES ('u', 'U', 'x')"))
            command.stamp(configuracion_alembic(conexion), "head")
        with self.motor.connect() as conexion:
            self.assertEqual(conexion.execute(sa.text(VERSION)).scalar(), HEAD)
            self.assertEqual(conexion.execute(sa.text("SELECT COUNT(*) FROM nexora_usuarios")).scalar(), 1)
            self.assertEqual(sorted(set(sa.inspect(conexion).get_table_names()) - {TABLA_VERSIONES}), sorted(NOMBRES_TABLAS))

    def test_downgrade_nunca_borra_tablas(self) -> None:
        with self.motor.begin() as conexion:
            command.upgrade(configuracion_alembic(conexion), "head")
        with self.motor.begin() as conexion:
            with self.assertRaisesRegex(RuntimeError, "no se deshace"):
                command.downgrade(configuracion_alembic(conexion), "base")
        with self.motor.connect() as conexion:
            # El downgrade de la 0004 regresa los nombres originales; la baseline no borra nada.
            self.assertTrue(set(TABLAS_BASELINE) <= set(sa.inspect(conexion).get_table_names()))


class Migracion0002(unittest.TestCase):
    """Tu base: tablas creadas a mano (= baseline), marcada con stamp, con datos de la Fase 2; luego upgrade head."""

    def setUp(self) -> None:
        self.motor = crear_motor("sqlite://")
        with self.motor.begin() as conexion:
            command.upgrade(configuracion_alembic(conexion), "0001_baseline")
            conexion.execute(sa.text("INSERT INTO usuarios (id, usuario, nombre, hash_contrasena) VALUES (1, 'sistema', 'S', 'x')"))
            conexion.execute(sa.text("INSERT INTO cuentas_correo (id, usuario_id, proveedor, correo, credencial_cifrada) VALUES (1, 1, 'gmail', 'a@example.com', 'c')"))
            conexion.execute(sa.text("INSERT INTO documentos (id, cuenta_id, message_id, part_id, nombre_archivo, ruta_original, sha256, estado, datos) "
                                     "VALUES (1, 1, 'm1', '1', 'a.pdf', 'r', :sha, 'captura_manual', :datos)"),
                             {"sha": "a" * 64, "datos": json.dumps({"recepcion": {"mime": "application/pdf", "bandeja": {"estado": "pendiente"}}})})
            conexion.execute(sa.text("INSERT INTO documentos (id, cuenta_id, message_id, part_id, nombre_archivo, ruta_original, sha256, datos) "
                                     "VALUES (2, 1, 'm2', '1', 'b.pdf', 'r', :sha, :datos)"),
                             {"sha": "b" * 64, "datos": json.dumps({"recepcion": {"mime": "image/png"}, "Id": "m2__1"})})
            conexion.execute(sa.text("INSERT INTO eventos (documento_id, cuenta_id, etapa, resultado, codigo, mensaje) VALUES (1, 1, 'lectura', 'ok', 'ok', 'x')"))

    def tearDown(self) -> None:
        self.motor.dispose()

    def columnas(self, conexion: sa.Connection, tabla: str) -> list[str]:
        return [columna["name"] for columna in sa.inspect(conexion).get_columns(tabla)]

    def test_agrega_columnas_y_mueve_la_recepcion_sin_perder_nada(self) -> None:
        with self.motor.begin() as conexion:
            command.upgrade(configuracion_alembic(conexion), "head")
        with self.motor.connect() as conexion:
            self.assertEqual(conexion.execute(sa.text(VERSION)).scalar(), HEAD)
            self.assertEqual(self.columnas(conexion, "nexora_documentos")[-1], "recepcion")
            self.assertEqual(self.columnas(conexion, "nexora_eventos")[-2:], ["origen", "detalle"])
            filas = {fila.id: (json.loads(fila.datos) if fila.datos else None, json.loads(fila.recepcion)) for fila in conexion.execute(sa.text("SELECT id, datos, recepcion FROM nexora_documentos"))}
            self.assertEqual(filas[1], (None, {"mime": "application/pdf", "bandeja": {"estado": "pendiente"}}))
            # Lo que no era de la recepción se queda en datos.
            self.assertEqual(filas[2], ({"Id": "m2__1"}, {"mime": "image/png"}))
            self.assertEqual(conexion.execute(sa.text("SELECT estado FROM nexora_documentos WHERE id = 1")).scalar(), "captura_manual")
            self.assertEqual(conexion.execute(sa.text("SELECT COUNT(*), MAX(origen) FROM nexora_eventos")).one(), (1, None))
            diferencias = compare_metadata(MigrationContext.configure(conexion, opts={"compare_type": True, "version_table": TABLA_VERSIONES}), Base.metadata)
            self.assertEqual(diferencias, [])

    def test_aplicarla_dos_veces_no_hace_nada(self) -> None:
        with self.motor.begin() as conexion:
            command.upgrade(configuracion_alembic(conexion), "head")
        with self.motor.begin() as conexion:
            command.upgrade(configuracion_alembic(conexion), "head")
            self.assertEqual(self.columnas(conexion, "nexora_eventos").count("origen"), 1)

    def test_downgrade_a_la_baseline_devuelve_la_recepcion_a_datos(self) -> None:
        with self.motor.begin() as conexion:
            command.upgrade(configuracion_alembic(conexion), "head")
        with self.motor.begin() as conexion:
            command.downgrade(configuracion_alembic(conexion), "0001_baseline")
        with self.motor.connect() as conexion:
            self.assertNotIn("recepcion", self.columnas(conexion, "documentos"))
            self.assertNotIn("origen", self.columnas(conexion, "eventos"))
            datos = json.loads(conexion.execute(sa.text("SELECT datos FROM documentos WHERE id = 2")).scalar())
            self.assertEqual(datos, {"Id": "m2__1", "recepcion": {"mime": "image/png"}})


if __name__ == "__main__":
    unittest.main()
