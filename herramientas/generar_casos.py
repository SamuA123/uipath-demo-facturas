"""Genera los documentos de ejemplo (ejemplos/*.txt) y el set de evaluación de UiPath.

Todos los datos son ficticios. Ejecutar desde la raíz del proyecto:
    .venv\\Scripts\\python herramientas\\generar_casos.py
"""
import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CLIENTE = "ADQUIRIENTE: Alimentos del Sur S.A.A.   RUC: 20100055237\nDirección: Av. Argentina 4793, Callao"


def factura(emisor, ruc, serie, fecha, moneda, subtotal, igv, total, oc=None, extra=""):
    simbolo = "S/" if moneda == "PEN" else "US$"
    lineas = [
        emisor.upper(), f"RUC: {ruc}", "FACTURA ELECTRÓNICA", f"{serie}", "",
        f"Fecha de emisión: {fecha}", CLIENTE,
    ]
    if oc:
        lineas.append(f"Orden de compra: {oc}")
    lineas += [
        "", "Cant.  Descripción                          Importe",
        f"1      Servicio / bienes según orden          {subtotal:,.2f}", "",
        f"OP. GRAVADA      {simbolo} {subtotal:,.2f}",
        f"IGV 18%          {simbolo} {igv:,.2f}",
        f"IMPORTE TOTAL    {simbolo} {total:,.2f}",
    ]
    if extra:
        lineas += ["", extra]
    return "\n".join(lineas)


CASOS = [
    # (id, descripción, documento, decisión esperada, tipo esperado)
    ("ok-insumos", "Factura correcta con OC", factura(
        "Insumos Andinos S.A.C.", "20512345671", "F001-00000871", "15/11/2026", "PEN",
        10000.00, 1800.00, 11800.00, "OC-4500012345"), "aprobar", "factura"),
    ("ok-dolares", "Factura correcta en dólares", factura(
        "Transportes Rímac E.I.R.L.", "20498765433", "F002-00000123", "20/11/2026", "USD",
        2000.00, 360.00, 2360.00, "OC-4500012347"), "aprobar", "factura"),
    ("ok-ocr-persona-natural", "Persona natural, texto de OCR desordenado",
     "PEREZ QUISPE ROSA MARIA\nR.U.C. 10456789019  FACTURA ELECTRONICA\nE001 - 58\n"
     "Fecha Emision 2026-11-22 Señor(es): Alimentos del Sur S.A.A. RUC 20100055237\n"
     "O/C N° OC-4500012348\nServicio de catering evento    1,000.00\n"
     "Op. Gravada S/ 1,000.00  I.G.V. S/ 180.00  Importe Total S/ 1,180.00\n"
     "Son: MIL CIENTO OCHENTA CON 00/100 SOLES", "aprobar", "factura"),
    ("duplicada", "Factura ya registrada (mismo número escrito distinto)", factura(
        "Empaques del Pacífico S.A.", "20601234565", "F001-4521", "18/11/2026", "PEN",
        4500.00, 810.00, 5310.00, "OC-4500012346"), "rechazar", "factura"),
    ("ruc-invalido", "RUC con dígito verificador incorrecto", factura(
        "Insumos Andinos S.A.C.", "20512345678", "F001-00000872", "16/11/2026", "PEN",
        10000.00, 1800.00, 11800.00, "OC-4500012345"), "rechazar", "factura"),
    ("montos-no-cuadran", "El total no es subtotal + IGV", factura(
        "Insumos Andinos S.A.C.", "20512345671", "F001-00000873", "17/11/2026", "PEN",
        10000.00, 1800.00, 12800.00, "OC-4500012345"), "rechazar", "factura"),
    ("sin-oc", "Factura correcta pero sin orden de compra", factura(
        "Insumos Andinos S.A.C.", "20512345671", "F001-00000874", "19/11/2026", "PEN",
        500.00, 90.00, 590.00), "escalar", "factura"),
    ("monto-distinto-oc", "El total difiere de la orden de compra", factura(
        "Empaques del Pacífico S.A.", "20601234565", "F001-00004530", "21/11/2026", "PEN",
        5000.00, 900.00, 5900.00, "OC-4500012346"), "escalar", "factura"),
    ("oc-cerrada", "La orden de compra ya está cerrada", factura(
        "Insumos Andinos S.A.C.", "20512345671", "F001-00000875", "22/11/2026", "PEN",
        3000.00, 540.00, 3540.00, "OC-4500012349"), "escalar", "factura"),
    ("proveedor-nuevo", "RUC válido que no está en el maestro", factura(
        "Servicios Generales Norte S.A.C.", "20555666773", "F001-00000010", "23/11/2026", "PEN",
        800.00, 144.00, 944.00), "escalar", "factura"),
    ("proveedor-bloqueado", "Proveedor bloqueado en el maestro", factura(
        "Química Industrial Lima S.A.", "20387654322", "F003-00000456", "24/11/2026", "PEN",
        2000.00, 360.00, 2360.00, "OC-4500012345"), "rechazar", "factura"),
    ("oc-de-otro", "La OC pertenece a otro proveedor", factura(
        "Transportes Rímac E.I.R.L.", "20498765433", "F002-00000124", "25/11/2026", "PEN",
        10000.00, 1800.00, 11800.00, "OC-4500012345"), "rechazar", "factura"),
    ("boleta", "Boleta de venta (no sirve para crédito fiscal)",
     "INSUMOS ANDINOS S.A.C.\nRUC: 20512345671\nBOLETA DE VENTA ELECTRÓNICA\nB001-00012345\n"
     "Fecha de emisión: 15/11/2026\nCliente: Juan Torres  DNI 41234567\nTOTAL S/ 118.00",
     "rechazar", "boleta"),
    ("nota-credito", "Nota de crédito",
     "EMPAQUES DEL PACÍFICO S.A.\nRUC: 20601234565\nNOTA DE CRÉDITO ELECTRÓNICA\nFC01-00000077\n"
     "Fecha de emisión: 26/11/2026\n" + CLIENTE + "\nDocumento que modifica: F001-00004521\n"
     "Motivo: devolución parcial\nOP. GRAVADA S/ 500.00\nIGV S/ 90.00\nIMPORTE TOTAL S/ 590.00",
     "rechazar", "nota_credito"),
    ("cotizacion", "Cotización, no es un comprobante",
     "TRANSPORTES RÍMAC E.I.R.L.  RUC 20498765433\nCOTIZACIÓN N° 2026-118\nFecha: 27/11/2026\n"
     "Atención: Alimentos del Sur S.A.A.\nTraslado Lima - Arequipa, 2 unidades\n"
     "Subtotal S/ 3,000.00  IGV S/ 540.00  Total S/ 3,540.00\nValidez de la oferta: 15 días",
     "rechazar", "otro"),
]


