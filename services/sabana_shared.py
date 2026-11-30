"""
Piezas del motor de Sábanas Outlet que se reutilizan para otros módulos de distribución
(p. ej. Sábana disponible PT100): fuentes SQL, compatibilidad de género por tienda, cupo de
género por presupuesto y el loop de asignación por cascada (venta + topes).

Extraídas de services/outlet_service.py SIN cambiar su lógica — una prueba de regresión
(tests/test_outlet_service_regression.py) compara el comportamiento de Sábanas Outlet antes
y después de este refactor.
"""
import io
import unicodedata

import numpy as np
import pandas as pd

GENEROS_DISPONIBLES = [
    'MUJER', 'HOMBRE', 'NIÑA', 'NIÑO',
    'CAMINADOR NIÑO', 'CAMINADOR NIÑA',
    'BEBE NIÑO', 'BEBE NIÑA',
    'JUNIOR NIÑO', 'JUNIOR NIÑA',
]


def resolver_nombre_hoja(fuente, sheet_name: str, engine: str = None) -> str:
    """Si `sheet_name` no existe en el archivo, devuelve la primera hoja del libro en su lugar —
    para archivos que sube el usuario, donde puede traer la hoja correcta con otro nombre (p.
    ej. "Hoja1" en vez de "Sheet1"). `fuente` debe ser bytes/BytesIO o una ruta; si es un
    BytesIO, el cursor queda al inicio al salir, listo para un `pd.read_excel` posterior.

    NO usar con archivos de ruta de red/fijos (ahí una hoja con nombre distinto sí es un
    problema real a reportar, no un archivo con nombres de hoja distintos)."""
    if isinstance(fuente, bytes):
        fuente = io.BytesIO(fuente)
    try:
        nombres = pd.ExcelFile(fuente, engine=engine).sheet_names
    except Exception:
        # Si ni se puede listar las hojas, se deja `sheet_name` igual: el `pd.read_excel`
        # posterior va a fallar con su propio error, más claro que uno de acá.
        nombres = None
    finally:
        if isinstance(fuente, io.BytesIO):
            fuente.seek(0)
    if not nombres or sheet_name in nombres:
        return sheet_name
    return nombres[0]


def normalizar_texto_series(series: pd.Series) -> pd.Series:
    """Normaliza una serie de texto para cruces: string, sin espacios y en mayúsculas."""
    return series.astype(str).str.strip().str.upper()


def _normalizar_genero_clave(valor) -> str:
    """Mayúsculas, trim y sin tildes — para comparar un GENERO de producto contra las columnas
    de la matriz de segmentación aunque alguno de los dos lados no traiga tildes."""
    texto = unicodedata.normalize('NFKD', str(valor)).encode('ascii', 'ignore').decode('ascii')
    return texto.strip().upper()


def leer_hoja_con_encabezado_dinamico(fuente, sheet_name: str, columnas: list[str], engine: str = None, filas_busqueda: int = 15, usar_primera_hoja_si_falta: bool = False) -> pd.DataFrame:
    """
    Lee una hoja buscando dinámicamente la fila que contiene TODAS las columnas indicadas, en vez
    de asumir un número de fila fijo. Sirve tanto para un archivo en una ruta de red (Outlet) como
    para un archivo subido por el usuario (PT100): `fuente` acepta una ruta (str) o bytes/BytesIO.
    Si alguien inserta o quita una fila arriba del encabezado (por ejemplo una fila de campaña
    promocional), un `header=N` fijo deja de coincidir y pandas falla con
    "Usecols do not match columns"; esto evita que ese desfase rompa el módulo.

    `usar_primera_hoja_si_falta`: si `sheet_name` no existe en el archivo, usa la primera hoja
    del libro en su lugar (ver `resolver_nombre_hoja`). Solo para archivos que sube el usuario
    (puede nombrar la hoja distinto); el archivo de ruta de red de Outlet NO debe activarlo, ahí
    una hoja con nombre distinto sí es un problema real a reportar.
    """
    if isinstance(fuente, bytes):
        fuente = io.BytesIO(fuente)

    if usar_primera_hoja_si_falta:
        sheet_name = resolver_nombre_hoja(fuente, sheet_name, engine=engine)

    try:
        df_raw = pd.read_excel(fuente, sheet_name=sheet_name, header=None, nrows=filas_busqueda, engine=engine)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"No se pudo leer la hoja '{sheet_name}': el archivo parece dañado o no es el formato esperado ({exc}).") from exc

    header_idx = None
    for i, row in df_raw.iterrows():
        valores_fila = {str(v).strip().upper() for v in row.tolist()}
        if all(col.upper() in valores_fila for col in columnas):
            header_idx = i
            break

    if header_idx is None:
        raise ValueError(
            f"No se encontró la fila de encabezado con las columnas {columnas} en la hoja "
            f"'{sheet_name}' (se revisaron las primeras {filas_busqueda} filas). "
            f"Verifique que el archivo no haya cambiado de estructura."
        )

    if isinstance(fuente, io.BytesIO):
        fuente.seek(0)
    return pd.read_excel(fuente, sheet_name=sheet_name, header=header_idx, usecols=columnas, engine=engine)


