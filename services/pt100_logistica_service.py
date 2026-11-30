"""
Lectura y validación del archivo de logística para el módulo "Sábana disponible PT100":
hoja "detalle de contenedores" con el disponible real en bodega reportado por logística.
Todo se lee como texto (dtype=str) y solo Cantidad se convierte a entero, para no perder
ceros a la izquierda en Color ni convertir Referencias alfanuméricas a número.

La zona de bodega (p. ej. PT100, PT102...) NO está fija en el código: el archivo puede traer
varias, y es el usuario quien elige de cuál(es) tomar el disponible para la corrida (ver
`listar_zonas` y el parámetro `zonas_seleccionadas` de `leer_archivo_logistica`).
"""
import io

import pandas as pd

from services.sabana_shared import resolver_nombre_hoja

HOJA = "detalle de contenedores"

COLUMNAS_OBLIGATORIAS = ["Referencia", "Talla", "Color", "Cantidad", "Zona", "Estado"]
COLUMNAS_INFORMATIVAS = ["Ubicación", "Contenedor", "Código de barras", "Descripción", "Nombre color", "Nombre zona"]


def _normalizar_comparacion(valor) -> str:
    """Normaliza un valor de texto para comparar sin distinguir mayúsculas/espacios."""
    return str(valor).strip().upper()


def _leer_hoja_validada(contenido: bytes) -> pd.DataFrame:
    # Si el archivo (que sube el usuario) no trae una hoja llamada "detalle de contenedores",
    # se usa la primera hoja del libro en su lugar.
    hoja = resolver_nombre_hoja(contenido, HOJA)
    try:
        df = pd.read_excel(io.BytesIO(contenido), sheet_name=hoja, dtype=str)
    except ValueError as exc:
        raise ValueError(
            f"El archivo de logística no tiene una hoja llamada '{HOJA}': {exc}"
        ) from exc

    columnas_presentes = set(df.columns)
    faltantes = [c for c in COLUMNAS_OBLIGATORIAS if c not in columnas_presentes]
    if faltantes:
        raise ValueError(
            f"La hoja '{hoja}' del archivo de logística no tiene la estructura esperada. "
            f"Faltan columnas obligatorias: {faltantes}"
        )

    df = df.copy()
    df["Cantidad"] = pd.to_numeric(df["Cantidad"], errors="coerce").fillna(0).astype(int)
    return df


def listar_zonas(contenido: bytes) -> list[dict]:
    """Zonas presentes en el archivo con Estado=Disponible (con sus unidades), para que el
    usuario elija de cuál(es) tomar el disponible — nunca se asume una zona fija."""
    df = _leer_hoja_validada(contenido)
    estado_norm = df["Estado"].map(_normalizar_comparacion)
    df_disponible = df[estado_norm == "DISPONIBLE"].copy()
    if df_disponible.empty:
        return []

    df_disponible["zona_norm"] = df_disponible["Zona"].map(_normalizar_comparacion)
    resumen = (
        df_disponible.groupby("zona_norm")
        .agg(
            nombre_zona=("Nombre zona", "first") if "Nombre zona" in df_disponible.columns else ("Zona", "first"),
            unidades=("Cantidad", "sum"),
            filas=("Zona", "size"),
        )
        .reset_index()
        .rename(columns={"zona_norm": "zona"})
        .sort_values("zona")
    )
    return resumen.to_dict("records")


def leer_archivo_logistica(contenido: bytes, zonas_seleccionadas: list[str] | None = None) -> dict:
    """
    Lee la hoja "detalle de contenedores" del archivo de logística y devuelve:
    - df_sku: Cantidad disponible sumada por SKU (Referencia+Color+Talla), solo filas con
      Estado=Disponible y Zona dentro de `zonas_seleccionadas` (la bodega que eligió el
      usuario). Si `zonas_seleccionadas` es None, no filtra por zona (toma todo lo Disponible;
      se usa solo para la vista previa de zonas antes de que el usuario elija).
    - resumen: unidades/referencias/SKUs/contenedores considerados, el detalle de lo
      descartado, y `zonas_disponibles` (desglose por zona para armar el selector).

    marca y genero del archivo NO se usan (vienen vacíos): la clasificación y el género de la
    referencia salen de la Maestra de Descuentos (ver pt100_maestra_service.py).
    """
    df = _leer_hoja_validada(contenido)

    zona_norm = df["Zona"].map(_normalizar_comparacion)
    estado_norm = df["Estado"].map(_normalizar_comparacion)
    mask_estado = estado_norm == "DISPONIBLE"

    if zonas_seleccionadas:
        zonas_norm_seleccionadas = {_normalizar_comparacion(z) for z in zonas_seleccionadas}
        mask_disponible = mask_estado & zona_norm.isin(zonas_norm_seleccionadas)
    else:
        mask_disponible = mask_estado

    df_descartado = df[~mask_disponible]
    df_disponible = df[mask_disponible].copy()

    for col in ["Referencia", "Talla", "Color"]:
        df_disponible[col] = df_disponible[col].astype(str).str.strip()

    df_sku = (
        df_disponible.groupby(["Referencia", "Talla", "Color"], as_index=False)["Cantidad"]
        .sum()
    )

    motivos_descartados = []
    if not df_descartado.empty:
        estado_norm_desc = df_descartado["Estado"].map(_normalizar_comparacion)
        zona_norm_desc = df_descartado["Zona"].map(_normalizar_comparacion)
        mask_estado_desc = estado_norm_desc != "DISPONIBLE"
        mask_zona_desc = (~mask_estado_desc) & (
            ~zona_norm_desc.isin({_normalizar_comparacion(z) for z in zonas_seleccionadas}) if zonas_seleccionadas else False
        )
        if mask_estado_desc.any():
            motivos_descartados.append({
                "motivo": "Estado distinto de Disponible",
                "filas": int(mask_estado_desc.sum()),
                "unidades": int(df_descartado.loc[mask_estado_desc, "Cantidad"].sum()),
            })
        if zonas_seleccionadas and mask_zona_desc.any():
            motivos_descartados.append({
                "motivo": f"Zona no seleccionada (seleccionadas: {sorted(zonas_seleccionadas)})",
                "filas": int(mask_zona_desc.sum()),
                "unidades": int(df_descartado.loc[mask_zona_desc, "Cantidad"].sum()),
            })

    resumen = {
        "unidades_disponibles": int(df_sku["Cantidad"].sum()) if not df_sku.empty else 0,
        "referencias": int(df_disponible["Referencia"].nunique()) if not df_disponible.empty else 0,
        "skus": int(len(df_sku)),
        "contenedores": int(df_disponible["Contenedor"].nunique()) if "Contenedor" in df_disponible.columns and not df_disponible.empty else None,
        "filas_descartadas": int(len(df_descartado)),
        "unidades_descartadas": int(df_descartado["Cantidad"].sum()) if not df_descartado.empty else 0,
        "motivos_descartados": motivos_descartados,
        "zonas_disponibles": listar_zonas(contenido),
    }

    return {"df_sku": df_sku, "resumen": resumen}
