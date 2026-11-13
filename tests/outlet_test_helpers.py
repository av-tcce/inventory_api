"""
Arnés de pruebas para generate_sabana_outlet() sin tocar BD ni archivos de red:
- pyodbc.connect se reemplaza por un objeto dummy.
- pandas.read_sql se enruta a un DataFrame sintético según una porción distintiva del SQL.
- pandas.read_excel se enruta a un DataFrame sintético según sheet_name, salvo cuando el
  primer argumento es un BytesIO (la lectura del TC INVENTARIO subido), que se deja pasar
  a la implementación real de pandas.
- outlet_service._leer_hoja_con_encabezado_dinamico (Maestra de Descuentos, .xlsb de red)
  se reemplaza directamente, porque su propia lectura no es lógica de negocio a proteger aquí.

Se usa tanto para capturar el comportamiento ANTES del refactor (golden) como para verificar
que el resultado no cambia DESPUÉS.
"""
import io
from unittest.mock import MagicMock, patch

import pandas as pd

import services.outlet_service as outlet_service

_REAL_READ_EXCEL = pd.read_excel


def construir_escenario():
    """Datos sintéticos pequeños pero representativos: 2 tiendas (una especial CO571, una
    CO766), varias reglas de exclusión activas, una referencia sin venta (piso mínimo) y
    Requerido/venta que fuerzan un reparto proporcional."""

    df_inv100 = pd.DataFrame([
        # Referencia, Talla, Color, Bodega, Existencia, Disponible, Compromiso
        ("R1", "M", "AZ", "PT100", 50, 50, 0),
        ("R1", "L", "AZ", "PT100", 50, 50, 0),
        ("R2", "M", "NG", "PT100", 30, 30, 0),   # CHAQUETA
        ("R3", "M", "NG", "PT100", 30, 30, 0),   # BUZO
        ("R4", "M", "BL", "PT100", 20, 20, 0),   # sin venta (piso mínimo)
        ("R5", "M", "RO", "PT100", 10, 10, 0),   # excluida por OBS (campaña)
        ("R6", "M", "RO", "PT100", 10, 10, 0),   # excluida por clasificación inválida
    ], columns=["Referencia", "Talla", "Color", "Bodega", "Existencia", "Disponible", "Compromiso"])

    df_parametrizacion = pd.DataFrame([
        ("R1", "TEXTIL", "CAMISA", "MUJER", "X"),
        ("R2", "TEXTIL", "CHAQUETA", "MUJER", "X"),
        ("R3", "TEXTIL", "BUZO", "MUJER", "X"),
        ("R4", "TEXTIL", "CAMISA", "MUJER", "X"),
        ("R5", "TEXTIL", "CAMISA", "MUJER", "X"),
        ("R6", "TEXTIL", "CAMISA", "MUJER", "X"),
    ], columns=["REFERENCIA", "GRUPO", "TIPO_DE_PRENDA", "GENERO", "PERSONAJE"])

    df_maestra_dcto = pd.DataFrame([
        ("R1", "-", "MTA-CA", "-"),
        ("R2", "-", "MTA-CA", "-"),
        ("R3", "-", "MTA-CA", "-"),
        ("R4", "-", "MTA-CA", "-"),
        ("R5", "HALLOMIC 2022", "MTA-CA", "-"),
        ("R6", "-", "DESCONTINUADO", "-"),
    ], columns=["REF", "OBS", "CLASI ESTELARES", "PROMOCIONAL ESCALA OUTLET"])

    df_clasi = pd.DataFrame([
        ("R1", "MTA-CA"),
        ("R2", "MTA-CA"),
        ("R3", "MTA-CA"),
        ("R4", "MTA-CA"),
        ("R6", "DESCONTINUADO"),
    ], columns=["CodRef", "CLASIFICACION"])

    df_tiendas_master = pd.DataFrame([
        ("CO571", "OUTLET MIC", "ZONA1", "FRIO", "TIENDA 571", "A", 5, "MUJER", None),
        ("CO766", "OUTLET MIC", "ZONA2", "CALIDO", "TIENDA 766", "B", 2, "MUJER", None),
    ], columns=["EQ_COD2", "FORMATO", "ZONA_VENTAS", "CLIMA", "TIENDAS_II", "TOP_VENTA", "RANK_VTA", "GENERO_TIENDA", "NOTAS"])

    df_ventas = pd.DataFrame([
        ("CO571", "R1", "AZ", "M", 20),
        ("CO571", "R1", "AZ", "L", 10),
        ("CO766", "R1", "AZ", "M", 5),
    ], columns=["CODALMACEN", "REFERENCIA", "COLOR", "TALLA", "UNIDADES"])

    df_COMP = pd.DataFrame([
        ("T571", "R1", "M", "AZ", 2),
    ], columns=["ID", "REFERENCIA", "TALLA", "COLOR", "COMPROMISO"])

    df_inv = pd.DataFrame([
        ("R1", "M", "AZ", "571", 3),
    ], columns=["REFPROVEEDOR", "TALLA", "COLOR", "CODALMACEN", "INV_TOTAL"])

    generos = outlet_service.GENEROS_DISPONIBLES
    fila_matriz = {g: (1 if g == "MUJER" else 0) for g in generos}
    df_matriz = pd.DataFrame([{"GENERO_TIENDA": "MUJER", **fila_matriz}])

    df_ciclicidad = pd.DataFrame([
        ("MUJER", "CAMISA", 1.0, 1.0),
        ("MUJER", "CHAQUETA", 1.0, 1.0),
        ("MUJER", "BUZO", 1.0, 1.0),
    ], columns=["GENERO", "TIPO_DE_PRENDA", "FACTOR", "FACTOR SABANA"])

    tc_content = _crear_tc_inventario_bytes()

    return dict(
        df_inv100=df_inv100, df_parametrizacion=df_parametrizacion, df_maestra_dcto=df_maestra_dcto,
        df_clasi=df_clasi, df_tiendas_master=df_tiendas_master, df_ventas=df_ventas, df_COMP=df_COMP,
        df_inv=df_inv, df_matriz=df_matriz, df_ciclicidad=df_ciclicidad, tc_content=tc_content,
    )


