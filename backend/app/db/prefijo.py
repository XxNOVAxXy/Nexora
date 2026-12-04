"""Prefijo de las tablas de Nexora: sale SOLO de ``NEXORA_PREFIJO_TABLAS`` (por defecto ``nexora_``).

La base del cliente es compartida (cientos de tablas propias): todas las tablas de Nexora, incluida la de versiones
de Alembic, y también sus índices, restricciones únicas y llaves foráneas (``nexora_ix_...``, ``nexora_uq_...``,
``nexora_fk_...``) llevan este prefijo para distinguirse y no chocar con las suyas (en MySQL el nombre de una llave
foránea debe ser único en toda la base).
"""

from __future__ import annotations

import re

from ..config import settings

# Tablas de Nexora sin prefijo (así se llamaban hasta la migración 0004, que las renombró).
NOMBRES_BASE: tuple[str, ...] = ("usuarios", "cuentas_correo", "documentos", "envios", "eventos", "sesiones")
# Tablas creadas después de la 0004: nacen ya con el prefijo (la 0004 no las toca). 0005: usuario_pestanas; 0008: conectores;
# 0009: cuerpos y cuerpo_versiones; 0010: tipos_siniestro y tipo_siniestro_versiones; 0012: ia_llamadas;
# 0013: ia_modelos_descartados; 0014: ia_proveedores; 0015: correos_vistos.
TABLAS_NUEVAS: tuple[str, ...] = ("usuario_pestanas", "conectores", "cuerpos", "cuerpo_versiones", "tipos_siniestro", "tipo_siniestro_versiones",
                                  "ia_llamadas", "ia_modelos_descartados", "ia_proveedores", "correos_vistos")
VERSIONES_BASE = "alembic_version"


def validar_prefijo(prefijo: str) -> str:
    # Minúsculas para que el nombre sea el mismo en Windows y en Linux (lower_case_table_names). MySQL admite 64
    # caracteres por nombre; el más largo hoy es "<prefijo>uq_cuentas_usuario_correo" (25 + prefijo): máximo 30 deja margen.
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,29}", prefijo):
        raise ValueError(f"NEXORA_PREFIJO_TABLAS={prefijo!r} no es valido: solo minusculas, numeros y '_', empezando con letra (maximo 30).")
    return prefijo


PREFIJO_TABLAS = validar_prefijo(settings.prefijo_tablas)


def con_prefijo(nombre: str) -> str:
    """``"usuarios"`` → ``"nexora_usuarios"``; ``"fk_envios_usuario"`` → ``"nexora_fk_envios_usuario"``."""
    return f"{PREFIJO_TABLAS}{nombre}"


# Para leer mejor los modelos: tabla("usuarios"), nombre("ix_documentos_estado").
tabla = con_prefijo
nombre = con_prefijo


NOMBRES_TABLAS: tuple[str, ...] = tuple(tabla(nombre) for nombre in (*NOMBRES_BASE, *TABLAS_NUEVAS))
TABLA_VERSIONES = tabla(VERSIONES_BASE)
