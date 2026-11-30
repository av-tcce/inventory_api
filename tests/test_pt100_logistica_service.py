import io
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.pt100_logistica_service import leer_archivo_logistica, listar_zonas


def _crear_excel(filas, sheet_name="detalle de contenedores"):
    columnas = ["Ubicación", "Contenedor", "Código de barras", "Descripción", "Cantidad",
                "Referencia", "Talla", "Color", "Nombre color", "Zona", "Nombre zona",
                "Estado", "marca", "genero"]
    output = io.BytesIO()
    df = pd.DataFrame(filas, columns=columnas)
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name=sheet_name, index=False)
        pd.DataFrame({"pivote": [1]}).to_excel(writer, sheet_name="contenedores y cantidad", index=False)
    output.seek(0)
    return output.getvalue()


def test_suma_cantidad_por_sku_y_descarta_zona_no_seleccionada_o_estado():
    filas = [
        ("U1", "C1", "B1", "D1", "5", "90708T", "M", "007", "AZUL", "PT100", "Z1", "Disponible", "", ""),
        ("U2", "C1", "B2", "D1", "3", "90708T", "M", "007", "AZUL", "pt100 ", "Z1", " disponible", "", ""),
        ("U3", "C2", "B3", "D1", "10", "90708T", "L", "007", "AZUL", "PT100", "Z1", "Disponible", "", ""),
        ("U4", "C2", "B4", "D1", "7", "90708T", "M", "007", "AZUL", "OTRA ZONA", "Z1", "Disponible", "", ""),
        ("U5", "C3", "B5", "D1", "2", "90708T", "M", "007", "AZUL", "PT100", "Z1", "Reservado", "", ""),
    ]
    resultado = leer_archivo_logistica(_crear_excel(filas), zonas_seleccionadas=["PT100"])
    df_sku = resultado["df_sku"]
    resumen = resultado["resumen"]

    fila_90708t_m = df_sku[(df_sku["Referencia"] == "90708T") & (df_sku["Talla"] == "M")]
    assert fila_90708t_m["Cantidad"].iloc[0] == 8  # 5 + 3, suma de dos contenedores, zona/estado normalizados

    assert resumen["unidades_disponibles"] == 18  # 8 (M) + 10 (L)
    assert resumen["referencias"] == 1
    assert resumen["skus"] == 2
    assert resumen["filas_descartadas"] == 2
    assert resumen["unidades_descartadas"] == 9  # 7 (otra zona) + 2 (reservado)
    motivos = {m["motivo"]: m for m in resumen["motivos_descartados"]}
    assert motivos["Estado distinto de Disponible"]["unidades"] == 2
    motivo_zona = next(m for k, m in motivos.items() if k.startswith("Zona no seleccionada"))
    assert motivo_zona["unidades"] == 7


def test_sin_zonas_seleccionadas_no_filtra_por_zona_solo_por_estado():
    # Modo "vista previa" (antes de que el usuario elija zona): zonas_seleccionadas=None toma
    # todo lo Disponible de cualquier zona, nunca asume 'PT100'.
    filas = [
        ("U1", "C1", "B1", "D1", "5", "R1", "M", "007", "AZUL", "PT100", "Z1", "Disponible", "", ""),
        ("U2", "C1", "B2", "D1", "7", "R1", "M", "007", "AZUL", "PT102", "DV - Devolución", "Disponible", "", ""),
        ("U3", "C1", "B3", "D1", "2", "R1", "M", "007", "AZUL", "PT100", "Z1", "Reservado", "", ""),
    ]
    resultado = leer_archivo_logistica(_crear_excel(filas))
    assert resultado["resumen"]["unidades_disponibles"] == 12  # 5 + 7, sin filtrar por zona
    assert resultado["resumen"]["unidades_descartadas"] == 2  # solo la reservada


