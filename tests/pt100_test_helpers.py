"""Arnés de pruebas para generate_sabana_pt100(): simula BD, red (Matriz) y Maestra de
Descuentos (que normalmente se lee con pyxlsb) sin tocar ninguno de los dos."""
import io
from unittest.mock import MagicMock, patch

import pandas as pd

import services.pt100_service as pt100_service
import services.pt100_maestra_service as pt100_maestra_service

GENEROS = pt100_service.GENEROS_DISPONIBLES
_REAL_READ_EXCEL = pd.read_excel


def construir_escenario_pt100():
    df_maestra_raw = pd.DataFrame([
        ("R1", "MARCA1", "MUJER", "CAMISA", "P1", "MTA"),          # -> ESTELARES
        ("R2", "MARCA1", "MUJER", "CAMISA", "P1", "MTA-R"),        # -> OUTLETS
        ("R3", "MARCA1", "MUJER", "CAMISA", "P1", "BAZAR"),        # -> NO VA
    ], columns=["REF", "MARCA", "GENERO", "TIPO DE PRENDA", "CLASIF PCCION", "CLASI ESTELARES"])

    # RANK_VTA como texto ("1", no 1): así llega realmente desde MAESTRA_ALMACENES (nvarchar).
    # Un fixture con int aquí no habría detectado el TypeError de comparar texto con 0 que
    # reventaba reparto_sobrante_proporcional con datos reales.
    df_tiendas_master = pd.DataFrame([
        ("T_EST", "MIC", "MIC", "Z1", "FRIO", "TIENDA EST", "A", "1", "MUJER", None),
        ("T_OUT100", "OUTLET MIC", "OUTLET 100%", "Z1", "FRIO", "TIENDA 100", "A", "2", "MUJER", None),
        ("T_MIXTO", "OUTLET MIC", "OUTLET MIXTO", "Z1", "FRIO", "TIENDA MIXTA", "A", "3", "MUJER", None),
    ], columns=["EQ_COD2", "FORMATO", "FORMATO2", "ZONA_VENTAS", "CLIMA", "TIENDAS_II", "TOP_VENTA", "RANK_VTA", "GENERO_TIENDA", "NOTAS"])

    df_ventas = pd.DataFrame(columns=["CODALMACEN", "REFERENCIA", "COLOR", "TALLA", "UNIDADES"])
    df_COMP = pd.DataFrame(columns=["ID", "REFERENCIA", "TALLA", "COLOR", "COMPROMISO"])
    df_inv = pd.DataFrame(columns=["REFPROVEEDOR", "TALLA", "COLOR", "CODALMACEN", "INV_TOTAL"])

    fila_matriz = {g: (1 if g == "MUJER" else 0) for g in GENEROS}
    df_matriz = pd.DataFrame([{"GENERO_TIENDA": "MUJER", **fila_matriz}])

    return dict(
        df_maestra_raw=df_maestra_raw, df_tiendas_master=df_tiendas_master,
        df_ventas=df_ventas, df_COMP=df_COMP, df_inv=df_inv, df_matriz=df_matriz,
    )


def _crear_logistica_bytes(filas):
    columnas = ["Ubicación", "Contenedor", "Código de barras", "Descripción", "Cantidad",
                "Referencia", "Talla", "Color", "Nombre color", "Zona", "Nombre zona",
                "Estado", "marca", "genero"]
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        pd.DataFrame(filas, columns=columnas).to_excel(writer, sheet_name="detalle de contenedores", index=False)
    output.seek(0)
    return output.getvalue()


def logistica_bytes_default():
    return _crear_logistica_bytes([
        ("U1", "C1", "B1", "D1", "20", "R1", "M", "AZ", "AZUL", "PT100", "Z1", "Disponible", "", ""),
        ("U2", "C1", "B2", "D1", "15", "R2", "M", "NG", "NEGRO", "PT100", "Z1", "Disponible", "", ""),
        ("U3", "C1", "B3", "D1", "5", "R3", "M", "RO", "ROJO", "PT100", "Z1", "Disponible", "", ""),
        ("U4", "C1", "B4", "D1", "3", "R9", "M", "BL", "BLANCO", "PT100", "Z1", "Disponible", "", ""),
    ])


def ejecutar_con_mocks(escenario, maestra_content=b"maestra", **kwargs):
    def fake_read_sql(sql, conn, params=None):
        texto = sql if isinstance(sql, str) else str(sql)
        if "FROM MAESTRA_ALMACENES" in texto:
            return escenario["df_tiendas_master"].copy()
        if "t440_docto_req_int" in texto:
            return escenario["df_COMP"].copy()
        if "STOCKS S" in texto:
            return escenario["df_inv"].copy()
        if "FROM VentasColombia" in texto:
            return escenario["df_ventas"].copy()
        raise AssertionError(f"Consulta SQL no esperada en el mock: {texto[:120]}")

    def fake_read_excel(*args, **fkwargs):
        if fkwargs.get("sheet_name") == "Matriz":
            return escenario["df_matriz"].copy()
        primer_arg = args[0] if args else fkwargs.get("io")
        if isinstance(primer_arg, io.BytesIO):
            return _REAL_READ_EXCEL(*args, **fkwargs)
        raise AssertionError(f"Lectura de Excel no esperada en el mock: args={args}, kwargs={fkwargs}")

    def fake_leer_hoja_dinamica(fuente, sheet_name, columnas, engine=None, filas_busqueda=15):
        df_maestra_raw = escenario["df_maestra_raw"]
        faltantes = [c for c in columnas if c not in df_maestra_raw.columns]
        if faltantes:
            raise ValueError(f"No se encontró la fila de encabezado con las columnas {columnas}")
        return df_maestra_raw[columnas].copy()

    with patch("services.pt100_service.pyodbc.connect", return_value=MagicMock()), \
         patch("services.pt100_service.pd.read_sql", side_effect=fake_read_sql), \
         patch("services.sabana_shared.pd.read_sql", side_effect=fake_read_sql), \
         patch("services.sabana_shared.pd.read_excel", side_effect=fake_read_excel), \
         patch("services.pt100_maestra_service.leer_hoja_con_encabezado_dinamico", side_effect=fake_leer_hoja_dinamica):
        kwargs.setdefault("zonas_seleccionadas", ["PT100"])
        output, resumen_exclusiones, resumen_pantalla = pt100_service.generate_sabana_pt100(
            logistica_content=kwargs.pop("logistica_content", logistica_bytes_default()),
            maestra_content=maestra_content,
            **kwargs,
        )

    df_sabana = pd.read_excel(output, sheet_name="Sabana")
    df_no_distribuido = pd.read_excel(output, sheet_name="No distribuido")
    return {
        "df_sabana": df_sabana, "df_no_distribuido": df_no_distribuido,
        "resumen_exclusiones": resumen_exclusiones, "resumen_pantalla": resumen_pantalla,
        "output": output,
    }
