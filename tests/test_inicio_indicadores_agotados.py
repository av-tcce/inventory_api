import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.inicio.indicadores_agotados import _condicion_base, _filtro_sql


def test_filtro_sql_sin_filtros_siempre_une_maestra_almacenes():
    # El join a MAESTRA_ALMACENES (por CODALMACEN=EQ_COD2) va siempre: es lo único que permite
    # filtrar por PAIS, y tblAgotados trae operación de varios países (ver docstring del módulo).
    joins, where_sql, params = _filtro_sql({})
    assert "MAESTRA_ALMACENES" in joins
    assert "a.CODALMACEN = m.EQ_COD2" in joins
    assert "PARAMETRIZACION" not in joins
    assert where_sql == ""
    assert params == []


def test_filtro_sql_marca_agrega_join_a_parametrizacion():
    joins, where_sql, params = _filtro_sql({"marca": ["MIC", "LITTLE MIC"]})
    assert "PARAMETRIZACION" in joins
    assert "p.MARCA IN (?,?)" in where_sql
    assert params == ["MIC", "LITTLE MIC"]


def test_filtro_sql_formato_zona_clima_van_directo_sin_join_a_parametrizacion():
    joins, where_sql, params = _filtro_sql({"formato": ["MIC"], "zona": ["NORTE"], "clima": ["FRIO"]})
    assert "PARAMETRIZACION" not in joins  # ninguna de estas columnas vive ahí
    assert "a.FORMATO IN (?)" in where_sql
    assert "a.ZONA_VENTAS IN (?)" in where_sql
    assert "a.CLIMA IN (?)" in where_sql
    assert params == ["MIC", "NORTE", "FRIO"]


def test_filtro_sql_listas_vacias_se_ignoran():
    joins, where_sql, params = _filtro_sql({"formato": [], "marca": None})
    assert "PARAMETRIZACION" not in joins
    assert where_sql == ""
    assert params == []


CONFIG_BASE = {
    "estados_tienda_activa": ["ACTIVA"],
    "grupo_portafolio": ["TEXTIL"],
    "clasificacion_procesada_valida": ["MTA", "MTA-C", "MTA-O", "MTO-M"],
    "pais": "COLOMBIA",
}


def test_condicion_base_incluye_pais_y_minimo_mayor_a_cero_por_defecto():
    _, condiciones, params = _condicion_base({}, CONFIG_BASE)
    assert "m.PAIS = ?" in condiciones
    assert "a.MINIMO > 0" in condiciones
    assert "a.ESTADO IN (?)" in condiciones
    assert "a.GRUPO IN (?)" in condiciones
    assert "a.CLASIFICACION_PROCESADA IN (?,?,?,?)" in condiciones
    assert "ISNULL(a.Exclusiones, '') <> 'Excluir'" in condiciones
    assert "ISNULL(a.Aperturas, '') <> 'Excluir'" in condiciones
    assert params == ["COLOMBIA", "ACTIVA", "TEXTIL", "MTA", "MTA-C", "MTA-O", "MTO-M"]


def test_condicion_base_solo_portafolio_activo_false_quita_minimo():
    _, condiciones, _ = _condicion_base({"solo_portafolio_activo": False}, CONFIG_BASE)
    assert "MINIMO" not in condiciones


def test_condicion_base_acepta_filtros_none():
    _, condiciones, params = _condicion_base(None, CONFIG_BASE)
    assert "a.MINIMO > 0" in condiciones
    assert params == ["COLOMBIA", "ACTIVA", "TEXTIL", "MTA", "MTA-C", "MTA-O", "MTO-M"]
