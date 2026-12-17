"""Configuración común de pytest: ninguna prueba escribe en storage/ ni en backend/data reales ni lee el .env real.

- Antes de importar la app, ``NEXORA_DATOS_DIR`` y ``NEXORA_STORAGE_DIR`` apuntan a un directorio temporal de la
  corrida y ``NEXORA_SIN_DOTENV=1`` evita cargar el .env (ver ``backend/app/config.py``).
- Además, la recepción de ``main`` (originales, documentos y eventos) y el login (configuración, usuarios y sesiones)
  se redirigen a una carpeta temporal por prueba.
- Guardia: al terminar se compara ``backend/data`` y ``storage`` reales con una foto tomada al empezar; si algo
  cambió, la corrida falla con la lista de archivos.

Corre las pruebas con ``pytest backend/tests`` (``python -m unittest`` no carga este archivo).
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

RAIZ_PROYECTO = Path(__file__).resolve().parents[2]
CARPETAS_REALES = (RAIZ_PROYECTO / "backend" / "data", RAIZ_PROYECTO / "storage")
_TEMPORAL_CORRIDA = Path(tempfile.mkdtemp(prefix="nexora-pruebas-"))

os.environ["NEXORA_SIN_DOTENV"] = "1"
os.environ["NEXORA_DATOS_DIR"] = str(_TEMPORAL_CORRIDA / "data")
os.environ["NEXORA_STORAGE_DIR"] = str(_TEMPORAL_CORRIDA / "storage")
# Variables del .env que la app lee directamente: vacías para que nada apunte a servicios o datos reales.
for _variable in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_GEMINI_API_KEY", "GEMINI_API_KEY", "SAVEDATA_URL",
                  "NEXORA_PREFIJO_TABLAS", "NEXORA_COOKIE_SEGURA", "NEXORA_INTERVALO_MINUTOS", "NEXORA_ENTORNO", "FRONTEND_URL",
                  "GOOGLE_REDIRECT_URI"):
    os.environ[_variable] = ""

# Las pruebas nunca usan la base de datos real: aunque el .env diga NEXORA_ALMACEN=db, aquí todo es JSON y sin
# DATABASE_URL (python-dotenv no sobrescribe variables que ya existen). Las pruebas de db usan SQLite en memoria.
os.environ["NEXORA_ALMACEN"] = "json"
os.environ["DATABASE_URL"] = ""
os.environ["NEXORA_LLAVE_CIFRADO"] = ""
# Ninguna prueba llega a la API real de Anthropic: por omisión apunta a un puerto cerrado (sin red). Las pruebas de
# Claude usan su servidor simulado (``anthropic_falso.py``); la versión y la temperatura son las predeterminadas.
os.environ["ANTHROPIC_BASE_URL"] = "http://127.0.0.1:9"
for _variable in ("ANTHROPIC_VERSION", "ANTHROPIC_TEMPERATURA", "ANTHROPIC_MAX_TOKENS", "ANTHROPIC_TIMEOUT_SEGUNDOS"):
    os.environ[_variable] = ""
# Igual con OpenAI: nunca la API real; sus pruebas usan ``openai_falso.py``.
os.environ["OPENAI_BASE_URL"] = "http://127.0.0.1:9"
for _variable in ("OPENAI_MAX_TOKENS", "OPENAI_TIMEOUT_SEGUNDOS", "OPENAI_RAZONAMIENTO"):
    os.environ[_variable] = ""
# Las pruebas de antes de la Fase 3 prueban el flujo con IA (Gemini doble de prueba): sus tipos usan modo "ia".
# Las del modo manual (el predeterminado de verdad) lo fijan en cada tipo; test_reglas_sin_ia revisa el predeterminado.
os.environ["NEXORA_MODO_PREDETERMINADO"] = "ia"


_LLAVE_IA_PRUEBAS = "pZ0c3bL1sK6m7v8Q9wE0rT1yU2iO3pA4sD5fG6hJ7kM="


@pytest.fixture(autouse=True)
def _llave_ia_de_prueba(monkeypatch):
    """La API key de la IA se guarda cifrada: las pruebas usan una llave Fernet de prueba (nunca la del .env). Las que
    prueban «sin llave» pasan su propio cifrador a GeminiSettings."""
    from backend.app import gemini
    from backend.app.seguridad import Cifrador

    monkeypatch.setattr(gemini, "_cifrador_predeterminado", lambda: Cifrador(_LLAVE_IA_PRUEBAS))


@pytest.fixture(autouse=True)
def _acceso_temporal(_recepcion_temporal):
    """Login apagado y en archivos temporales (nunca backend/data/acceso real). Las pruebas del login lo encienden."""
    from backend.app import main
    from backend.app.acceso import ConfigAcceso, ServicioAcceso
    from backend.app.repos.usuarios import PestanasJson, PropietariosJson, SesionesJson, UsuariosJson

    anterior = main.servicio_acceso
    propietarios_anterior = main.repositorios.propietarios
    raiz = _recepcion_temporal / "acceso"
    main.repositorios.propietarios = PropietariosJson(raiz / "propietarios.json")
    main.servicio_acceso = ServicioAcceso(UsuariosJson(raiz / "usuarios.json"), SesionesJson(raiz / "sesiones.json"), ConfigAcceso(raiz / "config.json"),
                                          registrar_evento=lambda *args, **kwargs: main.recepcion.eventos.registrar(*args, **kwargs),
                                          pestanas=PestanasJson(raiz / "pestanas.json"))
    # El login siempre está encendido; las pruebas que no son del login trabajan como tras «apagar» con el script de
    # emergencia (sin pedir sesión). Las pruebas del login lo encienden.
    main.servicio_acceso.config.guardar({"habilitado": False}, por="pruebas")
    try:
        yield main.servicio_acceso
    finally:
        main.servicio_acceso = anterior
        main.repositorios.propietarios = propietarios_anterior


@pytest.fixture(autouse=True)
def esperas_ia(monkeypatch):
    """Los reintentos de la IA esperan 1, 3 y 8 s: en las pruebas no se espera de verdad. La lista guarda las esperas
    pedidas, en orden, para revisarlas."""
    from backend.app import gemini

    pedidas: list[float] = []
    monkeypatch.setattr(gemini, "_dormir", pedidas.append)
    return pedidas


@pytest.fixture(autouse=True)
def _modelos_gemini_sin_descartes():
    """Los modelos descartados por la sesión (404) son estado del proceso: cada prueba empieza sin ninguno."""
    from backend.app.gemini import rehabilitar_modelo

    rehabilitar_modelo()
    yield
    rehabilitar_modelo()


@pytest.fixture(autouse=True)
def _recepcion_temporal():
    from backend.app import main

    anteriores = (main.recepcion.originales.raiz, main.recepcion.documentos.raiz, main.recepcion.eventos.raiz)
    with tempfile.TemporaryDirectory() as directorio:
        raiz = Path(directorio)
        main.recepcion.originales.raiz = raiz / "originales"
        main.recepcion.documentos.raiz = raiz / "documentos"
        main.recepcion.eventos.raiz = raiz / "eventos"
        try:
            yield raiz
        finally:
            main.recepcion.originales.raiz, main.recepcion.documentos.raiz, main.recepcion.eventos.raiz = anteriores


# --- Guardia de datos reales ---------------------------------------------------------------------------------

def _foto(carpetas: tuple[Path, ...]) -> dict[str, tuple[int, int]]:
    foto: dict[str, tuple[int, int]] = {}
    for carpeta in carpetas:
        if not carpeta.exists():
            continue
        for archivo in carpeta.rglob("*"):
            try:
                if archivo.is_file():
                    estado = archivo.stat()
                    foto[str(archivo.relative_to(RAIZ_PROYECTO))] = (estado.st_mtime_ns, estado.st_size)
            except OSError:
                continue
    return foto


def diferencias(antes: dict[str, tuple[int, int]], despues: dict[str, tuple[int, int]]) -> list[str]:
    cambios = [f"nuevo: {ruta}" for ruta in sorted(despues.keys() - antes.keys())]
    cambios += [f"borrado: {ruta}" for ruta in sorted(antes.keys() - despues.keys())]
    cambios += [f"modificado: {ruta}" for ruta in sorted(antes.keys() & despues.keys()) if antes[ruta] != despues[ruta]]
    return cambios


def mensaje_guardia(cambios: list[str], limite: int = 20) -> str:
    lineas = cambios[:limite] + ([f"... y {len(cambios) - limite} más"] if len(cambios) > limite else [])
    return ("Cambiaron archivos en backend/data o storage/ reales durante las pruebas.\n"
            "¿Está corriendo el backend o el ciclo automático de Nexora? Si es así, detenlo y vuelve a correr pytest;\n"
            "si no, alguna prueba escribe en datos reales y hay que aislarla.\n  " + "\n  ".join(lineas))


def pytest_sessionstart(session: pytest.Session) -> None:
    session.config._nexora_foto = _foto(CARPETAS_REALES)  # type: ignore[attr-defined]


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    antes = getattr(session.config, "_nexora_foto", None)
    shutil.rmtree(_TEMPORAL_CORRIDA, ignore_errors=True)
    if antes is None:
        return
    cambios = diferencias(antes, _foto(CARPETAS_REALES))
    if cambios:
        reportero = session.config.pluginmanager.get_plugin("terminalreporter")
        texto = mensaje_guardia(cambios)
        if reportero is not None:
            reportero.write_sep("=", "GUARDIA DE DATOS REALES", red=True)
            reportero.write_line(texto)
        else:
            print(texto)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
