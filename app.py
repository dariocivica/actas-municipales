"""Acuerdos municipales por cantón — Cívica.

Aplicación web (Streamlit) que lee actas de concejos municipales, extrae los acuerdos con IA,
los clasifica con un tesauro propio y permite analizarlos por cantón.

Ejecutar:  streamlit run app.py
"""
import html
import io
import json
import os
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

# En la nube, las claves vienen de los "secrets" de Streamlit: las pasamos al entorno
# antes de importar los módulos que las leen.
try:
    for _k, _v in st.secrets.items():
        if isinstance(_v, (str, int, float)):
            os.environ[_k] = str(_v)
except Exception:  # sin archivo de secrets (uso local)
    pass

import almacen
import consulta
import extractor
import ia
import informe
import tesauro as tz
from cantones import CANTONES, PROVINCIAS, norm, provincia_de

BASE = Path(__file__).parent
ASSETS = BASE / "assets"
RUTA_TESAURO = BASE / "tesauro.txt"
RUTA_GEOJSON = BASE / "datos" / "cantones.geojson"
RUTA_GEO_INCLUIDO = BASE / "cantones_cr.geojson"

# ------------------------------------------------------------------ Identidad Cívica
AZUL, VERDE, AMARILLO, NARANJA, AIRE = "#0B3954", "#4A9C93", "#F3B14C", "#EB6E38", "#F3F3F3"
GRIS_TEXTO, LINEA = "#5A7184", "#E4E8EB"
PALETA = [AZUL, VERDE, AMARILLO, NARANJA, "#5B86A3", "#8CCBC2", "#F7CF8E", "#F4A07C",
          "#2C5F7F", "#2E7A71", "#C78A2C", "#B8542A"]
ESCALA = [[0, "#EEF5F4"], [0.45, VERDE], [1, AZUL]]
SIN_COLOR = "#B9C3CB"

pio.templates["civica"] = go.layout.Template(layout=dict(
    font=dict(family="Figtree, sans-serif", color=AZUL, size=14),
    colorway=PALETA, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    xaxis=dict(gridcolor=LINEA, zeroline=False, linecolor=LINEA),
    yaxis=dict(gridcolor=LINEA, zeroline=False, linecolor=LINEA),
    hoverlabel=dict(font_family="Figtree, sans-serif", bgcolor="white", bordercolor=LINEA),
    legend=dict(title_text="", orientation="h", y=-0.15),
    margin=dict(l=0, r=0, t=10, b=0),
    dragmode=False,
))
pio.templates.default = "plotly_white+civica"

st.set_page_config(page_title="Acuerdos municipales · Cívica", page_icon=str(ASSETS / "civica_marca.png"),
                   layout="wide", initial_sidebar_state="auto")
try:
    st.logo(str(ASSETS / "civica_logo.png"), icon_image=str(ASSETS / "civica_marca.png"), size="large",
            link="https://civicacr.com")
except Exception:
    pass

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Figtree:wght@400;500;600;700;800&display=swap');
html, body, .stApp, [class*="css"], button, input, textarea, select, .stMarkdown {{ font-family: 'Figtree', sans-serif; }}
.block-container {{ padding-top: 1.4rem; max-width: 1280px; }}
h1, h2, h3, h4 {{ font-family: 'Figtree', sans-serif; font-weight: 800 !important; color: {AZUL}; letter-spacing: -.01em; }}
section[data-testid="stSidebar"] {{ background: {AIRE}; }}
section[data-testid="stSidebar"] h3 {{ font-size: 1.05rem; }}

.hero {{ position: relative; overflow: hidden; background: {AZUL}; color: #fff; border-radius: 26px;
        padding: 34px 38px 36px; margin: 0 0 18px; min-height: 190px; }}
.hero h1 {{ color: #fff !important; font-size: clamp(28px, 4vw, 46px); line-height: 1.04; margin: 0 0 10px;
           max-width: 15ch; padding: 0; }}
