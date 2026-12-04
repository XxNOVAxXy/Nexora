"""Correos vistos en Nexora (Alembic 0015): por usuario y cuenta, con corte inicial y «Marcar todos como vistos».

Es un estado propio de Nexora: el buzón (IMAP) no se toca. Qué correo es PENDIENTE (no visto o «Sin extraer») lo decide la
pantalla con estos datos y los estados de extracción (ver src/services/pendientesCorreo.ts y sus pruebas).
"""

from __future__ import annotations

import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.app import main
from backend.app.db import Base, CorreoVisto, crear_motor
from backend.app.repos import vistos
from backend.app.repos.vistos import VistosDb, VistosJson

CUENTA = "a1b2c3d4e5f60718"
OTRA_CUENTA = "ffffffffffffffff"
LARGO = "x" * 300 + "@servidor"


class _Comun:
    """Las mismas pruebas para el archivo (modo json) y la tabla (modo db)."""

    repo: object

    def test_el_corte_inicial_se_pone_una_vez_y_vale_para_todos_los_usuarios(self) -> None:
        primero = vistos.estado(self.repo, 5, CUENTA)
        time.sleep(1.1)
        segundo = vistos.estado(self.repo, 7, CUENTA)
        self.assertEqual(primero["corte"], segundo["corte"])
        self.assertEqual((primero["vistos"], primero["cuentaId"]), ([], CUENTA))

    def test_abrir_marca_solo_para_ese_usuario_y_esa_cuenta(self) -> None:
        self.repo.marcar(5, CUENTA, vistos.limpiar_ids(["<a@x>", "<a@x>", "", "*", "<b@x>"]))
        self.repo.marcar(5, CUENTA, ["<a@x>"])  # abrirlo otra vez no duplica
        self.assertEqual(sorted(vistos.estado(self.repo, 5, CUENTA)["vistos"]), ["<a@x>", "<b@x>"])
        self.assertEqual(vistos.estado(self.repo, 7, CUENTA)["vistos"], [])
        self.assertEqual(vistos.estado(self.repo, 5, OTRA_CUENTA)["vistos"], [])

    def test_un_message_id_largo_se_recorta_igual_que_en_la_pantalla(self) -> None:
        self.repo.marcar(5, CUENTA, vistos.limpiar_ids([LARGO]))
        self.assertEqual(vistos.estado(self.repo, 5, CUENTA)["vistos"], [LARGO[:255]])

    def test_marcar_todos_mueve_solo_el_corte_de_ese_usuario(self) -> None:
        inicial = vistos.estado(self.repo, 5, CUENTA)["corte"]
        self.repo.marcar(5, CUENTA, ["<a@x>"])
        time.sleep(1.1)
        self.repo.marcar_todos(5, CUENTA)
        propio = vistos.estado(self.repo, 5, CUENTA)
        self.assertGreater(propio["corte"], inicial)
        self.assertEqual(propio["vistos"], [], "el corte cubre lo abierto antes")
        self.assertEqual(vistos.estado(self.repo, 7, CUENTA)["corte"], inicial)


class VistosJsonTests(_Comun, unittest.TestCase):
    def setUp(self) -> None:
        self.directorio = tempfile.TemporaryDirectory()
        self.repo = VistosJson(Path(self.directorio.name) / "correos_vistos.json")

    def tearDown(self) -> None:
        self.directorio.cleanup()


class VistosDbTests(_Comun, unittest.TestCase):
    def setUp(self) -> None:
        self.motor = crear_motor("sqlite://")
        Base.metadata.create_all(self.motor)
        self.repo = VistosDb(sessionmaker(self.motor))

    def tearDown(self) -> None:
        self.motor.dispose()

    def test_un_renglon_por_correo_y_el_corte_con_asterisco(self) -> None:
        vistos.estado(self.repo, 5, CUENTA)
        self.repo.marcar(5, CUENTA, ["<a@x>"])
        with self.repo.sesiones.begin() as sesion:
            filas = sorted((f.usuario_id, f.message_id, len(f.huella)) for f in sesion.query(CorreoVisto).all())
        self.assertEqual(filas, [(-1, "*", 64), (5, "<a@x>", 64)])


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directorio = tempfile.TemporaryDirectory()
        self.repo = VistosJson(Path(self.directorio.name) / "correos_vistos.json")
        self.usuario = {"id": 5, "usuario": "mike", "rol": "operador"}
        self.parches = [patch.object(main.repositorios, "correos_vistos", self.repo),
                        patch.object(main, "_cuenta_correo", lambda: "estados@empresa.com"),
                        patch("backend.app.contexto_usuario.usuario_actual", lambda: self.usuario)]
        for parche in self.parches:
            parche.start()
        self.cliente = TestClient(main.app)

    def tearDown(self) -> None:
        for parche in reversed(self.parches):
            parche.stop()
        self.directorio.cleanup()

    def test_abrir_marcar_todos_y_usuarios_separados(self) -> None:
        inicial = self.cliente.get("/api/correos/vistos").json()
        self.assertEqual(inicial["vistos"], [])
        self.assertEqual(inicial["cuentaId"], main.cuenta_id("estados@empresa.com"))
        self.assertLessEqual(abs(datetime.fromisoformat(inicial["corte"]).timestamp() - time.time()), 5)
        abierto = self.cliente.post("/api/correos/vistos", json={"mensajes": ["<a@x>"]}).json()
        self.assertEqual(abierto["vistos"], ["<a@x>"])
        # Otro usuario no ve lo que abrió Mike.
        self.usuario = {"id": 9, "usuario": "ana", "rol": "operador"}
        self.assertEqual(self.cliente.get("/api/correos/vistos").json()["vistos"], [])
        self.usuario = {"id": 5, "usuario": "mike", "rol": "operador"}
        time.sleep(1.1)
        todos = self.cliente.post("/api/correos/vistos/todos").json()
        self.assertGreater(todos["corte"], inicial["corte"])
        self.usuario = {"id": 9, "usuario": "ana", "rol": "operador"}
        self.assertEqual(self.cliente.get("/api/correos/vistos").json()["corte"], inicial["corte"])

    def test_sin_sesion_es_el_usuario_sistema_y_no_toca_el_buzon(self) -> None:
        self.usuario = {"id": None, "usuario": "sistema", "rol": "admin", "sistema": True}
        with patch.object(main.correo, "marcar_leido", create=True) as buzon:
            self.cliente.post("/api/correos/vistos", json={"mensajes": ["<a@x>"]})
        buzon.assert_not_called()
        self.assertEqual(self.repo.vistos(0, main.cuenta_id("estados@empresa.com")), ["<a@x>"])

    def test_limites(self) -> None:
        self.assertEqual(self.cliente.post("/api/correos/vistos", json={"mensajes": ["m"] * 501}).status_code, 422)


class FechasTests(unittest.TestCase):
    def test_el_corte_viene_en_utc_con_zona(self) -> None:
        with tempfile.TemporaryDirectory() as directorio:
            corte = vistos.estado(VistosJson(Path(directorio) / "v.json"), 0, CUENTA)["corte"]
        self.assertTrue(corte.endswith("+00:00"))
        self.assertLess(abs(datetime.fromisoformat(corte) - datetime.fromisoformat(corte)), timedelta(seconds=1))


if __name__ == "__main__":
    unittest.main()
