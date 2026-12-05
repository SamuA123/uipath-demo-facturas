"""Bandeja de entrada: trae los PDF de facturas que llegan por correo (Gmail por IMAP).

Credenciales (nunca en el código ni en el repo):
- En Orchestrator: un asset de tipo Credential llamado `gmail-facturas`
  (usuario = la dirección de Gmail, contraseña = una contraseña de aplicación de Google).
- En la laptop, para desarrollar: variables GMAIL_USUARIO y GMAIL_CLAVE_APP en `.env`.

Solo se leen correos NO leídos, con PDF adjunto y con "factura" en el asunto. Al terminar,
cada correo se marca como leído y con la etiqueta "Facturas procesadas".
"""
from __future__ import annotations

import email
import imaplib
import os
from dataclasses import dataclass
from email.header import decode_header, make_header

SERVIDOR = "imap.gmail.com"
ASSET = os.environ.get("DEMO_GMAIL_ASSET", "gmail-facturas")
ETIQUETA = "Facturas procesadas"
BUSQUEDA = 'is:unread has:attachment filename:pdf subject:factura'
MAX_PDF_BYTES = 10 * 1024 * 1024


@dataclass
class Adjunto:
    correo_id: str       # Message-ID: identifica el correo aunque cambie su posición en la bandeja
    uid: bytes
    remitente: str
    asunto: str
    archivo: str
    contenido: bytes


def credenciales() -> tuple[str, str]:
    usuario, clave = os.environ.get("GMAIL_USUARIO"), os.environ.get("GMAIL_CLAVE_APP")
    if usuario and clave:
        return usuario, clave
    from uipath.platform import UiPath

    asset = UiPath().assets.retrieve(ASSET)
    if not (asset and asset.credential_username and asset.credential_password):
        raise RuntimeError(f"Falta el asset de credencial '{ASSET}' en Orchestrator "
                           "(o GMAIL_USUARIO y GMAIL_CLAVE_APP en .env).")
    return asset.credential_username, asset.credential_password


def _texto(valor: str | None) -> str:
    return str(make_header(decode_header(valor))) if valor else ""


def conectar() -> imaplib.IMAP4_SSL:
    usuario, clave = credenciales()
    imap = imaplib.IMAP4_SSL(SERVIDOR)
    imap.login(usuario, clave)
    imap.select("INBOX")
    return imap


def pendientes(imap: imaplib.IMAP4_SSL, maximo: int = 20) -> list[Adjunto]:
    # X-GM-RAW usa la misma búsqueda que la caja de Gmail
    estado, datos = imap.uid("SEARCH", "X-GM-RAW", f'"{BUSQUEDA}"')
    if estado != "OK":
        raise RuntimeError(f"Gmail no aceptó la búsqueda: {datos}")
    adjuntos: list[Adjunto] = []
    for uid in datos[0].split()[:maximo]:
        # BODY.PEEK no marca el correo como leído: eso se hace solo si se procesa bien
        estado, partes = imap.uid("FETCH", uid, "(BODY.PEEK[])")
        if estado != "OK" or not partes or not isinstance(partes[0], tuple):
            continue
        msg = email.message_from_bytes(partes[0][1])
        correo_id = (msg.get("Message-ID") or f"uid-{uid.decode()}").strip()
        for parte in msg.walk():
            nombre = _texto(parte.get_filename())
            if not nombre.lower().endswith(".pdf"):
                continue
            contenido = parte.get_payload(decode=True) or b""
            if 0 < len(contenido) <= MAX_PDF_BYTES:
                adjuntos.append(Adjunto(correo_id, uid, _texto(msg.get("From")), _texto(msg.get("Subject")),
                                        nombre, contenido))
    return adjuntos


def marcar_procesado(imap: imaplib.IMAP4_SSL, uid: bytes) -> None:
    imap.uid("STORE", uid, "+FLAGS", r"(\Seen)")
    imap.uid("STORE", uid, "+X-GM-LABELS", f'("{ETIQUETA}")')
