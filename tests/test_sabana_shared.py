import io
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.sabana_shared import (
    normalizar_texto_series,
    aplicar_compatibilidad_genero,
    calcular_cupo_genero,
    asignar_sabana_por_cascada,
    resolver_nombre_hoja,
)


def _xlsx_bytes(nombres_hoja: list[str]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for nombre in nombres_hoja:
            pd.DataFrame({"A": [1]}).to_excel(writer, sheet_name=nombre, index=False)
    buf.seek(0)
    return buf.read()


def test_resolver_nombre_hoja_devuelve_el_mismo_si_existe():
    contenido = _xlsx_bytes(["Portafolio", "Otra"])
    assert resolver_nombre_hoja(contenido, "Portafolio") == "Portafolio"


def test_resolver_nombre_hoja_usa_la_primera_si_no_existe():
    contenido = _xlsx_bytes(["Hoja1", "Hoja2"])
    assert resolver_nombre_hoja(contenido, "Portafolio") == "Hoja1"


def test_resolver_nombre_hoja_con_engine_calamine():
    contenido = _xlsx_bytes(["Hoja1"])
    assert resolver_nombre_hoja(contenido, "Portafolio", engine="calamine") == "Hoja1"


def test_resolver_nombre_hoja_contenido_invalido_devuelve_el_pedido():
    assert resolver_nombre_hoja(b"no es un excel valido", "Portafolio") == "Portafolio"


def test_normalizar_texto_series():
    serie = pd.Series([" mujer ", "Hombre"])
    resultado = normalizar_texto_series(serie)
    assert list(resultado) == ["MUJER", "HOMBRE"]


def test_aplicar_compatibilidad_genero_manual_filtra_por_lista():
    df = pd.DataFrame({
        "GENERO": ["MUJER", "HOMBRE", "NIÑA"],
        "GENERO_TIENDA": ["X", "X", "X"],
    })
    resultado = aplicar_compatibilidad_genero(df, generos_manual=["mujer", "niña"])
    assert sorted(resultado["GENERO"]) == ["MUJER", "NIÑA"]
    assert "GENERO_FILTRO" not in resultado.columns


def test_aplicar_compatibilidad_genero_manual_rechaza_genero_invalido():
    df = pd.DataFrame({"GENERO": ["MUJER"], "GENERO_TIENDA": ["X"]})
    with pytest.raises(ValueError, match="no reconocidos"):
        aplicar_compatibilidad_genero(df, generos_manual=["MARCIANO"])


def test_aplicar_compatibilidad_genero_matriz_automatica():
    df = pd.DataFrame({
        "GENERO": ["MUJER", "HOMBRE", "NIÑA"],
        "GENERO_TIENDA": ["MIXTA", "MIXTA", "MIXTA"],
    })
    df_matriz = pd.DataFrame([{
        "GENERO_TIENDA": "MIXTA", "MUJER": 1, "HOMBRE": 0, "NIÑA": 1,
    }])
    resultado = aplicar_compatibilidad_genero(df, df_matriz=df_matriz)
    assert sorted(resultado["GENERO"]) == ["MUJER", "NIÑA"]


def test_aplicar_compatibilidad_genero_matriz_tolera_genero_sin_tilde():
    # PT100 normaliza el GENERO de la Maestra de Descuentos quitando tildes ("CAMINADOR NINO"),
    # mientras que la matriz de segmentación de Outlet tiene sus columnas con tilde
    # ("CAMINADOR NIÑO"): deben seguir cruzando igual, sin KeyError.
    df = pd.DataFrame({
        "GENERO": ["CAMINADOR NINO", "NINA"],
        "GENERO_TIENDA": ["MIXTA", "MIXTA"],
    })
    df_matriz = pd.DataFrame([{
        "GENERO_TIENDA": "MIXTA", "CAMINADOR NIÑO": 1, "NIÑA": 0,
    }])
    resultado = aplicar_compatibilidad_genero(df, df_matriz=df_matriz)
    assert sorted(resultado["GENERO"]) == ["CAMINADOR NINO"]


def test_aplicar_compatibilidad_genero_matriz_genero_no_reconocido_queda_en_cero():
    df = pd.DataFrame({
        "GENERO": ["MARCIANO"],
        "GENERO_TIENDA": ["MIXTA"],
    })
    df_matriz = pd.DataFrame([{"GENERO_TIENDA": "MIXTA", "MUJER": 1}])
    resultado = aplicar_compatibilidad_genero(df, df_matriz=df_matriz)
    assert resultado.empty


def test_calcular_cupo_genero_reparto_equitativo_por_defecto():
    df = pd.DataFrame({
        "ID": ["T1", "T1", "T2"],
        "GENERO": ["MUJER", "HOMBRE", "MUJER"],
        "SABANA": [100, 100, 50],
    })
    resultado = calcular_cupo_genero(df)
    # T1 tiene 2 géneros -> 50% cada uno; T2 tiene 1 género -> 100%
    assert resultado.loc[resultado["GENERO"] == "MUJER", "CupoGenero"].tolist() == [50.0, 50.0]
    assert resultado.loc[resultado["GENERO"] == "HOMBRE", "CupoGenero"].tolist() == [50.0]


def test_calcular_cupo_genero_reparto_manual_override():
    df = pd.DataFrame({
        "ID": ["T1", "T1", "T1"],
        "GENERO": ["MUJER", "HOMBRE", "NIÑA"],
        "SABANA": [90, 90, 90],
    })
    resultado = calcular_cupo_genero(df, reparto_genero_manual=[
        {"id": "T1", "genero": "MUJER", "porcentaje": 60},
    ])
    cupo_por_genero = resultado.set_index("GENERO")["CupoGenero"].to_dict()
    assert cupo_por_genero["MUJER"] == pytest.approx(54.0)  # 60% de 90
    # el 40% restante se reparte equitativamente entre HOMBRE y NIÑA
    assert cupo_por_genero["HOMBRE"] == pytest.approx(18.0)
    assert cupo_por_genero["NIÑA"] == pytest.approx(18.0)


def test_calcular_cupo_genero_reparto_manual_rechaza_suma_mayor_a_100():
    df = pd.DataFrame({"ID": ["T1", "T1"], "GENERO": ["MUJER", "HOMBRE"], "SABANA": [90, 90]})
    with pytest.raises(ValueError, match="supera el 100%"):
        calcular_cupo_genero(df, reparto_genero_manual=[
            {"id": "T1", "genero": "MUJER", "porcentaje": 70},
            {"id": "T1", "genero": "HOMBRE", "porcentaje": 60},
        ])


def _df_cascada_base():
    return pd.DataFrame({
        "ID": ["T1", "T1", "T2", "T2"],
        "GENERO": ["MUJER", "MUJER", "MUJER", "MUJER"],
        "TIPO_DE_PRENDA": ["CAMISA", "CAMISA", "CAMISA", "CAMISA"],
        "Talla": ["M", "L", "M", "L"],
        "Referencia": ["R1", "R1", "R1", "R1"],
        "Color": ["AZ", "AZ", "AZ", "AZ"],
        "Disponible": [10, 10, 10, 10],
        "NECESIDAD": [8.0, 8.0, 8.0, 8.0],
        "UNIDADES": [5, 5, 0, 0],
        "Colchon": [5, 5, 5, 5],
        "Requerido": [8.0, 8.0, 8.0, 8.0],
        "PesoVenta": [1.0, 1.0, 0.0, 0.0],
        "CupoGenero": [100, 100, 100, 100],
        "SABANA": [100, 100, 100, 100],
    })


def test_asignar_sabana_por_cascada_no_supera_el_disponible():
    df = _df_cascada_base()
    # T1 y T2 compiten por el mismo SKU (Referencia/Talla/Color=R1/M/AZ no coincide entre sí
    # porque difieren en Talla M vs L, así que cada fila es su propio grupo de disponible).
    resultado = asignar_sabana_por_cascada(df, grupo_bucket=["ID", "GENERO", "TIPO_DE_PRENDA", "Talla"])
    assert (resultado["SabanaFinal"] <= resultado["Disponible2"]).all()
    assert (resultado["SabanaFinal"] >= 0).all()


def test_asignar_sabana_por_cascada_respeta_tope_concentracion_sku():
    df = pd.DataFrame({
        "ID": ["T1"],
        "GENERO": ["MUJER"],
        "TIPO_DE_PRENDA": ["CAMISA"],
        "Talla": ["M"],
        "Referencia": ["R1"],
        "Color": ["AZ"],
        "Disponible": [500],
        "NECESIDAD": [500.0],
        "UNIDADES": [0],
        "Colchon": [500],
        "Requerido": [500.0],
        "PesoVenta": [0.0],
        "CupoGenero": [500],
        "SABANA": [500],
    })
    resultado = asignar_sabana_por_cascada(
        df, grupo_bucket=["ID", "GENERO", "TIPO_DE_PRENDA", "Talla"], tope_concentracion_sku=50,
    )
    assert resultado["SabanaFinal"].iloc[0] == 50


def test_asignar_sabana_por_cascada_tope_sku_se_acumula_con_filas_duplicadas():
    # Mismo SKU (ID+Referencia+Talla+Color) repetido 2 veces para la MISMA tienda (el origen
    # puede traer duplicados). El tope de 6 debe aplicarse al TOTAL de la tienda para ese SKU,
    # no a cada fila por separado (eso dejaría pasar hasta 12).
    df = pd.DataFrame({
        "ID": ["T1", "T1"],
        "GENERO": ["MUJER", "MUJER"],
        "TIPO_DE_PRENDA": ["CAMISA", "CAMISA"],
        "Talla": ["M", "M"],
        "Referencia": ["R1", "R1"],
        "Color": ["AZ", "AZ"],
        "Disponible": [500, 500],
        "NECESIDAD": [500.0, 500.0],
        "UNIDADES": [0, 0],
        "Colchon": [500, 500],
        "Requerido": [500.0, 500.0],
        "PesoVenta": [0.0, 0.0],
        "CupoGenero": [500, 500],
        "SABANA": [500, 500],
    })
    resultado = asignar_sabana_por_cascada(
        df, grupo_bucket=["ID", "GENERO", "TIPO_DE_PRENDA", "Talla"], tope_concentracion_sku=6,
    )
    assert resultado["SabanaFinal"].sum() == 6


def test_asignar_sabana_por_cascada_sin_requerido_usa_necesidad_directa():
    # usar_requerido_por_venta=False (Sábana PT100): no hay columna 'Requerido' por bucket, la
    # Sábana de la pasada es NECESIDAD topada por el disponible, sin reparto por bucket.
    df = pd.DataFrame({
        "ID": ["T1", "T2"],
        "GENERO": ["MUJER", "MUJER"],
        "Referencia": ["R1", "R1"],
        "Talla": ["M", "M"],
        "Color": ["AZ", "AZ"],
        "Disponible": [8, 8],
        "NECESIDAD": [3.0, 10.0],
        "CupoGenero": [100, 100],
        "SABANA": [100, 100],
    })
    resultado = asignar_sabana_por_cascada(
        df, grupo_bucket=["ID", "GENERO"], usar_requerido_por_venta=False,
    )
    fila_t1 = resultado[resultado["ID"] == "T1"].iloc[0]
    fila_t2 = resultado[resultado["ID"] == "T2"].iloc[0]
    assert fila_t1["SabanaFinal"] == 3
    assert fila_t2["SabanaFinal"] == 5  # 8 disponibles - 3 que ya tomó T1


def test_asignar_sabana_por_cascada_sobrante_pasa_a_la_siguiente_tienda_del_orden():
    df = pd.DataFrame({
        "ID": ["T1", "T2"],
        "GENERO": ["MUJER", "MUJER"],
        "TIPO_DE_PRENDA": ["CAMISA", "CAMISA"],
        "Talla": ["M", "M"],
        "Referencia": ["R1", "R1"],
        "Color": ["AZ", "AZ"],
        "Disponible": [8, 8],
        "NECESIDAD": [3.0, 10.0],
        "UNIDADES": [0, 0],
        "Colchon": [3, 10],
        "Requerido": [3.0, 10.0],
        "PesoVenta": [0.0, 0.0],
        "CupoGenero": [100, 100],
        "SABANA": [100, 100],
    })
    resultado = asignar_sabana_por_cascada(df, grupo_bucket=["ID", "GENERO", "TIPO_DE_PRENDA", "Talla"])
    # T1 pide 3 de un disponible compartido de 8; a T2 le deben quedar los 5 restantes (no 8
    # completos, porque T1 ya tomó su parte del mismo SKU).
    fila_t1 = resultado[resultado["ID"] == "T1"].iloc[0]
    fila_t2 = resultado[resultado["ID"] == "T2"].iloc[0]
    assert fila_t1["SabanaFinal"] == 3
    assert fila_t2["SabanaFinal"] == 5
