import pandas as pd
import numpy as np
import pyodbc
import io
import warnings
from datetime import datetime
from config import settings


def _normalize_text_series(series: pd.Series) -> pd.Series:
    """Normaliza una serie de texto para cruces: string, sin espacios y en mayúsculas."""
    return series.astype(str).str.strip().str.upper()


def _leer_hoja_con_encabezado_dinamico(ruta: str, sheet_name: str, columnas: list[str], engine: str = None, filas_busqueda: int = 15) -> pd.DataFrame:
    """
    Lee una hoja buscando dinámicamente la fila que contiene TODAS las columnas indicadas, en vez
    de asumir un número de fila fijo. El archivo de Maestra de Descuentos es externo y mantenido
    manualmente por otro equipo: si alguien inserta o quita una fila arriba del encabezado (por
    ejemplo una fila de campaña promocional), un `header=N` fijo deja de coincidir y pandas falla
    con "Usecols do not match columns". Esto evita que ese desfase rompa el módulo.
    """
    df_raw = pd.read_excel(ruta, sheet_name=sheet_name, header=None, nrows=filas_busqueda, engine=engine)

    header_idx = None
    for i, row in df_raw.iterrows():
        valores_fila = {str(v).strip().upper() for v in row.tolist()}
        if all(col.upper() in valores_fila for col in columnas):
            header_idx = i
            break

    if header_idx is None:
        raise ValueError(
            f"No se encontró la fila de encabezado con las columnas {columnas} en la hoja "
            f"'{sheet_name}' de {ruta} (se revisaron las primeras {filas_busqueda} filas). "
            f"Verifique que el archivo no haya cambiado de estructura."
        )

    return pd.read_excel(ruta, sheet_name=sheet_name, header=header_idx, usecols=columnas, engine=engine)


def load_tc_inventory_sheets(tc_content: bytes):
    """Carga y valida las hojas Cargue y Requerido del Excel TC INVENTARIO."""
    tc_file = io.BytesIO(tc_content)
    try:
        cargue_df = pd.read_excel(tc_file, sheet_name='Cargue', header=8)
        requerido_df = pd.read_excel(tc_file, sheet_name='Requerido', header=7)
    except ValueError as exc:
        raise ValueError(f"El archivo TC INVENTARIO no tiene las hojas esperadas: {exc}") from exc

    required_cargue_columns = {'EQ_COD2', 'SABANA'}
    required_requerido_columns = {'EQ_COD2', 'GENERO', 'TIPO_DE_PRENDA', 'TALLA', 'Requerido', 'PRIORIDAD'}

    missing_cargue = required_cargue_columns - set(cargue_df.columns)
    missing_requerido = required_requerido_columns - set(requerido_df.columns)

    if missing_cargue or missing_requerido:
        details = []
        if missing_cargue:
            details.append(f"hoja Cargue: faltan columnas {sorted(missing_cargue)}")
        if missing_requerido:
            details.append(f"hoja Requerido: faltan columnas {sorted(missing_requerido)}")
        raise ValueError("Estructura inválida del archivo TC INVENTARIO: " + "; ".join(details))

    return cargue_df, requerido_df

warnings.filterwarnings("ignore")

# Rutas de red estáticas
RUTA_MAESTRA_DCTO = r"\\10.10.10.56\InteligenciaNegocios\INTELIGENCIA\Maestras\MAESTRA DE DESCUENTOS TEXTIL.xlsb"
RUTA_MATRIZ = r"\\10.10.10.56\InteligenciaNegocios\INTELIGENCIA\ANGEL\Proyecto Segmentacion\BD_Segmentacion.xlsx"
RUTA_CICLICIDAD = r"\\10.10.10.56\InteligenciaNegocios\INTELIGENCIA\ANGEL\Proyecto Segmentacion\Ciclicidad.xlsx"

# Géneros válidos: deben coincidir exactamente con las columnas de la hoja 'Matriz' de RUTA_MATRIZ
GENEROS_DISPONIBLES = [
    'MUJER', 'HOMBRE', 'NIÑA', 'NIÑO',
    'CAMINADOR NIÑO', 'CAMINADOR NIÑA',
    'BEBE NIÑO', 'BEBE NIÑA',
    'JUNIOR NIÑO', 'JUNIOR NIÑA',
]

