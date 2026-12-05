"""Convierte los casos de ejemplo en PDF (ejemplos/pdf/*.pdf), para probar la bandeja.

Todos los datos son ficticios. Ejecutar desde la raíz del proyecto:
    .venv\\Scripts\\python herramientas\\generar_pdfs.py
Requiere pymupdf (solo para desarrollo: el agente lee los PDF con pypdf).
"""
from pathlib import Path

import pymupdf as fitz

from generar_casos import CASOS

RAIZ = Path(__file__).resolve().parent.parent
# Un caso de cada tipo de decisión, más dos que conviene mostrar
ELEGIDOS = ["ok-insumos", "ok-dolares", "monto-distinto-oc", "sin-oc", "duplicada", "boleta"]


def a_pdf(texto: str, destino: Path) -> None:
    doc = fitz.open()
    pagina = doc.new_page(width=595, height=842)  # A4
    pagina.insert_textbox(fitz.Rect(50, 50, 545, 800), texto, fontsize=10, fontname="cour")
    doc.save(destino)


def main():
    carpeta = RAIZ / "ejemplos" / "pdf"
    carpeta.mkdir(parents=True, exist_ok=True)
    for cid, _, doc, _, _ in CASOS:
        if cid in ELEGIDOS:
            a_pdf(doc, carpeta / f"factura-{cid}.pdf")
    print(f"{len(ELEGIDOS)} PDF en {carpeta}")


if __name__ == "__main__":
    main()
