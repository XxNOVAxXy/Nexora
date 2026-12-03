"""Punto 3: un modelo que da 404 o está retirado se guarda como no disponible (tabla ia_modelos_descartados, Alembic
0013), no solo en memoria. Se limpia al cambiar de llave o de proveedor. Gemini SIMULADO (servidor HTTP local)."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy.orm import sessionmaker

from backend.app import gemini as modulo
from backend.app.db import Base, IaModeloDescartado, crear_motor
from backend.app.gemini import GeminiRequestError, GeminiSettings, configurar_descartados, modelos_descartados, rehabilitar_modelo
from backend.app.repos.ia import DescartadosIaDb, DescartadosIaJson
from backend.tests.gemini_falso import ServidorGeminiFalso

CLAVE = "AIzaClaveSimulada-1234567890"
PDF = b"%PDF-1.4\nfalso\n%%EOF"
CLASIFICACION = '{"codigo": "EC", "confianza": 0.9, "aseguradora": "", "motivo": ""}'
TIPOS = [{"codigo": "EC", "nombre": "Estado de cuenta"}]


class PersistenteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directorio = tempfile.TemporaryDirectory()
        raiz = Path(self.directorio.name)
        self.ruta_config = raiz / "gemini.json"
        self.ruta_config.write_text(json.dumps({"apiKey": CLAVE, "model": "retirado", "enabled": True}), encoding="utf-8")
        self.ruta = raiz / "ia_descartados.json"
        self.anterior = modulo._descartados
        configurar_descartados(DescartadosIaJson(self.ruta))
        self.servidor = ServidorGeminiFalso(modelos=[{"id": "retirado"}, {"id": "respaldo"}], respuesta=CLASIFICACION).__enter__()
        self.servidor.guion = {"retirado": [404], "respaldo": [200]}
        self.entorno = patch.dict(os.environ, {"GEMINI_BASE_URL": self.servidor.url, "GEMINI_FALLBACK_MODELS": "respaldo"})
        self.entorno.start()

    def tearDown(self) -> None:
        self.entorno.stop()
        self.servidor.__exit__()
        configurar_descartados(self.anterior)
        self.directorio.cleanup()

    def clasificar(self) -> None:
        GeminiSettings(self.ruta_config).clasificar_documento(PDF, "application/pdf", "doc.pdf", TIPOS)

    def test_el_404_se_guarda_y_sobrevive_a_un_reinicio(self) -> None:
        self.clasificar()
        self.assertEqual(self.servidor.llamadas_generar(), ["retirado", "respaldo"])
        guardado = json.loads(self.ruta.read_text(encoding="utf-8"))["descartados"]
        self.assertEqual([(v["proveedor"], v["modelo"], v["codigo"]) for v in guardado.values()], [("gemini", "retirado", "model_unavailable")])
        self.assertNotIn(CLAVE, self.ruta.read_text(encoding="utf-8"))
        # «Reinicio»: un repositorio nuevo sobre el mismo archivo (antes la memoria se perdía).
        configurar_descartados(DescartadosIaJson(self.ruta))
        self.clasificar()
        self.assertEqual(self.servidor.llamadas_generar(), ["retirado", "respaldo", "respaldo"])

    def test_otra_key_lo_limpia_la_misma_no(self) -> None:
        self.clasificar()
        ajustes = GeminiSettings(self.ruta_config)
        ajustes.save(None, "retirado")
        self.assertIn("retirado", modelos_descartados())
        ajustes.save(CLAVE + "-nueva", "retirado")
        self.assertEqual(modelos_descartados(), {})

    def test_el_que_ya_no_esta_en_la_lista_queda_retirado(self) -> None:
        self.servidor.modelos = [{"id": "respaldo"}]
        respuesta = GeminiSettings(self.ruta_config).modelos()
        self.assertEqual({m["id"]: (m["existe"], m["descartado"]) for m in respuesta["modelos"]}, {"retirado": (False, True), "respaldo": (True, False)})
        guardado = json.loads(self.ruta.read_text(encoding="utf-8"))["descartados"]
        self.assertEqual([v["codigo"] for v in guardado.values()], ["retirado"])

    def test_todos_descartados_falla_sin_llamar(self) -> None:
        self.servidor.guion = {"retirado": [404], "respaldo": [404]}
        with self.assertRaises(GeminiRequestError):
            self.clasificar()
        antes = len(self.servidor.llamadas_generar())
        configurar_descartados(DescartadosIaJson(self.ruta))
        with self.assertRaises(GeminiRequestError) as capturado:
            self.clasificar()
        self.assertEqual(len(self.servidor.llamadas_generar()), antes)
        self.assertEqual(capturado.exception.code, "model_unavailable")


class BaseDeDatosTests(unittest.TestCase):
    def setUp(self) -> None:
        self.motor = crear_motor("sqlite://")
        self.anterior = modulo._descartados

    def tearDown(self) -> None:
        configurar_descartados(self.anterior)

    def test_descartar_actualiza_y_rehabilitar_por_proveedor(self) -> None:
        Base.metadata.create_all(self.motor, tables=[IaModeloDescartado.__table__])
        repo = DescartadosIaDb(sessionmaker(self.motor))
        repo.descartar("gemini", "a", "404", "model_unavailable")
        repo.descartar("gemini", "a", "ya no está en la lista", "retirado")
        repo.descartar("gemini", "b", "404")
        repo.descartar("otro", "a", "404")
        self.assertEqual(repo.todos("gemini"), {"a": "ya no está en la lista", "b": "404"})
        repo.rehabilitar("gemini", "b")
        self.assertEqual(set(repo.todos("gemini")), {"a"})
        repo.rehabilitar("gemini")
        self.assertEqual((repo.todos("gemini"), set(repo.todos("otro"))), ({}, {"a"}))

    def test_sin_la_tabla_usa_la_memoria_y_no_detiene_nada(self) -> None:
        configurar_descartados(DescartadosIaDb(sessionmaker(self.motor)))
        modulo.descartar_modelo("sin-tabla", "404")
        self.assertIn("sin-tabla", modelos_descartados())
        rehabilitar_modelo()
        self.assertEqual(modelos_descartados(), {})


if __name__ == "__main__":
    unittest.main()
