"""Cola de lectura de actas.

Cómo funciona, pensado para varias personas subiendo muchas actas:
1. Al subir (en la página): de las actas con texto se guarda el TEXTO en la cola al instante. Los escaneos y los
   enlaces se guardan un momento en «temporales» hasta que el servidor saca su texto (y se borran enseguida).
   Así nada se pierde aunque la aplicación se reinicie, se acabe la cuota o la persona cierre la página.
2. En el servidor, un proceso en segundo plano saca el texto de los temporales y lee la cola con la IA,
   varias actas a la vez (LECTORES), a un ritmo que respeta el límite por minuto de Gemini.
Nunca se guarda el PDF de forma permanente.
"""
import hashlib
import json
import os
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote, urlparse

import requests

import almacen
import extractor
import ia

LECTORES = max(1, int(os.getenv("LECTORES_IA", "3")))  # actas que la IA lee a la vez
REVISAR_CADA = 300      # segundos entre revisiones automáticas al abrir la aplicación
PAUSA_SIN_CUOTA = 3600  # si se acabó la cuota, esperar al menos una hora antes de reintentar

_candado = threading.Lock()
_mutex = threading.Lock()
ESTADO = {"lotes": {}, "hilo": None, "ultima_revision": 0.0, "pausa_hasta": 0.0, "procesadas": 0,
          "ultimo_error": "", "leyendo": [], "preparando": [], "sin_cuota": False}
RESULTADOS = []  # [{momento, archivo, quien, tipo, mensaje}] lo más reciente al final (máximo 300)


ANIOS_POR_DEFECTO = [2024, 2025, 2026]


def anios_permitidos() -> list[int]:
    """Años de las actas que se cargan (se configuran en Administrar → Cargar actas)."""
    try:
        import json
        v = json.loads(almacen.leer_config("anios_cargar") or "null")
        return sorted(int(x) for x in v) if v else ANIOS_POR_DEFECTO
    except Exception:
        return ANIOS_POR_DEFECTO


_RE_ANIO = re.compile(r"(?<!\d)(19[89]\d|20[0-4]\d)(?!\d)")


_RE_FECHA_COMPLETA = re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-](20\d{2})\b|\b(20\d{2})[/.-]\d{1,2}[/.-]\d{1,2}\b")
_RE_PERIODO = re.compile(r"(20\d{2})\s*[-–/]\s*(20\d{2})")


def anio_en(texto: str):
    """Año que aparece en un nombre o enlace. Si hay una fecha completa (18/11/2026), se usa esa. Se ignora el
    período del concejo («130-2024-2028»), que no es el año del acta. None si no hay."""
    texto = texto or ""
    fechas = [int(a or b) for a, b in _RE_FECHA_COMPLETA.findall(texto)]
    if fechas:
        return max(fechas)
    sin_periodo = _RE_PERIODO.sub(lambda m: " " if int(m.group(2)) - int(m.group(1)) == 4 else m.group(0), texto)
    anios = [int(x) for x in _RE_ANIO.findall(sin_periodo)]
    return max(anios) if anios else None


def anio_fuera_de_rango(texto: str, permitidos: list[int]):
    """Revisa el encabezado del acta: si menciona años y ninguno es de los permitidos, devuelve el año encontrado.
    Si aparece algún año permitido o no aparece ninguno, devuelve None (se lee normalmente)."""
    anios = [int(x) for x in _RE_ANIO.findall((texto or "")[:4000])]
    if not anios or any(a in permitidos for a in anios):
        return None
    return max(set(anios), key=anios.count)


def _resultado(archivo: str, quien: str, tipo: str, mensaje: str) -> None:
    with _mutex:
        RESULTADOS.append({"momento": time.time(), "archivo": archivo, "quien": quien, "tipo": tipo,
                           "mensaje": mensaje})
        del RESULTADOS[:-300]


def trabajando() -> bool:
    h = ESTADO["hilo"]
    return bool(h is not None and h.is_alive())


def ahora_texto() -> str:
    """Qué está haciendo el servidor en este momento, en palabras."""
    if ESTADO["preparando"]:
        return f"sacando el texto de {ESTADO['preparando'][0]}"
    if ESTADO["leyendo"]:
        n = len(ESTADO["leyendo"])
        return f"la IA está leyendo {ESTADO['leyendo'][0]}" + (f" y {n - 1} más" if n > 1 else "")
    return "preparando"


# ---------------------------------------------------------------- 1. Al subir (en la página de la persona)

