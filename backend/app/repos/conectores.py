"""Dónde se guardan los conectores. La misma interfaz en los dos modos (``todos``, ``guardar``, ``borrar``) con el formato
interno de ``conectores.py``: ``{id, nombre, url, usa_savedata_url, metodo, headers, formato, envolver, campo_envoltura,
validar_code, activo, predeterminado, por_defecto, creado, actualizado}`` (``id`` es la clave pública: ``conector-savedata``…).

- ``ConectoresDb``: tabla ``<prefijo>conectores`` (Alembic 0008, que crea SaveData). La primera vez que se usa, si existe
  ``<datos>/conectores.json`` (de cuando se guardaban en archivo), lo importa (por clave: no duplica) y lo renombra a
  ``conectores.json.importado``. Los headers sensibles ya venían cifrados con la misma llave: se copian tal cual.
- ``ConectoresJson``: ``<datos>/conectores.json`` (modo json, para pruebas). Crea SaveData la primera vez.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

from ..db import Conector, a_iso, a_utc, ahora_utc

logger = logging.getLogger("nexora.repos.conectores")

CAMPOS = ("nombre", "url", "usa_savedata_url", "metodo", "headers", "formato", "envolver", "campo_envoltura", "validar_code", "activo", "predeterminado", "por_defecto")


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _escribir_atomico(ruta: Path, datos: Any) -> None:
    from ..extracciones import escribir_atomico

    escribir_atomico(ruta, datos)


def conector_savedata(ahora: str | None = None) -> dict[str, Any]:
    """El SaveData de siempre: POST, JSON dentro de "data", valida el code y toma la URL de SAVEDATA_URL."""
    momento = ahora or _ahora()
    return {"id": "conector-savedata", "nombre": "SaveData", "url": "", "usa_savedata_url": True, "metodo": "POST", "headers": [],
            "formato": "json", "envolver": True, "campo_envoltura": "data", "validar_code": True, "activo": True,
            "predeterminado": True, "por_defecto": True, "creado": momento, "actualizado": momento}


class FaltaMigracion(RuntimeError):
    """La tabla de conectores no existe: falta aplicar la migración 0008."""


class ConectoresJson:
    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta
        self._lock = threading.RLock()

    def _leer(self) -> dict[str, Any]:
        datos: Any = None
        if self.ruta.exists():
            try:
                datos = json.loads(self.ruta.read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                logger.warning("conectores.json danado (%s): se usa solo SaveData", error)
        if not isinstance(datos, dict) or not isinstance(datos.get("conectores"), list):
            datos = {"schema": 1, "conectores": [], "sembrado": False}
        if not datos.get("sembrado"):
            # Una sola vez (igual que la migración 0008): si lo eliminan, no vuelve.
            if not any(item.get("id") == "conector-savedata" for item in datos["conectores"]):
                datos["conectores"].insert(0, conector_savedata())
            datos["sembrado"] = True
            datos["por_defecto"] = True
            try:
                _escribir_atomico(self.ruta, datos)
            except OSError as error:
                logger.warning("No se pudo guardar conectores.json: %s", error)
        if not datos.get("por_defecto"):
            # Igual que la migración 0011: SaveData queda «Por defecto» si está activo (una sola vez).
            for item in datos["conectores"]:
                item["por_defecto"] = bool(item.get("id") == "conector-savedata" and item.get("activo", True))
            datos["por_defecto"] = True
            try:
                _escribir_atomico(self.ruta, datos)
            except OSError as error:
                logger.warning("No se pudo guardar conectores.json: %s", error)
        return datos

    def todos(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._leer()["conectores"]]

    def guardar(self, conector: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            datos = self._leer()
            lista = datos["conectores"]
            indice = next((i for i, item in enumerate(lista) if item.get("id") == conector["id"]), None)
            if indice is None:
                lista.append(dict(conector))
            else:
                lista[indice] = dict(conector)
            _escribir_atomico(self.ruta, datos)
            return dict(conector)

    def borrar(self, clave: str) -> None:
        with self._lock:
            datos = self._leer()
            datos["conectores"] = [item for item in datos["conectores"] if item.get("id") != clave]
            _escribir_atomico(self.ruta, datos)


class ConectoresDb:
    def __init__(self, sesiones: sessionmaker[Session], json_anterior: Path | None = None) -> None:
        self.sesiones = sesiones
        self.json_anterior = json_anterior
        self._importado = False
        self._lock = threading.RLock()

    @staticmethod
    def _dict(fila: Conector) -> dict[str, Any]:
        return {"id": fila.clave, "nombre": fila.nombre, "url": fila.url or "", "usa_savedata_url": bool(fila.usa_savedata_url), "metodo": fila.metodo,
                "headers": list(fila.headers or []), "formato": fila.formato, "envolver": bool(fila.envolver), "campo_envoltura": fila.campo_envoltura,
                "validar_code": bool(fila.validar_code), "activo": bool(fila.activo), "predeterminado": bool(fila.predeterminado),
                "por_defecto": bool(fila.por_defecto),
                "creado": a_iso(fila.creado), "actualizado": a_iso(fila.actualizado), "_fila": fila.id}

    @staticmethod
    def _aplicar(fila: Conector, conector: dict[str, Any]) -> None:
        for campo in CAMPOS:
            if campo in conector:
                setattr(fila, campo, conector[campo])
        fila.url = (conector.get("url") or "").strip() or None
        fila.headers = list(conector.get("headers") or [])
        fila.actualizado = a_utc(conector.get("actualizado")) or ahora_utc()

    def _importar_json(self) -> None:
        """Lo de ``conectores.json`` pasa a la tabla una sola vez (por clave) y el archivo se renombra."""
        if self._importado:
            return
        self._importado = True
        ruta = self.json_anterior
        if ruta is None or not ruta.exists():
            return
        try:
            datos = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            logger.warning("conectores.json ilegible; no se importa: %s", error)
            return
        lista = [item for item in (datos.get("conectores") if isinstance(datos, dict) else None) or [] if isinstance(item, dict) and item.get("id") and item.get("nombre")]
        with self.sesiones.begin() as sesion:
            for item in lista:
                fila = sesion.scalars(select(Conector).where(Conector.clave == str(item["id"])[:40])).first()
                otro = sesion.scalars(select(Conector).where(Conector.nombre == str(item["nombre"])[:80])).first()
                if fila is None and otro is not None:
                    logger.warning("Conector %s no se importa: ya hay otro con el nombre %s", item["id"], item["nombre"])
                    continue
                if fila is None:
                    fila = Conector(clave=str(item["id"])[:40], creado=a_utc(item.get("creado")) or ahora_utc())
                    sesion.add(fila)
                self._aplicar(fila, item)
        destino = ruta.with_name(ruta.name + ".importado")
        try:
            ruta.replace(destino)
        except OSError as error:
            logger.warning("Se importaron los conectores, pero no se pudo renombrar %s: %s", ruta, error)
        logger.info("Conectores importados de %s a la base de datos: %d", ruta.name, len(lista))

    def _con_tabla(self, trabajo: Any) -> Any:
        try:
            with self._lock:
                self._importar_json()
            return trabajo()
        except (OperationalError, ProgrammingError) as error:
            raise FaltaMigracion("No existe la tabla de conectores: aplica la migración 0008_conectores (ver docs/db/LEEME.md).") from error

    def todos(self) -> list[dict[str, Any]]:
        def leer() -> list[dict[str, Any]]:
            with self.sesiones.begin() as sesion:
                return [self._dict(fila) for fila in sesion.scalars(select(Conector).order_by(Conector.id))]
        return self._con_tabla(leer)

    def guardar(self, conector: dict[str, Any]) -> dict[str, Any]:
        def escribir() -> dict[str, Any]:
            with self.sesiones.begin() as sesion:
                fila = sesion.scalars(select(Conector).where(Conector.clave == conector["id"])).first()
                if fila is None:
                    fila = Conector(clave=conector["id"], creado=a_utc(conector.get("creado")) or ahora_utc())
                    sesion.add(fila)
                self._aplicar(fila, conector)
                sesion.flush()
                return self._dict(fila)
        return self._con_tabla(escribir)

    def borrar(self, clave: str) -> None:
        def quitar() -> None:
            with self.sesiones.begin() as sesion:
                sesion.execute(delete(Conector).where(Conector.clave == clave))
        self._con_tabla(quitar)

    def fila_de(self, clave: str) -> int | None:
        """Id numérico del renglón (para llaves foráneas de otras tablas)."""
        def buscar() -> int | None:
            with self.sesiones.begin() as sesion:
                return sesion.scalars(select(Conector.id).where(Conector.clave == clave)).first()
        return self._con_tabla(buscar)
