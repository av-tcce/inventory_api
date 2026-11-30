import hashlib
import io
import re
import time
import uuid

import pandas as pd

from services.sabana_shared import resolver_nombre_hoja

# Cache en memoria de las sesiones de validación cargadas (token -> {df, created, hash}).
# Es un proceso único (python main.py), por eso basta con un dict en memoria; no se
# necesita Redis ni persistencia en disco para esta validación manual de un solo usuario.
_CACHE: dict[str, dict] = {}
_CACHE_TTL_SECONDS = 8 * 3600  # 8 horas

REQUIRED_COLUMNS = [
    'REFERENCIA', 'COID', 'ID', 'MINIMO', 'SEG', 'TALLA', 'COLOR', 'ESTADO',
    'GENERO', 'TIPO DE PRENDA', 'TIENDAS_II', 'FORMATO', 'CLIMA', 'GENERO_TIENDA',
    'MUEBLES', 'TOP_VENTA', 'ZONA_VENTAS',
]

# Clave de detalle de una fila de la hoja BD, en el orden que se usa en claves internas,
# tablas de auditoría y exclusiones. No confundir con el orden de columnas del Excel original,
# que se preserva tal cual viene (ver exportar_validacion).
CLAVE_DETALLE = ('SEG', 'COID', 'REFERENCIA', 'TALLA', 'COLOR')

# DATO con el que quedan marcadas las filas que la validación contra público objetivo agrega
# como "Asignar" (Etapa 4) — constante para poder cambiarla en un solo lugar.
AJUSTE_VALIDACION_DATO = 'AJUSTE VALIDACION'

# Columnas cuyo valor, al crear una fila nueva por "Asignar", viene de la TIENDA destino (no de
# la referencia). Todo lo demás (excepto REFERENCIA/TALLA/COLOR/COID/ID/MINIMO/SEG/DATO, que se
# fijan explícitamente) se copia de otra fila existente de la misma REFERENCIA+COLOR.
_COLUMNAS_TIENDA_EN_FILA = ('TIENDAS_II', 'FORMATO', 'ESTADO', 'ZONA_VENTAS', 'GENERO_TIENDA', 'CLIMA', 'TOP_VENTA', 'MUEBLES')
_COLUMNAS_FIJAS_ASIGNACION = ('REFERENCIA', 'TALLA', 'COLOR', 'COID', 'ID', 'MINIMO', 'SEG', 'DATO')


def _limpiar_cache():
    ahora = time.time()
    expirados = [token for token, entry in _CACHE.items() if ahora - entry['created'] > _CACHE_TTL_SECONDS]
    for token in expirados:
        _CACHE.pop(token, None)


def _normalizar_texto(serie: pd.Series, default: str = 'SIN DATO', guion_a_default: bool = False) -> pd.Series:
    serie = serie.fillna(default).astype(str).str.strip().replace('', default)
    if guion_a_default:
        serie = serie.replace('-', default)
    return serie


def _clave_fila(fila) -> tuple:
    return tuple(getattr(fila, col) for col in CLAVE_DETALLE)


# "EXPLORERS CDORES - EXPLORERS BABY - MULTIPACK" -> 3 muebles individuales. Un solo "-" (ya
# normalizado a 'SIN DATO' en _normalizar_texto) significa "sin mueble", no una lista vacía.
def _dividir_muebles(valor: str) -> list[str]:
    if not valor or valor == 'SIN DATO':
        return ['SIN DATO']
    partes = [p.strip() for p in re.split(r'\s+-\s+', valor) if p.strip()]
    return partes or ['SIN DATO']


def _construir_base_tiendas(df: pd.DataFrame) -> list[dict]:
    """
    Una fila por COID único de TODA la hoja BD (no por segmentación): es el universo completo
    de tiendas contra el que se evalúa el público objetivo de la Etapa 4, incluidas tiendas que
    en una SEG concreta no tengan todavía ninguna fila (por eso no alcanza con `tiendas` por
    segmento, que solo conoce las que ya reciben algo en esa SEG).
    """
    base = df.groupby('COID', as_index=False).agg(
        TIENDA=('TIENDAS_II', 'first'),
        FORMATO=('FORMATO', 'first'),
        CLIMA=('CLIMA', 'first'),
        GENERO_TIENDA=('GENERO_TIENDA', 'first'),
        MUEBLES=('MUEBLES', 'first'),
        TOP_VENTA=('TOP_VENTA', 'first'),
        ESTADO=('ESTADO', 'first'),
        ZONA_VENTAS=('ZONA_VENTAS', 'first'),
    )
    base['MUEBLES_LISTA'] = base['MUEBLES'].apply(_dividir_muebles)
    base = base.sort_values('COID')
    return base.to_dict('records')


