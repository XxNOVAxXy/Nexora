"""Cuerpo HTML del correo como documento extraíble (Fase 3).

Algunas aseguradoras mandan los datos dentro del HTML del correo, no en un adjunto, a veces con imágenes incrustadas
en base64 (``data:image/...;base64``) o como partes inline (``cid:``). Gmail e IMAP lo exponen como un adjunto más,
"Cuerpo del correo" (``ID_CUERPO``), que se construye aquí como un HTML autocontenido y seguro:

- Se limpia con nh3 (lista blanca de etiquetas): sin scripts, estilos, formularios, iframes, eventos ``on*``,
  comentarios ni enlaces (los ``href`` se quitan). Las imágenes solo quedan como ``data:``: las ``cid:`` se resuelven
  con las partes inline del mensaje y las remotas (rastreadores, logos en servidores) se quitan sin descargarlas.
- Imágenes: como máximo ``MAX_IMAGENES`` y ``MAX_BYTES_IMAGENES`` en total; se ignoran las muy pequeñas (menos de
  ``MIN_BYTES_IMAGEN`` o de ``MIN_LADO`` px por lado: logos, firmas, pixeles de rastreo).
- Solo es un documento si tiene información útil: ``MIN_TEXTO`` caracteres de texto o al menos una imagen que pase
  el filtro.
- El documento empieza con ``MARCA``: así el diagnóstico, las reglas y Gemini lo reconocen (un ``.html`` adjunto
  cualquiera no lleva la marca y sigue siendo "formato no soportado"). Lleva además una CSP que impide cargar nada
  remoto o ejecutar código aunque se abriera fuera del visor.

Para Gemini (``partes_para_ia``) se manda el texto (con las tablas como filas ``celda | celda``) y las imágenes como
imágenes; para la extracción por reglas (``texto_y_tablas``), el texto y las tablas.
"""

from __future__ import annotations

import base64
import binascii
import html as html_std
import io
import logging
import re
from html.parser import HTMLParser
from typing import Any, Mapping

import nh3

logger = logging.getLogger("nexora.cuerpo_html")

ID_CUERPO = "cuerpo-html"
NOMBRE_CUERPO = "Cuerpo del correo.html"
MIME_CUERPO = "text/html"
MARCA = b"<!-- nexora:cuerpo-del-correo v1 -->"

MIN_TEXTO = 40
MAX_IMAGENES = 8
MAX_BYTES_IMAGENES = 5 * 1024 * 1024
MIN_BYTES_IMAGEN = 3 * 1024
MIN_LADO = 64
# Lo que se lee del HTML recibido (un correo de marketing enorme no debe tumbar el backend).
MAX_HTML_ENTRADA = 5 * 1024 * 1024
MAX_TEXTO_IA = 200_000

CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"
# Para servir el documento: aunque alguien lo abra directo en el navegador, no ejecuta nada ni carga nada remoto.
CABECERAS_SEGURAS = {"Content-Security-Policy": f"{CSP}; sandbox", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}

ETIQUETAS = {
    "a", "abbr", "b", "blockquote", "br", "caption", "center", "code", "col", "colgroup", "dd", "div", "dl", "dt", "em", "font",
    "h1", "h2", "h3", "h4", "h5", "h6", "hr", "i", "img", "li", "ol", "p", "pre", "s", "small", "span", "strong", "sub", "sup",
    "table", "tbody", "td", "tfoot", "th", "thead", "tr", "u", "ul",
}
ATRIBUTOS: dict[str, set[str]] = {
    "img": {"src", "alt"},
    "td": {"colspan", "rowspan", "align"},
    "th": {"colspan", "rowspan", "align"},
}
# Bloques: cortan línea en el texto plano.
BLOQUES = {"p", "div", "br", "tr", "table", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "blockquote", "pre", "dl", "dt", "dd", "caption",
           "center", "thead", "tbody", "tfoot"}

OMITIDAS = {"head", "title", "style", "script"}
# Etiquetas que se quitan CON su contenido antes de sacar el texto: el <head> y su <title>, el CSS, los scripts y el
# <xml> de Outlook (o:OfficeDocumentSettings…). nh3 por omisión solo quita el contenido de script y style: el título y
# el XML se colaban al texto en los reenvíos «RV».
SIN_CONTENIDO = {"head", "title", "style", "script", "xml"}

