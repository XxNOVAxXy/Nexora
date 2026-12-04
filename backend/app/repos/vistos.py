"""Correos que cada usuario ya abrió en Nexora (Alembic 0015, tabla ``correos_vistos``; en modo json, ``correos_vistos.json``).

Es un estado propio de Nexora: NUNCA cambia las marcas de leído del buzón (IMAP/Gmail). Con él, la insignia de Correos y
el punto rojo de cada correo cuentan los PENDIENTES: no abiertos por el usuario o «Sin extraer» (eso lo decide la
pantalla con los estados de extracción).

- Un renglón por (usuario, cuenta, correo). El correo se identifica por su Message-ID (o el id de Nexora si no trae);
  el índice único usa su SHA-256 (``huella``) para no pasar de VARCHAR(191) en MySQL 5.6.
- ``message_id`` = ``*`` es un corte: lo recibido hasta esa fecha cuenta como visto («Marcar todos como vistos»).
- El corte de ``usuario_id`` = -1 es el inicial de la cuenta: se pone la primera vez que alguien abre Correos, así los
  correos que ya existían al instalar el cambio empiezan como vistos (los «Sin extraer» siguen contando).
- ``usuario_id`` = 0 es el usuario «sistema» (sin sesión).
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from ..db import CorreoVisto, a_iso, a_utc, ahora_utc

logger = logging.getLogger("nexora.vistos")

CORTE = "*"
USUARIO_CORTE_INICIAL = -1
LARGO_MESSAGE_ID = 255
# Por petición: «Marcar todos» usa el corte, no una lista; abrir un correo manda uno solo.
MAX_POR_PETICION = 500


def huella(message_id: str) -> str:
    return hashlib.sha256(message_id.encode("utf-8")).hexdigest()


def limpiar_ids(ids: Iterable[Any]) -> list[str]:
    """Ids válidos, recortados a 255 caracteres (la pantalla compara igual) y sin repetir ni el corte."""
    vistos: list[str] = []
    for valor in ids:
        texto = str(valor or "").strip()[:LARGO_MESSAGE_ID]
        if texto and texto != CORTE and texto not in vistos:
            vistos.append(texto)
    return vistos


def id_usuario(usuario: dict[str, Any] | None) -> int:
    """Id numérico del usuario de la sesión; 0 para «sistema» (sin sesión)."""
    valor = (usuario or {}).get("id")
    try:
        return int(valor) if valor is not None and int(valor) > 0 else 0
    except (TypeError, ValueError):
        return 0


class VistosJson:
    """Modo json: ``{cuenta: {"cortes": {usuario: fecha}, "vistos": {usuario: {message_id: fecha}}}}``."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta
        self._lock = threading.Lock()

    def _leer(self) -> dict[str, Any]:
        if not self.ruta.exists():
            return {}
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
            return datos if isinstance(datos, dict) else {}
        except (OSError, ValueError):
            logger.warning("correos_vistos.json dañado: se empieza de nuevo")
            return {}

    def _escribir(self, datos: dict[str, Any]) -> None:
        from ..extracciones import escribir_atomico

        escribir_atomico(self.ruta, datos)

    @staticmethod
    def _cuenta(datos: dict[str, Any], cuenta: str) -> dict[str, Any]:
        item = datos.setdefault(cuenta, {})
        item.setdefault("cortes", {})
        item.setdefault("vistos", {})
        return item

    def asegurar_corte_inicial(self, cuenta: str) -> datetime:
        with self._lock:
            datos = self._leer()
            item = self._cuenta(datos, cuenta)
            actual = a_utc(item["cortes"].get(str(USUARIO_CORTE_INICIAL)))
            if actual is not None:
                return actual
            ahora = ahora_utc()
            item["cortes"][str(USUARIO_CORTE_INICIAL)] = a_iso(ahora)
            self._escribir(datos)
            return ahora

    def corte(self, usuario_id: int, cuenta: str) -> datetime | None:
        return a_utc(self._leer().get(cuenta, {}).get("cortes", {}).get(str(usuario_id)))

    def vistos(self, usuario_id: int, cuenta: str) -> list[str]:
        return list(self._leer().get(cuenta, {}).get("vistos", {}).get(str(usuario_id), {}).keys())

    def marcar(self, usuario_id: int, cuenta: str, ids: list[str]) -> None:
        if not ids:
            return
        with self._lock:
            datos = self._leer()
            propios = self._cuenta(datos, cuenta)["vistos"].setdefault(str(usuario_id), {})
            ahora = a_iso(ahora_utc())
            for message_id in ids:
                propios.setdefault(message_id, ahora)
            self._escribir(datos)

    def marcar_todos(self, usuario_id: int, cuenta: str) -> datetime:
        with self._lock:
            datos = self._leer()
            item = self._cuenta(datos, cuenta)
            ahora = ahora_utc()
            item["cortes"][str(usuario_id)] = a_iso(ahora)
            # Lo abierto antes del corte ya no hace falta: el corte lo cubre.
            item["vistos"].pop(str(usuario_id), None)
            self._escribir(datos)
            return ahora


