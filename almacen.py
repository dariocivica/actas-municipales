"""Base de datos.

- En la nube: PostgreSQL (por ejemplo Supabase). Defina DATABASE_URL en los "secrets".
- En su computadora: si no hay DATABASE_URL, usa un archivo SQLite en datos/actas.db.
"""
import os
import re
import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path

import memoria  # noqa: F401  (ajustes de memoria antes de crear tablas)
import pandas as pd
from sqlalchemy import create_engine, event, text

from cantones import provincia_de

RUTA_SQLITE = Path(__file__).parent / "datos" / "actas.db"

ESQUEMA = [
    # Cada revisión de una persona sobre un tema puesto por la IA: si lo confirmó o lo corrigió (para aprender)
    """CREATE TABLE IF NOT EXISTS correcciones (
        id TEXT PRIMARY KEY, acuerdo_id TEXT, titulo TEXT, tema_ia TEXT, subtema_ia TEXT,
        tema TEXT, subtema TEXT, quien TEXT, creado REAL)""",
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
    """CREATE TABLE IF NOT EXISTS usuarios (
        usuario TEXT PRIMARY KEY, nombre TEXT, rol TEXT, hash TEXT, sal TEXT,
        activo INTEGER DEFAULT 1, creado REAL, ultimo_ingreso REAL)""",
    """CREATE TABLE IF NOT EXISTS bitacora (
        id TEXT PRIMARY KEY, momento REAL, usuario TEXT, accion TEXT, detalle TEXT)""",
    # Visitas y uso público (sin datos personales: no se guarda IP ni nombre)
    """CREATE TABLE IF NOT EXISTS eventos (
        id TEXT PRIMARY KEY, momento REAL, tipo TEXT, detalle TEXT, dispositivo TEXT, sesion TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_eventos_momento ON eventos(momento)",
    # Asistencia de regidurías, sindicaturas y alcaldía en cada sesión
    """CREATE TABLE IF NOT EXISTS asistencia (
        id TEXT PRIMARY KEY, acta_id TEXT, canton TEXT, fecha TEXT, sesion TEXT, nombre TEXT,
        cargo TEXT, nota TEXT, estado TEXT, sustituye_a TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_asistencia_acta ON asistencia(acta_id)",
    # Cola de lectura: solo el TEXTO de actas que esperan a que se renueve la cuota de la IA (nunca el PDF)
    """CREATE TABLE IF NOT EXISTS cola (
        id TEXT PRIMARY KEY, archivo TEXT, canton_dado TEXT, texto TEXT, huella TEXT, subido_por TEXT,
        publicar INTEGER DEFAULT 0, creado REAL, intentos INTEGER DEFAULT 0, error TEXT)""",
    # Escaneos y enlaces que todavía no tienen su texto: se guardan un momento y se borran al sacar el texto
    """CREATE TABLE IF NOT EXISTS temporales (
        id TEXT PRIMARY KEY, nombre TEXT, datos BYTEA_O_BLOB, tamano INTEGER DEFAULT 0, canton_dado TEXT,
        subido_por TEXT, publicar INTEGER DEFAULT 0, url TEXT, tipo TEXT, huella TEXT, creado REAL)""",
]
# Columnas agregadas en versiones posteriores (se crean solas si faltan)
MIGRACIONES = ["ALTER TABLE acuerdos ADD COLUMN manual INTEGER DEFAULT 0",
               "ALTER TABLE actas ADD COLUMN subido_por TEXT",
               # Revisión antes de publicar: las actas que ya existían quedan publicadas
               "ALTER TABLE actas ADD COLUMN estado TEXT DEFAULT 'publicada'",
               "ALTER TABLE actas ADD COLUMN huella TEXT",
               "ALTER TABLE actas ADD COLUMN revisado_por TEXT",
               "ALTER TABLE actas ADD COLUMN revisado_en REAL",
               # Enlace al acta original publicada en línea (no se guarda el archivo, solo su dirección)
               "ALTER TABLE actas ADD COLUMN url TEXT",
               # Seguridad de la IA al clasificar: "alta" o "baja" (en Revisión solo se muestran los dudosos)
               "ALTER TABLE acuerdos ADD COLUMN confianza TEXT",
               "ALTER TABLE cola ADD COLUMN url TEXT",
               # Actas seguras apartadas al azar para revisarlas completas (control de la publicación automática)
               "ALTER TABLE actas ADD COLUMN muestra INTEGER"]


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
    binario = "BYTEA" if eng.dialect.name == "postgresql" else "BLOB"
    with eng.begin() as con:
        for sql in ESQUEMA:
            con.execute(text(sql.replace("BYTEA_O_BLOB", binario)))
    for sql in MIGRACIONES:  # si la columna ya existe, la base de datos da error y se ignora
        try:
            with eng.begin() as con:
                con.execute(text(sql))
        except Exception:
            pass

    @event.listens_for(eng, "after_cursor_execute")
    def _al_escribir(conn, cursor, statement, *args):
        m = _ESCRITURA.match(statement or "")
        if m:
            t = m.group(1).lower()
            _VERSION[t] = _VERSION.get(t, 0) + 1
            if threading.current_thread().name.startswith("ScriptRunner"):  # lo hizo una persona en la página
                _VERSION_PERSONA[t] = _VERSION_PERSONA.get(t, 0) + 1
    return eng


# ------------------------------------------------------------------ Memoria de las tablas grandes
# Antes, cada clic descargaba TODOS los acuerdos, actas y asistencias desde la base de datos. Ahora se guardan
# en memoria y solo se vuelven a descargar cuando algo cambia en esa tabla (o, por seguridad, cada 10 minutos).
_ESCRITURA = re.compile(r"\s*(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+(acuerdos|actas|asistencia|usuarios)\b", re.I)
_VERSION: dict = {}          # todos los cambios
_VERSION_PERSONA: dict = {}  # solo los que hace una persona desde la página (aprobar, corregir, borrar…)
_MEMORIA: dict = {}
_DERIVADOS: dict = {}
_CARGAS = [0]
_FALLOS_PARCHE: list = []
_CANDADO = threading.Lock()
VIGENCIA = 600
# Lo que cambia en segundo plano (la IA leyendo actas o calculando la seguridad) se refleja como mucho cada
# 2 minutos: antes, cada acta o grupo de acuerdos guardado obligaba a descargar todo de nuevo en el siguiente clic.
ESPERA_SEGUNDO_PLANO = 120


def _en_memoria(tabla: str, cargar, fresco: bool = False):
    motor()  # asegura que el detector de cambios esté activo
    ver, ver_p, ahora = _VERSION.get(tabla, 0), _VERSION_PERSONA.get(tabla, 0), time.time()
    with _CANDADO:
        g = _MEMORIA.get(tabla)
        if not fresco and g and g[1] == ver_p and ahora - g[2] < VIGENCIA and (g[0] == ver or ahora - g[2] < ESPERA_SEGUNDO_PLANO):
            return g[3].copy()
    df = cargar()
    with _CANDADO:
        _CARGAS[0] += 1
        _MEMORIA[tabla] = (ver, ver_p, time.time(), df, _CARGAS[0])
    return df.copy()


def derivado(nombre: str, tablas: tuple, calcular):
    """Guarda en memoria un cálculo hecho sobre las tablas grandes, hasta que alguna de ellas se vuelva a cargar."""
    with _CANDADO:
        clave = tuple(_MEMORIA[t][4] if t in _MEMORIA else None for t in tablas)
        g = _DERIVADOS.get(nombre)
        if g and g[0] == clave and None not in clave:
            return tuple(x.copy() for x in g[1])
    res = calcular()
    with _CANDADO:
        _DERIVADOS[nombre] = (clave, res)
    return tuple(x.copy() for x in res)


def _versiones(*tablas) -> dict:
    return {t: _VERSION.get(t, 0) for t in tablas}


def _parchar(tabla: str, antes: dict, cambiar) -> None:
    """Después de un cambio hecho por una persona, se corrige la copia en memoria en vez de descargar todo otra vez.
    «antes»: versiones de las tablas justo antes de escribir; «cambiar(df)» devuelve la tabla corregida."""
    with _CANDADO:
        g = _MEMORIA.get(tabla)
        if not g:
            return
        propios = _VERSION.get(tabla, 0) - antes.get(tabla, 0)
        try:
            df = cambiar(g[3].copy())
        except Exception:
            _MEMORIA.pop(tabla, None)  # si algo falla, se descarga de nuevo la próxima vez
            _FALLOS_PARCHE.append(tabla)
            return
        _CARGAS[0] += 1
        # si había cambios del segundo plano pendientes, se siguen notando (no se marcan como vistos)
        _MEMORIA[tabla] = (g[0] + propios, _VERSION_PERSONA.get(tabla, 0), g[2], df, _CARGAS[0])


# Bitácora y datos de aprendizaje: se anotan en segundo plano para no hacer esperar a la persona
from concurrent.futures import ThreadPoolExecutor as _Ejecutor
_FONDO = _Ejecutor(max_workers=1, thread_name_prefix="anotador")


def en_segundo_plano(funcion, *args, **kwargs) -> None:
    def correr():
        try:
            funcion(*args, **kwargs)
        except Exception:
            pass
    _FONDO.submit(correr)


def olvidar_memoria() -> None:
    with _CANDADO:
        _MEMORIA.clear()
        _DERIVADOS.clear()


def es_nube() -> bool:
    return not _url().startswith("sqlite")


def guardar_acta(archivo: str, resultado: dict, subido_por: str = "", huella: str = "",
                 estado: str = "borrador", url: str = "") -> str:
    """Guarda el acta y sus acuerdos. Por defecto queda como borrador hasta que un Administrador la apruebe.
    El archivo original NO se guarda: solo el texto de los acuerdos y una huella digital para detectar repetidas."""
    acta_id = uuid.uuid4().hex
    canton = resultado["canton"]
    prov = provincia_de(canton)
    with motor().begin() as con:
        con.execute(text("""INSERT INTO actas (id, archivo, canton, provincia, sesion, fecha, n_acuerdos, creado,
                            subido_por, estado, huella, url)
                            VALUES (:id, :archivo, :canton, :prov, :sesion, :fecha, :n, :creado, :por, :est, :hue,
                            :url)"""),
                    dict(id=acta_id, archivo=archivo, canton=canton, prov=prov, sesion=resultado["sesion"],
                         fecha=resultado["fecha"], n=len(resultado["acuerdos"]), creado=time.time(),
                         por=subido_por, est=estado, hue=huella, url=url or ""))
        filas = [dict(id=uuid.uuid4().hex, acta_id=acta_id, canton=canton, prov=prov, fecha=resultado["fecha"],
                      sesion=resultado["sesion"], numero=a["numero"], titulo=a["titulo"], texto=a["texto"],
                      tema=a["tema"], subtema=a["subtema"], votacion=a["votacion"], firme=int(a["firme"]),
                      confianza=a.get("confianza") or "")
                 for a in resultado["acuerdos"]]
        if filas:
            con.execute(text("""INSERT INTO acuerdos (id, acta_id, canton, provincia, fecha, sesion, numero,
                                titulo, texto, tema, subtema, votacion, firme, confianza)
                                VALUES (:id, :acta_id, :canton, :prov, :fecha, :sesion, :numero, :titulo,
                                :texto, :tema, :subtema, :votacion, :firme, :confianza)"""), filas)
    if resultado.get("asistencia"):
        guardar_asistencia(acta_id, resultado["asistencia"], dict(canton=canton, fecha=resultado["fecha"],
                                                                 sesion=resultado["sesion"]))
    return acta_id


def guardar_asistencia(acta_id: str, personas: list[dict], acta: dict | None = None) -> int:
    """Reemplaza la asistencia de un acta. «acta» trae canton, fecha y sesion (si no, se leen de la tabla)."""
    with motor().begin() as con:
        if acta is None:
            f = con.execute(text("SELECT canton, fecha, sesion FROM actas WHERE id=:id"), dict(id=acta_id)).fetchone()
            acta = dict(zip(["canton", "fecha", "sesion"], f)) if f else dict(canton="", fecha="", sesion="")
        con.execute(text("DELETE FROM asistencia WHERE acta_id=:id"), dict(id=acta_id))
        filas = [dict(id=uuid.uuid4().hex, acta_id=acta_id, canton=acta["canton"], fecha=acta["fecha"] or "",
                      sesion=acta["sesion"] or "", nombre=p["nombre"], cargo=p["cargo"], nota=p.get("nota", ""),
                      estado=p["estado"], sustituye_a=p.get("sustituye_a", ""))
                 for p in personas if str(p.get("nombre") or "").strip()]
        if filas:
            con.execute(text("""INSERT INTO asistencia (id, acta_id, canton, fecha, sesion, nombre, cargo, nota,
                                estado, sustituye_a) VALUES (:id, :acta_id, :canton, :fecha, :sesion, :nombre,
                                :cargo, :nota, :estado, :sustituye_a)"""), filas)
    return len(filas)


def asistencia_df(fresco: bool = False) -> pd.DataFrame:
    return _en_memoria("asistencia", _asistencia_df, fresco)


def _asistencia_df() -> pd.DataFrame:
    with motor().connect() as con:
        d = pd.read_sql_query(text("SELECT * FROM asistencia"), con)
    for col in ("canton", "fecha", "sesion", "nombre", "cargo", "nota", "estado", "sustituye_a"):
        d[col] = d[col].fillna("").astype(str)
    return d


def acuerdos_df(fresco: bool = False) -> pd.DataFrame:
    return _en_memoria("acuerdos", _acuerdos_df, fresco)


def _acuerdos_df() -> pd.DataFrame:
    with motor().connect() as con:
        df = pd.read_sql_query(text("SELECT * FROM acuerdos"), con)
    for col in ("fecha", "sesion", "numero", "titulo", "texto", "tema", "subtema", "votacion", "canton", "provincia"):
        df[col] = df[col].fillna("").astype(str)
    df["firme"] = df["firme"].fillna(0).astype(int).astype(bool)
    df["manual"] = df["manual"].fillna(0).astype(int).astype(bool) if "manual" in df else False
    df["confianza"] = df["confianza"].fillna("").astype(str) if "confianza" in df else ""
    return df


def actas_df(fresco: bool = False) -> pd.DataFrame:
    return _en_memoria("actas", _actas_df, fresco)


def _actas_df() -> pd.DataFrame:
    with motor().connect() as con:
        d = pd.read_sql_query(text("SELECT * FROM actas ORDER BY creado DESC"), con)
    for col in ("estado", "huella", "subido_por", "revisado_por"):
        if col not in d:
            d[col] = None
    d["estado"] = d["estado"].fillna("publicada")
    d["muestra"] = d["muestra"].fillna(0).astype(int) if "muestra" in d else 0
    return d


def acta_por_huella(huella: str):
    """Si ya existe un acta con exactamente el mismo archivo, devuelve sus datos."""
    if not huella:
        return None
    with motor().connect() as con:
        fila = con.execute(text("SELECT archivo, canton, creado, subido_por, estado, id FROM actas WHERE huella=:h"),
                           dict(h=huella)).fetchone()
    return dict(zip(["archivo", "canton", "creado", "subido_por", "estado", "id"], fila)) if fila else None


def ejemplos_manuales(maximo: int = 30) -> list[tuple[str, str, str]]:
    """Acuerdos que el equipo clasificó a mano (los más recientes, variando de tema): [(título, tema, subtema)]."""
    with motor().connect() as con:
        filas = con.execute(text("SELECT titulo, tema, subtema FROM acuerdos WHERE manual=1 AND tema <> 'Sin clasificar' "
                                 "AND titulo <> '' ORDER BY fecha DESC LIMIT 600")).fetchall()
    por_tema, vistos = {}, set()
    for t, tema, sub in filas:
        clave = (t or "").strip().lower()
        if clave in vistos:
            continue
        vistos.add(clave)
        por_tema.setdefault((tema, sub or ""), []).append((t.strip(), tema, sub or ""))
    salida = []
    while len(salida) < maximo and any(por_tema.values()):  # uno de cada subtema por vuelta, para variar
        for k in list(por_tema):
            if por_tema[k]:
                salida.append(por_tema[k].pop(0))
                if len(salida) >= maximo:
                    break
    return salida


def acta_por_url(url: str):
    """Si ya existe un acta cargada desde ese mismo enlace, devuelve sus datos."""
    if not url:
        return None
    with motor().connect() as con:
        fila = con.execute(text("SELECT archivo, canton, creado, subido_por, estado, id FROM actas WHERE url=:u"),
                           dict(u=url)).fetchone()
    return dict(zip(["archivo", "canton", "creado", "subido_por", "estado", "id"], fila)) if fila else None


def aprobar_acta(acta_id: str, usuario: str) -> None:
    antes, ahora = _versiones("actas"), time.time()
    with motor().begin() as con:
        con.execute(text("UPDATE actas SET estado='publicada', revisado_por=:u, revisado_en=:t WHERE id=:id"),
                    dict(u=usuario, t=ahora, id=acta_id))

    def cambiar(d):
        m = d.id == acta_id
        d.loc[m, "estado"] = "publicada"
        if "revisado_por" in d:
            d.loc[m, "revisado_por"] = usuario
        return d
    _parchar("actas", antes, cambiar)


def borrar_acuerdos(ids: list[str], acta_id: str) -> None:
    """Quita acuerdos mal detectados y actualiza el conteo del acta."""
    if not ids:
        return
    antes = _versiones("acuerdos", "actas")
    with motor().begin() as con:
        con.execute(text("DELETE FROM acuerdos WHERE id=:id"), [dict(id=i) for i in ids])
        n = con.execute(text("SELECT COUNT(*) FROM acuerdos WHERE acta_id=:a"), dict(a=acta_id)).scalar()
        con.execute(text("UPDATE actas SET n_acuerdos=:n WHERE id=:a"), dict(n=n, a=acta_id))
    _parchar("acuerdos", antes, lambda d: d[~d.id.isin(ids)])

    def contar(d):
        d.loc[d.id == acta_id, "n_acuerdos"] = n
        return d
    _parchar("actas", antes, contar)


def cambiar_sesion(acta_id: str, sesion: str, fecha: str | None = None) -> None:
    """Corrige el tipo y número de sesión (y la fecha, si se da) de un acta y de todo lo que depende de ella."""
    with motor().begin() as con:
        for tabla, col in (("actas", "id"), ("acuerdos", "acta_id"), ("asistencia", "acta_id")):
            con.execute(text(f"UPDATE {tabla} SET sesion=:s WHERE {col}=:id"), dict(s=sesion, id=acta_id))
            if fecha is not None:
                con.execute(text(f"UPDATE {tabla} SET fecha=:f WHERE {col}=:id"), dict(f=fecha, id=acta_id))


def cambiar_titulo(acuerdo_id: str, titulo: str) -> None:
    antes = _versiones("acuerdos")
    with motor().begin() as con:
        con.execute(text("UPDATE acuerdos SET titulo=:t WHERE id=:id"), dict(t=titulo, id=acuerdo_id))

    def cambiar(d):
        d.loc[d.id == acuerdo_id, "titulo"] = titulo
        return d
    _parchar("acuerdos", antes, cambiar)


def espacio_usado():
    """Tamaño aproximado de la base de datos en bytes (None si no se puede saber)."""
    try:
        if es_nube():
            with motor().connect() as con:
                return int(con.execute(text("SELECT pg_database_size(current_database())")).scalar())
        return RUTA_SQLITE.stat().st_size
    except Exception:
        return None


def espacio_por_tabla() -> dict:
    """Bytes que ocupa cada tabla de la plataforma (con sus índices). Vacío si no se puede saber."""
    try:
        if es_nube():
            with motor().connect() as con:
                filas = con.execute(text("SELECT relname, pg_total_relation_size(relid) FROM pg_catalog.pg_statio_user_tables "
                                         "WHERE schemaname = 'public'")).fetchall()
            return {r[0]: int(r[1]) for r in filas}
        with motor().connect() as con:
            filas = con.execute(text("SELECT name, SUM(pgsize) FROM dbstat GROUP BY name")).fetchall()
        return {r[0]: int(r[1]) for r in filas if not str(r[0]).startswith("sqlite_")}
    except Exception:
        return {}


def borrar_eventos_antiguos(dias: int = 365) -> int:
    """Borra visitas registradas hace más de «dias» días. Devuelve cuántas borró."""
    with motor().begin() as con:
        r = con.execute(text("DELETE FROM eventos WHERE momento < :t"), dict(t=time.time() - dias * 86400))
        return r.rowcount or 0


def guardar_confianza(valores: dict) -> None:
    """valores: {id_acuerdo: 'alta' | 'baja'}"""
    if not valores:
        return
    antes = _versiones("acuerdos")
    with motor().begin() as con:
        con.execute(text("UPDATE acuerdos SET confianza=:c WHERE id=:i"),
                    [dict(i=i, c=c) for i, c in valores.items()])

    def cambiar(d):
        m = d.id.isin(valores.keys())
        d.loc[m, "confianza"] = d.loc[m, "id"].map(valores)
        return d
    _parchar("acuerdos", antes, cambiar)


def marcar_muestra(acta_id: str, valor: int = 1) -> None:
    antes = _versiones("actas")
    with motor().begin() as con:
        con.execute(text("UPDATE actas SET muestra=:m WHERE id=:id"), dict(m=valor, id=acta_id))

    def cambiar(d):
        d.loc[d.id == acta_id, "muestra"] = valor
        return d
    _parchar("actas", antes, cambiar)


def _anotar_revision(con, acuerdo_id: str, tema: str | None, subtema: str | None, quien: str) -> None:
    """Guarda qué había puesto la IA y qué dejó la persona (solo si el tema todavía era el de la IA)."""
    fila = con.execute(text("SELECT titulo, tema, subtema, manual FROM acuerdos WHERE id=:id"),
                       dict(id=acuerdo_id)).fetchone()
    if not fila or int(fila[3] or 0) == 1:
        return
    con.execute(text("INSERT INTO correcciones (id, acuerdo_id, titulo, tema_ia, subtema_ia, tema, subtema, quien, "
                     "creado) VALUES (:i, :a, :ti, :t1, :s1, :t2, :s2, :q, :c)"),
                dict(i=uuid.uuid4().hex, a=acuerdo_id, ti=fila[0] or "", t1=fila[1] or "", s1=fila[2] or "",
                     t2=fila[1] if tema is None else tema, s2=fila[2] if subtema is None else subtema,
                     q=quien, c=time.time()))


def _revision_desde_memoria(acuerdo_id: str):
    """(titulo, tema, subtema, manual) del acuerdo según la copia en memoria, si la hay."""
    with _CANDADO:
        g = _MEMORIA.get("acuerdos")
        if not g:
            return None
        f = g[3][g[3].id == acuerdo_id]
    if f.empty:
        return None
    x = f.iloc[0]
    return (x.titulo, x.tema, x.subtema, int(x.get("manual", 0) or 0))


def _insertar_revision(filas: list[dict]) -> None:
    if not filas:
        return
    with motor().begin() as con:
        con.execute(text("INSERT INTO correcciones (id, acuerdo_id, titulo, tema_ia, subtema_ia, tema, subtema, quien, "
                         "creado) VALUES (:i, :a, :ti, :t1, :s1, :t2, :s2, :q, :c)"), filas)


def _fila_revision(acuerdo_id, previo, tema, subtema, quien) -> dict | None:
    if not previo or int(previo[3] or 0) == 1:
        return None
    return dict(i=uuid.uuid4().hex, a=acuerdo_id, ti=previo[0] or "", t1=previo[1] or "", s1=previo[2] or "",
                t2=previo[1] if tema is None else tema, s2=previo[2] if subtema is None else subtema,
                q=quien, c=time.time())


def _marcar_manual(antes: dict, ids: list, tema=None, subtema=None) -> None:
    def cambiar(d):
        m = d.id.isin(ids)
        if tema is not None:
            d.loc[m, "tema"] = tema
            d.loc[m, "subtema"] = subtema
        d.loc[m, "manual"] = True if d["manual"].dtype == bool else 1
        d.loc[m, "confianza"] = "alta"
        return d
    _parchar("acuerdos", antes, cambiar)


def confirmar_acuerdo(acuerdo_id: str, quien: str = "") -> None:
    """Una persona confirmó que el tema que puso la IA está bien."""
    previo, antes = _revision_desde_memoria(acuerdo_id), _versiones("acuerdos")
    with motor().begin() as con:
        if previo is None:
            _anotar_revision(con, acuerdo_id, None, None, quien)
        con.execute(text("UPDATE acuerdos SET confianza='alta', manual=1 WHERE id=:id"), dict(id=acuerdo_id))
    fila = _fila_revision(acuerdo_id, previo, None, None, quien)
    if fila:
        en_segundo_plano(_insertar_revision, [fila])
    _marcar_manual(antes, [acuerdo_id])


def confirmar_acuerdos(ids: list[str], quien: str = "") -> None:
    """Acuerdos que una persona vio y aprobó sin cambiar (cuentan como aciertos de la IA). Se anota en segundo plano."""
    if not ids:
        return
    filas = [f for f in (_fila_revision(i, _revision_desde_memoria(i), None, None, quien) for i in ids) if f]
    en_segundo_plano(_insertar_revision, filas)


def cambiar_tema(acuerdo_id: str, tema: str, subtema: str, quien: str = "") -> None:
    """Corrección hecha a mano por una persona: queda marcada como manual."""
    previo, antes = _revision_desde_memoria(acuerdo_id), _versiones("acuerdos")
    with motor().begin() as con:
        if previo is None:
            _anotar_revision(con, acuerdo_id, tema, subtema, quien)
        con.execute(text("UPDATE acuerdos SET tema=:t, subtema=:s, manual=1, confianza='alta' WHERE id=:id"),
                    dict(t=tema, s=subtema, id=acuerdo_id))
    fila = _fila_revision(acuerdo_id, previo, tema, subtema, quien)
    if fila:
        en_segundo_plano(_insertar_revision, [fila])
    _marcar_manual(antes, [acuerdo_id], tema, subtema)


def hay_confianza_pendiente() -> bool:
    """¿Hay acuerdos de actas pendientes sin la seguridad de la IA? (consulta liviana)"""
    with motor().connect() as con:
        return con.execute(text("SELECT 1 FROM acuerdos a JOIN actas t ON t.id = a.acta_id WHERE t.estado = 'borrador' "
                                "AND COALESCE(a.confianza, '') = '' AND COALESCE(a.manual, 0) = 0 LIMIT 1")
                           ).fetchone() is not None


def correcciones_df() -> pd.DataFrame:
    with motor().connect() as con:
        d = pd.read_sql_query(text("SELECT * FROM correcciones"), con)
    for col in ("titulo", "tema_ia", "subtema_ia", "tema", "subtema"):
        d[col] = d[col].fillna("").astype(str)
    return d


def pool_ejemplos(maximo: int = 1500) -> list[tuple[str, str, str]]:
    """Todos los acuerdos clasificados o confirmados por el equipo, sin repetir títulos: [(título, tema, subtema)]."""
    with motor().connect() as con:
        filas = con.execute(text("SELECT titulo, tema, subtema FROM acuerdos WHERE manual=1 AND tema <> 'Sin clasificar' "
                                 "AND titulo <> '' ORDER BY fecha DESC LIMIT :m"), dict(m=maximo * 2)).fetchall()
    vistos, salida = set(), []
    for t, tema, sub in filas:
        clave = (t or "").strip().lower()
        if clave and clave not in vistos:
            vistos.add(clave)
            salida.append((t.strip(), tema, sub or ""))
    return salida[:maximo]


def reclasificar(cambios: list[tuple[str, str, str]]) -> None:
    """Guarda temas asignados por la IA: lista de (id, tema, subtema)."""
    if not cambios:
        return
    with motor().begin() as con:
        con.execute(text("UPDATE acuerdos SET tema=:t, subtema=:s, manual=0 WHERE id=:id"),
                    [dict(id=i, t=t, s=s) for i, t, s in cambios])


def borrar_acta(acta_id: str) -> None:
    antes = _versiones("acuerdos", "asistencia", "actas")
    with motor().begin() as con:
        con.execute(text("DELETE FROM acuerdos WHERE acta_id=:id"), dict(id=acta_id))
        con.execute(text("DELETE FROM asistencia WHERE acta_id=:id"), dict(id=acta_id))
        con.execute(text("DELETE FROM actas WHERE id=:id"), dict(id=acta_id))
    _parchar("acuerdos", antes, lambda d: d[d.acta_id != acta_id])
    _parchar("asistencia", antes, lambda d: d[d.acta_id != acta_id])
    _parchar("actas", antes, lambda d: d[d.id != acta_id])


_CONFIG = {"t": 0.0, "datos": {}}


def leer_config(clave: str):
    """La configuración completa se lee de una vez y se guarda en memoria 1 minuto (antes: una consulta por dato)."""
    with _CANDADO:
        if time.time() - _CONFIG["t"] < 60:
            return _CONFIG["datos"].get(clave)
    with motor().connect() as con:
        filas = con.execute(text("SELECT clave, valor FROM config")).fetchall()
    with _CANDADO:
        _CONFIG["datos"] = {c: v for c, v in filas}
        _CONFIG["t"] = time.time()
        return _CONFIG["datos"].get(clave)


def guardar_config(clave: str, valor: str) -> None:
    with motor().begin() as con:
        con.execute(text("DELETE FROM config WHERE clave=:c"), dict(c=clave))
        con.execute(text("INSERT INTO config (clave, valor) VALUES (:c, :v)"), dict(c=clave, v=valor))
    with _CANDADO:
        _CONFIG["datos"][clave] = valor


# ---------- Usuarios y bitácora ----------
import hashlib
import hmac
import secrets as _secrets

ROLES = {"admin": "Administrador", "editor": "Editor"}


def _hash(clave: str, sal: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), bytes.fromhex(sal), 200_000).hex()


