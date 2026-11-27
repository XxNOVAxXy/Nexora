"""Pestañas de Nexora (Fase 2): catálogo único compartido con el frontend y reglas de asignación.

El catálogo está en ``src/compartido/pestanas.json`` (el frontend lo importa tal cual para el menú y las rutas). Cada
endpoint de la API declara en ``acceso_http.PERMISOS`` qué pestañas lo usan; un operador entra si tiene al menos una.

- Los administradores ven todas las pestañas siempre (no se guardan).
- ``solo_admin`` (Usuarios, Configuración > Acceso): aparecen en el catálogo pero no se pueden asignar a operadores.
- ``predeterminada``: lo que reciben los operadores nuevos y los que ya existían antes de la migración 0005 (lo que
  hoy ve un operador: Correos, Extracción, Captura manual y Envíos), para que nadie pierda acceso.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from .config import PROJECT_ROOT

RUTA_CATALOGO = PROJECT_ROOT / "src" / "compartido" / "pestanas.json"


def cargar_catalogo(ruta: Path = RUTA_CATALOGO) -> list[dict[str, Any]]:
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    pestanas = [dict(p) for p in datos["pestanas"]]
    ids = [p["id"] for p in pestanas]
    if len(ids) != len(set(ids)):
        raise ValueError("El catálogo de pestañas tiene ids repetidos.")
    return pestanas


CATALOGO: list[dict[str, Any]] = cargar_catalogo()
IDS: tuple[str, ...] = tuple(p["id"] for p in CATALOGO)
SOLO_ADMIN: frozenset[str] = frozenset(p["id"] for p in CATALOGO if p.get("solo_admin"))
ASIGNABLES: tuple[str, ...] = tuple(i for i in IDS if i not in SOLO_ADMIN)
PREDETERMINADAS: tuple[str, ...] = tuple(p["id"] for p in CATALOGO if p.get("predeterminada"))


class PestanaInvalida(ValueError):
    pass


def normalizar(ids: Iterable[str]) -> list[str]:
    """Las pestañas asignables pedidas, sin repetir y en el orden del catálogo. Falla con una desconocida o solo_admin."""
    pedidas = {str(i).strip() for i in ids}
    desconocidas = sorted(pedidas - set(IDS))
    if desconocidas:
        raise PestanaInvalida(f"Pestañas desconocidas: {', '.join(desconocidas)}.")
    reservadas = sorted(pedidas & SOLO_ADMIN)
    if reservadas:
        etiquetas = ", ".join(p["etiqueta"] for p in CATALOGO if p["id"] in reservadas)
        raise PestanaInvalida(f"Solo los administradores ven {etiquetas}: no se puede asignar a un operador.")
    return [i for i in IDS if i in pedidas]


def de_usuario(usuario: dict[str, Any] | None, asignadas: Iterable[str]) -> list[str]:
    """Pestañas efectivas: todas para un administrador; para un operador, las asignadas que existan y sean asignables."""
    if usuario is not None and usuario.get("rol") == "admin":
        return list(IDS)
    conjunto = set(asignadas)
    return [i for i in ASIGNABLES if i in conjunto]
