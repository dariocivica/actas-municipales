"""Conexión con el modelo de lenguaje.

Por defecto usa Ollama (software libre, corre en su propia computadora y es gratis).
En la nube puede usar:
  - Google Gemini (tiene plan GRATIS, sin tarjeta): defina GEMINI_API_KEY.
  - Claude (Anthropic, de pago): defina ANTHROPIC_API_KEY.

Variables de entorno (o "secrets" de Streamlit):
    LLM_PROVIDER     ollama | gemini | anthropic (se elige solo según la clave que exista)
    GEMINI_API_KEY   su clave de Google AI Studio
    GEMINI_MODEL     opcional; si no lo pone, se escoge solo el modelo "Flash" más reciente
    OLLAMA_HOST      http://localhost:11434
    OLLAMA_MODEL     qwen2.5:14b                 (o llama3.1:8b, mistral-nemo, etc.)
    OLLAMA_CTX       16384                       (tamaño de contexto)
    ANTHROPIC_API_KEY  su clave
    ANTHROPIC_MODEL  claude-sonnet-5-5
"""
import json
import os
import re

import requests

import threading
import time


def _proveedor_por_defecto() -> str:
    if os.getenv("GEMINI_API_KEY"):
        return "gemini"
    if os.getenv("ANTHROPIC_API_KEY"):
        return "anthropic"
    return "ollama"


PROVIDER = os.getenv("LLM_PROVIDER", _proveedor_por_defecto()).lower()
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:14b")
OLLAMA_CTX = int(os.getenv("OLLAMA_CTX", "16384"))
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")

# Cuántos caracteres del acta se mandan por llamada. Los modelos locales
# tienen menos memoria de contexto, por eso el fragmento es más pequeño.
# Gemini lee textos muy largos: casi cualquier acta cabe en UNA sola consulta, lo que ahorra cuota.
TAM_FRAGMENTO = 12000 if PROVIDER == "ollama" else (350000 if PROVIDER == "gemini" else 60000)


class ErrorIA(RuntimeError):
    pass


class LimiteMinuto(ErrorIA):
    """La IA está ocupada o se alcanzó el límite por minuto: conviene esperar un poco y reintentar."""


class CuotaAgotada(ErrorIA):
    """Se acabó la cuota gratuita del día en todos los modelos: el acta puede esperar en la cola."""


_modelo_fijo = os.getenv("GEMINI_MODEL", "")
_modelos: list[str] = []
# Uso del día (se reinicia solo). Cada modelo de Gemini tiene su propia cuota diaria gratuita:
# cuando uno se agota, se pasa al siguiente.
USO = {"fecha": "", "consultas": 0, "agotados": set(), "modelo": ""}


def _hoy_pacifico() -> str:
    # Las cuotas diarias de Gemini se renuevan a medianoche, hora del Pacífico (EE. UU.)
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() - 8 * 3600))


def _al_dia():
    if USO["fecha"] != _hoy_pacifico():
        USO.update(fecha=_hoy_pacifico(), consultas=0, agotados=set())


def modelos_gemini() -> list[str]:
    """Modelos en orden de uso: primero los «flash-lite» (más cuota gratuita), luego los «flash».
    Si se definió GEMINI_MODEL, va de primero."""
    global _modelos
    if _modelos:
        return _modelos
    try:
        r = requests.get(f"{GEMINI_URL}/models", params={"key": os.getenv("GEMINI_API_KEY", ""),
                                                          "pageSize": 1000}, timeout=30)
        r.raise_for_status()
    except requests.RequestException as e:
        raise ErrorIA(f"No se pudo consultar Gemini. Revise su GEMINI_API_KEY. Detalle: {e}") from e
    candidatos = []
    for m in r.json().get("models", []):
        nombre = m.get("name", "").removeprefix("models/")
        if ("generateContent" in m.get("supportedGenerationMethods", []) and "flash" in nombre
                and not any(x in nombre for x in ("image", "tts", "audio", "live", "exp", "thinking", "8b"))):
            version = [int(n) for n in re.findall(r"\d+", nombre.split("-flash")[0])] or [0]
            # orden: lite antes que flash; estables antes que preview; versión más nueva primero
            candidatos.append(("lite" not in nombre, "preview" in nombre, [-v for v in version], nombre))
    _modelos = [c[3] for c in sorted(candidatos)][:6]
    if _modelo_fijo:
        _modelos = [_modelo_fijo] + [m for m in _modelos if m != _modelo_fijo]
    if not _modelos:
        raise ErrorIA("Su clave de Gemini no tiene modelos 'flash' disponibles. Defina GEMINI_MODEL a mano.")
    return _modelos


def cuota_agotada_hoy() -> bool:
    _al_dia()
    return bool(_modelos) and len(USO["agotados"]) >= len(_modelos)


def modelo_gemini() -> str:
    _al_dia()
    for m in modelos_gemini():
        if m not in USO["agotados"]:
            return m
    return modelos_gemini()[0]


def _cuota_diaria(r) -> bool:
    t = r.text.lower()
    return "perday" in t.replace("_", "").replace(" ", "") or "per day" in t or "daily" in t


_RITMO = {"candado": threading.Lock(), "ultimo": 0.0}
CONSULTAS_POR_MINUTO = float(os.getenv("GEMINI_RPM", "8"))  # límite propio, por debajo del de Google


