import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.distribucion_producto_service import _aplicar_tolerancia_curva_tallas


def _fila(referencia, talla, autorizado, tipo_prenda="PIJAMA", genero="NINO"):
    return {"Referencia": referencia, "TIPO_DE_PRENDA": tipo_prenda, "GENERO": genero, "Talla": talla, "Autorizado": autorizado}


def test_referencia_con_1_de_4_tallas_de_la_categoria_se_excluye_con_tolerancia_1():
    # La categoría PIJAMA/NINO trae 4 tallas en todo el universo (2,4,6,8), aportadas por otras
    # referencias; "REF1" solo tiene 1 de esas 4 en bodega -> le faltan 3, supera tolerancia=1.
    df = pd.DataFrame([
        _fila("REF1", "2", 5),
        _fila("REF2", "2", 3), _fila("REF2", "4", 3), _fila("REF2", "6", 3), _fila("REF2", "8", 3),
    ])
    df_resultado, df_incompleta, recorte = _aplicar_tolerancia_curva_tallas(df, tolerancia_tallas_faltantes=1)

    assert recorte == 5
    assert set(df_incompleta["Referencia"]) == {"REF1"}
    assert df_resultado.loc[df_resultado["Referencia"] == "REF1", "Autorizado"].sum() == 0
    assert df_resultado.loc[df_resultado["Referencia"] == "REF2", "Autorizado"].sum() == 12


def test_categoria_con_una_sola_talla_no_se_excluye_por_curva_corta():
    # Si TODA la categoría (todas las referencias de ese Tipo de Prenda + Género) solo trae 1
    # talla en bodega, la curva real de esa categoría es de 1 talla: no debe excluirse.
    df = pd.DataFrame([
        _fila("REF1", "U", 5, tipo_prenda="GORRA", genero="UNISEX"),
        _fila("REF2", "U", 3, tipo_prenda="GORRA", genero="UNISEX"),
    ])
    df_resultado, df_incompleta, recorte = _aplicar_tolerancia_curva_tallas(df, tolerancia_tallas_faltantes=1)

    assert recorte == 0
    assert df_incompleta.empty
    assert df_resultado["Autorizado"].tolist() == [5, 3]


def test_referencia_con_3_de_4_tallas_pasa_con_tolerancia_1():
    df = pd.DataFrame([
        _fila("REF1", "2", 5), _fila("REF1", "4", 5), _fila("REF1", "6", 5),
        _fila("REF2", "2", 3), _fila("REF2", "4", 3), _fila("REF2", "6", 3), _fila("REF2", "8", 3),
    ])
    df_resultado, df_incompleta, recorte = _aplicar_tolerancia_curva_tallas(df, tolerancia_tallas_faltantes=1)

    assert recorte == 0
    assert df_incompleta.empty
    assert df_resultado.loc[df_resultado["Referencia"] == "REF1", "Autorizado"].sum() == 15


def test_talla_recortada_a_0_por_un_tope_anterior_cuenta_como_faltante():
    # El tope por SKU u otro recorte anterior puede dejar Autorizado=0 en una talla que sí
    # aparece en bodega; eso también debe contar como "faltante" frente a la curva.
    df = pd.DataFrame([
        _fila("REF1", "2", 5), _fila("REF1", "4", 0), _fila("REF1", "6", 0), _fila("REF1", "8", 0),
        _fila("REF2", "2", 3), _fila("REF2", "4", 3), _fila("REF2", "6", 3), _fila("REF2", "8", 3),
    ])
    df_resultado, df_incompleta, recorte = _aplicar_tolerancia_curva_tallas(df, tolerancia_tallas_faltantes=1)

    assert recorte == 5
    assert set(df_incompleta["Referencia"]) == {"REF1"}


def test_tolerancia_none_no_excluye_nada():
    df = pd.DataFrame([_fila("REF1", "2", 5)])
    df_resultado, df_incompleta, recorte = _aplicar_tolerancia_curva_tallas(df, tolerancia_tallas_faltantes=None)

    assert recorte == 0
    assert df_incompleta.empty
    assert df_resultado.loc[0, "Autorizado"] == 5
