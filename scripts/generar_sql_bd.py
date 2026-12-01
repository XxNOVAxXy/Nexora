"""Genera los scripts SQL de MySQL para el DBA del cliente, a partir de las migraciones de Alembic (sin conectarse).

- ``docs/db/actualizaciones/NNNN_<nombre>.sql``: uno por migración (``alembic upgrade <anterior>:<esta> --sql``), con
  un encabezado: qué cambia, fecha y desde qué versión aplica.
- ``docs/db/instalacion_completa.sql`` se escribe a mano (lleva comentarios por columna); aquí solo se le cambia el
  prefijo si ``NEXORA_PREFIJO_TABLAS`` es otro. Que coincida con los modelos lo revisa ``test_db_esquema.py``.

Uso, desde la carpeta del proyecto::

    python scripts/generar_sql_bd.py            # (re)escribe los scripts
    python scripts/generar_sql_bd.py --revisar  # solo revisa que estén al día (sale con 1 si no)
"""

from __future__ import annotations

import argparse
import io
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.script import Script, ScriptDirectory  # noqa: E402

from backend.app.db import NOMBRES_BASE, PREFIJO_TABLAS, TABLA_VERSIONES, TABLAS_NUEVAS  # noqa: E402
from backend.app.db.prefijo import VERSIONES_BASE  # noqa: E402

CARPETA = RAIZ / "docs" / "db"
ACTUALIZACIONES = CARPETA / "actualizaciones"
INSTALACION = CARPETA / "instalacion_completa.sql"
URL_MYSQL = "mysql+pymysql://"

# Avisos que van en el encabezado de una migración en particular.
AVISOS: dict[str, list[str]] = {
    "0004_prefijo_tablas": [
        f"ANTES DE CORRERLO: si la base se migró antes de la 0004, su tabla de versiones aún se llama {VERSIONES_BASE}.",
        "Revísalo y, solo si es la de Nexora (contiene 0003_login), renómbrala una vez:",
        f"    SELECT version_num FROM {VERSIONES_BASE};",
        f"    RENAME TABLE {VERSIONES_BASE} TO {TABLA_VERSIONES};",
        "El RENAME TABLE de abajo es uno solo: se renombran las 6 tablas o ninguna. No copia ni borra datos.",
        "Lo que sigue (DROP/ADD de índices, únicas y llaves foráneas) no es atómico: si algo falla a la mitad, no lo",
        "vuelvas a correr completo; restaura el respaldo o termina a mano los pasos que faltaron.",
        "Compatible con MySQL 5.6.23+ / MariaDB 10.5+: no usa RENAME INDEX.",
    ],
}


def configuracion(salida: io.StringIO) -> Config:
    config = Config(str(RAIZ / "backend" / "alembic.ini"), output_buffer=salida)
    config.attributes["url"] = URL_MYSQL
    return config


def migraciones() -> list[Script]:
    directorio = ScriptDirectory.from_config(Config(str(RAIZ / "backend" / "alembic.ini")))
    return list(reversed(list(directorio.walk_revisions())))


def nombre_archivo(migracion: Script) -> str:
    return f"{migracion.revision}.sql"


def _descripcion(migracion: Script) -> list[str]:
    """El docstring de la migración sin las líneas de Alembic (Revision ID, Revises, Create Date)."""
    lineas = [linea.rstrip().replace("``", "") for linea in (migracion.longdoc or "").strip().splitlines()]
    lineas = [linea for linea in lineas if not re.match(r"(Revision ID|Revises|Create Date):", linea)]
    while lineas and not lineas[-1]:
        lineas.pop()
    return lineas


def _fecha(migracion: Script) -> str:
    texto = Path(migracion.path).read_text(encoding="utf-8")
    fecha = re.search(r"^Create Date:\s*(\S+)", texto, flags=re.M)
    return fecha[1] if fecha else "?"


