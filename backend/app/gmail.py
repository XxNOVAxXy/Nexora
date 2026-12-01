"""Errores del correo (nombres históricos) y la validación de adjuntos.

Nexora ya no se conecta a Gmail con OAuth ni con la API de Gmail: la cuenta de correo, también una de Gmail, se lee
por IMAP (``imap.py`` y ``cuenta_correo.py``). Estos errores conservan su nombre porque el ciclo automático y la API
los distinguen desde siempre:

- ``GmailNotConnectedError``: no hay cuenta configurada o no se pudo entrar al servidor (no gasta intentos).
- ``GmailRateLimitError``: el servidor limitó las consultas; se reintenta en la siguiente revisión.
- ``GmailAttachmentError``: el adjunto no es válido.
"""

from __future__ import annotations


class GmailNotConnectedError(RuntimeError):
    pass


class GmailAttachmentError(RuntimeError):
    pass


class GmailRateLimitError(RuntimeError):
    pass


def validate_attachment_payload(data: bytes, media_type: str, filename: str) -> tuple[bytes, str]:
    """Valida los bytes de un adjunto antes de pasarlos a la IA."""
    if not data:
        raise GmailAttachmentError("El correo devolvio un adjunto vacio.")
    has_pdf_signature = data.startswith(b"%PDF-")
    is_pdf = filename.lower().endswith(".pdf") or media_type == "application/pdf" or has_pdf_signature
    if is_pdf:
        if not data.startswith(b"%PDF-"):
            raise GmailAttachmentError("El adjunto se anuncio como PDF, pero no comienza con la firma %PDF-.")
        return data, "application/pdf"
    return data, media_type
