"""
Lectura de la "Sábana de inventario en bodega" para el módulo "Distribución de producto":
el disponible real en bodega (p. ej. PT100) se cruza por Referencia con la Maestra de
Descuentos (services/pt100_maestra_service.py) para obtener GENERO y TIPO DE PRENDA, y de ahí
se calcula cuánto autorizar a mover según los topes que indique el usuario (total, por género,
por tipo de prenda y máximo por SKU) — sin repartir a tiendas puntuales.
"""
import io
import math

import pandas as pd

from services.sabana_shared import normalizar_texto_series, resolver_nombre_hoja
from services.pt100_maestra_service import leer_maestra_descuentos

HOJA = "Sheet1"

COL_REFERENCIA = "Referencia"
COL_COLOR = "Desc. detalle ext. 1"
COL_TALLA = "Desc. detalle ext. 2"
COL_DISPONIBLE = "Cant. disponible"
COL_COMPROMETIDA = "Cant. comprometida"

COLUMNAS_OBLIGATORIAS = [COL_REFERENCIA, COL_COLOR, COL_TALLA, COL_DISPONIBLE]
COLUMNAS_INFORMATIVAS = ["Bodega", "Ubicación", "Código barra principal", "Desc. item", COL_COMPROMETIDA]


def generar_plantilla_inventario_bodega() -> io.BytesIO:
    """Plantilla descargable con los encabezados exactos que espera `leer_inventario_bodega`,
    con filas de ejemplo (mismo formato que exporta el sistema de bodega)."""
    df_ejemplo = pd.DataFrame([
        {"Bodega": "PT100", "Ubicación": "", "Código barra principal": "", "Desc. item": "CUBREVESTIDO", "Referencia": "34450101", "Desc. detalle ext. 1": "", "Desc. detalle ext. 2": "", "Cant. disponible": 6700, "Cant. comprometida": 0},
        {"Bodega": "PT100", "Ubicación": "", "Código barra principal": "", "Desc. item": "GANCHO NARANJA", "Referencia": "34550206", "Desc. detalle ext. 1": "", "Desc. detalle ext. 2": "", "Cant. disponible": 3360, "Cant. comprometida": 0},
        {"Bodega": "PT100", "Ubicación": "", "Código barra principal": "7707898694597", "Desc. item": "GORRA NIÑA BAI", "Referencia": "1765-008", "Desc. detalle ext. 1": "U", "Desc. detalle ext. 2": "997", "Cant. disponible": 1, "Cant. comprometida": 0},
    ], columns=["Bodega", "Ubicación", "Código barra principal", "Desc. item", "Referencia", "Desc. detalle ext. 1", "Desc. detalle ext. 2", "Cant. disponible", "Cant. comprometida"])

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        df_ejemplo.to_excel(writer, sheet_name=HOJA, index=False)
    output.seek(0)
    return output


