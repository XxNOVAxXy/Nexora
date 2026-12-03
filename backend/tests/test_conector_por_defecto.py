"""Conector «Por defecto» (solo uno; el envío lo usa si el tipo no elige conector) y adiós a Configuración → SaveData (0011)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet
from sqlalchemy import text

from backend.app import migracion_savedata
from backend.app.conectores import CONECTOR_SAVEDATA_ID, AlmacenConectores, ConectorInvalido, ConectorRequest
from backend.app.cuerpos import AlmacenCuerpos, CuerpoRequest
from backend.app.db import crear_motor, fabrica_sesiones
from backend.app.repos.conectores import ConectoresDb, ConectoresJson
from backend.app.repos.cuerpos import CuerposDb, CuerposJson
from backend.app.seguridad import Cifrador

LLAVE = Fernet.generate_key().decode()
CUENTA = "cuenta@example.com"
ESTRUCTURA = {"propiedades": [{"id": "folio", "nombre": "Folio", "tipo": "valor", "origen": {"tipo": "sistema", "dato": "id_documento"}}]}


def conector(nombre: str, **cambios: Any) -> ConectorRequest:
    return ConectorRequest(**{"nombre": nombre, "url": f"https://{nombre.lower()}.example/api", **cambios})


def por_defecto(almacen: AlmacenConectores) -> list[str]:
    return [item["nombre"] for item in almacen.listar() if item.get("por_defecto")]


class Reglas:
    almacen: AlmacenConectores

    def test_savedata_empieza_por_defecto_y_solo_uno_puede_serlo(self) -> None:
        self.assertEqual(por_defecto(self.almacen), ["SaveData"])
        erp = self.almacen.guardar(conector("ERP"))
        self.assertFalse(erp["por_defecto"])
        lista = self.almacen.cambiar_por_defecto(erp["id"], True)
        self.assertEqual([item["nombre"] for item in lista if item["por_defecto"]], ["ERP"])
        self.assertEqual(por_defecto(self.almacen), ["ERP"])
        # Crear o editar con el check marcado también desmarca al anterior.
        crm = self.almacen.guardar(conector("CRM", por_defecto=True))
        self.assertEqual(por_defecto(self.almacen), ["CRM"])
        # Editar sin mandar el check lo deja como estaba.
        self.almacen.guardar(conector("CRM", metodo="PUT"), crm["id"])
        self.assertEqual(por_defecto(self.almacen), ["CRM"])
        self.almacen.cambiar_por_defecto(crm["id"], False)
        self.assertEqual(por_defecto(self.almacen), [])

    def test_inactivo_no_puede_ser_por_defecto_y_desactivar_lo_desmarca(self) -> None:
        erp = self.almacen.guardar(conector("ERP", activo=False))
        with self.assertRaises(ConectorInvalido) as error:
            self.almacen.cambiar_por_defecto(erp["id"], True)
        self.assertEqual(error.exception.status_code, 422)
        with self.assertRaises(ConectorInvalido):
            self.almacen.guardar(conector("ERP", activo=False, por_defecto=True), erp["id"])
        self.almacen.cambiar_activo(CONECTOR_SAVEDATA_ID, False)
        self.assertEqual(por_defecto(self.almacen), [])
        with self.assertRaises(ConectorInvalido):
            self.almacen.cambiar_por_defecto("conector-no-existe", True)

    def test_para_envio_el_por_defecto_o_el_unico_activo(self) -> None:
        self.assertEqual(self.almacen.para_envio(), (CONECTOR_SAVEDATA_ID, None))
        erp = self.almacen.guardar(conector("ERP"))
        self.assertEqual(self.almacen.para_envio(), (CONECTOR_SAVEDATA_ID, None))
        self.almacen.cambiar_por_defecto(CONECTOR_SAVEDATA_ID, False)
        clave, motivo = self.almacen.para_envio()
        self.assertIsNone(clave)
        self.assertIn("ninguno «Por defecto»", motivo)
        # Sin ninguno por defecto: el único activo.
        self.almacen.cambiar_activo(CONECTOR_SAVEDATA_ID, False)
        self.assertEqual(self.almacen.para_envio(), (erp["id"], None))
        self.almacen.cambiar_activo(erp["id"], False)
        self.assertEqual(self.almacen.para_envio()[0], None)
        self.assertIn("ningún conector activo", self.almacen.para_envio()[1])


class JsonTest(Reglas, unittest.TestCase):
    def setUp(self) -> None:
        self.temporal = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporal.cleanup)
        self.ruta = Path(self.temporal.name) / "conectores.json"
        self.almacen = AlmacenConectores(ConectoresJson(self.ruta), lambda: Cifrador(LLAVE), lambda: "")

    def test_un_conectores_json_de_antes_marca_savedata_si_esta_activo(self) -> None:
        for activo, esperado in ((True, ["SaveData"]), (False, [])):
            savedata = {"id": CONECTOR_SAVEDATA_ID, "nombre": "SaveData", "url": "", "usa_savedata_url": True, "metodo": "POST", "headers": [], "formato": "json",
                        "envolver": True, "campo_envoltura": "data", "validar_code": True, "activo": activo, "predeterminado": True}
            otro = {**savedata, "id": "conector-erp", "nombre": "ERP", "activo": True, "predeterminado": False}
            self.ruta.write_text(json.dumps({"schema": 1, "sembrado": True, "conectores": [savedata, otro]}), encoding="utf-8")
            self.assertEqual(por_defecto(self.almacen), esperado)
            self.assertTrue(json.loads(self.ruta.read_text(encoding="utf-8"))["por_defecto"])


class BaseDeDatosTest(Reglas, unittest.TestCase):
    def setUp(self) -> None:
        from alembic import command
        from alembic.config import Config

        self.motor = crear_motor("sqlite://")
        self.addCleanup(self.motor.dispose)
        self.config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        with self.motor.begin() as conexion:
            self.config.attributes["connection"] = conexion
            command.upgrade(self.config, "head")
        self.almacen = AlmacenConectores(ConectoresDb(fabrica_sesiones(self.motor)), lambda: Cifrador(LLAVE), lambda: "")

    def test_la_0011_marca_savedata_activo_y_quita_la_pestana_config_savedata(self) -> None:
        from alembic import command

        with self.motor.begin() as conexion:
            self.config.attributes["connection"] = conexion
            command.downgrade(self.config, "0010_tipos_siniestro")
            conexion.execute(text("INSERT INTO nexora_usuarios (usuario, correo, nombre, rol, activo, hash_contrasena) VALUES ('ana', 'ana@x.test', 'Ana', 'operador', 1, 'x')"))
            usuario = conexion.execute(text("SELECT id FROM nexora_usuarios WHERE usuario = 'ana'")).scalar()
            for pestana in ("envios", "config.savedata"):
                conexion.execute(text("INSERT INTO nexora_usuario_pestanas (usuario_id, pestana) VALUES (:u, :p)"), {"u": usuario, "p": pestana})
            command.upgrade(self.config, "head")
            pestanas = [fila[0] for fila in conexion.execute(text("SELECT pestana FROM nexora_usuario_pestanas"))]
            marcados = [fila[0] for fila in conexion.execute(text("SELECT clave FROM nexora_conectores WHERE por_defecto = 1"))]
        self.assertEqual(pestanas, ["envios"])
        self.assertEqual(marcados, [CONECTOR_SAVEDATA_ID])


class MigracionSaveDataTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporal = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporal.cleanup)
        raiz = Path(self.temporal.name)
        self.conectores = AlmacenConectores(ConectoresJson(raiz / "conectores.json"), lambda: Cifrador(LLAVE), lambda: "https://env.example/save")
        self.cuerpos = AlmacenCuerpos(CuerposJson(raiz / "cuerpos.json"), lambda clave: self.conectores.obtener(clave) is not None)
        self.ajustes = raiz / "savedata_settings.json"
        self.ajustes.write_text(json.dumps({"sucursal_predeterminada": 3102}), encoding="utf-8")

    def guardar(self, tipo_id: str, conector_id: str | None, estructura: dict[str, Any] = ESTRUCTURA) -> None:
        self.cuerpos.guardar(CUENTA, tipo_id, CuerpoRequest(conector_id=conector_id, estructura=estructura))

    def test_la_sucursal_queda_como_valor_fijo_en_las_estructuras_de_savedata_y_la_url_en_el_conector(self) -> None:
        erp = self.conectores.guardar(conector("ERP"))
        self.guardar("tipo-a", CONECTOR_SAVEDATA_ID)
        self.guardar("tipo-b", None)  # sin conector: el por defecto (SaveData)
        self.guardar("tipo-c", erp["id"])  # otro servicio: no se toca
        con_sucursal = {"propiedades": [*ESTRUCTURA["propiedades"], {"id": "suc", "nombre": "sucursal", "tipo": "valor", "origen": {"tipo": "fijo", "valor": "7", "tipo_valor": "numero"}}]}
        self.guardar("tipo-d", CONECTOR_SAVEDATA_ID, con_sucursal)  # ya la tiene: no se toca

        migracion_savedata.migrar(self.ajustes, self.conectores, self.cuerpos, "https://env.example/save")

        for tipo_id in ("tipo-a", "tipo-b"):
            actual = self.cuerpos.obtener(CUENTA, tipo_id)
            self.assertEqual(actual["version_activa"], 2)
            self.assertEqual(actual["versiones"][-1]["nota"], migracion_savedata.NOTA)
            ultimo = actual["estructura"]["propiedades"][-1]
            self.assertEqual((ultimo["nombre"], ultimo["origen"]["tipo"], ultimo["origen"]["valor"], ultimo["origen"]["tipo_valor"]), ("Sucursal", "fijo", "3102", "numero"))
            # La versión anterior no cambia.
            self.assertEqual(self.cuerpos.version(CUENTA, tipo_id, 1)["estructura"]["propiedades"][-1]["nombre"], "Folio")
        for tipo_id in ("tipo-c", "tipo-d"):
            self.assertEqual(self.cuerpos.obtener(CUENTA, tipo_id)["version_activa"], 1)
        self.assertFalse(self.ajustes.exists())
        self.assertEqual(json.loads(self.ajustes.with_name("savedata_settings.json.migrado").read_text(encoding="utf-8"))["sucursal_predeterminada"], 3102)
        savedata = self.conectores.obtener(CONECTOR_SAVEDATA_ID)
        self.assertEqual((savedata["url"], savedata["usa_savedata_url"]), ("https://env.example/save", False))

        # Una segunda vez no repite nada.
        migracion_savedata.migrar(self.ajustes, self.conectores, self.cuerpos, "https://otra.example/save")
        self.assertEqual(self.cuerpos.obtener(CUENTA, "tipo-a")["version_activa"], 2)
        self.assertEqual(self.conectores.obtener(CONECTOR_SAVEDATA_ID)["url"], "https://env.example/save")

    def test_sin_estructuras_el_valor_queda_de_respaldo(self) -> None:
        with self.assertLogs("nexora.migracion_savedata", "WARNING") as avisos:
            self.assertEqual(migracion_savedata.migrar_sucursal(self.ajustes, self.conectores, self.cuerpos), [])
        self.assertIn("3102", avisos.output[0])
        self.assertTrue(self.ajustes.with_name("savedata_settings.json.migrado").exists())

    def test_en_modo_db_lista_todas_las_estructuras(self) -> None:
        from alembic import command
        from alembic.config import Config

        motor = crear_motor("sqlite://")
        self.addCleanup(motor.dispose)
        with motor.begin() as conexion:
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            config.attributes["connection"] = conexion
            command.upgrade(config, "head")
        sesiones = fabrica_sesiones(motor)
        self.conectores = AlmacenConectores(ConectoresDb(sesiones), lambda: Cifrador(LLAVE), lambda: "")
        self.cuerpos = AlmacenCuerpos(CuerposDb(sesiones), lambda clave: self.conectores.obtener(clave) is not None)
        self.guardar("tipo-a", CONECTOR_SAVEDATA_ID)
        self.assertEqual(migracion_savedata.migrar_sucursal(self.ajustes, self.conectores, self.cuerpos), [(CUENTA, "tipo-a")])
        self.assertEqual(self.cuerpos.obtener(CUENTA, "tipo-a")["estructura"]["propiedades"][-1]["nombre"], "Sucursal")


if __name__ == "__main__":
    unittest.main()
