"""Reglas de negocio deterministas: la IA extrae los datos, pero estas reglas deciden.

Cada hallazgo tiene un nivel:
- "critico": la factura se rechaza (no se puede pagar así).
- "revisar": la decide una persona (escalamiento).
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date

from pydantic import BaseModel, Field

from . import datos

TASA_IGV = 0.18
TOLERANCIA = 0.05          # soles/dólares de diferencia por redondeo
TOLERANCIA_OC = 0.01       # 1 % de diferencia con la orden de compra


class Extraccion(BaseModel):
    """Lo que la IA lee del documento. None si el dato no aparece (nunca inventado)."""
    tipo_documento: str = Field(description="factura | boleta | nota_credito | otro")
    ruc_emisor: str | None = Field(default=None, description="RUC de 11 dígitos de quien emite")
    razon_social: str | None = None
    serie_numero: str | None = Field(default=None, description="Formato F001-00001234")
    fecha_emision: str | None = Field(default=None, description="AAAA-MM-DD")
    moneda: str | None = Field(default=None, description="PEN | USD")
    subtotal: float | None = Field(default=None, description="Valor de venta sin IGV")
    igv: float | None = None
    total: float | None = Field(default=None, description="Importe total con IGV")
    orden_compra: str | None = Field(default=None, description="Número de orden de compra, si aparece")


class Hallazgo(BaseModel):
    nivel: str      # critico | revisar
    regla: str
    detalle: str


def ruc_valido(ruc: str | None) -> bool:
    """Formato SUNAT: 11 dígitos, prefijo 10/15/16/17/20 y dígito verificador módulo 11."""
    if not ruc or not re.fullmatch(r"(10|15|16|17|20)\d{9}", ruc):
        return False
    pesos = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
    resto = 11 - sum(int(d) * p for d, p in zip(ruc[:10], pesos)) % 11
    return int(ruc[10]) == {10: 0, 11: 1}.get(resto, resto)


def normalizar_serie(serie: str | None) -> str | None:
    """'F001-4521' y 'F001 - 00004521' son la misma factura: F001-00004521."""
    if not serie:
        return None
    m = re.fullmatch(r"\s*([A-Z0-9]{4})\s*-\s*0*(\d{1,8})\s*", serie.upper())
    return f"{m.group(1)}-{int(m.group(2)):08d}" if m else serie.strip().upper()


def _fecha(texto: str | None) -> date | None:
    try:
        return date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


def validar(ext: Extraccion, db: sqlite3.Connection, hoy: date | None = None) -> list[Hallazgo]:
    hoy = hoy or date.today()
    h: list[Hallazgo] = []

    def critico(regla, detalle): h.append(Hallazgo(nivel="critico", regla=regla, detalle=detalle))
    def revisar(regla, detalle): h.append(Hallazgo(nivel="revisar", regla=regla, detalle=detalle))

    if ext.tipo_documento != "factura":
        critico("tipo_documento", f"El documento es '{ext.tipo_documento}', no una factura.")
        return h  # no tiene sentido seguir validando

    faltan = [c for c in ("ruc_emisor", "serie_numero", "fecha_emision", "moneda", "subtotal", "igv", "total")
              if getattr(ext, c) in (None, "")]
    if faltan:
        revisar("campos_faltantes", "No se pudo leer: " + ", ".join(faltan) + ".")

    # Emisor
    if ext.ruc_emisor is not None:
        if not ruc_valido(ext.ruc_emisor):
            critico("ruc_invalido", f"El RUC {ext.ruc_emisor} no es válido (dígito verificador).")
        else:
            prov = datos.proveedor(db, ext.ruc_emisor)
            if prov is None:
                revisar("proveedor_no_registrado", f"El RUC {ext.ruc_emisor} no está en el maestro de proveedores.")
            elif not prov["activo"]:
                critico("proveedor_bloqueado", f"{prov['razon_social']} está bloqueado en el maestro.")

    # Duplicados
    serie = normalizar_serie(ext.serie_numero)
    if ext.ruc_emisor and serie and datos.ya_registrada(db, ext.ruc_emisor, serie):
        critico("duplicada", f"La factura {serie} de este proveedor ya fue registrada.")

    # Fecha
    f = _fecha(ext.fecha_emision)
    if ext.fecha_emision and f is None:
        revisar("fecha_ilegible", f"Fecha no reconocida: {ext.fecha_emision}.")
    elif f and f > hoy:
        critico("fecha_futura", f"La fecha de emisión {f} es posterior a hoy.")

    # Montos
    if None not in (ext.subtotal, ext.igv, ext.total):
        if abs(ext.subtotal + ext.igv - ext.total) > TOLERANCIA:
            critico("montos_inconsistentes",
                    f"Subtotal {ext.subtotal:.2f} + IGV {ext.igv:.2f} no suma el total {ext.total:.2f}.")
        if abs(ext.subtotal * TASA_IGV - ext.igv) > TOLERANCIA:
            revisar("igv_distinto_18",
                    f"El IGV {ext.igv:.2f} no es el 18 % del subtotal ({ext.subtotal * TASA_IGV:.2f}).")

    # Orden de compra (three-way match simplificado)
    if not ext.orden_compra:
        revisar("sin_orden_compra", "La factura no indica orden de compra.")
    else:
        oc = datos.orden_compra(db, ext.orden_compra.strip().upper())
        if oc is None:
            revisar("oc_no_existe", f"La orden {ext.orden_compra} no existe en el ERP.")
        else:
            if ext.ruc_emisor and oc["ruc"] != ext.ruc_emisor:
                critico("oc_de_otro_proveedor", f"La orden {oc['numero']} pertenece a otro proveedor.")
            if oc["estado"] != "abierta":
                revisar("oc_no_abierta", f"La orden {oc['numero']} está {oc['estado']}.")
            if ext.moneda and ext.moneda != oc["moneda"]:
                revisar("moneda_distinta", f"La factura está en {ext.moneda} y la orden en {oc['moneda']}.")
            if ext.total is not None and abs(ext.total - oc["monto"]) > oc["monto"] * TOLERANCIA_OC:
                revisar("monto_distinto_oc",
                        f"Total {ext.total:.2f} vs. orden {oc['monto']:.2f} (diferencia mayor al 1 %).")
    return h


def decidir(hallazgos: list[Hallazgo]) -> str:
    if any(x.nivel == "critico" for x in hallazgos):
        return "rechazar"
    if hallazgos:
        return "escalar"
    return "aprobar"


def enmascarar_ruc(ruc: str | None) -> str | None:
    """El RUC 10 de una persona natural contiene su DNI: en la traza se enmascara."""
    if ruc and ruc.startswith("10") and len(ruc) == 11:
        return ruc[:2] + "******" + ruc[8:]
    return ruc
