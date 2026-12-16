"""cuerpos_por_siniestro: el Aviso de siniestro tiene conector y estructura del cuerpo POR TIPO DE SINIESTRO

Por qué: cada tipo de siniestro (Colisión, Daños, GMM…) se manda a su propio servicio (/V3/Conector/Autos, /Danos,
/GMM…) con su propia estructura. Hasta la 0015 había una sola estructura para todo el Aviso de siniestro.

Cambia <prefijo>cuerpos:
  - Columna nueva ``siniestro`` VARCHAR(40) NOT NULL DEFAULT '': la clave del tipo de siniestro (sin-gmm…). Vacío = la
    estructura del tipo de documento, como hasta ahora (todos los renglones existentes quedan así: no cambian).
  - La única <prefijo>uq_cuerpos_tipo (cuenta, tipo_id) se cambia por <prefijo>uq_cuerpos_tipo_siniestro
    (cuenta, tipo_id, siniestro). Cabe en MySQL 5.6 sin large_prefix: cada columna ≤ 767 bytes (VARCHAR(191) utf8mb4)
    y el índice suma 1084 bytes (< 3072). No usa RENAME INDEX.

Datos (solo conectado a la base, no con --sql): copia la estructura compartida actual del Aviso de siniestro (su
conector, su etiqueta raíz y su versión activa) a cada tipo de siniestro de la cuenta como su v1, con la nota «Copia
de la estructura compartida…». No borra ni cambia la compartida: queda de respaldo para los tipos sin estructura
propia. El id del tipo «Aviso de siniestro» se lee (solo lectura) de los archivos de tipos de documento de Nexora
(``<datos>/tipos_documento``); si no se encuentran, no se copia nada y Nexora usa la compartida (el envío no cambia).

downgrade borra las estructuras por tipo de siniestro y regresa la única anterior.

Revision ID: 0016_cuerpos_por_siniestro
Revises: 0015_correos_vistos
Create Date: 2026-12-16
"""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence, Union

import sqlalchemy as sa
from alembic import context, op

from backend.app.db import JSONNexora, con_prefijo

revision: str = "0016_cuerpos_por_siniestro"
down_revision: Union[str, None] = "0015_correos_vistos"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CUERPOS = con_prefijo("cuerpos")
VERSIONES = con_prefijo("cuerpo_versiones")
SINIESTROS = con_prefijo("tipos_siniestro")
UNICA_ANTES = con_prefijo("uq_cuerpos_tipo")
UNICA_NUEVA = con_prefijo("uq_cuerpos_tipo_siniestro")
NOTA = "Copia de la estructura compartida del Aviso de siniestro (migración 0016)"
logger = logging.getLogger("alembic.0016")


def _carpeta_tipos() -> Path:
    """Dónde guarda Nexora los tipos de documento (las pruebas pasan la suya en ``config.attributes``)."""
    propia = context.config.attributes.get("tipos_documento_dir")
    if propia:
        return Path(propia)
    from backend.app.config import settings

    return Path(settings.tipos_documento_path)


def _id_aviso(carpeta: Path, cuenta: str) -> str | None:
    """Id del tipo «Aviso de siniestro» de la cuenta (el de la plantilla con código AS), leído sin escribir nada."""
    from backend.app.extracciones import cuenta_id

    ruta = carpeta / f"{cuenta_id(cuenta)}.json"
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
    except (OSError, ValueError):
        logger.warning("No se pudo leer %s: no se copia la estructura del Aviso de siniestro de esa cuenta", ruta.name)
        return None
    for tipo in datos.get("tipos") or []:
        if isinstance(tipo, dict) and not tipo.get("contable") and ((tipo.get("plantilla") or {}).get("codigo") == "AS"):
            return str(tipo.get("id") or "") or None
    return None


