"""Ajustes para que la aplicación use menos memoria (el servidor gratuito de Streamlit tiene un límite).

- Los textos de las tablas se guardan como texto normal de Python y no en el formato de pyarrow: así, al filtrar o
  copiar una tabla, los textos se comparten en vez de duplicarse.
- Después de cada clic se devuelve al sistema la memoria que quedó libre.
"""
import ctypes
import os

os.environ.setdefault("ARROW_DEFAULT_MEMORY_POOL", "system")  # pyarrow no se queda con memoria de más

import pandas as pd

try:
    pd.set_option("future.infer_string", False)
except Exception:
    pass

try:
    _LIBC = ctypes.CDLL("libc.so.6")
    _LIBC.mallopt(-8, 2)  # M_ARENA_MAX = 2: menos «bolsas» de memoria separadas entre hilos
except Exception:
    _LIBC = None


def liberar() -> None:
    """Devuelve al sistema la memoria libre (Linux)."""
    if _LIBC is not None:
        try:
            _LIBC.malloc_trim(0)
        except Exception:
            pass