def usuarios_df() -> pd.DataFrame:
    return _en_memoria("usuarios", _usuarios_df)


def _usuarios_df() -> pd.DataFrame:
    with motor().connect() as con:
        return pd.read_sql_query(text("SELECT usuario, nombre, rol, activo, creado, ultimo_ingreso FROM usuarios "
                                      "ORDER BY usuario"), con)


def crear_usuario(usuario: str, nombre: str, rol: str, clave: str) -> None:
    usuario = usuario.strip().lower()
    if not usuario or len(clave) < 8 or rol not in ROLES:
        raise ValueError("Usuario vacío, rol inválido o contraseña de menos de 8 caracteres.")
    sal = _secrets.token_hex(16)
    with motor().begin() as con:
        if con.execute(text("SELECT 1 FROM usuarios WHERE usuario=:u"), dict(u=usuario)).fetchone():
            raise ValueError(f"El usuario «{usuario}» ya existe.")
        con.execute(text("""INSERT INTO usuarios (usuario, nombre, rol, hash, sal, activo, creado)
                            VALUES (:u, :n, :r, :h, :s, 1, :c)"""),
                    dict(u=usuario, n=nombre.strip(), r=rol, h=_hash(clave, sal), s=sal, c=time.time()))


def verificar(usuario: str, clave: str):
    """Devuelve {'usuario','nombre','rol'} si la contraseña es correcta y el usuario está activo."""
    usuario = usuario.strip().lower()
    with motor().connect() as con:
        fila = con.execute(text("SELECT usuario, nombre, rol, hash, sal, activo FROM usuarios WHERE usuario=:u"),
                           dict(u=usuario)).fetchone()
    if not fila or not fila[5]:
        return None
    if not hmac.compare_digest(_hash(clave, fila[4]), fila[3]):
        return None
    with motor().begin() as con:
        con.execute(text("UPDATE usuarios SET ultimo_ingreso=:t WHERE usuario=:u"), dict(t=time.time(), u=usuario))
    return {"usuario": fila[0], "nombre": fila[1] or fila[0], "rol": fila[2]}