def generate_sabana_outlet(tc_content: bytes, sabana_anterior_content: bytes = None, generos_manual: list[str] = None, forzados_manual: list[dict] = None, reparto_genero_manual: list[dict] = None, tope_concentracion_sku: int = 100, tope_sabana_ajustada: int = 40):
    """
    Replica la lógica del notebook Sabanas_outlet.ipynb integrándola al proyecto.

    sabana_anterior_content: Excel de una Sabana Outlet ya gestionada/despachada (la que este mismo
    módulo generó en una corrida previa). Si se envía, cualquier SKU (ID+Referencia+Talla+Color) que
    ya aparezca ahí queda excluido de esta corrida — no se le vuelve a generar necesidad, para no
    pedir dos veces lo mismo a la misma tienda.
    """
    
    # 1. Conexiones a Bases de Datos
    conn_bod = pyodbc.connect(settings.get_connection_string("bodega"))
    conn_inte = pyodbc.connect(settings.get_connection_string("default"))
    conn_abast = pyodbc.connect(settings.get_connection_string("parametros"))
    conn_inv = pyodbc.connect(settings.get_connection_string("stocks"))

    # 2. Extracción de Datos SQL
    
    # Compromisos (Servidor 36)
    SQL_QUERY_COMP = """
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
    WHERE doc.f440_fecha_ts_creacion > '2025-11-01';
    """
    df_COMP = pd.read_sql(SQL_QUERY_COMP, conn_bod)
    df_COMP['ID'] = df_COMP['ID'].str.replace(r'^T', 'CO', regex=True)
    # Agrupar para evitar duplicidad
    df_COMP = df_COMP.groupby(['ID', 'REFERENCIA', 'TALLA', 'COLOR'])['COMPROMISO'].sum().reset_index()

    # Inventario Tiendas (Servidor 26)
    SQL_QUERY_INV_TIENDAS = '''
    SELECT A.REFPROVEEDOR, [TALLA], [COLOR], [CODALMACEN], (STOCK + ENTRANSITO) INV_TOTAL
    FROM STOCKS S
    LEFT JOIN [dbo].[ARTICULOS] A ON S.[CODARTICULO] = A.[CODARTICULO]
    WHERE STOCK > 0 OR ENTRANSITO > 0
    '''
    df_inv = pd.read_sql(SQL_QUERY_INV_TIENDAS, conn_inv)
    # Normalizar ANTES de agrupar (ver comentario equivalente en df_ventas): evita que espacios/
    # mayúsculas inconsistentes en STOCKS/ARTICULOS sobrevivan como filas "duplicadas" que luego
    # inflan INV_TOTAL vía fan-out en el merge con 'df'.
    for col in ['REFPROVEEDOR', 'TALLA', 'COLOR', 'CODALMACEN']:
        df_inv[col] = df_inv[col].astype(str).str.strip().str.upper()
    df_inv = df_inv.groupby(['REFPROVEEDOR', 'TALLA', 'COLOR', 'CODALMACEN'])['INV_TOTAL'].sum().reset_index()
    conn_inv.close()

    # Inventario Bodega 100 (Servidor 36)
    SQL_QUERY_INV100 = """
    SELECT RTRIM(R.f120_referencia) AS Referencia, RTRIM(P.f121_id_ext2_detalle) AS Talla, 
           RTRIM(P.f121_id_ext1_detalle) AS Color, B.f150_id AS Bodega,
           CAST(SUM(E.f400_cant_existencia_1) AS INT) Existencia,
           CAST(SUM(E.f400_cant_existencia_1)-SUM(E.f400_cant_comprometida_1) AS INT) Disponible,
           CAST(SUM(E.f400_cant_comprometida_1) AS INT) Compromiso
    FROM t121_mc_items_extensiones P
    INNER JOIN t120_mc_items R ON P.f121_rowid_item = R.f120_rowid
    INNER JOIN t400_cm_existencia E ON P.f121_rowid = E.f400_rowid_item_ext
    INNER JOIN t150_mc_bodegas B ON E.f400_rowid_bodega = B.f150_rowid
    WHERE E.f400_cant_existencia_1 > 0 AND B.f150_id IN ('PT100')
    GROUP BY R.f120_referencia, P.f121_id_ext2_detalle, P.f121_id_ext1_detalle, B.f150_id;
    """
    df_inv100 = pd.read_sql(SQL_QUERY_INV100, conn_bod)
    conn_bod.close()

    # Parametrización y Tiendas (Servidor 1)
    df_parametrizacion = pd.read_sql("SELECT REFERENCIA, GRUPO, TIPO_DE_PRENDA, GENERO, PERSONAJE FROM PARAMETRIZACION", conn_inte)
    df_clasi = pd.read_sql("SELECT CodRef, CLASIFICACION FROM Clasificacion WHERE FECHA = (SELECT MAX(FECHA) FROM Clasificacion)", conn_abast)
    conn_abast.close()
    
    SQL_QUERY_TIENDAS = """
    SELECT EQ_COD2, FORMATO, ZONA_VENTAS, CLIMA, TIENDAS_II, TOP_VENTA, RANK_VTA, GENERO AS GENERO_TIENDA, NOTAS
    FROM MAESTRA_ALMACENES
    WHERE FORMATO IN ('MIC','LITTLE MIC','MOVIES-W','OUTLET MIC','OUTLET LITTLE MIC','OUTLET MOVIES') 
      AND CLIMA IN ('INTERMEDIO','FRIO','CALIDO') AND ESTADO IN ('ACTIVA', 'APERTURA');
    """
    df_tiendas_master = pd.read_sql(SQL_QUERY_TIENDAS, conn_inte)
    
    # Ventas 31 días (Servidor 1)
    SQL_QUERY_VENTAS = """
    SELECT CODALMACEN, REFERENCIA, COLOR, TALLA, UNIDADES
    FROM VentasColombia
    WHERE FECHA BETWEEN DATEADD(DAY, -31, CAST(GETDATE() AS DATE)) AND CAST(GETDATE() AS DATE)
    """
    df_ventas = pd.read_sql(SQL_QUERY_VENTAS, conn_inte)
    conn_inte.close()

    # Normalizar ANTES de agrupar: si no, espacios/mayúsculas inconsistentes en la fuente dejan
    # filas "duplicadas" (misma clave real, distinta cadena) que el groupby no colapsa, y que luego
    # duplican la fila de 'df' al hacer merge (una fila que matchea 2 filas del lado derecho produce
    # 2 filas de salida), inflando artificialmente NECESIDAD para ese SKU puntual.
    for col in ['CODALMACEN', 'REFERENCIA', 'TALLA', 'COLOR']:
        df_ventas[col] = df_ventas[col].astype(str).str.replace(' ', '').str.upper()
    df_ventas = df_ventas.groupby(["CODALMACEN", "REFERENCIA", "TALLA", "COLOR"])["UNIDADES"].sum().reset_index()

    # VentasColombia incluye devoluciones como unidades negativas (no hay filtro UNIDADES>0 en el
    # SELECT), así que la suma de 31 días puede dar negativa si las devoluciones superan la venta
    # real en la ventana. Para esta necesidad, "vendió negativo" no es distinto de "no vendió": se
    # deja en 0. Sin este piso, un UNIDADES negativo arrastra PesoVenta/CuotaVenta/Sabana a negativo
    # más abajo, aunque NECESIDAD_VENTA ya estaba protegida por su propio max(...,0).
    df_ventas['UNIDADES'] = df_ventas['UNIDADES'].clip(lower=0)

    # 3. Procesamiento de Lógica (Merges y Filtros)
    df_sabana = pd.merge(df_inv100, df_parametrizacion, left_on='Referencia', right_on='REFERENCIA', how='left')
    df_sabana = df_sabana[(df_sabana['GRUPO']=='TEXTIL') & (df_sabana['Disponible']>0) & (df_sabana['Talla']!='U')]
    df_sabana.drop('REFERENCIA', axis=1, inplace=True)

    df_maestra_dcto = _leer_hoja_con_encabezado_dinamico(
        RUTA_MAESTRA_DCTO, 'Maestra', ['REF', 'OBS', 'CLASI ESTELARES', 'PROMOCIONAL ESCALA OUTLET'], engine='pyxlsb'
    )
    df_sabana = pd.merge(df_sabana, df_maestra_dcto, left_on='Referencia', right_on='REF', how='left')
    df_sabana.drop('REF', axis=1, inplace=True)

    df_sabana = pd.merge(df_sabana, df_clasi, left_on='Referencia', right_on='CodRef', how='left')
    df_sabana['CLASIFICACION'].fillna(df_sabana['CLASI ESTELARES'], inplace=True)
    df_sabana['CLASIFICACION'] = np.where((df_sabana['CLASIFICACION']=='MTA') & (df_sabana['PROMOCIONAL ESCALA OUTLET']!="-"), "MTA-R", df_sabana['CLASIFICACION'])
    df_sabana.drop('CodRef', axis=1, inplace=True)

    clasificaciones_validas = ['MTA-CA', 'MTA-R', 'MTA-RD','MTA-O','MTA-OS']
    exclusiones = ['HALLOMIC 2022','HALLOMIC 2023','HALLOWEEN 2024','HALLOMIC 2021','UNIFORME DE NANAS','HALLOMIC 2020','HALLOWEEN 2025']
    df_sabana = df_sabana[df_sabana['CLASIFICACION'].isin(clasificaciones_validas)]
    df_sabana = df_sabana[~df_sabana['OBS'].isin(exclusiones)]

    # 4. Cargar TC INVENTARIO (desde el contenido subido)
    cargue_df, requerido_df = load_tc_inventory_sheets(tc_content)
    df_necesidad_tienda = cargue_df[['EQ_COD2', 'SABANA']].copy()
    df_necesidad_tienda = df_necesidad_tienda[df_necesidad_tienda['SABANA'].notna()]
    if df_necesidad_tienda.empty:
        raise ValueError("La hoja Cargue no tiene valores válidos en la columna SABANA.")

    df = pd.merge(df_sabana, df_necesidad_tienda, how='cross')
    df.rename(columns={'EQ_COD2': 'ID'}, inplace=True)
    df = df[df['SABANA'] > 0]

    # Tiendas Master y Segmentación
    df = pd.merge(df, df_tiendas_master, left_on='ID', right_on='EQ_COD2', how='left')
    df['ORDEN'] = pd.to_numeric(df['RANK_VTA'], errors='coerce').fillna(999).astype(int)
    df['ORDEN'] = np.where(df['ID']=="CO571", 1, df['ORDEN'])

    if generos_manual:
        # Pedido manual: el usuario elige qué géneros cargar/despachar en este cruce,
        # en vez de depender de la matriz de segmentación por GENERO_TIENDA.
        generos_invalidos = [g for g in generos_manual if g.strip().upper() not in GENEROS_DISPONIBLES]
        if generos_invalidos:
            raise ValueError(
                f"Géneros no reconocidos: {generos_invalidos}. Valores válidos: {GENEROS_DISPONIBLES}"
            )
        generos_validos = {g.strip().upper() for g in generos_manual}
        df['GENERO_FILTRO'] = df['GENERO'].astype(str).str.strip().str.upper()
        df = df[df['GENERO_FILTRO'].isin(generos_validos)]
        df.drop(columns=['GENERO_FILTRO'], inplace=True)
    else:
        df_matriz = pd.read_excel(RUTA_MATRIZ, sheet_name='Matriz', header=0)
        df = pd.merge(df, df_matriz, on='GENERO_TIENDA', how='left')

        def get_genero(row):
            return row[row['GENERO']]
        df['AplicaGenero'] = df.apply(get_genero, axis=1)
        df = df[df['AplicaGenero'] == 1]

    df_requerido = requerido_df[['EQ_COD2', 'GENERO', 'TIPO_DE_PRENDA', 'TALLA', 'Requerido', 'PRIORIDAD']].copy()
    
    # Normalización de claves para asegurar el cruce
    for col in ['GENERO', 'TIPO_DE_PRENDA']:
        df[col] = _normalize_text_series(df[col])
        df_requerido[col] = _normalize_text_series(df_requerido[col])

    df['Talla_Norm'] = _normalize_text_series(df['Talla'])
    df_requerido['Talla_Norm'] = _normalize_text_series(df_requerido['TALLA'])

    df = pd.merge(df, df_requerido, left_on=['ID', 'GENERO', 'TIPO_DE_PRENDA', 'Talla_Norm'], right_on=['EQ_COD2', 'GENERO', 'TIPO_DE_PRENDA', 'Talla_Norm'], how='left')
    df.drop(['EQ_COD2', 'TALLA'], axis=1, inplace=True, errors='ignore')
    if df['Requerido'].isna().all():
        raise ValueError(
            "No se encontraron requerimientos válidos en la hoja Requerido del TC INVENTARIO. Revise que EQ_COD2, GENERO, TIPO_DE_PRENDA y TALLA coincidan con los datos del archivo."
        )
    df = df.sort_values(by=['ORDEN', 'PRIORIDAD'], ascending=[True, False])

    # 5. Merges de Inventario Tienda, Ventas y Compromisos
    # Normalización para los cruces de ventas e inventario
    for df_tmp in [df_ventas, df_inv, df_COMP]:
        for col in df_tmp.columns:
            if col in ['CODALMACEN', 'REFERENCIA', 'TALLA', 'COLOR', 'REFPROVEEDOR', 'ID']:
                df_tmp[col] = df_tmp[col].astype(str).str.strip().str.upper()

    df['Ref_Norm'] = df['Referencia'].astype(str).str.strip().str.upper()
    df['Color_Norm'] = df['Color'].astype(str).str.strip().str.upper()
    # Talla_Norm ya fue creada arriba

    df = pd.merge(df, df_ventas, left_on=['ID','Ref_Norm','Talla_Norm','Color_Norm'], right_on=['CODALMACEN','REFERENCIA','TALLA','COLOR'], how='left')
    df.drop(['CODALMACEN','REFERENCIA','TALLA','COLOR'], axis=1, inplace=True, errors='ignore')
    df['UNIDADES'] = df['UNIDADES'].fillna(0).astype(int)
    
    df_inv['CODALMACEN_FULL'] = "CO" + df_inv['CODALMACEN'].astype(str)
    df = pd.merge(df, df_inv, left_on=['ID','Ref_Norm','Talla_Norm','Color_Norm'], right_on=['CODALMACEN_FULL','REFPROVEEDOR','TALLA','COLOR'], how='left')
    df.drop(['CODALMACEN','CODALMACEN_FULL','REFPROVEEDOR','TALLA','COLOR'], axis=1, inplace=True, errors='ignore')
    df['INV_TOTAL'] = df['INV_TOTAL'].fillna(0).astype(int)
    
    df = pd.merge(df, df_COMP, left_on=['ID','Ref_Norm','Talla_Norm','Color_Norm'], right_on=['ID','REFERENCIA','TALLA','COLOR'], how='left')
    df['COMPROMISO'] = df['COMPROMISO'].fillna(0).astype(int)
    
    df.drop(['REFERENCIA','TALLA','COLOR','Ref_Norm','Color_Norm','Talla_Norm'], axis=1, inplace=True, errors='ignore')
    
    # Columna de Auditoría
    df['Ya_Tenia_Stock'] = np.where(df['INV_TOTAL'] > 0, 'SI', 'NO')

    # Ciclicidad
    df_ciclicidad = pd.read_excel(RUTA_CICLICIDAD, sheet_name='Sheet1', usecols=['GENERO','TIPO_DE_PRENDA','FACTOR','FACTOR SABANA'])
    df_ciclicidad = df_ciclicidad.drop_duplicates()
    df = pd.merge(df, df_ciclicidad, on=['GENERO','TIPO_DE_PRENDA'], how='left')

    # 6. Cálculo de NECESIDAD
    tiendas_especiales = ["CO570", "CO571", "CO574", "CO584", "CO746", "CO889", "CO903", "CO105", "CO108", "CO111", "CO112", "CO117", "CO153", "CO423", "CO710", "CO744", "CO754", "CO890"]
    curva_std, curva_especial = 5, 10

    df['Colchon'] = np.where(df['ID'].isin(tiendas_especiales), curva_especial, curva_std)
    df['NECESIDAD_VENTA'] = np.maximum(df['UNIDADES'] + df['Colchon'] - df['INV_TOTAL'] - df['COMPROMISO'], 0)

    # El Requerido del TC INVENTARIO se define por Genero+Tipo_de_Prenda+Talla+Tienda (sin color).
    # Se reparte proporcional al Disponible en bodega de cada referencia/color de esa talla,
    # para poder comparar el objetivo contra el stock que la tienda ya tiene de ESA referencia puntual.
    grupo_requerido = ['ID', 'GENERO', 'TIPO_DE_PRENDA', 'Talla']
    df['DisponibleGrupo'] = df.groupby(grupo_requerido)['Disponible'].transform('sum')
    df['RequeridoColor'] = np.where(
        df['DisponibleGrupo'] > 0,
        df['Requerido'].fillna(0) * (df['Disponible'] / df['DisponibleGrupo']),
        0
    )
    df['NECESIDAD_REQ'] = np.maximum(df['RequeridoColor'] - df['INV_TOTAL'] - df['COMPROMISO'], 0)

    # Suavizado: Requerido no puede empujar la necesidad más allá de 3x la venta real de 31 días,
    # salvo el mismo colchón mínimo (5 u. / 10 u. especiales) para referencias con venta=0 que nunca
    # se han distribuido — sin ese piso, una referencia nueva nunca podría recibir nada vía Requerido.
    FACTOR_TOPE_REQUERIDO_POR_VENTA = 3
    df['TopeRequeridoPorVenta'] = np.maximum(df['UNIDADES'] * FACTOR_TOPE_REQUERIDO_POR_VENTA, df['Colchon'])
    df['NECESIDAD_REQ'] = np.minimum(df['NECESIDAD_REQ'], df['TopeRequeridoPorVenta'])

    df['NECESIDAD'] = np.maximum(df['NECESIDAD_VENTA'], df['NECESIDAD_REQ'])
    df['NECESIDAD'] = np.where(df['Requerido'] <= 0, 0, df['NECESIDAD'])

    # Pedido manual forzado: fuerza una cuota (% del SABANA/presupuesto de la tienda) para un
    # tipo_de_prenda puntual en una tienda puntual, aunque Requerido/ventas no lo hayan disparado.
    # La cuota se reparte proporcional al Disponible de bodega entre géneros/tallas/colores de ese
    # tipo_de_prenda, y se eleva Requerido + PRIORIDAD solo en esas filas para que el loop de
    # asignación no lo recorte por el tope de Requerido ni lo postergue frente a otras categorías.
    if forzados_manual:
        df['NECESIDAD_FORZADA'] = 0.0
        df['RequeridoForzado'] = np.nan
        for forzado in forzados_manual:
            try:
                store_id = str(forzado['id']).strip().upper()
                tipo = str(forzado['tipo_de_prenda']).strip().upper()
                porcentaje = float(forzado['porcentaje'])
            except (KeyError, TypeError, ValueError):
                raise ValueError(
                    f"Forzado manual inválido: {forzado}. Debe traer 'id', 'tipo_de_prenda' y 'porcentaje' numérico."
                )
            if not (0 < porcentaje <= 100):
                raise ValueError(f"Porcentaje inválido para {store_id}/{tipo}: {porcentaje}. Debe estar entre 0 y 100.")

            mask = (df['ID'] == store_id) & (df['TIPO_DE_PRENDA'] == tipo)
            if not mask.any():
                continue  # Sin candidatos de bodega (con Disponible) para esa combinación

            cuota_total = (porcentaje / 100) * df.loc[mask, 'SABANA'].iloc[0]
            disponible_grupo = df.loc[mask, 'Disponible'].sum()
            if disponible_grupo > 0:
                cuota_fila = cuota_total * (df.loc[mask, 'Disponible'] / disponible_grupo)
                necesidad_fila = np.maximum(cuota_fila - df.loc[mask, 'INV_TOTAL'] - df.loc[mask, 'COMPROMISO'], 0)
                df.loc[mask, 'NECESIDAD_FORZADA'] = np.maximum(df.loc[mask, 'NECESIDAD_FORZADA'], necesidad_fila)
                df.loc[mask, 'RequeridoForzado'] = np.fmax(df.loc[mask, 'RequeridoForzado'].fillna(0), cuota_fila)

        es_forzado = df['RequeridoForzado'].notna()
        df['NECESIDAD'] = np.maximum(df['NECESIDAD'], df['NECESIDAD_FORZADA'])
        df['Requerido'] = np.where(es_forzado, np.maximum(df['Requerido'].fillna(0), df['RequeridoForzado']), df['Requerido'])
        df['PRIORIDAD'] = np.where(es_forzado, 9999, df['PRIORIDAD'])

    # Reglas de negocio (aplican también sobre la necesidad forzada). Antes de aplicarlas, se
    # guarda qué necesidad tenía cada fila para poder reportar, al final, cuánto se excluyó por
    # cada regla (ver resumen_exclusiones) — de lo contrario esas unidades desaparecen en silencio.
    necesidad_antes_reglas = df['NECESIDAD'].copy()
    mask_chaqueta_calido = (df['TIPO_DE_PRENDA'] == 'CHAQUETA') & (df['CLIMA'] != 'FRIO')
    mask_buzo_calido = (df['TIPO_DE_PRENDA'] == 'BUZO') & (df['CLIMA'] == 'CALIDO')
    mask_co766 = (df['ID'] == 'CO766') & (df['CLASIFICACION'].isin(['MTA-O', 'MTA-OS']))

    # Exclusión por sábana anterior ya gestionada: mismo SKU (ID+Referencia+Talla+Color) que ya
    # apareció en la corrida anterior no debe volver a pedirse en esta. El archivo de la sábana
    # gestionada trae esta información en una hoja llamada 'SABANA'.
    if sabana_anterior_content:
        try:
            df_sabana_anterior = pd.read_excel(io.BytesIO(sabana_anterior_content), sheet_name='SABANA')
        except ValueError as exc:
            raise ValueError(
                f"El archivo de la sábana anterior no tiene una hoja llamada 'SABANA': {exc}"
            ) from exc
        except Exception as exc:
            raise ValueError(f"No se pudo leer el archivo de la sábana anterior: {exc}") from exc
        df_sabana_anterior.columns = [str(c).strip() for c in df_sabana_anterior.columns]

        columnas_clave = ['ID', 'Referencia', 'Talla', 'Color']
        faltantes_clave = [c for c in columnas_clave if c not in df_sabana_anterior.columns]
        if faltantes_clave:
            raise ValueError(
                f"El archivo de la sábana anterior no tiene la estructura esperada. Faltan columnas: {faltantes_clave}"
            )

        for col in columnas_clave:
            df_sabana_anterior[col] = df_sabana_anterior[col].astype(str).str.strip().str.upper()
        skus_sabana_anterior = set(
            zip(df_sabana_anterior['ID'], df_sabana_anterior['Referencia'], df_sabana_anterior['Talla'], df_sabana_anterior['Color'])
        )

        claves_actual = pd.Series(list(zip(
            df['ID'].astype(str).str.strip().str.upper(),
            df['Referencia'].astype(str).str.strip().str.upper(),
            df['Talla'].astype(str).str.strip().str.upper(),
            df['Color'].astype(str).str.strip().str.upper(),
        )), index=df.index)
        mask_sku_ya_enviado = claves_actual.isin(skus_sabana_anterior)
    else:
        mask_sku_ya_enviado = pd.Series(False, index=df.index)

    reglas_exclusion = [
        ('Chaqueta fuera de clima frío', mask_chaqueta_calido),
        ('Buzo en clima cálido', mask_buzo_calido),
        ('CO766 con clasificación MTA-O/MTA-OS', mask_co766),
        ('SKU ya enviado en la sábana anterior', mask_sku_ya_enviado),
    ]
    resumen_exclusiones = []
    for nombre_regla, mask_regla in reglas_exclusion:
        mask_con_necesidad = mask_regla & (necesidad_antes_reglas > 0)
        if mask_con_necesidad.any():
            filas = df.loc[mask_con_necesidad]
            resumen_exclusiones.append({
                'regla': nombre_regla,
                'filas': int(mask_con_necesidad.sum()),
                'unidades_excluidas': round(float(necesidad_antes_reglas[mask_con_necesidad].sum()), 1),
                'tiendas': int(filas['ID'].nunique()),
                'referencias': int(filas['Referencia'].nunique()),
            })

    df['NECESIDAD'] = np.where(mask_chaqueta_calido, 0, df['NECESIDAD'])
    df['NECESIDAD'] = np.where(mask_buzo_calido, 0, df['NECESIDAD'])
    df['NECESIDAD'] = np.where(mask_co766, 0, df['NECESIDAD'])
    df['NECESIDAD'] = np.where(mask_sku_ya_enviado, 0, df['NECESIDAD'])

    if forzados_manual:
        # Reordenar: las filas forzadas (PRIORIDAD=9999) deben procesarse primero dentro de su
        # tienda en el loop de asignación, para no quedar relegadas frente al resto de categorías.
        df = df.sort_values(by=['ORDEN', 'PRIORIDAD'], ascending=[True, False])

    # Reparto equitativo del SABANA entre los géneros habilitados por tienda (outlets mixtos:
    # Bebé/Caminador/Niña/Niño). Sin esto, el género con más referencias disponibles en bodega
    # (normalmente Niña/Niño) agota el presupuesto de la tienda antes de llegar a los demás.
    # Por defecto cada género habilitado recibe una parte igual del SABANA; reparto_genero_manual
    # permite fijar el % de uno o más géneros puntuales, y el resto de géneros de esa misma tienda
    # se reparten equitativamente lo que quede.
    generos_por_tienda = df.groupby('ID')['GENERO'].transform('nunique')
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
            mask_store = df['ID'] == store_id
            if not mask_store.any():
                continue
            generos_tienda = df.loc[mask_store, 'GENERO'].unique().tolist()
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
                mask_genero = mask_store & (df['GENERO'] == genero)
                df.loc[mask_genero, 'CupoGeneroPct'] = pct

    df['CupoGenero'] = df['CupoGeneroPct'] * df['SABANA']

    # Reparto del Requerido entre referencias de la MISMA tienda+bucket (Género+Tipo+Talla),
    # proporcional a su venta real — no por el orden incidental en que llegaron de SQL. Las
    # referencias con venta se reparten el Requerido según su peso de venta; las que no tienen
    # venta (referencia nueva, nunca distribuida) reciben un cargue mínimo fijo (el mismo colchón)
    # en vez de quedar en 0 solo por estar de últimas en la fila.
    grupo_bucket = ['ID', 'GENERO', 'TIPO_DE_PRENDA', 'Talla']
    df['VentasGrupo'] = df.groupby(grupo_bucket)['UNIDADES'].transform('sum')
    df['PesoVenta'] = np.where(df['VentasGrupo'] > 0, df['UNIDADES'] / df['VentasGrupo'], 0)

    # 7. Algoritmo de Asignación (Loop)
    df['SabanaFinal'] = 0
    df['Disponible2'] = df['Disponible']
    tiendas_list = df['ID'].unique().tolist()

    for tid in tiendas_list:
        df['NECESIDAD2'] = np.where(df['ID'] == tid, df['NECESIDAD'], 0)
        df['AcumuladoNec'] = df.groupby(['Referencia', 'Talla','Color'])['NECESIDAD2'].cumsum()
        df['Asignado'] = np.where(df['AcumuladoNec'] <= df['Disponible'], df['NECESIDAD2'], np.maximum(df['Disponible']-(df['AcumuladoNec']-df['NECESIDAD2']), 0))

        # Piso para referencias sin venta: lo mínimo entre lo que de verdad necesitan (Asignado,
        # ya topado por el disponible de bodega) y el cargue mínimo fijo.
        df['PisoMinimo'] = np.where(df['UNIDADES'] == 0, np.minimum(df['Asignado'], df['Colchon']), 0)
        df['ReservaMinimos'] = df.groupby(grupo_bucket)['PisoMinimo'].transform('sum')
        # Lo que queda del Requerido después de apartar los pisos mínimos se reparte proporcional
        # a la venta entre las referencias que sí venden.
        df['RequeridoParaVenta'] = np.maximum(df['Requerido'].fillna(0) - df['ReservaMinimos'], 0)
        df['CuotaVenta'] = df['RequeridoParaVenta'] * df['PesoVenta']
        df['Sabana'] = np.where(
            df['UNIDADES'] == 0,
            df['PisoMinimo'],
            np.minimum(df['Asignado'], df['CuotaVenta'])
        )

        df['AcumuladoGenero'] = df.groupby(['ID', 'GENERO'])['Sabana'].cumsum()
        df['SabanaGenero'] = np.where(df['AcumuladoGenero'] <= df['CupoGenero'], df['Sabana'], np.maximum(df['CupoGenero']-(df['AcumuladoGenero']-df['Sabana']), 0))

        df['AcumuladoTech'] = df.groupby(['ID'])['SabanaGenero'].cumsum()
        sabana_final_tid = np.where(df['AcumuladoTech'] <= df['SABANA'], df['SabanaGenero'], np.maximum(round(df['SABANA'], 0)-(df['AcumuladoTech']-df['SabanaGenero']), 0))

        # Tope de concentración por SKU: ninguna tienda se lleva más de `tope_concentracion_sku`
        # unidades de una misma referencia+talla+color en esta corrida. Solo actúa cuando el
        # cálculo natural superaría el tope (si no, np.minimum no cambia nada); el remanente queda
        # en 'Disponible' para que otra tienda elegible de la misma talla lo pueda tomar más adelante.
        if tope_concentracion_sku is not None:
            sabana_final_tid = np.minimum(sabana_final_tid, tope_concentracion_sku)

        df['SabanaFinal'] = np.where(df['ID'] == tid, sabana_final_tid, df['SabanaFinal'])

        df['Gastado'] = df.groupby(['Referencia', 'Talla','Color'])['SabanaFinal'].transform('sum')
        df['Disponible'] = df['Disponible2'] - df['Gastado']

    df['SabanaFinal'] = df['SabanaFinal'].fillna(0).astype(int)

    # SabanaFinal Ajustada: columna adicional de referencia, no reemplaza a SabanaFinal.
    # Tope de 40 unidades (si SabanaFinal < 40, queda igual); como SabanaFinal nunca supera a
    # NECESIDAD por construcción del algoritmo (cada tope de la cascada es <= NECESIDAD), esta
    # columna también queda siempre <= NECESIDAD.
    if tope_sabana_ajustada is not None:
        df['SabanaFinal Ajustada'] = np.minimum(df['SabanaFinal'], tope_sabana_ajustada).astype(int)

    # 8. Exportar resultado
    output = io.BytesIO()
    df.to_excel(output, sheet_name='Hoja1', index=False)
    output.seek(0)

    return output, resumen_exclusiones
