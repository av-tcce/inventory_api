"""
Orquestador del módulo "Sábana disponible PT100": distribuye el 100% del disponible en bodega
PT100 (reportado por el archivo de logística) hacia las tiendas elegibles según su
clasificación (regla de destino), su compatibilidad de género y, para outlets mixtos, el % de
producto estelar configurado — en proporción a la venta de cada tienda.

Reutiliza de services/sabana_shared.py (motor de Sábanas Outlet, sin tocarlo): obtención de
ventas/inventario en tienda/compromisos, compatibilidad de género, cupo de género y el loop de
asignación por cascada (aquí sin la pasada de "Requerido" propia de Outlet — ver
usar_requerido_por_venta=False). La Pasada 2 (reparto del sobrante) es propia de PT100 y vive
en services/pt100_calculo_service.py.
"""
import io

import numpy as np
import pandas as pd
import pyodbc

from config import settings
from services.pt100_logistica_service import leer_archivo_logistica
from services.pt100_maestra_service import leer_maestra_descuentos
from services.pt100_config_service import cargar_config
from services.pt100_destino_service import (
    clasificar_tipo_tienda,
    aplicar_regla_destino,
    clasificaciones_sin_destino,
)
from services.pt100_calculo_service import reparto_sobrante_proporcional
from services.sabana_shared import (
    obtener_compromisos,
    obtener_inventario_tiendas,
    obtener_ventas,
    aplicar_compatibilidad_genero,
    calcular_cupo_genero,
    asignar_sabana_por_cascada,
)

RUTA_MATRIZ = r"\\10.10.10.56\InteligenciaNegocios\INTELIGENCIA\ANGEL\Proyecto Segmentacion\BD_Segmentacion.xlsx"

GENEROS_DISPONIBLES = [
    'MUJER', 'HOMBRE', 'NIÑA', 'NIÑO',
    'CAMINADOR NIÑO', 'CAMINADOR NIÑA',
    'BEBE NIÑO', 'BEBE NIÑA',
    'JUNIOR NIÑO', 'JUNIOR NIÑA',
]


def _obtener_tiendas_master_pt100(conn, formatos: list[str], climas: list[str] = None, estados: list[str] = None) -> pd.DataFrame:
    """Igual que sabana_shared.obtener_tiendas_master, pero además trae FORMATO2 (necesario
    para distinguir OUTLET 100% de OUTLET MIXTO, que Sábanas Outlet no necesita)."""
    condiciones = ["FORMATO IN ({})".format(', '.join('?' for _ in formatos))]
    params = list(formatos)
    if climas:
        condiciones.append("CLIMA IN ({})".format(', '.join('?' for _ in climas)))
        params.extend(climas)
    if estados:
        condiciones.append("ESTADO IN ({})".format(', '.join('?' for _ in estados)))
        params.extend(estados)

    query = """
    SELECT EQ_COD2, FORMATO, FORMATO2, ZONA_VENTAS, CLIMA, TIENDAS_II, TOP_VENTA, RANK_VTA, GENERO AS GENERO_TIENDA, NOTAS
    FROM MAESTRA_ALMACENES
    WHERE {}
    """.format(' AND '.join(condiciones))
    return pd.read_sql(query, conn, params=params)


def _normalizar(series: pd.Series) -> pd.Series:
    return series.astype(str).str.strip().str.upper()


