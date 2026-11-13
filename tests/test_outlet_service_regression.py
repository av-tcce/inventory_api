"""
Prueba de regresión de comportamiento para generate_sabana_outlet(): corre el motor con un
escenario sintético (sin BD ni red, ver outlet_test_helpers.py) y compara el resultado
contra un snapshot ("golden") capturado del comportamiento ANTES de extraer las funciones
compartidas a services/sabana_shared.py. Si esta prueba sigue pasando después del refactor,
el refactor no cambió el comportamiento de Sábanas Outlet.
"""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.outlet_test_helpers import construir_escenario, ejecutar_con_mocks

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def test_generate_sabana_outlet_no_cambia_frente_al_golden():
    escenario = construir_escenario()
    df_actual, resumen_actual = ejecutar_con_mocks(escenario)

    df_golden = pd.read_csv(FIXTURES_DIR / "outlet_regression_golden.csv")
    with open(FIXTURES_DIR / "outlet_regression_exclusiones_golden.json", encoding="utf-8") as f:
        resumen_golden = json.load(f)

    assert list(df_actual.columns) == list(df_golden.columns), (
        "La estructura de columnas de la sábana cambió frente al golden"
    )
    pd.testing.assert_frame_equal(
        df_actual.reset_index(drop=True), df_golden.reset_index(drop=True),
        check_dtype=False,
    )
    assert resumen_actual == resumen_golden