def _construir_compatibilidad(df: pd.DataFrame) -> dict:
    """
    Sugerencia de compatibilidad GENERO (de producto) -> GENERO_TIENDA / FORMATO, calculada
    observando qué combinaciones ya coexisten en el archivo. Es solo la sugerencia inicial: el
    analista la revisa y ajusta en "Configuración del módulo" (Etapa 4, punto 3).
    """
    por_genero_tienda = {
        genero: sorted(grupo['GENERO_TIENDA'].unique().tolist())
        for genero, grupo in df.groupby('GENERO')
    }
    por_formato = {
        genero: sorted(grupo['FORMATO'].unique().tolist())
        for genero, grupo in df.groupby('GENERO')
    }
    return {'genero_tienda': por_genero_tienda, 'formato': por_formato}


def _construir_payload(df: pd.DataFrame, token: str, hash_archivo: str, creado: float) -> dict:
    segmentos = []
    for seg, grupo in df.groupby('SEG'):
        referencias_df = grupo.groupby('REFERENCIA', as_index=False).agg(
            GENERO=('GENERO', 'first'),
            TIPO_DE_PRENDA=('TIPO DE PRENDA', 'first'),
            LICENCIA=('LICENCIA', 'first') if 'LICENCIA' in grupo.columns else ('REFERENCIA', 'first'),
            OUTLET=('OUTLET', 'first') if 'OUTLET' in grupo.columns else ('REFERENCIA', 'first'),
            CLASIFICACION_LINE_PLAN=('CLASIFICACIÓN LINE PLAN', 'first') if 'CLASIFICACIÓN LINE PLAN' in grupo.columns else ('REFERENCIA', 'first'),
            TOTAL_UNIDADES=('MINIMO', 'sum'),
        )
        referencias_df = referencias_df.sort_values('TOTAL_UNIDADES', ascending=False)

        tiendas_df = grupo.groupby('COID', as_index=False).agg(
            TIENDA=('TIENDAS_II', 'first'),
            FORMATO=('FORMATO', 'first'),
            CLIMA=('CLIMA', 'first'),
            GENERO_TIENDA=('GENERO_TIENDA', 'first'),
            MUEBLES=('MUEBLES', 'first'),
            TOP_VENTA=('TOP_VENTA', 'first'),
            ESTADO=('ESTADO', 'first'),
            ZONA_VENTAS=('ZONA_VENTAS', 'first'),
            TOTAL_UNIDADES=('MINIMO', 'sum'),
        )
        # Lista de muebles individuales (MUEBLES puede traer varios separados por " - "), para
        # poder filtrar por un mueble puntual sin perder el texto combinado original.
        tiendas_df['MUEBLES_LISTA'] = tiendas_df['MUEBLES'].apply(_dividir_muebles)
        tiendas_df = tiendas_df.sort_values('COID')

        # celdas[REFERENCIA][COID] = { total, detalle: [{talla, color, minimo}, ...] }
        # El detalle por talla+color se guarda para que una exclusión siempre pueda resolverse
        # a la clave completa SEG+COID+REFERENCIA+TALLA+COLOR, aunque la matriz muestre el
        # total agregado por celda (Referencia x Tienda).
        matriz = grupo.groupby(['REFERENCIA', 'COID', 'TALLA', 'COLOR'], as_index=False).agg(
            MINIMO=('MINIMO', 'sum'), DATO=('DATO', 'first'),
        )
        celdas: dict[str, dict[str, dict]] = {}
        for fila in matriz.itertuples(index=False):
            if fila.MINIMO <= 0:
                continue
            celda = celdas.setdefault(fila.REFERENCIA, {}).setdefault(fila.COID, {'total': 0.0, 'detalle': []})
            celda['total'] += float(fila.MINIMO)
            celda['detalle'].append({'talla': fila.TALLA, 'color': fila.COLOR, 'minimo': float(fila.MINIMO), 'dato': fila.DATO})

        segmentos.append({
            'seg': seg,
            'total_unidades': float(grupo['MINIMO'].sum()),
            'referencias': referencias_df.to_dict('records'),
            'tiendas': tiendas_df.to_dict('records'),
            'celdas': celdas,
        })

    segmentos.sort(key=lambda s: -s['total_unidades'])

    # ── Alertas "Revisar antes de validar" ──
    cerradas_mask = df['ESTADO'] == 'CERRADA'
    tiendas_cerradas = []
    claves_cerradas = []
    if cerradas_mask.any():
        for coid, grupo in df[cerradas_mask].groupby('COID'):
            tiendas_cerradas.append({
                'COID': coid,
                'TIENDA': grupo['TIENDAS_II'].iloc[0],
                'filas': int(len(grupo)),
            })
            for fila in grupo.itertuples(index=False):
                claves_cerradas.append(dict(zip(
                    ('seg', 'coid', 'referencia', 'talla', 'color'),
                    _clave_fila(fila),
                )))

    apertura_mask = df['ESTADO'] == 'APERTURA'
    tiendas_apertura = []
    if apertura_mask.any():
        for coid, grupo in df[apertura_mask].groupby('COID'):
            tiendas_apertura.append({
                'COID': coid,
                'TIENDA': grupo['TIENDAS_II'].iloc[0],
                'filas': int(len(grupo)),
                'unidades': float(grupo['MINIMO'].sum()),
            })

    duplicados_mask = df.duplicated(subset=list(CLAVE_DETALLE), keep=False)
    duplicados = []
    if duplicados_mask.any():
        for clave, grupo in df[duplicados_mask].groupby(list(CLAVE_DETALLE)):
            seg, coid, referencia, talla, color = clave
            duplicados.append({
                'seg': seg, 'coid': coid, 'referencia': referencia, 'talla': talla, 'color': color,
                'tienda': grupo['TIENDAS_II'].iloc[0],
                'filas': int(len(grupo)),
                'rowids': [int(x) for x in grupo['_rowid'].tolist()],
            })

    alertas = {
        'tiendas_cerradas': tiendas_cerradas,
        'claves_cerradas': claves_cerradas,
        'tiendas_apertura': tiendas_apertura,
        'duplicados': duplicados,
    }

    return {
        'token': token,
        'hash_archivo': hash_archivo,
        'creado': creado,
        'ttl_segundos': _CACHE_TTL_SECONDS,
        'segmentos': segmentos,
        'alertas': alertas,
        'base_tiendas': _construir_base_tiendas(df),
        'compatibilidad_sugerida': _construir_compatibilidad(df),
    }


