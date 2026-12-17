"""Aviso de siniestro: conector y estructura del cuerpo POR TIPO DE SINIESTRO (Alembic 0016).

Cubre: la configuración de cada tipo de siniestro es independiente (y ofrece solo los campos de su plantilla), el
respaldo con la compartida del Aviso de siniestro, el envío al conector del tipo de siniestro del aviso (vista previa
idéntica al cuerpo enviado) y la migración 0016 (copia la compartida a cada tipo de siniestro, sin perder nada).
Siempre contra un servidor simulado en 127.0.0.1; todos los datos son ficticios.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import urlparse

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.automatico import borrador_desde_extraccion
from backend.app.conectores import AlmacenConectores, ConectorRequest, ejecutar
from backend.app.cuerpos import AlmacenCuerpos, CuerpoRequest
from backend.app.db import crear_motor
from backend.app.extracciones import AlmacenExtracciones, cuenta_id
from backend.app.plantilla_campos import AlmacenPlantillas
from backend.app.repos.conectores import ConectoresJson
from backend.app.repos.cuerpos import CuerposJson
from backend.app.repos.siniestros import SiniestrosJson
from backend.app.savedata import ServicioEnvio
from backend.app.seguridad import Cifrador
from backend.app.siniestros import CatalogoSiniestros, TipoSiniestroRequest, extraer_aviso
from backend.app.tipos_documento import AlmacenTipos
from backend.tests.test_conectores import Servidor

EMAIL = "siniestros-envio@ejemplo.test"
RAIZ = Path(__file__).resolve().parents[2]
GMM = {"Número de siniestro": "SIN-GMM-001", "Póliza": "POL-GMM-1", "Nombres": "Asegurada Ficticia"}
DANOS = {"Número de siniestro": "SIN-DAN-002", "Póliza": "POL-DAN-2", "Ubicación": "Calle Ficticia 1"}


def solo_local(peticion: Any, **kwargs: Any) -> Any:
    if urlparse(peticion.url).hostname != "127.0.0.1":
        raise AssertionError(f"La prueba intentó contactar un host no local: {peticion.url}")
    return ejecutar(peticion, **kwargs)


def valor(nombre: str, campo: str) -> dict[str, Any]:
    return {"id": f"n-{nombre}", "nombre": nombre, "tipo": "valor", "origen": {"tipo": "campo", "campo": campo}}


def fijo(nombre: str, texto: str) -> dict[str, Any]:
    return {"id": f"n-{nombre}", "nombre": nombre, "tipo": "valor", "origen": {"tipo": "fijo", "valor": texto, "tipo_valor": "texto"}}


class Base(unittest.TestCase):
    def setUp(self) -> None:
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        raiz = Path(temporal.name)
        self.servidor = Servidor()
        self.addCleanup(self.servidor.cerrar)
        plantillas = AlmacenPlantillas(raiz / "plantillas", lambda _e: [])
        self.tipos = AlmacenTipos(raiz / "tipos", plantillas)
        self.catalogo = CatalogoSiniestros(SiniestrosJson(raiz / "siniestros.json"), self.tipos)
        self.almacen = AlmacenExtracciones(raiz / "extracciones")
        self.conectores = AlmacenConectores(ConectoresJson(raiz / "conectores.json"), lambda: Cifrador(Fernet.generate_key().decode()), lambda: "")
        self.cuerpos = AlmacenCuerpos(CuerposJson(raiz / "cuerpos.json"), lambda clave: self.conectores.obtener(clave) is not None)

        class Correo:
            def profile(self) -> dict[str, Any]:
                return {"email": EMAIL}

        for nombre, objeto in {"correo": Correo(), "almacen": self.almacen, "plantillas": plantillas, "tipos": self.tipos, "siniestros": self.catalogo,
                               "conectores": self.conectores, "cuerpos": self.cuerpos}.items():
            parche = patch.object(main, nombre, objeto)
            parche.start()
            self.addCleanup(parche.stop)
        envios = ServicioEnvio(self.almacen, lambda: "", configurados=plantillas.efectiva, tipo_de=main.tipo_del_documento, destino=main.destino_del_documento,
                               hay_destino=main._hay_destino, destino_por_conector=lambda clave, _d: main._destino_conector(clave, None), cliente_conector=solo_local,
                               campos_catalogo=lambda email, tipo: main._con_campos_catalogo(email, tipo, []), timeout=5)
        parche = patch.object(main, "envios", envios)
        parche.start()
        self.addCleanup(parche.stop)
        self.api = TestClient(main.app)
        self.catalogo.guardar(EMAIL, TipoSiniestroRequest(nombre="GMM", palabras_clave=["gastos medicos"], activo=True))
        self.catalogo.guardar(EMAIL, TipoSiniestroRequest(nombre="Daños", palabras_clave=["danos"], activo=True))
        self.catalogo.nueva_version(EMAIL, "sin-gmm", list(GMM))
        self.catalogo.nueva_version(EMAIL, "sin-danos", list(DANOS))
        self.aviso = self.tipos.por_codigo(EMAIL, "AS")
        assert self.aviso is not None
        self.ruta = f"/api/tipos/{self.aviso['id']}/cuerpo"

    def conector(self, nombre: str, camino: str) -> str:
        return self.conectores.guardar(ConectorRequest(nombre=nombre, url=self.servidor.url + camino, formato="json"))["id"]

    def ids(self, siniestro: str | None = None) -> dict[str, str]:
        return {campo["nombre"]: campo["id"] for campo in self.api.get(self.ruta, params={"siniestro": siniestro} if siniestro else None).json()["campos"]}

    def aviso_guardado(self, message_id: str, asunto: str, cuerpo: str, valores: dict[str, str]) -> dict[str, Any]:
        """Extrae un aviso (IA falsa con ``valores``) y lo guarda como revisado, como el flujo real."""
        def ia_falsa(nombres: list[str], _tipo: dict[str, Any]) -> dict[str, Any]:
            return {"resultados_campos": [{"nombre": nombre, "valor_documento": valores.get(nombre, ""), "encontrado": bool(valores.get(nombre))} for nombre in nombres],
                    "resumen": {}, "transacciones": [], "model": "falso"}

        deteccion = {"tipo_id": self.aviso["id"], "codigo": "AS", "nombre": self.aviso["nombre"], "metodo": "palabras"}
        deteccion, campos, _numero, resultado = extraer_aviso(self.catalogo, EMAIL, self.aviso, deteccion, asunto=asunto, cuerpo=cuerpo, extraer=ia_falsa)
        borrador = borrador_desde_extraccion(resultado, campos, filename="aviso.eml", attachment_id=None, lote=message_id, tipo_documento=deteccion)
        self.almacen.guardar(EMAIL, message_id, "cuerpo", borrador)
        return self.almacen.guardar(EMAIL, message_id, "cuerpo", borrador.model_copy(update={"estado": "revisado", "version_base": 1}))


class EstructuraPorTipo(Base):
    def test_cada_tipo_de_siniestro_es_independiente_y_ofrece_solo_los_campos_de_su_plantilla(self) -> None:
        compartido = self.conector("SaveData siniestros", "/V3/Conector/Siniestro")
        self.cuerpos.guardar(EMAIL, self.aviso["id"], CuerpoRequest(conector_id=compartido, estructura={"propiedades": [fijo("origen", "compartida")]}))

        # Sin configuración propia: la compartida de respaldo, sin versiones propias, y solo los campos de GMM.
        gmm = self.api.get(self.ruta, params={"siniestro": "sin-gmm"}).json()
        self.assertEqual((gmm["respaldo"], gmm["siniestro"], gmm["conector_id"], gmm["version_activa"], gmm["versiones"]), (True, "sin-gmm", compartido, None, []))
        self.assertEqual(gmm["estructura"]["propiedades"][0]["nombre"], "origen")
        self.assertEqual([campo["nombre"] for campo in gmm["campos"]], list(GMM))
        # Sin ?siniestro=: la compartida con los campos de todas las plantillas (como antes).
        todos = self.api.get(self.ruta).json()
        self.assertEqual((todos["respaldo"], todos["siniestro"], todos["version_activa"]), (False, None, 1))
        self.assertEqual({campo["nombre"] for campo in todos["campos"]}, set(GMM) | set(DANOS))

        # Guardar GMM crea SU v1 con su conector; ni la compartida ni Daños cambian.
        propio = self.conector("SaveData GMM", "/V3/Conector/GMM")
        estructura = {"propiedades": [valor("numero_siniestro", self.ids("sin-gmm")["Número de siniestro"])]}
        guardado = self.api.put(self.ruta, params={"siniestro": "sin-gmm"}, json={"conector_id": propio, "raiz_xml": "Documento", "estructura": estructura, "nota": None})
        self.assertEqual(guardado.status_code, 200, guardado.text)
        self.assertEqual((guardado.json()["version_nueva"], guardado.json()["conector_id"], guardado.json()["respaldo"]), (1, propio, False))
        gmm = self.api.get(self.ruta, params={"siniestro": "sin-gmm"}).json()
        self.assertEqual((gmm["respaldo"], gmm["conector_id"], gmm["version_activa"]), (False, propio, 1))
        self.assertEqual(self.api.get(f"{self.ruta}/versiones/1", params={"siniestro": "sin-gmm"}).json()["estructura"]["propiedades"][0]["nombre"], "numero_siniestro")
        self.assertEqual(self.api.get(self.ruta).json()["conector_id"], compartido)
        self.assertTrue(self.api.get(self.ruta, params={"siniestro": "sin-danos"}).json()["respaldo"])

        # Una segunda versión y volver a la v1, solo en GMM.
        estructura["propiedades"].append(fijo("estado", "31"))
        self.assertEqual(self.api.put(self.ruta, params={"siniestro": "sin-gmm"}, json={"conector_id": propio, "estructura": estructura}).json()["version_nueva"], 2)
        activa = self.api.put(f"{self.ruta}/version-activa", params={"siniestro": "sin-gmm"}, json={"numero": 1})
        self.assertEqual((activa.status_code, activa.json()["version_activa"]), (200, 1))
        self.assertEqual(self.api.get(self.ruta).json()["version_activa"], 1)

    def test_siniestro_solo_en_el_aviso_y_debe_existir(self) -> None:
        ec = self.tipos.ec(EMAIL)
        self.assertEqual(self.api.get(f"/api/tipos/{ec['id']}/cuerpo", params={"siniestro": "sin-gmm"}).status_code, 422)
        self.assertEqual(self.api.get(self.ruta, params={"siniestro": "sin-no-existe"}).status_code, 404)
        self.assertEqual(self.api.get(self.ruta, params={"siniestro": "Mal Formado"}).status_code, 422)


class EnvioPorTipo(Base):
    def test_cada_aviso_va_al_conector_y_con_la_estructura_de_su_tipo_de_siniestro_y_si_no_tiene_a_la_compartida(self) -> None:
        compartido = self.conector("SaveData siniestros", "/V3/Conector/Siniestro")
        self.cuerpos.guardar(EMAIL, self.aviso["id"], CuerpoRequest(conector_id=compartido, estructura={"propiedades": [
            fijo("origen", "compartida"), valor("poliza", self.ids()["Póliza"])]}))
        gmm = self.conector("SaveData GMM", "/V3/Conector/GMM")
        ids = self.ids("sin-gmm")
        self.api.put(self.ruta, params={"siniestro": "sin-gmm"}, json={"conector_id": gmm, "estructura": {"propiedades": [
            {"id": "n-id", "nombre": "id", "tipo": "valor", "origen": {"tipo": "fijo", "valor": "0", "tipo_valor": "numero"}},
            valor("numero_siniestro", ids["Número de siniestro"]), valor("numero_poliza", ids["Póliza"]), valor("nombres", ids["Nombres"])]}})

        con_gmm = self.aviso_guardado("m-gmm", "Aviso de siniestro gastos medicos", "", GMM)
        self.assertEqual(con_gmm["tipo_documento"]["siniestro"]["id"], "sin-gmm")
        vista = self.api.post("/api/extracciones/m-gmm/cuerpo/enviar/vista-previa", json={}).json()
        self.assertEqual((vista["conector"]["nombre"], vista["puede_enviar"]), ("SaveData GMM", True))
        enviado = self.api.post("/api/extracciones/m-gmm/cuerpo/enviar", json={"version_base": con_gmm["version"]})
        self.assertEqual(enviado.status_code, 200, enviado.text)
        recibido = self.servidor.recibidos[-1]
        self.assertEqual((recibido["ruta"], recibido["headers"]["Content-Type"]), ("/api/V3/Conector/GMM", "application/json"))
        self.assertEqual(recibido["cuerpo"], vista["cuerpo"])
        self.assertEqual(json.loads(recibido["cuerpo"]), {"id": 0, "numero_siniestro": "SIN-GMM-001", "numero_poliza": "POL-GMM-1", "nombres": "Asegurada Ficticia"})

        # Daños no tiene configuración propia: se manda con la compartida (conector y estructura).
        con_danos = self.aviso_guardado("m-danos", "Aviso de siniestro danos", "", DANOS)
        self.assertEqual(con_danos["tipo_documento"]["siniestro"]["id"], "sin-danos")
        vista = self.api.post("/api/extracciones/m-danos/cuerpo/enviar/vista-previa", json={}).json()
        self.assertEqual(vista["conector"]["nombre"], "SaveData siniestros")
        self.assertEqual(self.api.post("/api/extracciones/m-danos/cuerpo/enviar", json={"version_base": con_danos["version"]}).status_code, 200)
        recibido = self.servidor.recibidos[-1]
        # Lo que la estructura compartida no asigna va al final de la raíz (agregado automáticamente).
        self.assertEqual((recibido["ruta"], json.loads(recibido["cuerpo"])), ("/api/V3/Conector/Siniestro", {
            "origen": "compartida", "poliza": "POL-DAN-2", "numero_de_siniestro": "SIN-DAN-002", "ubicacion": "Calle Ficticia 1"}))
        self.assertEqual(recibido["cuerpo"], vista["cuerpo"])

    def test_tipo_de_siniestro_con_conector_propio_sin_estructura_usa_la_estructura_compartida(self) -> None:
        compartido = self.conector("SaveData siniestros", "/V3/Conector/Siniestro")
        self.cuerpos.guardar(EMAIL, self.aviso["id"], CuerpoRequest(conector_id=compartido, estructura={"propiedades": [fijo("origen", "compartida")]}))
        danos = self.conector("SaveData Daños", "/V3/Conector/Danos")
        self.api.put(self.ruta, params={"siniestro": "sin-danos"}, json={"conector_id": danos, "estructura": {"propiedades": []}})
        aviso = self.aviso_guardado("m-d2", "Aviso danos", "", DANOS)
        self.api.post("/api/extracciones/m-d2/cuerpo/enviar", json={"version_base": aviso["version"]})
        recibido = self.servidor.recibidos[-1]
        self.assertEqual((recibido["ruta"], json.loads(recibido["cuerpo"])), ("/api/V3/Conector/Danos", {
            "origen": "compartida", "numero_de_siniestro": "SIN-DAN-002", "poliza": "POL-DAN-2", "ubicacion": "Calle Ficticia 1"}))


class Migracion0016(unittest.TestCase):
    """Una base en la 0015 con la estructura compartida del Aviso de siniestro y su catálogo; luego upgrade a la 0016."""

    def setUp(self) -> None:
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.tipos_dir = Path(temporal.name)
        # Archivo de tipos de documento de la cuenta (solo se lee): el Aviso de siniestro es «tipo-aviso01».
        (self.tipos_dir / f"{cuenta_id(EMAIL)}.json").write_text(json.dumps({"schema": 1, "tipos": [
            {"id": "tipo-ec", "contable": True, "plantilla": None}, {"id": "tipo-aviso01", "codigo": "AS", "plantilla": {"codigo": "AS"}},
            {"id": "tipo-poliza1", "codigo": "A", "plantilla": {"codigo": "A"}}]}), encoding="utf-8")
        self.motor = crear_motor("sqlite://")
        self.addCleanup(self.motor.dispose)
        with self.motor.begin() as conexion:
            command.upgrade(self.config(conexion), "0015_correos_vistos")
            conexion.execute(sa.text("INSERT INTO nexora_conectores (id, clave, nombre, url, metodo, headers, formato, campo_envoltura) "
                                     "VALUES (7, 'conector-gmm', 'SaveData GMM', 'http://127.0.0.1:9/x', 'POST', '[]', 'json', 'data')"))
            for id_, tipo_id, activa in ((1, "tipo-aviso01", 2), (2, "tipo-poliza1", 1)):
                conexion.execute(sa.text("INSERT INTO nexora_cuerpos (id, cuenta, tipo_id, conector_id, raiz_xml, version_activa) VALUES (:id, :c, :t, 7, 'Documento', :a)"),
                                 {"id": id_, "c": EMAIL, "t": tipo_id, "a": activa})
            for cuerpo_id, numero, nombre in ((1, 1, "vieja"), (1, 2, "numero_siniestro"), (2, 1, "poliza")):
                conexion.execute(sa.text("INSERT INTO nexora_cuerpo_versiones (cuerpo_id, numero, estructura) VALUES (:c, :n, :e)"),
                                 {"c": cuerpo_id, "n": numero, "e": json.dumps({"propiedades": [fijo(nombre, "x")]})})
            for orden, clave in ((1, "sin-colision"), (2, "sin-gmm"), (999, "sin-sin-clasificar")):
                conexion.execute(sa.text("INSERT INTO nexora_tipos_siniestro (cuenta, clave, nombre, palabras_clave, orden, sistema) VALUES (:c, :k, :k, '[]', :o, :s)"),
                                 {"c": EMAIL, "k": clave, "o": orden, "s": orden == 999})

    def config(self, conexion: sa.Connection) -> Config:
        config = Config(str(RAIZ / "backend" / "alembic.ini"))
        config.attributes["connection"] = conexion
        config.attributes["tipos_documento_dir"] = str(self.tipos_dir)
        return config

    BASE = ("SELECT c.tipo_id, c.conector_id, c.version_activa, v.numero, v.estructura, v.nota{extra} FROM nexora_cuerpos c "
            "LEFT JOIN nexora_cuerpo_versiones v ON v.cuerpo_id = c.id{donde} ORDER BY c.tipo_id{orden}, v.numero")

    def filas(self, conexion: sa.Connection, *, con_siniestro: bool = False, solo_compartidas: bool = False) -> list[tuple[Any, ...]]:
        consulta = self.BASE.format(extra=", c.siniestro" if con_siniestro else "", donde=" WHERE c.siniestro = ''" if solo_compartidas else "",
                                    orden=", c.siniestro" if con_siniestro else "")
        return [tuple(fila) for fila in conexion.execute(sa.text(consulta))]

    def test_copia_la_compartida_a_cada_tipo_de_siniestro_sin_perder_nada_y_downgrade_la_quita(self) -> None:
        with self.motor.begin() as conexion:
            antes = self.filas(conexion)
            command.upgrade(self.config(conexion), "0016_cuerpos_por_siniestro")
        with self.motor.begin() as conexion:
            # Lo que había sigue igual (con siniestro = '').
            self.assertEqual(self.filas(conexion, solo_compartidas=True), antes)
            copias = [fila for fila in self.filas(conexion, con_siniestro=True) if fila[6]]
            self.assertEqual([fila[6] for fila in copias], ["sin-colision", "sin-gmm", "sin-sin-clasificar"])
            for fila in copias:
                # La versión ACTIVA de la compartida (v2), como v1 de cada tipo de siniestro, con el mismo conector.
                self.assertEqual(fila[:4], ("tipo-aviso01", 7, 1, 1))
                self.assertEqual(json.loads(fila[4])["propiedades"][0]["nombre"], "numero_siniestro")
                self.assertIn("migración 0016", fila[5])
            # La única nueva permite el mismo tipo con distinto siniestro, pero no repetirlo.
            with self.assertRaises(sa.exc.IntegrityError):
                with conexion.begin_nested():
                    conexion.execute(sa.text("INSERT INTO nexora_cuerpos (cuenta, tipo_id, siniestro) VALUES (:c, 'tipo-aviso01', 'sin-gmm')"), {"c": EMAIL})
        with self.motor.begin() as conexion:
            command.downgrade(self.config(conexion), "0015_correos_vistos")
        with self.motor.begin() as conexion:
            self.assertEqual(self.filas(conexion), antes)
            self.assertNotIn("siniestro", [columna["name"] for columna in sa.inspect(conexion).get_columns("nexora_cuerpos")])

    def test_sin_el_archivo_de_tipos_no_copia_y_nexora_usa_la_compartida(self) -> None:
        for archivo in self.tipos_dir.iterdir():
            archivo.unlink()
        with self.motor.begin() as conexion:
            command.upgrade(self.config(conexion), "0016_cuerpos_por_siniestro")
            self.assertEqual(conexion.execute(sa.text("SELECT COUNT(*) FROM nexora_cuerpos WHERE siniestro <> ''")).scalar(), 0)
            self.assertEqual(conexion.execute(sa.text("SELECT COUNT(*) FROM nexora_cuerpos")).scalar(), 2)


if __name__ == "__main__":
    unittest.main()
