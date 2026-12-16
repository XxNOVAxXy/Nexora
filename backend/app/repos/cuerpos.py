"""Dónde se guarda la estructura del cuerpo de cada tipo de documento (``cuerpos.py``). Misma interfaz en los dos modos:

- ``leer(cuenta, tipo_id, siniestro="")`` → ``{conector_id, raiz_xml, version_activa, versiones: [{numero, estructura, nota,
  creado}]}`` o ``None``. ``conector_id`` es la clave pública del conector (``conector-savedata``…). ``siniestro``: en el
  Aviso de siniestro, la clave del tipo de siniestro (Alembic 0016); vacío = la del tipo de documento (compartida).
- ``escribir(cuenta, tipo_id, datos, siniestro="")``: guarda la configuración y agrega las versiones nuevas (una versión
  guardada no cambia nunca).
- ``usos(conector_id)`` → ``[(cuenta, tipo_id)]`` que mandan a ese conector (sin repetir; también por tipo de siniestro).
- ``claves()`` → ``[(cuenta, tipo_id)]`` de las configuraciones de tipo de documento (sin las de tipo de siniestro).

``CuerposDb``: tablas ``<prefijo>cuerpos`` y ``<prefijo>cuerpo_versiones`` (Alembic 0009). ``CuerposJson``:
``<datos>/cuerpos.json`` (modo json, pruebas).
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

from ..db import Conector, Cuerpo, CuerpoVersion, a_iso, a_utc, ahora_utc

logger = logging.getLogger("nexora.repos.cuerpos")


class FaltaMigracionCuerpos(RuntimeError):
    """No existen las tablas de la estructura del cuerpo: falta aplicar la migración 0009."""


class CuerposJson:
    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta
        self._lock = threading.RLock()

    def _leer(self) -> dict[str, Any]:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8")) if self.ruta.exists() else {}
        except (OSError, ValueError) as error:
            logger.warning("cuerpos.json danado (%s): se ignora", error)
            datos = {}
        if not isinstance(datos.get("cuerpos"), dict):
            datos = {"schema": 1, "cuerpos": {}}
        return datos

    @staticmethod
    def _clave(cuenta: str, tipo_id: str, siniestro: str = "") -> str:
        base = f"{cuenta.strip().lower()}|{tipo_id}"
        return f"{base}|{siniestro}" if siniestro else base

    def leer(self, cuenta: str, tipo_id: str, siniestro: str = "") -> dict[str, Any] | None:
        with self._lock:
            valor = self._leer()["cuerpos"].get(self._clave(cuenta, tipo_id, siniestro))
            return json.loads(json.dumps(valor)) if valor else None

    def escribir(self, cuenta: str, tipo_id: str, datos: dict[str, Any], siniestro: str = "") -> None:
        from ..extracciones import escribir_atomico

        with self._lock:
            todo = self._leer()
            todo["cuerpos"][self._clave(cuenta, tipo_id, siniestro)] = {**datos, "cuenta": cuenta.strip().lower(), "tipo_id": tipo_id, "siniestro": siniestro}
            escribir_atomico(self.ruta, todo)

    def usos(self, conector_id: str) -> list[tuple[str, str]]:
        with self._lock:
            return list(dict.fromkeys((valor.get("cuenta", ""), valor.get("tipo_id", "")) for valor in self._leer()["cuerpos"].values()
                                      if valor.get("conector_id") == conector_id))

    def claves(self) -> list[tuple[str, str]]:
        with self._lock:
            return [(valor.get("cuenta", ""), valor.get("tipo_id", "")) for valor in self._leer()["cuerpos"].values() if not valor.get("siniestro")]


class CuerposDb:
    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self.sesiones = sesiones

    @staticmethod
    def _envolver(trabajo: Any) -> Any:
        try:
            return trabajo()
        except (OperationalError, ProgrammingError) as error:
            raise FaltaMigracionCuerpos("No existen las tablas de la estructura del cuerpo: aplica las migraciones 0009_cuerpos y 0016_cuerpos_por_siniestro (ver docs/db/LEEME.md).") from error

    def leer(self, cuenta: str, tipo_id: str, siniestro: str = "") -> dict[str, Any] | None:
        def leer() -> dict[str, Any] | None:
            with self.sesiones.begin() as sesion:
                fila = sesion.scalars(select(Cuerpo).where(Cuerpo.cuenta == cuenta.strip().lower(), Cuerpo.tipo_id == tipo_id, Cuerpo.siniestro == siniestro)).first()
                if fila is None:
                    return None
                clave = sesion.scalars(select(Conector.clave).where(Conector.id == fila.conector_id)).first() if fila.conector_id else None
                versiones = sesion.scalars(select(CuerpoVersion).where(CuerpoVersion.cuerpo_id == fila.id).order_by(CuerpoVersion.numero)).all()
                return {"conector_id": clave, "raiz_xml": fila.raiz_xml, "version_activa": fila.version_activa,
                        "versiones": [{"numero": version.numero, "estructura": version.estructura, "nota": version.nota, "creado": a_iso(version.creado)} for version in versiones]}
        return self._envolver(leer)

    def escribir(self, cuenta: str, tipo_id: str, datos: dict[str, Any], siniestro: str = "") -> None:
        def escribir() -> None:
            with self.sesiones.begin() as sesion:
                conector = None
                if datos.get("conector_id"):
                    conector = sesion.scalars(select(Conector.id).where(Conector.clave == datos["conector_id"])).first()
                    if conector is None:
                        raise KeyError("El conector ya no existe.")
                fila = sesion.scalars(select(Cuerpo).where(Cuerpo.cuenta == cuenta.strip().lower(), Cuerpo.tipo_id == tipo_id, Cuerpo.siniestro == siniestro)).first()
                if fila is None:
                    fila = Cuerpo(cuenta=cuenta.strip().lower(), tipo_id=tipo_id, siniestro=siniestro, creado=ahora_utc())
                    sesion.add(fila)
                fila.conector_id = conector
                fila.raiz_xml = datos.get("raiz_xml") or "Documento"
                fila.version_activa = datos.get("version_activa")
                fila.actualizado = ahora_utc()
                sesion.flush()
                existentes = set(sesion.scalars(select(CuerpoVersion.numero).where(CuerpoVersion.cuerpo_id == fila.id)))
                for version in datos.get("versiones") or []:
                    if version["numero"] not in existentes:
                        sesion.add(CuerpoVersion(cuerpo_id=fila.id, numero=version["numero"], estructura=version["estructura"], nota=version.get("nota"),
                                                 creado=a_utc(version.get("creado")) or ahora_utc()))
        self._envolver(escribir)

    def usos(self, conector_id: str) -> list[tuple[str, str]]:
        def buscar() -> list[tuple[str, str]]:
            with self.sesiones.begin() as sesion:
                filas = sesion.execute(select(Cuerpo.cuenta, Cuerpo.tipo_id).join(Conector, Conector.id == Cuerpo.conector_id).where(Conector.clave == conector_id)).all()
                return list(dict.fromkeys((fila[0], fila[1]) for fila in filas))
        return self._envolver(buscar)

    def claves(self) -> list[tuple[str, str]]:
        def buscar() -> list[tuple[str, str]]:
            with self.sesiones.begin() as sesion:
                return [(fila[0], fila[1]) for fila in sesion.execute(select(Cuerpo.cuenta, Cuerpo.tipo_id).where(Cuerpo.siniestro == "")).all()]
        return self._envolver(buscar)