def encolar(archivo: str, texto: str, canton_dado: str, huella: str, subido_por: str, publicar: bool,
            url: str = "") -> None:
    with motor().begin() as con:
        con.execute(text("DELETE FROM cola WHERE huella=:h"), dict(h=huella))
        con.execute(text("""INSERT INTO cola (id, archivo, canton_dado, texto, huella, subido_por, publicar, creado,
                            intentos, error, url) VALUES (:i, :a, :c, :t, :h, :s, :p, :cr, 0, '', :u)"""),
                    dict(i=uuid.uuid4().hex, a=archivo, c=canton_dado, t=texto, h=huella, s=subido_por,
                         p=int(publicar), cr=time.time(), u=url or ""))


LIMITE_TEMPORALES = 150 * 1024 * 1024  # no más de 150 MB de escaneos esperando a la vez


def guardar_temporal(nombre: str, datos: bytes | None, canton_dado: str, subido_por: str, publicar: bool,
                     url: str, tipo: str, huella: str) -> None:
    with motor().begin() as con:
        con.execute(text("""INSERT INTO temporales (id, nombre, datos, tamano, canton_dado, subido_por, publicar, url,
                            tipo, huella, creado) VALUES (:i, :n, :d, :t, :c, :s, :p, :u, :ti, :h, :cr)"""),
                    dict(i=uuid.uuid4().hex, n=nombre, d=datos, t=len(datos or b""), c=canton_dado, s=subido_por,
                         p=int(publicar), u=url or "", ti=tipo, h=huella or "", cr=time.time()))