def cargar_para_validacion(excel_content: bytes) -> dict:
    """
    Lee la hoja 'BD' generada por Consolidado Sabana MTO y arma una matriz
    Referencia x Tienda = Unidades, agrupada por SEG (segmentación), para
    revisión visual/manual de a qué tiendas va realmente cada referencia.

    Si el archivo no tiene una hoja llamada 'BD', se usa la primera hoja del libro en su lugar
    (el usuario sube este archivo, puede traer la hoja correcta con otro nombre).
    """
    hoja = resolver_nombre_hoja(excel_content, 'BD')
    try:
        # dtype=str en TODA la hoja: evita que pandas infiera tipos numéricos y "coma"
        # los ceros a la izquierda de REFERENCIA/COLOR/COID/ID/TALLA.
        df = pd.read_excel(io.BytesIO(excel_content), sheet_name=hoja, header=0, dtype=str)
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

    df['SEG'] = _normalizar_texto(df['SEG'], 'SIN SEGMENTACIÓN')
    df['REFERENCIA'] = df['REFERENCIA'].fillna('').astype(str).str.strip()
    df['COID'] = df['COID'].fillna('').astype(str).str.strip()
    df['TALLA'] = df['TALLA'].fillna('').astype(str).str.strip()
    df['COLOR'] = df['COLOR'].fillna('').astype(str).str.strip()
    df['MINIMO'] = pd.to_numeric(df['MINIMO'], errors='coerce').fillna(0)
    df['CLIMA'] = _normalizar_texto(df['CLIMA'])
    df['FORMATO'] = _normalizar_texto(df['FORMATO'])
    df['MUEBLES'] = _normalizar_texto(df['MUEBLES'], guion_a_default=True)
    df['TOP_VENTA'] = _normalizar_texto(df['TOP_VENTA'], guion_a_default=True)
    df['ESTADO'] = _normalizar_texto(df['ESTADO']).str.upper()
    df['ZONA_VENTAS'] = _normalizar_texto(df['ZONA_VENTAS'])
    df['GENERO_TIENDA'] = _normalizar_texto(df['GENERO_TIENDA'])
    df['GENERO'] = _normalizar_texto(df['GENERO'])
    df['TIPO DE PRENDA'] = _normalizar_texto(df['TIPO DE PRENDA'])
    if 'LICENCIA' in df.columns:
        df['LICENCIA'] = _normalizar_texto(df['LICENCIA'])
    if 'OUTLET' in df.columns:
        df['OUTLET'] = _normalizar_texto(df['OUTLET'])
    if 'CLASIFICACIÓN LINE PLAN' in df.columns:
        df['CLASIFICACIÓN LINE PLAN'] = _normalizar_texto(df['CLASIFICACIÓN LINE PLAN'])

    # Id interno estable de fila (no se exporta): permite acciones como "Dejar una sola"
    # sobre filas duplicadas, que comparten la misma clave SEG+COID+REFERENCIA+TALLA+COLOR
    # y por lo tanto no se pueden distinguir entre sí solo por esa clave.
    df = df.reset_index(drop=True)
    df['_rowid'] = df.index

    hash_archivo = hashlib.sha256(excel_content).hexdigest()
    creado = time.time()

    _limpiar_cache()
    token = str(uuid.uuid4())
    _CACHE[token] = {'df': df, 'created': creado, 'hash': hash_archivo}

    return _construir_payload(df, token, hash_archivo, creado)


