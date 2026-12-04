"""Puntos 5 y 6 de la IA, con el SDK real (google-genai) contra el Gemini simulado (``gemini_falso.py``) y SQLite.

5. Un renglón por proveedor en la tabla ia_proveedores (Alembic 0014): uno solo activo, la key cifrada, modelo,
   respaldos y estado. Proveedor y modelo quedan fijos al iniciar cada documento (``fijar``) y entran en la llave del
   caché; lo que se guarde mientras corre un ciclo se aplica en el siguiente.
6. 401/403 = «llave inválida»: estado persistente (aviso en pantalla) y un evento; sin reintentos. 503, 429 y tiempo
   agotado se reintentan con espera creciente (1, 3 y 8 s) antes de pasar al respaldo.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.app import gemini as modulo_gemini
from backend.app import main
from backend.app.automatico import ExtractorAutomatico
from backend.app.db import Base, IaProveedor, crear_motor
from backend.app.extracciones import AlmacenExtracciones
from backend.app.gemini import GeminiRequestError, GeminiSettings, _cache_key, configurar_eventos, rehabilitar_modelo
from backend.app.repos.ia import ProveedoresIaDb
from backend.tests.gemini_falso import ServidorGeminiFalso
from backend.tests.pdf_ficticio import pdf_con_texto
from backend.tests.test_automatico import EMAIL, INICIO, GeminiFalso
from backend.tests.test_recepcion import GmailConArchivos

CLAVE = "AIzaClaveSimulada-1234567890"
OTRA_CLAVE = "AIzaOtraClaveSimulada-0987654321"
PDF = b"%PDF-1.4\nCONTENIDO\n%%EOF"
CLASIFICACION = '{"codigo": "EC", "confianza": 0.9, "aseguradora": "Aseguradora", "motivo": "estado de cuenta"}'
TIPOS = [{"codigo": "EC", "nombre": "Estado de cuenta"}]


def repositorio_sqlite() -> tuple[Any, ProveedoresIaDb]:
    motor = crear_motor("sqlite://")
    Base.metadata.create_all(motor, tables=[IaProveedor.__table__])
    return motor, ProveedoresIaDb(sessionmaker(motor))


class RenglonPorProveedorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directorio = tempfile.TemporaryDirectory()
        self.raiz = Path(self.directorio.name)
        self.motor, self.repo = repositorio_sqlite()

    def tearDown(self) -> None:
        self.motor.dispose()
        self.directorio.cleanup()

    def filas(self) -> list[IaProveedor]:
        with self.repo.sesiones.begin() as sesion:
            filas = sesion.query(IaProveedor).order_by(IaProveedor.proveedor).all()
            sesion.expunge_all()
            return filas

    def test_guardar_escribe_un_renglon_activo_con_la_key_cifrada(self) -> None:
        ajustes = GeminiSettings(self.raiz / "gemini.json", almacen=self.repo)
        ajustes.save(CLAVE, "modelo-a", ["modelo-b"])
        [fila] = self.filas()
        self.assertEqual((fila.proveedor, fila.activo, fila.habilitado, fila.modelo, fila.respaldos, fila.estado),
                         ("gemini", True, True, "modelo-a", ["modelo-b"], "sin_probar"))
        self.assertTrue(fila.api_key_cifrada)
        self.assertNotIn(CLAVE, fila.api_key_cifrada)
        self.assertFalse((self.raiz / "gemini.json").exists(), "con la tabla no se escribe el archivo")
        estado = GeminiSettings(self.raiz / "otro.json", almacen=self.repo).status()
        self.assertEqual((estado["configured"], estado["model"], estado["respaldos"], estado["maskedKey"]), (True, "modelo-a", ["modelo-b"], "....7890"))
        # Las demás opciones van en «opciones».
        ajustes.guardar_comparar_auto(False)
        self.assertEqual(self.filas()[0].opciones, {"compararAuto": False})

    def test_uno_solo_activo(self) -> None:
        otro = ProveedoresIaDb(self.repo.sesiones, proveedor="anthropic")
        self.repo.escribir({"model": "modelo-a", "enabled": True})
        otro.escribir({"model": "claude-x", "enabled": True})
        self.assertEqual([(fila.proveedor, fila.activo) for fila in self.filas()], [("anthropic", True), ("gemini", False)])
        self.assertEqual(self.repo.activo(), "anthropic")
        self.repo.escribir({"model": "modelo-a", "enabled": True})
        self.assertEqual([(fila.proveedor, fila.activo) for fila in self.filas()], [("anthropic", False), ("gemini", True)])

    def test_migra_gemini_settings_json_a_la_tabla_y_lo_renombra(self) -> None:
        ruta = self.raiz / "gemini_settings.json"
        de_archivo = GeminiSettings(ruta)
        de_archivo.save(CLAVE, "modelo-a", ["modelo-b"])
        de_archivo.guardar_comparar_auto(False)
        ajustes = GeminiSettings(ruta, almacen=self.repo)
        self.assertTrue(ajustes.migrar_a_base())
        self.assertFalse(ruta.exists())
        self.assertTrue(ruta.with_name("gemini_settings.json.migrado").exists())
        estado = ajustes.status()
        self.assertEqual((estado["configured"], estado["enabled"], estado["model"], estado["respaldos"], estado["compararAuto"]),
                         (True, True, "modelo-a", ["modelo-b"], False))
        self.assertEqual(ajustes._read()["apiKey"], CLAVE)
        self.assertFalse(ajustes.migrar_a_base(), "la segunda vez no hace nada")

    def test_migra_una_key_en_texto_plano_cifrandola(self) -> None:
        ruta = self.raiz / "gemini_settings.json"
        ruta.write_text(json.dumps({"apiKey": CLAVE, "model": "modelo-a", "enabled": True}), encoding="utf-8")
        ajustes = GeminiSettings(ruta, almacen=self.repo)
        self.assertTrue(ajustes.migrar_a_base())
        [fila] = self.filas()
        self.assertNotIn(CLAVE, fila.api_key_cifrada or "")
        self.assertEqual(ajustes._read()["apiKey"], CLAVE)

    def test_sin_la_tabla_usa_el_archivo(self) -> None:
        motor = crear_motor("sqlite://")
        try:
            ajustes = GeminiSettings(self.raiz / "gemini.json", almacen=ProveedoresIaDb(sessionmaker(motor)))
            ajustes.save(CLAVE, "modelo-a")
            self.assertTrue((self.raiz / "gemini.json").exists())
            self.assertEqual(ajustes.status()["model"], "modelo-a")
        finally:
            motor.dispose()


class _ConServidor(unittest.TestCase):
    def setUp(self) -> None:
        self.directorio = tempfile.TemporaryDirectory()
        raiz = Path(self.directorio.name)
        self.motor, self.repo = repositorio_sqlite()
        self.ajustes = GeminiSettings(raiz / "gemini.json", almacen=self.repo)
        self.ajustes.save(CLAVE, "modelo-a", [])
        self.eventos: list[tuple[str, str, dict | None]] = []
        self.eventos_antes = modulo_gemini._eventos
        configurar_eventos(lambda codigo, mensaje, detalle: self.eventos.append((codigo, mensaje, detalle)))
        rehabilitar_modelo()
        self.servidor = ServidorGeminiFalso(modelos=[{"id": "modelo-a"}, {"id": "modelo-b"}], respuesta=CLASIFICACION).__enter__()
        self.entorno = patch.dict(os.environ, {"GEMINI_BASE_URL": self.servidor.url, "GEMINI_FALLBACK_MODELS": "", "IA_ESPERAS_REINTENTO": ""})
        self.entorno.start()

    def tearDown(self) -> None:
        self.entorno.stop()
        self.servidor.__exit__()
        configurar_eventos(self.eventos_antes)
        rehabilitar_modelo()
        self.motor.dispose()
        self.directorio.cleanup()

    def clasificar(self, data: bytes = PDF) -> dict:
        return self.ajustes.clasificar_documento(data, "application/pdf", "estado.pdf", TIPOS)

    def estado_fila(self) -> str:
        with self.repo.sesiones.begin() as sesion:
            return sesion.query(IaProveedor).one().estado


class LlaveInvalidaTests(_ConServidor):
    def test_401_marca_llave_invalida_con_un_evento_y_sin_reintentos(self) -> None:
        self.servidor.guion = {"modelo-a": [401]}
        with self.assertRaises(GeminiRequestError) as capturado:
            self.clasificar()
        self.assertEqual(capturado.exception.code, "llave_invalida")
        self.assertEqual(self.servidor.llamadas_generar(), ["modelo-a"], "401 no se reintenta")
        estado = self.ajustes.status()
        self.assertEqual(estado["estado"], "llave_invalida")
        self.assertIn("Llave inválida", estado["estadoMensaje"])
        self.assertEqual(self.estado_fila(), "llave_invalida")
        self.assertEqual([codigo for codigo, _, _ in self.eventos], ["ia_llave_invalida"])
        self.assertNotIn(CLAVE, json.dumps(self.eventos, ensure_ascii=False))
        # El aviso persiste: otro 401 no repite el evento.
        with self.assertRaises(GeminiRequestError):
            self.clasificar(PDF + b" ")
        self.assertEqual([codigo for codigo, _, _ in self.eventos], ["ia_llave_invalida"])

    def test_403_tambien_es_llave_invalida(self) -> None:
        self.servidor.guion = {"modelo-a": [403]}
        with self.assertRaises(GeminiRequestError) as capturado:
            self.clasificar()
        self.assertEqual((capturado.exception.code, capturado.exception.estado_http), ("llave_invalida", 403))
        self.assertEqual(self.ajustes.status()["estado"], "llave_invalida")

    def test_una_llamada_correcta_quita_el_aviso(self) -> None:
        self.servidor.guion = {"modelo-a": [401, 200]}
        with self.assertRaises(GeminiRequestError):
            self.clasificar()
        self.assertEqual(self.clasificar(PDF + b" ")["codigo"], "EC")
        self.assertEqual(self.ajustes.status()["estado"], "ok")
        self.assertEqual([codigo for codigo, _, _ in self.eventos], ["ia_llave_invalida", "ia_llave_valida"])

    def test_guardar_otra_key_quita_el_aviso(self) -> None:
        self.servidor.guion = {"modelo-a": [401]}
        with self.assertRaises(GeminiRequestError):
            self.clasificar()
        self.ajustes.save(OTRA_CLAVE, "modelo-a")
        self.assertEqual(self.ajustes.status()["estado"], "sin_probar")
        self.assertEqual([codigo for codigo, _, _ in self.eventos], ["ia_llave_invalida", "ia_llave_reemplazada"])

    def test_la_prueba_de_conexion_con_la_key_guardada_tambien_lo_marca(self) -> None:
        self.servidor.guion = {"modelo-a": [403]}
        resultado = self.ajustes.probar(None, "modelo-a")
        self.assertEqual((resultado["ok"], resultado["codigo"]), (False, "llave_invalida"))
        self.assertEqual(self.ajustes.status()["estado"], "llave_invalida")

    def test_una_key_escrita_que_falla_no_marca_la_guardada(self) -> None:
        self.servidor.guion = {"modelo-a": [401]}
        resultado = self.ajustes.probar(OTRA_CLAVE, "modelo-a")
        self.assertEqual((resultado["ok"], resultado["codigo"], resultado["clave"]), (False, "llave_invalida", "escrita"))
        self.assertEqual(resultado["mensaje"], "La llave que escribiste no es válida; la llave guardada no se tocó.")
        self.assertEqual(self.ajustes.status()["estado"], "sin_probar")
        self.assertEqual(self.eventos, [])

    def test_buscar_modelos_con_una_key_escrita_que_falla_lo_dice_y_no_marca_la_guardada(self) -> None:
        for estado in (400, 401, 403):
            with self.subTest(estado=estado):
                self.servidor.estado_lista = estado
                with self.assertRaises(GeminiRequestError) as capturado:
                    self.ajustes.buscar_modelos(OTRA_CLAVE)
                self.assertEqual(capturado.exception.code, "llave_invalida")
                self.assertEqual(str(capturado.exception), "La llave que escribiste no es válida; la llave guardada no se tocó.")
                self.assertEqual(self.ajustes.status()["estado"], "sin_probar")
                self.assertEqual(self.eventos, [])
        # Por la API: mismo mensaje en el detalle y el estado sigue sin aviso.
        self.servidor.estado_lista = 401
        with patch.object(main, "gemini", self.ajustes):
            cliente = TestClient(main.app)
            respuesta = cliente.post("/api/gemini/modelos/buscar", json={"proveedor": "gemini", "apiKey": OTRA_CLAVE})
            estado = cliente.get("/api/gemini/status").json()
        self.assertEqual(respuesta.json()["detail"]["message"], "La llave que escribiste no es válida; la llave guardada no se tocó.")
        self.assertNotIn(OTRA_CLAVE, respuesta.text)
        self.assertEqual(estado["estado"], "sin_probar")

    def test_escribir_la_misma_key_guardada_cuenta_como_la_guardada(self) -> None:
        self.servidor.guion = {"modelo-a": [401]}
        resultado = self.ajustes.probar(f"  {CLAVE}\n", "modelo-a")
        self.assertIn("Llave inválida", resultado["mensaje"])
        self.assertEqual(self.ajustes.status()["estado"], "llave_invalida")

    def test_buscar_modelos_con_la_key_guardada_que_falla_deja_el_aviso(self) -> None:
        self.servidor.estado_lista = 401
        with self.assertRaises(GeminiRequestError) as capturado:
            self.ajustes.buscar_modelos(None)
        self.assertIn("Llave inválida", str(capturado.exception))
        self.assertEqual(self.ajustes.status()["estado"], "llave_invalida")
        self.assertEqual([codigo for codigo, _, _ in self.eventos], ["ia_llave_invalida"])

    def test_la_misma_regla_con_claude(self) -> None:
        from backend.app import anthropic_ia
        from backend.tests.anthropic_falso import ServidorAnthropicFalso, modelo

        with ServidorAnthropicFalso(modelos=[modelo("claude-a")]) as falso, patch.dict(os.environ, {"ANTHROPIC_BASE_URL": falso.url}):
            self.assertTrue(anthropic_ia.base_url().startswith("http://127.0.0.1"))
            self.ajustes.save("sk-ant-api03-Guardada-1234567890", "claude-a", [], proveedor="anthropic")
            falso.estado_lista = 401
            with self.assertRaises(GeminiRequestError) as capturado:
                self.ajustes.buscar_modelos("sk-ant-api03-Escrita-0987654321", proveedor="anthropic")
            self.assertEqual(str(capturado.exception), "La llave que escribiste no es válida; la llave guardada no se tocó.")
            self.assertEqual(self.ajustes.status("anthropic")["estado"], "sin_probar")
            with self.assertRaises(GeminiRequestError):
                self.ajustes.buscar_modelos(None, proveedor="anthropic")
            self.assertEqual(self.ajustes.status("anthropic")["estado"], "llave_invalida")

    def test_la_pantalla_ve_el_estado_y_la_bitacora_el_evento(self) -> None:
        self.servidor.guion = {"modelo-a": [401]}
        with patch.object(main, "gemini", self.ajustes):
            configurar_eventos(lambda codigo, mensaje, detalle: main.recepcion.eventos.registrar(None, etapa="configuracion", codigo=codigo, mensaje=mensaje,
                                                                                                origen="automatico", detalle=detalle))
            with self.assertRaises(GeminiRequestError):
                self.clasificar()
            respuesta = TestClient(main.app).get("/api/gemini/status")
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json()["estado"], "llave_invalida")
        self.assertNotIn(CLAVE, respuesta.text)
        self.assertEqual([evento["codigo"] for evento in main.recepcion.eventos.listar(None, etapa="configuracion")], ["ia_llave_invalida"])


class ReintentosConEsperaTests(_ConServidor):
    def test_503_reintenta_el_mismo_modelo_con_espera_creciente(self) -> None:
        esperas: list[float] = []
        self.servidor.guion = {"modelo-a": [503, 503, 503, 200]}
        with patch.object(modulo_gemini, "_dormir", esperas.append):
            self.assertEqual(self.clasificar()["codigo"], "EC")
        self.assertEqual(self.servidor.llamadas_generar(), ["modelo-a"] * 4)
        self.assertEqual(esperas, [1.0, 3.0, 8.0])

    def test_429_agota_las_esperas_y_pasa_al_respaldo(self) -> None:
        esperas: list[float] = []
        self.ajustes.save(None, "modelo-a", ["modelo-b"])
        self.servidor.guion = {"modelo-a": [429], "modelo-b": [200]}
        with patch.object(modulo_gemini, "_dormir", esperas.append):
            self.assertEqual(self.clasificar()["codigo"], "EC")
        self.assertEqual(self.servidor.llamadas_generar(), ["modelo-a"] * 4 + ["modelo-b"])
        self.assertEqual(esperas, [1.0, 3.0, 8.0])

    def test_tiempo_agotado_se_reintenta_con_espera(self) -> None:
        esperas: list[float] = []
        self.servidor.guion = {"modelo-a": [("lento", 2), 200]}
        with patch.object(modulo_gemini, "_dormir", esperas.append), patch.object(modulo_gemini, "timeout_ms", return_value=500):
            self.assertEqual(self.clasificar()["codigo"], "EC")
        self.assertEqual(esperas, [1.0])
        self.assertEqual(self.servidor.llamadas_generar(), ["modelo-a", "modelo-a"])

    def test_las_esperas_se_configuran(self) -> None:
        esperas: list[float] = []
        self.servidor.guion = {"modelo-a": [503]}
        with patch.dict(os.environ, {"IA_ESPERAS_REINTENTO": "2,5"}), patch.object(modulo_gemini, "_dormir", esperas.append):
            with self.assertRaises(GeminiRequestError) as capturado:
                self.clasificar()
        self.assertEqual(capturado.exception.code, "unavailable")
        self.assertEqual(esperas, [2.0, 5.0])
        self.assertEqual(len(self.servidor.llamadas_generar()), 3)

    def test_404_no_espera(self) -> None:
        esperas: list[float] = []
        self.servidor.guion = {}
        with patch.object(modulo_gemini, "_dormir", esperas.append), self.assertRaises(GeminiRequestError):
            self.clasificar()
        self.assertEqual(esperas, [])


class FijarProveedorYModeloTests(_ConServidor):
    def test_dentro_de_fijar_un_cambio_guardado_no_se_aplica_hasta_el_siguiente(self) -> None:
        self.servidor.guion = {"modelo-a": [200], "modelo-b": [200]}
        with self.ajustes.fijar() as foto:
            self.assertEqual((foto["proveedor"], foto["model"]), ("gemini", "modelo-a"))
            self.clasificar()
            self.ajustes.save(None, "modelo-b", [])
            self.clasificar(PDF + b"2")
            self.assertEqual(self.ajustes.status()["model"], "modelo-a")
        self.assertEqual(self.ajustes.status()["model"], "modelo-b")
        self.clasificar(PDF + b"3")
        self.assertEqual(self.servidor.llamadas_generar(), ["modelo-a", "modelo-a", "modelo-b"])

    def test_la_llave_del_cache_lleva_proveedor_y_modelo(self) -> None:
        self.assertNotEqual(_cache_key(PDF, "modelo-a", (), "gemini"), _cache_key(PDF, "modelo-a", (), "anthropic"))
        self.assertNotEqual(_cache_key(PDF, "modelo-a", (), "gemini"), _cache_key(PDF, "modelo-b", (), "gemini"))
        self.assertTrue(_cache_key(PDF, "modelo-a").startswith("gemini:"))
        # El mismo documento con otro modelo no reutiliza el resultado en caché.
        self.servidor.guion = {"modelo-a": [200], "modelo-b": [200]}
        self.clasificar()
        self.clasificar()
        self.ajustes.save(None, "modelo-b", [])
        self.clasificar()
        self.assertEqual(self.servidor.llamadas_generar(), ["modelo-a", "modelo-b"])


class GeminiQueFija(GeminiFalso):
    """Doble del ciclo que usa la configuración fijada de un GeminiSettings real y anota el modelo de cada documento."""

    def __init__(self, ajustes: GeminiSettings) -> None:
        super().__init__()
        self.ajustes = ajustes
        self.modelos: list[str] = []
        self.al_extraer: Any = None

    def status(self) -> dict[str, Any]:
        return self.ajustes.status()

    def fijar(self) -> Any:
        return self.ajustes.fijar()

    def extract_document(self, data: bytes, mime_type: str, filename: str, forzar: bool = False, campos_solicitados: Any = (), **_: Any) -> dict[str, Any]:
        self.modelos.append(self.ajustes._vigente()["model"])
        if self.al_extraer is not None:
            accion, self.al_extraer = self.al_extraer, None
            accion()
        return super().extract_document(data, mime_type, filename, forzar, campos_solicitados)


class CicloFijaLaConfiguracionTests(unittest.TestCase):
    def test_un_cambio_durante_el_ciclo_se_aplica_en_el_siguiente(self) -> None:
        with tempfile.TemporaryDirectory() as directorio:
            raiz = Path(directorio)
            ajustes = GeminiSettings(raiz / "gemini.json")
            ajustes.save(CLAVE, "modelo-a", [])
            gemini = GeminiQueFija(ajustes)
            gmail = GmailConArchivos()
            extractor = ExtractorAutomatico(raiz / "automatico", gmail, gemini, AlmacenExtracciones(raiz / "extracciones"), reloj=lambda: INICIO)
            with patch.object(ExtractorAutomatico, "revisar_ahora", return_value=True):
                extractor.configurar(EMAIL, True)
            gmail.correo_con("m1", [("a1", pdf_con_texto(), "application/pdf", "uno.pdf"), ("a2", pdf_con_texto() + b" ", "application/pdf", "dos.pdf")])
            # A mitad del ciclo (en el primer documento) se guarda otro modelo.
            gemini.al_extraer = lambda: ajustes.save(None, "modelo-b", [])
            extractor.ejecutar_ciclo()
            self.assertEqual(gemini.modelos, ["modelo-a", "modelo-a"])
            gmail.correo_con("m2", [("a3", pdf_con_texto() + b"  ", "application/pdf", "tres.pdf")])
            extractor.ejecutar_ciclo()
            self.assertEqual(gemini.modelos[2:], ["modelo-b"])
            extractor.detener(espera=1)


if __name__ == "__main__":
    unittest.main()
