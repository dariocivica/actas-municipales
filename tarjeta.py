"""Imagen para historias de redes sociales (1080 × 1920) con la identidad de Cívica."""
import io
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).parent / "assets"
AZUL, VERDE, AMARILLO, NARANJA = "#0B3954", "#4A9C93", "#F3B14C", "#EB6E38"
AZUL_CLARO, TEXTO_SUAVE = "#2C6A8C", "#C9DBE6"
COLORES_BARRAS = [VERDE, AMARILLO, NARANJA, "#8CCBC2", "#F7CF8E"]
W, H = 1080, 1920


def _fuente(peso: str, tam: int):
    try:
        return ImageFont.truetype(str(ASSETS / "fonts" / f"Figtree-{peso}.ttf"), tam)
    except Exception:
        return ImageFont.load_default(size=tam)


def _ajustar(d, texto, peso, tam_max, ancho_max, tam_min=48):
    """Reduce el tamaño de letra hasta que el texto quepa en una o dos líneas."""
    tam = tam_max
    while tam >= tam_min:
        f = _fuente(peso, tam)
        lineas = textwrap.wrap(texto, width=max(6, int(ancho_max / (tam * 0.52))))
        if len(lineas) <= 2 and all(d.textlength(l, font=f) <= ancho_max for l in lineas):
            return f, lineas
        tam -= 6
    f = _fuente(peso, tam_min)
    return f, textwrap.wrap(texto, width=max(6, int(ancho_max / (tam_min * 0.52))))[:3]


def _arco(d, cx, base, r, grosor, color):
    """Arco en forma de «U» invertida, como los de la marca."""
    d.arc([cx - r, base - 2 * r + r, cx + r, base + r], start=180, end=360, fill=color, width=grosor)
    d.rectangle([cx - r, base, cx - r + grosor, H], fill=color)
    d.rectangle([cx + r - grosor, base, cx + r, H], fill=color)


def generar(canton: str, provincia: str, n_acuerdos: int, sesiones: int, pct_firme: int,
            temas: list[tuple[str, int]], periodo: str, url: str) -> bytes:
    img = Image.new("RGB", (W, H), AZUL)
    d = ImageDraw.Draw(img)
    m = 84

    # Arcos decorativos en la esquina inferior derecha
    _arco(d, 860, 1700, 150, 46, AZUL_CLARO)
    _arco(d, 1010, 1730, 140, 46, VERDE)
    _arco(d, 905, 1790, 100, 46, AMARILLO)

    # Logo
    logo = ASSETS / "civica_logo_blanco.png"
    if logo.exists():
        lg = Image.open(logo).convert("RGBA")
        lg.thumbnail((330, 120))
        img.paste(lg, (m, 110), lg)

    y = 300
    d.text((m, y), "¿QUÉ DECIDE EL CONCEJO MUNICIPAL DE", font=_fuente("SemiBold", 34), fill=TEXTO_SUAVE)
    y += 62
    f, lineas = _ajustar(d, canton, "ExtraBold", 150, W - 2 * m)
    for l in lineas:
        d.text((m, y), l, font=f, fill="white")
        y += int(f.size * 1.02)
    y += 14
    d.text((m, y), f"Provincia de {provincia}  ·  {periodo}", font=_fuente("Regular", 36), fill=TEXTO_SUAVE)
    y += 100

    # Indicadores
    caja_w = (W - 2 * m - 2 * 24) // 3
    for i, (valor, etiqueta) in enumerate([(f"{n_acuerdos}", "acuerdos"), (f"{sesiones}", "sesiones"),
                                           (f"{pct_firme}%", "en firme")]):
        x = m + i * (caja_w + 24)
        d.rounded_rectangle([x, y, x + caja_w, y + 210], radius=34, fill="white")
        fv = _fuente("ExtraBold", 84 if len(valor) <= 4 else 64)
        d.text((x + 34, y + 36), valor, font=fv, fill=AZUL)
        d.text((x + 34, y + 140), etiqueta, font=_fuente("SemiBold", 34), fill="#5A7184")
    y += 290

    # Temas principales: nombre a la izquierda, barra a la derecha
    d.text((m, y), "Temas principales", font=_fuente("ExtraBold", 52), fill="white")
    y += 100
    maximo = max([n for _, n in temas] or [1])
    col_nombre = 400
    x_barra = m + col_nombre + 20
    ancho_barra = W - m - 90 - x_barra
    ft = _fuente("SemiBold", 36)
    for i, (tema, n) in enumerate(temas[:5]):
        nombre = tema
        while d.textlength(nombre, font=ft) > col_nombre and len(nombre) > 4:
            nombre = nombre[:-2].rstrip() + "…" if not nombre.endswith("…") else nombre[:-2].rstrip() + "…"
        d.text((m, y), nombre, font=ft, fill="white")
        largo = max(int(ancho_barra * n / maximo), 20)
        d.rounded_rectangle([x_barra, y + 4, x_barra + largo, y + 40], radius=18,
                            fill=COLORES_BARRAS[i % len(COLORES_BARRAS)])
        d.text((x_barra + largo + 18, y - 2), str(n), font=_fuente("ExtraBold", 40), fill="white")
        y += 84

    # Pie
    d.text((m, H - 200), "Datos: actas municipales", font=_fuente("Regular", 30), fill=TEXTO_SUAVE)
    d.text((m, H - 160), "procesadas por Cívica", font=_fuente("Regular", 30), fill=TEXTO_SUAVE)
    fu = _fuente("SemiBold", 30)
    u = url.replace("https://", "").rstrip("/")
    while d.textlength(u, font=fu) > 640 and fu.size > 20:
        fu = _fuente("SemiBold", fu.size - 2)
    d.text((m, H - 110), u, font=fu, fill="white")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