def obtener_estado(token: str) -> dict:
    """
    Recupera el estado de una sesión de validación ya cargada (sin volver a subir el Excel),
    para restaurar la vista tras un F5 mientras la caché del servidor siga viva.
    """
    _limpiar_cache()
    entry = _CACHE.get(token)
    if entry is None:
        raise ValueError(
            "La sesión del archivo expiró: vuelve a cargarlo y se recuperarán tus cambios."
        )
    return _construir_payload(entry['df'], token, entry['hash'], entry['created'])


def _fila_nueva_por_asignacion(df_original: pd.DataFrame, columnas_export: list[str], asignacion: dict) -> dict | None:
    """
    Construye una fila nueva completa para una asignación "Faltante -> Asignar" (Etapa 4):
    atributos de producto copiados de otra fila de la misma REFERENCIA+COLOR, atributos de
    tienda desde la base de tiendas, ID derivado del COID, MINIMO = cantidad confirmada,
    DATO = AJUSTE_VALIDACION_DATO. Devuelve None si no hay de dónde copiar (referencia o tienda
    inexistentes en el archivo original).
    """
    referencia = str(asignacion.get('referencia', '')).strip()
    color = str(asignacion.get('color', '')).strip()
    coid = str(asignacion.get('coid', '')).strip()
    talla = str(asignacion.get('talla', '')).strip()
    seg = str(asignacion.get('seg', '')).strip()
    minimo = float(asignacion.get('minimo', 0) or 0)

    plantilla_producto = df_original[(df_original['REFERENCIA'] == referencia) & (df_original['COLOR'] == color)]
    if plantilla_producto.empty:
        plantilla_producto = df_original[df_original['REFERENCIA'] == referencia]
    if plantilla_producto.empty:
        return None
    fila_producto = plantilla_producto.iloc[0]

    plantilla_tienda = df_original[df_original['COID'] == coid]
    if plantilla_tienda.empty:
        return None
    fila_tienda = plantilla_tienda.iloc[0]

    nueva = {}
    for col in columnas_export:
        if col in _COLUMNAS_FIJAS_ASIGNACION:
            continue
        nueva[col] = fila_tienda[col] if col in _COLUMNAS_TIENDA_EN_FILA else fila_producto[col]

    nueva['DATO'] = AJUSTE_VALIDACION_DATO
    nueva['REFERENCIA'] = referencia
    nueva['TALLA'] = talla
    nueva['COLOR'] = color
    nueva['COID'] = coid
    nueva['ID'] = re.sub(r'^CO', '', coid)
    nueva['MINIMO'] = minimo
    nueva['SEG'] = seg or fila_producto['SEG']
    return nueva