def leer_inventario_bodega(contenido: bytes) -> dict:
    """
    Lee la hoja "Sheet1" de la Sábana de inventario en bodega y devuelve:
    - df_sku: Cant. disponible sumada por SKU (Referencia + Color + Talla), con REF_NORM lista
      para cruzar contra la Maestra de Descuentos.
    - resumen: unidades disponibles/comprometidas, referencias y SKUs considerados.

    Cant. disponible ya es, según confirmó el usuario, lo que se puede asignar (no se le resta
    Cant. comprometida); Cant. comprometida se conserva solo informativamente.

    Si el archivo no tiene una hoja llamada "Sheet1", se usa la primera hoja del libro en su
    lugar (el usuario sube este archivo, puede traer la hoja correcta con otro nombre).
    """
    hoja = resolver_nombre_hoja(contenido, HOJA)
    try:
        df = pd.read_excel(io.BytesIO(contenido), sheet_name=hoja, dtype=str)
    except ValueError as exc:
        raise ValueError(
            f"El archivo de inventario de bodega no tiene una hoja llamada '{HOJA}': {exc}"
        ) from exc

    columnas_presentes = set(df.columns)
    faltantes = [c for c in COLUMNAS_OBLIGATORIAS if c not in columnas_presentes]
    if faltantes:
        raise ValueError(
            f"La hoja '{hoja}' del archivo de inventario de bodega no tiene la estructura "
            f"esperada. Faltan columnas obligatorias: {faltantes}"
        )

    df = df.copy()
    df[COL_DISPONIBLE] = pd.to_numeric(df[COL_DISPONIBLE], errors="coerce").fillna(0).astype(int)
    if COL_COMPROMETIDA in df.columns:
        df[COL_COMPROMETIDA] = pd.to_numeric(df[COL_COMPROMETIDA], errors="coerce").fillna(0).astype(int)
    else:
        df[COL_COMPROMETIDA] = 0

    # fillna("-") antes del groupby: una celda vacía en Color/Talla llega como NaN real (dtype=str
    # solo tipa los valores no nulos), y groupby descarta por defecto cualquier clave NaN.
    for col in [COL_REFERENCIA, COL_COLOR, COL_TALLA]:
        df[col] = df[col].fillna("-").astype(str).str.strip()

    df["REF_NORM"] = normalizar_texto_series(df[COL_REFERENCIA])

    df_sku = (
        df.groupby([COL_REFERENCIA, COL_COLOR, COL_TALLA, "REF_NORM"], as_index=False)
        .agg(**{COL_DISPONIBLE: (COL_DISPONIBLE, "sum"), COL_COMPROMETIDA: (COL_COMPROMETIDA, "sum")})
    )
    df_sku = df_sku.rename(columns={COL_REFERENCIA: "Referencia", COL_COLOR: "Color", COL_TALLA: "Talla"})

    resumen = {
        "unidades_disponibles": int(df_sku[COL_DISPONIBLE].sum()) if not df_sku.empty else 0,
        "unidades_comprometidas": int(df_sku[COL_COMPROMETIDA].sum()) if not df_sku.empty else 0,
        "referencias": int(df[COL_REFERENCIA].nunique()) if not df.empty else 0,
        "skus": int(len(df_sku)),
    }

    return {"df_sku": df_sku, "resumen": resumen}


def _repartir_proporcional_entero(valores: pd.Series, objetivo: int) -> pd.Series:
    """Recorta `valores` (enteros >= 0) para que sumen exactamente `objetivo` (< suma original),
    proporcional al peso de cada uno, con el método de "mayor residuo" para el redondeo final.
    Nunca sube un valor por encima de su original (el "recorte" solo resta)."""
    total = int(valores.sum())
    if objetivo <= 0:
        return pd.Series(0, index=valores.index, dtype=int)
    if objetivo >= total:
        return valores.astype(int)

    factor = objetivo / total
    reales = valores * factor
    base = reales.map(math.floor).astype(int)
    faltan = objetivo - int(base.sum())

    residuos = (reales - base).sort_values(ascending=False)
    orden = residuos.index.tolist()
    i = 0
    while faltan > 0 and orden:
        idx = orden[i % len(orden)]
        if base[idx] < valores[idx]:
            base[idx] += 1
            faltan -= 1
        i += 1
        if i > len(orden) * (objetivo + 1) + 10:
            break  # a salvo de bucles infinitos si el entero no cuadra por topes agotados
    return base


def _capar_por_grupo(df: pd.DataFrame, col_valor: str, col_grupo: str, tope) -> pd.Series:
    """Para cada valor de `col_grupo`, si la suma de `col_valor` supera `tope`, la recorta
    proporcionalmente (ver `_repartir_proporcional_entero`). Grupos que no superan el tope
    quedan intactos. `tope=None` devuelve `col_valor` sin tocar."""
    resultado = df[col_valor].astype(int).copy()
    if tope is None:
        return resultado
    tope_entero = int(tope)
    for _, idx in df.groupby(col_grupo).groups.items():
        valores = resultado.loc[idx]
        if int(valores.sum()) <= tope_entero:
            continue
        resultado.loc[idx] = _repartir_proporcional_entero(valores, tope_entero)
    return resultado


