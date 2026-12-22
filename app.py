"""Acuerdos municipales por cantón — Cívica.

Aplicación web (Streamlit) que lee actas de concejos municipales, extrae los acuerdos con IA,
los clasifica con un tesauro propio y permite analizarlos por cantón.

Ejecutar:  streamlit run app.py
"""
import memoria  # primero: ajustes de memoria (antes de pandas y pyarrow)
import html
import io
import base64
from PIL import Image
import re
from urllib.parse import quote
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
import tarjeta
import compartir
import control
import aprender
import cola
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
ESCALA = [[0, "#DCEAF0"], [0.35, "#A9CCDA"], [0.6, "#5E9DB8"], [0.8, "#2C6A8C"], [1, AZUL]]  # un solo tono: azul Cívica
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
    st.logo(str(ASSETS / "civica_logo.png"), size="large", link="https://civicacr.com")
except Exception:
    pass

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Figtree:wght@400;500;600;700;800&display=swap');
html, body, .stApp, [class*="css"], button, input, textarea, select, .stMarkdown {{ font-family: 'Figtree', sans-serif; }}
.block-container {{ padding-top: 4.6rem; max-width: 1280px; }}
h1, h2, h3, h4 {{ font-family: 'Figtree', sans-serif; font-weight: 800 !important; color: {AZUL}; letter-spacing: -.01em; }}
[data-testid="stMarkdownContainer"] h4 {{ font-size: 1.3rem !important; line-height: 1.25 !important; padding: .2rem 0 !important; }}
section[data-testid="stSidebar"] {{ background: {AIRE}; }}
section[data-testid="stSidebar"] h3 {{ font-size: 1.05rem; }}

.hero {{ position: relative; overflow: hidden; background: {AZUL}; color: #fff; border-radius: 24px;
        padding: 22px 32px 22px; margin: 0 0 16px; min-height: 0; }}
.hero h1 {{ color: #fff !important; font-size: clamp(24px, 2.8vw, 34px); line-height: 1.1; margin: 0 0 6px;
           max-width: 30ch; padding: 0; }}
