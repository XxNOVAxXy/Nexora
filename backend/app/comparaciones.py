"""Comparación del mapeo manual (reglas) contra lo que extrajo la IA, y su registro por documento.

Reglas (punto 7):

- Cada campo MAPEADO en el tipo queda en una fila con su estado:
  ``coincide`` (ambos con valor e iguales al normalizar), ``diferente`` (ambos con valor y distintos),
  ``solo_manual`` (la IA no lo encontró), ``solo_ia`` (las reglas lo dejaron vacío y la IA lo encontró) o ``vacio``.
- Cuentan como DIFERENCIA solo ``diferente`` y ``solo_ia``. ``solo_manual`` no cuenta.
- Los campos que la IA sugiere y no están mapeados (p. ej. "Color") van aparte como sugerencias: nunca cuentan como
  diferencia ni detienen el envío.

Normalización al comparar:

- Fechas por día, mes y año: 05/11/2026 = 2026-11-05 = 5 nov 2026 = 5 de noviembre de 2026.
- Importes con el mismo parser de la validación contable (``parse_money``): 1,234.50 = 1234.5 = $1,234.50.
- Textos sin mayúsculas, acentos, espacios ni puntuación.

Las comparaciones se guardan en ``backend/data/comparaciones/<cuenta>/<message_id>__<part_id>.json`` (una por documento,
la más reciente), para que la vista de flujo las muestre sin volver a llamar a la IA.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable, Mapping

from .contabilidad import parse_money
from .extracciones import ID_DOCUMENTO_SEGURO, cuenta_id, escribir_atomico

logger = logging.getLogger("nexora.comparaciones")

ESTADOS = ("coincide", "diferente", "solo_manual", "solo_ia", "vacio")
CUENTAN_COMO_DIFERENCIA = frozenset({"diferente", "solo_ia"})
SI_DIFIERE = ("enviar_manual", "revisar")
SI_DIFIERE_PREDETERMINADO = "enviar_manual"

_MESES = {"ene": 1, "jan": 1, "feb": 2, "mar": 3, "abr": 4, "apr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "aug": 8,
          "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12, "dec": 12}
_NUMERICA_DMA = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$")
_NUMERICA_AMD = re.compile(r"^(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})(?:[t\s].*)?$")
_CON_NOMBRE = re.compile(r"^(\d{1,2})(?:\s+de)?[\s/\-.]+([a-z]+)\.?(?:\s+de(?:l)?)?[\s/\-.,]+(\d{4})$")
_NOMBRE_PRIMERO = re.compile(r"^([a-z]+)\.?[\s/\-.]+(\d{1,2}),?[\s/\-.]+(\d{4})$")
_PISTA_IMPORTE = re.compile(r"[$.,]|\b(mxn|usd|eur|mn|pesos?)\b", re.IGNORECASE)


def _sin_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))


def normalizar_texto(valor: Any) -> str:
    """Minúsculas, sin acentos, sin espacios ni puntuación."""
    return re.sub(r"[\W_]+", "", _sin_acentos(str(valor or "")).lower())


def _mes(nombre: str) -> int | None:
    return _MESES.get(nombre[:3])


def leer_fecha(valor: Any) -> date | None:
    """Fecha por día, mes y año, o None si el texto no es una fecha reconocible."""
    texto = re.sub(r"\s+", " ", _sin_acentos(str(valor or "")).strip().lower())
    if not texto:
        return None
    try:
        if m := _NUMERICA_AMD.match(texto):
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if m := _NUMERICA_DMA.match(texto):
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if (m := _CON_NOMBRE.match(texto)) and (mes := _mes(m.group(2))):
            return date(int(m.group(3)), mes, int(m.group(1)))
        if (m := _NOMBRE_PRIMERO.match(texto)) and (mes := _mes(m.group(1))):
            return date(int(m.group(3)), mes, int(m.group(2)))
    except ValueError:
        return None
    return None


def leer_importe(valor: Any) -> Any:
    """Importe (Decimal) con el parser de la validación, solo si el texto parece un importe (símbolo, separadores o
    moneda). Un número entero suelto (folio, póliza) se compara como texto: "000123" no es lo mismo que "123"."""
    texto = str(valor or "").strip()
    if not texto or not _PISTA_IMPORTE.search(texto):
        return None
    parseado = parse_money(texto, "us")
    return None if parseado.valor is None or parseado.dudoso else parseado.valor


def iguales(a: Any, b: Any) -> bool:
    """Dos valores impresos representan lo mismo (fecha, importe o texto normalizado)."""
    fecha_a, fecha_b = leer_fecha(a), leer_fecha(b)
    if fecha_a is not None and fecha_b is not None:
        return fecha_a == fecha_b
    importe_a, importe_b = leer_importe(a), leer_importe(b)
    if importe_a is not None and importe_b is not None:
        return importe_a == importe_b
    if importe_a is not None or importe_b is not None:
        # Uno parece importe y el otro no: se comparan como números si el otro es un número sin formato ("1234.5" vs "1234.50").
        otro = importe_b if importe_a is None else importe_a
        crudo = str(a if importe_a is None else b).strip()
        if re.fullmatch(r"-?\d+", crudo):
            return Decimal(crudo) == otro
    return normalizar_texto(a) == normalizar_texto(b)


def estado_fila(manual: Any, ia: Any) -> str:
    tiene_manual, tiene_ia = bool(str(manual or "").strip()), bool(str(ia or "").strip())
    if tiene_manual and tiene_ia:
        return "coincide" if iguales(manual, ia) else "diferente"
    if tiene_manual:
        return "solo_manual"
    if tiene_ia:
        return "solo_ia"
    return "vacio"


def comparar_campos(campos: Iterable[str], manual: Mapping[str, Any], ia: Mapping[str, Any]) -> dict[str, Any]:
    """Filas de los campos mapeados, resumen por estado y la lista de campos que cuentan como diferencia."""
    filas = []
    for nombre in campos:
        valor_manual, valor_ia = str(manual.get(nombre) or ""), str(ia.get(nombre) or "")
        estado = estado_fila(valor_manual, valor_ia)
        filas.append({"campo": nombre, "manual": valor_manual, "ia": valor_ia, "estado": estado, "cuenta": estado in CUENTAN_COMO_DIFERENCIA})
    resumen = {estado: sum(1 for fila in filas if fila["estado"] == estado) for estado in ESTADOS}
    return {"filas": filas, "resumen": resumen, "diferencias": [fila["campo"] for fila in filas if fila["cuenta"]]}


def texto_diferencias(diferencias: list[str]) -> str:
    return f"La IA difiere en: {', '.join(diferencias)}"[:300]


class AlmacenComparaciones:
    """La comparación más reciente de cada documento (JSON por documento)."""

    def __init__(self, raiz: Path) -> None:
        self.raiz = raiz
        self._lock = threading.Lock()

    def _ruta(self, email: str, message_id: str, part_id: str) -> Path:
        if not ID_DOCUMENTO_SEGURO.fullmatch(message_id) or not ID_DOCUMENTO_SEGURO.fullmatch(part_id):
            raise ValueError("Identificador de documento invalido.")
        return self.raiz / cuenta_id(email) / f"{message_id}__{part_id}.json"

    def guardar(self, email: str, message_id: str, part_id: str, comparacion: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            escribir_atomico(self._ruta(email, message_id, part_id), comparacion)
        return comparacion

    def actualizar(self, email: str, message_id: str, part_id: str, **valores: Any) -> dict[str, Any] | None:
        with self._lock:
            ruta = self._ruta(email, message_id, part_id)
            actual = self._leer(ruta)
            if actual is None:
                return None
            actual.update(valores)
            escribir_atomico(ruta, actual)
            return actual

    def obtener(self, email: str, message_id: str, part_id: str) -> dict[str, Any] | None:
        try:
            return self._leer(self._ruta(email, message_id, part_id))
        except ValueError:
            return None

    @staticmethod
    def _leer(ruta: Path) -> dict[str, Any] | None:
        try:
            datos = json.loads(ruta.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            logger.exception("Comparacion danada: %s", ruta.name)
            return None
        return datos if isinstance(datos, dict) else None
