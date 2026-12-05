"""Revisión humana en Action Center: lo que el agente escala lo decide un analista.

Se crea una tarea de formulario (Form Task) con los datos que leyó la IA, los motivos del
escalamiento y el texto del documento. El analista elige Aprobar o Rechazar y deja un
comentario. En la siguiente pasada de la bandeja el agente lee las tareas completadas y,
si se aprobó, registra la factura.

El formulario usa el formato de form.io, que es el que Action Center dibuja.
"""
from __future__ import annotations

import os
from typing import Any

CREAR = "/orchestrator_/forms/TaskForms/CreateFormTask"
LEER = "/orchestrator_/forms/TaskForms/GetTaskFormById"
ASIGNAR = "/orchestrator_/odata/Tasks/UiPath.Server.Configuration.OData.AssignTasks"


def _solo_lectura(clave: str, etiqueta: str, area: bool = False) -> dict:
    return {"type": "textarea" if area else "textfield", "key": clave, "label": etiqueta,
            "input": True, "disabled": True, **({"rows": 4, "autoExpand": True} if area else {})}


FORMULARIO = {"components": [
    {"type": "htmlelement", "tag": "p", "key": "intro",
     "content": "El agente no pudo aprobar esta factura solo. Revisa los motivos y decide."},
    {"type": "columns", "key": "cols", "columns": [
        {"width": 6, "components": [_solo_lectura("razon_social", "Proveedor"), _solo_lectura("ruc_emisor", "RUC"),
                                    _solo_lectura("serie_numero", "Factura"),
                                    _solo_lectura("fecha_emision", "Fecha de emisión")]},
        {"width": 6, "components": [_solo_lectura("importe", "Total"), _solo_lectura("orden_compra", "Orden de compra"),
                                    _solo_lectura("archivo", "Archivo"), _solo_lectura("remitente", "Enviado por")]},
    ]},
    _solo_lectura("motivos", "Motivos del escalamiento", area=True),
    _solo_lectura("documento", "Texto del documento", area=True),
    {"type": "textarea", "key": "comentario", "label": "Comentario del analista", "input": True,
     "validate": {"required": True}},
    {"type": "button", "key": "aprobar", "label": "Aprobar y registrar", "action": "submit", "input": True,
     "theme": "primary"},
    {"type": "button", "key": "rechazar", "label": "Rechazar", "action": "submit", "input": True, "theme": "danger"},
]}


def _cliente():
    from uipath.platform import UiPath
    return UiPath().api_client


def crear_tarea(*, campos: dict[str, Any], motivos: list[str], archivo: str, remitente: str,
                documento: str) -> int:
    total = campos.get("total")
    datos = {
        **{k: "" if campos.get(k) is None else str(campos.get(k))
           for k in ("razon_social", "ruc_emisor", "serie_numero", "fecha_emision", "orden_compra")},
        "importe": f"{campos.get('moneda') or ''} {total:,.2f}".strip() if isinstance(total, (int, float)) else "",
        "archivo": archivo, "remitente": remitente,
        "motivos": "\n".join(motivos), "documento": documento[:3000], "comentario": "",
    }
    titulo = f"Revisar factura {campos.get('serie_numero') or archivo} — {campos.get('razon_social') or 'proveedor sin leer'}"
    r = _cliente().request("POST", CREAR, include_folder_headers=True, json={
        "title": titulo[:250], "priority": "Medium", "formLayout": FORMULARIO, "data": datos,
        "tags": [{"name": "cuentas-por-pagar", "displayName": "cuentas-por-pagar"}],
    })
    r.raise_for_status()
    tarea_id = int(r.json()["id"])
    analista = os.environ.get("DEMO_ANALISTA", "").strip()  # usuario o correo de UiPath del analista
    if analista:
        _cliente().request("POST", ASIGNAR, include_folder_headers=True, json={
            "taskAssignments": [{"TaskId": tarea_id, "UserNameOrEmail": analista}]}).raise_for_status()
    return tarea_id


def leer_tarea(tarea_id: int) -> dict | None:
    """None si sigue pendiente; si no, {'decision': 'aprobar'|'rechazar', 'comentario': str}."""
    r = _cliente().request("GET", LEER, params={"taskId": tarea_id}, include_folder_headers=True)
    r.raise_for_status()
    t = r.json()
    if str(t.get("status")) not in ("Completed", "2"):
        return None
    accion = (t.get("action") or "").lower()
    return {"decision": "aprobar" if accion == "aprobar" else "rechazar",
            "comentario": (t.get("data") or {}).get("comentario") or ""}