def temporales_df() -> pd.DataFrame:
    with motor().connect() as con:
        return pd.read_sql_query(text("SELECT id, nombre, tamano, canton_dado, subido_por, publicar, url, tipo, huella, "
                                      "creado FROM temporales ORDER BY creado"), con)


def temporal(tid: str):
    with motor().connect() as con:
        f = con.execute(text("SELECT nombre, datos, canton_dado, subido_por, publicar, url, tipo, huella "
                             "FROM temporales WHERE id=:i"), dict(i=tid)).fetchone()
    if not f:
        return None
    d = dict(zip(["nombre", "datos", "canton_dado", "subido_por", "publicar", "url", "tipo", "huella"], f))
    d["datos"] = bytes(d["datos"]) if d["datos"] is not None else None
    return d


def quitar_temporal(tid: str) -> None:
    with motor().begin() as con:
        con.execute(text("DELETE FROM temporales WHERE id=:i"), dict(i=tid))


def espacio_temporales() -> int:
    with motor().connect() as con:
        return int(con.execute(text("SELECT COALESCE(SUM(tamano), 0) FROM temporales")).scalar() or 0)


def cola_df() -> pd.DataFrame:
    with motor().connect() as con:
        return pd.read_sql_query(text("SELECT id, archivo, canton_dado, huella, subido_por, publicar, creado, intentos, "
                                      "error, url FROM cola ORDER BY creado"), con)


