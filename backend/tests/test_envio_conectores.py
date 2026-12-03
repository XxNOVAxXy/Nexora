"""Fase C3: el envío (manual y automático) usa el conector y la estructura del cuerpo del tipo de documento.

Siempre contra un servidor simulado en 127.0.0.1 o un cliente falso: nunca contra servicios reales.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import urlparse

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.automatico import ExtractorAutomatico
from backend.app.conectores import CONECTOR_SAVEDATA_ID, AlmacenConectores, ConectorRequest, RespuestaConector, ejecutar
from backend.app.cuerpos import AlmacenCuerpos, CuerpoRequest
from backend.app.extracciones import AlmacenExtracciones, cuenta_id
from backend.app.plantilla_campos import AlmacenPlantillas
from backend.app.repos.conectores import ConectoresJson
from backend.app.repos.cuerpos import CuerposJson
from backend.app.savedata import Destino, ServicioEnvio, historial_envios
from backend.app.seguridad import Cifrador
from backend.app.tipos_documento import AlmacenTipos, TipoRequest
from backend.tests.test_conectores import Servidor
from backend.tests.test_cuerpos import DOCUMENTO, ESTRUCTURA, EMAIL, CorreoFalso, valor
from backend.tests.test_envio_automatico import BaseEnvio

LLAVE = Fernet.generate_key().decode()


def solo_local(peticion: Any, **kwargs: Any) -> RespuestaConector:
    if urlparse(peticion.url).hostname != "127.0.0.1":
        raise AssertionError(f"Prueba intento contactar un host no local: {peticion.url}")
    return ejecutar(peticion, **kwargs)


class BaseApi(unittest.TestCase):
    def setUp(self) -> None:
        self.temporal = tempfile.TemporaryDirectory()
        raiz = Path(self.temporal.name)
        self.servidor = Servidor()
        self.addCleanup(self.servidor.cerrar)
        self.almacen = AlmacenExtracciones(raiz / "extracciones")
        plantillas = AlmacenPlantillas(raiz / "plantillas", lambda _email: [])
        self.tipos = AlmacenTipos(raiz / "tipos", plantillas, precargadas=())
        tipo = self.tipos.guardar_tipo(EMAIL, TipoRequest(nombre="Pólizas", codigo="A", seccion={"nombre": "Coberturas"}, campos=[
            {"id": "c-nombre", "nombre": "Nombre", "alcance": "documento"}, {"id": "c-poliza", "nombre": "Póliza", "alcance": "documento"},
            {"id": "c-rfc", "nombre": "RFC", "alcance": "documento"}, {"id": "c-cob", "nombre": "Cobertura", "alcance": "movimiento"},
            {"id": "c-suma", "nombre": "Suma asegurada", "alcance": "movimiento"}]))
        self.tipo_id = tipo["id"]
        self.carpeta = raiz / "extracciones" / cuenta_id(EMAIL)
        self.carpeta.mkdir(parents=True)
        self.guardar_documento()
        self.conectores = AlmacenConectores(ConectoresJson(raiz / "conectores.json"), lambda: Cifrador(LLAVE), lambda: self.servidor.url + "/savedata")
        self.cuerpos = AlmacenCuerpos(CuerposJson(raiz / "cuerpos.json"), lambda clave: self.conectores.obtener(clave) is not None)
        self.eventos: list[dict[str, Any]] = []
        for nombre, valor_ in {"correo": CorreoFalso(), "almacen": self.almacen, "plantillas": plantillas, "tipos": self.tipos,
                               "conectores": self.conectores, "cuerpos": self.cuerpos}.items():
            parche = patch.object(main, nombre, valor_)
            parche.start()
            self.addCleanup(parche.stop)
        self.envios = ServicioEnvio(self.almacen, lambda: "", configurados=plantillas.efectiva, tipo_de=main.tipo_del_documento,
                                    registrar_evento=lambda *args, **kwargs: self.eventos.append({"args": args, **kwargs}),
                                    destino=main.destino_del_documento, hay_destino=main._hay_destino,
                                    destino_por_conector=lambda clave, _doc: main._destino_conector(clave, None), cliente_conector=solo_local, timeout=5)
        parche = patch.object(main, "envios", self.envios)
        parche.start()
        self.addCleanup(parche.stop)
        self.api = TestClient(main.app)

    def tearDown(self) -> None:
        self.temporal.cleanup()

    def guardar_documento(self, **cambios: Any) -> None:
        documento = {**DOCUMENTO, "tipo_documento": {**DOCUMENTO["tipo_documento"], "tipo_id": self.tipo_id}, "envios": [], **cambios}
        (self.carpeta / "m1__1.json").write_text(json.dumps(documento), encoding="utf-8")

    def documento(self) -> dict[str, Any]:
        documento = self.almacen.leer_completo(EMAIL, "m1", "1")
        assert documento is not None
        return documento

    def enviar(self, **extra: Any) -> Any:
        return self.api.post("/api/extracciones/m1/1/enviar", json={"version_base": self.documento()["version"], "sucursal": 1, "articulo": "-", **extra})

    def configurar(self, conector_id: str, estructura: dict[str, Any] | None = None, raiz_xml: str = "Documento") -> None:
        self.cuerpos.guardar(EMAIL, self.tipo_id, CuerpoRequest(conector_id=conector_id, raiz_xml=raiz_xml, estructura=estructura or {"propiedades": []}))


class EnvioConEstructura(BaseApi):
    def test_manda_la_estructura_con_su_metodo_headers_y_formato_y_guarda_peticion_y_respuesta(self) -> None:
        conector = self.conectores.guardar(ConectorRequest(nombre="Portal", url=self.servidor.url + "/polizas", metodo="PUT", formato="xml",
                                                           headers=[{"clave": "Authorization", "valor": "Bearer secreto", "sensible": True}, {"clave": "X-App", "valor": "nexora"}]))
        self.servidor.cuerpo = b'{"ok": true}'
        sin_rfc = {"propiedades": [p for p in ESTRUCTURA["propiedades"] if p["nombre"] != "RFC" and p["nombre"] != "Coberturas"]}
        self.configurar(conector["id"], sin_rfc, raiz_xml="Poliza")
        vista = self.api.post("/api/extracciones/m1/1/enviar/vista-previa", json={"sucursal": 1, "articulo": "-"}).json()
        self.assertEqual((vista["conector"]["nombre"], vista["conector"]["metodo"], vista["conector"]["version_cuerpo"]), ("Portal", "PUT", 1))
        self.assertTrue(vista["puede_enviar"])
        self.assertEqual(vista["peticion"]["headers"]["Authorization"], "••••••")

        respuesta = self.enviar()
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        recibido = self.servidor.recibidos[-1]
        self.assertEqual((recibido["metodo"], recibido["ruta"]), ("PUT", "/api/polizas"))
        self.assertEqual(recibido["headers"]["Authorization"], "Bearer secreto")
        self.assertEqual(recibido["headers"]["X-App"], "nexora")
        self.assertTrue(recibido["headers"]["Content-Type"].startswith("application/xml"))
        self.assertIn("<Poliza>", recibido["cuerpo"])
        self.assertIn("<Poliza>P-100</Poliza>", recibido["cuerpo"])
        self.assertIn("<Aseguradora>GNP Seguros</Aseguradora>", recibido["cuerpo"])
        documento = self.documento()
        self.assertEqual(documento["estado"], "enviado")
        intento = documento["envios"][-1]
        self.assertEqual((intento["resultado"], intento["http_status"], intento["respuesta"]), ("exito", 200, '{"ok": true}'))
        self.assertEqual(intento["conector"], {"id": conector["id"], "nombre": "Portal", "formato": "xml"})
        self.assertEqual(intento["version_cuerpo"], 1)
        self.assertEqual(intento["peticion"]["metodo"], "PUT")
        self.assertEqual(intento["peticion"]["headers"]["Authorization"], "••••••")
        self.assertNotIn("Bearer secreto", json.dumps(documento))
        self.assertEqual(intento["cuerpo"], recibido["cuerpo"])
        self.assertEqual(intento["interno"]["Poliza"], "P-100")
        # Bitácora: el evento de envío dice a qué conector.
        self.assertEqual(self.eventos[-1]["detalle"]["conector"], "Portal")
        # Historial: el conector y los campos que se mandaron vacíos.
        historial = historial_envios(self.almacen, EMAIL)[0]
        self.assertEqual(historial["ultimo"]["conector"], "Portal")
        # Flujo del documento: el objeto enviado es el de la estructura.
        flujo = self.api.get("/api/documentos/m1/1/flujo").json()["pasos"]
        self.assertEqual(flujo["objeto"]["conector"], "Portal")
        self.assertEqual(flujo["objeto"]["interno"]["Poliza"], "P-100")
        self.assertEqual(flujo["envio"]["intentos"][-1]["conector"], "Portal")

    def test_falta_un_obligatorio_no_se_envia(self) -> None:
        conector = self.conectores.guardar(ConectorRequest(nombre="Portal", url=self.servidor.url + "/polizas"))
        self.configurar(conector["id"], ESTRUCTURA)
        vista = self.api.post("/api/extracciones/m1/1/enviar/vista-previa", json={"sucursal": 1, "articulo": "-"}).json()
        self.assertFalse(vista["puede_enviar"])
        self.assertIn("RFC", " ".join(vista["motivos"]))
        respuesta = self.enviar()
        self.assertEqual(respuesta.status_code, 422)
        self.assertEqual(respuesta.json()["detail"]["code"], "faltan_obligatorios")
        self.assertEqual(respuesta.json()["detail"]["faltantes"], ["RFC", "Coberturas[2].Suma"])
        self.assertEqual(self.servidor.recibidos, [])
        self.assertEqual(self.documento()["envios"], [])

    def test_json_envuelto_y_reintento_tras_error(self) -> None:
        conector = self.conectores.guardar(ConectorRequest(nombre="ERP", url=self.servidor.url + "/erp", envolver=True, campo_envoltura="payload", validar_code=True))
        self.configurar(conector["id"], {"propiedades": [valor("a", "Poliza", "c-poliza", obligatorio=True), valor("b", "Fecha", tipo="sistema", dato="fecha_envio")]})
        self.servidor.status = 500
        self.servidor.cuerpo = b'{"code": 500}'
        self.assertEqual(self.enviar().status_code, 502)
        self.assertEqual(self.documento()["envios"][-1]["resultado"], "error")
        self.servidor.status = 200
        self.servidor.cuerpo = b'{"code": 200, "message": "Ok"}'
        self.assertEqual(self.enviar().status_code, 200)
        enviado = json.loads(json.loads(self.servidor.recibidos[-1]["cuerpo"])["payload"])
        self.assertEqual(enviado["Poliza"], "P-100")
        self.assertEqual(len(self.documento()["envios"]), 2)


class EnvioSinEstructura(BaseApi):
    def test_sin_conector_elegido_va_a_savedata_con_el_formato_de_siempre(self) -> None:
        self.servidor.cuerpo = b'{"code": 200, "message": "Exito"}'
        self.assertEqual(self.enviar().status_code, 200)
        recibido = self.servidor.recibidos[-1]
        self.assertEqual((recibido["metodo"], recibido["ruta"]), ("POST", "/api/savedata"))
        interno = json.loads(json.loads(recibido["cuerpo"])["data"])
        self.assertEqual((interno["Id"], interno["Actualizacion"], interno["Tipo"]), ("m1__1", False, "A"))
        self.assertIn("Datos", interno)
        intento = self.documento()["envios"][-1]
        self.assertEqual(intento["conector"]["id"], CONECTOR_SAVEDATA_ID)
        self.assertIsNone(intento["version_cuerpo"])
        # Eliminar va al mismo conector, con el formato de siempre.
        respuesta = self.api.post("/api/extracciones/m1/1/eliminar", json={"confirmar": True})
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        self.assertEqual(json.loads(json.loads(self.servidor.recibidos[-1]["cuerpo"])["data"]), {"Id": "m1__1", "Eliminar": True})
        self.assertEqual(self.documento()["envios"][-1]["conector"]["nombre"], "SaveData")

    def test_conector_elegido_sin_estructura_usa_el_formato_de_siempre(self) -> None:
        conector = self.conectores.guardar(ConectorRequest(nombre="Otro", url=self.servidor.url + "/otro"))
        self.configurar(conector["id"])
        self.assertEqual(self.enviar().status_code, 200)
        recibido = self.servidor.recibidos[-1]
        self.assertEqual(recibido["ruta"], "/api/otro")
        self.assertEqual(json.loads(recibido["cuerpo"])["Id"], "m1__1")

    def test_conector_desactivado_o_sin_url_no_envia(self) -> None:
        self.conectores.cambiar_activo(CONECTOR_SAVEDATA_ID, False)
        respuesta = self.enviar()
        self.assertEqual(respuesta.status_code, 503)
        # Sin conector elegido y sin ninguno activo: no hay a quién mandar.
        self.assertIn("ningún conector activo", respuesta.json()["detail"]["message"])
        self.assertFalse(main._hay_destino())
        self.conectores.cambiar_activo(CONECTOR_SAVEDATA_ID, True)
        with patch.object(self.conectores, "savedata_url", lambda: ""):
            self.assertIn("SAVEDATA_URL", self.enviar().json()["detail"]["message"])
        self.assertEqual(self.servidor.recibidos, [])


class ClienteFalso:
    def __init__(self) -> None:
        self.peticiones: list[Any] = []

    def __call__(self, peticion: Any, **_kwargs: Any) -> RespuestaConector:
        self.peticiones.append(peticion)
        return RespuestaConector("exito", 200, '{"ok": true}', "ERP respondio HTTP 200.")


class EnvioAutomaticoConEstructura(BaseEnvio):
    """El envío automático arma el cuerpo con la estructura; si falta un obligatorio queda en «Requiere revisión»."""

    estructura: dict[str, Any] = {"propiedades": [valor("a", "Id", tipo="sistema", dato="id_documento", obligatorio=True), valor("b", "Origen", tipo="fijo", valor="Nexora")]}

    def _nuevo(self) -> ExtractorAutomatico:
        self.cliente = ClienteFalso()
        conector = {"id": "conector-erp", "nombre": "ERP", "metodo": "POST", "formato": "json", "envolver": False, "activo": True}
        servicio = ServicioEnvio(self.almacen, lambda: "", cliente_conector=self.cliente, hay_destino=lambda: True,
                                 destino=lambda _email, _doc: Destino(conector, "http://erp.local/api", [], self.estructura, "Documento", 3, None, {"contable": True, "codigo": "EC"}))
        return ExtractorAutomatico(Path(self.tmp.name) / "automatico", self.gmail, self.gemini, self.almacen, reloj=lambda: self.ahora, envios=servicio)

    def test_envia_con_la_estructura(self) -> None:
        self.extractor = self._nuevo()
        self.activar()
        self.encender_envio()
        self.correo()
        self.extractor.ejecutar_ciclo()
        self.assertEqual(self.envio()["estado"], "enviado")
        self.assertEqual(json.loads(self.cliente.peticiones[0].cuerpo), {"Id": "m1__1", "Origen": "Nexora"})
        intento = self.documento()["envios"][-1]
        self.assertEqual((intento["conector"]["nombre"], intento["version_cuerpo"], intento["automatico"]), ("ERP", 3, True))

    def test_falta_un_obligatorio_queda_en_requiere_revision(self) -> None:
        self.estructura = {"propiedades": [valor("a", "RFC", "campo-que-no-viene", obligatorio=True)]}
        self.extractor = self._nuevo()
        self.activar()
        self.encender_envio()
        self.correo()
        self.extractor.ejecutar_ciclo()
        envio = self.envio()
        self.assertEqual(envio["estado"], "requiere_revision")
        self.assertIn("Faltan datos obligatorios", envio["motivos"][0])
        self.assertEqual(self.cliente.peticiones, [])
        self.assertEqual(self.documento()["envios"], [])
        self.assertEqual(self.documento()["envio_automatico"]["estado"], "requiere_revision")
        # Se detecta antes de marcarlo como revisado: sigue como borrador.
        self.assertEqual(self.documento()["estado"], "borrador")



class EnviosEnLaBase(unittest.TestCase):
    def test_la_tabla_envios_guarda_la_peticion_y_la_respuesta(self) -> None:
        from backend.app.repos.db import EnviosDb, _accion

        intento = {"accion": "enviar", "resultado": "exito", "http_status": 200, "respuesta": '{"ok": true}', "cuerpo": "<Poliza/>", "origen": "manual",
                   "conector": {"id": "c1", "nombre": "Portal", "formato": "xml"}, "version_cuerpo": 2,
                   "peticion": {"metodo": "PUT", "url": "https://p/api", "headers": {"Authorization": "••••••"}, "cuerpo": "<Poliza/>"}}
        columnas = EnviosDb.columnas(intento)
        self.assertEqual(columnas["respuesta"], '{"ok": true}')
        self.assertEqual(columnas["codigo_http"], 200)
        self.assertEqual(columnas["datos_enviados"]["peticion"]["metodo"], "PUT")
        self.assertEqual(columnas["datos_enviados"]["peticion"]["headers"], {"Authorization": "••••••"})
        self.assertEqual(columnas["datos_enviados"]["conector"]["nombre"], "Portal")
        self.assertEqual(_accion(columnas["datos_enviados"]), "enviar")
        self.assertEqual(_accion(EnviosDb.columnas({**intento, "accion": "eliminar"})["datos_enviados"]), "eliminar")
        # Los intentos de antes (sin conector) se guardan como siempre.
        self.assertEqual(EnviosDb.columnas({"cuerpo": '{"data": "{}"}', "resultado": "exito"})["datos_enviados"], {"data": "{}"})


if __name__ == "__main__":
    unittest.main()
