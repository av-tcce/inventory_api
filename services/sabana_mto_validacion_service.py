import io
import time
import uuid

import pandas as pd

# Cache en memoria de las sesiones de validación cargadas (token -> {df, created}).
# Es un proceso único (python main.py), por eso basta con un dict en memoria; no se
# necesita Redis ni persistencia en disco para esta validación manual de un solo usuario.
_CACHE: dict[str, dict] = {}
_CACHE_TTL_SECONDS = 3600

REQUIRED_COLUMNS = [
    'REFERENCIA', 'COID', 'ID', 'MINIMO', 'SEG',
    'GENERO', 'TIPO DE PRENDA', 'TIENDAS_II', 'FORMATO', 'CLIMA', 'GENERO_TIENDA',
]


def _limpiar_cache():
    ahora = time.time()
    expirados = [token for token, entry in _CACHE.items() if ahora - entry['created'] > _CACHE_TTL_SECONDS]
    for token in expirados:
        _CACHE.pop(token, None)


def cargar_para_validacion(excel_content: bytes) -> dict:
    """
    Lee la hoja 'BD' generada por Consolidado Sabana MTO y arma una matriz
    Referencia x Tienda = Unidades, agrupada por SEG (segmentación), para
    revisión visual/manual de a qué tiendas va realmente cada referencia.
    """
    try:
        df = pd.read_excel(io.BytesIO(excel_content), sheet_name='BD', header=0)
    except ValueError as exc:
        raise ValueError(
            "El archivo no tiene una hoja 'BD'. Debe ser el Excel generado por Consolidado Sabana MTO."
        ) from exc

    df.columns = [str(c).strip() for c in df.columns]

    faltantes = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if faltantes:
        raise ValueError(
            f"El archivo no tiene la estructura esperada de Sabana MTO (hoja BD). Faltan columnas: {faltantes}"
        )

    df['SEG'] = df['SEG'].fillna('SIN SEGMENTACIÓN').astype(str).str.strip().replace('', 'SIN SEGMENTACIÓN')
    df['REFERENCIA'] = df['REFERENCIA'].astype(str).str.strip()
    df['COID'] = df['COID'].astype(str).str.strip()
    df['MINIMO'] = pd.to_numeric(df['MINIMO'], errors='coerce').fillna(0)

    _limpiar_cache()
    token = str(uuid.uuid4())
    _CACHE[token] = {'df': df, 'created': time.time()}

    segmentos = []
    for seg, grupo in df.groupby('SEG'):
        referencias_df = grupo.groupby('REFERENCIA', as_index=False).agg(
            GENERO=('GENERO', 'first'),
            TIPO_DE_PRENDA=('TIPO DE PRENDA', 'first'),
            LICENCIA=('LICENCIA', 'first') if 'LICENCIA' in grupo.columns else ('REFERENCIA', 'first'),
            TOTAL_UNIDADES=('MINIMO', 'sum'),
        )
        referencias_df = referencias_df.sort_values('TOTAL_UNIDADES', ascending=False)

        tiendas_df = grupo.groupby('COID', as_index=False).agg(
            TIENDA=('TIENDAS_II', 'first'),
            FORMATO=('FORMATO', 'first'),
            CLIMA=('CLIMA', 'first'),
            GENERO_TIENDA=('GENERO_TIENDA', 'first'),
            TOTAL_UNIDADES=('MINIMO', 'sum'),
        )
        tiendas_df = tiendas_df.sort_values('COID')

        matriz = grupo.groupby(['REFERENCIA', 'COID'])['MINIMO'].sum().reset_index()
        celdas: dict[str, dict[str, float]] = {}
        for fila in matriz.itertuples(index=False):
            if fila.MINIMO <= 0:
                continue
            celdas.setdefault(fila.REFERENCIA, {})[fila.COID] = float(fila.MINIMO)

        segmentos.append({
            'seg': seg,
            'total_unidades': float(grupo['MINIMO'].sum()),
            'referencias': referencias_df.to_dict('records'),
            'tiendas': tiendas_df.to_dict('records'),
            'celdas': celdas,
        })

    segmentos.sort(key=lambda s: -s['total_unidades'])

    return {'token': token, 'segmentos': segmentos}


def exportar_validacion(token: str, exclusiones: list[dict]) -> io.BytesIO:
    """
    Reconstruye el Excel final de Sabana MTO (misma estructura de la hoja BD original)
    excluyendo las combinaciones Referencia+Tienda que el usuario marcó como "no va"
    durante la revisión manual.
    """
    _limpiar_cache()
    entry = _CACHE.get(token)
    if entry is None:
        raise ValueError(
            "La sesión de validación expiró o no existe. Vuelve a cargar el archivo de Sabana MTO."
        )

    df = entry['df'].copy()

    if exclusiones:
        pares_excluir = {
            (str(e.get('referencia', '')).strip(), str(e.get('coid', '')).strip())
            for e in exclusiones
        }
        pares_fila = list(zip(df['REFERENCIA'], df['COID']))
        mascara_excluir = [par in pares_excluir for par in pares_fila]
        df = df[~pd.Series(mascara_excluir, index=df.index)]

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
        df.to_excel(writer, sheet_name='BD', index=False)
    output.seek(0)
    return output
