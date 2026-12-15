"""Control interno de actas: detecta sesiones que faltan por cantón.

Tres revisiones:
1. Números de sesión que faltan (Ordinaria 2 y 4, pero no 3). Ordinarias y extraordinarias por separado.
2. Semanas sin sesión ordinaria (por ley, al menos una sesión ordinaria por semana).
3. Cantones sin actas recientes.
"""
import datetime as dt
import re

import pandas as pd

from cantones import norm

DIAS_RECIENTE = 21  # sin actas en más de 3 semanas → aviso


def leer_sesion(sesion: str, fecha: str = "") -> tuple[str, int | None, str]:
    """«Sesión Ordinaria N.º 45-2026» → ("Ordinaria", 45, "2026")."""
    n = norm(sesion)
    tipo = "Extraordinaria" if "extra" in n else ("Ordinaria" if "ordin" in n else "")
    anio = fecha[:4] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha or "") else ""
    m = re.search(r"(\d{1,4})\s*[-–/]\s*(20\d{2})", n)
    if m:
        return tipo, int(m.group(1)), m.group(2)
    m = re.search(r"(?:n\W{0,3}[o°º]?\W{0,2}|numero\s*|#\s*)(\d{1,4})\b", n)
    if not m:
        m = re.search(r"\b(?!20\d{2}\b)(\d{1,4})\b", n)
    return tipo, (int(m.group(1)) if m else None), anio


def _semana(fecha: str):
    try:
        d = dt.date.fromisoformat(fecha)
    except (ValueError, TypeError):
        return None
    a, s, _ = d.isocalendar()
    return f"{a}-S{s:02d}"


def preparar(actas: pd.DataFrame) -> pd.DataFrame:
    A = actas.copy()
    for c in ("sesion", "fecha", "canton"):
        A[c] = A[c].fillna("").astype(str)
    leido = [leer_sesion(s, f) for s, f in zip(A.sesion, A.fecha)]
    A["tipo"] = [x[0] for x in leido]
    A["num"] = [x[1] for x in leido]
    A["anio_s"] = [x[2] or (f[:4] if f[:4].isdigit() else "") for x, f in zip(leido, A.fecha)]
    A["semana"] = A.fecha.map(_semana)
    return A


def clave_numero(canton, tipo, anio, num) -> str:
    return f"{canton}|{tipo}|{anio}|{num}"


def clave_semana(canton, semana) -> str:
    return f"{canton}|semana|{semana}"


def rango_esperado(nums: set) -> range:
    """Si la numeración empieza cerca de 1, se asume que reinicia cada año y se revisa desde 1."""
    if not nums:
        return range(0)
    ini = 1 if min(nums) <= 10 else min(nums)
    return range(ini, max(nums) + 1)


def revisar_canton(A: pd.DataFrame, anio: str, ignorados: set, hoy: dt.date | None = None) -> dict:
    """A: actas preparadas de UN cantón (todas las de cualquier año)."""
    hoy = hoy or dt.date.today()
    canton = A.canton.iloc[0]
    Y = A[A.anio_s == anio]
    res = {"canton": canton, "series": {}, "faltan_num": [], "faltan_semana": [], "sin_numero": [],
           "ultima": "", "dias": None, "ignorados_n": 0}
    for tipo in ("Ordinaria", "Extraordinaria"):
        nums = set(int(x) for x in Y[(Y.tipo == tipo) & Y.num.notna()].num)
        if not nums:
            continue
        estados = {}
        for n in rango_esperado(nums):
            k = clave_numero(canton, tipo, anio, n)
            if n in nums:
                estados[n] = "subida"
            elif k in ignorados:
                estados[n] = "ignorada"
                res["ignorados_n"] += 1
            else:
                estados[n] = "falta"
                # fechas vecinas para ubicar la que falta
                antes = Y[(Y.tipo == tipo) & (Y.num < n)].fecha.max()
                despues = Y[(Y.tipo == tipo) & (Y.num > n)].fecha.min()
                res["faltan_num"].append(dict(tipo=tipo, num=n, clave=k, antes=antes or "", despues=despues or ""))
        res["series"][tipo] = estados
    # Semanas sin sesión ordinaria (las de tipo desconocido también cuentan, por si la IA no leyó el tipo)
    sem_con = set(Y[Y.tipo.isin(["Ordinaria", ""]) & Y.semana.notna()].semana)
    semanas = {}
    fechas = sorted(f for f in Y.fecha if _semana(f))
    if fechas:
        d0, d1 = dt.date.fromisoformat(fechas[0]), dt.date.fromisoformat(fechas[-1])
        d = d0 - dt.timedelta(days=d0.weekday())
        while d <= d1:
            s = _semana(d.isoformat())
            k = clave_semana(canton, s)
            if s in sem_con:
                semanas[s] = "subida"
            elif k in ignorados:
                semanas[s] = "ignorada"
                res["ignorados_n"] += 1
            else:
                semanas[s] = "falta"
                res["faltan_semana"].append(dict(semana=s, clave=k, lunes=d.isoformat()))
            d += dt.timedelta(days=7)
    res["semanas"] = semanas
    res["sin_numero"] = Y[Y.num.isna()][["id", "archivo", "sesion", "fecha"]].to_dict("records")
    todas_f = [f for f in A.fecha if _semana(f)]
    if todas_f:
        res["ultima"] = max(todas_f)
        res["dias"] = (hoy - dt.date.fromisoformat(res["ultima"])).days
    res["reciente"] = res["dias"] is not None and res["dias"] <= DIAS_RECIENTE
    return res


def revisar(actas: pd.DataFrame, anio: str, ignorados: set, hoy: dt.date | None = None) -> list[dict]:
    if actas.empty:
        return []
    A = preparar(actas)
    return [revisar_canton(g, anio, ignorados, hoy) for _, g in A.groupby("canton") if (g.anio_s == anio).any()]


def cobertura(actas: pd.DataFrame, canton: str, anio: str, ignorados: set):
    """Para la línea pública: (subidas, esperadas, año) de sesiones ordinarias, o None si no se puede saber."""
    A = preparar(actas[actas.canton == canton]) if len(actas) else actas
    if A.empty:
        return None
    if anio == "Todos":
        anios = sorted(a for a in A.anio_s if a)
        if not anios:
            return None
        anio = anios[-1]
    nums = set(int(x) for x in A[(A.anio_s == anio) & (A.tipo == "Ordinaria") & A.num.notna()].num)
    if not nums:
        return None
    esperadas = [n for n in rango_esperado(nums) if n in nums or clave_numero(canton, "Ordinaria", anio, n)
                 not in ignorados]
    return len(nums), len(esperadas), anio
