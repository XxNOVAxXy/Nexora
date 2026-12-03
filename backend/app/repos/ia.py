"""Registro de llamadas a la IA (``gemini.py`` escribe un renglón por intento). Misma interfaz en los dos modos:

- ``registrar(llamada)``: ``{proveedor, modelo, operacion, intento, milisegundos, resultado, codigo, estado_http, detalle}``.
  Nunca lleva contenido de documentos, prompts, respuestas ni la API key (``limpiar`` descarta cualquier otro campo).
- ``recientes(limite)`` → las últimas llamadas, de la más nueva a la más vieja.
- ``resumen(desde)`` → por proveedor y modelo: llamadas, éxitos, tasa de éxito, milisegundos promedio y errores por código.

``LlamadasIaDb``: tabla ``<prefijo>ia_llamadas`` (Alembic 0012). ``LlamadasIaJson``: ``<datos>/ia_llamadas.json`` (modo
json, pruebas), con las últimas ``MAX_JSON`` llamadas.

Modelos descartados (404 o retirados), persistentes: ``todos(proveedor)`` → ``{modelo: motivo}``, ``descartar(proveedor,
modelo, motivo, codigo)`` y ``rehabilitar(proveedor, modelo | None)`` (sin modelo, todos los del proveedor).
``DescartadosIaDb``: tabla ``<prefijo>ia_modelos_descartados`` (Alembic 0013). ``DescartadosIaJson``:
``<datos>/ia_descartados.json``.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from ..db import IaLlamada, IaModeloDescartado, a_iso, a_utc, ahora_utc

logger = logging.getLogger("nexora.repos.ia")

MAX_JSON = 5000
RESULTADOS = ("ok", "error")


def limpiar(llamada: dict[str, Any]) -> dict[str, Any]:
    """Solo los campos del registro, recortados a lo que cabe en la tabla. Los tokens son los únicos datos de ``detalle``."""
    detalle = llamada.get("detalle") if isinstance(llamada.get("detalle"), dict) else {}
    tokens = {clave: int(valor) for clave, valor in detalle.items() if clave in {"entrada", "salida", "razonamiento"} and isinstance(valor, int)}
    estado = llamada.get("estado_http")
    return {
        "proveedor": str(llamada.get("proveedor") or "gemini")[:20],
        "modelo": str(llamada.get("modelo") or "")[:100],
        "operacion": str(llamada.get("operacion") or "extraccion")[:20],
        "intento": max(1, int(llamada.get("intento") or 1)),
        "milisegundos": max(0, int(llamada.get("milisegundos") or 0)),
        "resultado": "ok" if llamada.get("resultado") == "ok" else "error",
        "codigo": (str(llamada["codigo"])[:40] if llamada.get("codigo") else None),
        "estado_http": estado if isinstance(estado, int) and not isinstance(estado, bool) else None,
        "detalle": tokens or None,
    }


def resumir(llamadas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Por (proveedor, modelo): llamadas, éxitos, tasa (0 a 1), ms promedio (de todas y de las correctas) y errores por código."""
    grupos: dict[tuple[str, str], dict[str, Any]] = {}
    for llamada in llamadas:
        grupo = grupos.setdefault((llamada["proveedor"], llamada["modelo"]), {"proveedor": llamada["proveedor"], "modelo": llamada["modelo"], "llamadas": 0,
                                                                            "exitos": 0, "_ms": 0, "_ms_ok": 0, "errores": {}})
        grupo["llamadas"] += 1
        grupo["_ms"] += llamada["milisegundos"]
        if llamada["resultado"] == "ok":
            grupo["exitos"] += 1
            grupo["_ms_ok"] += llamada["milisegundos"]
        else:
            codigo = llamada.get("codigo") or "desconocido"
            grupo["errores"][codigo] = grupo["errores"].get(codigo, 0) + 1
    salida = []
    for grupo in grupos.values():
        total, exitos = grupo.pop("llamadas"), grupo["exitos"]
        ms, ms_ok = grupo.pop("_ms"), grupo.pop("_ms_ok")
        salida.append({**grupo, "llamadas": total, "tasa_exito": round(exitos / total, 3) if total else 0.0,
                       "ms_promedio": round(ms / total) if total else None, "ms_promedio_ok": round(ms_ok / exitos) if exitos else None})
    return sorted(salida, key=lambda item: (item["proveedor"], -item["llamadas"], item["modelo"]))