def _asignar_tope_total_completando_referencias(df: pd.DataFrame, col_valor: str, tope_total: int) -> pd.Series:
    """Si la suma de `col_valor` supera `tope_total`, en vez de repartir unidades sueltas
    proporcionalmente entre TODOS los SKUs (lo que deja a casi todos en 0 o 1 cuando el universo
    es mucho más grande que el tope), prioriza dejar Referencias COMPLETAS: ordena las
    Referencias de mayor a menor demanda (según `col_valor`, ya recortado por los topes
    anteriores) y las va incluyendo enteras mientras quepan en el presupuesto restante. La
    primera que no quepa se excluye por completo (Autorizado = 0 en TODAS sus tallas, nunca a
    medias) y se sigue probando con las siguientes, más chicas, por si alguna sí cabe."""
    resultado = df[col_valor].astype(int).copy()
    total = int(resultado.sum())
    if total <= tope_total:
        return resultado

    demanda_por_ref = df.groupby("Referencia")[col_valor].sum().sort_values(ascending=False)
    presupuesto_restante = tope_total
    referencias_incluidas = set()
    for referencia, demanda in demanda_por_ref.items():
        if presupuesto_restante <= 0:
            break
        if demanda <= presupuesto_restante:
            referencias_incluidas.add(referencia)
            presupuesto_restante -= int(demanda)

    mask_incluida = df["Referencia"].isin(referencias_incluidas)
    return resultado.where(mask_incluida, 0)


def _aplicar_tolerancia_curva_tallas(df: pd.DataFrame, tolerancia_tallas_faltantes: int) -> tuple:
    """La curva "completa" de una Referencia se infiere por Tipo de Prenda + Género (el conjunto
    de tallas que aparece en TODO `df` para esa combinación), no con las tallas que trae la
    propia Referencia — el archivo de bodega únicamente lista SKUs con stock disponible, así que
    una Referencia con, p. ej., solo 1 de 4 tallas típicas de "PIJAMA NIÑO" en bodega no debe
    tratarse como si su curva completa fuera de 1 talla (eso dejaría pasar siempre a cualquier
    referencia con pocas tallas en bodega, sin importar la tolerancia pedida).

    Si la cantidad de tallas de esa curva que terminaron con Autorizado = 0 (incluidas las que ni
    siquiera aparecen en bodega para esta Referencia) supera `tolerancia_tallas_faltantes`, la
    Referencia completa se excluye (Autorizado = 0 en TODAS sus tallas, nunca a medias).

    `df` debe tener las columnas Referencia/TIPO_DE_PRENDA/GENERO/Talla/Autorizado. Devuelve
    (df con Autorizado ya ajustado, df_curva_incompleta, recorte_curva_incompleta)."""
    if tolerancia_tallas_faltantes is None or df.empty:
        return df, df.iloc[0:0].copy(), 0

    df_cat = df.assign(_categoria=list(zip(df["TIPO_DE_PRENDA"], df["GENERO"])))
    curva_por_categoria = df_cat.groupby("_categoria")["Talla"].apply(set).to_dict()
    tallas_totales_por_ref = (
        df_cat.drop_duplicates("Referencia")
        .set_index("Referencia")["_categoria"]
        .map(lambda c: len(curva_por_categoria.get(c, set())))
    )

    por_talla = df.groupby(["Referencia", "Talla"])["Autorizado"].sum().reset_index()
    tallas_autorizadas_por_ref = (
        por_talla[por_talla["Autorizado"] > 0].groupby("Referencia")["Talla"].nunique()
    )

    conteo = pd.DataFrame({"tallas_totales": tallas_totales_por_ref}).reset_index()
    conteo["tallas_autorizadas"] = conteo["Referencia"].map(tallas_autorizadas_por_ref).fillna(0).astype(int)
    conteo["tallas_faltantes"] = conteo["tallas_totales"] - conteo["tallas_autorizadas"]

    referencias_excluir = set(conteo.loc[conteo["tallas_faltantes"] > tolerancia_tallas_faltantes, "Referencia"])
    mask_curva_incompleta = df["Referencia"].isin(referencias_excluir)
    df_curva_incompleta = df[mask_curva_incompleta].copy()  # Autorizado todavía sin zanjar: lo que se iba a autorizar
    recorte_curva_incompleta = int(df_curva_incompleta["Autorizado"].sum())
    df = df.copy()
    df.loc[mask_curva_incompleta, "Autorizado"] = 0
    return df, df_curva_incompleta, recorte_curva_incompleta


