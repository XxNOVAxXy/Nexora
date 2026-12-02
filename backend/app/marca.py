"""Nombre del producto que ve el usuario (issuer del doble factor, mensajes de error, título de la API).

Se escribe en un solo lugar, ``src/compartido/marca.json``, que comparten el frontend, ``index.html`` y el backend.
Los nombres internos (prefijo de tablas ``nexora_``, variables ``NEXORA_*``, la cookie, los loggers) no dependen de esto.
"""

from __future__ import annotations

import json

from .config import PROJECT_ROOT

RUTA_MARCA = PROJECT_ROOT / "src" / "compartido" / "marca.json"

NOMBRE_PRODUCTO: str = json.loads(RUTA_MARCA.read_text(encoding="utf-8"))["nombre_producto"]
