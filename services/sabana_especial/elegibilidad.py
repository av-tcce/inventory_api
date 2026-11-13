"""Elegibilidad SKU–tienda: PESO = UPR × CG × RN × RC (SPEC_SABANA_ESPECIAL.md, sección 6)."""
import numpy as np
import pandas as pd

from services.sabana_especial.consolidacion import calcular_segmento
from services.sabana_especial.notas import SEGMENTOS_RESTRINGIBLES, es_tienda_mixta, interpretar_nota, permite


def _homologacion_a_tabla(homologacion: dict) -> pd.DataFrame:
    filas = []
    for genero_tienda, generos_producto in homologacion["homologacion"].items():
        for genero in generos_producto:
            filas.append({"GENERO_TIENDA": genero_tienda, "genero": genero})
    for item in homologacion.get("agregadas", []):
        for genero in item["generos_permitidos"]:
            filas.append({"GENERO_TIENDA": item["genero_tienda"], "genero": genero})
    return pd.DataFrame(filas, columns=["GENERO_TIENDA", "genero"])


def calcular_upr(destino: pd.Series, prioridad: pd.Series, config: dict) -> pd.Series:
    """R-ELG-01."""
    upr = config["upr"]
    return np.where(
        destino == "OUTLETS",
        np.where(prioridad == 1, upr["OUTLETS_P1"], upr["OUTLETS_P2"]),
        upr["ESTELARES"],
    )


def calcular_pesos(df_sku: pd.DataFrame, df_almacenes: pd.DataFrame, config: dict, homologacion: dict) -> pd.DataFrame:
    """Devuelve una fila por (SKU, tienda) elegible para el destino de ese SKU, con PESO
    (R-ELG-01..04) y las columnas necesarias para el algoritmo de asignación (sección 7)."""
    df_sku = df_sku.copy()
    df_sku["segmento"] = df_sku["genero"].map(calcular_segmento)
    tipos_presentes = set(df_sku["tipo_prenda"].dropna().unique()) - {""}

    df = pd.merge(df_sku, df_almacenes, left_on="destino", right_on="GRUPO_TIENDA", how="inner")

    # CG (R-ELG-02): tabla género_tienda -> géneros de producto compatibles.
    tabla_homologacion = _homologacion_a_tabla(homologacion)
    tabla_homologacion["CG"] = 1
    df = pd.merge(df, tabla_homologacion, left_on=["GENERO", "genero"], right_on=["GENERO_TIENDA", "genero"], how="left")
    df["CG"] = df["CG"].fillna(0).astype(int)
    df = df.drop(columns=["GENERO_TIENDA"], errors="ignore")

    # RN (R-ELG-03 / R-NOT): solo restringe en tiendas mixtas y segmentos != KIDS. Se precalcula
    # una tabla (NOTAS, segmento, tipo_prenda) -> permitido, una vez por nota distinta (no por
    # fila), y se trae con un merge — no con un bucle fila a fila.
    df["ES_MIXTA"] = df["GENERO"].map(es_tienda_mixta)
    notas_distintas = {
        nota: interpretar_nota(nota, config, tipos_presentes)
        for nota in df.loc[df["ES_MIXTA"], "NOTAS"].unique()
    }
    filas_rn = [
        {"NOTAS": nota, "segmento": segmento, "tipo_prenda": tipo, "RN_TABLA": int(permite(interpretacion, segmento, tipo))}
        for nota, interpretacion in notas_distintas.items()
        for segmento in SEGMENTOS_RESTRINGIBLES
        for tipo in tipos_presentes
    ]
    tabla_rn = pd.DataFrame(filas_rn, columns=["NOTAS", "segmento", "tipo_prenda", "RN_TABLA"])
    df = pd.merge(df, tabla_rn, on=["NOTAS", "segmento", "tipo_prenda"], how="left")
    df["RN"] = np.where(df["ES_MIXTA"], df["RN_TABLA"].fillna(1).astype(int), 1)
    df = df.drop(columns=["RN_TABLA"], errors="ignore")

    # RC (R-ELG-04): clima de la tienda vs. tipo de prenda prohibido, también por merge.
    filas_rc = [
        {"CLIMA": clima, "tipo_prenda": tipo, "PROHIBIDO": 1}
        for clima, tipos in config["clima_tipos_prohibidos"].items()
        for tipo in tipos
    ]
    tabla_rc = pd.DataFrame(filas_rc, columns=["CLIMA", "tipo_prenda", "PROHIBIDO"])
    df = pd.merge(df, tabla_rc, on=["CLIMA", "tipo_prenda"], how="left")
    df["RC"] = df["PROHIBIDO"].isna().astype(int)
    df = df.drop(columns=["PROHIBIDO"], errors="ignore")

    df["UPR"] = calcular_upr(df["destino"], df["PRIORIDAD"], config)
    df["PESO"] = (df["UPR"] * df["CG"] * df["RN"] * df["RC"]).astype(int)

    return df.drop(columns=["ES_MIXTA"], errors="ignore")
