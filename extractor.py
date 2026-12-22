"""Lectura de actas y extracción de acuerdos."""
import io
import time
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
En "confianza" pon "alta" si el tema y el subtema son claramente los correctos, o "baja" si dudaste entre
varios, si el acuerdo es ambiguo o si el texto del acta no se lee bien.
TESAURO:
{tesauro}
{ejemplos}
{pista_canton}
{extra_asistencia}
Responde SOLO con JSON con esta forma:
{{"canton": "", "sesion": "tipo y número, ej. Ordinaria 45-2026", "fecha": "AAAA-MM-DD o vacío",
  "acuerdos": [{{"numero": "", "titulo": "resumen claro de máximo 15 palabras",
                 "texto": "texto del acuerdo, resumido fielmente si pasa de 700 caracteres",
                 "tema": "", "subtema": "", "confianza": "alta o baja",
                 "votacion": "ej. unanimidad, 5 votos a favor", "firme": true}}]{campo_asistencia}}}
Si el fragmento no tiene acuerdos, devuelve "acuerdos": [].

TEXTO DEL ACTA:
{texto}
"""


# ---------- 1. Texto ----------

def _tesseract(pagina):
    """OCR local con Tesseract. Devuelve None si Tesseract no está instalado."""
    try:
        import pytesseract
        from PIL import Image
        pix = pagina.get_pixmap(dpi=220)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
        try:
            return pytesseract.image_to_string(img, lang="spa")
        except pytesseract.TesseractError:  # falta el idioma español: usa el predeterminado
            return pytesseract.image_to_string(img)
    except Exception:  # ImportError, TesseractNotFoundError, etc.
        return None


def texto_pdf(datos: bytes, avance=None) -> str:
    """Lee el texto de cada página. Las páginas escaneadas se pasan por OCR:
    primero Tesseract; si no está instalado, la IA lee las imágenes (de 4 en 4)."""
    avance = avance or (lambda msg, p: None)
    doc = fitz.open(stream=datos, filetype="pdf")
    n = doc.page_count
    textos, escaneadas = [""] * n, []
    hay_tesseract = True
    for i, pagina in enumerate(doc):
        t = pagina.get_text()
        if len(t.strip()) < 80:  # página escaneada: sin capa de texto
            ocr = _tesseract(pagina) if hay_tesseract else None
            if ocr is None:
                hay_tesseract = False
                escaneadas.append(i)
                t = ""
            else:
                t = ocr
        textos[i] = t
        avance(f"Leyendo página {i + 1} de {n}", 0.15 * (i + 1) / n)

    LOTE = 10  # páginas por consulta: menos consultas = más actas por día con el plan gratuito
    for k in range(0, len(escaneadas), LOTE):
        grupo = escaneadas[k:k + LOTE]
        avance(f"Leyendo páginas escaneadas con IA ({k + len(grupo)} de {len(escaneadas)})",
               0.15 + 0.2 * (k + len(grupo)) / len(escaneadas))
        imagenes = [doc[i].get_pixmap(dpi=150).tobytes("jpeg", jpg_quality=70) for i in grupo]
        leido = ia.leer_imagenes(imagenes)
        textos[grupo[0]] = leido  # el texto del grupo queda junto, en orden
    return "\n\n".join(textos)


def texto_docx(datos: bytes) -> str:
    import docx
    d = docx.Document(io.BytesIO(datos))
    lineas = [p.text for p in d.paragraphs]
    for tabla in d.tables:
        for fila in tabla.rows:
            lineas.append(" | ".join(c.text for c in fila.cells))
    return "\n".join(lineas)


def texto_doc(datos: bytes) -> str:
    """Texto de un Word viejo (.doc). Usa «antiword» si está instalado; si no, rescata el texto del archivo."""
    import shutil
    import subprocess
    import tempfile
    if shutil.which("antiword"):
        with tempfile.NamedTemporaryFile(suffix=".doc") as tmp:
            tmp.write(datos)
            tmp.flush()
            try:
                r = subprocess.run(["antiword", "-w", "0", tmp.name], capture_output=True, timeout=60)
                t = r.stdout.decode("utf-8", errors="replace")
                if len(t.strip()) > 100:
                    return t
            except Exception:
                pass
    # Respaldo: los .doc guardan el texto en UTF-16 o en Latin-1; se rescatan los tramos legibles
    patron = re.compile(r"[\wÁÉÍÓÚÜÑáéíóúüñ¿¡.,;:()\-–\"'%°/#\s]{25,}")
    candidatos = []
    for cod in ("utf-16-le", "cp1252"):
        texto = datos.decode(cod, errors="ignore")
        tramos = [m.group(0).strip() for m in patron.finditer(texto)]
        tramos = [t for t in tramos if sum(ch.isalpha() for ch in t) > len(t) * 0.55]
        candidatos.append("\n".join(tramos))
    return max(candidatos, key=len)


def texto_rapido(nombre: str, datos: bytes):
    """Texto del archivo si se puede sacar al instante (PDF con texto, Word o .txt). None si es un escaneo."""
    ext = Path(nombre).suffix.lower()
    if ext == ".pdf":
        doc = fitz.open(stream=datos, filetype="pdf")
        textos = []
        for pagina in doc:
            t = pagina.get_text()
            if len(t.strip()) < 80:  # al menos una página escaneada: necesita OCR
                return None
            textos.append(t)
        return "\n\n".join(textos)
    if ext == ".docx":
        return texto_docx(datos)
    if ext == ".doc":
        return texto_doc(datos)
    return datos.decode("utf-8", errors="replace")


def extraer_texto(nombre: str, datos: bytes, avance=None) -> str:
    ext = Path(nombre).suffix.lower()
    if ext == ".pdf":
        return texto_pdf(datos, avance)
    if ext == ".docx":
        return texto_docx(datos)
    if ext == ".doc":
        return texto_doc(datos)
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


PISTAS_ACUERDO = re.compile(
    r"acuerd|se\s+aprueba|aprobad[oa]|definitivamente|en\s+firme|votaci|unanimidad|votos?\s+a\s+favor|"
    r"mocion|moción|dispensa\s+de\s+tr[aá]mite", re.I)


def recortar_texto(texto: str, minimo: int = 25000, inicio: int = 9000, ventana: int = 1600) -> str:
    """Deja solo lo importante para la IA: el inicio (encabezado y asistencia) y los trozos alrededor de cada
    acuerdo. Así se gastan menos palabras y la IA se distrae menos. Si no encuentra acuerdos, no recorta."""
    if len(texto) <= minimo:
        return texto
    tramos = [(0, inicio)]
    for m in PISTAS_ACUERDO.finditer(texto):
        tramos.append((max(0, m.start() - ventana), min(len(texto), m.end() + ventana)))
    if len(tramos) == 1:
        return texto
    tramos.sort()
    unidos = [list(tramos[0])]
    for a, b in tramos[1:]:
        if a <= unidos[-1][1]:
            unidos[-1][1] = max(unidos[-1][1], b)
        else:
            unidos.append([a, b])
    recorte = "\n[…]\n".join(texto[a:b] for a, b in unidos)
    return recorte if len(recorte) < len(texto) * 0.9 else texto


def procesar_acta(nombre: str, datos: bytes, terminos: list, canton_dado: str = "", avance=None) -> dict:
    """Devuelve {'canton','sesion','fecha','acuerdos':[...]} ya validado con el tesauro."""
    avance = avance or (lambda msg, p: None)
    texto = extraer_texto(nombre, datos, avance)
    return procesar_texto(nombre, texto, terminos, canton_dado, avance)


def bloque_ejemplos(ejemplos, terminos) -> str:
    """Correcciones del equipo como ejemplos para la IA (solo las que usan temas del tesauro actual)."""
    validos = {(t.tema, t.subtema) for t in terminos} | {(t.tema, "") for t in terminos}
    lineas = [f'- "{tit}" → {tema}{" > " + sub if sub else ""}' for tit, tema, sub in (ejemplos or [])
              if (tema, sub) in validos]
    if not lineas:
        return ""
    return ("\nEJEMPLOS de cómo clasifica nuestro equipo acuerdos parecidos (sigue el mismo criterio):\n"
            + "\n".join(lineas) + "\n")


def procesar_texto(nombre: str, texto: str, terminos: list, canton_dado: str = "", avance=None,
                   ejemplos=None, reglas: str = "") -> dict:
    """Lo mismo que procesar_acta, pero a partir del texto ya extraído (se usa también para la cola)."""
    avance = avance or (lambda msg, p: None)
    if len(re.sub(r"\s", "", texto)) < 200:
        raise ValueError("No se encontró texto en el archivo (¿escaneo sin OCR instalado?).")
    texto = recortar_texto(texto)

    canton = normalizar_canton(canton_dado) if canton_dado else ""
    meta = {"canton": canton, "sesion": "", "fecha": ""}
    acuerdos, vistos, asis_r = [], set(), []
    partes = fragmentos(texto, ia.TAM_FRAGMENTO)
    lista_tesauro = tz.para_prompt(terminos)
    txt_ejemplos = bloque_ejemplos(ejemplos, terminos) + (reglas or "")

    for i, parte in enumerate(partes, start=1):
        avance(f"Buscando acuerdos (parte {i} de {len(partes)})", 0.35 + 0.6 * (i - 1) / len(partes))
        con_asis = i == 1  # la lista de asistencia está al inicio: se pide en la misma consulta
        prompt = PROMPT_ACUERDOS.format(
            i=i, n=len(partes), archivo=nombre, tesauro=lista_tesauro, texto=parte, ejemplos=txt_ejemplos,
            extra_asistencia=EXTRA_ASISTENCIA.format(cargos=", ".join(CARGOS)) if con_asis else "",
            campo_asistencia=(',\n  "asistencia": [{"nombre": "", "cargo": "", "nota": "", "estado": "", '
                              '"sustituye_a": ""}]') if con_asis else "",
            pista_canton=f"El cantón es {canton}." if canton else
            "Identifica el cantón por el nombre de la municipalidad.",
        )
        r = ia.preguntar_json(prompt)
        if con_asis:
            asis_r = limpiar_asistencia(r.get("asistencia"))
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
            # Dudoso si la IA lo dijo, si quedó sin clasificar o si el tema que propuso no estaba en el tesauro
            propuesto = (str(a.get("tema") or "").strip(), str(a.get("subtema") or "").strip())
            confianza = "alta" if (str(a.get("confianza") or "").strip().lower().startswith("alta")
                                   and tema != tz.SIN_CLASIFICAR
                                   and tz.norm(propuesto[0]) == tz.norm(tema)
                                   and tz.norm(propuesto[1]) == tz.norm(sub)) else "baja"
            acuerdos.append({
                "confianza": confianza,
                "numero": str(a.get("numero") or ""),
                "titulo": str(a.get("titulo") or "Acuerdo"),
                "texto": str(a.get("texto") or ""),
                "tema": tema, "subtema": sub,
                "votacion": str(a.get("votacion") or ""),
                "firme": bool(a.get("firme")),
            })

    meta["canton"] = meta["canton"] or "Sin cantón"
    meta["acuerdos"] = acuerdos
    meta["asistencia"] = asis_r  # ya vino en la primera consulta: no se gasta otra
    avance(f"Listo: {len(acuerdos)} acuerdos · {len(meta['asistencia'])} personas en la asistencia", 1.0)
    return meta


# ---------- 2b. Asistencia de la sesión ----------

CARGOS = ["Alcaldía", "Vicealcaldía", "Regiduría propietaria", "Regiduría suplente",
          "Sindicatura propietaria", "Sindicatura suplente"]
ESTADOS = ["presente", "justificada", "ausente"]

EXTRA_ASISTENCIA = """
ADEMÁS, en "asistencia" anota la lista de asistencia de la sesión (suele estar al inicio: "MIEMBROS PRESENTES",
"AUSENTES", "en sustitución de…"). Cada persona UNA vez, con: "nombre" completo sin títulos; "cargo" exactamente uno
de {cargos}; "nota" corta (ej. "Presidencia", "Distrito San Isidro") o ""; "estado": "presente", "justificada" o
"ausente"; "sustituye_a": el propietario al que sustituye, o "". Un propietario sustituido es "ausente". No incluyas
personal administrativo ni público. Si no hay lista de asistencia, deja "asistencia": [].
"""

PROMPT_ASISTENCIA = """Eres analista de actas de concejos municipales de Costa Rica.
Este es el inicio del acta "{archivo}". Busca la lista de asistencia de la sesión: suele aparecer como
"MIEMBROS PRESENTES", "REGIDORES PROPIETARIOS", "SÍNDICOS", "AUSENTES", "AUSENTES CON JUSTIFICACIÓN",
"ALCALDE/ALCALDESA", "en sustitución de…".