def leer_sabana_anterior(contenido: bytes) -> set:
    """
    Lee la hoja "Distribucion" de una Sábana de Distribución de Producto ya generada (este mismo
    archivo de salida: Referencia, Talla, Color, Unidades) y devuelve el conjunto de SKUs
    (Referencia+Talla+Color) con Unidades > 0 — los que ya se autorizaron en una corrida anterior
    y no deben volver a autorizarse en esta.

    Si el archivo no tiene una hoja llamada "Distribucion", se usa la primera hoja del libro en
    su lugar (el usuario sube este archivo, puede traer la hoja correcta con otro nombre).
    """
    hoja = resolver_nombre_hoja(contenido, "Distribucion")
    try:
        df = pd.read_excel(io.BytesIO(contenido), sheet_name=hoja)
    except ValueError as exc:
        raise ValueError(
            f"El archivo de la sábana anterior no tiene una hoja llamada 'Distribucion': {exc}"
        ) from exc
    except Exception as exc:
        raise ValueError(f"No se pudo leer el archivo de la sábana anterior: {exc}") from exc

    df.columns = [str(c).strip() for c in df.columns]
    columnas_clave = ["Referencia", "Talla", "Color", "Unidades"]
    faltantes = [c for c in columnas_clave if c not in df.columns]
    if faltantes:
        raise ValueError(
            f"El archivo de la sábana anterior no tiene la estructura esperada. Faltan columnas: {faltantes}"
        )

    df = df[pd.to_numeric(df["Unidades"], errors="coerce").fillna(0) > 0]
    for col in ["Referencia", "Talla", "Color"]:
        df[col] = df[col].astype(str).str.strip().str.upper()
    return set(zip(df["Referencia"], df["Talla"], df["Color"]))


def construir_universo_distribucion(inventario_content: bytes, maestra_content: bytes, maestra_filename: str = None) -> dict:
    """
    Cruza el disponible del inventario de bodega con la Maestra de Descuentos por Referencia.
    Devuelve {'df': encontradas (con GENERO/TIPO_DE_PRENDA), 'df_no_encontradas': sin cruce,
    'resultado_inventario': {...}, 'resultado_maestra': {...}}. Compartido entre la validación
    de archivos (para listar géneros/tipos presentes) y `calcular_distribucion_producto`.
    """
    resultado_inventario = leer_inventario_bodega(inventario_content)
    df_sku = resultado_inventario["df_sku"]

    resultado_maestra = leer_maestra_descuentos(maestra_content, nombre_archivo=maestra_filename)
    df_maestra = resultado_maestra["df_maestra"]

    df_cruce = pd.merge(df_sku, df_maestra, on="REF_NORM", how="left")
    df_cruce = df_cruce.rename(columns={
        "CLASI ESTELARES": "CLASIF_ESTELARES",
        "CLASIF PCCION": "CLASIF_PCCION",
        "TIPO DE PRENDA": "TIPO_DE_PRENDA",
        "SABANA OUTLET": "SABANA_OUTLET",
    })

    mask_no_encontrada = df_cruce["REF"].isna()
    df_no_encontradas = df_cruce[mask_no_encontrada].copy()
    df = df_cruce[~mask_no_encontrada].copy().reset_index(drop=True)

    return {
        "df": df,
        "df_no_encontradas": df_no_encontradas,
        "resultado_inventario": resultado_inventario,
        "resultado_maestra": resultado_maestra,
    }