def guardar_al_subir(archivos: list, enlaces: list, canton_dado: str, quien: str, publicar: bool,
                     solo_asis: bool, avance=None) -> dict:
    """Guarda cada acta en la cola (o en temporales) en el momento. Devuelve cuántas quedaron de cada forma."""
    avance = avance or (lambda i, n, nombre: None)
    total = len(archivos) + len(enlaces)
    cuenta = {"cola": 0, "temporal": 0, "repetidas": 0, "errores": 0, "fuera": 0}
    permitidos = anios_permitidos()
    nombres = []
    try:
        en_cola = set(almacen.cola_df().huella)
    except Exception:
        en_cola = set()
    for k, (nombre, datos) in enumerate(archivos):
        avance(k, total, nombre)
        nombres.append(nombre)
        huella = hashlib.sha256(datos).hexdigest()
        previa = almacen.acta_por_huella(huella)
        if previa and not solo_asis:
            almacen.registrar(quien, "Intentó cargar un acta repetida", nombre)
            _resultado(nombre, quien, "aviso", f"Ya se había cargado antes ({previa['canton']}). No se volvió a "
                                               "procesar.")
            cuenta["repetidas"] += 1
            continue
        if huella in en_cola:
            _resultado(nombre, quien, "aviso", "Ya está en la cola de lectura. No se volvió a agregar.")
            cuenta["repetidas"] += 1
            continue
        if previa and solo_asis:
            almacen.guardar_temporal(nombre, datos, canton_dado, quien, publicar, "", "asistencia", huella)
            cuenta["temporal"] += 1
            continue
        try:
            texto = extractor.texto_rapido(nombre, datos)
        except Exception as e:
            _resultado(nombre, quien, "error", f"No se pudo abrir el archivo: {e}")
            almacen.registrar(quien, "Error al leer acta", f"{nombre} · {str(e)[:200]}")
            cuenta["errores"] += 1
            continue
        fuera = anio_fuera_de_rango(texto, permitidos) if texto else None
        if fuera:
            _resultado(nombre, quien, "aviso", f"Es un acta de {fuera}: solo se cargan actas de "
                                               f"{', '.join(map(str, permitidos))}. No se procesó.")
            almacen.registrar(quien, "Descartó acta por año", f"{nombre} · {fuera}")
            cuenta["fuera"] += 1
            continue
        if texto is not None and len("".join(texto.split())) >= 200:
            almacen.encolar(nombre, texto, canton_dado, huella, quien, publicar)
            en_cola.add(huella)
            cuenta["cola"] += 1
        elif texto is not None:
            _resultado(nombre, quien, "error", "No se encontró texto en el archivo.")
            almacen.registrar(quien, "Error al leer acta", f"{nombre} · sin texto")
            cuenta["errores"] += 1
        else:  # escaneo: el texto se saca en el servidor (OCR)
            if almacen.espacio_temporales() + len(datos) > almacen.LIMITE_TEMPORALES:
                _resultado(nombre, quien, "error", "Hay demasiados escaneos esperando su turno. Vuelva a subir "
                                                   "este en un rato.")
                cuenta["errores"] += 1
                continue
            almacen.guardar_temporal(nombre, datos, canton_dado, quien, publicar, "", "ocr", huella)
            cuenta["temporal"] += 1
    for k, enlace in enumerate(enlaces, start=len(archivos)):
        # cada enlace puede venir solo (url) o con el nombre que muestra la página: (url, nombre)
        url, nombre_pag = enlace if isinstance(enlace, (tuple, list)) else (enlace, "")
        avance(k, total, nombre_pag or url)
        nombres.append(url)
        previa_u = almacen.acta_por_url(url)
        if previa_u:
            _resultado(url, quien, "aviso", f"Ese enlace ya se había cargado ({previa_u['canton']}). No se volvió a "
                                            "procesar.")
            cuenta["repetidas"] += 1
            continue
        almacen.guardar_temporal(nombre_pag or url, None, canton_dado, quien, publicar, url, "enlace", "")
        cuenta["temporal"] += 1
    avance(total, total, "")
    lote = ESTADO["lotes"].get(quien)
    if lote and (trabajando() or lote.get("activo")):
        lote["total"] += total
        lote["nombres"] += nombres
    else:
        ESTADO["lotes"][quien] = {"total": total, "inicio": time.time() - 2, "nombres": nombres, "activo": True}
    almacen.registrar(quien, "Envió actas a procesar", f"{total} archivo(s)")
    return cuenta


def despertar(terminos: list) -> None:
    """Arranca el proceso del servidor (si no está trabajando ya)."""
    ESTADO["pausa_hasta"] = 0.0
    _arrancar(terminos)


# ---------------------------------------------------------------- 2. En el servidor

MAX_DESCARGA = 60 * 1024 * 1024  # 60 MB por acta


def _enlace_directo(url: str) -> str:
    """Convierte enlaces de Google Drive y Dropbox en enlaces de descarga directa."""
    m = re.search(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?(?:.*&)?id=)([\w-]+)", url)
    if m:
        return f"https://drive.google.com/uc?export=download&id={m.group(1)}"
    if "dropbox.com" in url:
        limpio = re.sub(r"[?&]dl=0", "", url)
        return limpio + ("&" if "?" in limpio else "?") + "dl=1"
    return url


def _nombre_y_tipo(datos: bytes, nombre: str, tipo: str):
    """Reconoce el tipo de archivo por su contenido. Devuelve el nombre con la extensión correcta, o None."""
    base = re.sub(r"\.(pdf|docx?|txt|php|aspx?|html?)$", "", nombre or "acta", flags=re.I) or "acta"
    if datos[:4] == b"%PDF":
        return base + ".pdf"
    if datos[:2] == b"PK" and (b"word/" in datos[:4000] or "word" in tipo or nombre.lower().endswith(".docx")):
        return base + ".docx"
    if datos[:4] == b"\xd0\xcf\x11\xe0":  # Word viejo (.doc)
        return base + ".doc"
    if "text/plain" in tipo:
        return base + ".txt"
    return None


