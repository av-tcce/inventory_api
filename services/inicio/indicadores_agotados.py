"""
Indicadores de Agotados y Necesidad del módulo "Inicio" (R-IND-01/02/03/04/05/06/07).

R-AGO-01: Agotados y Necesidad se calculan SIEMPRE con el día más reciente cargado en
tblAgotados; el filtro de Período (que solo afecta a Ventas) nunca entra aquí.

Portafolio = filas con MINIMO > 0, ESTADO = 'ACTIVA' (sin APERTURA, confirmado con el usuario
tras validar números reales), GRUPO IN ('TEXTIL'), CLASIFICACION_PROCESADA IN ('MTA', 'MTA-C',
'MTA-O', 'MTO-M'), e ISNULL(Exclusiones,'')<>'Excluir' / ISNULL(Aperturas,'')<>'Excluir' — misma
fórmula que ya usa `services/agotados_compare_service.py` (validada en vivo: reproduce exacto el
% de agotados del dashboard de referencia del usuario, con error 0 en cada formato). "Agotado" =
STOCK = 0 dentro de ese portafolio.

MARCA no existe en tblAgotados (confirmado en la Etapa 0): sale de PARAMETRIZACION, cruzado por
REFERENCIA. GENERO y TIPO_DE_PRENDA sí están directo en tblAgotados — no requieren join.

PAIS tampoco existe en tblAgotados — y tblAgotados SÍ trae operación de otros países (Chile,
Ecuador, Guatemala, Panamá, Perú: visto en la Etapa 1 al listar FORMATO), no es Colombia-only
como se asumió al principio. Para acotar a Colombia hay que cruzar con MAESTRA_ALMACENES, y el
cruce correcto es `a.CODALMACEN = m.EQ_COD2` (ambos 1:1 — EQ_COD2 es único, 1487 de 1487
verificado), NUNCA por `TIENDAS_II`: ese nombre de tienda SÍ se repite en MAESTRA_ALMACENES (98
nombres duplicados, p. ej. varias tiendas distintas llamadas "CASTILLA (Fr)"), así que un join
por TIENDAS_II multiplica filas y revienta todos los conteos/sumas.
"""
import pandas as pd

from services.inicio.db_helpers import cargar_config, dias_recientes_agotados, ejecutar_sql, fecha_mas_reciente_agotados

COLUMNAS_FILTRO_DIRECTO = {
    "formato": "a.FORMATO",
    "zona": "a.ZONA_VENTAS",
    "clima": "a.CLIMA",
    "genero": "a.GENERO",
    "tipo_prenda": "a.TIPO_DE_PRENDA",
}


def _filtro_sql(filtros: dict) -> tuple:
    """Devuelve (joins_sql, where_sql, params) a partir de los filtros activos. El join a
    MAESTRA_ALMACENES (por CODALMACEN=EQ_COD2) y el filtro de PAIS van SIEMPRE, los agregue o no
    `_condicion_base` — ver docstring del módulo. El join a PARAMETRIZACION (por REFERENCIA)
    solo se agrega cuando se filtra por marca. Listas vacías/None se ignoran."""
    filtros = filtros or {}
    where = []
    params = []
    joins = " LEFT JOIN MAESTRA_ALMACENES m ON a.CODALMACEN = m.EQ_COD2"

    marca = filtros.get("marca")
    if marca:
        joins += " LEFT JOIN PARAMETRIZACION p ON a.REFERENCIA = p.REFERENCIA"
        where.append(f"p.MARCA IN ({','.join('?' * len(marca))})")
        params.extend(marca)

    for clave, columna in COLUMNAS_FILTRO_DIRECTO.items():
        valores = filtros.get(clave)
        if valores:
            where.append(f"{columna} IN ({','.join('?' * len(valores))})")
            params.extend(valores)

    where_sql = (" AND " + " AND ".join(where)) if where else ""
    return joins, where_sql, params


