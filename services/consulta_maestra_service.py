r"""
Consulta en vivo de la Maestra de Descuentos Textil directamente desde la ruta de red
(\\10.10.10.56\InteligenciaNegocios\INTELIGENCIA\Maestras\MAESTRA DE DESCUENTOS TEXTIL.xlsb),
sin que el usuario tenga que subirla ni abrirla en Excel.

Se lee con pandas/pyxlsb en modo solo-lectura: no se le pide al sistema operativo un bloqueo
exclusivo del archivo, así que una persona que lo tenga abierto en Excel para editarlo puede
seguir guardando cambios mientras este módulo lo consulta (y viceversa). Cada consulta vuelve a
leer el archivo de la ruta — a propósito, nunca se cachea aquí — para que el resultado sea
siempre el dato más reciente guardado en la red. El archivo real tiene ~340 columnas, pero casi
todas son calendario de promociones semanales (encabezados con fechas y textos de campaña, que
cambian de una semana a otra); ORDEN_COLUMNAS son solo las ~38 columnas "núcleo" de producto que
se pidieron consultar — confirmado contra el archivo real que están deduplicadas en un bloque,
salvo SABANA OUTLET que vive aparte. Como igual hay que leer esas ~38 columnas sobre todas las
filas, cada lectura tarda unos 25 segundos.

Las columnas NO se piden por posición fija (el calendario promocional se edita todas las semanas
y podría desplazar índices): cada lectura primero ubica la fila de encabezado y la posición
ACTUAL de cada nombre de columna pedido (ver `_resolver_posiciones`), igual que ya hace
`sabana_shared.leer_hoja_con_encabezado_dinamico` para un set fijo de columnas, pero generalizado
para poder pedir columnas repetidas (p. ej. "30% ESTELARES" aparece dos veces en el archivo real)
y para clasificar cuáles sirven como filtro.
"""
import io

import pandas as pd

from services.outlet_service import RUTA_MAESTRA_DCTO

HOJA = "Maestra"
ENGINE = "pyxlsb"
FILAS_BUSQUEDA_ENCABEZADO = 15
LIMITE_FILAS_PANTALLA = 200
LIMITE_FILAS_EXPORTAR = 20000
LIMITE_CARDINALIDAD_FILTRO = 300

# Columnas "núcleo" de producto a traer, en el orden en que se muestran. "30% ESTELARES" y
# "30% OUTLET" aparecen dos veces en el archivo real (confirmado): ambas ocurrencias se traen,
# numeradas "(1)"/"(2)" en el orden en que aparecen en el archivo.
ORDEN_COLUMNAS = [
    "REF", "MARCA", "GENERO", "TIPO DE PRENDA", "SILUETA", "PERSONAJE", "MES", "AÑO",
    "FECHA MATRICULA", "CICLO", "INICIO CICLO DE VIDA",
    "INV 100", "WIP", "CADENAS", "ECOMMER", "INV ESTELAR", "INV LITTLE MIC", "INV MOVIES",
    "INV OUTLET", "INV TOTAL", "30% ESTELARES", "30% OUTLET", "PVP", "CLASIF PCCION",
    "TOP TRUPÚT X REF", "Top Homologado", "Top Historico", "AGOTADO CON TRANSITO",
    "VTA MIC", "VTA LITTLE MIC", "VTA MOVIES", "VTA OUTLET", "VTA TOTAL", "MESES DE INV",
    "OBS", "CLASI ESTELARES", "CLASI REF", "SABANA OUTLET",
]

# Columnas que llegan como número de serie de Excel (días desde 1899-12-30) y se muestran como
# fecha real, no como el número crudo.
COLUMNAS_FECHA = {"FECHA MATRICULA", "INICIO CICLO DE VIDA", "30% ESTELARES", "30% OUTLET"}

COLUMNA_REFERENCIA = "REF"