def _pedir(url: str):
    try:
        r = requests.get(_enlace_directo(url), timeout=90, stream=True, allow_redirects=True,
                         headers={"User-Agent": "Mozilla/5.0 (compatible; CivicaActas/1.0; +https://civicacr.com)"})
    except requests.RequestException as e:
        raise ValueError(f"No se pudo abrir el enlace ({e.__class__.__name__}). Revise que la página esté en línea.")
    if r.status_code >= 400:
        raise ValueError(f"La página respondió con error {r.status_code}. Revise el enlace.")
    datos = bytearray()
    for trozo in r.iter_content(1024 * 256):
        datos += trozo
        if len(datos) > MAX_DESCARGA:
            raise ValueError("El archivo pesa más de 60 MB.")
    return r, bytes(datos)


def descargar(url: str, _profundidad: int = 0) -> tuple[str, bytes]:
    """Descarga el acta de un enlace. Si el enlace abre una página (la «ficha» del acta), busca en ella el archivo
    y lo descarga. Devuelve (nombre del archivo, contenido). Lanza ValueError si no se puede."""
    r, datos = _pedir(url)
    tipo = r.headers.get("Content-Type", "").lower()
    disp = r.headers.get("Content-Disposition", "")
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', disp, re.I)
    nombre = unquote(m.group(1)) if m else unquote(urlparse(r.url).path.rsplit("/", 1)[-1]) or "acta"
    final = _nombre_y_tipo(datos, nombre, tipo)
    if final:
        return final, datos
    if ("html" in tipo or datos.lstrip()[:1] == b"<") and _profundidad == 0:
        # Es una página: se buscan en ella los archivos del acta y se toma el que más parece un acta
        enlaces = _archivos_en_html(datos, r.url, tipo)
        if not enlaces:
            raise ValueError("El enlace abre una página web y en ella no se encontró el archivo del acta. Abra el "
                             "enlace en su navegador y copie el enlace del PDF o Word.")
        enlaces.sort(key=lambda x: (not x["parece_acta"], x["tipo"] == "Enlace"))
        errores = []
        for x in enlaces[:3]:
            try:
                return descargar(x["url"], _profundidad + 1)
            except ValueError as e:
                errores.append(str(e))
        raise ValueError("En la página del enlace había archivos, pero no se pudieron descargar: " + errores[0])
    if "html" in tipo or datos.lstrip()[:1] == b"<":
        raise ValueError("El enlace abre una página web, no el archivo del acta.")
    raise ValueError("El enlace no lleva a un PDF, Word ni texto.")


class _Enlaces(__import__("html.parser").parser.HTMLParser):
    """Recoge los enlaces <a href> de una página con su texto visible y el texto de la fila (o elemento de lista)
    donde están. Muchas páginas ponen «Ver PDF» como enlace y el nombre y la fecha del acta al lado, en la fila."""
    def __init__(self):
        super().__init__()
        self.enlaces, self._actual, self._texto = [], None, []
        self.filas, self._fila, self._n_fila, self._prof = {}, None, 0, 0

    def handle_starttag(self, tag, attrs):
        if tag in ("tr", "li") and self._fila is None:
            self._n_fila += 1
            self._fila, self._prof, self._tag_fila = [], 0, tag
        elif self._fila is not None and tag == getattr(self, "_tag_fila", None):
            self._prof += 1
        if tag == "a":
            self._actual = dict(attrs).get("href")
            self._texto = []

    def handle_data(self, data):
        if self._actual is not None:
            self._texto.append(data)
        if self._fila is not None:
            self._fila.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._actual is not None:
            self.enlaces.append((self._actual, " ".join("".join(self._texto).split()),
                                 self._n_fila if self._fila is not None else 0))
            self._actual = None
        if self._fila is not None and tag == getattr(self, "_tag_fila", None):
            if self._prof:
                self._prof -= 1
            else:
                self.filas[self._n_fila] = " ".join(" ".join(self._fila).split())
                self._fila = None


_ES_ARCHIVO = re.compile(r"\.(pdf|docx?)(\?|#|$)|drive\.google\.com/(file/d/|open\?id=|uc\?)|"
                         r"dropbox\.com/.+\.(pdf|docx?)", re.I)
_PARECE_DESCARGA = re.compile(r"descarg|download|archivo|attachment|getfile|file\.php|documento|ver_?acta|"
                              r"[?&](id|file|doc|archivo)=", re.I)
_REDES = re.compile(r"facebook\.com|twitter\.com|x\.com/|instagram\.com|youtube\.com|whatsapp|wa\.me|"
                    r"linkedin\.com|tiktok\.com|maps\.google", re.I)
_TEXTO_GENERICO = re.compile(r"^(ver|descargar|abrir|bajar|consultar)?\s*(el\s+)?(pdf|word|docx?|documento|archivo|"
                             r"acta|aqu[ií]|m[aá]s|ver m[aá]s|leer m[aá]s)?\s*$|^(ver|descargar|abrir)$", re.I)
_PARECE_ACTA = re.compile(r"acta|sesi[oó]n|ordinaria|extraordinaria", re.I)
_NO_ES_ACTA = re.compile(r"agenda|orden del d[ií]a|informe|moci[oó]n|presupuesto|reglamento|licitaci|cartel|"
                         r"convocatoria|edicto|formulario", re.I)


