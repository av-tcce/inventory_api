import io
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.sabana_especial.ingesta import leer_fuente_a, leer_fuente_b, limpiar_cache_fuente_b, preparar_almacenes
from tests.sabana_especial.helpers import cargar_config, cargar_homologacion

CONFIG = cargar_config()
HOMOLOGACION = cargar_homologacion()

COLUMNAS_A = ["Ubicación", "Contenedor", "Código de barras", "Descripción", "Cantidad", "Referencia", "Talla", "Color", "Nombre color"]


def _xlsx_fuente_a(filas, hoja="detalle de contenedores"):
    df = pd.DataFrame(filas, columns=COLUMNAS_A)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf) as writer:
        df.to_excel(writer, sheet_name=hoja, index=False)
    return buf.getvalue()


def test_leer_fuente_a_happy_path():
    contenido = _xlsx_fuente_a([("PT100", "C1", "SKU1", "Camiseta", "5", "R1", "M", "AZUL", "Azul")])
    resultado = leer_fuente_a(contenido, CONFIG)
    assert resultado["hoja"] == "detalle de contenedores"
    assert resultado["df"]["Cantidad"].iloc[0] == 5
    assert resultado["alertas"] == []


def test_leer_fuente_a_falla_claro_si_falta_columna_obligatoria():
    columnas_sin_contenedor = [c for c in COLUMNAS_A if c != "Contenedor"]
    df = pd.DataFrame([["PT100", "SKU1", "Camiseta", "5", "R1", "M", "AZUL", "Azul"]], columns=columnas_sin_contenedor)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf) as writer:
        df.to_excel(writer, sheet_name="detalle de contenedores", index=False)
    with pytest.raises(ValueError, match="Contenedor"):
        leer_fuente_a(buf.getvalue(), CONFIG)


def test_leer_fuente_a_encuentra_la_hoja_aunque_el_nombre_difiera():
    contenido = _xlsx_fuente_a([("PT100", "C1", "SKU1", "Camiseta", "5", "R1", "M", "AZUL", "Azul")], hoja="Hoja1")
    resultado = leer_fuente_a(contenido, CONFIG)
    assert resultado["hoja"] == "Hoja1"


def _xlsb_simulado_como_xlsx(filas_encabezado_arriba, encabezados, filas_datos, hoja="MAESTRA"):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = hoja
    for _ in range(filas_encabezado_arriba):
        ws.append(["campaña", "", "", "", "", ""])
    ws.append(encabezados)
    for fila in filas_datos:
        ws.append(fila)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_leer_fuente_b_admite_referencia_o_ref_como_alias():
    limpiar_cache_fuente_b()
    contenido = _xlsb_simulado_como_xlsx(
        3, ["REFERENCIA", "MARCA", "GENERO", "TIPO DE PRENDA", "CLASIF PCCION", "CLASI ESTELARES"],
        [["R1", "M1", "MUJER", "CAMISA", "P1", "MTA"]],
    )
    resultado = leer_fuente_b(contenido, CONFIG)
    assert resultado["df_maestra"]["referencia"].iloc[0] == "R1"
    assert resultado["df_maestra"]["genero"].iloc[0] == "MUJER"


def test_leer_fuente_b_funciona_sin_columna_sabana_outlet_opcional():
    limpiar_cache_fuente_b()
    contenido = _xlsb_simulado_como_xlsx(
        3, ["REF", "MARCA", "GENERO", "TIPO DE PRENDA", "CLASIF PCCION", "CLASI ESTELARES"],
        [["R1", "M1", "MUJER", "CAMISA", "P1", "MTA"]],
    )
    resultado = leer_fuente_b(contenido, CONFIG)
    assert resultado["df_maestra"]["sabana_outlet"].iloc[0] == ""


def test_leer_fuente_b_lee_sabana_outlet_cuando_existe():
    limpiar_cache_fuente_b()
    contenido = _xlsb_simulado_como_xlsx(
        3, ["REF", "MARCA", "GENERO", "TIPO DE PRENDA", "CLASIF PCCION", "CLASI ESTELARES", "SABANA OUTLET"],
        [["R1", "M1", "MUJER", "CAMISA", "P1", "MTA", "SI"]],
    )
    resultado = leer_fuente_b(contenido, CONFIG)
    assert resultado["df_maestra"]["sabana_outlet"].iloc[0] == "SI"


def test_leer_fuente_b_hoja_insensible_a_mayusculas():
    limpiar_cache_fuente_b()
    contenido = _xlsb_simulado_como_xlsx(
        3, ["REF", "MARCA", "GENERO", "TIPO DE PRENDA", "CLASIF PCCION", "CLASI ESTELARES"],
        [["R1", "M1", "MUJER", "CAMISA", "P1", "MTA"]],
        hoja="Maestra",
    )
    resultado = leer_fuente_b(contenido, CONFIG)
    assert resultado["df_maestra"]["referencia"].iloc[0] == "R1"