def cola_siguientes(limite: int = 50) -> list[dict]:
    with motor().connect() as con:
        filas = con.execute(text("SELECT id, archivo, canton_dado, texto, huella, subido_por, publicar, intentos, url "
                                 "FROM cola WHERE intentos < 3 ORDER BY creado LIMIT :n"), dict(n=limite)).fetchall()
    return [dict(zip(["id", "archivo", "canton_dado", "texto", "huella", "subido_por", "publicar", "intentos", "url"],
                     f)) for f in filas]


def quitar_de_cola(cola_id: str) -> None:
    with motor().begin() as con:
        con.execute(text("DELETE FROM cola WHERE id=:i"), dict(i=cola_id))


def error_en_cola(cola_id: str, error: str) -> None:
    with motor().begin() as con:
        con.execute(text("UPDATE cola SET intentos=intentos+1, error=:e WHERE id=:i"), dict(e=error[:300], i=cola_id))


def datos_sesion(usuario: str):
    """Para recordar la sesión: datos del usuario activo y una huella de su contraseña (si la cambia, la sesión
    guardada deja de valer)."""
    with motor().connect() as con:
        fila = con.execute(text("SELECT usuario, nombre, rol, hash, activo FROM usuarios WHERE usuario=:u"),
                           dict(u=usuario)).fetchone()
    if not fila or not fila[4]:
        return None
    return {"usuario": fila[0], "nombre": fila[1] or fila[0], "rol": fila[2]}, fila[3][:16]