def _resumen_por_columna(df: pd.DataFrame, col: str) -> list:
    """Valores distintos de `col` presentes en `df`, con unidades y referencias — forma común
    de los resúmenes por género/tipo de prenda/clasificación/talla."""
    if df.empty:
        return []
    agg = df.groupby(col).agg(
        unidades=(COL_DISPONIBLE, "sum"), referencias=("Referencia", "nunique"),
    ).reset_index().rename(columns={col: "valor"})
    agg["unidades"] = agg["unidades"].astype(int)
    agg["referencias"] = agg["referencias"].astype(int)
    return agg.sort_values("valor").to_dict("records")


def resumen_dimensiones_desde_df(df: pd.DataFrame) -> dict:
    """Valores presentes en `df` por género, tipo de prenda, las dos clasificaciones de la
    Maestra (Pccion y Estelares), Sábana Outlet, OBS y talla, cada uno con sus unidades y
    referencias — para que el usuario elija cuáles enviar a la sábana antes de generar la
    distribución."""
    return {
        "generos": _resumen_por_columna(df, "GENERO"),
        "tipos_prenda": _resumen_por_columna(df, "TIPO_DE_PRENDA"),
        "clasif_pccion": _resumen_por_columna(df, "CLASIF_PCCION"),
        "clasif_estelares": _resumen_por_columna(df, "CLASIF_ESTELARES"),
        "sabana_outlet": _resumen_por_columna(df, "SABANA_OUTLET"),
        "obs": _resumen_por_columna(df, "OBS"),
        "tallas": _resumen_por_columna(df, "Talla"),
    }


def resumen_referencias_desde_df(df: pd.DataFrame) -> list:
    """Una fila por Referencia (de las que cruzaron con la Maestra) con sus unidades, SKUs,
    género, tipo de prenda, las dos clasificaciones, Sábana Outlet y OBS (constantes por
    Referencia, salen de la Maestra), más `unidades_por_talla` (la Talla sí varía dentro de una
    Referencia). Con esto el frontend arma la tabla de referencias a incluir y calcula en
    pantalla cuánto suman las que vaya marcando, cruzado con su selección de
    género/tipo/clasificación/sábana outlet/obs/talla."""
    if df.empty:
        return []
    agg = df.groupby("Referencia").agg(
        unidades=(COL_DISPONIBLE, "sum"), skus=("Referencia", "size"),
        genero=("GENERO", "first"), tipo_prenda=("TIPO_DE_PRENDA", "first"),
        clasif_pccion=("CLASIF_PCCION", "first"), clasif_estelares=("CLASIF_ESTELARES", "first"),
        sabana_outlet=("SABANA_OUTLET", "first"), obs=("OBS", "first"),
    ).reset_index().rename(columns={"Referencia": "valor"})
    agg["unidades"] = agg["unidades"].astype(int)
    agg["skus"] = agg["skus"].astype(int)

    mapa_tallas = {}
    for referencia, grupo in df.groupby("Referencia"):
        tallas = grupo.groupby("Talla")[COL_DISPONIBLE].sum()
        mapa_tallas[referencia] = {str(talla): int(unidades) for talla, unidades in tallas.items()}
    agg["unidades_por_talla"] = agg["valor"].map(mapa_tallas)

    return agg.sort_values("valor").to_dict("records")