def _resolver_posiciones(fila_encabezado: list, nombres: list[str]) -> dict[str, list[int]]:
    """Para cada nombre en `nombres`, todas las posiciones donde aparece en la fila de
    encabezado real (puede haber nombres duplicados, p. ej. "30% ESTELARES")."""
    resultado = {nombre: [] for nombre in nombres}
    for idx, valor in enumerate(fila_encabezado):
        texto = str(valor).strip()
        if texto in resultado:
            resultado[texto].append(idx)
    return resultado


def _leer_maestra_en_vivo() -> pd.DataFrame:
    try:
        df_encabezados = pd.read_excel(
            RUTA_MAESTRA_DCTO, sheet_name=HOJA, header=None, nrows=FILAS_BUSQUEDA_ENCABEZADO, engine=ENGINE,
        )
    except Exception as exc:
        raise ValueError(f"No se pudo leer la Maestra de Descuentos en {RUTA_MAESTRA_DCTO}: {exc}") from exc

    header_idx = None
    fila_encabezado = None
    for i, row in df_encabezados.iterrows():
        valores = [str(v) for v in row.tolist()]
        if COLUMNA_REFERENCIA in valores:
            header_idx, fila_encabezado = i, valores
            break
    if header_idx is None:
        raise ValueError(
            f"No se encontró la fila de encabezado (columna '{COLUMNA_REFERENCIA}') en la hoja "
            f"'{HOJA}' (se revisaron las primeras {FILAS_BUSQUEDA_ENCABEZADO} filas)."
        )

    posiciones_por_nombre = _resolver_posiciones(fila_encabezado, ORDEN_COLUMNAS)
    faltantes = [nombre for nombre, posiciones in posiciones_por_nombre.items() if not posiciones]
    if faltantes:
        raise ValueError(f"La Maestra de Descuentos no tiene las columnas esperadas: {faltantes}")

    # Posiciones a leer, en orden, construyendo a la vez las etiquetas de salida (numerando las
    # que se repiten) en el mismo orden en que se van a leer.
    posiciones_ordenadas: list[int] = []
    etiquetas: list[str] = []
    for nombre in ORDEN_COLUMNAS:
        posiciones = sorted(posiciones_por_nombre[nombre])
        for i, pos in enumerate(posiciones):
            posiciones_ordenadas.append(pos)
            etiquetas.append(nombre if len(posiciones) == 1 else f"{nombre} ({i + 1})")

    try:
        df = pd.read_excel(
            RUTA_MAESTRA_DCTO, sheet_name=HOJA, header=header_idx, usecols=posiciones_ordenadas, engine=ENGINE,
        )
    except Exception as exc:
        raise ValueError(f"No se pudo leer la Maestra de Descuentos en {RUTA_MAESTRA_DCTO}: {exc}") from exc

    # usecols no garantiza el orden pedido: reordena por posición real y aplica las etiquetas.
    orden_por_posicion = [p for p in sorted(posiciones_ordenadas)]
    mapa_etiqueta = dict(zip(posiciones_ordenadas, etiquetas))
    columnas_en_orden = [mapa_etiqueta[p] for p in orden_por_posicion]
    df.columns = columnas_en_orden

    for col in COLUMNAS_FECHA:
        for etiqueta in (col, f"{col} (1)", f"{col} (2)"):
            if etiqueta in df.columns:
                df[etiqueta] = pd.to_datetime(df[etiqueta], origin="1899-12-30", unit="D", errors="coerce").dt.strftime("%Y-%m-%d")

    df[COLUMNA_REFERENCIA] = df[COLUMNA_REFERENCIA].astype(str).str.strip()
    return df.fillna("")


def _es_columna_filtrable(serie: pd.Series) -> bool:
    """Filtrable = texto categórico limpio: todo lo no vacío es string (no mezcla números con
    texto, como PVP o AGOTADO CON TRANSITO) y no tiene demasiados valores distintos para un
    selector (como REF, que para eso tiene su propio buscador de texto)."""
    no_vacios = serie[serie.astype(str).str.strip() != ""]
    if no_vacios.empty:
        return False
    if not no_vacios.map(lambda v: isinstance(v, str)).all():
        return False
    return no_vacios.nunique() <= LIMITE_CARDINALIDAD_FILTRO