def obtener_compromisos(conn, fecha_desde: str = '2025-11-01') -> pd.DataFrame:
    """Compromisos de bodega (servidor Bodega): ID+Referencia+Talla+Color -> COMPROMISO."""
    query = """
    SELECT
        TRIM(f440_id_ubicacion_ent) AS ID,
        TRIM(i.f120_referencia) AS REFERENCIA,
        TRIM(ext.f121_id_ext2_detalle) AS TALLA,
        TRIM(ext.f121_id_ext1_detalle) AS COLOR,
        mov.f441_cant1_comprometida AS COMPROMISO
    FROM dbo.t440_docto_req_int AS doc
    INNER JOIN dbo.t441_movto_req_int AS mov ON doc.f440_rowid = mov.f441_rowid_docto_req_int AND mov.f441_cant1_comprometida > 0
    LEFT JOIN dbo.t121_mc_items_extensiones AS ext ON mov.f441_rowid_item_ext = ext.f121_rowid
    LEFT JOIN dbo.t120_mc_items AS i ON ext.f121_rowid_item = i.f120_rowid
    WHERE doc.f440_fecha_ts_creacion > ?;
    """
    df = pd.read_sql(query, conn, params=[fecha_desde])
    df['ID'] = df['ID'].str.replace(r'^T', 'CO', regex=True)
    return df.groupby(['ID', 'REFERENCIA', 'TALLA', 'COLOR'])['COMPROMISO'].sum().reset_index()


def obtener_inventario_tiendas(conn) -> pd.DataFrame:
    """Inventario en tienda (servidor Stocks): REFPROVEEDOR+TALLA+COLOR+CODALMACEN -> INV_TOTAL."""
    query = '''
    SELECT A.REFPROVEEDOR, [TALLA], [COLOR], [CODALMACEN], (STOCK + ENTRANSITO) INV_TOTAL
    FROM STOCKS S
    LEFT JOIN [dbo].[ARTICULOS] A ON S.[CODARTICULO] = A.[CODARTICULO]
    WHERE STOCK > 0 OR ENTRANSITO > 0
    '''
    df = pd.read_sql(query, conn)
    # Normalizar ANTES de agrupar: evita que espacios/mayúsculas inconsistentes en STOCKS/
    # ARTICULOS sobrevivan como filas "duplicadas" que luego inflan INV_TOTAL vía fan-out en
    # el merge con el dataframe principal.
    for col in ['REFPROVEEDOR', 'TALLA', 'COLOR', 'CODALMACEN']:
        df[col] = df[col].astype(str).str.strip().str.upper()
    return df.groupby(['REFPROVEEDOR', 'TALLA', 'COLOR', 'CODALMACEN'])['INV_TOTAL'].sum().reset_index()


def obtener_tiendas_master(conn, formatos: list[str], climas: list[str] = None, estados: list[str] = None) -> pd.DataFrame:
    """Maestra de tiendas (servidor Inteligencia / MAESTRA_ALMACENES), filtrada por FORMATO y,
    opcionalmente, CLIMA y ESTADO. `formatos` reemplaza el WHERE antes quemado en Sábanas Outlet."""
    condiciones = ["FORMATO IN ({})".format(', '.join('?' for _ in formatos))]
    params = list(formatos)
    if climas:
        condiciones.append("CLIMA IN ({})".format(', '.join('?' for _ in climas)))
        params.extend(climas)
    if estados:
        condiciones.append("ESTADO IN ({})".format(', '.join('?' for _ in estados)))
        params.extend(estados)

    query = """
    SELECT EQ_COD2, FORMATO, ZONA_VENTAS, CLIMA, TIENDAS_II, TOP_VENTA, RANK_VTA, GENERO AS GENERO_TIENDA, NOTAS
    FROM MAESTRA_ALMACENES
    WHERE {}
    """.format(' AND '.join(condiciones))
    return pd.read_sql(query, conn, params=params)