def _crear_tc_inventario_bytes():
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        pd.DataFrame({
            "EQ_COD2": ["CO571", "CO766"],
            "SABANA": [100, 60],
        }).to_excel(writer, sheet_name="Cargue", index=False, startrow=8)

        pd.DataFrame({
            "EQ_COD2": ["CO571", "CO571", "CO571", "CO571", "CO766", "CO766", "CO766", "CO766"],
            "GENERO": ["MUJER"] * 8,
            "TIPO_DE_PRENDA": ["CAMISA", "CAMISA", "CHAQUETA", "BUZO", "CAMISA", "CAMISA", "CHAQUETA", "BUZO"],
            "TALLA": ["M", "L", "M", "M", "M", "L", "M", "M"],
            "Requerido": [40, 15, 10, 10, 20, 10, 10, 10],
            "PRIORIDAD": [1, 1, 1, 1, 1, 1, 1, 1],
        }).to_excel(writer, sheet_name="Requerido", index=False, startrow=7)
    output.seek(0)
    return output.getvalue()


def ejecutar_con_mocks(escenario, **kwargs):
    """Llama a outlet_service.generate_sabana_outlet con todo el acceso a BD/red simulado."""

    def fake_read_sql(sql, conn, params=None):
        texto = sql if isinstance(sql, str) else str(sql)
        if "t440_docto_req_int" in texto:
            return escenario["df_COMP"].copy()
        if "STOCKS S" in texto:
            return escenario["df_inv"].copy()
        if "t400_cm_existencia" in texto:
            return escenario["df_inv100"].copy()
        if "FROM PARAMETRIZACION" in texto:
            return escenario["df_parametrizacion"].copy()
        if "FROM Clasificacion" in texto:
            return escenario["df_clasi"].copy()
        if "FROM MAESTRA_ALMACENES" in texto:
            return escenario["df_tiendas_master"].copy()
        if "FROM VentasColombia" in texto:
            return escenario["df_ventas"].copy()
        raise AssertionError(f"Consulta SQL no esperada en el mock: {texto[:120]}")

    def fake_read_excel(*args, **fkwargs):
        sheet_name = fkwargs.get("sheet_name")
        primer_arg = args[0] if args else fkwargs.get("io")
        if sheet_name == "Matriz":
            return escenario["df_matriz"].copy()
        if sheet_name == "Sheet1":
            return escenario["df_ciclicidad"].copy()
        if isinstance(primer_arg, io.BytesIO):
            return _REAL_READ_EXCEL(*args, **fkwargs)
        raise AssertionError(f"Lectura de Excel no esperada en el mock: args={args}, kwargs={fkwargs}")

    def fake_leer_hoja_dinamica(ruta, sheet_name, columnas, engine=None, filas_busqueda=15):
        if ruta == outlet_service.RUTA_MAESTRA_DCTO:
            return escenario["df_maestra_dcto"].copy()
        raise AssertionError(f"Ruta de Maestra de Descuentos no esperada en el mock: {ruta}")

    with patch("services.outlet_service.pyodbc.connect", return_value=MagicMock()), \
         patch("services.outlet_service.pd.read_sql", side_effect=fake_read_sql), \
         patch("services.outlet_service.pd.read_excel", side_effect=fake_read_excel), \
         patch("services.sabana_shared.pd.read_sql", side_effect=fake_read_sql), \
         patch("services.sabana_shared.pd.read_excel", side_effect=fake_read_excel), \
         patch("services.outlet_service._leer_hoja_con_encabezado_dinamico", side_effect=fake_leer_hoja_dinamica):
        output, resumen_exclusiones = outlet_service.generate_sabana_outlet(escenario["tc_content"], **kwargs)

    df_resultado = pd.read_excel(output, sheet_name="Hoja1")
    return df_resultado, resumen_exclusiones
