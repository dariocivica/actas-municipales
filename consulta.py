"""«Pregúntele a las actas»: busca los acuerdos relevantes y le pide a la IA una respuesta con citas."""
import re

import pandas as pd

import ia
from cantones import CANTONES, norm

VACIAS = set("""a al algo algun alguna algunas alguno algunos ante antes aqui asi cada como con contra cual cuales
cuando cuanto cuantos cuantas de del desde donde dos el ella ellas ellos en entre era es esa esas ese eso esos esta
estas este esto estos fue fueron ha han hay hace hacer la las le les lo los mas me mi muy no nos o otra otro otros
para pero por que quien quienes se sea segun ser si sido sin sobre son su sus tal tambien tiene tienen todo todos
tras un una unas uno unos y ya acuerdo acuerdos concejo municipal municipalidad canton cantones decidio decidieron
decide deciden tomo tomaron sesion sesiones acta actas tema temas cuales hubo""".split())


def _raices(texto: str) -> list[str]:
    """Palabras significativas, recortadas a 6 letras para que 'caminos' y 'camino' coincidan."""
    return [p[:6] for p in re.findall(r"[a-zñ0-9]+", norm(texto)) if len(p) > 2 and p not in VACIAS]


def buscar(df: pd.DataFrame, pregunta: str, maximo: int = 60) -> tuple[pd.DataFrame, dict]:
    """Devuelve los acuerdos más relevantes para la pregunta y los filtros que se detectaron."""
    nq = norm(pregunta)
    filtros = {}
    D = df
    cantones = [c for c in CANTONES if re.search(rf"\b{re.escape(norm(c))}\b", nq)]
    # "San José" también es provincia; si se nombra un cantón más específico, se prefiere ese
    if cantones:
        D = D[D.canton.isin(cantones)]
        filtros["cantones"] = cantones
    anios = re.findall(r"\b(20\d\d)\b", nq)
    if anios:
        D = D[D.fecha.str[:4].isin(anios)]
        filtros["años"] = anios
    temas = [t for t in df.tema.unique() if norm(t) and norm(t) in nq]
    if temas:
        D = D[D.tema.isin(temas)]
        filtros["temas"] = temas
    if D.empty:
        return D, filtros

    nombres_filtrados = {norm(x)[:6] for x in cantones + temas}
    raices = [r for r in _raices(pregunta) if r not in nombres_filtrados and not r.isdigit()]
    if raices:
        import math
        docs = [(norm(f.titulo), norm(f"{f.tema} {f.subtema}"), norm(f.texto)) for f in D.itertuples()]
        n = len(docs)
        # Palabras muy comunes (como "aprobar") pesan poco; las poco comunes, mucho
        peso = {r: math.log((n + 1) / (1 + sum(any(r in parte for parte in d) for d in docs))) + 0.05
                for r in set(raices)}
        D = D.assign(_p=[sum(peso[r] * (3 * (r in t) + 2 * (r in c) + (r in x)) for r in raices)
                         for t, c, x in docs])
        relevantes = D[D._p > D._p.max() * 0.25] if D._p.max() > 0 else D.iloc[0:0]
        if not relevantes.empty:
            D = relevantes
        D = D.sort_values(["_p", "fecha"], ascending=[False, False])
    else:
        D = D.sort_values("fecha", ascending=False)
    return D.head(maximo), filtros


def responder(df: pd.DataFrame, pregunta: str) -> tuple[str, pd.DataFrame, dict]:
    """Devuelve (respuesta en Markdown, acuerdos usados numerados, filtros detectados)."""
    usados, filtros = buscar(df, pregunta)
    if usados.empty:
        return ("No encontré acuerdos que coincidan con su pregunta. Pruebe con otras palabras, "
                "otro cantón u otro año."), usados, filtros
    usados = usados.reset_index(drop=True)
    contexto = "\n".join(
        f"[{i}] {r.fecha or 's. f.'} | {r.canton} | {r.sesion} | Acuerdo {r.numero or 's. n.'} | "
        f"{r.tema} > {r.subtema} | {r.titulo} | {str(r.texto)[:500]}"
        for i, r in enumerate(usados.itertuples(), start=1))
    prompt = f"""Eres un asistente que responde preguntas sobre acuerdos de concejos municipales de Costa Rica.
Responde la pregunta usando SOLO los acuerdos de la lista. No inventes datos ni uses conocimiento externo.
Cita cada afirmación con el número del acuerdo entre corchetes, por ejemplo [3] o [2][5].
Si la lista no permite responder, dilo con claridad y sugiere cómo reformular la pregunta.
Responde en español claro y breve (máximo 250 palabras), con viñetas si ayudan.

PREGUNTA: {pregunta}

ACUERDOS:
{contexto}
"""
    respuesta = ia.preguntar(prompt)
    return respuesta, usados, filtros


def citados(respuesta: str, usados: pd.DataFrame) -> pd.DataFrame:
    """Acuerdos que la respuesta cita, en orden."""
    nums = []
    for n in re.findall(r"\[(\d+)\]", respuesta):
        n = int(n)
        if 1 <= n <= len(usados) and n not in nums:
            nums.append(n)
    return usados.iloc[[n - 1 for n in nums]].assign(cita=nums) if nums else usados.iloc[0:0]
