"""Punto 11: vista de flujo del documento (GET /api/documentos/{message_id}/{part_id}/flujo).

Documento → Campos mapeados → Lo que extrajo la IA → Comparación → Objeto enviado → Estado del envío, igual para
documentos procesados por el ciclo automático y a mano. Gemini y SaveData son dobles de prueba.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.automatico import ExtractorAutomatico
from backend.app.comparaciones import AlmacenComparaciones
from backend.app.extracciones import AlmacenExtracciones
from backend.app.flujo import armar_flujo
from backend.app.originales import AlmacenOriginales
from backend.app.plantilla_campos import AlmacenPlantillas
from backend.app.recepcion import ServicioRecepcion
from backend.app.repos import DocumentosJson, EventosJson
from backend.app.savedata import ServicioEnvio
from backend.app.tipos_documento import AlmacenTipos, TipoRequest
from backend.tests.test_automatico import EMAIL, INICIO
from backend.tests.test_comparacion_automatica import GeminiConfigurable
from backend.tests.test_envio_automatico import URL, SaveDataFalso
from backend.tests.test_recepcion import GmailConArchivos
from backend.tests.test_reglas_sin_ia import LINEAS_AUTO, campos_auto, pdf_auto


class FlujoApi(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        raiz = Path(self.tmp.name)
        self.modo = patch.dict(os.environ, {"NEXORA_MODO_PREDETERMINADO": "manual"})
        self.modo.start()
        self.gmail = GmailConArchivos()
        self.gemini = GeminiConfigurable()
        self.savedata = SaveDataFalso()
        self.almacen = AlmacenExtracciones(raiz / "extracciones")
        self.comparaciones = AlmacenComparaciones(raiz / "comparaciones")
        plantillas = AlmacenPlantillas(raiz / "plantillas")
        self.tipos = AlmacenTipos(raiz / "tipos", plantillas)
        self.autos = next(tipo for tipo in self.tipos.leer(EMAIL) if tipo["codigo"] == "A")
        self.tipos.guardar_tipo(EMAIL, TipoRequest.model_validate({**self.autos, "campos": campos_auto(), "seccion": {"nombre": "Coberturas"}, "modo": "manual"}), self.autos["id"])
        self.recepcion = ServicioRecepcion(DocumentosJson(raiz / "d"), EventosJson(raiz / "e"), AlmacenOriginales(raiz / "o"))
        self.envios = ServicioEnvio(self.almacen, lambda: URL, cliente=self.savedata, tipo_de=lambda email, doc: self.tipos.obtener(email, (doc.get("tipo_documento") or {}).get("tipo_id")))
        self.extractor = ExtractorAutomatico(raiz / "automatico", self.gmail, self.gemini, self.almacen, reloj=lambda: INICIO, recepcion=self.recepcion, plantillas=plantillas,
                                             tipos=self.tipos, envios=self.envios, comparaciones=self.comparaciones)
        with patch.object(ExtractorAutomatico, "revisar_ahora", return_value=True):
            self.extractor.configurar(EMAIL, True)
        self.extractor.configurar_envio(EMAIL, True, False)
        for parche in (patch.object(main, "automatico", self.extractor), patch.object(main, "almacen", self.almacen), patch.object(main, "recepcion", self.recepcion),
                       patch.object(main, "comparaciones", self.comparaciones), patch.object(main, "envios", self.envios), patch.object(main, "correo", self.gmail)):
            parche.start()
            self.addCleanup(parche.stop)
        self.api = TestClient(main.app)

    def tearDown(self) -> None:
        self.extractor.detener(espera=1)
        self.modo.stop()
        self.tmp.cleanup()

    def recibir(self, message_id: str = "m1") -> None:
        self.gmail.correo_con(message_id, [(f"a-{message_id}", pdf_auto(LINEAS_AUTO), "application/pdf", "poliza.pdf")], asunto="Envio de poliza de automovil")
        self.extractor.ejecutar_ciclo()

    def flujo(self, message_id: str = "m1") -> dict[str, Any]:
        r = self.api.get(f"/api/documentos/{message_id}/1/flujo")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["pasos"]

    def test_documento_automatico_enviado_con_el_valor_manual(self) -> None:
        self.recibir()
        pasos = self.flujo()
        self.assertEqual(list(pasos), ["documento", "mapeo", "ia", "comparacion", "objeto", "envio"])
        self.assertEqual((pasos["documento"]["nombre"], pasos["documento"]["origen"], pasos["documento"]["original_disponible"]), ("poliza.pdf", "automatico", True))
        mapeados = {c["nombre"]: c["valor"] for c in pasos["mapeo"]["campos"] if c["alcance"] == "documento"}
        self.assertEqual((pasos["mapeo"]["modo"], pasos["mapeo"]["tipo"]["codigo"], mapeados["Placas"]), ("manual", "A", "XYZ-123-A"))
        ia = {v["nombre"]: v["valor"] for v in pasos["ia"]["valores"]}
        self.assertEqual((pasos["ia"]["fuente"], pasos["ia"]["modelo"], ia["Placas"]), ("comparacion", "gemini-ficticio", "XYZ-123-B"))
        self.assertEqual([s["nombre"] for s in pasos["ia"]["sugerencias"]], ["Color"])
        comparacion = pasos["comparacion"]
        self.assertEqual((comparacion["decision"], comparacion["diferencias"]), ("enviar_con_manual", ["Placas"]))
        self.assertIn("valor manual", comparacion["texto_decision"])
        self.assertEqual((pasos["objeto"]["fuente"], pasos["objeto"]["interno"]["Datos"]["Placas"]), ("envio", "XYZ-123-A"))
        self.assertEqual(pasos["objeto"]["interno"], self.savedata.internos()[-1])  # exactamente lo que recibió SaveData
        self.assertEqual((pasos["envio"]["estado"], len(pasos["envio"]["intentos"]), pasos["envio"]["intentos"][0]["resultado"]), ("enviado", 1, "exito"))

    def test_documento_detenido_para_revision_muestra_la_vista_previa(self) -> None:
        self.tipos.guardar_tipo(EMAIL, TipoRequest.model_validate({**self.tipos.obtener(EMAIL, self.autos["id"]), "si_difiere": "revisar"}), self.autos["id"])
        self.recibir()
        pasos = self.flujo()
        self.assertEqual(pasos["comparacion"]["decision"], "detener")
        self.assertEqual((pasos["objeto"]["fuente"], pasos["objeto"]["interno"]["Datos"]["Placas"]), ("vista_previa", "XYZ-123-A"))
        self.assertEqual(pasos["envio"]["automatico"]["estado"], "requiere_revision")
        self.assertEqual(pasos["envio"]["automatico"]["motivos"], ["La IA difiere en: Placas"])
        self.assertEqual(pasos["envio"]["intentos"], [])

    def test_documento_comparado_a_mano(self) -> None:
        self.gemini.comparar_auto = False
        self.recibir()
        sin_comparar = self.flujo()
        self.assertFalse(sin_comparar["ia"]["disponible"])
        self.assertIn("Comparar con IA", sin_comparar["ia"]["motivo"])
        self.assertFalse(sin_comparar["comparacion"]["disponible"])
        self.assertEqual(self.api.post("/api/extracciones/m1/1/comparar", json={"attachmentId": "a-m1"}).status_code, 200)
        pasos = self.flujo()
        self.assertEqual((pasos["comparacion"]["origen"], pasos["comparacion"]["diferencias"]), ("manual", ["Placas"]))
        self.assertEqual(pasos["comparacion"]["texto_decision"], "Comparación hecha a mano desde la revisión.")

    def test_sin_registro_da_404_e_ids_invalidos_400(self) -> None:
        self.assertEqual(self.api.get("/api/documentos/no-existe/1/flujo").status_code, 404)
        self.assertEqual(self.api.get("/api/documentos/..%2Fx/1/flujo").status_code in (400, 404), True)


class FlujoPuro(unittest.TestCase):
    """armar_flujo con documentos procesados a mano (sin registro del ciclo) y en modo IA."""

    DOC = {"filename": "poliza.pdf", "estado": "revisado", "version": 2, "modelo": "gemini-ficticio", "creado": "2026-11-28T10:00:00+00:00",
           "tipo_documento": {"tipo_id": "t1", "nombre": "Autos", "codigo": "A", "modo": "ia", "encontrados": 2, "total_campos": 2},
           "campos_extra": [{"id": "c1", "nombre": "Placas", "alcance": "documento", "valor": "XYZ"}, {"id": "c2", "nombre": "Cobertura", "alcance": "movimiento"}],
           "transacciones": [{"id": "t", "extras": {"c2": "Robo"}}], "envios": []}

    def test_manual_en_modo_ia_sin_enviar(self) -> None:
        flujo = armar_flujo(message_id="m1", part_id="1", documento=self.DOC, recibido={"nombre": "poliza.pdf", "mime": "application/pdf", "ruta": "x"}, entrada_auto=None,
                            comparacion=None, vista_previa={"interno": {"Id": "m1__1"}, "puede_enviar": True, "motivos": []})
        pasos = flujo["pasos"]
        self.assertEqual(pasos["documento"]["origen"], "manual")
        self.assertEqual([c.get("filas_con_valor") for c in pasos["mapeo"]["campos"]], [None, 1])
        self.assertEqual((pasos["ia"]["fuente"], pasos["ia"]["valores"]), ("extraccion", [{"nombre": "Placas", "valor": "XYZ"}]))
        self.assertIn("modo IA", pasos["comparacion"]["motivo"])
        self.assertEqual((pasos["objeto"]["fuente"], pasos["objeto"]["interno"]), ("vista_previa", {"Id": "m1__1"}))
        self.assertEqual(pasos["envio"]["intentos"], [])

    def test_comparacion_no_disponible_lo_explica(self) -> None:
        doc = {**self.DOC, "tipo_documento": {**self.DOC["tipo_documento"], "modo": "manual"}, "modelo": None}
        flujo = armar_flujo(message_id="m1", part_id="1", documento=doc, recibido=None, entrada_auto={"estado": "extraido"},
                            comparacion={"estado": "no_disponible", "mensaje": "Gemini no esta disponible por ahora (503)."}, vista_previa=None)
        self.assertEqual(flujo["pasos"]["ia"]["motivo"], "La IA no respondió al comparar: Gemini no esta disponible por ahora (503).")
        self.assertEqual(flujo["pasos"]["documento"]["origen"], "automatico")

    def test_sin_extraccion(self) -> None:
        flujo = armar_flujo(message_id="m1", part_id="1", documento=None, recibido={"nombre": "x.pdf"}, entrada_auto=None, comparacion=None, vista_previa=None)
        self.assertFalse(flujo["pasos"]["mapeo"]["disponible"])
        self.assertEqual(flujo["pasos"]["envio"]["estado"], "sin_extraccion")


if __name__ == "__main__":
    unittest.main()
