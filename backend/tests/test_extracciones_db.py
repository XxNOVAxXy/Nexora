from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import sqlalchemy as sa
from cryptography.fernet import Fernet

from backend.app.almacenamiento import crear_repositorios
from backend.app.db import Base, Documento, crear_motor, fabrica_sesiones
from backend.app.extracciones import (
    AlmacenExtracciones,
    CampoExtraGuardado,
    ConflictoVersion,
    GuardarExtraccionRequest,
    ResumenGuardado,
    TipoDocumentoGuardado,
    cuenta_id,
)
from backend.app.repos.db import CuentasDb, DocumentosDb, EnviosDb
from backend.app.repos.extracciones_db import AlmacenExtraccionesDb
from backend.app.savedata import EnvioRequest, RespuestaSaveData, ServicioEnvio, historial_envios
from backend.app.seguridad import Cifrador

EMAIL = "operador@empresa.com"


def solicitud_poliza(version_base: int | None = None, *, estado: str = "borrador", valor_poliza: str = "POL-100") -> GuardarExtraccionRequest:
    return GuardarExtraccionRequest(
        filename="poliza.pdf",
        attachmentId="att-1",
        estado=estado,
        version_base=version_base,
        resumen=ResumenGuardado(),
        transacciones=[],
        campos_extra=[CampoExtraGuardado(id="c-poliza", nombre="Poliza", valor=valor_poliza, alcance="documento", origen="manual")],
        tipo_documento=TipoDocumentoGuardado(tipo_id="tipo-a", codigo="A", nombre="Autos", contable=False, modo="manual"),
    )