Anota a cada persona UNA sola vez, con:
- "nombre": nombre completo, sin títulos (sin Lic., MSc., Sr., Sra., Dr., Ing., don, doña).
- "cargo": exactamente uno de {cargos}.
- "nota": detalle corto si lo hay, por ejemplo "Presidencia", "Vicepresidencia", "Distrito San Isidro". Si no, "".
- "estado": "presente", "justificada" (ausente con justificación o permiso) o "ausente".
- "sustituye_a": si es suplente y ocupa el lugar de un propietario, el nombre de ese propietario. Si no, "".
Un propietario sustituido cuenta como "ausente" (o "justificada" si el acta lo dice).
No incluyas personal administrativo (secretaría, asesoría legal) ni personas del público.
No inventes nombres: si el acta no trae lista de asistencia, devuelve una lista vacía.

Responde SOLO con JSON: {{"asistencia": [{{"nombre": "", "cargo": "", "nota": "", "estado": "",
"sustituye_a": ""}}]}}

INICIO DEL ACTA:
{texto}
"""


def _cargo_valido(c: str) -> str:
    n = norm(c)
    if "vice" in n:
        return "Vicealcaldía"
    if "alcald" in n:
        return "Alcaldía"
    tipo = "Sindicatura" if "sindic" in n else "Regiduría"
    return f"{tipo} {'suplente' if 'suplen' in n else 'propietaria'}"


def asistencia_de_texto(nombre: str, texto: str) -> list[dict]:
    """Pide a la IA la lista de asistencia (está al inicio del acta). Devuelve [] si no la encuentra."""
    inicio = texto[:14000]
    r = ia.preguntar_json(PROMPT_ASISTENCIA.format(archivo=nombre, cargos=", ".join(CARGOS), texto=inicio))
    return limpiar_asistencia(r.get("asistencia") if isinstance(r, dict) else [])


def limpiar_asistencia(datos) -> list[dict]:
    lista, vistos = [], set()
    for p in datos if isinstance(datos, list) else []:
        if not isinstance(p, dict) or not str(p.get("nombre") or "").strip():
            continue
        nom = re.sub(r"\s+", " ", str(p["nombre"])).strip(" .,;")
        if norm(nom) in vistos:
            continue
        vistos.add(norm(nom))
        est = norm(p.get("estado"))
        est = "justificada" if "justific" in est or "permiso" in est else ("ausente" if "ausent" in est else "presente")
        lista.append({"nombre": nom, "cargo": _cargo_valido(str(p.get("cargo") or "")),
                      "nota": str(p.get("nota") or "")[:80], "estado": est,
                      "sustituye_a": str(p.get("sustituye_a") or "")[:120]})
    return lista


def solo_asistencia(nombre: str, datos: bytes, avance=None) -> list[dict]:
    """Para actas que ya se habían cargado: lee el archivo en memoria y saca solo la asistencia."""
    avance = avance or (lambda msg, p: None)
    texto = extraer_texto(nombre, datos, avance)
    avance("Leyendo la asistencia", 0.8)
    return asistencia_de_texto(nombre, texto)


# ---------- 3. Reclasificar acuerdos ya guardados ----------

PROMPT_RECLASIFICAR = """Eres analista de acuerdos municipales de Costa Rica.
Clasifica cada acuerdo de la lista con UN tema y UN subtema de este tesauro, copiando los nombres exactos.
Si ninguno aplica, usa tema "Sin clasificar" y subtema "".
TESAURO:
{tesauro}