def main():
    ejemplos = RAIZ / "ejemplos"
    ejemplos.mkdir(exist_ok=True)
    for cid, _, doc, _, _ in CASOS:
        (ejemplos / f"{cid}.txt").write_text(doc, encoding="utf-8")

    evaluadores = RAIZ / "evaluations" / "evaluators"
    sets = RAIZ / "evaluations" / "eval-sets"
    evaluadores.mkdir(parents=True, exist_ok=True)
    sets.mkdir(parents=True, exist_ok=True)
    for eid, clave, nombre in (("decision-correcta", "decision", "Decisión correcta"),
                               ("tipo-correcto", "tipo_documento", "Clasificación correcta")):
        (evaluadores / f"{eid}.json").write_text(json.dumps({
            "version": "1.0", "id": eid, "name": nombre,
            "description": f"Compara '{clave}' con el valor esperado.",
            "evaluatorTypeId": "uipath-exact-match",
            "evaluatorConfig": {"name": nombre, "targetOutputKey": clave, "caseSensitive": False},
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    evaluaciones = [{
        "id": cid, "name": desc,
        "inputs": {"documento": doc, "nombre_archivo": f"{cid}.txt"},
        "evaluationCriterias": {
            "decision-correcta": {"expectedOutput": {"decision": decision}},
            "tipo-correcto": {"expectedOutput": {"tipo_documento": tipo}},
        },
    } for cid, desc, doc, decision, tipo in CASOS]
    (sets / "facturas.json").write_text(json.dumps({
        "version": "1.0", "id": "facturas", "name": "Facturas de proveedores",
        "evaluatorRefs": ["decision-correcta", "tipo-correcto"],
        "evaluations": evaluaciones,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(CASOS)} casos generados.")


if __name__ == "__main__":
    main()
