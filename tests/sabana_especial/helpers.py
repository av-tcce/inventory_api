import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

RAIZ = Path(__file__).resolve().parents[2]


def cargar_config() -> dict:
    with open(RAIZ / "data" / "sabana_especial_config.json", encoding="utf-8") as f:
        return json.load(f)


def cargar_homologacion() -> dict:
    with open(RAIZ / "data" / "homologacion_genero.json", encoding="utf-8") as f:
        return json.load(f)
