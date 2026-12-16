"""Informe del cantón en PDF, con la identidad de Cívica (reportlab, software libre)."""
import io
import re
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

import pandas as pd
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (CondPageBreak, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

ASSETS = Path(__file__).parent / "assets"
AZUL, VERDE, AMARILLO, NARANJA, AIRE = (colors.HexColor(c) for c in
                                        ("#0B3954", "#4A9C93", "#F3B14C", "#EB6E38", "#F3F3F3"))
GRIS = colors.HexColor("#5A7184")
LINEA = colors.HexColor("#E4E8EB")
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "set", "oct", "nov", "dic"]

# Tipografía Figtree (OFL); si no está, se usa Helvetica
try:
    for nombre, archivo in [("Figtree", "Figtree-Regular.ttf"), ("Figtree-SemiBold", "Figtree-SemiBold.ttf"),
                            ("Figtree-ExtraBold", "Figtree-ExtraBold.ttf")]:
        pdfmetrics.registerFont(TTFont(nombre, str(ASSETS / "fonts" / archivo)))
    pdfmetrics.registerFontFamily("Figtree", normal="Figtree", bold="Figtree-ExtraBold",
                                  italic="Figtree", boldItalic="Figtree-ExtraBold")
    F, FS, FB = "Figtree", "Figtree-SemiBold", "Figtree-ExtraBold"
except Exception:
    F, FS, FB = "Helvetica", "Helvetica-Bold", "Helvetica-Bold"

E = {
    "h2": ParagraphStyle("h2", fontName=FB, fontSize=15, leading=19, textColor=AZUL, spaceBefore=14, spaceAfter=6),
    "h3": ParagraphStyle("h3", fontName=FB, fontSize=12, leading=15, textColor=AZUL, spaceBefore=8, spaceAfter=3),
    "p": ParagraphStyle("p", fontName=F, fontSize=10, leading=14.5, textColor=AZUL, alignment=TA_LEFT),
    "pequeno": ParagraphStyle("pq", fontName=F, fontSize=8.5, leading=12, textColor=GRIS),
    "titulo_ac": ParagraphStyle("ta", fontName=FS, fontSize=10.5, leading=14, textColor=AZUL),
    "kpi_n": ParagraphStyle("kn", fontName=FB, fontSize=20, leading=23, textColor=AZUL),
    "kpi_t": ParagraphStyle("kt", fontName=F, fontSize=8.5, leading=11, textColor=GRIS),
    "vineta": ParagraphStyle("v", fontName=F, fontSize=10, leading=14.5, textColor=AZUL, leftIndent=12,
                             bulletIndent=2),
}


def _md(texto: str) -> str:
    """Convierte **negrita** de Markdown a etiquetas de reportlab, escapando el resto."""
    t = escape(str(texto))
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)


def _arcos(c, x, y, s):
    """Dibuja los tres arcos de la marca con esquina inferior izquierda en (x, y) y escala s."""
    c.saveState()
    c.setLineCap(0)
    for col, cx, r, w in [(colors.HexColor("#2C6A8C"), 1.30, 0.90, 0.22), (VERDE, 2.35, 0.85, 0.22),
                          (AMARILLO, 1.57, 0.62, 0.22)]:
        c.setStrokeColor(col)
        c.setLineWidth(w * s)
        p = c.beginPath()
        p.moveTo(x + (cx - r) * s, y)
        p.lineTo(x + (cx - r) * s, y + 0.5 * s)
        p.arcTo(x + (cx - r) * s, y + (0.5 - r) * s, x + (cx + r) * s, y + (0.5 + r) * s, startAng=180, extent=-180)
        p.lineTo(x + (cx + r) * s, y)
        c.drawPath(p, stroke=1, fill=0)
    c.restoreState()


def _fecha_larga(f: str) -> str:
    try:
        a, m, d = f.split("-")
        return f"{int(d)} {MESES[int(m) - 1]} {a}"
    except Exception:
        return f or "s. f."