.hero p {{ color: #D5E3EC; font-size: 17px; max-width: 54ch; margin: 0 0 16px; line-height: 1.5; }}
.hero .chip {{ display: inline-block; background: rgba(255,255,255,.12); color: #fff; border-radius: 999px;
              padding: 5px 12px; font-size: 13px; margin: 0 6px 6px 0; }}
.hero svg {{ position: absolute; right: -10px; bottom: -6px; width: min(42%, 400px); height: auto; }}
@media (max-width: 760px) {{ .hero svg {{ opacity: .35; width: 70%; }} }}

.kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: 14px; margin: 4px 0 20px; }}
.kpi {{ background: #fff; border: 1px solid {LINEA}; border-radius: 20px; padding: 16px 18px; }}
.kpi .ico {{ width: 38px; height: 38px; border-radius: 12px; display: grid; place-items: center;
            font-size: 18px; margin-bottom: 10px; }}
.kpi b {{ display: block; font-size: 30px; font-weight: 800; line-height: 1.1; color: {AZUL}; overflow-wrap: anywhere; }}
.kpi b.txt {{ font-size: 19px; line-height: 1.25; }}
.kpi span {{ color: {GRIS_TEXTO}; font-size: 14px; }}

.feed .item {{ padding: 12px 0; border-bottom: 1px solid #EEF1F3; }}
.feed .item:last-child {{ border-bottom: 0; }}
.feed .t {{ font-weight: 600; color: {AZUL}; line-height: 1.35; }}
.feed .m {{ color: {GRIS_TEXTO}; font-size: 13px; margin-top: 4px; }}
.pill {{ display: inline-block; border-radius: 999px; padding: 2px 10px; font-size: 12px; font-weight: 600;
        margin-right: 6px; }}

.perfil {{ background: {AIRE}; border-radius: 22px; padding: 22px 26px; margin-bottom: 16px; }}
.perfil h2 {{ margin: 0; font-size: 32px; }}
.perfil .prov {{ color: {GRIS_TEXTO}; font-size: 15px; }}

.paso {{ display: flex; gap: 14px; align-items: flex-start; margin: 10px 0; }}
.paso .n {{ flex: none; width: 34px; height: 34px; border-radius: 50%; display: grid; place-items: center;
           color: #fff; font-weight: 800; }}

.stTabs [data-baseweb="tab-list"] {{ gap: 4px; flex-wrap: wrap; }}
.stTabs [data-baseweb="tab"] p {{ font-weight: 600; font-size: 15px; color: {GRIS_TEXTO}; }}
.stTabs [aria-selected="true"] p {{ color: {AZUL} !important; font-weight: 800; }}
.stTabs [data-baseweb="tab-highlight"] {{ background-color: {NARANJA} !important; height: 3px; border-radius: 3px; }}
.stButton button, .stDownloadButton button {{ border-radius: 999px; font-weight: 600; }}
[data-testid="stVerticalBlockBorderWrapper"] {{ border-radius: 20px; }}
.pie {{ color: {GRIS_TEXTO}; font-size: 13px; text-align: center; margin: 30px 0 10px; }}
.solo-movil {{ display: none; }}
[data-testid="stDataFrame"], [data-testid="stDataEditor"] {{ max-width: 100%; }}

/* Tabletas */
@media (max-width: 900px) {{
  .hero {{ padding: 26px 26px 28px; }}
  .hero svg {{ width: 46%; opacity: .55; }}
}}
/* Teléfonos */
@media (max-width: 640px) {{
  .block-container {{ padding: 0.8rem 0.9rem 2rem !important; }}
  .hero {{ border-radius: 20px; padding: 22px 20px 24px; min-height: 0; margin-bottom: 12px; }}
  .hero h1 {{ font-size: 28px; max-width: none; }}
  .hero p {{ font-size: 15px; margin-bottom: 12px; }}
  .hero .chip {{ font-size: 12px; padding: 4px 10px; }}
  .hero svg {{ width: 55%; right: -20px; bottom: -10px; opacity: .25; }}
  .solo-movil {{ display: block; background: {AIRE}; border-radius: 14px; padding: 10px 14px; font-size: 14px;
                 margin: 0 0 12px; color: {AZUL}; }}
  .kpis {{ grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-bottom: 14px; }}
  .kpi {{ padding: 12px 14px; border-radius: 16px; }}
  .kpi .ico {{ width: 32px; height: 32px; font-size: 16px; margin-bottom: 6px; }}
  .kpi b {{ font-size: 24px; }}
  .kpi b.txt {{ font-size: 16px; }}
  .kpi span {{ font-size: 13px; }}
  .perfil {{ padding: 16px 18px; border-radius: 18px; }}
  .perfil h2 {{ font-size: 26px; }}
  .stTabs [data-baseweb="tab"] p {{ font-size: 14px; }}
  .stTabs [role="tablist"], .stTabs [data-baseweb="tab-list"] {{ flex-wrap: wrap !important; overflow: visible !important;
                                                                 row-gap: 2px; }}
  .stTabs [data-baseweb="tab-highlight"] {{ display: none; }}
  .stTabs [aria-selected="true"] {{ border-bottom: 3px solid {AZUL} !important; }}
  .stTabs button[aria-label*="scroll"], .stTabs [data-testid="stTabsScrollButton"] {{ display: none !important; }}
  h3 {{ font-size: 1.3rem !important; }}
  h4 {{ font-size: 1.1rem !important; }}
  [data-testid="stVerticalBlockBorderWrapper"] {{ border-radius: 16px; }}
}}
</style>
""", unsafe_allow_html=True)

esc = html.escape

# Arcos de la marca, para la cabecera
ARCOS = f"""<svg viewBox="0 0 400 230" aria-hidden="true">
<path d="M40 230 V150 A90 90 0 0 1 220 150 V230" fill="none" stroke="#2C6A8C" stroke-width="22" stroke-linecap="butt"/>
<path d="M150 230 V170 A85 85 0 0 1 320 170 V230" fill="none" stroke="{VERDE}" stroke-width="22"/>
<path d="M95 230 V200 A62 62 0 0 1 219 200 V230" fill="none" stroke="{AMARILLO}" stroke-width="22"/>
<path d="M219 230 V200 A62 62 0 0 0 205 160" fill="none" stroke="{NARANJA}" stroke-width="22"/>
<path d="M260 230 V120 A70 70 0 0 1 400 120 V230" fill="none" stroke="rgba(255,255,255,.10)" stroke-width="22"/>
</svg>"""


def tarjetas(items):
    """items: [(icono, valor, etiqueta, color)]"""
    html_ = "".join(
        f'<div class="kpi"><div class="ico" style="background:{c}22;color:{c}">{i}</div>'
        f'<b class="{"txt" if isinstance(v, str) and len(v) > 8 else ""}">{esc(str(v))}</b><span>{esc(e)}</span></div>'
        for i, v, e, c in items)
    st.markdown(f'<div class="kpis">{html_}</div>', unsafe_allow_html=True)


def pill(texto, color):
    return f'<span class="pill" style="background:{color}22;color:{AZUL}">{esc(texto)}</span>'


# ------------------------------------------------------------------ Acceso por usuarios y roles
CLAVE_MAESTRA = os.getenv("APP_PASSWORD", "")  # acceso de emergencia: usuario «admin» + esta contraseña
PERMISOS = {"admin": {"ia", "editar", "usuarios"}, "editor": {"ia", "editar"}}
DESCRIPCION_ROLES = {
    "admin": "Todo lo del Editor, más crear y administrar usuarios y ver la bitácora.",
    "editor": "Cargar y borrar actas, editar el tesauro, reclasificar, corregir temas y usar la IA sin límite.",
}
HAY_USUARIOS = False  # se actualiza al leer la base de datos


def usuario_actual():
    return st.session_state.get("usuario")


def modo_abierto() -> bool:
    """Uso local sin contraseña ni usuarios: todo queda abierto."""
    return not CLAVE_MAESTRA and not HAY_USUARIOS


def puede(permiso: str) -> bool:
    if modo_abierto():
        return True
    u = usuario_actual()
    return bool(u) and permiso in PERMISOS.get(u["rol"], set())


def quien() -> str:
    u = usuario_actual()
    return u["usuario"] if u else "local"


def nombre_rol(rol: str) -> str:
    return almacen.ROLES.get(rol, rol)


def texto_tesauro() -> str:
    guardado = almacen.leer_config("tesauro")
    if guardado is not None:
        return guardado
    return RUTA_TESAURO.read_text(encoding="utf-8") if RUTA_TESAURO.exists() else ""


# ------------------------------------------------------------------ Datos (con aviso amable si falla)
try:
    df = almacen.acuerdos_df()
    terminos = tz.parsear(texto_tesauro())
    HAY_USUARIOS = not almacen.usuarios_df().empty
except Exception as e:
    st.markdown(f'<div class="hero"><h1>Acuerdos municipales</h1><p>No se pudo conectar con la base de datos.</p>{ARCOS}</div>',
                unsafe_allow_html=True)
    detalle = str(e).splitlines()[0][:300]
    st.error("**No se pudo conectar con la base de datos.** Revise la línea `DATABASE_URL` en los *Secrets* "
             "(sobre todo la contraseña) y reinicie la aplicación con **Reboot app**.")
    st.code(detalle, language=None)
    st.stop()

df["anio"] = df["fecha"].fillna("").str[:4]
orden_temas = df.tema.value_counts().index.tolist()
COLOR_TEMA = {t: PALETA[i % len(PALETA)] for i, t in enumerate([t for t in orden_temas if t != tz.SIN_CLASIFICAR])}
COLOR_TEMA[tz.SIN_CLASIFICAR] = SIN_COLOR


def color_tema(t):
    return COLOR_TEMA.get(t, SIN_COLOR)


# ------------------------------------------------------------------ Barra lateral: filtros y acceso
with st.sidebar:
    st.markdown("### Filtros")
    if df.empty:
        st.caption("Los filtros aparecen cuando haya acuerdos cargados.")
        prov = cant = tema = anio = "Todos"
        q = ""
    else:
        prov = st.selectbox("Provincia", ["Todas"] + [p for p in PROVINCIAS if p in set(df.provincia)])
        base_p = df if prov == "Todas" else df[df.provincia == prov]
        cant = st.selectbox("Cantón", ["Todos"] + sorted(base_p.canton.unique(), key=norm))
        tema = st.selectbox("Tema", ["Todos"] + sorted(df.tema.unique(), key=norm))
        anios = sorted([a for a in df.anio.unique() if a.isdigit()], reverse=True)
        anio = st.selectbox("Año", ["Todos"] + anios)
        q = st.text_input("Buscar palabras", placeholder="Ej.: puente, patente, agua")

    st.divider()
    st.markdown("### Acceso del equipo")
    u = usuario_actual()
    if modo_abierto():
        st.caption("Modo local sin usuarios: todas las funciones están abiertas.")
    elif u:
        st.success(f"**{u['nombre']}**  \n{nombre_rol(u['rol'])}", icon=":material/verified_user:")
        if u["usuario"] != "admin" or HAY_USUARIOS and u.get("de_base"):
            with st.expander("Cambiar mi contraseña"):
                with st.form("mi_clave", clear_on_submit=True, border=False):
                    actual = st.text_input("Contraseña actual", type="password")
                    nueva = st.text_input("Nueva contraseña (mínimo 8 caracteres)", type="password")
                    if st.form_submit_button("Cambiar", width="stretch"):
                        if not almacen.verificar(u["usuario"], actual):
                            st.error("La contraseña actual no es correcta.")
                        else:
                            try:
                                almacen.cambiar_clave(u["usuario"], nueva)
                                almacen.registrar(u["usuario"], "Cambió su contraseña")
                                st.success("Contraseña cambiada.")
                            except ValueError as e:
                                st.error(str(e))
        if st.button("Cerrar sesión", width="stretch", icon=":material/logout:"):
            almacen.registrar(u["usuario"], "Cerró sesión")
            st.session_state.usuario = None
            st.rerun()
    else:
        import time as _t
        bloqueo = st.session_state.get("bloqueo_hasta", 0)
        if _t.time() < bloqueo:
            st.warning(f"Demasiados intentos. Espere {int(bloqueo - _t.time())} segundos.")
        else:
            with st.form("ingreso", border=False):
                usr = st.text_input("Usuario", placeholder="Su usuario")
                pwd = st.text_input("Contraseña", type="password")
                entrar = st.form_submit_button("Entrar", type="primary", width="stretch", icon=":material/login:")
            if entrar and usr and pwd:
                import hmac as _hmac
                datos = None
                if usr.strip().lower() == "admin" and CLAVE_MAESTRA and _hmac.compare_digest(pwd, CLAVE_MAESTRA):
                    datos = {"usuario": "admin", "nombre": "Administración principal", "rol": "admin"}
                else:
                    datos = almacen.verificar(usr, pwd)
                if datos:
                    st.session_state.usuario = datos
                    st.session_state.intentos = 0
                    almacen.registrar(datos["usuario"], "Inició sesión")
                    st.rerun()
                else:
                    st.session_state.intentos = st.session_state.get("intentos", 0) + 1
                    if st.session_state.intentos >= 5:
                        st.session_state.bloqueo_hasta = _t.time() + 60
                        st.session_state.intentos = 0
                    st.error("Usuario o contraseña incorrectos.")
            st.caption("Solo para el equipo que administra la plataforma. Para consultar no necesita usuario.")
    st.caption(f"IA: {ia.descripcion()}  \nBase de datos: {'nube' if almacen.es_nube() else 'local'}")

# Filtrado
if df.empty:
    A = df
else:
    A = df if prov == "Todas" else df[df.provincia == prov]
    if cant != "Todos":
        A = A[A.canton == cant]
    if tema != "Todos":
        A = A[A.tema == tema]
    if anio != "Todos":
        A = A[A.anio == anio]
    if q:
        nq = norm(q)
        A = A[(A.titulo + " " + A.texto + " " + A.subtema).map(norm).str.contains(nq, regex=False)]

alcance_txt = " · ".join(x for x in [
    cant if cant != "Todos" else (prov if prov not in ("Todas", "Todos") else "Todo el país"),
    tema if tema != "Todos" else "", anio if anio != "Todos" else "", f'"{q}"' if q else ""] if x)

# ------------------------------------------------------------------ Cabecera
n_cant = df.canton.nunique() if not df.empty else 0
n_total = f"{len(df):,}".replace(",", ".")
st.markdown(f"""<div class="hero">
<h1>Acuerdos municipales de Costa Rica</h1>
<p>Qué deciden los concejos municipales, sobre qué temas y dónde. Las actas se leen con inteligencia
artificial y cada acuerdo se clasifica con el tesauro de Cívica.</p>
<span class="chip">{n_total} acuerdos</span><span class="chip">{n_cant} cantones</span>
<span class="chip">Vista: {esc(alcance_txt)}</span>
{ARCOS}</div>
<div class="solo-movil">☰ Para filtrar por cantón, tema o año, o para ingresar como equipo, toque la flecha
<b>»</b> arriba a la izquierda.</div>""", unsafe_allow_html=True)


# ------------------------------------------------------------------ Gráficos reutilizables
def barras_temas(D, alto_min=300):
    t = D.groupby("tema").size().sort_values().reset_index(name="acuerdos")
    fig = px.bar(t, x="acuerdos", y="tema", orientation="h", color="tema",
                 color_discrete_map={x: color_tema(x) for x in t.tema}, text="acuerdos")
    fig.update_traces(textposition="outside", cliponaxis=False, marker_cornerradius=6)
    fig.update_layout(height=max(alto_min, 38 * len(t) + 40), showlegend=False, yaxis_title=None,
                      xaxis_title=None, xaxis_visible=False)
    return fig


MESES_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "set", "oct", "nov", "dic"]


def linea_tiempo(D, clave):
    """Acuerdos por mes: un mes por barra, con todos los meses del período (también los que no tienen acuerdos)."""
    m = D[D.fecha.str.match(r"^\d{4}-\d{2}", na=False)].assign(mes=lambda d: d.fecha.str[:7])
    if m.empty:
        st.caption("No hay fechas para mostrar.")
        return
    meses = pd.period_range(m.mes.min(), m.mes.max(), freq="M").strftime("%Y-%m").tolist()
    etiqueta = {x: f"{MESES_ES[int(x[5:7]) - 1]} {x[:4]}" for x in meses}
    modo = st.segmented_control("Ver", ["Total", "Por tema"], default="Total", key=f"modo_{clave}",
                                label_visibility="collapsed") or "Total"
    if modo == "Total":
        t = m.groupby("mes").size().reindex(meses, fill_value=0).reset_index(name="acuerdos")
        t["Mes"] = t.mes.map(etiqueta)
        fig = px.bar(t, x="Mes", y="acuerdos", text=t.acuerdos.map(lambda v: str(v) if v else ""),
                     color_discrete_sequence=[VERDE])
        fig.update_traces(textposition="outside", cliponaxis=False, marker_cornerradius=5,
                          hovertemplate="%{x}: %{y} acuerdos<extra></extra>")
    else:
        t = m.groupby(["mes", "tema"]).size().reset_index(name="acuerdos")
        t["Mes"] = t.mes.map(etiqueta)
        fig = px.bar(t, x="Mes", y="acuerdos", color="tema",
                     color_discrete_map={x: color_tema(x) for x in t.tema.unique()},
                     category_orders={"Mes": [etiqueta[x] for x in meses]})
        fig.update_traces(hovertemplate="%{x} · %{fullData.name}: %{y}<extra></extra>")
        fig.update_layout(legend=dict(orientation="h", y=-0.22, x=0))
    fig.update_xaxes(type="category", categoryorder="array", categoryarray=[etiqueta[x] for x in meses],
                     title=None, tickangle=0 if len(meses) <= 12 else -45)
    fig.update_yaxes(title=None, rangemode="tozero")
    fig.update_layout(height=360, bargap=0.35 if len(meses) > 3 else 0.6)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key=f"grafico_{clave}")


def dona_temas(D):
    t = D.groupby("tema").size().reset_index(name="acuerdos")
    fig = px.pie(t, names="tema", values="acuerdos", hole=0.62, color="tema",
                 color_discrete_map={x: color_tema(x) for x in t.tema})
    fig.update_traces(textinfo="percent", textposition="inside", sort=True,
                      marker=dict(line=dict(color="white", width=2)))
    fig.update_layout(height=380, showlegend=True, legend=dict(orientation="h", y=-0.05, x=0, yanchor="top"))
    return fig


@st.cache_data
def geo_cantones():
    """Límites cantonales: datos/cantones.geojson (oficial, si existe) o el incluido (Who's On First)."""
    ruta = RUTA_GEOJSON if RUTA_GEOJSON.exists() else RUTA_GEO_INCLUIDO
    geo = json.loads(ruta.read_text(encoding="utf-8"))
    nombres = {norm(c): c for c in CANTONES}
    props = list(geo["features"][0]["properties"].keys())
    prop = max(props, key=lambda p: sum(norm(f["properties"].get(p)) in nombres for f in geo["features"]))
    for f in geo["features"]:
        f["id"] = nombres.get(norm(f["properties"].get(prop)), f["properties"].get(prop))
    return geo


def _anillos(geom):
    """Devuelve los contornos exteriores (lon, lat) de un Polygon o MultiPolygon."""
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    xs, ys = [], []
    for p in polys:
        anillo = p[0]
        if max(c[0] for c in anillo) < -86.2:  # Isla del Coco: se omite para que el país se vea grande
            continue
        xs += [c[0] for c in anillo] + [None]
        ys += [c[1] for c in anillo] + [None]
    return xs, ys


def mapa(D):
    """Mapa de cantones dibujado sin depender de servicios de mapas externos."""
    geo = geo_cantones()
    con_mapa = {f["id"] for f in geo["features"]}
    modo = st.segmented_control("Colorear por", ["Cantidad de acuerdos", "Tema más frecuente"],
                                default="Cantidad de acuerdos", label_visibility="collapsed") or "Cantidad de acuerdos"
    conteo = D.groupby("canton").size()
    principal = (D[D.tema != tz.SIN_CLASIFICAR].groupby("canton").tema.agg(lambda x: x.value_counts().index[0])
                 if len(D) else pd.Series(dtype=str))
    vmax = max(int(conteo.max()) if len(conteo) else 1, 1)
    escala = [[0, "#CFE7E3"], [0.5, VERDE], [1, AZUL]]
    fig = go.Figure()
    vistos = set()
    for f in sorted(geo["features"], key=lambda f: f["id"]):
        c = f["id"]
        n = int(conteo.get(c, 0))
        tp = principal.get(c, "Sin acuerdos" if n == 0 else tz.SIN_CLASIFICAR)
        if modo == "Cantidad de acuerdos":
            color = "#E9ECEE" if n == 0 else px.colors.sample_colorscale(escala, [n / vmax])[0]
            grupo, mostrar = None, False
        else:
            color = "#E9ECEE" if n == 0 else color_tema(tp)
            grupo = tp
            mostrar = n > 0 and tp not in vistos
            vistos.add(tp)
        xs, ys = _anillos(f["geometry"])
        fig.add_trace(go.Scatter(
            x=xs, y=ys, fill="toself", fillcolor=color, mode="lines", line=dict(color="white", width=0.8),
            hoveron="fills", hoverinfo="text", name=grupo or c, legendgroup=grupo, showlegend=mostrar,
            text=f"<b>{esc(c)}</b><br>Provincia de {esc(provincia_de(c))}<br>{n} acuerdos"
                 + (f"<br>Tema principal: {esc(tp)}" if n else "")))
    if modo == "Cantidad de acuerdos":
        fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", showlegend=False, hoverinfo="skip",
                                 marker=dict(colorscale=escala, cmin=1, cmax=vmax, color=[1], showscale=True,
                                             colorbar=dict(title=dict(text="Acuerdos", side="top"), thickness=10,
                                                           len=0.6, orientation="h", x=0.5, xanchor="center",
                                                           y=-0.02, yanchor="top"))))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False, scaleanchor="x", scaleratio=1.015)
    fig.update_layout(height=560, margin=dict(l=0, r=0, t=0, b=60), hovermode="closest",
                      legend=dict(orientation="h", x=0, y=-0.02, yanchor="top", title_text=""))
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False, "scrollZoom": False,
                                                  "responsive": True}, key="grafico_1")
    con = int(sum(1 for c in con_mapa if conteo.get(c, 0) > 0))
    st.caption(f"{con} de {len(con_mapa)} cantones con acuerdos en esta vista. "
               "Límites cantonales: Who's On First / Mesoshapes (CC BY 4.0).")
    faltan = sorted(set(D.canton) - con_mapa)
    if faltan:
        st.caption("Sin límite en el mapa: " + ", ".join(faltan) + ".")


def analisis_ia(D, alcance, clave, enfoque=""):
    """Botón que pide a la IA un análisis escrito; guarda el resultado mientras la sesión esté abierta."""
    guardado = st.session_state.get(clave)
    c1, c2 = st.columns([3, 1])
    c1.caption("La IA lee los acuerdos de esta vista y escribe un análisis en lenguaje sencillo. "
               "Verifique siempre los datos con las actas originales.")
    if c2.button("Analizar con IA", key=f"btn_{clave}", type="primary", width="stretch",
                 disabled=not puede("ia") or D.empty,
                 help=None if puede("ia") else "Disponible para el equipo con sesión iniciada"):
        stats = (f"Acuerdos: {len(D)}\nPor tema: {D.tema.value_counts().to_dict()}\n"
                 f"Por cantón: {D.canton.value_counts().to_dict()}\n"
                 f"Por subtema: {D.subtema.value_counts().head(15).to_dict()}")
        lista = "\n".join(f"{r.fecha or 's.f.'} | {r.canton} | {r.tema} > {r.subtema} | {r.titulo}"
                          for r in D.sort_values("fecha", ascending=False).head(150).itertuples())
        prompt = (f"Eres analista de gobierno local en Costa Rica. Analiza estos acuerdos municipales "
                  f"(alcance: {alcance}).\nESTADÍSTICAS\n{stats}\nACUERDOS (más recientes primero)\n{lista}\n\n"
                  f"{enfoque}Escribe en español claro para un público no técnico, con títulos en Markdown (####). "
                  f"Usa cifras concretas de los datos, sin inventar nada. Máximo 350 palabras.")
        with st.spinner("La IA está leyendo los acuerdos…"):
            try:
                guardado = ia.preguntar(prompt)
                st.session_state[clave] = guardado
            except ia.ErrorIA as e:
                st.error(str(e))
    if guardado:
        with st.container(border=True):
            st.markdown(guardado)


def bienvenida():
    st.markdown("## Bienvenida")
    st.write("Todavía no hay acuerdos cargados. Así se empieza:")
    pasos = [(AZUL, "Entre a **Administrar** con la contraseña (barra lateral)."),
             (VERDE, "En **Tesauro**, pegue sus temas y guárdelos."),
             (AMARILLO, "En **Cargar actas**, suba los PDF o Word de las actas."),
             (NARANJA, "Vuelva aquí: verá el resumen, el mapa y el perfil de cada cantón.")]
    for i, (c, t) in enumerate(pasos, 1):
        st.markdown(f'<div class="paso"><div class="n" style="background:{c}">{i}</div><div>{t}</div></div>',
                    unsafe_allow_html=True)


# ------------------------------------------------------------------ Pestañas
tabs = st.tabs([":material/space_dashboard: Resumen", ":material/map: Mapa", ":material/location_on: Perfil del cantón",
                ":material/compare_arrows: Comparar", ":material/forum: Pregúntele a las actas",
                ":material/list_alt: Acuerdos", ":material/dataset: Datos abiertos", ":material/settings: Administrar"])

# ---------- Resumen
with tabs[0]:
    if df.empty:
        bienvenida()
    else:
        sesiones = A[["canton", "sesion", "acta_id"]].drop_duplicates().shape[0]
        tarjetas([
            ("📄", f"{len(A):,}".replace(",", "."), "acuerdos", AZUL),
            ("🗓️", sesiones, "sesiones analizadas", VERDE),
            ("📍", A.canton.nunique(), "cantones", AMARILLO),
            ("✅", f"{round(100 * A.firme.mean()) if len(A) else 0}%", "acuerdos en firme", NARANJA),
            ("🏷️", (A[A.tema != tz.SIN_CLASIFICAR].tema.mode().iat[0]
                    if (A.tema != tz.SIN_CLASIFICAR).any() else "—"), "tema más frecuente", AZUL),
        ])
        if A.empty:
            st.info("No hay acuerdos con estos filtros. Pruebe quitando alguno en la barra lateral.")
        else:
            c1, c2 = st.columns([3, 2], gap="large")
            with c1:
                with st.container(border=True):
                    st.markdown("#### ¿Sobre qué se decide?")
                    st.plotly_chart(barras_temas(A), width="stretch", config={"displayModeBar": False}, key="grafico_2")
            with c2:
                with st.container(border=True):
                    st.markdown("#### Cantones con más acuerdos")
                    cc = A.canton.value_counts().head(10).sort_values().reset_index()
                    cc.columns = ["canton", "acuerdos"]
                    fig = px.bar(cc, x="acuerdos", y="canton", orientation="h", text="acuerdos",
                                 color_discrete_sequence=[VERDE])
                    fig.update_traces(textposition="outside", cliponaxis=False, marker_cornerradius=6)
                    fig.update_layout(height=max(300, 38 * len(cc) + 40), xaxis_visible=False, yaxis_title=None)
                    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key="grafico_cantones")
            with st.container(border=True):
                st.markdown("#### Acuerdos por mes")
                linea_tiempo(A, "resumen")
            st.markdown("#### Análisis con IA")
            analisis_ia(A, alcance_txt, f"ia_resumen_{alcance_txt}")

# ---------- Mapa
with tabs[1]:
    if df.empty:
        st.info("El mapa aparece cuando haya acuerdos cargados.")
    else:
        st.markdown("### ¿Dónde se han tomado estos acuerdos?")
        st.caption("El mapa responde a los filtros de la barra lateral. Por ejemplo, escoja un tema para ver "
                   "en qué cantones se ha decidido sobre él.")
        mapa(A)
        H = df if prov == "Todas" else df[df.provincia == prov]
        H = H if anio == "Todos" else H[H.anio == anio]
        with st.container(border=True):
            st.markdown("#### Cantones y temas")
            st.caption("Cada celda indica cuántos acuerdos tomó un cantón sobre un tema.")
            piv = pd.crosstab(H.canton, H.tema)
            piv = piv.loc[piv.sum(axis=1).sort_values(ascending=False).index,
                          piv.sum().sort_values(ascending=False).index]
            fig = px.imshow(piv, text_auto=True, aspect="auto", color_continuous_scale=ESCALA,
                            labels=dict(x="Tema", y="Cantón", color="Acuerdos"))
            fig.update_layout(height=max(320, 34 * len(piv) + 170), coloraxis_showscale=False)
            fig.update_xaxes(side="top", tickangle=-40, tickfont=dict(size=12))
            fig.update_yaxes(tickfont=dict(size=12))
            fig.update_traces(textfont=dict(size=12))
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key="grafico_4")

