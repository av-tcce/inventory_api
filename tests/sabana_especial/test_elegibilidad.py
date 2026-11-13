import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.sabana_especial.elegibilidad import calcular_pesos
from tests.sabana_especial.helpers import cargar_config, cargar_homologacion

CONFIG = cargar_config()
HOMOLOGACION = cargar_homologacion()


def _df_sku(filas):
    columnas = ["Código de barras", "Cantidad", "Referencia", "Talla", "Color", "genero", "tipo_prenda", "destino"]
    return pd.DataFrame(filas, columns=columnas)


def _df_almacenes(filas):
    columnas = ["EQ_COD2", "TIENDAS_II", "PRIORIDAD", "RANK_VTA", "GENERO", "CLIMA", "NOTAS", "GRUPO_TIENDA"]
    return pd.DataFrame(filas, columns=columnas)


def test_upr_estelares_vs_outlets_por_prioridad():
    df_sku = _df_sku([
        ("SKU1", 10, "R1", "M", "AZUL", "HOMBRE", "CAMISETA", "OUTLETS"),
    ])
    df_alm = _df_almacenes([
        ("CO1", "OUTLET A", 1, "10", "ADULTO", "FRIO", "-", "OUTLETS"),
        ("CO2", "OUTLET B", 2, "10", "ADULTO", "FRIO", "-", "OUTLETS"),
    ])
    resultado = calcular_pesos(df_sku, df_alm, CONFIG, HOMOLOGACION)
    pesos = dict(zip(resultado["EQ_COD2"], resultado["UPR"]))
    assert pesos["CO1"] == CONFIG["upr"]["OUTLETS_P1"]
    assert pesos["CO2"] == CONFIG["upr"]["OUTLETS_P2"]


def test_cg_cero_si_genero_no_homologado_para_la_tienda():
    df_sku = _df_sku([("SKU1", 10, "R1", "M", "AZUL", "HOMBRE", "CAMISETA", "ESTELARES")])
    df_alm = _df_almacenes([("CO1", "T1", 2, "10", "KIDS", "FRIO", "-", "ESTELARES")])
    resultado = calcular_pesos(df_sku, df_alm, CONFIG, HOMOLOGACION)
    assert resultado["CG"].iloc[0] == 0
    assert resultado["PESO"].iloc[0] == 0


def test_cg_uno_si_genero_homologado():
    df_sku = _df_sku([("SKU1", 10, "R1", "M", "AZUL", "NIÑO", "CAMISETA", "ESTELARES")])
    df_alm = _df_almacenes([("CO1", "T1", 2, "10", "KIDS", "FRIO", "-", "ESTELARES")])
    resultado = calcular_pesos(df_sku, df_alm, CONFIG, HOMOLOGACION)
    assert resultado["CG"].iloc[0] == 1
    assert resultado["PESO"].iloc[0] == CONFIG["upr"]["ESTELARES"]


def test_rc_cero_para_chaqueta_o_buzo_en_tienda_calido():
    df_sku = _df_sku([
        ("SKU1", 10, "R1", "M", "HOMBRE", "HOMBRE", "CHAQUETA", "ESTELARES"),
        ("SKU2", 10, "R2", "M", "HOMBRE", "HOMBRE", "BUZO", "ESTELARES"),
        ("SKU3", 10, "R3", "M", "HOMBRE", "HOMBRE", "CAMISETA", "ESTELARES"),
    ])
    df_alm = _df_almacenes([("CO1", "T1", 2, "10", "ADULTO", "CALIDO", "-", "ESTELARES")])
    resultado = calcular_pesos(df_sku, df_alm, CONFIG, HOMOLOGACION)
    por_sku = resultado.set_index("Código de barras")["RC"]
    assert por_sku["SKU1"] == 0
    assert por_sku["SKU2"] == 0
    assert por_sku["SKU3"] == 1


def test_rc_uno_para_chaqueta_en_tienda_frio():
    df_sku = _df_sku([("SKU1", 10, "R1", "M", "HOMBRE", "HOMBRE", "CHAQUETA", "ESTELARES")])
    df_alm = _df_almacenes([("CO1", "T1", 2, "10", "ADULTO", "FRIO", "-", "ESTELARES")])
    resultado = calcular_pesos(df_sku, df_alm, CONFIG, HOMOLOGACION)
    assert resultado["RC"].iloc[0] == 1


def test_rn_restringe_solo_en_tienda_mixta_y_segmento_distinto_de_kids():
    df_sku = _df_sku([
        ("SKU1", 10, "R1", "M", "HOMBRE", "HOMBRE", "PIJAMA", "ESTELARES"),  # ADULTO, no mencionado
        ("SKU2", 10, "R2", "M", "NIÑO", "NIÑO", "PIJAMA", "ESTELARES"),  # KIDS, nunca restringido
    ])
    # tienda mixta (KIDS-ADULTO) con nota que solo permite CONJUNTO
    df_alm = _df_almacenes([("CO1", "T1", 2, "10", "KIDS-ADULTO", "FRIO", "CONJUNTO", "ESTELARES")])
    resultado = calcular_pesos(df_sku, df_alm, CONFIG, HOMOLOGACION)
    por_sku = resultado.set_index("Código de barras")["RN"]
    assert por_sku["SKU1"] == 0  # PIJAMA no está en la nota -> restringido
    assert por_sku["SKU2"] == 1  # KIDS nunca se restringe por notas


def test_rn_uno_en_tienda_no_mixta_aunque_la_nota_sea_restrictiva():
    df_sku = _df_sku([("SKU1", 10, "R1", "M", "HOMBRE", "HOMBRE", "PIJAMA", "ESTELARES")])
    df_alm = _df_almacenes([("CO1", "T1", 2, "10", "ADULTO", "FRIO", "CONJUNTO", "ESTELARES")])  # no mixta
    resultado = calcular_pesos(df_sku, df_alm, CONFIG, HOMOLOGACION)
    assert resultado["RN"].iloc[0] == 1
