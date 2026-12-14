"""Lectura de actas y extracción de acuerdos."""
import io
import re
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

import ia
import tesauro as tz
from cantones import norm, normalizar_canton

PROMPT_ACUERDOS = """Eres analista de actas de concejos municipales de Costa Rica.
Lee el fragmento {i} de {n} del acta "{archivo}" y extrae TODOS los acuerdos que tomó el Concejo Municipal.

Un acuerdo suele aparecer con frases como "SE ACUERDA", "ACUERDO N.º", "ACUERDO DEFINITIVAMENTE APROBADO",
"acuerdo firme", "por unanimidad" o "con X votos". NO incluyas mociones rechazadas, lecturas de
correspondencia sin decisión ni comentarios de regidores.

Clasifica cada acuerdo con UN tema y UN subtema de este tesauro, copiando los nombres exactos.
Si ninguno aplica, usa tema "Sin clasificar" y subtema "".
TESAURO:
{tesauro}

{pista_canton}

Responde SOLO con JSON con esta forma:
{{"canton": "", "sesion": "tipo y número, ej. Ordinaria 45-2026", "fecha": "AAAA-MM-DD o vacío",
  "acuerdos": [{{"numero": "", "titulo": "resumen claro de máximo 15 palabras",
                 "texto": "texto del acuerdo, resumido fielmente si pasa de 700 caracteres",
                 "tema": "", "subtema": "", "votacion": "ej. unanimidad, 5 votos a favor",
                 "firme": true}}]}}
Si el fragmento no tiene acuerdos, devuelve "acuerdos": [].

TEXTO DEL ACTA:
{texto}
"""


# ---------- 1. Texto ----------

def _ocr_pagina(pagina) -> str:
    """OCR con Tesseract para páginas escaneadas (requiere tesseract-ocr y el idioma spa)."""
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return ""
    pix = pagina.get_pixmap(dpi=220)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    try:
        return pytesseract.image_to_string(img, lang="spa")
    except pytesseract.TesseractError:
        return pytesseract.image_to_string(img)


def texto_pdf(datos: bytes, avance=None) -> str:
    doc = fitz.open(stream=datos, filetype="pdf")
    partes = []
    for i, pagina in enumerate(doc, start=1):
        t = pagina.get_text()
        if len(t.strip()) < 80:  # página escaneada: sin capa de texto
            t = _ocr_pagina(pagina)
        partes.append(t)
        if avance:
            avance(f"Leyendo página {i} de {doc.page_count}", 0.3 * i / doc.page_count)
    return "\n\n".join(partes)


def texto_docx(datos: bytes) -> str:
    import docx
    d = docx.Document(io.BytesIO(datos))
    lineas = [p.text for p in d.paragraphs]
    for tabla in d.tables:
        for fila in tabla.rows:
            lineas.append(" | ".join(c.text for c in fila.cells))
    return "\n".join(lineas)


def extraer_texto(nombre: str, datos: bytes, avance=None) -> str:
    ext = Path(nombre).suffix.lower()
    if ext == ".pdf":
        return texto_pdf(datos, avance)
    if ext == ".docx":
        return texto_docx(datos)
    return datos.decode("utf-8", errors="replace")


# ---------- 2. Acuerdos ----------

def fragmentos(texto: str, tam: int, solape: int = 1000) -> list[str]:
    """Corta el texto en partes, intentando cortar en un salto de párrafo."""
    if len(texto) <= tam:
        return [texto]
    partes, i = [], 0
    while i < len(texto):
        fin = min(i + tam, len(texto))
        if fin < len(texto):
            corte = texto.rfind("\n\n", i + tam // 2, fin)
            fin = corte if corte > 0 else fin
        partes.append(texto[i:fin])
        if fin >= len(texto):
            break
        i = max(fin - solape, i + 1)
    return partes


def procesar_acta(nombre: str, datos: bytes, terminos: list, canton_dado: str = "", avance=None) -> dict:
    """Devuelve {'canton','sesion','fecha','acuerdos':[...]} ya validado con el tesauro."""
    avance = avance or (lambda msg, p: None)
    texto = extraer_texto(nombre, datos, avance)
    if len(re.sub(r"\s", "", texto)) < 200:
        raise ValueError("No se encontró texto en el archivo (¿escaneo sin OCR instalado?).")

    canton = normalizar_canton(canton_dado) if canton_dado else ""
    meta = {"canton": canton, "sesion": "", "fecha": ""}
    acuerdos, vistos = [], set()
    partes = fragmentos(texto, ia.TAM_FRAGMENTO)
    lista_tesauro = tz.para_prompt(terminos)

    for i, parte in enumerate(partes, start=1):
        avance(f"Buscando acuerdos (parte {i} de {len(partes)})", 0.35 + 0.6 * (i - 1) / len(partes))
        prompt = PROMPT_ACUERDOS.format(
            i=i, n=len(partes), archivo=nombre, tesauro=lista_tesauro, texto=parte,
            pista_canton=f"El cantón es {canton}." if canton else
            "Identifica el cantón por el nombre de la municipalidad.",
        )
        r = ia.preguntar_json(prompt)
        if not meta["canton"] and r.get("canton"):
            meta["canton"] = normalizar_canton(r["canton"])
        if not meta["sesion"] and r.get("sesion"):
            meta["sesion"] = str(r["sesion"])
        if not meta["fecha"] and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(r.get("fecha", ""))):
            meta["fecha"] = r["fecha"]
        for a in r.get("acuerdos") or []:
            if not isinstance(a, dict):
                continue
            clave = norm(a.get("numero")) + "|" + norm(a.get("titulo"))[:40]
            if clave in vistos:  # el solape entre partes puede repetir un acuerdo
                continue
            vistos.add(clave)
            tema, sub = tz.validar(terminos, a.get("tema", ""), a.get("subtema", ""))
            acuerdos.append({
                "numero": str(a.get("numero") or ""),
                "titulo": str(a.get("titulo") or "Acuerdo"),
                "texto": str(a.get("texto") or ""),
                "tema": tema, "subtema": sub,
                "votacion": str(a.get("votacion") or ""),
                "firme": bool(a.get("firme")),
            })

    meta["canton"] = meta["canton"] or "Sin cantón"
    meta["acuerdos"] = acuerdos
    avance(f"Listo: {len(acuerdos)} acuerdos", 1.0)
    return meta