def actualizar_usuario(usuario: str, rol: str | None = None, activo: bool | None = None,
                       nombre: str | None = None) -> None:
    with motor().begin() as con:
        if rol is not None:
            con.execute(text("UPDATE usuarios SET rol=:r WHERE usuario=:u"), dict(r=rol, u=usuario))
        if activo is not None:
            con.execute(text("UPDATE usuarios SET activo=:a WHERE usuario=:u"), dict(a=int(activo), u=usuario))
        if nombre is not None:
            con.execute(text("UPDATE usuarios SET nombre=:n WHERE usuario=:u"), dict(n=nombre, u=usuario))


def cambiar_clave(usuario: str, clave: str) -> None:
    if len(clave) < 8:
        raise ValueError("La contraseña debe tener al menos 8 caracteres.")
    sal = _secrets.token_hex(16)
    with motor().begin() as con:
        con.execute(text("UPDATE usuarios SET hash=:h, sal=:s WHERE usuario=:u"),
                    dict(h=_hash(clave, sal), s=sal, u=usuario))


def borrar_usuario(usuario: str) -> None:
    with motor().begin() as con:
        con.execute(text("DELETE FROM usuarios WHERE usuario=:u"), dict(u=usuario))


def registrar(usuario: str, accion: str, detalle: str = "") -> None:
    """Anota una acción en la bitácora, en segundo plano. Nunca detiene la aplicación si falla."""
    en_segundo_plano(_registrar, usuario, accion, detalle, time.time())


