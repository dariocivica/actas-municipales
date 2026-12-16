"""Lectura del tesauro y validación de los temas que devuelve la IA.

Formato del archivo tesauro.txt (una línea por subtema):
    Tema > Subtema | sinónimo; sinónimo; sinónimo
También acepta CSV o columnas pegadas de Excel: tema, subtema, sinónimos.
Las líneas que empiezan con # son comentarios.
"""
from dataclasses import dataclass, field
from pathlib import Path
import csv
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
