"""Agente de validación de facturas de proveedores (cuentas por pagar).

Flujo: extraer (IA) -> validar (reglas + ERP) -> decidir (aprobar / escalar / rechazar).
La IA solo lee el documento; la decisión la toman reglas auditables. Los casos dudosos
se escalan a una persona (en UiPath Maestro: tarea de Action Center).
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from agente import datos
from agente.extraccion import extraer, modo
from agente.validaciones import Extraccion, Hallazgo, decidir, enmascarar_ruc, normalizar_serie, validar


class Entrada(BaseModel):
    documento: str = Field(description="Texto de la factura (por ejemplo, salida de OCR)")
    nombre_archivo: str = Field(default="", description="Nombre del archivo original, para la traza")


class Estado(Entrada):
    # dicts (no modelos propios) para que el checkpointer de LangGraph los serialice sin avisos
    extraccion: dict | None = None
    hallazgos: list[dict] = []
    decision: str = ""
    traza: list[dict] = []
    inicio: float = 0.0


class Salida(BaseModel):
    decision: str = Field(description="aprobar | escalar | rechazar")
    tipo_documento: str
    motivos: list[str]
    campos: dict
    traza: list[dict]


def _paso(estado: Estado, paso: str, **detalle) -> list[dict]:
    return estado.traza + [{"paso": paso, "hora": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            **detalle}]


async def nodo_extraer(estado: Estado) -> dict:
    inicio = time.time()
    ext = await extraer(estado.documento)
    ext.serie_numero = normalizar_serie(ext.serie_numero)
    return {"extraccion": ext.model_dump(), "inicio": inicio,
            "traza": _paso(estado, "extraer", modelo=modo(), tipo=ext.tipo_documento,
                           segundos=round(time.time() - inicio, 1))}


def nodo_validar(estado: Estado) -> dict:
    db = datos.conectar()
    try:
        hallazgos = validar(Extraccion.model_validate(estado.extraccion), db)
    finally:
        db.close()
    return {"hallazgos": [h.model_dump() for h in hallazgos],
            "traza": _paso(estado, "validar", reglas_fallidas=[h.regla for h in hallazgos])}


def nodo_decidir(estado: Estado) -> dict:
    hallazgos = [Hallazgo.model_validate(h) for h in estado.hallazgos]
    decision = decidir(hallazgos)
    ext = Extraccion.model_validate(estado.extraccion)
    campos = ext.model_dump()
    # Trazabilidad sin exponer datos personales (RUC 10 = DNI de una persona natural)
    traza = _paso(estado, "decidir", decision=decision, archivo=estado.nombre_archivo,
                  ruc_emisor=enmascarar_ruc(ext.ruc_emisor), serie=ext.serie_numero,
                  segundos_totales=round(time.time() - estado.inicio, 1))
    print(json.dumps(traza[-1], ensure_ascii=False))  # queda en los logs del job en Orchestrator
    return Salida(decision=decision, tipo_documento=ext.tipo_documento,
                  motivos=[f"[{h.nivel}] {h.detalle}" for h in hallazgos] or ["Cumple todas las reglas."],
                  campos=campos, traza=traza).model_dump()


builder = StateGraph(Estado, input_schema=Entrada, output_schema=Salida)
builder.add_node("extraer", nodo_extraer)
builder.add_node("validar", nodo_validar)
builder.add_node("decidir", nodo_decidir)
builder.add_edge(START, "extraer")
builder.add_edge("extraer", "validar")
builder.add_edge("validar", "decidir")
builder.add_edge("decidir", END)

graph = builder.compile()