NO_OBLIGATORIOS = {"Alcaldía", "Vicealcaldía"}
GRUPOS = [("Regiduría propietaria", "regidurías propietarias", "Regidurías propietarias"),
          ("Regiduría suplente", "regidurías suplentes", "Regidurías suplentes"),
          ("Sindicatura propietaria", "sindicaturas propietarias", "Sindicaturas propietarias"),
          ("Sindicatura suplente", "sindicaturas suplentes", "Sindicaturas suplentes")]


def _color_pct(p: float):
    return VERDE if p >= 0.8 else (AMARILLO if p >= 0.6 else NARANJA)


def _seccion_asistencia(R: pd.DataFrame, ses: int, ancho: float) -> list:
    """Cifras por grupo y una fila por persona con su barra y porcentaje. La alcaldía va aparte."""
    h = [CondPageBreak(9 * cm), Paragraph("Asistencia al concejo municipal", E["h2"]),
         Paragraph(f"{ses} sesiones con lista de asistencia. Presente incluye a suplentes que sustituyeron a una "
                   "persona propietaria. La alcaldía y la vicealcaldía no están obligadas a asistir.", E["pequeno"]),
         Spacer(1, 6)]
    # Cifras por grupo
    cifras = []
    for cargo, etq, _ in GRUPOS:
        g = R[R.cargo == cargo]
        if len(g) and g.sesiones.sum():
            cifras.append((f"{round(100 * g.presente.sum() / g.sesiones.sum())} %", etq))
    if cifras:
        cifras = cifras[:4]
        t = Table([[Paragraph(n, E["kpi_n"]) for n, _ in cifras],
                   [Paragraph(f"asistencia de {e}", E["kpi_t"]) for _, e in cifras]],
                  colWidths=[ancho / len(cifras)] * len(cifras))
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), AIRE), ("LEFTPADDING", (0, 0), (-1, -1), 10),
                               ("TOPPADDING", (0, 0), (-1, 0), 9), ("BOTTOMPADDING", (0, -1), (-1, -1), 9),
                               ("LINEAFTER", (0, 0), (-2, -1), 3, colors.white)]))
        h += [t, Spacer(1, 8)]
    ancho_barra = ancho * 0.3
    estilo_g = ParagraphStyle("ga", parent=E["pequeno"], fontName=FB, textColor=VERDE, fontSize=8.5)

    def tabla(filas):
        t = Table(filas, colWidths=[ancho * 0.48, ancho_barra + 8, ancho * 0.22 - 8])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINEA),
                               ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                               ("LEFTPADDING", (0, 0), (-1, -1), 2)]))
        return t
    for cargo, _, titulo in GRUPOS:
        g = R[R.cargo == cargo].sort_values("pct", ascending=False)
        if g.empty:
            continue
        filas = []
        for r in g.itertuples():
            d = Drawing(ancho_barra, 10)
            d.add(Rect(0, 1, ancho_barra, 8, fillColor=AIRE, strokeColor=None, rx=3, ry=3))
            d.add(Rect(0, 1, max(ancho_barra * r.pct, 2), 8, fillColor=_color_pct(r.pct), strokeColor=None,
                       rx=3, ry=3))
            nota = f" <font color='#5A7184'>· {escape(r.nota)}</font>" if r.nota else ""
            filas.append([Paragraph(f"{escape(r.persona)}{nota}", E["p"]), d,
                          Paragraph(f"<b>{round(100 * r.pct)} %</b> <font color='#5A7184'>· {r.presente} de "
                                    f"{r.sesiones}</font>", E["p"])])
        h.append(KeepTogether([Paragraph(titulo.upper(), estilo_g), tabla(filas), Spacer(1, 6)]))
    al = R[R.cargo.isin(NO_OBLIGATORIOS)]
    if len(al):
        filas = [[Paragraph(f"{escape(r.persona)} <font color='#5A7184'>· {escape(r.cargo)}</font>", E["p"]), "",
                  Paragraph(f"<font color='#5A7184'>asistió a {r.presente} de {r.sesiones}</font>", E["p"])]
                 for r in al.itertuples()]
        h.append(KeepTogether([Paragraph("ALCALDÍA Y VICEALCALDÍA · ASISTENCIA NO OBLIGATORIA", estilo_g),
                               tabla(filas)]))
    return h


