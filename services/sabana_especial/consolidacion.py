"""Consolidación por SKU (SPEC_SABANA_ESPECIAL.md, sección 4)."""
import pandas as pd

ATRIBUTOS_SKU = ["Descripción", "Referencia", "Talla", "Color"]

SEGMENTOS = {
    "BEBE NIÑO": "BEBE", "BEBE NIÑA": "BEBE",
    "CAMINADOR NIÑO": "CAMINADOR", "CAMINADOR NIÑA": "CAMINADOR",
    "NIÑO": "KIDS", "NIÑA": "KIDS",
    "HOMBRE": "ADULTO", "MUJER": "ADULTO",
}


def consolidar_fuente_a(df_a: pd.DataFrame) -> dict:
    """R-SKU-01/02: agrupa por 'Código de barras' sumando Cantidad (= disponible), conservando
    n_contenedores y la lista de contenedores para trazabilidad. Si dos filas del mismo SKU
    traen atributos distintos (Descripción/Referencia/Talla/Color), se reporta como alerta."""
    df = df_a.copy()
    alertas = []

    contenedores_por_sku = df.groupby("Código de barras")["Contenedor"].agg(lambda s: sorted(set(s))).to_dict()

    for sku, grupo in df.groupby("Código de barras"):
        distintos = grupo[ATRIBUTOS_SKU].drop_duplicates()
        if len(distintos) > 1:
            alertas.append({
                "tipo": "SKU con atributos distintos entre filas",
                "codigo_de_barras": sku,
                "filas": int(len(grupo)),
            })

    df_sku = df.groupby("Código de barras", as_index=False).agg(
        Cantidad=("Cantidad", "sum"),
        **{col: (col, "first") for col in ATRIBUTOS_SKU},
    )
    df_sku["n_contenedores"] = df_sku["Código de barras"].map(lambda s: len(contenedores_por_sku[s]))
    df_sku["contenedores"] = df_sku["Código de barras"].map(contenedores_por_sku)

    return {"df_sku": df_sku, "alertas": alertas}


def calcular_segmento(genero: str) -> str:
    """R-SKU-03."""
    return SEGMENTOS.get(genero, "SIN SEGMENTO")