def exportar_validacion(
    token: str,
    exclusiones: list[dict],
    filas_a_eliminar: list[int] | None = None,
    asignaciones: list[dict] | None = None,
    modificaciones: list[dict] | None = None,
    notas: dict | None = None,
    objetivos_resumen: dict | None = None,
) -> io.BytesIO:
    """
    Reconstruye el Excel final de Sabana MTO (misma estructura y orden de columnas de la
    hoja BD original):
    - quita las combinaciones SEG+COID+REFERENCIA+TALLA+COLOR marcadas como "no va" (exclusiones),
    - quita filas puntuales marcadas para eliminar por duplicidad (filas_a_eliminar, por _rowid),
    - agrega como filas nuevas las asignaciones confirmadas de la validación contra el público
      objetivo (Etapa 4: "Faltante -> Asignar"), y
    - actualiza el MINIMO de filas existentes editadas directamente (Etapa A: "Validar por
      referencia" / "Detalle SKU").
    Agrega una hoja "Auditoria" con el detalle de cada cambio.
    """
    _limpiar_cache()
    entry = _CACHE.get(token)
    if entry is None:
        raise ValueError(
            "La sesión de validación expiró o no existe. Vuelve a cargar el archivo de Sabana MTO."
        )

    df_original = entry['df']
    notas = notas or {}
    filas_a_eliminar = filas_a_eliminar or []
    asignaciones = asignaciones or []
    modificaciones = modificaciones or []
    objetivos_resumen = objetivos_resumen or {}

    pares_excluir = {
        tuple(str(e.get(campo, '')).strip() for campo in ('seg', 'coid', 'referencia', 'talla', 'color'))
        for e in (exclusiones or [])
    }
    rowids_eliminar = {int(x) for x in filas_a_eliminar}

    columnas_export = [c for c in df_original.columns if c != '_rowid']
    auditoria_filas = []
    ahora_txt = pd.Timestamp.now().strftime('%Y-%m-%d %H:%M:%S')

    mascara_excluir = pd.Series(False, index=df_original.index)
    if pares_excluir:
        claves_fila = list(zip(
            df_original['SEG'], df_original['COID'], df_original['REFERENCIA'],
            df_original['TALLA'], df_original['COLOR'],
        ))
        mascara_excluir = pd.Series([clave in pares_excluir for clave in claves_fila], index=df_original.index)
        for fila in df_original[mascara_excluir].itertuples(index=False):
            clave_txt = '||'.join(str(x) for x in _clave_fila(fila))
            auditoria_filas.append({
                'SEG': fila.SEG, 'COID': fila.COID, 'TIENDAS_II': fila.TIENDAS_II,
                'REFERENCIA': fila.REFERENCIA, 'TALLA': fila.TALLA, 'COLOR': fila.COLOR,
                'CLIMA': fila.CLIMA, 'FORMATO': fila.FORMATO, 'TOP_VENTA': fila.TOP_VENTA, 'GENERO_TIENDA': fila.GENERO_TIENDA,
                'Acción': 'Excluida', 'Unidades antes': fila.MINIMO, 'Unidades después': 0,
                'Nota': notas.get(clave_txt, ''), 'Objetivo definido': objetivos_resumen.get(fila.SEG, ''),
                'Fecha/hora': ahora_txt,
            })

    mascara_eliminar = pd.Series(False, index=df_original.index)
    if rowids_eliminar:
        mascara_eliminar = df_original['_rowid'].isin(rowids_eliminar)
        for fila in df_original[mascara_eliminar].itertuples(index=False):
            auditoria_filas.append({
                'SEG': fila.SEG, 'COID': fila.COID, 'TIENDAS_II': fila.TIENDAS_II,
                'REFERENCIA': fila.REFERENCIA, 'TALLA': fila.TALLA, 'COLOR': fila.COLOR,
                'CLIMA': fila.CLIMA, 'FORMATO': fila.FORMATO, 'TOP_VENTA': fila.TOP_VENTA, 'GENERO_TIENDA': fila.GENERO_TIENDA,
                'Acción': 'Duplicado eliminado', 'Unidades antes': fila.MINIMO, 'Unidades después': 0,
                'Nota': 'Fila duplicada: se conservó una sola copia', 'Objetivo definido': '',
                'Fecha/hora': ahora_txt,
            })

    df_final = df_original[~(mascara_excluir | mascara_eliminar)][columnas_export]

    filas_nuevas = []
    for a in asignaciones:
        fila_nueva = _fila_nueva_por_asignacion(df_original, columnas_export, a)
        if fila_nueva is None:
            continue
        filas_nuevas.append(fila_nueva)
        auditoria_filas.append({
            'SEG': fila_nueva['SEG'], 'COID': fila_nueva['COID'], 'TIENDAS_II': fila_nueva['TIENDAS_II'],
            'REFERENCIA': fila_nueva['REFERENCIA'], 'TALLA': fila_nueva['TALLA'], 'COLOR': fila_nueva['COLOR'],
            'CLIMA': fila_nueva.get('CLIMA', ''), 'FORMATO': fila_nueva.get('FORMATO', ''),
            'TOP_VENTA': fila_nueva.get('TOP_VENTA', ''), 'GENERO_TIENDA': fila_nueva.get('GENERO_TIENDA', ''),
            'Acción': 'Asignada', 'Unidades antes': 0, 'Unidades después': fila_nueva['MINIMO'],
            'Nota': a.get('nota', ''), 'Objetivo definido': objetivos_resumen.get(fila_nueva['SEG'], ''),
            'Fecha/hora': ahora_txt,
        })
    if filas_nuevas:
        df_final = pd.concat([df_final, pd.DataFrame(filas_nuevas, columns=columnas_export)], ignore_index=True)

    # Modificaciones de MINIMO sobre filas ya existentes (no se excluyeron ni se agregaron: el
    # analista cambió directamente la cantidad). Se aplican sobre df_final, así que solo afectan
    # filas que sobrevivieron a las exclusiones — una fila ya excluida no se "revive" aquí.
    for m in modificaciones:
        seg = str(m.get('seg', '')).strip()
        coid = str(m.get('coid', '')).strip()
        referencia = str(m.get('referencia', '')).strip()
        talla = str(m.get('talla', '')).strip()
        color = str(m.get('color', '')).strip()
        nuevo_minimo = float(m.get('minimo', 0) or 0)

        mascara_mod = (
            (df_final['SEG'] == seg) & (df_final['COID'] == coid) & (df_final['REFERENCIA'] == referencia)
            & (df_final['TALLA'] == talla) & (df_final['COLOR'] == color)
        )
        filas_afectadas = df_final[mascara_mod]
        if filas_afectadas.empty:
            continue
        for fila in filas_afectadas.itertuples(index=False):
            auditoria_filas.append({
                'SEG': fila.SEG, 'COID': fila.COID, 'TIENDAS_II': fila.TIENDAS_II,
                'REFERENCIA': fila.REFERENCIA, 'TALLA': fila.TALLA, 'COLOR': fila.COLOR,
                'CLIMA': fila.CLIMA, 'FORMATO': fila.FORMATO, 'TOP_VENTA': fila.TOP_VENTA, 'GENERO_TIENDA': fila.GENERO_TIENDA,
                'Acción': 'Modificada', 'Unidades antes': fila.MINIMO, 'Unidades después': nuevo_minimo,
                'Nota': m.get('nota', ''), 'Objetivo definido': objetivos_resumen.get(seg, ''),
                'Fecha/hora': ahora_txt,
            })
        df_final.loc[mascara_mod, 'MINIMO'] = nuevo_minimo

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
        df_final.to_excel(writer, sheet_name='BD', index=False)
        columnas_auditoria = [
            'SEG', 'COID', 'TIENDAS_II', 'REFERENCIA', 'TALLA', 'COLOR',
            'CLIMA', 'FORMATO', 'TOP_VENTA', 'GENERO_TIENDA', 'Acción',
            'Unidades antes', 'Unidades después', 'Nota', 'Objetivo definido', 'Fecha/hora',
        ]
        df_auditoria = pd.DataFrame(auditoria_filas, columns=columnas_auditoria)
        df_auditoria.to_excel(writer, sheet_name='Auditoria', index=False)
    output.seek(0)
    return output
