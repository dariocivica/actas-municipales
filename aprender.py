"""Aprendizaje automático de la IA a partir del trabajo del equipo (sin costo: no se entrena ningún modelo).

1. Ejemplos parecidos: para cada acta, se escogen las correcciones del equipo más parecidas a lo que dice el acta.
2. Reglas aprendidas: si el equipo corrige varias veces el mismo error, se convierte en una regla para la IA.
3. Palabras nuevas: si una palabra aparece en muchas correcciones hacia un mismo subtema, se agrega sola al tesauro.
"""
import json
import math
import re
import time
from collections import Counter

import almacen
import tesauro as tz

MIN_REGLA = 3          # veces que se corrige el mismo error para volverlo regla
MAX_REGLAS = 15
MIN_PALABRA = 5        # acuerdos corregidos con la palabra para agregarla sola al tesauro
ESPECIFICIDAD = 0.8    # de cada 10 acuerdos con esa palabra, al menos 8 son de ese subtema


# ------------------------------------------------------------------ 1. Ejemplos parecidos
def _tokens(texto: str) -> set:
    return {w for w in re.findall(r"[a-zñ0-9]+", tz.norm(texto or "")) if len(w) >= 4 and w not in tz.VACIAS
            and not w.isdigit()}


def elegir_ejemplos(pool: list, texto: str, n: int = 30) -> list:
    """De todas las correcciones del equipo, las más parecidas al acta (y unas pocas variadas)."""
    if len(pool) <= n:
        return pool
    pal = [_tokens(t) for t, _, _ in pool]
    df = Counter(w for p in pal for w in p)
    total = len(pool)
    del_acta = _tokens(str(texto)[:300000])
    puntaje = []
    for k, p in enumerate(pal):
        comunes = p & del_acta
        if comunes:
            puntaje.append((sum(math.log(1 + total / df[w]) for w in comunes) / (1 + 0.1 * len(p)), k))
    puntaje.sort(reverse=True)
    elegidos, subtemas = [], Counter()
    for _, k in puntaje:
        tema_sub = pool[k][1:]
        if subtemas[tema_sub] >= 4:  # que no sean todos del mismo subtema
            continue
        elegidos.append(k)
        subtemas[tema_sub] += 1
        if len(elegidos) >= int(n * 0.75):
            break
    usados = set(elegidos)
    for k, ej in enumerate(pool):  # el resto: uno de cada subtema que falte, para variar
        if len(elegidos) >= n:
            break
        if k not in usados and subtemas[ej[1:]] == 0:
            elegidos.append(k)
            subtemas[ej[1:]] += 1
    return [pool[k] for k in elegidos]


# ------------------------------------------------------------------ 2. Reglas aprendidas
def reglas(terminos: list, corr=None) -> list[dict]:
    """[{de, a, veces, palabras, ejemplos}] errores que el equipo corrigió varias veces de la misma forma."""
    try:
        corr = almacen.correcciones_df() if corr is None else corr
    except Exception:
        return []
    if corr.empty:
        return []
    validos = {(t.tema, t.subtema) for t in terminos}
    err = corr[((corr.tema_ia != corr.tema) | (corr.subtema_ia != corr.subtema)) & (corr.tema != "")
               & (corr.tema != tz.SIN_CLASIFICAR)]
    salida = []
    for (t1, s1, t2, s2), g in err.groupby(["tema_ia", "subtema_ia", "tema", "subtema"]):
        if len(g) < MIN_REGLA or (t2, s2) not in validos:
            continue
        cuenta = Counter(w for tit in g.titulo for w in _tokens(tit))
        palabras = [w for w, c in cuenta.most_common(6) if c >= max(2, len(g) * 0.5)][:3]
        de = tz.SIN_CLASIFICAR if t1 == tz.SIN_CLASIFICAR else f"{t1} > {s1}" if s1 else t1
        salida.append(dict(de=de, a=f"{t2} > {s2}" if s2 else t2, veces=len(g), palabras=palabras,
                           ejemplos=list(dict.fromkeys(g.titulo))[:2]))
    salida.sort(key=lambda x: -x["veces"])
    return salida[:MAX_REGLAS]


def bloque_reglas(lista: list) -> str:
    if not lista:
        return ""
    lineas = []
    for x in lista:
        if x["palabras"]:
            sobre = ", ".join(f"«{w}»" for w in x["palabras"])
            lineas.append(f"- Acuerdos sobre {sobre} van en {x['a']}, NO en {x['de']}.")
        else:
            ej = " / ".join(f'"{e[:80]}"' for e in x["ejemplos"])
            lineas.append(f"- Acuerdos como {ej} van en {x['a']}, NO en {x['de']}.")
    return ("\nREGLAS APRENDIDAS de las correcciones de nuestro equipo (síguelas siempre que apliquen):\n"
            + "\n".join(lineas) + "\n")


