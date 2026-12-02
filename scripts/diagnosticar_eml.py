"""Diagnóstico de correos .eml: qué partes trae cada uno y qué haría Nexora con cada una.

Usa EXACTAMENTE el código del sistema (``backend.app.imap`` y ``backend.app.cuerpo_html``), así que lo que muestra es lo
que la app ofrecería al leer ese correo por IMAP. No escribe nada, no guarda nada y bloquea la red mientras corre: si
algo intentara descargar una imagen remota, se reporta.

Los .eml suelen traer datos reales (nombres, pólizas, teléfonos): déjalos FUERA del repo. Con ``--anonimo`` no se
muestran nombres de archivo, asunto, remitente ni texto del cuerpo (solo tipos, tamaños y comprobaciones).

Uso, desde la carpeta del proyecto::

    python scripts/diagnosticar_eml.py C:/ruta/correo.eml
    python scripts/diagnosticar_eml.py C:/ruta/carpeta --anonimo
    python scripts/diagnosticar_eml.py C:/ruta/correo.eml --texto 1500     # primeras 1500 letras del texto del cuerpo
"""

from __future__ import annotations

import argparse
import os
import re
import socket
import sys
from email import policy
from email.message import Message
from email.parser import BytesParser
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))
os.environ.setdefault("NEXORA_SIN_DOTENV", "1")

from backend.app import cuerpo_html  # noqa: E402
from backend.app.filtro_estados import es_documento_extraible  # noqa: E402
from backend.app.imap import ClienteImap, _cuerpo_html, _nombre_y_tipo, _partes, _texto_encabezado  # noqa: E402

# Señales de que se coló CSS, el <head> o el <xml> de Outlook al texto del cuerpo.
_CSS = re.compile(r"(@font-face|@page|mso-[a-z-]+\s*:|font-family\s*:|\{[^}]{0,200}:[^}]{0,200}\})", re.IGNORECASE)
_XML_OFFICE = re.compile(r"(OfficeDocumentSettings|AllowPNG|PixelsPerInch|shapedefaults|shapelayout|WordDocument|ZoomPercent)", re.IGNORECASE)
_MOJIBAKE = re.compile("Ã[\u0080-\u00ff]|Â[\u0080-\u00bf]|\ufffd")
_REMOTA = re.compile(r"""<img\b[^>]*\bsrc\s*=\s*["']?\s*https?://""", re.IGNORECASE)
_FIRMAS = {"application/pkcs7-signature", "application/x-pkcs7-signature"}


class _RedBloqueada:
    """Mientras corre el diagnóstico ninguna conexión sale: cuenta los intentos (p. ej. descargar una imagen remota)."""

    def __init__(self) -> None:
        self.intentos: list[str] = []

    def __enter__(self) -> "_RedBloqueada":
        self._original = socket.socket.connect
        self._original_ex = socket.socket.connect_ex
        self._crear = socket.create_connection
        registro = self.intentos

        def bloquear(_sock: Any, direccion: Any, *_args: Any, **_kwargs: Any) -> Any:
            registro.append(str(direccion))
            raise OSError("red bloqueada por diagnosticar_eml")

        socket.socket.connect = bloquear  # type: ignore[method-assign]
        socket.socket.connect_ex = bloquear  # type: ignore[method-assign]
        socket.create_connection = lambda direccion, *a, **k: bloquear(None, direccion)  # type: ignore[assignment]
        return self

    def __exit__(self, *_exc: Any) -> None:
        socket.socket.connect = self._original  # type: ignore[method-assign]
        socket.socket.connect_ex = self._original_ex  # type: ignore[method-assign]
        socket.create_connection = self._crear  # type: ignore[assignment]


def _oculto(texto: str, anonimo: bool) -> str:
    if not anonimo or not texto:
        return texto
    extension = Path(texto).suffix.lower() if "." in texto[-6:] else ""
    return f"<{len(texto)} car.{(' ' + extension) if extension else ''}>"


