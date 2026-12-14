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
TAM_FRAGMENTO = 12000 if PROVIDER == "ollama" else 60000


class ErrorIA(RuntimeError):
    pass


_modelo_gemini = os.getenv("GEMINI_MODEL", "")


def modelo_gemini() -> str:
    """Si no se indicó GEMINI_MODEL, busca el modelo 'flash' más reciente disponible para su clave."""
    global _modelo_gemini
    if _modelo_gemini:
        return _modelo_gemini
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
                and not any(x in nombre for x in ("lite", "image", "tts", "audio", "live", "exp", "thinking"))):
            version = [int(n) for n in re.findall(r"\d+", nombre.split("-flash")[0])] or [0]
            candidatos.append(("preview" not in nombre, version, nombre))  # prefiere versiones estables
    if not candidatos:
        raise ErrorIA("Su clave de Gemini no tiene modelos 'flash' disponibles. Defina GEMINI_MODEL a mano.")
    _modelo_gemini = max(candidatos)[2]
    return _modelo_gemini


def descripcion() -> str:
    if PROVIDER == "ollama":
        return f"Ollama · {OLLAMA_MODEL}"
    if PROVIDER == "gemini":
        return f"Google Gemini · {_modelo_gemini or 'modelo Flash automático'}"
    return f"Claude API · {ANTHROPIC_MODEL}"


def _gemini(prompt: str, json_mode: bool) -> str:
    cuerpo = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
              "generationConfig": {"temperature": 0}}
    if json_mode:
        cuerpo["generationConfig"]["responseMimeType"] = "application/json"
    url = f"{GEMINI_URL}/models/{modelo_gemini()}:generateContent"
    for intento in range(6):
        r = requests.post(url, params={"key": os.getenv("GEMINI_API_KEY", "")}, json=cuerpo, timeout=600)
        if r.status_code in (429, 500, 503):
            # Plan gratis: pocas consultas por minuto. Esperamos y reintentamos.
            time.sleep(min(15 * (intento + 1), 60))
            continue
        if not r.ok:
            raise ErrorIA(f"Gemini respondió con error {r.status_code}: {r.text[:300]}")
        datos = r.json()
        try:
            return "".join(p.get("text", "") for p in datos["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError):
            raise ErrorIA(f"Gemini no devolvió texto: {str(datos)[:300]}")
    raise ErrorIA("Se alcanzó el límite del plan gratuito de Gemini. Espere unos minutos o pruebe mañana.")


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
        url = f"{GEMINI_URL}/models/{modelo_gemini()}:generateContent"
        for intento in range(6):
            r = requests.post(url, params={"key": os.getenv("GEMINI_API_KEY", "")}, json=cuerpo, timeout=600)
            if r.status_code in (429, 500, 503):
                time.sleep(min(15 * (intento + 1), 60))
                continue
            if not r.ok:
                raise ErrorIA(f"Gemini respondió con error {r.status_code}: {r.text[:300]}")
            try:
                return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
            except (KeyError, IndexError):
                return ""
        raise ErrorIA("Se alcanzó el límite del plan gratuito de Gemini. Espere unos minutos e intente de nuevo.")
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
