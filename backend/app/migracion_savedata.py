"""Adiós a Configuración → SaveData (migración 0011): lo que no está en la base pasa al conector al arrancar.

- **Sucursal predeterminada** (``<datos>/savedata_settings.json``): queda como valor fijo «Sucursal» (número) al final de
  la estructura activa del cuerpo de cada tipo de documento que manda a SaveData (el tipo eligió SaveData, o no eligió
  conector y el de por defecto es SaveData). Cada cambio es una versión nueva de la estructura (la anterior no cambia y
  se puede volver a activar). Si la estructura ya tiene una propiedad «Sucursal», no se toca. Al terminar sin errores, el
  archivo se renombra a ``savedata_settings.json.migrado`` (queda de respaldo con el valor); con un error, se reintenta
  en el siguiente arranque.
- **SAVEDATA_URL** (.env): si el conector SaveData todavía toma la URL del entorno y no tiene una propia, se escribe en
  su URL. Desde entonces la URL se cambia en Conectores.

Se puede correr varias veces: lo ya migrado no se repite.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from .conectores import CONECTOR_SAVEDATA_ID, AlmacenConectores
from .cuerpos import AlmacenCuerpos, CuerpoRequest

logger = logging.getLogger("nexora.migracion_savedata")

NOTA = "Sucursal migrada de Configuración → SaveData (valor fijo)"
NODO_ID = "sucursal-migrada"


def _sucursal(ruta: Path) -> int | None:
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    valor = datos.get("sucursal_predeterminada") if isinstance(datos, dict) else None
    return valor if isinstance(valor, int) and not isinstance(valor, bool) and valor >= 1 else None


def migrar_url(conectores: AlmacenConectores, savedata_url: str) -> bool:
    """SAVEDATA_URL → URL del conector SaveData (solo si aún la toma del entorno y no tiene una propia)."""
    url = (savedata_url or "").strip()
    if not url:
        return False
    conector = conectores.obtener(CONECTOR_SAVEDATA_ID)
    if conector is None or not conector.get("usa_savedata_url") or (conector.get("url") or "").strip():
        return False
    conector["url"] = url
    conector["usa_savedata_url"] = False
    conectores.repo.guardar(conector)
    logger.info("SAVEDATA_URL quedó escrita en la URL del conector SaveData.")
    return True


def migrar_sucursal(ruta: Path, conectores: AlmacenConectores, cuerpos: AlmacenCuerpos) -> list[tuple[str, str]]:
    """Agrega «Sucursal» (valor fijo) a las estructuras que mandan a SaveData. Devuelve los (cuenta, tipo) cambiados."""
    if not ruta.exists():
        return []
    sucursal = _sucursal(ruta)
    cambiados: list[tuple[str, str]] = []
    if sucursal is not None:
        por_defecto, _motivo = conectores.para_envio()
        for cuenta, tipo_id in cuerpos.repo.claves():
            actual = cuerpos.obtener(cuenta, tipo_id)
            conector = actual.get("conector_id") or por_defecto
            propiedades = list((actual.get("estructura") or {}).get("propiedades") or [])
            if conector != CONECTOR_SAVEDATA_ID or actual.get("version_activa") is None or not propiedades:
                continue
            if any(str(nodo.get("nombre", "")).strip().casefold() == "sucursal" for nodo in propiedades):
                continue
            nodo = {"id": NODO_ID, "nombre": "Sucursal", "tipo": "valor", "obligatorio": False,
                    "origen": {"tipo": "fijo", "valor": str(sucursal), "tipo_valor": "numero"}}
            solicitud = CuerpoRequest(conector_id=actual.get("conector_id"), raiz_xml=actual.get("raiz_xml") or "Documento",
                                      estructura={"propiedades": [*propiedades, nodo]}, nota=NOTA)
            cuerpos.guardar(cuenta, tipo_id, solicitud)
            cambiados.append((cuenta, tipo_id))
        if not cambiados:
            logger.warning("Sucursal predeterminada %s: ningún tipo de documento manda a SaveData con estructura del cuerpo; "
                           "queda de respaldo en %s.migrado. Agrégala como valor fijo en Tipos de documento → Envío.", sucursal, ruta.name)
    ruta.replace(ruta.with_name(ruta.name + ".migrado"))
    return cambiados


def migrar(ruta: Path, conectores: AlmacenConectores, cuerpos: AlmacenCuerpos, savedata_url: str) -> None:
    """Las dos partes; un error se registra y no detiene el arranque (se reintenta en el siguiente)."""
    try:
        migrar_url(conectores, savedata_url)
    except Exception:
        logger.exception("No se pudo pasar SAVEDATA_URL al conector SaveData")
    try:
        cambiados = migrar_sucursal(ruta, conectores, cuerpos)
        if cambiados:
            logger.info("Sucursal predeterminada migrada a la estructura del cuerpo de: %s", ", ".join(f"{c}/{t}" for c, t in cambiados))
    except Exception:
        logger.exception("No se pudo migrar la sucursal predeterminada a la estructura del cuerpo")