class VistosDb:
    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self.sesiones = sesiones

    def _fila_corte(self, sesion: Session, usuario_id: int, cuenta: str) -> CorreoVisto | None:
        return sesion.scalars(select(CorreoVisto).where(CorreoVisto.usuario_id == usuario_id, CorreoVisto.cuenta == cuenta,
                                                        CorreoVisto.huella == huella(CORTE))).first()

    def asegurar_corte_inicial(self, cuenta: str) -> datetime:
        with self.sesiones.begin() as sesion:
            fila = self._fila_corte(sesion, USUARIO_CORTE_INICIAL, cuenta)
            if fila is not None:
                return fila.visto
        ahora = ahora_utc()
        try:
            with self.sesiones.begin() as sesion:
                sesion.add(CorreoVisto(usuario_id=USUARIO_CORTE_INICIAL, cuenta=cuenta, message_id=CORTE, huella=huella(CORTE), visto=ahora))
            return ahora
        except IntegrityError:
            # Otra petición lo puso al mismo tiempo: vale el suyo.
            with self.sesiones.begin() as sesion:
                fila = self._fila_corte(sesion, USUARIO_CORTE_INICIAL, cuenta)
                return fila.visto if fila is not None else ahora

    def corte(self, usuario_id: int, cuenta: str) -> datetime | None:
        with self.sesiones.begin() as sesion:
            fila = self._fila_corte(sesion, usuario_id, cuenta)
            return fila.visto if fila is not None else None

    def vistos(self, usuario_id: int, cuenta: str) -> list[str]:
        with self.sesiones.begin() as sesion:
            return list(sesion.scalars(select(CorreoVisto.message_id).where(CorreoVisto.usuario_id == usuario_id, CorreoVisto.cuenta == cuenta,
                                                                            CorreoVisto.message_id != CORTE)))

    def marcar(self, usuario_id: int, cuenta: str, ids: list[str]) -> None:
        if not ids:
            return
        huellas = {huella(message_id): message_id for message_id in ids}
        with self.sesiones.begin() as sesion:
            existentes = set(sesion.scalars(select(CorreoVisto.huella).where(CorreoVisto.usuario_id == usuario_id, CorreoVisto.cuenta == cuenta,
                                                                            CorreoVisto.huella.in_(list(huellas)))))
        ahora = ahora_utc()
        for clave, message_id in huellas.items():
            if clave in existentes:
                continue
            try:
                with self.sesiones.begin() as sesion:
                    sesion.add(CorreoVisto(usuario_id=usuario_id, cuenta=cuenta, message_id=message_id, huella=clave, visto=ahora))
            except IntegrityError:
                pass  # Ya lo marcó otra petición (doble clic, otra pestaña).

    def marcar_todos(self, usuario_id: int, cuenta: str) -> datetime:
        ahora = ahora_utc()
        with self.sesiones.begin() as sesion:
            sesion.execute(delete(CorreoVisto).where(CorreoVisto.usuario_id == usuario_id, CorreoVisto.cuenta == cuenta))
            sesion.add(CorreoVisto(usuario_id=usuario_id, cuenta=cuenta, message_id=CORTE, huella=huella(CORTE), visto=ahora))
        return ahora


def estado(repo: Any, usuario_id: int, cuenta: str) -> dict[str, Any]:
    """Lo que necesita la pantalla: el corte vigente del usuario (el suyo o el inicial de la cuenta, el más reciente) y
    los correos que abrió. Un correo es visto si se recibió hasta el corte o si está en la lista."""
    inicial = repo.asegurar_corte_inicial(cuenta)
    propio = repo.corte(usuario_id, cuenta)
    corte = max(fecha for fecha in (inicial, propio) if fecha is not None)
    return {"cuentaId": cuenta, "corte": a_iso(corte), "vistos": repo.vistos(usuario_id, cuenta)}
