"""Texto de un PDF de factura.

Las facturas electrónicas de SUNAT se generan como PDF con texto, así que basta con leerlo.
Si el PDF es una imagen escaneada no trae texto: devolvemos "" y la factura se escala
(en producción ese caso iría a Document Understanding con OCR).
"""
from __future__ import annotations

import io


def texto_de_pdf(contenido: bytes) -> str:
    from pypdf import PdfReader

    lector = PdfReader(io.BytesIO(contenido))
    paginas = [(p.extract_text() or "").strip() for p in lector.pages[:5]]  # una factura no pasa de 5 páginas
    return "\n\n".join(t for t in paginas if t)
