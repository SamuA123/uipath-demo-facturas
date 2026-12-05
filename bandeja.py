"""Bandeja de facturas: proceso de punta a punta para un robot de UiPath.

Cada pasada hace dos cosas:
1. Cierra los escalamientos que el analista ya resolvió en Action Center: si aprobó,
   registra la factura en la base; si rechazó, solo lo anota.
2. Lee los correos nuevos con facturas en PDF y le pasa cada PDF al agente (main.py):
   - aprobar  -> registra la factura en SQL Server (queda lista para pago);
   - escalar  -> crea una tarea en Action Center para un analista;
   - rechazar -> no se registra; queda en la bitácora con el motivo.
Todo queda en la tabla `bitacora` para auditoría.

Origen de los PDF: "gmail" (correo real) o "carpeta" (una carpeta local, para probar sin correo).
"""
from __future__ import annotations

import json
from pathlib import Path

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from agente import action_center, correo, datos
from agente.pdf import texto_de_pdf
from main import graph as agente


class Entrada(BaseModel):
    origen: str = Field(default="gmail", description="gmail | carpeta")
    carpeta: str = Field(default="", description="Si origen = carpeta: ruta con los PDF a procesar")
    maximo: int = Field(default=10, description="Máximo de PDF por pasada")


class Estado(Entrada):
    escalados_cerrados: list[dict] = []
    procesados: list[dict] = []


class Salida(BaseModel):
    resumen: dict = Field(description="Cuántos documentos se aprobaron, escalaron y rechazaron")
    procesados: list[dict]
    escalados_cerrados: list[dict]


def revisar_escalados(estado: Estado) -> dict:
    db = datos.conectar()
    cerrados = []
    try:
        for fila in datos.escalados_abiertos(db):
            resultado = action_center.leer_tarea(fila["tarea_id"])
            if resultado is None:
                continue  # el analista todavía no la ve
            registrada = False
            if resultado["decision"] == "aprobar":
                registrada = datos.registrar_factura(db, datos.campos_de_bitacora(db, fila["id"]), origen="analista")
            datos.cerrar_escalado(db, fila["id"], resultado["decision"], resultado["comentario"])
            cerrados.append({"archivo": fila["archivo"], "tarea_id": fila["tarea_id"],
                             "decision_humana": resultado["decision"], "registrada": registrada})
    finally:
        db.close()
    return {"escalados_cerrados": cerrados}


async def _evaluar_pdf(nombre: str, contenido: bytes) -> tuple[dict, str]:
    texto = texto_de_pdf(contenido)
    if not texto:
        return ({"decision": "escalar", "tipo_documento": "desconocido", "campos": {},
                 "motivos": ["[revisar] El PDF no tiene texto (parece escaneado): necesita OCR o revisión manual."]},
                "")
    return await agente.ainvoke({"documento": texto, "nombre_archivo": nombre}), texto


async def _registrar_resultado(db, salida: dict, *, archivo: str, texto: str, remitente: str,
                               correo_id: str | None) -> dict:
    campos, decision = salida.get("campos") or {}, salida["decision"]
    tarea_id, registrada = None, False
    if decision == "aprobar":
        registrada = datos.registrar_factura(db, campos, origen="agente")
    elif decision == "escalar":
        tarea_id = action_center.crear_tarea(campos=campos, motivos=salida["motivos"], archivo=archivo,
                                             remitente=remitente, documento=texto)
    datos.anotar_bitacora(db, archivo=archivo, decision=decision, motivos=salida["motivos"], campos=campos,
                          correo_id=correo_id, tarea_id=tarea_id)
    return {"archivo": archivo, "decision": decision, "motivos": salida["motivos"],
            "serie": campos.get("serie_numero"), "registrada": registrada, "tarea_action_center": tarea_id}


async def procesar_bandeja(estado: Estado) -> dict:
    db = datos.conectar()
    procesados = []
    try:
        if estado.origen == "carpeta":
            for ruta in sorted(Path(estado.carpeta).glob("*.pdf"))[:estado.maximo]:
                if datos.ya_procesado(db, f"carpeta:{ruta.resolve()}", ruta.name):
                    continue
                salida, texto = await _evaluar_pdf(ruta.name, ruta.read_bytes())
                procesados.append(await _registrar_resultado(db, salida, archivo=ruta.name, texto=texto,
                                                             remitente="(carpeta local)",
                                                             correo_id=f"carpeta:{ruta.resolve()}"))
        else:
            imap = correo.conectar()
            try:
                hechos: set[bytes] = set()
                for adj in correo.pendientes(imap, estado.maximo):
                    if not datos.ya_procesado(db, adj.correo_id, adj.archivo):
                        salida, texto = await _evaluar_pdf(adj.archivo, adj.contenido)
                        procesados.append(await _registrar_resultado(
                            db, salida, archivo=adj.archivo, texto=texto, remitente=adj.remitente,
                            correo_id=adj.correo_id))
                    hechos.add(adj.uid)
                for uid in hechos:
                    correo.marcar_procesado(imap, uid)
            finally:
                imap.logout()
    finally:
        db.close()
    return {"procesados": procesados}


def resumir(estado: Estado) -> dict:
    resumen = {d: sum(p["decision"] == d for p in estado.procesados) for d in ("aprobar", "escalar", "rechazar")}
    resumen["escalados_cerrados"] = len(estado.escalados_cerrados)
    resumen["base_de_datos"] = datos.motor()
    print(json.dumps({"bandeja": resumen}, ensure_ascii=False))  # queda en los logs del job
    return Salida(resumen=resumen, procesados=estado.procesados,
                  escalados_cerrados=estado.escalados_cerrados).model_dump()


builder = StateGraph(Estado, input_schema=Entrada, output_schema=Salida)
builder.add_node("revisar_escalados", revisar_escalados)
builder.add_node("procesar_bandeja", procesar_bandeja)
builder.add_node("resumir", resumir)
builder.add_edge(START, "revisar_escalados")
builder.add_edge("revisar_escalados", "procesar_bandeja")
builder.add_edge("procesar_bandeja", "resumir")
builder.add_edge("resumir", END)

graph = builder.compile()
