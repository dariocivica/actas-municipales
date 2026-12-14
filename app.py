"""Acuerdos municipales por cantón — aplicación web con Streamlit.

Ejecutar:  streamlit run app.py
"""
import io
import json
import os
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

# En la nube, las claves vienen de los "secrets" de Streamlit: las pasamos al entorno
# antes de importar los módulos que las leen.
try:
    for _k, _v in st.secrets.items():
        if isinstance(_v, (str, int, float)):
            os.environ.setdefault(_k, str(_v))
except Exception:  # sin archivo de secrets (uso local)
    pass

import almacen
import extractor
import ia
import tesauro as tz
from cantones import CANTONES, PROVINCIAS, norm, provincia_de

BASE = Path(__file__).parent
RUTA_TESAURO = BASE / "tesauro.txt"
RUTA_GEOJSON = BASE / "datos" / "cantones.geojson"

# Paleta: celeste, café y magenta (estilo de mapa topográfico)
CELESTE, CAFE, MAGENTA, TINTA = "#bfe3ee", "#a8551b", "#d6127e", "#13242e"
ESCALA = [[0, "#fbfbf2"], [0.35, "#f4b6d3"], [1, MAGENTA]]

st.set_page_config(page_title="Acuerdos municipales por cantón", page_icon="🏛️", layout="wide")
st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Overpass:wght@400;600;800&display=swap');
html, body, [class*="css"], .stMarkdown, .stButton button {{ font-family: 'Overpass', sans-serif; }}
h1, h2, h3 {{ font-family: 'Overpass', sans-serif; font-weight: 800 !important; }}
[data-testid="stMetricValue"] {{ font-weight: 800; }}
.cabecera {{ background:{CELESTE}; color:{TINTA}; padding: 26px 28px; border-radius: 14px; margin-bottom: 14px; }}
.cabecera h1 {{ margin:0; font-size: 2.4rem; line-height:1.05; color:{TINTA}; }}
.cabecera p {{ margin:.5rem 0 0; max-width: 62ch; }}
</style>
<div class="cabecera">
  <h1>Acuerdos municipales por cantón</h1>
  <p>Cargue actas de concejo: la IA encuentra cada acuerdo y lo clasifica con su tesauro.
  Aquí ve qué decide cada cantón, sobre qué y cuándo.</p>
