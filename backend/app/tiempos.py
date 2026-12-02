"""Cuánto tarda cada etapa de una extracción (solo medición: no cambia lo que se hace).

Uso::

    with medir_extraccion("manual", archivo=filename):
        with etapa("descarga"):
            ...

Las etapas se acumulan (una etapa que se repite, como el OCR por página, suma sus tiempos). Al terminar se escribe
una línea en el log ``nexora.tiempos``::

    Tiempos extraccion flujo=manual total_ms=8421 descarga_ms=612 diagnostico_ms=95 lectura_pdf_ms=310 ...

``etapa`` fuera de ``medir_extraccion`` no hace nada (cuesta un ``perf_counter``). El último resumen queda en
``ultimo_resumen()`` para las pruebas y el script de medición.
"""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

logger = logging.getLogger("nexora.tiempos")

# Orden en que se escriben las etapas conocidas; las demás van al final.
ORDEN = ("descarga", "diagnostico", "lectura_pdf", "tablas_pdf", "ocr", "ia_clasificacion", "ia_extraccion", "reglas")

_actual: ContextVar[dict[str, float] | None] = ContextVar("nexora_tiempos", default=None)
_ultimo: dict[str, Any] = {}


@contextmanager
def etapa(nombre: str) -> Iterator[None]:
    tiempos = _actual.get()
    inicio = time.perf_counter()
    try:
        yield
    finally:
        if tiempos is not None:
            tiempos[nombre] = tiempos.get(nombre, 0.0) + (time.perf_counter() - inicio) * 1000


@contextmanager
def medir_extraccion(flujo: str, **contexto: Any) -> Iterator[dict[str, float]]:
    """Mide una extracción completa. Si ya hay una medición en curso (llamada anidada), se suma a esa."""
    if _actual.get() is not None:
        yield _actual.get()  # type: ignore[misc]
        return
    tiempos: dict[str, float] = {}
    token = _actual.set(tiempos)
    inicio = time.perf_counter()
    try:
        yield tiempos
    finally:
        _actual.reset(token)
        # Sin ninguna etapa (p. ej. un adjunto ya atendido) no hay nada que medir.
        if tiempos:
            _registrar(flujo, (time.perf_counter() - inicio) * 1000, tiempos, contexto)


def _registrar(flujo: str, total: float, tiempos: dict[str, float], contexto: dict[str, Any]) -> None:
    medidas = {nombre: round(tiempos[nombre]) for nombre in sorted(tiempos, key=lambda n: (ORDEN.index(n) if n in ORDEN else len(ORDEN), n))}
    # Las etapas son hojas (no se anidan): lo que no cae en ninguna es "otros" (leer tipos, guardar, registrar eventos…).
    medidas["otros"] = max(0, round(total - sum(tiempos.values())))
    _ultimo.clear()
    _ultimo.update({"flujo": flujo, "total_ms": round(total), "etapas_ms": medidas, **contexto})
    extra = " ".join(f"{clave}={valor}" for clave, valor in contexto.items() if valor is not None)
    logger.info("Tiempos extraccion flujo=%s total_ms=%d %s%s", flujo, round(total), " ".join(f"{n}_ms={v}" for n, v in medidas.items()), f" {extra}" if extra else "")


def ultimo_resumen() -> dict[str, Any]:
    return dict(_ultimo)