def calcular_distribucion_producto(
    inventario_content: bytes,
    maestra_content: bytes,
    tope_por_sku: int = None,
    tope_por_tipo_prenda: int = None,
    tope_por_genero: int = None,
    tope_total: int = None,
    maestra_filename: str = None,
    sabana_anterior_content: bytes = None,
    generos_seleccionados: list = None,
    tipos_prenda_seleccionados: list = None,
    referencias_seleccionadas: list = None,
    clasif_pccion_seleccionados: list = None,
    clasif_estelares_seleccionados: list = None,
    sabana_outlet_seleccionados: list = None,
    obs_seleccionados: list = None,
    tallas_seleccionadas: list = None,
    tolerancia_tallas_faltantes: int = None,
) -> dict:
    """
    Cruza el disponible del inventario de bodega con la Maestra de Descuentos y calcula cuánto
    autorizar de cada SKU, aplicando los topes indicados EN ESTE ORDEN (cada uno recorta sobre
    el resultado del anterior, nunca lo sube): máximo por SKU -> por tipo de prenda -> por
    género -> total general -> curva de tallas. Cada tope es un único número aplicado por igual
    a cada grupo (p. ej. tope_por_genero se aplica a cada género presente, no es un valor
    distinto por género). tope_total es distinto: en vez de repartir proporcionalmente entre
    todos los SKUs (lo que deja a casi todos en 0 o 1 si el universo es mucho más grande que el
    tope), prioriza dejar Referencias completas de mayor a menor demanda hasta agotar el
    presupuesto — ver `_asignar_tope_total_completando_referencias`.

    `generos_seleccionados` / `tipos_prenda_seleccionados` / `referencias_seleccionadas` /
    `clasif_pccion_seleccionados` / `clasif_estelares_seleccionados` / `sabana_outlet_seleccionados`
    / `obs_seleccionados` / `tallas_seleccionadas` (todos opcionales): si se indican, solo esos
    valores entran a la corrida; el resto se excluye por completo (no consume los topes). `None`
    o lista vacía = sin filtrar por esa dimensión.

    `tolerancia_tallas_faltantes` (opcional, puede ser 0): después de aplicar todos los topes
    anteriores, si una Referencia quedó con más tallas en 0 que esta tolerancia (contando la
    curva completa de tallas de su Tipo de Prenda + Género, no solo las que esa Referencia trae
    en el inventario de bodega — ver `_aplicar_tolerancia_curva_tallas`), la Referencia completa
    se excluye (Autorizado = 0 en todas sus tallas) — no se manda una referencia "a medias".
    `None` = sin validar curva de tallas.

    `sabana_anterior_content` (opcional): Excel de una Sábana de Distribución de Producto ya
    generada. Cualquier SKU (Referencia+Color+Talla) que ya haya quedado Autorizado > 0 ahí se
    excluye por completo de esta corrida (no consume los topes de esta corrida), igual que la
    sábana anterior de Sábanas Outlet.

    Las referencias que no cruzan con la Maestra no se autorizan (van aparte en
    `df_no_encontradas`), igual que en Sábana PT100.

    Devuelve {'output': BytesIO del Excel, 'resumen': {...}}.
    """
    universo = construir_universo_distribucion(inventario_content, maestra_content, maestra_filename)
    df = universo["df"]
    df_no_encontradas = universo["df_no_encontradas"]
    resultado_inventario = universo["resultado_inventario"]
    resultado_maestra = universo["resultado_maestra"]

    if generos_seleccionados:
        generos_norm = {g.strip().upper() for g in generos_seleccionados}
        mask_genero_fuera = ~df["GENERO"].isin(generos_norm)
    else:
        mask_genero_fuera = pd.Series(False, index=df.index)
    if tipos_prenda_seleccionados:
        tipos_norm = {t.strip().upper() for t in tipos_prenda_seleccionados}
        mask_tipo_fuera = ~df["TIPO_DE_PRENDA"].isin(tipos_norm)
    else:
        mask_tipo_fuera = pd.Series(False, index=df.index)
    if referencias_seleccionadas:
        refs_norm = {r.strip().upper() for r in referencias_seleccionadas}
        mask_ref_fuera = ~df["Referencia"].astype(str).str.strip().str.upper().isin(refs_norm)
    else:
        mask_ref_fuera = pd.Series(False, index=df.index)
    if clasif_pccion_seleccionados:
        pccion_norm = {c.strip().upper() for c in clasif_pccion_seleccionados}
        mask_pccion_fuera = ~df["CLASIF_PCCION"].isin(pccion_norm)
    else:
        mask_pccion_fuera = pd.Series(False, index=df.index)
    if clasif_estelares_seleccionados:
        estelares_norm = {c.strip().upper() for c in clasif_estelares_seleccionados}
        mask_estelares_fuera = ~df["CLASIF_ESTELARES"].isin(estelares_norm)
    else:
        mask_estelares_fuera = pd.Series(False, index=df.index)
    if sabana_outlet_seleccionados:
        sabana_outlet_norm = {s.strip().upper() for s in sabana_outlet_seleccionados}
        mask_sabana_outlet_fuera = ~df["SABANA_OUTLET"].isin(sabana_outlet_norm)
    else:
        mask_sabana_outlet_fuera = pd.Series(False, index=df.index)
    if obs_seleccionados:
        obs_norm = {o.strip().upper() for o in obs_seleccionados}
        mask_obs_fuera = ~df["OBS"].isin(obs_norm)
    else:
        mask_obs_fuera = pd.Series(False, index=df.index)
    if tallas_seleccionadas:
        tallas_norm = {t.strip().upper() for t in tallas_seleccionadas}
        mask_talla_fuera = ~df["Talla"].astype(str).str.strip().str.upper().isin(tallas_norm)
    else:
        mask_talla_fuera = pd.Series(False, index=df.index)

    mask_excluido_filtro = (
        mask_genero_fuera | mask_tipo_fuera | mask_ref_fuera
        | mask_pccion_fuera | mask_estelares_fuera | mask_sabana_outlet_fuera | mask_obs_fuera
        | mask_talla_fuera
    )
    df_excluido_filtro = df[mask_excluido_filtro].copy()
    df = df[~mask_excluido_filtro].copy().reset_index(drop=True)

    if sabana_anterior_content:
        skus_ya_distribuidos = leer_sabana_anterior(sabana_anterior_content)
        claves_actual = pd.Series(list(zip(
            df["Referencia"].astype(str).str.strip().str.upper(),
            df["Talla"].astype(str).str.strip().str.upper(),
            df["Color"].astype(str).str.strip().str.upper(),
        )), index=df.index)
        mask_ya_distribuido = claves_actual.isin(skus_ya_distribuidos)
    else:
        mask_ya_distribuido = pd.Series(False, index=df.index)

    df_ya_distribuido = df[mask_ya_distribuido].copy()
    df_ya_distribuido["Autorizado"] = 0
    df_ya_distribuido["No_autorizado"] = df_ya_distribuido[COL_DISPONIBLE]
    df = df[~mask_ya_distribuido].copy().reset_index(drop=True)

    df["Autorizado"] = df[COL_DISPONIBLE].astype(int)
    if tope_por_sku:
        df["Autorizado"] = df["Autorizado"].clip(upper=int(tope_por_sku))
    recorte_sku = int((df[COL_DISPONIBLE] - df["Autorizado"]).sum())

    antes_tipo = df["Autorizado"].copy()
    df["Autorizado"] = _capar_por_grupo(df, "Autorizado", "TIPO_DE_PRENDA", tope_por_tipo_prenda)
    recorte_tipo = int((antes_tipo - df["Autorizado"]).sum())

    antes_genero = df["Autorizado"].copy()
    df["Autorizado"] = _capar_por_grupo(df, "Autorizado", "GENERO", tope_por_genero)
    recorte_genero = int((antes_genero - df["Autorizado"]).sum())

    antes_total = df["Autorizado"].copy()
    if tope_total:
        df["Autorizado"] = _asignar_tope_total_completando_referencias(df, "Autorizado", int(tope_total))
    recorte_total = int((antes_total - df["Autorizado"]).sum())

    # Curva de tallas — último paso de la cascada, solo resta, nunca redistribuye lo que ya
    # recortaron los topes anteriores (ver docstring de `_aplicar_tolerancia_curva_tallas`).
    df, df_curva_incompleta, recorte_curva_incompleta = _aplicar_tolerancia_curva_tallas(df, tolerancia_tallas_faltantes)
    if not df_curva_incompleta.empty:
        df_curva_incompleta["No_autorizado"] = df_curva_incompleta[COL_DISPONIBLE]
        df_curva_incompleta["Autorizado"] = 0

    df["No_autorizado"] = df[COL_DISPONIBLE] - df["Autorizado"]

    # La hoja "Distribucion" lleva Referencia+Talla+Color (el SKU, también la llave para
    # comparar contra una sábana anterior), género/tipo de prenda/las dos clasificaciones/
    # Sábana Outlet/OBS (informativos, de la Maestra) y Unidades autorizadas.
    df_distribucion_salida = df[["Referencia", "Talla", "Color"]].copy()
    df_distribucion_salida["Genero"] = df["GENERO"]
    df_distribucion_salida["Tipo de prenda"] = df["TIPO_DE_PRENDA"]
    df_distribucion_salida["Clasif Pccion"] = df["CLASIF_PCCION"]
    df_distribucion_salida["Clasif Estelares"] = df["CLASIF_ESTELARES"]
    df_distribucion_salida["Sabana Outlet"] = df["SABANA_OUTLET"]
    df_distribucion_salida["OBS"] = df["OBS"]
    df_distribucion_salida["Unidades"] = df["Autorizado"]

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        df_distribucion_salida.to_excel(writer, sheet_name="Distribucion", index=False)

        resumen_filas = [
            {"concepto": "Unidades disponibles en inventario de bodega", "valor": resultado_inventario["resumen"]["unidades_disponibles"]},
            {"concepto": "Unidades no encontradas en la Maestra", "valor": int(df_no_encontradas[COL_DISPONIBLE].sum()) if not df_no_encontradas.empty else 0},
            {"concepto": "Unidades excluidas por filtro (género/tipo/clasificación/talla/referencia)", "valor": int(df_excluido_filtro[COL_DISPONIBLE].sum()) if not df_excluido_filtro.empty else 0},
            {"concepto": "Unidades ya autorizadas en la sábana anterior", "valor": int(df_ya_distribuido[COL_DISPONIBLE].sum()) if not df_ya_distribuido.empty else 0},
            {"concepto": "Unidades excluidas por curva de tallas incompleta", "valor": recorte_curva_incompleta},
            {"concepto": "Unidades autorizadas", "valor": int(df["Autorizado"].sum())},
            {"concepto": "Unidades recortadas por tope de SKU", "valor": recorte_sku},
            {"concepto": "Unidades recortadas por tope de tipo de prenda", "valor": recorte_tipo},
            {"concepto": "Unidades recortadas por tope de género", "valor": recorte_genero},
            {"concepto": "Unidades recortadas por tope total", "valor": recorte_total},
        ]
        pd.DataFrame(resumen_filas).to_excel(writer, sheet_name="Resumen", index=False)

        df_no_encontradas.to_excel(writer, sheet_name="No encontradas en Maestra", index=False)
        df_excluido_filtro.to_excel(writer, sheet_name="Excluido por filtro", index=False)
        df_ya_distribuido.to_excel(writer, sheet_name="Ya en sábana anterior", index=False)
        df_curva_incompleta.to_excel(writer, sheet_name="Curva de tallas incompleta", index=False)

        alertas_filas = list(resultado_maestra["alertas"])
        pd.DataFrame(alertas_filas).to_excel(writer, sheet_name="Alertas de datos", index=False)
    output.seek(0)

    resumen_pantalla = {
        "disponibles": resultado_inventario["resumen"]["unidades_disponibles"],
        "autorizadas": int(df["Autorizado"].sum()),
        "no_encontradas": int(df_no_encontradas[COL_DISPONIBLE].sum()) if not df_no_encontradas.empty else 0,
        "excluidas_filtro": int(df_excluido_filtro[COL_DISPONIBLE].sum()) if not df_excluido_filtro.empty else 0,
        "ya_en_sabana_anterior": int(df_ya_distribuido[COL_DISPONIBLE].sum()) if not df_ya_distribuido.empty else 0,
        "excluidas_curva_tallas": recorte_curva_incompleta,
        "recortadas_sku": recorte_sku,
        "recortadas_tipo_prenda": recorte_tipo,
        "recortadas_genero": recorte_genero,
        "recortadas_total": recorte_total,
    }

    return {"output": output, "resumen": resumen_pantalla}
