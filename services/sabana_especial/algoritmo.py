"""Algoritmo de distribución por SKU (SPEC_SABANA_ESPECIAL.md, sección 7, R-ALG-01..06)."""
import numpy as np
import pandas as pd

ORDEN_TIENDAS = ["PRIORIDAD", "RANK_VTA", "EQ_COD2"]

# R-ALG-06, en este orden de evaluación.
MOTIVOS_NO_ASIGNADO = [
    "sin inventario",
    "SIN MAESTRA",
    "sin segmento/genero",
    "sin tienda compatible por genero",
    "restringido por notas",
    "restringido por clima",
    "tienda sin homologacion de genero",
    "residuo sin tienda elegible",
]


def asignar(disponible: int, pesos: np.ndarray) -> np.ndarray:
    """R-ALG-02/03/04: pesos en el orden de R-ALG-01. Devuelve las unidades asignadas a cada
    tienda, vectorizado (sin bucle por tienda)."""
    pesos = np.asarray(pesos, dtype=np.int64)
    total = pesos.sum()
    if total == 0:
        return np.zeros_like(pesos)
    rondas, residuo = divmod(int(disponible), int(total))
    acumulado_anterior = np.concatenate(([0], np.cumsum(pesos)[:-1]))
    extra = np.minimum(pesos, np.maximum(0, residuo - acumulado_anterior))
    return pesos * rondas + extra


def _motivo_sin_peso(fila: pd.Series) -> str:
    if fila.get("estado_maestra") == "SIN MAESTRA":
        return "SIN MAESTRA"
    if fila.get("segmento") == "SIN SEGMENTO":
        return "sin segmento/genero"
    if fila.get("tienda_sin_homologar"):
        return "tienda sin homologacion de genero"
    if fila.get("CG", 1) == 0:
        return "sin tienda compatible por genero"
    if fila.get("RN", 1) == 0:
        return "restringido por notas"
    if fila.get("RC", 1) == 0:
        return "restringido por clima"
    return "sin tienda compatible por genero"


def distribuir(df_pesos: pd.DataFrame, col_sku: str = "Código de barras", col_disponible: str = "Cantidad", col_tienda: str = "EQ_COD2") -> dict:
    """Recorre cada SKU (único bucle permitido, R-OBJ) y aplica `asignar` (vectorizado con
    numpy) a las tiendas de su destino, ya ordenadas por R-ALG-01. Devuelve:
    - df_asignacion: una fila por SKU-tienda con 'asignado' (incluye ceros, útil para armar las
      matrices SABANA_OUTLET/SABANA_ESTELARES),
    - no_asignado: lista de {SKU, unidades, motivo} para SKU con peso_total=0,
    - residuo_sin_tienda: lista de {SKU, unidades} para SKU con tiendas pero peso_total=0 en
      ninguna fila con PESO>0 (caso ya cubierto por SKU con peso_total 0 — ver R-ALG-02).
    """
    df = df_pesos.copy()
    # RANK_VTA llega como texto (nvarchar en MAESTRA_ALMACENES): para que "5" ordene antes que
    # "45" hay que compararlo como número, no como texto.
    df["_RANK_VTA_NUM"] = pd.to_numeric(df["RANK_VTA"], errors="coerce").fillna(np.inf)
    df = df.sort_values(by=["PRIORIDAD", "_RANK_VTA_NUM", "EQ_COD2"], ascending=True, kind="stable")
    df = df.drop(columns=["_RANK_VTA_NUM"])

    resultados = []
    no_asignado = []

    for sku, grupo in df.groupby(col_sku, sort=False):
        disponible = int(grupo[col_disponible].iloc[0])
        pesos = grupo["PESO"].to_numpy()
        asignado = asignar(disponible, pesos)

        grupo = grupo.copy()
        grupo["asignado"] = asignado
        resultados.append(grupo)

        sin_asignar = disponible - int(asignado.sum())
        if sin_asignar <= 0:
            continue
        peso_total = int(pesos.sum())
        if peso_total == 0:
            fila_motivo = grupo.iloc[0]
            motivo = _motivo_sin_peso(fila_motivo)
        else:
            motivo = "residuo sin tienda elegible"
        no_asignado.append({col_sku: sku, "unidades": sin_asignar, "motivo": motivo})

    df_asignacion = pd.concat(resultados, ignore_index=True) if resultados else df.iloc[0:0].assign(asignado=[])
    return {"df_asignacion": df_asignacion, "no_asignado": no_asignado}


def estado_sku(disponible: int, asignado_total: int) -> str:
    """R-ALG-05."""
    if asignado_total >= disponible:
        return "ASIGNADO"
    if asignado_total <= 0:
        return "NO ASIGNADO"
    return "PARCIAL"
