"""Punto 9: intervalo del ciclo automático editable desde la pantalla, guardado en el backend y aplicado sin reiniciar."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.automatico import ExtractorAutomatico, IntervaloInvalido, ProgramacionAutomatico, minutos_de
from backend.app.extracciones import AlmacenExtracciones
from backend.tests.test_automatico import GeminiFalso, GmailFalso


class Programacion(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ruta = Path(self.tmp.name) / "programacion.json"

    def test_sin_guardar_usa_el_valor_inicial_del_entorno(self) -> None:
        programacion = ProgramacionAutomatico(self.ruta, 7)
        self.assertEqual(programacion.leer(), {"intervalo_minutos": 7.0, "origen": "inicial", "actualizado": None})

    def test_lo_guardado_manda_sobre_el_valor_inicial_y_sobrevive_al_reinicio(self) -> None:
        ProgramacionAutomatico(self.ruta, 20).guardar(90)
        reiniciado = ProgramacionAutomatico(self.ruta, 20)
        self.assertEqual((reiniciado.minutos(), reiniciado.leer()["origen"]), (90.0, "guardado"))
        self.assertEqual(json.loads(self.ruta.read_text(encoding="utf-8"))["intervalo_minutos"], 90.0)

    def test_limites_de_1_minuto_a_24_horas(self) -> None:
        programacion = ProgramacionAutomatico(self.ruta, 20)
        for valido in (1, 1440, 2.5):
            self.assertEqual(programacion.guardar(valido)["intervalo_minutos"], float(valido))
        for invalido in (0.5, 0, -3, 1441):
            with self.assertRaises(IntervaloInvalido):
                programacion.guardar(invalido)
        self.assertEqual(programacion.minutos(), 2.5)

    def test_archivo_danado_usa_el_inicial(self) -> None:
        self.ruta.write_text("{no es json", encoding="utf-8")
        self.assertEqual(ProgramacionAutomatico(self.ruta, 15).leer()["origen"], "inicial")
        self.ruta.write_text(json.dumps({"intervalo_minutos": 99999}), encoding="utf-8")
        self.assertEqual(ProgramacionAutomatico(self.ruta, 15).minutos(), 15.0)

    def test_unidades(self) -> None:
        self.assertEqual((minutos_de(2, "horas"), minutos_de(45, "minutos")), (120.0, 45.0))
        with self.assertRaises(IntervaloInvalido):
            minutos_de(1, "dias")


class GmailQueCuenta(GmailFalso):
    def __init__(self) -> None:
        super().__init__()
        self.ciclos = 0
        self.ciclo = threading.Event()

    def profile(self):  # type: ignore[override]
        self.ciclos += 1
        self.ciclo.set()
        return super().profile()


class EnCaliente(unittest.TestCase):
    """El hilo real del ciclo (reloj real): el cambio de intervalo aplica sin reiniciar y sin correr un ciclo extra."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.gmail = GmailQueCuenta()
        self.programacion = ProgramacionAutomatico(None, 10)
        self.extractor = ExtractorAutomatico(Path(self.tmp.name) / "automatico", self.gmail, GeminiFalso(), AlmacenExtracciones(Path(self.tmp.name) / "e"),
                                             programacion=self.programacion)

    def tearDown(self) -> None:
        self.extractor.detener(espera=2)
        self.tmp.cleanup()

    def esperar_ciclo(self, segundos: float) -> bool:
        resultado = self.gmail.ciclo.wait(segundos)
        self.gmail.ciclo.clear()
        return resultado

    def test_cambiar_el_intervalo_reprograma_sin_ciclo_extra_y_aplica_en_el_siguiente(self) -> None:
        self.extractor.iniciar()
        self.assertTrue(self.esperar_ciclo(5))
        time.sleep(0.2)
        inicio = self.extractor._ultimo_inicio
        assert inicio is not None
        self.assertEqual(self.extractor._proxima, inicio + timedelta(minutes=10))
        # De 10 a 5 minutos: la próxima se recalcula y no corre ningún ciclo por el cambio.
        self.programacion.guardar(5)
        self.extractor.reprogramar()
        self.assertFalse(self.esperar_ciclo(0.8))
        self.assertEqual(self.extractor._proxima, inicio + timedelta(minutes=5))
        self.assertEqual(self.gmail.ciclos, 1)
        # Un intervalo ya cumplido (aquí, menos de un segundo; la pantalla exige al menos 1 minuto) corre el siguiente ciclo ya.
        self.programacion._memoria = 0.005
        self.extractor.reprogramar()
        self.assertTrue(self.esperar_ciclo(5))
        self.assertGreaterEqual(self.gmail.ciclos, 2)

    def test_revisar_ahora_sigue_adelantando_el_ciclo(self) -> None:
        self.extractor.iniciar()
        self.assertTrue(self.esperar_ciclo(5))
        time.sleep(0.2)
        self.assertTrue(self.extractor.revisar_ahora())
        self.assertTrue(self.esperar_ciclo(5))


class Api(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for parche in (patch.object(main.programacion, "ruta", Path(self.tmp.name) / "programacion.json"), patch.object(main, "gmail", GmailFalso()),
                       patch.object(main.automatico, "gmail", GmailFalso()), patch.object(main.automatico, "raiz", Path(self.tmp.name) / "automatico")):
            parche.start()
            self.addCleanup(parche.stop)
        self.api = TestClient(main.app)

    def test_guardar_en_horas_y_leerlo_en_el_estado(self) -> None:
        self.assertEqual(self.api.get("/api/automatico/estado").json()["intervalo_origen"], "inicial")
        r = self.api.put("/api/automatico/intervalo", json={"valor": 2, "unidad": "horas"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["intervalo_minutos"], r.json()["intervalo_origen"]), (120.0, "guardado"))
        self.assertEqual(main.automatico.intervalo_minutos, 120.0)

    def test_fuera_de_rango_da_422_y_no_cambia(self) -> None:
        self.api.put("/api/automatico/intervalo", json={"valor": 30, "unidad": "minutos"})
        for cuerpo in ({"valor": 0.5, "unidad": "minutos"}, {"valor": 25, "unidad": "horas"}, {"valor": 0, "unidad": "minutos"}, {"valor": 5, "unidad": "dias"}):
            with self.subTest(cuerpo=cuerpo):
                self.assertEqual(self.api.put("/api/automatico/intervalo", json=cuerpo).status_code, 422)
        self.assertEqual(main.automatico.intervalo_minutos, 30.0)

    def test_las_cuentas_imap_usan_la_misma_programacion(self) -> None:
        with patch.object(main.gestor_imap, "reprogramar") as reprogramar:
            self.api.put("/api/automatico/intervalo", json={"valor": 45, "unidad": "minutos"})
        reprogramar.assert_called_once()
        datos = main.DatosCuentaImap(id="imap-x", correo="x@example.com", servidor="imap.example.com", puerto=993, seguridad="ssl", usuario="x", contrasena="c")
        _cliente, extractor, _correo = main.gestor_imap._crear(datos)
        self.assertIs(extractor.programacion, main.programacion)
        self.assertEqual(extractor.intervalo_minutos, 45.0)


if __name__ == "__main__":
    unittest.main()
