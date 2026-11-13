import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.sabana_especial.destino import asignar_destino
from tests.sabana_especial.helpers import cargar_config

CONFIG = cargar_config()


def _df_sku(filas):
    return pd.DataFrame(filas, columns=["Referencia", "Talla", "clasificacion_estelares"])


def test_mta_talla_distinta_de_u_va_a_estelares():
    df = _df_sku([("R1", "M", "MTA")])
    resultado = asignar_destino(df, CONFIG)
    assert resultado["destino"].iloc[0] == "ESTELARES"


def test_mta_talla_u_va_a_outlets():
    # R-DES-02: nunca se excluye por talla; MTA talla U cae a OUTLETS, no se descarta.
    df = _df_sku([("R1", "U", "MTA")])
    resultado = asignar_destino(df, CONFIG)
    assert resultado["destino"].iloc[0] == "OUTLETS"


def test_no_mta_va_a_outlets():
    df = _df_sku([("R1", "M", "MTA-O"), ("R2", "M", "BAZAR"), ("R3", "M", "REFUERZO PAISES")])
    resultado = asignar_destino(df, CONFIG)
    assert (resultado["destino"] == "OUTLETS").all()


def test_vacio_o_sin_maestra_va_a_outlets_no_se_excluye():
    # R-ING-05: SIN MAESTRA no se excluye, se evalúa con campos vacíos -> clasificacion_estelares
    # vacía != 'MTA' -> OUTLETS.
    df = _df_sku([("R1", "M", "")])
    resultado = asignar_destino(df, CONFIG)
    assert len(resultado) == 1
    assert resultado["destino"].iloc[0] == "OUTLETS"