def _condicion_base(filtros: dict, config: dict) -> tuple:
    """PAIS (siempre) + Portafolio (MINIMO > 0) + solo tiendas en los estados configurados
    (ACTIVA por defecto) + GRUPO/CLASIFICACION_PROCESADA/Exclusiones/Aperturas (misma fórmula
    que ya usa `services/agotados_compare_service.py`, validada en vivo: reproduce exacto el
    6.7% del dashboard de referencia) + filtros del usuario. `solo_portafolio_activo=False` en
    `filtros` quita el MINIMO > 0 (ver nota en get_agotados_general); el resto de condiciones de
    esta función definen qué es un SKU-tienda válido y no son togglables."""
    filtros = filtros or {}
    joins, where_extra, params_extra = _filtro_sql(filtros)
    estados = config["estados_tienda_activa"]
    grupos = config["grupo_portafolio"]
    clasificaciones = config["clasificacion_procesada_valida"]
    condiciones = [
        "m.PAIS = ?",
        f"a.ESTADO IN ({','.join('?' * len(estados))})",
        f"a.GRUPO IN ({','.join('?' * len(grupos))})",
        f"a.CLASIFICACION_PROCESADA IN ({','.join('?' * len(clasificaciones))})",
        "ISNULL(a.Exclusiones, '') <> 'Excluir'",
        "ISNULL(a.Aperturas, '') <> 'Excluir'",
    ]
    params = [config["pais"]] + list(estados) + list(grupos) + list(clasificaciones)

    if filtros.get("solo_portafolio_activo", True):
        condiciones.append("a.MINIMO > 0")

    condiciones_sql = " AND ".join(condiciones)
    return joins, f"{condiciones_sql}{where_extra}", params + params_extra


def get_tendencia_agotados(filtros: dict = None, dias: int = 8) -> list:
    """% Agotados de los `dias` más recientes cargados en tblAgotados (más antiguo primero),
    con el conteo de agotados/portafolio de cada día. Una sola consulta agrupada — no una por
    día — para no multiplicar el costo por `dias`. Filtra por RANGO de FECHA (sargable, usa el
    índice) y agrupa dentro de ese rango — nunca `CAST(FECHA AS DATE) IN (...)` suelto, que en
    una tabla de ~409M filas fuerza un escaneo completo (ver nota en `dias_recientes_agotados`)."""
    fechas = dias_recientes_agotados(dias)
    if not fechas:
        return []

    config = cargar_config()
    joins, condiciones, params_cond = _condicion_base(filtros, config)
    inicio = min(fechas)
    fin = max(fechas) + pd.Timedelta(days=1)
    query = f"""
        SELECT CAST(a.FECHA AS DATE) AS fecha,
               COUNT(*) AS total_portafolio,
               SUM(CASE WHEN a.STOCK = 0 THEN 1 ELSE 0 END) AS total_agotados
        FROM tblAgotados a
        {joins}
        WHERE a.FECHA >= ? AND a.FECHA < ? AND {condiciones}
        GROUP BY CAST(a.FECHA AS DATE)
    """
    params = [inicio, fin] + params_cond
    df = ejecutar_sql(query, params)
    if df.empty:
        return []

    df = df.sort_values("fecha")
    return [
        {
            "fecha": str(fila["fecha"]),
            "pct": round(float(fila["total_agotados"]) / fila["total_portafolio"] * 100, 2) if fila["total_portafolio"] else None,
            "agotados": int(fila["total_agotados"]),
            "portafolio": int(fila["total_portafolio"]),
        }
        for _, fila in df.iterrows()
    ]


def get_agotados_general(filtros: dict = None) -> dict:
    """R-IND-01 + variación (R-IND-03) + fecha del dato (R-AGO-01) + meta (R-IND-04)."""
    config = cargar_config()
    tendencia = get_tendencia_agotados(filtros, dias=2)
    if not tendencia:
        return {"pct": None, "agotados": 0, "portafolio": 0, "fecha_dato": None, "variacion_pts": None, "meta_pct": config["meta_agotados_pct"]}

    actual = tendencia[-1]
    anterior = tendencia[-2] if len(tendencia) > 1 else None
    variacion_pts = (
        round(actual["pct"] - anterior["pct"], 2)
        if actual["pct"] is not None and anterior and anterior["pct"] is not None
        else None
    )
    return {
        "pct": actual["pct"],
        "agotados": actual["agotados"],
        "portafolio": actual["portafolio"],
        "fecha_dato": actual["fecha"],
        "variacion_pts": variacion_pts,
        "meta_pct": config["meta_agotados_pct"],
    }


