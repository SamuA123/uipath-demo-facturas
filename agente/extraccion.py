"""Extracción con IA: clasifica el documento y lee sus campos.

Dos modos (variable DEMO_LLM):
- "uipath": Claude a través del LLM Gateway de UiPath (lo que corre en Orchestrator).
  Se activa solo cuando hay sesión (`uipath auth` deja UIPATH_URL y UIPATH_ACCESS_TOKEN).
- "local": Claude Code (`claude -p`) con tu suscripción, para desarrollar sin cuenta de UiPath.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .validaciones import Extraccion

MODELO_UIPATH = os.environ.get("DEMO_MODELO", "anthropic.claude-haiku-4-5-20251001-v1:0")
MODELO_LOCAL = os.environ.get("DEMO_MODELO_LOCAL", "claude-haiku-5-5")

SISTEMA = """Eres un analista de cuentas por pagar en Perú. Recibes el texto de un documento
(puede venir de OCR, con errores o desordenado).

1. Clasifica el documento en tipo_documento:
   - "factura": factura electrónica (serie que empieza con F, por ejemplo F001-00001234, o E001 si la emite una persona natural desde SUNAT).
   - "boleta": boleta de venta (serie que empieza con B).
   - "nota_credito": nota de crédito.
   - "otro": cualquier otra cosa (cotización, guía de remisión, recibo, correo...).
2. Extrae los campos tal como aparecen en el documento:
   - ruc_emisor: el RUC de QUIEN EMITE el documento (no el del cliente/adquiriente), solo dígitos.
   - serie_numero: como aparece, por ejemplo F001-00004521.
   - fecha_emision en formato AAAA-MM-DD.
   - moneda: PEN (soles, S/) o USD (dólares, US$).
   - subtotal (valor de venta / op. gravada, sin IGV), igv y total como números sin separador de miles.
   - orden_compra: el número de orden de compra (OC) si aparece, por ejemplo OC-4500012345.
3. Si un dato no aparece o no se puede leer, usa null. NUNCA lo inventes ni lo calcules:
   copia los números del documento aunque parezcan incorrectos (otra etapa los valida).

Responde solo con el JSON pedido."""


def modo() -> str:
    m = os.environ.get("DEMO_LLM", "").strip().lower()
    if m in ("uipath", "local"):
        return m
    return "uipath" if os.environ.get("UIPATH_URL") and os.environ.get("UIPATH_ACCESS_TOKEN") else "local"


def _json_de_texto(texto: str) -> dict:
    t = texto.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    inicio, fin = t.find("{"), t.rfind("}")
    return json.loads(t[inicio:fin + 1])


async def _por_uipath(documento: str) -> Extraccion:
    from langchain_core.messages import HumanMessage, SystemMessage
    from uipath_langchain.chat import UiPathChatAnthropicBedrock

    llm = UiPathChatAnthropicBedrock(model=MODELO_UIPATH, temperature=0)
    esquema = json.dumps(Extraccion.model_json_schema(), ensure_ascii=False)
    mensajes = [SystemMessage(SISTEMA + "\n\nEsquema JSON de la respuesta:\n" + esquema),
                HumanMessage(documento)]
    ultimo_error = None
    for _ in range(2):  # un reintento si el JSON sale mal
        resp = await llm.ainvoke(mensajes)
        texto = resp.content if isinstance(resp.content, str) else "".join(
            p.get("text", "") for p in resp.content if isinstance(p, dict))
        try:
            return Extraccion.model_validate(_json_de_texto(texto))
        except (ValueError, json.JSONDecodeError) as e:
            ultimo_error = e
            mensajes += [resp, HumanMessage(f"Tu respuesta no es un JSON válido según el esquema ({e}). "
                                            "Responde solo con el JSON.")]
    raise RuntimeError(f"La IA no devolvió un JSON válido: {ultimo_error}")


def _por_claude_local(documento: str) -> Extraccion:
    exe = shutil.which("claude") or str(Path.home() / ".local/bin/claude.exe")
    with tempfile.TemporaryDirectory(prefix="demo_") as tmp:
        sp = Path(tmp) / "sistema.txt"
        sp.write_text(SISTEMA, encoding="utf-8")
        cmd = [exe, "-p", "--output-format", "json", "--system-prompt-file", str(sp),
               "--no-session-persistence", "--strict-mcp-config", "--tools", "",
               "--model", MODELO_LOCAL,
               "--json-schema", json.dumps(Extraccion.model_json_schema(), ensure_ascii=False)]
        proc = subprocess.run(cmd, input=documento, capture_output=True, text=True, encoding="utf-8",
                              timeout=300, cwd=tmp, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Claude Code falló: {(proc.stderr or proc.stdout)[-400:]}") from e
    if out.get("is_error"):
        raise RuntimeError(f"Claude Code: {out.get('result') or out.get('subtype')}")
    datos = out.get("structured_output") or _json_de_texto(out.get("result") or "")
    return Extraccion.model_validate(datos)


async def extraer(documento: str) -> Extraccion:
    if modo() == "uipath":
        return await _por_uipath(documento)
    import asyncio
    return await asyncio.to_thread(_por_claude_local, documento)
