r"""
Lectura de la Maestra de Descuentos (.xlsb) subida por el usuario, para el módulo "Sábana
disponible PT100": a diferencia de Sábanas Outlet, aquí el archivo lo sube el usuario (no sale
de la ruta de red \\10.10.10.56\...), y se usa para la clasificación, género y tipo de prenda
de cada referencia (no solo para CLASI ESTELARES).

Se cachea por hash del archivo para no volver a leer un .xlsb de ~67 MB si es el mismo de la
corrida anterior.
"""
import hashlib
import unicodedata

import pandas as pd

from services.sabana_shared import leer_hoja_con_encabezado_dinamico, resolver_nombre_hoja

HOJA = "Maestra"
COLUMNAS_BASE = ["REF", "MARCA", "GENERO", "TIPO DE PRENDA", "CLASIF PCCION", "CLASI ESTELARES"]
COLUMNA_SABANA_OUTLET = "SABANA OUTLET"
COLUMNA_OBS = "OBS"
COLUMNAS_OPCIONALES = [COLUMNA_SABANA_OUTLET, COLUMNA_OBS]

_cache: dict[str, dict] = {}


def _normalizar_texto(valor) -> str:
    """Mayúsculas, sin tildes, trim y espacios múltiples a uno. '-' se conserva como 'sin dato'."""
    if valor is None:
        return "-"
    texto = str(valor).strip()
    if not texto or texto == "-":
        return "-"
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    texto = " ".join(texto.upper().split())
    return texto or "-"


def _engine_por_nombre(nombre_archivo: str | None) -> str:
    """El archivo real (\\\\...\\MAESTRA DE DESCUENTOS TEXTIL.xlsb) es .xlsb, pero para pruebas o
    copias locales puede llegar como .xlsx/.xls; el motor de lectura de Excel depende de la
    extensión real, no se puede adivinar por el contenido. xlrd (necesario para .xls legacy) no
    está instalado en este entorno, así que un .xls real caería con un error claro al leerlo."""
    nombre = (nombre_archivo or "").strip().lower()
    if nombre.endswith(".xlsb"):
        return "pyxlsb"
    return "openpyxl"


def leer_maestra_descuentos(contenido: bytes, nombre_archivo: str | None = None) -> dict:
    """
    Devuelve {'df_maestra': DataFrame con REF_NORM + columnas normalizadas, 'alertas': [...]}.
    df_maestra tiene una fila por REF_NORM (ya deduplicada).

    `nombre_archivo` decide el motor de lectura (.xlsb -> pyxlsb, .xlsx -> openpyxl, .xls ->
    xlrd); si no se indica, se asume .xlsb (el formato real del archivo en producción).
    """
    hash_archivo = hashlib.sha256(contenido).hexdigest()
    if hash_archivo in _cache:
        return _cache[hash_archivo]

    engine = _engine_por_nombre(nombre_archivo)
    alertas = []

    # SABANA OUTLET y OBS son columnas opcionales (pueden no existir todavía en el archivo
    # real): se intenta leer con todas, y si la fila de encabezado no trae alguna, se reintenta
    # con menos en vez de tumbar toda la lectura de la Maestra. Como no se puede saber cuál de
    # las opcionales falta solo con el ValueError, se prueban las 4 combinaciones posibles en
    # orden de preferencia (todas -> falta una -> falta la otra -> ninguna).
    # Resuelto una sola vez (no en cada intento de abajo): si el archivo no trae una hoja
    # llamada "Maestra", se usa la primera hoja del libro — es un archivo que sube el usuario,
    # puede traer la hoja correcta con otro nombre.
    hoja = resolver_nombre_hoja(contenido, HOJA, engine=engine)

    intentos = [
        COLUMNAS_BASE + COLUMNAS_OPCIONALES,
        COLUMNAS_BASE + [COLUMNA_SABANA_OUTLET],
        COLUMNAS_BASE + [COLUMNA_OBS],
        COLUMNAS_BASE,
    ]
    df_raw = None
    columnas = None
    error_final = None
    for columnas_intento in intentos:
        try:
            df_raw = leer_hoja_con_encabezado_dinamico(contenido, hoja, columnas_intento, engine=engine)
            columnas = columnas_intento
            break
        except ValueError as exc:
            error_final = exc
    if df_raw is None:
        raise error_final

    for columna_opcional in COLUMNAS_OPCIONALES:
        if columna_opcional not in columnas:
            alertas.append({
                "tipo": f"La Maestra de Descuentos no trae la columna {columna_opcional}",
                "detalle": "Es solo informativa; se continúa sin ella.",
            })

    df = df_raw.copy()
    for col in columnas:
        df[col] = df[col].map(_normalizar_texto)
    for columna_opcional in COLUMNAS_OPCIONALES:
        if columna_opcional not in df.columns:
            df[columna_opcional] = "-"
    df["REF_NORM"] = df["REF"].map(_normalizar_texto)

    columnas_comparar = [c for c in columnas if c != "REF"]

    conteos = df.groupby("REF_NORM").size()
    for ref in conteos[conteos > 1].index:
        grupo = df[df["REF_NORM"] == ref]
        distintas = grupo[columnas_comparar].drop_duplicates()
        if len(distintas) > 1:
            alertas.append({
                "tipo": "REF duplicada con datos distintos en la Maestra de Descuentos",
                "referencia": ref,
                "filas": int(len(grupo)),
            })

    df_maestra = df.drop_duplicates(subset="REF_NORM", keep="first").reset_index(drop=True)

    resultado = {"df_maestra": df_maestra, "alertas": alertas}
    _cache[hash_archivo] = resultado
    return resultado


def limpiar_cache():
    """Solo para pruebas: vacía el caché de Maestras ya procesadas."""
    _cache.clear()
