"""Fase C2: mapeo manual = estructura del cuerpo de cada tipo de documento (validación, armado, versiones, API)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.conectores import CONECTOR_SAVEDATA_ID, AlmacenConectores, ConectorInvalido, ConectorRequest
from backend.app.cuerpos import AlmacenCuerpos, CuerpoInvalido, CuerpoRequest, Estructura, armar_cuerpo, campos_disponibles
from backend.app.db import crear_motor, fabrica_sesiones
from backend.app.extracciones import AlmacenExtracciones, cuenta_id
from backend.app.plantilla_campos import AlmacenPlantillas
from backend.app.repos.conectores import ConectoresDb, ConectoresJson
from backend.app.repos.cuerpos import CuerposDb, CuerposJson
from backend.app.tipos_documento import AlmacenTipos, TipoRequest

EMAIL = "cuenta@empresa.test"
TIPO_POLIZA = {"id": "tipo-poliza", "nombre": "Pólizas", "codigo": "A", "contable": False, "seccion": {"nombre": "Coberturas"},
               "campos": [{"id": "c-nombre", "nombre": "Nombre", "alcance": "documento"}, {"id": "c-poliza", "nombre": "Póliza", "alcance": "documento"},
                          {"id": "c-rfc", "nombre": "RFC", "alcance": "documento"}, {"id": "c-cob", "nombre": "Cobertura", "alcance": "movimiento"},
                          {"id": "c-suma", "nombre": "Suma asegurada", "alcance": "movimiento"}]}
DOCUMENTO = {
    "messageId": "m1", "partId": "1", "filename": "poliza.pdf", "estado": "revisado", "version": 3,
    "tipo_documento": {"tipo_id": "tipo-poliza", "codigo": "A", "aseguradora": "GNP Seguros"},
    "campos_extra": [{"id": "x1", "plantilla_id": "c-nombre", "nombre": "Nombre", "alcance": "documento", "valor": "Ana Pérez"},
                     {"id": "c-poliza", "nombre": "Póliza", "alcance": "documento", "valor": "P-100"},
                     {"id": "c-rfc", "nombre": "RFC", "alcance": "documento", "valor": ""},
                     {"id": "x4", "plantilla_id": "c-cob", "nombre": "Cobertura"}, {"id": "c-suma", "nombre": "Suma asegurada"}],
    "transacciones": [{"extras": {"x4": "Daños", "c-suma": "1000"}}, {"extras": {}}, {"extras": {"x4": "Robo", "c-suma": ""}}],
}


def valor(id_: str, nombre: str, campo: str | None = None, *, obligatorio: bool = False, **origen: Any) -> dict[str, Any]:
    return {"id": id_, "nombre": nombre, "tipo": "valor", "obligatorio": obligatorio, "origen": {"tipo": "campo", "campo": campo} if campo else origen}


ESTRUCTURA = {"propiedades": [
    valor("n1", "Nombre", "c-nombre"),
    valor("n2", "Poliza", "c-poliza", obligatorio=True),
    valor("n3", "RFC", "c-rfc", obligatorio=True),
    {"id": "n4", "nombre": "Tipo", "tipo": "lista", "elementos": [valor("n5", "", tipo="fijo", valor="Activo")]},
    {"id": "n6", "nombre": "Datos", "tipo": "objeto", "propiedades": [
        valor("n7", "Aseguradora", tipo="sistema", dato="aseguradora"), valor("n8", "Id", tipo="sistema", dato="id_documento"),
        valor("n9", "Prima", tipo="fijo", valor="12.5", tipo_valor="numero"), valor("n10", "Vigente", tipo="fijo", valor="true", tipo_valor="booleano"),
        valor("n11", "Nada", tipo="fijo", tipo_valor="nulo")]},
    {"id": "n12", "nombre": "Coberturas", "tipo": "lista", "recorre_seccion": True, "elementos": [
        {"id": "n13", "nombre": "", "tipo": "objeto", "propiedades": [valor("n14", "Nombre", "c-cob"), valor("n15", "Suma", "c-suma", obligatorio=True)]}]},
]}


def armar(estructura: dict[str, Any] = ESTRUCTURA, documento: dict[str, Any] = DOCUMENTO, tipo: dict[str, Any] = TIPO_POLIZA) -> dict[str, Any]:
    return armar_cuerpo(estructura, documento, tipo=tipo, campos=campos_disponibles(tipo, tipo.get("campos") or []),
                        sistema={"aseguradora": "GNP Seguros", "id_documento": "m1__1", "fecha_envio": "2026-12-01T10:00:00+00:00"})


class EstructuraTest(unittest.TestCase):
    def test_validaciones(self) -> None:
        malas = [
            {"propiedades": [valor("a", "", "c")]},
            {"propiedades": [valor("a", "X", "c"), valor("b", "X", "c")]},
            {"propiedades": [{"id": "l", "nombre": "L", "tipo": "lista", "recorre_seccion": True, "elementos": []}]},
            {"propiedades": [valor("a", "X", tipo="fijo", valor="abc", tipo_valor="numero")]},
            {"propiedades": [valor("a", "X", tipo="sistema")]},
            {"propiedades": [{"id": "id con espacio", "nombre": "X", "tipo": "valor"}]},
        ]
        for estructura in malas:
            with self.subTest(estructura=estructura), self.assertRaises(ValueError):
                Estructura.model_validate(estructura)
        profunda: dict[str, Any] = valor("v", "V", "c")
        for nivel in range(9):
            profunda = {"id": f"o{nivel}", "nombre": f"O{nivel}", "tipo": "objeto", "propiedades": [profunda]}
        with self.assertRaises(ValueError):
            Estructura.model_validate({"propiedades": [profunda]})

    def test_campos_disponibles(self) -> None:
        campos = campos_disponibles(TIPO_POLIZA, TIPO_POLIZA["campos"])
        self.assertEqual([(c["id"], c["alcance"], c["grupo"]) for c in campos][:1], [("c-nombre", "documento", "Datos del documento")])
        self.assertEqual(campos[-1]["grupo"], "Coberturas")
        ec = campos_disponibles({"contable": True, "seccion": {"nombre": "Movimientos"}}, [{"id": "rfc", "nombre": "RFC", "alcance": "documento"}])
        self.assertIn("resumen.banco", [c["id"] for c in ec])
        self.assertIn(("mov.cargo", "movimiento"), [(c["id"], c["alcance"]) for c in ec])


class ArmarTest(unittest.TestCase):
    def test_arma_el_cuerpo_con_campos_fijos_sistema_y_secciones(self) -> None:
        resultado = armar()
        self.assertEqual(resultado["valor"], {
            "Nombre": "Ana Pérez", "Poliza": "P-100", "RFC": None, "Tipo": ["Activo"],
            "Datos": {"Aseguradora": "GNP Seguros", "Id": "m1__1", "Prima": 12.5, "Vigente": True, "Nada": None},
            # La fila vacía se omite; dentro de la lista, los campos de la sección toman el valor de cada fila.
            "Coberturas": [{"Nombre": "Daños", "Suma": "1000"}, {"Nombre": "Robo", "Suma": None}],
        })
        self.assertEqual(resultado["faltantes"], ["RFC", "Coberturas[2].Suma"])
        self.assertEqual(resultado["advertencias"], [])

    def test_advertencias(self) -> None:
        estructura = {"propiedades": [valor("a", "Cob", "c-cob"), valor("b", "Viejo", "c-borrado"), {"id": "c", "nombre": "Sin", "tipo": "valor"}]}
        resultado = armar(estructura)
        self.assertEqual(resultado["valor"], {"Cob": None, "Viejo": None, "Sin": None})
        self.assertEqual(len(resultado["advertencias"]), 3)
        self.assertIn("lista que recorra la sección", resultado["advertencias"][0])

    def test_estado_de_cuenta_usa_resumen_y_movimientos(self) -> None:
        tipo = {"id": "tipo-ec", "contable": True, "codigo": "EC", "seccion": {"nombre": "Movimientos"}, "campos": []}
        documento = {"resumen": {"banco": "BBVA", "saldo_final": "10.00"}, "transacciones": [{"fecha": "01/01", "cargo": "5.00", "extras": {}}, {"fecha": "", "extras": {}}]}
        estructura = {"propiedades": [valor("a", "Banco", "resumen.banco"), {"id": "l", "nombre": "Movs", "tipo": "lista", "recorre_seccion": True,
                                                                             "elementos": [valor("f", "", "mov.fecha")]}]}
        self.assertEqual(armar(estructura, documento, tipo)["valor"], {"Banco": "BBVA", "Movs": ["01/01"]})


class AlmacenTest(unittest.TestCase):
    def _versiones(self, almacen: AlmacenCuerpos) -> None:
        primero = almacen.guardar(EMAIL, "tipo-poliza", CuerpoRequest(conector_id=CONECTOR_SAVEDATA_ID, estructura=ESTRUCTURA))
        self.assertEqual((primero["version_activa"], primero["version_nueva"]), (1, 1))
        # Misma estructura: no hay versión nueva (solo cambia lo demás).
        igual = almacen.guardar(EMAIL, "tipo-poliza", CuerpoRequest(conector_id=None, raiz_xml="Poliza", estructura=ESTRUCTURA))
        self.assertEqual((igual["version_activa"], igual["version_nueva"], igual["conector_id"], igual["raiz_xml"]), (1, None, None, "Poliza"))
        cambiada = {"propiedades": ESTRUCTURA["propiedades"][:2]}
        segundo = almacen.guardar(EMAIL, "tipo-poliza", CuerpoRequest(conector_id=CONECTOR_SAVEDATA_ID, estructura=cambiada, nota="Sin RFC"))
        self.assertEqual(segundo["version_activa"], 2)
        self.assertEqual([(v["numero"], v["nota"]) for v in segundo["versiones"]], [(1, None), (2, "Sin RFC")])
        self.assertEqual(len(segundo["estructura"]["propiedades"]), 2)
        self.assertEqual(len(almacen.version(EMAIL, "tipo-poliza", 1)["estructura"]["propiedades"]), 6)
        activa = almacen.activar(EMAIL, "tipo-poliza", 1)
        self.assertEqual((activa["version_activa"], len(activa["estructura"]["propiedades"])), (1, 6))
        with self.assertRaises(CuerpoInvalido):
            almacen.activar(EMAIL, "tipo-poliza", 9)
        self.assertEqual(almacen.usos(CONECTOR_SAVEDATA_ID), [(EMAIL, "tipo-poliza")])
        self.assertEqual(almacen.obtener(EMAIL, "otro")["versiones"], [])

    def test_json(self) -> None:
        with tempfile.TemporaryDirectory() as directorio:
            self._versiones(AlmacenCuerpos(CuerposJson(Path(directorio) / "cuerpos.json")))

    def test_base_de_datos_y_llave_al_conector(self) -> None:
        from alembic import command
        from alembic.config import Config

        motor = crear_motor("sqlite://")
        try:
            with motor.begin() as conexion:
                config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
                config.attributes["connection"] = conexion
                command.upgrade(config, "head")
            sesiones = fabrica_sesiones(motor)
            conectores = AlmacenConectores(ConectoresDb(sesiones), lambda: None)
            almacen = AlmacenCuerpos(CuerposDb(sesiones), lambda clave: conectores.obtener(clave) is not None)
            self._versiones(almacen)
            with self.assertRaises(CuerpoInvalido):
                almacen.guardar(EMAIL, "tipo-poliza", CuerpoRequest(conector_id="conector-no-existe", estructura=ESTRUCTURA))
            # Un conector que usa algún tipo no se puede eliminar.
            conectores.cambiar_activo(CONECTOR_SAVEDATA_ID, False)
            with self.assertRaises(ConectorInvalido):
                conectores.eliminar(CONECTOR_SAVEDATA_ID, en_uso=lambda clave: [f"{c}/{t}" for c, t in almacen.usos(clave)])
            import sqlalchemy as sa

            with motor.connect() as conexion:
                self.assertEqual(conexion.execute(sa.text("SELECT COUNT(*) FROM nexora_cuerpo_versiones")).scalar(), 2)
                self.assertEqual(conexion.execute(sa.text("SELECT version_activa FROM nexora_cuerpos")).scalar(), 1)
        finally:
            motor.dispose()


class CorreoFalso:
    def profile(self) -> dict[str, str]:
        return {"email": EMAIL}

    def es_de_la_cuenta(self, _message_id: str) -> bool:
        return True


class ApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporal = tempfile.TemporaryDirectory()
        raiz = Path(self.temporal.name)
        almacen = AlmacenExtracciones(raiz / "extracciones")
        plantillas = AlmacenPlantillas(raiz / "plantillas", lambda _email: [])
        tipos = AlmacenTipos(raiz / "tipos", plantillas, precargadas=())
        tipo = tipos.guardar_tipo(EMAIL, TipoRequest(nombre="Pólizas", codigo="A", seccion={"nombre": "Coberturas"}, campos=[
            {"id": "c-nombre", "nombre": "Nombre", "alcance": "documento"}, {"id": "c-poliza", "nombre": "Póliza", "alcance": "documento"},
            {"id": "c-rfc", "nombre": "RFC", "alcance": "documento"}, {"id": "c-cob", "nombre": "Cobertura", "alcance": "movimiento"},
            {"id": "c-suma", "nombre": "Suma asegurada", "alcance": "movimiento"}]))
        self.tipo_id = tipo["id"]
        carpeta = raiz / "extracciones" / cuenta_id(EMAIL)
        carpeta.mkdir(parents=True)
        documento = {**DOCUMENTO, "tipo_documento": {**DOCUMENTO["tipo_documento"], "tipo_id": self.tipo_id}}
        (carpeta / "m1__1.json").write_text(json.dumps(documento), encoding="utf-8")
        conectores = AlmacenConectores(ConectoresJson(raiz / "conectores.json"), lambda: None, lambda: "http://127.0.0.1:9/sd")
        self.conector_xml = conectores.guardar(ConectorRequest(nombre="Portal", url="http://127.0.0.1:9/p", formato="xml"))["id"]
        cuerpos = AlmacenCuerpos(CuerposJson(raiz / "cuerpos.json"), lambda clave: conectores.obtener(clave) is not None)
        for nombre, valor_ in {"correo": CorreoFalso(), "almacen": almacen, "plantillas": plantillas, "tipos": tipos, "conectores": conectores, "cuerpos": cuerpos}.items():
            parche = patch.object(main, nombre, valor_)
            parche.start()
            self.addCleanup(parche.stop)
        self.api = TestClient(main.app)

    def tearDown(self) -> None:
        self.temporal.cleanup()

    def test_obtener_guardar_versiones_y_vista_previa(self) -> None:
        url = f"/api/tipos/{self.tipo_id}/cuerpo"
        inicial = self.api.get(url).json()
        self.assertEqual((inicial["version_activa"], inicial["estructura"], inicial["seccion"]), (None, {"propiedades": []}, "Coberturas"))
        self.assertEqual([c["nombre"] for c in inicial["campos"]], ["Nombre", "Póliza", "RFC", "Cobertura", "Suma asegurada"])
        self.assertIn({"id": "fecha_envio", "nombre": "Fecha de envío"}, inicial["datos_sistema"])
        self.assertEqual([d["messageId"] for d in inicial["documentos"]], ["m1"])
        guardado = self.api.put(url, json={"conector_id": CONECTOR_SAVEDATA_ID, "estructura": ESTRUCTURA})
        self.assertEqual(guardado.status_code, 200, guardado.text)
        self.assertEqual(guardado.json()["version_nueva"], 1)
        self.assertEqual(self.api.get(f"{url}/versiones/1").json()["numero"], 1)
        self.assertEqual(self.api.get(f"{url}/versiones/7").status_code, 404)
        self.assertEqual(self.api.put(f"{url}/version-activa", json={"numero": 1}).json()["version_activa"], 1)
        self.assertEqual(self.api.put(url, json={"conector_id": "nada", "estructura": ESTRUCTURA}).status_code, 422)
        self.assertEqual(self.api.put(url, json={"estructura": {"propiedades": [valor("a", "", "c")]}}).status_code, 422)
        # Vista previa con el documento real, como la mandaría SaveData (JSON dentro de "data").
        previa = self.api.post(f"{url}/vista-previa", json={"conector_id": CONECTOR_SAVEDATA_ID, "estructura": ESTRUCTURA, "messageId": "m1", "partId": "1"}).json()
        interno = json.loads(json.loads(previa["texto"])["data"])
        self.assertEqual(interno["Poliza"], "P-100")
        self.assertEqual(interno["Datos"]["Aseguradora"], "GNP Seguros")
        self.assertEqual(interno["Datos"]["Id"], "m1__1")
        self.assertEqual(previa["faltantes"], ["RFC", "Coberturas[2].Suma"])
        # Con un conector XML y su raíz.
        xml = self.api.post(f"{url}/vista-previa", json={"conector_id": self.conector_xml, "raiz_xml": "Poliza", "estructura": ESTRUCTURA, "messageId": "m1", "partId": "1"}).json()
        self.assertEqual(xml["formato"], "xml")
        self.assertIn("<Poliza>", xml["texto"])
        self.assertEqual(xml["texto"].count("<Coberturas>"), 2)
        self.assertEqual(self.api.post(f"{url}/vista-previa", json={"estructura": ESTRUCTURA, "messageId": "m9", "partId": "1"}).status_code, 404)

    def test_no_se_elimina_un_conector_en_uso(self) -> None:
        self.api.put(f"/api/tipos/{self.tipo_id}/cuerpo", json={"conector_id": self.conector_xml, "estructura": ESTRUCTURA})
        self.api.put(f"/api/conectores/{self.conector_xml}/activo", json={"activo": False})
        respuesta = self.api.delete(f"/api/conectores/{self.conector_xml}")
        self.assertEqual(respuesta.status_code, 409)
        self.assertIn("Pólizas (A)", respuesta.json()["detail"]["message"])


if __name__ == "__main__":
    unittest.main()