ACUERDOS (número | título | texto):
{lista}

Responde SOLO con JSON con esta forma, un elemento por acuerdo y con el mismo número:
{{"r": [{{"n": 1, "tema": "", "subtema": ""}}]}}
"""


def reclasificar(acuerdos: list[dict], terminos: list, avance=None, lote: int = 25) -> list[tuple[str, str, str]]:
    """Recibe [{'id','titulo','texto'}] y devuelve [(id, tema, subtema)] validados con el tesauro.
    No vuelve a leer los PDF: usa el título y el texto ya guardados."""
    avance = avance or (lambda msg, p: None)
    lista_tesauro = tz.para_prompt(terminos)
    salida = []
    for k in range(0, len(acuerdos), lote):
        grupo = acuerdos[k:k + lote]
        avance(f"Reclasificando {k + len(grupo)} de {len(acuerdos)} acuerdos", (k + len(grupo)) / len(acuerdos))
        lista = "\n".join(f"{n} | {a['titulo']} | {str(a['texto'])[:600]}" for n, a in enumerate(grupo, start=1))
        r = ia.preguntar_json(PROMPT_RECLASIFICAR.format(tesauro=lista_tesauro, lista=lista))
        for item in r.get("r") or []:
            try:
                a = grupo[int(item.get("n")) - 1]
            except (TypeError, ValueError, IndexError):
                continue
            tema, sub = tz.validar(terminos, item.get("tema", ""), item.get("subtema", ""))
            salida.append((a["id"], tema, sub))
    return salida


PROMPT_CONFIANZA = """Eres analista de acuerdos municipales de Costa Rica.
Cada acuerdo de la lista ya tiene un tema y un subtema de este tesauro. Para cada uno, di si esa clasificación
es claramente correcta ("alta") o si es dudosa o hay otra mejor ("baja").
TESAURO:
{tesauro}

