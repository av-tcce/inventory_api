"""Destino del SKU (SPEC_SABANA_ESPECIAL.md, sección 5)."""
import numpy as np
import pandas as pd


def asignar_destino(df_sku: pd.DataFrame, config: dict) -> pd.DataFrame:
    """R-DES-01/02: ESTELARES si clasificacion_estelares == 'MTA' (configurable) y Talla != 'U';
    OUTLETS en cualquier otro caso (no-MTA, MTA talla U, MTA-O, vacíos/SIN MAESTRA). Nunca se
    excluye un SKU por destino: todo queda en ESTELARES u OUTLETS."""
    valor_estelares = config["destino"]["clasificacion_estelares_valor"]
    df = df_sku.copy()
    es_estelar = (df["clasificacion_estelares"] == valor_estelares) & (df["Talla"].str.upper() != "U")
    df["destino"] = np.where(es_estelar, "ESTELARES", "OUTLETS")
    return df
