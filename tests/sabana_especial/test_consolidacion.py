import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.sabana_especial.consolidacion import calcular_segmento, consolidar_fuente_a


def _df_a(filas):
    columnas = ["Código de barras", "Descripción", "Cantidad", "Referencia", "Talla", "Color", "Contenedor"]
    return pd.DataFrame(filas, columns=columnas)


def test_consolidar_suma_cantidad_por_codigo_de_barras_en_varios_contenedores():
    df = _df_a([
        ("SKU1", "Camiseta", 5, "R1", "M", "AZUL", "C1"),
        ("SKU1", "Camiseta", 3, "R1", "M", "AZUL", "C2"),
    ])
    resultado = consolidar_fuente_a(df)
    df_sku = resultado["df_sku"]
    assert len(df_sku) == 1
    assert df_sku["Cantidad"].iloc[0] == 8
    assert df_sku["n_contenedores"].iloc[0] == 2
    assert sorted(df_sku["contenedores"].iloc[0]) == ["C1", "C2"]
    assert resultado["alertas"] == []


def test_consolidar_reporta_sku_con_atributos_distintos():
    df = _df_a([
        ("SKU1", "Camiseta", 5, "R1", "M", "AZUL", "C1"),
        ("SKU1", "Camiseta Roja", 3, "R1", "M", "ROJO", "C2"),  # mismo SKU, color distinto
    ])
    resultado = consolidar_fuente_a(df)
    assert len(resultado["alertas"]) == 1
    assert resultado["alertas"][0]["codigo_de_barras"] == "SKU1"


def test_calcular_segmento():
    assert calcular_segmento("BEBE NIÑO") == "BEBE"
    assert calcular_segmento("BEBE NIÑA") == "BEBE"
    assert calcular_segmento("CAMINADOR NIÑO") == "CAMINADOR"
    assert calcular_segmento("CAMINADOR NIÑA") == "CAMINADOR"
    assert calcular_segmento("NIÑO") == "KIDS"
    assert calcular_segmento("NIÑA") == "KIDS"
    assert calcular_segmento("HOMBRE") == "ADULTO"
    assert calcular_segmento("MUJER") == "ADULTO"
    assert calcular_segmento("") == "SIN SEGMENTO"
    assert calcular_segmento("UNISEX") == "SIN SEGMENTO"
