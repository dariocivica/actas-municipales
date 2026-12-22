"""Lectura del tesauro y validación de los temas que devuelve la IA.

Formato del archivo tesauro.txt (una línea por subtema):
    Tema > Subtema | sinónimo; sinónimo; sinónimo
También acepta CSV o columnas pegadas de Excel: tema, subtema, sinónimos.
Las líneas que empiezan con # son comentarios.
"""
from dataclasses import dataclass, field
from pathlib import Path
import csv
import functools
import re
import io

from cantones import norm

SIN_CLASIFICAR = "Sin clasificar"
# Tema fijo para los acuerdos de puro trámite: no se muestran al público ni cuentan en los análisis
TRAMITE = "Trámites del concejo"
_SUB_ACTAS, _SUB_ORDEN = "Aprobación de actas", "Orden del día"


@dataclass
class Termino:
    tema: str
    subtema: str
    sinonimos: list = field(default_factory=list)

    @property
    def etiqueta(self) -> str:
        return f"{self.tema} > {self.subtema}" if self.subtema else self.tema


def parsear(texto: str) -> list[Termino]:
    terminos = []
    for linea in texto.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        if ">" in linea:
            izq, _, der = linea.partition("|")
            tema, _, sub = izq.partition(">")
            sin = der
        else:
            sep = "\t" if "\t" in linea else ","
            partes = next(csv.reader(io.StringIO(linea), delimiter=sep))
            partes = [p.strip() for p in partes] + ["", ""]
            tema, sub, sin = partes[0], partes[1], ";".join(partes[2:])
        tema, sub = tema.strip(), sub.strip()
        if norm(tema) in ("tema", ""):  # encabezado de CSV o línea vacía
            continue
        sinonimos = [s.strip() for s in sin.replace(",", ";").split(";") if s.strip()]
        terminos.append(Termino(tema, sub, sinonimos))
    if terminos and not any(norm(x.tema) == norm(TRAMITE) for x in terminos):
        terminos += terminos_tramite()
    return terminos


def terminos_tramite() -> list:
    return [Termino(TRAMITE, _SUB_ACTAS, ["aprobación del acta", "aprobación de actas", "acta de la sesión anterior",
                                          "ratificación del acta", "lectura y aprobación de actas"]),
            Termino(TRAMITE, _SUB_ORDEN, ["orden del día", "alteración del orden del día",
                                          "modificación del orden del día", "agenda de la sesión"])]


_RE_ACTAS = re.compile(r"\b(aprob|aprue|ratific|lectura|revision|correccion)\w*\b.{0,30}\bactas?\b"
                       r"|\bactas?\b.{0,15}\b(anterior|anteriores)\b")
_RE_NO_ACTAS = re.compile(r"recepcion|entrega|adjudic|compromiso|convenio|notarial|defuncion|nacimiento")
_RE_ORDEN = re.compile(r"\borden del dia\b|\bagenda (de la|del) sesion\b")


@functools.lru_cache(maxsize=200000)
def tramite_de(titulo: str) -> str:
    """Si el título es de puro trámite (aprobar actas, orden del día), devuelve el subtema; si no, ''."""
    n = norm(titulo or "")
    if _RE_ORDEN.search(n):
        return _SUB_ORDEN
    if _RE_ACTAS.search(n) and not _RE_NO_ACTAS.search(n):
        return _SUB_ACTAS
    return ""


def cargar(ruta: Path) -> list[Termino]:
    return parsear(ruta.read_text(encoding="utf-8")) if ruta.exists() else []


def para_prompt(terminos: list[Termino]) -> str:
    lineas = []
    for t in terminos:
        extra = f" (palabras clave: {', '.join(t.sinonimos)})" if t.sinonimos else ""
        lineas.append(f"- {t.tema} > {t.subtema}{extra}")
    if any(t.tema == TRAMITE for t in terminos):
        lineas.append(f"(Usa «{TRAMITE}» solo para acuerdos de puro trámite: aprobar o corregir actas anteriores, "
                      "aprobar o alterar el orden del día.)")
    return "\n".join(lineas)


def validar(terminos: list[Termino], tema: str, subtema: str) -> tuple[str, str]:
    """Devuelve (tema, subtema) tal como están en el tesauro, o 'Sin clasificar'."""
    nt, ns = norm(tema), norm(subtema)
    for t in terminos:
        if norm(t.tema) == nt and norm(t.subtema) == ns:
            return t.tema, t.subtema
    if ns:
        for t in terminos:
            if norm(t.subtema) == ns:
                return t.tema, t.subtema
    for t in terminos:
        if norm(t.tema) == nt:
            return t.tema, ""
    return SIN_CLASIFICAR, ""


