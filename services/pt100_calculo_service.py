"""
Pasada 2 de "Sábana disponible PT100": reparto del sobrante que deja la Pasada 1 (por venta),
para distribuir el 100% del disponible. Se reparte entre las tiendas elegibles de cada SKU en
proporción a la venta de la tienda en el mismo GENERO+TIPO_DE_PRENDA (si ninguna tienda
elegible tiene venta en esa categoría, se reparte por RANK_VTA), respetando los mismos topes
que ya consumió la Pasada 1 (cupo de género restante, techo de tienda restante, tope de
concentración por SKU restante). El redondeo final usa "mayor residuo" para que la suma de
unidades enteras repartidas cuadre exacto con el sobrante real.
"""
import math

import numpy as np
import pandas as pd


def reparto_sobrante_proporcional(
    df: pd.DataFrame,
    col_id: str = 'ID',
    col_genero: str = 'GENERO',
    col_tipo: str = 'TIPO_DE_PRENDA',
    col_rank: str = 'RANK_VTA',
    col_unidades: str = 'UNIDADES',
    col_disponible_original: str = 'Disponible2',
    col_asignado_p1: str = 'SabanaFinal',
    col_cupo_genero: str = 'CupoGenero',
    col_tope_tienda: str = 'SABANA',
    cols_sku: tuple = ('Referencia', 'Talla', 'Color'),
    tope_concentracion_sku: int = None,
) -> dict:
    """
    Devuelve {'df': df con la columna 'SabanaSobrante' añadida, 'no_distribuido': [...]}.
    `df` debe tener una fila por (tienda, SKU) elegible, ya con el resultado de la Pasada 1 en
    `col_asignado_p1` (entero) y el disponible original por SKU (igual para todas las filas de
    ese SKU, antes de que la Pasada 1 lo fuera consumiendo) en `col_disponible_original`.

    El sobrante a repartir se calcula como disponible_original_entero - suma_entera asignada en
    la Pasada 1, no releyendo el remanente flotante que deja el loop de la Pasada 1: ese
    remanente se calculó antes de truncar `col_asignado_p1` a entero, así que recalcularlo aquí
    a partir de valores ya enteros es lo que garantiza que Pasada 1 + Pasada 2 + no distribuido
    cuadre exacto con el disponible real (entero) de cada SKU.
    """
    df = df.copy()
    cols_sku = list(cols_sku)
    df['SabanaSobrante'] = 0

    restante_tienda = df.groupby(col_id).apply(
        lambda g: float(g[col_tope_tienda].iloc[0]) - float(g[col_asignado_p1].sum()), include_groups=False
    ).to_dict()
    restante_genero = df.groupby([col_id, col_genero]).apply(
        lambda g: float(g[col_cupo_genero].iloc[0]) - float(g[col_asignado_p1].sum()), include_groups=False
    ).to_dict()

    restante_tope_sku = {}
    if tope_concentracion_sku is not None:
        for _, fila in df.iterrows():
            clave = (fila[col_id],) + tuple(fila[c] for c in cols_sku)
            restante_tope_sku[clave] = tope_concentracion_sku - float(fila[col_asignado_p1])

    venta_tienda_categoria = df.groupby([col_id, col_genero, col_tipo])[col_unidades].sum().to_dict()

    sobrante_entero_por_sku = (
        df.groupby(cols_sku)[col_disponible_original].first()
        - df.groupby(cols_sku)[col_asignado_p1].sum()
    ).to_dict()

    asignacion_final = {idx: 0 for idx in df.index}
    no_distribuido = []

    for clave_sku, grupo in df.groupby(cols_sku):
        sobrante = int(round(sobrante_entero_por_sku[clave_sku]))
        if sobrante <= 0:
            continue

        candidatos = []
        for idx, fila in grupo.iterrows():
            tid = fila[col_id]
            genero = fila[col_genero]
            cap_genero = restante_genero.get((tid, genero), 0.0)
            cap_tienda = restante_tienda.get(tid, 0.0)
            if tope_concentracion_sku is not None:
                clave_tope = (tid,) + tuple(fila[c] for c in cols_sku)
                cap_sku = restante_tope_sku.get(clave_tope, 0.0)
            else:
                cap_sku = math.inf
            capacidad = max(min(cap_genero, cap_tienda, cap_sku), 0.0)
            if capacidad <= 1e-9:
                continue
            peso_venta = venta_tienda_categoria.get((tid, genero, fila[col_tipo]), 0)
            # RANK_VTA llega como texto desde MAESTRA_ALMACENES (nvarchar): hay que convertirlo
            # a número antes de compararlo, si no "rank > 0" revienta con texto no numérico.
            rank = pd.to_numeric(fila[col_rank], errors='coerce')
            candidatos.append({
                'idx': idx, 'tid': tid, 'genero': genero, 'capacidad': capacidad,
                'peso_venta': float(peso_venta) if pd.notna(peso_venta) else 0.0,
                'rank': float(rank) if pd.notna(rank) and rank > 0 else 999.0,
            })

        if not candidatos:
            no_distribuido.append({
                **dict(zip(cols_sku, clave_sku if isinstance(clave_sku, tuple) else (clave_sku,))),
                'unidades': int(round(sobrante)),
                'motivo': 'Sin tienda elegible',
            })
            continue

        usar_venta = sum(c['peso_venta'] for c in candidatos) > 0
        for c in candidatos:
            c['peso'] = c['peso_venta'] if usar_venta else (1.0 / c['rank'])

        objetivo = min(sobrante, sum(c['capacidad'] for c in candidatos))
        asignado_real = _water_fill(candidatos, objetivo)

        objetivo_entero = int(round(objetivo))
        asignado_entero = _redondear_mayor_residuo(asignado_real, candidatos, objetivo_entero)
        for idx, unidades in asignado_entero.items():
            asignacion_final[idx] = unidades

        colocado = sum(asignado_entero.values())
        sin_colocar = int(round(sobrante)) - colocado
        if sin_colocar > 0:
            no_distribuido.append({
                **dict(zip(cols_sku, clave_sku if isinstance(clave_sku, tuple) else (clave_sku,))),
                'unidades': sin_colocar,
                'motivo': 'Sobrante por tope',
            })

    df['SabanaSobrante'] = df.index.map(asignacion_final).fillna(0).astype(int)
    return {'df': df, 'no_distribuido': no_distribuido}