class TestAlmacenExtraccionesDb(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self.motor = crear_motor("sqlite://")
        Base.metadata.create_all(self.motor)
        self.sesiones = fabrica_sesiones(self.motor)
        self.llave = Fernet.generate_key().decode()
        self.cuentas = CuentasDb(self.sesiones, Cifrador(self.llave))
        self.documentos = DocumentosDb(self.sesiones, self.cuentas)
        self.envios_db = EnviosDb(self.sesiones, self.cuentas)
        self.almacen = AlmacenExtraccionesDb(self.sesiones, self.cuentas, envios=self.envios_db)

    def tearDown(self) -> None:
        self.motor.dispose()
        self.tmp.cleanup()

    def test_guardar_obtener_actualizar_listar_sin_escribir_archivos(self) -> None:
        guardado = self.almacen.guardar(EMAIL, "m1", "1", solicitud_poliza())
        self.assertEqual(guardado["version"], 1)
        self.assertEqual(guardado["estado"], "borrador")
        self.assertNotIn("cuenta", guardado)

        leido = self.almacen.obtener(EMAIL, "m1", "1")
        self.assertIsNotNone(leido)
        self.assertEqual(leido["campos_extra"][0]["valor"], "POL-100")

        # Conflicto de versión optimista
        with self.assertRaises(ConflictoVersion):
            self.almacen.guardar(EMAIL, "m1", "1", solicitud_poliza(version_base=None))

        actualizado = self.almacen.guardar(EMAIL, "m1", "1", solicitud_poliza(version_base=1, estado="revisado", valor_poliza="POL-200"))
        self.assertEqual(actualizado["version"], 2)
        self.assertEqual(actualizado["estado"], "revisado")

        listado = self.almacen.listar(EMAIL)
        self.assertEqual(len(listado), 1)
        self.assertEqual((listado[0]["messageId"], listado[0]["partId"], listado[0]["version"]), ("m1", "1", 2))

        # No creó archivos en disco
        self.assertEqual(list(self.raiz.rglob("*.json")), [])

    def test_convive_con_documentos_db_sin_pisar_recepcion_ni_datos(self) -> None:
        # 1) Recepción crea la fila en nexora_documentos con recepcion/ruta/sha256
        self.documentos.actualizar(EMAIL, "m1", "2", lambda _prev: {
            "nombre": "Ana Aut.pdf",
            "ruta": "originales/abc.pdf",
            "sha256": "a" * 64,
            "diagnostico": {"codigo": "ok", "mensaje": "OK"},
        })
        # 2) Extracción guarda en nexora_documentos.datos
        self.almacen.guardar(EMAIL, "m1", "2", solicitud_poliza())
        # 3) Recepción vuelve a actualizar el estado del documento
        self.documentos.actualizar(EMAIL, "m1", "2", lambda prev: {**(prev or {}), "proceso": {"estado": "extraido", "motivo": None}})

        with self.sesiones() as sesion:
            fila = sesion.scalars(sa.select(Documento)).one()
            self.assertEqual(fila.ruta_original, "originales/abc.pdf")
            self.assertEqual(fila.sha256, "a" * 64)
            self.assertEqual(fila.recepcion["diagnostico"]["codigo"], "ok")
            self.assertEqual(fila.datos["campos_extra"][0]["valor"], "POL-100")

    def test_integracion_con_servicio_envio_e_historial(self) -> None:
        self.almacen.guardar(EMAIL, "m1", "1", solicitud_poliza(estado="revisado"))
        servicio = ServicioEnvio(
            self.almacen,
            lambda: "http://savedata.test/SaveData",
            cliente=lambda _u, _c, _t: RespuestaSaveData("exito", 200, '{"code": 200}', "OK"),
        )
        respuesta, _intento, doc = servicio.enviar(EMAIL, "m1", "1", EnvioRequest(sucursal=1, articulo="A", version_base=1))
        self.assertEqual(respuesta.resultado, "exito")
        self.assertEqual(doc["estado"], "enviado")
        historial = historial_envios(self.almacen, EMAIL)
        self.assertEqual(len(historial), 1)
        self.assertEqual(historial[0]["ultimo"]["resultado"], "exito")

    def test_importa_json_previos_una_vez_y_borra_archivo_local(self) -> None:
        # Simula una extracción previa guardada en disco con el formato antiguo
        extracciones_dir = self.raiz / "extracciones"
        almacen_json = AlmacenExtracciones(extracciones_dir)
        almacen_json.guardar(EMAIL, "m-prev", "1", solicitud_poliza(valor_poliza="POL-LEGACY"))
        archivo_esperado = extracciones_dir / cuenta_id(EMAIL) / "m-prev__1.json"
        self.assertTrue(archivo_esperado.exists())

        # Al inicializar AlmacenExtraccionesDb con importar_desde, migra a BD y borra el archivo local
        almacen_db = AlmacenExtraccionesDb(self.sesiones, self.cuentas, envios=self.envios_db, importar_desde=extracciones_dir)
        self.assertFalse(archivo_esperado.exists())
        leido = almacen_db.obtener(EMAIL, "m-prev", "1")
        self.assertIsNotNone(leido)
        self.assertEqual(leido["campos_extra"][0]["valor"], "POL-LEGACY")

        # Archivo dañado no rompe el arranque y se conserva en disco
        danado = extracciones_dir / cuenta_id(EMAIL) / "roto__1.json"
        danado.parent.mkdir(parents=True, exist_ok=True)
        danado.write_text("{invalido", encoding="utf-8")
        self.assertEqual(almacen_db.importar_json_previos(extracciones_dir), 0)
        self.assertTrue(danado.exists())

    def test_crear_repositorios_modo_db_usa_almacen_db(self) -> None:
        db_file = self.raiz / "test.sqlite"
        motor = crear_motor(f"sqlite:///{db_file.as_posix()}")
        Base.metadata.create_all(motor)
        motor.dispose()

        extracciones_dir = self.raiz / "extracciones"
        repos = crear_repositorios(
            "db",
            almacen=AlmacenExtracciones(extracciones_dir),
            documentos_path=self.raiz / "docs",
            eventos_path=self.raiz / "ev",
            database_url=f"sqlite:///{db_file.as_posix()}",
            llave_cifrado=self.llave,
        )
        try:
            self.assertIsInstance(repos.extracciones, AlmacenExtraccionesDb)
            repos.extracciones.guardar(EMAIL, "m-repo", "1", solicitud_poliza())
            self.assertFalse(extracciones_dir.exists())
            self.assertEqual(len(repos.extracciones.listar(EMAIL)), 1)
        finally:
            if repos.motor is not None:
                repos.motor.dispose()
