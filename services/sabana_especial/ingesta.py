"""Ingesta de las 3 fuentes del motor de Sábana especial PT100 (SPEC_SABANA_ESPECIAL.md, sección 3).

Fuente A: archivo de logística (detalle de contenedores) subido por el usuario.
Fuente B: Maestra de descuentos textil (.xlsb) subida por el usuario.
Fuente C: MAESTRA_ALMACENES (SQL); aquí se recibe ya como DataFrame (`df_almacenes`) para que el
motor sea una función pura de pandas, probable sin SQL real (R-OBJ: "sin UI ni Flask"; sección 10:
la prueba de oro corre "sin SQL, leyendo el CSV").
"""
import hashlib
import io

import pandas as pd

from services.sabana_especial.texto import normalizar

_cache_fuente_b: dict[str, dict] = {}


# ---------------------------------------------------------------------------
# Fuente A — detalle de contenedores
# ---------------------------------------------------------------------------

def leer_fuente_a(contenido: bytes, config: dict) -> dict:
    """R-ING-01. Lee la hoja de Fuente A, valida encabezados obligatorios por nombre (nunca por
    posición). Si un encabezado no coincide exacto pero hay un único equivalente evidente
    (mismo texto normalizado), se acepta y se reporta como alerta; si falta sin equivalente, se
    detiene con un error claro."""
    cfg = config["fuente_a"]
    hoja_esperada = cfg["hoja"]
    obligatorias = cfg["columnas_obligatorias"]

    xls = pd.ExcelFile(io.BytesIO(contenido))
    hoja = hoja_esperada if hoja_esperada in xls.sheet_names else _buscar_hoja_por_encabezados(xls, obligatorias)
    if hoja is None:
        raise ValueError(
            f"No se encontró en el archivo una hoja llamada '{hoja_esperada}' ni ninguna otra "
            f"con los encabezados obligatorios {obligatorias}."
        )

    df = pd.read_excel(xls, sheet_name=hoja, dtype=str)
    df, alertas_encabezado = _resolver_encabezados(df, obligatorias)

    df = df.copy()
    df["Cantidad"] = pd.to_numeric(df["Cantidad"], errors="coerce").fillna(0).astype(int)
    for col in ["Código de barras", "Referencia", "Talla", "Color", "Contenedor", "Descripción"]:
        df[col] = df[col].astype(str).str.strip()

    return {"df": df, "hoja": hoja, "alertas": alertas_encabezado}


def _buscar_hoja_por_encabezados(xls: pd.ExcelFile, columnas: list[str]) -> str | None:
    columnas_norm = {normalizar(c) for c in columnas}
    for nombre in xls.sheet_names:
        encabezados = {normalizar(c) for c in pd.read_excel(xls, sheet_name=nombre, nrows=0).columns}
        if columnas_norm <= encabezados:
            return nombre
    return None


def _resolver_encabezados(df: pd.DataFrame, obligatorias: list[str]) -> tuple[pd.DataFrame, list[dict]]:
    alertas = []
    columnas_reales = {normalizar(c): c for c in df.columns}
    faltantes = []
    renombres = {}
    for esperada in obligatorias:
        if esperada in df.columns:
            continue
        equivalente = columnas_reales.get(normalizar(esperada))
        if equivalente is not None:
            renombres[equivalente] = esperada
            alertas.append({
                "tipo": "Encabezado normalizado",
                "esperado": esperada,
                "encontrado": equivalente,
            })
        else:
            faltantes.append(esperada)
    if faltantes:
        raise ValueError(f"Faltan columnas obligatorias en el archivo de logística: {faltantes}")
    if renombres:
        df = df.rename(columns=renombres)
    return df, alertas


# ---------------------------------------------------------------------------
# Fuente B — Maestra de descuentos textil
# ---------------------------------------------------------------------------