def _archivos_en_html(contenido: bytes, base: str, tipo_http: str = "") -> list[dict]:
    """Enlaces de una página que llevan (o pueden llevar) a un acta: PDF, Word, Drive, Dropbox o enlaces de
    descarga sin extensión cuyo texto parece de un acta."""
    from urllib.parse import urljoin
    try:
        html = contenido.decode("utf-8")
    except UnicodeDecodeError:
        html = contenido.decode("latin-1", errors="replace")
    p = _Enlaces()
    try:
        p.feed(html)
    except Exception:
        return []
    vistos, salida = set(), []
    base_sin = base.split("#")[0]
    if p._fila is not None:  # fila sin cerrar al final de la página
        p.filas[p._n_fila] = " ".join(" ".join(p._fila).split())
    for href, texto, n_fila in p.enlaces:
        fila = p.filas.get(n_fila, "") if n_fila else ""
        generico = (len(texto) < 4 or _TEXTO_GENERICO.match(texto)) and bool(fila)
        contexto = fila.replace(texto, " ").strip() if generico else ""
        if not href or href.strip().startswith(("mailto:", "javascript:", "#", "tel:")):
            continue
        completo = urljoin(base, href.strip()).split("#")[0]
        if completo in vistos or completo == base_sin or _REDES.search(completo):
            continue
        archivo = unquote(urlparse(completo).path.rsplit("/", 1)[-1])
        junto = f"{texto} {contexto} {archivo}"
        parece = bool(_PARECE_ACTA.search(junto)) and not _NO_ES_ACTA.search(junto)
        dice_pdf = re.search(r"\bpdf\b", texto, re.I)
        dice_word = re.search(r"\b(word|docx?)\b", texto, re.I)
        if _ES_ARCHIVO.search(completo):
            ext = re.search(r"\.(pdf|docx?)", completo, re.I)
            tipo = ("PDF" if ext and ext.group(1).lower() == "pdf" else "Word") if ext else "Archivo en la nube"
        elif (dice_pdf or dice_word) and (_PARECE_DESCARGA.search(completo) or parece):
            # «Ver PDF» que lleva a download.php?id=…: es el archivo, aunque el enlace no termine en .pdf
            tipo = "PDF" if dice_pdf else "Word"
        elif parece or (_PARECE_DESCARGA.search(completo) and _PARECE_ACTA.search(junto)):
            tipo = "Enlace"
        else:
            continue
        vistos.add(completo)
        if contexto:
            nombre = contexto
        else:
            nombre = texto if len(texto) >= 4 and not _TEXTO_GENERICO.match(texto) else archivo
        salida.append({"url": completo, "nombre": nombre or completo, "tipo": tipo, "parece_acta": parece})
    return salida


def buscar_actas_en_pagina(url_pagina: str) -> list[dict]:
    """Visita la página donde la municipalidad publica sus actas y devuelve los enlaces que llevan a actas
    (PDF, Word o enlaces a la página de cada acta): [{url, nombre, tipo, ya_cargada, parece_acta}]."""
    r, datos = _pedir(url_pagina)
    tipo = r.headers.get("Content-Type", "").lower()
    if _nombre_y_tipo(datos, "acta", tipo):
        raise ValueError("Ese enlace es directamente un acta (un archivo). Use la opción «Pegar enlaces».")
    lista = _archivos_en_html(datos, r.url, tipo)
    try:
        cargadas = set(almacen.actas_df(fresco=True).get("url", pd_vacio()).fillna(""))
    except Exception:
        cargadas = set()
    try:
        en_proceso = set(almacen.cola_df().get("url", pd_vacio()).fillna("")) | set(almacen.temporales_df().url)
    except Exception:
        en_proceso = set()
    for x in lista:
        x["ya_cargada"] = x["url"] in cargadas or x["url"] in en_proceso
        x["anio"] = anio_en(f"{x['nombre']} {unquote(x['url'])}")
    return lista


def pd_vacio():
    import pandas as pd
    return pd.Series(dtype=str)