def _copiar_compartida() -> int:
    bind = op.get_bind()
    cuerpos = sa.table(CUERPOS, sa.column("id", sa.BigInteger), sa.column("cuenta", sa.String), sa.column("tipo_id", sa.String),
                       sa.column("siniestro", sa.String), sa.column("conector_id", sa.BigInteger), sa.column("raiz_xml", sa.String),
                       sa.column("version_activa", sa.Integer))
    versiones = sa.table(VERSIONES, sa.column("cuerpo_id", sa.BigInteger), sa.column("numero", sa.Integer),
                         sa.column("estructura", JSONNexora()), sa.column("nota", sa.String))
    siniestros = sa.table(SINIESTROS, sa.column("cuenta", sa.String), sa.column("clave", sa.String), sa.column("orden", sa.Integer))
    carpeta = _carpeta_tipos()
    copiados = 0
    for cuenta in bind.execute(sa.select(siniestros.c.cuenta).distinct()).scalars().all():
        aviso = _id_aviso(carpeta, cuenta)
        if not aviso:
            continue
        compartido: Any = bind.execute(sa.select(cuerpos).where(cuerpos.c.cuenta == cuenta, cuerpos.c.tipo_id == aviso, cuerpos.c.siniestro == "")).first()
        if compartido is None:
            continue
        estructura = None
        if compartido.version_activa is not None:
            estructura = bind.execute(sa.select(versiones.c.estructura).where(versiones.c.cuerpo_id == compartido.id,
                                                                            versiones.c.numero == compartido.version_activa)).scalar()
        claves = bind.execute(sa.select(siniestros.c.clave).where(siniestros.c.cuenta == cuenta).order_by(siniestros.c.orden, siniestros.c.clave)).scalars().all()
        for clave in claves:
            existe = bind.execute(sa.select(cuerpos.c.id).where(cuerpos.c.cuenta == cuenta, cuerpos.c.tipo_id == aviso, cuerpos.c.siniestro == clave)).first()
            if existe is not None:
                continue
            bind.execute(cuerpos.insert().values(cuenta=cuenta, tipo_id=aviso, siniestro=clave, conector_id=compartido.conector_id,
                                                 raiz_xml=compartido.raiz_xml or "Documento", version_activa=1 if estructura is not None else None))
            nuevo = bind.execute(sa.select(cuerpos.c.id).where(cuerpos.c.cuenta == cuenta, cuerpos.c.tipo_id == aviso, cuerpos.c.siniestro == clave)).scalar_one()
            if estructura is not None:
                bind.execute(versiones.insert().values(cuerpo_id=nuevo, numero=1, estructura=estructura, nota=NOTA))
            copiados += 1
    return copiados


@contextmanager
def _conservar_versiones_sqlite() -> Iterator[None]:
    """Solo SQLite (pruebas): batch recrea la tabla y, con las llaves foráneas encendidas, el DROP de la anterior borra en
    cascada las versiones. Se guardan antes y se reponen las que falten. En MySQL es un ALTER TABLE: no aplica."""
    if context.is_offline_mode() or op.get_context().dialect.name != "sqlite":
        yield
        return
    bind = op.get_bind()
    columnas = "id, cuerpo_id, numero, estructura, nota, creado"
    guardadas = [dict(fila._mapping) for fila in bind.execute(sa.text(f"SELECT {columnas} FROM {VERSIONES}"))]
    yield
    quedan = {fila[0] for fila in bind.execute(sa.text(f"SELECT id FROM {VERSIONES}"))}
    cuerpos = {fila[0] for fila in bind.execute(sa.text(f"SELECT id FROM {CUERPOS}"))}
    for fila in guardadas:
        if fila["id"] not in quedan and fila["cuerpo_id"] in cuerpos:
            bind.execute(sa.text(f"INSERT INTO {VERSIONES} ({columnas}) VALUES (:id, :cuerpo_id, :numero, :estructura, :nota, :creado)"), fila)


def upgrade() -> None:
    with _conservar_versiones_sqlite(), op.batch_alter_table(CUERPOS) as tabla:
        tabla.add_column(sa.Column("siniestro", sa.String(40), nullable=False, server_default=sa.text("''"),
                                   comment="Aviso de siniestro: clave del tipo de siniestro (sin-gmm…); vacío = la estructura del tipo de documento (compartida)"))
        tabla.drop_constraint(UNICA_ANTES, type_="unique")
        tabla.create_unique_constraint(UNICA_NUEVA, ["cuenta", "tipo_id", "siniestro"])
    if context.is_offline_mode():
        op.execute(f"-- 0016: la copia de la estructura compartida del Aviso de siniestro a cada tipo de siniestro se hace solo "
                   f"con 'alembic upgrade head' (lee los tipos de documento de Nexora). Sin ella Nexora usa la compartida.")
        return
    copiados = _copiar_compartida()
    logger.info("0016: estructura compartida del Aviso de siniestro copiada a %d tipo(s) de siniestro", copiados)


def downgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        ids = [fila[0] for fila in bind.execute(sa.text(f"SELECT id FROM {CUERPOS} WHERE siniestro <> ''")).all()]
        for cuerpo_id in ids:
            bind.execute(sa.text(f"DELETE FROM {VERSIONES} WHERE cuerpo_id = :id"), {"id": cuerpo_id})
        bind.execute(sa.text(f"DELETE FROM {CUERPOS} WHERE siniestro <> ''"))
    else:
        op.execute(f"DELETE FROM {VERSIONES} WHERE cuerpo_id IN (SELECT id FROM (SELECT id FROM {CUERPOS} WHERE siniestro <> '') AS t)")
        op.execute(f"DELETE FROM {CUERPOS} WHERE siniestro <> ''")
    with _conservar_versiones_sqlite(), op.batch_alter_table(CUERPOS) as tabla:
        tabla.drop_constraint(UNICA_NUEVA, type_="unique")
        tabla.create_unique_constraint(UNICA_ANTES, ["cuenta", "tipo_id"])
        tabla.drop_column("siniestro")
