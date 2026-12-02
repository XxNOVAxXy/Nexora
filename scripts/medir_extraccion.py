"""Mide cuánto tarda cada etapa LOCAL de la extracción con archivos del disco (no cambia nada, no guarda nada).

Etapas: diagnóstico (pypdf), lectura del PDF (texto con pdfplumber), tablas (pdfplumber), OCR (Tesseract, solo en
páginas sin texto y si está instalado) y reglas. No descarga del correo ni llama a la IA: esas dos etapas se miden en
el backend real, en el log ``nexora.tiempos`` (línea «Tiempos extraccion flujo=…»), al extraer un documento.

Uso, desde la carpeta del proyecto::

    python scripts/medir_extraccion.py storage/originales/**/*.pdf
    python scripts/medir_extraccion.py archivo.pdf --ocr      # fuerza el OCR en todas las páginas sin texto
"""

from __future__ import annotations

import argparse
import glob
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from backend.app import tiempos  # noqa: E402
from backend.app.diagnostico import diagnosticar  # noqa: E402
from backend.app.reglas_extraccion import extraer_por_reglas, leer_documento, ocr_disponible  # noqa: E402

ETAPAS = ("diagnostico", "lectura_pdf", "tablas_pdf", "ocr", "reglas", "otros")


def medir(ruta: Path, usar_ocr: bool | None) -> dict:
    data = ruta.read_bytes()
    mime = "application/pdf" if data.startswith(b"%PDF-") else "image/png"
    with tiempos.medir_extraccion("script", archivo=ruta.name[:24]):
        diagnostico = diagnosticar(data, mime, ruta.name)
        lectura = leer_documento(data, mime, usar_ocr=usar_ocr)
        extraer_por_reglas(data, mime, ruta.name, [], seccion=None, contable=True, lectura=lectura)
    resumen = tiempos.ultimo_resumen()
    return {"archivo": ruta.name, "kb": len(data) // 1024, "paginas": diagnostico.get("paginas") or len(lectura["paginas"]),
            "diagnostico_codigo": diagnostico.get("codigo"), "total_ms": resumen["total_ms"], **{e: resumen["etapas_ms"].get(e, 0) for e in ETAPAS}}


def main(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archivos", nargs="+")
    parser.add_argument("--ocr", action="store_true", help="Usa OCR en páginas sin texto aunque no se detecte solo.")
    args = parser.parse_args(argumentos)
    rutas = [Path(p) for patron in args.archivos for p in (glob.glob(patron, recursive=True) or [patron])]
    print(f"OCR disponible: {'sí' if ocr_disponible() else 'no (Tesseract no instalado)'}")
    filas = [medir(ruta, True if args.ocr else None) for ruta in rutas if ruta.is_file()]
    columnas = ("archivo", "kb", "paginas", "diagnostico_codigo", "total_ms", *ETAPAS)
    print(" | ".join(columnas))
    for fila in filas:
        print(" | ".join(str(fila[c]) for c in columnas))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