FORMATOS_IMAGEN = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif", "BMP": "image/bmp"}
# Lo que acepta Gemini sin convertir.
IMAGENES_IA = {"image/png", "image/jpeg", "image/webp"}

_IMG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_SRC = re.compile(r'\bsrc="([^"]*)"', re.IGNORECASE)
_ALT = re.compile(r'\balt="([^"]*)"', re.IGNORECASE)
_DATA_URI = re.compile(r"^data:(image/[a-z0-9.+-]+);base64,(.*)$", re.IGNORECASE | re.DOTALL)


def es_cuerpo(data: bytes) -> bool:
    return data.startswith(MARCA)


def neutralizar_adjunto(data: bytes) -> bytes:
    """Un adjunto real nunca es "Cuerpo del correo": si alguien manda un archivo que empieza con ``MARCA``, se le
    antepone un salto de línea para que no pase por documento ya limpio (sigue siendo "formato no soportado")."""
    return b"\n" + data if es_cuerpo(data) else data


def normalizar_cid(valor: str) -> str:
    """``<Logo@empresa>`` (cabecera Content-ID) y ``cid:Logo@empresa`` (en el HTML) → ``logo@empresa``."""
    texto = valor.strip()
    if texto.lower().startswith("cid:"):
        texto = texto[4:]
    return texto.strip().strip("<>").strip().lower()


def cids_referenciados(html: str) -> set[str]:
    return {normalizar_cid(m) for m in re.findall(r"""cid:([^"'\s>)]+)""", html or "", flags=re.IGNORECASE)}


def _limpiar(html: str, esquemas: set[str]) -> str:
    return nh3.clean(html, tags=ETIQUETAS, attributes=ATRIBUTOS, url_schemes=esquemas, strip_comments=True, link_rel=None, clean_content_tags=SIN_CONTENIDO)


def decodificar_data_uri(uri: str) -> tuple[bytes, str] | None:
    coincide = _DATA_URI.match(uri.strip())
    if not coincide:
        return None
    try:
        return base64.b64decode(re.sub(r"\s+", "", coincide.group(2)), validate=True), coincide.group(1).lower()
    except (binascii.Error, ValueError):
        return None


def evaluar_imagen(datos: bytes) -> tuple[str, int, int] | None:
    """(mime, ancho, alto) si la imagen sirve como dato; None si es ilegible o muy pequeña (logo, firma, rastreador)."""
    if len(datos) < MIN_BYTES_IMAGEN:
        return None
    try:
        from PIL import Image

        with Image.open(io.BytesIO(datos)) as imagen:
            ancho, alto = imagen.size
            mime = FORMATOS_IMAGEN.get(str(imagen.format or "").upper())
    except Exception:
        return None
    if mime is None or ancho < MIN_LADO or alto < MIN_LADO:
        return None
    return mime, ancho, alto