def test_leer_fuente_b_usa_primera_hoja_si_ninguna_se_llama_maestra():
    limpiar_cache_fuente_b()
    contenido = _xlsb_simulado_como_xlsx(
        3, ["REF", "MARCA", "GENERO", "TIPO DE PRENDA", "CLASIF PCCION", "CLASI ESTELARES"],
        [["R1", "M1", "MUJER", "CAMISA", "P1", "MTA"]],
        hoja="Hoja1",
    )
    resultado = leer_fuente_b(contenido, CONFIG)
    assert resultado["df_maestra"]["referencia"].iloc[0] == "R1"


def test_leer_fuente_b_referencia_duplicada_con_datos_distintos_genera_alerta():
    limpiar_cache_fuente_b()
    contenido = _xlsb_simulado_como_xlsx(
        3, ["REF", "MARCA", "GENERO", "TIPO DE PRENDA", "CLASIF PCCION", "CLASI ESTELARES"],
        [["R1", "M1", "MUJER", "CAMISA", "P1", "MTA"], ["R1", "M2", "HOMBRE", "BUZO", "P2", "MTA-O"]],
    )
    resultado = leer_fuente_b(contenido, CONFIG)
    assert len(resultado["df_maestra"]) == 1
    assert resultado["df_maestra"]["genero"].iloc[0] == "MUJER"  # se queda con la primera
    assert len(resultado["alertas"]) == 1


def _df_almacenes_crudo(filas):
    columnas = ["EQ_COD2", "TIENDAS_II", "FORMATO", "GENERO", "RANK_VTA", "NOTAS", "CLIMA"]
    return pd.DataFrame(filas, columns=columnas)


def test_prioridad_1_solo_outlet_unico_o_outlet_mayorca():
    df = _df_almacenes_crudo([
        ("CO1", "OUTLET UNICO CENTRO", "OUTLET MIC", "ADULTO", "5", "-", "FRIO"),
        ("CO2", "OUTLET MAYORCA", "OUTLET MIC", "ADULTO", "5", "-", "FRIO"),
        ("CO3", "OUTLET NORMAL", "OUTLET MIC", "ADULTO", "5", "-", "FRIO"),
        ("CO4", "MIC CENTRO", "MIC", "ADULTO", "5", "-", "FRIO"),
    ])
    resultado = preparar_almacenes(df, CONFIG, HOMOLOGACION)
    prioridades = dict(zip(resultado["df_almacenes"]["EQ_COD2"], resultado["df_almacenes"]["PRIORIDAD"]))
    assert prioridades == {"CO1": 1, "CO2": 1, "CO3": 2, "CO4": 2}


def test_grupo_tienda_por_prefijo_formato():
    df = _df_almacenes_crudo([
        ("CO1", "T1", "OUTLET MIC", "ADULTO", "5", "-", "FRIO"),
        ("CO2", "T2", "MIC", "ADULTO", "5", "-", "FRIO"),
    ])
    resultado = preparar_almacenes(df, CONFIG, HOMOLOGACION)
    grupos = dict(zip(resultado["df_almacenes"]["EQ_COD2"], resultado["df_almacenes"]["GRUPO_TIENDA"]))
    assert grupos == {"CO1": "OUTLETS", "CO2": "ESTELARES"}


def test_detecta_generos_de_tienda_sin_homologar():
    # BEBE-CDORES-KIDS-ADULTO existe en MAESTRA_ALMACENES hoy pero no está en la tabla de
    # homologación de la spec (solo 6 valores) -> debe detectarse, no inventarse.
    df = _df_almacenes_crudo([
        ("CO1", "T1", "MIC", "BEBE-CDORES-KIDS-ADULTO", "5", "-", "FRIO"),
        ("CO2", "T2", "MIC", "ADULTO", "5", "-", "FRIO"),
    ])
    resultado = preparar_almacenes(df, CONFIG, HOMOLOGACION)
    assert resultado["generos_sin_homologar"] == ["BEBE-CDORES-KIDS-ADULTO"]
    assert resultado["tiendas_sin_homologar"][0]["EQ_COD2"] == "CO1"


def test_falla_claro_si_faltan_columnas_minimas_de_almacenes():
    df = pd.DataFrame({"EQ_COD2": ["CO1"]})
    with pytest.raises(ValueError, match="Faltan columnas mínimas"):
        preparar_almacenes(df, CONFIG, HOMOLOGACION)
