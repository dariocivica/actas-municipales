"""Conexión con el modelo de lenguaje.

Por defecto usa Ollama (software libre, corre en su propia computadora y es gratis).
Opcionalmente usa la API de Claude (Anthropic) si define LLM_PROVIDER=anthropic.

Variables de entorno (o archivo .env):
    LLM_PROVIDER     ollama | anthropic          (por defecto: ollama)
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

PROVIDER = os.getenv("LLM_PROVIDER", "ollama").lower()
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:14b")
OLLAMA_CTX = int(os.getenv("OLLAMA_CTX", "16384"))
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")

# Cuántos caracteres del acta se mandan por llamada. Los modelos locales
# tienen menos memoria de contexto, por eso el fragmento es más pequeño.
TAM_FRAGMENTO = 12000 if PROVIDER == "ollama" else 60000


class ErrorIA(RuntimeError):
    pass


def descripcion() -> str:
    return f"Ollama · {OLLAMA_MODEL}" if PROVIDER == "ollama" else f"Claude API · {ANTHROPIC_MODEL}"


def preguntar(prompt: str, json_mode: bool = False) -> str:
    """Envía un prompt y devuelve el texto de la respuesta."""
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
