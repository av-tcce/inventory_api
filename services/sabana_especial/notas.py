"""Interpretación de NOTAS de tienda (SPEC_SABANA_ESPECIAL.md, sección 6.1, R-NOT-01..09).

Una tienda es "mixta" (R-ELG-03) cuando su GENERO contiene 'KIDS' y un guion (p. ej.
BEBE-CDORES-KIDS, CDORES-KIDS, KIDS-ADULTO — no 'KIDS' sola). La restricción por NOTAS solo
aplica ahí, y solo para segmentos de producto != KIDS (BEBE/CAMINADOR/ADULTO).
"""
import re

import pandas as pd

from services.sabana_especial.texto import normalizar_sin_tildes

SEGMENTOS_RESTRINGIBLES = ("BEBE", "CAMINADOR", "ADULTO")


def es_tienda_mixta(genero_tienda: str) -> bool:
    return "KIDS" in genero_tienda and "-" in genero_tienda


def normalizar_nota(nota: str, config: dict) -> str:
    """R-NOT-01: mayúsculas, sin tildes, espacios simples; quita 'NO TEXTIL'; aplica sinónimos."""
    texto = normalizar_sin_tildes(nota)
    for frase in config["notas"]["texto_ignorar"]:
        texto = texto.replace(normalizar_sin_tildes(frase), " ")
    for original, canonico in config["notas"]["sinonimos"].items():
        texto = texto.replace(normalizar_sin_tildes(original), normalizar_sin_tildes(canonico))
    return " ".join(texto.split())


def _construir_keywords(config: dict, tipos_presentes: set[str]) -> list[tuple[str, list[str]]]:
    """R-NOT-08: grupos configurados + un grupo implícito (su propio nombre) para cualquier tipo
    de prenda presente en los datos que no esté cubierto por ningún grupo configurado. Se
    devuelve ordenado de la palabra clave más larga a la más corta."""
    grupos = [(normalizar_sin_tildes(kw), [normalizar_sin_tildes(t) for t in tipos]) for kw, tipos in config["notas"]["grupos_prenda"]]
    cubiertos = {t for _, tipos in grupos for t in tipos}
    for tipo in tipos_presentes:
        tipo_norm = normalizar_sin_tildes(tipo)
        if tipo_norm and tipo_norm not in cubiertos:
            grupos.append((tipo_norm, [tipo_norm]))
            cubiertos.add(tipo_norm)
    return sorted(grupos, key=lambda par: len(par[0]), reverse=True)


def tipos_sin_palabra_clave_configurada(config: dict, tipos_presentes: set[str]) -> list[str]:
    """R-NOT-09: tipos de prenda que no están cubiertos por ningún grupo configurado (solo caen
    en el grupo implícito de su propio nombre) — para reportarlos en el informe."""
    grupos = config["notas"]["grupos_prenda"]
    cubiertos = {normalizar_sin_tildes(t) for _, tipos in grupos for t in tipos}
    return sorted({t for t in tipos_presentes if t and normalizar_sin_tildes(t) not in cubiertos})


def _patron_keyword(keyword: str) -> re.Pattern:
    """Cada palabra de la frase clave acepta una 'S' final opcional (plural simple), para que
    "CAMISETA ICONICA" calce también con "CAMISETAS ICONICAS" — visto en NOTAS reales."""
    palabras = (re.escape(p) + "S?" for p in keyword.split())
    return re.compile(r"\b" + r"\s+".join(palabras) + r"\b")


def _resolver_tipos(texto: str | None, keywords: list[tuple[str, list[str]]]) -> set[str] | str:
    if not texto or not texto.strip():
        return set()
    texto = texto.strip()
    if "TODO" in texto:  # R-NOT-07
        return "TODO"
    permitidos = set()
    trabajo = texto
    for keyword, tipos in keywords:
        if not keyword:
            continue
        patron = _patron_keyword(keyword)
        if patron.search(trabajo):
            permitidos.update(tipos)
            trabajo = patron.sub(" ", trabajo)
    return permitidos


def interpretar_nota(nota_original: str, config: dict, tipos_presentes: set[str]) -> dict:
    """Devuelve {segmento: 'TODO' | set(tipos_permitidos)} para BEBE, CAMINADOR y ADULTO."""
    texto = normalizar_nota(nota_original, config)

    if texto in ("", "-"):  # R-NOT-02
        return {s: "TODO" for s in SEGMENTOS_RESTRINGIBLES}

    todo_little = "TODO LITTLE" in texto  # R-NOT-03
    todo_dores = "TODO DORES" in texto  # R-NOT-04
    texto_sin_banderas = texto.replace("TODO LITTLE", " ").replace("TODO DORES", " ")

    if "BEBITOS" in texto_sin_banderas:  # R-NOT-05
        antes, despues = texto_sin_banderas.split("BEBITOS", 1)
    else:
        antes, despues = texto_sin_banderas, None  # R-NOT-06

    keywords = _construir_keywords(config, tipos_presentes)

    resultado = {
        "ADULTO": _resolver_tipos(antes, keywords),
        "CAMINADOR": "TODO" if (todo_little or todo_dores) else _resolver_tipos(antes, keywords),
    }
    if todo_little:
        resultado["BEBE"] = "TODO"
    elif despues is not None:
        resultado["BEBE"] = _resolver_tipos(despues, keywords)
    else:
        resultado["BEBE"] = set()
    return resultado


def permite(interpretacion: dict, segmento: str, tipo_prenda: str) -> bool:
    """RN para un segmento/tipo de prenda dado, a partir de lo que devolvió interpretar_nota."""
    if segmento not in SEGMENTOS_RESTRINGIBLES:
        return True  # KIDS (y SIN SEGMENTO) no están restringidos por NOTAS (R-ELG-03)
    permitido = interpretacion.get(segmento, set())
    if permitido == "TODO":
        return True
    return normalizar_sin_tildes(tipo_prenda) in permitido


def construir_matriz_notas(df_almacenes: pd.DataFrame, config: dict, tipos_presentes: set[str]) -> pd.DataFrame:
    """Tabla de verificación obligatoria (sección 6.1): una fila por tienda mixta × segmento ×
    tipo de prenda, con la nota original y si está permitido. Se calcula una vez por nota
    distinta (no por SKU), tal como pide la spec."""
    mixtas = df_almacenes[df_almacenes["GENERO"].map(es_tienda_mixta)]
    notas_distintas = {nota: interpretar_nota(nota, config, tipos_presentes) for nota in mixtas["NOTAS"].unique()}

    filas = []
    for _, tienda in mixtas.iterrows():
        interpretacion = notas_distintas[tienda["NOTAS"]]
        for segmento in SEGMENTOS_RESTRINGIBLES:
            for tipo in sorted(tipos_presentes):
                filas.append({
                    "tienda": tienda["EQ_COD2"],
                    "GENERO": tienda["GENERO"],
                    "nota_original": tienda["NOTAS"],
                    "segmento": segmento,
                    "tipo_prenda": tipo,
                    "permitido": permite(interpretacion, segmento, tipo),
                })
    return pd.DataFrame(filas)
