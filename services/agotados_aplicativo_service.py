import pandas as pd
import pyodbc
import io
from config import settings

# Mismo universo de GRUPO ya usado en "Buscador de Agotados" (services/agotados_service.py) —
# no hay una consulta de valores distintos en vivo; se mantiene la misma lista conocida.
GRUPOS_DISPONIBLES = ['TEXTIL', 'NO TEXTIL', 'POP', 'BOLSA', 'BONOS', 'PROTECCIÓN']

COLUMNAS_SALIDA = ['PAIS', 'REFERENCIA', 'CODALMACEN', 'TOP_TIENDA', 'TOP_SEMANAL', 'CLASIFICACION_PROCESADA']


def get_agotados_aplicativo_data(fecha: str, grupos: list = None) -> pd.DataFrame:
    """
    Consulta tblAgotados para el módulo "Gestión de Agotados Aplicativo":
    PAIS, REFERENCIA, CODALMACEN, TOP_TIENDA, TOP_SEMANAL, CLASIFICACION_PROCESADA,
    sin duplicados por la combinación (CODALMACEN, REFERENCIA) — se conserva la primera
    fila de cada combinación.

    tblAgotados no trae PAIS ni una columna TOP_TIENDA propia, así que:
    - TOP_TIENDA sale de TOP_VENTA (confirmado con el usuario).
    - PAIS sale de un JOIN contra MAESTRA_ALMACENES por TIENDAS_II (el código de tienda
      CODALMACEN de tblAgotados no tiene el mismo formato que el de MAESTRA_ALMACENES,
      pero el nombre TIENDAS_II sí cruza en ambas tablas; confirmado con el usuario).
    El filtro de PAIS queda fijo en 'COLOMBIA' en el query (no es editable desde la UI).
    """
    conn = None
    try:
        conn = pyodbc.connect(settings.get_connection_string())

        query = """
            SELECT
                m.PAIS,
                a.REFERENCIA,
                a.CODALMACEN,
                a.TOP_VENTA AS TOP_TIENDA,
                a.Top_Semanal AS TOP_SEMANAL,
                a.CLASIFICACION_PROCESADA
            FROM tblAgotados a
            INNER JOIN MAESTRA_ALMACENES m ON a.TIENDAS_II = m.TIENDAS_II
            WHERE CAST(a.FECHA AS DATE) = ? AND m.PAIS = 'COLOMBIA'
        """
        params = [fecha]

        if grupos and len(grupos) > 0:
            placeholders = ', '.join('?' for _ in grupos)
            query += f" AND a.GRUPO IN ({placeholders})"
            params.extend(grupos)

        df = pd.read_sql(query, conn, params=params)
        if df.empty:
            return df

        for col in COLUMNAS_SALIDA:
            if col in df.columns:
                df[col] = df[col].fillna('').astype(str).str.strip()

        df = df.drop_duplicates(subset=['CODALMACEN', 'REFERENCIA'], keep='first').reset_index(drop=True)
        return df
    except Exception as e:
        print(f"Error obteniendo datos de Gestión de Agotados Aplicativo: {e}")
        raise e
    finally:
        if conn:
            conn.close()


def generate_agotados_aplicativo_excel(df: pd.DataFrame) -> io.BytesIO:
    """Genera en memoria el Excel de salida para descarga."""
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
        df.to_excel(writer, sheet_name='Agotados Aplicativo', index=False)
        worksheet = writer.sheets['Agotados Aplicativo']
        for i, col in enumerate(df.columns):
            if not df[col].empty:
                column_len = max(df[col].astype(str).str.len().max(), len(col)) + 2
                worksheet.set_column(i, i, min(column_len, 50))
            else:
                worksheet.set_column(i, i, len(col) + 2)
    output.seek(0)
    return output