ACUERDOS (número | título | texto | clasificación actual):
{lista}

Responde SOLO con JSON con esta forma, un elemento por acuerdo y con el mismo número:
{{"r": [{{"n": 1, "confianza": "alta o baja"}}]}}
"""


def evaluar_confianza(acuerdos: list[dict], terminos: list, avance=None, lote: int = 25, guardar=None) -> dict:
    """Para acuerdos ya clasificados [{'id','titulo','texto','tema','subtema'}] devuelve {id: 'alta'|'baja'}.
    Primero, sin IA: si las palabras clave del tesauro llevan al mismo subtema, es 'alta'. El resto se le pregunta
    a la IA en grupos (una consulta por grupo)."""
    avance = avance or (lambda msg, p: None)
    salida, resto = {}, []
    for a in acuerdos:
        if a["tema"] == tz.SIN_CLASIFICAR:
            salida[a["id"]] = "baja"
            continue
        t, s, puntos = tz.clasificar_por_palabras(terminos, f"{a['titulo']} {a['texto']}")
        if puntos and tz.norm(t) == tz.norm(a["tema"]) and tz.norm(s) == tz.norm(a["subtema"]):
            salida[a["id"]] = "alta"
        else:
            resto.append(a)
    guardar = guardar or (lambda valores: None)
    if salida:
        guardar(dict(salida))  # se guarda de una vez, por si algo se interrumpe después
    avance(f"{len(salida)} resueltos con las palabras clave del tesauro", 0.05)
    lista_tesauro = tz.para_prompt(terminos)
    for k in range(0, len(resto), lote):
        grupo = resto[k:k + lote]
        avance(f"La IA está revisando {k + len(grupo)} de {len(resto)} acuerdos",
               0.05 + 0.95 * (k + len(grupo)) / len(resto))
        lista = "\n".join(f"{n} | {a['titulo']} | {str(a['texto'])[:500]} | {a['tema']} > {a['subtema']}"
                          for n, a in enumerate(grupo, start=1))
        r, cuota, fallos = None, False, 0
        for _intento in range(8):
            try:
                r = ia.preguntar_json(PROMPT_CONFIANZA.format(tesauro=lista_tesauro, lista=lista))
                break
            except ia.CuotaAgotada:
                cuota = True
                break
            except ia.LimiteMinuto:  # la IA está ocupada: se espera y se reintenta (no cuenta como fallo)
                time.sleep(60)
            except ia.ErrorIA:  # respuesta mala: se reintenta una vez; después, ese grupo queda como dudoso
                fallos += 1
                if fallos >= 2:
                    break
                time.sleep(15)
        if cuota:  # se devuelve lo que alcanzó; el resto queda para otro día
            salida["__sin_cuota__"] = "si"
            break
        # La IA a veces responde {"r": [...]}, a veces la lista sola, a veces otra clave
        if isinstance(r, dict):
            items = r.get("r")
            if not isinstance(items, list):
                items = next((v for v in r.values() if isinstance(v, list)), [])
        elif isinstance(r, list):
            items = r
        else:
            items = []
        nuevos = {}
        for pos, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            try:
                a = grupo[int(item.get("n", pos)) - 1]
            except (TypeError, ValueError, IndexError):
                continue
            nuevos[a["id"]] = "alta" if str(item.get("confianza", "")).lower().startswith("alta") else "baja"
        # Lo que la IA no contestó queda como dudoso (se revisa a mano), para que la tanda avance
        for a in grupo:
            nuevos.setdefault(a["id"], "baja")
        if nuevos:
            guardar(nuevos)  # cada grupo queda guardado apenas la IA responde
            salida.update(nuevos)
    return salida
