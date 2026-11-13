import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.sabana_especial.algoritmo import asignar, distribuir, estado_sku


def test_asignar_reparte_rondas_completas_sin_residuo():
    # R-ALG-03/04: disponible múltiplo exacto del peso total.
    pesos = np.array([2, 2, 2])
    resultado = asignar(disponible=12, pesos=pesos)
    assert list(resultado) == [4, 4, 4]


def test_asignar_reparte_residuo_en_orden_hasta_agotarlo():
    # peso_total=6, 20/6 = 3 rondas, residuo=2 -> las 2 primeras tiendas en orden reciben 1 extra.
    pesos = np.array([2, 2, 2])
    resultado = asignar(disponible=20, pesos=pesos)
    assert list(resultado) == [2 * 3 + 2, 2 * 3 + 0, 2 * 3 + 0]
    assert resultado.sum() == 20


def test_asignar_residuo_mayor_a_un_peso_se_reparte_hasta_llenar_cada_tienda():
    # Ejemplo del pseudocódigo: peso [2,3,1], disponible=10 -> total=6, rondas=1, residuo=4.
    pesos = np.array([2, 3, 1])
    resultado = asignar(disponible=10, pesos=pesos)
    # tienda1: 2*1 + min(2, max(0,4-0))=2+2=4; tienda2: 3*1+min(3,max(0,4-2))=3+2=5;
    # tienda3: 1*1+min(1,max(0,4-5))=1+0=1. total=10.
    assert list(resultado) == [4, 5, 1]
    assert resultado.sum() == 10


def test_asignar_peso_total_cero_devuelve_ceros():
    # R-ALG-02
    resultado = asignar(disponible=10, pesos=np.array([0, 0]))
    assert list(resultado) == [0, 0]


def test_asignar_nunca_asigna_a_peso_cero():
    pesos = np.array([0, 5])
    resultado = asignar(disponible=3, pesos=pesos)
    assert resultado[0] == 0


def test_estado_sku():
    assert estado_sku(disponible=10, asignado_total=10) == "ASIGNADO"
    assert estado_sku(disponible=10, asignado_total=4) == "PARCIAL"
    assert estado_sku(disponible=10, asignado_total=0) == "NO ASIGNADO"


def _fila_tienda(sku, eq_cod, prioridad, rank_vta, peso):
    return {
        "Código de barras": sku, "Cantidad": 10,
        "EQ_COD2": eq_cod, "PRIORIDAD": prioridad, "RANK_VTA": rank_vta, "PESO": peso,
    }


def test_distribuir_ordena_por_prioridad_rank_vta_codigo():
    # R-ALG-01: PRIORIDAD asc, luego RANK_VTA asc (numérico, no texto: '5' antes que '45'),
    # luego EQ_COD2 asc.
    filas = [
        _fila_tienda("SKU1", "CO200", 2, "5", 2),
        _fila_tienda("SKU1", "CO100", 1, "45", 2),
        _fila_tienda("SKU1", "CO050", 1, "5", 2),
    ]
    df = pd.DataFrame(filas)
    resultado = distribuir(df)
    orden = resultado["df_asignacion"]["EQ_COD2"].tolist()
    assert orden == ["CO050", "CO100", "CO200"]


def test_distribuir_marca_no_asignado_sin_peso_total():
    filas = [_fila_tienda("SKU1", "CO100", 1, "5", 0)]
    df = pd.DataFrame(filas)
    df["estado_maestra"] = "OK"
    df["segmento"] = "ADULTO"
    df["tienda_sin_homologar"] = False
    df["CG"] = 0
    df["RN"] = 1
    df["RC"] = 1
    resultado = distribuir(df)
    assert resultado["no_asignado"] == [{"Código de barras": "SKU1", "unidades": 10, "motivo": "sin tienda compatible por genero"}]


@pytest.mark.parametrize("disponible,pesos", [
    (100000, [1]), (7, [2, 3, 1]), (1, [5]), (9999, [1, 1, 1, 1, 1]),
])
def test_asignar_nunca_deja_residuo_si_hay_al_menos_un_peso_positivo(disponible, pesos):
    # Nota para el reporte de la Etapa 1: por construcción de R-ALG-03/04 (divmod + reparto del
    # residuo tienda por tienda hasta agotarlo), cuando peso_total > 0 SIEMPRE se asigna el 100%
    # de `disponible` — nunca queda "residuo sin tienda elegible" si al menos una tienda del
    # destino tiene PESO > 0. Ese motivo de R-ALG-06 solo puede darse con peso_total == 0, que ya
    # es "sin tienda elegible" por otra de las razones de la lista. Confirmar con el negocio si
    # el motivo está pensado para otro caso que no esté cubierto aquí.
    resultado = asignar(disponible, np.array(pesos))
    assert resultado.sum() == disponible
