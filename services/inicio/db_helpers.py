"""
Infraestructura compartida del módulo "Inicio" (home de indicadores):
- `ejecutar_sql`: conexión de solo lectura con `SET DEADLOCK_PRIORITY LOW` y reintento
  automático ante deadlock o timeout de consulta (error 1205 / HYT00 de SQL Server) — R-REN-04.
  Registra el tiempo de cada consulta en log — R-REN-05.
- `obtener_o_calcular`: caché en memoria por (bloque, filtros) con vencimiento configurable —
  R-REN-02. "Actualizar" en el encabezado la invalida entera (`invalidar_cache`).
- `cargar_config` / `guardar_config`: data/inicio_config.json (meta de agotados, umbrales de
  cobertura, etc.), mismo patrón que services/pt100_config_service.py.

Todo el acceso a SQL Server del módulo pasa por aquí: ningún indicador abre su propia conexión.
"""
import json
import logging
import threading
import time
from pathlib import Path

import pandas as pd
import pyodbc

from config import settings

RUTA_CONFIG = Path(__file__).resolve().parent.parent.parent / "data" / "inicio_config.json"

logger = logging.getLogger("inicio")

_cache_lock = threading.Lock()
_cache: dict = {}  # clave -> (expira_epoch, valor)


def cargar_config() -> dict:
    with open(RUTA_CONFIG, encoding="utf-8") as f:
        return json.load(f)


def guardar_config(config: dict):
    with open(RUTA_CONFIG, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def invalidar_cache():
    """Botón 'Actualizar' del encabezado de Inicio: vacía toda la caché de todos los bloques."""
    with _cache_lock:
        _cache.clear()


def obtener_o_calcular(clave: str, calcular, ttl_segundos: int = None):
    """Caché en memoria por `clave` (el caller ya serializa bloque+filtros en ella). `calcular`
    (un callable sin argumentos) solo se ejecuta si no hay valor en caché o ya venció."""
    ahora = time.time()
    with _cache_lock:
        entrada = _cache.get(clave)
    if entrada is not None and ahora < entrada[0]:
        return entrada[1]

    valor = calcular()

    if ttl_segundos is None:
        ttl_segundos = cargar_config().get("cache_ttl_segundos", 900)
    with _cache_lock:
        _cache[clave] = (ahora + ttl_segundos, valor)
    return valor


def ejecutar_sql(query: str, params: tuple = (), server: str = "default", reintentos: int = 2) -> pd.DataFrame:
    """
    Ejecuta `query` (solo lectura) contra la base `server` ("default" = INTELIGENCIA).
    `SET DEADLOCK_PRIORITY LOW` reduce la chance de que esta consulta sea la elegida como
    víctima... en realidad la AUMENTA a propósito: ante contención con la carga ETL, preferimos
    que falle (y reintente) esta consulta de lectura antes que tumbar la carga de datos.
    Reintenta una vez automáticamente si el error es un deadlock (1205) O un timeout de
    consulta (HYT00/'tiempo de espera') — en pruebas contra la base real, la contención con el
    ETL se vio tanto como deadlock explícito como como timeout simple (la misma consulta que
    falló a los 20s tardó 9.6s al reintentarla manualmente segundos después). Cualquier otro
    error sube de inmediato.
    """
    ultimo_error = None
    for intento in range(reintentos + 1):
        conn = None
        t0 = time.time()
        try:
            conn = pyodbc.connect(settings.get_connection_string(server), timeout=10)
            conn.timeout = 30
            conn.cursor().execute("SET DEADLOCK_PRIORITY LOW")
            df = pd.read_sql(query, conn, params=params)
            logger.info("query OK en %.2fs (intento %d/%d): %s", time.time() - t0, intento + 1, reintentos + 1, query.strip()[:120])
            return df
        except Exception as exc:
            ultimo_error = exc
            texto_error = str(exc)
            es_reintentable = "1205" in texto_error or "HYT00" in texto_error or "tiempo de espera" in texto_error.lower()
            logger.warning("query FALLÓ en %.2fs (intento %d/%d, reintentable=%s): %s", time.time() - t0, intento + 1, reintentos + 1, es_reintentable, exc)
            if not es_reintentable or intento >= reintentos:
                raise
        finally:
            if conn:
                conn.close()
    raise ultimo_error  # pragma: no cover - inalcanzable, el raise de arriba siempre corta antes


def fecha_mas_reciente_agotados() -> "pd.Timestamp":
    """R-AGO-01: Agotados y Necesidad SIEMPRE usan el día más reciente cargado en tblAgotados,
    nunca "hoy" a secas (si la carga del día no ha corrido, cae al último día disponible)."""
    df = ejecutar_sql("SELECT MAX(FECHA) AS f FROM tblAgotados")
    return df["f"].iloc[0]


def dias_recientes_agotados(n: int) -> list:
    """
    Los `n` días más recientes con carga en tblAgotados (para la tendencia R-IND-03), más
    reciente primero. tblAgotados tiene ~409M filas totales (medido en la Etapa 0): un
    `SELECT DISTINCT ... ORDER BY ...` sin acotar por rango cae en un escaneo completo y no
    termina (lo vimos en pruebas: >20s y timeout). En cambio, se filtra primero por un RANGO de
    `FECHA` (comparación directa sobre la columna, sin CAST, así sí usa el índice de FECHA) que
    cubre de sobra `n` días hábiles con margen para huecos de carga, y solo ahí se saca el
    DISTINCT — sobre un subconjunto acotado, no sobre toda la tabla.

    Con todo y el filtro de rango, en pruebas reales esto tardó varios segundos (tabla enorme,
    aunque el filtro sea sargable): queda cacheado 15 min (ver `obtener_o_calcular`), pero si en
    producción resulta muy lento, la solución real es la vista/tabla resumen diaria que pide
    R-REN-03 (pendiente de tu aprobación para crearla).
    """
    fecha_max = ejecutar_sql("SELECT MAX(FECHA) AS f FROM tblAgotados")["f"].iloc[0]
    margen_dias = max(int(n) + 4, 10)  # unos días de más por si hay huecos de carga (festivos, etc.)
    inicio = fecha_max - pd.Timedelta(days=margen_dias)
    fin = fecha_max + pd.Timedelta(days=1)
    df = ejecutar_sql(
        "SELECT DISTINCT CAST(FECHA AS DATE) AS f FROM tblAgotados WHERE FECHA >= ? AND FECHA < ? ORDER BY f DESC",
        (inicio, fin),
    )
    return list(df["f"].head(int(n)))
