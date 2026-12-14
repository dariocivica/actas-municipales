"""Base de datos SQLite (un archivo: datos/actas.db)."""
import sqlite3
import time
import uuid
from pathlib import Path

import pandas as pd

from cantones import provincia_de

RUTA = Path(__file__).parent / "datos" / "actas.db"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS actas (
    id TEXT PRIMARY KEY, archivo TEXT, canton TEXT, provincia TEXT,
    sesion TEXT, fecha TEXT, n_acuerdos INTEGER, creado REAL
);
CREATE TABLE IF NOT EXISTS acuerdos (
    id TEXT PRIMARY KEY, acta_id TEXT REFERENCES actas(id) ON DELETE CASCADE,
    canton TEXT, provincia TEXT, fecha TEXT, sesion TEXT, numero TEXT,
    titulo TEXT, texto TEXT, tema TEXT, subtema TEXT, votacion TEXT, firme INTEGER
);
CREATE INDEX IF NOT EXISTS idx_acuerdos_canton ON acuerdos(canton);
CREATE INDEX IF NOT EXISTS idx_acuerdos_tema ON acuerdos(tema);
"""


def conectar() -> sqlite3.Connection:
    RUTA.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(RUTA)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(ESQUEMA)
    return con


def guardar_acta(archivo: str, resultado: dict) -> str:
    acta_id = uuid.uuid4().hex
    canton = resultado["canton"]
    prov = provincia_de(canton)
    with conectar() as con:
        con.execute(
            "INSERT INTO actas VALUES (?,?,?,?,?,?,?,?)",
            (acta_id, archivo, canton, prov, resultado["sesion"], resultado["fecha"],
             len(resultado["acuerdos"]), time.time()),
        )
        con.executemany(
            "INSERT INTO acuerdos VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(uuid.uuid4().hex, acta_id, canton, prov, resultado["fecha"], resultado["sesion"],
              a["numero"], a["titulo"], a["texto"], a["tema"], a["subtema"], a["votacion"],
              int(a["firme"])) for a in resultado["acuerdos"]],
        )
    return acta_id


def acuerdos_df() -> pd.DataFrame:
    with conectar() as con:
        df = pd.read_sql_query("SELECT * FROM acuerdos", con)
    df["firme"] = df["firme"].astype(bool)
    return df


def actas_df() -> pd.DataFrame:
    with conectar() as con:
        return pd.read_sql_query("SELECT * FROM actas ORDER BY creado DESC", con)


def cambiar_tema(acuerdo_id: str, tema: str, subtema: str) -> None:
    with conectar() as con:
        con.execute("UPDATE acuerdos SET tema=?, subtema=? WHERE id=?", (tema, subtema, acuerdo_id))


def borrar_acta(acta_id: str) -> None:
    with conectar() as con:
        con.execute("DELETE FROM acuerdos WHERE acta_id=?", (acta_id,))
        con.execute("DELETE FROM actas WHERE id=?", (acta_id,))
