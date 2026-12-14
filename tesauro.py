"""Lectura del tesauro y validación de los temas que devuelve la IA.

Formato del archivo tesauro.txt (una línea por subtema):
    Tema > Subtema | sinónimo; sinónimo; sinónimo
También acepta CSV o columnas pegadas de Excel: tema, subtema, sinónimos.
Las líneas que empiezan con # son comentarios.
"""
from dataclasses import dataclass, field
from pathlib import Path
import csv
import io

from cantones import norm

SIN_CLASIFICAR = "Sin clasificar"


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
    return terminos


def cargar(ruta: Path) -> list[Termino]:
    return parsear(ruta.read_text(encoding="utf-8")) if ruta.exists() else []


def para_prompt(terminos: list[Termino]) -> str:
    lineas = []
    for t in terminos:
        extra = f" (palabras clave: {', '.join(t.sinonimos)})" if t.sinonimos else ""
        lineas.append(f"- {t.tema} > {t.subtema}{extra}")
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
