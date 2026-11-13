import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.sabana_especial.notas import (
    es_tienda_mixta, interpretar_nota, normalizar_nota, permite,
    tipos_sin_palabra_clave_configurada,
)
from tests.sabana_especial.helpers import cargar_config

CONFIG = cargar_config()
TIPOS_EJEMPLO = {"CONJUNTO", "CAMISETA", "CAMISETA ICONICA", "PIJAMA", "BAÑO", "BUZO", "VESTIDO", "BODY", "JOGGER", "FALDA"}


def test_es_tienda_mixta():
    assert es_tienda_mixta("BEBE-CDORES-KIDS") is True
    assert es_tienda_mixta("CDORES-KIDS") is True
    assert es_tienda_mixta("KIDS") is False  # sin guion: no es mixta
    assert es_tienda_mixta("ADULTO") is False


def test_normalizar_nota_quita_tildes_no_textil_y_aplica_sinonimo():
    resultado = normalizar_nota("Conjuto, Pijamá (NO TEXTIL)", CONFIG)
    assert resultado == "CONJUNTO, PIJAMA ( )"


def test_nota_vacia_o_guion_todo_permitido():
    for nota in ("", "-", None, "   "):
        interpretacion = interpretar_nota(nota, CONFIG, TIPOS_EJEMPLO)
        assert interpretacion == {"BEBE": "TODO", "CAMINADOR": "TODO", "ADULTO": "TODO"}


def test_nota_sin_bebitos_bebe_queda_restringido():
    interpretacion = interpretar_nota("CONJUNTO, CAMISETA", CONFIG, TIPOS_EJEMPLO)
    assert interpretacion["BEBE"] == set()
    assert interpretacion["CAMINADOR"] == {"CONJUNTO", "CAMISETA"}
    assert interpretacion["ADULTO"] == {"CONJUNTO", "CAMISETA"}


def test_nota_con_bebitos_reparte_antes_despues():
    # Ejemplo real visto en MAESTRA_ALMACENES: "CONJUNTO, PIJAMA, BUZOS, Y EN BEBITOS
    # CONJUNTOS, PIJAMA Y BODYS"
    nota = "CONJUNTO, PIJAMA, BUZOS, Y EN BEBITOS CONJUNTOS, PIJAMA Y BODYS"
    interpretacion = interpretar_nota(nota, CONFIG, TIPOS_EJEMPLO | {"CONJUNTOS", "BODYS", "BUZOS"})
    # antes de BEBITOS: CONJUNTO, PIJAMA, BUZOS (aplica a CAMINADOR y ADULTO)
    assert interpretacion["CAMINADOR"] == {"CONJUNTO", "PIJAMA", "BUZOS"}
    assert interpretacion["ADULTO"] == {"CONJUNTO", "PIJAMA", "BUZOS"}
    # después de BEBITOS: CONJUNTOS, PIJAMA, BODYS (aplica a BEBE)
    assert interpretacion["BEBE"] == {"CONJUNTOS", "PIJAMA", "BODYS"}


def test_todo_dentro_del_segmento_da_todo_permitido():
    interpretacion = interpretar_nota("TODO, Y EN BEBITOS PIJAMA", CONFIG, TIPOS_EJEMPLO)
    assert interpretacion["CAMINADOR"] == "TODO"
    assert interpretacion["ADULTO"] == "TODO"
    assert interpretacion["BEBE"] == {"PIJAMA"}


def test_todo_little_da_todo_a_bebe_y_caminador():
    interpretacion = interpretar_nota("TODO LITTLE", CONFIG, TIPOS_EJEMPLO)
    assert interpretacion["BEBE"] == "TODO"
    assert interpretacion["CAMINADOR"] == "TODO"
    assert interpretacion["ADULTO"] == set()  # ADULTO no está cubierto por TODO LITTLE


