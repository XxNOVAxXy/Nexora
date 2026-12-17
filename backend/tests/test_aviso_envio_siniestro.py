"""Aviso de siniestro (Fase 2): el envío usa la estructura y el conector del tipo de siniestro DEL DOCUMENTO.

Cubre: guardar y reabrir un aviso sin movimientos; un campo capturado a mano («Número de siniestro», sin vínculo) llega
a la propiedad de la estructura de su tipo de siniestro (id sc-…); la vista previa y el intento dicen el tipo de
siniestro y si la estructura y el conector son propios o el respaldo; «Sin clasificar» y un aviso sin tipo de siniestro
usan el respaldo; guardar con un tipo de siniestro que no existe da 422; las plantillas para el selector se leen sin
ser administrador; la extracción por reglas detecta el tipo de siniestro. El estado de cuenta no cambia.
Siempre contra un servidor simulado en 127.0.0.1; todos los datos son ficticios.
"""

from __future__ import annotations

import json
from typing import Any

from backend.app import main
from backend.app.acceso_http import PERMISOS
from backend.app.conectores import ConectorRequest
from backend.app.cuerpos import armar_cuerpo, llave_de
from backend.app.siniestros import CLAVE_SIN_CLASIFICAR, detectar_plantilla
from backend.tests.test_cuerpos_por_siniestro import EMAIL, GMM, Base, fijo, valor


class BaseAviso(Base):
    def setUp(self) -> None:
        super().setUp()
        # Como en main: el servicio de envío liga los campos del aviso con la plantilla de su tipo de siniestro.
        main.envios.campos_aviso = main._campos_aviso
        self.compartido = self.conector("SaveData siniestros", "/V3/Conector/Siniestro")
        self.cuerpos_compartido = self.api.put(self.ruta, json={"conector_id": self.compartido, "estructura": {"propiedades": [fijo("origen", "compartida")]}})
        self.gmm = self.conector("SaveData GMM", "/V3/Conector/GMM")
        ids = self.ids("sin-gmm")
        self.api.put(self.ruta, params={"siniestro": "sin-gmm"}, json={"conector_id": self.gmm, "estructura": {"propiedades": [
            valor("numero_siniestro", ids["Número de siniestro"]), valor("numero_poliza", ids["Póliza"])]}})

    def guardar(self, message_id: str, campos: list[dict[str, Any]], siniestro: dict[str, Any] | None) -> Any:
        tipo = {"tipo_id": self.aviso["id"], "codigo": "AS", "nombre": self.aviso["nombre"], "contable": False, "metodo": "manual",
                "requiere_revision": False, **({"siniestro": siniestro} if siniestro else {})}
        return self.api.put(f"/api/extracciones/{message_id}/cuerpo", json={"estado": "revisado", "transacciones": [], "campos_extra": campos, "tipo_documento": tipo})

    def vista(self, message_id: str) -> dict[str, Any]:
        respuesta = self.api.post(f"/api/extracciones/{message_id}/cuerpo/enviar/vista-previa", json={})
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        return respuesta.json()


def manual(nombre: str, valor_: str, id_: str) -> dict[str, Any]:
    """Un dato capturado a mano con «+ Campo»: id al azar, sin vínculo con la plantilla."""
    return {"id": id_, "nombre": nombre, "origen": "manual", "alcance": "documento", "valor": valor_}


GMM_ELEGIDO = {"id": "sin-gmm", "nombre": "GMM", "metodo": "manual", "regla": None, "version": 1}