class _Lector(HTMLParser):
    """Texto plano con cortes de línea por bloque y tablas como filas ``celda | celda``; también junta las tablas."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.partes: list[str] = []
        self.tablas: list[list[list[str]]] = []
        self._pila_tablas: list[list[list[str]]] = []
        self._fila: list[str] | None = None
        self._celda: list[str] | None = None
        self.imagenes: list[str] = []
        # Dentro de <head>, <title>, <style> o <script> el texto no es contenido del correo.
        self._omitir = 0
        # Dentro de <pre> los saltos de línea sí cuentan.
        self._pre = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in OMITIDAS:
            self._omitir += 1
            return
        if tag == "pre":
            self._pre += 1
        if tag == "table":
            self._pila_tablas.append([])
        elif tag == "tr":
            self._fila = []
        elif tag in {"td", "th"}:
            self._celda = []
        elif tag == "img":
            src = dict(attrs).get("src") or ""
            if src.startswith("data:"):
                self.imagenes.append(src)
        if tag in BLOQUES:
            self.partes.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in OMITIDAS:
            self._omitir = max(0, self._omitir - 1)
            return
        if tag == "pre":
            self._pre = max(0, self._pre - 1)
        if tag in {"td", "th"} and self._celda is not None:
            texto = re.sub(r"\s+", " ", "".join(self._celda)).strip()
            if self._fila is not None:
                self._fila.append(texto)
            self.partes.append(" | ")
            self._celda = None
        elif tag == "tr" and self._fila is not None:
            if self._pila_tablas and any(self._fila):
                self._pila_tablas[-1].append(self._fila)
            self._fila = None
        elif tag == "table" and self._pila_tablas:
            tabla = self._pila_tablas.pop()
            if tabla:
                self.tablas.append(tabla)
        if tag in BLOQUES:
            self.partes.append("\n")

    def handle_data(self, data: str) -> None:
        if self._omitir:
            return
        if not self._pre:
            # En HTML un salto de línea del código fuente es un espacio (Outlook y el quoted-printable cortan las líneas a
            # media frase: «Lugar\ndel Siniestro»). Los renglones los marcan las etiquetas de bloque, no el código.
            data = re.sub(r"\s+", " ", data)
        self.partes.append(data)
        if self._celda is not None:
            self._celda.append(data)

    def texto(self) -> str:
        lineas = []
        for linea in "".join(self.partes).split("\n"):
            limpia = re.sub(r"[ \t ]+", " ", linea).strip(" |")
            if limpia:
                lineas.append(limpia)
        return "\n".join(lineas)


def _leer(html: str) -> _Lector:
    lector = _Lector()
    lector.feed(html)
    lector.close()
    return lector


def texto_util(html_limpio: str) -> str:
    return _leer(html_limpio).texto()


def _encabezado(datos: Mapping[str, str | None]) -> str:
    filas = "".join(f"<tr><th>{html_std.escape(etiqueta)}</th><td>{html_std.escape(str(valor))}</td></tr>" for etiqueta, valor in datos.items() if valor)
    return f"<table class=\"nexora-encabezado\">{filas}</table><hr>" if filas else ""


def construir(html: str, inline: Mapping[str, tuple[bytes, str]] | None = None, encabezado: Mapping[str, str | None] | None = None) -> bytes | None:
    """El documento "Cuerpo del correo" (bytes UTF-8 que empiezan con ``MARCA``), o None si no tiene información útil.

    ``inline``: partes inline del mensaje por Content-ID normalizado (``normalizar_cid``) → (bytes, mime)."""
    inline = {normalizar_cid(cid): valor for cid, valor in (inline or {}).items()}
    primera = _limpiar((html or "")[:MAX_HTML_ENTRADA], {"data", "cid"})
    imagenes = 0
    total = 0

    def reemplazar(etiqueta: re.Match[str]) -> str:
        nonlocal imagenes, total
        src_match = _SRC.search(etiqueta.group(0))
        if not src_match:
            return ""
        src = html_std.unescape(src_match.group(1)).strip()
        if src.lower().startswith("cid:"):
            contenido = inline.get(normalizar_cid(src))
            datos = contenido[0] if contenido else None
        else:
            decodificada = decodificar_data_uri(src)
            datos = decodificada[0] if decodificada else None
        if not datos:
            return ""  # remota, cid que no existe o base64 dañado: no se descarga ni se muestra
        evaluada = evaluar_imagen(datos)
        if evaluada is None or imagenes >= MAX_IMAGENES or total + len(datos) > MAX_BYTES_IMAGENES:
            return ""
        imagenes += 1
        total += len(datos)
        alt_match = _ALT.search(etiqueta.group(0))
        alt = html_std.escape(html_std.unescape(alt_match.group(1))) if alt_match else ""
        return f'<img src="data:{evaluada[0]};base64,{base64.b64encode(datos).decode("ascii")}" alt="{alt}">'

    cuerpo = _limpiar(_IMG.sub(reemplazar, primera), {"data"})
    texto = texto_util(cuerpo)
    if len(re.sub(r"\s+", "", texto)) < MIN_TEXTO and imagenes == 0:
        return None
    documento = (
        MARCA.decode("ascii")
        + "\n<!doctype html>\n<html lang=\"es\"><head><meta charset=\"utf-8\">"
        + f"<meta http-equiv=\"Content-Security-Policy\" content=\"{CSP}\">"
        + "<title>Cuerpo del correo</title>"
        + "<style>body{font-family:Arial,sans-serif;font-size:13px;color:#1d2635;margin:16px;word-wrap:break-word}"
        + "img{max-width:100%;height:auto}table{border-collapse:collapse}td,th{padding:2px 6px;vertical-align:top;text-align:left}"
        + ".nexora-encabezado th{color:#64748b;font-weight:600}</style></head><body>"
        + _encabezado(encabezado or {})
        + cuerpo
        + "</body></html>\n"
    )
    return documento.encode("utf-8")


def evaluar_para_listado(html: str, tamanos_inline: Mapping[str, int] | None = None) -> bool:
    """Si vale la pena listar el cuerpo como documento, sin descargar las partes inline (Gmail): texto suficiente,
    alguna imagen base64 que pase el filtro, o una parte ``cid:`` referenciada de tamaño suficiente."""
    limpio = _limpiar((html or "")[:MAX_HTML_ENTRADA], {"data", "cid"})
    if len(re.sub(r"\s+", "", texto_util(limpio))) >= MIN_TEXTO:
        return True
    tamanos = {normalizar_cid(cid): tamano for cid, tamano in (tamanos_inline or {}).items()}
    for etiqueta in _IMG.findall(limpio):
        src_match = _SRC.search(etiqueta)
        src = html_std.unescape(src_match.group(1)).strip() if src_match else ""
        if src.lower().startswith("cid:"):
            if tamanos.get(normalizar_cid(src), 0) >= MIN_BYTES_IMAGEN:
                return True
        else:
            decodificada = decodificar_data_uri(src)
            if decodificada and evaluar_imagen(decodificada[0]) is not None:
                return True
    return False


def _contenido(data: bytes) -> str:
    return data[len(MARCA):].decode("utf-8", errors="replace") if es_cuerpo(data) else ""


def texto_y_tablas(data: bytes) -> dict[str, Any]:
    """Para la extracción por reglas: ``{"paginas": [texto], "tablas": [[fila]], "ocr": False, "paginas_sin_texto": 0|1}``."""
    lector = _leer(_contenido(data))
    texto = lector.texto()
    return {"paginas": [texto], "tablas": lector.tablas, "ocr": False, "paginas_sin_texto": 0 if texto.strip() else 1}


def partes_para_ia(data: bytes) -> tuple[str, list[tuple[bytes, str]]]:
    """(texto, [(imagen, mime)]) para Gemini. Las imágenes que Gemini no acepta (GIF, BMP) se convierten a PNG."""
    lector = _leer(_contenido(data))
    imagenes: list[tuple[bytes, str]] = []
    for uri in lector.imagenes:
        decodificada = decodificar_data_uri(uri)
        if decodificada is None:
            continue
        datos, mime = decodificada
        if mime not in IMAGENES_IA:
            try:
                from PIL import Image

                with Image.open(io.BytesIO(datos)) as imagen:
                    salida = io.BytesIO()
                    imagen.convert("RGB").save(salida, format="PNG")
                datos, mime = salida.getvalue(), "image/png"
            except Exception:
                logger.info("No se pudo convertir una imagen del cuerpo del correo (%s): se omite", mime)
                continue
        imagenes.append((datos, mime))
    texto = lector.texto()[:MAX_TEXTO_IA]
    return ("Contenido del cuerpo del correo (HTML convertido a texto; las tablas van como filas 'celda | celda'):\n\n" + texto), imagenes


def entrada_listado(*, secundario: bool, tamano: int = 0) -> dict[str, Any]:
    """El "adjunto" Cuerpo del correo tal como lo ve la lista de adjuntos (Gmail e IMAP)."""
    return {"id": ID_CUERPO, "filename": NOMBRE_CUERPO, "mimeType": MIME_CUERPO, "size": tamano, "partId": ID_CUERPO, "cuerpo": True,
            "secundario": secundario}
