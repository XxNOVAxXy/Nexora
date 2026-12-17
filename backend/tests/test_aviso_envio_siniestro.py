"""Aviso de siniestro: el envío usa la estructura y el conector del tipo de siniestro DEL DOCUMENTO, que decide la
detección automática (no hay selector), y los campos nuevos quedan en la configuración de ese tipo de siniestro.

Cubre: guardar y reabrir un aviso sin movimientos; un campo capturado a mano («Número de siniestro», sin vínculo) llega
a la propiedad de la estructura de su tipo de siniestro (id sc-…); la vista previa y el intento dicen el tipo de
siniestro y si la estructura y el conector son propios o el respaldo; un aviso sin tipo de siniestro se detecta al
guardar («Sin clasificar» si no coincide); guardar con un tipo de siniestro que no existe da 422; ya no existe la ruta
de plantillas del selector; la extracción por reglas detecta el tipo de siniestro.

Persistencia (por cada tipo: GMM, Daños, Colisión), en captura manual y con IA: los datos con valor fuera de la
plantilla se agregan a la plantilla del tipo de siniestro (versión nueva) y al final del nodo principal de su estructura
del cuerpo (versión nueva), sin pisar nada; solo hay versión nueva si hay un campo realmente nuevo; los vacíos no se
crean; una llave repetida lleva sufijo y aviso. El estado de cuenta no cambia.
Siempre contra un servidor simulado en 127.0.0.1; todos los datos son ficticios.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

from backend.app import main
from backend.app.acceso_http import PERMISOS
from backend.app.conectores import ConectorRequest
from backend.app.automatico import borrador_desde_extraccion
from backend.app.cuerpos import llave_de
from backend.app.siniestros import CLAVE_SIN_CLASIFICAR, TipoSiniestroRequest, detectar_plantilla, extraer_aviso
from backend.tests.test_cuerpos_por_siniestro import EMAIL, Base, fijo, valor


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
        # «Número de siniestro» ya está en la plantilla de Daños: nada nuevo, la configuración no cambia.
        guardado = self.guardar("m-danos", [manual("Número de siniestro", "SIN-0003", "c-1")], {"id": "sin-danos", "nombre": "Daños", "metodo": "palabras"})
        self.assertNotIn("configuracion_aviso", guardado.json())
        vista = self.vista("m-danos")
        self.assertEqual((vista["siniestro"]["nombre"], vista["estructura"]["estructura"], vista["estructura"]["conector"]), ("Daños", "respaldo", "respaldo"))
        self.assertEqual((vista["conector"]["nombre"], json.loads(vista["cuerpo"])), ("SaveData siniestros", {"origen": "compartida"}))

    def test_sin_tipo_de_siniestro_se_detecta_al_guardar_y_sin_coincidencia_es_sin_clasificar(self) -> None:
        guardado = self.guardar("m-ninguno", [], None)
        self.assertEqual(guardado.status_code, 200, guardado.text)
        siniestro = guardado.json()["tipo_documento"]["siniestro"]
        self.assertEqual((siniestro["id"], siniestro["nombre"], siniestro["metodo"]), (CLAVE_SIN_CLASIFICAR, "Sin clasificar", "sin_coincidencia"))
        vista = self.vista("m-ninguno")
        self.assertEqual((vista["siniestro"]["id"], vista["estructura"]["estructura"], vista["conector"]["nombre"]), (CLAVE_SIN_CLASIFICAR, "respaldo", "SaveData siniestros"))

    def test_sin_tipo_de_siniestro_se_detecta_por_el_asunto_del_correo(self) -> None:
        class Cliente:
            def get_message(self, _id: str) -> dict[str, Any]:
                return {"subject": "Aviso de siniestro gastos medicos", "body": ""}

        with patch.object(main, "_cliente_de", lambda _id: Cliente()):
            guardado = self.guardar("m-detecta", [manual("Número de siniestro", "SIN-0006", "c-1")], None).json()
        self.assertEqual((guardado["tipo_documento"]["siniestro"]["id"], guardado["tipo_documento"]["siniestro"]["metodo"]), ("sin-gmm", "palabras"))
        self.assertEqual(json.loads(self.vista("m-detecta")["cuerpo"])["numero_siniestro"], "SIN-0006")

    def test_el_estado_de_cuenta_no_lleva_datos_del_aviso(self) -> None:
        ec = self.tipos.ec(EMAIL)
        tipo = {"tipo_id": ec["id"], "codigo": ec["codigo"], "nombre": ec["nombre"], "contable": True, "metodo": "manual", "requiere_revision": False}
        guardado = self.api.put("/api/extracciones/m-ec/cuerpo", json={"estado": "borrador", "transacciones": [], "campos_extra": [], "tipo_documento": tipo})
        self.assertEqual(guardado.status_code, 200, guardado.text)
        vista = self.vista("m-ec")
        self.assertNotIn("siniestro", vista)
        self.assertNotIn("estructura", vista)
        self.assertNotIn("configuracion_aviso", guardado.json())


class ExtraccionPorReglas(BaseAviso):
    def test_detecta_el_tipo_de_siniestro_y_usa_su_plantilla(self) -> None:
        siniestro, campos, numero = detectar_plantilla(self.catalogo, EMAIL, asunto="Aviso de siniestro gastos medicos", cuerpo="")
        self.assertEqual((siniestro["id"], siniestro["metodo"], numero), ("sin-gmm", "palabras", 1))
        self.assertEqual([campo["id"] for campo in campos][0], "sc-numero-de-siniestro")
        siniestro, campos, _numero = detectar_plantilla(self.catalogo, EMAIL, asunto="Aviso", cuerpo="sin palabras")
        self.assertEqual((siniestro["id"], siniestro["metodo"], campos), (CLAVE_SIN_CLASIFICAR, "sin_coincidencia", []))




class SinSelector(BaseAviso):
    def test_la_ruta_de_plantillas_ya_no_existe_y_el_catalogo_sigue_siendo_de_administradores(self) -> None:
        self.assertNotIn(("GET", "/api/siniestros/plantillas"), PERMISOS)
        self.assertNotIn("/api/siniestros/plantillas", {getattr(ruta, "path", "") for ruta in main.app.routes})
        rutas = [ruta for ruta in PERMISOS if ruta[1].startswith("/api/siniestros")]
        self.assertTrue(rutas and all(PERMISOS[ruta] == "admin" for ruta in rutas))
        self.assertFalse(hasattr(self.catalogo, "plantillas"))

    def test_guardar_lo_puede_hacer_quien_extrae_o_captura(self) -> None:
        # La configuración (plantilla y estructura) la escribe el backend al guardar: no hace falta ser administrador.
        self.assertEqual(PERMISOS[("PUT", "/api/extracciones/{message_id}/{part_id}")], ("extraccion", "captura"))

    def test_el_ciclo_automatico_agrega_a_la_estructura(self) -> None:
        self.assertIsNotNone(main.automatico.mapear_aviso)


# Por cada tipo de siniestro: (clave, nombre, asunto que lo detecta, datos de su plantilla, 3 datos fuera de la plantilla).
TIPOS = {
    "GMM": ("sin-gmm", "GMM", "Aviso de siniestro gastos medicos",
            {"Número de siniestro": "SIN-GMM-001", "Póliza": "POL-GMM-1", "Nombres": "Asegurada Ficticia"},
            {"Hospital": "Hospital Ficticio", "Diagnóstico": "Diagnóstico ficticio", "Médico tratante": "Dra. Ficticia"}),
    "Daños": ("sin-danos", "Daños", "Aviso de siniestro danos",
              {"Número de siniestro": "SIN-DAN-002", "Póliza": "POL-DAN-2", "Ubicación": "Calle Ficticia 1"},
              {"Tipo de daño": "Inundación", "Monto estimado": "15000", "Ajustador": "Ajustador Ficticio"}),
    "Colisión": ("sin-colision", "Colisión", "Aviso de siniestro colisión",
                 {"Número de siniestro": "SIN-COL-003", "Placas": "XXX-000"},
                 {"Color del vehículo": "Rojo", "Taller": "Taller Ficticio", "1er contacto": "Lunes"}),
}
LLAVES = {"GMM": ["hospital", "diagnostico", "medico_tratante"], "Daños": ["tipo_de_dano", "monto_estimado", "ajustador"],
          "Colisión": ["color_del_vehiculo", "taller", "campo_1er_contacto"]}


class BasePorTipo(BaseAviso):
    """GMM: estructura propia en la raíz. Daños: estructura propia con un nodo principal (objeto «siniestro»). Colisión:
    sin configuración propia (respaldo compartido)."""

    def setUp(self) -> None:
        super().setUp()
        self.catalogo.nueva_version(EMAIL, "sin-colision", list(TIPOS["Colisión"][3]))
        self.danos = self.conector("SaveData Daños", "/V3/Conector/Danos")
        ids = self.ids("sin-danos")
        self.api.put(self.ruta, params={"siniestro": "sin-danos"}, json={"conector_id": self.danos, "estructura": {"propiedades": [
            {"id": "n-siniestro", "nombre": "siniestro", "tipo": "objeto", "propiedades": [valor("numero", ids["Número de siniestro"]), valor("poliza", ids["Póliza"])]}]}})

    def plantilla(self, clave: str) -> tuple[int | None, list[str]]:
        entrada = self.catalogo.obtener(EMAIL, clave)
        activa = next(item for item in entrada["versiones"] if item["numero"] == entrada["version_activa"])
        return entrada["version_activa"], [campo["nombre"] for campo in activa["campos"]]

    def estructura(self, clave: str) -> dict[str, Any]:
        return self.api.get(self.ruta, params={"siniestro": clave}).json()

    def principal(self, nombre: str, estructura: dict[str, Any]) -> list[dict[str, Any]]:
        raiz = estructura["estructura"]["propiedades"]
        return raiz[0]["propiedades"] if nombre == "Daños" else raiz

    def cuerpo_principal(self, nombre: str, cuerpo: dict[str, Any]) -> dict[str, Any]:
        return cuerpo["siniestro"] if nombre == "Daños" else cuerpo

    def comprobar_persistido(self, nombre: str, antes_plantilla: int | None, antes_estructura: list[dict[str, Any]], vista: dict[str, Any]) -> None:
        clave, _nombre, _asunto, plantilla, nuevos = TIPOS[nombre]
        version, nombres = self.plantilla(clave)
        # Plantilla (Tipos de documento): versión nueva con los 3 al final; la anterior intacta.
        self.assertEqual((version, nombres), ((antes_plantilla or 0) + 1, [*plantilla, *nuevos]))
        # Estructura del cuerpo de SU tipo: lo de antes sin tocar y los 3 al final del nodo principal, con su id sc-….
        estructura = self.estructura(clave)
        self.assertFalse(estructura["respaldo"])
        principal = self.principal(nombre, estructura)
        self.assertEqual(principal[:len(antes_estructura)], antes_estructura)
        agregados = principal[len(antes_estructura):]
        ids = self.ids(clave)
        self.assertEqual([(nodo["nombre"], nodo["origen"]["campo"]) for nodo in agregados], [(llave, ids[campo]) for llave, campo in zip(LLAVES[nombre], nuevos)])
        self.assertTrue(all(ids[campo].startswith("sc-") for campo in nuevos))
        # JSON de envío: los 3 con su valor al final del nodo principal, y el conector del tipo (o el respaldo).
        cuerpo = self.cuerpo_principal(nombre, json.loads(vista["cuerpo"]))
        self.assertEqual(list(cuerpo)[-3:], LLAVES[nombre])
        self.assertEqual([cuerpo[llave] for llave in LLAVES[nombre]], list(nuevos.values()))
        self.assertEqual(vista["siniestro"], {"id": clave, "nombre": TIPOS[nombre][1]})
        self.assertEqual(vista["estructura"]["estructura"], "propia")
        self.assertEqual(vista["conector"]["nombre"], {"GMM": "SaveData GMM", "Daños": "SaveData Daños", "Colisión": "SaveData siniestros"}[nombre])

    def antes(self, nombre: str) -> tuple[int | None, list[dict[str, Any]]]:
        clave = TIPOS[nombre][0]
        return self.plantilla(clave)[0], self.principal(nombre, self.estructura(clave))


class PersistenciaManual(BasePorTipo):
    """En manual: «+ Campo» y guardar mapea los datos nuevos en la plantilla y en la estructura de su tipo de siniestro."""

    def capturar(self, nombre: str, message_id: str) -> Any:
        clave, nombre_tipo, _asunto, plantilla, nuevos = TIPOS[nombre]
        campos = [manual(campo, texto, f"c-p{indice}") for indice, (campo, texto) in enumerate(plantilla.items())]
        campos += [manual(campo, texto, f"c-n{indice}") for indice, (campo, texto) in enumerate(nuevos.items())]
        campos += [manual("Observación vacía", "", "c-vacio"), {**manual("Importe por fila", "", "c-mov"), "alcance": "movimiento"}]
        return self.guardar(message_id, campos, {"id": clave, "nombre": nombre_tipo, "metodo": "palabras"})

    def comprobar(self, nombre: str) -> None:
        clave = TIPOS[nombre][0]
        antes_plantilla, antes_estructura = self.antes(nombre)
        guardado = self.capturar(nombre, f"m-{clave}")
        self.assertEqual(guardado.status_code, 200, guardado.text)
        configuracion = guardado.json()["configuracion_aviso"]
        self.assertEqual((configuracion["siniestro"]["id"], configuracion["campos"]), (clave, list(TIPOS[nombre][4])))
        self.assertEqual(configuracion["plantilla_version"], (antes_plantilla or 0) + 1)
        self.assertIsNotNone(configuracion["estructura_version"])
        vista = self.vista(f"m-{clave}")
        self.comprobar_persistido(nombre, antes_plantilla, antes_estructura, vista)
        self.assertNotIn("Observación vacía", self.plantilla(clave)[1])
        self.assertNotIn("Importe por fila", self.plantilla(clave)[1])

        # El envío lleva exactamente la vista previa.
        self.assertEqual(self.api.post(f"/api/extracciones/m-{clave}/cuerpo/enviar", json={"version_base": guardado.json()["version"]}).status_code, 200)
        self.assertEqual(self.servidor.recibidos[-1]["cuerpo"], vista["cuerpo"])

        # Guardar otra vez (u otro aviso con los mismos datos): nada nuevo, ninguna versión más.
        version_plantilla, version_estructura = self.plantilla(clave)[0], self.estructura(clave)["version_activa"]
        otra = self.capturar(nombre, f"m-{clave}-2")
        self.assertNotIn("configuracion_aviso", otra.json())
        self.assertEqual((self.plantilla(clave)[0], self.estructura(clave)["version_activa"]), (version_plantilla, version_estructura))

    def test_gmm(self) -> None:
        self.comprobar("GMM")

    def test_danos(self) -> None:
        self.comprobar("Daños")

    def test_colision_sin_configuracion_propia_parte_del_respaldo(self) -> None:
        self.comprobar("Colisión")
        estructura = self.estructura("sin-colision")
        # Parte de la compartida y queda como propia; el conector sigue siendo el del respaldo.
        self.assertEqual((estructura["estructura"]["propiedades"][0]["nombre"], estructura["conector_id"]), ("origen", None))
        compartida = self.api.get(self.ruta).json()
        self.assertEqual([nodo["nombre"] for nodo in compartida["estructura"]["propiedades"]], ["origen"])

    def test_llave_repetida_lleva_sufijo_y_aviso_sin_pisar(self) -> None:
        ids = self.ids("sin-gmm")
        self.api.put(self.ruta, params={"siniestro": "sin-gmm"}, json={"conector_id": self.gmm, "estructura": {"propiedades": [
            valor("numero_siniestro", ids["Número de siniestro"]), fijo("hospital", "fijo")]}})
        guardado = self.guardar("m-choque", [manual("Número de siniestro", "SIN-1", "c-1"), manual("Hospital", "Hospital Ficticio", "c-2")],
                                {"id": "sin-gmm", "nombre": "GMM", "metodo": "palabras"}).json()
        self.assertIn("«Hospital» se agregó a la estructura como «hospital_2» porque «hospital» ya existe.", guardado["configuracion_aviso"]["advertencias"])
        self.assertEqual(json.loads(self.vista("m-choque")["cuerpo"]), {"numero_siniestro": "SIN-1", "hospital": "fijo", "hospital_2": "Hospital Ficticio"})

    def test_campo_ya_asignado_en_la_estructura_no_se_repite(self) -> None:
        # «Nombres» está en la plantilla de GMM: no es nuevo y no se agrega a nada.
        guardado = self.guardar("m-nombres", [manual("nombres", "Asegurada", "c-1")], {"id": "sin-gmm", "nombre": "GMM", "metodo": "palabras"}).json()
        self.assertNotIn("configuracion_aviso", guardado)
        self.assertEqual(self.plantilla("sin-gmm")[0], 1)

    def test_sin_ninguna_estructura_no_se_crea_una(self) -> None:
        self.api.put(self.ruta, json={"conector_id": self.compartido, "estructura": {"propiedades": []}})
        guardado = self.guardar("m-sin", [manual("Número de siniestro", "SIN-1", "c-1"), manual("Taller", "Taller Ficticio", "c-2")],
                                {"id": "sin-colision", "nombre": "Colisión", "metodo": "palabras"}).json()
        configuracion = guardado["configuracion_aviso"]
        self.assertEqual((configuracion["campos"], configuracion["estructura_version"]), (["Taller"], None))
        self.assertIn("formato de siempre", configuracion["advertencias"][0])
        self.assertTrue(self.estructura("sin-colision")["respaldo"])


class PersistenciaConIA(BasePorTipo):
    """Con IA: los datos nuevos con valor que encuentra van a la plantilla y a la estructura de su tipo de siniestro, y el
    documento se llena y se envía ya con ellos."""

    def extraer(self, nombre: str, message_id: str, *, version: int | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        _clave, _nombre, asunto, plantilla, nuevos = TIPOS[nombre]

        def ia_falsa(nombres: list[str], _tipo: dict[str, Any]) -> dict[str, Any]:
            # Forma real del resultado genérico: los pedidos en resultados_campos; lo demás del documento, en sugerencias.
            return {"resultados_campos": [{"nombre": campo, "valor_documento": plantilla.get(campo, ""), "encontrado": bool(plantilla.get(campo))} for campo in nombres],
                    "sugerencias_campos": [*({"clave": campo.lower(), "nombre": campo, "valores": [], "valor_documento": texto} for campo, texto in nuevos.items()),
                                           # Mismo valor que un campo de la plantilla (la IA lo leyó con otra etiqueta): no es nuevo.
                                           {"clave": "folio", "nombre": "Folio", "valores": [], "valor_documento": list(plantilla.values())[0]},
                                           # Columna de una tabla: no es un dato único del documento.
                                           {"clave": "cobertura", "nombre": "Cobertura", "valores": [{"huella": "h", "valor": "x"}]}],
                    "resumen": {}, "transacciones": [], "model": "falso", "warnings": []}

        deteccion = {"tipo_id": self.aviso["id"], "codigo": "AS", "nombre": self.aviso["nombre"], "metodo": "palabras"}
        deteccion, campos, _numero, resultado = extraer_aviso(self.catalogo, EMAIL, self.aviso, deteccion, asunto=asunto, cuerpo="", extraer=ia_falsa,
                                                              version=version, mapear=main._mapear_en_estructura)
        borrador = borrador_desde_extraccion(resultado, campos, filename="aviso.eml", attachment_id=None, lote=message_id, tipo_documento=deteccion)
        self.almacen.guardar(EMAIL, message_id, "cuerpo", borrador)
        return deteccion, resultado

    def comprobar(self, nombre: str) -> None:
        clave = TIPOS[nombre][0]
        antes_plantilla, antes_estructura = self.antes(nombre)
        deteccion, resultado = self.extraer(nombre, f"m-ia-{clave}")
        self.assertEqual((deteccion["siniestro"]["id"], deteccion["siniestro"]["version"]), (clave, (antes_plantilla or 0) + 1))
        self.assertEqual(resultado["configuracion_aviso"]["campos"], list(TIPOS[nombre][4]))
        self.assertTrue(any(texto.startswith(f"Campos nuevos agregados a la plantilla de {TIPOS[nombre][1]}") for texto in resultado["warnings"]))
        self.comprobar_persistido(nombre, antes_plantilla, antes_estructura, self.vista(f"m-ia-{clave}"))
        self.assertNotIn("Folio", self.plantilla(clave)[1])
        self.assertNotIn("Cobertura", self.plantilla(clave)[1])

        # Otro aviso con los mismos datos: ya están en la plantilla, ninguna versión nueva.
        version_plantilla, version_estructura = self.plantilla(clave)[0], self.estructura(clave)["version_activa"]
        _deteccion, resultado = self.extraer(nombre, f"m-ia-{clave}-2")
        self.assertNotIn("configuracion_aviso", resultado)
        self.assertEqual((self.plantilla(clave)[0], self.estructura(clave)["version_activa"]), (version_plantilla, version_estructura))

    def test_gmm(self) -> None:
        self.comprobar("GMM")

    def test_danos(self) -> None:
        self.comprobar("Daños")

    def test_colision(self) -> None:
        self.comprobar("Colisión")

    def test_reprocesar_con_una_version_no_cambia_la_configuracion(self) -> None:
        _deteccion, resultado = self.extraer("GMM", "m-reprocesar", version=1)
        self.assertNotIn("configuracion_aviso", resultado)
        self.assertEqual(self.plantilla("sin-gmm")[0], 1)

    def test_tipo_sin_plantilla_crea_v1_y_mapea_los_datos_con_valor(self) -> None:
        self.catalogo.guardar(EMAIL, TipoSiniestroRequest(nombre="Robo", palabras_clave=["robo"]))

        def ia_falsa(_nombres: list[str], _tipo: dict[str, Any]) -> dict[str, Any]:
            return {"datos_descubiertos": [{"nombre": "Número de siniestro", "valor": "SIN-R-1"}, {"nombre": "Lugar", "valor": ""}],
                    "resultados_campos": [], "resumen": {}, "transacciones": [], "model": "falso"}

        deteccion = {"tipo_id": self.aviso["id"], "codigo": "AS", "nombre": self.aviso["nombre"], "metodo": "palabras"}
        _deteccion, _campos, numero, resultado = extraer_aviso(self.catalogo, EMAIL, self.aviso, deteccion, asunto="Aviso robo", cuerpo="", extraer=ia_falsa,
                                                               mapear=main._mapear_en_estructura)
        self.assertEqual((numero, self.plantilla("sin-robo")[1]), (1, ["Número de siniestro", "Lugar"]))
        self.assertEqual(resultado["configuracion_aviso"]["campos"], ["Número de siniestro"])
        principal = self.estructura("sin-robo")["estructura"]["propiedades"]
        self.assertEqual([nodo["nombre"] for nodo in principal], ["origen", "numero_de_siniestro"])


class Llave(BaseAviso):
    def test_llave_de(self) -> None:
        self.assertEqual(llave_de("Color del vehículo"), "color_del_vehiculo")
        self.assertEqual(llave_de("  Núm. de póliza (Ñ) "), "num_de_poliza_n")
        self.assertEqual(llave_de("1er contacto"), "campo_1er_contacto")
        self.assertEqual(llave_de("¿?"), "campo")
