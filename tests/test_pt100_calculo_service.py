import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.pt100_calculo_service import reparto_sobrante_proporcional


def _df_base(filas):
    columnas = ["ID", "GENERO", "TIPO_DE_PRENDA", "RANK_VTA", "UNIDADES", "Referencia", "Talla",
                "Color", "Disponible2", "SabanaFinal", "CupoGenero", "SABANA"]
    return pd.DataFrame(filas, columns=columnas)


def test_reparte_proporcional_a_la_venta_de_la_tienda_en_la_categoria():
    df = _df_base([
        ("T1", "MUJER", "CAMISA", 1, 30, "R1", "M", "AZ", 10, 0, 1000, 1000),
        ("T2", "MUJER", "CAMISA", 2, 10, "R1", "M", "AZ", 10, 0, 1000, 1000),
    ])
    resultado = reparto_sobrante_proporcional(df)
    df_out = resultado["df"]
    assert df_out["SabanaSobrante"].sum() == 10
    fila_t1 = df_out[df_out["ID"] == "T1"].iloc[0]["SabanaSobrante"]
    fila_t2 = df_out[df_out["ID"] == "T2"].iloc[0]["SabanaSobrante"]
    assert fila_t1 > fila_t2  # T1 vende 3x más que T2 en esa categoría
    assert resultado["no_distribuido"] == []


def test_sin_venta_usa_rank_vta_como_peso():
    df = _df_base([
        ("T1", "MUJER", "CAMISA", 1, 0, "R1", "M", "AZ", 6, 0, 1000, 1000),
        ("T2", "MUJER", "CAMISA", 3, 0, "R1", "M", "AZ", 6, 0, 1000, 1000),
    ])
    resultado = reparto_sobrante_proporcional(df)
    df_out = resultado["df"]
    fila_t1 = df_out[df_out["ID"] == "T1"].iloc[0]["SabanaSobrante"]
    fila_t2 = df_out[df_out["ID"] == "T2"].iloc[0]["SabanaSobrante"]
    assert fila_t1 >= fila_t2  # mejor RANK_VTA (menor número) pesa más
    assert df_out["SabanaSobrante"].sum() == 6


def test_respeta_cupo_de_genero_restante_y_redistribuye_el_excedente():
    df = _df_base([
        # Otra SKU en T1 que ya consumió casi todo su cupo de género (CupoGenero=100 -> 95
        # gastados en la Pasada 1, solo quedan 5 de espacio para el resto de SKUs de T1/MUJER).
        ("T1", "MUJER", "CAMISA", 1, 0, "R_OTRA", "M", "NG", 95, 95, 100, 1000),
        ("T1", "MUJER", "CAMISA", 1, 50, "R1", "M", "AZ", 20, 0, 100, 1000),
        ("T2", "MUJER", "CAMISA", 2, 50, "R1", "M", "AZ", 20, 0, 1000, 1000),
    ])
    resultado = reparto_sobrante_proporcional(df)
    df_out = resultado["df"]
    fila_t1 = df_out[(df_out["ID"] == "T1") & (df_out["Referencia"] == "R1")].iloc[0]["SabanaSobrante"]
    fila_t2 = df_out[(df_out["ID"] == "T2") & (df_out["Referencia"] == "R1")].iloc[0]["SabanaSobrante"]
    assert fila_t1 <= 5  # no puede superar su cupo de género restante
    assert fila_t1 + fila_t2 == 20  # el sobrante completo de R1 se coloca (T2 tiene espacio de sobra)


def test_respeta_tope_de_concentracion_por_sku():
    df = _df_base([
        ("T1", "MUJER", "CAMISA", 1, 100, "R1", "M", "AZ", 50, 10, 1000, 1000),
    ])
    resultado = reparto_sobrante_proporcional(df, tope_concentracion_sku=30)
    df_out = resultado["df"]
    # Disponible total 50, ya tiene 10 de la Pasada 1 (sobrante real = 40); el tope de
    # concentración (30) solo deja espacio para 20 más allá de esos 10 ya asignados.
    assert df_out["SabanaSobrante"].iloc[0] == 20
    assert resultado["no_distribuido"] == [{
        "Referencia": "R1", "Talla": "M", "Color": "AZ", "unidades": 20, "motivo": "Sobrante por tope",
    }]


def test_sin_tienda_elegible_queda_en_no_distribuido():
    df = _df_base([
        # Otra SKU en T1 que agota su cupo de género y el techo de la tienda.
        ("T1", "MUJER", "CAMISA", 1, 0, "R_OTRA", "M", "NG", 1000, 1000, 1000, 1000),
        ("T1", "MUJER", "CAMISA", 1, 10, "R1", "M", "AZ", 5, 0, 1000, 1000),
    ])
    resultado = reparto_sobrante_proporcional(df)
    fila_r1 = resultado["df"][resultado["df"]["Referencia"] == "R1"].iloc[0]
    assert fila_r1["SabanaSobrante"] == 0
    assert resultado["no_distribuido"] == [{
        "Referencia": "R1", "Talla": "M", "Color": "AZ", "unidades": 5, "motivo": "Sin tienda elegible",
    }]


def test_sin_sobrante_no_hace_nada():
    df = _df_base([
        ("T1", "MUJER", "CAMISA", 1, 10, "R1", "M", "AZ", 0, 10, 1000, 1000),
    ])
    resultado = reparto_sobrante_proporcional(df)
    assert resultado["df"]["SabanaSobrante"].iloc[0] == 0
    assert resultado["no_distribuido"] == []


def test_la_suma_entera_siempre_cuadra_con_el_sobrante():
    # Pesos que generan residuos no triviales (33.33/33.33/33.33) para forzar el redondeo.
    df = _df_base([
        ("T1", "MUJER", "CAMISA", 1, 10, "R1", "M", "AZ", 10, 0, 1000, 1000),
        ("T2", "MUJER", "CAMISA", 2, 10, "R1", "M", "AZ", 10, 0, 1000, 1000),
        ("T3", "MUJER", "CAMISA", 3, 10, "R1", "M", "AZ", 10, 0, 1000, 1000),
    ])
    resultado = reparto_sobrante_proporcional(df)
    assert resultado["df"]["SabanaSobrante"].sum() == 10