def obtener_ventas(conn, dias: int = 31) -> pd.DataFrame:
    """Ventas de los últimos `dias` días (servidor Inteligencia / VentasColombia)."""
    query = """
    SELECT CODALMACEN, REFERENCIA, COLOR, TALLA, UNIDADES
    FROM VentasColombia
    WHERE FECHA BETWEEN DATEADD(DAY, -?, CAST(GETDATE() AS DATE)) AND CAST(GETDATE() AS DATE)
    """
    df = pd.read_sql(query, conn, params=[dias])

    # Normalizar ANTES de agrupar: si no, espacios/mayúsculas inconsistentes en la fuente dejan
    # filas "duplicadas" (misma clave real, distinta cadena) que el groupby no colapsa, y que
    # luego duplican filas al hacer merge, inflando artificialmente la necesidad de ese SKU.
    for col in ['CODALMACEN', 'REFERENCIA', 'TALLA', 'COLOR']:
        df[col] = df[col].astype(str).str.replace(' ', '').str.upper()
    df = df.groupby(["CODALMACEN", "REFERENCIA", "TALLA", "COLOR"])["UNIDADES"].sum().reset_index()

    # Las ventas pueden incluir devoluciones como unidades negativas; para la necesidad,
    # "vendió negativo" no es distinto de "no vendió".
    df['UNIDADES'] = df['UNIDADES'].clip(lower=0)
    return df


def aplicar_compatibilidad_genero(df: pd.DataFrame, generos_manual: list[str] = None, ruta_matriz: str = None, df_matriz: pd.DataFrame = None, generos_disponibles: list[str] = None) -> pd.DataFrame:
    """
    Filtra `df` a las filas cuyo GENERO de producto es compatible con el GENERO_TIENDA, ya sea
    por una lista manual de géneros (generos_manual) o por la matriz de segmentación por tienda
    (ruta_matriz o df_matriz, con una fila por GENERO_TIENDA y una columna 0/1 por género).
    """
    generos_disponibles = generos_disponibles or GENEROS_DISPONIBLES

    if generos_manual:
        generos_invalidos = [g for g in generos_manual if g.strip().upper() not in generos_disponibles]
        if generos_invalidos:
            raise ValueError(
                f"Géneros no reconocidos: {generos_invalidos}. Valores válidos: {generos_disponibles}"
            )
        generos_validos = {g.strip().upper() for g in generos_manual}
        df = df.copy()
        df['GENERO_FILTRO'] = df['GENERO'].astype(str).str.strip().str.upper()
        df = df[df['GENERO_FILTRO'].isin(generos_validos)]
        df = df.drop(columns=['GENERO_FILTRO'])
        return df

    if df_matriz is None:
        df_matriz = pd.read_excel(ruta_matriz, sheet_name='Matriz', header=0)
    df = pd.merge(df, df_matriz, on='GENERO_TIENDA', how='left')

    # El GENERO de producto puede llegar sin tildes (p. ej. normalizado por la Maestra de
    # Descuentos de PT100: "CAMINADOR NINO") aunque la matriz tenga sus columnas con tilde
    # ("CAMINADOR NIÑO"): se compara ignorando tildes para no depender de que ambos lados
    # escriban el género exactamente igual. Un género que ni así aparece en la matriz no es un
    # error de datos ajeno a esta corrida: simplemente no aplica (peso 0), igual que si la celda
    # de la matriz fuera 0.
    columnas_genero_normalizadas = {_normalizar_genero_clave(c): c for c in df_matriz.columns if c != 'GENERO_TIENDA'}

    def get_genero(row):
        columna = columnas_genero_normalizadas.get(_normalizar_genero_clave(row['GENERO']))
        return row[columna] if columna is not None else 0
    df['AplicaGenero'] = df.apply(get_genero, axis=1)
    return df[df['AplicaGenero'] == 1]