def encabezado(migracion: Script) -> str:
    anterior = migracion.down_revision
    desde = f"una base con Nexora en la versión {anterior}" if anterior else "una base SIN tablas de Nexora (instalación por migraciones)"
    lineas = [
        "=" * 116,
        f"Nexora: actualización {migracion.revision}",
        f"Fecha de la migración: {_fecha(migracion)}",
        f"Aplica sobre: {desde}",
        f"Deja la base en la versión: {migracion.revision}",
        f"Prefijo de tablas: {PREFIJO_TABLAS}   (tabla de versiones: {TABLA_VERSIONES})",
        "",
        "Qué cambia:",
        *(f"  {linea}" if linea else "" for linea in _descripcion(migracion)),
    ]
    if migracion.revision in AVISOS:
        lineas += ["", *AVISOS[migracion.revision]]
    lineas += [
        "",
        "Cómo correrlo (dentro de la base del cliente; respalda antes):",
        "    mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < " + nombre_archivo(migracion),
        f"Verificar después:  SELECT version_num FROM {TABLA_VERSIONES};   -- debe decir {migracion.revision}",
        "Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.",
        "=" * 116,
    ]
    return "\n".join(f"-- {linea}".rstrip() for linea in lineas) + "\n"


def sql_de(migracion: Script) -> str:
    salida = io.StringIO()
    rango = f"{migracion.down_revision}:{migracion.revision}" if migracion.down_revision else migracion.revision
    command.upgrade(configuracion(salida), rango, sql=True)
    cuerpo = salida.getvalue().strip() + "\n"
    return encabezado(migracion) + "\nSET NAMES utf8mb4;\n\n" + cuerpo


def generar() -> dict[Path, str]:
    archivos = {ACTUALIZACIONES / nombre_archivo(migracion): sql_de(migracion) for migracion in migraciones()}
    archivos[INSTALACION] = con_prefijo(INSTALACION.read_text(encoding="utf-8"), PREFIJO_TABLAS)
    return archivos


def con_prefijo(texto: str, prefijo: str) -> str:
    """Cambia el prefijo de ``instalacion_completa.sql`` (el que dice su encabezado) por ``prefijo``."""
    actual = re.search(r"^-- Prefijo de tablas: (\S+)$", texto, flags=re.M)
    if actual is None or actual[1] == prefijo:
        return texto
    # Tablas, tabla de versiones, índices (ix_), restricciones únicas (uq_) y llaves foráneas (fk_).
    nombres = "|".join([*(re.escape(nombre) for nombre in (*NOMBRES_BASE, *TABLAS_NUEVAS, f"{VERSIONES_BASE}_pkc", VERSIONES_BASE)), r"(?:ix|uq|fk)_\w+"])
    texto = re.sub(rf"\b{re.escape(actual[1])}({nombres})\b", lambda m: prefijo + m[1], texto)
    return texto.replace(f"-- Prefijo de tablas: {actual[1]}", f"-- Prefijo de tablas: {prefijo}", 1)


def desactualizados() -> list[Path]:
    """Archivos que faltan, sobran o no coinciden con lo que se generaría hoy."""
    esperados = generar()
    distintos = [ruta for ruta, texto in esperados.items() if not ruta.exists() or ruta.read_text(encoding="utf-8") != texto]
    sobran = [ruta for ruta in ACTUALIZACIONES.glob("*.sql") if ruta not in esperados]
    return sorted(distintos + sobran)


def main(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Genera los scripts SQL de docs/db a partir de las migraciones.")
    parser.add_argument("--revisar", action="store_true", help="No escribe nada: sale con 1 si algún script no está al día.")
    opciones = parser.parse_args(argumentos)
    if opciones.revisar:
        pendientes = desactualizados()
        for ruta in pendientes:
            print(f"desactualizado: {ruta.relative_to(RAIZ)}")
        return 1 if pendientes else 0
    ACTUALIZACIONES.mkdir(parents=True, exist_ok=True)
    for ruta, texto in generar().items():
        with ruta.open("w", encoding="utf-8", newline="\n") as archivo:
            archivo.write(texto)
        print(f"escrito: {ruta.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
