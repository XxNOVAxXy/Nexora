"""Punto 10, de punta a punta: con el login encendido y NINGUNA sesión abierta, el ciclo programado (el hilo real del
backend, no una llamada a mano) extrae un correo nuevo y lo envía a SaveData.

Gmail, Gemini y SaveData son dobles de prueba; los datos van a carpetas temporales (conftest).
"""

from __future__ import annotations

import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.automatico import ExtractorAutomatico, ProgramacionAutomatico
from backend.app.extracciones import AlmacenExtracciones
from backend.app.savedata import ServicioEnvio
from backend.tests.test_automatico import EMAIL, GeminiFalso, GmailFalso
from backend.tests.test_envio_automatico import URL, SaveDataFalso

CONTRASENA = "Clave-De-Prueba-2026!"


class SaveDataQueAvisa(SaveDataFalso):
    def __init__(self) -> None:
        super().__init__()
        self.recibido = threading.Event()

    def __call__(self, url: str, cuerpo: str, timeout: float):  # type: ignore[override]
        respuesta = super().__call__(url, cuerpo, timeout)
        self.recibido.set()
        return respuesta


@pytest.fixture
def entorno():
    tmp = tempfile.TemporaryDirectory()
    raiz = Path(tmp.name)
    gmail, savedata = GmailFalso(), SaveDataQueAvisa()
    almacen = AlmacenExtracciones(raiz / "extracciones")
    envios = ServicioEnvio(almacen, lambda: URL, cliente=savedata)
    # Intervalo corto para la prueba (la pantalla exige al menos 1 minuto): ~1 s entre ciclos programados.
    programacion = ProgramacionAutomatico(None, 0.02)
    extractor = ExtractorAutomatico(raiz / "automatico", gmail, GeminiFalso(), almacen, envios=envios, recepcion=main.recepcion, programacion=programacion)
    ciclos: list[dict[str, Any]] = []
    cerrar_original = extractor._cerrar_ciclo

    def cerrar(email: str, resultado: str, error: str | None, **kwargs: Any) -> None:
        ciclos.append({"origen": kwargs.get("origen"), "resultado": resultado, "extraidos": (kwargs.get("ctx") or {}).get("resumen", {}).get("extraidos")})
        cerrar_original(email, resultado, error, **kwargs)
    extractor._cerrar_ciclo = cerrar  # type: ignore[method-assign]
    parches = [patch.object(main, "automatico", extractor), patch.object(main, "correo", gmail), patch.object(main, "almacen", almacen), patch.object(main, "envios", envios)]
    for parche in parches:
        parche.start()
    try:
        yield {"gmail": gmail, "savedata": savedata, "extractor": extractor, "almacen": almacen, "ciclos": ciclos}
    finally:
        extractor.detener(espera=3)
        for parche in reversed(parches):
            parche.stop()
        tmp.cleanup()


def test_con_login_y_sin_sesion_el_ciclo_programado_extrae_y_envia(entorno: dict[str, Any]) -> None:
    gmail, savedata, extractor, ciclos = entorno["gmail"], entorno["savedata"], entorno["extractor"], entorno["ciclos"]
    admin = TestClient(main.app)
    # Login encendido, con un administrador que configura la automatización y luego cierra su sesión.
    assert admin.post("/api/usuarios", json={"usuario": "admin", "correo": "admin@empresa.test", "nombre": "Administración", "rol": "admin", "contrasena": CONTRASENA}).status_code == 200
    assert admin.put("/api/acceso/config", json={"habilitado": True}).status_code == 200
    assert admin.post("/api/acceso/login", json={"correo": "admin@empresa.test", "contrasena": CONTRASENA}).status_code == 200
    extractor.iniciar()
    assert admin.put("/api/automatico", json={"activo": True}).status_code == 200
    r = admin.put("/api/automatico/envio", json={"envio_activo": True, "solo_si_cuadra": True})
    assert r.status_code == 200, r.text
    assert admin.post("/api/acceso/logout").status_code == 200

    # Nadie tiene sesión: la API la exige, pero el ciclo no depende de ella.
    anonimo = TestClient(main.app)
    assert anonimo.get("/api/acceso/estado").json()["autenticado"] is False
    assert anonimo.get("/api/automatico/estado").status_code == 401
    assert anonimo.get("/api/extracciones").status_code == 401
    assert main.servicio_acceso.config.leer()["habilitado"] is True
    ya_enviados = len(savedata.recibidos)
    ciclos_antes = len(ciclos)

    # Llega un correo nuevo después de cerrar la sesión.
    gmail.agregar("m-sin-sesion", datetime.now(timezone.utc) + timedelta(seconds=1))
    assert savedata.recibido.wait(15) or len(savedata.recibidos) > ya_enviados, f"SaveData no recibió nada; ciclos: {ciclos}"
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not any(c["extraidos"] for c in ciclos[ciclos_antes:]):
        time.sleep(0.1)

    # Lo hizo un ciclo PROGRAMADO (no "Revisar ahora"), que extrajo el correo y lo envió.
    del_correo = [c for c in ciclos[ciclos_antes:] if c["extraidos"]]
    assert del_correo and del_correo[0]["origen"] == "programado" and del_correo[0]["resultado"] == "ok", ciclos
    internos = savedata.internos()
    assert internos[-1]["Id"] == "m-sin-sesion__1"
    entrada = extractor.estado(EMAIL)["adjuntos"]["m-sin-sesion__1"]
    assert (entrada["estado"], entrada["envio"]["estado"]) == ("extraido", "enviado")
    # La bitácora lo registra a nombre de "sistema" (no hay usuario en sesión).
    eventos = [e for e in main.recepcion.eventos.listar(EMAIL, limite=500) if e.get("message_id") == "m-sin-sesion"]
    assert eventos and {e.get("usuario") for e in eventos} == {"sistema"}
    # Sigue sin haber sesión y la API sigue cerrada.
    assert anonimo.get("/api/extracciones").status_code == 401