def get_agotados_por_formato(filtros: dict = None) -> list:
    """R-IND-02: igual que R-IND-01 agrupado por FORMATO (canal de tienda: MIC, LITTLE MIC,
    MOVIES-W, OUTLET MIC, OUTLET LITTLE MIC, OUTLET MOVIES — columna directa de tblAgotados, sin
    join adicional). Se agrupa por FORMATO y no por MARCA (línea de producto) porque así lo
    reporta el dashboard de referencia (`agotados_compare_service.py`) que el usuario ya usa."""
    config = cargar_config()
    fecha = fecha_mas_reciente_agotados()
    joins, condiciones, params_cond = _condicion_base(filtros, config)

    query = f"""
        SELECT a.FORMATO AS formato,
               COUNT(*) AS total_portafolio,
               SUM(CASE WHEN a.STOCK = 0 THEN 1 ELSE 0 END) AS total_agotados
        FROM tblAgotados a
        {joins}
        WHERE a.FECHA >= ? AND a.FECHA < ? AND {condiciones}
        GROUP BY a.FORMATO
        ORDER BY total_agotados DESC
    """
    params = [fecha, fecha + pd.Timedelta(days=1)] + params_cond
    df = ejecutar_sql(query, params)
    if df.empty:
        return []
    df["pct"] = (df["total_agotados"] / df["total_portafolio"] * 100).round(2)
    return df.rename(columns={"total_portafolio": "portafolio", "total_agotados": "agotados"}).to_dict("records")


def get_necesidad_general(filtros: dict = None) -> dict:
    """R-IND-05: Σ NECESIDAD del día más reciente cargado + nº de tiendas (TIENDAS_II
    distintas) con necesidad > 0, con variación vs. el día cargado anterior."""
    config = cargar_config()
    fechas = dias_recientes_agotados(2)
    if not fechas:
        return {"unidades": 0, "tiendas": 0, "fecha_dato": None, "variacion_pct": None}

    joins, condiciones, params_cond = _condicion_base(filtros, config)
    inicio = min(fechas)
    fin = max(fechas) + pd.Timedelta(days=1)
    query = f"""
        SELECT CAST(a.FECHA AS DATE) AS fecha,
               SUM(CASE WHEN a.NECESIDAD > 0 THEN a.NECESIDAD ELSE 0 END) AS unidades,
               COUNT(DISTINCT CASE WHEN a.NECESIDAD > 0 THEN a.TIENDAS_II END) AS tiendas
        FROM tblAgotados a
        {joins}
        WHERE a.FECHA >= ? AND a.FECHA < ? AND {condiciones}
        GROUP BY CAST(a.FECHA AS DATE)
    """
    params = [inicio, fin] + params_cond
    df = ejecutar_sql(query, params)
    if df.empty:
        return {"unidades": 0, "tiendas": 0, "fecha_dato": None, "variacion_pct": None}

    df = df.sort_values("fecha")
    actual = df.iloc[-1]
    variacion_pct = None
    if len(df) > 1:
        anterior = df.iloc[-2]
        if anterior["unidades"]:
            variacion_pct = round((actual["unidades"] - anterior["unidades"]) / anterior["unidades"] * 100, 1)

    return {
        "unidades": int(actual["unidades"]),
        "tiendas": int(actual["tiendas"]),
        "fecha_dato": str(actual["fecha"]),
        "variacion_pct": variacion_pct,
    }


def get_necesidad_por_formato(filtros: dict = None) -> list:
    """R-IND-06: Σ NECESIDAD por FORMATO (canal de tienda, no marca/línea de producto — ver nota
    en get_agotados_por_formato) y % del total."""
    config = cargar_config()
    fecha = fecha_mas_reciente_agotados()
    joins, condiciones, params_cond = _condicion_base(filtros, config)

    query = f"""
        SELECT a.FORMATO AS formato,
               SUM(CASE WHEN a.NECESIDAD > 0 THEN a.NECESIDAD ELSE 0 END) AS unidades
        FROM tblAgotados a
        {joins}
        WHERE a.FECHA >= ? AND a.FECHA < ? AND {condiciones}
        GROUP BY a.FORMATO
        ORDER BY unidades DESC
    """
    params = [fecha, fecha + pd.Timedelta(days=1)] + params_cond
    df = ejecutar_sql(query, params)
    if df.empty:
        return []
    total = df["unidades"].sum()
    df["pct_del_total"] = (df["unidades"] / total * 100).round(1) if total else 0
    return df.to_dict("records")


