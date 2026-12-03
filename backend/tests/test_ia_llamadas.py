"""Punto 2: registro de llamadas a la IA (tabla ia_llamadas, Alembic 0012), con el SDK real contra un Gemini simulado.

Un renglón por intento con proveedor, modelo, operación, milisegundos, resultado, código de error, estado HTTP y tokens.
Nunca el contenido del documento, el prompt, la respuesta ni la API key.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.app import gemini as modulo_gemini
from backend.app import main
from backend.app.db import Base, IaLlamada, crear_motor
from backend.app.gemini import GeminiSettings, configurar_registro, rehabilitar_modelo
from backend.app.repos.ia import LlamadasIaDb, LlamadasIaJson, limpiar, resumir
from backend.tests.gemini_falso import ServidorGeminiFalso

CLAVE = "AIzaClaveSimulada-1234567890"
PDF = b"%PDF-1.4\nCONTENIDO-SECRETO-DEL-DOCUMENTO\n%%EOF"
CLASIFICACION = '{"codigo": "EC", "confianza": 0.9, "aseguradora": "Aseguradora", "motivo": "estado de cuenta"}'
TIPOS = [{"codigo": "EC", "nombre": "Estado de cuenta"}]


class _ConServidor(unittest.TestCase):
    def setUp(self) -> None:
        self.directorio = tempfile.TemporaryDirectory()
        raiz = Path(self.directorio.name)
        (raiz / "gemini.json").write_text(json.dumps({"apiKey": CLAVE, "model": "modelo-a", "enabled": True}), encoding="utf-8")
        self.ajustes = GeminiSettings(raiz / "gemini.json")
        self.registro = LlamadasIaJson(raiz / "ia_llamadas.json")
        self.anterior = modulo_gemini._registro
        configurar_registro(self.registro)
        rehabilitar_modelo()
        self.servidor = ServidorGeminiFalso(modelos=[{"id": "modelo-a"}, {"id": "modelo-b"}], respuesta=CLASIFICACION).__enter__()
        self.entorno = patch.dict(os.environ, {"GEMINI_BASE_URL": self.servidor.url, "GEMINI_FALLBACK_MODELS": ""})
        self.entorno.start()

    def tearDown(self) -> None:
        self.entorno.stop()
        self.servidor.__exit__()
        configurar_registro(self.anterior)
        rehabilitar_modelo()
        self.directorio.cleanup()

    def clasificar(self) -> dict:
        return self.ajustes.clasificar_documento(PDF, "application/pdf", "estado.pdf", TIPOS)


class RegistroPorIntentoTests(_ConServidor):
    def test_un_renglon_por_intento_con_codigo_estado_y_tokens(self) -> None:
        self.servidor.guion = {"modelo-a": [503, 200]}
        self.assertEqual(self.clasificar()["codigo"], "EC")
        llamadas = list(reversed(self.registro.recientes()))
        self.assertEqual([(l["modelo"], l["operacion"], l["intento"], l["resultado"], l["codigo"], l["estado_http"]) for l in llamadas],
                         [("modelo-a", "clasificacion", 1, "error", "unavailable", 503), ("modelo-a", "clasificacion", 2, "ok", None, None)])
        self.assertEqual(llamadas[1]["detalle"], {"entrada": 120, "salida": 8, "razonamiento": 3})
        self.assertTrue(all(l["proveedor"] == "gemini" and isinstance(l["milisegundos"], int) for l in llamadas))

    def test_nunca_guarda_contenido_prompt_respuesta_ni_llave(self) -> None:
        self.servidor.guion = {"modelo-a": [200]}
        self.clasificar()
        texto = self.registro.ruta.read_text(encoding="utf-8")
        for secreto in (CLAVE, "CONTENIDO-SECRETO", "estado.pdf", "Estado de cuenta", "Aseguradora", "%PDF"):
            self.assertNotIn(secreto, texto)
        renglon = json.loads(texto)["llamadas"][0]
        self.assertEqual(set(renglon), {"fecha", "proveedor", "modelo", "operacion", "intento", "milisegundos", "resultado", "codigo", "estado_http", "detalle"})

    def test_limpiar_descarta_cualquier_otro_campo(self) -> None:
        limpio = limpiar({"modelo": "m", "resultado": "ok", "apiKey": CLAVE, "prompt": "x", "detalle": {"entrada": 1, "texto": "secreto"}})
        self.assertNotIn(CLAVE, json.dumps(limpio))
        self.assertEqual(limpio["detalle"], {"entrada": 1})

    def test_prueba_de_conexion_y_lista_de_modelos_tambien_se_registran(self) -> None:
        self.servidor.guion = {"modelo-a": [200], "modelo-x": [404]}
        self.ajustes.probar(None, "modelo-a")
        self.ajustes.probar(None, "modelo-x")
        self.ajustes.modelos()
        llamadas = list(reversed(self.registro.recientes()))
        self.assertEqual([(l["modelo"], l["operacion"], l["resultado"], l["codigo"], l["estado_http"]) for l in llamadas],
                         [("modelo-a", "prueba", "ok", None, None), ("modelo-x", "prueba", "error", "model_unavailable", 404),
                          ("(lista de modelos)", "modelos", "ok", None, None)])

    def test_si_el_registro_falla_la_llamada_sigue(self) -> None:
        class Roto:
            def registrar(self, _llamada: dict) -> None:
                raise OSError("disco lleno")
        configurar_registro(Roto())
        self.servidor.guion = {"modelo-a": [200]}
        self.assertEqual(self.clasificar()["codigo"], "EC")

    def test_endpoint_resume_por_modelo(self) -> None:
        self.servidor.guion = {"modelo-a": [503, 200]}
        self.clasificar()
        with patch.object(main, "gemini", self.ajustes), patch.object(main.repositorios, "ia_llamadas", self.registro):
            r = TestClient(main.app).get("/api/gemini/llamadas?dias=7")
        self.assertEqual(r.status_code, 200, r.text)
        resumen = r.json()["resumen"]
        self.assertEqual(len(resumen), 1)
        fila = resumen[0]
        self.assertEqual((fila["modelo"], fila["llamadas"], fila["exitos"], fila["tasa_exito"], fila["errores"]), ("modelo-a", 2, 1, 0.5, {"unavailable": 1}))
        self.assertIsInstance(fila["ms_promedio"], int)
        self.assertEqual(len(r.json()["recientes"]), 2)
        self.assertNotIn(CLAVE, r.text)


class ResumenTests(unittest.TestCase):
    def test_tasa_promedios_y_errores(self) -> None:
        llamadas = [limpiar({"modelo": "a", "resultado": "ok", "milisegundos": 100}), limpiar({"modelo": "a", "resultado": "error", "codigo": "unavailable", "milisegundos": 300}),
                    limpiar({"modelo": "a", "resultado": "error", "codigo": "unavailable", "milisegundos": 200}), limpiar({"modelo": "b", "resultado": "error", "codigo": "model_unavailable"})]
        a, b = resumir(llamadas)
        self.assertEqual((a["modelo"], a["llamadas"], a["exitos"], a["tasa_exito"], a["ms_promedio"], a["ms_promedio_ok"], a["errores"]),
                         ("a", 3, 1, 0.333, 200, 100, {"unavailable": 2}))
        self.assertEqual((b["tasa_exito"], b["ms_promedio_ok"], b["errores"]), (0.0, None, {"model_unavailable": 1}))


class RegistroEnBaseDeDatosTests(unittest.TestCase):
    def setUp(self) -> None:
        self.motor = crear_motor("sqlite://")
        Base.metadata.create_all(self.motor, tables=[IaLlamada.__table__])
        self.repo = LlamadasIaDb(sessionmaker(self.motor))

    def test_registra_resume_y_filtra_por_fecha(self) -> None:
        self.repo.registrar({"modelo": "m", "operacion": "extraccion", "resultado": "ok", "milisegundos": 50, "detalle": {"entrada": 5}})
        self.repo.registrar({"modelo": "m", "resultado": "error", "codigo": "timeout", "milisegundos": 30000, "estado_http": None})
        recientes = self.repo.recientes(10)
        self.assertEqual([(r["resultado"], r["codigo"]) for r in recientes], [("error", "timeout"), ("ok", None)])
        self.assertEqual(recientes[1]["detalle"], {"entrada": 5})
        resumen = self.repo.resumen(datetime.now(timezone.utc) - timedelta(days=1))
        self.assertEqual((resumen[0]["llamadas"], resumen[0]["tasa_exito"], resumen[0]["errores"]), (2, 0.5, {"timeout": 1}))
        self.assertEqual(self.repo.resumen(datetime.now(timezone.utc) + timedelta(days=1)), [])


if __name__ == "__main__":
    unittest.main()
