"""Filtro automático de documentos: asunto (estados de cuenta y pólizas) o remitente de una regla + documento adjunto.

El usuario no configura nada. Gmail recibe una búsqueda amplia (carpeta + términos en el asunto) y después el
backend vuelve a comprobar cada resultado con :func:`asunto_coincide`, porque la búsqueda de Gmail es por palabras
sueltas, y con :func:`tiene_documento`. La búsqueda no usa ``has:attachment``: Gmail no cuenta como adjunto una
imagen insertada en el cuerpo, y hay bancos que mandan el estado de cuenta solo como imagen.

Para cubrir un banco que use otra frase en el asunto, se agrega a ``TERMINOS_ASUNTO`` (y a ``TERMINOS_GMAIL``
si Gmail no la encontraría con los términos actuales).

Además del asunto, entra todo lo que llegue de los remitentes configurados en las reglas de los tipos de documento
(Configuración → Tipos de documento): ``construir_query(folder, remitentes)`` y ``es_candidato``.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any, Iterable, Sequence

from .remitentes import CONSULTAS_CARPETA, coincide, firma_remitentes, termino_from

# Frases que se buscan en el asunto ya normalizado (minúsculas, sin acentos, sin signos de puntuación).
TERMINOS_ESTADO_CUENTA: tuple[str, ...] = (
    "estado de cuenta",
    "estados de cuenta",
    "edo de cuenta",
    "edo cta",
    "edocta",
    "edo cuenta",
    "resumen de cuenta",
    "resumen de movimientos",
    "extracto",
    "statement",
)

# Pólizas (autos, flotillas, gastos médicos, daños) y fianzas: entran al filtro, pero no se asignan a Estado de cuenta
# por asunto.
TERMINOS_POLIZA: tuple[str, ...] = (
    "poliza",
    "polizas",
    "renovacion",
    "endoso",
    "fianza",
    "fianzas",
    "afianzadora",
)

TERMINOS_ASUNTO = (*TERMINOS_ESTADO_CUENTA, *TERMINOS_POLIZA)

# Términos de la búsqueda en Gmail. Gmail ignora mayúsculas y signos ("Edo. Cta." coincide con "edo cta").
TERMINOS_GMAIL: tuple[str, ...] = (
    '"estado de cuenta"',
    '"estados de cuenta"',
    '"edo de cuenta"',
    '"edo cta"',
    "edocta",
    '"edo cuenta"',
    '"resumen de cuenta"',
    '"resumen de movimientos"',
    "extracto",
    "statement",
    "póliza",
    "poliza",
    "renovación",
    "renovacion",
    "endoso",
    "fianza",
    "fianzas",
    "afianzadora",
)

# Tipos que Gemini puede extraer. Cambiar esta lista o los términos cambia la firma (y se reconsulta Gmail).
TIPOS_EXTRAIBLES: tuple[str, ...] = ("application/pdf", "image/png", "image/jpeg", "image/webp")
EXTENSIONES_EXTRAIBLES: tuple[str, ...] = (".pdf", ".png", ".jpg", ".jpeg", ".webp")

FIRMA_FILTRO = "asunto-" + hashlib.sha256("\n".join((*TERMINOS_ASUNTO, *TIPOS_EXTRAIBLES)).encode("utf-8")).hexdigest()[:12]


def normalizar_asunto(asunto: str) -> str:
    """Minúsculas, sin acentos y con cualquier signo convertido en espacio: ``"Edo. Cta."`` -> ``"edo cta"``."""
    sin_acentos = "".join(c for c in unicodedata.normalize("NFD", asunto or "") if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sin_acentos.lower()).split())


_PATRONES = [(termino, re.compile(rf"(?:^| ){re.escape(termino)}(?: |$)")) for termino in TERMINOS_ASUNTO]


def asunto_coincide(asunto: str) -> str | None:
    """Primer término de ``TERMINOS_ASUNTO`` que aparece como frase completa en el asunto, o ``None``."""
    normalizado = normalizar_asunto(asunto)
    for termino, patron in _PATRONES:
        if patron.search(normalizado):
            return termino
    return None


def asunto_es_estado_de_cuenta(asunto: str) -> bool:
    normalizado = normalizar_asunto(asunto)
    return any(patron.search(normalizado) for termino, patron in _PATRONES if termino in TERMINOS_ESTADO_CUENTA)


def asunto_menciona_poliza(asunto: str) -> bool:
    normalizado = normalizar_asunto(asunto)
    return any(patron.search(normalizado) for termino, patron in _PATRONES if termino in TERMINOS_POLIZA)


def palabra_presente(texto: str, palabras: Sequence[str]) -> str | None:
    """Primera palabra clave (de Tipos de documento) que aparece como frase completa en el texto, o ``None``."""
    normalizado = normalizar_asunto(texto)
    if not normalizado:
        return None
    for palabra in palabras:
        buscada = normalizar_asunto(palabra)
        if buscada and re.search(rf"(?:^| ){re.escape(buscada)}(?: |$)", normalizado):
            return palabra
    return None


def es_candidato(asunto: str, remitente: str, remitentes: Sequence[str] = (), *, palabras: Sequence[str] = (), cuerpo: str = "") -> bool:
    """El correo entra al filtro si el asunto coincide, si el remitente coincide con una regla (comparación exacta) o si
    alguna palabra clave de los tipos aparece en el asunto o en el cuerpo (``cuerpo``: solo si ya se descargó)."""
    if asunto_coincide(asunto) is not None or (bool(remitentes) and coincide(remitente, remitentes) is not None):
        return True
    return bool(palabras) and (palabra_presente(asunto, palabras) is not None or palabra_presente(cuerpo, palabras) is not None)


def tiene_pdf(adjuntos: Iterable[dict[str, Any]]) -> bool:
    return any(
        str(adjunto.get("mimeType", "")).lower() == "application/pdf" or str(adjunto.get("filename", "")).lower().endswith(".pdf")
        for adjunto in adjuntos or []
    )


def es_documento_extraible(adjunto: dict[str, Any]) -> bool:
    if adjunto.get("cuerpo"):
        # "Cuerpo del correo" (HTML con datos): lo arma cuerpo_html, solo si tiene información útil.
        return True
    mime = str(adjunto.get("mimeType", "")).lower()
    return mime in TIPOS_EXTRAIBLES or str(adjunto.get("filename", "")).lower().endswith(EXTENSIONES_EXTRAIBLES)


def tiene_documento(adjuntos: Iterable[dict[str, Any]]) -> bool:
    """PDF o imagen (PNG, JPG, WebP): un estado de cuenta puede llegar solo como imagen."""
    return any(es_documento_extraible(adjunto) for adjunto in adjuntos or [])


def construir_query(folder: str, remitentes: Sequence[str] = ()) -> str:
    """Consulta de Gmail: carpeta + alguno de los términos en el asunto o (con reglas) alguno de los remitentes.

    ``{a b}`` es un OR de Gmail. El documento y el remitente exacto los vuelve a comprobar el backend.
    """
    asunto = f"subject:({' OR '.join(TERMINOS_GMAIL)})"
    if not remitentes:
        return f"{CONSULTAS_CARPETA.get(folder, 'in:inbox')} {asunto}"
    return f"{CONSULTAS_CARPETA.get(folder, 'in:inbox')} {{{asunto} {' '.join(termino_from(regla) for regla in remitentes)}}}"


def firma_filtro(remitentes: Sequence[str] = ()) -> str:
    """Firma del filtro (clave de caché del listado): cambia con los términos y con las reglas de remitente."""
    return FIRMA_FILTRO if not remitentes else f"{FIRMA_FILTRO}-{firma_remitentes(remitentes)}"


def marcar_informativos(adjuntos: Sequence[dict[str, Any]], ignorados: Sequence[str]) -> list[dict[str, Any]]:
    """Marca ``informativo`` los adjuntos cuyo nombre está en ``ignorados`` (Tipos de documento) y, si fuera de ellos el
    correo no trae otro PDF o imagen, el «Cuerpo del correo» deja de ser secundario: es el documento."""
    from .tipos_documento import es_adjunto_ignorado

    marcados = [{**adjunto, "informativo": True} if not adjunto.get("cuerpo") and es_adjunto_ignorado(str(adjunto.get("filename") or ""), list(ignorados))
                else dict(adjunto) for adjunto in adjuntos]
    con_documento = any(es_documento_extraible(adjunto) for adjunto in marcados if not adjunto.get("cuerpo") and not adjunto.get("informativo"))
    for adjunto in marcados:
        if adjunto.get("cuerpo"):
            adjunto["secundario"] = con_documento
    return marcados