class GuardarYReabrir(BaseAviso):
    def test_aviso_sin_movimientos_se_guarda_y_se_reabre(self) -> None:
        guardado = self.guardar("m-reabrir", [manual("Número de siniestro", "SIN-0001", "c-manual-1")], GMM_ELEGIDO)
        self.assertEqual(guardado.status_code, 200, guardado.text)
        leido = self.api.get("/api/extracciones/m-reabrir/cuerpo")
        self.assertEqual(leido.status_code, 200, leido.text)
        documento = leido.json()
        self.assertEqual((documento["transacciones"], documento["tipo_documento"]["siniestro"]["id"]), ([], "sin-gmm"))
        self.assertEqual(documento["campos_extra"][0]["valor"], "SIN-0001")

    def test_tipo_de_siniestro_que_no_existe_da_422(self) -> None:
        respuesta = self.guardar("m-malo", [], {"id": "sin-no-existe", "nombre": "Fantasma", "metodo": "manual"})
        self.assertEqual(respuesta.status_code, 422, respuesta.text)
        self.assertEqual(respuesta.json()["detail"]["code"], "siniestro_inexistente")


class EnvioConSuEstructura(BaseAviso):
    def test_campo_manual_llega_a_la_propiedad_de_su_tipo_de_siniestro(self) -> None:
        guardado = self.guardar("m-manual", [manual("Número de siniestro", "SIN-0001", "c-manual-1"), manual("Poliza", "POL-9", "c-manual-2")], GMM_ELEGIDO).json()
        vista = self.vista("m-manual")
        self.assertEqual(json.loads(vista["cuerpo"]), {"numero_siniestro": "SIN-0001", "numero_poliza": "POL-9"})
        self.assertEqual(vista["siniestro"], {"id": "sin-gmm", "nombre": "GMM"})
        self.assertEqual(vista["estructura"], {"estructura": "propia", "conector": "propio", "version": 1})
        self.assertEqual(vista["conector"]["nombre"], "SaveData GMM")

        enviado = self.api.post("/api/extracciones/m-manual/cuerpo/enviar", json={"version_base": guardado["version"]})
        self.assertEqual(enviado.status_code, 200, enviado.text)
        recibido = self.servidor.recibidos[-1]
        self.assertEqual((recibido["ruta"], recibido["cuerpo"]), ("/api/V3/Conector/GMM", vista["cuerpo"]))
        intento = self.api.get("/api/extracciones/m-manual/cuerpo").json()["envios"][-1]
        self.assertEqual((intento["siniestro"], intento["estructura"]["estructura"]), ({"id": "sin-gmm", "nombre": "GMM"}, "propia"))

    def test_campo_ligado_por_id_de_plantilla(self) -> None:
        ids = self.ids("sin-gmm")
        campo = {**manual("Siniestro", "SIN-0002", "c-otro"), "plantilla_id": ids["Número de siniestro"]}
        self.guardar("m-ligado", [campo], GMM_ELEGIDO)
        self.assertEqual(json.loads(self.vista("m-ligado")["cuerpo"])["numero_siniestro"], "SIN-0002")

    def test_tipo_sin_configuracion_propia_usa_el_respaldo_y_lo_dice(self) -> None:
        self.guardar("m-danos", [manual("Número de siniestro", "SIN-0003", "c-1")], {"id": "sin-danos", "nombre": "Daños", "metodo": "manual"})
        vista = self.vista("m-danos")
        self.assertEqual((vista["siniestro"]["nombre"], vista["estructura"]["estructura"], vista["estructura"]["conector"]), ("Daños", "respaldo", "respaldo"))
        self.assertEqual((vista["conector"]["nombre"], json.loads(vista["cuerpo"])), ("SaveData siniestros", {"origen": "compartida", "numero_de_siniestro": "SIN-0003"}))

    def test_sin_clasificar_y_sin_tipo_de_siniestro_usan_el_respaldo(self) -> None:
        self.guardar("m-sc", [manual("Número de siniestro", "SIN-0004", "c-1")], {"id": CLAVE_SIN_CLASIFICAR, "nombre": "Sin clasificar", "metodo": "manual"})
        vista = self.vista("m-sc")
        self.assertEqual((vista["siniestro"]["id"], vista["estructura"]["estructura"], vista["conector"]["nombre"]), (CLAVE_SIN_CLASIFICAR, "respaldo", "SaveData siniestros"))
        self.guardar("m-ninguno", [manual("Número de siniestro", "SIN-0005", "c-1")], None)
        vista = self.vista("m-ninguno")
        self.assertEqual((vista["siniestro"], vista["estructura"]["estructura"]), (None, "respaldo"))

    def test_el_estado_de_cuenta_no_lleva_datos_del_aviso(self) -> None:
        ec = self.tipos.ec(EMAIL)
        tipo = {"tipo_id": ec["id"], "codigo": ec["codigo"], "nombre": ec["nombre"], "contable": True, "metodo": "manual", "requiere_revision": False}
        guardado = self.api.put("/api/extracciones/m-ec/cuerpo", json={"estado": "borrador", "transacciones": [], "campos_extra": [], "tipo_documento": tipo})
        self.assertEqual(guardado.status_code, 200, guardado.text)
        vista = self.vista("m-ec")
        self.assertNotIn("siniestro", vista)
        self.assertNotIn("estructura", vista)
        self.assertNotIn("agregados_auto", vista)