def get_necesidad_cubrible(filtros: dict = None) -> dict:
    """
    R-IND-07: de las unidades de NECESIDAD, qué % tiene disponible COMPLETO / PARCIAL / SIN
    disponible en bodega+tránsito, usando tblAgotados.STOCKTOTAL_inventario (confirmado en la
    Etapa 0: viene poblado en el 100% de las filas con NECESIDAD > 0 del día más reciente).
    """
    config = cargar_config()
    fecha = fecha_mas_reciente_agotados()
    joins, condiciones, params_cond = _condicion_base(filtros, config)

    query = f"""
        SELECT
            SUM(CASE WHEN a.STOCKTOTAL_inventario >= a.NECESIDAD THEN a.NECESIDAD ELSE 0 END) AS completo,
            SUM(CASE WHEN a.STOCKTOTAL_inventario > 0 AND a.STOCKTOTAL_inventario < a.NECESIDAD THEN a.NECESIDAD ELSE 0 END) AS parcial,
            SUM(CASE WHEN ISNULL(a.STOCKTOTAL_inventario, 0) = 0 THEN a.NECESIDAD ELSE 0 END) AS sin_disponible
        FROM tblAgotados a
        {joins}
        WHERE a.FECHA >= ? AND a.FECHA < ? AND a.NECESIDAD > 0 AND {condiciones}
    """
    params = [fecha, fecha + pd.Timedelta(days=1)] + params_cond
    df = ejecutar_sql(query, params)
    if df.empty or df["completo"].iloc[0] is None:
        return {"completo": 0, "parcial": 0, "sin_disponible": 0, "completo_pct": 0, "parcial_pct": 0, "sin_disponible_pct": 0}

    completo = int(df["completo"].iloc[0] or 0)
    parcial = int(df["parcial"].iloc[0] or 0)
    sin_disponible = int(df["sin_disponible"].iloc[0] or 0)
    total = completo + parcial + sin_disponible
    return {
        "completo": completo, "parcial": parcial, "sin_disponible": sin_disponible,
        "completo_pct": round(completo / total * 100, 1) if total else 0,
        "parcial_pct": round(parcial / total * 100, 1) if total else 0,
        "sin_disponible_pct": round(sin_disponible / total * 100, 1) if total else 0,
    }


def get_opciones_filtro() -> dict:
    """Valores disponibles para la barra de filtros (R-FIL-01/03): FORMATO/ZONA/CLIMA/GENERO/
    TIPO_DE_PRENDA salen de tblAgotados del día más reciente cargado, acotados a Colombia
    (join a MAESTRA_ALMACENES por CODALMACEN=EQ_COD2 — ver nota de PAIS en el docstring del
    módulo); MARCA sale de PARAMETRIZACION (tabla chica, ~49k filas)."""
    config = cargar_config()
    fecha = fecha_mas_reciente_agotados()
    fin = fecha + pd.Timedelta(days=1)
    joins, condiciones, params_cond = _condicion_base({}, config)
    query = f"""
        SELECT DISTINCT a.FORMATO AS formato, a.ZONA_VENTAS AS zona, a.CLIMA AS clima,
               a.GENERO AS genero, a.TIPO_DE_PRENDA AS tipo_prenda
        FROM tblAgotados a
        {joins}
        WHERE a.FECHA >= ? AND a.FECHA < ? AND {condiciones}
    """
    df = ejecutar_sql(query, [fecha, fin] + params_cond)
    marcas = ejecutar_sql("SELECT DISTINCT MARCA FROM PARAMETRIZACION WHERE MARCA IS NOT NULL")

    def _limpio(serie):
        return sorted({str(v).strip() for v in serie.dropna() if str(v).strip()})

    return {
        "formato": _limpio(df["formato"]) if not df.empty else [],
        "zona": _limpio(df["zona"]) if not df.empty else [],
        "clima": _limpio(df["clima"]) if not df.empty else [],
        "genero": _limpio(df["genero"]) if not df.empty else [],
        "tipo_prenda": _limpio(df["tipo_prenda"]) if not df.empty else [],
        "marca": _limpio(marcas["MARCA"]) if not marcas.empty else [],
    }