def construir_universo_referencias(logistica_content: bytes, maestra_content: bytes, config: dict, regla_destino: dict = None, maestra_filename: str = None, zonas_seleccionadas: list[str] = None) -> dict:
    """
    Cruza el disponible de logística con la Maestra de Descuentos y aplica la regla de destino.
    Devuelve: df_elegibles (con DESTINO asignado), df_no_encontradas, clasificaciones_nuevas,
    alertas_maestra, resumen_logistica.

    `zonas_seleccionadas`: de qué zona(s) de bodega tomar el disponible (p. ej. ['PT100']); el
    archivo puede traer varias zonas (PT100, PT102 de devoluciones, etc.) y nunca se asume una
    fija. None = sin filtrar por zona (solo para la vista previa de validación de archivos).
    """
    resultado_logistica = leer_archivo_logistica(logistica_content, zonas_seleccionadas=zonas_seleccionadas)
    df_sku = resultado_logistica["df_sku"]

    resultado_maestra = leer_maestra_descuentos(maestra_content, nombre_archivo=maestra_filename)
    df_maestra = resultado_maestra["df_maestra"]

    df_sku = df_sku.copy()
    df_sku["REF_NORM"] = _normalizar(df_sku["Referencia"])

    df_cruce = pd.merge(df_sku, df_maestra, on="REF_NORM", how="left")
    df_cruce = df_cruce.rename(columns={
        "CLASI ESTELARES": "CLASIF_ESTELARES",
        "CLASIF PCCION": "CLASIF_PCCION",
        "TIPO DE PRENDA": "TIPO_DE_PRENDA",
    })

    mask_no_encontrada = df_cruce["REF"].isna()
    df_no_encontradas = df_cruce[mask_no_encontrada].copy()
    df_encontradas = df_cruce[~mask_no_encontrada].copy()

    regla = regla_destino if regla_destino is not None else config["regla_destino"]
    df_con_destino = aplicar_regla_destino(df_encontradas, regla)
    clasificaciones_nuevas = clasificaciones_sin_destino(df_con_destino)

    return {
        "df_con_destino": df_con_destino,
        "df_no_encontradas": df_no_encontradas,
        "clasificaciones_nuevas": clasificaciones_nuevas,
        "alertas_maestra": resultado_maestra["alertas"],
        "resumen_logistica": resultado_logistica["resumen"],
    }


