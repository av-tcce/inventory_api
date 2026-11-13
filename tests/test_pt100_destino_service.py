import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.pt100_config_service import cargar_config
from services.pt100_destino_service import (
    clasificar_tipo_tienda,
    resumen_por_clasificacion,
    aplicar_regla_destino,
    clasificaciones_sin_destino,
)


def test_cargar_config_trae_la_regla_por_defecto():
    config = cargar_config()
    assert config["regla_destino"]["MTA"] == "ESTELARES"
    assert config["regla_destino"]["BAZAR"] == "NO VA"


def test_clasificar_tipo_tienda_estelar():
    config = cargar_config()
    resultado = clasificar_tipo_tienda("MIC", "MIC", config)
    assert resultado == {"tipo": "ESTELAR", "ambiguo": False}


def test_clasificar_tipo_tienda_outlet_100_y_mixto():
    config = cargar_config()
    assert clasificar_tipo_tienda("OUTLET MIC", "OUTLET 100%", config)["tipo"] == "OUTLET_100"
    assert clasificar_tipo_tienda("OUTLET MIC", "OUTLET MIXTO ", config)["tipo"] == "OUTLET_MIXTO"


def test_clasificar_tipo_tienda_ambiguo_usa_tratamiento_configurado_y_marca_ambiguo():
    config = cargar_config()
    resultado = clasificar_tipo_tienda("OUTLET MIC", "OUTLET MIC", config)
    assert resultado["ambiguo"] is True
    assert resultado["tipo"] == config["grupos_tienda"]["tratamiento_formato2_ambiguo"]


def test_clasificar_tipo_tienda_no_estelar_ni_outlet():
    config = cargar_config()
    assert clasificar_tipo_tienda("JUMBO", "JUMBO", config)["tipo"] is None


def test_resumen_por_clasificacion_y_aplicar_regla_destino():
    df = pd.DataFrame({
        "Referencia": ["R1", "R2", "R3"],
        "Cantidad": [10, 5, 3],
        "CLASIF_ESTELARES": ["MTA", "MTA", "ALGO NUEVO"],
    })
    regla = {"MTA": "ESTELARES"}

    resumen = resumen_por_clasificacion(df, regla)
    por_clasif = {f["clasificacion"]: f for f in resumen}
    assert por_clasif["MTA"]["referencias"] == 2
    assert por_clasif["MTA"]["unidades"] == 15
    assert por_clasif["MTA"]["destino"] == "ESTELARES"
    assert por_clasif["ALGO NUEVO"]["destino"] is None

    df_destino = aplicar_regla_destino(df, regla)
    assert clasificaciones_sin_destino(df_destino) == ["ALGO NUEVO"]