# ------------------------------------------------------------------ 3. Palabras nuevas al tesauro
def _texto_tesauro() -> str:
    guardado = almacen.leer_config("tesauro")
    if guardado is not None:
        return guardado
    from pathlib import Path
    ruta = Path(__file__).parent / "tesauro.txt"
    return ruta.read_text(encoding="utf-8") if ruta.exists() else ""


def _leer_json(clave: str, defecto):
    try:
        v = json.loads(almacen.leer_config(clave) or "null")
        return defecto if v is None else v
    except ValueError:
        return defecto


def palabras_agregadas() -> list[dict]:
    return _leer_json("tesauro_auto", [])


def auto_tesauro() -> list:
    """Agrega solas al tesauro las palabras con evidencia fuerte. Devuelve [(palabra, tema, subtema, veces)]."""
    texto = _texto_tesauro()
    terminos = tz.parsear(texto)
    if not terminos:
        return []
    D = almacen.acuerdos_df()
    if D.empty or not D.manual.any():
        return []
    desc = set(_leer_json("sugerencias_descartadas", []))
    sug = tz.sugerir_sinonimos(terminos, zip(D.titulo, D.tema, D.subtema, D.manual), desc, maximo=10,
                               minimo=MIN_PALABRA, especificidad_min=ESPECIFICIDAD)
    # No agregar variantes de lo que ya está: si comparte una palabra con un sinónimo de ese subtema, se omite
    ya = {(t.tema, t.subtema): {p for x in t.sinonimos for p in tz.norm(x).split()} for t in terminos}
    elegidas = []
    for w, tema, sub, n, ej in sug:
        partes = set(w.split())
        if partes & ya.setdefault((tema, sub), set()):
            continue
        ya[(tema, sub)] |= partes
        elegidas.append((w, tema, sub, n, ej))
    sug = elegidas
    if not sug:
        return []
    registro = palabras_agregadas()
    hoy = time.strftime("%d/%m/%Y", time.gmtime(time.time() - 6 * 3600))
    for w, tema, sub, n, ej in sug:
        texto = tz.agregar_sinonimo(texto, tema, sub, w)
        registro.append(dict(palabra=w, tema=tema, subtema=sub, veces=n, fecha=hoy, ejemplo=(ej or [""])[0][:120]))
    almacen.guardar_config("tesauro", texto)
    almacen.guardar_config("tesauro_auto", json.dumps(registro[-200:], ensure_ascii=False))
    almacen.registrar("automático", "Agregó palabras al tesauro (aprendidas)",
                      "; ".join(f"«{w}» → {sub}" for w, _, sub, _, _ in sug))
    return [(w, t, s, n) for w, t, s, n, _ in sug]


def quitar_palabra(palabra: str, tema: str, sub: str, quien: str) -> None:
    """Quita una palabra agregada sola y evita que se vuelva a agregar."""
    almacen.guardar_config("tesauro", tz.quitar_sinonimo(_texto_tesauro(), tema, sub, palabra))
    desc = set(_leer_json("sugerencias_descartadas", []))
    desc.add(f"{palabra}|{tema}|{sub}")
    almacen.guardar_config("sugerencias_descartadas", json.dumps(sorted(desc), ensure_ascii=False))
    registro = [x for x in palabras_agregadas()
                if not (x["palabra"] == palabra and x["tema"] == tema and x["subtema"] == sub)]
    almacen.guardar_config("tesauro_auto", json.dumps(registro, ensure_ascii=False))
    almacen.registrar(quien, "Quitó palabra aprendida del tesauro", f"«{palabra}» → {tema} › {sub}")


# ------------------------------------------------------------------ 4. ¿Está mejorando?
def errores_por_mes(corr=None):
    """DataFrame [mes, revisados, corregidos, por_100] con las revisiones del equipo."""
    import pandas as pd
    try:
        corr = almacen.correcciones_df() if corr is None else corr
    except Exception:
        return pd.DataFrame()
    if corr.empty:
        return pd.DataFrame()
    c = corr.assign(mes=pd.to_datetime(corr.creado, unit="s").dt.tz_localize("UTC")
                    .dt.tz_convert("America/Costa_Rica").dt.strftime("%Y-%m"),
                    err=(corr.tema_ia != corr.tema) | (corr.subtema_ia != corr.subtema))
    g = c.groupby("mes").agg(revisados=("err", "size"), corregidos=("err", "sum")).reset_index()
    g["por_100"] = (100 * g.corregidos / g.revisados).round().astype(int)
    return g
