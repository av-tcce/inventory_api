import io
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.distribucion_producto_service import calcular_distribucion_producto
from services.pt100_maestra_service import limpiar_cache


def _xlsx_bytes(df: pd.DataFrame, sheet_name: str) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="xlsxwriter") as writer:
        df.to_excel(writer, sheet_name=sheet_name, index=False)
    buf.seek(0)
    return buf.read()


def _inventario_xlsx() -> bytes:
    df = pd.DataFrame([
        {"Referencia": "REF1", "Desc. detalle ext. 1": "NEGRO", "Desc. detalle ext. 2": "M", "Cant. disponible": 10, "Cant. comprometida": 0},
        {"Referencia": "REF2", "Desc. detalle ext. 1": "AZUL", "Desc. detalle ext. 2": "M", "Cant. disponible": 20, "Cant. comprometida": 0},
    ])
    return _xlsx_bytes(df, "Sheet1")


def _maestra_xlsx() -> bytes:
    df = pd.DataFrame([
        {"REF": "REF1", "MARCA": "MIC", "GENERO": "NINO", "TIPO DE PRENDA": "CAMISA", "CLASIF PCCION": "P1", "CLASI ESTELARES": "E1", "SABANA OUTLET": "SI", "OBS": "OK"},
        {"REF": "REF2", "MARCA": "MIC", "GENERO": "NINO", "TIPO DE PRENDA": "CAMISA", "CLASIF PCCION": "P1", "CLASI ESTELARES": "E1", "SABANA OUTLET": "NO", "OBS": "REVISAR"},
    ])
    return _xlsx_bytes(df, "Maestra")


def test_sabana_outlet_y_obs_llegan_a_la_hoja_distribucion():
    limpiar_cache()
    resultado = calcular_distribucion_producto(
        inventario_content=_inventario_xlsx(),
        maestra_content=_maestra_xlsx(),
        maestra_filename="maestra.xlsx",
    )
    df_salida = pd.read_excel(resultado["output"], sheet_name="Distribucion")
    assert set(df_salida["Sabana Outlet"]) == {"SI", "NO"}
    assert set(df_salida["OBS"]) == {"OK", "REVISAR"}


def test_filtro_sabana_outlet_excluye_referencias_no_seleccionadas():
    limpiar_cache()
    resultado = calcular_distribucion_producto(
        inventario_content=_inventario_xlsx(),
        maestra_content=_maestra_xlsx(),
        maestra_filename="maestra.xlsx",
        sabana_outlet_seleccionados=["SI"],
    )
    assert resultado["resumen"]["excluidas_filtro"] == 20  # REF2 (SABANA OUTLET = NO) queda fuera
    df_salida = pd.read_excel(resultado["output"], sheet_name="Distribucion")
    assert set(df_salida["Referencia"].astype(str)) == {"REF1"}


def test_filtro_obs_excluye_referencias_no_seleccionadas():
    limpiar_cache()
    resultado = calcular_distribucion_producto(
        inventario_content=_inventario_xlsx(),
        maestra_content=_maestra_xlsx(),
        maestra_filename="maestra.xlsx",
        obs_seleccionados=["REVISAR"],
    )
    assert resultado["resumen"]["excluidas_filtro"] == 10  # REF1 (OBS = OK) queda fuera
    df_salida = pd.read_excel(resultado["output"], sheet_name="Distribucion")
    assert set(df_salida["Referencia"].astype(str)) == {"REF2"}
