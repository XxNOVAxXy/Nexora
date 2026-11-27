"""Las pruebas nunca tocan backend/data, storage/ ni el .env reales (ver conftest.py)."""

from __future__ import annotations

import os
from dataclasses import fields
from pathlib import Path

from conftest import CARPETAS_REALES, diferencias, mensaje_guardia

from backend.app import main
from backend.app.config import PROJECT_ROOT, settings


def _dentro(ruta: Path, carpeta: Path) -> bool:
    try:
        ruta.resolve().relative_to(carpeta.resolve())
        return True
    except ValueError:
        return False


def test_ninguna_ruta_de_settings_apunta_a_los_datos_reales() -> None:
    rutas = [getattr(settings, campo.name) for campo in fields(settings) if isinstance(getattr(settings, campo.name), Path)]
    assert rutas, "settings debería tener rutas de datos"
    for ruta in rutas:
        assert not any(_dentro(ruta, carpeta) for carpeta in CARPETAS_REALES), ruta
        assert _dentro(ruta, Path(os.environ["NEXORA_DATOS_DIR"]).parent), ruta


def test_no_se_carga_el_env_real() -> None:
    assert os.environ["NEXORA_SIN_DOTENV"] == "1"
    assert settings.almacen == "json" and settings.database_url == "" and settings.savedata_url == ""
    assert (PROJECT_ROOT / "backend" / "app" / "config.py").exists()


def test_la_app_guarda_la_configuracion_en_el_temporal() -> None:
    assert not any(_dentro(main.settings.savedata_settings_path, carpeta) for carpeta in CARPETAS_REALES)


def test_el_guardia_lista_los_cambios_y_pregunta_por_el_backend() -> None:
    antes = {"backend/data/a.json": (1, 10), "storage/b.pdf": (1, 5)}
    despues = {"backend/data/a.json": (2, 10), "backend/data/c.json": (1, 1)}
    cambios = diferencias(antes, despues)
    assert cambios == ["nuevo: backend/data/c.json", "borrado: storage/b.pdf", "modificado: backend/data/a.json"]
    texto = mensaje_guardia(cambios)
    assert "¿Está corriendo el backend o el ciclo automático de Nexora?" in texto
    assert "modificado: backend/data/a.json" in texto
    assert diferencias(antes, dict(antes)) == []