.hero p {{ color: #D5E3EC; font-size: 16px; max-width: 60ch; margin: 0; line-height: 1.5; }}
.hero .chip {{ display: inline-block; background: rgba(255,255,255,.12); color: #fff; border-radius: 999px;
              padding: 5px 12px; font-size: 13px; margin: 0 6px 6px 0; }}
.hero svg {{ position: absolute; right: -10px; bottom: -6px; width: min(24%, 240px); height: auto; }}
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

.st-key-buscador {{ background: {AZUL}; border-radius: 26px; padding: 26px 34px 20px; margin: 0 0 14px;
                    position: relative; overflow: hidden; }}
.st-key-buscador .etiqueta {{ font-size: 14px; font-weight: 700; color: #C9DBE6; text-align: center; }}
.st-key-buscador h1 {{ color: #fff !important; text-align: center; font-size: clamp(24px, 3vw, 34px);
                      margin: 2px 0 6px; padding: 0; }}
.st-key-buscador [data-testid="stWidgetLabel"] p {{ color: #D5E3EC !important; }}
.st-key-buscador [data-baseweb="select"] > div {{ border-radius: 999px; min-height: 48px; font-size: 16px;
                                                 border: 0; padding-left: 8px; }}
.st-key-buscador .rapidos {{ color: #C9DBE6; font-size: 13px; }}
.st-key-rapidos {{ justify-content: center; }}
.st-key-rapidos button {{ background: #2C6A8C !important; color: #fff !important; border: 0 !important;
                         min-height: 30px; padding: 2px 14px; }}
.st-key-rapidos button p {{ font-size: 13px; }}
.st-key-rapidos button:hover {{ background: {VERDE} !important; }}
.ficha {{ display: flex; align-items: center; gap: 24px; background: {AIRE}; border-radius: 22px;
         padding: 20px 26px; margin: 0 0 18px; }}
.ficha .txt {{ flex: 1; min-width: 0; }}
.ficha .prov {{ color: {VERDE}; font-size: 13px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; }}
.ficha h2 {{ margin: 2px 0 6px; font-size: 28px; padding: 0; }}
.ficha .frase {{ color: {AZUL}; font-size: 17px; line-height: 1.45; margin: 0 0 12px; max-width: 60ch; }}
.ficha .chips span {{ display: inline-block; background: #fff; color: {AZUL}; border-radius: 999px;
                     padding: 4px 12px; font-size: 13px; margin: 0 6px 6px 0; }}
.ficha .minimapa {{ flex: none; width: 210px; text-align: center; }}
.ficha .minimapa svg {{ width: 100%; height: auto; display: block; }}
.ficha .minimapa small {{ color: {GRIS_TEXTO}; font-size: 12px; }}
/* Portada de Explorar: buscador único */
.st-key-portada {{ background: {AZUL}; border-radius: 24px; padding: 24px 32px 18px; margin: 0 0 16px; }}
.st-key-portada .etiqueta {{ font-size: 14px; font-weight: 700; color: #C9DBE6; text-align: center; }}
.st-key-portada h1 {{ color: #fff !important; text-align: center; font-size: clamp(24px, 2.8vw, 34px);
                     margin: 2px 0 8px; padding: 0; }}
.st-key-portada [data-testid="stForm"] {{ max-width: 760px; margin: 0 auto; width: 100%; }}
.st-key-portada input {{ border-radius: 999px !important; min-height: 48px; font-size: 16px; padding-left: 18px; }}
.st-key-portada [data-testid="stTextInputRootElement"] {{ border-radius: 999px; border: 0; }}
.st-key-portada [data-testid="stFormSubmitButton"] button {{ min-height: 48px; background: {NARANJA}; border: 0; }}
.st-key-atajos {{ justify-content: center; }}
.st-key-atajos p.ej {{ color: #C9DBE6; font-size: 13px; margin: 0; }}
.st-key-atajos button {{ background: #2C6A8C !important; color: #fff !important; border: 0 !important;
                        min-height: 30px; padding: 2px 14px; }}
.st-key-atajos button p {{ font-size: 13px; }}
.cifras-linea {{ text-align: center; color: #D5E3EC; font-size: 14px; margin-top: 6px; }}
.cifras-linea b {{ color: #fff; font-size: 18px; }}
.cifras-linea span {{ display: inline-block; margin: 0 12px; }}
.st-key-caja_pregunta input {{ border-radius: 999px !important; min-height: 50px; font-size: 16px; padding-left: 18px; }}
.st-key-caja_pregunta [data-testid="stTextInputRootElement"] {{ border-radius: 999px; }}
.st-key-caja_pregunta [data-testid="stFormSubmitButton"] button {{ min-height: 50px; }}
.st-key-ejemplos button {{ background: {AIRE}; border: 0; }}
.st-key-ejemplos button p {{ font-size: 14px; }}
.st-key-pie_equipo {{ justify-content: center; margin-top: -6px; }}
.st-key-nav_movil {{ display: none !important; }}
.st-key-galleta {{ display: none; }}
.camino {{ min-height: 120px; }}
.camino .ic, .conjunto .ic {{ width: 38px; height: 38px; border-radius: 11px; display: grid; place-items: center; font-size: 20px; }}
.camino b {{ display: block; color: {AZUL}; font-size: 17px; margin: 10px 0 4px; }}
.camino p {{ color: #3D5A6E; font-size: 14px; line-height: 1.45; margin: 0; }}
.conjunto {{ display: flex; gap: 10px; align-items: center; }}
.conjunto b {{ display: block; color: {AZUL}; font-size: 16px; }}
.conjunto span:not(.ic) {{ color: {GRIS_TEXTO}; font-size: 12px; }}
.conj-desc {{ color: #3D5A6E; font-size: 14px; line-height: 1.45; margin: 8px 0 2px; }}
[data-testid="stHorizontalBlock"]:has(.st-key-filtros_lateral) {{ align-items: stretch !important; }}
[data-testid="stLayoutWrapper"]:has(> .st-key-filtros_lateral) {{ position: sticky; top: 4.4rem; z-index: 2;
                                                                align-self: flex-start; }}
.st-key-filtros_lateral {{ background: {AIRE}; border-radius: 20px; padding: 16px 16px 10px; }}
.filtros-tit {{ font-weight: 800; color: {AZUL}; font-size: 17px; margin-bottom: 2px; }}
.filtros-tit .material-icon {{ display: none; }}
.st-key-filtros_lateral [data-baseweb="select"] > div, .st-key-filtros_lateral input {{ background: #fff; }}
.st-key-chips_filtros {{ flex-wrap: wrap; background: {AIRE}; border-radius: 999px; padding: 6px 10px 6px 16px;
                         margin: 0 0 16px; row-gap: 6px; }}
.chips-tit {{ font-weight: 800; color: {AZUL}; font-size: 14px; margin-right: 2px; }}
.st-key-chips_filtros [data-testid="stPopover"] button, .st-key-chips_filtros [data-testid="stButton"] button {{
    border-radius: 999px; min-height: 36px; padding: 2px 14px; }}
.st-key-chips_filtros [data-testid="stPopover"] button p {{ font-size: 14px; }}
.st-key-chips_filtros [data-testid="stTextInputRootElement"] {{ border-radius: 999px; background: #fff; }}
.st-key-chips_filtros input {{ border-radius: 999px; min-height: 36px; }}
.cal-mes {{ overflow-x: auto; margin: 6px 0 4px; }}
.cal-mes table {{ border-collapse: separate; border-spacing: 5px; width: 100%; min-width: 560px; }}
.cal-mes th, .cal-mes td {{ border: 0 !important; }}
.cal-mes th {{ color: {GRIS_TEXTO}; font-weight: 600; font-size: 13px; text-align: center; background: none !important; }}
.cal-mes th.anio {{ color: {AZUL}; font-weight: 800; font-size: 15px; text-align: left; padding-right: 6px; width: 48px; }}
.cal-mes td {{ height: 42px; border-radius: 8px; text-align: center; font-weight: 800; font-size: 15px; }}
.cal-mes td.vacio {{ background: #F1F3F4; }}
.cal-mes td.tot, .cal-mes th.tot {{ background: none; color: {AZUL}; font-weight: 800; padding-left: 8px; width: 56px; }}
.cal-mes th.tot {{ color: {GRIS_TEXTO}; font-weight: 600; }}
.cal-mes-ley {{ display: flex; align-items: center; gap: 4px; font-size: 12px; color: {GRIS_TEXTO}; flex-wrap: wrap; }}
.cal-mes-ley .paso-esc {{ display: inline-block; width: 22px; height: 14px; border-radius: 4px; }}
.tabla-ct {{ overflow-x: auto; margin: 4px 0 6px; }}
.tabla-ct table {{ border-collapse: separate; border-spacing: 4px; min-width: 100%; }}
.tabla-ct th, .tabla-ct td {{ border: 0 !important; }}
.tabla-ct th {{ background: none !important; color: {GRIS_TEXTO}; font-weight: 600; font-size: 12px; vertical-align: bottom;
               text-align: center; padding: 0 2px 4px; min-width: 64px; line-height: 1.2; }}
.tabla-ct th.sc {{ color: #8A97A1; font-style: italic; }}
.tabla-ct th.fila {{ color: {AZUL}; text-align: left; font-size: 14px; white-space: nowrap; padding-right: 10px;
                    vertical-align: middle; min-width: 0; }}
.tabla-ct td {{ height: 36px; border-radius: 7px; text-align: center; font-weight: 800; font-size: 14px; }}
.tabla-ct td.cero {{ background: #fff; color: #C2CBD2; box-shadow: inset 0 0 0 1px #EEF1F3; font-weight: 400; }}
.tabla-ct td.sc {{ background: #EEF0F2; color: #5A7184; font-weight: 600; }}
.cal-mes-ley i {{ display: inline-block; width: 16px; height: 16px; border-radius: 4px; vertical-align: -3px; }}
.cal-mes-ley i.vacio {{ background: #F1F3F4; }}
.cal-mes-ley .sep {{ margin-left: 14px; }}
.acu-lista {{ display: flex; flex-direction: column; gap: 8px; margin: 4px 0 6px; }}
details.acu {{ border: 1px solid {LINEA}; border-radius: 14px; background: #fff; padding: 12px 16px; }}
details.acu[open] {{ box-shadow: 0 4px 14px rgba(11,57,84,.07); }}
details.acu summary {{ cursor: pointer; list-style: none; }}
details.acu summary::-webkit-details-marker {{ display: none; }}
.acu-cab {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 4px; }}
.acu-cab .fecha {{ color: {GRIS_TEXTO}; font-size: 13px; font-weight: 600; }}
.acu-cab .tema {{ display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 2px 10px;
                 font-size: 12px; font-weight: 600; }}
.acu-cab .tema i {{ width: 8px; height: 8px; border-radius: 50%; display: inline-block; }}
.acu-cab .firme {{ color: #2E6B64; font-size: 12px; font-weight: 700; }}
.acu-tit {{ color: {AZUL}; font-size: 16px; font-weight: 700; line-height: 1.35; }}
.acu-cuerpo p {{ color: #3D5A6E; font-size: 15px; line-height: 1.55; margin: 10px 0 6px; }}
.acu-pie {{ color: {GRIS_TEXTO}; font-size: 12px; }}
.acu-adel {{ color: #3D5A6E; font-size: 14px; line-height: 1.5; margin-top: 4px; }}
.acu-adel b {{ color: #2C6A8C; font-weight: 600; font-size: 13px; white-space: nowrap; }}
details.acu[open] .acu-adel {{ display: none; }}
.st-key-idx_acu [data-testid="stButton"] button p {{ font-size: 13px; text-align: left; }}
.st-key-idx_acu [class*="st-key-idxall"] button {{ justify-content: flex-start; padding: 6px 12px; border-radius: 10px;
  background: {AIRE}; color: {AZUL}; border: 0; }}
.st-key-idx_acu [class*="st-key-idxall"] button p {{ font-weight: 700; }}
.st-key-idx_acu [class*="st-key-idxall_on"] button {{ background: {AZUL}; }}
.st-key-idx_acu [class*="st-key-idxall_on"] button p {{ color: #fff; }}
[class*="st-key-tcard_"] {{ border: 1px solid {LINEA}; border-radius: 12px; overflow: hidden; background: #fff; }}
[class*="st-key-tch_"] button {{ width: 100%; justify-content: flex-start; border-radius: 0 !important;
  padding: 8px 12px; min-height: 0; border: 0; }}
[class*="st-key-tcard_"] > div:first-child, [class*="st-key-tch_"] {{ width: 100% !important; }}
[class*="st-key-tch_"] button > div {{ justify-content: flex-start; width: 100%; }}
[class*="st-key-tch_"] button p {{ color: #fff !important; font-weight: 700; font-size: 13.5px !important; }}
[class*="st-key-tch_"] button:hover {{ filter: brightness(1.08); }}
[class*="st-key-tch_"][class*="_on"] button p {{ text-decoration: underline; text-underline-offset: 3px; }}
[class*="st-key-tsubs_"] {{ padding: 8px 9px 9px; gap: 5px !important; flex-wrap: wrap; }}
[class*="st-key-tsubs_"] > div {{ width: auto !important; flex: 0 0 auto; }}
[class*="st-key-tsb_"] button {{ min-height: 0; padding: 3px 10px; border-radius: 999px; background: {AIRE};
  border: 1px solid {AIRE}; }}
[class*="st-key-tsb_"] button p {{ font-size: 12.5px !important; color: #33475B; }}
[class*="st-key-tsb_"] button:hover {{ border-color: #A9CCDA; }}
[class*="st-key-tsb_"][class*="_on"] button p {{ color: #fff !important; font-weight: 700; }}
.aa {{ font-family: Figtree, sans-serif; }}
.aa-f {{ display: grid; grid-template-columns: minmax(140px, 1.2fr) 1fr 1fr 80px; gap: 16px; align-items: center;
  padding: 8px 0; border-bottom: 1px solid {LINEA}; }}
.aa-f:last-child {{ border-bottom: 0; }}
.aa-h span {{ font-size: 12.5px; color: {GRIS_TEXTO}; font-weight: 700; }}
.aa-t {{ display: flex; align-items: center; gap: 8px; color: {AZUL}; font-weight: 700; font-size: 14.5px; }}
.aa-t i {{ width: 9px; height: 9px; border-radius: 50%; flex: none; }}
.aa-b {{ height: 10px; background: {AIRE}; border-radius: 6px; overflow: hidden; margin-bottom: 3px; }}
.aa-b i {{ display: block; height: 100%; border-radius: 6px; }}
.aa-f > div span {{ font-size: 12.5px; color: {GRIS_TEXTO}; }}
.aa-up, .aa-dn, .aa-eq {{ text-align: right; font-weight: 800; font-size: 13px; white-space: nowrap; }}
.aa-up {{ color: #B4501F; }} .aa-dn {{ color: #2C6A8C; }} .aa-eq {{ color: {GRIS_TEXTO}; font-weight: 400; }}
@media (max-width: 640px) {{ .aa-f {{ grid-template-columns: 1fr 1fr 1fr; gap: 8px; }}
  .aa-t {{ grid-column: 1 / -1; }} .aa-h span:first-child {{ display: none; }} }}
.st-key-rev_cola [data-testid="stButton"] button {{ justify-content: flex-start; text-align: left; width: 100%;
  border: 1px solid {LINEA}; border-radius: 10px; padding: 8px 10px; background: #fff; min-height: 0; }}
.st-key-rev_cola [data-testid="stButton"] button > div {{ justify-content: flex-start; width: 100%; }}
.st-key-rev_cola [data-testid="stButton"] button p {{ font-size: 13px; text-align: left; line-height: 1.35; color: #33475B; }}
.st-key-rev_cola [class*="_on"] button {{ background: #E3EEF2 !important; border-color: #5E9DB8 !important; }}
.st-key-rev_seguras {{ background: #E9F4F2; border-radius: 12px; padding: 8px 12px; justify-content: space-between; }}
.st-key-rev_seguras [data-testid="stMarkdownContainer"] p {{ margin: 0; }}
.rev-seg {{ display: inline-block; font-size: 13.5px; font-weight: 700; border-radius: 999px; padding: 4px 12px;
  margin-top: 6px; }}
.rev-seg.ok {{ background: #E1F2EF; color: #2E6B64; }} .rev-seg.duda {{ background: #FBEBD3; color: #8A5A0B; }}
.rev-seg.mal {{ background: #FBE6DC; color: #9A3F18; }} .rev-seg.muestra {{ background: #E3EEF7; color: #1F4E79; }}
.st-key-rr_tarjeta h4 {{ margin: 6px 0 4px 0; color: {AZUL}; }}
.rev-cab b {{ display: block; font-size: 19px; color: {AZUL}; font-weight: 800; }}
.rev-cab span {{ font-size: 12.5px; color: {GRIS_TEXTO}; }}
.rev-chk {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0 12px; }}
.rev-chk span {{ font-size: 12.5px; border-radius: 999px; padding: 3px 10px; font-weight: 600; }}
.rev-chk .ok {{ background: #E1F2EF; color: #2E6B64; }} .rev-chk .wa {{ background: #FBEBD3; color: #8A5A0B; }}
[class*="st-key-revac_"] {{ border: 1px solid {LINEA}; border-radius: 12px; padding: 10px 12px 4px; margin-bottom: 4px;
  background: #fff; }}
[class*="st-key-revac_"][class*="_wa"] {{ border-color: {AMARILLO}; background: #FFFBF3; }}
[class*="st-key-revac_"] [data-testid="stTextInput"] input {{ font-weight: 700; color: {AZUL}; font-size: 15px; }}
.rev-txt {{ font-size: 13.5px; color: #3D5A6E; line-height: 1.5; margin: 0; max-height: 9.5em; overflow-y: auto; }}
.rev-txt b {{ color: {AZUL}; }}
.st-key-rev_acciones {{ justify-content: flex-end; position: sticky; bottom: 0; background: #fff; padding: 10px 0;
  border-top: 1px solid {LINEA}; z-index: 5; }}
.cq-k {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin: 4px 0 16px; }}
.cq-k > div {{ background: {AIRE}; border-radius: 14px; padding: 12px 14px; border-left: 0; }}
.cq-k > div.wa {{ background: #FDF1E3; }} .cq-k > div.ok {{ background: #E9F4F2; }}
.cq-k b {{ display: block; font-size: 26px; font-weight: 800; color: {AZUL}; line-height: 1.1; }}
.cq-k span {{ font-size: 13px; color: {GRIS_TEXTO}; }}
.cq-k em {{ font-style: normal; font-size: 11px; color: {GRIS_TEXTO}; }}
.cq-spark {{ display: flex; gap: 2px; align-items: flex-end; height: 30px; margin-top: 8px; }}
.cq-spark i {{ flex: 1; background: #5E9DB8; border-radius: 2px; }}
[class*="st-key-cq_t_"] {{ border: 1px solid {LINEA}; border-radius: 12px; padding: 8px 12px; background: #fff;
  justify-content: space-between; }}
[class*="st-key-cq_t_"] [data-testid="stMarkdownContainer"] p {{ margin: 0; font-size: 14.5px; }}
.cq-dot {{ display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 10px; }}
.cq-r {{ display: grid; grid-template-columns: minmax(110px, 40%) 1fr 48px; gap: 10px; align-items: center;
  padding: 6px 0; border-bottom: 1px solid {LINEA}; font-size: 14px; color: {AZUL}; }}
.cq-r:last-child {{ border-bottom: 0; }}
.cq-r .b {{ height: 9px; background: {AIRE}; border-radius: 6px; overflow: hidden; }}
.cq-r .b i {{ display: block; height: 100%; border-radius: 6px; }}
.cq-r .v {{ text-align: right; font-weight: 800; }}
.cq-vacio {{ color: {GRIS_TEXTO}; font-size: 13px; }}
@media (max-width: 640px) {{ .cq-k {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
.st-key-mis_cantones {{ gap: 6px; }}
.mc-h {{ display: flex; align-items: baseline; gap: 10px; }}
.mc-h b {{ font-size: 17px; font-weight: 800; color: {AZUL}; }} .mc-h span {{ font-size: 12.5px; color: {GRIS_TEXTO}; }}
.mc-bar {{ display: flex; height: 10px; border-radius: 6px; overflow: hidden; background: {AIRE}; margin-top: 6px; }}
.mc-bar i {{ display: block; height: 100%; }}
.mc-l {{ display: flex; flex-wrap: wrap; gap: 6px; }}
.mc-l span {{ font-size: 13px; color: #33475B; background: {AIRE}; border-radius: 8px; padding: 4px 10px; }}
.mc-l b {{ color: {AZUL}; }}
[class*="st-key-sugfila_"] {{ border-top: 1px solid {LINEA}; padding-top: 8px; justify-content: space-between; }}
[class*="st-key-sugfila_"] [data-testid="stMarkdownContainer"] p {{ margin: 0; }}
.le td {{ font-variant-numeric: tabular-nums; }}
.le-a {{ margin-left: 6px; font-size: 12px; font-weight: 700; color: #9A3F18; background: #FBE6DC; border-radius: 999px;
  padding: 2px 8px; }}
.lm-lista {{ margin: 2px 0 6px; }}
.lm-mes {{ display: flex; align-items: center; gap: 10px; margin: 16px 0 2px; font-size: 13px; font-weight: 800;
  color: #2C6A8C; }}
.lm-mes:after {{ content: ""; flex: 1; height: 1px; background: {LINEA}; }}
.lm-mes em {{ font-style: normal; font-weight: 400; color: {GRIS_TEXTO}; font-size: 12px; order: 2; }}
.lm-mes:after {{ order: 1; }}
details.lm {{ border-bottom: 1px solid {LINEA}; }}
details.lm summary {{ list-style: none; cursor: pointer; display: grid; grid-template-columns: 46px minmax(0,1fr) auto;
  gap: 12px; align-items: center; padding: 9px 4px; border-radius: 8px; }}
details.lm summary::-webkit-details-marker {{ display: none; }}
details.lm summary:hover {{ background: {AIRE}; }}
.lm-d {{ text-align: center; font-size: 11px; color: {GRIS_TEXTO}; line-height: 1.05; text-transform: lowercase; }}
.lm-d b {{ display: block; font-size: 19px; color: {AZUL}; font-weight: 800; }}
.lm-t {{ color: #1F3547; font-size: 15px; line-height: 1.35; }}
.lm-tema {{ display: flex; align-items: center; gap: 6px; font-size: 12px; color: {GRIS_TEXTO}; margin-top: 2px; }}
.lm-tema i {{ width: 7px; height: 7px; border-radius: 50%; display: inline-block; flex: none; }}
.lm-ok {{ font-size: 11.5px; color: #2E6B64; background: #E1F2EF; border-radius: 999px; padding: 2px 9px;
  white-space: nowrap; font-weight: 700; }}
details.lm[open] summary {{ background: {AIRE}; }}
.lm-cuerpo {{ padding: 4px 8px 12px 62px; }}
.lm-cuerpo p {{ color: #3D5A6E; font-size: 14.5px; line-height: 1.55; margin: 6px 0; }}
.lm-pie {{ color: {GRIS_TEXTO}; font-size: 12px; }}
.acta-orig {{ color: #2C6A8C !important; font-weight: 700; text-decoration: none; white-space: nowrap; }}
.acta-orig:hover {{ text-decoration: underline; }}
.acta-orig span {{ font-size: 14px; vertical-align: -2px; }}
.st-key-idx_movil {{ display: none; }}
@media (max-width: 640px) {{ .st-key-idx_acu {{ display: none; }} .st-key-idx_movil {{ display: block; }}
  .lm-cuerpo {{ padding-left: 8px; }} }}
.acu-head .t1 {{ font-size: 13px; font-weight: 700; }}
.acu-head .t2 {{ font-size: 22px; font-weight: 800; color: {AZUL}; line-height: 1.2; }}
.acu-head .t3 {{ font-size: 13px; color: {GRIS_TEXTO}; margin: 2px 0 8px; }}

.acu-pie .vot {{ margin-left: 6px; }}
.dif-tit {{ color: {GRIS_TEXTO}; font-size: 13px; margin: 8px 0 4px; }}
.dif-tit b {{ color: {AZUL}; }}
.dif-fila {{ display: grid; grid-template-columns: minmax(110px, 1fr) 1.2fr 86px; gap: 10px; align-items: center;
            padding: 5px 0; }}
.dif-fila .t {{ color: {AZUL}; font-size: 14px; font-weight: 600; }}
.dif-fila .b {{ height: 10px; background: #EEF1F3; border-radius: 5px; overflow: hidden; }}
.dif-fila .b i {{ display: block; height: 10px; border-radius: 5px; }}
.dif-fila .v {{ color: {AZUL}; font-size: 13px; font-weight: 700; text-align: right; }}
.dif-igual {{ color: #3D5A6E; font-size: 15px; }}
.preg-pasos {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; margin: 14px 0 8px; }}
.cal-leyenda {{ display: flex; flex-wrap: wrap; gap: 14px; font-size: 13px; color: {GRIS_TEXTO}; margin: 2px 0 8px; }}
.cal-leyenda i, .cal-cab i {{ display: inline-grid; place-items: center; width: 20px; height: 20px; border-radius: 5px;
                             font-style: normal; font-weight: 800; font-size: 12px; margin-right: 6px; }}
.cal-cab {{ display: flex; align-items: center; gap: 6px; margin-bottom: 6px; }}
.cal-cab i {{ width: 34px; height: 34px; font-size: 16px; border-radius: 8px; }}
.cal-cab b {{ color: {AZUL}; font-size: 17px; }}
.cal-cab span {{ color: {GRIS_TEXTO}; font-size: 13px; }}
.paso-card {{ background: {AIRE}; border-radius: 18px; padding: 16px 18px; height: 100%; }}
.paso-card b {{ display: block; color: {AZUL}; font-size: 16px; margin: 6px 0 4px; }}
.paso-card span {{ color: #3D5A6E; font-size: 14px; line-height: 1.5; }}
.paso-card .num {{ width: 30px; height: 30px; border-radius: 50%; color: #fff; display: grid; place-items: center;
                  font-weight: 800; font-size: 14px; }}
.ctl-tira {{ display: flex; flex-wrap: wrap; gap: 4px; margin: 4px 0 10px; }}
.ctl-tira span {{ min-width: 30px; height: 26px; border-radius: 6px; display: grid; place-items: center;
                 font-size: 12px; font-weight: 700; color: #fff; padding: 0 4px; }}
.ctl-sem {{ display: flex; flex-wrap: wrap; gap: 3px; margin: 4px 0 8px; }}
.ctl-sem span {{ width: 18px; height: 18px; border-radius: 4px; }}
.ctl-leyenda {{ display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: {GRIS_TEXTO}; }}
.ctl-leyenda i {{ display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; }}
.asis-frase {{ font-size: 17px; line-height: 1.5; color: {AZUL}; margin: 2px 0 10px; }}
.asis-leyenda {{ display: flex; flex-wrap: wrap; gap: 14px; font-size: 13px; color: {GRIS_TEXTO}; margin-bottom: 4px; }}
.asis-leyenda i {{ display: inline-block; width: 11px; height: 11px; border-radius: 3px; margin-right: 5px;
                  vertical-align: -1px; }}
.asis-fila {{ display: grid; grid-template-columns: 38px minmax(0, 1.3fr) minmax(0, 1fr) 62px; gap: 12px;
             align-items: center; padding: 9px 0; border-top: 1px solid #EEF1F3; }}
.asis-ini {{ width: 36px; height: 36px; border-radius: 50%; background: #E3EEF2; color: {AZUL}; display: grid;
            place-items: center; font-size: 13px; font-weight: 700; }}
.asis-nom {{ font-weight: 700; color: {AZUL}; font-size: 15px; line-height: 1.25; overflow-wrap: anywhere; }}
.asis-car {{ color: {GRIS_TEXTO}; font-size: 13px; line-height: 1.3; }}
.asis-barra {{ display: flex; height: 11px; border-radius: 6px; overflow: hidden; background: #EEF1F3; }}
.asis-num {{ text-align: right; font-size: 14px; color: {AZUL}; font-weight: 600; }}
.asis-saber {{ background: {AIRE}; border-radius: 16px; padding: 10px 16px; margin: 4px 0 12px; }}
.asis-saber .tit {{ font-size: 12px; font-weight: 700; color: {VERDE}; text-transform: uppercase; letter-spacing: .04em;
                   margin: 4px 0 2px; }}
.asis-saber .ins {{ display: flex; gap: 10px; align-items: center; padding: 7px 0; border-top: 1px solid #E4E9EC;
                   color: {AZUL}; font-size: 15px; line-height: 1.45; }}
.asis-saber .ins:first-of-type {{ border-top: 0; }}
.asis-saber .ic {{ width: 30px; height: 30px; border-radius: 9px; display: grid; place-items: center; flex: none; }}
.asis-saber .ic span {{ font-size: 18px; }}
.asis-grupo {{ font-size: 12px; font-weight: 700; color: {VERDE}; letter-spacing: .04em; margin: 14px 0 2px; }}
.asis-p {{ display: grid; grid-template-columns: minmax(160px, 1fr) minmax(0, 1.5fr) 64px; gap: 14px; align-items: center;
          padding: 7px 0; border-top: 1px solid #EEF1F3; }}
.asis-p .n b {{ color: {AZUL}; font-size: 15px; display: block; line-height: 1.25; }}
.asis-p .n span {{ color: {GRIS_TEXTO}; font-size: 12px; }}
.asis-p .d {{ display: flex; flex-wrap: wrap; gap: 4px; }}
.asis-p .d i {{ width: 14px; height: 14px; border-radius: 50%; display: block; }}
.asis-p .c {{ text-align: right; color: {AZUL}; font-weight: 700; font-size: 14px; }}
.asis-ficha {{ display: flex; flex-wrap: wrap; gap: 20px; align-items: center; background: #fff; border: 1px solid {LINEA};
              border-radius: 18px; padding: 16px 18px; margin: 6px 0 10px; }}
.asis-ficha .pers {{ display: flex; gap: 12px; align-items: center; flex: 1; min-width: 210px; }}
.asis-ficha .pers b {{ color: {AZUL}; font-size: 17px; display: block; }}
.asis-ficha .pers span {{ color: {GRIS_TEXTO}; font-size: 13px; }}
.asis-ficha .pct {{ text-align: center; min-width: 100px; }}
.asis-ficha .pct b {{ display: block; font-size: 30px; color: #2E6B64; line-height: 1.1; }}
.asis-ficha .pct span {{ color: {GRIS_TEXTO}; font-size: 12px; }}
.asis-ficha .comp {{ flex: 1.2; min-width: 230px; font-size: 13px; color: {AZUL}; }}
.asis-ficha .comp > div {{ display: flex; align-items: center; gap: 8px; margin: 3px 0; }}
.asis-ficha .comp .l {{ width: 150px; color: {GRIS_TEXTO}; font-size: 12px; }}
.asis-ficha .comp .b {{ flex: 1; height: 8px; background: #EEF1F3; border-radius: 4px; overflow: hidden; }}
.asis-ficha .comp .b i {{ display: block; height: 8px; border-radius: 4px; }}
.asis-ficha .comp p {{ margin: 6px 0 0; color: #2E6B64; font-size: 13px; }}
.asis-ficha .comp p.g {{ color: {GRIS_TEXTO}; margin-top: 2px; }}
.asis-grid {{ overflow-x: auto; margin: 4px 0 6px; border: 1px solid #E3E8EB; border-radius: 14px; }}
.asis-grid table {{ border-collapse: separate; border-spacing: 3px; font-size: 12px; margin: 4px; }}
.asis-grid th, .asis-grid td {{ border: 0 !important; }}
.asis-grid th {{ color: {GRIS_TEXTO}; font-weight: 600; white-space: nowrap; padding: 2px; vertical-align: bottom; }}
.asis-grid th .f {{ display: block; color: {AZUL}; }} .asis-grid th .s {{ display: block; font-weight: 400; font-size: 11px; }}
.asis-grid .n {{ position: sticky; left: 0; background: #fff; z-index: 1; color: {AZUL}; font-size: 13px;
  white-space: nowrap; padding: 2px 10px 2px 6px; min-width: 150px; }}
.asis-grid td.n span {{ display: block; font-size: 11px; color: {GRIS_TEXTO}; }}
.asis-grid .t {{ position: sticky; left: 166px; background: #fff; z-index: 1; text-align: right; white-space: nowrap;
  padding: 2px 10px 2px 4px; border-right: 1px solid #E3E8EB !important; }}
.asis-grid td.t b {{ font-size: 14px; }} .asis-grid td.t span {{ font-size: 11px; color: {GRIS_TEXTO}; margin-left: 5px; }}
.asis-grid td.n, .asis-grid td.t {{ line-height: 1.15; }}
.asis-grid td.c {{ width: 40px; min-width: 40px; height: 26px; padding: 0; border-radius: 6px; text-align: center;
  color: #fff; font-weight: 700; }}
.asis-grid td.c.vacio {{ background: #F1F3F4; }} .asis-grid td.c.libre {{ background: #DDE3E7; color: #7A8A95; }}
.asis-grid tr.g td {{ padding-top: 12px; font-weight: 800; font-size: 12px; text-transform: uppercase;
  letter-spacing: .04em; color: {VERDE}; }}
.asis-grid tr.g td em {{ text-transform: none; font-weight: 400; font-style: normal; color: {GRIS_TEXTO}; letter-spacing: 0; }}
.asis-grid tr.part td {{ background: {AIRE}; }} .asis-grid tr.part td.n {{ font-weight: 700; background: {AIRE}; }}
.asis-grid tr.part td.c.pct {{ font-weight: 800; font-size: 12px; }}
@media (max-width: 640px) {{ .asis-grid .n {{ min-width: 110px; max-width: 110px; white-space: normal; }}
  .asis-grid .t {{ left: 126px; }} }}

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
.hero .etiqueta {{ font-size: 14px; font-weight: 700; color: #C9DBE6; margin-bottom: 6px; }}
.hero.con-cifras {{ min-height: 0; padding: 26px 34px 26px; }}
.hero.con-cifras h1 {{ font-size: clamp(26px, 3vw, 38px); max-width: 34ch; margin-bottom: 18px; }}
.hero.con-cifras svg {{ width: min(26%, 250px); opacity: .9; }}
.cifras {{ display: flex; flex-wrap: wrap; row-gap: 12px; position: relative; z-index: 1; max-width: 76%; }}
.cifra {{ padding: 0 24px; border-left: 1px solid rgba(255,255,255,.25); }}
.cifra:first-child {{ padding-left: 0; border-left: 0; }}
.cifra b {{ display: block; font-size: 28px; font-weight: 800; line-height: 1.1; color: #fff; }}
.cifra b.txt {{ font-size: 20px; line-height: 1.4; }}
.cifra span {{ font-size: 13px; color: #C9DBE6; }}
.st-key-barra_superior {{ margin: -6px 0 6px; }}
.st-key-barra_filtros {{ background: {AIRE}; border-radius: 20px; padding: 14px 18px 4px; margin: 0 0 18px; }}
.filtros-titulo {{ font-weight: 800; font-size: 15px; margin-bottom: -6px; }}
.st-key-caja_compartir h4, .st-key-caja_informe h4 {{ margin: 0 0 2px; padding: 0; font-size: 19px; }}
[data-testid="stHorizontalBlock"]:has(.st-key-ficha_lateral) {{ align-items: stretch !important; }}
[data-testid="stLayoutWrapper"]:has(> .st-key-ficha_lateral) {{ position: sticky; top: 4.4rem; z-index: 2;
                                                              align-self: flex-start; }}
[class*="st-key-subc_"] {{ border: 1px solid #E3E8EB; border-radius: 14px; padding: 10px 14px 8px;
  background: #fff; height: 100%; }}
.sub-h {{ display:flex; justify-content:space-between; align-items:baseline; gap:8px; margin: 2px 0 4px; }}
.sub-h span {{ font-weight:800; font-size:16px; color:{AZUL}; line-height:1.2; }}
.sub-h em {{ font-style:normal; font-size:12px; color:#6B7C88; white-space:nowrap; }}
[class*="st-key-subc_"] [data-testid="stButton"] button {{ justify-content:flex-start; padding:4px 0 0; min-height:0;
  font-size:13.5px; color:#33475B; text-align:left; }}
[class*="st-key-subc_"] [data-testid="stButton"] button:hover {{ color:{AZUL}; text-decoration:underline; }}
[class*="st-key-subc_"] [data-testid="stButton"] button p {{ font-size:13.5px; text-align:left; }}
[class*="st-key-subc_"] [data-testid="stButton"] button > div {{ justify-content:flex-start; width:100%; }}
.sub-b {{ height:8px; background:{AIRE}; border-radius:6px; overflow:hidden; margin: 0 0 4px; }}
.sub-b i {{ display:block; height:100%; border-radius:6px; }}
[class*="st-key-subc_"] [data-testid="stExpander"] details {{ border:0; }}
[class*="st-key-subc_"] [data-testid="stExpander"] summary {{ padding:4px 0; font-size:12.5px; color:#2C6A8C; }}
.st-key-ultima_ses {{ background: {AIRE}; border-radius: 18px; padding: 14px 18px 6px; margin-bottom: 6px; gap: 0; }}
.ult-cab {{ display:flex; justify-content:space-between; gap:10px; align-items:baseline; flex-wrap:wrap; }}
.ult-et {{ font-weight:800; font-size:16px; color:{AZUL}; }}
.ult-f {{ font-size:13px; color:{VERDE}; font-weight:700; }}
.ult ul {{ list-style:none; padding:0; margin:8px 0 2px; }}
.ult li {{ display:flex; gap:9px; align-items:baseline; font-size:15px; color:#24384A; padding:3px 0; }}
.ult li i {{ width:9px; height:9px; border-radius:50%; flex:none; transform: translateY(-1px); }}
.ult-mas {{ font-size:13px; color:#6B7C88; padding-left:18px; }}
.st-key-ultima_ses [data-testid="stButton"] button {{ padding:0; color:#2C6A8C; }}
.cmp {{ font-family: Figtree, sans-serif; color:{AZUL}; }}
.cmp-tab {{ width:100%; border-collapse:collapse; margin: 6px 0 18px; font-size:15px; }}
.cmp-tab th, .cmp-tab td {{ border:0 !important; border-bottom:1px solid #EDF0F2 !important; padding:9px 8px; }}
.cmp-tab th {{ text-align:left; font-weight:400; color:#5B6B77; width:38%; }}
.cmp-tab td {{ font-weight:700; width:31%; }}
.cmp-tab td.ca {{ font-weight:800; font-size:16px; }}
.cmp-tab td.ca i {{ display:inline-block; width:11px; height:11px; border-radius:3px; margin-right:7px; }}
.cmp-sub {{ font-weight:800; font-size:16px; margin: 4px 0 8px; }}
.cmp-t {{ display:grid; grid-template-columns: minmax(110px, 30%) 1fr; column-gap:12px; row-gap:3px;
  align-items:center; margin: 8px 0 12px; }}
.cmp-n {{ grid-row: span 2; font-size:14px; }}
.cmp-b {{ display:flex; align-items:center; gap:8px; height:12px; }}
.cmp-b i {{ display:block; height:10px; border-radius:5px; min-width:3px; }}
.cmp-b span {{ font-size:12px; color:#5B6B77; white-space:nowrap; }}
.ficha-lat {{ background: {AIRE}; border-radius: 20px; padding: 18px 18px 14px; }}
.ficha-lat .prov {{ color: {VERDE}; font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; }}
.ficha-lat h2 {{ margin: 2px 0 10px; font-size: 26px; padding: 0; line-height: 1.1; }}
.ficha-lat .frase {{ color: {AZUL}; font-size: 15px; line-height: 1.5; margin: 12px 0 10px; }}
.ficha-lat dl {{ margin: 0; border-top: 1px solid #E2E7EB; padding-top: 8px; }}
.ficha-lat dt {{ color: {GRIS_TEXTO}; font-size: 12px; margin-top: 8px; }}
.ficha-lat dd {{ color: {AZUL}; font-size: 15px; font-weight: 700; margin: 0; }}
.mapa-cerca {{ position: relative; background: #fff; border-radius: 14px; overflow: hidden; }}
.mapa-cerca svg.zoom {{ width: 100%; height: auto; display: block; }}
.mapa-cerca svg.pais {{ position: absolute; right: 6px; bottom: 6px; width: 26%; height: auto;
                       background: rgba(255,255,255,.9); border-radius: 6px; padding: 2px; }}
[class*="st-key-dl_hist_"] {{ margin-top: -14px; }}
.comp-cab {{ display: flex; gap: 14px; align-items: center; margin-bottom: 4px; }}
.comp-cab img {{ width: 38px; border-radius: 8px; box-shadow: 0 2px 10px rgba(11,57,84,.18); flex: none; }}
.comp-cab h4 {{ margin: 0 0 2px; padding: 0; font-size: 19px; }}
.comp-cab p {{ margin: 0; color: {GRIS_TEXTO}; font-size: 14px; line-height: 1.4; }}
.ficha .nota {{ color: {GRIS_TEXTO}; font-size: 12px; margin: 2px 0 0; }}
.guia-banda {{ height: 150px; border-radius: 20px; display: flex; align-items: center; justify-content: center;
              margin-bottom: 18px; position: relative; overflow: hidden; }}
.guia-icono {{ width: 88px; height: 88px; border-radius: 26px; background: #fff; display: grid; place-items: center; }}
.guia-paso {{ color: {VERDE}; font-weight: 700; font-size: 14px; margin-bottom: 4px; }}
.guia-titulo {{ font-weight: 800; font-size: 28px; line-height: 1.12; color: {AZUL}; margin-bottom: 8px; }}
.guia-texto {{ font-size: 17px; line-height: 1.55; color: #3D5A6E; min-height: 80px; }}
.guia-puntos {{ display: flex; gap: 7px; margin: 18px 0 8px; }}
.guia-puntos .punto {{ width: 10px; height: 10px; border-radius: 999px; background: #D5DCE1; }}
.guia-puntos .punto.activo {{ width: 32px; background: {AZUL}; }}
[data-testid="stPopoverButton"] {{ min-height: 0; }}
.frase-mes {{ font-size: 17px; line-height: 1.55; color: #3D5A6E; margin: 4px 0 6px; }}
.frase-mes b {{ color: {AZUL}; }}
.solo-movil {{ display: none; }}
[data-testid="stDataFrame"], [data-testid="stDataEditor"] {{ max-width: 100%; }}

/* Tabletas */
@media (max-width: 900px) {{
  .hero {{ padding: 26px 26px 28px; }}
  .hero svg {{ width: 46%; opacity: .55; }}
}}
/* Teléfonos */
@media (max-width: 640px) {{
  .block-container {{ padding: 4.2rem 0.9rem 6rem !important; }}
  .hero {{ border-radius: 20px; padding: 22px 20px 24px; min-height: 0; margin-bottom: 12px; }}
  .hero h1 {{ font-size: 28px; max-width: none; }}
  .hero p {{ font-size: 15px; margin-bottom: 12px; }}
  .hero .chip {{ font-size: 12px; padding: 4px 10px; }}
  .hero svg {{ width: 55%; right: -20px; bottom: -10px; opacity: .25; }}
  .st-key-barra_filtros {{ padding: 12px 12px 2px; border-radius: 16px; }}
  .hero.con-cifras {{ padding: 20px 18px; }}
  .cifras {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); max-width: none; gap: 12px; }}
  .cifra, .cifra:first-child {{ padding: 0; border: 0; }}
  .cifra b {{ font-size: 22px; }}
  .cifra b.txt {{ font-size: 16px; }}
  .guia-titulo {{ font-size: 24px; }}
  .guia-texto {{ font-size: 16px; min-height: 0; }}
  .solo-movil {{ display: block; background: {AIRE}; border-radius: 14px; padding: 10px 14px; font-size: 14px;
                 margin: 0 0 12px; color: {AZUL}; }}
  .kpis {{ grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-bottom: 14px; }}
  .kpi {{ padding: 12px 14px; border-radius: 16px; }}
  .kpi .ico {{ width: 32px; height: 32px; font-size: 16px; margin-bottom: 6px; }}
  .kpi b {{ font-size: 24px; }}
  .kpi b.txt {{ font-size: 16px; }}
  .kpi span {{ font-size: 13px; }}
  .st-key-buscador {{ padding: 20px 16px 14px; border-radius: 20px; }}
  .ficha {{ flex-direction: column; align-items: stretch; gap: 10px; padding: 16px 18px; border-radius: 18px; }}
  .ficha h2 {{ font-size: 24px; }}
  .ficha .frase {{ font-size: 16px; }}
  .ficha .minimapa {{ width: 140px; margin: 0 auto; }}
  .asis-fila {{ grid-template-columns: 34px minmax(0, 1fr) 54px; row-gap: 6px; }}
  .asis-p {{ grid-template-columns: minmax(0, 1fr) 56px; row-gap: 6px; }}
  .asis-p .d {{ grid-column: 1 / 3; grid-row: 2; }}
  .asis-saber .ins {{ font-size: 14px; }}
  .asis-barra {{ grid-column: 2 / 4; grid-row: 2; }}
  .asis-frase {{ font-size: 16px; }}
  [data-testid="stLayoutWrapper"]:has(> .st-key-ficha_lateral) {{ position: static; }}
  [data-testid="stColumn"]:has(.st-key-ficha_lateral) {{ order: -1; }}  /* en el teléfono, la ficha primero */
  .ficha-lat .mapa-cerca {{ max-width: 320px; }}
  .st-key-portada {{ padding: 16px 12px 12px; border-radius: 20px; }}
  .st-key-portada h1 {{ font-size: 21px !important; }}
  .st-key-portada [data-testid="stForm"] [data-testid="stHorizontalBlock"] {{ flex-wrap: nowrap !important; gap: 6px; }}
  .st-key-portada [data-testid="stForm"] [data-testid="stColumn"] {{ min-width: 0 !important; width: auto !important; }}
  .st-key-portada [data-testid="stForm"] [data-testid="stColumn"]:last-child {{ flex: 0 0 52px !important; }}
  .st-key-portada [data-testid="stFormSubmitButton"] button {{ padding: 0; min-height: 44px; }}
  .st-key-portada [data-testid="stFormSubmitButton"] button p {{ display: none; }}
  .st-key-portada input {{ min-height: 44px; font-size: 15px; }}
  .st-key-atajos > div:nth-child(4) {{ display: none; }}
  .st-key-atajos p.ej {{ display: none; }}
  .dif-fila {{ grid-template-columns: minmax(90px, 1fr) 1fr 72px; }}
  .cifras-linea span {{ margin: 0 6px; }}
  .paso-card {{ margin-bottom: 8px; }}
  .st-key-nav_movil {{ display: flex !important; position: fixed; left: 0; right: 0; bottom: 0; z-index: 999990;
                      background: #fff; border-top: 1px solid {LINEA}; padding: 4px 2px calc(4px + env(safe-area-inset-bottom));
                      flex-direction: row !important; flex-wrap: nowrap !important; justify-content: space-around;
                      gap: 0 !important; box-shadow: 0 -4px 14px rgba(11,57,84,.06); }}
  .st-key-nav_movil > div {{ flex: 1 1 0; min-width: 0; width: auto !important; }}
  .st-key-nav_movil a {{ flex-direction: column; gap: 0; padding: 4px 0; justify-content: center; }}
  .st-key-nav_movil a p {{ font-size: 11px !important; white-space: nowrap; }}
  .st-key-nav_movil a span {{ font-size: 22px; }}
  .cal-mes table {{ min-width: 0; border-spacing: 2px; table-layout: fixed; }}
  .cal-mes th, .cal-mes td {{ white-space: nowrap; overflow: visible; padding: 0 !important; word-break: keep-all;
                             letter-spacing: -0.2px; }}
  .cal-mes td {{ height: 30px; font-size: 11px; border-radius: 5px; }}
  .cal-mes th {{ font-size: 10px; }}
  .cal-mes th.anio {{ font-size: 11px; width: 32px; padding-right: 2px; }}
  .cal-mes td.tot, .cal-mes th.tot {{ width: 30px; padding-left: 2px; font-size: 11px; }}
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


# ---------- Sesión recordada en el dispositivo (para no tener que entrar de nuevo cada vez)
import base64 as _b64
import hashlib as _hashlib
import hmac as _hmac_mod
import time as _time_mod

COOKIE_SESION = "civica_sesion"
DIAS_SESION = int(os.getenv("DIAS_SESION", "30"))
_SECRETO = (os.getenv("SESSION_SECRET") or _hashlib.sha256(
    ("civica|" + CLAVE_MAESTRA + "|" + os.getenv("DATABASE_URL", "local")).encode()).hexdigest()).encode()


def _huella_admin() -> str:
    return _hashlib.sha256(("admin|" + CLAVE_MAESTRA).encode()).hexdigest()[:16]


def _firmar(carga: str) -> str:
    return _hmac_mod.new(_SECRETO, carga.encode(), _hashlib.sha256).hexdigest()[:32]


def crear_ficha(usuario: str) -> str:
    huella = _huella_admin() if usuario == "admin" else (almacen.datos_sesion(usuario) or (None, ""))[1]
    carga = _b64.urlsafe_b64encode(json.dumps(
        {"u": usuario, "e": int(_time_mod.time()) + DIAS_SESION * 86400, "h": huella}).encode()).decode()
    return f"{carga}.{_firmar(carga)}"


def leer_ficha(ficha: str):
    try:
        carga, firma = ficha.split(".")
        if not _hmac_mod.compare_digest(firma, _firmar(carga)):
            return None
        d = json.loads(_b64.urlsafe_b64decode(carga.encode()))
        if d["e"] < _time_mod.time():
            return None
        if d["u"] == "admin":
            if CLAVE_MAESTRA and d["h"] == _huella_admin():
                return {"usuario": "admin", "nombre": "Administración principal", "rol": "admin"}
            return None
        res = almacen.datos_sesion(d["u"])
        return res[0] if res and _hmac_mod.compare_digest(res[1], d["h"]) else None
    except Exception:
        return None


def _galleta(valor: str, segundos: int):
    """Guarda (o borra, con 0 segundos) la sesión en el navegador."""
    st.html(f"<script>document.cookie='{COOKIE_SESION}={valor}; max-age={segundos}; path=/; SameSite=Lax'"
            f" + (location.protocol === 'https:' ? '; Secure' : '');</script>", unsafe_allow_javascript=True)


def recordar_sesion(usuario: str):
    st.session_state["galleta_pendiente"] = (crear_ficha(usuario), DIAS_SESION * 86400)


def olvidar_sesion():
    st.session_state["galleta_pendiente"] = ("", 0)
    st.session_state["sin_recuperar"] = True  # no volver a entrar con la galleta vieja en esta visita


def restaurar_sesion():
    """Al abrir la página: si el navegador tiene una sesión válida, se entra sin pedir contraseña."""
    if st.session_state.get("usuario") or st.session_state.get("sin_recuperar"):
        return
    try:
        ficha = st.context.cookies.get(COOKIE_SESION)
    except Exception:
        ficha = None
    if ficha:
        datos = leer_ficha(ficha)
        if datos:
            st.session_state.usuario = datos
        else:
            olvidar_sesion()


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
def _preparar_datos():
    """Descarga las tablas (desde la memoria si no cambiaron) y prepara lo que usa toda la página."""
    df_todos = almacen.acuerdos_df()
    actas_todas = almacen.actas_df()
    asis_todos = almacen.asistencia_df()

    def calcular():
        d, a, s = df_todos, actas_todas, asis_todos
        if "url" not in a:
            a["url"] = ""
        a["url"] = a["url"].fillna("")
        d["url"] = d.acta_id.map(a.set_index("id")["url"]).fillna("") if len(a) else ""
        estado = dict(zip(a.id, a.estado))
        d["estado"] = d.acta_id.map(estado).fillna("publicada")
        d["anio"] = d["fecha"].fillna("").str[:4]
        # Acuerdos de puro trámite (aprobar actas, orden del día): se reconocen solos, también los ya guardados,
        # salvo que alguien los haya clasificado a mano. No se muestran al público ni cuentan en los análisis.
        if not d.empty:
            sub_t = d.titulo.fillna("").map(tz.tramite_de)
            manual = d["manual"].fillna(0).astype(int).astype(bool) if "manual" in d else False
            es_t = (sub_t != "") & ~manual & (d.tema != tz.TRAMITE)
            d.loc[es_t, "tema"] = tz.TRAMITE
            d.loc[es_t, "subtema"] = sub_t[es_t]
        # Asistencia: cantón, fecha y sesión se toman del acta
        ai = a.set_index("id")
        for c in ("canton", "fecha", "sesion"):
            s[c] = s.acta_id.map(ai[c]).fillna(s[c]).astype(str)
        s["estado_acta"] = s.acta_id.map(estado).fillna("publicada")
        s["anio"] = s.fecha.str[:4]
        return d, a, s
    return almacen.derivado("datos_pagina", ("acuerdos", "actas", "asistencia"), calcular)


try:
    df_todos, actas_todas, asis_todos = _preparar_datos()
    try:
        IGNORADOS = set(json.loads(almacen.leer_config("control_ignorados") or "[]"))
    except (ValueError, TypeError):
        IGNORADOS = set()
    terminos = tz.parsear(texto_tesauro())
    HAY_USUARIOS = not almacen.usuarios_df().empty
    restaurar_sesion()
    try:  # si hay actas esperando en la cola y ya se renovó la cuota, se leen en segundo plano
        cola.iniciar(terminos)
    except Exception:
        pass
except Exception as e:
    st.markdown(f'<div class="hero"><h1>Acuerdos municipales</h1><p>No se pudo conectar con la base de datos.</p>{ARCOS}</div>',
                unsafe_allow_html=True)
    detalle = str(e).splitlines()[0][:300]
    st.error("**No se pudo conectar con la base de datos.** Revise la línea `DATABASE_URL` en los *Secrets* "
             "(sobre todo la contraseña) y reinicie la aplicación con **Reboot app**.")
    st.code(detalle, language=None)
    st.stop()

# Al público solo se le muestran los acuerdos de actas aprobadas (publicadas)
ESTADO_ACTA = dict(zip(actas_todas.id, actas_todas.estado))
TRAMITES = df_todos[(df_todos.estado == "publicada") & (df_todos.tema == tz.TRAMITE)]
df = df_todos[(df_todos.estado == "publicada") & (df_todos.tema != tz.TRAMITE)].copy()
PENDIENTES = actas_todas[actas_todas.estado == "borrador"]
ASIS = asis_todos[asis_todos.estado_acta == "publicada"].copy()
APP_URL = os.getenv("APP_URL", "https://acuerdosmunicipalescostarica.streamlit.app").rstrip("/")
CANTON_URL = st.query_params.get("canton", "") or st.session_state.get("canton_enlace", "")
if CANTON_URL:
    st.session_state.canton_enlace = CANTON_URL
orden_temas = df_todos.tema.value_counts().index.tolist()


def _dispositivo() -> tuple[str, bool]:
    """Tipo de dispositivo según el navegador, y si parece un robot (por ejemplo, el despertador)."""
    try:
        ua = st.context.headers.get("User-Agent", "") or ""
    except Exception:
        ua = ""
    robot = any(x in ua for x in ("HeadlessChrome", "bot", "Bot", "crawler", "Spider", "python-requests"))
    if "iPad" in ua or "Tablet" in ua:
        return "Tableta", robot
    if any(x in ua for x in ("Mobile", "Android", "iPhone")):
        return "Teléfono", robot
    return "Computadora", robot


if "sesion_id" not in st.session_state:
    import uuid as _uuid
    st.session_state.sesion_id = _uuid.uuid4().hex
    st.session_state.dispositivo, st.session_state.robot = _dispositivo()
    if not st.session_state.robot:
        almacen.registrar_evento("visita", f"enlace:{CANTON_URL}" if CANTON_URL else "",
                                 st.session_state.dispositivo, st.session_state.sesion_id)


def evento(tipo: str, detalle: str = "", una_vez: bool = False):
    """Registra una acción del público (las de robots se ignoran)."""
    if st.session_state.get("robot"):
        return
    clave = f"ev_{tipo}_{detalle}"
    if una_vez and st.session_state.get(clave):
        return
    st.session_state[clave] = True
    almacen.registrar_evento(tipo, detalle, st.session_state.get("dispositivo", ""), st.session_state.get("sesion_id", ""))


@st.cache_data(ttl=300)
def visitas_totales() -> int:
    return almacen.total_visitas()
COLOR_TEMA = {t: PALETA[i % len(PALETA)] for i, t in enumerate([t for t in orden_temas if t not in (tz.SIN_CLASIFICAR, tz.TRAMITE)])}
COLOR_TEMA[tz.SIN_CLASIFICAR] = SIN_COLOR
COLOR_TEMA[tz.TRAMITE] = "#C9D1D6"


def color_tema(t):
    return COLOR_TEMA.get(t, SIN_COLOR)


# ------------------------------------------------------------------ Barra superior, ayuda y guía
def panel_equipo():
    """Contenido del botón «Equipo»: ingreso con usuario y contraseña, o datos de la sesión."""
    u = usuario_actual()
    if modo_abierto():
        st.caption("Modo local sin usuarios: todas las funciones están abiertas.")
    elif u:
        st.markdown(f"**{u['nombre']}**  \n{nombre_rol(u['rol'])}")
        if u["usuario"] != "admin":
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
            olvidar_sesion()
            st.rerun()
    else:
        import time as _t
        bloqueo = st.session_state.get("bloqueo_hasta", 0)
        if _t.time() < bloqueo:
            st.warning(f"Demasiados intentos. Espere {int(bloqueo - _t.time())} segundos.")
        else:
            st.caption("Solo para el equipo que administra la plataforma. Para consultar no necesita usuario.")
            with st.form("ingreso", border=False):
                usr = st.text_input("Usuario", placeholder="Su usuario")
                pwd = st.text_input("Contraseña", type="password")
                recordar = st.checkbox(f"Mantener la sesión abierta en este dispositivo ({DIAS_SESION} días)",
                                       value=True, help="No la marque en computadoras compartidas o públicas.")
                entrar = st.form_submit_button("Entrar", type="primary", width="stretch", icon=":material/login:")
            if entrar and usr and pwd:
                import hmac as _hmac
                if usr.strip().lower() == "admin" and CLAVE_MAESTRA and _hmac.compare_digest(pwd, CLAVE_MAESTRA):
                    datos = {"usuario": "admin", "nombre": "Administración principal", "rol": "admin"}
                else:
                    datos = almacen.verificar(usr, pwd)
                if datos:
                    st.session_state.usuario = datos
                    st.session_state.intentos = 0
                    st.session_state.pop("sin_recuperar", None)
                    if recordar:
                        recordar_sesion(datos["usuario"])
                    almacen.registrar(datos["usuario"], "Inició sesión")
                    st.rerun()
                else:
                    st.session_state.intentos = st.session_state.get("intentos", 0) + 1
                    if st.session_state.intentos >= 5:
                        st.session_state.bloqueo_hasta = _t.time() + 60
                        st.session_state.intentos = 0
                    st.error("Usuario o contraseña incorrectos.")
    st.caption(f"IA: {ia.descripcion()} · Base de datos: {'nube' if almacen.es_nube() else 'local'}")


def abrir_guia():
    st.session_state.guia_abierta = True
    st.session_state.guia_paso = 0


def cerrar_guia():
    st.session_state.guia_abierta = False


def barra_superior():
    """Botones «¿Cómo funciona?» y «Equipo», arriba a la derecha de cada sección."""
    if st.session_state.get("guia_abierta"):
        guia()


def titulo_ayuda(texto: str, ayuda: str, nivel: int = 4):
    """Título de una sección con el ícono ⓘ que explica qué muestra."""
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown(f"{'#' * nivel} {texto}")
        with st.popover("", icon=":material/info:", type="tertiary", help="¿Qué muestra esto?"):
            st.markdown(ayuda)


def cabecera(etiqueta: str, titulo: str, texto: str = "", cifras=None, lugar=None, compacta=False):
    """Franja azul de cada sección. «cifras» es una lista de (valor, etiqueta) que se muestran en una fila."""
    fila = ""
    if cifras:
        fila = '<div class="cifras">' + "".join(
            f'<div class="cifra"><b class="{"txt" if isinstance(v, str) and len(v) > 8 else ""}">{esc(str(v))}</b>'
            f'<span>{esc(e)}</span></div>' for v, e in cifras) + '</div>'
    parrafo = f"<p>{esc(texto)}</p>" if texto else ""
    (lugar or st).markdown(f'<div class="hero{" con-cifras" if cifras or compacta else ""}"><div class="etiqueta">{esc(etiqueta)}</div>'
                           f'<h1>{esc(titulo)}</h1>{parrafo}{fila}{ARCOS}</div>', unsafe_allow_html=True)


ICONOS_GUIA = {
    "lupa": '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
    "lugar": '<path d="M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
    "chat": '<path d="M4 5h16v11H9l-5 4z"/><path d="M8 9h8M8 12h5"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/>',
    "arcos": '<path d="M3 21v-7a5 5 0 0 1 10 0v7"/><path d="M11 21v-5a5 5 0 0 1 10 0v5"/>',
}
PASOS_GUIA = [
    ("arcos", AZUL, "¡Le damos la bienvenida!",
     "Aquí puede conocer qué deciden los concejos municipales de Costa Rica, sobre qué temas y dónde. "
     "En un minuto le mostramos cómo usarla."),
    ("lupa", VERDE, "Explore el país",
     "En «Explorar» verá los temas más frecuentes, el mapa de cantones y los acuerdos por mes. "
     "Use los filtros para elegir provincia, cantón, tema o año."),
    ("lugar", AMARILLO, "Conozca su cantón",
     "En «Mi cantón» escoja su cantón para ver su perfil, la asistencia al concejo, en qué se diferencia del país, "
     "descargar un informe en PDF y compartirlo en redes."),
    ("chat", NARANJA, "Pregúntele a las actas",
     "Escriba una pregunta con sus palabras, por ejemplo «¿qué se ha decidido sobre agua en Acosta?». "
     "La IA responde citando cada acuerdo para que pueda verificarlo."),
    ("info", "#2C6A8C", "Datos abiertos y ayuda",
     "En «Datos» descargue toda la información en Excel o CSV. Si tiene dudas, toque el ícono ⓘ junto a "
     "cada título. Vuelva a ver esta guía cuando quiera en «Ayuda»."),
]


@st.dialog("Guía rápida", width="medium", on_dismiss=cerrar_guia)
def guia():
    i = min(st.session_state.get("guia_paso", 0), len(PASOS_GUIA) - 1)
    icono, color, titulo, texto = PASOS_GUIA[i]
    puntos = "".join(f'<span class="punto{" activo" if n == i else ""}"></span>' for n in range(len(PASOS_GUIA)))
    st.markdown(f"""<div class="guia-banda" style="background:{color}">
<div class="guia-icono"><svg width="46" height="46" viewBox="0 0 24 24" fill="none" stroke="{AZUL}" stroke-width="2"
stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONOS_GUIA[icono]}</svg></div></div>
<div class="guia-paso">Paso {i + 1} de {len(PASOS_GUIA)}</div>
<div class="guia-titulo">{titulo}</div>
<div class="guia-texto">{texto}</div>
<div class="guia-puntos">{puntos}</div>""", unsafe_allow_html=True)
    with st.container(horizontal=True, vertical_alignment="center"):
        if st.button("Saltar la guía", type="tertiary", key="guia_saltar"):
            cerrar_guia()
            st.rerun()
        st.space("stretch")
        if i > 0 and st.button("Atrás", key="guia_atras"):
            st.session_state.guia_paso = i - 1
            st.rerun(scope="fragment")
        ultimo = i == len(PASOS_GUIA) - 1
        if st.button("Empezar" if ultimo else "Siguiente", type="primary", key="guia_siguiente"):
            if ultimo:
                cerrar_guia()
                st.rerun()
            st.session_state.guia_paso = i + 1
            st.rerun(scope="fragment")


# ------------------------------------------------------------------ Gráficos reutilizables
def barras_temas(D, alto_min=300):
    t = D.groupby("tema").size().sort_values().reset_index(name="acuerdos")
    fig = px.bar(t, x="acuerdos", y="tema", orientation="h", color="tema",
                 color_discrete_map={x: color_tema(x) for x in t.tema}, text="acuerdos")
    fig.update_traces(textposition="outside", cliponaxis=False, marker_cornerradius=6,
                      textfont=dict(size=15, color=AZUL))
    fig.update_layout(height=max(alto_min, 42 * len(t) + 40), showlegend=False, yaxis_title=None,
                      xaxis_title=None, xaxis_visible=False, bargap=0.35)
    fig.update_yaxes(tickfont=dict(size=15), ticksuffix="  ")
    return fig


MESES_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "set", "oct", "nov", "dic"]


MESES_LARGOS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "setiembre",
                "octubre", "noviembre", "diciembre"]


ESCALA_AZUL = [("#DCEAF0", AZUL), ("#A9CCDA", AZUL), ("#5E9DB8", "#FFFFFF"), ("#2C6A8C", "#FFFFFF"),
               (AZUL, "#FFFFFF")]


def rangos_escala(maximo: int) -> list:
    """Cinco rangos que se ajustan a los datos de la vista: [(desde, hasta), …]."""
    maximo = max(int(maximo), 1)
    if maximo <= 5:
        return [(i, i) for i in range(1, maximo + 1)]
    cortes = [round(maximo * f) for f in (0.2, 0.4, 0.6, 0.8)] + [maximo]
    rangos, desde = [], 1
    for c in cortes:
        c = max(c, desde)
        rangos.append((desde, c))
        desde = c + 1
        if desde > maximo:
            break
    return rangos


def tono(v: int, rangos: list):
    """Color de fondo y de letra para el valor v. Con pocos valores se usan los tonos de los extremos."""
    n = len(rangos)
    for i, (a, b) in enumerate(rangos):
        if a <= v <= b:
            j = round(i * 4 / (n - 1)) if n > 1 else 4
            return ESCALA_AZUL[j]
    return ESCALA_AZUL[-1]


def leyenda_escala(rangos: list) -> str:
    """Leyenda solo con colores: de menos a más acuerdos."""
    pasos = "".join(f'<span class="paso-esc" style="background:{tono(a, rangos)[0]}"></span>' for a, _ in rangos)
    return (f'<div class="cal-mes-ley"><span>Menos</span>{pasos}<span>Más acuerdos</span>'
            '<span class="sep"><i class="vacio"></i> Sin actas cargadas</span></div>')


def calendario_meses(conteo: pd.Series):
    """Calendario: años en filas, meses en columnas. Mientras más oscuro el cuadro, más acuerdos."""
    conteo = conteo[conteo.index.str.match(r"^\d{4}-\d{2}$")]
    if conteo.empty:
        return
    anios = list(range(int(min(conteo.index)[:4]), int(max(conteo.index)[:4]) + 1))
    rangos = rangos_escala(int(conteo.max()))
    cab = "".join(f"<th>{m}</th>" for m in MESES_ES) + '<th class="tot">Total</th>'
    filas = ""
    for a in anios:
        celdas, total = "", 0
        for i in range(1, 13):
            k = f"{a}-{i:02d}"
            v = int(conteo.get(k, 0))
            total += v
            if v:
                bg, fg = tono(v, rangos)
                celdas += (f'<td style="background:{bg};color:{fg}" title="{MESES_LARGOS[i - 1]} {a}: '
                           f'{v} acuerdo{"s" if v != 1 else ""}">{v}</td>')
            else:
                celdas += f'<td class="vacio" title="{MESES_LARGOS[i - 1]} {a}: sin actas cargadas"></td>'
        filas += f'<tr><th class="anio">{a}</th>{celdas}<td class="tot">{total}</td></tr>'
    st.markdown(f'<div class="cal-mes"><table><tr><th></th>{cab}</tr>{filas}</table></div>{leyenda_escala(rangos)}',
                unsafe_allow_html=True)


def linea_tiempo(D, clave):
    """Acuerdos por mes: una frase que lo explica y barras de un solo color, con la opción de ver un tema."""
    m = D[D.fecha.str.match(r"^\d{4}-\d{2}", na=False)].assign(mes=lambda d: d.fecha.str[:7])
    if m.empty:
        st.caption("Estos acuerdos no tienen fecha, así que no se pueden ordenar por mes.")
        return
    corto = lambda x: f"{MESES_ES[int(x[5:7]) - 1]} {x[:4]}"
    largo = lambda x: f"{MESES_LARGOS[int(x[5:7]) - 1]} {x[:4]}"
    def unir(nombres):
        return nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]

    # Con uno o dos meses de datos no tiene sentido un gráfico de tiempo: se explica en una frase
    if m.mes.nunique() <= 2:
        conteo = m.groupby("mes").size()
        detalle = unir([f"{largo(k)} ({v} acuerdo{'s' if v != 1 else ''})" for k, v in conteo.items()])
        st.markdown(f'<div class="frase-mes">Por ahora hay actas de <b>{esc(detalle)}</b>. Cuando haya más meses, '
                    f'aquí verá cómo cambian los acuerdos en el tiempo.</div>', unsafe_allow_html=True)
        calendario_meses(conteo)
        return
    temas_m = [t for t in m.tema.value_counts().index if t != tz.SIN_CLASIFICAR]
    tema_sel = "Todos los temas"
    if len(temas_m) > 1:
        col_sel, _ = st.columns([1, 2])
        tema_sel = col_sel.selectbox("Ver un tema", ["Todos los temas"] + temas_m, key=f"tema_mes_{clave}",
                                     help="Escoja un tema para ver solo sus acuerdos en cada mes.")
    M = m if tema_sel == "Todos los temas" else m[m.tema == tema_sel]
    if M.empty:
        st.info(f"No hay acuerdos de {tema_sel} con fecha en esta vista.")
        return
    meses = pd.period_range(m.mes.min(), m.mes.max(), freq="M").strftime("%Y-%m").tolist()
    t = M.groupby("mes").size().reindex(meses, fill_value=0).reset_index()
    t.columns = ["mes", "acuerdos"]
    maximo = int(t.acuerdos.max())
    picos = t[t.acuerdos == maximo].mes.tolist()
    inicio = "" if tema_sel == "Todos los temas" else f"En <b>{esc(tema_sel)}</b>, "
    if len(picos) == 1:
        frase = f"{inicio}{'e' if inicio else 'E'}l mes con más acuerdos fue <b>{largo(picos[0])}</b>, con <b>{maximo}</b>."
    else:
        frase = (f"{inicio}{'l' if inicio else 'L'}os meses con más acuerdos fueron <b>{unir([largo(x) for x in picos])}</b>, "
                 f"con <b>{maximo}</b> cada uno.")
    if tema_sel == "Todos los temas" and len(picos) == 1:
        del_pico = M[(M.mes == picos[0]) & (M.tema != tz.SIN_CLASIFICAR)]
        if len(del_pico):
            frase += f" El tema más frecuente ese mes fue <b>{esc(del_pico.tema.value_counts().index[0])}</b>."
    vacios = int((t.acuerdos == 0).sum())
    if vacios:
        frase += (f" {vacios} mes{'es' if vacios != 1 else ''} del período no tiene{'n' if vacios != 1 else ''} "
                  f"acuerdos{' de este tema' if inicio else ''} cargados.")
    st.markdown(f'<div class="frase-mes">{frase}</div>', unsafe_allow_html=True)
    calendario_meses(t.set_index("mes").acuerdos)


def dona_temas(D):
    t = D.groupby("tema").size().reset_index(name="acuerdos")
    fig = px.pie(t, names="tema", values="acuerdos", hole=0.62, color="tema",
                 color_discrete_map={x: color_tema(x) for x in t.tema})
    fig.update_traces(textinfo="percent", textposition="inside", sort=True, textfont=dict(size=15),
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


def mapa(D, alto=560):
    """Mapa de cantones dibujado sin depender de servicios de mapas externos."""
    geo = geo_cantones()
    con_mapa = {f["id"] for f in geo["features"]}
    modo = st.segmented_control("Colorear por", ["Cantidad de acuerdos", "Tema más frecuente"],
                                default="Cantidad de acuerdos", label_visibility="collapsed") or "Cantidad de acuerdos"
    conteo = D.groupby("canton").size()
    principal = (D[D.tema != tz.SIN_CLASIFICAR].groupby("canton").tema.agg(lambda x: x.value_counts().index[0])
                 if len(D) else pd.Series(dtype=str))
    vmax = max(int(conteo.max()) if len(conteo) else 1, 1)
    escala = ESCALA  # un solo tono: azul Cívica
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
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False, scaleanchor="x", scaleratio=1.015)
    fig.update_layout(height=alto, margin=dict(l=0, r=0, t=0, b=0 if modo == "Cantidad de acuerdos" else 60),
                      hovermode="closest",
                      legend=dict(orientation="h", x=0, y=-0.02, yanchor="top", title_text=""))
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False, "scrollZoom": False,
                                                  "responsive": True}, key="grafico_1")
    if modo == "Cantidad de acuerdos":
        pasos = "".join(f'<span class="paso-esc" style="background:{c}"></span>' for c, _ in ESCALA_AZUL)
        st.markdown(f'<div class="cal-mes-ley" style="justify-content:center"><span>Menos</span>{pasos}'
                    '<span>Más acuerdos</span><span class="sep"><i class="vacio"></i> Sin acuerdos</span></div>',
                    unsafe_allow_html=True)
    con = int(sum(1 for c in con_mapa if conteo.get(c, 0) > 0))
    st.caption(f"{con} de {len(con_mapa)} cantones con acuerdos en esta vista. "
               "Límites cantonales: Who's On First / Mesoshapes (CC BY 4.0).")
    faltan = sorted(set(D.canton) - con_mapa)
    if faltan:
        st.caption("Sin límite en el mapa: " + ", ".join(faltan) + ".")



@st.cache_data
def _minimapa_base():
    """Contornos de los cantones en coordenadas de un SVG pequeño (se calculan una vez)."""
    geo = geo_cantones()
    formas = {}
    for f in geo["features"]:
        xs, ys = _anillos(f["geometry"])
        formas[f["id"]] = list(zip(xs, ys))
    pts = [(x, y) for v in formas.values() for x, y in v if x is not None]
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    ancho = 300
    k = ancho / (x1 - x0)
    alto = round((y1 - y0) * k * 1.015)
    caminos, centros, cajas = {}, {}, {}
    for c, v in formas.items():
        px_ = [(x - x0) * k for x, y in v if x is not None]
        py_ = [(y1 - y) * k * 1.015 for x, y in v if x is not None]
        centros[c] = ((min(px_) + max(px_)) / 2, (min(py_) + max(py_)) / 2)
        cajas[c] = (min(px_), min(py_), max(px_), max(py_))
        d, nuevo_trazo = [], True
        for x, y in v:
            if x is None:
                nuevo_trazo = True
                d.append("Z")
                continue
            d.append(("M" if nuevo_trazo else "L") + f"{(x - x0) * k:.1f} {(y1 - y) * k * 1.015:.1f}")
            nuevo_trazo = False
        caminos[c] = "".join(d)
    return caminos, centros, ancho, alto, cajas


def minimapa(canton: str) -> str:
    """Mapa de Costa Rica con el cantón marcado en naranja. Devuelve '' si el cantón no tiene límite."""
    try:
        caminos, centros, ancho, alto, _ = _minimapa_base()
    except Exception:
        return ""
    if canton not in caminos:
        return ""
    fondo = "".join(f'<path d="{d}"/>' for c, d in caminos.items() if c != canton)
    return (f'<svg viewBox="-4 -4 {ancho + 8} {alto + 8}" role="img" aria-label="Ubicación de {esc(canton)}">'
            f'<g fill="#C9DBE6" stroke="#fff" stroke-width="0.6">{fondo}</g>'
            f'<path d="{caminos[canton]}" fill="{NARANJA}" stroke="{AZUL}" stroke-width="1.2"/>'
            f'<circle cx="{centros[canton][0]:.1f}" cy="{centros[canton][1]:.1f}" r="13" fill="{NARANJA}" '
            f'fill-opacity=".25" stroke="{NARANJA}" stroke-width="2"/></svg>')


def mapa_cercano(canton: str) -> str:
    """Mapa ampliado alrededor del cantón (en naranja), con los cantones vecinos y un recuadro de Costa Rica."""
    try:
        caminos, centros, ancho, alto, cajas = _minimapa_base()
    except Exception:
        return ""
    if canton not in caminos:
        return ""
    x0, y0, x1, y1 = cajas[canton]
    lado = max(x1 - x0, y1 - y0) * 3.2
    lado = min(max(lado, 46), 150)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    vx, vy, vw, vh = cx - lado / 2, cy - lado * 0.42, lado, lado * 0.84
    fs = lado / 19
    # Solo los vecinos más cercanos y sin que los nombres se encimen
    cand = sorted((c for c, (a, b) in centros.items() if c != canton and vx + fs * 3 < a < vx + vw - fs * 3
                   and vy + fs * 1.5 < b < vy + vh * 0.72), key=lambda c: (centros[c][0] - cx) ** 2 + (centros[c][1] - cy) ** 2)
    dentro, cajas_txt = [], [(cx - len(canton) * fs * 0.3, cy - fs, cx + len(canton) * fs * 0.3, cy + fs)]
    for c in cand:
        a, b = centros[c]
        w = len(c) * fs * 0.3
        caja = (a - w, b - fs, a + w, b + fs * 0.4)
        if all(caja[2] < k[0] or caja[0] > k[2] or caja[3] < k[1] or caja[1] > k[3] for k in cajas_txt):
            dentro.append(c)
            cajas_txt.append(caja)
        if len(dentro) == 5:
            break
    fondo = "".join(f'<path d="{d}"/>' for c, d in caminos.items() if c != canton)
    etiquetas = "".join(f'<text x="{centros[c][0]:.1f}" y="{centros[c][1]:.1f}">{esc(c)}</text>' for c in dentro)
    zoom = (f'<svg class="zoom" viewBox="{vx:.1f} {vy:.1f} {vw:.1f} {vh:.1f}" role="img" '
            f'aria-label="Ubicación de {esc(canton)} y sus cantones vecinos">'
            f'<g fill="#DCE7EE" stroke="#fff" stroke-width="1.5" vector-effect="non-scaling-stroke">{fondo}</g>'
            f'<path d="{caminos[canton]}" fill="{NARANJA}" stroke="{AZUL}" stroke-width="1.5" '
            f'vector-effect="non-scaling-stroke"/>'
            f'<g fill="#5A7184" font-size="{fs:.2f}" text-anchor="middle" font-family="Figtree, sans-serif">'
            f'{etiquetas}</g></svg>')
    pais = "".join(f'<path d="{d}"/>' for d in caminos.values())
    recuadro = (f'<svg class="pais" viewBox="-4 -4 {ancho + 8} {alto + 8}" aria-hidden="true">'
                f'<g fill="#C9DBE6">{pais}</g>'
                f'<rect x="{vx:.1f}" y="{vy:.1f}" width="{vw:.1f}" height="{vh:.1f}" fill="none" stroke="{NARANJA}" '
                f'stroke-width="6"/></svg>')
    return f'<div class="mapa-cerca">{zoom}{recuadro}</div>'


def fecha_palabras(f: str) -> str:
    """«2026-01-05» → «5 ene 2026»."""
    try:
        return f"{int(f[8:10])} {MESES_ES[int(f[5:7]) - 1]} {f[:4]}"
    except (ValueError, IndexError, TypeError):
        return f or "—"


def plural(n: int, uno: str, varios: str) -> str:
    return f"{n} {uno if n == 1 else varios}"


# ------------------------------------------------------------------ Asistencia al concejo
ORDEN_CARGOS = extractor.CARGOS
GRUPO_CARGO = {"Alcaldía": "Alcaldía", "Vicealcaldía": "Alcaldía", "Regiduría propietaria": "Regidurías",
               "Regiduría suplente": "Regidurías", "Sindicatura propietaria": "Sindicaturas",
               "Sindicatura suplente": "Sindicaturas"}
COLOR_ESTADO = {"presente": VERDE, "justificada": AMARILLO, "ausente": NARANJA}
_TITULOS = {"lic", "licda", "licdo", "licenciada", "licenciado", "msc", "mba", "mag", "master", "sr", "sra",
            "srta", "senor", "senora", "dr", "dra", "ing", "arq", "prof", "bach", "don", "dona", "regidor",
            "regidora", "sindico", "sindica", "alcalde", "alcaldesa"}
_ABREV = {"ma": "maria", "mª": "maria", "fco": "francisco", "jo": "jose", "gmo": "guillermo"}


def _fichas_nombre(n: str) -> list:
    t = re.sub(r"[^a-zñ ]", " ", norm(n).replace("mª", "ma ")).split()
    t = [_ABREV.get(x, x) for x in t]
    return [x for x in t if x not in _TITULOS and len(x) > 1 or x in ("y",)]


def unificar_nombres(nombres) -> dict:
    """Une variantes del mismo nombre («Ma. Fernanda Rojas» y «María Fernanda Rojas Mora»).
    Devuelve {variante: nombre que se muestra}; se muestra la forma más completa."""
    unicos = sorted(set(nombres), key=lambda n: (-len(_fichas_nombre(n)), -len(n)))
    grupos = []  # [(fichas, forma_completa)]
    mapa_ = {}
    for n in unicos:
        f = _fichas_nombre(n)
        destino = None
        for fg, forma in grupos:
            if f and fg and f[0] == fg[0] and len(f) >= 2 and set(f) <= set(fg):
                destino = forma
                break
        if destino is None:
            grupos.append((f, n))
            destino = n
        mapa_[n] = destino
    return mapa_


def resumen_asistencia(A: pd.DataFrame) -> pd.DataFrame:
    """Una fila por persona: cargo, sesiones, presentes, justificadas, ausentes y sustituciones."""
    if A.empty:
        return pd.DataFrame()
    A = A.copy()
    A["persona"] = A.nombre.map(unificar_nombres(A.nombre))
    A = A.sort_values("fecha")
    filas = []
    for p, g in A.groupby("persona"):
        g = g.drop_duplicates("acta_id", keep="last")
        cargo = g.cargo.iloc[-1]
        notas = [x for x in g.nota if x]
        filas.append(dict(persona=p, cargo=cargo, nota=max(set(notas), key=notas.count) if notas else "",
                          sesiones=len(g), presente=int((g.estado == "presente").sum()),
                          justificada=int((g.estado == "justificada").sum()),
                          ausente=int((g.estado == "ausente").sum()),
                          sustituciones=int(((g.estado == "presente") & (g.sustituye_a != "")).sum())))
    R = pd.DataFrame(filas)
    R["orden"] = R.cargo.map({c: i for i, c in enumerate(ORDEN_CARGOS)}).fillna(9)
    R["pct"] = R.presente / R.sesiones
    return R.sort_values(["orden", "persona"], key=lambda c: c.map(norm) if c.name == "persona" else c)


def _iniciales(n: str) -> str:
    f = [x for x in n.split() if x[:1].isalpha() and norm(x).strip(".") not in _TITULOS]
    return "".join(x[0].upper() for x in f[:2]) or "·"


NO_OBLIGATORIOS = {"Alcaldía", "Vicealcaldía"}  # asisten con voz pero sin obligación: no cuentan como ausencia
GRUPOS_TABLA = [("Regidurías propietarias", ["Regiduría propietaria"]),
                ("Regidurías suplentes", ["Regiduría suplente"]),
                ("Sindicaturas propietarias", ["Sindicatura propietaria"]),
                ("Sindicaturas suplentes", ["Sindicatura suplente"]),
                ("Alcaldía y vicealcaldía", ["Alcaldía", "Vicealcaldía"])]


def tono_pct(p: float) -> str:
    return "#2E6B64" if p >= 0.8 else ("#8A5A0B" if p >= 0.6 else "#9A3F18")


def seccion_asistencia(canton: str, anio: str, n_actas: int):
    titulo_ayuda("Asistencia al concejo",
                 "Quién estuvo presente en cada sesión, según la lista de asistencia de las actas. "
                 "**✓ verde**: presente (incluye a suplentes que sustituyeron a un propietario). "
                 "**J amarilla**: ausente con justificación o permiso. **✕ naranja**: ausente. "
                 "La alcaldía y la vicealcaldía no están obligadas a asistir: por eso no se marcan como ausentes "
                 "ni cuentan en los porcentajes. La IA lee la lista y un Administrador la revisa antes de "
                 "publicarla.")
    A = ASIS[ASIS.canton == canton]
    if anio != "Todos":
        A = A[A.anio == anio]
    if A.empty:
        st.info("Todavía no hay datos de asistencia de este cantón. Se agregan al cargar actas nuevas.",
                icon=":material/groups:")
        return
    grupos = [g for g in ["Regidurías", "Sindicaturas", "Alcaldía"] if (A.cargo.map(GRUPO_CARGO) == g).any()]
    ver = st.segmented_control("Ver", ["Todas"] + grupos, default="Todas", key=f"asis_ver_{canton}_{anio}",
                               label_visibility="collapsed") or "Todas"
    V = A if ver == "Todas" else A[A.cargo.map(GRUPO_CARGO) == ver]
    V = V.copy()
    V["persona"] = V.nombre.map(unificar_nombres(V.nombre))
    R = resumen_asistencia(V)
    ses = A.acta_id.nunique()

    # 1 · Sesión por sesión (vista principal)
    MAXS = 20
    sesiones = (V[["acta_id", "fecha", "sesion"]].drop_duplicates("acta_id")
                .sort_values("fecha", ascending=False).head(MAXS))
    if V.acta_id.nunique() > MAXS:
        st.caption(f"Se muestran las {MAXS} sesiones más recientes. La más reciente va primero, a la izquierda.")
    else:
        st.caption("La sesión más reciente va primero, a la izquierda. Deslice hacia la derecha para ver las anteriores.")
    cab = "".join(f'<th title="{esc("Sesión " + str(x.sesion) if x.sesion else "")}"><span class="f">'
                  f'{esc(fecha_palabras(x.fecha)[:-5] if x.fecha else "s. f.")}</span></th>'
                  for x in sesiones.itertuples())
    letra = {"presente": "✓", "justificada": "J", "ausente": "✕"}
    estado_de = {}
    for r in V.sort_values("fecha").itertuples():
        estado_de[(r.persona, r.acta_id)] = (r.estado, r.sustituye_a)
    ncol = len(sesiones) + 2
    cuerpo = ""
    for gnombre, cargos in GRUPOS_TABLA:
        G = R[R.cargo.isin(cargos)]
        if G.empty:
            continue
        obligatorio = not set(cargos) <= NO_OBLIGATORIOS
        cuerpo += (f'<tr class="g"><td class="n" colspan="1">{esc(gnombre)}'
                   f'{"" if obligatorio else " <em>· asistencia no obligatoria</em>"}</td>'
                   f'<td colspan="{ncol - 1}"></td></tr>')
        for p in G.itertuples():
            celdas = ""
            for x in sesiones.itertuples():
                e, sust = estado_de.get((p.persona, x.acta_id), (None, ""))
                if e is None:
                    celdas += '<td class="c vacio" title="No aparece en la lista"></td>'
                elif not obligatorio and e != "presente":
                    celdas += '<td class="c libre" title="No asistió (no es obligatorio)">–</td>'
                else:
                    tip = {"presente": "Presente", "justificada": "Ausente con justificación",
                           "ausente": "Ausente"}[e] + (f" · sustituye a {sust}" if sust else "")
                    celdas += f'<td class="c" style="background:{COLOR_ESTADO[e]}" title="{esc(tip)}">{letra[e]}</td>'
            if obligatorio:
                pct = p.presente / p.sesiones if p.sesiones else 0
                tot = (f'<td class="t"><b style="color:{tono_pct(pct)}">{round(100 * pct)} %</b>'
                       f'<span>{p.presente} de {p.sesiones}</span></td>')
            else:
                tot = f'<td class="t"><span>Asistió a {p.presente} de {p.sesiones}</span></td>'
            nota = f'<span>{esc(p.nota)}</span>' if p.nota else ""
            cuerpo += f'<tr><td class="n">{esc(p.persona)}{nota}</td>{tot}{celdas}</tr>'
        if obligatorio:  # fila de participación del grupo en cada sesión
            celdas = ""
            for x in sesiones.itertuples():
                est = [estado_de.get((q, x.acta_id), (None, ""))[0] for q in G.persona]
                est = [e for e in est if e]
                if est:
                    pr = sum(e == "presente" for e in est) / len(est)
                    celdas += f'<td class="c pct" style="color:{tono_pct(pr)}">{round(100 * pr)}%</td>'
                else:
                    celdas += '<td class="c pct"></td>'
            tot_g = G.presente.sum() / G.sesiones.sum() if G.sesiones.sum() else 0
            cuerpo += (f'<tr class="part"><td class="n">Participación</td><td class="t"><b style="color:'
                       f'{tono_pct(tot_g)}">{round(100 * tot_g)} %</b><span>promedio</span></td>{celdas}</tr>')
    st.markdown(f'<div class="asis-grid"><table><tr><th class="n"></th><th class="t">Asistencia</th>{cab}</tr>'
                f'{cuerpo}</table></div>', unsafe_allow_html=True)
    leyenda = "".join(f'<span><i style="background:{c}"></i>{t}</span>' for t, c in
                      [("✓ Presente", VERDE), ("J Ausente con justificación", AMARILLO), ("✕ Ausente", NARANJA),
                       ("– No asistió (no obligatorio)", "#DDE3E7"), ("No aparece en la lista", "#F1F3F4")])
    st.markdown(f'<div class="asis-leyenda">{leyenda}</div>', unsafe_allow_html=True)
    if ses < n_actas:
        st.caption(f"Hay lista de asistencia de {ses} de las {n_actas} sesiones cargadas de este cantón.")

    # 2 · Ficha de una persona
    elegida = st.selectbox("Ver la ficha de una persona", list(R.persona), index=None,
                           placeholder="Escoja un nombre…", key=f"asis_ficha_{canton}_{anio}_{ver}")
    orden_ses = V[["acta_id", "fecha"]].drop_duplicates("acta_id").sort_values("fecha").acta_id.tolist()

    def historial(p):
        g = V[V.persona == p].drop_duplicates("acta_id", keep="last").set_index("acta_id").estado
        return [g.get(a) for a in orden_ses]

    def racha_final(h, estados):
        n = 0
        for e in reversed([x for x in h if x is not None]):
            if e in estados:
                n += 1
            else:
                break
        return n

    if elegida:
        r = R[R.persona == elegida].iloc[0]
        pct = round(100 * r.pct)
        if r.cargo in NO_OBLIGATORIOS:
            st.markdown(
                f'<div class="asis-ficha"><div class="pers"><div class="asis-ini" style="width:48px;height:48px;'
                f'font-size:15px">{esc(_iniciales(elegida))}</div><div><b>{esc(elegida)}</b><span>{esc(r.cargo)}'
                f'</span></div></div><div class="pct"><b>{r.presente} de {r.sesiones}</b><span>sesiones a las que '
                f'asistió</span></div><div class="comp"><p class="g">La alcaldía y la vicealcaldía pueden asistir a '
                f'las sesiones, pero no están obligadas.</p></div></div>', unsafe_allow_html=True)
        else:
            mismo = R[R.cargo == r.cargo]
            prom = 100 * mismo.presente.sum() / mismo.sesiones.sum() if mismo.sesiones.sum() else 0
            h = historial(elegida)
            rp_ = racha_final(h, {"presente"})
            ra_ = racha_final(h, {"ausente", "justificada"})
            racha = (f"Racha actual: {plural(rp_, 'sesión seguida', 'sesiones seguidas')} presente" if rp_ >= 2 else
                     f"No estuvo en las últimas {plural(ra_, 'sesión', 'sesiones')} registradas" if ra_ >= 2 else "")
            etiqueta_grupo = (r.cargo.lower().replace("ía propietaria", "ías propietarias")
                              .replace("ía suplente", "ías suplentes"))
            st.markdown(
                f'<div class="asis-ficha"><div class="pers"><div class="asis-ini" style="width:48px;height:48px;'
                f'font-size:15px">{esc(_iniciales(elegida))}</div><div><b>{esc(elegida)}</b><span>{esc(r.cargo)}'
                f'{" · " + esc(r.nota) if r.nota else ""}</span></div></div>'
                f'<div class="pct"><b>{pct} %</b><span>{r.presente} de {plural(r.sesiones, "sesión", "sesiones")}</span></div>'
                f'<div class="comp"><div><span class="l">Esta persona</span><span class="b"><i style="width:{pct}%;'
                f'background:{VERDE}"></i></span>{pct} %</div><div><span class="l">Promedio de {esc(etiqueta_grupo)}'
                f'</span><span class="b"><i style="width:{prom:.0f}%;background:{AZUL}"></i></span>{prom:.0f} %</div>'
                f'{"<p>" + esc(racha) + "</p>" if racha else ""}'
                f'{"<p class=g>" + plural(int(r.justificada), "ausencia justificada", "ausencias justificadas") + "</p>" if r.justificada else ""}'
                f'</div></div>', unsafe_allow_html=True)

    # 3 · Resumen general (al final)
    frases = []
    Ro = R[~R.cargo.isin(NO_OBLIGATORIOS)]
    for cargo_r, etq in [("Regiduría propietaria", "Las regidurías propietarias"),
                         ("Regiduría suplente", "Las regidurías suplentes"),
                         ("Sindicatura propietaria", "Las sindicaturas propietarias")]:
        g = Ro[Ro.cargo == cargo_r]
        if len(g) and g.sesiones.sum():
            frases.append(("prom", f"{etq} asistieron en promedio al "
                                   f"<b>{round(100 * g.presente.sum() / g.sesiones.sum())} %</b> de las sesiones."))
    con_varias = Ro[Ro.sesiones >= 2]
    if len(con_varias):
        todas = int((con_varias.presente == con_varias.sesiones).sum())
        if todas:
            frases.append(("ok", f"<b>{todas} de {len(con_varias)}</b> personas asistieron a todas las sesiones "
                                 "en que aparecen en la lista."))
    rachas = []
    for r in Ro.itertuples():
        k = racha_final(historial(r.persona), {"ausente", "justificada"})
        if k >= 3:
            rachas.append((k, r))
    for k, r in sorted(rachas, key=lambda x: -x[0])[:2]:
        frases.append(("alerta", f"<b>{esc(r.persona)}</b> ({esc(r.cargo.lower())}) no estuvo en las últimas "
                                 f"<b>{k} sesiones</b> registradas."))
    sust = int(((V.estado == "presente") & (V.sustituye_a != "")).sum())
    if sust:
        frases.append(("equipo", f"Las suplencias cubrieron <b>{plural(sust, 'ausencia', 'ausencias')}</b> de "
                                 "personas propietarias."))
    al = V[V.cargo.isin(NO_OBLIGATORIOS)]
    if len(al):
        pres_al = al.groupby("acta_id").estado.apply(lambda e: (e == "presente").any())
        frases.append(("alcaldia", f"La alcaldía o la vicealcaldía asistió a <b>{int(pres_al.sum())} de "
                                   f"{len(pres_al)}</b> sesiones (no es obligatorio)."))
    iconos = {"ok": ("check_circle", "#E1F2EF", "#2E6B64"), "alerta": ("warning", "#FBE6DC", "#9A3F18"),
              "equipo": ("group", "#FAEEDA", "#8A5A0B"), "alcaldia": ("account_balance", "#E3EEF2", AZUL),
              "prom": ("percent", "#E3EEF2", AZUL)}
    if frases:
        html_f = "".join(f'<div class="ins"><span class="ic" style="background:{iconos[t][1]};color:{iconos[t][2]}">'
                         f'<span style="font-family:\'Material Symbols Rounded\';font-weight:400">{iconos[t][0]}</span>'
                         f'</span><span>{f}</span></div>' for t, f in frases[:6])
        st.markdown(f'<div class="asis-saber"><div class="tit">Resumen general · {plural(ses, "sesión", "sesiones")}'
                    f' con lista de asistencia</div>{html_f}</div>', unsafe_allow_html=True)


def editor_asistencia(acta_id: str, clave: str):
    """Tabla para corregir la asistencia de un acta. Devuelve la tabla editada."""
    A = asis_todos[asis_todos.acta_id == acta_id][["nombre", "cargo", "nota", "estado", "sustituye_a"]]
    if A.empty:
        A = pd.DataFrame(columns=["nombre", "cargo", "nota", "estado", "sustituye_a"])
    A["orden"] = A.cargo.map({c: i for i, c in enumerate(ORDEN_CARGOS)}).fillna(9)
    A = A.sort_values(["orden", "nombre"]).drop(columns="orden").reset_index(drop=True)
    return st.data_editor(
        A, hide_index=True, width="stretch", num_rows="dynamic", key=clave,
        column_config={"nombre": st.column_config.TextColumn("Nombre", width="medium", required=True),
                       "cargo": st.column_config.SelectboxColumn("Cargo", options=ORDEN_CARGOS, required=True),
                       "nota": st.column_config.TextColumn("Nota", help="Presidencia, distrito, etc."),
                       "estado": st.column_config.SelectboxColumn("Estado", options=extractor.ESTADOS,
                                                                  required=True),
                       "sustituye_a": st.column_config.TextColumn("Sustituye a")}), A


def guardar_si_cambio(acta_id: str, editada: pd.DataFrame, original: pd.DataFrame) -> bool:
    e = editada.fillna("").astype(str)
    if e.reset_index(drop=True).equals(original.fillna("").astype(str).reset_index(drop=True)):
        return False
    e = e[e.nombre.str.strip() != ""].copy()
    e.loc[~e.cargo.isin(ORDEN_CARGOS), "cargo"] = "Regiduría propietaria"
    e.loc[~e.estado.isin(extractor.ESTADOS), "estado"] = "presente"
    almacen.guardar_asistencia(acta_id, e.to_dict("records"))
    return True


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
    st.markdown("### Todavía no hay acuerdos publicados")
    st.write("Así se empieza:")
    pasos = [(AZUL, "Toque **Equipo**, arriba a la derecha, y entre con su usuario."),
             (VERDE, "En **Administrar › Tesauro**, pegue sus temas y guárdelos."),
             (AMARILLO, "En **Administrar › Cargar actas**, suba los PDF o Word de las actas."),
             (NARANJA, "Apruébelas en **Revisión**: aparecerán aquí, en el mapa y en cada cantón.")]
    for i, (c, t) in enumerate(pasos, 1):
        t_html = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        st.markdown(f'<div class="paso"><div class="n" style="background:{c}">{i}</div><div>{t_html}</div></div>',
                    unsafe_allow_html=True)


@st.cache_data(show_spinner=False, max_entries=20)
def imagen_historia(canton, provincia, n, sesiones, pct, temas_top, periodo, url):
    return tarjeta.generar(canton, provincia, n, sesiones, pct, list(temas_top), periodo, url)


@st.cache_data(show_spinner=False, max_entries=20)
def imagen_miniatura(png: bytes) -> bytes:
    im = Image.open(io.BytesIO(png))
    im.thumbnail((120, 214))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def bloque_compartir(canton: str, P: pd.DataFrame, clave: str, anio: str = "Todos"):
    """Tarjeta compacta: miniatura de la imagen para historias y botones para compartir sin descargar."""
    validos = P[P.tema != tz.SIN_CLASIFICAR]
    temas_top = tuple(validos.tema.value_counts().head(5).items())
    con_fecha = P.fecha[P.fecha.str.match(r"^\d{4}", na=False)]
    if anio != "Todos":
        periodo = f"Año {anio}"
    elif len(con_fecha):
        a1, a2 = con_fecha.min()[:4], con_fecha.max()[:4]
        periodo = a1 if a1 == a2 else f"{a1}–{a2}"
    else:
        periodo = "Actas publicadas"
    enlace = f"{APP_URL}/?canton={quote(canton)}"
    png = imagen_historia(canton, provincia_de(canton), len(P), P[["sesion", "acta_id"]].drop_duplicates().shape[0],
                          round(100 * P.firme.mean()) if len(P) else 0, temas_top, periodo, APP_URL)
    mini = base64.b64encode(imagen_miniatura(png)).decode()
    st.markdown(f'<div class="comp-cab"><img src="data:image/png;base64,{mini}" alt="Imagen para historias">'
                '<div><h4>Compartir en redes</h4><p>Imagen para historias, sin descargarla.</p></div></div>',
                unsafe_allow_html=True)
    st.iframe(compartir.html_botones(png, canton, enlace), height=58)
    st.download_button("Descargar imagen", png, f"Historia {canton}.png", "image/png", type="tertiary",
                       icon=":material/download:", key=f"dl_hist_{clave}_{canton}_{anio}",
                       on_click=evento, args=("descarga_imagen", canton))


# ------------------------------------------------------------------ Secciones (páginas)
def _limpiar_filtros():
    for k, v in (("f_prov", "Todas"), ("f_cant", "Todos"), ("f_tema", "Todos"), ("f_anio", "Todos"), ("f_q", "")):
        st.session_state[k] = v


def _elegir_tema(clave_sel: str, temas: list):
    """Al tocar un tema en el mosaico o en la lista, se filtra toda la página."""
    sel = st.session_state.get(clave_sel)
    try:
        sel = sel.selection
        if sel.get("points"):
            p = sel["points"][0]
            t = p.get("label") or p.get("y")
        elif sel.get("rows"):
            t = temas[sel["rows"][0]]
        else:
            return
    except (AttributeError, KeyError, IndexError, TypeError):
        return
    if t in set(df.tema):
        st.session_state["f_tema"] = t


def cantones_de_provincia(prov: str, A):
    """Con una provincia elegida, sus cantones como botones que llevan a «Mi cantón»."""
    if prov == "Todas":
        return
    conteo = A.groupby("canton").size().sort_values(ascending=False)
    if conteo.empty:
        return
    st.markdown(f"**Cantones de {prov}** · toque uno para ver su detalle")
    with st.container(horizontal=True, gap="small", key="cantones_prov"):
        for c, n in conteo.items():
            if st.button(f"{c} · {n}", key=f"ir_cant_{c}", type="secondary", icon=":material/location_on:"):
                st.session_state["canton_elegido"] = c
                st.session_state["anio_canton"] = "Todos"
                st.switch_page(PAGINA_CANTON, query_params={"canton": c})


def filtros_explorar():
    """Filtros en «chips»: una línea delgada; cada chip abre su selector."""
    provs = ["Todas"] + [p for p in PROVINCIAS if p in set(df.provincia)]
    st.session_state.setdefault("f_prov", "Todas")
    if st.session_state["f_prov"] not in provs:
        st.session_state["f_prov"] = "Todas"
    base_p = df if st.session_state["f_prov"] == "Todas" else df[df.provincia == st.session_state["f_prov"]]
    st.session_state["f_cant"] = "Todos"  # el detalle de un cantón está en «Mi cantón»
    temas_op = ["Todos"] + sorted(df.tema.unique(), key=norm)
    if st.session_state.get("f_tema") not in temas_op:
        st.session_state["f_tema"] = "Todos"
    anios = sorted([a for a in df.anio.unique() if a.isdigit()], reverse=True)
    if st.session_state.get("f_anio") not in ["Todos"] + anios:
        st.session_state["f_anio"] = "Todos"
    ss = st.session_state

    activos = any(ss.get(k) not in (None, "", "Todas", "Todos") for k in ("f_prov", "f_cant", "f_tema", "f_anio", "f_q"))

    def chip(nombre, valor, neutro):
        return f"{nombre}: {valor}" if valor != neutro else nombre

    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="chips_filtros"):
        st.markdown('<span class="chips-tit">Filtrar</span>', unsafe_allow_html=True)
        with st.popover(chip("Provincia", ss["f_prov"], "Todas"), icon=":material/map:",
                        type="primary" if ss["f_prov"] != "Todas" else "secondary"):
            st.selectbox("Provincia", provs, key="f_prov")
        with st.popover(chip("Tema", ss["f_tema"], "Todos"), icon=":material/sell:",
                        type="primary" if ss["f_tema"] != "Todos" else "secondary"):
            st.selectbox("Tema", temas_op, key="f_tema")
        with st.popover(chip("Año", ss["f_anio"], "Todos"), icon=":material/calendar_month:",
                        type="primary" if ss["f_anio"] != "Todos" else "secondary"):
            st.selectbox("Año", ["Todos"] + anios, key="f_anio")
        if ss.get("f_q"):
            st.button(f"Palabras: «{ss['f_q']}»  ✕", key="quitar_q", type="primary",
                      on_click=lambda: st.session_state.__setitem__("f_q", ""), help="Quitar la búsqueda por palabras")
        if activos:
            st.button("Quitar filtros", icon=":material/filter_alt_off:", type="tertiary", on_click=_limpiar_filtros,
                      key="limpiar_filtros")
    prov, cant, tema, anio, q = ss["f_prov"], ss["f_cant"], ss["f_tema"], ss["f_anio"], ss.get("f_q", "")
    A = base_p
    if cant != "Todos":
        A = A[A.canton == cant]
    if tema != "Todos":
        A = A[A.tema == tema]
    if anio != "Todos":
        A = A[A.anio == anio]
    if q:
        nq = norm(q)
        A = A[(A.titulo + " " + A.texto + " " + A.subtema).map(norm).str.contains(nq, regex=False)]
    alcance = " · ".join(x for x in [
        cant if cant != "Todos" else (prov if prov != "Todas" else "Todo el país"),
        tema if tema != "Todos" else "", anio if anio != "Todos" else "", f'"{q}"' if q else ""] if x)
    return A, alcance, prov, anio


def mosaico_temas(D, alto: int = 400):
    """Mosaico: cada tema es un bloque proporcional a sus acuerdos. Sin «Sin clasificar» y con los temas
    de menos del 5 % juntos en «Otros», para que todos los bloques se puedan leer."""
    V = D[D.tema != tz.SIN_CLASIFICAR]
    if V.empty:
        V = D
    t = V.groupby("tema").size().sort_values(ascending=False).reset_index(name="acuerdos")
    total = int(t.acuerdos.sum())
    t["pct"] = t.acuerdos / total * 100
    chicos = t[t.pct < 5] if len(t) > 4 else t.iloc[0:0]
    if len(chicos) >= 2:
        t = pd.concat([t[t.pct >= 5], pd.DataFrame([{"tema": "Otros", "acuerdos": int(chicos.acuerdos.sum()),
                                                     "pct": chicos.pct.sum()}])], ignore_index=True)
        detalle_otros = "<br>".join(f"{x} ({v})" for x, v in zip(chicos.tema, chicos.acuerdos))
        st.session_state["_otros_temas"] = ", ".join(f"{x} ({v})" for x, v in zip(chicos.tema, chicos.acuerdos))
    else:
        detalle_otros = ""
        st.session_state["_otros_temas"] = ""
    raiz = " "
    textos = [""] + [f"<b>{x}</b><br>{v} acuerdo{'s' if v != 1 else ''} · {p:.0f} %"
                     for x, v, p in zip(t.tema, t.acuerdos, t.pct)]
    hover = [""] + [(f"<b>Otros temas</b><br>{detalle_otros}" if x == "Otros" else txt)
                    for x, txt in zip(t.tema, textos[1:])]
    colores = ["#FFFFFF"] + ["#B8C4CC" if x == "Otros" else color_tema(x) for x in t.tema]
    fig = go.Figure(go.Treemap(
        labels=[raiz] + list(t.tema), parents=[""] + [raiz] * len(t), values=[total] + list(t.acuerdos),
        branchvalues="total", text=textos, texttemplate="%{text}", customdata=hover,
        marker=dict(colors=colores, line=dict(color="white", width=3), cornerradius=8,
                    pad=dict(t=0, l=0, r=0, b=0)),
        textfont=dict(size=15, family="Figtree, sans-serif"), textposition="top left",
        hovertemplate="%{customdata}<extra></extra>", tiling=dict(pad=3), pathbar=dict(visible=False), sort=True))
    fig.update_layout(height=alto, margin=dict(l=0, r=0, t=0, b=0))
    return fig, [x for x in t.tema if x != "Otros"]


def nota_sin_clasificar(D):
    otros = st.session_state.get("_otros_temas")
    if otros:
        st.caption(f"**Otros:** {otros}")
    n_t = int(TRAMITES.acta_id.isin(D.acta_id).sum()) if len(D) else 0
    if n_t:
        st.caption(f"No incluye {plural(n_t, 'acuerdo de rutina', 'acuerdos de rutina')}, como aprobar actas "
                   "o el orden del día.")


TAB_RES, TAB_ASIS, TAB_ACU, TAB_COMP, TAB_COMPARTIR = (
    ":material/insights: Resumen", ":material/groups: Asistencia", ":material/description: Acuerdos",
    ":material/compare_arrows: Comparar", ":material/share: Compartir y descargar")


def ir_a_acuerdos(canton: str, tema: str = "", sub: str = "", fecha: str = ""):
    """Abre la pestaña Acuerdos ya filtrada (desde un subtema o desde la última sesión)."""
    st.session_state["tab_canton"] = TAB_ACU
    st.session_state[f"af_tema_{canton}"] = tema or None
    st.session_state[f"af_sub_{canton}"] = sub or None
    st.session_state[f"af_fecha_{canton}"] = fecha
    st.session_state[f"af_q_{canton}"] = ""
    st.session_state[f"af_firme_{canton}"] = False
    st.session_state.pop(f"acu_{canton}_n", None)


def tarjetas_subtemas(D, canton: str, por_tarjeta: int = 5):
    """Una tarjeta por tema con barras de sus subtemas (propuesta B). Al tocar un subtema se ven sus acuerdos."""
    V = D[~D.tema.isin([tz.SIN_CLASIFICAR, tz.TRAMITE])]
    if V.empty:
        st.caption("Todavía no hay acuerdos clasificados en este período.")
        return
    grupos = sorted(V.groupby("tema"), key=lambda x: -len(x[1]))
    css = "".join(f".st-key-subc_{k}{{border-top:5px solid {color_tema(t)} !important}}"
                  for k, (t, _) in enumerate(grupos))
    st.html(f"<style>{css}</style>")
    for fila_i in range(0, len(grupos), 3):
        cols = st.columns(3, gap="small")
        for col, (k, (tema, g)) in zip(cols, list(enumerate(grupos))[fila_i:fila_i + 3]):
            color = color_tema(tema)
            subs = g.subtema.fillna("").replace("", "Sin subtema").value_counts()
            mayor = subs.max()
            with col, st.container(key=f"subc_{k}", gap=None):
                st.html(f'<div class="sub-h"><span>{esc(tema)}</span>'
                        f'<em>{plural(len(g), "acuerdo", "acuerdos")}</em></div>')

                def fila(nombre, cant, j, _tema=tema, _color=color, _mayor=mayor):
                    gris = nombre == "Sin subtema"
                    st.button(f"{nombre}  ·  {cant}", key=f"subb_{k}_{j}", type="tertiary", width="stretch",
                              on_click=ir_a_acuerdos, args=(canton, _tema, SIN_SUB if gris else nombre),
                              help=f"Ver los {cant} acuerdos")
                    st.html(f'<div class="sub-b"><i style="width:{max(4, round(100 * cant / _mayor))}%;'
                            f'background:{"#B8C4CC" if gris else _color}"></i></div>')
                for j, (nombre, cant) in enumerate(subs.head(por_tarjeta).items()):
                    fila(nombre, cant, j)
                resto = subs.iloc[por_tarjeta:]
                if len(resto):
                    with st.expander(f"Ver {plural(len(resto), 'subtema más', 'subtemas más')}"):
                        for j, (nombre, cant) in enumerate(resto.items(), start=por_tarjeta):
                            fila(nombre, cant, j)
    st.caption("Toque un subtema para ver sus acuerdos.")


def ultima_sesion(P, canton: str):
    """Tarjeta con lo último que decidió el concejo."""
    F = P[P.fecha.fillna("") != ""]
    if F.empty:
        return
    ult = F.fecha.max()
    U = F[F.fecha == ult]
    items = "".join(f'<li><i style="background:{color_tema(r.tema)}"></i>{esc(r.titulo)}</li>'
                    for r in U.head(4).itertuples())
    mas = f'<div class="ult-mas">y {plural(len(U) - 4, "acuerdo más", "acuerdos más")}</div>' if len(U) > 4 else ""
    with st.container(key="ultima_ses"):
        st.html(f'<div class="ult"><div class="ult-cab"><span class="ult-et">Lo último que decidió el concejo</span>'
                f'<span class="ult-f">{esc(fecha_palabras(ult))}</span></div><ul>{items}</ul>{mas}</div>')
        st.button(f"Ver los {len(U)} acuerdos de esa sesión" if len(U) > 1 else "Ver el acuerdo",
                  key="ult_ver", type="tertiary", icon=":material/arrow_forward:", icon_position="right",
                  on_click=ir_a_acuerdos, args=(canton, "", "", ult))


VOTOS_CONTRA = re.compile(r"(\d+)\s*(?:votos?\s*)?(?:en\s+contra|negativos?)|en\s+contra\s*[:=]?\s*(\d+)", re.I)


def es_dividida(v) -> bool:
    """¿La votación tuvo votos en contra? (no fue unánime)"""
    t = str(v or "")
    if not t.strip() or re.search(r"unanim", norm(t)):
        return False
    for m in VOTOS_CONTRA.finditer(t):
        if int(m.group(1) or m.group(2) or 0) > 0:
            return True
    return bool(re.search(r"\bmayoria\b|votos? en contra de\b", norm(t)))


SIN_SUB = "__sin__"


def buscador_acuerdos(P, canton: str):
    """Buscador de acuerdos: índice de temas y subtemas a la izquierda, acuerdos con adelanto a la derecha."""
    kq, kt, ks, kf, kd = (f"af_q_{canton}", f"af_tema_{canton}", f"af_sub_{canton}", f"af_firme_{canton}",
                          f"af_fecha_{canton}")

    def elegir(t, sub):
        st.session_state[kt], st.session_state[ks] = t, sub
        st.session_state.pop(f"acu_{canton}_n", None)

    c1, c2 = st.columns([3, 1.1], vertical_alignment="center")
    q = c1.text_input("Buscar en los acuerdos", key=kq, placeholder="Buscar en los acuerdos: comisión, beca, camino…",
                      label_visibility="collapsed", icon=":material/search:")
    firme = c2.toggle("Solo en firme", key=kf)
    fecha = st.session_state.get(kd, "")
    B = P
    if fecha:
        B = B[B.fecha == fecha]
    if firme:
        B = B[B.firme.astype(bool)]
    if q:
        nq = norm(q)
        B = B[(B.titulo.fillna("") + " " + B.texto.fillna("")).map(norm).str.contains(nq, regex=False)]
    B = B.assign(_sub=B.subtema.fillna("").replace("", SIN_SUB))
    tema, sub = st.session_state.get(kt), st.session_state.get(ks)
    temas = [t for t in B.tema.value_counts().index if t not in (tz.SIN_CLASIFICAR, tz.TRAMITE)]
    for especial in (tz.SIN_CLASIFICAR, tz.TRAMITE):
        if especial in set(B.tema):
            temas.append(especial)
    n_rutina = int((B.tema == tz.TRAMITE).sum())
    if tema not in temas:
        tema, sub = None, None
    if sub and not ((B.tema == tema) & (B._sub == sub)).any():
        sub = None

    # Lista de opciones (para la computadora y para el teléfono)
    opciones = [("Todos los acuerdos", None, None, len(B) - n_rutina)]
    for t in temas:
        g = B[B.tema == t]
        opciones.append((t, t, None, len(g)))
        vc = g._sub.value_counts()
        vc = pd.concat([vc.drop(SIN_SUB, errors="ignore"), vc.reindex([SIN_SUB]).dropna()]).astype(int)
        for sb, n in vc.items():
            if t == tz.SIN_CLASIFICAR:
                break
            opciones.append(("Sin subtema" if sb == SIN_SUB else sb, t, sb, n))

    col_i, col_l = st.columns([1.15, 2.1], gap="medium")
    with col_i, st.container(key="idx_acu", gap="small"):
        css = ""
        st.button(f"Todos los acuerdos  ·  {len(B) - n_rutina}", key="idxall" + ("_on" if tema is None else ""),
                  on_click=elegir, args=(None, None), type="tertiary", width="stretch")
        for k, t in enumerate(temas):
            g = B[B.tema == t]
            col = "#8A99A4" if t in (tz.SIN_CLASIFICAR, tz.TRAMITE) else color_tema(t)
            activo_t = tema == t and sub is None
            css += (f".st-key-tch_{k} button, .st-key-tch_{k}_on button {{background:{col} !important;}}"
                    f".st-key-tcard_{k} [class*='st-key-tsb_'][class*='_on'] button {{background:{col} !important;"
                    f"border-color:{col} !important}}")
            with st.container(key=f"tcard_{k}", gap=None):
                st.button(f"{t}  ·  {len(g)}", key=f"tch_{k}" + ("_on" if activo_t else ""), on_click=elegir,
                          args=(t, None), type="tertiary", width="stretch")
                if t != tz.SIN_CLASIFICAR:
                    vc = g._sub.value_counts()
                    vc = pd.concat([vc.drop(SIN_SUB, errors="ignore"), vc.reindex([SIN_SUB]).dropna()]).astype(int)
                    with st.container(horizontal=True, gap="small", key=f"tsubs_{k}"):
                        for j2, (sb, n) in enumerate(vc.items()):
                            on = tema == t and sub == sb
                            st.button(f"{'Sin subtema' if sb == SIN_SUB else sb} {n}",
                                      key=f"tsb_{k}_{j2}" + ("_on" if on else ""), on_click=elegir, args=(t, sb),
                                      type="secondary", width="content")
        st.html(f"<style>{css}</style>")
    with col_l:
        with st.container(key="idx_movil"):
            etiquetas = [("\u2003— " if sb else ("" if t is None else "■ ")) + f"{etq} ({n})"
                         for etq, t, sb, n in opciones]
            actual = next((e for e, (_, t, sb, _) in zip(etiquetas, opciones) if t == tema and sb == sub),
                          etiquetas[0])
            elegido_m = st.selectbox("Escoger tema o subtema", etiquetas, index=etiquetas.index(actual),
                                     key=f"idxm_{canton}_{tema}_{sub}")
            if elegido_m != actual:
                _, t, sb, _ = opciones[etiquetas.index(elegido_m)]
                elegir(t, sb)
                st.rerun()
        R = B if tema else B[B.tema != tz.TRAMITE]
        if tema:
            R = R[R.tema == tema]
        if sub:
            R = R[R._sub == sub]
        color = color_tema(tema) if tema else AZUL
        titulo = ("Sin subtema" if sub == SIN_SUB else sub) if sub else (tema or "Todos los acuerdos")
        arriba = tema if sub else ("Tema" if tema else canton)
        fechas = R.fecha.dropna()
        fechas = fechas[fechas != ""]
        rango = ""
        if len(fechas):
            f1, f2 = fecha_palabras(fechas.min()), fecha_palabras(fechas.max())
            rango = f" · {f2}" if f1 == f2 else f" · del {f1} al {f2}"
        st.markdown(f'<div class="acu-head"><div class="t1" style="color:{color}">{esc(arriba)}</div>'
                    f'<div class="t2">{esc(titulo)}</div><div class="t3">{plural(len(R), "acuerdo", "acuerdos")}'
                    f'{esc(rango)}</div></div>', unsafe_allow_html=True)
        if tema == tz.TRAMITE:
            st.caption("Acuerdos de rutina, como aprobar actas anteriores o el orden del día. Se pueden consultar "
                       "aquí, pero no se cuentan en los gráficos ni en los análisis.")
        elif tema is None and n_rutina:
            st.caption(f"No incluye {plural(n_rutina, 'acuerdo de rutina', 'acuerdos de rutina')}: están en "
                       f"«{tz.TRAMITE}», al final del índice.")
        if fecha:
            st.button(f"Sesión del {fecha_palabras(fecha)}  ✕", key=f"af_quitar_f_{canton}", type="secondary",
                      on_click=lambda: st.session_state.update({kd: ""}))
        if R.empty:
            st.info("Ningún acuerdo coincide con la búsqueda.", icon=":material/search_off:")
        else:
            lista_por_mes(R.sort_values("fecha", ascending=False), clave=f"acu_{canton}", mostrar_tema=tema is None,
                          mostrar_sub=sub is None)


def comparar_cantones(elegido: str, anio: str, lista_c: list):
    """Pestaña Comparar: el cantón al lado de otro."""
    otros = [c for c in lista_c if c != elegido]
    if not otros:
        st.info("Hace falta otro cantón con acuerdos para comparar.")
        return
    otro = st.selectbox("Comparar con", otros, index=None, placeholder="Escoja otro cantón…", key=f"cmp_{elegido}")
    if not otro:
        st.caption("Escoja un cantón para ver los dos lado a lado: cuántos acuerdos toman, sobre qué temas y cómo "
                   "asisten sus integrantes.")
        return
    datos = []
    for c in (elegido, otro):
        X = df[df.canton == c]
        X = X if anio == "Todos" else X[X.anio == anio]
        A = ASIS[ASIS.canton == c]
        A = A if anio == "Todos" else A[A.anio == anio]
        ses = X.acta_id.nunique()
        tv = X[X.tema != tz.SIN_CLASIFICAR].tema.value_counts()
        datos.append(dict(c=c, X=X, n=len(X), ses=ses, por=(len(X) / ses) if ses else 0,
                          firme=round(100 * X.firme.mean()) if len(X) else 0,
                          tema=tv.index[0] if len(tv) else "—",
                          div=int(X.votacion.map(es_dividida).sum()),
                          asis=round(100 * (A.estado == "presente").mean()) if len(A) else None))
    a, b = datos
    COL_A, COL_B = AZUL, NARANJA

    def fila(etq, va, vb):
        return f'<tr><th>{etq}</th><td>{va}</td><td>{vb}</td></tr>'
    tabla = (fila("Acuerdos", f"{a['n']:,}".replace(",", "."), f"{b['n']:,}".replace(",", "."))
             + fila("Sesiones", a["ses"], b["ses"])
             + fila("Acuerdos por sesión", f"{a['por']:.1f}".replace(".", ","), f"{b['por']:.1f}".replace(".", ","))
             + fila("Acuerdos en firme", f"{a['firme']} %", f"{b['firme']} %")
             + fila("Votaciones divididas", a["div"], b["div"])
             + fila("Asistencia de integrantes", f"{a['asis']} %" if a["asis"] is not None else "—",
                    f"{b['asis']} %" if b["asis"] is not None else "—")
             + fila("Tema principal", esc(a["tema"]), esc(b["tema"])))
    pa = a["X"][a["X"].tema != tz.SIN_CLASIFICAR].tema.value_counts(normalize=True) * 100
    pb = b["X"][b["X"].tema != tz.SIN_CLASIFICAR].tema.value_counts(normalize=True) * 100
    temas = (pa.add(pb, fill_value=0)).sort_values(ascending=False).index[:7]
    barras = "".join(
        f'<div class="cmp-t"><div class="cmp-n">{esc(t)}</div>'
        f'<div class="cmp-b"><i style="width:{pa.get(t, 0):.0f}%;background:{COL_A}"></i><span>{pa.get(t, 0):.0f} %</span></div>'
        f'<div class="cmp-b"><i style="width:{pb.get(t, 0):.0f}%;background:{COL_B}"></i><span>{pb.get(t, 0):.0f} %</span></div></div>'
        for t in temas)
    st.html(f"""<div class="cmp">
      <table class="cmp-tab"><tr><th></th><td class="ca"><i style="background:{COL_A}"></i>{esc(a['c'])}</td>
      <td class="ca"><i style="background:{COL_B}"></i>{esc(b['c'])}</td></tr>{tabla}</table>
      <div class="cmp-sub">Peso de cada tema en sus acuerdos</div>{barras}</div>""")
    dif = (pa.reindex(temas).fillna(0) - pb.reindex(temas).fillna(0))
    if len(dif) and abs(dif).max() >= 5:
        t = dif.abs().idxmax()
        quien_mas = a["c"] if dif[t] > 0 else b["c"]
        st.caption(f"La mayor diferencia está en **{t}**: pesa {abs(dif[t]):.0f} puntos más en {quien_mas}.")


def lista_temas(D):
    t = D.groupby("tema").size().sort_values(ascending=False).reset_index(name="acuerdos")
    t["porcentaje"] = (t.acuerdos / t.acuerdos.sum() * 100).round()
    t.insert(0, "n", range(1, len(t) + 1))
    return t


def ir_a_busqueda(texto: str):
    """El buscador de la portada lleva a la persona al lugar correcto: un cantón, un tema o la IA."""
    nq = norm(texto).strip(" ¿?¡!.")
    palabras = len(nq.split())
    if palabras <= 4:
        for c in sorted(df.canton.unique(), key=lambda c: -len(c)):
            if norm(c) == nq or (palabras <= 3 and norm(c) in nq):
                evento("busqueda", f"cantón: {c}")
                st.session_state["canton_elegido"] = c
                st.session_state["anio_canton"] = "Todos"
                st.switch_page(PAGINA_CANTON, query_params={"canton": c})
        temas_d = [t for t in df.tema.unique() if t != tz.SIN_CLASIFICAR]
        for t in sorted(temas_d, key=lambda t: -len(t)):
            if norm(t) == nq or norm(t) in nq or (len(nq) >= 4 and nq in norm(t)):
                evento("busqueda", f"tema: {t}")
                st.session_state["f_tema"] = t
                st.toast(f"Mostrando los acuerdos sobre {t}.", icon=":material/filter_alt:")
                return
    # Una a tres palabras sueltas: se buscan en los acuerdos de esta página. Una pregunta: la responde la IA.
    if palabras <= 3 and "?" not in texto and "¿" not in texto:
        evento("busqueda", f"palabras: {nq}")
        st.session_state["f_q"] = texto.strip()
        st.toast(f"Mostrando los acuerdos que mencionan «{texto.strip()}».", icon=":material/search:")
        return
    evento("busqueda", "pregunta")
    st.session_state["pregunta_pendiente"] = texto
    st.switch_page(PAGINA_PREGUNTAR)


def antes_ahora(Aa, Au, ant: str, ult: str, maximo: int = 8):
    """Tabla «antes y ahora»: de cada 100 acuerdos, cuántos fueron de cada tema en cada año."""
    fuera = (tz.SIN_CLASIFICAR, tz.TRAMITE)
    pa = Aa[~Aa.tema.isin(fuera)].tema.value_counts(normalize=True) * 100
    pu = Au[~Au.tema.isin(fuera)].tema.value_counts(normalize=True) * 100
    suma = pu.add(pa, fill_value=0)
    temas = suma[(pa.reindex(suma.index).fillna(0) >= 0.5) | (pu.reindex(suma.index).fillna(0) >= 0.5)] \
        .sort_values(ascending=False).index[:maximo]
    tope = max(pa.max() if len(pa) else 1, pu.max() if len(pu) else 1)
    filas = ""
    for t in temas:
        a, u = pa.get(t, 0), pu.get(t, 0)
        d = u - a
        flecha = ('<span class="aa-up">▲ sube</span>' if d >= 2 else
                  '<span class="aa-dn">▼ baja</span>' if d <= -2 else '<span class="aa-eq">= igual</span>')
        filas += (f'<div class="aa-f"><span class="aa-t"><i style="background:{color_tema(t)}"></i>{esc(t)}</span>'
                  f'<div><div class="aa-b"><i style="width:{100 * a / tope:.0f}%;background:#A9CCDA"></i></div>'
                  f'<span>{round(a)} de cada 100</span></div>'
                  f'<div><div class="aa-b"><i style="width:{100 * u / tope:.0f}%;background:{AZUL}"></i></div>'
                  f'<span>{round(u)} de cada 100</span></div>{flecha}</div>')
    st.markdown(f'<div class="aa"><div class="aa-f aa-h"><span>Tema</span><span>{ant}</span><span>{ult}</span>'
                f'<span></span></div>{filas}</div>', unsafe_allow_html=True)


def secciones_extra_explorar(A, anio: str):
    """Temas que ganan peso (año contra año). Solo aparece con dos años con suficientes acuerdos."""
    if anio != "Todos":
        return
    por_anio = A[A.anio.str.fullmatch(r"\d{4}")].groupby("anio").size()
    validos = por_anio[por_anio >= 30]
    if len(validos) < 2:
        return
    ult, ant = validos.index[-1], validos.index[-2]
    with st.container(border=True):
        titulo_ayuda("¿Qué temas ganan peso?",
                     f"De cada 100 acuerdos, cuántos fueron sobre cada tema en {ant} y en {ult}. Se compara así, y "
                     "no por cantidad, porque no todos los años tienen las mismas actas cargadas.")
        antes_ahora(A[A.anio == ant], A[A.anio == ult], ant, ult)


def pagina_explorar():
    barra_superior()
    titulo = "¿Qué deciden los concejos municipales en Costa Rica?"
    if df.empty:
        cabecera("Explorar", titulo, compacta=True)
        bienvenida()
        return
    with st.container(key="portada"):
        etiqueta_slot = st.empty()
        st.markdown(f"<h1>{esc(titulo)}</h1>", unsafe_allow_html=True)
        with st.form("buscar_todo", border=False, clear_on_submit=True):
            b1, b2 = st.columns([6, 1], vertical_alignment="bottom")
            q = b1.text_input("¿Qué quiere saber?", label_visibility="collapsed",
                              placeholder="Busque un cantón, un tema, una palabra o haga una pregunta…")
            buscar = b2.form_submit_button("Buscar", type="primary", icon=":material/search:", width="stretch")
        ej_canton = df.canton.value_counts().index[0]
        validos_df = df[df.tema != tz.SIN_CLASIFICAR]
        ej_tema = validos_df.tema.value_counts().index[0] if len(validos_df) else ""
        atajo = None
        with st.container(horizontal=True, horizontal_alignment="center", vertical_alignment="center",
                          gap="small", key="atajos"):
            st.markdown('<p class="ej">Por ejemplo:</p>', unsafe_allow_html=True)
            for i, ej in enumerate([ej_canton, ej_tema, EJEMPLOS[0]]):
                if ej and st.button(ej, key=f"atajo_{i}"):
                    atajo = ej
        cifras_slot = st.empty()
    consulta_txt = (q.strip() if buscar else "") or atajo
    if consulta_txt:
        ir_a_busqueda(consulta_txt)
    A, alcance, prov, anio = filtros_explorar()
    sesiones = A[["canton", "sesion", "acta_id"]].drop_duplicates().shape[0]
    validos = A[A.tema != tz.SIN_CLASIFICAR]
    etiqueta_slot.markdown(f'<div class="etiqueta">{esc("Explorar" if alcance == "Todo el país" else "Explorar · " + alcance)}'
                           '</div>', unsafe_allow_html=True)
    tema_top = esc(validos.tema.mode().iat[0]) if len(validos) else "—"
    cifras_slot.markdown(
        f'<div class="cifras-linea"><span><b>{len(A):,}</b> acuerdos</span>'.replace(",", ".") +
        f'<span><b>{sesiones}</b> sesiones</span><span>tema más frecuente: <b>{tema_top}</b></span></div>',
        unsafe_allow_html=True)
    if A.empty:
        st.info("No hay acuerdos con estos filtros. Pruebe quitando alguno.", icon=":material/filter_alt_off:")
        return
    c1, c2 = st.columns(2, gap="large")
    with c1:
        with st.container(border=True, height="stretch"):
            titulo_ayuda("¿Sobre qué se decide?",
                         "Cada bloque es un **tema** del tesauro: mientras más grande, más acuerdos tiene. Los temas "
                         "con menos del 5 % se juntan en **Otros**. Para ver solo un tema, use el filtro **Tema** de "
                         "arriba o toque una fila en «Lista».")
            vista_t = st.segmented_control("Vista de temas", ["Mosaico", "Lista"], default="Mosaico",
                                           key="vista_temas", label_visibility="collapsed") or "Mosaico"
            if vista_t == "Mosaico":
                fig_m, temas_m = mosaico_temas(A, alto=400)
                st.plotly_chart(fig_m, width="stretch", config={"displayModeBar": False, "staticPlot": True},
                                key="g_mosaico")
                nota_sin_clasificar(A)
            else:
                L = lista_temas(A)
                st.dataframe(L, hide_index=True, width="stretch", key="g_lista", height=min(36 * len(L) + 40, 430),
                             on_select=lambda: _elegir_tema("g_lista", list(L.tema)), selection_mode="single-row",
                             column_config={"n": st.column_config.NumberColumn("", width=36),
                                            "tema": st.column_config.TextColumn("Tema", width="medium"),
                                            "acuerdos": st.column_config.NumberColumn("Acuerdos", width="small"),
                                            "porcentaje": st.column_config.ProgressColumn(
                                                "Porcentaje", format="%.0f %%", min_value=0, max_value=100)})
            if vista_t == "Lista":
                st.caption("Toque un tema para ver solo sus acuerdos en toda la página.")
    with c2:
        with st.container(border=True, height="stretch"):
            titulo_ayuda("¿Dónde se decide?",
                         "Cada zona es un **cantón**. Mientras más oscuro, más acuerdos tomó. Pase el dedo o el "
                         "mouse sobre un cantón para ver su tema principal. Con «Tema más frecuente» cada cantón "
                         "se pinta con el color de su tema principal.")
            mapa(A, alto=400)
            cantones_de_provincia(prov, A)
    with st.container(border=True):
        titulo_ayuda("Acuerdos por mes",
                     "Cuántos acuerdos se tomaron cada mes. El número sobre cada barra es la cantidad. Con "
                     "«Ver un tema» puede ver solo los acuerdos de un tema. Un mes vacío puede ser un mes sin "
                     "actas cargadas.")
        linea_tiempo(A, "explorar")
    secciones_extra_explorar(A, anio)
    with st.container(border=True):
        titulo_ayuda("Cantones y temas",
                     "Cada celda indica cuántos acuerdos tomó un cantón sobre un tema. Mientras más oscura, más "
                     "acuerdos. Los cantones van de más a menos acuerdos.")
        H = df if prov == "Todas" else df[df.provincia == prov]
        H = H if anio == "Todos" else H[H.anio == anio]
        piv = pd.crosstab(H.canton, H.tema)
        temas_o = [t for t in piv.sum().sort_values(ascending=False).index if t != tz.SIN_CLASIFICAR]
        if tz.SIN_CLASIFICAR in piv.columns:
            temas_o.append(tz.SIN_CLASIFICAR)  # «Sin clasificar» al final, en gris
        piv = piv.loc[piv.sum(axis=1).sort_values(ascending=False).index, temas_o]
        validos_p = piv.drop(columns=[tz.SIN_CLASIFICAR], errors="ignore")
        rangos = rangos_escala(int(validos_p.values.max()) if validos_p.size else 1)
        cab = "".join(f'<th class="{"sc" if t == tz.SIN_CLASIFICAR else ""}"><span>{esc(t)}</span></th>' for t in temas_o)
        filas = ""
        for c, fila in piv.iterrows():
            celdas = ""
            for t in temas_o:
                v = int(fila[t])
                tip = f'{esc(c)} · {esc(t)}: {v} acuerdo{"s" if v != 1 else ""}'
                if t == tz.SIN_CLASIFICAR:
                    celdas += f'<td class="sc" title="{tip}">{v or ""}</td>'
                elif v:
                    bg, fg = tono(v, rangos)
                    celdas += f'<td style="background:{bg};color:{fg}" title="{tip}">{v}</td>'
                else:
                    celdas += f'<td class="cero" title="{tip}">·</td>'
            filas += f'<tr><th class="fila">{esc(c)}</th>{celdas}</tr>'
        st.markdown(f'<div class="tabla-ct"><table><tr><th></th>{cab}</tr>{filas}</table></div>'
                    f'{leyenda_escala(rangos).replace("Sin actas cargadas", "Sin acuerdos de ese tema · «Sin clasificar» en gris")}',
                    unsafe_allow_html=True)


def comparacion_pais(P, resto, txt_mas="Decide <b>más</b> que el país sobre",
                     txt_menos="Decide <b>menos</b> que el país sobre",
                     txt_igual="Sus temas pesan casi lo mismo que en el resto del país."):
    """Frases cortas: en qué temas el cantón decide más o menos que el promedio del país."""
    Pv, Rv = P[P.tema != tz.SIN_CLASIFICAR], resto[resto.tema != tz.SIN_CLASIFICAR]
    if Pv.empty or Rv.empty:
        st.caption("Hace falta información de otros cantones para comparar.")
        return
    pc = Pv.tema.value_counts(normalize=True) * 100
    pr = Rv.tema.value_counts(normalize=True) * 100
    idx = pc.index.union(pr.index)
    dif = (pc.reindex(idx).fillna(0) - pr.reindex(idx).fillna(0)).round()
    mas = dif[dif >= 3].sort_values(ascending=False)
    menos = dif[dif <= -3].sort_values()
    tope = max(abs(dif).max(), 1)

    def filas(serie, color, signo):
        return "".join(
            f'<div class="dif-fila"><span class="t">{esc(t)}</span><span class="b"><i style="width:{abs(v) / tope * 100:.0f}%;'
            f'background:{color}"></i></span><span class="v">{signo}{abs(int(v))} puntos</span></div>'
            for t, v in serie.items())
    html = ""
    if len(mas):
        html += f'<div class="dif-tit">{txt_mas}</div>{filas(mas, NARANJA, "+")}'
    if len(menos):
        html += f'<div class="dif-tit">{txt_menos}</div>{filas(menos, "#7FA7BE", "−")}'
    if not html:
        html = f'<p class="dif-igual">{txt_igual}</p>'
    st.markdown(f'<div class="dif">{html}</div>', unsafe_allow_html=True)


def tarjetas_acuerdos(P, clave: str, por_pagina: int = 8, mostrar_canton: bool = False, adelanto: bool = False):
    """Acuerdos como tarjetas: fecha en palabras, título, tema y estado. Al tocar se lee el texto completo."""
    n = st.session_state.get(f"{clave}_n", por_pagina)
    html = ""
    for r in P.head(n).itertuples():
        fecha = fecha_palabras(r.fecha) if r.fecha else "Sin fecha"
        tema_t = r.tema + (f" · {r.subtema}" if r.subtema else "")
        firme = '<span class="firme">✓ En firme</span>' if r.firme else ""
        votacion = f'<span class="vot">{esc(r.votacion)}</span>' if r.votacion else ""
        if mostrar_canton:
            fecha = f"{r.canton} · {fecha}"
        html += (f'<details class="acu"><summary><div class="acu-cab"><span class="fecha">{esc(fecha)}</span>'
                 f'<span class="tema" style="background:{color_tema(r.tema)}1F;color:{AZUL}">'
                 f'<i style="background:{color_tema(r.tema)}"></i>{esc(tema_t)}</span>{firme}</div>'
                 f'<div class="acu-tit">{esc(r.titulo)}</div>'
                 + (f'<div class="acu-adel">{esc(_adelanto(r.texto))}<b>Leer completo</b></div>' if adelanto else "")
                 + '</summary>'
                 f'<div class="acu-cuerpo"><p>{esc(r.texto or "Sin texto.")}</p>'
                 f'<div class="acu-pie">{esc(r.sesion or "")} · Acuerdo {esc(r.numero or "s. n.")} {votacion}'
                 f'{_enlace_original(r)}</div>'
                 f'</div></details>')
    st.markdown(f'<div class="acu-lista">{html}</div>', unsafe_allow_html=True)
    if len(P) > n:
        if st.button(f"Ver más acuerdos ({len(P) - n} más)", key=f"{clave}_mas", type="tertiary",
                     icon=":material/expand_more:"):
            st.session_state[f"{clave}_n"] = n + por_pagina * 2
            st.rerun()


def _enlace_original(r) -> str:
    u = str(getattr(r, "url", "") or "")
    if not u.lower().startswith(("http://", "https://")):
        return ""
    return (f' · <a href="{esc(u)}" target="_blank" rel="noopener" class="acta-orig">Ver acta original '
            f'<span style="font-family:\'Material Symbols Rounded\'">open_in_new</span></a>')


MESES_LARGOS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "setiembre",
                "octubre", "noviembre", "diciembre"]
MESES_CORTOS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "set", "oct", "nov", "dic"]


def lista_por_mes(P, clave: str, por_pagina: int = 15, mostrar_tema: bool = True, mostrar_sub: bool = True):
    """Lista compacta: separadores por mes, día grande a la izquierda y título. Al tocar se abre el texto."""
    n = st.session_state.get(f"{clave}_n", por_pagina)
    html, mes_ant = "", None
    V = P.head(n)
    conteo_mes = P.fecha.fillna("").str[:7].value_counts()
    for r in V.itertuples():
        f = str(r.fecha or "")
        mes = f[:7] if len(f) >= 7 else ""
        if mes != mes_ant:
            etq = (f"{MESES_LARGOS[int(mes[5:7]) - 1].capitalize()} {mes[:4]}" if mes else "Sin fecha")
            html += (f'<div class="lm-mes"><span>{etq}</span><em>{plural(int(conteo_mes.get(mes, 0)), "acuerdo", "acuerdos")}'
                     f'</em></div>')
            mes_ant = mes
        dia = (f'<b>{int(f[8:10])}</b>{MESES_CORTOS[int(f[5:7]) - 1]}' if len(f) >= 10 else "<b>–</b>")
        etiqueta = ""
        if mostrar_tema or mostrar_sub:
            txt = (r.tema if mostrar_tema else "") + (" · " if mostrar_tema and r.subtema and mostrar_sub else "") + \
                  ((r.subtema or "") if mostrar_sub else "")
            if txt.strip():
                etiqueta = (f'<span class="lm-tema"><i style="background:{color_tema(r.tema)}"></i>'
                            f'{esc(txt)}</span>')
        firme = '<span class="lm-ok">En firme</span>' if r.firme else ""
        votacion = f' · {esc(r.votacion)}' if r.votacion else ""
        html += (f'<details class="lm"><summary><div class="lm-d">{dia}</div><div class="lm-t">{esc(r.titulo)}'
                 f'{etiqueta}</div>{firme}</summary><div class="lm-cuerpo"><p>{esc(r.texto or "Sin texto.")}</p>'
                 f'<div class="lm-pie">{esc(r.sesion or "Sesión sin número")} · Acuerdo {esc(r.numero or "s. n.")}'
                 f'{votacion}{_enlace_original(r)}</div></div></details>')
    st.markdown(f'<div class="lm-lista">{html}</div>', unsafe_allow_html=True)
    if len(P) > n:
        if st.button(f"Ver más acuerdos ({len(P) - n} más)", key=f"{clave}_mas", type="tertiary",
                     icon=":material/expand_more:"):
            st.session_state[f"{clave}_n"] = n + por_pagina * 2
            st.rerun()


def _adelanto(t, n: int = 190) -> str:
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    return (t[:n].rsplit(" ", 1)[0] + "… ") if len(t) > n else (t + " " if t else "")


def asistencia_informe(canton: str, anio: str) -> dict:
    """Resumen de asistencia por persona para el informe en PDF."""
    A = ASIS[ASIS.canton == canton]
    if anio != "Todos":
        A = A[A.anio == anio]
    if A.empty:
        return {}
    return {"asistencia": resumen_asistencia(A), "sesiones_asistencia": int(A.acta_id.nunique())}


def elegir_canton(c):
    st.session_state["canton_elegido"] = c
    st.session_state["anio_canton"] = "Todos"


def pagina_canton():
    barra_superior()
    if df.empty:
        cabecera("Mi cantón", "¿Qué decide su municipalidad?")
        st.info("Todavía no hay actas publicadas.")
        return
    lista_c = sorted(df.canton.unique(), key=norm)
    populares = list(df.canton.value_counts().index[:4])
    defecto = CANTON_URL if CANTON_URL in lista_c else populares[0]
    if st.session_state.get("canton_elegido") not in lista_c:
        st.session_state["canton_elegido"] = defecto

    # D · Buscador protagonista
    with st.container(key="buscador"):
        st.markdown('<div class="etiqueta">Mi cantón</div><h1>¿Qué decide su municipalidad?</h1>',
                    unsafe_allow_html=True)
        _, cb, ca, _ = st.columns([1, 4, 1.3, 1], vertical_alignment="bottom")
        elegido = cb.selectbox("Escriba o escoja su cantón", lista_c, key="canton_elegido",
                               placeholder="Escriba su cantón…")
        anios = sorted([a for a in df[df.canton == elegido].anio.unique() if a.isdigit()], reverse=True)
        if st.session_state.get("anio_canton") not in ["Todos"] + anios:
            st.session_state["anio_canton"] = "Todos"
        anio = ca.selectbox("Año", ["Todos"] + anios, key="anio_canton")
        with st.container(horizontal=True, horizontal_alignment="center", vertical_alignment="center",
                          gap="small", key="rapidos"):
            st.markdown('<span class="rapidos">Más consultados:</span>', unsafe_allow_html=True)
            for c in populares:
                st.button(c, key=f"rapido_{c}", on_click=elegir_canton, args=(c,), type="secondary")

    if elegido != CANTON_URL:
        st.query_params["canton"] = elegido  # la dirección queda lista para compartir
    evento("consulta_canton", elegido, una_vez=True)
    P = df[df.canton == elegido]
    resto = df[df.canton != elegido]
    if anio != "Todos":
        P, resto = P[P.anio == anio], resto[resto.anio == anio]

    # F · Ficha del cantón: nombre, frase sencilla y mapa pequeño
    n = len(P)
    sesiones = P[["sesion", "acta_id"]].drop_duplicates().shape[0]
    temas = P[P.tema != tz.SIN_CLASIFICAR].tema.value_counts()
    periodo = f" en {anio}" if anio != "Todos" else ""
    if n:
        frase = f"El concejo municipal tomó <b>{plural(n, 'acuerdo', 'acuerdos')}</b>{periodo}"
        frase += f" en {plural(sesiones, 'sesión', 'sesiones')}"
        if len(temas):
            empatados = list(temas[temas == temas.iloc[0]].index[:2])
            frase += ", sobre todo de <b>" + "</b> y <b>".join(esc(t) for t in empatados) + "</b>"
        frase += "."
    else:
        frase = f"Todavía no hay acuerdos de este cantón{periodo}."
    chips, ultima, cob = "", "", None
    if n:
        ultima = P.fecha[P.fecha != ""].max() if (P.fecha != "").any() else ""
        chips = (f'<span>📅 Última sesión: {esc(fecha_palabras(ultima))}</span>' if ultima else "")
        chips += f'<span>✔ {round(100 * P.firme.mean())}% en firme</span>'
        cob = control.cobertura(actas_todas[actas_todas.estado == "publicada"], elegido, anio, IGNORADOS)
        if cob:
            chips += (f'<span>📚 {cob[0]} de {plural(cob[1], "sesión ordinaria", "sesiones ordinarias")} '
                      f'de {cob[2]} en la plataforma</span>')
    filas = ""
    if n:
        if ultima:
            filas += f"<dt>Última sesión</dt><dd>{esc(fecha_palabras(ultima))}</dd>"
        filas += f"<dt>Acuerdos en firme</dt><dd>{round(100 * P.firme.mean())} %</dd>"
        if cob:
            filas += f"<dt>Sesiones ordinarias de {cob[2]}</dt><dd>{cob[0]} de {cob[1]} en la plataforma</dd>"
    mapa_html = mapa_cercano(elegido)
    col_c, col_f = st.columns([3.1, 1], gap="large")  # la ficha va a la derecha
    with col_f, st.container(key="ficha_lateral"):
        st.markdown(f'<div class="ficha-lat"><div class="prov">Provincia de {esc(provincia_de(elegido))}</div>'
                    f'<h2>{esc(elegido)}</h2>{mapa_html}<p class="frase">{frase}</p>'
                    f'<dl>{filas}</dl></div>', unsafe_allow_html=True)
    with col_c:
        if P.empty:
            st.info("No hay acuerdos de este cantón en el año elegido.")
            return
        if st.session_state.get("tab_canton") not in (TAB_RES, TAB_ASIS, TAB_ACU):
            st.session_state["tab_canton"] = TAB_RES
        t_res, t_asis, t_acu = st.tabs([TAB_RES, TAB_ASIS, TAB_ACU], key="tab_canton", on_change="rerun")
        with t_res:
            if t_res.open:
                c1, c2 = st.columns([1.15, 1], gap="medium")
                with c1, st.container(border=True, height="stretch"):
                    titulo_ayuda("Temas del cantón",
                                 "Cada bloque es un tema: mientras más grande, más acuerdos tomó el concejo sobre ese tema.")
                    fig_m, _ = mosaico_temas(P, alto=340)
                    st.plotly_chart(fig_m, width="stretch", config={"displayModeBar": False, "staticPlot": True},
                                    key="g_mosaico_canton")
                    nota_sin_clasificar(P)
                with c2, st.container(border=True, height="stretch"):
                    titulo_ayuda("¿En qué se diferencia del país?",
                                 "Compara cuánto pesa cada tema en este cantón con el promedio de los demás cantones. "
                                 "Por ejemplo, «+27 puntos» quiere decir que ese tema ocupa 27 puntos porcentuales más "
                                 "de sus acuerdos que en el resto del país.")
                    comparacion_pais(P, resto)
                with st.container(border=True):
                    titulo_ayuda("Subtemas",
                                 "Dentro de cada tema, en qué asuntos concretos decidió el concejo. La barra más larga es "
                                 "el subtema con más acuerdos de ese tema.")
                    tarjetas_subtemas(P, elegido)
                with st.container(border=True):
                    titulo_ayuda("Acuerdos por mes",
                                 "Cuántos acuerdos tomó el concejo de este cantón cada mes. Con «Ver un tema» puede ver solo "
                                 "los acuerdos de un tema.")
                    linea_tiempo(P, "canton")
                ultima_sesion(P, elegido)
        with t_asis:
            if t_asis.open:
                seccion_asistencia(elegido, anio, P.acta_id.nunique())
        with t_acu:
            if t_acu.open:
                T = TRAMITES[TRAMITES.canton == elegido]
                if anio != "Todos":
                    T = T[T.fecha.fillna("").str[:4] == anio]
                buscador_acuerdos(pd.concat([P, T]), elegido)
        with t_res:  # Compartir y descargar, al final del Resumen
            if t_res.open:
                st.markdown("#### Compartir y descargar")
                k1, k2 = st.columns([1.9, 1], gap="medium")
                with k1, st.container(border=True, key="caja_compartir"):
                    bloque_compartir(elegido, P, "canton", anio)
                with k2, st.container(border=True, key="caja_informe"):
                    st.markdown("#### Informe y datos")
                    st.caption("Un informe en PDF con el diseño de Cívica para imprimir o enviar.")
                    con_lista = st.checkbox("Incluir la lista completa de acuerdos", value=False,
                                            key=f"lista_{elegido}_{anio}",
                                            help="Agrega al final cada acuerdo con su texto. El informe queda más largo.")
                    clave_inf = f"pdf_{elegido}_{anio}_{con_lista}"
                    ci2 = st
                    if st.button("Preparar informe", key=f"btn_{clave_inf}", width="stretch",
                                 icon=":material/picture_as_pdf:"):
                        evento("informe_pdf", elegido)
                        with st.spinner("Armando el informe…"):
                            st.session_state[clave_inf] = informe.generar(
                                elegido, provincia_de(elegido), P, resto,
                                f"Año {anio}" if anio != "Todos" else "Todos los años cargados",
                                COLOR_TEMA, st.session_state.get(f"ia_perfil_{elegido}_{anio}"), incluir_acuerdos=con_lista,
                                **asistencia_informe(elegido, anio))
                    if st.session_state.get(clave_inf):
                        ci2.download_button("Descargar PDF", st.session_state[clave_inf], f"Informe acuerdos {elegido}.pdf",
                                            "application/pdf", type="primary", width="stretch", icon=":material/download:",
                                            key=f"dl_{clave_inf}")
                    st.divider()
                    st.markdown("**Paquete de datos del cantón**")
                    st.caption("Todo en un archivo comprimido (ZIP): acuerdos y asistencia en Excel, lista de actas e informe en PDF.")
                    clave_zip = f"zip_{elegido}_{anio}"
                    if st.button("Preparar paquete", key=f"btn_{clave_zip}", width="stretch", icon=":material/inventory_2:"):
                        import zipfile
                        with st.spinner("Armando el paquete…"):
                            cols_a = [c for c in ["canton", "provincia", "fecha", "sesion", "numero", "titulo", "texto", "tema",
                                                  "subtema", "votacion", "firme"] if c in P]
                            A_c = ASIS[ASIS.canton == elegido]
                            if anio != "Todos":
                                A_c = A_c[A_c.anio == anio]
                            act_c = actas_todas[(actas_todas.canton == elegido) & (actas_todas.estado == "publicada")]
                            if anio != "Todos":
                                act_c = act_c[act_c.fecha.str[:4] == anio]
                            pdf = informe.generar(elegido, provincia_de(elegido), P, resto,
                                                  f"Año {anio}" if anio != "Todos" else "Todos los años cargados", COLOR_TEMA,
                                                  st.session_state.get(f"ia_perfil_{elegido}_{anio}"), incluir_acuerdos=False,
                                                  **asistencia_informe(elegido, anio))
                            b = io.BytesIO()
                            with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
                                z.writestr(f"Acuerdos {elegido}.xlsx", _excel({"Acuerdos": P[cols_a]}))
                                if len(A_c):
                                    z.writestr(f"Asistencia {elegido}.xlsx", _excel({"Asistencia": A_c[[
                                        "fecha", "sesion", "nombre", "cargo", "nota", "estado", "sustituye_a"]]}))
                                z.writestr(f"Actas {elegido}.csv",
                                           act_c[["archivo", "sesion", "fecha"]].to_csv(index=False).encode("utf-8-sig"))
                                z.writestr(f"Informe {elegido}.pdf", pdf)
                                z.writestr("LEAME.txt", (f"Datos del cantón de {elegido} - Acuerdos municipales de Cívica\n{APP_URL}\n"
                                                         f"Licencia: {LICENCIA}\nLos acuerdos se extraen con IA: verifique con el acta "
                                                         "original.\n").encode("utf-8"))
                            st.session_state[clave_zip] = b.getvalue()
                            evento("paquete_canton", elegido)
                    if st.session_state.get(clave_zip):
                        st.download_button(f"Descargar paquete de {elegido}", st.session_state[clave_zip], f"Datos {elegido}.zip",
                                           "application/zip", type="primary", width="stretch", icon=":material/download:",
                                           key=f"dl_{clave_zip}")


LIMITE_PREGUNTAS = int(os.getenv("LIMITE_PREGUNTAS", "15"))  # por visita, para cuidar el plan gratuito de la IA
EJEMPLOS = ["¿Qué ha decidido el concejo sobre recolección de basura?",
            "¿Qué acuerdos sobre caminos se tomaron en 2026?",
            "¿Qué becas o ayudas se han aprobado?"]


def pagina_preguntar():
    barra_superior()
    cabecera("Preguntar", "Pregúntele a las actas",
             "Escriba una pregunta con sus palabras. La IA busca entre los acuerdos y responde citando cada uno.")
    if df.empty:
        st.info("Todavía no hay acuerdos para consultar.")
        return
    hist = st.session_state.setdefault("conversacion", [])
    usadas = st.session_state.get("preguntas_hechas", 0)
    restantes = None if puede("ia") else LIMITE_PREGUNTAS - usadas
    with st.container(key="caja_pregunta"):
        with st.form("form_pregunta", clear_on_submit=True, border=False):
            fc1, fc2 = st.columns([5, 1], vertical_alignment="bottom")
            texto = fc1.text_input("Su pregunta", label_visibility="collapsed",
                                   placeholder="Escriba su pregunta. Ej.: ¿Qué se ha decidido sobre agua en Acosta?")
            enviar = fc2.form_submit_button("Preguntar", type="primary", width="stretch", icon=":material/send:")
    sugerida = None
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="ejemplos"):
        st.caption("Pruebe con:")
        for ej in EJEMPLOS:
            if st.button(ej, key=f"ej_{ej}"):
                sugerida = ej
        with st.popover("", icon=":material/info:", type="tertiary", help="¿Cómo funciona?"):
            st.markdown("Si su pregunta nombra un **cantón**, un **año** o un **tema**, la búsqueda se limita a eso. "
                        "Cada respuesta cita los acuerdos con un número, por ejemplo [2], y debajo puede abrir esos "
                        "acuerdos para verificarlos.")
    pendiente = st.session_state.pop("pregunta_pendiente", None)
    pregunta = sugerida or (texto.strip() if enviar else "") or (pendiente or "")
    if pregunta:
        if restantes is not None and restantes <= 0:
            st.warning("Llegó al límite de preguntas de esta visita. Vuelva más tarde.")
        else:
            with st.spinner("Buscando en los acuerdos…"):
                try:
                    resp, usados, filtros = consulta.responder(df, pregunta)
                    st.session_state.preguntas_hechas = usadas + 1
                    evento("pregunta", pregunta[:200])
                    hist.insert(0, {"p": pregunta, "r": resp, "fuentes": consulta.citados(resp, usados),
                                    "filtros": filtros, "n": len(usados)})
                except ia.ErrorIA as e:
                    st.error(str(e))
    if not hist:
        pasos = [("1", AZUL, "Escriba con sus palabras", "Por ejemplo: «¿qué se aprobó sobre agua potable en Acosta?»."),
                 ("2", VERDE, "La IA busca en las actas", "Si nombra un cantón, un año o un tema, busca solo ahí."),
                 ("3", NARANJA, "Verifique las fuentes", "Cada respuesta cita los acuerdos con un número, como [2], "
                                                         "para que pueda revisarlos.")]
        st.markdown('<div class="preg-pasos">' + "".join(
            f'<div class="paso-card"><div class="num" style="background:{c}">{n}</div><b>{t}</b><span>{d}</span></div>'
            for n, c, t, d in pasos) + '</div>', unsafe_allow_html=True)
        st.caption(f"Busca entre {len(df):,} acuerdos de {df.canton.nunique()} cantones. ".replace(",", ".") +
                   "Las respuestas se basan solo en las actas cargadas en la plataforma.")
    for h in hist:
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
                                    f"{esc(r.canton)} · {esc(fecha_palabras(r.fecha) if r.fecha else 's. f.')} · {esc(r.sesion)} · "
                                    f"Acuerdo {esc(r.numero or 's. n.')}")
                        st.caption(f"{r.tema}{' > ' + r.subtema if r.subtema else ''} — {str(r.texto)[:400]}")
    if hist and st.button("Borrar conversación", icon=":material/delete_sweep:"):
        st.session_state.conversacion = []
        st.rerun()
    if restantes is not None:
        st.caption(f"Le quedan {max(restantes - (1 if pregunta else 0), 0)} preguntas en esta visita.")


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


def _conjuntos_publicos():
    """Tablas públicas listas para descargar."""
    actas_pub = actas_todas[actas_todas.estado == "publicada"].drop(
        columns=["huella", "subido_por", "revisado_por", "revisado_en", "estado"], errors="ignore")
    publico = pd.concat([df, TRAMITES]).drop(columns=["anio", "estado"], errors="ignore")
    cols = [c for c in ["id", "acta_id", "canton", "provincia", "fecha", "sesion", "numero", "titulo", "texto",
                        "tema", "subtema", "votacion", "firme", "manual"] if c in publico]
    publico = publico[cols].sort_values(["fecha", "canton"], ascending=[False, True])
    asis_pub = (ASIS[["acta_id", "canton", "fecha", "sesion", "nombre", "cargo", "nota", "estado", "sustituye_a"]]
                .sort_values(["canton", "fecha", "cargo"]) if not ASIS.empty else pd.DataFrame())
    resumen_ct = df.groupby(["provincia", "canton", "tema"]).size().reset_index(name="acuerdos")
    return publico, asis_pub, actas_pub.drop(columns=["creado"], errors="ignore"), resumen_ct, actas_pub


def _excel(hojas: dict) -> bytes:
    b = io.BytesIO()
    with pd.ExcelWriter(b, engine="openpyxl") as w:
        for nombre, d in hojas.items():
            if d is not None and len(d.columns):
                d.to_excel(w, sheet_name=nombre[:31], index=False)
    return b.getvalue()


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def seccion_datos_abiertos():
    if df.empty:
        st.info("Todavía no hay datos para descargar.")
        return
    publico, asis_pub, actas_csv, resumen_ct, actas_pub = _conjuntos_publicos()
    ultima = (pd.to_datetime(actas_pub.creado.max(), unit="s").strftime("%Y-%m-%d") if len(actas_pub) else "")

    # D · ¿Qué quiere hacer?
    titulo_ayuda("¿Qué quiere hacer?", "Escoja el camino según lo que necesita. No hace falta saber de formatos: "
                                      "si solo quiere ver los datos, use el Excel.")
    panel = st.session_state.get("datos_panel")
    k1, k2, k3 = st.columns(3)
    with k1, st.container(border=True, key="camino_excel", height="stretch"):
        st.markdown('<div class="camino"><span class="ic" style="background:#E1F2EF">📗</span><b>Ver los datos en Excel</b>'
                    '<p>Para cualquier persona. Un solo archivo con hojas de acuerdos, asistencia, actas y resumen.</p></div>',
                    unsafe_allow_html=True)
        st.download_button("Descargar Excel", _excel({"Acuerdos": publico, "Asistencia": asis_pub, "Actas": actas_csv,
                                                      "Resumen cantón y tema": resumen_ct}),
                           "datos_acuerdos_municipales.xlsx", XLSX, type="primary", width="stretch",
                           icon=":material/download:", on_click=evento, args=("descarga_datos", "Excel completo"),
                           key="dl_excel_todo")
    with k2, st.container(border=True, key="camino_analizar", height="stretch"):
        st.markdown('<div class="camino"><span class="ic" style="background:#E3EEF2">📊</span><b>Analizar o investigar</b>'
                    '<p>Para periodismo e investigación. Cada conjunto de datos por separado en CSV, con su diccionario.</p></div>',
                    unsafe_allow_html=True)
        if st.button("Ocultar archivos" if panel == "analizar" else "Ver archivos", width="stretch",
                     icon=":material/folder_open:", key="btn_analizar"):
            st.session_state["datos_panel"] = None if panel == "analizar" else "analizar"
            st.rerun()
    with k3, st.container(border=True, key="camino_json", height="stretch"):
        st.markdown('<div class="camino"><span class="ic" style="background:#FAEEDA">🔗</span><b>Programar o conectar</b>'
                    '<p>Para desarrolladores. Los datos en formato JSON, listos para otra herramienta o sistema.</p></div>',
                    unsafe_allow_html=True)
        if st.button("Ocultar JSON" if panel == "json" else "Ver JSON", width="stretch", icon=":material/data_object:",
                     key="btn_json"):
            st.session_state["datos_panel"] = None if panel == "json" else "json"
            st.rerun()

    if panel == "analizar":
        # A · Catálogo de conjuntos de datos
        with st.container(border=True, key="catalogo"):
            st.markdown("#### Archivos para análisis")
            catalogo = [
                ("📄", "#E3EEF2", "Acuerdos", "Cada acuerdo con cantón, sesión, fecha, título, texto, tema y votación.",
                 f"{len(publico):,} filas".replace(",", "."), publico, "acuerdos_municipales"),
                ("👥", "#E1F2EF", "Asistencia al concejo", "Quién estuvo en cada sesión, su cargo y si sustituyó a alguien.",
                 f"{len(asis_pub):,} filas".replace(",", "."), asis_pub, "asistencia_concejos"),
                ("🗂️", "#FAEEDA", "Actas procesadas", "Lista de actas publicadas con su cantón, sesión y fecha.",
                 f"{len(actas_csv)} filas", actas_csv, "actas_procesadas"),
                ("📊", "#FBE6DC", "Resumen cantón × tema", "Cantidad de acuerdos por cantón y tema, ya calculada.",
                 f"{len(resumen_ct)} filas", resumen_ct, "resumen_canton_tema"),
            ]
            cols = st.columns(2)
            for i, (ic, bg, nom, desc, filas, d, archivo) in enumerate(catalogo):
                with cols[i % 2], st.container(border=True):
                    st.markdown(f'<div class="conjunto"><span class="ic" style="background:{bg}">{ic}</span><div><b>{nom}</b>'
                                f'<span>{filas}</span></div></div><p class="conj-desc">{desc}</p>', unsafe_allow_html=True)
                    b1, b2 = st.columns(2)
                    b1.download_button("CSV", d.to_csv(index=False).encode("utf-8-sig") if len(d.columns) else b"",
                                       f"{archivo}.csv", "text/csv", width="stretch", icon=":material/download:",
                                       key=f"cat_csv_{archivo}", disabled=d.empty,
                                       on_click=evento, args=("descarga_datos", f"{nom} CSV"))
                    b2.download_button("Excel", _excel({nom: d}) if len(d.columns) else b"", f"{archivo}.xlsx", XLSX,
                                       width="stretch", icon=":material/table_view:", key=f"cat_xls_{archivo}",
                                       disabled=d.empty, on_click=evento, args=("descarga_datos", f"{nom} Excel"))
            st.download_button("Tesauro de temas · TXT", texto_tesauro().encode("utf-8"), "tesauro_civica.txt",
                               "text/plain", icon=":material/sell:", type="tertiary", key="cat_tesauro")
    elif panel == "json":
        with st.container(border=True, key="panel_json"):
            st.markdown("#### Datos en JSON")
            st.caption("Cada archivo es una lista de registros con los mismos campos del diccionario de datos.")
            j1, j2 = st.columns(2)
            j1.download_button("Acuerdos · JSON", publico.to_json(orient="records", force_ascii=False, indent=1),
                               "acuerdos_municipales.json", "application/json", width="stretch",
                               icon=":material/data_object:", key="json_acu", on_click=evento,
                               args=("descarga_datos", "JSON"))
            j2.download_button("Asistencia · JSON", asis_pub.to_json(orient="records", force_ascii=False, indent=1)
                               if len(asis_pub) else "[]", "asistencia_concejos.json", "application/json",
                               width="stretch", icon=":material/data_object:", key="json_asis")

    # F · Explorar aquí mismo y descargar lo que ve
    st.space("small")
    titulo_ayuda("Explore los acuerdos aquí mismo",
                 "Busque, filtre y ordene sin descargar nada. Toque el título de una columna para ordenarla. "
                 "Cuando encuentre lo que busca, descargue exactamente esa vista.")
    f1, f2, f3, f4 = st.columns([2, 1.2, 0.8, 1.3])
    q = f1.text_input("Buscar", placeholder="Ej.: camino, becas, patente", key="dx_q")
    cant = f2.selectbox("Cantón", ["Todos"] + sorted(df.canton.unique(), key=norm), key="dx_cant")
    anios = sorted([a for a in df.anio.unique() if str(a).isdigit()], reverse=True)
    anio = f3.selectbox("Año", ["Todos"] + anios, key="dx_anio")
    tema = f4.selectbox("Tema", ["Todos"] + sorted(df.tema.unique(), key=norm), key="dx_tema")
    V = publico.copy()
    if cant != "Todos":
        V = V[V.canton == cant]
    if anio != "Todos":
        V = V[V.fecha.str[:4] == anio]
    if tema != "Todos":
        V = V[V.tema == tema]
    if q.strip():
        nq = norm(q)
        V = V[(V.titulo.map(norm) + " " + V.texto.map(norm)).str.contains(re.escape(nq), na=False)]
    st.dataframe(V[["canton", "fecha", "sesion", "titulo", "tema", "votacion", "firme"]], hide_index=True,
                 width="stretch", height=380,
                 column_config={"canton": "Cantón", "fecha": st.column_config.TextColumn("Fecha", width="small"),
                                "sesion": "Sesión", "titulo": st.column_config.TextColumn("Acuerdo", width="large"),
                                "tema": "Tema", "votacion": "Votación",
                                "firme": st.column_config.CheckboxColumn("En firme", width="small")})
    v1, v2, v3 = st.columns([2, 1, 1], vertical_alignment="center")
    v1.markdown(f"**{len(V):,}** acuerdos encontrados".replace(",", "."))
    v2.download_button(f"Descargar estos {len(V)} · Excel", _excel({"Acuerdos": V}), "acuerdos_seleccion.xlsx", XLSX,
                       type="primary", width="stretch", icon=":material/download:", key="dx_xls", disabled=V.empty,
                       on_click=evento, args=("descarga_datos", "Vista Excel"))
    v3.download_button("CSV", V.to_csv(index=False).encode("utf-8-sig"), "acuerdos_seleccion.csv", "text/csv",
                       width="stretch", icon=":material/download:", key="dx_csv", disabled=V.empty)

    # Diccionario y licencia, plegados
    st.space("small")
    e1, e2 = st.columns(2)
    with e1.expander("Diccionario de datos", icon=":material/menu_book:"):
        st.dataframe(DICCIONARIO, hide_index=True, width="stretch")
    with e2.expander("Licencia y forma de citar", icon=":material/license:"):
        st.write(f"**Licencia:** {LICENCIA}. Puede usar, compartir y adaptar los datos indicando la fuente.")
        st.code(f"Cívica ({(ultima or '2026')[:4]}). Acuerdos municipales de Costa Rica [conjunto de datos]. "
                f"Disponible en {APP_URL}", language=None)
        st.caption("Los acuerdos se extraen y clasifican con inteligencia artificial a partir de las actas municipales. "
                   "Pueden contener errores: verifique con el acta original.")


def seccion_acerca():
    c1, c2 = st.columns([3, 2], gap="large")
    with c1:
        st.write("**Acuerdos municipales de Costa Rica** es una herramienta de **Cívica** para que cualquier persona "
                 "pueda conocer qué deciden los concejos municipales, sobre qué temas y dónde, sin tener que leer "
                 "cientos de páginas de actas.")
        st.markdown("#### ¿Cómo se construye?")
        for i, (c, t) in enumerate([
                (AZUL, "**Se reúnen las actas** de las sesiones de los concejos municipales."),
                (VERDE, "**La inteligencia artificial las lee** y encuentra cada acuerdo: su número, un resumen, "
                        "la votación y si quedó en firme."),
                (AMARILLO, "**Cada acuerdo se clasifica** con el tesauro de Cívica, una lista de temas y palabras clave."),
                (NARANJA, "**Una persona del equipo revisa y aprueba** cada acta antes de publicarla.")], 1):
            t_html = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
            st.markdown(f'<div class="paso"><div class="n" style="background:{c}">{i}</div><div>{t_html}</div></div>',
                        unsafe_allow_html=True)
        st.markdown("#### Limitaciones")
        st.write("La IA puede omitir un acuerdo o clasificarlo en un tema que no corresponde, sobre todo en actas "
                 "escaneadas o de mala calidad. Por eso cada acta pasa por revisión humana, y le recomendamos "
                 "verificar con el acta original cualquier dato que vaya a usar públicamente.")
    with c2:
        with st.container(border=True):
            st.markdown("#### En cifras")
            st.write(f"**{len(df):,}** acuerdos publicados".replace(",", "."))
            st.write(f"**{df.canton.nunique()}** cantones con información")
            st.write(f"**{len(terminos)}** subtemas en el tesauro")
        with st.container(border=True):
            st.markdown("#### Contacto")
            st.write("¿Encontró un error o quiere sumar las actas de su cantón? Escríbanos.")
            st.link_button("Visitar civicacr.com", "https://civicacr.com", icon=":material/open_in_new:")
    titulo_ayuda("El tesauro: ¿cómo se clasifican los acuerdos?",
                 "Toque un tema para ver sus subtemas, las palabras clave que usa la IA para reconocerlo y cuántos "
                 "acuerdos tiene.", nivel=3)
    st.write("Un tesauro es una lista ordenada de temas. Cada tema se divide en subtemas, y cada subtema tiene "
             "palabras clave que ayudan a la IA a reconocerlo. Así, un acuerdo sobre «bacheo» o «lastre» queda en "
             "*Infraestructura vial › Caminos y calles*. Los acuerdos que no encajan en ningún tema quedan como "
             "«Sin clasificar», y eso nos ayuda a mejorar el tesauro.")
    grupos_t = {}
    for t in terminos:
        grupos_t.setdefault(t.tema, []).append(t)
    conteo_t = df.tema.value_counts()
    conteo_s = df.groupby(["tema", "subtema"]).size()
    cols_t = st.columns(2, gap="medium")
    for k, (tema_t, subs) in enumerate(grupos_t.items()):
        with cols_t[k % 2]:
            with st.expander(f"{tema_t}  ·  {int(conteo_t.get(tema_t, 0))} acuerdos"):
                for t in subs:
                    n_s = int(conteo_s.get((tema_t, t.subtema), 0))
                    st.markdown(f"**{t.subtema or '(general)'}** · {n_s} acuerdos  \n"
                                f"<span style='color:{GRIS_TEXTO};font-size:14px'>Palabras clave: "
                                f"{esc(', '.join(t.sinonimos) or '—')}</span>", unsafe_allow_html=True)


def pagina_datos():
    barra_superior()
    cabecera("Datos", "Datos abiertos", "Use, descargue y comparta la información libremente.")
    seccion_datos_abiertos()


def pagina_ayuda():
    barra_superior()
    cabecera("Ayuda", "¿Cómo funciona?", "Todo lo que puede hacer en la plataforma, en cinco pasos.")
    c1, c2 = st.columns([3, 1], vertical_alignment="center")
    c1.markdown("Si es su primera vez, la guía paso a paso le muestra cada sección en un minuto.")
    c2.button("Ver la guía paso a paso", type="primary", icon=":material/play_circle:", on_click=abrir_guia,
              width="stretch", key="btn_guia_ayuda")
    cols = st.columns(len(PASOS_GUIA))
    for i, (col, (_, color, titulo_p, texto_p)) in enumerate(zip(cols, PASOS_GUIA), 1):
        col.markdown(f'<div class="paso-card"><div class="num" style="background:{color}">{i}</div>'
                     f'<b>{esc(titulo_p)}</b><span>{esc(texto_p)}</span></div>', unsafe_allow_html=True)
    st.space("medium")
    seccion_acerca()


# ---------- Administrar
def seccion_cargar():
    st.write("PDF (con texto o escaneados), Word (.docx) o .txt. Si deja el cantón en automático, "
             "la IA lo toma del encabezado del acta.")
    st.info("Las actas nuevas quedan **pendientes de aprobación**. Un Administrador las revisa en la pestaña "
            "**Revisión** antes de que el público las vea. El archivo original no se guarda: solo el texto de los "
            "acuerdos, así se ocupa muy poco espacio.", icon=":material/fact_check:")
    if ia.PROVIDER == "gemini":
        ia._al_dia()
        agot = len(ia.USO["agotados"])
        st.caption(f":material/bolt: IA de hoy: {ia.USO['consultas']} consultas"
                   + (f" · modelo en uso: {ia.USO['modelo']}" if ia.USO["modelo"] else "")
                   + (f" · {agot} modelo(s) ya sin cuota hoy; se pasa al siguiente automáticamente" if agot else "")
                   + ". Cada acta usa normalmente una sola consulta.")
    panel_cola()
    if not terminos:
        st.warning("Primero guarde su tesauro en la pestaña **Tesauro**.")
    canton_dado = st.selectbox("Cantón de estas actas", ["(detectar automáticamente)"] + CANTONES)
    permitidos = cola.anios_permitidos()
    with st.expander(f"Años que se cargan: {', '.join(map(str, permitidos))}", icon=":material/date_range:"):
        st.caption("Las actas de otros años se descartan: antes de leerlas, si el encabezado lo dice claramente, "
                   "o después de leerlas, según la fecha que encuentre la IA.")
        if puede("usuarios"):
            hoy_a = _time_mod.localtime().tm_year
            elegidos = st.multiselect("Años", list(range(2015, hoy_a + 2)), default=permitidos, key="anios_cargar_sel")
            if elegidos and sorted(elegidos) != permitidos and st.button("Guardar años", key="anios_guardar"):
                almacen.guardar_config("anios_cargar", json.dumps(sorted(elegidos)))
                almacen.registrar(quien(), "Cambió los años que se cargan", ", ".join(map(str, sorted(elegidos))))
                st.rerun()
        else:
            st.caption("Solo un Administrador puede cambiarlos.")
    modo = st.segmented_control("¿Cómo quiere cargar las actas?",
                                ["Subir archivos", "Pegar enlaces", "Desde la página de actas"],
                                default="Subir archivos", key="modo_carga") or "Subir archivos"
    archivos, enlaces = [], []
    if modo == "Subir archivos":
        # La clave cambia después de cada proceso: así los archivos subidos se descartan de la memoria
        archivos = st.file_uploader("Actas", type=["pdf", "docx", "doc", "txt"], accept_multiple_files=True,
                                    key=f"subida_{st.session_state.get('subida_n', 0)}")
    elif modo == "Desde la página de actas":
        enlaces = desde_pagina_de_actas("" if canton_dado.startswith("(") else canton_dado)
    else:
        texto_enl = st.text_area(
            "Enlaces a las actas publicadas", height=130, key=f"enlaces_{st.session_state.get('subida_n', 0)}",
            placeholder="Pegue un enlace por línea, por ejemplo:\nhttps://www.municipalidad.go.cr/actas/ordinaria-12-2026.pdf",
            help="Sirven enlaces directos a PDF, Word o texto, y enlaces de Google Drive o Dropbox compartidos "
                 "como «cualquier persona con el enlace». El archivo se descarga en el servidor, se lee y se "
                 "descarta: solo se guarda el enlace, para mostrar «Ver acta original».")
        crudos = [x.strip() for x in re.split(r"[\n\r]+", texto_enl or "") if x.strip()]
        enlaces = list(dict.fromkeys(x for x in crudos if re.match(r"https?://", x, re.I)))
        malos = [x for x in crudos if not re.match(r"https?://", x, re.I)]
        if malos:
            st.caption(f":material/warning: Se ignorarán {len(malos)} línea(s) que no son enlaces (deben empezar con "
                       "http:// o https://).")
        elif enlaces:
            st.caption(f"{plural(len(enlaces), 'enlace listo', 'enlaces listos')} para procesar.")
    publicar_ya = solo_asis = False
    if puede("usuarios"):
        publicar_ya = st.checkbox("Publicar de inmediato, sin pasar por revisión", value=False,
                                  help="Solo para Administradores. Úselo cuando ya revisó el acta por otro medio.")
        solo_asis = st.checkbox("Si un acta ya estaba cargada, agregarle solo la lista de asistencia", value=True,
                                help="Sirve para las actas que subió antes de que existiera la asistencia. "
                                     "Los acuerdos no se duplican. Revise el resultado en la pestaña «Corregir asistencia».")
    n_lote = len(archivos or []) + len(enlaces)
    if n_lote > 25:
        st.warning(f"Va a procesar {n_lote} actas de una vez. Para no saturar la memoria del servidor gratuito, "
                   "es más seguro hacerlo en tandas de unas 20: suba estas, espere a que el recuadro de avance "
                   "diga que terminó y luego suba las siguientes.", icon=":material/warning:")
    if st.button("Procesar actas", type="primary", disabled=not (archivos or enlaces) or not terminos,
                 icon=":material/auto_awesome:"):
        canton_f = "" if canton_dado.startswith("(") else canton_dado
        barra = st.progress(0.0, text="Guardando las actas en la cola…")

        def avance_g(i, n, nombre):
            barra.progress(min(i / n, 1.0) if n else 1.0,
                           text=f"Guardando en la cola {min(i + 1, n)} de {n}: {nombre}" if nombre else "Listo")
        archivos_b = []
        for f in archivos:
            archivos_b.append((f.name, f.getvalue()))
        cuenta = cola.guardar_al_subir(archivos_b, enlaces, canton_f, quien(), publicar_ya, solo_asis, avance_g)
        del archivos_b
        cola.despertar(terminos)
        st.session_state.pop("pag_encontrados", None)
        guardadas = cuenta["cola"] + cuenta["temporal"]
        st.session_state["aviso_carga"] = (
            f"**{guardadas} de {len(archivos) + len(enlaces)} actas quedaron guardadas en la cola.** Ya no se pierden "
            "aunque cierre la página o se acabe la cuota de la IA."
            + (f" {cuenta['repetidas']} ya estaban cargadas." if cuenta["repetidas"] else "")
            + (f" {cuenta['fuera']} eran de otros años y no se procesaron." if cuenta.get("fuera") else "")
            + (f" {cuenta['errores']} no se pudieron abrir (vea el detalle abajo)." if cuenta["errores"] else ""))
        st.session_state.subida_n = st.session_state.get("subida_n", 0) + 1
        st.session_state["carga_desde"] = _time_mod.time() - 5
        st.rerun()
    if st.session_state.get("aviso_carga"):
        st.success(st.session_state.pop("aviso_carga"), icon=":material/inventory:")
    avance_carga()
    lectura_del_equipo()


def lectura_del_equipo():
    """Lo que el servidor está leyendo y lo que cada persona del equipo subió y se leyó hoy."""
    activo = cola.trabajando()

    def dibujar():
        hoy0 = pd.Timestamp.now(tz="America/Costa_Rica").normalize().timestamp()
        try:
            b = almacen.bitacora_df(3000)
        except Exception:
            b = pd.DataFrame(columns=["momento", "usuario", "accion", "detalle"])
        b = b[b.momento >= hoy0]
        env = b[b.accion == "Envió actas a procesar"]
        env = env.assign(n=env.detalle.str.extract(r"(\d+)")[0].fillna(0).astype(int))
        leidas = b[b.accion == "Cargó acta"].groupby("usuario").size()
        errores = b[b.accion == "Error al leer acta"].groupby("usuario").size()
        repetidas = b[b.accion.isin(["Intentó cargar un acta repetida", "Agregó asistencia a un acta",
                                     "Descartó acta por año"])] \
            .groupby("usuario").size()
        enviadas = env.groupby("usuario").n.sum()
        try:
            en_cola = cola_df_seguro()
        except Exception:
            en_cola = pd.DataFrame()
        try:
            temps = almacen.temporales_df()
        except Exception:
            temps = pd.DataFrame()
        trabajando = cola.trabajando()
        if not trabajando and env.empty and en_cola.empty:
            return
        with st.container(border=True, key="lectura_equipo"):
            st.markdown("##### :material/groups: Lectura de actas del equipo · hoy")
            if trabajando:
                try:
                    n_temp = len(almacen.temporales_df())
                except Exception:
                    n_temp = 0
                st.markdown(f":green[●] **El servidor está trabajando:** {esc(cola.ahora_texto())}"
                            + (f" · {len(en_cola)} en la cola de lectura" if len(en_cola) else "")
                            + (f" · {n_temp} escaneos o enlaces esperando su texto" if n_temp else "")
                            + f" · lee hasta {cola.LECTORES} actas a la vez.")
            elif len(en_cola):
                st.markdown(f":orange[●] **{len(en_cola)} acta(s) esperan en la cola de lectura** (por falta de cuota de "
                            "la IA o por errores). Se leerán solas; también puede usar «Procesar cola ahora».")
            else:
                st.markdown(":gray[●] El servidor no está leyendo actas en este momento.")
            filas = ""
            for u in sorted(set(enviadas.index) | set(leidas.index) | set(errores.index), key=str.lower):
                n_e, n_l = int(enviadas.get(u, 0)), int(leidas.get(u, 0))
                n_x, n_r = int(errores.get(u, 0)), int(repetidas.get(u, 0))
                lote = cola.avance_lote(u)
                curso = (f"{lote['faltan']} por leer" if lote and lote.get("activo") and lote["faltan"] else "")
                sin_rastro = max(n_e - n_l - n_x - n_r - (lote["faltan"] if lote and lote.get("activo") else 0)
                                 - int((en_cola.subido_por == u).sum() if len(en_cola) else 0)
                                 - int((temps.subido_por == u).sum() if len(temps) else 0), 0)
                alerta = (f'<span class="le-a">⚠ {sin_rastro} sin terminar</span>' if sin_rastro and not trabajando
                          else "")
                filas += (f"<tr><td><b>{esc(nombre_usuario(u))}</b></td><td>{n_e}</td><td>{n_l}</td>"
                          f"<td>{n_r or '—'}</td><td>{n_x or '—'}</td><td>{curso or ('' if alerta else '—')}{alerta}</td></tr>")
            if filas:
                st.markdown(f'<div class="mc le"><table><tr><th>Persona</th><th>Subidas</th><th>Leídas</th>'
                            f'<th>Repetidas u otro año</th><th>Con error</th><th>Estado</th></tr>{filas}</table></div>',
                            unsafe_allow_html=True)
            if "sin terminar" in filas:
                st.caption("«Sin terminar» son actas que se subieron pero no se leyeron ni quedaron en la cola: "
                           "probablemente la aplicación se reinició mientras las procesaba. Hay que volver a "
                           "subirlas (las que ya se leyeron se detectan como repetidas y no se duplican).")
    st.fragment(dibujar, run_every=8 if activo else None)()


def cola_df_seguro() -> pd.DataFrame:
    d = almacen.cola_df()
    return d[d.intentos < 3] if len(d) else d


def nombre_usuario(u: str) -> str:
    try:
        U = USUARIOS_CACHE if "USUARIOS_CACHE" in globals() else almacen.usuarios_df()
        n = U[U.usuario == u].nombre
        return (n.iloc[0] or u) if len(n) else u
    except Exception:
        return u


def _leer_fuentes() -> dict:
    try:
        return json.loads(almacen.leer_config("fuentes_actas") or "{}")
    except (ValueError, TypeError):
        return {}


def desde_pagina_de_actas(canton: str) -> list:
    """Busca los PDF publicados en la página de actas de una municipalidad y deja escoger cuáles cargar."""
    fuentes = _leer_fuentes()
    st.caption("Pegue la dirección de la página donde la municipalidad publica sus actas. La plataforma encuentra los "
               "PDF y Word que hay en ella y usted escoge cuáles cargar."
               + (" Si escoge el cantón arriba, la página se recuerda para la próxima vez." if not canton else ""))
    k_url = f"pag_url_{canton or 'x'}"
    if k_url not in st.session_state:
        st.session_state[k_url] = fuentes.get(canton, "")
    c1, c2 = st.columns([4, 1.4], vertical_alignment="bottom")
    url_p = c1.text_input("Página de actas", key=k_url, placeholder="https://www.municipalidad.go.cr/actas")
    if c2.button("Buscar actas", icon=":material/travel_explore:", width="stretch",
                 disabled=not re.match(r"https?://", url_p or "", re.I)):
        with st.spinner("Revisando la página…"):
            try:
                encontrados = cola.buscar_actas_en_pagina(url_p.strip())
                st.session_state["pag_encontrados"] = {"url": url_p.strip(), "lista": encontrados}
                if canton and encontrados and fuentes.get(canton) != url_p.strip():
                    fuentes[canton] = url_p.strip()
                    almacen.guardar_config("fuentes_actas", json.dumps(fuentes, ensure_ascii=False))
                    almacen.registrar(quien(), "Guardó la página de actas de un cantón", f"{canton} · {url_p.strip()}")
            except ValueError as e:
                st.session_state.pop("pag_encontrados", None)
                st.error(str(e))
    res = st.session_state.get("pag_encontrados")
    if not res or res["url"] != (url_p or "").strip():
        if fuentes:
            with st.expander(f"Páginas de actas guardadas ({len(fuentes)})", icon=":material/bookmark:"):
                st.markdown("\n".join(f"- **{esc(c)}**: {esc(u)}" for c, u in sorted(fuentes.items())))
        return []
    lista = res["lista"]
    if not lista:
        st.warning("No se encontraron enlaces a PDF ni Word en esa página. Puede que las actas estén detrás de un "
                   "buscador, en otra página interna o dentro de Facebook. Pruebe con la página que muestra la lista "
                   "de actas, o use «Pegar enlaces».", icon=":material/search_off:")
        return []
    permitidos = cola.anios_permitidos()
    nuevas = [x for x in lista if not x["ya_cargada"]]
    hay_marcas = any(x["parece_acta"] for x in nuevas)
    otros_anios = [x for x in nuevas if x.get("anio") and x["anio"] not in permitidos]
    st.markdown(f"Se encontraron **{len(lista)}** documentos: **{len(nuevas)}** nuevos y "
                f"**{len(lista) - len(nuevas)}** ya cargados o en proceso.")
    t1, t2 = st.columns(2)
    solo_nuevas = t1.toggle("Mostrar solo los nuevos", value=True, key="pag_solo_nuevas")
    solo_anios = t2.toggle(f"Solo de {', '.join(map(str, permitidos))}", value=True, key="pag_solo_anios",
                           help=f"Hay {len(otros_anios)} documento(s) nuevos de otros años." if otros_anios else None)
    vista = [x for x in lista if not (solo_nuevas and x["ya_cargada"])
             and not (solo_anios and x.get("anio") and x["anio"] not in permitidos)]
    if not vista:
        st.success("Todas las actas de esta página ya están cargadas.", icon=":material/task_alt:")
        return []
    tabla = pd.DataFrame([{"Cargar": (not x["ya_cargada"]) and (x["parece_acta"] or not hay_marcas)
                                     and (not x.get("anio") or x["anio"] in permitidos),
                           "Documento": x["nombre"], "Año": str(x["anio"]) if x.get("anio") else "¿?",
                           "Tipo": x.get("tipo", ""),
                           "Estado": "Ya cargada" if x["ya_cargada"] else "Nueva", "Enlace": x["url"]} for x in vista])
    st.caption("Desmarque lo que no sea un acta (agendas, informes, mociones). Vienen marcados los que parecen actas. "
               "Los de tipo «Enlace» se abren al procesar: si llevan a la página del acta, se descarga el archivo "
               "que hay en ella. «¿?» = el nombre no dice el año: se revisa al leer el acta y, si es de otro año, "
               "no se guarda.")
    editado = st.data_editor(tabla, hide_index=True, width="stretch", height=min(36 * len(tabla) + 40, 420),
                             key=f"pag_tabla_{hash(res['url']) % 10**8}_{solo_nuevas}",
                             disabled=["Documento", "Año", "Tipo", "Estado", "Enlace"],
                             column_config={"Cargar": st.column_config.CheckboxColumn(width="small"),
                                            "Enlace": st.column_config.LinkColumn(width="medium")})
    marcados = [(u, d) for u, d, m, e in zip(editado.Enlace, editado.Documento, editado.Cargar, editado.Estado)
                if m and e == "Nueva"]
    st.caption(f"{plural(len(marcados), 'documento marcado', 'documentos marcados')} para procesar.")
    return marcados


def avance_carga():
    """Avance de las actas que se procesan en el servidor. Se actualiza solo mientras hay trabajo."""
    activo = cola.trabajando()
    desde = st.session_state.get("carga_desde", _time_mod.time() - 6 * 3600)

    def dibujar():
        yo = quien()
        trabajando_ahora = cola.trabajando()
        if activo and not trabajando_ahora:  # terminó: una recarga completa detiene la actualización automática
            st.rerun(scope="app")
        lote = cola.avance_lote(yo)
        if not lote or lote["inicio"] < desde - 10:
            return
        if not trabajando_ahora and lote["faltan"] == 0 and lote["total"] == 0:
            return
        with st.container(border=True, key="avance_carga"):
            hechas = lote["total"] - lote["faltan"]
            partes = [f"✅ **{lote['leidas']}** leídas"]
            if lote["avisos"]:
                partes.append(f"⚠️ **{lote['avisos']}** repetidas o sin asistencia")
            if lote["en_cola"]:
                partes.append(f"⏳ **{lote['en_cola']}** quedaron en la cola de lectura")
            if lote["errores"]:
                partes.append(f"❌ **{lote['errores']}** con error")
            if lote["faltan"]:
                partes.append(f"**{lote['faltan']}** por leer")
            titulo = (f"Subió **{lote['total']}** {'acta' if lote['total'] == 1 else 'actas'}" if trabajando_ahora
                      or lote["faltan"] else f"Terminó el proceso de sus **{lote['total']}** actas")
            st.markdown(f"{':material/sync:' if trabajando_ahora else ':material/task_alt:'} {titulo}")
            st.progress(hechas / lote["total"] if lote["total"] else 1.0, text=" · ".join(partes))
            if trabajando_ahora:
                ahora_txt = cola.ahora_texto().capitalize()
                st.caption(f"{esc(ahora_txt)}. Puede cerrar esta página, cambiar de pestaña o apagar la pantalla: el "
                           "trabajo sigue en el servidor.")
            elif lote["faltan"]:
                st.caption("El proceso se detuvo antes de terminar (por ejemplo, porque la aplicación se reinició). "
                           "Las actas que no aparecen abajo hay que volver a subirlas.")
            iconos = {"ok": "✅", "error": "❌", "aviso": "⚠️", "cola": "⏳", "reintento": "🔁"}
            if lote["detalle"]:
                with st.expander("Ver el resultado de cada acta", expanded=not trabajando_ahora):
                    for r in lote["detalle"]:
                        st.markdown(f"{iconos.get(r['tipo'], '•')} **{esc(r['archivo'])}** · {esc(r['mensaje'])}")
                    pendientes = [n for n in dict.fromkeys(cola.ESTADO["lotes"].get(yo, {}).get("nombres", []))
                                  if n not in {r["archivo"] for r in lote["detalle"]}]
                    for n in pendientes:
                        st.markdown(f"◻️ **{esc(n)}** · por leer")
            if not trabajando_ahora:
                if st.button("Ocultar", key="ocultar_res", type="tertiary"):
                    st.session_state["carga_desde"] = _time_mod.time()
                    st.rerun()
    st.fragment(dibujar, run_every=4 if activo else None)()


def panel_cola():
    """Aviso de las actas que esperan en la cola de lectura, con el botón para procesarlas."""
    try:
        enc = almacen.cola_df()
    except Exception:
        return
    if enc.empty or cola.trabajando():
        return
    with st.expander(f":material/schedule: {len(enc)} acta(s) en la cola de lectura", expanded=False):
        st.caption("Son actas que llegaron cuando ya no quedaba cuota gratuita de la IA. Se guardó solo su texto "
                   "(no el archivo). Se leen solas cuando se renueva la cuota; también puede intentarlo ahora.")
        vista = enc.assign(subida=pd.to_datetime(enc.creado, unit="s", utc=True).dt.tz_convert("America/Costa_Rica")
                            .dt.strftime("%Y-%m-%d %H:%M"))
        st.dataframe(vista[["archivo", "canton_dado", "subido_por", "subida", "intentos", "error"]].rename(columns={
            "archivo": "Acta", "canton_dado": "Cantón indicado", "subido_por": "Subida por", "subida": "Fecha",
            "intentos": "Intentos", "error": "Último error"}), hide_index=True, width="stretch")
        c1, c2 = st.columns(2)
        if c1.button("Procesar cola ahora", icon=":material/play_arrow:", disabled=cola.trabajando(),
                     key="cola_ahora"):
            if cola.iniciar(terminos, forzar=True):
                st.toast("Empezó la lectura de la cola en segundo plano.")
            st.rerun()
        if puede("usuarios"):
            quitar = c2.selectbox("Quitar de la cola", ["—"] + list(enc.archivo), key="cola_quitar")
            if quitar != "—" and c2.button("Quitar", key="cola_quitar_b", icon=":material/delete:"):
                almacen.quitar_de_cola(enc[enc.archivo == quitar].id.iloc[0])
                almacen.registrar(quien(), "Quitó un acta de la cola", quitar)
                st.rerun()


def seccion_actas():
    actas = almacen.actas_df()
    if actas.empty:
        st.info("Todavía no hay actas cargadas.")
        return
    n_pub = int((actas.estado.fillna("publicada") == "publicada").sum())
    n_pen = len(actas) - n_pub
    st.html(f"""<div class="actas-res">
      <span class="ar-chip"><b>{len(actas)}</b> actas</span>
      <span class="ar-chip ar-pub"><i></i><b>{n_pub}</b> publicadas</span>
      <span class="ar-chip ar-pen"><i></i><b>{n_pen}</b> pendientes</span></div>
      <style>.actas-res{{display:flex;gap:.5rem;flex-wrap:wrap;margin:.1rem 0 .4rem}}
      .ar-chip{{font:400 .85rem Figtree,sans-serif;color:#0B3954;background:#F3F3F3;border-radius:999px;
        padding:.2rem .7rem;display:inline-flex;align-items:center;gap:.35rem}}
      .ar-chip i{{width:.55rem;height:.55rem;border-radius:50%;display:inline-block}}
      .ar-pub i{{background:#4A9C93}} .ar-pen i{{background:#F3B14C}}</style>""")
    c1, c2, c3 = st.columns([2, 1.3, 1.2], vertical_alignment="bottom")
    q = c1.text_input("Buscar", placeholder="Buscar por cantón, archivo o sesión…", key="actas_q",
                      label_visibility="collapsed")
    cant = c2.selectbox("Cantón", ["Todos los cantones"] + sorted(actas.canton.dropna().unique()), key="actas_cant",
                        label_visibility="collapsed")
    est = c3.segmented_control("Estado", ["Todas", "Publicadas", "Pendientes"], default="Todas", key="actas_est",
                               label_visibility="collapsed") or "Todas"
    v = actas.copy()
    v["estado"] = v.estado.fillna("publicada")
    if q:
        nq = norm(q)
        v = v[v.apply(lambda r: nq in norm(f"{r.archivo} {r.canton} {r.sesion}"), axis=1)]
    if cant != "Todos los cantones":
        v = v[v.canton == cant]
    if est != "Todas":
        v = v[v.estado == ("publicada" if est == "Publicadas" else "borrador")]
    v = v.sort_values("creado", ascending=False).reset_index(drop=True)
    tabla = pd.DataFrame({
        "Estado": v.estado.map({"publicada": "🟢 Publicada"}).fillna("🟡 Pendiente"),
        "Cantón": v.canton, "Sesión": v.sesion.fillna("").replace("", "s. n."),
        "Fecha": v.fecha.fillna("").replace("", "s. f."), "Acuerdos": v.n_acuerdos,
        "Subida": pd.to_datetime(v.creado, unit="s", utc=True).dt.tz_convert("America/Costa_Rica").dt.strftime("%d/%m/%Y"),
        "Por": v.subido_por.fillna(""), "Archivo": v.archivo})
    sel = st.dataframe(tabla, hide_index=True, width="stretch", height=min(35 * len(tabla) + 38, 318),
                       on_select="rerun", selection_mode="single-row", key="actas_tabla",
                       column_config={"Acuerdos": st.column_config.NumberColumn(width="small"),
                                      "Estado": st.column_config.TextColumn(width="small"),
                                      "Archivo": st.column_config.TextColumn(width="large")})
    filas = sel.selection.rows if sel and sel.selection else []
    if not filas:
        st.caption(f"Mostrando {len(tabla)} de {len(actas)} actas. Toque una fila para ver opciones.")
        return
    a = v.iloc[filas[0]]
    b1, b2 = st.columns([4, 1.2], vertical_alignment="center")
    b1.markdown(f"**{a.archivo}** · {a.canton} · {a.n_acuerdos} acuerdos")
    with b2.popover("Borrar acta", icon=":material/delete:", width="stretch"):
        st.write(f"¿Borrar **{a.archivo}** y sus {a.n_acuerdos} acuerdos? No se puede deshacer.")
        if st.button("Sí, borrar", type="primary", key=f"del_{a.id}"):
            almacen.borrar_acta(a.id)
            almacen.registrar(quien(), "Borró acta", f"{a.archivo} · {a.canton}")
            st.rerun()


def aplicar_tesauro(viejo: list, nuevo: list, palabras_nuevas_a_todos: bool = True):
    """Actualiza los acuerdos guardados cuando cambia el tesauro, sin usar IA. Nunca toca las correcciones a mano.
    Devuelve la lista de cambios [(id, titulo, antes, despues, motivo)]."""
    if df_todos.empty or not nuevo:
        return []
    validos = {(t.tema, t.subtema) for t in nuevo} | {(t.tema, "") for t in nuevo}
    nuevas = tz.frases_nuevas(viejo, nuevo) if palabras_nuevas_a_todos else {}
    cambios = []
    for r in df_todos.itertuples():
        if getattr(r, "manual", 0):
            continue
        texto = f"{r.titulo} {r.texto}"
        actual = (r.tema, r.subtema or "")
        nuevo_t, motivo = None, ""
        if r.tema == tz.SIN_CLASIFICAR:
            t, sub, p = tz.clasificar_por_palabras(nuevo, texto)
            if p:
                nuevo_t, motivo = (t, sub), "Estaba sin clasificar"
        elif actual not in validos:
            t, sub = tz.validar(nuevo, r.tema, r.subtema or "")
            if t == tz.SIN_CLASIFICAR:
                t, sub, _ = tz.clasificar_por_palabras(nuevo, texto)
            nuevo_t, motivo = (t, sub), "Su tema cambió o se eliminó del tesauro"
        elif nuevas:
            t, sub, p = tz.clasificar_por_palabras(nuevo, texto, solo_frases=nuevas)
            if p and (t, sub) != actual:
                nuevo_t, motivo = (t, sub), "Coincide con palabras clave nuevas"
        if nuevo_t and nuevo_t != actual:
            cambios.append((r.id, r.titulo, f"{actual[0]}{' > ' + actual[1] if actual[1] else ''}",
                            f"{nuevo_t[0]}{' > ' + nuevo_t[1] if nuevo_t[1] else ''}", motivo, nuevo_t))
    return cambios


def _leer_descartadas() -> set:
    try:
        return set(json.loads(almacen.leer_config("sugerencias_descartadas") or "[]"))
    except (ValueError, TypeError):
        return set()


def sugerencias_tesauro():
    """Palabras clave que la plataforma aprende de las correcciones a mano del equipo."""
    if df_todos.empty or "manual" not in df_todos or not df_todos.manual.any():
        return
    desc = _leer_descartadas()
    filas = zip(df_todos.titulo, df_todos.tema, df_todos.subtema, df_todos.manual)
    sug = tz.sugerir_sinonimos(terminos, filas, desc)
    if not sug:
        return
    with st.container(border=True, key="sug_tesauro"):
        st.markdown(f"#### :material/lightbulb: Sugerencias aprendidas de sus correcciones · {len(sug)}")
        st.caption("Palabras que aparecen en varios acuerdos que su equipo corrigió a mano hacia un mismo subtema. "
                   "Al agregarlas, la IA y la clasificación automática las tendrán en cuenta.")
        for k, (w, tema, sub, n, ej) in enumerate(sug):
            with st.container(key=f"sugfila_{k}", horizontal=True, vertical_alignment="center"):
                st.markdown(f"**«{esc(w)}»** → {esc(tema)} › {esc(sub)}  \n"
                            f"<span style='color:{GRIS_TEXTO};font-size:13px'>En {n} acuerdos corregidos, como: "
                            f"{esc(ej[0][:90])}</span>", unsafe_allow_html=True)
                if st.button("Agregar", key=f"sug_si_{k}", icon=":material/add:", type="primary"):
                    viejo = terminos
                    texto_n = tz.agregar_sinonimo(texto_tesauro(), tema, sub, w)
                    nuevo = tz.parsear(texto_n)
                    cambios = aplicar_tesauro(viejo, nuevo, True)
                    almacen.guardar_config("tesauro", texto_n)
                    if cambios:
                        almacen.reclasificar([(i, t[0], t[1]) for i, _, _, _, _, t in cambios])
                    almacen.registrar(quien(), "Agregó palabra sugerida al tesauro",
                                      f"«{w}» → {tema} › {sub} · {len(cambios)} acuerdos actualizados")
                    st.session_state["tesauro_v"] = st.session_state.get("tesauro_v", 0) + 1
                    st.toast(f"Se agregó «{w}» a {sub}." + (f" {len(cambios)} acuerdos se actualizaron." if cambios
                                                            else ""), icon=":material/task_alt:")
                    st.rerun()
                if st.button("Descartar", key=f"sug_no_{k}", type="tertiary"):
                    desc.add(f"{w}|{tema}|{sub}")
                    almacen.guardar_config("sugerencias_descartadas", json.dumps(sorted(desc), ensure_ascii=False))
                    st.rerun()


def panel_aprendizaje():
    """Lo que la IA aprendió del equipo y si los errores van bajando."""
    try:
        nuevas = aprender.auto_tesauro()
    except Exception:
        nuevas = []
    if nuevas:
        st.session_state["tesauro_v"] = st.session_state.get("tesauro_v", 0) + 1
        st.toast("La IA aprendió palabras nuevas: " + ", ".join(f"«{w}»" for w, _, _, _ in nuevas),
                 icon=":material/school:")
    try:
        corr = almacen.correcciones_df()
    except Exception:
        corr = pd.DataFrame()
    lista_reglas = aprender.reglas(terminos, corr) if not corr.empty else []
    agregadas = aprender.palabras_agregadas()
    try:
        n_ej = len(almacen.pool_ejemplos())
    except Exception:
        n_ej = 0
    pub = cola.config_publicacion()
    meses = aprender.errores_por_mes(corr)
    with st.container(border=True, key="aprendizaje"):
        st.markdown("#### :material/school: Lo que la IA aprendió")
        st.caption("La IA aprende sola del trabajo del equipo: usa como ejemplo las correcciones más parecidas a cada "
                   f"acta, convierte en regla los errores que se corrigen {aprender.MIN_REGLA} veces o más, y agrega al "
                   f"tesauro las palabras que aparecen en {aprender.MIN_PALABRA} o más correcciones hacia el mismo "
                   "subtema.")
        k = st.columns(4)
        cifras = [(f"{n_ej:,}".replace(",", " "), "ejemplos del equipo"), (len(lista_reglas), "reglas aprendidas"),
                  (len(agregadas), "palabras agregadas solas"),
                  (f"{pub['ok']} de {pub['ok'] + pub['error']}" if pub["ok"] + pub["error"] else "—",
                   "muestras de control correctas")]
        for col, (v, t) in zip(k, cifras):
            col.markdown(f"<div style='font-size:26px;font-weight:800;color:{AZUL}'>{v}</div>"
                         f"<div style='color:{GRIS_TEXTO};font-size:13px'>{t}</div>", unsafe_allow_html=True)
        if len(meses):
            st.markdown("<div style='margin-top:14px'><b>De cada 100 acuerdos que el equipo revisa, ¿cuántos tuvo "
                        "que corregir?</b></div>", unsafe_allow_html=True)
            filas = []
            for m in meses.tail(12).itertuples():
                anio, mes = m.mes.split("-")
                ancho = max(2, m.por_100)
                filas.append(f"<div style='display:flex;align-items:center;gap:10px;margin:3px 0'>"
                             f"<span style='width:70px;font-size:13px;color:{GRIS_TEXTO}'>"
                             f"{MESES_LARGOS[int(mes) - 1][:3]} {anio}</span>"
                             f"<div style='flex:1;background:{AIRE};border-radius:6px;height:16px'>"
                             f"<div style='width:{ancho}%;background:{NARANJA if m.por_100 > 20 else VERDE};"
                             f"height:16px;border-radius:6px'></div></div>"
                             f"<span style='width:150px;font-size:13px'><b>{m.por_100}</b> "
                             f"<span style='color:{GRIS_TEXTO}'>({int(m.corregidos)} de {int(m.revisados)})</span>"
                             f"</span></div>")
            st.markdown("".join(filas), unsafe_allow_html=True)
            if len(meses) >= 2:
                antes, ahora = int(meses.por_100.iloc[-2]), int(meses.por_100.iloc[-1])
                st.caption("▼ Va bajando: la IA se equivoca menos que el mes anterior." if ahora < antes else
                           "▲ Subió respecto al mes anterior: revise las reglas y el tesauro." if ahora > antes else
                           "= Igual que el mes anterior.")
        else:
            st.caption("Se empieza a medir desde ahora: cada acuerdo que el equipo confirma o corrige cuenta.")
        if lista_reglas:
            with st.expander(f"Reglas aprendidas ({len(lista_reglas)})", icon=":material/rule:"):
                for x in lista_reglas:
                    sobre = ", ".join(f"«{w}»" for w in x["palabras"]) or "acuerdos como «" + x["ejemplos"][0][:70] + "»"
                    st.markdown(f"- **{esc(sobre)}** → {esc(x['a'].replace(' > ', ' › '))}, no "
                                f"{esc(x['de'].replace(' > ', ' › '))} <span style='color:{GRIS_TEXTO}'>· corregido "
                                f"{x['veces']} veces</span>", unsafe_allow_html=True)
        if agregadas:
            with st.expander(f"Palabras que se agregaron solas al tesauro ({len(agregadas)})",
                             icon=":material/auto_awesome:"):
                st.caption("Si alguna no le parece, quítela: no se volverá a agregar.")
                for j, x in enumerate(reversed(agregadas[-40:])):
                    with st.container(key=f"apfila_{j}", horizontal=True, vertical_alignment="center"):
                        st.markdown(f"**«{esc(x['palabra'])}»** → {esc(x['tema'])} › {esc(x['subtema'])}  \n"
                                    f"<span style='color:{GRIS_TEXTO};font-size:13px'>{x['fecha']} · en {x['veces']} "
                                    f"acuerdos corregidos, como: {esc(x.get('ejemplo', ''))}</span>",
                                    unsafe_allow_html=True)
                        if puede("usuarios") and st.button("Quitar", key=f"ap_q_{j}", type="tertiary",
                                                           icon=":material/close:"):
                            aprender.quitar_palabra(x["palabra"], x["tema"], x["subtema"], quien())
                            st.session_state["tesauro_v"] = st.session_state.get("tesauro_v", 0) + 1
                            st.rerun()


def seccion_tesauro():
    st.write("Una línea por subtema: `Tema > Subtema | sinónimo; sinónimo`. También puede pegar tres columnas "
             "de Excel (tema, subtema, sinónimos). Lo que no encaje queda como **Sin clasificar**: "
             "eso le indica qué términos faltan.")
    st.caption(f"Además existe siempre el tema **{tz.TRAMITE}** (aprobación de actas y orden del día). No hace falta "
               "escribirlo: esos acuerdos se reconocen solos, no se muestran al público y no cuentan en los análisis. "
               "Si un acuerdo quedó ahí por error, corríjalo en «Acuerdos publicados».")
    panel_aprendizaje()
    sugerencias_tesauro()
    c1, c2 = st.columns(2, gap="large")
    with c1:
        texto = st.text_area("Tesauro", texto_tesauro(), height=440, label_visibility="collapsed",
                             key=f"tesauro_txt_{st.session_state.get('tesauro_v', 0)}")
        a_todos = st.checkbox("Aplicar las palabras clave nuevas también a acuerdos que ya tienen tema", value=True,
                              help="Si agrega, por ejemplo, «recolección de desechos» a Residuos sólidos, los acuerdos "
                                   "que mencionan esas palabras pasan a ese subtema. Los que usted corrigió a mano "
                                   "nunca se tocan.")
        if st.button("Guardar tesauro y actualizar acuerdos", type="primary", icon=":material/save:"):
            nuevo = tz.parsear(texto)
            cambios = aplicar_tesauro(terminos, nuevo, a_todos)
            almacen.guardar_config("tesauro", texto)
            if cambios:
                almacen.reclasificar([(i, t[0], t[1]) for i, _, _, _, _, t in cambios])
            almacen.registrar(quien(), "Guardó el tesauro",
                              f"{len(nuevo)} subtemas · {len(cambios)} acuerdos actualizados")
            st.session_state["tesauro_cambios"] = [c[:5] for c in cambios]
            st.session_state["tesauro_aviso"] = len(cambios)
            st.rerun()
        if "tesauro_cambios" in st.session_state:
            cambios = st.session_state["tesauro_cambios"]
            if cambios:
                st.success(f"Tesauro guardado. Se actualizaron **{len(cambios)} acuerdos** automáticamente.",
                           icon=":material/task_alt:")
                with st.expander("Ver qué acuerdos cambiaron"):
                    st.dataframe(pd.DataFrame([c[1:] for c in cambios],
                                              columns=["Acuerdo", "Antes", "Ahora", "Motivo"]),
                                 hide_index=True, width="stretch")
            else:
                st.success("Tesauro guardado. Ningún acuerdo necesitó cambios.", icon=":material/task_alt:")
        st.caption("Al guardar, la plataforma actualiza sola los acuerdos usando las palabras clave, sin gastar IA: "
                   "clasifica los «Sin clasificar», reubica los de temas que cambió o eliminó y aplica las palabras "
                   "nuevas. Para una revisión más fina con IA, use la pestaña «Reclasificar».")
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
    st.write("Al guardar el tesauro, los acuerdos se actualizan solos con las palabras clave. Aquí puede, además, "
             "pedirle a la **IA** una revisión más fina con el tesauro guardado, usando el título y el texto que ya "
             "están en la base de datos (no vuelve a leer los PDF). Esto sí gasta consultas de la IA.")
    if df_todos.empty:
        st.info("Todavía no hay acuerdos guardados.")
        return
    if not terminos:
        st.warning("Guarde primero un tesauro.")
        return
    c1, c2 = st.columns(2, gap="large")
    alcance = c1.radio("¿Qué acuerdos quiere reclasificar?",
                       ["Solo los «Sin clasificar»", "Los de un tema específico", "Todos"])
    if alcance == "Los de un tema específico":
        tema_sel = c1.selectbox("Tema", sorted(df_todos.tema.unique(), key=norm))
        sel = df_todos[df_todos.tema == tema_sel]
    elif alcance == "Todos":
        sel = df_todos
    else:
        sel = df_todos[df_todos.tema == tz.SIN_CLASIFICAR]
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


def _rev_elegir(acta_id: str):
    st.session_state["rev_sel"] = acta_id


def estado_confianza():
    """La seguridad de los acuerdos viejos se calcula sola en segundo plano; aquí solo se informa."""
    try:
        falta = cola.confianza_pendiente(terminos)
    except Exception:
        return
    if falta.empty:
        return

    def dibujar():
        trab = cola.trabajando()
        info = cola.ESTADO.get("confianza")
        n = len(cola.confianza_pendiente(terminos))
        if not n:
            st.rerun()
        with st.container(border=True, key="conf_previa"):
            c1, c2 = st.columns([3, 1.3], vertical_alignment="center")
            if info:
                txt = (f"**La app está calculando la seguridad de la IA**: faltan {n:,} acuerdos.".replace(",", " ")
                       + f"  \n<span style='color:{GRIS_TEXTO};font-size:13px'>Va de 500 en 500 y lo ya calculado "
                       "queda guardado. Las actas que queden seguras se publican solas.</span>")
            elif trab:
                txt = (f"**{n:,} acuerdos esperan su seguridad.**".replace(",", " ")
                       + f"  \n<span style='color:{GRIS_TEXTO};font-size:13px'>Primero se terminan de leer las "
                       "actas nuevas; después la app sigue con esto sola.</span>")
            elif ia.cuota_agotada_hoy():
                txt = (f"**{n:,} acuerdos esperan su seguridad.**".replace(",", " ")
                       + f"  \n<span style='color:{GRIS_TEXTO};font-size:13px'>Se acabó la IA gratuita de hoy: "
                       "la app sigue sola cuando se renueve.</span>")
            else:
                txt = (f"**{n:,} acuerdos esperan su seguridad.**".replace(",", " ")
                       + f"  \n<span style='color:{GRIS_TEXTO};font-size:13px'>La app lo calcula sola en segundo "
                       "plano (también de noche). Si quiere, puede empezar ya.</span>")
            c1.markdown(txt, unsafe_allow_html=True)
            if not trab and not ia.cuota_agotada_hoy():
                if c2.button("Empezar ahora", icon=":material/play_arrow:", key="conf_calc", width="stretch",
                             type="primary"):
                    cola.iniciar(terminos, forzar=True)
                    st.rerun()
            elif trab:
                c2.markdown(f"<div style='text-align:center;color:{GRIS_TEXTO};font-size:13px'>⏳ Trabajando…</div>",
                            unsafe_allow_html=True)
    st.fragment(dibujar, run_every=15 if cola.trabajando() else None)()


PUNTO_NIVEL = {"ok": "🟢", "duda": "🟡", "mal": "🔴", "muestra": "🔵"}


def config_publicacion():
    """Publicación automática de las actas seguras, con muestra de control."""
    c = cola.config_publicacion()
    if st.session_state.pop("aviso_pausa", False):
        st.toast("Se pausó la publicación automática porque la muestra tenía errores.", icon=":material/pause_circle:")
    if c["activa"] and c["pausa"]:
        p = c["pausa"]
        with st.container(border=True, key="pub_pausa"):
            k1, k2 = st.columns([3, 1.2], vertical_alignment="center")
            k1.markdown(f"⏸️ **La publicación automática de actas seguras está en pausa.** Una muestra de control tenía "
                        f"errores ({esc(p.get('acta', ''))} · {esc(p.get('detalle', ''))}, revisada por "
                        f"{esc(p.get('quien', ''))} el {esc(p.get('cuando', ''))}). Mientras tanto, las actas seguras "
                        "esperan aquí su aprobación. Si ya corrigió el tesauro o fue un caso aislado, reanúdela.",
                        unsafe_allow_html=True)
            if puede("usuarios") and k2.button("Reanudar", icon=":material/play_circle:", key="pub_reanudar",
                                               width="stretch", type="primary"):
                almacen.guardar_config("publicar_seguras_pausa", "null")
                almacen.registrar(quien(), "Reanudó la publicación automática", "")
                st.rerun()
    estado = "apagada" if not c["activa"] else "en pausa" if c["pausa"] else "activada"
    with st.expander(f"Publicación automática de actas seguras: {estado}", icon=":material/auto_mode:"):
        st.caption("Un acta es **segura** cuando la IA está segura de todos sus acuerdos y no tiene alertas (fecha, "
                   "cantón, repetida). Las seguras se publican solas, salvo 1 de cada 10, que se aparta al azar como "
                   "**muestra de control** (🔵) para que alguien la revise completa. Si una muestra tiene errores, la "
                   "publicación automática se pausa.")
        total = c["ok"] + c["error"]
        if total:
            st.markdown(f"Muestras revisadas: **{total}** · correctas: **{c['ok']}** · con errores: **{c['error']}**")
        if puede("usuarios"):
            nuevo = st.toggle("Publicar solas las actas seguras", value=c["activa"], key="pub_activa")
            if nuevo != c["activa"]:
                almacen.guardar_config("publicar_seguras", "si" if nuevo else "no")
                almacen.registrar(quien(), "Cambió la publicación automática", "activada" if nuevo else "apagada")
                st.rerun()
        else:
            st.caption("Solo un Administrador puede cambiarla.")


def revision_rapida(pend, sin_rev: list, nivel: dict):
    """Acuerdos dudosos de todas las actas, uno tras otro: «Está bien» o «Cambiar tema»."""
    validas = [a.id for a in pend.itertuples() if nivel[a.id][0] in ("duda", "ok")]
    D = df_todos[df_todos.acta_id.isin(validas)]
    if len(D):
        D = D[~tz.no_requiere_serie(D, sin_rev)]
        D = D[~((D.confianza == "alta") & (D.tema != tz.SIN_CLASIFICAR))]
    saltados = st.session_state.setdefault("rr_saltados", [])
    info_acta = pend.set_index("id")
    orden = {i: n for n, i in enumerate(pend.id)}
    D = D.assign(_o=D.acta_id.map(orden), _n=pd.to_numeric(D.numero, errors="coerce")).sort_values(["_o", "_n"])
    quedan = D[~D.id.isin(saltados)]
    otras = sum(1 for a in pend.itertuples() if nivel[a.id][0] in ("mal", "muestra"))
    if otras:
        st.caption(f"{plural(otras, 'acta con alertas o de muestra se revisa', 'actas con alertas o de muestra se revisan')} "
                   "en el modo «Por acta».")
    if quedan.empty:
        if saltados and not D.empty:
            st.info(f"Solo quedan los {len(D)} acuerdos que saltó.", icon=":material/skip_next:")
            if st.button("Volver a verlos", key="rr_reset"):
                st.session_state["rr_saltados"] = []
                st.rerun()
        else:
            st.success("No quedan acuerdos dudosos. Las actas sin dudas ya se publicaron.", icon=":material/task_alt:")
        return
    r = quedan.iloc[0]
    a = info_acta.loc[r.acta_id]
    n_actas = quedan.acta_id.nunique()
    st.progress(1 - len(quedan) / max(len(D) + st.session_state.get("rr_hechos", 0), 1),
                text=f"Quedan {len(quedan)} acuerdos dudosos en {plural(n_actas, 'acta', 'actas')} · "
                     f"revisó {st.session_state.get('rr_hechos', 0)} en esta sesión")
    del_acta = int((D.acta_id == r.acta_id).sum())
    with st.container(border=True, key="rr_tarjeta"):
        st.markdown(f'<div class="rev-cab"><b>{esc(a.canton or "Sin cantón")} · {esc(a.sesion or "Sesión sin número")}'
                    f'{" · " + esc(fecha_palabras(a.fecha)) if a.fecha else ""}</b>'
                    f'<span>{plural(del_acta, "acuerdo dudoso", "acuerdos dudosos")} en esta acta'
                    f'{_enlace_original(a)}</span></div>', unsafe_allow_html=True)
        st.markdown(f"#### {esc(r.titulo)}", unsafe_allow_html=True)
        st.markdown(f'<div class="rev-txt"><b>N.º {esc(r.numero or "s. n.")}</b> · {esc(str(r.texto or ""))}'
                    f'{" · <i>" + esc(r.votacion) + "</i>" if r.votacion else ""}</div>', unsafe_allow_html=True)
        actual = tz.SIN_CLASIFICAR if r.tema == tz.SIN_CLASIFICAR else (
            f"{r.tema} > {r.subtema}" if r.subtema else r.tema)
        st.markdown(f"La IA lo clasificó en: **{esc(actual.replace(' > ', ' › '))}**", unsafe_allow_html=True)
        opciones_t = [t.etiqueta for t in terminos]
        c1, c2 = st.columns([3, 1.2], vertical_alignment="bottom")
        nuevo = c1.selectbox("Cambiar a otro tema", opciones_t, index=None, placeholder="Elegir otro tema…",
                             key=f"rr_sel_{r.id}")
        with st.container(key="rr_botones", horizontal=True, gap="small"):
            bien = st.button("Está bien", icon=":material/check:", type="primary", key=f"rr_ok_{r.id}",
                             disabled=r.tema == tz.SIN_CLASIFICAR,
                             help="Sin clasificar: elija un tema" if r.tema == tz.SIN_CLASIFICAR else None)
            cambiar = st.button("Guardar el tema elegido", icon=":material/edit:", key=f"rr_cam_{r.id}",
                                disabled=not nuevo)
            quitar = st.button("No es un acuerdo", icon=":material/block:", key=f"rr_q_{r.id}")
            saltar = st.button("Saltar", icon=":material/skip_next:", key=f"rr_s_{r.id}", type="tertiary")
    if saltar:
        saltados.append(r.id)
        st.rerun()
    if bien or cambiar or quitar:
        if bien:
            almacen.confirmar_acuerdo(r.id, quien())
        elif cambiar:
            t_n, _, s_n = nuevo.partition(" > ")
            almacen.cambiar_tema(r.id, t_n, s_n, quien())
        else:
            almacen.borrar_acuerdos([r.id], r.acta_id)
        st.session_state["rr_hechos"] = st.session_state.get("rr_hechos", 0) + 1
        resto = D[(D.acta_id == r.acta_id) & (D.id != r.id)]
        if resto.empty:  # el acta ya no tiene dudas: se publica
            almacen.aprobar_acta(r.acta_id, quien())
            almacen.registrar(quien(), "Aprobó acta (revisión rápida)", f"{a.archivo} · {a.canton} · {a.fecha}")
            st.toast(f"Acta de {a.canton} del {fecha_palabras(a.fecha)} publicada: ya no tenía dudas.",
                     icon=":material/check_circle:")
        st.rerun()


def config_sin_revision():
    """Qué temas o subtemas se publican sin aprobación."""
    actuales = cola.temas_sin_revision(terminos)
    etiquetas = [t.etiqueta for t in terminos if t.tema != tz.TRAMITE]
    resumen = ", ".join(actuales[:3]) + (f" y {len(actuales) - 3} más" if len(actuales) > 3 else "")
    with st.expander("Se publican sin revisión: rutina (actas y orden del día)" + (f", {resumen}" if actuales else ""),
                     icon=":material/rule:"):
        st.caption("Los acuerdos de estos temas no necesitan aprobación. Si un acta solo tiene acuerdos de este tipo, "
                   "se publica sola; si tiene otros, solo se revisan los demás. Los de rutina (aprobación de actas y "
                   "orden del día) nunca necesitan revisión.")
        if not puede("usuarios"):
            st.caption("Solo un Administrador puede cambiarlos.")
            return
        elegidos = st.multiselect("Temas o subtemas", etiquetas, default=[x for x in actuales if x in etiquetas],
                                  key="sin_rev_sel", placeholder="Escoja temas o subtemas")
        if sorted(elegidos) != sorted(x for x in actuales if x in etiquetas):
            if st.button("Guardar", key="sin_rev_guardar", type="primary"):
                almacen.guardar_config("temas_sin_revision", json.dumps(elegidos, ensure_ascii=False))
                almacen.registrar(quien(), "Cambió los temas que no necesitan revisión", "; ".join(elegidos) or "ninguno")
                st.rerun()


def publicar_pendientes_sin_acuerdos() -> int:
    """Las actas pendientes sin acuerdos, o solo con acuerdos de rutina (aprobar actas, orden del día), se publican
    solas: no hay nada que revisar."""
    if PENDIENTES.empty:
        return 0
    sin_rev = cola.temas_sin_revision(terminos)
    D = df_todos[df_todos.acta_id.isin(PENDIENTES.id)]
    de_fondo = D[~tz.no_requiere_serie(D, sin_rev)] \
        .groupby("acta_id").size() if len(D) else pd.Series(dtype=int)
    vacias = PENDIENTES[PENDIENTES.id.map(lambda i: int(de_fondo.get(i, 0)) == 0)]
    for a in vacias.itertuples():
        almacen.aprobar_acta(a.id, "automático")
        almacen.registrar("automático", "Publicó acta sin acuerdos de fondo",
                          f"{a.archivo} · {a.canton} · {int(a.n_acuerdos or 0)} acuerdos que no necesitan revisión")
    return len(vacias)


def seccion_revision():
    """Bandeja de revisión: actas pendientes a la izquierda y el acta abierta a la derecha."""
    n_vacias = publicar_pendientes_sin_acuerdos()
    if n_vacias:
        st.toast(f"Se publicaron {n_vacias} acta(s) sin acuerdos o solo con acuerdos que no necesitan revisión.",
                 icon=":material/task_alt:")
        st.rerun()
    n_pub, n_mue = cola.publicar_seguras(terminos)
    if n_pub or n_mue:
        st.toast(f"Se publicaron solas {plural(n_pub, 'acta segura', 'actas seguras')}"
                 + (f" y se apartaron {n_mue} como muestra de control." if n_mue else "."), icon=":material/done_all:")
        st.rerun()
    config_publicacion()
    config_sin_revision()
    if PENDIENTES.empty:
        st.success("No hay actas pendientes de revisión.", icon=":material/task_alt:")
        return
    asig = _leer_asignaciones()
    yo = quien()
    mios = {c for c, u in asig.items() if u == yo}
    pend = PENDIENTES.sort_values(["fecha", "canton"], ascending=[False, True])
    f1, f2 = st.columns([3, 1.2], vertical_alignment="center")
    f1.write(f"**{plural(len(pend), 'acta pendiente', 'actas pendientes')}**. Revise cada una y apruébela para que "
             "el público la vea.")
    if mios and f2.toggle("Solo mis cantones", key="rev_mios", value=False):
        pend = pend[pend.canton.isin(mios)]
        if pend.empty:
            st.info("No hay actas pendientes de sus cantones.", icon=":material/task_alt:")
            return
    ids = list(pend.id)
    if st.session_state.get("rev_sel") not in ids:
        st.session_state["rev_sel"] = ids[0]
    sel = st.session_state["rev_sel"]
    sin_rev = cola.temas_sin_revision(terminos)
    _D = df_todos[df_todos.acta_id.isin(pend.id)]
    estado_confianza()
    if len(_D):  # solo los que hay que revisar: ni de rutina, ni configurados, ni clasificados con seguridad
        _rev = _D[~tz.no_requiere_serie(_D, sin_rev)]
        _rev = _rev[~((_rev.get("confianza", "") == "alta") & (_rev.tema != tz.SIN_CLASIFICAR))]
        n_acu = _rev.groupby("acta_id").size()
    else:
        n_acu = pd.Series(dtype=int)

    # Seguridad de cada acta: segura, con dudas, con problemas o muestra de control
    nivel = cola.niveles(pend, df_todos, actas_todas, sin_rev)
    modo = st.segmented_control("Modo de revisión", ["Por acta", "Rápida, acuerdo por acuerdo"], default="Por acta",
                                key="rev_modo", label_visibility="collapsed") or "Por acta"
    if modo.startswith("Rápida"):
        revision_rapida(pend, sin_rev, nivel)
        return
    seguras = [a for a in pend.itertuples() if nivel[a.id][0] == "ok"]
    if seguras and puede("usuarios"):
        with st.container(key="rev_seguras", horizontal=True, vertical_alignment="center"):
            st.markdown(f"🟢 **{plural(len(seguras), 'acta es segura', 'actas son seguras')}**: la IA no tiene dudas en "
                        "ningún acuerdo y no hay alertas."
                        + (" La publicación automática está apagada o en pausa." if not cola.config_publicacion()["activa"]
                           or cola.config_publicacion()["pausa"] else ""))
            with st.popover(f"Aprobar las {len(seguras)} seguras" if len(seguras) > 1 else "Aprobar la segura",
                            icon=":material/done_all:", type="primary"):
                st.write("Se publicarán estas actas:")
                st.markdown("\n".join(f"- {esc(x.canton)} · {esc(x.sesion or 's. n.')} · "
                                       f"{esc(fecha_palabras(x.fecha))}" for x in seguras[:15])
                            + (f"\n- … y {len(seguras) - 15} más" if len(seguras) > 15 else ""))
                if st.button("Sí, aprobar y publicar", type="primary", key="apr_seguras"):
                    for x in seguras:
                        almacen.aprobar_acta(x.id, quien())
                    almacen.registrar(quien(), "Aprobó actas seguras en lote", f"{len(seguras)} actas")
                    st.toast(f"Se publicaron {len(seguras)} actas seguras.", icon=":material/done_all:")
                    st.session_state["rev_sel"] = None
                    st.rerun()
    col_q, col_a = st.columns([1, 3], gap="medium")
    with col_q, st.container(key="rev_cola", gap="small"):
        filtro = st.segmented_control("Ver", ["Todas", "Con dudas", "Seguras"], default="Todas", key="rev_filtro",
                                      label_visibility="collapsed") or "Todas"
        tope = st.session_state.get("rev_tope", 40)  # con cientos de actas, la lista se muestra por partes
        mostradas = 0
        visibles = [a for a in pend.itertuples() if not ((filtro == "Con dudas" and nivel[a.id][0] == "ok")
                                                          or (filtro == "Seguras" and nivel[a.id][0] != "ok"))]
        for a in visibles:
            n_v, txt_v = nivel[a.id]
            if mostradas >= tope and a.id != sel:
                continue
            mostradas += 1
            punto = PUNTO_NIVEL[n_v]
            etq = (f"**{a.canton or 'Sin cantón'}** · {a.sesion or 's. n.'}  \n"
                   f"{fecha_palabras(a.fecha) if a.fecha else 'sin fecha'}  \n{punto} {txt_v}")
            st.button(etq, key=f"revq_{a.id}" + ("_on" if a.id == sel else ""), on_click=_rev_elegir,
                      args=(a.id,), width="stretch", type="tertiary")
        if len(visibles) > mostradas:
            if st.button(f"Mostrar 40 más (faltan {len(visibles) - mostradas})", key="rev_mas", width="stretch"):
                st.session_state["rev_tope"] = tope + 40
                st.rerun()
    a = pend[pend.id == sel].iloc[0]
    with col_a:
        ac = df_todos[df_todos.acta_id == a.id].sort_values("numero")
        A_s = asis_todos[asis_todos.acta_id == a.id] if not asis_todos.empty else asis_todos
        mismas = actas_todas[(actas_todas.id != a.id) & (actas_todas.canton == a.canton) &
                             (actas_todas.fecha == a.fecha) & (a.fecha != "")]
        sin_c = int((ac.tema == tz.SIN_CLASIFICAR).sum())
        subido = pd.to_datetime(a.creado, unit="s").strftime("%d/%m/%Y") if a.creado else ""
        st.markdown(f'<div class="rev-cab"><b>{esc(a.canton or "Sin cantón")} · {esc(a.sesion or "Sesión sin número")}'
                    f'{" · " + esc(fecha_palabras(a.fecha)) if a.fecha else ""}</b>'
                    f'<span>{esc(a.archivo)} · subida por {esc(a.subido_por or "—")} el {subido}'
                    f'{_enlace_original(a)}</span></div>',
                    unsafe_allow_html=True)
        chequeos = [(bool(a.canton) and a.canton in CANTONES, "Cantón detectado", "Revise el cantón"),
                    (bool(a.fecha) and bool(re.search(r"\d", a.sesion or "")), "Fecha y número de sesión",
                     "Falta fecha o número"),
                    (len(A_s) > 0, f"Asistencia ({len(A_s)} personas)", "Sin lista de asistencia"),
                    (sin_c == 0, "Todos los acuerdos clasificados", f"{plural(sin_c, 'acuerdo', 'acuerdos')} sin clasificar"),
                    (len(mismas) == 0, "No está repetida", "Posible acta repetida"),
                    (len(ac) > 0, f"{plural(len(ac), 'acuerdo', 'acuerdos')}", "No se detectaron acuerdos")]
        n_v, txt_v = nivel[a.id]
        es_muestra = n_v == "muestra"
        st.markdown(f'<div class="rev-seg {n_v}">{PUNTO_NIVEL[n_v]} {esc(txt_v)}</div>', unsafe_allow_html=True)
        if es_muestra:
            st.info("La app apartó esta acta al azar entre las seguras, para comprobar que la IA está acertando. "
                    "Revise **todos** sus acuerdos (ya se muestran abajo). Si corrige algo o la rechaza, la "
                    "publicación automática se pausa hasta que usted la reanude.", icon=":material/search_check:")
        st.markdown('<div class="rev-chk">' + "".join(
            f'<span class="{"ok" if ok else "wa"}">{"✓" if ok else "!"} {esc(t_ok if ok else t_mal)}</span>'
            for ok, t_ok, t_mal in chequeos) + "</div>", unsafe_allow_html=True)
        dup_pub = mismas[mismas.estado.fillna("publicada") == "publicada"]
        if len(dup_pub):
            with st.container(border=True, key="rev_repetida"):
                st.markdown(f"**Ya hay {'un acta publicada' if len(dup_pub) == 1 else f'{len(dup_pub)} actas publicadas'} "
                            f"de {esc(a.canton)} del {esc(fecha_palabras(a.fecha))}.** Compare y elija qué hacer al "
                            "final de la página.", unsafe_allow_html=True)
                filas = [f"- **Publicada:** {esc(d.archivo)} · {plural(int(d.n_acuerdos or 0), 'acuerdo', 'acuerdos')} · "
                         f"subida por {esc(d.subido_por or '—')}{_enlace_original(d)}"
                         for d in dup_pub.head(3).itertuples()]
                if len(dup_pub) > 3:
                    filas.append(f"- … y {len(dup_pub) - 3} más")
                filas.append(f"- **Esta:** {esc(a.archivo)} · {plural(int(a.n_acuerdos or 0), 'acuerdo', 'acuerdos')} · "
                             f"subida por {esc(a.subido_por or '—')}{_enlace_original(a)}")
                st.markdown("\n".join(filas), unsafe_allow_html=True)
            mismas = mismas[~mismas.id.isin(dup_pub.id)]
        if len(mismas):
            nombres_m = list(dict.fromkeys(mismas.archivo))
            st.warning(f"Ya {'existe otra acta' if len(mismas) == 1 else f'existen {len(mismas)} actas'} de "
                       f"{a.canton} con la misma fecha: {', '.join(nombres_m[:3])}"
                       f"{f' y {len(nombres_m) - 3} más' if len(nombres_m) > 3 else ''}.",
                       icon=":material/content_copy:")
        if not a.fecha or not re.search(r"\d", a.sesion or ""):
            with st.expander("Corregir número o fecha de la sesión", icon=":material/edit_calendar:", expanded=True):
                e1, e2, e3 = st.columns([2, 1.3, 0.8], vertical_alignment="bottom")
                ses_n = e1.text_input("Sesión", value=a.sesion or "", key=f"rv_ses_{a.id}",
                                      placeholder="Ordinaria 12-2026")
                fec_n = e2.text_input("Fecha", value=a.fecha or "", key=f"rv_fec_{a.id}", placeholder="2026-03-02")
                if e3.button("Guardar", key=f"rv_sesg_{a.id}", width="stretch"):
                    if fec_n and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fec_n.strip()):
                        st.error("La fecha debe tener la forma AAAA-MM-DD.")
                    else:
                        almacen.cambiar_sesion(a.id, ses_n.strip(), fec_n.strip() or None)
                        st.rerun()

        opciones_t = [tz.SIN_CLASIFICAR] + [t.etiqueta for t in terminos]
        clasif = {}
        mask_sr = tz.no_requiere_serie(ac, sin_rev) \
            if len(ac) else pd.Series(dtype=bool)
        rutina = ac[mask_sr] if len(ac) else ac
        ac = ac[~mask_sr] if len(ac) else ac
        # Acuerdos que la IA clasificó con seguridad: quedan plegados; solo se revisan los dudosos
        if es_muestra:
            st.session_state.setdefault(f"rev_todos_{a.id}", True)
        ver_todos = st.session_state.get(f"rev_todos_{a.id}", False)
        seguros = ac[(ac.get("confianza", "") == "alta") & (ac.tema != tz.SIN_CLASIFICAR)] if len(ac) else ac
        if len(seguros) and not ver_todos:
            ac = ac[~ac.id.isin(seguros.id)]
        if len(seguros):
            with st.expander(f"{plural(len(seguros), 'acuerdo clasificado', 'acuerdos clasificados')} con seguridad por "
                             "la IA" + (" · se muestran abajo para editar" if ver_todos else
                                        " · no necesita revisión" if len(seguros) == 1 else " · no necesitan revisión"),
                             icon=":material/verified:"):
                st.markdown("\n".join(f"- {esc(r.titulo)} · <span style='color:{GRIS_TEXTO}'>{esc(r.tema)}"
                                       f"{' › ' + esc(r.subtema) if r.subtema else ''}</span>"
                                       for r in seguros.itertuples()), unsafe_allow_html=True)
                st.toggle("Mostrarlos también abajo para corregir alguno", key=f"rev_todos_{a.id}")
        if len(rutina):
            with st.expander(f"{plural(len(rutina), 'acuerdo no necesita', 'acuerdos no necesitan')} revisión "
                             "(rutina, nombramientos u otros temas configurados)", icon=":material/done_all:"):
                st.markdown("\n".join(f"- {esc(r.titulo)} · <span style='color:{GRIS_TEXTO}'>{esc(r.tema)}"
                                       f"{' › ' + esc(r.subtema) if r.subtema else ''}</span>"
                                       for r in rutina.itertuples()), unsafe_allow_html=True)
        for r in ac.itertuples():
            actual = tz.SIN_CLASIFICAR if r.tema == tz.SIN_CLASIFICAR else (
                f"{r.tema} > {r.subtema}" if r.subtema else r.tema)
            ops = opciones_t if actual in opciones_t else opciones_t + [actual]
            clasif[r.id] = actual
            alerta = r.tema == tz.SIN_CLASIFICAR
            with st.container(key=f"revac_{r.id}" + ("_wa" if alerta else ""), gap="small"):
                st.text_input("Título", value=r.titulo, key=f"rv_t_{r.id}", label_visibility="collapsed")
                texto = str(r.texto or "")
                st.markdown(f'<div class="rev-txt"><b>N.º {esc(r.numero or "s. n.")}</b> · {esc(texto)}'
                            f'{" · <i>" + esc(r.votacion) + "</i>" if r.votacion else ""}</div>',
                            unsafe_allow_html=True)
                k1, k2 = st.columns([3, 1], vertical_alignment="center")
                k1.selectbox("Tema", ops, index=ops.index(actual), key=f"rv_c_{r.id}", label_visibility="collapsed")
                k2.checkbox("No es un acuerdo", key=f"rv_q_{r.id}")
        with st.expander(f"Asistencia de la sesión ({len(A_s)} personas)", icon=":material/groups:"):
            st.caption("Revise nombres, cargos y estados. Puede agregar o borrar filas.")
            asis_ed, asis_orig = editor_asistencia(a.id, f"rev_asis_{a.id}")

        reemplazar = ambas = False
        with st.container(key="rev_acciones", horizontal=True, gap="small"):
            if len(dup_pub):
                rechazar = st.button("Descartar esta", key=f"rec_{a.id}", icon=":material/delete:")
                guardar = st.button("Guardar cambios", key=f"gua_{a.id}", icon=":material/save:")
                with st.popover("Reemplazar la publicada", icon=":material/swap_horiz:"):
                    st.write("Se borrará el acta publicada con sus acuerdos y quedará esta en su lugar.")
                    reemplazar = st.button("Sí, reemplazar", type="primary", key=f"remp_{a.id}")
                ambas = st.button("Publicar las dos", key=f"ambas_{a.id}", icon=":material/library_add:",
                                  type="primary")
                aprobar = False
            else:
                rechazar = st.button("Rechazar y borrar", key=f"rec_{a.id}", icon=":material/delete:")
                guardar = st.button("Guardar cambios", key=f"gua_{a.id}", icon=":material/save:")
                aprobar = st.button("Aprobar y siguiente" if len(ids) > 1 else "Aprobar y publicar",
                                    key=f"apr_{a.id}", type="primary", icon=":material/check_circle:")
        if reemplazar or ambas:
            aprobar = True
        if aprobar or guardar:
            n_cambios = 0
            quitar = [r.id for r in ac.itertuples() if st.session_state.get(f"rv_q_{r.id}")]
            for r in ac.itertuples():
                if r.id in quitar:
                    continue
                nueva = st.session_state.get(f"rv_c_{r.id}", clasif[r.id])
                if nueva != clasif[r.id]:
                    t_n, _, s_n = nueva.partition(" > ")
                    almacen.cambiar_tema(r.id, t_n, s_n, quien())
                    n_cambios += 1
                tit = (st.session_state.get(f"rv_t_{r.id}") or "").strip()
                if tit and tit != r.titulo:
                    almacen.cambiar_titulo(r.id, tit)
                    n_cambios += 1
            if quitar:
                almacen.borrar_acuerdos(quitar, a.id)
            guardar_si_cambio(a.id, asis_ed, asis_orig)
            if aprobar:
                if reemplazar:
                    for d in dup_pub.itertuples():
                        almacen.borrar_acta(d.id)
                    almacen.registrar(quien(), "Reemplazó acta publicada",
                                      f"{', '.join(dup_pub.archivo)} → {a.archivo} · {a.canton} · {a.fecha}")
                elif ambas:
                    almacen.registrar(quien(), "Publicó acta con la misma fecha que otra",
                                      f"{a.archivo} · {a.canton} · {a.fecha}")
                if es_muestra:
                    n_err = n_cambios + len(quitar)
                    cola.resultado_muestra(f"{a.canton} · {fecha_palabras(a.fecha)}", quien(), n_err > 0,
                                           plural(n_err, "corrección", "correcciones") if n_err else "")
                    if n_err:
                        st.session_state["aviso_pausa"] = True
                almacen.confirmar_acuerdos([r.id for r in ac.itertuples() if r.id not in quitar
                                            and st.session_state.get(f"rv_c_{r.id}", clasif[r.id]) == clasif[r.id]],
                                           quien())
                almacen.aprobar_acta(a.id, quien())
                almacen.registrar(quien(), "Aprobó acta", f"{a.archivo} · {a.canton} · {len(ac) - len(quitar)} acuerdos")
                resto_ids = [x for x in ids if x != a.id]
                st.session_state["rev_sel"] = resto_ids[0] if resto_ids else None
                st.toast(f"Acta de {a.canton} publicada.", icon=":material/check_circle:")
            else:
                almacen.registrar(quien(), "Editó acta en revisión", f"{a.archivo} · {len(quitar)} acuerdos quitados")
                st.toast("Cambios guardados.", icon=":material/save:")
            st.rerun()
        if rechazar:
            st.session_state[f"conf_rec_{a.id}"] = True
        if st.session_state.get(f"conf_rec_{a.id}"):
            st.error("¿Seguro? Se borrarán esta acta y todos sus acuerdos." if len(dup_pub) else
                     "¿Seguro? Se borrarán el acta y todos sus acuerdos.")
            if st.button("Sí, borrar", key=f"si_rec_{a.id}"):
                almacen.borrar_acta(a.id)
                almacen.registrar(quien(), "Rechazó acta", f"{a.archivo} · {a.canton}")
                if es_muestra:
                    cola.resultado_muestra(f"{a.canton} · {fecha_palabras(a.fecha)}", quien(), True, "se rechazó")
                st.session_state.pop(f"conf_rec_{a.id}", None)
                st.rerun()


def _ir_a_pestana(nombre: str):
    """Cambia a otra pestaña de Administrar (por el comienzo de su nombre)."""
    st.session_state["tab_admin_ir"] = nombre


def seccion_calidad():
    if df_todos.empty:
        st.info("Todavía no hay datos.")
        return
    total = len(df_todos)
    sin = int((df_todos.tema == tz.SIN_CLASIFICAR).sum())
    hoy = pd.Timestamp.now(tz="America/Costa_Rica").tz_localize(None)
    ult = actas_todas[actas_todas.fecha.fillna("") != ""].groupby("canton").fecha.max().reset_index()
    ult["días"] = (hoy - pd.to_datetime(ult.fecha, errors="coerce")).dt.days
    completos = _leer_completos()
    anio_act = str(hoy.year)
    viejos = ult[(ult["días"] > 60) & ~ult.canton.map(lambda c: f"{c}|{anio_act}" in completos)] \
        .sort_values("días", ascending=False)
    rev = actas_todas.assign(
        motivo=[("Sin acuerdos detectados" if r.n_acuerdos == 0 else
                 "Solo 1 acuerdo" if r.n_acuerdos == 1 else
                 "Sin fecha" if not r.fecha else "Sin número de sesión" if not r.sesion else "")
                for r in actas_todas.itertuples()])
    rev = rev[rev.motivo != ""]
    usados = df_todos.groupby(["tema", "subtema"]).size()
    sin_uso = [t.etiqueta for t in terminos if int(usados.get((t.tema, t.subtema), 0)) == 0]

    # 4 cifras clave
    cifras = [(f"{round(100 * sin / total)} %", "acuerdos sin clasificar", sin / total > 0.1),
              (len(rev), "actas con posibles problemas", len(rev) > 0),
              (len(PENDIENTES), "actas pendientes de revisión", len(PENDIENTES) > 0),
              (len(viejos), "cantones sin actas recientes", len(viejos) > 0)]
    st.markdown('<div class="cq-k">' + "".join(
        f'<div class="{"wa" if mal else "ok"}"><b>{v}</b><span>{esc(t)}</span></div>' for v, t, mal in cifras)
        + "</div>", unsafe_allow_html=True)

    # Qué conviene hacer ahora
    st.markdown("##### Qué conviene hacer ahora")
    tareas = []
    if len(PENDIENTES) and puede("usuarios"):
        tareas.append((NARANJA, f"**{plural(len(PENDIENTES), 'acta espera', 'actas esperan')} revisión** antes de "
                                "publicarse.", "Revisar", "Revisión"))
    if sin:
        tareas.append((NARANJA if sin / total > 0.1 else AMARILLO,
                       f"**{plural(sin, 'acuerdo', 'acuerdos')} sin clasificar.** Agregar palabras clave al tesauro "
                       "los clasifica solos.", "Ir al tesauro", "Tesauro"))
    if len(rev):
        tareas.append((AMARILLO, f"**{plural(len(rev), 'acta tiene', 'actas tienen')} posibles problemas** "
                                 "(sin acuerdos, un solo acuerdo, sin fecha o sin número).", "Ver cuáles", "_rev"))
    if len(viejos):
        lista_v = ", ".join(f"{r['canton']} ({int(r['días'])} días)" for _, r in viejos.head(3).iterrows())
        tareas.append((AMARILLO, f"**{plural(len(viejos), 'cantón no tiene', 'cantones no tienen')} actas nuevas** "
                                 f"hace más de 60 días: {lista_v}{'…' if len(viejos) > 3 else ''}.",
                       "Ver calendario", "Calendario de sesiones"))
    if sin_uso:
        tareas.append(("#B8C4CC", f"**{plural(len(sin_uso), 'subtema del tesauro no tiene', 'subtemas del tesauro no tienen')}"
                                  "** acuerdos todavía. Es normal al inicio; revíselos si pasa mucho tiempo.",
                       "Ver tesauro", "Tesauro"))
    if not tareas:
        st.success("Todo en orden: no hay nada pendiente.", icon=":material/task_alt:")
    for k, (color, texto, boton, destino) in enumerate(tareas):
        with st.container(key=f"cq_t_{k}", horizontal=True, vertical_alignment="center"):
            st.markdown(f'<span class="cq-dot" style="background:{color}"></span>{texto}', unsafe_allow_html=True)
            if destino == "_rev":
                st.button(boton, key=f"cq_b_{k}", icon=":material/arrow_forward:", icon_position="right",
                          on_click=lambda: st.session_state.update({"cq_ver_rev": True}), width="content")
            else:
                st.button(boton, key=f"cq_b_{k}", icon=":material/arrow_forward:", icon_position="right",
                          on_click=_ir_a_pestana, args=(destino,), width="content")

    # Detalle (plegado)
    st.markdown("##### Detalle")
    with st.expander(f"Actas con posibles problemas ({len(rev)})", icon=":material/report:",
                     expanded=st.session_state.pop("cq_ver_rev", False)):
        if rev.empty:
            st.caption("Ninguna.")
        else:
            st.dataframe(rev[["archivo", "canton", "fecha", "motivo"]], hide_index=True, width="stretch",
                         column_config={"archivo": "Archivo", "canton": "Cantón", "fecha": "Fecha", "motivo": "Motivo"})
    with st.expander("Cantones: última acta cargada", icon=":material/schedule:"):
        if not ult.empty:
            ult["estado"] = ult["días"].map(lambda d: "🔴 Desactualizado" if d > 120 else
                                            ("🟡 Revisar" if d > 60 else "🟢 Al día"))
            st.dataframe(ult.sort_values("días", ascending=False), hide_index=True, width="stretch",
                         column_config={"canton": "Cantón", "fecha": "Última sesión", "días": "Días", "estado": "Estado"})
        st.caption(f"Faltan {len(CANTONES) - df_todos.canton.nunique()} de {len(CANTONES)} cantones por incorporar.")
    with st.expander("Uso del tesauro", icon=":material/sell:"):
        st.write(f"**{len(terminos) - len(sin_uso)}** de **{len(terminos)}** subtemas tienen al menos un acuerdo.")
        if sin_uso:
            st.caption("Subtemas sin acuerdos todavía: " + "; ".join(sin_uso))

def seccion_espacio():
    """Cuánto espacio ocupa la base de datos y qué parte es de la plataforma."""
    espacio = almacen.espacio_usado()
    with st.container(border=True):
        st.markdown("#### Espacio usado")
        if espacio:
            mb = espacio / 1024 / 1024
            st.progress(min(mb / 500, 1.0), text=f"{mb:.1f} MB de 500 MB del plan gratuito de Supabase")
        tablas = almacen.espacio_por_tabla()
        nombres_t = {"acuerdos": "Acuerdos", "asistencia": "Asistencia", "actas": "Lista de actas",
                     "eventos": "Visitas registradas", "bitacora": "Bitácora", "cola": "Cola de lectura",
                     "config": "Configuración y tesauro", "usuarios": "Usuarios"}
        if tablas and espacio:
            propios = sum(tablas.values())
            filas_t = sorted(((nombres_t.get(k, k), v) for k, v in tablas.items()), key=lambda x: -x[1])
            st.markdown(
                f"De ese total, **{propios / 1024 / 1024:.1f} MB** son datos de la plataforma. El resto "
                f"(**{max(espacio - propios, 0) / 1024 / 1024:.1f} MB**) es la base fija que trae toda base de datos "
                "(programas, estructuras y extensiones de Postgres): no crece al cargar actas.")
            st.dataframe(pd.DataFrame([(n, round(v / 1024, 1)) for n, v in filas_t], columns=["Qué", "KB"]),
                         hide_index=True, width="stretch", height=min(36 * len(filas_t) + 40, 330))
        n_acu = len(df_todos)
        if n_acu and tablas.get("acuerdos"):
            kb_por_acuerdo = tablas["acuerdos"] / 1024 / n_acu
            libres = max(500 - (espacio or 0) / 1024 / 1024, 0)
            st.caption(f"Cada acuerdo ocupa en promedio {kb_por_acuerdo:.1f} KB. Con el espacio libre caben unos "
                       f"{int(libres * 1024 / max(kb_por_acuerdo, 0.1)):,} acuerdos más.".replace(",", "."))
        st.caption("Los PDF no se guardan: solo el texto de los acuerdos y una huella digital de cada archivo para "
                   "detectar repetidos.")
        if puede("usuarios") and tablas.get("eventos", 0) > 2 * 1024 * 1024:
            if st.button("Borrar visitas de hace más de un año", icon=":material/cleaning_services:",
                         key="borrar_eventos"):
                n_b = almacen.borrar_eventos_antiguos(365)
                almacen.registrar(quien(), "Borró visitas antiguas", f"{n_b} registros")
                st.toast(f"Se borraron {n_b} registros de visitas antiguas.")
                st.rerun()



def _barras_html(pares, color, sufijo=""):
    if not pares:
        return '<p class="cq-vacio">Sin datos todavía.</p>'
    mayor = max(v for _, v in pares) or 1
    return "".join(f'<div class="cq-r"><span class="n">{esc(str(n))}</span><span class="b"><i style="width:'
                   f'{max(3, round(100 * v / mayor))}%;background:{color}"></i></span><span class="v">{v}{sufijo}</span></div>'
                   for n, v in pares)


def seccion_visitas():
    st.caption("No se guardan datos personales (ni IP, ni nombre). Las visitas automáticas del despertador no se cuentan.")
    dias = st.segmented_control("Período", [7, 30, 90, 365], default=30, format_func=lambda d: f"{d} días",
                                key="periodo_visitas") or 30
    ev = almacen.eventos_df(max(dias, 14))
    if ev.empty:
        st.info("Todavía no hay visitas registradas en este período.")
        return
    ev["fecha"] = pd.to_datetime(ev.momento, unit="s").dt.tz_localize("UTC").dt.tz_convert("America/Costa_Rica")
    ev["dia"] = ev.fecha.dt.strftime("%Y-%m-%d")
    hoy = pd.Timestamp.now(tz="America/Costa_Rica").strftime("%Y-%m-%d")
    desde = (pd.Timestamp(hoy) - pd.Timedelta(days=dias - 1)).strftime("%Y-%m-%d")
    vis_all = ev[ev.tipo == "visita"]
    ev = ev[ev.dia >= desde]
    vis = ev[ev.tipo == "visita"]
    ult14 = pd.date_range(end=pd.Timestamp(hoy), periods=14, freq="D").strftime("%Y-%m-%d")
    serie = vis_all.groupby("dia").size().reindex(ult14, fill_value=0)
    tope = max(serie.max(), 1)
    spark = "".join(f'<i style="height:{max(6, round(100 * v / tope))}%" title="{d}: {v}"></i>' for d, v in serie.items())
    pct_tel = round(100 * (vis.dispositivo == "Teléfono").mean()) if len(vis) else 0
    n_preg = int((ev.tipo == "pregunta").sum())
    n_desc = int(ev.tipo.isin(["informe_pdf", "descarga_datos", "descarga_imagen"]).sum())
    st.markdown(
        f'<div class="cq-k vis"><div><b>{visitas_totales():,}</b><span>visitas en total</span>'
        f'<div class="cq-spark">{spark}</div><em>últimos 14 días</em></div>'
        f'<div><b>{len(vis)}</b><span>visitas en {dias} días · {int((vis.dia == hoy).sum())} hoy</span></div>'
        f'<div><b>{n_preg}</b><span>preguntas a las actas</span></div>'
        f'<div><b>{n_desc}</b><span>informes y descargas · {pct_tel} % desde teléfono</span></div></div>'
        .replace(",", "."), unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown("##### Visitas por día")
        rango = pd.date_range(end=pd.Timestamp(hoy), periods=dias, freq="D").strftime("%Y-%m-%d")
        pd_v = vis.groupby("dia").size().reindex(rango, fill_value=0).reset_index()
        pd_v.columns = ["día", "visitas"]
        fig = px.bar(pd_v, x="día", y="visitas", color_discrete_sequence=[VERDE])
        fig.update_traces(marker_cornerradius=3, hovertemplate="%{x}: %{y} visitas<extra></extra>")
        fig.update_layout(height=260, xaxis_title=None, yaxis_title=None)
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key="grafico_visitas")
    c1, c2 = st.columns(2, gap="medium")
    with c1, st.container(border=True, height="stretch"):
        st.markdown("##### Cantones más consultados")
        cc = ev[ev.tipo == "consulta_canton"].detalle.value_counts().head(8)
        st.markdown(_barras_html(list(cc.items()), AZUL), unsafe_allow_html=True)
        por_enlace = int(vis.detalle.fillna("").str.startswith("enlace:").sum())
        if por_enlace:
            st.caption(f"{plural(por_enlace, 'visita llegó', 'visitas llegaron')} por un enlace compartido de un cantón.")
    with c2, st.container(border=True, height="stretch"):
        st.markdown("##### Lo que más hace la gente")
        nombres = {"consulta_canton": "Ver un cantón", "informe_pdf": "Descargar el informe PDF",
                   "descarga_imagen": "Descargar la imagen para redes", "pregunta": "Preguntar a las actas",
                   "descarga_datos": "Descargar datos abiertos"}
        acc = ev[ev.tipo.isin(nombres)].tipo.map(nombres).value_counts()
        tot = int(acc.sum()) or 1
        st.markdown(_barras_html([(k, round(100 * v / tot)) for k, v in acc.items()], VERDE, " %"),
                    unsafe_allow_html=True)
    preg = ev[ev.tipo == "pregunta"].sort_values("momento", ascending=False).head(15)
    if len(preg):
        with st.expander("Últimas preguntas que hizo el público", icon=":material/forum:"):
            for r in preg.itertuples():
                st.markdown(f"- {esc(r.detalle)}  \n  <span style='color:{GRIS_TEXTO};font-size:13px'>"
                            f"{r.fecha.strftime('%Y-%m-%d %H:%M')}</span>", unsafe_allow_html=True)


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
            nn_mod = st.text_input("Nombre completo", value=fila.nombre or "", key=f"nom_mod_{sel}",
                                   help="Es el nombre que se ve en el equipo, las asignaciones y la bitácora. "
                                        "El usuario para entrar no cambia.")
            nr = st.selectbox("Rol", list(almacen.ROLES), index=list(almacen.ROLES).index(fila.rol)
                              if fila.rol in almacen.ROLES else 1, format_func=nombre_rol, key="rol_mod")
            activo = st.toggle("Cuenta activa", value=bool(fila.activo), key="act_mod")
            b1, b2 = st.columns(2)
            if b1.button("Guardar", type="primary", width="stretch", icon=":material/save:"):
                if (yo or ultimo_admin) and (nr != "admin" or not activo):
                    st.error("No puede quitarse a sí mismo el rol de Administrador ni dejar la plataforma sin administradores.")
                else:
                    nombre_nuevo = nn_mod.strip()
                    if not nombre_nuevo:
                        st.error("El nombre no puede quedar vacío.")
                        st.stop()
                    almacen.actualizar_usuario(sel, rol=nr, activo=activo, nombre=nombre_nuevo)
                    cambio_n = f", nombre: «{fila.nombre or ''}» → «{nombre_nuevo}»" if nombre_nuevo != (fila.nombre or "") else ""
                    almacen.registrar(quien(), "Modificó usuario",
                                      f"{sel}: {nombre_rol(nr)}, {'activo' if activo else 'inactivo'}{cambio_n}")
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


def seccion_acuerdos_publicados():
    st.write("Corrija aquí el tema de los acuerdos ya publicados. Los cambios quedan en la bitácora.")
    if df.empty:
        st.info("Todavía no hay acuerdos publicados.")
        return
    f1, f2, f3 = st.columns([1, 1, 1.4])
    fc = f1.selectbox("Cantón", ["Todos"] + sorted(df.canton.unique(), key=norm), key="adm_canton")
    ft = f2.selectbox("Tema", ["Todos"] + sorted(df.tema.unique(), key=norm), key="adm_tema")
    fq = f3.text_input("Buscar", key="adm_buscar", placeholder="Palabras del acuerdo")
    D = df
    if fc != "Todos":
        D = D[D.canton == fc]
    if ft != "Todos":
        D = D[D.tema == ft]
    if fq:
        D = D[(D.titulo + " " + D.texto).map(norm).str.contains(norm(fq), regex=False)]
    st.caption(f"{len(D)} acuerdos")
    opciones = [tz.SIN_CLASIFICAR] + [t.etiqueta for t in terminos]
    tabla = D.sort_values("fecha", ascending=False)[
        ["id", "fecha", "canton", "sesion", "numero", "titulo", "tema", "subtema", "texto"]].copy()
    tabla["clasificacion"] = [tz.SIN_CLASIFICAR if r.tema == tz.SIN_CLASIFICAR else
                              (f"{r.tema} > {r.subtema}" if r.subtema else r.tema) for r in tabla.itertuples()]
    opciones += [o for o in tabla.clasificacion.unique() if o not in opciones]
    editada = st.data_editor(
        tabla.drop(columns=["tema", "subtema"]), hide_index=True, width="stretch", height=480,
        disabled=["id", "fecha", "canton", "sesion", "numero", "titulo", "texto"], key="adm_tabla",
        column_config={"id": None, "fecha": "Fecha", "canton": "Cantón", "sesion": "Sesión", "numero": "N.º",
                       "titulo": st.column_config.TextColumn("Acuerdo", width="large"),
                       "clasificacion": st.column_config.SelectboxColumn("Tema > Subtema", options=opciones),
                       "texto": st.column_config.TextColumn("Texto", width="large")})
    cambios = editada.merge(tabla[["id", "clasificacion"]], on="id", suffixes=("", "_antes"))
    cambios = cambios[cambios.clasificacion != cambios.clasificacion_antes]
    if st.button(f"Guardar cambios ({len(cambios)})", type="primary", disabled=cambios.empty):
        for r in cambios.itertuples():
            tema_n, _, sub_n = r.clasificacion.partition(" > ")
            almacen.cambiar_tema(r.id, tema_n, sub_n, quien())
            almacen.registrar(quien(), "Corrigió tema", f"{r.titulo} → {r.clasificacion}")
        st.rerun()


def _ignorar(clave: str):
    almacen.guardar_config("control_ignorados", json.dumps(sorted(IGNORADOS | {clave}), ensure_ascii=False))


def _ignorar_varias(claves: list):
    almacen.guardar_config("control_ignorados", json.dumps(sorted(IGNORADOS | set(claves)), ensure_ascii=False))


def _restaurar(canton: str, anio: str):
    quedan = [k for k in IGNORADOS if not (k.startswith(canton + "|") and (f"|{anio}|" in k or f"|semana|{anio}" in k))]
    almacen.guardar_config("control_ignorados", json.dumps(sorted(quedan), ensure_ascii=False))


def seccion_control():
    st.write("Revisa si faltan actas: números de sesión que se saltan, semanas sin sesión ordinaria (por ley hay "
             "al menos una por semana) y cantones sin actas recientes. Incluye las actas pendientes de revisión.")
    if actas_todas.empty:
        st.info("Todavía no hay actas cargadas.")
        return
    prep = control.preparar(actas_todas)
    anios = sorted({a for a in prep.anio_s if a}, reverse=True)
    if not anios:
        st.info("Las actas no tienen fecha ni número de sesión legible.")
        return
    c1, c2 = st.columns([1, 2], vertical_alignment="bottom")
    anio = c1.selectbox("Año", anios, key="ctl_anio")
    solo_avisos = c2.toggle("Mostrar solo cantones con avisos", value=True, key="ctl_solo")
    res = control.revisar(actas_todas, anio, IGNORADOS)
    este_anio = anio == str(pd.Timestamp.today().year)
    for r in res:
        r["avisos"] = len(r["faltan_num"]) + len(r["faltan_semana"])
        r["viejo"] = este_anio and not r["reciente"]
    con_falta = [r for r in res if r["avisos"]]
    viejos = [r for r in res if r["viejo"]]
    al_dia = [r for r in res if not r["avisos"] and not r["viejo"]]
    tarjetas([("✅", len(al_dia), "cantones al día", VERDE), ("📄", len(con_falta), "con actas faltantes", NARANJA),
              ("⏳", len(viejos), f"sin actas en más de {control.DIAS_RECIENTE} días", AMARILLO)])
    col = {"subida": VERDE, "falta": NARANJA, "ignorada": "#C9D3DA"}
    leyenda = (f'<div class="ctl-leyenda"><span><i style="background:{VERDE}"></i>Subida</span>'
               f'<span><i style="background:{NARANJA}"></i>Falta</span><span><i style="background:#C9D3DA"></i>'
               'Marcada «no existe» o «no hubo sesión»</span></div>')
    mostrados = 0
    for r in sorted(res, key=lambda r: (-r["avisos"], not r["viejo"], norm(r["canton"]))):
        if solo_avisos and not r["avisos"] and not r["viejo"] and not r["sin_numero"]:
            continue
        mostrados += 1
        partes = []
        if r["faltan_num"]:
            partes.append(f"faltan {plural(len(r['faltan_num']), 'acta', 'actas')}")
        if r["faltan_semana"]:
            partes.append(plural(len(r["faltan_semana"]), "semana sin ordinaria", "semanas sin ordinaria"))
        if r["viejo"]:
            partes.append(f"sin actas desde {fecha_palabras(r['ultima'])}")
        if r["sin_numero"]:
            partes.append(f"{len(r['sin_numero'])} sin número legible")
        icono = "🟠" if r["avisos"] else ("🟡" if r["viejo"] or r["sin_numero"] else "🟢")
        with st.expander(f"{icono} {r['canton']} · " + (", ".join(partes) if partes else "al día")):
            st.caption(f"Última acta: {fecha_palabras(r['ultima']) if r['ultima'] else '—'}")
            for tipo, estados in r["series"].items():
                st.markdown(f"**{tipo}s {anio}** (por número)")
                tira = "".join(f'<span style="background:{col[e]}" title="{tipo} {n}: {e}">{n}</span>'
                               for n, e in estados.items())
                st.markdown(f'<div class="ctl-tira">{tira}</div>', unsafe_allow_html=True)
            if r["semanas"]:
                st.markdown("**Semanas con sesión ordinaria**")
                sem = "".join(f'<span style="background:{col[e]}" title="Semana {k[-2:]}: {e}"></span>'
                              for k, e in r["semanas"].items())
                st.markdown(f'<div class="ctl-sem">{sem}</div>', unsafe_allow_html=True)
            st.markdown(leyenda, unsafe_allow_html=True)
            for f in r["faltan_num"]:
                entre = (f" (entre {fecha_palabras(f['antes'])} y {fecha_palabras(f['despues'])})"
                         if f["antes"] and f["despues"] else "")
                a1, a2 = st.columns([4, 1], vertical_alignment="center")
                a1.markdown(f":material/description: Falta la **{f['tipo']} {f['num']}-{anio}**{entre}")
                a2.button("No existe", key=f"ign_{f['clave']}", on_click=_ignorar, args=(f["clave"],),
                          width="stretch", help="La sesión no se hizo o no tiene acta. El aviso no vuelve a salir.")
            if len(r["faltan_semana"]) > 8:
                b1, b2 = st.columns([4, 1], vertical_alignment="center")
                b1.markdown(f"**{len(r['faltan_semana'])} semanas sin sesión ordinaria.** Se muestran las 8 más "
                            "recientes. Si sabe que en esas semanas no hubo sesión, puede marcarlas todas.")
                b2.button("Marcar todas", key=f"ign_todas_{r['canton']}_{anio}", width="stretch",
                          on_click=_ignorar_varias, args=([f["clave"] for f in r["faltan_semana"]],))
            for f in r["faltan_semana"][-8:]:
                a1, a2 = st.columns([4, 1], vertical_alignment="center")
                a1.markdown(f":material/event_busy: No hay sesión ordinaria en la semana del "
                            f"**{fecha_palabras(f['lunes'])}**")
                a2.button("No hubo sesión", key=f"ign_{f['clave']}", on_click=_ignorar, args=(f["clave"],),
                          width="stretch", help="Feriado, receso u otra razón. El aviso no vuelve a salir.")
            if r["sin_numero"]:
                st.markdown("**Actas sin número de sesión legible.** Escriba el tipo y número, por ejemplo "
                            "«Ordinaria 12-2026», para que el control las tome en cuenta.")
                for x in r["sin_numero"]:
                    s1, s2 = st.columns([4, 1], vertical_alignment="bottom")
                    nuevo = s1.text_input(f"{x['archivo']} · {fecha_palabras(x['fecha']) if x['fecha'] else 's. f.'}",
                                          value=x["sesion"] or "", key=f"ses_{x['id']}")
                    if s2.button("Guardar", key=f"ses_g_{x['id']}", width="stretch") and nuevo.strip():
                        almacen.cambiar_sesion(x["id"], nuevo.strip())
                        almacen.registrar(quien(), "Corrigió número de sesión", f"{x['archivo']} → {nuevo}")
                        st.rerun()
            if r["ignorados_n"]:
                st.button(f"Volver a mostrar {plural(r['ignorados_n'], 'aviso marcado', 'avisos marcados')}",
                          key=f"rest_{r['canton']}_{anio}", type="tertiary", icon=":material/undo:",
                          on_click=_restaurar, args=(r["canton"], anio))
    if not mostrados:
        st.success("Todo al día: no se detectaron actas faltantes en este año.", icon=":material/task_alt:")


def seccion_asistencia_admin():
    st.markdown("**¿Para qué sirve?** Cuando se carga un acta, la IA lee también la **lista de asistencia**: quién estuvo "
                "presente, quién faltó y quién sustituyó a quién. Esa información se publica en **Mi cantón → "
                "Asistencia**. Si la IA se equivocó en un nombre, un cargo o si alguien estuvo o no, aquí lo corrige.")
    st.caption("Cómo hacerlo: escoja el acta, corrija la tabla (puede agregar o borrar filas) y toque «Guardar asistencia».")
    pub = actas_todas[actas_todas.estado == "publicada"].copy()
    if pub.empty:
        st.info("Todavía no hay actas publicadas.")
        return
    n_asis = asis_todos.groupby("acta_id").size()
    pub["personas"] = pub.id.map(n_asis).fillna(0).astype(int)
    sin = int((pub.personas == 0).sum())
    if sin:
        st.caption(f"{sin} de {len(pub)} actas publicadas no tienen asistencia. Para agregarla, vuelva a subirlas en "
                   "«Cargar actas» con la casilla «agregarle solo la lista de asistencia».")
    pub = pub.sort_values(["canton", "fecha"], ascending=[True, False])
    etiquetas = {r.id: f"{r.canton} · {r.sesion or 's. n.'} · {r.fecha or 's. f.'} · {r.personas} personas"
                 for r in pub.itertuples()}
    elegida = st.selectbox("Acta", list(etiquetas), format_func=etiquetas.get, key="asis_admin_acta")
    ed, orig = editor_asistencia(elegida, f"asis_admin_{elegida}")
    if st.button("Guardar asistencia", type="primary", icon=":material/save:", key="asis_admin_guardar"):
        if guardar_si_cambio(elegida, ed, orig):
            almacen.registrar(quien(), "Corrigió asistencia", etiquetas[elegida])
            st.success("Guardado.")
            st.rerun()
        else:
            st.info("No hubo cambios.")


def _leer_checks() -> dict:
    try:
        return json.loads(almacen.leer_config("control_checks") or "{}")
    except (ValueError, TypeError):
        return {}


def seccion_lista_control():
    st.write("Lista interna para confirmar que se subieron **todas** las actas. Aparecen las actas cargadas y también "
             "las sesiones que faltan según la numeración. Marque **✓** cuando haya confirmado cada una: queda "
             "registrado quién y cuándo.")
    if actas_todas.empty:
        st.info("Todavía no hay actas cargadas.")
        return
    prep = control.preparar(actas_todas)
    anios = sorted({a for a in prep.anio_s if a}, reverse=True)
    if not anios:
        st.info("Las actas no tienen fecha ni número de sesión legible.")
        return
    checks = _leer_checks()
    f1, f2, f3 = st.columns([1, 1.6, 1.4], vertical_alignment="bottom")
    anio = f1.selectbox("Año", anios, key="lc_anio")
    cantones_a = sorted(prep[prep.anio_s == anio].canton.unique(), key=norm)
    cant = f2.selectbox("Cantón", ["Todos"] + cantones_a, key="lc_canton")
    solo_pend = f3.toggle("Solo las que faltan por marcar", value=False, key="lc_pend")

    # Filas: actas cargadas + sesiones que faltan + las marcadas «no existe»
    filas = []
    Y = prep[prep.anio_s == anio]
    for r in Y.itertuples():
        estado = "Subida" if ESTADO_ACTA.get(r.id) != "borrador" else "Subida · en revisión"
        filas.append(dict(clave=f"acta|{r.id}", canton=r.canton, tipo=r.tipo or "—", num=r.num,
                          sesion=r.sesion or "(sin número)", fecha=r.fecha, estado=estado))
    for rc in control.revisar(actas_todas, anio, IGNORADOS):
        for f in rc["faltan_num"]:
            filas.append(dict(clave=f["clave"], canton=rc["canton"], tipo=f["tipo"], num=f["num"],
                              sesion=f"{f['tipo']} {f['num']}-{anio}", fecha="", estado="Falta"))
        for tipo, est in rc["series"].items():
            for n_, e_ in est.items():
                if e_ == "ignorada":
                    filas.append(dict(clave=control.clave_numero(rc["canton"], tipo, anio, n_), canton=rc["canton"],
                                      tipo=tipo, num=n_, sesion=f"{tipo} {n_}-{anio}", fecha="",
                                      estado="No existe"))
    T = pd.DataFrame(filas)
    T["orden_t"] = T.tipo.map({"Ordinaria": 0, "Extraordinaria": 1}).fillna(2)
    T = T.sort_values(["canton", "orden_t", "num", "fecha"], key=lambda c: c.map(norm) if c.name == "canton" else c,
                      na_position="last")
    T["check"] = T.clave.map(lambda k: bool(checks.get(k, {}).get("ok")))
    T["nota"] = T.clave.map(lambda k: checks.get(k, {}).get("nota", ""))
    T["quien"] = T.clave.map(lambda k: checks.get(k, {}).get("por", ""))
    T["cuando"] = T.clave.map(lambda k: _time_mod.strftime("%d/%m/%Y", _time_mod.localtime(checks[k]["en"]))
                              if checks.get(k, {}).get("ok") and checks[k].get("en") else "")

    # Avance por cantón
    base = T if cant == "Todos" else T[T.canton == cant]
    total, hechos = len(base), int(base.check.sum())
    faltan_subir = int((base.estado == "Falta").sum())
    st.progress(hechos / total if total else 0.0,
                text=f"**{hechos} de {total}** confirmadas · {faltan_subir} por subir")
    if cant == "Todos" and len(T):
        av = T.groupby("canton").agg(total=("clave", "size"), confirmadas=("check", "sum"),
                                     faltan=("estado", lambda e: int((e == "Falta").sum()))).reset_index()
        av["avance"] = av.confirmadas / av.total
        with st.expander("Avance por cantón", icon=":material/insights:", expanded=False):
            st.dataframe(av, hide_index=True, width="stretch", column_config={
                "canton": "Cantón", "total": "Sesiones", "confirmadas": "Confirmadas", "faltan": "Por subir",
                "avance": st.column_config.ProgressColumn("Avance", format="percent", min_value=0, max_value=1)})

    V = base[~base.check] if solo_pend else base
    if V.empty:
        st.success("No hay sesiones pendientes de marcar con estos filtros.", icon=":material/task_alt:")
        return
    vista = V[["clave", "check", "canton", "sesion", "fecha", "estado", "nota", "quien", "cuando"]].reset_index(drop=True)
    vista["fecha"] = vista.fecha.map(lambda f: fecha_palabras(f) if f else "")
    editada = st.data_editor(
        vista, hide_index=True, width="stretch", key=f"lc_ed_{anio}_{cant}_{solo_pend}",
        disabled=["canton", "sesion", "fecha", "estado", "quien", "cuando"],
        column_order=["check", "canton", "sesion", "fecha", "estado", "nota", "quien", "cuando"],
        column_config={
            "check": st.column_config.CheckboxColumn("✓", help="Confirmada", width="small"),
            "canton": "Cantón", "sesion": "Sesión", "fecha": "Fecha",
            "estado": st.column_config.TextColumn("Estado", help="«Falta»: según la numeración, esta sesión no se "
                                                  "ha subido. «No existe»: se marcó como sin sesión."),
            "nota": st.column_config.TextColumn("Nota", help="Ej.: se solicitó a la municipalidad el 5/1",
                                                width="medium"),
            "quien": "Marcó", "cuando": "Fecha de marca"})
    c1, c2 = st.columns([1, 1])
    if c1.button("Guardar cambios", type="primary", icon=":material/save:", key="lc_guardar", width="stretch"):
        nuevos = dict(checks)
        cambios = 0
        for (_, a), (_, e) in zip(vista.iterrows(), editada.iterrows()):
            k = a["clave"]
            nota_e = e["nota"].strip() if isinstance(e["nota"], str) else ""
            ok_e = bool(e["check"])
            if ok_e == bool(a["check"]) and nota_e == (a["nota"] or ""):
                continue
            cambios += 1
            previo = nuevos.get(k, {})
            if ok_e and not previo.get("ok"):
                previo = {"ok": True, "por": quien(), "en": _time_mod.time()}
            elif not ok_e:
                previo = {"ok": False}
            previo["nota"] = nota_e
            if not previo.get("ok") and not nota_e:
                nuevos.pop(k, None)
            else:
                nuevos[k] = previo
        if cambios:
            almacen.guardar_config("control_checks", json.dumps(nuevos, ensure_ascii=False))
            almacen.registrar(quien(), "Actualizó la lista de control", f"{cambios} cambios · {anio}")
            st.success(f"Guardado: {cambios} cambio(s).")
            st.rerun()
        else:
            st.info("No hubo cambios.")
    exp = base[["canton", "sesion", "fecha", "estado", "check", "nota", "quien", "cuando"]].rename(columns={
        "canton": "Cantón", "sesion": "Sesión", "fecha": "Fecha", "estado": "Estado", "check": "Confirmada",
        "nota": "Nota", "quien": "Marcó", "cuando": "Fecha de marca"})
    c2.download_button("Descargar lista (CSV)", exp.to_csv(index=False).encode("utf-8-sig"),
                       f"lista_control_actas_{anio}.csv", "text/csv", icon=":material/download:", width="stretch",
                       key="lc_csv")


ESTADOS_CAL = {  # símbolo, color de fondo, color de letra, nombre
    "subida": ("✓", "#4A9C93", "#FFFFFF", "Subida"),
    "revision": ("◐", "#9CC9C3", "#0B3954", "Subida, en revisión"),
    "solicitada": ("✉", "#F3B14C", "#0B3954", "Solicitada"),
    "falta": ("!", "#EB6E38", "#FFFFFF", "Falta"),
    "no_existe": ("—", "#E4E8EB", "#5A7184", "No hubo sesión"),
    "sin_datos": ("", "#FFFFFF", "#5A7184", "Sin datos todavía"),
}


def _leer_completos() -> dict:
    """Cantones marcados a mano como «completos» (todas sus actas del año ya ingresadas). Clave: «Cantón|año»."""
    try:
        return json.loads(almacen.leer_config("cantones_completos") or "{}")
    except (ValueError, TypeError):
        return {}


def _marcar_completo(canton: str, anio: str, marcar: bool, nota: str = ""):
    comp = _leer_completos()
    k = f"{canton}|{anio}"
    if marcar:
        comp[k] = {"por": quien(), "en": _time_mod.time(), "nota": nota}
    else:
        comp.pop(k, None)
    almacen.guardar_config("cantones_completos", json.dumps(comp, ensure_ascii=False))
    almacen.registrar(quien(), "Calendario: cantón completo" if marcar else "Calendario: quitó «completo»",
                      f"{canton} · {anio}")


def _leer_solicitadas() -> dict:
    try:
        return json.loads(almacen.leer_config("control_solicitadas") or "{}")
    except (ValueError, TypeError):
        return {}


def _guardar_solicitada(clave: str, nota: str | None):
    sol = _leer_solicitadas()
    if nota is None:
        sol.pop(clave, None)
    else:
        sol[clave] = {"nota": nota, "por": quien(), "en": _time_mod.time()}
    almacen.guardar_config("control_solicitadas", json.dumps(sol, ensure_ascii=False))


def _leer_asignaciones() -> dict:
    try:
        return json.loads(almacen.leer_config("asignaciones") or "{}")
    except (ValueError, TypeError):
        return {}


def panel_asignaciones(asig: dict):
    """Solo Administradores: qué persona revisa cada cantón."""
    U = almacen.usuarios_df()
    U = U[U.activo.astype(bool)] if len(U) else U
    nombres = {r.usuario: (r.nombre or r.usuario) for r in U.itertuples()} if len(U) else {}
    roles = {r.usuario: r.rol for r in U.itertuples()} if len(U) else {}
    yo = quien()
    if yo not in nombres and yo not in ("", "local"):  # quien entró con la clave de emergencia también puede revisar
        nombres[yo], roles[yo] = "Administración", "admin"
    # También se asignan cantones ya repartidos a personas que hoy no aparecen (para no perderlos)
    for u in set(asig.values()) - set(nombres):
        nombres[u], roles[u] = u, ""
    SIN = "Sin asignar"
    etiqueta_rol = {"admin": " · Administrador", "editor": " · Editor"}
    a_texto = {u: f"{n} ({u}){etiqueta_rol.get(roles.get(u, ''), '')}"
               for u, n in sorted(nombres.items(), key=lambda x: (roles.get(x[0]) != "admin", x[1].lower()))}
    opciones = [SIN] + list(a_texto.values())
    with st.expander("Asignar cantones al equipo", icon=":material/assignment_ind:"):
        if not nombres:
            st.info("Primero cree usuarios en la pestaña **Usuarios**.")
            return
        st.caption("Escoja quién revisa cada cantón: puede ser un Editor o un Administrador. Cada persona podrá ver "
                   "«Solo mis cantones» en este calendario.")
        g1, g2 = st.columns([1, 1])
        provs = ["Todas"] + list(PROVINCIAS)
        pa = g1.selectbox("Provincia", provs, key="asig_prov")
        solo_sin = g2.toggle("Solo cantones sin asignar", key="asig_sin")
        lista = [c for c in CANTONES if pa == "Todas" or provincia_de(c) == pa]
        if solo_sin:
            lista = [c for c in lista if not asig.get(c)]
        A = pd.DataFrame({"Cantón": lista, "Provincia": [provincia_de(c) for c in lista],
                          "Responsable": [a_texto.get(asig.get(c, ""), SIN) for c in lista]})
        ed = st.data_editor(A, hide_index=True, width="stretch", disabled=["Cantón", "Provincia"],
                            key=f"asig_ed_{pa}_{solo_sin}", height=min(36 * len(A) + 40, 420),
                            column_config={"Responsable": st.column_config.SelectboxColumn(
                                "Responsable", options=opciones, width="medium")})
        h1, h2, h3 = st.columns([1.2, 1.6, 1])
        masivo = h1.selectbox("Asignar todos los de la lista a", opciones, key="asig_masivo")
        if h2.button("Aplicar a toda la lista", key="asig_aplicar", width="stretch"):
            ed["Responsable"] = masivo
            st.session_state["asig_tmp"] = ed
        if "asig_tmp" in st.session_state:
            ed = st.session_state["asig_tmp"]
            st.caption(f"Se asignarán {len(ed)} cantones a {masivo}. Toque **Guardar** para confirmar.")
        if h3.button("Guardar", type="primary", key="asig_guardar", width="stretch", icon=":material/save:"):
            inverso = {v: k for k, v in a_texto.items()}
            nueva = dict(asig)
            for r in ed.itertuples():
                u = inverso.get(r.Responsable or "", "")
                if u:
                    nueva[r.Cantón] = u
                else:
                    nueva.pop(r.Cantón, None)
            almacen.guardar_config("asignaciones", json.dumps(nueva, ensure_ascii=False))
            almacen.registrar(quien(), "Asignó cantones", f"{len(ed)} cantones revisados")
            st.session_state.pop("asig_tmp", None)
            st.success("Asignaciones guardadas.")
            st.rerun()
        # Resumen por persona
        conteo = pd.Series(list(asig.values())).map(lambda u: nombres.get(u, u)).value_counts()
        if len(conteo):
            st.caption("Cantones por persona: " + " · ".join(f"**{n}** {c}" for n, c in conteo.items()))


MESES_ES_LARGO = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
                  "septiembre", "octubre", "noviembre", "diciembre"]
MESES_CORTOS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def _leer_numeracion() -> dict:
    try:
        return json.loads(almacen.leer_config("numeracion") or "{}")
    except (ValueError, TypeError):
        return {}


def _semanas_del_anio(anio: str) -> list:
    """[(clave «AAAA-Sss», lunes como fecha)] de todas las semanas que empiezan en ese año."""
    import datetime as _dt
    d = _dt.date(int(anio), 1, 1)
    d -= _dt.timedelta(days=d.weekday())
    out = []
    while d.year <= int(anio):
        if (d + _dt.timedelta(days=6)).year >= int(anio):
            a, w, _ = d.isocalendar()
            out.append((f"{a}-S{w:02d}", d))
        d += _dt.timedelta(days=7)
    return out


def seccion_calendario():
    import datetime as _dt
    st.write("Cada fila es un cantón. Las **ordinarias** se ordenan **por semana** y las **extraordinarias por mes**, "
             "así todos los cantones quedan alineados aunque numeren distinto. Cada cuadro muestra el **número real** "
             "de la sesión. Se actualiza solo al subir un acta. **Toque un cuadro** para ver el detalle o marcarlo.")
    if actas_todas.empty:
        st.info("Todavía no hay actas cargadas.")
        return
    prep = control.preparar(actas_todas)
    anios = sorted({a for a in prep.anio_s if a}, reverse=True) or [str(pd.Timestamp.today().year)]
    f1, f2, f3, f4, f5 = st.columns([0.8, 1.4, 1.2, 1.3, 1.2], vertical_alignment="bottom")
    anio = f1.selectbox("Año", anios, key="cal_anio")
    tipo = f2.segmented_control("Sesiones", ["Ordinaria", "Extraordinaria"], default="Ordinaria", key="cal_tipo",
                                format_func=lambda t: t + "s") or "Ordinaria"
    prov = f3.selectbox("Provincia", ["Todas"] + list(PROVINCIAS), key="cal_prov")
    todos = f4.toggle("Incluir cantones sin actas", value=False, key="cal_todos")
    ocultar_ok = f5.toggle("Ocultar completos", value=False, key="cal_ocultar_ok")
    completos = _leer_completos()

    asig = _leer_asignaciones()
    numeracion_m = _leer_numeracion()
    if puede("usuarios"):
        panel_asignaciones(asig)
    yo = quien()
    mios_hay = any(v == yo for v in asig.values())
    solo_mios = st.toggle("Solo mis cantones", value=mios_hay and not puede("usuarios"), key="cal_mios",
                          disabled=not mios_hay, help=None if mios_hay else "Todavía no tiene cantones asignados.")
    try:
        nombres_u = {r.usuario: (r.nombre or r.usuario).split()[0] for r in almacen.usuarios_df().itertuples()}
    except Exception:
        nombres_u = {}
    solicitadas = _leer_solicitadas()

    # Actas del año. Las de tipo desconocido cuentan como ordinarias.
    Y = prep[prep.anio_s == anio].copy()
    Y["tipo_c"] = Y.tipo.replace("", "Ordinaria")
    T = Y[Y.tipo_c == tipo]
    filas_c = sorted(set(Y.canton) | (set(CANTONES) if todos else set()), key=norm)
    if prov != "Todas":
        filas_c = [c for c in filas_c if provincia_de(c) == prov]
    if solo_mios:
        filas_c = sorted({c for c in filas_c if asig.get(c) == yo} |
                         {c for c, u in asig.items() if u == yo and (prov == "Todas" or provincia_de(c) == prov)},
                         key=norm)
    n_completos = sum(1 for c in filas_c if f"{c}|{anio}" in completos)
    if ocultar_ok:
        filas_c = [c for c in filas_c if f"{c}|{anio}" not in completos]
    if not filas_c:
        st.info("No hay cantones con estos filtros." if not ocultar_ok else
                "Todos los cantones de esta vista están marcados como completos.", icon=":material/task_alt:")
        return

    hoy = _dt.date.today()
    if tipo == "Ordinaria":
        semanas = _semanas_del_anio(anio)
        columnas = [k for k, _ in semanas]
        etiqueta = {k: f"{d.day} {MESES_CORTOS[d.month - 1]}" for k, d in semanas}
        lunes = dict(semanas)
        lunes_actual = hoy - _dt.timedelta(days=hoy.weekday())
    else:
        columnas = [f"{anio}-{m:02d}" for m in range(1, 13)]
        etiqueta = {c: MESES_CORTOS[int(c[-2:]) - 1] for c in columnas}

    estados, texto_celda, filas_vista = {}, {}, []
    tot_sub = tot_esp = 0
    for c in filas_c:
        Tc = T[T.canton == c]
        nums = sorted(int(x) for x in Tc.num.dropna())
        tipo_num = numeracion_m.get(c) or ("anual" if nums and nums[0] <= 3 else ("continua" if nums else "—"))
        fila = {"Cantón": c, "Numeración": {"anual": "Reinicia cada año", "continua": "Continua"}.get(tipo_num, "—")}
        con_fecha = Tc[Tc.semana.notna()]
        if tipo == "Ordinaria":
            grupo = {k: g for k, g in con_fecha.groupby("semana")}
            semanas_c = sorted(grupo)
            inicio = columnas[0] if tipo_num == "anual" else (semanas_c[0] if semanas_c else None)
        else:
            con_fecha = con_fecha.assign(mes=con_fecha.fecha.str[:7])
            grupo = {k: g for k, g in con_fecha.groupby("mes")}
        sub = esp = 0
        for col in columnas:
            g = grupo.get(col)
            k = control.clave_semana(c, col) if tipo == "Ordinaria" else f"{c}|ext|{col}"
            if g is not None and len(g):
                e = "subida" if any(ESTADO_ACTA.get(i) != "borrador" for i in g.id) else "revision"
                ns = [str(int(x)) for x in sorted(g.num.dropna())]
                txt = "·".join(ns) if ns else "✓"
            elif k in IGNORADOS:
                e, txt = "no_existe", "—"
            elif k in solicitadas:
                e, txt = "solicitada", "✉"
            elif (tipo == "Ordinaria" and inicio and col >= inicio and lunes[col] < lunes_actual):
                e, txt = ("no_existe", "—") if f"{c}|{anio}" in completos else ("falta", "!")
            else:
                e, txt = "sin_datos", ""
            estados[(c, col)] = e
            fila[col] = txt
            sub += e in ("subida", "revision")
            esp += e in ("subida", "revision", "falta", "solicitada")
        # Números que se saltan (también avisa cuando las fechas no lo dejan ver)
        huecos = [n for n in range(nums[0], nums[-1] + 1) if n not in set(nums)
                  and control.clave_numero(c, tipo, anio, n) not in IGNORADOS] if nums else []
        fila["Números faltantes"] = ", ".join(map(str, huecos[:8])) + ("…" if len(huecos) > 8 else "")
        fila["Avance"] = f"{sub} de {esp}" if esp else (str(sub) if sub else "—")
        fila["Sin fecha"] = int((Tc.semana.isna()).sum()) or ""
        fila["Responsable"] = nombres_u.get(asig.get(c, ""), asig.get(c, "")) or ""
        fila["Completo"] = "✅" if f"{c}|{anio}" in completos else ""
        tot_sub += sub
        tot_esp += esp
        filas_vista.append(fila)
    V = pd.DataFrame(filas_vista)
    if tipo == "Ordinaria":
        pend = sum(1 for e in estados.values() if e in ("falta", "solicitada"))
        ped = sum(1 for e in estados.values() if e == "solicitada")
        st.progress(tot_sub / tot_esp if tot_esp else 0.0,
                    text=f"**{tot_sub} de {tot_esp}** semanas con su acta ordinaria · **{pend}** por subir"
                         + (f" ({ped} ya solicitadas)" if ped else "")
                         + f" · ✅ **{n_completos}** {'cantón completo' if n_completos == 1 else 'cantones completos'}")
    else:
        st.caption(f"{plural(tot_sub, 'mes', 'meses')} con extraordinarias subidas en {anio}. Las extraordinarias no tienen día fijo: "
                   "revise la columna «Números faltantes».")
    leyenda = "".join(f'<span><i style="background:{bg};color:{fg}">{sim}</i>{nom}</span>'
                      for e_, (sim, bg, fg, nom) in ESTADOS_CAL.items() if e_ != "sin_datos"
                      and (tipo == "Ordinaria" or e_ in ("subida", "revision")))
    st.markdown(f'<div class="cal-leyenda">{leyenda}</div>', unsafe_allow_html=True)

    def pintar(colv):
        if colv.name not in columnas:
            return [""] * len(colv)
        return [f"background-color:{ESTADOS_CAL[estados[(c, colv.name)]][1]};"
                f"color:{ESTADOS_CAL[estados[(c, colv.name)]][2]};font-weight:700" for c in V["Cantón"]]
    cfg = {"Cantón": st.column_config.TextColumn("Cantón", pinned=True, width="medium"),
           "Completo": st.column_config.TextColumn("Listo", pinned=True, width=50,
                                                   help="✅ = quien ingresa las actas marcó que ya están todas las de "
                                                        "este año. Toque el nombre del cantón para marcarlo."),
           "Responsable": st.column_config.TextColumn("Revisa", pinned=True, width="small"),
           "Avance": st.column_config.TextColumn("Avance", pinned=True, width="small"),
           "Numeración": st.column_config.TextColumn("Numeración", width="small",
                                                     help="Se deduce sola; un Administrador puede corregirla abajo."),
           "Números faltantes": st.column_config.TextColumn("N.º faltantes", width="small",
                                                            help="Números de sesión que se saltan entre las actas subidas."),
           "Sin fecha": st.column_config.TextColumn("Sin fecha", width="small",
                                                    help="Actas sin fecha legible: no se pueden ubicar en el calendario. "
                                                         "Corríjalas abajo, en «Actas sin número o sin fecha».")}
    for col in columnas:
        cfg[col] = st.column_config.TextColumn(etiqueta[col], width=54 if tipo == "Ordinaria" else 80)
    sel = st.dataframe(V.style.apply(pintar, axis=0), hide_index=True, width="stretch",
                       height=min(36 * len(V) + 40, 640),
                       column_order=["Cantón", "Completo", "Responsable", "Avance"] + columnas +
                                    ["Números faltantes", "Numeración", "Sin fecha"],
                       column_config=cfg, on_select="rerun", selection_mode="single-cell",
                       key=f"cal_{anio}_{tipo}_{prov}_{todos}_{solo_mios}")

    if puede("usuarios"):
        with st.expander("Corregir el tipo de numeración de un cantón", icon=":material/format_list_numbered:"):
            st.caption("«Reinicia cada año»: la Ordinaria 1 es la primera del año, y se revisa desde la primera semana. "
                       "«Continua»: sigue la numeración del período (ej. 210), y se revisa desde la primera acta subida.")
            n1, n2, n3 = st.columns([1.5, 1.5, 1], vertical_alignment="bottom")
            cn = n1.selectbox("Cantón", filas_c, key="num_canton")
            actual = numeracion_m.get(cn, "auto")
            tn = n2.selectbox("Numeración", ["auto", "anual", "continua"], index=["auto", "anual", "continua"].index(actual),
                              format_func={"auto": "Automática", "anual": "Reinicia cada año",
                                           "continua": "Continua"}.get, key="num_tipo")
            if n3.button("Guardar", key="num_guardar", width="stretch"):
                nm = dict(numeracion_m)
                if tn == "auto":
                    nm.pop(cn, None)
                else:
                    nm[cn] = tn
                almacen.guardar_config("numeracion", json.dumps(nm, ensure_ascii=False))
                st.rerun()

    celdas = sel.selection.get("cells", []) if sel else []
    if not celdas:
        st.caption("Toque un cuadro para ver su detalle o cambiarlo. Toque el **nombre de un cantón** para marcarlo "
                   "como completo cuando ya ingresó todas sus actas del año.")
        return
    fila_i, col = celdas[0]
    if col not in columnas:
        c = V.iloc[fila_i]["Cantón"]
        k_c = f"{c}|{anio}"
        with st.container(border=True, key="cal_detalle"):
            fila_v = V.iloc[fila_i]
            st.markdown(f"**{c} · {anio}** · ordinarias: {fila_v['Avance']}"
                        + (f" · números faltantes: {fila_v['Números faltantes']}" if fila_v['Números faltantes'] else ""))
            if k_c in completos:
                d = completos[k_c]
                st.success(f"Marcado como completo por {d.get('por', '—')} el "
                           f"{_time_mod.strftime('%d/%m/%Y', _time_mod.localtime(d['en'])) if d.get('en') else '—'}"
                           + (f" · {d['nota']}" if d.get("nota") else ""), icon=":material/task_alt:")
                if st.button("Quitar la marca de completo", icon=":material/undo:", key=f"comp_q_{k_c}"):
                    _marcar_completo(c, anio, False)
                    st.rerun()
            else:
                if fila_v["Números faltantes"] or "!" in [fila_v.get(x) for x in columnas]:
                    st.warning("Según el calendario todavía faltan sesiones. Márquelo como completo solo si "
                               "confirmó que no hubo esas sesiones o que no se pueden conseguir.",
                               icon=":material/warning:")
                nota = st.text_input("Nota (opcional)", key=f"comp_nota_{k_c}",
                                     placeholder="Ej.: confirmado con la secretaría del concejo")
                if st.button(f"Marcar {c} como completo en {anio}", type="primary", icon=":material/task_alt:",
                             key=f"comp_m_{k_c}"):
                    _marcar_completo(c, anio, True, nota.strip())
                    st.rerun()
        return
    c = V.iloc[fila_i]["Cantón"]
    e = estados[(c, col)]
    if tipo == "Ordinaria":
        k = control.clave_semana(c, col)
        titulo_c = f"Semana del {fecha_palabras(lunes[col].isoformat())}"
        Tsel = T[(T.canton == c) & (T.semana == col)]
    else:
        k = f"{c}|ext|{col}"
        titulo_c = f"Extraordinarias de {MESES_ES_LARGO[int(col[-2:]) - 1]} {anio}"
        Tsel = T[(T.canton == c) & (T.fecha.str[:7] == col)]
    with st.container(border=True, key="cal_detalle"):
        sim, bg, fg, nom = ESTADOS_CAL[e]
        quien_rev = nombres_u.get(asig.get(c, ""), asig.get(c, ""))
        st.markdown(f'<div class="cal-cab"><i style="background:{bg};color:{fg}">{sim or "·"}</i>'
                    f'<div><b>{esc(c)} · {titulo_c}</b><br><span>{nom}'
                    f'{" · revisa " + esc(quien_rev) if quien_rev else ""}</span></div></div>', unsafe_allow_html=True)
        if len(Tsel):
            for a in Tsel.itertuples():
                st.markdown(f":material/description: **{esc(a.sesion or 'Sesión')}** · "
                            f"{fecha_palabras(a.fecha) if a.fecha else 's. f.'} · {esc(a.archivo)} · "
                            f"{'publicada' if ESTADO_ACTA.get(a.id) != 'borrador' else 'pendiente de revisión'}")
            return
        if tipo != "Ordinaria":
            st.caption("No hay extraordinarias subidas este mes.")
            return
        if e == "solicitada":
            d = solicitadas.get(k, {})
            st.caption(f"Marcada por {d.get('por', '—')} el "
                       f"{_time_mod.strftime('%d/%m/%Y', _time_mod.localtime(d['en'])) if d.get('en') else '—'}"
                       + (f" · {d['nota']}" if d.get("nota") else ""))
        nota = st.text_input("Nota (opcional)", value=solicitadas.get(k, {}).get("nota", ""), key=f"cal_nota_{k}",
                             placeholder="Ej.: se pidió por correo a la secretaría el 15/12")
        b1, b2, b3 = st.columns(3)
        if b1.button("Marcar como solicitada", icon=":material/mail:", key=f"cal_sol_{k}", width="stretch"):
            _guardar_solicitada(k, nota.strip())
            almacen.registrar(quien(), "Calendario: acta solicitada", f"{c} · {titulo_c}")
            st.rerun()
        if b2.button("No hubo sesión", icon=":material/event_busy:", key=f"cal_no_{k}", width="stretch"):
            _ignorar(k)
            _guardar_solicitada(k, None)
            almacen.registrar(quien(), "Calendario: sin sesión", f"{c} · {titulo_c}")
            st.rerun()
        if e in ("solicitada", "no_existe") and b3.button("Quitar marca", icon=":material/undo:", key=f"cal_q_{k}",
                                                          width="stretch"):
            _guardar_solicitada(k, None)
            almacen.guardar_config("control_ignorados", json.dumps(sorted(IGNORADOS - {k}), ensure_ascii=False))
            st.rerun()


def corregir_sin_numero():
    """Actas cuyo número de sesión o fecha no se pudieron leer: no aparecen bien en el calendario."""
    prep = control.preparar(actas_todas) if len(actas_todas) else actas_todas
    if prep.empty:
        return
    malas = prep[prep.num.isna() | prep.semana.isna()].sort_values(["canton", "fecha"])
    if malas.empty:
        return
    with st.expander(f"Actas sin número o sin fecha ({len(malas)})", icon=":material/edit_calendar:"):
        st.caption("La IA no pudo leer el número de sesión o la fecha de estas actas, así que no se pueden ubicar en el "
                   "calendario. Escriba el tipo y número (ej. «Ordinaria 12-2026») y la fecha (AAAA-MM-DD).")
        for x in malas.head(40).itertuples():
            c1, c2, c3 = st.columns([2.2, 1.2, 0.8], vertical_alignment="bottom")
            ses = c1.text_input(f"{x.canton} · {x.archivo}", value=x.sesion or "", key=f"cs_{x.id}",
                                placeholder="Ordinaria 12-2026")
            fec = c2.text_input("Fecha", value=x.fecha or "", key=f"cf_{x.id}", placeholder="2026-03-02")
            if c3.button("Guardar", key=f"cg_{x.id}", width="stretch"):
                if fec and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fec.strip()):
                    st.error("La fecha debe tener la forma AAAA-MM-DD, por ejemplo 2026-03-02.")
                else:
                    almacen.cambiar_sesion(x.id, ses.strip(), fec.strip() or None)
                    almacen.registrar(quien(), "Corrigió número o fecha de sesión", f"{x.archivo} → {ses} {fec}")
                    st.rerun()
        if len(malas) > 40:
            st.caption(f"Se muestran 40 de {len(malas)}.")


def _ver_mis_cantones_calendario(anio: str):
    st.session_state["tab_admin_ir"] = "Calendario de sesiones"
    st.session_state["cal_mios"] = True
    st.session_state["cal_anio"] = anio
    st.session_state["cal_ocultar_ok"] = False


def panel_mis_cantones():
    """Franja compacta con el avance de los cantones asignados a la persona que entró."""
    import datetime as _dt
    yo = quien()
    asig = _leer_asignaciones()
    mios = sorted([c for c, u in asig.items() if u == yo], key=norm)
    if not mios:
        return
    hoy = _dt.date.today()
    anio = str(hoy.year)
    prep = control.preparar(actas_todas) if len(actas_todas) else actas_todas
    numeracion_m = _leer_numeracion()
    completos = _leer_completos()
    semanas = _semanas_del_anio(anio)
    lunes_actual = hoy - _dt.timedelta(days=hoy.weekday())
    grupos = {"Completos": [], "En proceso": [], "Sin actas todavía": []}
    for c in mios:
        P_c = prep[prep.canton == c] if len(prep) else prep
        Y = P_c[(P_c.anio_s == anio) & (P_c.tipo.replace("", "Ordinaria") == "Ordinaria")] if len(P_c) else P_c
        con_sem = set(Y.semana.dropna()) if len(Y) else set()
        nums = sorted(int(x) for x in Y.num.dropna()) if len(Y) else []
        tipo_num = numeracion_m.get(c) or ("anual" if nums and nums[0] <= 3 else ("continua" if nums else "anual"))
        inicio = semanas[0][0] if tipo_num == "anual" else (min(con_sem) if con_sem else None)
        esperadas = [k for k, d in semanas if inicio and k >= inicio and d < lunes_actual
                     and control.clave_semana(c, k) not in IGNORADOS]
        hechas = sum(1 for k in esperadas if k in con_sem)
        ult = P_c.fecha[P_c.fecha != ""].max() if len(P_c) and (P_c.fecha != "").any() else ""
        pend = int((PENDIENTES.canton == c).sum()) if len(PENDIENTES) else 0
        det = (f"{hechas} de {len(esperadas)}" if esperadas else "") + \
              (f" · última {fecha_palabras(ult)[:-5]}" if ult else "") + (f" · {pend} por revisar" if pend else "")
        if f"{c}|{anio}" in completos:
            grupos["Completos"].append((c, det))
        elif len(Y) or pend:
            grupos["En proceso"].append((c, det))
        else:
            grupos["Sin actas todavía"].append((c, det))
    n = len(mios)
    nc, npr = len(grupos["Completos"]), len(grupos["En proceso"])
    with st.container(border=True, key="mis_cantones"):
        c1, c2 = st.columns([3, 1.2], vertical_alignment="center")
        c1.markdown(f'<div class="mc-h"><b>Mis cantones · {n}</b><span>Sesiones ordinarias de {anio}</span></div>'
                    f'<div class="mc-bar"><i style="width:{100 * nc / n:.1f}%;background:{VERDE}"></i>'
                    f'<i style="width:{100 * npr / n:.1f}%;background:{AMARILLO}"></i></div>', unsafe_allow_html=True)
        c2.button("Ver en el calendario", icon=":material/calendar_month:", key="mc_cal", width="stretch",
                  type="tertiary", on_click=_ver_mis_cantones_calendario, args=(anio,))
        etiquetas = {g: f"{'✅ ' if g == 'Completos' else ''}{g} · {len(v)}" for g, v in grupos.items()}
        elegido = st.pills("Estado", list(grupos), format_func=etiquetas.get, key="mc_estado",
                           label_visibility="collapsed")
        if elegido:
            lista = grupos[elegido]
            if not lista:
                st.caption("Ninguno.")
            else:
                st.markdown('<div class="mc-l">' + "".join(
                    f'<span><b>{esc(c)}</b>{" · " + esc(d) if d else ""}</span>' for c, d in lista) + "</div>",
                    unsafe_allow_html=True)


def _cargar_y_lista():
    seccion_cargar()
    panel_mis_cantones()
    st.divider()
    st.markdown("#### Actas cargadas")
    seccion_actas()


def _calendario_completo():
    seccion_calendario()
    corregir_sin_numero()


def _calidad_y_visitas():
    t1, t2, t3 = st.tabs([":material/fact_check: Calidad de los datos", ":material/bar_chart: Visitas del público",
                          ":material/storage: Espacio"], key="tab_calidad", on_change="rerun")
    for pestana, funcion in ((t1, seccion_calidad), (t2, seccion_visitas), (t3, seccion_espacio)):
        if pestana.open:  # solo se calcula la pestaña abierta
            with pestana:
                funcion()


def _tesauro_y_reclasificar():
    seccion_tesauro()
    st.divider()
    st.markdown("#### Revisión con IA")
    seccion_reclasificar()


def _usuarios_y_bitacora():
    seccion_usuarios()
    st.divider()
    st.markdown("#### Bitácora")
    seccion_bitacora()


def pagina_admin():
    barra_superior()
    if "tesauro_aviso" in st.session_state:
        n_c = st.session_state.pop("tesauro_aviso")
        st.toast(f"Tesauro guardado · {n_c} acuerdos actualizados. Detalle en la pestaña Tesauro." if n_c else
                 "Tesauro guardado · ningún acuerdo necesitó cambios.", icon=":material/task_alt:")
    cabecera("Equipo", "Administración", "Cargue actas, revíselas antes de publicarlas y cuide la calidad.")
    secciones = [("Cargar actas", _cargar_y_lista)]
    if puede("usuarios"):
        secciones.append((f"Revisión ({len(PENDIENTES)})" if len(PENDIENTES) else "Revisión", seccion_revision))
    secciones += [("Calendario de sesiones", _calendario_completo),
                  ("Acuerdos publicados", seccion_acuerdos_publicados)]
    if puede("usuarios"):
        secciones.append(("Corregir asistencia", seccion_asistencia_admin))
    secciones += [("Calidad y visitas", _calidad_y_visitas), ("Tesauro", _tesauro_y_reclasificar)]
    if puede("usuarios"):
        secciones.append(("Usuarios y bitácora", _usuarios_y_bitacora))
    nombres = [n for n, _ in secciones]
    ir = st.session_state.pop("tab_admin_ir", None)
    if ir:
        st.session_state["tab_admin"] = next((n for n in nombres if n.startswith(ir)), nombres[0])
    actual = st.session_state.get("tab_admin")
    if actual and actual not in nombres:  # «Revisión (2)» pasa a «Revisión (1)»: se queda en la misma pestaña
        st.session_state["tab_admin"] = next((n for n in nombres if n.split(" (")[0] == actual.split(" (")[0]),
                                             nombres[0])
    sub = st.tabs(nombres, key="tab_admin", on_change="rerun")
    for pestana, (_, funcion) in zip(sub, secciones):
        if pestana.open:  # solo se calcula la pestaña abierta (antes se calculaban todas en cada clic)
            with pestana:
                funcion()


# ------------------------------------------------------------------ Menú de secciones
PAGINA_EXPLORAR = st.Page(pagina_explorar, title="Explorar", icon=":material/search:", url_path="inicio",
                          default=True)
PAGINA_CANTON = st.Page(pagina_canton, title="Mi cantón", icon=":material/location_on:", url_path="mi-canton")
PAGINA_PREGUNTAR = st.Page(pagina_preguntar, title="Preguntar", icon=":material/forum:", url_path="preguntar")
PAGINA_DATOS = st.Page(pagina_datos, title="Datos", icon=":material/database:", url_path="datos")
PAGINA_AYUDA = st.Page(pagina_ayuda, title="Ayuda", icon=":material/help:", url_path="ayuda")
# /explorar también funciona (antes daba «Page not found»)
PAGINA_EXPLORAR_ALIAS = st.Page(pagina_explorar, title="Explorar", url_path="explorar", visibility="hidden")
paginas = [PAGINA_EXPLORAR, PAGINA_CANTON, PAGINA_PREGUNTAR, PAGINA_DATOS, PAGINA_AYUDA, PAGINA_EXPLORAR_ALIAS]
if puede("editar") or puede("usuarios"):
    paginas.append(st.Page(pagina_admin, title="Administrar", icon=":material/settings:", url_path="administrar"))

# La guía se abre sola en la primera visita (no para robots, para el equipo ni para quien llega por un enlace)
if not st.session_state.get("guia_vista") and not CANTON_URL:
    st.session_state.guia_vista = True
    if not st.session_state.get("robot") and not usuario_actual() and not df.empty:
        abrir_guia()
navegacion = st.navigation(paginas, position="top")

# Un enlace compartido de un cantón (…?canton=X) abre directamente «Mi cantón», sin la guía
if CANTON_URL and not st.session_state.get("enlace_usado"):
    st.session_state.enlace_usado = True
    st.session_state.guia_abierta = False
    if navegacion is not PAGINA_CANTON:
        st.switch_page(PAGINA_CANTON, query_params={"canton": CANTON_URL})

try:
    navegacion.run()
finally:
    memoria.liberar()

if not puede("editar"):
    st.markdown("<style>@media (max-width: 640px) { [data-testid='stExpandSidebarButton'], "
                "[data-testid='stSidebarCollapsedControl'], [data-testid='stSidebarCollapseButton'] "
                "{ display: none !important; } }</style>", unsafe_allow_html=True)

# Menú fijo abajo en el teléfono, como en las aplicaciones (en la computadora no se ve)
with st.container(horizontal=True, key="nav_movil"):
    for _p, _t, _i in [(PAGINA_EXPLORAR, "Explorar", ":material/search:"),
                       (PAGINA_CANTON, "Mi cantón", ":material/location_on:"),
                       (PAGINA_PREGUNTAR, "Preguntar", ":material/forum:"),
                       (PAGINA_DATOS, "Datos", ":material/database:"),
                       (PAGINA_AYUDA, "Ayuda", ":material/help:")]:
        st.page_link(_p, label=_t, icon=_i)

st.markdown('<div class="pie">Una herramienta de <b>Cívica</b> · civicacr.com · '
            'Los acuerdos se extraen con IA: verifique la información con el acta original.</div>',
            unsafe_allow_html=True)
if st.session_state.get("galleta_pendiente"):
    with st.container(key="galleta"):
        _galleta(*st.session_state.pop("galleta_pendiente"))

with st.container(horizontal=True, key="pie_equipo"):
    _u = usuario_actual()
    with st.popover(f"Sesión: {_u['nombre'].split()[0]}" if _u else "Acceso del equipo",
                    icon=":material/verified_user:" if _u else ":material/lock:", type="tertiary", key="pop_equipo"):
        panel_equipo()