def _preparar_temporales() -> None:
    """Saca el texto de escaneos y enlaces que esperan, los pasa a la cola y borra el archivo temporal."""
    try:
        pendientes = almacen.temporales_df()
    except Exception:
        return
    for fila in pendientes.itertuples():
        t = almacen.temporal(fila.id)
        if not t:
            continue
        mostrar = t["url"] or t["nombre"]  # lo que la persona ve en su contador
        quien = t["subido_por"] or ""
        ESTADO["preparando"] = [t["nombre"] if not t["url"] else f"{t['url']} (descargando)"]
        try:
            datos, nombre_arch = t["datos"], t["nombre"]
            if t["tipo"] == "enlace":
                try:
                    nombre_arch, datos = descargar(t["url"])
                    # «download.pdf», «file.pdf»…: se usa el nombre que mostraba la página de actas
                    base = nombre_arch.rsplit(".", 1)[0].lower()
                    if t["nombre"] and t["nombre"] != t["url"] and (
                            len(base) < 4 or base in ("download", "descargar", "file", "archivo", "getfile", "ver",
                                                      "documento", "index", "view", "acta")):
                        limpio = re.sub(r"[^\w\s.-]", " ", t["nombre"].replace("/", "-")).strip()[:120]
                        nombre_arch = f"{limpio}.{nombre_arch.rsplit('.', 1)[-1]}"
                except ValueError as e:
                    _resultado(mostrar, quien, "error", str(e))
                    almacen.registrar(quien, "Error al leer acta", f"{t['url']} · {str(e)[:200]}")
                    almacen.quitar_temporal(fila.id)
                    continue
                ESTADO["preparando"] = [nombre_arch]
            huella = t["huella"] or hashlib.sha256(datos).hexdigest()
            previa = almacen.acta_por_huella(huella)
            if t["tipo"] == "asistencia" and previa:
                lista = extractor.solo_asistencia(nombre_arch, datos)
                n_p = almacen.guardar_asistencia(previa["id"], lista) if lista else 0
                almacen.registrar(quien, "Agregó asistencia a un acta", f"{nombre_arch} · {n_p} personas")
                _resultado(mostrar, quien, "ok" if n_p else "aviso",
                           f"Ya estaba cargada: se agregó la asistencia ({n_p} personas)" if n_p else
                           "Ya estaba cargada y no se encontró lista de asistencia")
                almacen.quitar_temporal(fila.id)
                continue
            if previa:
                almacen.registrar(quien, "Intentó cargar un acta repetida", nombre_arch)
                _resultado(mostrar, quien, "aviso", f"Ya se había cargado antes ({previa['canton']}). No se volvió a "
                                                    "procesar.")
                almacen.quitar_temporal(fila.id)
                continue
            texto = extractor.extraer_texto(nombre_arch, datos)
            fuera = anio_fuera_de_rango(texto, _PERMITIDOS["lista"])
            if fuera:
                _resultado(mostrar, quien, "aviso", f"Es un acta de {fuera}: solo se cargan actas de "
                                                    f"{', '.join(map(str, _PERMITIDOS['lista']))}. No se procesó.")
                almacen.registrar(quien, "Descartó acta por año", f"{mostrar} · {fuera}")
                almacen.quitar_temporal(fila.id)
                continue
            if len("".join(texto.split())) < 200:
                _resultado(mostrar, quien, "error", "No se encontró texto en el archivo.")
                almacen.registrar(quien, "Error al leer acta", f"{mostrar} · sin texto")
            else:
                almacen.encolar(nombre_arch, texto, t["canton_dado"] or "", huella, quien, bool(t["publicar"]),
                                url=t["url"] or "")
            almacen.quitar_temporal(fila.id)
        except ia.CuotaAgotada:  # escaneo sin Tesseract o asistencia: hace falta la IA; queda para después
            ESTADO["sin_cuota"] = True
            _resultado(mostrar, quien, "cola", "Necesita la IA y se acabó la cuota de hoy. Se leerá sola cuando se "
                                               "renueve.")
            break
        except Exception as e:
            _resultado(mostrar, quien, "error", str(e))
            almacen.registrar(quien, "Error al leer acta", f"{mostrar} · {str(e)[:200]}")
            almacen.quitar_temporal(fila.id)
        finally:
            ESTADO["preparando"] = []


_EJ = {"t": 0.0, "lista": [], "reglas": ""}


def _refrescar_aprendizaje(terminos: list) -> None:
    """Correcciones del equipo y reglas aprendidas para la IA (se refrescan cada 10 minutos)."""
    if time.time() - _EJ["t"] > 600:
        import aprender
        try:
            _EJ["lista"] = almacen.pool_ejemplos()
        except Exception:
            _EJ["lista"] = []
        try:
            _EJ["reglas"] = aprender.bloque_reglas(aprender.reglas(terminos))
        except Exception:
            _EJ["reglas"] = ""
        _EJ["t"] = time.time()


def _ejemplos(texto: str = "", terminos: list | None = None) -> list:
    """Los ejemplos del equipo más parecidos a esta acta."""
    import aprender
    _refrescar_aprendizaje(terminos or [])
    return aprender.elegir_ejemplos(_EJ["lista"], texto)


