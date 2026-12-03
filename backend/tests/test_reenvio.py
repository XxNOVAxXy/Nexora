"""Reenvío: repite la llamada guardada (conector general: POST / GET / PUT, JSON / XML), no un POST fijo de SaveData.

Siempre contra un servidor simulado en 127.0.0.1 o un cliente falso: nunca contra servicios reales.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.app.automatico import ExtractorAutomatico
from backend.app.conectores import ConectorRequest, RespuestaConector
from backend.app.savedata import Destino, ServicioEnvio
from backend.tests.test_cuerpos import ESTRUCTURA, valor
from backend.tests.test_envio_automatico import BaseEnvio
from backend.tests.test_envio_conectores import BaseApi

SECRETO = "Bearer secreto-1"
# La estructura de la prueba de conectores sin los campos que el documento no trae.
ESTRUCTURA_OK = {"propiedades": [p for p in ESTRUCTURA["propiedades"] if p["nombre"] not in {"RFC", "Coberturas"}]}


class Reenvio(BaseApi):
    def crear(self, metodo: str, formato: str, nombre: str = "Portal", **extra: Any) -> dict[str, Any]:
        conector = self.conectores.guardar(ConectorRequest(nombre=nombre, url=self.servidor.url + "/polizas", metodo=metodo, formato=formato,
                                                           headers=[{"clave": "Authorization", "valor": SECRETO, "sensible": True},
                                                                    {"clave": "X-App", "valor": "nexora"}], **extra))
        self.configurar(conector["id"], ESTRUCTURA_OK, raiz_xml="Poliza")
        return conector

    def editar(self, conector: dict[str, Any], **cambios: Any) -> None:
        datos = {"nombre": "Portal", "url": self.servidor.url + "/polizas", "metodo": conector["metodo"], "formato": conector["formato"],
                 "headers": [{"clave": "Authorization", "valor": None, "sensible": True}, {"clave": "X-App", "valor": "nexora"}], **cambios}
        self.conectores.guardar(ConectorRequest(**datos), conector["id"])

    def primer_envio_fallido(self) -> dict[str, Any]:
        self.servidor.status = 500
        self.assertEqual(self.enviar().status_code, 502)
        self.servidor.status = 200
        intento = self.documento()["envios"][-1]
        self.assertEqual(intento["resultado"], "error")
        return intento

    def reenviar(self, intento_id: str, **extra: Any) -> Any:
        return self.api.post("/api/extracciones/m1/1/reenviar", json={"intento_id": intento_id, "confirmar": True, **extra})

    def test_repite_la_llamada_con_post_put_y_get_en_json_y_xml(self) -> None:
        for metodo in ("POST", "PUT", "GET"):
            for formato in ("json", "xml"):
                with self.subTest(metodo=metodo, formato=formato):
                    self.guardar_documento()
                    self.servidor.recibidos.clear()
                    self.servidor.cuerpo = b'{"ok": true}'
                    self.crear(metodo, formato, nombre=f"Portal {metodo} {formato}")
                    intento = self.primer_envio_fallido()
                    primero = self.servidor.recibidos[-1]
                    self.assertEqual(primero["metodo"], metodo)

                    # Lo guardado: método, URL, formato, headers no sensibles y el cuerpo exacto; el sensible, nunca.
                    llamada = intento["llamada"]
                    self.assertEqual((llamada["metodo"], llamada["formato"]), (metodo, formato))
                    self.assertEqual(llamada["url"], f"http://127.0.0.1:{self.servidor.http.server_address[1]}{primero['ruta']}")
                    self.assertEqual(llamada["headers"]["X-App"], "nexora")
                    self.assertNotIn("Authorization", llamada["headers"])
                    self.assertEqual(llamada["headers_sensibles"], ["Authorization"])
                    self.assertEqual(llamada["cuerpo"], None if metodo == "GET" else primero["cuerpo"])
                    self.assertNotIn("secreto-1", json.dumps(self.documento()))

                    vista = self.api.get(f"/api/extracciones/m1/1/reenvio/{intento['id']}").json()
                    self.assertFalse(vista["conector_cambio"])
                    self.assertEqual((vista["llamada"]["metodo"], vista["llamada"]["headers"]["Authorization"]), (metodo, "••••••"))

                    respuesta = self.reenviar(intento["id"])
                    self.assertEqual(respuesta.status_code, 200, respuesta.text)
                    repetido = self.servidor.recibidos[-1]
                    self.assertEqual((repetido["metodo"], repetido["ruta"], repetido["cuerpo"]), (primero["metodo"], primero["ruta"], primero["cuerpo"]))
                    for header in ("Authorization", "X-App", "Content-Type", "Accept"):
                        self.assertEqual(repetido["headers"].get(header), primero["headers"].get(header), header)
                    documento = self.documento()
                    self.assertEqual(documento["estado"], "enviado")
                    nuevo = documento["envios"][-1]
                    self.assertEqual((nuevo["reenvio_de"], nuevo["modo_reenvio"], nuevo["resultado"]), (intento["id"], "tal_cual", "exito"))
                    self.assertNotIn("secreto-1", json.dumps(documento))

    def test_conector_modificado_avisa_y_deja_elegir(self) -> None:
        conector = self.crear("PUT", "json")
        intento = self.primer_envio_fallido()
        primero = self.servidor.recibidos[-1]
        # Después del primer envío cambian el método, la URL, el formato, un header y el secreto.
        self.editar(conector, metodo="POST", formato="xml", url=self.servidor.url + "/v2",
                    headers=[{"clave": "Authorization", "valor": "Bearer secreto-2", "sensible": True}, {"clave": "X-App", "valor": "nexora-2"}])

        vista = self.api.get(f"/api/extracciones/m1/1/reenvio/{intento['id']}").json()
        self.assertTrue(vista["conector_cambio"])
        self.assertEqual(vista["modo_predeterminado"], "tal_cual")
        cambios = " | ".join(vista["cambios"])
        for esperado in ("Método: PUT → POST", "Formato: JSON → XML", "URL:", "Header X-App: cambió"):
            self.assertIn(esperado, cambios)
        self.assertEqual((vista["llamada"]["metodo"], vista["regenerada"]["metodo"]), ("PUT", "POST"))

        # Por defecto: tal como fue creada (el secreto, el actual del conector).
        self.assertEqual(self.reenviar(intento["id"]).status_code, 200)
        repetido = self.servidor.recibidos[-1]
        self.assertEqual((repetido["metodo"], repetido["ruta"], repetido["cuerpo"]), ("PUT", "/api/polizas", primero["cuerpo"]))
        self.assertEqual((repetido["headers"]["X-App"], repetido["headers"]["Authorization"]), ("nexora", "Bearer secreto-2"))
        self.assertTrue(repetido["headers"]["Content-Type"].startswith("application/json"))

        # Regenerar: los mismos datos con la configuración actual.
        self.assertEqual(self.reenviar(intento["id"], modo="regenerar").status_code, 200)
        regenerado = self.servidor.recibidos[-1]
        self.assertEqual((regenerado["metodo"], regenerado["ruta"], regenerado["headers"]["X-App"]), ("POST", "/api/v2", "nexora-2"))
        self.assertTrue(regenerado["headers"]["Content-Type"].startswith("application/xml"))
        self.assertIn("<Poliza>P-100</Poliza>", regenerado["cuerpo"])
        ultimo = self.documento()["envios"][-1]
        self.assertEqual((ultimo["modo_reenvio"], ultimo["llamada"]["metodo"]), ("regenerar", "POST"))
        self.assertTrue(ultimo["conector_cambio"])

    def test_code_solo_se_valida_si_el_conector_lo_tiene_activado(self) -> None:
        conector = self.crear("POST", "json", validar_code=True)
        self.servidor.cuerpo = b'{"code": 500, "message": "rechazado"}'
        self.assertEqual(self.enviar().status_code, 502)
        intento = self.documento()["envios"][-1]
        # Tal cual: se valida como cuando se creó la llamada.
        self.editar(conector, validar_code=False)
        self.assertEqual(self.reenviar(intento["id"]).status_code, 502)
        self.assertIn("code=500", self.documento()["envios"][-1]["error"])
        # Con la configuración actual (sin validar "code"), HTTP 200 es éxito aunque traiga code 500.
        self.assertEqual(self.reenviar(intento["id"], modo="regenerar").status_code, 200)
        self.assertEqual(self.documento()["estado"], "enviado")

    def test_sin_el_header_sensible_no_se_repite_tal_cual(self) -> None:
        conector = self.crear("POST", "json")
        intento = self.primer_envio_fallido()
        enviados = len(self.servidor.recibidos)
        self.editar(conector, headers=[{"clave": "X-App", "valor": "nexora"}])
        vista = self.api.get(f"/api/extracciones/m1/1/reenvio/{intento['id']}").json()
        self.assertIsNone(vista["llamada"])
        self.assertIn("Authorization", vista["motivo_tal_cual"])
        respuesta = self.reenviar(intento["id"])
        self.assertEqual((respuesta.status_code, respuesta.json()["detail"]["code"]), (409, "header_sensible_faltante"))
        self.assertEqual(len(self.servidor.recibidos), enviados)
        self.assertEqual(self.reenviar(intento["id"], modo="regenerar").status_code, 200)

    def test_pide_confirmar_y_no_reenvia_eliminaciones(self) -> None:
        self.crear("POST", "json")
        intento = self.primer_envio_fallido()
        enviados = len(self.servidor.recibidos)
        respuesta = self.api.post("/api/extracciones/m1/1/reenviar", json={"intento_id": intento["id"]})
        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(self.reenviar("no-existe").status_code, 404)
        self.assertEqual(len(self.servidor.recibidos), enviados)

    def test_conector_desactivado_no_reenvia(self) -> None:
        conector = self.crear("POST", "json")
        intento = self.primer_envio_fallido()
        enviados = len(self.servidor.recibidos)
        self.conectores.cambiar_activo(conector["id"], False)
        respuesta = self.reenviar(intento["id"])
        self.assertEqual(respuesta.status_code, 503)
        self.assertIn("desactivado", respuesta.json()["detail"]["message"])
        self.assertEqual(len(self.servidor.recibidos), enviados)

    def test_intento_anterior_sin_registro_de_llamada_se_reconstruye(self) -> None:
        self.crear("PUT", "xml")
        intento = self.primer_envio_fallido()
        primero = self.servidor.recibidos[-1]
        # Un intento guardado antes de este cambio: solo tenía la petición pública (sensibles ocultos).
        documento = self.documento()
        documento["envios"][-1].pop("llamada")
        self.guardar_documento(envios=documento["envios"])
        self.assertEqual(self.reenviar(intento["id"]).status_code, 200)
        repetido = self.servidor.recibidos[-1]
        self.assertEqual((repetido["metodo"], repetido["cuerpo"], repetido["headers"]["Authorization"]), ("PUT", primero["cuerpo"], SECRETO))


class ClienteQueFallaUnaVez:
    def __init__(self) -> None:
        self.peticiones: list[Any] = []

    def __call__(self, peticion: Any, **_kwargs: Any) -> RespuestaConector:
        self.peticiones.append(peticion)
        if len(self.peticiones) == 1:
            return RespuestaConector("error", None, "", "No se pudo conectar con ERP; no se envió nada.", no_conecto=True)
        return RespuestaConector("exito", 200, '{"ok": true}', "ERP respondio HTTP 200.")


class ReintentoAutomatico(BaseEnvio):
    """El reintento automático repite la llamada del intento anterior, aunque el conector haya cambiado."""

    def _nuevo(self) -> ExtractorAutomatico:
        self.cliente = ClienteQueFallaUnaVez()
        self.conector = {"id": "conector-erp", "nombre": "ERP", "metodo": "PUT", "formato": "xml", "envolver": False, "activo": True,
                         "headers": [{"clave": "Token", "sensible": True}]}
        self.headers = [{"clave": "Token", "valor": "t-1", "sensible": True}]
        self.url_erp = "http://erp.local/api"
        estructura = {"propiedades": [valor("a", "Id", tipo="sistema", dato="id_documento", obligatorio=True)]}

        def destino(*_args: Any) -> Destino:
            return Destino(self.conector, self.url_erp, self.headers, estructura, "Documento", 1, None, {"contable": True, "codigo": "EC"})

        servicio = ServicioEnvio(self.almacen, lambda: "", cliente_conector=self.cliente, hay_destino=lambda: True, destino=destino,
                                 destino_por_conector=lambda _clave, _doc: destino())
        return ExtractorAutomatico(Path(self.tmp.name) / "automatico", self.gmail, self.gemini, self.almacen, reloj=lambda: self.ahora, envios=servicio)

    def test_reintento_repite_la_llamada_tal_cual(self) -> None:
        self.extractor = self._nuevo()
        self.activar()
        self.encender_envio()
        self.correo()
        self.extractor.ejecutar_ciclo()
        self.assertEqual(self.envio()["estado"], "pendiente")
        primera = self.cliente.peticiones[0]
        # Entre ciclos cambian el conector y el secreto.
        self.conector = {**self.conector, "metodo": "POST", "formato": "json"}
        self.url_erp = "http://erp.local/otra"
        self.headers = [{"clave": "Token", "valor": "t-2", "sensible": True}]
        self.extractor.ejecutar_ciclo()
        self.assertEqual(self.envio()["estado"], "enviado")
        segunda = self.cliente.peticiones[1]
        self.assertEqual((segunda.metodo, segunda.url, segunda.cuerpo), (primera.metodo, primera.url, primera.cuerpo))
        self.assertEqual((segunda.headers["Token"], segunda.headers["Content-Type"]), ("t-2", primera.headers["Content-Type"]))
        envios = self.documento()["envios"]
        self.assertEqual((envios[-1]["reenvio_de"], envios[-1]["modo_reenvio"]), (envios[0]["id"], "tal_cual"))
        self.assertTrue(envios[-1]["conector_cambio"])
