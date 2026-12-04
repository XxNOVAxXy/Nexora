"""Almacén de extracciones en base de datos (columna ``datos`` de ``nexora_documentos``).

En modo ``NEXORA_ALMACEN=db`` reemplaza el guardado en archivos locales ``backend/data/extracciones/``:
cada documento guarda su extracción completa en ``nexora_documentos.datos`` (JSONNexora), conviviendo con
``nexora_documentos.recepcion`` sin sobrescribir metadatos de recepción ni requerir tablas nuevas.

Al arrancar, si existen archivos JSON previos en ``backend/data/extracciones/``, los importa una sola vez
a ``nexora_documentos.datos`` (sin pisar registros que ya tengan datos en BD) y elimina los archivos locales
ya importados para que no queden duplicados en disco.
"""

from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from ..db import Documento, ahora_utc
from ..extracciones import AlmacenExtracciones
from .db import CuentasDb

logger = logging.getLogger("nexora.extracciones.db")


class AlmacenExtraccionesDb(AlmacenExtracciones):
    def __init__(self, sesiones: sessionmaker[Session], cuentas: CuentasDb, *, envios: Any = None,
                 importar_desde: Path | None = None) -> None:
        super().__init__(None)
        self.sesiones = sesiones
        self.cuentas = cuentas
        self.envios = envios
        if importar_desde is not None:
            self.importar_json_previos(importar_desde)

    def _consulta(self, cuenta_ids: list[int], message_id: str, part_id: str) -> Any:
        return (
            select(Documento)
            .where(Documento.cuenta_id.in_(cuenta_ids), Documento.message_id == message_id, Documento.part_id == part_id)
            .order_by(Documento.actualizado.desc(), Documento.id.desc())
        )

    def _leer_doc(self, email: str, message_id: str, part_id: str) -> dict[str, Any] | None:
        cuenta_ids = self.cuentas.ids_de(email)
        if not cuenta_ids:
            return None
        with self.sesiones.begin() as sesion:
            fila = sesion.scalars(self._consulta(cuenta_ids, message_id, part_id)).first()
            if fila is None or not isinstance(fila.datos, dict) or not fila.datos:
                return None
            return copy.deepcopy(fila.datos)

    def _escribir_doc(self, email: str, message_id: str, part_id: str, documento: dict[str, Any]) -> None:
        cuenta_id_db = self.cuentas.id_de(email)
        assert cuenta_id_db is not None
        payload = copy.deepcopy(documento)
        for intento in range(2):
            cuenta_ids = self.cuentas.ids_de(email) or [cuenta_id_db]
            ahora = ahora_utc()
            try:
                with self.sesiones.begin() as sesion:
                    fila = sesion.scalars(self._consulta(cuenta_ids, message_id, part_id).with_for_update()).first()
                    if fila is None:
                        tipo_doc = payload.get("tipo_documento") if isinstance(payload.get("tipo_documento"), dict) else {}
                        fila = Documento(
                            cuenta_id=cuenta_id_db,
                            message_id=message_id[:191],
                            part_id=part_id[:100],
                            nombre_archivo=str(payload.get("filename") or "")[:255],
                            ruta_original="",
                            sha256="",
                            tipo=str(tipo_doc.get("codigo"))[:10] if tipo_doc.get("codigo") else None,
                            aseguradora=str(tipo_doc.get("aseguradora"))[:150] if tipo_doc.get("aseguradora") else None,
                            estructura=str(tipo_doc.get("estructura"))[:150] if tipo_doc.get("estructura") else None,
                            version=tipo_doc.get("version_campos") if isinstance(tipo_doc.get("version_campos"), int) else None,
                            modo=str(tipo_doc.get("modo"))[:10] if tipo_doc.get("modo") else None,
                            estado=str(payload.get("estado") or "extraido")[:30],
                            datos=payload,
                            creado=ahora,
                            actualizado=ahora,
                        )
                        sesion.add(fila)
                    else:
                        fila.datos = payload
                        fila.actualizado = ahora
                        if not fila.nombre_archivo and payload.get("filename"):
                            fila.nombre_archivo = str(payload["filename"])[:255]
                    sesion.flush()
                    return
            except IntegrityError:
                if intento:
                    raise
        raise RuntimeError("No se pudo guardar la extraccion en base de datos")  # pragma: no cover

    def _iterar_docs(self, email: str) -> list[dict[str, Any]]:
        cuenta_ids = self.cuentas.ids_de(email)
        if not cuenta_ids:
            return []
        with self.sesiones.begin() as sesion:
            unicos: dict[tuple[str, str], dict[str, Any]] = {}
            consulta = (
                select(Documento)
                .where(Documento.cuenta_id.in_(cuenta_ids), Documento.datos.is_not(None))
                .order_by(Documento.actualizado, Documento.id)
            )
            for fila in sesion.scalars(consulta):
                if isinstance(fila.datos, dict) and fila.datos:
                    unicos[(fila.message_id, fila.part_id)] = copy.deepcopy(fila.datos)
        return list(unicos.values())

    def importar_json_previos(self, raiz: Path) -> int:
        """Importa una sola vez los JSON que hubiera en ``backend/data/extracciones/`` y borra los archivos importados."""
        if not raiz.is_dir():
            return 0
        importados = 0
        carpetas: set[Path] = set()
        for ruta in sorted(raiz.rglob("*.json")):
            if not ruta.is_file():
                continue
            carpetas.add(ruta.parent)
            try:
                documento = json.loads(ruta.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, UnicodeDecodeError):
                logger.warning("No se pudo leer extraccion local previa %s; se conserva en disco", ruta.name)
                continue
            if not isinstance(documento, dict):
                continue
            email = str(documento.get("cuenta") or "").strip().lower()
            message_id = str(documento.get("messageId") or "").strip()
            part_id = str(documento.get("partId") or "").strip()
            if not email or not message_id or not part_id:
                logger.warning("Extraccion local previa incompleta %s; se conserva en disco", ruta.name)
                continue
            try:
                existente = self._leer_doc(email, message_id, part_id)
                if existente is None:
                    self._escribir_doc(email, message_id, part_id, documento)
                    if self.envios is not None and documento.get("envios"):
                        self._sincronizar_envios(email, message_id, part_id, list(documento["envios"]))
                    importados += 1
                ruta.unlink(missing_ok=True)
            except Exception:
                logger.exception("No se pudo importar extraccion local previa %s; se conserva en disco", ruta.name)
        for carpeta in sorted(carpetas, key=lambda p: len(p.parts), reverse=True):
            if carpeta != raiz:
                try:
                    carpeta.rmdir()
                except OSError:
                    pass
        if importados:
            logger.info("Se importaron %d extraccion(es) locales previas a nexora_documentos.datos", importados)
        return importados