def test_zonas_seleccionadas_limita_el_disponible_a_esa_zona():
    filas = [
        ("U1", "C1", "B1", "D1", "5", "R1", "M", "007", "AZUL", "PT100", "Z1", "Disponible", "", ""),
        ("U2", "C1", "B2", "D1", "7", "R1", "M", "007", "AZUL", "PT102", "DV - Devolución", "Disponible", "", ""),
    ]
    solo_pt100 = leer_archivo_logistica(_crear_excel(filas), zonas_seleccionadas=["PT100"])
    assert solo_pt100["resumen"]["unidades_disponibles"] == 5

    ambas = leer_archivo_logistica(_crear_excel(filas), zonas_seleccionadas=["PT100", "PT102"])
    assert ambas["resumen"]["unidades_disponibles"] == 12


def test_listar_zonas_devuelve_desglose_por_zona():
    filas = [
        ("U1", "C1", "B1", "D1", "5", "R1", "M", "007", "AZUL", "PT100", "Zona cien", "Disponible", "", ""),
        ("U2", "C1", "B2", "D1", "7", "R1", "M", "007", "AZUL", "PT102", "DV - Devolución", "Disponible", "", ""),
        ("U3", "C1", "B3", "D1", "2", "R1", "M", "007", "AZUL", "PT100", "Zona cien", "Reservado", "", ""),  # no cuenta
    ]
    zonas = listar_zonas(_crear_excel(filas))
    por_zona = {z["zona"]: z for z in zonas}
    assert por_zona["PT100"]["unidades"] == 5
    assert por_zona["PT100"]["nombre_zona"] == "Zona cien"
    assert por_zona["PT102"]["unidades"] == 7


def test_listar_zonas_vacio_si_nada_esta_disponible():
    filas = [("U1", "C1", "B1", "D1", "5", "R1", "M", "007", "AZUL", "PT100", "Z1", "Reservado", "", "")]
    assert listar_zonas(_crear_excel(filas)) == []


def test_preserva_referencia_alfanumerica_y_ceros_a_la_izquierda_en_color():
    filas = [
        ("U1", "C1", "B1", "D1", "4", "V262NNTBMIN", "U", "007", "AZUL", "PT100", "Z1", "Disponible", "", ""),
    ]
    resultado = leer_archivo_logistica(_crear_excel(filas), zonas_seleccionadas=["PT100"])
    df_sku = resultado["df_sku"]
    assert df_sku["Referencia"].iloc[0] == "V262NNTBMIN"
    assert df_sku["Color"].iloc[0] == "007"
    assert df_sku["Talla"].iloc[0] == "U"  # talla única: SKU normal, no se descarta


def test_usa_la_primera_hoja_si_no_se_llama_detalle_de_contenedores():
    # El archivo lo sube el usuario: si la única hoja no se llama "detalle de contenedores" se
    # usa igual (primera hoja del libro) en vez de rechazar el archivo de una.
    filas = [("U1", "C1", "B1", "D1", "4", "R1", "M", "007", "AZUL", "PT100", "Z1", "Disponible", "", "")]
    excel = _crear_excel(filas, sheet_name="otra hoja")
    resultado = leer_archivo_logistica(excel, zonas_seleccionadas=["PT100"])
    assert resultado["df_sku"]["Referencia"].iloc[0] == "R1"


def test_rechaza_archivo_cuya_primera_hoja_no_tiene_las_columnas_esperadas():
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        pd.DataFrame({"x": [1]}).to_excel(writer, sheet_name="otra hoja", index=False)
    output.seek(0)
    with pytest.raises(ValueError, match="Faltan columnas obligatorias"):
        leer_archivo_logistica(output.getvalue())


def test_rechaza_archivo_con_columnas_obligatorias_faltantes():
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        pd.DataFrame({"Referencia": ["R1"]}).to_excel(writer, sheet_name="detalle de contenedores", index=False)
    output.seek(0)
    with pytest.raises(ValueError, match="Talla"):
        leer_archivo_logistica(output.getvalue())