</div>
""", unsafe_allow_html=True)
st.caption(f"Modelo de IA: {ia.descripcion()} · Base de datos: {'nube' if almacen.es_nube() else 'local'}")


# ------------------------------------------------------------------ Contraseña
# Si define APP_PASSWORD en los secrets, cualquiera puede VER el tablero,
# pero solo quien sepa la contraseña puede cargar actas, editar o usar la IA (que cuesta dinero).
CLAVE = os.getenv("APP_PASSWORD", "")


def autorizado() -> bool:
    return not CLAVE or st.session_state.get("ok", False)


def pedir_clave(donde: str) -> bool:
    if autorizado():
        return True
    st.info("Esta sección requiere la contraseña de administración.")
    c = st.text_input("Contraseña", type="password", key=f"clave_{donde}")
    if c:
        if c == CLAVE:
            st.session_state.ok = True
            st.rerun()
        st.error("Contraseña incorrecta.")
    return False


def texto_tesauro() -> str:
    guardado = almacen.leer_config("tesauro")
    if guardado is not None:
        return guardado
    return RUTA_TESAURO.read_text(encoding="utf-8") if RUTA_TESAURO.exists() else ""


terminos = tz.parsear(texto_tesauro())
tab_tablero, tab_cargar, tab_tesauro = st.tabs(["📊 Tablero", "📄 Cargar actas", "🗂️ Tesauro"])


# ------------------------------------------------------------------ Cargar actas
def seccion_cargar():
    st.write("PDF (con texto o escaneados), Word (.docx) o .txt. Si deja el cantón vacío, "
             "la IA lo toma del encabezado del acta.")
    if not terminos:
        st.warning("Primero escriba su tesauro en la pestaña Tesauro.")
    canton_dado = st.selectbox("Cantón de estas actas", ["(detectar automáticamente)"] + CANTONES)
    archivos = st.file_uploader("Actas", type=["pdf", "docx", "txt"], accept_multiple_files=True)

    if st.button("Procesar actas", type="primary", disabled=not archivos or not terminos):
        for f in archivos:
            caja = st.status(f"{f.name}", expanded=False)
            barra = caja.progress(0.0)
            def avance(msg, p, _caja=caja, _barra=barra, _n=f.name):
                _caja.update(label=f"{_n} — {msg}")
                _barra.progress(min(max(p, 0.0), 1.0))
            try:
                res = extractor.procesar_acta(
                    f.name, f.getvalue(), terminos,
                    "" if canton_dado.startswith("(") else canton_dado, avance)
                almacen.guardar_acta(f.name, res)
                caja.update(label=f"✅ {f.name}: {len(res['acuerdos'])} acuerdos · {res['canton']} "
                                  f"{('· ' + res['fecha']) if res['fecha'] else ''}", state="complete")
            except Exception as e:  # mostramos el error y seguimos con la siguiente acta
                caja.update(label=f"❌ {f.name}: {e}", state="error")
        st.success("Proceso terminado. Vea los resultados en la pestaña Tablero.")

    st.divider()
    st.subheader("Actas procesadas")
    actas = almacen.actas_df()
    if actas.empty:
        st.info("Todavía no hay actas cargadas.")
    for _, a in actas.iterrows():
        c1, c2 = st.columns([5, 1])
        c1.markdown(f"**{a.archivo}**  \n{a.canton} · {a.sesion or 's. n.'} · {a.fecha or 's. f.'} · "
                    f"{a.n_acuerdos} acuerdos")
        if c2.button("Borrar", key=f"del_{a.id}"):
            almacen.borrar_acta(a.id)
            st.rerun()


def seccion_tesauro():
    st.write("Una línea por subtema: `Tema > Subtema | sinónimo; sinónimo`. "
             "También puede pegar tres columnas de Excel (tema, subtema, sinónimos). "
             "Lo que no encaje queda como **Sin clasificar**: eso le indica qué términos faltan.")
    c1, c2 = st.columns(2)
    with c1:
        texto = st.text_area("Tesauro", texto_tesauro(), height=420, label_visibility="collapsed")
        if st.button("Guardar tesauro", type="primary"):
            almacen.guardar_config("tesauro", texto)
            st.success("Guardado.")
            st.rerun()
    with c2:
        vista = tz.parsear(texto)
        temas = {}
        for t in vista:
            temas.setdefault(t.tema, []).append(t)
        st.caption(f"{len(temas)} temas · {len(vista)} subtemas")
        for tema, subs in temas.items():
            with st.expander(tema, expanded=False):
                for t in subs:
                    st.markdown(f"**{t.subtema or '(general)'}** — {', '.join(t.sinonimos)}")

    seccion_reclasificar()


def seccion_reclasificar():
    st.divider()
    st.subheader("Reclasificar acuerdos ya guardados")
    st.write("Cuando cambie el tesauro, los acuerdos que ya estaban guardados no cambian solos. "
             "Aquí la IA los vuelve a clasificar con el tesauro **guardado** actual, usando el título y el "
             "texto que ya están en la base de datos (no vuelve a leer los PDF).")
    df = almacen.acuerdos_df()
    if df.empty:
        st.info("Todavía no hay acuerdos guardados.")
        return
    if not terminos:
        st.warning("Guarde primero un tesauro.")
        return
    c1, c2 = st.columns(2)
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
                           help="Los acuerdos cuyo tema usted cambió en la tabla del Tablero no se tocan.")
    if respetar:
        sel = sel[~sel.manual]
    lotes = -(-len(sel) // 25)
    c2.metric("Acuerdos a reclasificar", len(sel))
    c2.caption(f"Se harán unas {lotes} consultas a la IA." if len(sel) else "")

    if st.button("Reclasificar ahora", type="primary", disabled=sel.empty):
        barra = st.progress(0.0, text="Empezando…")
        try:
            cambios = extractor.reclasificar(
                sel[["id", "titulo", "texto"]].to_dict("records"), terminos,
                lambda msg, p: barra.progress(min(p, 1.0), text=msg))
            antes = dict(zip(sel.id, zip(sel.tema, sel.subtema)))
            distintos = [c for c in cambios if antes.get(c[0]) != (c[1], c[2])]
            almacen.reclasificar(cambios)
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


with tab_cargar:
    st.subheader("Cargar actas")
    if pedir_clave("cargar"):
        seccion_cargar()

with tab_tesauro:
    st.subheader("Su tesauro")
    if pedir_clave("tesauro"):
        seccion_tesauro()


# ------------------------------------------------------------------ Tablero
RUTA_GEO_INCLUIDO = BASE / "cantones_cr.geojson"


@st.cache_data
def geo_cantones():
    """Límites cantonales. Si existe datos/cantones.geojson (por ejemplo, del SNIT) se usa ese;
    si no, el archivo incluido (Who's On First, CC BY 4.0)."""
    ruta = RUTA_GEOJSON if RUTA_GEOJSON.exists() else RUTA_GEO_INCLUIDO
    geo = json.loads(ruta.read_text(encoding="utf-8"))
    nombres = {norm(c): c for c in CANTONES}
    props = list(geo["features"][0]["properties"].keys())
    prop = max(props, key=lambda p: sum(norm(f["properties"].get(p)) in nombres for f in geo["features"]))
    for f in geo["features"]:
        f["id"] = nombres.get(norm(f["properties"].get(prop)), f["properties"].get(prop))
    return geo


def mapa(A: pd.DataFrame):
    geo = geo_cantones()
    con_mapa = {f["id"] for f in geo["features"]}
    modo = st.radio("Colorear por", ["Cantidad de acuerdos", "Tema más frecuente"], horizontal=True,
                    label_visibility="collapsed")
    conteo = A.groupby("canton").size()
    principal = A.groupby("canton").tema.agg(lambda x: x.value_counts().index[0]) if len(A) else pd.Series(dtype=str)
    d = pd.DataFrame({"canton": sorted(con_mapa)})
    d["provincia"] = d.canton.map(lambda c: provincia_de(c))
    d["acuerdos"] = d.canton.map(conteo).fillna(0).astype(int)
    d["tema principal"] = d.canton.map(principal).fillna("Sin acuerdos")

    if modo == "Cantidad de acuerdos":
        fig = px.choropleth(d, geojson=geo, locations="canton", color="acuerdos",
                            hover_name="canton", hover_data={"canton": False, "provincia": True,
                                                             "acuerdos": True, "tema principal": True},
                            color_continuous_scale=[[0, "#f3f1e6"], [0.0001, "#f4b6d3"], [1, MAGENTA]])
        fig.update_coloraxes(colorbar_title="Acuerdos")
    else:
        temas = [t for t in d["tema principal"].unique() if t != "Sin acuerdos"]
        colores = dict(zip(temas, px.colors.qualitative.Safe * 3))
        colores["Sin acuerdos"] = "#f3f1e6"
        fig = px.choropleth(d, geojson=geo, locations="canton", color="tema principal",
                            color_discrete_map=colores, hover_name="canton",
                            hover_data={"canton": False, "provincia": True, "acuerdos": True,
                                        "tema principal": True})
        fig.update_layout(legend_title_text="Tema más frecuente")
    fig.update_traces(marker_line_color="white", marker_line_width=0.6)
    fig.update_geos(fitbounds="locations", visible=False)
    fig.update_layout(height=560, margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="rgba(0,0,0,0)")
    st.plotly_chart(fig, width="stretch")

    con = int((d.acuerdos > 0).sum())
    st.caption(f"{con} de {len(d)} cantones con acuerdos en la selección actual. "
               "Límites cantonales: Who's On First / Mesoshapes (CC BY 4.0).")
    faltan = sorted(set(A.canton) - con_mapa)
    if faltan:
        st.caption("Sin límite en el mapa (cantones creados recientemente o sin cantón): " + ", ".join(faltan) +
                   ". Puede agregar los límites oficiales del SNIT como datos/cantones.geojson.")


with tab_tablero:
    df = almacen.acuerdos_df()
    if df.empty:
        st.info("Todavía no hay acuerdos. Cargue actas en la pestaña **Cargar actas**.")
        st.stop()

    df["anio"] = df["fecha"].fillna("").str[:4]
    f1, f2, f3, f4, f5 = st.columns(5)
    prov = f1.selectbox("Provincia", ["Todas"] + [p for p in PROVINCIAS if p in set(df.provincia)])
    base = df if prov == "Todas" else df[df.provincia == prov]
    cant = f2.selectbox("Cantón", ["Todos"] + sorted(base.canton.unique(), key=norm))
    tema = f3.selectbox("Tema", ["Todos"] + sorted(df.tema.unique(), key=norm))
    anios = sorted([a for a in df.anio.unique() if a.isdigit()], reverse=True)
    anio = f4.selectbox("Año", ["Todos"] + anios)
    q = f5.text_input("Buscar en el texto", placeholder="Ej.: puente, patente")

    A = base.copy()
    if cant != "Todos":
        A = A[A.canton == cant]
    if tema != "Todos":
        A = A[A.tema == tema]
    if anio != "Todos":
        A = A[A.anio == anio]
    if q:
        nq = norm(q)
        A = A[(A.titulo + " " + A.texto + " " + A.subtema).map(norm).str.contains(nq, regex=False)]

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Acuerdos", len(A))
    k2.metric("Sesiones", A[["canton", "sesion", "acta_id"]].drop_duplicates().shape[0])
    k3.metric("Cantones", A.canton.nunique())
    k4.metric("En firme", f"{round(100 * A.firme.mean()) if len(A) else 0}%")
    k5.metric("Tema más frecuente", A.tema.mode().iat[0] if len(A) else "—")

    st.markdown("### Mapa: ¿dónde se han tomado estos acuerdos?")
    st.caption("Responde a los filtros de arriba: por ejemplo, escoja un tema para ver en qué cantones se ha decidido sobre él.")
    mapa(A)

    # Mapa de calor cantón × tema (respeta provincia y año, para comparar)
    H = base if anio == "Todos" else base[base.anio == anio]
    st.markdown("### Mapa de calor: acuerdos por cantón y tema")
    piv = pd.crosstab(H.canton, H.tema)
    piv = piv.loc[piv.sum(axis=1).sort_values(ascending=False).index,
                  piv.sum().sort_values(ascending=False).index]
    fig = px.imshow(piv, text_auto=True, aspect="auto", color_continuous_scale=ESCALA,
                    labels=dict(x="Tema", y="Cantón", color="Acuerdos"))
    fig.update_layout(height=max(320, 34 * len(piv) + 160), margin=dict(l=0, r=0, t=10, b=0),
                      coloraxis_showscale=False)
    fig.update_xaxes(side="top")
    st.plotly_chart(fig, width="stretch")

    c1, c2 = st.columns(2)
    with c1:
        st.markdown("### Temas")
        t = A.groupby("tema").size().sort_values().reset_index(name="acuerdos")
        fig = px.bar(t, x="acuerdos", y="tema", orientation="h", color_discrete_sequence=[CAFE])
        fig.update_layout(height=max(280, 30 * len(t) + 80), margin=dict(l=0, r=0, t=10, b=0), yaxis_title=None)
        st.plotly_chart(fig, width="stretch")
    with c2:
        st.markdown("### Cantones")
        c = A.groupby("canton").size().sort_values().reset_index(name="acuerdos")
        fig = px.bar(c, x="acuerdos", y="canton", orientation="h", color_discrete_sequence=[CAFE])
        fig.update_layout(height=max(280, 30 * len(c) + 80), margin=dict(l=0, r=0, t=10, b=0), yaxis_title=None)
        st.plotly_chart(fig, width="stretch")

    st.markdown("### Acuerdos por mes")
    m = A[A.fecha.str.match(r"^\d{4}-\d{2}", na=False)].assign(mes=lambda d: d.fecha.str[:7])
    m = m.groupby(["mes", "tema"]).size().reset_index(name="acuerdos")
    fig = px.bar(m, x="mes", y="acuerdos", color="tema", color_discrete_sequence=px.colors.qualitative.Safe)
    fig.update_layout(height=340, margin=dict(l=0, r=0, t=10, b=0), xaxis_title=None, legend_title=None)
    st.plotly_chart(fig, width="stretch")

    # Análisis escrito por la IA
    st.markdown("### Análisis con IA")
    if st.button("Analizar la selección actual", type="primary", disabled=not autorizado(),
                 help=None if autorizado() else "Requiere la contraseña de administración"):
        alcance = ", ".join(x for x in [
            cant if cant != "Todos" else (f"provincia {prov}" if prov != "Todas" else "todos los cantones"),
            f"tema {tema}" if tema != "Todos" else "", f"año {anio}" if anio != "Todos" else "",
            f'búsqueda "{q}"' if q else ""] if x)
        stats = (f"Acuerdos: {len(A)}\n"
                 f"Por tema: {A.tema.value_counts().to_dict()}\n"
                 f"Por cantón: {A.canton.value_counts().to_dict()}\n"
                 f"Por subtema: {A.subtema.value_counts().head(15).to_dict()}")
        lista = "\n".join(f"{r.fecha or 's.f.'} | {r.canton} | {r.tema} > {r.subtema} | {r.titulo}"
                          for r in A.sort_values("fecha", ascending=False).head(150).itertuples())
        comparar = "Comparación entre cantones, " if A.canton.nunique() > 1 else ""
        prompt = (f"Eres analista de gobierno local en Costa Rica. Analiza estos acuerdos municipales "
                  f"(alcance: {alcance}).\nESTADÍSTICAS\n{stats}\nACUERDOS (más recientes primero)\n{lista}\n\n"
                  f"Escribe en español claro para un público no técnico, con estos títulos en Markdown (###): "
                  f"Panorama, Temas dominantes, Evolución en el tiempo, {comparar}Vacíos y señales de atención. "
                  f"Usa cifras concretas de los datos, sin inventar nada. Máximo 350 palabras.")
        with st.spinner("La IA está leyendo los acuerdos…"):
            try:
                st.markdown(ia.preguntar(prompt))
            except ia.ErrorIA as e:
                st.error(str(e))

    # Tabla editable
    st.markdown(f"### Acuerdos ({len(A)})")
    opciones = [tz.SIN_CLASIFICAR] + [t.etiqueta for t in terminos]
    tabla = A.sort_values("fecha", ascending=False)[
        ["id", "fecha", "canton", "sesion", "numero", "titulo", "tema", "subtema", "votacion", "firme", "texto"]
    ].copy()
    tabla["clasificacion"] = [tz.SIN_CLASIFICAR if r.tema == tz.SIN_CLASIFICAR else
                              (f"{r.tema} > {r.subtema}" if r.subtema else r.tema) for r in tabla.itertuples()]
    opciones += [o for o in tabla.clasificacion.unique() if o not in opciones]
    editada = st.data_editor(
        tabla.drop(columns=["tema", "subtema"]),
        hide_index=True, width="stretch", height=460,
        disabled=["id", "fecha", "canton", "sesion", "numero", "titulo", "votacion", "firme", "texto"],
        column_config={
            "id": None,
            "clasificacion": st.column_config.SelectboxColumn("Tema > Subtema", options=opciones, width="large"),
            "texto": st.column_config.TextColumn("Texto", width="large"),
            "firme": st.column_config.CheckboxColumn("En firme"),
        },
    )
    cambios = editada.merge(tabla[["id", "clasificacion"]], on="id", suffixes=("", "_antes"))
    cambios = cambios[cambios.clasificacion != cambios.clasificacion_antes]
    b1, b2, b3 = st.columns([1, 1, 3])
    if b1.button(f"Guardar cambios ({len(cambios)})", disabled=cambios.empty or not autorizado()):
        for r in cambios.itertuples():
            tema_n, _, sub_n = r.clasificacion.partition(" > ")
            almacen.cambiar_tema(r.id, tema_n, sub_n)
        st.rerun()

    exportar = A.drop(columns=["id", "acta_id", "anio"])
    b2.download_button("Descargar CSV", exportar.to_csv(index=False).encode("utf-8-sig"),
                       "acuerdos.csv", "text/csv")
    xls = io.BytesIO()
    exportar.to_excel(xls, index=False)
    b3.download_button("Descargar Excel", xls.getvalue(), "acuerdos.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