def _esperar_turno():
    """Reparte las consultas en el tiempo: como máximo GEMINI_RPM por minuto, aunque se lean varias actas a la vez."""
    intervalo = 60.0 / max(CONSULTAS_POR_MINUTO, 1)
    with _RITMO["candado"]:
        espera = _RITMO["ultimo"] + intervalo - time.time()
        if espera > 0:
            time.sleep(espera)
        _RITMO["ultimo"] = time.time()


def _post_gemini(cuerpo: dict) -> dict:
    """Envía la consulta. Si un modelo agotó su cuota del día, pasa al siguiente automáticamente."""
    _al_dia()
    for modelo in modelos_gemini():
        if modelo in USO["agotados"]:
            continue
        for intento in range(5):
            _esperar_turno()
            r = requests.post(f"{GEMINI_URL}/models/{modelo}:generateContent",
                              params={"key": os.getenv("GEMINI_API_KEY", "")}, json=cuerpo, timeout=600)
            if r.status_code == 429 and _cuota_diaria(r):
                USO["agotados"].add(modelo)
                break  # siguiente modelo
            if r.status_code in (429, 500, 503):
                time.sleep(min(10 * (intento + 1), 45))  # límite por minuto: esperar y reintentar
                continue
            if r.status_code == 404:
                break  # modelo retirado: siguiente
            if not r.ok:
                raise ErrorIA(f"Gemini respondió con error {r.status_code}: {r.text[:300]}")
            USO["consultas"] += 1
            USO["modelo"] = modelo
            return r.json()
        else:
            continue
    if len(USO["agotados"]) >= len(modelos_gemini()):
        raise CuotaAgotada("Se acabó por hoy la cuota gratuita de Gemini en todos los modelos. Se renueva entre la 1 y "
                      "las 2 de la madrugada (hora de Costa Rica).")
    raise LimiteMinuto("Gemini está muy ocupado o se alcanzó el límite por minuto. Espere unos minutos e intente de nuevo.")


def descripcion() -> str:
    if PROVIDER == "ollama":
        return f"Ollama · {OLLAMA_MODEL}"
    if PROVIDER == "gemini":
        return f"Google Gemini · {USO['modelo'] or _modelo_fijo or 'modelo automático'}"
    return f"Claude API · {ANTHROPIC_MODEL}"


def _gemini(prompt: str, json_mode: bool) -> str:
    cuerpo = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
              "generationConfig": {"temperature": 0}}
    if json_mode:
        cuerpo["generationConfig"]["responseMimeType"] = "application/json"
    datos = _post_gemini(cuerpo)
    try:
        return "".join(p.get("text", "") for p in datos["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError):
        raise ErrorIA(f"Gemini no devolvió texto: {str(datos)[:300]}")


def preguntar(prompt: str, json_mode: bool = False) -> str:
    """Envía un prompt y devuelve el texto de la respuesta."""
    if PROVIDER == "gemini":
        return _gemini(prompt, json_mode)
    if PROVIDER == "anthropic":
        try:
            import anthropic
        except ImportError as e:
            raise ErrorIA("Instale el paquete 'anthropic' (pip install anthropic).") from e
        cliente = anthropic.Anthropic()
        r = cliente.messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=8000,
            temperature=0,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")

    cuerpo = {
        "model": OLLAMA_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": 0, "num_ctx": OLLAMA_CTX},
    }
    if json_mode:
        cuerpo["format"] = "json"
    try:
        r = requests.post(f"{OLLAMA_HOST}/api/chat", json=cuerpo, timeout=900)
        r.raise_for_status()
    except requests.RequestException as e:
        raise ErrorIA(
            f"No se pudo hablar con Ollama en {OLLAMA_HOST}. ¿Está abierto y descargó el modelo "
            f"'{OLLAMA_MODEL}'? (ollama pull {OLLAMA_MODEL}). Detalle: {e}"
        ) from e
    return r.json()["message"]["content"]


def leer_imagenes(imagenes: list[bytes]) -> str:
    """Transcribe páginas escaneadas (JPEG) con la IA. Se usa cuando Tesseract no está disponible."""
    import base64
    instruccion = ("Transcribe fielmente todo el texto de estas páginas de un acta municipal, en orden, "
                   "sin comentarios ni resúmenes. Separa cada página con una línea en blanco.")
    if PROVIDER == "gemini":
        partes = [{"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(im).decode()}}
                  for im in imagenes] + [{"text": instruccion}]
        cuerpo = {"contents": [{"role": "user", "parts": partes}], "generationConfig": {"temperature": 0}}
        datos = _post_gemini(cuerpo)
        try:
            return "".join(p.get("text", "") for p in datos["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError):
            return ""
    if PROVIDER == "anthropic":
        import anthropic
        contenido = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                   "data": base64.b64encode(im).decode()}} for im in imagenes]
        contenido.append({"type": "text", "text": instruccion})
        r = anthropic.Anthropic().messages.create(model=ANTHROPIC_MODEL, max_tokens=8000,
                                                  messages=[{"role": "user", "content": contenido}])
        return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
    raise ErrorIA("El PDF es escaneado: instale Tesseract (ver README) para leerlo con Ollama.")


def preguntar_json(prompt: str) -> dict:
    texto = preguntar(prompt, json_mode=True)
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", texto, re.S)  # por si el modelo agregó texto alrededor
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    raise ErrorIA("La IA no devolvió un JSON válido. Intente de nuevo o use un modelo más grande.")