def _leer_uno(item: dict, terminos: list, alto: threading.Event) -> bool:
    """Lee un acta de la cola con la IA y la guarda. Devuelve True si se leyó."""
    if alto.is_set():
        return False
    nombre, quien = item["archivo"], item["subido_por"] or ""
    mostrar = item.get("url") or nombre  # lo que la persona ve en su contador (el enlace, si lo pegó)
    if almacen.acta_por_huella(item["huella"]):  # ya se cargó por otro lado
        almacen.quitar_de_cola(item["id"])
        return False
    with _mutex:
        ESTADO["leyendo"].append(nombre)
    try:
        for _ in range(8):  # límite por minuto: esperar y reintentar (hasta ~8 minutos)
            try:
                res = extractor.procesar_texto(nombre, item["texto"], terminos, item["canton_dado"] or "",
                                               ejemplos=_ejemplos(item["texto"], terminos), reglas=_EJ["reglas"])
                break
            except ia.LimiteMinuto:
                if alto.is_set():
                    return False
                time.sleep(60)
        else:
            raise ia.LimiteMinuto("La IA siguió ocupada varios minutos.")
    except ia.CuotaAgotada:
        alto.set()
        ESTADO["sin_cuota"] = True
        return False
    except Exception as e:  # queda en la cola con el error; después de 3 intentos se deja
        almacen.error_en_cola(item["id"], str(e))
        ESTADO["ultimo_error"] = f"{nombre}: {e}"
        final = item["intentos"] >= 2
        if final:
            almacen.registrar(quien or "cola", "Error al leer acta", f"{nombre} · {str(e)[:200]}")
        _resultado(mostrar, quien, "error" if final else "reintento",
                   f"{e} (se dejó de intentar: revíselo en la cola de lectura)" if final else
                   f"{e} (se volverá a intentar)")
        return False
    finally:
        with _mutex:
            if nombre in ESTADO["leyendo"]:
                ESTADO["leyendo"].remove(nombre)
    anio_res = int(str(res.get("fecha") or "")[:4]) if re.match(r"\d{4}", str(res.get("fecha") or "")) else None
    if anio_res and anio_res not in _PERMITIDOS["lista"]:
        almacen.quitar_de_cola(item["id"])
        almacen.registrar(quien or "cola", "Descartó acta por año", f"{nombre} · {anio_res}")
        _resultado(mostrar, quien, "aviso", f"La IA encontró que es un acta de {anio_res}: solo se cargan actas de "
                                            f"{', '.join(map(str, _PERMITIDOS['lista']))}. No se guardó.")
        return True
    # Un acta sin acuerdos, o solo con acuerdos de rutina (aprobar actas, orden del día), no necesita revisión
    import tesauro as tz
    de_fondo = [x for x in res["acuerdos"] if not tz.no_requiere_revision(x.get("tema", ""), x.get("subtema", ""),
                                                                          x.get("titulo", ""), _SIN_REV["lista"])]
    sin_acuerdos = len(de_fondo) == 0
    publicar = bool(item["publicar"]) or sin_acuerdos
    estado = "publicada" if publicar else "borrador"
    almacen.guardar_acta(nombre, res, quien, item["huella"], estado, url=item.get("url") or "")
    almacen.quitar_de_cola(item["id"])
    almacen.registrar(quien or "cola", "Cargó acta",
                      f"{nombre} · {res['canton']} · {len(res['acuerdos'])} acuerdos · "
                      f"{('publicada (solo acuerdos sin revisión)' if res['acuerdos'] else 'publicada sin acuerdos') if sin_acuerdos else 'publicada' if publicar else 'pendiente de revisión'}")
    _resultado(mostrar, quien, "ok",
               f"{len(res['acuerdos'])} acuerdos · {len(res.get('asistencia', []))} en la asistencia · "
               f"{res['canton']}{(' · ' + res['fecha']) if res.get('fecha') else ''}"
               + ((" · solo tiene acuerdos que no necesitan revisión: se publicó directo" if res["acuerdos"] else
                   " · no tiene acuerdos: se publicó directo") if sin_acuerdos else
                  "" if publicar else " · quedó en Revisión"))
    with _mutex:
        ESTADO["procesadas"] += 1
    return True


def _leer_cola(terminos: list) -> None:
    """Lee la cola con la IA, varias actas a la vez. Las que fallan se reintentan (máximo 3 intentos)."""
    alto = threading.Event()
    for _pasada in range(3):
        if ia.cuota_agotada_hoy():
            ESTADO["sin_cuota"] = True
            break
        items = almacen.cola_siguientes(200)
        if not items:
            break
        with ThreadPoolExecutor(max_workers=LECTORES, thread_name_prefix="lector") as ex:
            leidas = list(ex.map(lambda it: _leer_uno(it, terminos, alto), items))
        if alto.is_set() or not any(leidas):
            break


_PERMITIDOS = {"lista": ANIOS_POR_DEFECTO}
_SIN_REV = {"lista": []}


def temas_sin_revision(terminos: list) -> list[str]:
    """Temas o subtemas cuyos acuerdos se publican sin aprobación (configurable en Revisión)."""
    import json
    import tesauro as tz
    try:
        v = json.loads(almacen.leer_config("temas_sin_revision") or "null")
    except Exception:
        v = None
    return v if v is not None else tz.sin_revision_por_defecto(terminos)


# ------------------------------------------------------------------ Seguridad de las actas y publicación automática
MUESTRA = 0.10  # de cada 10 actas seguras, 1 se aparta al azar para revisarla completa
_pub_candado = threading.Lock()
_ULTIMA_PUB = [0.0]


def _no_requiere(D, sin_rev):
    import tesauro as tz
    if D.empty:
        return D.assign(_nr=False)["_nr"]
    return tz.no_requiere_serie(D, sin_rev)


def niveles(pend, D, actas_todas, sin_rev: list) -> dict:
    """{acta_id: (nivel, texto)}. nivel: 'ok' (segura), 'duda', 'mal' (problemas) o 'muestra' (control)."""
    import tesauro as tz
    from cantones import CANTONES
    pub = actas_todas[actas_todas.estado.fillna("publicada") == "publicada"]
    ya_hay = set(zip(pub.canton, pub.fecha))
    D = D[D.acta_id.isin(pend.id)] if len(D) else D
    if len(D):
        R = D[~_no_requiere(D, sin_rev)]
        conf = R["confianza"] if "confianza" in R else ""
        dud = R[(conf == "baja") | (R.tema == tz.SIN_CLASIFICAR)].groupby("acta_id").size()
        sin_calc = R[~conf.isin(["alta", "baja"]) & (R.tema != tz.SIN_CLASIFICAR)].groupby("acta_id").size()
    else:
        dud = sin_calc = {}
    salida = {}
    for a in pend.itertuples():
        problemas = []
        if not a.canton or a.canton not in CANTONES:
            problemas.append("revise el cantón")
        if not a.fecha:
            problemas.append("sin fecha")
        if a.fecha and (a.canton, a.fecha) in ya_hay:
            problemas.append("posible repetida")
        n_d, n_s = int(dud.get(a.id, 0)), int(sin_calc.get(a.id, 0))
        if problemas:
            salida[a.id] = ("mal", ", ".join(problemas).capitalize())
        elif int(getattr(a, "muestra", 0) or 0) == 1:
            salida[a.id] = ("muestra", "Muestra de control: revísela completa")
        elif n_d:
            salida[a.id] = ("duda", f"{n_d} acuerdo dudoso" if n_d == 1 else f"{n_d} acuerdos dudosos")
        elif n_s:
            salida[a.id] = ("duda", "Calculando la seguridad…")
        else:
            salida[a.id] = ("ok", "Segura: nada que revisar")
    return salida