def _registrar(usuario: str, accion: str, detalle: str = "", momento: float | None = None) -> None:
    try:
        with motor().begin() as con:
            con.execute(text("INSERT INTO bitacora (id, momento, usuario, accion, detalle) VALUES (:i, :m, :u, :a, :d)"),
                        dict(i=uuid.uuid4().hex, m=momento or time.time(), u=usuario, a=accion, d=str(detalle)[:500]))
    except Exception:
        pass


def bitacora_df(limite: int = 500) -> pd.DataFrame:
    with motor().connect() as con:
        return pd.read_sql_query(text(f"SELECT momento, usuario, accion, detalle FROM bitacora "
                                      f"ORDER BY momento DESC LIMIT {int(limite)}"), con)


# ---------- Visitas y uso ----------

def registrar_evento(tipo: str, detalle: str = "", dispositivo: str = "", sesion: str = "") -> None:
    """Anota una visita o una acción del público. Nunca detiene la aplicación si falla."""
    try:
        with motor().begin() as con:
            con.execute(text("""INSERT INTO eventos (id, momento, tipo, detalle, dispositivo, sesion)
                                VALUES (:i, :m, :t, :d, :dis, :s)"""),
                        dict(i=uuid.uuid4().hex, m=time.time(), t=tipo, d=str(detalle)[:200],
                             dis=dispositivo, s=sesion))
    except Exception:
        pass


def total_visitas() -> int:
    try:
        with motor().connect() as con:
            return int(con.execute(text("SELECT COUNT(*) FROM eventos WHERE tipo='visita'")).scalar() or 0)
    except Exception:
        return 0


def eventos_df(dias: int = 365) -> pd.DataFrame:
    desde = time.time() - dias * 86400
    with motor().connect() as con:
        return pd.read_sql_query(text("SELECT momento, tipo, detalle, dispositivo, sesion FROM eventos "
                                      "WHERE momento >= :d"), con, params=dict(d=desde))