def test_todo_dores_da_todo_a_caminador_pero_bebe_sigue_restringido():
    interpretacion = interpretar_nota("TODO DORES", CONFIG, TIPOS_EJEMPLO)
    assert interpretacion["CAMINADOR"] == "TODO"
    assert interpretacion["BEBE"] == set()  # sin BEBITOS -> R-NOT-06, restringido
    assert interpretacion["ADULTO"] == set()


def test_inferiores_largos_no_se_lee_como_inferiores():
    interpretacion = interpretar_nota("INFERIORES LARGOS", CONFIG, TIPOS_EJEMPLO | {"BERMUDA", "SHORT"})
    permitidos = interpretacion["ADULTO"]
    assert permitidos == {"JOGGER", "JEAN", "PANTALON", "LEGGING"}
    assert "BERMUDA" not in permitidos and "SHORT" not in permitidos and "FALDA" not in permitidos


def test_inferiores_solo_incluye_el_grupo_completo():
    interpretacion = interpretar_nota("INFERIORES", CONFIG, TIPOS_EJEMPLO | {"BERMUDA", "SHORT"})
    assert interpretacion["ADULTO"] == {"BERMUDA", "JOGGER", "JEAN", "PANTALON", "SHORT", "LEGGING", "FALDA"}


def test_camiseta_iconica_no_se_lee_como_camiseta_pero_camiseta_suelta_si_permite_camiseta():
    interpretacion = interpretar_nota("CAMISETA ICONICA", CONFIG, TIPOS_EJEMPLO)
    assert interpretacion["ADULTO"] == {"CAMISETA ICONICA"}

    interpretacion2 = interpretar_nota("CAMISETA", CONFIG, TIPOS_EJEMPLO)
    assert interpretacion2["ADULTO"] == {"CAMISETA"}


def test_camisetas_iconicas_en_plural_calza_con_camiseta_iconica():
    # Nota real de MAESTRA_ALMACENES: "CONJUNTO, PIJAMA, CAMISETAS ICONICAS" — el plural cae
    # dentro de la frase de dos palabras, no al final, y debe seguir calzando con el grupo.
    interpretacion = interpretar_nota("CONJUNTO, PIJAMA, CAMISETAS ICONICAS", CONFIG, TIPOS_EJEMPLO)
    assert interpretacion["ADULTO"] == {"CONJUNTO", "PIJAMA", "CAMISETA ICONICA"}


def test_interior_cubre_boxer_y_panty():
    interpretacion = interpretar_nota("INTERIOR", CONFIG, TIPOS_EJEMPLO | {"BOXER", "PANTY"})
    assert interpretacion["ADULTO"] == {"BOXER", "PANTY"}


def test_tipo_no_mencionado_literal_por_su_propio_nombre():
    interpretacion = interpretar_nota("VESTIDO", CONFIG, TIPOS_EJEMPLO)
    assert interpretacion["ADULTO"] == {"VESTIDO"}


def test_permite_kids_siempre_permitido_sin_mirar_la_nota():
    interpretacion = interpretar_nota("CONJUNTO", CONFIG, TIPOS_EJEMPLO)
    assert permite(interpretacion, "KIDS", "CUALQUIER COSA") is True
    assert permite(interpretacion, "SIN SEGMENTO", "CUALQUIER COSA") is True


def test_permite_respeta_segmento_restringido():
    interpretacion = interpretar_nota("CONJUNTO", CONFIG, TIPOS_EJEMPLO)
    assert permite(interpretacion, "ADULTO", "CONJUNTO") is True
    assert permite(interpretacion, "ADULTO", "PIJAMA") is False
    assert permite(interpretacion, "BEBE", "CONJUNTO") is False  # sin BEBITOS, BEBE restringido


def test_tipos_sin_palabra_clave_configurada():
    tipos = {"CAMISETA", "VESTIDO", "BOXER"}
    sin_cubrir = tipos_sin_palabra_clave_configurada(CONFIG, tipos)
    assert sin_cubrir == ["VESTIDO"]  # CAMISETA y BOXER sí están en grupos configurados