def config_publicacion() -> dict:
    """{'activa': bool, 'pausa': dict|None, 'ok': n, 'error': n}"""
    try:
        pausa = json.loads(almacen.leer_config("publicar_seguras_pausa") or "null")
    except ValueError:
        pausa = None
    try:
        stats = json.loads(almacen.leer_config("muestras_control") or "{}")
    except ValueError:
        stats = {}
    return dict(activa=(almacen.leer_config("publicar_seguras") or "si") == "si", pausa=pausa,
                ok=int(stats.get("ok", 0)), error=int(stats.get("error", 0)))


def resultado_muestra(acta: str, quien: str, con_error: bool, detalle: str = "") -> None:
    """Se revisó una muestra de control. Si tenía errores, se pausa la publicación automática."""
    c = config_publicacion()
    stats = dict(ok=c["ok"] + (0 if con_error else 1), error=c["error"] + (1 if con_error else 0))
    almacen.guardar_config("muestras_control", json.dumps(stats))
    if con_error:
        almacen.guardar_config("publicar_seguras_pausa", json.dumps(
            dict(acta=acta, quien=quien, detalle=detalle,
             cuando=time.strftime("%d/%m/%Y", time.gmtime(time.time() - 6 * 3600))), ensure_ascii=False))
        almacen.registrar(quien, "Pausó la publicación automática", f"Muestra con errores: {acta} · {detalle}")
    else:
        almacen.registrar(quien, "Muestra de control correcta", acta)


def publicar_seguras(terminos: list, fresco: bool = False) -> tuple[int, int]:
    """Publica solas las actas seguras (si está activado y no está en pausa). De cada 10, aparta 1 al azar como
    muestra de control. Devuelve (publicadas, apartadas)."""
    if not fresco and time.time() - _ULTIMA_PUB[0] < 60:  # desde la página, como mucho una vez por minuto
        return 0, 0
    _ULTIMA_PUB[0] = time.time()
    c = config_publicacion()
    if not c["activa"] or c["pausa"]:
        return 0, 0
    if not _pub_candado.acquire(blocking=False):
        return 0, 0
    try:
        actas = almacen.actas_df(fresco)
        pend = actas[actas.estado == "borrador"]
        if pend.empty:
            return 0, 0
        niv = niveles(pend, almacen.acuerdos_df(fresco), actas, temas_sin_revision(terminos))
        publicadas = apartadas = 0
        for a in pend.itertuples():
            if niv[a.id][0] != "ok":
                continue
            if random.random() < MUESTRA:
                almacen.marcar_muestra(a.id, 1)
                apartadas += 1
                continue
            almacen.aprobar_acta(a.id, "automático (segura)")
            almacen.registrar("automático", "Publicó acta segura", f"{a.archivo} · {a.canton} · {a.fecha}")
            publicadas += 1
        return publicadas, apartadas
    finally:
        _pub_candado.release()


def confianza_pendiente(terminos: list, fresco: bool = False):
    """Acuerdos de actas pendientes que todavía no tienen la seguridad de la IA."""
    actas = almacen.actas_df(fresco)
    pend = actas[actas.estado == "borrador"]
    D = almacen.acuerdos_df(fresco)
    D = D[D.acta_id.isin(pend.id) & D.confianza.isin(["", "rutina"]) & ~D.manual.astype(bool)] if len(D) else D
    if D.empty:
        return D
    nr = _no_requiere(D, temas_sin_revision(terminos))
    rutina = D[nr & (D.confianza == "")]
    if len(rutina):  # se marcan para no volver a revisarlos cada vez (no necesitan la seguridad de la IA)
        try:
            almacen.guardar_confianza({i: "rutina" for i in rutina.id})
        except Exception:
            pass
    return D[~nr]


def _calcular_confianza(terminos: list) -> None:
    """En segundo plano: calcula la seguridad de los acuerdos pendientes que no la tienen, de 500 en 500."""
    for _ in range(40):
        falta = confianza_pendiente(terminos, fresco=True)
        if falta.empty or ESTADO.get("sin_cuota"):
            break
        tanda = falta.sort_values(["acta_id", "numero"]).head(500)
        ESTADO["confianza"] = dict(faltan=len(falta), tanda=len(tanda))
        try:
            res = extractor.evaluar_confianza(
                [dict(id=r.id, titulo=r.titulo, texto=r.texto, tema=r.tema, subtema=r.subtema)
                 for r in tanda.itertuples()], terminos, guardar=almacen.guardar_confianza)
        except Exception as e:
            ESTADO["ultimo_error"] = f"Seguridad: {e}"
            break
        if res.pop("__sin_cuota__", None):
            ESTADO["sin_cuota"] = True
        if res:
            almacen.registrar("automático", "Calculó la seguridad de acuerdos pendientes",
                              f"{len(res)} acuerdos · {sum(1 for v in res.values() if v == 'alta')} seguros")
        publicar_seguras(terminos, fresco=True)
        if not res:
            break
    ESTADO["confianza"] = None


