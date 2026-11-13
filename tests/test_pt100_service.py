import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.pt100_maestra_service import limpiar_cache
from tests.pt100_test_helpers import construir_escenario_pt100, ejecutar_con_mocks


def test_destino_estelares_solo_va_a_estelar_y_mixto_escalado():
    limpiar_cache()
    resultado = ejecutar_con_mocks(construir_escenario_pt100(), maestra_content=b"m1")
    df = resultado["df_sabana"]
    filas_r1 = df[df["Referencia"] == "R1"]

    # R1 (destino ESTELARES) solo puede llegar a tienda ESTELAR u OUTLET_MIXTO, nunca 100% OUTLET.
    assert set(filas_r1["ID"]) == {"T_EST", "T_MIXTO"}
    assert "T_OUT100" not in set(filas_r1["ID"])

    fila_est = filas_r1[filas_r1["ID"] == "T_EST"].iloc[0]
    fila_mixto = filas_r1[filas_r1["ID"] == "T_MIXTO"].iloc[0]
    # Colchón estándar = 5 (ninguna de las 3 es tienda especial), sin venta/inventario/compromiso:
    # esa es la NECESIDAD de la Pasada 1. Al 50% (default) de participación estelar en mixto,
    # T_MIXTO solo pide 2.5 (truncado a 2) en la Pasada 1.
    assert fila_est["SabanaFinal"] == 5
    assert fila_mixto["SabanaFinal"] == 2
    # Las 20 unidades de R1 se distribuyen por completo entre las dos tiendas elegibles
    # (Pasada 1 + Pasada 2, que reparte el sobrante por RANK_VTA al no haber venta real).
    assert fila_est["SabanaTotal"] + fila_mixto["SabanaTotal"] == 20


def test_destino_outlets_va_a_outlet_100_y_mixto_sin_escalar():
    limpiar_cache()
    resultado = ejecutar_con_mocks(construir_escenario_pt100(), maestra_content=b"m2")
    df = resultado["df_sabana"]
    filas_r2 = df[df["Referencia"] == "R2"]
    assert set(filas_r2["ID"]) == {"T_OUT100", "T_MIXTO"}
    assert "T_EST" not in set(filas_r2["ID"])


def test_destino_no_va_queda_en_no_distribuido_y_no_en_sabana():
    limpiar_cache()
    resultado = ejecutar_con_mocks(construir_escenario_pt100(), maestra_content=b"m3")
    df_sabana = resultado["df_sabana"]
    assert "R3" not in set(df_sabana["Referencia"]) if not df_sabana.empty else True

    df_no_distribuido = resultado["df_no_distribuido"]
    fila_no_va = df_no_distribuido[df_no_distribuido["motivo"] == "No va"]
    assert fila_no_va["Referencia"].tolist() == ["R3"]
    assert fila_no_va["unidades"].iloc[0] == 5
    assert resultado["resumen_pantalla"]["no_va"] == 5


def test_referencia_no_encontrada_en_maestra_queda_marcada():
    limpiar_cache()
    resultado = ejecutar_con_mocks(construir_escenario_pt100(), maestra_content=b"m4")
    df_no_distribuido = resultado["df_no_distribuido"]
    fila_no_encontrada = df_no_distribuido[df_no_distribuido["motivo"] == "No encontrada"]
    assert fila_no_encontrada["Referencia"].tolist() == ["R9"]
    assert resultado["resumen_pantalla"]["no_encontradas"] == 3


def test_todas_las_unidades_quedan_contabilizadas_en_el_invariante():
    limpiar_cache()
    resultado = ejecutar_con_mocks(construir_escenario_pt100(), maestra_content=b"m5")
    resumen = resultado["resumen_pantalla"]
    total_logistica = 20 + 15 + 5 + 3  # R1 + R2 + R3 + R9
    total_contabilizado = (
        resumen["distribuidas_venta"] + resumen["distribuidas_sobrante"] + resumen["sin_distribuir"]
        + resumen["no_va"] + resumen["sin_destino"] + resumen["no_encontradas"]
    )
    assert total_contabilizado == total_logistica


def test_tiendas_puntuales_limita_el_universo():
    limpiar_cache()
    resultado = ejecutar_con_mocks(
        construir_escenario_pt100(), maestra_content=b"m6",
        tiendas_destino="PUNTUALES", tiendas_puntuales=["T_EST"],
    )
    df = resultado["df_sabana"]
    assert set(df["ID"]) == {"T_EST"}
    # R2 (destino OUTLETS) no tiene ninguna tienda puntual elegible -> sin tienda elegible
    df_no_distribuido = resultado["df_no_distribuido"]
    motivos_r2 = set(df_no_distribuido[df_no_distribuido["Referencia"] == "R2"]["motivo"])
    assert "Sin tienda elegible" in motivos_r2


def test_tienda_puntual_inexistente_deja_todo_sin_tienda_elegible_sin_reventar():
    # Regresión: si NINGUNA tienda puntual es válida, el cruce con tiendas queda en 0 filas.
    # Antes de la corrección, el filtro de elegibilidad usaba .apply(axis=1) sobre ese DataFrame
    # vacío, lo que colapsaba el DataFrame a 0 columnas y hacía reventar
    # aplicar_compatibilidad_genero con KeyError('GENERO_TIENDA') al intentar el merge.
    limpiar_cache()
    resultado = ejecutar_con_mocks(
        construir_escenario_pt100(), maestra_content=b"m7",
        tiendas_destino="PUNTUALES", tiendas_puntuales=["CODIGO_QUE_NO_EXISTE"],
    )
    assert resultado["df_sabana"].empty
    assert resultado["resumen_pantalla"]["tiendas_destino"] == 0
    motivos_r1_r2 = set(
        resultado["df_no_distribuido"].loc[
            resultado["df_no_distribuido"]["Referencia"].isin(["R1", "R2"]), "motivo"
        ]
    )
    assert motivos_r1_r2 == {"Sin tienda elegible"}


def test_todas_las_referencias_no_va_con_parametros_por_defecto_no_revienta():
    # Mismo bug que arriba, pero disparado con los parámetros por DEFECTO (sin tocar nada en el
    # paso de Parámetros): si todas las referencias de la Maestra caen en una clasificación "NO
    # VA" (o ninguna coincide), df_distribuibles queda vacío y el cruce con tiendas también,
    # reventando igual con KeyError('GENERO_TIENDA') antes de la corrección.
    limpiar_cache()
    escenario = construir_escenario_pt100()
    escenario["df_maestra_raw"]["CLASI ESTELARES"] = "BAZAR"
    resultado = ejecutar_con_mocks(escenario, maestra_content=b"m8")
    assert resultado["resumen_pantalla"]["tiendas_destino"] == 0
    assert resultado["resumen_pantalla"]["no_va"] > 0
