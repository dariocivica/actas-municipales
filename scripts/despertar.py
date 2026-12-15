"""Abre la plataforma en un navegador invisible. Si Streamlit la puso a dormir, pulsa el botón para despertarla.

Al cargar, la aplicación consulta la base de datos, lo que también mantiene activo el proyecto de Supabase.
Lo ejecuta GitHub Actions (archivo .github/workflows/despertador.yml).
"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

URL = os.getenv("APP_URL", "https://acuerdosmunicipalescostarica.streamlit.app/")
TEXTO_APP = "Acuerdos municipales"


def cargada(pagina) -> bool:
    """La aplicación corre dentro de un marco (iframe); buscamos su título en todos los marcos."""
    for marco in pagina.frames:
        try:
            if marco.get_by_text(TEXTO_APP, exact=False).count() > 0:
                return True
        except Exception:
            pass
    return False


with sync_playwright() as p:
    navegador = p.chromium.launch()
    pagina = navegador.new_page()
    print(f"Visitando {URL}")
    pagina.goto(URL, timeout=120_000)
    pagina.wait_for_timeout(8_000)

    boton = pagina.get_by_role("button", name="Yes, get this app back up")
    if boton.count() > 0:
        print("La aplicación estaba dormida: despertándola…")
        boton.first.click()

    inicio = time.time()
    while time.time() - inicio < 240:
        if cargada(pagina):
            print("✅ La plataforma está despierta y cargó correctamente.")
            navegador.close()
            sys.exit(0)
        pagina.wait_for_timeout(5_000)

    print("⚠️ La plataforma no terminó de cargar en 4 minutos. Revísela manualmente.")
    navegador.close()
    sys.exit(1)