def generar(canton: str, provincia: str, P: pd.DataFrame, resto: pd.DataFrame, periodo: str,
            colores_tema: dict, analisis: str | None = None, incluir_acuerdos: bool = False,
            asistencia: pd.DataFrame | None = None, sesiones_asistencia: int = 0) -> bytes:
    buf = io.BytesIO()
    W, H = letter
    margen = 1.8 * cm

    def primera(c, doc):
        c.saveState()
        c.setFillColor(AZUL)
        c.rect(0, H - 6.4 * cm, W, 6.4 * cm, stroke=0, fill=1)
        _arcos(c, W - 7.2 * cm, H - 6.4 * cm, 2.6 * cm)
        logo = ASSETS / "civica_logo_blanco.png"
        if logo.exists():
            c.drawImage(str(logo), margen, H - 1.9 * cm, width=3.6 * cm, height=0.72 * cm, mask="auto")
        c.setFillColor(colors.HexColor("#D5E3EC"))
        c.setFont(FS, 10)
        c.drawString(margen, H - 2.9 * cm, "INFORME DE ACUERDOS MUNICIPALES")
        c.setFillColor(colors.white)
        c.setFont(FB, 30)
        c.drawString(margen, H - 4.15 * cm, canton)
        c.setFont(F, 11)
        c.setFillColor(colors.HexColor("#D5E3EC"))
        c.drawString(margen, H - 4.95 * cm, f"Provincia de {provincia}  ·  {periodo}")
        c.drawString(margen, H - 5.55 * cm, f"Generado el {_fecha_larga(date.today().isoformat())}")
        pie(c, doc)
        c.restoreState()

    def siguientes(c, doc):
        c.saveState()
        logo = ASSETS / "civica_logo.png"
        if logo.exists():
            c.drawImage(str(logo), margen, H - 1.35 * cm, width=2.6 * cm, height=0.52 * cm, mask="auto")
        c.setFont(FS, 9)
        c.setFillColor(GRIS)
        c.drawRightString(W - margen, H - 1.15 * cm, f"Informe de acuerdos · {canton}")
        c.setStrokeColor(LINEA)
        c.line(margen, H - 1.6 * cm, W - margen, H - 1.6 * cm)
        pie(c, doc)
        c.restoreState()

    def pie(c, doc):
        c.setFont(F, 8)
        c.setFillColor(GRIS)
        c.drawString(margen, 1.0 * cm, "Cívica · civicacr.com · Acuerdos extraídos con IA: verifique con el acta original.")
        c.drawRightString(W - margen, 1.0 * cm, f"Página {doc.page}")

    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=margen, rightMargin=margen,
                            topMargin=2.2 * cm, bottomMargin=1.8 * cm,
                            title=f"Informe de acuerdos municipales · {canton}", author="Cívica")
    ancho = W - 2 * margen
    h = [Spacer(1, 5.0 * cm)]

    # Indicadores
    sesiones = P[["sesion", "acta_id"]].drop_duplicates().shape[0]
    firmes = f"{round(100 * P.firme.mean()) if len(P) else 0}%"
    validos = P[P.tema != "Sin clasificar"]
    principal = validos.tema.value_counts().index[0] if len(validos) else "—"
    fechas = P.fecha[P.fecha.str.match(r"^\d{4}-\d{2}-\d{2}$", na=False)]
    rango = f"{_fecha_larga(fechas.min())} – {_fecha_larga(fechas.max())}" if len(fechas) else "sin fechas"
    kp = [[Paragraph(str(len(P)), E["kpi_n"]), Paragraph(str(sesiones), E["kpi_n"]),
           Paragraph(firmes, E["kpi_n"]), Paragraph(escape(principal), ParagraphStyle("kp2", parent=E["kpi_n"], fontSize=12, leading=15))],
          [Paragraph("acuerdos", E["kpi_t"]), Paragraph("sesiones analizadas", E["kpi_t"]),
           Paragraph("acuerdos en firme", E["kpi_t"]), Paragraph("tema más frecuente", E["kpi_t"])]]
    t = Table(kp, colWidths=[ancho / 4] * 4)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), AIRE), ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, 0), 10),
                           ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
                           ("LINEAFTER", (0, 0), (-2, -1), 3, colors.white)]))
    h += [t, Spacer(1, 4), Paragraph(f"Sesiones con fecha entre {rango}.", E["pequeno"])]

    # Temas
    h.append(Paragraph("¿Sobre qué decide el concejo?", E["h2"]))
    conteo = P.tema.value_counts()
    maxv = max(conteo.max(), 1) if len(conteo) else 1
    filas = []
    for tema, n in conteo.items():
        d = Drawing(ancho * 0.5, 12)
        d.add(Rect(0, 1, max(ancho * 0.5 * n / maxv, 2), 10, fillColor=colors.HexColor(colores_tema.get(tema, "#B9C3CB")),
                   strokeColor=None, rx=3, ry=3))
        filas.append([Paragraph(escape(tema), E["p"]), d,
                      Paragraph(f"<b>{n}</b>  <font color='#5A7184'>{100 * n / len(P):.0f}%</font>", E["p"])])
    if filas:
        t = Table(filas, colWidths=[ancho * 0.32, ancho * 0.52, ancho * 0.16])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINEA),
                               ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        h.append(t)

    # Comparación con el resto del país
    if len(resto):
        h.append(Paragraph("Comparado con el resto del país", E["h2"]))
        h.append(Paragraph("Peso de cada tema en los acuerdos de este cantón y en los de los demás cantones cargados. "
                           "La diferencia se expresa en puntos porcentuales.", E["pequeno"]))
        pc = P.tema.value_counts(normalize=True) * 100
        pr = resto.tema.value_counts(normalize=True) * 100
        idx = pc.index.union(pr.index)
        comp = pd.DataFrame({"c": pc.reindex(idx).fillna(0), "r": pr.reindex(idx).fillna(0)})
        comp["d"] = comp.c - comp.r
        comp = comp.sort_values("d", ascending=False)
        filas = [[Paragraph("<b>Tema</b>", E["p"]), Paragraph(f"<b>{escape(canton)}</b>", E["p"]),
                  Paragraph("<b>Resto del país</b>", E["p"]), Paragraph("<b>Diferencia</b>", E["p"])]]
        for tema, r in comp.iterrows():
            col = "#EB6E38" if r.d > 0.5 else ("#4A9C93" if r.d < -0.5 else "#5A7184")
            filas.append([Paragraph(escape(tema), E["p"]), Paragraph(f"{r.c:.0f}%", E["p"]),
                          Paragraph(f"{r.r:.0f}%", E["p"]),
                          Paragraph(f"<font color='{col}'><b>{r.d:+.0f} pts</b></font>", E["p"])])
        t = Table(filas, colWidths=[ancho * 0.4, ancho * 0.2, ancho * 0.2, ancho * 0.2], repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), AIRE), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINEA),
                               ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        h.append(t)

    # Acuerdos por mes
    m = P[P.fecha.str.match(r"^\d{4}-\d{2}", na=False)].fecha.str[:7].value_counts().sort_index()
    if len(m) > 1:
        titulo_mes = Paragraph("Acuerdos por mes", E["h2"])
        alto = 3.6 * cm
        d = Drawing(ancho, alto + 18)
        paso = ancho / len(m)
        mv = max(m.max(), 1)
        for i, (mes, n) in enumerate(m.items()):
            bh = (alto - 14) * n / mv
            d.add(Rect(i * paso + paso * 0.15, 16, paso * 0.7, max(bh, 1), fillColor=VERDE, strokeColor=None, rx=2, ry=2))
            d.add(String(i * paso + paso / 2, 18 + bh + 2, str(n), fontName=FS, fontSize=7.5, fillColor=AZUL,
                         textAnchor="middle"))
            a, mm = mes.split("-")
            if len(m) <= 18 or i % 2 == 0:
                d.add(String(i * paso + paso / 2, 4, f"{MESES[int(mm) - 1]} {a[2:]}", fontName=F, fontSize=7,
                             fillColor=GRIS, textAnchor="middle"))
        h.append(KeepTogether([titulo_mes, d]))

    # Asistencia de las personas integrantes del concejo
    if asistencia is not None and len(asistencia):
        h += _seccion_asistencia(asistencia, sesiones_asistencia, ancho)

    # Análisis con IA (si se generó en la aplicación)
    if analisis:
        h.append(Paragraph("Análisis", E["h2"]))
        h.append(Paragraph("Texto redactado con inteligencia artificial a partir de los acuerdos; revíselo antes de "
                           "usarlo públicamente.", E["pequeno"]))
        for linea in analisis.splitlines():
            l = linea.strip()
            if not l:
                continue
            if l.startswith("#"):
                h.append(Paragraph(_md(l.lstrip("#").strip()), E["h3"]))
            elif l[:2] in ("- ", "* ", "• "):
                h.append(Paragraph(_md(l[2:]), E["vineta"], bulletText="•"))
            else:
                h.append(Paragraph(_md(l), E["p"]))

    # Lista de acuerdos (solo si la persona la pide)
    if incluir_acuerdos:
        h.append(Paragraph(f"Acuerdos ({len(P)})", E["h2"]))
        lista = P.sort_values(["fecha", "numero"], ascending=[False, True]).head(300)
        for r in lista.itertuples():
            color = colores_tema.get(r.tema, "#B9C3CB")
            tema_txt = r.tema + (f" › {r.subtema}" if r.subtema else "")
            meta = " · ".join(x for x in [_fecha_larga(r.fecha), r.sesion, f"Acuerdo {r.numero}" if r.numero else "",
                                          r.votacion, "en firme" if r.firme else ""] if x)
            texto = (r.texto or "")[:700] + ("…" if len(r.texto or "") > 700 else "")
            bloque = [Paragraph(escape(r.titulo), E["titulo_ac"]),
                      Paragraph(f"<font name='ZapfDingbats' color='{color}'>n</font>  {escape(tema_txt)}  ·  {escape(meta)}", E["pequeno"])]
            if texto and texto.strip() != r.titulo.strip():
                bloque.append(Paragraph(escape(texto), E["p"]))
            bloque.append(Spacer(1, 7))
            h.append(KeepTogether(bloque))
        if len(P) > 300:
            h.append(Paragraph(f"Se muestran los 300 acuerdos más recientes de {len(P)}.", E["pequeno"]))

    else:
        h.append(Spacer(1, 6))
        h.append(Paragraph(f"Este informe resume {len(P)} acuerdos. La lista completa, con el texto de cada acuerdo, "
                           "se puede consultar y descargar en la plataforma.", E["pequeno"]))
    h.append(Spacer(1, 10))
    h.append(Paragraph("Nota metodológica", E["h3"]))
    h.append(Paragraph("Los acuerdos se identificaron y clasificaron automáticamente con inteligencia artificial a "
                       "partir de las actas del Concejo Municipal, usando el tesauro temático de Cívica. Puede haber "
                       "omisiones o errores de clasificación: consulte siempre el acta original.", E["pequeno"]))
    doc.build(h, onFirstPage=primera, onLaterPages=siguientes)
    return buf.getvalue()
