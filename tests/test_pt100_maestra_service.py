import sys
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import services.pt100_maestra_service as pt100_maestra_service
from services.pt100_maestra_service import leer_maestra_descuentos, limpiar_cache, _normalizar_texto

COLUMNAS_BASE = ["REF", "MARCA", "GENERO", "TIPO DE PRENDA", "CLASIF PCCION", "CLASI ESTELARES"]


def test_normalizar_texto_quita_tildes_y_colapsa_espacios():
    assert _normalizar_texto("  Mtá-o   2026 ") == "MTA-O 2026"
    assert _normalizar_texto("-") == "-"
    assert _normalizar_texto(None) == "-"
    assert _normalizar_texto("") == "-"


def _mock_df_raw(filas, con_sabana_outlet=False):
    columnas = COLUMNAS_BASE + (["SABANA OUTLET"] if con_sabana_outlet else [])
    return pd.DataFrame(filas, columns=columnas)


def _mock_leer_hoja(filas, con_sabana_outlet=False):
    """Simula leer_hoja_con_encabezado_dinamico: solo devuelve las columnas pedidas si todas
    están en el fixture, igual que el comportamiento real (si no, ValueError)."""
    df_completo = _mock_df_raw(filas, con_sabana_outlet=con_sabana_outlet)

    def side_effect(fuente, sheet_name, columnas, engine=None, filas_busqueda=15):
        faltantes = [c for c in columnas if c not in df_completo.columns]
        if faltantes:
            raise ValueError(f"No se encontró la fila de encabezado con las columnas {columnas}")
        return df_completo[columnas]

    return side_effect


def _alertas_sin_sabana_outlet(alertas):
    return [a for a in alertas if a["tipo"] != "La Maestra de Descuentos no trae la columna SABANA OUTLET"]


def test_colapsa_ref_duplicada_consistente_sin_alerta():
    limpiar_cache()
    filas = [
        ("R1", "M1", "MUJER", "CAMISA", "P1", "MTA"),
        ("R1", "M1", "MUJER", "CAMISA", "P1", "MTA"),
    ]
    with patch.object(pt100_maestra_service, "leer_hoja_con_encabezado_dinamico", side_effect=_mock_leer_hoja(filas)):
        resultado = leer_maestra_descuentos(b"contenido-a")
    assert len(resultado["df_maestra"]) == 1
    assert _alertas_sin_sabana_outlet(resultado["alertas"]) == []


def test_ref_duplicada_con_datos_distintos_genera_alerta_y_usa_la_primera():
    limpiar_cache()
    filas = [
        ("R2", "M1", "MUJER", "CAMISA", "P1", "MTA"),
        ("R2", "M2", "HOMBRE", "BUZO", "P2", "MTA-O"),
    ]
    with patch.object(pt100_maestra_service, "leer_hoja_con_encabezado_dinamico", side_effect=_mock_leer_hoja(filas)):
        resultado = leer_maestra_descuentos(b"contenido-b")
    assert len(resultado["df_maestra"]) == 1
    assert resultado["df_maestra"]["GENERO"].iloc[0] == "MUJER"  # se queda con la primera fila
    alertas_ref = _alertas_sin_sabana_outlet(resultado["alertas"])
    assert len(alertas_ref) == 1
    assert alertas_ref[0]["referencia"] == "R2"


def test_usa_cache_por_hash_y_no_vuelve_a_leer():
    limpiar_cache()
    filas = [("R3", "M1", "MUJER", "CAMISA", "P1", "MTA")]
    with patch.object(pt100_maestra_service, "leer_hoja_con_encabezado_dinamico", side_effect=_mock_leer_hoja(filas)) as mock_leer:
        leer_maestra_descuentos(b"mismo-contenido")
        # 2 llamadas en la primera lectura (intenta con SABANA OUTLET, reintenta sin ella); la
        # segunda lectura del mismo contenido debe salir del caché, sin llamadas nuevas.
        llamadas_primera_lectura = mock_leer.call_count
        leer_maestra_descuentos(b"mismo-contenido")
        assert mock_leer.call_count == llamadas_primera_lectura


def test_lee_sabana_outlet_cuando_existe():
    limpiar_cache()
    filas = [("R4", "M1", "MUJER", "CAMISA", "P1", "MTA", "SI")]
    with patch.object(pt100_maestra_service, "leer_hoja_con_encabezado_dinamico", side_effect=_mock_leer_hoja(filas, con_sabana_outlet=True)):
        resultado = leer_maestra_descuentos(b"contenido-con-sabana-outlet")
    assert resultado["df_maestra"]["SABANA OUTLET"].iloc[0] == "SI"
    assert resultado["alertas"] == []


def test_continua_sin_sabana_outlet_si_el_archivo_no_la_trae():
    limpiar_cache()
    filas = [("R5", "M1", "MUJER", "CAMISA", "P1", "MTA")]
    with patch.object(pt100_maestra_service, "leer_hoja_con_encabezado_dinamico", side_effect=_mock_leer_hoja(filas, con_sabana_outlet=False)):
        resultado = leer_maestra_descuentos(b"contenido-sin-sabana-outlet")
    assert resultado["df_maestra"]["SABANA OUTLET"].iloc[0] == "-"
    assert any(a["tipo"] == "La Maestra de Descuentos no trae la columna SABANA OUTLET" for a in resultado["alertas"])
