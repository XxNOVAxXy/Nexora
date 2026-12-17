"""Catálogo de tipos de siniestro del «Aviso de siniestro» (la estructura es por TIPO DE SINIESTRO, no por aseguradora).

Cubre: el catálogo inicial (Colisión y Sin clasificar), la v1 del primer aviso que queda vinculada a «Colisión», la
detección por palabras clave (asunto antes que cuerpo, solo los activos, si no «Sin clasificar»), las versiones de la
plantilla, el llenado que solo toma campos de la plantilla, la API (solo administradores) y el repositorio en la base
(migración 0010). Todos los datos son ficticios.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.acceso_http import PERMISOS
from backend.app.db import crear_motor, fabrica_sesiones
from backend.app.plantilla_campos import AlmacenPlantillas
from backend.app.repos.siniestros import SiniestrosDb, SiniestrosJson
from backend.app.siniestros import CatalogoSiniestros, SiniestroInvalido, TipoSiniestroRequest, extraer_aviso
from backend.app.tipos_documento import AlmacenTipos

EMAIL = "catalogo@ejemplo.test"


def solicitud(nombre: str, palabras: list[str] = (), activo: bool = True) -> TipoSiniestroRequest:
    return TipoSiniestroRequest(nombre=nombre, palabras_clave=list(palabras), activo=activo)


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        raiz = Path(self.tmp.name)
        self.tipos = AlmacenTipos(raiz / "tipos", AlmacenPlantillas(raiz / "plantillas"))
        self.catalogo = CatalogoSiniestros(SiniestrosJson(raiz / "siniestros.json"), self.tipos)

    def aviso(self) -> dict[str, Any]:
        tipo = self.tipos.por_codigo(EMAIL, "AS")
        assert tipo is not None
        return tipo


class CatalogoInicial(Base):
    def test_nace_con_colision_y_sin_clasificar_sin_plantilla(self) -> None:
        catalogo = self.catalogo.listar(EMAIL)
        self.assertEqual([(item["nombre"], item["activo"], item["sistema"], item["version_activa"]) for item in catalogo],
                         [("Colisión", True, False, None), ("Sin clasificar", True, True, None)])
        self.assertIn("colisión", catalogo[0]["palabras_clave"])
        self.assertEqual(catalogo[1]["palabras_clave"], [])

    def test_la_v1_del_primer_aviso_queda_vinculada_a_colision(self) -> None:
        # Antes del catálogo, el primer aviso creó la v1 en el tipo «Aviso de siniestro».
        self.tipos.crear_estructura_inicial(EMAIL, self.aviso()["id"], ["Número de Reporte", "Póliza", "Conductor"])
        colision, sin_clasificar = self.catalogo.listar(EMAIL)
        self.assertEqual([campo["nombre"] for campo in colision["campos"]], ["Número de Reporte", "Póliza", "Conductor"])
        self.assertEqual((colision["version_activa"], colision["versiones"][0]["origen"]), (1, "ia"))
        self.assertIn("Colisión", colision["versiones"][0]["nota"])
        self.assertIsNone(sin_clasificar["version_activa"])
        # Se siembra una sola vez: leer otra vez no duplica nada.
        self.assertEqual(len(self.catalogo.listar(EMAIL)), 2)


class Deteccion(Base):
    def test_asunto_antes_que_cuerpo_y_sin_acentos(self) -> None:
        self.catalogo.guardar(EMAIL, solicitud("Robo", ["robo total", "robo"]))
        por_asunto = self.catalogo.detectar(EMAIL, asunto="Aviso de ROBO total 01", cuerpo="Tipo: colision")
        self.assertEqual((por_asunto["entrada"]["nombre"], por_asunto["regla"]), ("Robo", "robo total (asunto)"))
        por_cuerpo = self.catalogo.detectar(EMAIL, asunto="Aviso de siniestro 01", cuerpo="Tipo de siniestro: COLISION")
        self.assertEqual((por_cuerpo["entrada"]["nombre"], por_cuerpo["regla"]), ("Colisión", "colisión (cuerpo)"))

    def test_sin_coincidencia_o_inactivo_va_a_sin_clasificar(self) -> None:
        ninguno = self.catalogo.detectar(EMAIL, asunto="Aviso de siniestro", cuerpo="Tipo: cristales")
        self.assertEqual((ninguno["entrada"]["nombre"], ninguno["metodo"]), ("Sin clasificar", "sin_coincidencia"))
        self.catalogo.guardar(EMAIL, solicitud("Colisión", ["colisión"], activo=False), "sin-colision")
        self.assertEqual(self.catalogo.detectar(EMAIL, asunto="", cuerpo="colisión")["entrada"]["nombre"], "Sin clasificar")


class Edicion(Base):
    def test_versiones_de_la_plantilla_conservan_ids_y_las_anteriores(self) -> None:
        v1 = self.catalogo.nueva_version(EMAIL, "sin-colision", ["Número de siniestro", "Póliza"])
        v2 = self.catalogo.nueva_version(EMAIL, "sin-colision", ["Número de siniestro", "Póliza", "Ubicación"], nota="Agrego ubicación")
        self.assertEqual((v2["version_activa"], [v["numero"] for v in v2["versiones"]]), (2, [1, 2]))
        self.assertEqual(v2["campos"][0]["id"], v1["campos"][0]["id"])
        self.assertEqual([c["nombre"] for c in v2["versiones"][0]["campos"]], ["Número de siniestro", "Póliza"])
        # Volver a la v1 no borra la v2; guardar la misma lista no crea otra versión.
        self.assertEqual(self.catalogo.activar_version(EMAIL, "sin-colision", 1)["version_activa"], 1)
        self.assertEqual(len(self.catalogo.nueva_version(EMAIL, "sin-colision", ["Número de siniestro", "Póliza"])["versiones"]), 2)

    def test_reglas_de_edicion(self) -> None:
        robo = self.catalogo.guardar(EMAIL, solicitud("Robo", [" robo ", "ROBO", ""]))
        self.assertEqual((robo["id"], robo["palabras_clave"]), ("sin-robo", ["robo"]))
        with self.assertRaises(SiniestroInvalido):
            self.catalogo.guardar(EMAIL, solicitud("colision"))  # repetido (sin acentos ni mayúsculas)
        with self.assertRaises(SiniestroInvalido):
            self.catalogo.guardar(EMAIL, solicitud("Sin clasificar", activo=False), "sin-sin-clasificar")
        with self.assertRaises(KeyError):
            self.catalogo.activar_version(EMAIL, "sin-robo", 3)


class Llenado(Base):
    def test_solo_campos_de_la_plantilla_y_lo_que_no_encuentra_queda_vacio(self) -> None:
        self.catalogo.nueva_version(EMAIL, "sin-colision", ["Número de siniestro", "Conductor", "Taller"])
        pedidos: list[tuple[list[str], dict[str, Any]]] = []

        def extraer(nombres: list[str], para: dict[str, Any]) -> dict[str, Any]:
            pedidos.append((nombres, para))
            # Gemini mapeó «Reporte» → «Número de siniestro» por significado y además mandó un campo que no se pidió.
            return {"aseguradora": "Ficticia", "resultados_campos": [
                {"nombre": "Número de siniestro", "encontrado": True, "valor_documento": "0001"},
                {"nombre": "Conductor", "encontrado": True, "valor_documento": "PERSONA FICTICIA"},
                {"nombre": "Placas", "encontrado": True, "valor_documento": "XXX-000"}]}

        deteccion, campos, numero, resultado = extraer_aviso(self.catalogo, EMAIL, self.aviso(), {"codigo": "AS", "metodo": "palabras"},
                                                             asunto="Aviso de siniestro", cuerpo="Tipo: COLISIÓN", extraer=extraer)
        self.assertEqual(pedidos[0][0], ["Número de siniestro", "Conductor", "Taller"])
        self.assertEqual((pedidos[0][1]["por_significado"], pedidos[0][1]["solo_texto"]), (True, True))
        self.assertEqual([(item["nombre"], item.get("valor_documento")) for item in resultado["resultados_campos"]],
                         [("Número de siniestro", "0001"), ("Conductor", "PERSONA FICTICIA"), ("Taller", None)])
        self.assertEqual((resultado["encontrados"], resultado["total_campos"], numero, len(campos)), (2, 3, 1, 3))
        self.assertEqual(deteccion["siniestro"]["nombre"], "Colisión")


class Api(Base):
    def setUp(self) -> None:
        super().setUp()

        class Correo:
            def profile(self) -> dict[str, Any]:
                return {"email": EMAIL}

        for nombre, valor in {"correo": Correo(), "tipos": self.tipos, "siniestros": self.catalogo}.items():
            parche = patch.object(main, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)
        self.api = TestClient(main.app)

    def test_rutas_solo_para_administradores(self) -> None:
        # La lista de plantillas para el selector del aviso es de lectura y no exige administrador (test_aviso_envio_siniestro).
        rutas = [ruta for ruta in PERMISOS if ruta[1].startswith("/api/siniestros") and ruta[1] != "/api/siniestros/plantillas"]
        self.assertEqual(len(rutas), 5)
        self.assertTrue(all(PERMISOS[ruta] == "admin" for ruta in rutas))

    def test_crear_editar_y_versionar(self) -> None:
        self.assertEqual([item["nombre"] for item in self.api.get("/api/siniestros").json()["tipos_siniestro"]], ["Colisión", "Sin clasificar"])
        creado = self.api.post("/api/siniestros", json={"nombre": "Robo", "palabras_clave": ["robo"]})
        self.assertEqual(creado.status_code, 200, creado.text)
        self.assertEqual(creado.json()["tipo_siniestro"]["id"], "sin-robo")
        repetido = self.api.post("/api/siniestros", json={"nombre": "ROBO"})
        self.assertEqual(repetido.status_code, 409)
        editado = self.api.put("/api/siniestros/sin-robo", json={"nombre": "Robo total", "palabras_clave": ["robo total"], "activo": False})
        self.assertEqual((editado.json()["tipo_siniestro"]["nombre"], editado.json()["tipo_siniestro"]["activo"]), ("Robo total", False))
        version = self.api.post("/api/siniestros/sin-robo/versiones", json={"campos": ["Número de siniestro", "Fecha del robo"]})
        self.assertEqual(version.json()["tipo_siniestro"]["version_activa"], 1)
        self.assertEqual(self.api.put("/api/siniestros/sin-robo/version-activa", json={"version": 9}).status_code, 404)
        self.assertEqual(self.api.put("/api/siniestros/no-existe", json={"nombre": "X"}).status_code, 404)

    def gmm(self) -> str:
        clave = self.api.post("/api/siniestros", json={"nombre": "GMM", "palabras_clave": ["gastos medicos"]}).json()["tipo_siniestro"]["id"]
        self.api.post(f"/api/siniestros/{clave}/versiones", json={"campos": ["Número de siniestro", "Póliza", "Nombres"]})
        return clave

    def test_la_estructura_del_cuerpo_del_aviso_asigna_los_campos_de_las_plantillas(self) -> None:
        # Sin esto «Campo del documento» salía desactivado: el tipo AS no tiene campos propios, están en el catálogo.
        self.gmm()
        self.api.post("/api/siniestros/sin-colision/versiones", json={"campos": ["Póliza", "Conductor"]})
        cuerpo = self.api.get(f"/api/tipos/{self.aviso()['id']}/cuerpo")
        self.assertEqual(cuerpo.status_code, 200, cuerpo.text)
        campos = cuerpo.json()["campos"]
        # «Póliza» está en las dos plantillas con el mismo id: aparece una sola vez.
        self.assertEqual([campo["nombre"] for campo in campos], ["Póliza", "Conductor", "Número de siniestro", "Nombres"])
        self.assertEqual(len({campo["id"] for campo in campos}), len(campos))
        self.assertTrue(all(campo["alcance"] == "documento" for campo in campos))

    def test_el_envio_de_un_aviso_llena_los_campos_de_la_plantilla(self) -> None:
        from backend.app.savedata import Destino, ServicioEnvio

        self.gmm()
        aviso = self.aviso()
        campos = {campo["nombre"]: campo["id"] for campo in self.api.get(f"/api/tipos/{aviso['id']}/cuerpo").json()["campos"]}
        estructura = {"propiedades": [
            {"id": "n1", "nombre": "Poliza", "tipo": "valor", "origen": {"tipo": "campo", "campo": campos["Póliza"]}},
            {"id": "n2", "nombre": "Siniestro", "tipo": "valor", "origen": {"tipo": "campo", "campo": campos["Número de siniestro"]}},
        ]}
        documento = {"messageId": "m-aviso", "partId": "cuerpo", "filename": "aviso.eml", "tipo_documento": {"tipo_id": aviso["id"], "codigo": "AS"},
                     "resumen": {}, "transacciones": [],
                     "campos_extra": [{"id": campos["Póliza"], "plantilla_id": campos["Póliza"], "nombre": "Póliza", "alcance": "documento", "valor": "POL-0001"},
                                      {"id": campos["Número de siniestro"], "plantilla_id": campos["Número de siniestro"], "nombre": "Número de siniestro",
                                       "alcance": "documento", "valor": "SIN-77"}]}
        servicio = ServicioEnvio(main.almacen, lambda: "", tipo_de=lambda _email, _doc: aviso, campos_catalogo=main.envios.campos_catalogo)
        destino = Destino({"id": "c1", "formato": "json", "envolver": False}, "http://127.0.0.1:9/x", [], estructura, "Documento", 1, None, aviso)
        preparado = servicio._preparar(EMAIL, documento, destino, actualizacion=None)
        self.assertEqual(preparado["interno"], {"Poliza": "POL-0001", "Siniestro": "SIN-77"})
        self.assertEqual(preparado["advertencias"], [])


class BaseDeDatos(unittest.TestCase):
    def test_repositorio_en_tablas_de_la_0010(self) -> None:
        from alembic import command
        from alembic.config import Config

        motor = crear_motor("sqlite://")
        try:
            with motor.begin() as conexion:
                config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
                config.attributes["connection"] = conexion
                command.upgrade(config, "head")
            catalogo = CatalogoSiniestros(SiniestrosDb(fabrica_sesiones(motor)))
            self.assertEqual([item["nombre"] for item in catalogo.listar(EMAIL)], ["Colisión", "Sin clasificar"])
            catalogo.nueva_version(EMAIL, "sin-colision", ["Número de siniestro"])
            catalogo.nueva_version(EMAIL, "sin-colision", ["Número de siniestro", "Conductor"])
            catalogo.guardar(EMAIL, solicitud("Robo", ["robo"]))
            colision = next(item for item in catalogo.listar(EMAIL) if item["id"] == "sin-colision")
            self.assertEqual((colision["version_activa"], [len(v["campos"]) for v in colision["versiones"]]), (2, [1, 2]))
            self.assertEqual([item["nombre"] for item in catalogo.listar(EMAIL)], ["Colisión", "Robo", "Sin clasificar"])
            # Otra cuenta tiene su propio catálogo.
            self.assertIsNone(catalogo.listar("otra@ejemplo.test")[0]["version_activa"])
        finally:
            motor.dispose()


if __name__ == "__main__":
    unittest.main()