def generate_sabana_pt100(
    logistica_content: bytes,
    maestra_content: bytes,
    tiendas_destino: str = "TODAS",
    tiendas_puntuales: list[str] = None,
    porcentaje_estelar_en_mixto: float = None,
    dias_venta: int = 31,
    tope_concentracion_sku: int = None,
    tope_total_tienda: float = None,
    regla_destino_override: dict = None,
    maestra_filename: str = None,
    zonas_seleccionadas: list[str] = None,
):
    if not zonas_seleccionadas:
        raise ValueError(
            "Selecciona de qué zona(s) de bodega tomar el disponible antes de generar la "
            "distribución (el archivo de logística puede traer varias)."
        )

    config = cargar_config()
    if porcentaje_estelar_en_mixto is None:
        porcentaje_estelar_en_mixto = config["porcentaje_estelar_en_mixto_default"]

    universo = construir_universo_referencias(
        logistica_content, maestra_content, config, regla_destino_override,
        maestra_filename=maestra_filename, zonas_seleccionadas=zonas_seleccionadas,
    )
    df_con_destino = universo["df_con_destino"]

    df_no_va = df_con_destino[df_con_destino["DESTINO"] == "NO VA"].copy()
    df_sin_destino = df_con_destino[df_con_destino["DESTINO"].isna()].copy()
    df_distribuibles = df_con_destino[~df_con_destino["DESTINO"].isin(["NO VA"]) & df_con_destino["DESTINO"].notna()].copy()

    reglas_negocio = config["reglas_negocio"]

    conn_bod = pyodbc.connect(settings.get_connection_string("bodega"))
    conn_inte = pyodbc.connect(settings.get_connection_string("default"))
    conn_inv = pyodbc.connect(settings.get_connection_string("stocks"))

    try:
        df_COMP = obtener_compromisos(conn_bod)
        conn_bod.close()

        df_inv = obtener_inventario_tiendas(conn_inv)
        conn_inv.close()

        formatos_universo = list(config["grupos_tienda"]["formatos_estelares"]) + [
            'OUTLET MIC', 'OUTLET LITTLE MIC', 'OUTLET MOVIES',
        ]
        df_tiendas_master = _obtener_tiendas_master_pt100(
            conn_inte, formatos=formatos_universo,
            climas=['INTERMEDIO', 'FRIO', 'CALIDO'], estados=['ACTIVA', 'APERTURA'],
        )
        df_ventas = obtener_ventas(conn_inte, dias=dias_venta)
    finally:
        conn_inte.close()

    df_tiendas_master = df_tiendas_master.copy()
    clasificacion_tienda = df_tiendas_master.apply(
        lambda fila: clasificar_tipo_tienda(fila["FORMATO"], fila["FORMATO2"], config), axis=1
    )
    df_tiendas_master["TIPO_TIENDA"] = clasificacion_tienda.map(lambda c: c["tipo"])
    df_tiendas_master["TIPO_TIENDA_AMBIGUO"] = clasificacion_tienda.map(lambda c: c["ambiguo"])
    df_tiendas_master = df_tiendas_master[df_tiendas_master["TIPO_TIENDA"].notna()]

    alertas_tiendas_ambiguas = df_tiendas_master.loc[
        df_tiendas_master["TIPO_TIENDA_AMBIGUO"], ["EQ_COD2", "FORMATO", "FORMATO2", "TIPO_TIENDA"]
    ].to_dict("records")

    tiendas_sin_destino_valido = []
    if tiendas_destino == "PUNTUALES" and tiendas_puntuales:
        seleccionadas = {t.strip().upper() for t in tiendas_puntuales}
        df_tiendas_master = df_tiendas_master[df_tiendas_master["EQ_COD2"].isin(seleccionadas)]
        encontradas = set(df_tiendas_master["EQ_COD2"])
        tiendas_sin_destino_valido = sorted(seleccionadas - encontradas)

    df_tiendas_master["ORDEN"] = pd.to_numeric(df_tiendas_master["RANK_VTA"], errors="coerce").fillna(999).astype(int)
    df_tiendas_master["ORDEN"] = np.where(
        df_tiendas_master["EQ_COD2"] == reglas_negocio["tienda_siempre_primero"], 1, df_tiendas_master["ORDEN"]
    )

    df = pd.merge(df_distribuibles, df_tiendas_master, how="cross")
    df = df.rename(columns={"EQ_COD2": "ID"})

    # Vectorizado a propósito (nada de .apply(axis=1)): con 0 filas, un .apply(axis=1) sobre un
    # DataFrame vacío igual invoca la función una vez con una fila "dummy" para inferir el tipo
    # de salida, y el resultado de `df[mask_vacio]` colapsa a 0 columnas — lo que más adelante
    # revienta aplicar_compatibilidad_genero con un KeyError('GENERO_TIENDA') al hacer merge
    # contra un DataFrame que ya no tiene ninguna columna. Pasa cuando el cruce de archivos +
    # destino + tiendas puntuales deja el universo en cero filas (por ejemplo, ninguna tienda
    # puntual válida para ese destino).
    mask_elegible = (
        ((df["DESTINO"] == "ESTELARES") & df["TIPO_TIENDA"].isin(["ESTELAR", "OUTLET_MIXTO"]))
        | ((df["DESTINO"] == "OUTLETS") & df["TIPO_TIENDA"].isin(["OUTLET_100", "OUTLET_MIXTO"]))
        | (df["DESTINO"] == "AMBOS")
    )
    df = df[mask_elegible].copy()

    df = aplicar_compatibilidad_genero(df, ruta_matriz=RUTA_MATRIZ, generos_disponibles=GENEROS_DISPONIBLES)
    # La matriz de segmentación deja columnas 0/1 por género (una por cada valor de
    # GENEROS_DISPONIBLES) y 'AplicaGenero' ya usados: no aportan nada a la sábana de salida.
    df = df.drop(columns=[g for g in GENEROS_DISPONIBLES if g in df.columns] + ['AplicaGenero'], errors='ignore')

    # SKUs que, tras filtrar por destino/tipo de tienda/género/tiendas puntuales, no quedaron
    # con NINGUNA tienda elegible: nunca entran a `df` (el cross join las habría traído, pero
    # _es_elegible o la compatibilidad de género las descartó por completo). Deben reportarse
    # como "Sin tienda elegible" igual que un sobrante de la Pasada 2 sin candidatos.
    skus_distribuibles = set(zip(df_distribuibles['Referencia'], df_distribuibles['Talla'], df_distribuibles['Color']))
    skus_con_tienda = set(zip(df['Referencia'], df['Talla'], df['Color'])) if not df.empty else set()
    claves_sin_tienda_elegible = skus_distribuibles - skus_con_tienda
    if df_distribuibles.empty or not claves_sin_tienda_elegible:
        df_sin_tienda_elegible = df_distribuibles.iloc[0:0]
    else:
        mask_sin_tienda = df_distribuibles.apply(
            lambda f: (f['Referencia'], f['Talla'], f['Color']) in claves_sin_tienda_elegible, axis=1
        )
        df_sin_tienda_elegible = df_distribuibles[mask_sin_tienda]

    for df_tmp in (df_ventas, df_inv, df_COMP):
        for col in df_tmp.columns:
            if col in ['CODALMACEN', 'REFERENCIA', 'TALLA', 'COLOR', 'REFPROVEEDOR', 'ID']:
                df_tmp[col] = df_tmp[col].astype(str).str.strip().str.upper()

    df["Ref_Norm"] = _normalizar(df["Referencia"])
    df["Color_Norm"] = _normalizar(df["Color"])
    df["Talla_Norm"] = _normalizar(df["Talla"])

    df = pd.merge(df, df_ventas, left_on=['ID', 'Ref_Norm', 'Talla_Norm', 'Color_Norm'], right_on=['CODALMACEN', 'REFERENCIA', 'TALLA', 'COLOR'], how='left')
    df.drop(['CODALMACEN', 'REFERENCIA', 'TALLA', 'COLOR'], axis=1, inplace=True, errors='ignore')
    df['UNIDADES'] = df['UNIDADES'].fillna(0).astype(int)

    df_inv = df_inv.copy()
    df_inv['CODALMACEN_FULL'] = "CO" + df_inv['CODALMACEN'].astype(str)
    df = pd.merge(df, df_inv, left_on=['ID', 'Ref_Norm', 'Talla_Norm', 'Color_Norm'], right_on=['CODALMACEN_FULL', 'REFPROVEEDOR', 'TALLA', 'COLOR'], how='left')
    df.drop(['CODALMACEN', 'CODALMACEN_FULL', 'REFPROVEEDOR', 'TALLA', 'COLOR'], axis=1, inplace=True, errors='ignore')
    df['INV_TOTAL'] = df['INV_TOTAL'].fillna(0).astype(int)

    df = pd.merge(df, df_COMP, left_on=['ID', 'Ref_Norm', 'Talla_Norm', 'Color_Norm'], right_on=['ID', 'REFERENCIA', 'TALLA', 'COLOR'], how='left')
    df.drop(['REFERENCIA', 'TALLA', 'COLOR'], axis=1, inplace=True, errors='ignore')
    df['COMPROMISO'] = df['COMPROMISO'].fillna(0).astype(int)

    tiendas_especiales = reglas_negocio["tiendas_especiales"]
    df['Colchon'] = np.where(df['ID'].isin(tiendas_especiales), reglas_negocio["colchon_especial"], reglas_negocio["colchon_estandar"])
    df['NECESIDAD'] = np.maximum(df['UNIDADES'] + df['Colchon'] - df['INV_TOTAL'] - df['COMPROMISO'], 0)

    mask_estelar_en_mixto = (df['DESTINO'] == 'ESTELARES') & (df['TIPO_TIENDA'] == 'OUTLET_MIXTO')
    df['NECESIDAD'] = np.where(mask_estelar_en_mixto, df['NECESIDAD'] * (porcentaje_estelar_en_mixto / 100.0), df['NECESIDAD'])

    necesidad_antes_reglas = df['NECESIDAD'].copy()
    mask_chaqueta_fuera_frio = pd.Series(False, index=df.index)
    mask_buzo_calido = pd.Series(False, index=df.index)
    mask_co766 = pd.Series(False, index=df.index)
    if reglas_negocio.get("excluir_chaqueta_fuera_de_frio"):
        mask_chaqueta_fuera_frio = (df['TIPO_DE_PRENDA'] == 'CHAQUETA') & (df['CLIMA'] != 'FRIO')
    if reglas_negocio.get("excluir_buzo_en_calido"):
        mask_buzo_calido = (df['TIPO_DE_PRENDA'] == 'BUZO') & (df['CLIMA'] == 'CALIDO')
    for tienda, clasificaciones in reglas_negocio.get("tienda_restringida_clasificaciones", {}).items():
        mask_co766 = mask_co766 | ((df['ID'] == tienda) & (df['CLASIF_ESTELARES'].isin(clasificaciones)))

    resumen_exclusiones = []
    for nombre, mask in [
        ('Chaqueta fuera de clima frío', mask_chaqueta_fuera_frio),
        ('Buzo en clima cálido', mask_buzo_calido),
        ('Tienda restringida por clasificación', mask_co766),
    ]:
        mask_con_necesidad = mask & (necesidad_antes_reglas > 0)
        if mask_con_necesidad.any():
            filas = df.loc[mask_con_necesidad]
            resumen_exclusiones.append({
                'regla': nombre,
                'filas': int(mask_con_necesidad.sum()),
                'unidades_excluidas': round(float(necesidad_antes_reglas[mask_con_necesidad].sum()), 1),
                'tiendas': int(filas['ID'].nunique()),
                'referencias': int(filas['Referencia'].nunique()),
            })

    df['NECESIDAD'] = np.where(mask_chaqueta_fuera_frio | mask_buzo_calido | mask_co766, 0, df['NECESIDAD'])

    df = df.sort_values(by=['ORDEN'], ascending=[True])

    df['SABANA'] = tope_total_tienda if tope_total_tienda is not None else np.inf
    df = calcular_cupo_genero(df)

    df['Disponible'] = df['Cantidad']
    df = asignar_sabana_por_cascada(
        df, grupo_bucket=['ID', 'GENERO'], tope_concentracion_sku=tope_concentracion_sku,
        usar_requerido_por_venta=False,
    )

    resultado_sobrante = reparto_sobrante_proporcional(df, tope_concentracion_sku=tope_concentracion_sku)
    df = resultado_sobrante['df']
    no_distribuido_sobrante = resultado_sobrante['no_distribuido']

    df['SabanaTotal'] = df['SabanaFinal'] + df['SabanaSobrante']
    df['ORIGEN'] = np.where(
        (df['SabanaFinal'] > 0) & (df['SabanaSobrante'] > 0), 'VENTA+SOBRANTE',
        np.where(df['SabanaFinal'] > 0, 'VENTA', np.where(df['SabanaSobrante'] > 0, 'SOBRANTE', ''))
    )

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
        df.to_excel(writer, sheet_name='Sabana', index=False)

        resumen_filas = [
            {'concepto': f'Unidades en archivo de logística (zona(s) {", ".join(zonas_seleccionadas)}, Disponible)', 'valor': universo['resumen_logistica']['unidades_disponibles']},
            {'concepto': 'Unidades distribuidas (venta)', 'valor': int(df['SabanaFinal'].sum())},
            {'concepto': 'Unidades distribuidas (sobrante)', 'valor': int(df['SabanaSobrante'].sum())},
            {'concepto': 'Unidades sin distribuir (sobrante por tope / sin tienda elegible)', 'valor': sum(x['unidades'] for x in no_distribuido_sobrante) + (int(df_sin_tienda_elegible['Cantidad'].sum()) if not df_sin_tienda_elegible.empty else 0)},
            {'concepto': 'Unidades No va', 'valor': int(df_no_va['Cantidad'].sum()) if not df_no_va.empty else 0},
            {'concepto': 'Unidades sin destino (clasificación nueva)', 'valor': int(df_sin_destino['Cantidad'].sum()) if not df_sin_destino.empty else 0},
            {'concepto': 'Unidades no encontradas en la Maestra', 'valor': int(universo['df_no_encontradas']['Cantidad'].sum()) if not universo['df_no_encontradas'].empty else 0},
        ]
        pd.DataFrame(resumen_filas).to_excel(writer, sheet_name='Resumen', index=False)

        no_distribuido_filas = list(no_distribuido_sobrante)
        if not df_sin_tienda_elegible.empty:
            for _, fila in df_sin_tienda_elegible.iterrows():
                no_distribuido_filas.append({'Referencia': fila['Referencia'], 'Talla': fila['Talla'], 'Color': fila['Color'], 'unidades': int(fila['Cantidad']), 'motivo': 'Sin tienda elegible'})
        if not df_no_va.empty:
            for _, fila in df_no_va.iterrows():
                no_distribuido_filas.append({'Referencia': fila['Referencia'], 'Talla': fila['Talla'], 'Color': fila['Color'], 'unidades': int(fila['Cantidad']), 'motivo': 'No va'})
        if not df_sin_destino.empty:
            for _, fila in df_sin_destino.iterrows():
                no_distribuido_filas.append({'Referencia': fila['Referencia'], 'Talla': fila['Talla'], 'Color': fila['Color'], 'unidades': int(fila['Cantidad']), 'motivo': 'Sin destino'})
        if not universo['df_no_encontradas'].empty:
            for _, fila in universo['df_no_encontradas'].iterrows():
                no_distribuido_filas.append({'Referencia': fila['Referencia'], 'Talla': fila['Talla'], 'Color': fila['Color'], 'unidades': int(fila['Cantidad']), 'motivo': 'No encontrada'})
        pd.DataFrame(no_distribuido_filas).to_excel(writer, sheet_name='No distribuido', index=False)

        pd.DataFrame(resumen_exclusiones).to_excel(writer, sheet_name='Exclusiones', index=False)

        alertas_filas = list(universo['alertas_maestra'])
        for alerta in alertas_tiendas_ambiguas:
            alertas_filas.append({'tipo': 'FORMATO2 ambiguo, tratado por configuración', **alerta})
        for clasificacion in universo['clasificaciones_nuevas']:
            alertas_filas.append({'tipo': 'Clasificación nueva sin destino', 'clasificacion': clasificacion})
        for tienda in tiendas_sin_destino_valido:
            alertas_filas.append({'tipo': 'Tienda puntual no encontrada en el universo elegible', 'tienda': tienda})
        pd.DataFrame(alertas_filas).to_excel(writer, sheet_name='Alertas de datos', index=False)

    output.seek(0)

    resumen_pantalla = {
        'distribuidas_venta': int(df['SabanaFinal'].sum()),
        'distribuidas_sobrante': int(df['SabanaSobrante'].sum()),
        'sin_distribuir': sum(x['unidades'] for x in no_distribuido_sobrante) + (int(df_sin_tienda_elegible['Cantidad'].sum()) if not df_sin_tienda_elegible.empty else 0),
        'no_va': int(df_no_va['Cantidad'].sum()) if not df_no_va.empty else 0,
        'sin_destino': int(df_sin_destino['Cantidad'].sum()) if not df_sin_destino.empty else 0,
        'no_encontradas': int(universo['df_no_encontradas']['Cantidad'].sum()) if not universo['df_no_encontradas'].empty else 0,
        'tiendas_destino': int(df['ID'].nunique()),
    }

    return output, resumen_exclusiones, resumen_pantalla