def calcular_cupo_genero(df: pd.DataFrame, reparto_genero_manual: list[dict] = None, col_id: str = 'ID', col_genero: str = 'GENERO', col_presupuesto: str = 'SABANA') -> pd.DataFrame:
    """
    Reparte el presupuesto (`col_presupuesto`) de cada tienda entre los géneros habilitados en
    ella (columna `CupoGenero` añadida a `df`). Por defecto cada género habilitado recibe una
    parte igual; `reparto_genero_manual` fija el % de uno o más géneros puntuales por tienda, y
    el resto de géneros de esa misma tienda se reparten equitativamente lo que quede.
    """
    df = df.copy()
    generos_por_tienda = df.groupby(col_id)[col_genero].transform('nunique')
    df['CupoGeneroPct'] = np.where(generos_por_tienda > 1, 1.0 / generos_por_tienda, 1.0)

    if reparto_genero_manual:
        overrides_por_tienda = {}
        for item in reparto_genero_manual:
            try:
                store_id = str(item['id']).strip().upper()
                genero = str(item['genero']).strip().upper()
                porcentaje = float(item['porcentaje'])
            except (KeyError, TypeError, ValueError):
                raise ValueError(
                    f"Reparto de género inválido: {item}. Debe traer 'id', 'genero' y 'porcentaje' numérico."
                )
            if not (0 < porcentaje <= 100):
                raise ValueError(f"Porcentaje inválido para {store_id}/{genero}: {porcentaje}. Debe estar entre 0 y 100.")
            overrides_por_tienda.setdefault(store_id, {})[genero] = porcentaje / 100

        for store_id, overrides in overrides_por_tienda.items():
            mask_store = df[col_id] == store_id
            if not mask_store.any():
                continue
            generos_tienda = df.loc[mask_store, col_genero].unique().tolist()
            overrides_aplicables = {g: pct for g, pct in overrides.items() if g in generos_tienda}
            suma_overrides = sum(overrides_aplicables.values())
            if suma_overrides > 1:
                raise ValueError(
                    f"La suma de porcentajes de reparto para la tienda {store_id} supera el 100% ({suma_overrides*100:.0f}%)."
                )
            generos_restantes = [g for g in generos_tienda if g not in overrides_aplicables]
            pct_restante = (1 - suma_overrides) / len(generos_restantes) if generos_restantes else 0

            for genero in generos_tienda:
                pct = overrides_aplicables.get(genero, pct_restante)
                mask_genero = mask_store & (df[col_genero] == genero)
                df.loc[mask_genero, 'CupoGeneroPct'] = pct

    df['CupoGenero'] = df['CupoGeneroPct'] * df[col_presupuesto]
    return df


