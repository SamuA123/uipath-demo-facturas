"""Registro de facturas y bitácora (con SQLite en memoria: el mismo SQL que en SQL Server)."""
from pathlib import Path

import pytest

from agente import datos
from agente.pdf import texto_de_pdf

RAIZ = Path(__file__).resolve().parent.parent


@pytest.fixture
def db(monkeypatch):
    monkeypatch.delenv("DEMO_BD_CONEXION", raising=False)
    conexion = datos.conectar()
    yield conexion
    conexion.close()


CAMPOS = dict(ruc_emisor="20512345671", serie_numero="F001-00000900", fecha_emision="2026-11-20",
              moneda="PEN", total=11800.0, orden_compra="OC-4500012345")


def test_registrar_evita_duplicados(db):
    assert datos.registrar_factura(db, CAMPOS, origen="agente") is True
    assert datos.ya_registrada(db, "20512345671", "F001-00000900")
    assert datos.registrar_factura(db, CAMPOS, origen="agente") is False


def test_escalamiento_se_cierra_y_registra(db):
    bid = datos.anotar_bitacora(db, archivo="x.pdf", decision="escalar", motivos=["[revisar] sin OC"],
                                campos=CAMPOS, correo_id="<abc@mail>", tarea_id=123)
    assert [f["tarea_id"] for f in datos.escalados_abiertos(db)] == [123]
    assert datos.ya_procesado(db, "<abc@mail>", "x.pdf")

    campos = datos.campos_de_bitacora(db, bid)
    assert campos["serie_numero"] == "F001-00000900" and campos["total"] == 11800.0
    assert datos.registrar_factura(db, campos, origen="analista")
    datos.cerrar_escalado(db, bid, "aprobar", "OC llegará mañana, aprobado por jefatura")
    assert datos.escalados_abiertos(db) == []


def test_aprobada_y_rechazada_no_quedan_abiertas(db):
    datos.anotar_bitacora(db, archivo="a.pdf", decision="aprobar", motivos=["ok"], campos=CAMPOS)
    datos.anotar_bitacora(db, archivo="b.pdf", decision="rechazar", motivos=["dup"], campos=None)
    assert datos.escalados_abiertos(db) == []


@pytest.mark.skipif(not (RAIZ / "ejemplos/pdf/factura-ok-insumos.pdf").exists(), reason="sin PDF de ejemplo")
def test_lee_texto_del_pdf():
    texto = texto_de_pdf((RAIZ / "ejemplos/pdf/factura-ok-insumos.pdf").read_bytes())
    assert "20512345671" in texto and "OC-4500012345" in texto and "11,800.00" in texto
