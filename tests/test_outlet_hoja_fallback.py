import io
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.outlet_service import load_tc_inventory_sheets


def _tc_content_con_hojas(nombre_cargue: str, nombre_requerido: str) -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        pd.DataFrame({"EQ_COD2": ["CO571"], "SABANA": [100]}).to_excel(
            writer, sheet_name=nombre_cargue, index=False, startrow=8
        )
        pd.DataFrame({
            "EQ_COD2": ["CO571"], "GENERO": ["MUJER"], "TIPO_DE_PRENDA": ["CAMISA"],
            "TALLA": ["M"], "Requerido": [10], "PRIORIDAD": [1],
        }).to_excel(writer, sheet_name=nombre_requerido, index=False, startrow=7)
    output.seek(0)
    return output.getvalue()


def test_usa_nombres_correctos_cuando_existen():
    tc_content = _tc_content_con_hojas("Cargue", "Requerido")
    cargue_df, requerido_df = load_tc_inventory_sheets(tc_content)
    assert "SABANA" in cargue_df.columns
    assert "Requerido" in requerido_df.columns


def test_usa_primera_y_segunda_hoja_si_ninguna_se_llama_como_se_espera():
    tc_content = _tc_content_con_hojas("Hoja1", "Hoja2")
    cargue_df, requerido_df = load_tc_inventory_sheets(tc_content)
    assert "SABANA" in cargue_df.columns
    assert "Requerido" in requerido_df.columns


def test_usa_la_otra_hoja_para_requerido_cuando_solo_cargue_tiene_nombre_correcto():
    tc_content = _tc_content_con_hojas("Cargue", "Hoja2")
    cargue_df, requerido_df = load_tc_inventory_sheets(tc_content)
    assert "SABANA" in cargue_df.columns
    assert "Requerido" in requerido_df.columns
