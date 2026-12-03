"""«Eliminar de SaveData» con un servicio que no responde, que responde 404 o que responde éxito.

Siempre contra servidores simulados en 127.0.0.1 (o un nombre que nunca se resuelve): nunca contra servicios reales.
"""

from __future__ import annotations

import socket
import threading
import time
from typing import Any
from unittest.mock import patch

from backend.app import savedata
from backend.app.conectores import ejecutar
from backend.tests.test_envio_conectores import BaseApi


class ServidorMudo:
    """Acepta la conexión, lee la petición y nunca responde (hasta cerrar)."""

    def __init__(self) -> None:
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(8)
        self.url = f"http://127.0.0.1:{self.socket.getsockname()[1]}/savedata"
        self.recibidas = 0
        self.cerrado = threading.Event()
        self.conexiones: list[socket.socket] = []
        threading.Thread(target=self._aceptar, daemon=True).start()

    def _aceptar(self) -> None:
        while not self.cerrado.is_set():
            try:
                conexion, _ = self.socket.accept()
            except OSError:
                return
            self.conexiones.append(conexion)
            try:
                if conexion.recv(65536):
                    self.recibidas += 1
            except OSError:
                pass

    def cerrar(self) -> None:
        self.cerrado.set()
        for conexion in self.conexiones:
            conexion.close()
        self.socket.close()


class EliminarServicio(BaseApi):
    def setUp(self) -> None:
        super().setUp()
        # SaveData (conector predeterminado, valida "code") con un envío exitoso: hay algo que eliminar.
        self.servidor.cuerpo = b'{"code": 200, "message": "Exito"}'
        self.assertEqual(self.enviar().status_code, 200)
        self.assertEqual(self.documento()["estado"], "enviado")

    def eliminar(self) -> Any:
        return self.api.post("/api/extracciones/m1/1/eliminar", json={"confirmar": True})

    def sigue_igual(self, resultado: str) -> dict[str, Any]:
        """El intento fallido queda en el historial y el documento no cambia de estado ni queda como eliminado."""
        documento = self.documento()
        self.assertEqual(documento["estado"], "enviado")
        self.assertNotIn("eliminado_en", documento)
        self.assertEqual(savedata.estado_en_savedata(documento), "presente")
        intento = documento["envios"][-1]
        self.assertEqual((intento["accion"], intento["resultado"]), ("eliminar", resultado))
        vista = self.api.post("/api/extracciones/m1/1/enviar/vista-previa", json={"sucursal": 1, "articulo": "-"}).json()
        self.assertTrue(vista["puede_eliminar"])
        self.assertFalse(vista["borrado_en_savedata"] or vista["eliminado_de_savedata"])
        return intento

    def test_no_se_resuelve_el_nombre_del_servidor_corta_a_los_10_s(self) -> None:
        original = socket.getaddrinfo

        def dns_lento(host: Any, *args: Any, **kwargs: Any) -> Any:
            if host == "servicio-lento.test":
                time.sleep(30)
            return original(host, *args, **kwargs)

        with patch.object(self.conectores, "savedata_url", lambda: "http://servicio-lento.test/savedata"), patch.object(self.envios, "cliente_conector", ejecutar), \
                patch("socket.getaddrinfo", dns_lento), patch.object(savedata, "ELIMINAR_TIMEOUT_SEGUNDOS", 1.0):
            inicio = time.monotonic()
            respuesta = self.eliminar()
            duracion = time.monotonic() - inicio
        self.assertLess(duracion, 5)
        self.assertEqual(respuesta.status_code, 502)
        self.assertEqual(respuesta.json()["detail"]["message"], "No se pudo conectar con el servicio. No se eliminó nada.")
        self.assertEqual(self.sigue_igual("error")["error"], "No se pudo conectar con el servicio. No se eliminó nada.")

    def test_limite_predeterminado_es_10_s(self) -> None:
        self.assertEqual(savedata.ELIMINAR_TIMEOUT_SEGUNDOS, 10)

    def test_conexion_rechazada_no_elimina_nada(self) -> None:
        with patch.object(self.conectores, "savedata_url", lambda: "http://127.0.0.1:9/savedata"):
            respuesta = self.eliminar()
        self.assertEqual(respuesta.status_code, 502)
        self.assertEqual(respuesta.json()["detail"]["message"], "No se pudo conectar con el servicio. No se eliminó nada.")
        self.sigue_igual("error")

    def test_servidor_que_no_responde_queda_incierto_sin_marcar_eliminado(self) -> None:
        mudo = ServidorMudo()
        self.addCleanup(mudo.cerrar)
        with patch.object(self.conectores, "savedata_url", lambda: mudo.url), patch.object(savedata, "ELIMINAR_TIMEOUT_SEGUNDOS", 1.0):
            inicio = time.monotonic()
            respuesta = self.eliminar()
            self.assertLess(time.monotonic() - inicio, 5)
        self.assertEqual(respuesta.status_code, 502)
        detalle = respuesta.json()["detail"]
        # La conexión se abrió y el cuerpo salió: no se puede afirmar que no se eliminó nada.
        self.assertEqual(detalle["code"], "savedata_incierto")
        self.assertIn("no se sabe si elimino", detalle["message"])
        self.sigue_igual("incierto")

    def test_dos_clics_mandan_una_sola_peticion(self) -> None:
        mudo = ServidorMudo()
        self.addCleanup(mudo.cerrar)
        respuestas: list[Any] = []
        with patch.object(self.conectores, "savedata_url", lambda: mudo.url), patch.object(savedata, "ELIMINAR_TIMEOUT_SEGUNDOS", 2.0):
            primera = threading.Thread(target=lambda: respuestas.append(self.eliminar()))
            primera.start()
            limite = time.monotonic() + 3
            while mudo.recibidas == 0 and time.monotonic() < limite:
                time.sleep(0.02)
            segunda = self.eliminar()
            primera.join(10)
        self.assertEqual((segunda.status_code, segunda.json()["detail"]["code"]), (409, "envio_en_curso"))
        self.assertEqual(mudo.recibidas, 1)
        self.assertEqual(len([item for item in self.documento()["envios"] if item.get("accion") == "eliminar"]), 1)
        self.assertEqual(respuestas[0].status_code, 502)

    def test_http_404_es_un_error_y_no_borra(self) -> None:
        self.servidor.status = 404
        self.servidor.cuerpo = b'{"code": 404, "message": "Not Found"}'
        respuesta = self.eliminar()
        self.assertEqual(respuesta.status_code, 502)
        self.assertIn("HTTP 404", respuesta.json()["detail"]["message"])
        self.assertEqual(self.sigue_igual("error")["http_status"], 404)

    def test_http_200_con_code_404_ya_no_existia_cuenta_como_eliminado(self) -> None:
        self.servidor.cuerpo = b'{"code": 404, "message": "No existe"}'
        respuesta = self.eliminar()
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        documento = self.documento()
        self.assertEqual((documento["estado"], savedata.estado_en_savedata(documento)), ("revisado", "eliminado"))

    def test_exito_elimina(self) -> None:
        respuesta = self.eliminar()
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        recibido = self.servidor.recibidos[-1]
        self.assertEqual(recibido["metodo"], "POST")
        documento = self.documento()
        self.assertEqual((documento["estado"], savedata.estado_en_savedata(documento)), ("revisado", "eliminado"))
        self.assertEqual(documento["envios"][-1]["resultado"], "exito")