class PlantillasParaElSelector(BaseAviso):
    def test_lista_los_tipos_con_los_campos_de_su_plantilla(self) -> None:
        respuesta = self.api.get("/api/siniestros/plantillas")
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        tipos = {item["id"]: item for item in respuesta.json()["tipos_siniestro"]}
        self.assertIn(CLAVE_SIN_CLASIFICAR, tipos)
        self.assertEqual([campo["nombre"] for campo in tipos["sin-gmm"]["campos"]], list(GMM))
        self.assertEqual(tipos["sin-gmm"]["campos"][0]["id"], "sc-numero-de-siniestro")
        self.assertEqual(tipos["sin-gmm"]["version"], 1)
        self.assertNotIn("palabras_clave", tipos["sin-gmm"])

    def test_la_lectura_no_exige_administrador_y_lo_demas_si(self) -> None:
        self.assertEqual(PERMISOS[("GET", "/api/siniestros/plantillas")], ("extraccion", "captura"))
        demas = [ruta for ruta in PERMISOS if ruta[1].startswith("/api/siniestros") and ruta[1] != "/api/siniestros/plantillas"]
        self.assertTrue(demas and all(PERMISOS[ruta] == "admin" for ruta in demas))


class ExtraccionPorReglas(BaseAviso):
    def test_detecta_el_tipo_de_siniestro_y_usa_su_plantilla(self) -> None:
        siniestro, campos, numero = detectar_plantilla(self.catalogo, EMAIL, asunto="Aviso de siniestro gastos medicos", cuerpo="")
        self.assertEqual((siniestro["id"], siniestro["metodo"], numero), ("sin-gmm", "palabras", 1))
        self.assertEqual([campo["id"] for campo in campos][0], "sc-numero-de-siniestro")
        siniestro, campos, _numero = detectar_plantilla(self.catalogo, EMAIL, asunto="Aviso", cuerpo="sin palabras")
        self.assertEqual((siniestro["id"], siniestro["metodo"], campos), (CLAVE_SIN_CLASIFICAR, "sin_coincidencia", []))