# ---------- Clasificación por palabras clave (sin IA) ----------
import re as _re


def _frases(t: Termino) -> list[str]:
    """Frases que identifican un subtema: su nombre y sus sinónimos, normalizados."""
    fr = [t.subtema] + list(t.sinonimos) if t.subtema else list(t.sinonimos) + [t.tema]
    return [norm(f) for f in fr if len(norm(f)) >= 3]


def _aparece(frase: str, texto: str) -> bool:
    return _re.search(r"(?<![a-z0-9ñ])" + _re.escape(frase) + r"(?![a-z0-9ñ])", texto) is not None


def clasificar_por_palabras(terminos: list[Termino], texto: str, solo_frases: dict | None = None):
    """Devuelve (tema, subtema, puntaje) del subtema cuyas palabras clave más aparecen en el texto.
    Las frases de varias palabras pesan más. Si nada coincide, devuelve (SIN_CLASIFICAR, "", 0).
    «solo_frases»: {etiqueta: [frases]} para buscar únicamente esas frases (p. ej. las palabras nuevas)."""
    nt = norm(texto)
    mejor = (SIN_CLASIFICAR, "", 0)
    for t in terminos:
        frases = solo_frases.get(t.etiqueta, []) if solo_frases is not None else _frases(t)
        puntos = sum(len(f.split()) for f in frases if _aparece(f, nt))
        if puntos > mejor[2]:
            mejor = (t.tema, t.subtema, puntos)
    return mejor


def frases_nuevas(viejo: list[Termino], nuevo: list[Termino]) -> dict:
    """Palabras clave que no estaban en el tesauro anterior: {etiqueta: [frases nuevas]}."""
    antes = {t.etiqueta: set(_frases(t)) for t in viejo}
    out = {}
    for t in nuevo:
        nuevas = [f for f in _frases(t) if f not in antes.get(t.etiqueta, set())]
        if nuevas:
            out[t.etiqueta] = nuevas
    return out


VACIAS = set("""a al ante bajo con contra de del desde durante e el en entre hacia hasta la las le les lo los mas mediante
no o otra otras otro otros para pero por que se segun sin sobre su sus un una unas uno unos y ya este esta estos estas
ese esa dicho dicha cual cuales como donde cuando muy tambien acuerdo acuerdos aprobar aprueba aprobacion aprobado
autorizar autorizacion solicitud solicita solicitar senor senora senores concejo municipal municipalidad canton
cantonal alcalde alcaldia alcaldesa sesion ordinaria extraordinaria propuesta proyecto mocion presentada presentado
nota oficio trasladar traslado respuesta informe tramite numero ano anos parte favor caso fin""".split())


def _palabras(titulo: str) -> set:
    toks = [w for w in re.findall(r"[a-zñ0-9]+", norm(titulo)) if len(w) >= 4 and w not in VACIAS
            and not w.isdigit()]
    pares = {f"{a} {b}" for a, b in zip(toks, toks[1:])}
    return set(toks) | pares


def sugerir_sinonimos(terminos: list, filas, descartadas: set, maximo: int = 15, minimo: int = 2,
                     especificidad_min: float = 0.6) -> list:
    """Palabras que aparecen en varios acuerdos corregidos a mano hacia un mismo subtema y casi nunca en otros.
    «filas»: iterable de (titulo, tema, subtema, manual). Devuelve [(palabra, tema, subtema, veces, ejemplos)]."""
    por_t = {(x.tema, x.subtema): x for x in terminos if x.tema != TRAMITE}
    ya = {k: {norm(s) for s in x.sinonimos} | {norm(x.tema), norm(x.subtema)} for k, x in por_t.items()}
    todas_sin = {norm(s) for x in terminos for s in x.sinonimos}
    total, en_grupo, ejemplos = {}, {}, {}
    for tit, tema, sub, manual in filas:
        ws = _palabras(tit)
        for w in ws:
            total[w] = total.get(w, 0) + 1
        if manual and (tema, sub) in por_t:
            for w in ws:
                k = (w, tema, sub)
                en_grupo[k] = en_grupo.get(k, 0) + 1
                ejemplos.setdefault(k, []).append(tit)
    cand = []
    for (w, tema, sub), n in en_grupo.items():
        if n < minimo or f"{w}|{tema}|{sub}" in descartadas or w in todas_sin:
            continue
        if any(w in s or s in w for s in ya[(tema, sub)] if len(s) >= 4):
            continue
        especificidad = n / total.get(w, n)
        if especificidad < especificidad_min:
            continue
        cand.append((n * especificidad + (0.5 if " " in w else 0), w, tema, sub, n, ejemplos[(w, tema, sub)][:3]))
    cand.sort(key=lambda x: -x[0])
    salida, por_sub, usadas = [], {}, set()
    for _, w, tema, sub, n, ej in cand:
        if por_sub.get((tema, sub), 0) >= 2 or any(w in u or u in w for u in usadas if (u, tema, sub)):
            continue
        salida.append((w, tema, sub, n, ej))
        por_sub[(tema, sub)] = por_sub.get((tema, sub), 0) + 1
        usadas.add(w)
        if len(salida) >= maximo:
            break
    return salida


