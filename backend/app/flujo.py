"""Vista de flujo de un documento (punto 11): todo lo que pasó con él, en pasos entendibles para el cliente.

Documento → Campos mapeados → Lo que extrajo la IA → Comparación → Objeto enviado → Estado del envío.

Igual para documentos procesados a mano y por el ciclo automático. Cada paso que no aplica dice por qué (``motivo``).
Esta función solo arma la respuesta con lo que ya está guardado: nunca llama a la IA ni a SaveData.
"""

from __future__ import annotations

import json
from typing import Any

from .estado_envio import estado_envio

TEXTO_DECISION = {
    "sin_diferencias": "Sin diferencias: se envía con los valores mapeados.",
    "enviar_con_manual": "Hay diferencias: se envía con el valor manual (la diferencia queda registrada).",
    "detener": "Hay diferencias: se detuvo para revisión (así está configurado el tipo).",
    "sin_comparar": "No se pudo comparar: el envío siguió sus reglas de siempre.",
}


def _interno_de_cuerpo(cuerpo: Any) -> dict[str, Any] | None:
    """El objeto que se envió: el cuerpo es {"data": "<JSON del documento>"}."""
    try:
        externo = json.loads(cuerpo) if isinstance(cuerpo, str) else cuerpo
        datos = externo.get("data") if isinstance(externo, dict) else None
        interno = json.loads(datos) if isinstance(datos, str) else datos
    except (TypeError, ValueError):
        return None
    return interno if isinstance(interno, dict) else None


def _campos_documento(documento: dict[str, Any]) -> list[dict[str, Any]]:
    campos = []
    for campo in documento.get("campos_extra") or []:
        alcance = campo.get("alcance") or "movimiento"
        if alcance == "documento":
            campos.append({"nombre": campo.get("nombre"), "alcance": alcance, "valor": campo.get("valor") or ""})
        else:
            con_valor = sum(1 for fila in documento.get("transacciones") or [] if str(((fila.get("extras") or {}).get(campo.get("id")) or "")).strip())
            campos.append({"nombre": campo.get("nombre"), "alcance": alcance, "valor": None, "filas_con_valor": con_valor})
    return campos