# ---------- Perfil del cantón
with tabs[2]:
    if df.empty:
        st.info("El perfil aparece cuando haya acuerdos cargados.")
    else:
        lista_c = df.canton.value_counts().index.tolist()
        defecto = cant if cant in lista_c else lista_c[0]
        elegido = st.selectbox("Escoja un cantón", sorted(lista_c, key=norm), index=sorted(lista_c, key=norm).index(defecto))
        P = df[df.canton == elegido]
        if anio != "Todos":
            P = P[P.anio == anio]
        resto = df[df.canton != elegido] if anio == "Todos" else df[(df.canton != elegido) & (df.anio == anio)]
        ultima = P.fecha[P.fecha != ""].max() if (P.fecha != "").any() else "—"
        st.markdown(f'<div class="perfil"><h2>{esc(elegido)}</h2><div class="prov">Provincia de {esc(provincia_de(elegido))}'
                    f'{" · " + esc(anio) if anio != "Todos" else ""}</div></div>', unsafe_allow_html=True)
        tarjetas([
            ("📄", len(P), "acuerdos", AZUL),
            ("🗓️", P[["sesion", "acta_id"]].drop_duplicates().shape[0], "sesiones", VERDE),
            ("🕒", ultima, "última sesión cargada", AMARILLO),
            ("✅", f"{round(100 * P.firme.mean()) if len(P) else 0}%", "en firme", NARANJA),
        ])
        if not P.empty:
            ci1, ci2 = st.columns([3, 1])
            ci1.caption("Descargue un informe en PDF con el diseño de Cívica: indicadores, temas, comparación con el "
                        "resto del país y evolución. Si generó el resumen con IA (más abajo), también se incluye.")
            con_lista = ci1.checkbox("Incluir la lista completa de acuerdos", value=False,
                                     key=f"lista_{elegido}_{anio}",
                                     help="Agrega al final cada acuerdo con su texto. El informe queda más largo.")
            clave_inf = f"pdf_{elegido}_{anio}_{con_lista}"
            if ci2.button("Preparar informe PDF", key=f"btn_{clave_inf}", width="stretch", icon=":material/picture_as_pdf:"):
                with st.spinner("Armando el informe…"):
                    st.session_state[clave_inf] = informe.generar(
                        elegido, provincia_de(elegido), P, resto,
                        f"Año {anio}" if anio != "Todos" else "Todos los años cargados",
                        COLOR_TEMA, st.session_state.get(f"ia_perfil_{elegido}_{anio}"), incluir_acuerdos=con_lista)
            if st.session_state.get(clave_inf):
                ci2.download_button("Descargar PDF", st.session_state[clave_inf],
                                    f"Informe acuerdos {elegido}.pdf", "application/pdf", type="primary",
                                    width="stretch", icon=":material/download:", key=f"dl_{clave_inf}")
        if not P.empty:
            c1, c2 = st.columns(2, gap="large")
            with c1:
                with st.container(border=True):
                    st.markdown("#### Temas del cantón")
                    st.plotly_chart(dona_temas(P), width="stretch", config={"displayModeBar": False}, key="grafico_5")
            with c2:
                with st.container(border=True):
                    st.markdown("#### Comparado con el resto del país")
                    st.caption("Diferencia, en puntos porcentuales, entre el peso de cada tema en este cantón y en los demás.")
                    pc = P.tema.value_counts(normalize=True) * 100
                    pr = resto.tema.value_counts(normalize=True) * 100 if len(resto) else pd.Series(dtype=float)
                    dif = (pc.reindex(pc.index.union(pr.index)).fillna(0) -
                           pr.reindex(pc.index.union(pr.index)).fillna(0)).sort_values()
                    fig = go.Figure(go.Bar(x=dif.values, y=dif.index, orientation="h",
                                           marker_color=[NARANJA if v > 0 else VERDE for v in dif.values],
                                           marker_cornerradius=5,
                                           text=[f"{v:+.0f} pts" for v in dif.values], textposition="outside",
                                           cliponaxis=False,
                                           hovertemplate="%{y}: %{x:+.1f} puntos<extra></extra>"))
                    fig.update_layout(height=max(300, 34 * len(dif) + 40), xaxis_visible=False)
                    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key="grafico_6")
                    st.caption("🟧 más que el resto del país · 🟩 menos que el resto del país")
            with st.container(border=True):
                st.markdown("#### Acuerdos por mes")
                linea_tiempo(P, "perfil")
            with st.container(border=True):
                st.markdown("#### Acuerdos recientes")
                for r in P.sort_values("fecha", ascending=False).head(8).itertuples():
                    with st.expander(f"{r.fecha or 's. f.'} · {r.titulo}"):
                        st.markdown(pill(r.tema + (f" > {r.subtema}" if r.subtema else ""), color_tema(r.tema)),
                                    unsafe_allow_html=True)
                        st.write(r.texto or "Sin texto.")
                        st.caption(f"{r.sesion} · Acuerdo {r.numero or 's. n.'} · {r.votacion or ''}"
                                   f"{' · en firme' if r.firme else ''}")
            st.markdown("#### Resumen del cantón con IA")
            analisis_ia(P, f"cantón de {elegido}", f"ia_perfil_{elegido}_{anio}",
                        "Enfócate en las prioridades del cantón y en qué lo distingue. ")