class LlamadasIaJson:
    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta
        self._lock = threading.Lock()

    def _leer(self) -> list[dict[str, Any]]:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8")) if self.ruta.exists() else {}
        except (OSError, ValueError) as error:
            logger.warning("ia_llamadas.json dañado (%s): se empieza de nuevo", error)
            datos = {}
        lista = datos.get("llamadas") if isinstance(datos, dict) else None
        return lista if isinstance(lista, list) else []

    def registrar(self, llamada: dict[str, Any]) -> None:
        from ..extracciones import escribir_atomico

        renglon = {**limpiar(llamada), "fecha": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        with self._lock:
            lista = [*self._leer(), renglon][-MAX_JSON:]
            escribir_atomico(self.ruta, {"schema": 1, "llamadas": lista})

    def recientes(self, limite: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            return list(reversed(self._leer()))[:max(1, limite)]

    def resumen(self, desde: datetime | None = None) -> list[dict[str, Any]]:
        with self._lock:
            lista = self._leer()
        if desde is not None:
            limite = a_iso(a_utc(desde)) or ""
            lista = [item for item in lista if str(item.get("fecha") or "") >= limite]
        return resumir(lista)


class LlamadasIaDb:
    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self.sesiones = sesiones

    @staticmethod
    def _dict(fila: IaLlamada) -> dict[str, Any]:
        return {"fecha": a_iso(fila.fecha), "proveedor": fila.proveedor, "modelo": fila.modelo, "operacion": fila.operacion, "intento": fila.intento,
                "milisegundos": fila.milisegundos, "resultado": fila.resultado, "codigo": fila.codigo, "estado_http": fila.estado_http, "detalle": fila.detalle}

    def registrar(self, llamada: dict[str, Any]) -> None:
        with self.sesiones.begin() as sesion:
            sesion.add(IaLlamada(**limpiar(llamada), fecha=ahora_utc()))

    def recientes(self, limite: int = 50) -> list[dict[str, Any]]:
        with self.sesiones.begin() as sesion:
            filas = sesion.scalars(select(IaLlamada).order_by(IaLlamada.id.desc()).limit(max(1, limite))).all()
            return [self._dict(fila) for fila in filas]

    def resumen(self, desde: datetime | None = None) -> list[dict[str, Any]]:
        consulta = select(IaLlamada)
        if desde is not None:
            consulta = consulta.where(IaLlamada.fecha >= a_utc(desde))
        with self.sesiones.begin() as sesion:
            return resumir([self._dict(fila) for fila in sesion.scalars(consulta)])


class DescartadosIaJson:
    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta
        self._lock = threading.Lock()

    def _leer(self) -> dict[str, dict[str, Any]]:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8")) if self.ruta.exists() else {}
        except (OSError, ValueError) as error:
            logger.warning("ia_descartados.json dañado (%s): se ignora", error)
            datos = {}
        valor = datos.get("descartados") if isinstance(datos, dict) else None
        return valor if isinstance(valor, dict) else {}

    def _escribir(self, descartados: dict[str, dict[str, Any]]) -> None:
        from ..extracciones import escribir_atomico

        escribir_atomico(self.ruta, {"schema": 1, "descartados": descartados})

    def todos(self, proveedor: str) -> dict[str, str]:
        with self._lock:
            return {valor["modelo"]: valor.get("motivo") or "" for valor in self._leer().values() if valor.get("proveedor") == proveedor}

    def descartar(self, proveedor: str, modelo: str, motivo: str, codigo: str = "model_unavailable") -> None:
        with self._lock:
            datos = self._leer()
            datos[f"{proveedor}|{modelo}"] = {"proveedor": proveedor, "modelo": modelo[:100], "codigo": codigo[:40], "motivo": motivo[:300],
                                             "creado": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            self._escribir(datos)

    def rehabilitar(self, proveedor: str, modelo: str | None = None) -> None:
        with self._lock:
            datos = self._leer()
            quedan = {clave: valor for clave, valor in datos.items()
                      if not (valor.get("proveedor") == proveedor and (modelo is None or valor.get("modelo") == modelo))}
            if quedan != datos:
                self._escribir(quedan)


class DescartadosIaDb:
    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self.sesiones = sesiones

    def todos(self, proveedor: str) -> dict[str, str]:
        with self.sesiones.begin() as sesion:
            return {fila.modelo: fila.motivo or "" for fila in sesion.scalars(select(IaModeloDescartado).where(IaModeloDescartado.proveedor == proveedor))}

    def descartar(self, proveedor: str, modelo: str, motivo: str, codigo: str = "model_unavailable") -> None:
        with self.sesiones.begin() as sesion:
            fila = sesion.scalars(select(IaModeloDescartado).where(IaModeloDescartado.proveedor == proveedor, IaModeloDescartado.modelo == modelo[:100])).first()
            if fila is None:
                fila = IaModeloDescartado(proveedor=proveedor, modelo=modelo[:100], creado=ahora_utc())
                sesion.add(fila)
            fila.codigo = codigo[:40]
            fila.motivo = motivo[:300]

    def rehabilitar(self, proveedor: str, modelo: str | None = None) -> None:
        consulta = delete(IaModeloDescartado).where(IaModeloDescartado.proveedor == proveedor)
        if modelo is not None:
            consulta = consulta.where(IaModeloDescartado.modelo == modelo)
        with self.sesiones.begin() as sesion:
            sesion.execute(consulta)