class AgregadosAutomaticamente(BaseAviso):
    """Requisito de Mike: lo capturado que la estructura no asigna va al final de la raíz, sin pisar nada."""

    def test_campo_extra_va_al_final_con_su_llave_en_vista_previa_y_envio(self) -> None:
        campos = [manual("Número de siniestro", "SIN-0001", "c-1"), manual("Color del vehículo", "Rojo", "c-2"), manual("Póliza", "POL-9", "c-3"),
                  manual("Observación vacía", "", "c-4"), {**manual("Importe por movimiento", "", "c-5"), "alcance": "movimiento"}]
        guardado = self.guardar("m-extra", campos, GMM_ELEGIDO).json()
        vista = self.vista("m-extra")
        cuerpo = json.loads(vista["cuerpo"])
        self.assertEqual(list(cuerpo), ["numero_siniestro", "numero_poliza", "color_del_vehiculo"])
        self.assertEqual(cuerpo["color_del_vehiculo"], "Rojo")
        self.assertEqual(vista["agregados_auto"], [{"llave": "color_del_vehiculo", "campo": "c-2", "nombre": "Color del vehículo"}])

        self.api.post("/api/extracciones/m-extra/cuerpo/enviar", json={"version_base": guardado["version"]})
        self.assertEqual(self.servidor.recibidos[-1]["cuerpo"], vista["cuerpo"])
        intento = self.api.get("/api/extracciones/m-extra/cuerpo").json()["envios"][-1]
        self.assertEqual(intento["agregados_auto"], vista["agregados_auto"])

    def test_llave_repetida_no_se_pisa_lleva_sufijo_y_advertencia(self) -> None:
        ids = self.ids("sin-gmm")
        self.api.put(self.ruta, params={"siniestro": "sin-gmm"}, json={"conector_id": self.gmm, "estructura": {"propiedades": [
            valor("numero_siniestro", ids["Número de siniestro"]), fijo("color_del_vehiculo", "fijo")]}})
        self.guardar("m-choque", [manual("Número de siniestro", "SIN-0001", "c-1"), manual("Color del vehículo", "Rojo", "c-2"), manual("Color del  vehiculo", "Azul", "c-3")], GMM_ELEGIDO)
        vista = self.vista("m-choque")
        cuerpo = json.loads(vista["cuerpo"])
        self.assertEqual(cuerpo, {"numero_siniestro": "SIN-0001", "color_del_vehiculo": "fijo", "color_del_vehiculo_2": "Rojo", "color_del_vehiculo_3": "Azul"})
        self.assertIn("«Color del vehículo» se agregó como «color_del_vehiculo_2» porque «color_del_vehiculo» ya existe en el cuerpo.", vista["advertencias"])

    def test_en_xml_van_como_hijos_de_la_raiz(self) -> None:
        xml = self.conectores.guardar(ConectorRequest(nombre="SaveData GMM XML", url=self.servidor.url + "/V3/Conector/GMMXML", formato="xml"))["id"]
        ids = self.ids("sin-gmm")
        self.api.put(self.ruta, params={"siniestro": "sin-gmm"}, json={"conector_id": xml, "raiz_xml": "Siniestro", "estructura": {"propiedades": [
            valor("numero_siniestro", ids["Número de siniestro"])]}})
        self.guardar("m-xml", [manual("Número de siniestro", "SIN-0001", "c-1"), manual("1er contacto", "Lunes", "c-2")], GMM_ELEGIDO)
        cuerpo = self.vista("m-xml")["cuerpo"]
        self.assertIn("<campo_1er_contacto>Lunes</campo_1er_contacto>", cuerpo)
        self.assertLess(cuerpo.index("<numero_siniestro>"), cuerpo.index("<campo_1er_contacto>"))
        self.assertLess(cuerpo.index("<campo_1er_contacto>"), cuerpo.index("</Siniestro>"))


class LlaveYOpcion(BaseAviso):
    def test_llave_de(self) -> None:
        self.assertEqual(llave_de("Color del vehículo"), "color_del_vehiculo")
        self.assertEqual(llave_de("  Núm. de póliza (Ñ) "), "num_de_poliza_n")
        self.assertEqual(llave_de("1er contacto"), "campo_1er_contacto")
        self.assertEqual(llave_de("¿?"), "campo")

    def test_sin_la_opcion_no_se_agrega_nada(self) -> None:
        documento = {"campos_extra": [manual("Extra", "valor", "c-1")]}
        resultado = armar_cuerpo({"propiedades": [fijo("origen", "x")]}, documento, tipo={"contable": False}, campos=[], sistema={})
        self.assertEqual((resultado["valor"], resultado["agregados"]), ({"origen": "x"}, []))
        resultado = armar_cuerpo({"propiedades": [fijo("origen", "x")]}, documento, tipo={"contable": False}, campos=[], sistema={}, agregar_sin_asignar=True)
        self.assertEqual(resultado["valor"], {"origen": "x", "extra": "valor"})