# ---------- Comparar
with tabs[3]:
    if df.canton.nunique() < 2 if not df.empty else True:
        st.info("Para comparar se necesitan acuerdos de al menos dos cantones.")
    else:
        top = df.canton.value_counts().index.tolist()
        sel = st.multiselect("Escoja de 2 a 4 cantones", sorted(top, key=norm), default=top[:2], max_selections=4)
        medida = st.segmented_control("Mostrar", ["Porcentaje", "Número de acuerdos"], default="Porcentaje") or "Porcentaje"
        if len(sel) < 2:
            st.info("Escoja al menos dos cantones.")
        else:
            C = df[df.canton.isin(sel)]
            if anio != "Todos":
                C = C[C.anio == anio]
            tabla = C.groupby(["canton", "tema"]).size().reset_index(name="acuerdos")
            tabla["%"] = tabla.acuerdos / tabla.groupby("canton").acuerdos.transform("sum") * 100
            y = "%" if medida == "Porcentaje" else "acuerdos"
            fig = px.bar(tabla, x="tema", y=y, color="canton", barmode="group",
                         color_discrete_sequence=[AZUL, VERDE, AMARILLO, NARANJA],
                         text=tabla[y].map(lambda v: f"{v:.0f}%" if y == "%" else f"{v:.0f}"))
            fig.update_traces(marker_cornerradius=5, textposition="outside", cliponaxis=False)
            fig.update_xaxes(tickangle=-30)
            fig.update_layout(height=480, xaxis_title=None, yaxis_title="% de los acuerdos del cantón" if y == "%" else "Acuerdos",
                              legend=dict(orientation="h", y=1.08, x=0, title_text=""))
            with st.container(border=True):
                st.markdown("#### Temas por cantón")
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key="grafico_8")
            resumen = C.groupby("canton").agg(acuerdos=("id", "size"),
                                              sesiones=("acta_id", "nunique"),
                                              en_firme=("firme", "mean"),
                                              tema_principal=("tema", lambda x: (x[x != tz.SIN_CLASIFICAR].value_counts().index[0]
                                                                                 if (x != tz.SIN_CLASIFICAR).any() else "—")))
            resumen["en_firme"] = (resumen.en_firme * 100).round().astype(int).astype(str) + "%"
            st.dataframe(resumen.rename(columns={"en_firme": "en firme", "tema_principal": "tema principal"}),
                         width="stretch")
            st.markdown("#### Comparación con IA")
            analisis_ia(C, "comparación entre " + ", ".join(sel), "ia_comp_" + "_".join(sorted(sel)) + anio,
                        "Compara los cantones: semejanzas, diferencias y prioridades de cada uno. ")

