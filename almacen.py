"""Base de datos.

- En la nube: PostgreSQL (por ejemplo Supabase). Defina DATABASE_URL en los "secrets".
- En su computadora: si no hay DATABASE_URL, usa un archivo SQLite en datos/actas.db.
"""
import os
import time
import uuid
from functools import lru_cache
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

from cantones import provincia_de

RUTA_SQLITE = Path(__file__).parent / "datos" / "actas.db"

ESQUEMA = [
    """CREATE TABLE IF NOT EXISTS actas (
        id TEXT PRIMARY KEY, archivo TEXT, canton TEXT, provincia TEXT,
        sesion TEXT, fecha TEXT, n_acuerdos INTEGER, creado REAL)""",
    """CREATE TABLE IF NOT EXISTS acuerdos (
        id TEXT PRIMARY KEY, acta_id TEXT, canton TEXT, provincia TEXT, fecha TEXT,
        sesion TEXT, numero TEXT, titulo TEXT, texto TEXT, tema TEXT, subtema TEXT,
        votacion TEXT, firme INTEGER)""",
    "CREATE INDEX IF NOT EXISTS idx_acuerdos_canton ON acuerdos(canton)",
    "CREATE INDEX IF NOT EXISTS idx_acuerdos_acta ON acuerdos(acta_id)",
    "CREATE TABLE IF NOT EXISTS config (clave TEXT PRIMARY KEY, valor TEXT)",
]
# Columnas agregadas en versiones posteriores (se crean solas si faltan)
MIGRACIONES = ["ALTER TABLE acuerdos ADD COLUMN manual INTEGER DEFAULT 0"]


def _url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        RUTA_SQLITE.parent.mkdir(exist_ok=True)
        return f"sqlite:///{RUTA_SQLITE}"
    # Supabase entrega "postgresql://..." o "postgres://..."; usamos el controlador psycopg 3
    for pref in ("postgresql://", "postgres://"):
        if url.startswith(pref):
            return "postgresql+psycopg://" + url[len(pref):]
    return url


@lru_cache(maxsize=1)
def motor():
    eng = create_engine(_url(), pool_pre_ping=True)
    with eng.begin() as con:
        for sql in ESQUEMA:
            con.execute(text(sql))
    for sql in MIGRACIONES:  # si la columna ya existe, la base de datos da error y se ignora
        try:
            with eng.begin() as con:
                con.execute(text(sql))
        except Exception:
            pass
    return eng


def es_nube() -> bool:
    return not _url().startswith("sqlite")


def guardar_acta(archivo: str, resultado: dict) -> str:
    acta_id = uuid.uuid4().hex
    canton = resultado["canton"]
    prov = provincia_de(canton)
    with motor().begin() as con:
        con.execute(text("""INSERT INTO actas (id, archivo, canton, provincia, sesion, fecha, n_acuerdos, creado)
                            VALUES (:id, :archivo, :canton, :prov, :sesion, :fecha, :n, :creado)"""),
                    dict(id=acta_id, archivo=archivo, canton=canton, prov=prov, sesion=resultado["sesion"],
                         fecha=resultado["fecha"], n=len(resultado["acuerdos"]), creado=time.time()))
        filas = [dict(id=uuid.uuid4().hex, acta_id=acta_id, canton=canton, prov=prov, fecha=resultado["fecha"],
                      sesion=resultado["sesion"], numero=a["numero"], titulo=a["titulo"], texto=a["texto"],
                      tema=a["tema"], subtema=a["subtema"], votacion=a["votacion"], firme=int(a["firme"]))
                 for a in resultado["acuerdos"]]
        if filas:
            con.execute(text("""INSERT INTO acuerdos (id, acta_id, canton, provincia, fecha, sesion, numero,
                                titulo, texto, tema, subtema, votacion, firme)
                                VALUES (:id, :acta_id, :canton, :prov, :fecha, :sesion, :numero, :titulo,
                                :texto, :tema, :subtema, :votacion, :firme)"""), filas)
    return acta_id


def acuerdos_df() -> pd.DataFrame:
    with motor().connect() as con:
        df = pd.read_sql_query(text("SELECT * FROM acuerdos"), con)
    for col in ("fecha", "sesion", "numero", "titulo", "texto", "tema", "subtema", "votacion", "canton", "provincia"):
        df[col] = df[col].fillna("").astype(str)
    df["firme"] = df["firme"].fillna(0).astype(int).astype(bool)
    df["manual"] = df["manual"].fillna(0).astype(int).astype(bool) if "manual" in df else False
    return df


def actas_df() -> pd.DataFrame:
    with motor().connect() as con:
        return pd.read_sql_query(text("SELECT * FROM actas ORDER BY creado DESC"), con)


def cambiar_tema(acuerdo_id: str, tema: str, subtema: str) -> None:
    """Corrección hecha a mano por una persona: queda marcada como manual."""
    with motor().begin() as con:
        con.execute(text("UPDATE acuerdos SET tema=:t, subtema=:s, manual=1 WHERE id=:id"),
                    dict(t=tema, s=subtema, id=acuerdo_id))


def reclasificar(cambios: list[tuple[str, str, str]]) -> None:
    """Guarda temas asignados por la IA: lista de (id, tema, subtema)."""
    if not cambios:
        return
    with motor().begin() as con:
        con.execute(text("UPDATE acuerdos SET tema=:t, subtema=:s, manual=0 WHERE id=:id"),
                    [dict(id=i, t=t, s=s) for i, t, s in cambios])


def borrar_acta(acta_id: str) -> None:
    with motor().begin() as con:
        con.execute(text("DELETE FROM acuerdos WHERE acta_id=:id"), dict(id=acta_id))
        con.execute(text("DELETE FROM actas WHERE id=:id"), dict(id=acta_id))


def leer_config(clave: str):
    with motor().connect() as con:
        fila = con.execute(text("SELECT valor FROM config WHERE clave=:c"), dict(c=clave)).fetchone()
    return fila[0] if fila else None


def guardar_config(clave: str, valor: str) -> None:
    with motor().begin() as con:
        con.execute(text("DELETE FROM config WHERE clave=:c"), dict(c=clave))
        con.execute(text("INSERT INTO config (clave, valor) VALUES (:c, :v)"), dict(c=clave, v=valor))
