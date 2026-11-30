import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.inicio.db_helpers import invalidar_cache, obtener_o_calcular


def test_obtener_o_calcular_usa_cache_dentro_del_ttl():
    invalidar_cache()
    llamadas = {"n": 0}

    def calcular():
        llamadas["n"] += 1
        return llamadas["n"]

    primero = obtener_o_calcular("clave-x", calcular, ttl_segundos=60)
    segundo = obtener_o_calcular("clave-x", calcular, ttl_segundos=60)

    assert primero == 1
    assert segundo == 1  # no volvió a calcular: vino de caché
    assert llamadas["n"] == 1


def test_obtener_o_calcular_recalcula_tras_vencer_el_ttl():
    invalidar_cache()
    llamadas = {"n": 0}

    def calcular():
        llamadas["n"] += 1
        return llamadas["n"]

    obtener_o_calcular("clave-y", calcular, ttl_segundos=-1)  # ya vencido al escribirlo
    segundo = obtener_o_calcular("clave-y", calcular, ttl_segundos=60)

    assert segundo == 2
    assert llamadas["n"] == 2


def test_claves_distintas_no_comparten_cache():
    invalidar_cache()
    assert obtener_o_calcular("bloque-a", lambda: "A", ttl_segundos=60) == "A"
    assert obtener_o_calcular("bloque-b", lambda: "B", ttl_segundos=60) == "B"


def test_invalidar_cache_fuerza_recalculo_de_todas_las_claves():
    invalidar_cache()
    obtener_o_calcular("clave-z", lambda: "viejo", ttl_segundos=600)
    invalidar_cache()
    assert obtener_o_calcular("clave-z", lambda: "nuevo", ttl_segundos=600) == "nuevo"