def asignar_sabana_por_cascada(df: pd.DataFrame, grupo_bucket: list[str], tope_concentracion_sku: int = None, col_id: str = 'ID', col_genero: str = 'GENERO', col_tope_tienda: str = 'SABANA', col_salida: str = 'SabanaFinal', usar_requerido_por_venta: bool = True) -> pd.DataFrame:
    """
    Reparte el Disponible entre tiendas (en el orden en que aparecen en `df['ID']`, así que
    `df` debe venir pre-ordenado por prioridad de asignación), fila por fila, con la cascada de
    topes de Sábanas Outlet:
    disponible real -> [cuota de venta vs. piso mínimo para referencias sin venta, solo si
    `usar_requerido_por_venta`] -> cupo por género dentro de la tienda -> techo total
    `col_tope_tienda` de la tienda -> tope de concentración por SKU.

    Contrato de columnas de entrada (iguales a las que usa Sábanas Outlet): 'Referencia',
    'Talla', 'Color', 'Disponible', 'NECESIDAD', 'CupoGenero', además de `col_id`, `col_genero`
    y `col_tope_tienda'; con `usar_requerido_por_venta=True` además 'UNIDADES', 'Colchon',
    'Requerido', 'PesoVenta' (el reparto de un objetivo agregado por bucket entre las
    referencias de ese bucket, según su peso de venta — así calcula Sábanas Outlet).
    Con `usar_requerido_por_venta=False` (p. ej. Sábana PT100, que no trae un "Requerido" por
    bucket) la Sábana de la pasada es directamente NECESIDAD topada por el disponible, sin ese
    reparto — cada SKU es independiente, no hay un objetivo compartido que repartir.
    Añade `col_salida` (y columnas intermedias de trabajo) a `df`.
    """
    df = df.copy()
    df[col_salida] = 0
    df['Disponible2'] = df['Disponible']
    tiendas_list = df[col_id].unique().tolist()
    cols_sku = ['Referencia', 'Talla', 'Color']

    for tid in tiendas_list:
        df['NECESIDAD2'] = np.where(df[col_id] == tid, df['NECESIDAD'], 0)
        df['AcumuladoNec'] = df.groupby(cols_sku)['NECESIDAD2'].cumsum()
        df['Asignado'] = np.where(df['AcumuladoNec'] <= df['Disponible'], df['NECESIDAD2'], np.maximum(df['Disponible']-(df['AcumuladoNec']-df['NECESIDAD2']), 0))

        if usar_requerido_por_venta:
            # Piso para referencias sin venta: lo mínimo entre lo que de verdad necesitan
            # (Asignado, ya topado por el disponible) y el cargue mínimo fijo.
            df['PisoMinimo'] = np.where(df['UNIDADES'] == 0, np.minimum(df['Asignado'], df['Colchon']), 0)
            df['ReservaMinimos'] = df.groupby(grupo_bucket)['PisoMinimo'].transform('sum')
            # Lo que queda del Requerido después de apartar los pisos mínimos se reparte
            # proporcional a la venta entre las referencias que sí venden.
            df['RequeridoParaVenta'] = np.maximum(df['Requerido'].fillna(0) - df['ReservaMinimos'], 0)
            df['CuotaVenta'] = df['RequeridoParaVenta'] * df['PesoVenta']
            df['Sabana'] = np.where(
                df['UNIDADES'] == 0,
                df['PisoMinimo'],
                np.minimum(df['Asignado'], df['CuotaVenta'])
            )
        else:
            df['Sabana'] = df['Asignado']

        df['AcumuladoGenero'] = df.groupby([col_id, col_genero])['Sabana'].cumsum()
        df['SabanaGenero'] = np.where(df['AcumuladoGenero'] <= df['CupoGenero'], df['Sabana'], np.maximum(df['CupoGenero']-(df['AcumuladoGenero']-df['Sabana']), 0))

        df['AcumuladoTech'] = df.groupby([col_id])['SabanaGenero'].cumsum()
        sabana_final_tid = np.where(df['AcumuladoTech'] <= df[col_tope_tienda], df['SabanaGenero'], np.maximum(round(df[col_tope_tienda], 0)-(df['AcumuladoTech']-df['SabanaGenero']), 0))

        # Tope de concentración por SKU: ninguna tienda se lleva más de `tope_concentracion_sku`
        # unidades de una misma referencia+talla+color en esta corrida. Solo actúa cuando el
        # cálculo natural superaría el tope; el remanente queda en 'Disponible' para que otra
        # tienda elegible de la misma talla lo pueda tomar más adelante.
        #
        # El origen puede traer varias filas duplicadas para el mismo ID+Referencia+Talla+Color
        # (mismo SKU repetido para la misma tienda); `sabana_final_tid` es un valor POR FILA, así
        # que un `np.minimum` simple aquí topa cada fila por separado y dos filas duplicadas
        # podían dejar pasar 2x el tope a la misma tienda. Se acumula por (tienda + SKU), igual
        # que ya se hace arriba por SKU (AcumuladoNec), por género+tienda (AcumuladoGenero) y por
        # tienda (AcumuladoTech), para topar el TOTAL de esa combinación, no cada fila.
        if tope_concentracion_sku is not None:
            df['_CandidatoTopeSku'] = sabana_final_tid
            df['AcumuladoTopeSku'] = df.groupby([col_id] + cols_sku)['_CandidatoTopeSku'].cumsum()
            sabana_final_tid = np.where(
                df['AcumuladoTopeSku'] <= tope_concentracion_sku,
                sabana_final_tid,
                np.maximum(tope_concentracion_sku - (df['AcumuladoTopeSku'] - df['_CandidatoTopeSku']), 0),
            )

        df[col_salida] = np.where(df[col_id] == tid, sabana_final_tid, df[col_salida])

        df['Gastado'] = df.groupby(cols_sku)[col_salida].transform('sum')
        df['Disponible'] = df['Disponible2'] - df['Gastado']

    df[col_salida] = df[col_salida].fillna(0).astype(int)
    return df
