"""
Regla de destino (ESTELARES / OUTLETS / AMBOS / NO VA) y clasificación de tienda
(ESTELAR / OUTLET_100 / OUTLET_MIXTO) para el módulo "Sábana disponible PT100".
"""
import pandas as pd

DESTINOS_VALIDOS = {"ESTELARES", "OUTLETS", "AMBOS", "NO VA"}


def clasificar_tipo_tienda(formato: str, formato2: str, config: dict) -> dict:
    """
    Devuelve {'tipo': 'ESTELAR'|'OUTLET_100'|'OUTLET_MIXTO'|None, 'ambiguo': bool}.
    `formato`/`formato2` ya deben venir normalizados (mayúsculas, trim) igual que en
    MAESTRA_ALMACENES.
    """
    grupos = config["grupos_tienda"]
    formato = (formato or "").strip().upper()
    formato2 = (formato2 or "").strip().upper()

    if formato in grupos["formatos_estelares"]:
        return {"tipo": "ESTELAR", "ambiguo": False}

    if grupos["formato_outlets_contiene"] in formato:
        if grupos["formato2_100_contiene"] in formato2:
            return {"tipo": "OUTLET_100", "ambiguo": False}
        if grupos["formato2_mixto_contiene"] in formato2:
            return {"tipo": "OUTLET_MIXTO", "ambiguo": False}
        # FORMATO2 no trae ninguna etiqueta explícita (p. ej. igual a FORMATO): se resuelve con
        # el tratamiento configurado, pero se marca como ambiguo para alertar del dato incompleto.
        tratamiento = grupos["tratamiento_formato2_ambiguo"]
        tipo = "OUTLET_100" if tratamiento == "OUTLET_100" else "OUTLET_MIXTO"
        return {"tipo": tipo, "ambiguo": True}

    return {"tipo": None, "ambiguo": False}


def resumen_por_clasificacion(df_referencias: pd.DataFrame, regla_destino: dict) -> list[dict]:
    """
    Para la pantalla "Destino": una fila por clasificación presente en los archivos cargados,
    con cuántas referencias y unidades tiene, y el destino que le asignaría la regla actual
    (None si es una clasificación nueva, sin destino todavía).
    """
    filas = []
    agrupado = df_referencias.groupby("CLASIF_ESTELARES", dropna=False).agg(
        referencias=("Referencia", "nunique"),
        unidades=("Cantidad", "sum"),
    ).reset_index()
    for _, fila in agrupado.iterrows():
        clasificacion = fila["CLASIF_ESTELARES"]
        filas.append({
            "clasificacion": clasificacion,
            "referencias": int(fila["referencias"]),
            "unidades": int(fila["unidades"]),
            "destino": regla_destino.get(clasificacion),
        })
    return sorted(filas, key=lambda f: f["clasificacion"] or "")


def aplicar_regla_destino(df_referencias: pd.DataFrame, regla_destino: dict) -> pd.DataFrame:
    """Añade la columna DESTINO según CLASIF_ESTELARES. Clasificación no encontrada en la
    regla queda con DESTINO=None (sin destino, no se distribuye hasta que el usuario decida)."""
    df = df_referencias.copy()
    df["DESTINO"] = df["CLASIF_ESTELARES"].map(regla_destino)
    return df


def clasificaciones_sin_destino(df_con_destino: pd.DataFrame) -> list[str]:
    mask = df_con_destino["DESTINO"].isna()
    return sorted(df_con_destino.loc[mask, "CLASIF_ESTELARES"].dropna().unique().tolist())
