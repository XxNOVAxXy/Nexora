"""Dónde se guarda el catálogo de tipos de siniestro (``siniestros.py``). Misma interfaz en los dos modos:

- ``leer(cuenta)`` → ``[{clave, nombre, palabras_clave, activo, sistema, orden, version_activa, versiones: [{numero, campos,
  origen, nota, creado}]}]`` en el orden de ``orden``.
- ``escribir(cuenta, tipo)``: crea o actualiza un tipo de siniestro (por su ``clave``) y agrega sus versiones nuevas (una
  versión guardada no cambia nunca).

``SiniestrosDb``: tablas ``<prefijo>tipos_siniestro`` y ``<prefijo>tipo_siniestro_versiones`` (Alembic 0010).
``SiniestrosJson``: ``<datos>/siniestros.json`` (modo json, pruebas).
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

from ..db import TipoSiniestro, TipoSiniestroVersion, a_iso, a_utc, ahora_utc

logger = logging.getLogger("nexora.repos.siniestros")


class FaltaMigracionSiniestros(RuntimeError):
    """No existen las tablas del catálogo de tipos de siniestro: falta aplicar la migración 0010."""


def _copia(valor: Any) -> Any:
    return json.loads(json.dumps(valor))


class SiniestrosJson:
    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta
        self._lock = threading.RLock()

    def _leer(self) -> dict[str, Any]:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8")) if self.ruta.exists() else {}
        except (OSError, ValueError) as error:
            logger.warning("siniestros.json danado (%s): se ignora", error)
            datos = {}
        if not isinstance(datos.get("cuentas"), dict):
            datos = {"schema": 1, "cuentas": {}}
        return datos

    def leer(self, cuenta: str) -> list[dict[str, Any]]:
        with self._lock:
            tipos = self._leer()["cuentas"].get(cuenta.strip().lower()) or []
            return sorted(_copia(tipos), key=lambda tipo: (int(tipo.get("orden") or 0), tipo.get("nombre") or ""))

    def escribir(self, cuenta: str, tipo: dict[str, Any]) -> None:
        from ..extracciones import escribir_atomico

        with self._lock:
            todo = self._leer()
            lista = todo["cuentas"].setdefault(cuenta.strip().lower(), [])
            anterior = next((item for item in lista if item["clave"] == tipo["clave"]), None)
            if any(comun["nombre"] == tipo["nombre"] and comun["clave"] != tipo["clave"] for comun in lista):
                raise ValueError("Ya hay un tipo de siniestro con ese nombre.")
            nuevo = _copia(tipo)
            if anterior is not None:
                # Las versiones guardadas no cambian: solo se agregan las nuevas.
                numeros = {version["numero"] for version in anterior.get("versiones") or []}
                nuevo["versiones"] = [*(anterior.get("versiones") or []), *(version for version in nuevo.get("versiones") or [] if version["numero"] not in numeros)]
                lista[lista.index(anterior)] = nuevo
            else:
                lista.append(nuevo)
            escribir_atomico(self.ruta, todo)


class SiniestrosDb:
    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self.sesiones = sesiones

    @staticmethod
    def _envolver(trabajo: Any) -> Any:
        try:
            return trabajo()
        except (OperationalError, ProgrammingError) as error:
            raise FaltaMigracionSiniestros("No existen las tablas del catálogo de tipos de siniestro: aplica la migración 0010_tipos_siniestro "
                                           "(ver docs/db/LEEME.md).") from error

    def leer(self, cuenta: str) -> list[dict[str, Any]]:
        def leer() -> list[dict[str, Any]]:
            with self.sesiones.begin() as sesion:
                filas = sesion.scalars(select(TipoSiniestro).where(TipoSiniestro.cuenta == cuenta.strip().lower())
                                       .order_by(TipoSiniestro.orden, TipoSiniestro.nombre)).all()
                resultado = []
                for fila in filas:
                    versiones = sesion.scalars(select(TipoSiniestroVersion).where(TipoSiniestroVersion.tipo_siniestro_id == fila.id)
                                               .order_by(TipoSiniestroVersion.numero)).all()
                    resultado.append({
                        "clave": fila.clave, "nombre": fila.nombre, "palabras_clave": list(fila.palabras_clave or []), "activo": bool(fila.activo),
                        "sistema": bool(fila.sistema), "orden": fila.orden, "version_activa": fila.version_activa,
                        "versiones": [{"numero": version.numero, "campos": version.campos, "origen": version.origen, "nota": version.nota,
                                       "creado": a_iso(version.creado)} for version in versiones],
                    })
                return resultado
        return self._envolver(leer)

    def escribir(self, cuenta: str, tipo: dict[str, Any]) -> None:
        def escribir() -> None:
            with self.sesiones.begin() as sesion:
                cuenta_normal = cuenta.strip().lower()
                fila = sesion.scalars(select(TipoSiniestro).where(TipoSiniestro.cuenta == cuenta_normal, TipoSiniestro.clave == tipo["clave"])).first()
                otra = sesion.scalars(select(TipoSiniestro.clave).where(TipoSiniestro.cuenta == cuenta_normal, TipoSiniestro.nombre == tipo["nombre"],
                                                                        TipoSiniestro.clave != tipo["clave"])).first()
                if otra is not None:
                    raise ValueError("Ya hay un tipo de siniestro con ese nombre.")
                if fila is None:
                    fila = TipoSiniestro(cuenta=cuenta_normal, clave=tipo["clave"], creado=ahora_utc())
                    sesion.add(fila)
                fila.nombre = tipo["nombre"]
                fila.palabras_clave = list(tipo.get("palabras_clave") or [])
                fila.activo = bool(tipo.get("activo", True))
                fila.sistema = bool(tipo.get("sistema"))
                fila.orden = int(tipo.get("orden") or 0)
                fila.version_activa = tipo.get("version_activa")
                fila.actualizado = ahora_utc()
                sesion.flush()
                existentes = set(sesion.scalars(select(TipoSiniestroVersion.numero).where(TipoSiniestroVersion.tipo_siniestro_id == fila.id)))
                for version in tipo.get("versiones") or []:
                    if version["numero"] not in existentes:
                        sesion.add(TipoSiniestroVersion(tipo_siniestro_id=fila.id, numero=version["numero"], campos=version["campos"],
                                                        origen=version.get("origen") or "manual", nota=version.get("nota"),
                                                        creado=a_utc(version.get("creado")) or ahora_utc()))
        self._envolver(escribir)
