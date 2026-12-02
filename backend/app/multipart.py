"""Lectura mínima de un ``multipart/form-data`` con la biblioteca estándar (sin python-multipart).

Solo para endpoints que reciben UN archivo pequeño (p. ej. Conectores → «Cargar imagen», hasta 5 MB). Todo pasa en
memoria: nada se escribe en disco.
"""

from __future__ import annotations

from email import policy
from email.parser import BytesParser


def archivo_multipart(content_type: str, cuerpo: bytes, campo: str) -> tuple[bytes, str] | None:
    """(contenido, tipo MIME declarado) del campo ``campo``; None si no es multipart o el campo no viene."""
    if not content_type.lower().startswith("multipart/form-data") or "boundary=" not in content_type.lower():
        return None
    encabezado = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1", errors="ignore")
    try:
        mensaje = BytesParser(policy=policy.HTTP).parsebytes(encabezado + cuerpo)
    except Exception:
        return None
    if not mensaje.is_multipart():
        return None
    for parte in mensaje.iter_parts():
        if parte.get_param("name", header="content-disposition") != campo:
            continue
        contenido = parte.get_payload(decode=True)
        if not isinstance(contenido, bytes):
            return None
        return contenido, parte.get_content_type()
    return None