def agregar_sinonimo(texto: str, tema: str, sub: str, palabra: str) -> str:
    """Devuelve el texto del tesauro con «palabra» agregada como sinónimo de Tema > Subtema."""
    lineas = texto.splitlines()
    for i, linea in enumerate(lineas):
        if ">" not in linea or linea.strip().startswith("#"):
            continue
        izq, sep, der = linea.partition("|")
        t, _, s = izq.partition(">")
        if norm(t) == norm(tema) and norm(s) == norm(sub):
            der = der.strip()
            lineas[i] = f"{izq.rstrip()} | {der + '; ' if der else ''}{palabra}"
            return "\n".join(lineas)
    # Formato de columnas (Excel) u otra forma: se reescribe todo en el formato «Tema > Subtema | sinónimos»
    nuevos = []
    for x in parsear(texto):
        if x.tema == TRAMITE:
            continue
        sins = list(x.sinonimos) + ([palabra] if (norm(x.tema), norm(x.subtema)) == (norm(tema), norm(sub)) else [])
        nuevos.append(f"{x.tema} > {x.subtema} | {'; '.join(sins)}")
    return "\n".join(nuevos)


def quitar_sinonimo(texto: str, tema: str, sub: str, palabra: str) -> str:
    """Devuelve el texto del tesauro sin «palabra» como sinónimo de Tema > Subtema."""
    lineas = texto.splitlines()
    for i, linea in enumerate(lineas):
        if ">" not in linea or linea.strip().startswith("#"):
            continue
        izq, sep, der = linea.partition("|")
        t, _, s = izq.partition(">")
        if norm(t) == norm(tema) and norm(s) == norm(sub):
            sins = [x.strip() for x in der.split(";") if x.strip() and norm(x) != norm(palabra)]
            lineas[i] = f"{izq.rstrip()} | {'; '.join(sins)}" if sins else izq.rstrip()
            return "\n".join(lineas)
    nuevos = []
    for x in parsear(texto):
        if x.tema == TRAMITE:
            continue
        sins = [w for w in x.sinonimos if not ((norm(x.tema), norm(x.subtema)) == (norm(tema), norm(sub))
                                               and norm(w) == norm(palabra))]
        nuevos.append(f"{x.tema} > {x.subtema} | {'; '.join(sins)}")
    return "\n".join(nuevos)


def no_requiere_serie(D, lista: list[str]):
    """Lo mismo que no_requiere_revision, para una tabla completa de acuerdos (mucho más rápido)."""
    import pandas as pd
    if D is None or len(D) == 0:
        return pd.Series([], dtype=bool)
    tema, sub = D.tema.fillna(""), D.subtema.fillna("")
    etiqueta = (tema + " > " + sub).where(sub != "", tema)
    lista = set(lista or [])
    return (tema == TRAMITE) | (D.titulo.fillna("").map(tramite_de) != "") | etiqueta.isin(lista) | tema.isin(lista)


def sin_revision_por_defecto(terminos: list) -> list[str]:
    """Subtemas que, por defecto, no necesitan aprobación: los de nombramientos."""
    return [x.etiqueta for x in terminos if "nombramiento" in norm(x.subtema) or "nombramiento" in norm(x.tema)]


def no_requiere_revision(tema: str, subtema: str, titulo: str, lista: list[str]) -> bool:
    """¿Este acuerdo se publica sin aprobación? Los de rutina siempre; los demás si su tema o subtema está en la lista."""
    if tema == TRAMITE or tramite_de(titulo or ""):
        return True
    etiqueta = f"{tema} > {subtema}" if subtema else tema
    return etiqueta in lista or tema in lista