def armar_flujo(*, message_id: str, part_id: str, documento: dict[str, Any] | None, recibido: dict[str, Any] | None, entrada_auto: dict[str, Any] | None,
                comparacion: dict[str, Any] | None, vista_previa: dict[str, Any] | None) -> dict[str, Any]:
    tipo_documento = (documento or {}).get("tipo_documento") or {}
    modo = tipo_documento.get("modo") or ("ia" if (documento or {}).get("modelo") else None)
    origen = "automatico" if entrada_auto else "manual"

    paso_documento = {
        "nombre": (documento or {}).get("filename") or (recibido or {}).get("nombre") or "",
        "mime": (recibido or {}).get("mime"),
        "recibido_en": (recibido or {}).get("recibido_en"),
        "remitente": (recibido or {}).get("remitente") or tipo_documento.get("remitente"),
        "asunto": (recibido or {}).get("asunto"),
        "origen": origen,
        "diagnostico": ((recibido or {}).get("diagnostico") or {}).get("codigo"),
        "original_disponible": bool((recibido or {}).get("ruta")),
    }

    if documento is None:
        paso_mapeo = {"disponible": False, "motivo": "Todavía no se ha extraído este documento."}
    else:
        paso_mapeo = {
            "disponible": True,
            "tipo": {"id": tipo_documento.get("tipo_id"), "nombre": tipo_documento.get("nombre"), "codigo": tipo_documento.get("codigo")},
            "modo": modo,
            "version_campos": tipo_documento.get("version_campos"),
            "metodo_deteccion": tipo_documento.get("metodo"),
            "encontrados": tipo_documento.get("encontrados"),
            "total_campos": tipo_documento.get("total_campos"),
            "faltantes": tipo_documento.get("faltantes") or [],
            "campos": _campos_documento(documento),
            "movimientos": len(documento.get("transacciones") or []),
            "estado": documento.get("estado"),
            "version": documento.get("version"),
        }

    comparada = comparacion is not None and comparacion.get("estado") == "ok"
    if comparada:
        assert comparacion is not None
        mapeados = [fila["campo"] for fila in comparacion.get("filas") or []]
        paso_ia = {"disponible": True, "fuente": "comparacion", "modelo": comparacion.get("modelo"), "fecha": comparacion.get("fecha"), "origen": comparacion.get("origen"),
                   "valores": [{"nombre": nombre, "valor": (comparacion.get("ia") or {}).get(nombre, "")} for nombre in mapeados],
                   "encontrados": sum(1 for nombre in mapeados if (comparacion.get("ia") or {}).get(nombre)),
                   "sugerencias": comparacion.get("sugerencias") or []}
    elif documento is not None and modo == "ia":
        paso_ia = {"disponible": True, "fuente": "extraccion", "modelo": documento.get("modelo"), "fecha": documento.get("creado"), "origen": origen,
                   "valores": [{"nombre": c["nombre"], "valor": c["valor"]} for c in paso_mapeo["campos"] if c["alcance"] == "documento"],
                   "encontrados": tipo_documento.get("encontrados"), "sugerencias": [{"nombre": s.get("nombre")} for s in documento.get("sugerencias_campos") or []],
                   "nota": "El tipo está en modo IA: la IA hizo la extracción, así que no hay una comparación contra reglas."}
    elif comparacion is not None and comparacion.get("estado") == "no_disponible":
        paso_ia = {"disponible": False, "motivo": f"La IA no respondió al comparar: {comparacion.get('mensaje') or 'sin detalle'}"}
    else:
        paso_ia = {"disponible": False, "motivo": "No se comparó con la IA: el documento se extrajo por reglas y la comparación automática no corrió "
                                                  "(IA desactivada, interruptor apagado o documento anterior). Puedes usar «Comparar con IA» en la revisión."}

    if comparada:
        assert comparacion is not None
        decision = comparacion.get("decision")
        paso_comparacion = {"disponible": True, "filas": comparacion.get("filas") or [], "resumen": comparacion.get("resumen") or {},
                            "diferencias": comparacion.get("diferencias") or [], "sugerencias": comparacion.get("sugerencias") or [],
                            "decision": decision, "texto_decision": TEXTO_DECISION.get(decision or "", "Comparación hecha a mano desde la revisión." if comparacion.get("origen") == "manual" else None),
                            "si_difiere": comparacion.get("si_difiere"), "origen": comparacion.get("origen"), "fecha": comparacion.get("fecha")}
    else:
        paso_comparacion = {"disponible": False, "motivo": paso_ia.get("nota") or paso_ia.get("motivo") or "No hay comparación."}

    envios = [intento for intento in (documento or {}).get("envios") or [] if intento.get("accion", "enviar") == "enviar"]
    enviado = next((intento for intento in reversed(envios) if intento.get("cuerpo")), None)
    if enviado is not None:
        paso_objeto = {"disponible": True, "fuente": "envio", "intento_id": enviado.get("id"), "fecha": enviado.get("iniciado_en"), "resultado": enviado.get("resultado"),
                       "interno": enviado.get("interno") if enviado.get("interno") is not None else _interno_de_cuerpo(enviado.get("cuerpo")),
                       "conector": (enviado.get("conector") or {}).get("nombre"), "version_cuerpo": enviado.get("version_cuerpo"), "cuerpo": enviado.get("cuerpo")}
    elif vista_previa is not None:
        paso_objeto = {"disponible": True, "fuente": "vista_previa", "interno": vista_previa.get("interno"), "puede_enviar": vista_previa.get("puede_enviar"),
                       "conector": (vista_previa.get("conector") or {}).get("nombre"), "cuerpo": vista_previa.get("cuerpo"),
                       "motivos": vista_previa.get("motivos") or [], "nota": "Aún no se envía: así se vería el objeto con los datos guardados."}
    else:
        paso_objeto = {"disponible": False, "motivo": "Todavía no hay nada que enviar: el documento no se ha extraído."}

    auto_envio = (entrada_auto or {}).get("envio") or {}
    paso_envio = {
        **(estado_envio(documento, entrada_auto) if documento is not None else {"estado": "sin_extraccion", "etiqueta": "Sin extraer", "motivo": None}),
        "intentos": [{"id": i.get("id"), "fecha": i.get("terminado_en") or i.get("iniciado_en"), "resultado": i.get("resultado"), "http_status": i.get("http_status"),
                      "respuesta": i.get("respuesta"), "error": i.get("error"), "origen": i.get("origen"),
                      "conector": (i.get("conector") or {}).get("nombre"), "peticion": i.get("peticion")} for i in envios],
        "automatico": None if not entrada_auto else {"estado": auto_envio.get("estado"), "motivos": auto_envio.get("motivos") or [], "error": auto_envio.get("error")},
    }

    return {
        "message_id": message_id,
        "part_id": part_id,
        "pasos": {
            "documento": paso_documento,
            "mapeo": paso_mapeo,
            "ia": paso_ia,
            "comparacion": paso_comparacion,
            "objeto": paso_objeto,
            "envio": paso_envio,
        },
    }
