"""Acceso a las tablas de cuentas por pagar (simulan el ERP). Todos los datos son ficticios.

Dos motores, según la variable DEMO_BD_CONEXION:
- vacía: SQLite en memoria, cargada en cada ejecución. La usan las pruebas, los evals y el
  robot serverless de la nube, que no puede ver una base local.
- con una cadena ODBC: SQL Server (base `facturas_demo`, se crea con sql/crear_facturas_demo.sql).
  Ejemplo: DRIVER={ODBC Driver 18 for SQL Server};SERVER=.\\SQLEXPRESS;DATABASE=facturas_demo;
           Trusted_Connection=yes;TrustServerCertificate=yes

Las dos usan el mismo SQL con parámetros `?`, así que las consultas son idénticas.
"""
from __future__ import annotations

import os
import sqlite3
from typing import Any

PROVEEDORES = [
    # ruc, razón social, activo
    ("20512345671", "Insumos Andinos S.A.C.", 1),
    ("20601234565", "Empaques del Pacífico S.A.", 1),
    ("20498765433", "Transportes Rímac E.I.R.L.", 1),
    ("10456789019", "Pérez Quispe Rosa María", 1),       # persona natural (RUC 10 = DNI)
    ("20387654322", "Química Industrial Lima S.A.", 0),   # proveedor bloqueado
]

ORDENES_COMPRA = [
    # número, ruc del proveedor, moneda, monto total, estado
    ("OC-4500012345", "20512345671", "PEN", 11800.00, "abierta"),
    ("OC-4500012346", "20601234565", "PEN", 5310.00, "abierta"),
    ("OC-4500012347", "20498765433", "USD", 2360.00, "abierta"),
    ("OC-4500012348", "10456789019", "PEN", 1180.00, "abierta"),
    ("OC-4500012349", "20512345671", "PEN", 3540.00, "cerrada"),
]

FACTURAS_REGISTRADAS = [
    # ruc, serie-número (ya contabilizadas: sirven para detectar duplicados)
    ("20601234565", "F001-00004521"),
]

_ESQUEMA_SQLITE = """
    CREATE TABLE proveedores (ruc TEXT PRIMARY KEY, razon_social TEXT NOT NULL, activo INTEGER NOT NULL);
    CREATE TABLE ordenes_compra (numero TEXT PRIMARY KEY, ruc TEXT NOT NULL, moneda TEXT NOT NULL,
                                 monto REAL NOT NULL, estado TEXT NOT NULL);
    CREATE TABLE facturas_registradas (ruc TEXT NOT NULL, serie_numero TEXT NOT NULL, fecha_emision TEXT,
                                       moneda TEXT, total REAL, orden_compra TEXT,
                                       origen TEXT NOT NULL DEFAULT 'carga inicial',
                                       registrada_en TEXT DEFAULT CURRENT_TIMESTAMP,
                                       PRIMARY KEY (ruc, serie_numero));
    CREATE TABLE bitacora (id INTEGER PRIMARY KEY AUTOINCREMENT, procesado_en TEXT DEFAULT CURRENT_TIMESTAMP,
                           archivo TEXT NOT NULL, correo_id TEXT, ruc TEXT, serie_numero TEXT, total REAL,
                           decision TEXT NOT NULL, motivos TEXT, tarea_id INTEGER, decision_humana TEXT,
                           comentario TEXT, cerrado_en TEXT);
"""


def motor() -> str:
    return "sqlserver" if os.environ.get("DEMO_BD_CONEXION", "").strip() else "sqlite"


def conectar():
    cadena = os.environ.get("DEMO_BD_CONEXION", "").strip()
    if cadena:
        import pyodbc
        return pyodbc.connect(cadena, autocommit=False, timeout=10)
    db = sqlite3.connect(":memory:")
    db.executescript(_ESQUEMA_SQLITE)
    db.executemany("INSERT INTO proveedores VALUES (?, ?, ?)", PROVEEDORES)
    db.executemany("INSERT INTO ordenes_compra VALUES (?, ?, ?, ?, ?)", ORDENES_COMPRA)
    db.executemany("INSERT INTO facturas_registradas (ruc, serie_numero) VALUES (?, ?)", FACTURAS_REGISTRADAS)
    return db