def _trabajar(terminos: list) -> None:
    with _candado:
        _PERMITIDOS["lista"] = anios_permitidos()
        _SIN_REV["lista"] = temas_sin_revision(terminos)
        ESTADO["sin_cuota"] = False
        for _vuelta in range(20):  # mientras sigan llegando actas nuevas, se siguen procesando
            _preparar_temporales()
            if not ESTADO["sin_cuota"]:
                _leer_cola(terminos)
            if ESTADO["sin_cuota"]:
                ESTADO["pausa_hasta"] = time.time() + PAUSA_SIN_CUOTA
                for resto in almacen.cola_siguientes(500):
                    _resultado(resto.get("url") or resto["archivo"], resto["subido_por"] or "", "cola",
                               "Se acabó la cuota gratuita de la IA de hoy. Quedó en la cola de lectura y se "
                               "leerá sola cuando se renueve.")
                break
            try:
                queda_temp = not almacen.temporales_df().empty
                queda_cola = bool(almacen.cola_siguientes(1))
            except Exception:
                break
            if not queda_temp and not queda_cola:
                break
            if queda_cola and not queda_temp:  # solo quedan actas con errores: se reintentan más tarde
                for resto in almacen.cola_siguientes(500):
                    _resultado(resto.get("url") or resto["archivo"], resto["subido_por"] or "", "cola",
                               "No se pudo leer todavía (la IA estaba ocupada o hubo un error). Quedó en la cola "
                               "de lectura y se reintentará automáticamente.")
                break
        try:  # aprender palabras nuevas de las correcciones del equipo
            import aprender
            aprender.auto_tesauro()
        except Exception as e:
            ESTADO["ultimo_error"] = f"Aprendizaje: {e}"
        try:
            publicar_seguras(terminos, fresco=True)
            if not ESTADO["sin_cuota"]:
                _calcular_confianza(terminos)
            if ESTADO["sin_cuota"]:
                ESTADO["pausa_hasta"] = time.time() + PAUSA_SIN_CUOTA
        except Exception as e:
            ESTADO["ultimo_error"] = f"Publicación automática: {e}"
        for lote in ESTADO["lotes"].values():
            lote["activo"] = False


def _arrancar(terminos: list) -> bool:
    with _mutex:
        if trabajando() or not terminos:
            return False
        hilo = threading.Thread(target=_trabajar, args=(terminos,), daemon=True, name="cola-actas")
        ESTADO["hilo"] = hilo
        hilo.start()
        return True


def iniciar(terminos: list, forzar: bool = False) -> bool:
    """Al abrir la aplicación: arranca el proceso si hay escaneos esperando o actas en la cola con cuota."""
    ahora = time.time()
    if trabajando() or not terminos:
        return False
    if not forzar and ahora - ESTADO["ultima_revision"] < REVISAR_CADA:
        return False
    ESTADO["ultima_revision"] = ahora
    try:
        hay_temp = not almacen.temporales_df().empty
        hay_cola = bool(almacen.cola_siguientes(1))
        hay_conf = almacen.hay_confianza_pendiente()
    except Exception:
        return False
    sin_cuota = (ahora < ESTADO["pausa_hasta"] or ia.cuota_agotada_hoy()) and not forzar
    if not hay_temp and (not (hay_cola or hay_conf) or sin_cuota):
        if not hay_temp and not hay_cola:
            try:  # aunque no haya nada que leer, las actas seguras pendientes se publican
                publicar_seguras(terminos)
            except Exception:
                pass
        return False
    if forzar:
        ESTADO["pausa_hasta"] = 0.0
    return _arrancar(terminos)


def avance_lote(quien: str):
    """{total, leidas, avisos, errores, en_cola, faltan, detalle:[último resultado por archivo]} de la última tanda."""
    lote = ESTADO["lotes"].get(quien)
    if not lote:
        return None
    ultimo = {}
    with _mutex:
        res = list(RESULTADOS)
    nombres = set(lote["nombres"])
    for r in res:
        if r["quien"] == quien and r["momento"] >= lote["inicio"] - 1 and r["archivo"] in nombres:
            ultimo[r["archivo"]] = r
    tipos = [r["tipo"] for r in ultimo.values()]
    leidas, avisos = tipos.count("ok"), tipos.count("aviso")
    errores, en_cola = tipos.count("error"), tipos.count("cola")
    hechas = leidas + avisos + errores + en_cola
    return {"total": lote["total"], "leidas": leidas, "avisos": avisos, "errores": errores, "en_cola": en_cola,
            "faltan": max(lote["total"] - hechas, 0), "inicio": lote["inicio"], "activo": lote.get("activo"),
            "detalle": sorted(ultimo.values(), key=lambda r: -r["momento"])}