def _decision(parte: Message, parte_id: str, listados: dict[str, dict[str, Any]], inline_ids: set[int], cuerpos: set[int]) -> str:
    if parte_id in listados:
        adjunto = listados[parte_id]
        return f"SE OFRECE como documento ({adjunto['mimeType']})" if es_documento_extraible(adjunto) else f"se lista pero NO es extraíble ({adjunto['mimeType']})"
    if id(parte) in inline_ids:
        return "imagen incrustada del cuerpo (cid): va dentro de «Cuerpo del correo», no como documento"
    if id(parte) in cuerpos:
        return "cuerpo del correo (texto)"
    tipo = parte.get_content_type().lower()
    if tipo in _FIRMAS:
        return "omitida: firma S/MIME"
    if parte.get("Content-ID") and parte.get_content_maintype() == "image":
        return "omitida: imagen incrustada (cid) que el HTML no usa"
    return "omitida: sin nombre y no es PDF ni imagen"


def diagnosticar(ruta: Path, *, anonimo: bool = False, texto: int = 0) -> dict[str, Any]:
    """Imprime el diagnóstico de un .eml y devuelve las comprobaciones (para el resumen)."""
    mensaje = BytesParser(policy=policy.default).parsebytes(ruta.read_bytes())
    cliente = ClienteImap.__new__(ClienteImap)  # sin conexión: solo se usa la lectura del mensaje
    with _RedBloqueada() as red:
        resumen = cliente._resumen_de("diagnostico", mensaje)
        html, inline = _cuerpo_html(mensaje)
        documento = cliente._documento_cuerpo(mensaje)
    listados = {a["id"]: a for a in resumen["attachments"] if not a.get("cuerpo")}
    inline_ids = {id(parte) for parte in inline.values()}
    cuerpos: set[int] = set()
    for preferencia in ("html", "plain"):
        try:
            cuerpo = mensaje.get_body(preferencelist=(preferencia,))  # type: ignore[attr-defined]
        except Exception:
            cuerpo = None
        if cuerpo is not None:
            cuerpos.add(id(cuerpo))

    asunto = _texto_encabezado(mensaje.get("Subject"))
    print(f"\n=== {_oculto(ruta.name, anonimo)}  ({ruta.stat().st_size:,} bytes)")
    print(f"Asunto: {_oculto(asunto, anonimo)}   De: {_oculto(_texto_encabezado(mensaje.get('From')), anonimo)}")
    print(f"{'parte':<8} {'tipo declarado':<30} {'charset':<12} {'disp.':<10} {'cid':<4} {'bytes':>9}  nombre -> qué hace el sistema")
    partes = _partes(mensaje)
    for parte_id, parte in partes:
        contenido = parte.get_payload(decode=True)
        tamano = len(contenido) if isinstance(contenido, bytes) else 0
        try:
            crudo = parte.get_filename() or ""
        except Exception:
            crudo = ""
        nombre = _nombre_y_tipo(parte)[0] if crudo else ""
        print(f"{parte_id:<8} {parte.get_content_type():<30} {str(parte.get_content_charset() or '-'):<12} {str(parte.get_content_disposition() or '-'):<10} "
              f"{'sí' if parte.get('Content-ID') else '-':<4} {tamano:>9}  {_oculto(nombre, anonimo) or '(sin nombre)'} -> "
              f"{_decision(parte, parte_id, listados, inline_ids, cuerpos)}")

    texto_cuerpo = cuerpo_html.texto_y_tablas(documento)["paginas"][0] if documento else ""
    tablas_html = len(re.findall(r"<table\b", html or "", re.IGNORECASE))
    profundidad = _profundidad_tablas(html or "")
    if documento:
        lineas = texto_cuerpo.count("\n") + 1
        print(f"«Cuerpo del correo»: SE OFRECE ({'secundario: hay otro documento' if any(es_documento_extraible(a) for a in listados.values()) else 'es el único documento'}), "
              f"{len(texto_cuerpo):,} letras en {lineas} renglones, {len(cuerpo_html.texto_y_tablas(documento)['tablas'])} tablas leídas "
              f"(HTML: {tablas_html} <table>, anidación máx. {profundidad})")
    else:
        print(f"«Cuerpo del correo»: no se ofrece ({'sin HTML' if html is None else 'sin texto ni imágenes útiles'})")

    # Comprobaciones.
    ofrecidos = [a for a in listados.values() if es_documento_extraible(a)]
    referenciados = cuerpo_html.cids_referenciados(html or "")
    partes_por_id = dict(partes)
    tipos_declarados = {pid: p.get_content_type().lower() for pid, p in partes}
    asunto_rv = bool(re.match(r"^\s*(rv|fw|fwd|re)\s*:", asunto, re.IGNORECASE))
    charsets = {str(p.get_content_charset() or "").lower() for _pid, p in partes if p.get_content_maintype() == "text"}
    texto_detalle = resumen.get("body") or ""
    comprobaciones: dict[str, Any] = {
        # Una imagen con Content-ID que el HTML usa (cid:) es parte del cuerpo, aunque venga marcada "attachment".
        "cid_no_ofrecidas": not any(cuerpo_html.normalizar_cid(str(partes_por_id[a["id"]].get("Content-ID") or "")) in referenciados for a in ofrecidos),        "p7s_no_ofrecida": not any(tipos_declarados[a["id"]] in _FIRMAS or a["filename"].lower().endswith(".p7s") for a in listados.values()),
        "pdf_octet": [a["mimeType"] == "application/pdf" and es_documento_extraible(a) for a in listados.values()
                      if tipos_declarados[a["id"]] == "application/octet-stream" and a["filename"].lower().endswith(".pdf")],
        # image/x-png: como adjunto se ofrece como image/png; dentro del cuerpo, se lee como imagen (PNG) y entra al documento.
        "x_png": [(a["id"] in {x["id"] for x in ofrecidos} and a["mimeType"] == "image/png") for a in listados.values() if tipos_declarados[a["id"]] == "image/x-png"]
                 + [cuerpo_html.evaluar_imagen(partes_por_id[pid].get_payload(decode=True) or b"") is not None
                    for pid, t in tipos_declarados.items() if t == "image/x-png" and id(partes_por_id[pid]) in inline_ids]
                 + [False for pid, t in tipos_declarados.items() if t == "image/x-png" and pid not in listados and id(partes_por_id[pid]) not in inline_ids],
        "charset": sorted(c for c in charsets if c),
        "sin_mojibake": not _MOJIBAKE.search(texto_cuerpo + texto_detalle + asunto),
        "acentos": bool(re.search(r"[áéíóúñÁÉÍÓÚÑ]", texto_cuerpo + texto_detalle)),
        "rv": asunto_rv,
        "sin_css_en_cuerpo": not _CSS.search(texto_cuerpo),
        "sin_xml_en_cuerpo": not _XML_OFFICE.search(texto_cuerpo),
        "sin_css_en_detalle": not _CSS.search(texto_detalle),
        "sin_xml_en_detalle": not _XML_OFFICE.search(texto_detalle),
        "tablas_html": tablas_html,
        "anidacion": profundidad,
        "remotas_en_html": len(_REMOTA.findall(html or "")),
        "remotas_en_documento": len(_REMOTA.findall(documento.decode("utf-8", "replace"))) if documento else 0,
        "conexiones": len(red.intentos),
        "ofrecidos": [a["mimeType"] for a in ofrecidos],
        "cuerpo": documento is not None,
        "letras_cuerpo": len(texto_cuerpo),
    }
    print("Comprobaciones:", ", ".join(f"{k}={v}" for k, v in comprobaciones.items()))
    if texto and not anonimo:
        print(f"--- texto del cuerpo (primeras {texto} letras) ---\n{texto_cuerpo[:texto]}\n---")
    return comprobaciones


def _profundidad_tablas(html: str) -> int:
    nivel = maximo = 0
    for etiqueta in re.finditer(r"<(/?)table\b", html, re.IGNORECASE):
        nivel = max(0, nivel - 1) if etiqueta.group(1) else nivel + 1
        maximo = max(maximo, nivel)
    return maximo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Muestra las partes de un .eml y qué haría Nexora con cada una.")
    parser.add_argument("rutas", nargs="+", type=Path, help="archivos .eml o carpetas que los contienen")
    parser.add_argument("--anonimo", action="store_true", help="no mostrar nombres de archivo, asunto, remitente ni texto")
    parser.add_argument("--texto", type=int, default=0, metavar="N", help="mostrar las primeras N letras del texto del cuerpo")
    args = parser.parse_args(argv)
    archivos: list[Path] = []
    for ruta in args.rutas:
        archivos.extend(sorted(ruta.glob("*.eml")) if ruta.is_dir() else [ruta])
    if not archivos:
        print("No hay archivos .eml.")
        return 1
    for archivo in archivos:
        diagnosticar(archivo, anonimo=args.anonimo, texto=args.texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