def _uno(db, sql: str, params: tuple, campos: tuple[str, ...]) -> dict | None:
    fila = db.cursor().execute(sql, params).fetchone()
    return dict(zip(campos, fila)) if fila else None


def proveedor(db, ruc: str) -> dict | None:
    return _uno(db, "SELECT ruc, razon_social, activo FROM proveedores WHERE ruc = ?", (ruc,),
                ("ruc", "razon_social", "activo"))


def orden_compra(db, numero: str) -> dict | None:
    oc = _uno(db, "SELECT numero, ruc, moneda, monto, estado FROM ordenes_compra WHERE numero = ?", (numero,),
              ("numero", "ruc", "moneda", "monto", "estado"))
    if oc:
        oc["monto"] = float(oc["monto"])  # SQL Server devuelve Decimal
    return oc


def ya_registrada(db, ruc: str, serie_numero: str) -> bool:
    return db.cursor().execute("SELECT 1 FROM facturas_registradas WHERE ruc = ? AND serie_numero = ?",
                               (ruc, serie_numero)).fetchone() is not None


def registrar_factura(db, campos: dict[str, Any], origen: str) -> bool:
    """Contabiliza la factura (la deja lista para pago). False si ya estaba registrada."""
    if ya_registrada(db, campos["ruc_emisor"], campos["serie_numero"]):
        return False
    db.cursor().execute(
        "INSERT INTO facturas_registradas (ruc, serie_numero, fecha_emision, moneda, total, orden_compra, origen) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (campos["ruc_emisor"], campos["serie_numero"], campos.get("fecha_emision"), campos.get("moneda"),
         campos.get("total"), campos.get("orden_compra"), origen))
    db.commit()
    return True


def anotar_bitacora(db, *, archivo: str, decision: str, motivos: list[str], campos: dict | None,
                    correo_id: str | None = None, tarea_id: int | None = None) -> int:
    campos = campos or {}
    cur = db.cursor()
    cur.execute(
        "INSERT INTO bitacora (archivo, correo_id, ruc, serie_numero, total, decision, motivos, tarea_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (archivo, correo_id, campos.get("ruc_emisor"), campos.get("serie_numero"), campos.get("total"),
         decision, "\n".join(motivos), tarea_id))
    nuevo = cur.execute("SELECT MAX(id) FROM bitacora").fetchone()[0]
    db.commit()
    return int(nuevo)


def ya_procesado(db, correo_id: str, archivo: str) -> bool:
    """Evita procesar dos veces el mismo adjunto si el correo se vuelve a leer."""
    return db.cursor().execute("SELECT 1 FROM bitacora WHERE correo_id = ? AND archivo = ?",
                               (correo_id, archivo)).fetchone() is not None


def escalados_abiertos(db) -> list[dict]:
    filas = db.cursor().execute(
        "SELECT id, tarea_id, archivo, ruc, serie_numero FROM bitacora "
        "WHERE decision = 'escalar' AND tarea_id IS NOT NULL AND cerrado_en IS NULL").fetchall()
    return [dict(zip(("id", "tarea_id", "archivo", "ruc", "serie_numero"), f)) for f in filas]


def cerrar_escalado(db, bitacora_id: int, decision_humana: str, comentario: str) -> None:
    db.cursor().execute(
        "UPDATE bitacora SET decision_humana = ?, comentario = ?, cerrado_en = CURRENT_TIMESTAMP WHERE id = ?",
        (decision_humana, comentario, bitacora_id))
    db.commit()


def campos_de_bitacora(db, bitacora_id: int) -> dict:
    """Lo mínimo para registrar una factura que aprobó el analista."""
    f = _uno(db, "SELECT ruc, serie_numero, total FROM bitacora WHERE id = ?", (bitacora_id,),
             ("ruc_emisor", "serie_numero", "total"))
    if f and f["total"] is not None:
        f["total"] = float(f["total"])
    return f or {}