def _es_columna_fecha(col: str) -> bool:
    """`col` puede venir con el sufijo " (1)"/" (2)" de las columnas duplicadas."""
    nombre_base = col[:-4] if col.endswith((" (1)", " (2)")) else col
    return nombre_base in COLUMNAS_FECHA


def clasificar_columnas(df: pd.DataFrame) -> dict:
    """{'filtrables': [...], 'informativas': [...]} — REF nunca es "filtrable" aquí: tiene su
    propio buscador de texto en vez de un selector de valores. Las columnas de fecha tampoco
    (aunque ya se convirtieron a texto "AAAA-MM-DD" y técnicamente pasarían la regla de abajo):
    eran numéricas en origen y un selector con ~130 fechas distintas no sirve como filtro."""
    filtrables, informativas = [], []
    for col in df.columns:
        if col == COLUMNA_REFERENCIA:
            continue
        if not _es_columna_fecha(col) and _es_columna_filtrable(df[col]):
            filtrables.append(col)
        else:
            informativas.append(col)
    return {"filtrables": filtrables, "informativas": informativas}


def obtener_opciones_filtro() -> dict:
    """Valores disponibles de cada columna filtrable, para armar los selectores en pantalla."""
    df = _leer_maestra_en_vivo()
    clasificacion = clasificar_columnas(df)
    opciones = []
    for col in clasificacion["filtrables"]:
        valores = sorted(v for v in df[col].unique() if str(v).strip() != "")
        opciones.append({"columna": col, "valores": valores})
    return {"filtrables": opciones, "informativas": clasificacion["informativas"], "columnas": list(df.columns)}


def _aplicar_filtros(df: pd.DataFrame, referencia: str | None, filtros: dict | None) -> pd.DataFrame:
    resultado = df
    if referencia and referencia.strip():
        texto_norm = referencia.strip().upper()
        resultado = resultado[resultado[COLUMNA_REFERENCIA].str.upper().str.contains(texto_norm, na=False, regex=False)]
    for columna, valores in (filtros or {}).items():
        if valores and columna in resultado.columns:
            resultado = resultado[resultado[columna].isin(valores)]
    return resultado


def buscar(referencia: str | None = None, filtros: dict | None = None) -> dict:
    """Combina (con Y lógico) el buscador de texto por REF con los filtros por columna
    seleccionados. Devuelve hasta `LIMITE_FILAS_PANTALLA` filas; si hay más, lo indica en
    `truncado`. Al menos uno de los dos (referencia o algún filtro) debe venir con algo."""
    if (not referencia or not referencia.strip()) and not any((filtros or {}).values()):
        raise ValueError("Escribe una referencia a buscar o selecciona al menos un filtro.")

    df = _leer_maestra_en_vivo()
    resultado = _aplicar_filtros(df, referencia, filtros)
    total = len(resultado)
    filas = resultado.head(LIMITE_FILAS_PANTALLA).to_dict("records")
    return {"total_encontradas": total, "filas": filas, "truncado": total > LIMITE_FILAS_PANTALLA, "columnas": list(df.columns)}


def exportar_excel(referencia: str | None = None, filtros: dict | None = None) -> io.BytesIO:
    """Igual que `buscar`, pero sin el tope de pantalla (hasta `LIMITE_FILAS_EXPORTAR`) y
    devuelto como un Excel descargable."""
    if (not referencia or not referencia.strip()) and not any((filtros or {}).values()):
        raise ValueError("Escribe una referencia a buscar o selecciona al menos un filtro.")

    df = _leer_maestra_en_vivo()
    resultado = _aplicar_filtros(df, referencia, filtros).head(LIMITE_FILAS_EXPORTAR)

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        resultado.to_excel(writer, sheet_name="Maestra", index=False)
    output.seek(0)
    return output
