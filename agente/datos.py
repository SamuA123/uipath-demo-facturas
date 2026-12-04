"""Maestro de proveedores y órdenes de compra (simula las tablas del ERP).

Se carga en una base SQLite en memoria en cada ejecución, así el agente funciona igual
en la laptop y en un robot de Orchestrator. En producción estas consultas irían contra
SAP o SQL Server por Integration Service o una API.
Todos los datos son ficticios.
"""
from __future__ import annotations

import sqlite3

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


def conectar() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE proveedores (ruc TEXT PRIMARY KEY, razon_social TEXT NOT NULL, activo INTEGER NOT NULL);
        CREATE TABLE ordenes_compra (numero TEXT PRIMARY KEY, ruc TEXT NOT NULL, moneda TEXT NOT NULL,
                                     monto REAL NOT NULL, estado TEXT NOT NULL);
        CREATE TABLE facturas_registradas (ruc TEXT NOT NULL, serie_numero TEXT NOT NULL,
                                           PRIMARY KEY (ruc, serie_numero));
    """)
    db.executemany("INSERT INTO proveedores VALUES (?, ?, ?)", PROVEEDORES)
    db.executemany("INSERT INTO ordenes_compra VALUES (?, ?, ?, ?, ?)", ORDENES_COMPRA)
    db.executemany("INSERT INTO facturas_registradas VALUES (?, ?)", FACTURAS_REGISTRADAS)
    return db


def proveedor(db: sqlite3.Connection, ruc: str) -> dict | None:
    fila = db.execute("SELECT ruc, razon_social, activo FROM proveedores WHERE ruc = ?", (ruc,)).fetchone()
    return dict(zip(("ruc", "razon_social", "activo"), fila)) if fila else None


def orden_compra(db: sqlite3.Connection, numero: str) -> dict | None:
    fila = db.execute("SELECT numero, ruc, moneda, monto, estado FROM ordenes_compra WHERE numero = ?",
                      (numero,)).fetchone()
    return dict(zip(("numero", "ruc", "moneda", "monto", "estado"), fila)) if fila else None


def ya_registrada(db: sqlite3.Connection, ruc: str, serie_numero: str) -> bool:
    return db.execute("SELECT 1 FROM facturas_registradas WHERE ruc = ? AND serie_numero = ?",
                      (ruc, serie_numero)).fetchone() is not None
