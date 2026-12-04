from datetime import date

import pytest

from agente import datos
from agente.validaciones import Extraccion, decidir, enmascarar_ruc, normalizar_serie, ruc_valido, validar

HOY = date(2026, 12, 4)


def factura(**cambios):
    base = dict(tipo_documento="factura", ruc_emisor="20512345671", razon_social="Insumos Andinos S.A.C.",
                serie_numero="F001-00000871", fecha_emision="2026-11-15", moneda="PEN",
                subtotal=10000.0, igv=1800.0, total=11800.0, orden_compra="OC-4500012345")
    base.update(cambios)
    return Extraccion(**base)


def reglas(ext):
    db = datos.conectar()
    hallazgos = validar(ext, db, HOY)
    return decidir(hallazgos), {h.regla for h in hallazgos}


@pytest.mark.parametrize("ruc,ok", [("20512345671", True), ("20512345678", False), ("10456789019", True),
                                    ("2051234567", False), ("30512345671", False), (None, False)])
def test_ruc(ruc, ok):
    assert ruc_valido(ruc) is ok


def test_serie_normalizada():
    assert normalizar_serie("f001 - 4521") == "F001-00004521"
    assert normalizar_serie("E001-58") == "E001-00000058"


def test_factura_correcta():
    assert reglas(factura()) == ("aprobar", set())


@pytest.mark.parametrize("cambios,decision,regla", [
    (dict(tipo_documento="boleta"), "rechazar", "tipo_documento"),
    (dict(ruc_emisor="20512345678"), "rechazar", "ruc_invalido"),
    (dict(ruc_emisor="20601234565", serie_numero="F001-00004521", subtotal=4500, igv=810, total=5310,
          orden_compra="OC-4500012346"), "rechazar", "duplicada"),
    (dict(total=12800.0), "rechazar", "montos_inconsistentes"),
    (dict(fecha_emision="2027-01-10"), "rechazar", "fecha_futura"),
    (dict(ruc_emisor="20387654322", razon_social="Química"), "rechazar", "proveedor_bloqueado"),
    (dict(orden_compra=None), "escalar", "sin_orden_compra"),
    (dict(orden_compra="OC-999"), "escalar", "oc_no_existe"),
    (dict(subtotal=3000, igv=540, total=3540, orden_compra="OC-4500012349"), "escalar", "oc_no_abierta"),
    (dict(subtotal=11000, igv=1980, total=12980), "escalar", "monto_distinto_oc"),
    (dict(igv=0.0, total=10000.0, subtotal=10000.0), "escalar", "igv_distinto_18"),
    (dict(fecha_emision=None), "escalar", "campos_faltantes"),
])
def test_reglas(cambios, decision, regla):
    obtenida, fallidas = reglas(factura(**cambios))
    assert obtenida == decision and regla in fallidas


def test_oc_de_otro_proveedor():
    ext = factura(ruc_emisor="20498765433", razon_social="Transportes")
    assert reglas(ext)[0] == "rechazar"


def test_enmascarar_persona_natural():
    assert enmascarar_ruc("10456789019") == "10******019"
    assert enmascarar_ruc("20512345671") == "20512345671"