def _engine_por_nombre(nombre_archivo: str | None) -> str:
    nombre = (nombre_archivo or "").strip().lower()
    return "pyxlsb" if nombre.endswith(".xlsb") else "openpyxl"


def leer_fuente_b(contenido: bytes, config: dict, nombre_archivo: str | None = None) -> dict:
    """R-ING-02/03. Lee la Maestra desde la hoja 'MAESTRA' (comparación sin mayúsculas), columnas
    por nombre admitiendo alias (p. ej. REFERENCIA o REF), normaliza y deduplica REFERENCIA."""
    hash_archivo = hashlib.sha256(contenido).hexdigest()
    if hash_archivo in _cache_fuente_b:
        return _cache_fuente_b[hash_archivo]

    cfg = config["fuente_b"]
    columnas_candidatas: dict[str, list[str]] = cfg["columnas_candidatas"]
    opcionales = set(cfg.get("columnas_opcionales", []))
    engine = _engine_por_nombre(nombre_archivo)

    hoja_real = _nombre_hoja_insensible(contenido, cfg["hoja"], engine)

    # Una sola lectura de la fila de encabezados (streaming, pocas filas) para resolver qué
    # variante de cada columna (p. ej. REFERENCIA o REF) está realmente presente, y UNA sola
    # lectura completa de la hoja con esas columnas resueltas — nunca una lectura del archivo de
    # ~67 MB por columna.
    df_encabezados = pd.read_excel(io.BytesIO(contenido), sheet_name=hoja_real, header=None, nrows=15, engine=engine)
    header_idx, encabezados_norm = None, None
    for i, row in df_encabezados.iterrows():
        valores = {normalizar(v): v for v in row.tolist()}
        if any(normalizar(v) in valores for variantes in columnas_candidatas.values() for v in variantes):
            header_idx, encabezados_norm = i, valores
            break

    presentes: dict[str, str] = {}
    for destino, variantes in columnas_candidatas.items():
        encontrada = next((encabezados_norm.get(normalizar(v)) for v in variantes if normalizar(v) in (encabezados_norm or {})), None)
        if encontrada is not None:
            presentes[destino] = encontrada
        elif destino not in opcionales:
            raise ValueError(
                f"No se encontró en la Maestra de Descuentos ninguna columna de {variantes} "
                f"(requerida como '{destino}')."
            )

    if not presentes:
        raise ValueError(
            f"No se encontró la fila de encabezado de la Maestra de Descuentos (se revisaron las "
            f"primeras 15 filas de la hoja '{hoja_real}')."
        )

    df_raw = pd.read_excel(
        io.BytesIO(contenido), sheet_name=hoja_real, header=header_idx,
        usecols=list(presentes.values()), engine=engine,
    )
    df = pd.DataFrame({destino: df_raw[variante] for destino, variante in presentes.items()})
    alertas = []
    for destino in columnas_candidatas:
        if destino not in df.columns:
            df[destino] = None

    for col in df.columns:
        df[col] = df[col].map(normalizar)
    df["referencia"] = df["referencia"].map(normalizar)

    # R-ING-03: REFERENCIA duplicada con atributos distintos -> reportar, usar la primera.
    columnas_comparar = [c for c in df.columns if c != "referencia"]
    conteos = df.groupby("referencia").size()
    for ref in conteos[conteos > 1].index:
        if not ref:
            continue
        grupo = df[df["referencia"] == ref]
        distintas = grupo[columnas_comparar].drop_duplicates()
        if len(distintas) > 1:
            alertas.append({
                "tipo": "REFERENCIA duplicada con datos distintos en la Maestra de Descuentos",
                "referencia": ref,
                "filas": int(len(grupo)),
            })

    df_maestra = df.drop_duplicates(subset="referencia", keep="first").reset_index(drop=True)

    resultado = {"df_maestra": df_maestra, "alertas": alertas, "hash": hash_archivo}
    _cache_fuente_b[hash_archivo] = resultado
    return resultado


