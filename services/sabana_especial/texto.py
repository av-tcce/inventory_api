"""Normalización de texto compartida por el motor de Sábana especial PT100 (ver SPEC_SABANA_ESPECIAL.md)."""
import unicodedata


def normalizar(valor) -> str:
    """TRIM + MAYÚSCULAS, colapsando espacios múltiples (R-ING-06). Conserva tildes: el display
    y los cruces por nombre de columna/valor exacto (p. ej. genero vs. homologación) dependen de
    que 'NIÑO' siga siendo 'NIÑO', no 'NINO'."""
    if valor is None:
        return ""
    texto = str(valor).strip()
    if not texto or texto.lower() == "nan":
        return ""
    return " ".join(texto.upper().split())


def normalizar_sin_tildes(valor) -> str:
    """Para comparar texto libre (NOTAS, tipos de prenda): además de normalizar(), quita tildes
    (R-ING-06: "Para comparar textos libres... quitar además tildes")."""
    texto = normalizar(valor)
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
