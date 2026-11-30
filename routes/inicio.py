"""
Rutas del módulo "Inicio" (home de indicadores). Un endpoint por bloque (R-REN-01): cada uno
devuelve solo agregados, nunca filas de detalle. Por ahora cubre Agotados y Necesidad
(R-IND-01/02/03/04/05/06/07); Inventario por tienda y Ventas quedan para el siguiente
incremento (ver resumen de la Etapa 0/1 entregado).
"""
import json

from fastapi import APIRouter, HTTPException, Query

from services.inicio.db_helpers import invalidar_cache, obtener_o_calcular
from services.inicio.indicadores_agotados import (
    get_agotados_general,
    get_agotados_por_formato,
    get_necesidad_cubrible,
    get_necesidad_general,
    get_necesidad_por_formato,
    get_opciones_filtro,
    get_tendencia_agotados,
)

router = APIRouter(prefix="/inicio", tags=["Inicio"])


def _filtros_desde_query(formato, zona, clima, marca, genero, tipo_prenda, solo_portafolio_activo) -> dict:
    return {
        "formato": formato or [],
        "zona": zona or [],
        "clima": clima or [],
        "marca": marca or [],
        "genero": genero or [],
        "tipo_prenda": tipo_prenda or [],
        "solo_portafolio_activo": solo_portafolio_activo,
    }


def _clave_cache(bloque: str, filtros: dict) -> str:
    return f"{bloque}:{json.dumps(filtros, sort_keys=True)}"


@router.get("/agotados")
def agotados_bloque(
    formato: list[str] = Query([]),
    zona: list[str] = Query([]),
    clima: list[str] = Query([]),
    marca: list[str] = Query([]),
    genero: list[str] = Query([]),
    tipo_prenda: list[str] = Query([]),
    solo_portafolio_activo: bool = Query(True),
):
    """R-IND-01 + R-IND-02 + R-IND-03 (tendencia 8 días) + R-IND-04 (meta)."""
    filtros = _filtros_desde_query(formato, zona, clima, marca, genero, tipo_prenda, solo_portafolio_activo)
    try:
        clave = _clave_cache("agotados", filtros)
        return obtener_o_calcular(clave, lambda: {
            "general": get_agotados_general(filtros),
            "por_formato": get_agotados_por_formato(filtros),
            "tendencia": get_tendencia_agotados(filtros, dias=8),
        })
    except Exception as e:
        import traceback
        print(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Error calculando el bloque de Agotados: {e}")


@router.get("/necesidad")
def necesidad_bloque(
    formato: list[str] = Query([]),
    zona: list[str] = Query([]),
    clima: list[str] = Query([]),
    marca: list[str] = Query([]),
    genero: list[str] = Query([]),
    tipo_prenda: list[str] = Query([]),
):
    """R-IND-05 + R-IND-06 + R-IND-07 (cubrible con bodega)."""
    filtros = _filtros_desde_query(formato, zona, clima, marca, genero, tipo_prenda, True)
    try:
        clave = _clave_cache("necesidad", filtros)
        return obtener_o_calcular(clave, lambda: {
            "general": get_necesidad_general(filtros),
            "por_formato": get_necesidad_por_formato(filtros),
            "cubrible": get_necesidad_cubrible(filtros),
        })
    except Exception as e:
        import traceback
        print(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Error calculando el bloque de Necesidad: {e}")


@router.get("/opciones-filtro")
def opciones_filtro():
    """Valores disponibles para la barra de filtros generales (R-FIL-01)."""
    try:
        return obtener_o_calcular("opciones-filtro", get_opciones_filtro)
    except Exception as e:
        import traceback
        print(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Error obteniendo opciones de filtro: {e}")


@router.post("/actualizar")
def actualizar():
    """Botón 'Actualizar' del encabezado: invalida la caché de TODOS los bloques de Inicio."""
    invalidar_cache()
    return {"ok": True}