def _nombre_hoja_insensible(contenido: bytes, hoja_esperada: str, engine: str) -> str:
    """Si ninguna hoja se llama `hoja_esperada` (ni con otras mayúsculas/espacios), se usa la
    primera hoja del libro en su lugar — el usuario sube este archivo, puede traer la hoja
    correcta con otro nombre."""
    xls = pd.ExcelFile(io.BytesIO(contenido), engine=engine)
    objetivo = normalizar(hoja_esperada)
    for nombre in xls.sheet_names:
        if normalizar(nombre) == objetivo:
            return nombre
    if xls.sheet_names:
        return xls.sheet_names[0]
    raise ValueError(f"No se encontró una hoja llamada '{hoja_esperada}' en la Maestra de Descuentos.")


def limpiar_cache_fuente_b():
    """Solo para pruebas: vacía el caché de Maestras ya procesadas."""
    _cache_fuente_b.clear()


# ---------------------------------------------------------------------------
# Fuente C — MAESTRA_ALMACENES
# ---------------------------------------------------------------------------

def preparar_almacenes(df_almacenes: pd.DataFrame, config: dict, homologacion: dict) -> dict:
    """R-ING-08/09/10/11. Recibe el DataFrame crudo de MAESTRA_ALMACENES (ya filtrado por
    ESTADO/PAIS/FORMATO en el SELECT de origen) y añade PRIORIDAD, GRUPO_TIENDA y el chequeo de
    homologación de género. No aplica la consulta SQL: eso es responsabilidad del llamador."""
    minimos = ["EQ_COD2", "TIENDAS_II", "FORMATO", "GENERO", "RANK_VTA", "NOTAS", "CLIMA"]
    faltantes = [c for c in minimos if c not in df_almacenes.columns]
    if faltantes:
        raise ValueError(f"Faltan columnas mínimas de MAESTRA_ALMACENES: {faltantes}")

    df = df_almacenes.copy()
    for col in ["EQ_COD2", "TIENDAS_II", "FORMATO", "GENERO", "CLIMA"]:
        df[col] = df[col].map(normalizar)

    cfg_prioridad = config["prioridad"]
    es_outlet = df["FORMATO"].str.startswith(cfg_prioridad["formato_outlet_prefijo"])
    es_unico = (
        df["TIENDAS_II"].str.contains(cfg_prioridad["tiendas_ii_contiene"], na=False)
        | (df["TIENDAS_II"] == normalizar(cfg_prioridad["tiendas_ii_exacto"]))
    )
    # R-ING-09: Prioridad 1 solo para OUTLET + (contiene 'UNICO' o es 'OUTLET MAYORCA'); 2 en
    # cualquier otro caso (incluidas todas las tiendas ESTELARES).
    df["PRIORIDAD"] = ((es_outlet & es_unico).map({True: 1, False: 2})).astype(int)

    cfg_grupo = config["grupo_tienda"]
    # R-ING-10
    df["GRUPO_TIENDA"] = df["FORMATO"].str.startswith(cfg_grupo["formato_outlet_prefijo"]).map(
        {True: "OUTLETS", False: "ESTELARES"}
    )

    # R-ING-11: géneros de tienda sin homologar.
    generos_homologados = set(homologacion["homologacion"].keys()) | {
        item["genero_tienda"] for item in homologacion.get("agregadas", [])
    }
    generos_presentes = set(df["GENERO"].unique()) - {""}
    generos_sin_homologar = sorted(generos_presentes - generos_homologados)
    tiendas_afectadas = (
        df.loc[df["GENERO"].isin(generos_sin_homologar), ["EQ_COD2", "TIENDAS_II", "GENERO"]]
        .to_dict("records")
        if generos_sin_homologar else []
    )

    return {
        "df_almacenes": df,
        "generos_sin_homologar": generos_sin_homologar,
        "tiendas_sin_homologar": tiendas_afectadas,
    }