def _water_fill(candidatos: list[dict], objetivo: float) -> dict:
    """Reparte `objetivo` entre `candidatos` proporcional a 'peso', sin que ninguno supere su
    'capacidad' (el excedente de los que se saturan se re-reparte entre los que quedan)."""
    asignado = {c['idx']: 0.0 for c in candidatos}
    pendiente = objetivo
    activos = list(candidatos)

    while pendiente > 1e-9 and activos:
        peso_total = sum(c['peso'] for c in activos)
        if peso_total <= 0:
            for c in activos:
                c['peso'] = 1.0
            peso_total = len(activos)

        saturados = []
        pendiente_restante = pendiente
        for c in activos:
            cuota = pendiente * (c['peso'] / peso_total)
            espacio = c['capacidad'] - asignado[c['idx']]
            if cuota >= espacio - 1e-9:
                asignado[c['idx']] += espacio
                pendiente_restante -= espacio
                saturados.append(c)
            else:
                asignado[c['idx']] += cuota
                pendiente_restante -= cuota
        pendiente = pendiente_restante

        if not saturados:
            break
        for c in saturados:
            activos.remove(c)

    return asignado


def _redondear_mayor_residuo(asignado_real: dict, candidatos: list[dict], objetivo_entero: int) -> dict:
    """Convierte asignaciones reales a enteros con el método de mayor residuo, sin superar la
    capacidad entera (piso) de ningún candidato, para que la suma cuadre con `objetivo_entero`."""
    capacidad_entera = {
        c['idx']: (10**9 if math.isinf(c['capacidad']) else int(math.floor(c['capacidad'])))
        for c in candidatos
    }
    base = {idx: min(int(math.floor(val)), capacidad_entera[idx]) for idx, val in asignado_real.items()}
    faltan = objetivo_entero - sum(base.values())

    residuos = sorted(asignado_real.keys(), key=lambda idx: asignado_real[idx] - base[idx], reverse=True)
    i = 0
    while faltan > 0 and residuos:
        idx = residuos[i % len(residuos)]
        if base[idx] < capacidad_entera[idx]:
            base[idx] += 1
            faltan -= 1
        i += 1
        if i > len(residuos) * (objetivo_entero + 1) + 10:
            break  # a salvo de bucles infinitos si el entero no cuadra por capacidades agotadas

    return base
