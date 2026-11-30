import io
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.distribucion_producto_service import leer_inventario_bodega, leer_sabana_anterior


def _xlsx_bytes(df: pd.DataFrame, sheet_name: str) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="xlsxwriter") as writer:
        df.to_excel(writer, sheet_name=sheet_name, index=False)
    buf.seek(0)
    return buf.read()


def test_inventario_bodega_usa_primera_hoja_si_no_se_llama_sheet1():
    df = pd.DataFrame([
        {"Referencia": "REF1", "Desc. detalle ext. 1": "NEGRO", "Desc. detalle ext. 2": "M", "Cant. disponible": 10},
    ])
    contenido = _xlsx_bytes(df, "Hoja1")
    resultado = leer_inventario_bodega(contenido)
    assert resultado["resumen"]["unidades_disponibles"] == 10


def test_sabana_anterior_usa_primera_hoja_si_no_se_llama_distribucion():
    df = pd.DataFrame([{"Referencia": "REF1", "Talla": "M", "Color": "NEGRO", "Unidades": 3}])
    contenido = _xlsx_bytes(df, "Hoja1")
    skus = leer_sabana_anterior(contenido)
    assert skus == {("REF1", "M", "NEGRO")}
