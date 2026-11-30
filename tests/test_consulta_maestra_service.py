import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import services.consulta_maestra_service as consulta_maestra_service

# Encabezado simplificado que imita al real: "30% ESTELARES" y "30% OUTLET" duplicadas, con
# algunas columnas promocionales de relleno (ruido) intercaladas que NO están en ORDEN_COLUMNAS.
ENCABEZADO = [
    "REF", "FOTO", "MARCA", "GENERO", "TIPO DE PRENDA", "SILUETA", "PERSONAJE", "MES", "AÑO",
    "FECHA MATRICULA", "CICLO", "INICIO CICLO DE VIDA", "INV 100", "WIP", "CADENAS", "ECOMMER",
    "INV ESTELAR", "INV LITTLE MIC", "INV MOVIES", "INV OUTLET", "INV TOTAL",
    "30% ESTELARES", "30% ESTELARES", "30% OUTLET", "30% OUTLET", "PVP", "CLASIF PCCION",
    "TOP TRUPÚT X REF", "Top Homologado", "Top Historico", "AGOTADO CON TRANSITO",
    "VTA MIC", "VTA LITTLE MIC", "VTA MOVIES", "VTA OUTLET", "VTA TOTAL", "MESES DE INV",
    "OBS", "CLASI ESTELARES", "CLASI REF",
    "promo semana 1", "promo semana 2",  # ruido promocional, no debe aparecer en el resultado
    "SABANA OUTLET",
]


def _fila(ref, marca="MIC", genero="NINO", tipo="PIJAMA", clasif="MTA", sabana="SI, TODOS", obs="-", **resto):
    base = {
        "REF": ref, "FOTO": np.nan, "MARCA": marca, "GENERO": genero, "TIPO DE PRENDA": tipo,
        "SILUETA": "C/C", "PERSONAJE": "MIC", "MES": "ENERO", "AÑO": 2026,
        "FECHA MATRICULA": 46059, "CICLO": 1, "INICIO CICLO DE VIDA": 46054,
        "INV 100": 10, "WIP": 0, "CADENAS": 0, "ECOMMER": 0, "INV ESTELAR": 1,
        "INV LITTLE MIC": 0, "INV MOVIES": 0, "INV OUTLET": 0, "INV TOTAL": 11,
        "30% ESTELARES_1": 46023, "30% ESTELARES_2": 46038, "30% OUTLET_1": 46054, "30% OUTLET_2": 46204,
        "PVP": 59990, "CLASIF PCCION": clasif, "TOP TRUPÚT X REF": "A", "Top Homologado": "B",
        "Top Historico": "-", "AGOTADO CON TRANSITO": 0.1, "VTA MIC": 1, "VTA LITTLE MIC": 0,
        "VTA MOVIES": 0, "VTA OUTLET": 0, "VTA TOTAL": 1, "MESES DE INV": 5.0, "OBS": obs,
        "CLASI ESTELARES": "MTA", "CLASI REF": "MTA", "promo semana 1": "x", "promo semana 2": "y",
        "SABANA OUTLET": sabana,
    }
    base.update(resto)
    return base


def _dataframe_completo(filas: list[dict]) -> pd.DataFrame:
    columnas_internas = [
        "REF", "FOTO", "MARCA", "GENERO", "TIPO DE PRENDA", "SILUETA", "PERSONAJE", "MES", "AÑO",
        "FECHA MATRICULA", "CICLO", "INICIO CICLO DE VIDA", "INV 100", "WIP", "CADENAS", "ECOMMER",
        "INV ESTELAR", "INV LITTLE MIC", "INV MOVIES", "INV OUTLET", "INV TOTAL",
        "30% ESTELARES_1", "30% ESTELARES_2", "30% OUTLET_1", "30% OUTLET_2", "PVP", "CLASIF PCCION",
        "TOP TRUPÚT X REF", "Top Homologado", "Top Historico", "AGOTADO CON TRANSITO",
        "VTA MIC", "VTA LITTLE MIC", "VTA MOVIES", "VTA OUTLET", "VTA TOTAL", "MESES DE INV",
        "OBS", "CLASI ESTELARES", "CLASI REF", "promo semana 1", "promo semana 2", "SABANA OUTLET",
    ]
    data = {col: [fila[col] for fila in filas] for col in columnas_internas}
    return pd.DataFrame(data)


