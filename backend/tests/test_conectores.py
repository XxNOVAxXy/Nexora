"""Fase C1: conectores (Configuración → Conectores). Siempre contra un servidor simulado en 127.0.0.1."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.conectores import (
    CONECTOR_SAVEDATA_ID,
    AlmacenConectores,
    ConectorInvalido,
    ConectorRequest,
    a_xml,
    armar_peticion,
    cuerpo_final,
    ejecutar,
    interpretar,
    probar,
)
from backend.app.db import crear_motor, fabrica_sesiones
from backend.app.repos.conectores import ConectoresDb, ConectoresJson
from backend.app.seguridad import Cifrador

LLAVE = Fernet.generate_key().decode()


def cliente_solo_local(peticion, **kwargs):
    if urlparse(peticion.url).hostname != "127.0.0.1":
        raise AssertionError(f"Prueba intento contactar un host no local: {peticion.url}")
    return ejecutar(peticion, **kwargs)


class Servidor:
    def __init__(self) -> None:
        self.status = 200
        self.cuerpo = json.dumps({"code": 200, "message": "Exito"}).encode()
        self.recibidos: list[dict[str, Any]] = []
        servidor = self

        class Handler(BaseHTTPRequestHandler):
            def _atender(self) -> None:
                largo = int(self.headers.get("Content-Length") or "0")
                datos = self.rfile.read(largo) if largo else b""
                servidor.recibidos.append({"metodo": self.command, "ruta": self.path, "cuerpo": datos.decode(), "headers": dict(self.headers)})
                self.send_response(servidor.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(servidor.cuerpo)))
                self.end_headers()
                self.wfile.write(servidor.cuerpo)

            do_GET = do_POST = do_PUT = _atender  # noqa: N815

            def log_message(self, *args: Any) -> None:
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}/api"
        self.hilo = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.hilo.start()

    def cerrar(self) -> None:
        self.http.shutdown()
        self.http.server_close()


class BaseConectores(unittest.TestCase):
    def setUp(self) -> None:
        self.temporal = tempfile.TemporaryDirectory()
        self.ruta = Path(self.temporal.name) / "conectores.json"
        self.url_env = "http://127.0.0.1:9/savedata"
        self.llave = LLAVE
        self.almacen = AlmacenConectores(ConectoresJson(self.ruta), lambda: Cifrador(self.llave), lambda: self.url_env)
        self.servidor = Servidor()

    def tearDown(self) -> None:
        self.servidor.cerrar()
        self.temporal.cleanup()


class AlmacenTest(BaseConectores):
    def test_crea_savedata_con_la_configuracion_de_siempre(self) -> None:
        lista = self.almacen.listar()
        self.assertEqual(len(lista), 1)
        savedata = lista[0]
        self.assertEqual(savedata["id"], CONECTOR_SAVEDATA_ID)
        self.assertEqual((savedata["nombre"], savedata["metodo"], savedata["formato"]), ("SaveData", "POST", "json"))
        self.assertTrue(savedata["envolver"])
        self.assertEqual(savedata["campo_envoltura"], "data")
        self.assertTrue(savedata["validar_code"])
        self.assertTrue(savedata["usa_savedata_url"])
        self.assertEqual(savedata["url_efectiva"], self.url_env)
        # La URL se lee del entorno en cada uso.
        self.url_env = "http://127.0.0.1:9/otra"
        self.assertEqual(self.almacen.listar()[0]["url_efectiva"], "http://127.0.0.1:9/otra")
        self.url_env = ""
        self.assertFalse(self.almacen.listar()[0]["configurado"])

    def test_savedata_eliminado_no_vuelve(self) -> None:
        self.almacen.cambiar_activo(CONECTOR_SAVEDATA_ID, False)
        self.almacen.eliminar(CONECTOR_SAVEDATA_ID)
        self.assertEqual(AlmacenConectores(ConectoresJson(self.ruta), lambda: Cifrador(self.llave)).listar(), [])

    def test_header_sensible_cifrado_y_oculto(self) -> None:
        creado = self.almacen.guardar(ConectorRequest(nombre="Mi API", url=self.servidor.url, headers=[
            {"clave": "Authorization", "valor": "Bearer secreto-123", "sensible": True}, {"clave": "X-Cliente", "valor": "nexora"}]))
        self.assertNotIn("secreto-123", self.ruta.read_text(encoding="utf-8"))
        self.assertNotIn("secreto-123", json.dumps(self.almacen.listar()))
        sensible = creado["headers"][0]
        self.assertEqual((sensible["valor"], sensible["tiene_valor"], sensible["sensible"]), (None, True, True))
        self.assertEqual(creado["headers"][1]["valor"], "nexora")
        # Editar sin escribir el valor sensible lo conserva.
        editado = self.almacen.guardar(ConectorRequest(nombre="Mi API", url=self.servidor.url, headers=[{"clave": "Authorization", "valor": "", "sensible": True}]), creado["id"])
        self.assertTrue(editado["headers"][0]["tiene_valor"])
        guardado = self.almacen.obtener(creado["id"])
        self.assertEqual(self.almacen.headers_descifrados(guardado)[0]["valor"], "Bearer secreto-123")

    def test_header_sensible_nuevo_sin_valor(self) -> None:
        with self.assertRaises(ConectorInvalido):
            self.almacen.guardar(ConectorRequest(nombre="X", url=self.servidor.url, headers=[{"clave": "Token", "valor": "", "sensible": True}]))

    def test_validaciones(self) -> None:
        for datos in ({"nombre": "A", "url": "ftp://x"}, {"nombre": "A", "url": ""}, {"nombre": " ", "url": "http://x"},
                      {"nombre": "A", "url": "http://x", "headers": [{"clave": "Mal header", "valor": "1"}]},
                      {"nombre": "A", "url": "http://x", "headers": [{"clave": "Content-Length", "valor": "1"}]},
                      {"nombre": "A", "url": "http://x", "headers": [{"clave": "X", "valor": "1"}, {"clave": "x", "valor": "2"}]},
                      {"nombre": "A", "url": "http://x", "metodo": "DELETE"}):
            with self.subTest(datos=datos), self.assertRaises(ValueError):
                ConectorRequest(**datos)
        self.almacen.guardar(ConectorRequest(nombre="Uno", url="http://x"))
        with self.assertRaises(ConectorInvalido):
            self.almacen.guardar(ConectorRequest(nombre="uno", url="http://y"))
        # Solo SaveData puede tomar la URL de SAVEDATA_URL.
        with self.assertRaises(ConectorInvalido):
            self.almacen.guardar(ConectorRequest(nombre="Dos", usa_savedata_url=True))

    def test_eliminar_solo_inactivo_y_sin_uso(self) -> None:
        creado = self.almacen.guardar(ConectorRequest(nombre="Uno", url="http://x"))
        with self.assertRaises(ConectorInvalido):
            self.almacen.eliminar(creado["id"])
        self.almacen.cambiar_activo(creado["id"], False)
        with self.assertRaises(ConectorInvalido):
            self.almacen.eliminar(creado["id"], en_uso=lambda _id: ["Pólizas (A)"])
        self.almacen.eliminar(creado["id"])
        self.assertIsNone(self.almacen.obtener(creado["id"]))


class CuerpoTest(unittest.TestCase):
    def test_json_envuelto_como_savedata(self) -> None:
        texto = cuerpo_final({"Id": "1", "Ñ": "á"}, {"formato": "json", "envolver": True, "campo_envoltura": "data"})
        self.assertEqual(json.loads(json.loads(texto)["data"]), {"Id": "1", "Ñ": "á"})

    def test_xml(self) -> None:
        xml = a_xml({"Nombre": "A & B", "Tipo": ["Activo", "Baja"], "Vacio": None, "Datos": {"RFC": "XAXX"}})
        self.assertIn("<Nombre>A &amp; B</Nombre>", xml)
        self.assertEqual(xml.count("<Tipo>"), 2)
        self.assertIn("<Vacio/>", xml)
        self.assertIn("<RFC>XAXX</RFC>", xml)
        envuelto = cuerpo_final({"A": 1}, {"formato": "xml", "envolver": True, "campo_envoltura": "data"})
        self.assertIn("<data>&lt;?xml", envuelto)

    def test_get_pasa_el_cuerpo_a_la_url(self) -> None:
        conector = {"metodo": "GET", "formato": "json", "envolver": False}
        peticion = armar_peticion(conector, "http://h/api?x=1", json.dumps({"A": "1", "B": [1]}), [])
        self.assertIsNone(peticion.cuerpo)
        self.assertEqual(parse_qs(urlparse(peticion.url).query), {"x": ["1"], "A": ["1"], "B": ["[1]"]})
        self.assertNotIn("Content-Type", peticion.headers)

    def test_headers_configurados_mandan(self) -> None:
        peticion = armar_peticion({"metodo": "POST", "formato": "json"}, "http://h", "{}", [{"clave": "content-type", "valor": "text/plain"}, {"clave": "Token", "valor": "s", "sensible": True}])
        self.assertEqual(peticion.headers["content-type"], "text/plain")
        self.assertNotIn("Content-Type", peticion.headers)
        self.assertEqual(peticion.publica()["headers"]["Token"], "••••••")

    def test_interpretar(self) -> None:
        con_code = {"validar_code": True}
        self.assertEqual(interpretar("S", con_code, 200, '{"code": 200}').resultado, "exito")
        self.assertEqual(interpretar("S", con_code, 200, '{"code": 500}').resultado, "error")
        self.assertEqual(interpretar("S", con_code, 200, '{"code": 404}').resultado, "no_existe")
        self.assertEqual(interpretar("S", con_code, 200, "ok").resultado, "error")
        self.assertEqual(interpretar("S", {}, 201, "ok").resultado, "exito")
        self.assertEqual(interpretar("S", {}, 500, "{}").resultado, "error")


class ApiTest(BaseConectores):
    def setUp(self) -> None:
        super().setUp()
        self.anterior = main.conectores
        main.conectores = self.almacen
        self.cliente = TestClient(main.app)

    def tearDown(self) -> None:
        main.conectores = self.anterior
        super().tearDown()

    def _probar(self, **datos: Any) -> Any:
        # El endpoint usa el cliente predeterminado de probar(): se cambia por el candado de solo 127.0.0.1.
        with patch.object(probar, "__defaults__", (cliente_solo_local, 5)):
            return self.cliente.post("/api/conectores/probar", json=datos)

    def test_crud(self) -> None:
        self.assertEqual([item["nombre"] for item in self.cliente.get("/api/conectores").json()["conectores"]], ["SaveData"])
        respuesta = self.cliente.post("/api/conectores", json={"nombre": "Otro", "url": self.servidor.url, "metodo": "PUT", "formato": "xml",
                                                               "headers": [{"clave": "Authorization", "valor": "Bearer x", "sensible": True}]})
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        creado = respuesta.json()["conector"]
        self.assertIsNone(creado["headers"][0]["valor"])
        self.assertEqual(self.cliente.put(f"/api/conectores/{creado['id']}", json={"nombre": "Otro 2", "url": self.servidor.url}).json()["conector"]["nombre"], "Otro 2")
        self.assertEqual(self.cliente.delete(f"/api/conectores/{creado['id']}").status_code, 409)
        self.assertFalse(self.cliente.put(f"/api/conectores/{creado['id']}/activo", json={"activo": False}).json()["conector"]["activo"])
        self.assertEqual(self.cliente.delete(f"/api/conectores/{creado['id']}").status_code, 200)
        self.assertEqual(self.cliente.put("/api/conectores/nada", json={"nombre": "X", "url": "http://x"}).status_code, 404)
        self.assertEqual(self.cliente.post("/api/conectores", json={"nombre": "X", "url": "nada"}).status_code, 422)

    def test_sin_llave_no_guarda_headers_sensibles(self) -> None:
        self.llave = ""
        respuesta = self.cliente.post("/api/conectores", json={"nombre": "X", "url": "http://x", "headers": [{"clave": "Token", "valor": "s", "sensible": True}]})
        self.assertEqual(respuesta.status_code, 503)
        self.assertEqual(respuesta.json()["detail"]["code"], "sin_llave")
        # Sin headers sensibles, la llave no hace falta.
        self.assertEqual(self.cliente.post("/api/conectores", json={"nombre": "X", "url": "http://x"}).status_code, 200)

    def test_probar_savedata_manda_json_en_data(self) -> None:
        self.url_env = self.servidor.url
        respuesta = self._probar(conector_id=CONECTOR_SAVEDATA_ID, conector={"nombre": "SaveData", "usa_savedata_url": True, "envolver": True, "validar_code": True})
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        datos = respuesta.json()
        self.assertEqual(datos["resultado"], "exito")
        self.assertEqual(datos["http_status"], 200)
        recibido = self.servidor.recibidos[-1]
        self.assertEqual(recibido["metodo"], "POST")
        self.assertEqual(json.loads(json.loads(recibido["cuerpo"])["data"])["Id"], "prueba-conector")
        self.assertEqual(recibido["headers"]["Content-Type"], "application/json")
        self.assertEqual(datos["peticion"]["cuerpo"], recibido["cuerpo"])

    def test_probar_usa_header_sensible_guardado_y_lo_oculta(self) -> None:
        creado = self.cliente.post("/api/conectores", json={"nombre": "API", "url": self.servidor.url, "headers": [{"clave": "Authorization", "valor": "Bearer abc", "sensible": True}]}).json()["conector"]
        respuesta = self._probar(conector_id=creado["id"], conector={"nombre": "API", "url": self.servidor.url, "metodo": "PUT", "formato": "xml",
                                                                    "headers": [{"clave": "Authorization", "valor": "", "sensible": True}]},
                                 cuerpo="")
        datos = respuesta.json()
        recibido = self.servidor.recibidos[-1]
        self.assertEqual(recibido["metodo"], "PUT")
        self.assertEqual(recibido["headers"]["Authorization"], "Bearer abc")
        self.assertIn("<Id>prueba-conector</Id>", recibido["cuerpo"])
        self.assertEqual(datos["peticion"]["headers"]["Authorization"], "••••••")
        self.assertNotIn("Bearer abc", respuesta.text)

    def test_probar_get_y_error_http(self) -> None:
        self.servidor.status = 500
        self.servidor.cuerpo = b'{"error": "falla"}'
        datos = self._probar(conector={"nombre": "API", "url": self.servidor.url, "metodo": "GET"}, cuerpo='{"Poliza": "P-1"}').json()
        self.assertEqual(datos["resultado"], "error")
        self.assertEqual(datos["http_status"], 500)
        self.assertEqual(datos["respuesta"], '{"error": "falla"}')
        recibido = self.servidor.recibidos[-1]
        self.assertEqual(recibido["metodo"], "GET")
        self.assertEqual(parse_qs(urlparse(recibido["ruta"]).query), {"Poliza": ["P-1"]})

    def test_probar_cuerpo_invalido_y_sin_url(self) -> None:
        self.assertEqual(self._probar(conector={"nombre": "API", "url": self.servidor.url}, cuerpo="{no").status_code, 422)
        self.url_env = ""
        self.assertEqual(self._probar(conector_id=CONECTOR_SAVEDATA_ID, conector={"nombre": "SaveData", "usa_savedata_url": True}).json()["detail"]["code"], "sin_url")

    def test_sin_conexion_es_error(self) -> None:
        datos = self._probar(conector={"nombre": "API", "url": "http://127.0.0.1:9/nada"}).json()
        self.assertEqual(datos["resultado"], "error")
        self.assertIn("No se pudo conectar con API", datos["mensaje"])


    def test_probar_sin_respuesta_corta_a_tiempo_con_mensaje_claro(self) -> None:
        """Servidor que acepta la conexión y nunca contesta: no se cuelga la pantalla, se corta al límite."""
        import socket
        import time

        escucha = socket.socket()
        escucha.bind(("127.0.0.1", 0))
        escucha.listen(1)
        self.addCleanup(escucha.close)
        url = f"http://127.0.0.1:{escucha.getsockname()[1]}/lento"
        inicio = time.monotonic()
        with patch.object(probar, "__defaults__", (cliente_solo_local, 0.5)):
            datos = self.cliente.post("/api/conectores/probar", json={"conector": {"nombre": "API", "url": url}}).json()
        self.assertLess(time.monotonic() - inicio, 3)
        self.assertEqual(datos["resultado"], "error")
        self.assertEqual(datos["mensaje"], "No se pudo conectar con el servicio (sin respuesta en 0.5 s). Revisa la URL y la red.")

    def test_probar_tope_total_aunque_el_cliente_no_termine(self) -> None:
        """Aunque el socket no venza (DNS colgado, respuesta a goteo), la prueba deja de esperar al límite."""
        import time

        liberar = threading.Event()
        self.addCleanup(liberar.set)

        def cliente_colgado(peticion, **kwargs):
            liberar.wait(10)
            raise AssertionError("no debió esperarse")

        inicio = time.monotonic()
        with patch.object(probar, "__defaults__", (cliente_colgado, 0.3)):
            datos = self.cliente.post("/api/conectores/probar", json={"conector": {"nombre": "API", "url": self.servidor.url}}).json()
        self.assertLess(time.monotonic() - inicio, 3)
        self.assertEqual((datos["resultado"], datos["http_status"]), ("error", None))
        self.assertIn("sin respuesta en 0.3 s", datos["mensaje"])

    def test_probar_espera_8_segundos_por_omision(self) -> None:
        from backend.app.conectores import PRUEBA_TIMEOUT_SEGUNDOS, mensaje_sin_respuesta

        self.assertEqual(PRUEBA_TIMEOUT_SEGUNDOS, 8)
        self.assertEqual(probar.__defaults__[1], 8)
        self.assertEqual(mensaje_sin_respuesta(), "No se pudo conectar con el servicio (sin respuesta en 8 s). Revisa la URL y la red.")

class BaseDeDatosTest(unittest.TestCase):
    """Modo db (SQLite en memoria con la migración aplicada): lo mismo que en JSON, y la importación de conectores.json."""

    def setUp(self) -> None:
        from alembic import command
        from alembic.config import Config

        self.temporal = tempfile.TemporaryDirectory()
        self.json = Path(self.temporal.name) / "conectores.json"
        self.motor = crear_motor("sqlite://")
        with self.motor.begin() as conexion:
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            config.attributes["connection"] = conexion
            command.upgrade(config, "head")
        self.repo = ConectoresDb(fabrica_sesiones(self.motor), self.json)
        self.almacen = AlmacenConectores(self.repo, lambda: Cifrador(LLAVE), lambda: "http://127.0.0.1:9/env")

    def tearDown(self) -> None:
        self.motor.dispose()
        self.temporal.cleanup()

    def test_la_migracion_crea_savedata(self) -> None:
        lista = self.almacen.listar()
        self.assertEqual([(c["id"], c["nombre"], c["metodo"], c["envolver"], c["campo_envoltura"], c["validar_code"], c["usa_savedata_url"], c["predeterminado"]) for c in lista],
                         [(CONECTOR_SAVEDATA_ID, "SaveData", "POST", True, "data", True, True, True)])
        self.assertEqual(lista[0]["url_efectiva"], "http://127.0.0.1:9/env")
        self.assertEqual(lista[0]["headers"], [])
        self.assertNotIn("_fila", lista[0])

    def test_crud_y_header_cifrado_en_la_tabla(self) -> None:
        creado = self.almacen.guardar(ConectorRequest(nombre="ERP", url="https://erp/api", metodo="PUT", formato="xml",
                                                      headers=[{"clave": "Authorization", "valor": "Bearer secreto", "sensible": True}]))
        with self.motor.connect() as conexion:
            import sqlalchemy as sa

            crudo = conexion.execute(sa.text("SELECT headers, metodo, formato FROM nexora_conectores WHERE clave = :c"), {"c": creado["id"]}).one()
        self.assertNotIn("Bearer secreto", str(crudo[0]))
        self.assertEqual((crudo[1], crudo[2]), ("PUT", "xml"))
        editado = self.almacen.guardar(ConectorRequest(nombre="ERP", url="https://erp/v2", headers=[{"clave": "Authorization", "valor": "", "sensible": True}]), creado["id"])
        self.assertEqual(editado["url"], "https://erp/v2")
        self.assertEqual(self.almacen.headers_descifrados(self.almacen.obtener(creado["id"]))[0]["valor"], "Bearer secreto")
        with self.assertRaises(ConectorInvalido):
            self.almacen.guardar(ConectorRequest(nombre="erp", url="https://otro"))
        self.almacen.cambiar_activo(creado["id"], False)
        self.almacen.eliminar(creado["id"])
        self.assertEqual([c["nombre"] for c in self.almacen.listar()], ["SaveData"])

    def test_importa_conectores_json_una_sola_vez(self) -> None:
        cifrado = Cifrador(LLAVE).cifrar("Bearer viejo")
        self.json.write_text(json.dumps({"schema": 1, "sembrado": True, "conectores": [
            {"id": CONECTOR_SAVEDATA_ID, "nombre": "SaveData", "url": "https://savedata.propia/api", "usa_savedata_url": False, "metodo": "POST", "headers": [],
             "formato": "json", "envolver": True, "campo_envoltura": "data", "validar_code": True, "activo": True, "predeterminado": True},
            {"id": "conector-abc", "nombre": "Portal", "url": "https://portal/api", "metodo": "GET", "headers": [{"clave": "Token", "sensible": True, "valor_cifrado": cifrado}],
             "formato": "json", "envolver": False, "campo_envoltura": "data", "validar_code": False, "activo": False, "predeterminado": False}]}), encoding="utf-8")
        lista = self.almacen.listar()
        self.assertEqual([c["id"] for c in lista], [CONECTOR_SAVEDATA_ID, "conector-abc"])
        self.assertEqual(lista[0]["url_efectiva"], "https://savedata.propia/api")
        self.assertFalse(lista[1]["activo"])
        self.assertEqual(self.almacen.headers_descifrados(self.almacen.obtener("conector-abc"))[0]["valor"], "Bearer viejo")
        self.assertFalse(self.json.exists())
        self.assertTrue(self.json.with_name("conectores.json.importado").exists())
        # Otro arranque no duplica nada.
        otro = AlmacenConectores(ConectoresDb(fabrica_sesiones(self.motor), self.json), lambda: Cifrador(LLAVE))
        self.assertEqual(len(otro.listar()), 2)

    def test_sin_la_tabla_avisa_que_falta_la_migracion(self) -> None:
        motor = crear_motor("sqlite://")
        try:
            almacen = AlmacenConectores(ConectoresDb(fabrica_sesiones(motor)), lambda: Cifrador(LLAVE))
            with self.assertRaises(ConectorInvalido) as error:
                almacen.listar()
            self.assertEqual(error.exception.code, "falta_migracion")
            self.assertIn("0008", str(error.exception))
        finally:
            motor.dispose()


if __name__ == "__main__":
    unittest.main()
