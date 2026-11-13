"""
Configuración editable del módulo "Sábana disponible PT100": regla de destino por
clasificación, definición de los grupos ESTELARES/OUTLETS, y las reglas de negocio de
Sábanas Outlet que aquí se exponen como configuración en vez de quedar quemadas en el código
(mismos valores que Sábanas Outlet, otro origen — ver services/sabana_shared.py).
"""
import json
from pathlib import Path

RUTA_CONFIG = Path(__file__).resolve().parent.parent / "data" / "pt100_config.json"


def cargar_config() -> dict:
    with open(RUTA_CONFIG, encoding="utf-8") as f:
        return json.load(f)


def guardar_regla_destino(regla_destino: dict):
    """Fusiona `regla_destino` (clasificación -> destino) con la regla por defecto ya guardada.

    Se fusiona, no se reemplaza entera: la pantalla de Destino solo manda las clasificaciones
    presentes en el archivo de esa corrida, que es un subconjunto de todas las clasificaciones
    posibles. Reemplazar la tabla completa con ese subconjunto borraría en silencio el destino ya
    configurado para cualquier clasificación que no apareciera en ese archivo en particular.
    """
    config = cargar_config()
    config["regla_destino"] = {**config["regla_destino"], **regla_destino}
    _guardar_config(config)


def _guardar_config(config: dict):
    with open(RUTA_CONFIG, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