def _mock_read_excel(df_completo):
    def side_effect(fuente, sheet_name=None, header=None, nrows=None, usecols=None, engine=None):
        if header is None:
            filas = [["campaña", "", "", ""], ENCABEZADO, ["", "", "", ""]]
            filas = filas[:nrows] if nrows else filas
            return pd.DataFrame(filas)
        # usecols trae posiciones dentro de ENCABEZADO (incluye duplicados "30% ESTELARES"/"30% OUTLET")
        seleccion = []
        for pos in sorted(usecols):
            nombre = ENCABEZADO[pos]
            if nombre == "30% ESTELARES":
                clave = "30% ESTELARES_1" if seleccion.count("30% ESTELARES_1") + seleccion.count("30% ESTELARES_2") == 0 else "30% ESTELARES_2"
            elif nombre == "30% OUTLET":
                clave = "30% OUTLET_1" if seleccion.count("30% OUTLET_1") + seleccion.count("30% OUTLET_2") == 0 else "30% OUTLET_2"
            else:
                clave = nombre
            seleccion.append(clave)
        return df_completo[seleccion].copy()

    return side_effect


def test_leer_maestra_resuelve_duplicados_y_descarta_columnas_promocionales():
    filas = [_fila("238180"), _fila("999999")]
    df_completo = _dataframe_completo(filas)
    with patch.object(consulta_maestra_service.pd, "read_excel", side_effect=_mock_read_excel(df_completo)):
        resultado = consulta_maestra_service.buscar(referencia="238180")
    assert resultado["total_encontradas"] == 1
    fila = resultado["filas"][0]
    assert fila["REF"] == "238180"
    assert "30% ESTELARES (1)" in resultado["columnas"]
    assert "30% ESTELARES (2)" in resultado["columnas"]
    assert "promo semana 1" not in resultado["columnas"]
    assert "FOTO" not in resultado["columnas"]


def test_columnas_fecha_se_convierten_a_fecha_legible():
    filas = [_fila("238180")]
    df_completo = _dataframe_completo(filas)
    with patch.object(consulta_maestra_service.pd, "read_excel", side_effect=_mock_read_excel(df_completo)):
        resultado = consulta_maestra_service.buscar(referencia="238180")
    assert resultado["filas"][0]["FECHA MATRICULA"] == "2026-02-06"


def test_clasificar_columnas_marca_genero_como_filtrables_y_numericas_como_informativas():
    filas = [_fila("A1", marca="MIC"), _fila("A2", marca="LITTLE MIC")]
    df_completo = _dataframe_completo(filas)
    with patch.object(consulta_maestra_service.pd, "read_excel", side_effect=_mock_read_excel(df_completo)):
        opciones = consulta_maestra_service.obtener_opciones_filtro()
    nombres_filtrables = [o["columna"] for o in opciones["filtrables"]]
    assert "MARCA" in nombres_filtrables
    assert "GENERO" in nombres_filtrables
    assert "SABANA OUTLET" in nombres_filtrables
    assert "REF" not in nombres_filtrables
    assert "INV TOTAL" in opciones["informativas"]
    assert "PVP" in opciones["informativas"]  # mezcla números con texto en el archivo real
    assert "FECHA MATRICULA" in opciones["informativas"]  # era numérica (serial de Excel), no un selector de ~130 fechas
    assert "30% ESTELARES (1)" in opciones["informativas"]


def test_buscar_combina_referencia_y_filtros():
    filas = [
        _fila("238180", marca="MIC", genero="NINO"),
        _fila("238181", marca="MIC", genero="MUJER"),
        _fila("999999", marca="MOVIES", genero="NINO"),
    ]
    df_completo = _dataframe_completo(filas)
    with patch.object(consulta_maestra_service.pd, "read_excel", side_effect=_mock_read_excel(df_completo)):
        resultado = consulta_maestra_service.buscar(referencia="2381", filtros={"GENERO": ["NINO"]})
    assert resultado["total_encontradas"] == 1
    assert resultado["filas"][0]["REF"] == "238180"


def test_buscar_sin_referencia_ni_filtros_lanza_value_error():
    with pytest.raises(ValueError):
        consulta_maestra_service.buscar(referencia="", filtros={})


def test_exportar_excel_respeta_filtros():
    filas = [_fila("238180", marca="MIC"), _fila("238181", marca="MOVIES")]
    df_completo = _dataframe_completo(filas)
    with patch.object(consulta_maestra_service.pd, "read_excel", side_effect=_mock_read_excel(df_completo)):
        output = consulta_maestra_service.exportar_excel(filtros={"MARCA": ["MOVIES"]})
    df = pd.read_excel(output, sheet_name="Maestra")
    assert list(df["REF"].astype(str)) == ["238181"]
