"""Prefijo de las tablas de Nexora: sale SOLO de ``NEXORA_PREFIJO_TABLAS`` (por defecto ``nexora_``).

La base del cliente es compartida (cientos de tablas propias): todas las de Nexora, incluida la de versiones de
Alembic, llevan este prefijo para distinguirse y no chocar con las suyas.
"""

from __future__ import annotations

import re

from ..config import settings

# Tablas de Nexora sin prefijo (así se llamaban hasta la migración 0004).
NOMBRES_BASE: tuple[str, ...] = ("usuarios", "cuentas_correo", "documentos", "envios", "eventos", "sesiones")
VERSIONES_BASE = "alembic_version"


def validar_prefijo(prefijo: str) -> str:
    # Minúsculas para que el nombre sea el mismo en Windows y en Linux (lower_case_table_names); MySQL admite 64
    # caracteres por nombre y el más largo es "<prefijo>alembic_version".
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", prefijo):
        raise ValueError(f"NEXORA_PREFIJO_TABLAS={prefijo!r} no es valido: solo minusculas, numeros y '_', empezando con letra (maximo 40).")
    return prefijo


PREFIJO_TABLAS = validar_prefijo(settings.prefijo_tablas)


def tabla(nombre: str) -> str:
    """``"usuarios"`` → ``"nexora_usuarios"``."""
    return f"{PREFIJO_TABLAS}{nombre}"


NOMBRES_TABLAS: tuple[str, ...] = tuple(tabla(nombre) for nombre in NOMBRES_BASE)
TABLA_VERSIONES = tabla(VERSIONES_BASE)