# ---------- Acuerdos (tabla)
with tabs[5]:
    if df.empty:
        st.info("Todavía no hay acuerdos.")
    else:
        st.markdown(f"### {len(A):,} acuerdos".replace(",", "."))
        st.caption("Use los filtros de la barra lateral para acotar. Con la sesión de administración puede "
                   "corregir el tema de un acuerdo directamente en la tabla.")
        opciones = [tz.SIN_CLASIFICAR] + [t.etiqueta for t in terminos]
        tabla = A.sort_values("fecha", ascending=False)[
            ["id", "fecha", "canton", "sesion", "numero", "titulo", "tema", "subtema", "votacion", "firme", "texto"]].copy()
        tabla["clasificacion"] = [tz.SIN_CLASIFICAR if r.tema == tz.SIN_CLASIFICAR else
                                  (f"{r.tema} > {r.subtema}" if r.subtema else r.tema) for r in tabla.itertuples()]
        opciones += [o for o in tabla.clasificacion.unique() if o not in opciones]
        editada = st.data_editor(
            tabla.drop(columns=["tema", "subtema"]), hide_index=True, width="stretch", height=520,
            disabled=["id", "fecha", "canton", "sesion", "numero", "titulo", "votacion", "firme", "texto"]
            + ([] if puede("editar") else ["clasificacion"]),
            column_config={
                "id": None, "fecha": "Fecha", "canton": "Cantón", "sesion": "Sesión", "numero": "N.º",
                "titulo": st.column_config.TextColumn("Acuerdo", width="large"),
                "clasificacion": st.column_config.SelectboxColumn("Tema > Subtema", options=opciones, width="medium"),
                "votacion": "Votación", "firme": st.column_config.CheckboxColumn("En firme"),
                "texto": st.column_config.TextColumn("Texto", width="large"),
            })
        cambios = editada.merge(tabla[["id", "clasificacion"]], on="id", suffixes=("", "_antes"))
        cambios = cambios[cambios.clasificacion != cambios.clasificacion_antes]
        b1, b2, b3 = st.columns([1.2, 1, 1])
        if b1.button(f"Guardar cambios ({len(cambios)})", type="primary", disabled=cambios.empty or not puede("editar")):
            for r in cambios.itertuples():
                tema_n, _, sub_n = r.clasificacion.partition(" > ")
                almacen.cambiar_tema(r.id, tema_n, sub_n)
                almacen.registrar(quien(), "Corrigió tema", f"{r.titulo} → {r.clasificacion}")
            st.rerun()
        exportar = A.drop(columns=["id", "acta_id", "anio", "manual"], errors="ignore")
        b2.download_button("Descargar CSV", exportar.to_csv(index=False).encode("utf-8-sig"), "acuerdos.csv",
                           "text/csv", width="stretch", icon=":material/download:")
        xls = io.BytesIO()
        exportar.to_excel(xls, index=False)
        b3.download_button("Descargar Excel", xls.getvalue(), "acuerdos.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           width="stretch", icon=":material/table_view:")


# ---------- Pregúntele a las actas
LIMITE_PREGUNTAS = int(os.getenv("LIMITE_PREGUNTAS", "15"))  # por visita, para cuidar el plan gratuito de la IA
EJEMPLOS = ["¿Qué ha decidido el concejo sobre recolección de basura?",
            "¿Qué acuerdos sobre caminos se tomaron en 2026?",
            "¿Qué becas o ayudas se han aprobado?"]

with tabs[4]:
    st.markdown("### Pregúntele a las actas")
    st.caption("Escriba una pregunta en sus palabras. La IA busca entre los acuerdos cargados y responde citando "
               "cada acuerdo, para que pueda verificarlo. Si nombra un cantón, un año o un tema, la búsqueda se "
               "limita a eso.")
    if df.empty:
        st.info("Todavía no hay acuerdos para consultar.")
    else:
        hist = st.session_state.setdefault("conversacion", [])
        usadas = st.session_state.get("preguntas_hechas", 0)
        restantes = None if puede("ia") else LIMITE_PREGUNTAS - usadas
        cols = st.columns(len(EJEMPLOS))
        sugerida = None
        for col, ej in zip(cols, EJEMPLOS):
            if col.button(ej, key=f"ej_{ej}", width="stretch"):
                sugerida = ej
        solo_vista = st.toggle("Buscar solo dentro de los filtros de la barra lateral", value=False)
        with st.form("form_pregunta", clear_on_submit=True, border=False):
            fc1, fc2 = st.columns([5, 1])
            texto = fc1.text_input("Su pregunta", placeholder="Ej.: ¿Qué se ha decidido sobre agua potable en Acosta?",
                                   label_visibility="collapsed")
            enviar = fc2.form_submit_button("Preguntar", type="primary", width="stretch", icon=":material/send:")
        pregunta = sugerida or (texto.strip() if enviar else "")
        if pregunta:
            if restantes is not None and restantes <= 0:
                st.warning("Llegó al límite de preguntas de esta visita. Vuelva más tarde.")
            else:
                with st.spinner("Buscando en los acuerdos…"):
                    try:
                        resp, usados, filtros = consulta.responder(A if solo_vista else df, pregunta)
                        st.session_state.preguntas_hechas = usadas + 1
                        hist.insert(0, {"p": pregunta, "r": resp, "fuentes": consulta.citados(resp, usados),
                                        "filtros": filtros, "n": len(usados)})
                    except ia.ErrorIA as e:
                        st.error(str(e))
        for i, h in enumerate(hist):
            with st.chat_message("user", avatar=":material/person:"):
                st.markdown(h["p"])
            with st.chat_message("assistant", avatar=str(ASSETS / "civica_marca.png")):
                st.markdown(h["r"])
                detalle = f"Se revisaron {h['n']} acuerdos"
                if h["filtros"]:
                    detalle += " · " + " · ".join(f"{k}: {', '.join(v)}" for k, v in h["filtros"].items())
                st.caption(detalle)
                if not h["fuentes"].empty:
                    with st.expander(f"Ver los {len(h['fuentes'])} acuerdos citados"):
                        for r in h["fuentes"].itertuples():
                            st.markdown(f"**[{r.cita}] {esc(r.titulo)}**  \n"
                                        f"{esc(r.canton)} · {esc(r.fecha or 's. f.')} · {esc(r.sesion)} · "
                                        f"Acuerdo {esc(r.numero or 's. n.')}")
                            st.caption(f"{r.tema}{' > ' + r.subtema if r.subtema else ''} — {str(r.texto)[:400]}")
        if hist and st.button("Borrar conversación", icon=":material/delete_sweep:"):
            st.session_state.conversacion = []
            st.rerun()
        if restantes is not None:
            st.caption(f"Le quedan {max(restantes - (1 if pregunta else 0), 0)} preguntas en esta visita.")


# ---------- Datos abiertos
LICENCIA = os.getenv("LICENCIA_DATOS", "Creative Commons Atribución 4.0 (CC BY 4.0)")
DICCIONARIO = pd.DataFrame([
    ("canton", "Cantón donde se tomó el acuerdo"), ("provincia", "Provincia del cantón"),
    ("fecha", "Fecha de la sesión (AAAA-MM-DD)"), ("sesion", "Tipo y número de sesión"),
    ("numero", "Número del acuerdo según el acta"), ("titulo", "Resumen del acuerdo (máx. 15 palabras)"),
    ("texto", "Texto del acuerdo (resumido si es muy largo)"), ("tema", "Tema según el tesauro de Cívica"),
    ("subtema", "Subtema según el tesauro"), ("votacion", "Resultado de la votación, si el acta lo indica"),
    ("firme", "Si el acuerdo quedó en firme (verdadero/falso)"),
    ("manual", "Si una persona corrigió el tema a mano"), ("acta_id", "Identificador del acta de origen"),
    ("id", "Identificador único del acuerdo"),
], columns=["Columna", "Descripción"])

with tabs[6]:
    st.markdown("### Datos abiertos")
    st.write("Toda la información de esta plataforma se puede descargar libremente para investigar, verificar o "
             "construir otras herramientas. Los datos se actualizan cada vez que se cargan actas nuevas.")
    if df.empty:
        st.info("Todavía no hay datos para descargar.")
    else:
        actas_pub = almacen.actas_df()
        ultima = pd.to_datetime(actas_pub.creado.max(), unit="s").strftime("%Y-%m-%d") if len(actas_pub) else "—"
        tarjetas([("📄", f"{len(df):,}".replace(",", "."), "acuerdos", AZUL),
                  ("🗂️", len(actas_pub), "actas procesadas", VERDE),
                  ("📍", df.canton.nunique(), "cantones", AMARILLO),
                  ("🔄", ultima, "última actualización", NARANJA)])
        publico = df.drop(columns=["anio"], errors="ignore")
        cols_orden = [c for c in ["id", "acta_id", "canton", "provincia", "fecha", "sesion", "numero", "titulo",
                                  "texto", "tema", "subtema", "votacion", "firme", "manual"] if c in publico]
        publico = publico[cols_orden].sort_values(["fecha", "canton"], ascending=[False, True])
        with st.container(border=True):
            st.markdown("#### Descargas")
            d1, d2, d3 = st.columns(3)
            d1.download_button("Acuerdos · CSV", publico.to_csv(index=False).encode("utf-8-sig"),
                               "acuerdos_municipales.csv", "text/csv", width="stretch", icon=":material/download:")
            xls_pub = io.BytesIO()
            publico.to_excel(xls_pub, index=False)
            d2.download_button("Acuerdos · Excel", xls_pub.getvalue(), "acuerdos_municipales.xlsx",
                               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               width="stretch", icon=":material/table_view:")
            d3.download_button("Acuerdos · JSON", publico.to_json(orient="records", force_ascii=False, indent=1),
                               "acuerdos_municipales.json", "application/json", width="stretch",
                               icon=":material/data_object:")
            e1, e2, e3 = st.columns(3)
            resumen_ct = df.groupby(["provincia", "canton", "tema"]).size().reset_index(name="acuerdos")
            e1.download_button("Resumen cantón × tema · CSV", resumen_ct.to_csv(index=False).encode("utf-8-sig"),
                               "resumen_canton_tema.csv", "text/csv", width="stretch", icon=":material/download:")
            e2.download_button("Lista de actas · CSV",
                               actas_pub.drop(columns=["creado"], errors="ignore").to_csv(index=False).encode("utf-8-sig"),
                               "actas_procesadas.csv", "text/csv", width="stretch", icon=":material/download:")
            e3.download_button("Tesauro · TXT", texto_tesauro().encode("utf-8"), "tesauro_civica.txt", "text/plain",
                               width="stretch", icon=":material/download:")
        c1, c2 = st.columns([3, 2], gap="large")
        with c1:
            st.markdown("#### Diccionario de datos")
            st.dataframe(DICCIONARIO, hide_index=True, width="stretch")
        with c2:
            st.markdown("#### Licencia y forma de citar")
            st.write(f"**Licencia:** {LICENCIA}. Puede usar, compartir y adaptar los datos indicando la fuente.")
            st.write("**Cómo citar:**")
            st.code(f"Cívica ({ultima[:4]}). Acuerdos municipales de Costa Rica [conjunto de datos]. "
                    f"Disponible en https://acuerdosmunicipalescostarica.streamlit.app", language=None)
            st.caption("Los acuerdos se extraen y clasifican con inteligencia artificial a partir de las actas "
                       "municipales. Pueden contener errores: verifique con el acta original.")


# ---------- Administrar
def seccion_cargar():
    st.write("PDF (con texto o escaneados), Word (.docx) o .txt. Si deja el cantón en automático, "
             "la IA lo toma del encabezado del acta.")
    if not terminos:
        st.warning("Primero guarde su tesauro en la pestaña **Tesauro**.")
    canton_dado = st.selectbox("Cantón de estas actas", ["(detectar automáticamente)"] + CANTONES)
    archivos = st.file_uploader("Actas", type=["pdf", "docx", "txt"], accept_multiple_files=True)
    if st.button("Procesar actas", type="primary", disabled=not archivos or not terminos, icon=":material/auto_awesome:"):
        for f in archivos:
            caja = st.status(f"{f.name}", expanded=False)
            barra = caja.progress(0.0)

            def avance(msg, p, _caja=caja, _barra=barra, _n=f.name):
                _caja.update(label=f"{_n} — {msg}")
                _barra.progress(min(max(p, 0.0), 1.0))
            try:
                res = extractor.procesar_acta(f.name, f.getvalue(), terminos,
                                              "" if canton_dado.startswith("(") else canton_dado, avance)
                almacen.guardar_acta(f.name, res, quien())
                almacen.registrar(quien(), "Cargó acta", f"{f.name} · {res['canton']} · {len(res['acuerdos'])} acuerdos")
                caja.update(label=f"✅ {f.name}: {len(res['acuerdos'])} acuerdos · {res['canton']} "
                                  f"{('· ' + res['fecha']) if res['fecha'] else ''}", state="complete")
            except Exception as e:  # mostramos el error y seguimos con la siguiente acta
                caja.update(label=f"❌ {f.name}: {e}", state="error")
        st.success("Proceso terminado. Vea los resultados en **Resumen**.")


def seccion_actas():
    actas = almacen.actas_df()
    if actas.empty:
        st.info("Todavía no hay actas cargadas.")
        return
    st.caption(f"{len(actas)} actas cargadas.")
    for _, a in actas.iterrows():
        c1, c2 = st.columns([6, 1])
        por = f" · subida por {a.subido_por}" if "subido_por" in a and a.subido_por else ""
        c1.markdown(f"**{a.archivo}**  \n{a.canton} · {a.sesion or 's. n.'} · {a.fecha or 's. f.'} · "
                    f"{a.n_acuerdos} acuerdos{por}")
        if c2.button("Borrar", key=f"del_{a.id}", icon=":material/delete:"):
            almacen.borrar_acta(a.id)
            almacen.registrar(quien(), "Borró acta", f"{a.archivo} · {a.canton}")
            st.rerun()


def seccion_tesauro():
    st.write("Una línea por subtema: `Tema > Subtema | sinónimo; sinónimo`. También puede pegar tres columnas "
             "de Excel (tema, subtema, sinónimos). Lo que no encaje queda como **Sin clasificar**: "
             "eso le indica qué términos faltan.")
    c1, c2 = st.columns(2, gap="large")
    with c1:
        texto = st.text_area("Tesauro", texto_tesauro(), height=440, label_visibility="collapsed")
        if st.button("Guardar tesauro", type="primary", icon=":material/save:"):
            almacen.guardar_config("tesauro", texto)
            almacen.registrar(quien(), "Guardó el tesauro", f"{len(tz.parsear(texto))} subtemas")
            st.success("Guardado.")
            st.rerun()
    with c2:
        vista = tz.parsear(texto)
        grupos = {}
        for t in vista:
            grupos.setdefault(t.tema, []).append(t)
        st.caption(f"{len(grupos)} temas · {len(vista)} subtemas")
        for i, (tema_g, subs) in enumerate(grupos.items()):
            with st.expander(tema_g):
                for t in subs:
                    st.markdown(f"**{t.subtema or '(general)'}** — {', '.join(t.sinonimos)}")


def seccion_reclasificar():
    st.write("Cuando cambie el tesauro, los acuerdos ya guardados no cambian solos. Aquí la IA los vuelve a "
             "clasificar con el tesauro **guardado**, usando el título y el texto que ya están en la base de "
             "datos (no vuelve a leer los PDF).")
    if df.empty:
        st.info("Todavía no hay acuerdos guardados.")
        return
    if not terminos:
        st.warning("Guarde primero un tesauro.")
        return
    c1, c2 = st.columns(2, gap="large")
    alcance = c1.radio("¿Qué acuerdos quiere reclasificar?",
                       ["Solo los «Sin clasificar»", "Los de un tema específico", "Todos"])
    if alcance == "Los de un tema específico":
        tema_sel = c1.selectbox("Tema", sorted(df.tema.unique(), key=norm))
        sel = df[df.tema == tema_sel]
    elif alcance == "Todos":
        sel = df
    else:
        sel = df[df.tema == tz.SIN_CLASIFICAR]
    respetar = c2.checkbox("Respetar los que corregí a mano", value=True,
                           help="Los acuerdos cuyo tema usted cambió en la tabla no se tocan.")
    if respetar:
        sel = sel[~sel.manual]
    c2.metric("Acuerdos a reclasificar", len(sel))
    if len(sel):
        c2.caption(f"Se harán unas {-(-len(sel) // 25)} consultas a la IA.")
    if st.button("Reclasificar ahora", type="primary", disabled=sel.empty, icon=":material/autorenew:"):
        barra = st.progress(0.0, text="Empezando…")
        try:
            cambios = extractor.reclasificar(sel[["id", "titulo", "texto"]].to_dict("records"), terminos,
                                             lambda msg, p: barra.progress(min(p, 1.0), text=msg))
            antes = dict(zip(sel.id, zip(sel.tema, sel.subtema)))
            distintos = [c for c in cambios if antes.get(c[0]) != (c[1], c[2])]
            almacen.reclasificar(cambios)
            almacen.registrar(quien(), "Reclasificó acuerdos", f"{alcance}: {len(cambios)} revisados, {len(distintos)} cambiaron")
            barra.progress(1.0, text="Listo")
            st.success(f"Se revisaron {len(cambios)} acuerdos; {len(distintos)} cambiaron de tema.")
            if distintos:
                titulos = dict(zip(sel.id, sel.titulo))
                st.dataframe(pd.DataFrame(
                    [{"Acuerdo": titulos[i], "Antes": " > ".join(x for x in antes[i] if x),
                      "Ahora": " > ".join(x for x in (t, s) if x)} for i, t, s in distintos]),
                    hide_index=True, width="stretch")
        except ia.ErrorIA as e:
            st.error(str(e))


def seccion_usuarios():
    st.write("Cree cuentas para su equipo y asigne a cada persona un nivel de acceso.")
    with st.container(border=True):
        cols = st.columns(len(DESCRIPCION_ROLES))
        for col, (rol, desc) in zip(cols, DESCRIPCION_ROLES.items()):
            col.markdown(f"**{nombre_rol(rol)}**")
            col.caption(desc)
        st.caption("Las personas sin usuario pueden ver el tablero, el mapa, los perfiles, descargar datos abiertos e "
                   f"informes, y hacer hasta {LIMITE_PREGUNTAS} preguntas a las actas por visita.")
    us = almacen.usuarios_df()
    if not us.empty:
        vista = us.assign(
            rol=us.rol.map(nombre_rol), activo=us.activo.astype(bool),
            ultimo_ingreso=pd.to_datetime(us.ultimo_ingreso, unit="s").dt.tz_localize("UTC")
            .dt.tz_convert("America/Costa_Rica").dt.strftime("%Y-%m-%d %H:%M").fillna("nunca"))
        st.dataframe(vista[["usuario", "nombre", "rol", "activo", "ultimo_ingreso"]], hide_index=True, width="stretch",
                     column_config={"usuario": "Usuario", "nombre": "Nombre", "rol": "Rol", "activo": "Activo",
                                    "ultimo_ingreso": "Último ingreso"})
    c1, c2 = st.columns(2, gap="large")
    with c1:
        with st.container(border=True):
            st.markdown("#### Crear usuario")
            with st.form("nuevo_usuario", clear_on_submit=True, border=False):
                nu = st.text_input("Usuario", placeholder="ej.: mrodriguez")
                nn = st.text_input("Nombre completo")
                nr = st.selectbox("Rol", list(almacen.ROLES), format_func=nombre_rol, index=1)
                nc = st.text_input("Contraseña temporal (mínimo 8 caracteres)", type="password")
                if st.form_submit_button("Crear usuario", type="primary", icon=":material/person_add:"):
                    if nu.strip().lower() == "admin":
                        st.error("«admin» está reservado para el acceso de emergencia. Use otro nombre.")
                    else:
                        try:
                            almacen.crear_usuario(nu, nn, nr, nc)
                            almacen.registrar(quien(), "Creó usuario", f"{nu.strip().lower()} ({nombre_rol(nr)})")
                            st.success(f"Usuario creado. Entréguele a la persona su usuario y la contraseña temporal; "
                                       f"podrá cambiarla en la barra lateral.")
                        except ValueError as e:
                            st.error(str(e))
    with c2:
        with st.container(border=True):
            st.markdown("#### Modificar usuario")
            if us.empty:
                st.caption("Todavía no hay usuarios.")
                return
            sel = st.selectbox("Usuario", us.usuario.tolist(),
                               format_func=lambda x: f"{x} · {us.set_index('usuario').nombre.get(x) or ''}")
            fila = us.set_index("usuario").loc[sel]
            yo = sel == quien()
            admins_activos = int(((us.rol == "admin") & (us.activo == 1)).sum())
            ultimo_admin = fila.rol == "admin" and admins_activos <= 1 and not CLAVE_MAESTRA
            nr = st.selectbox("Rol", list(almacen.ROLES), index=list(almacen.ROLES).index(fila.rol)
                              if fila.rol in almacen.ROLES else 1, format_func=nombre_rol, key="rol_mod")
            activo = st.toggle("Cuenta activa", value=bool(fila.activo), key="act_mod")
            b1, b2 = st.columns(2)
            if b1.button("Guardar", type="primary", width="stretch", icon=":material/save:"):
                if (yo or ultimo_admin) and (nr != "admin" or not activo):
                    st.error("No puede quitarse a sí mismo el rol de Administrador ni dejar la plataforma sin administradores.")
                else:
                    almacen.actualizar_usuario(sel, rol=nr, activo=activo)
                    almacen.registrar(quien(), "Modificó usuario", f"{sel}: {nombre_rol(nr)}, {'activo' if activo else 'inactivo'}")
                    st.success("Cambios guardados.")
                    st.rerun()
            with st.expander("Restablecer contraseña"):
                with st.form("reset_clave", clear_on_submit=True, border=False):
                    rc = st.text_input("Nueva contraseña temporal", type="password")
                    if st.form_submit_button("Restablecer"):
                        try:
                            almacen.cambiar_clave(sel, rc)
                            almacen.registrar(quien(), "Restableció contraseña", sel)
                            st.success("Contraseña restablecida.")
                        except ValueError as e:
                            st.error(str(e))
            with st.expander("Eliminar usuario"):
                if yo or ultimo_admin:
                    st.caption("No puede eliminar su propia cuenta ni al último administrador.")
                else:
                    st.caption("Prefiera desactivar la cuenta: así se conserva su historial en la bitácora.")
                    if st.checkbox(f"Confirmo que quiero eliminar a «{sel}»", key="conf_borrar"):
                        if st.button("Eliminar definitivamente", icon=":material/person_remove:"):
                            almacen.borrar_usuario(sel)
                            almacen.registrar(quien(), "Eliminó usuario", sel)
                            st.rerun()


def seccion_bitacora():
    st.write("Registro de lo que hace cada persona del equipo en la plataforma (últimas 500 acciones).")
    b = almacen.bitacora_df()
    if b.empty:
        st.info("Todavía no hay acciones registradas.")
        return
    b["momento"] = pd.to_datetime(b.momento, unit="s").dt.tz_localize("UTC").dt.tz_convert("America/Costa_Rica") \
        .dt.strftime("%Y-%m-%d %H:%M")
    f1, f2 = st.columns(2)
    fu = f1.selectbox("Persona", ["Todas"] + sorted(b.usuario.dropna().unique()))
    fa = f2.selectbox("Acción", ["Todas"] + sorted(b.accion.dropna().unique()))
    if fu != "Todas":
        b = b[b.usuario == fu]
    if fa != "Todas":
        b = b[b.accion == fa]
    st.dataframe(b, hide_index=True, width="stretch", height=480,
                 column_config={"momento": "Fecha y hora (Costa Rica)", "usuario": "Usuario", "accion": "Acción",
                                "detalle": st.column_config.TextColumn("Detalle", width="large")})


with tabs[7]:
    if not (puede("editar") or puede("usuarios")):
        st.markdown("### Administración")
        u = usuario_actual()
        if u:
            st.info(f"Su cuenta (**{nombre_rol(u['rol'])}**) no tiene acceso a esta sección. "
                    "Pídale a un Administrador que revise su rol.", icon=":material/lock:")
        else:
            st.info("Inicie sesión con su **usuario y contraseña** en la barra lateral (a la izquierda) para cargar "
                    "actas, editar el tesauro y administrar la plataforma.", icon=":material/lock:")
    else:
        nombres = ["Cargar actas", "Actas cargadas", "Tesauro", "Reclasificar"]
        if puede("usuarios"):
            nombres += ["Usuarios", "Bitácora"]
        sub = st.tabs(nombres)
        with sub[0]:
            seccion_cargar()
        with sub[1]:
            seccion_actas()
        with sub[2]:
            seccion_tesauro()
        with sub[3]:
            seccion_reclasificar()
        if puede("usuarios"):
            with sub[4]:
                seccion_usuarios()
            with sub[5]:
                seccion_bitacora()

st.markdown('<div class="pie">Una herramienta de <b>Cívica</b> · civicacr.com · Los acuerdos se extraen con IA: '
            'verifique la información con el acta original.</div>', unsafe_allow_html=True)
