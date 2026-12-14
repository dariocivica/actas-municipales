# Acuerdos municipales por cantón

Aplicación web de software libre, hecha en Python, que:

1. Lee actas de concejos municipales (PDF con texto, PDF escaneados, Word o .txt).
2. Detecta cada acuerdo con un modelo de IA y obtiene número, resumen, votación y si quedó en firme.
3. Clasifica cada acuerdo con **su tesauro** (`tesauro.txt`).
4. Guarda todo en una base de datos SQLite (`datos/actas.db`).
5. Muestra un tablero por cantón:
   - Filtros.
   - Mapa de calor de cantón por tema.
   - Barras y línea de tiempo.
   - Mapa geográfico (opcional).
   - Análisis escrito por la IA.
   - Tabla editable y descarga en CSV o Excel.

## Piezas (todas libres)

| Pieza | Para qué |
|---|---|
| [Streamlit](https://streamlit.io) | La página web |
| [PyMuPDF](https://pymupdf.readthedocs.io) | Leer PDF |
| [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) | Leer PDF escaneados |
| [python-docx](https://python-docx.readthedocs.io) | Leer Word |
| SQLite + pandas | Base de datos y cálculos |
| [Plotly](https://plotly.com/python/) | Gráficos y mapa |
| [Ollama](https://ollama.com) | Correr un modelo de IA libre en su propia computadora |

## Instalación

### 1. Python y Tesseract

- Python 3.10 o superior.
- Tesseract con el idioma español:
  - **Ubuntu/Debian:** `sudo apt install tesseract-ocr tesseract-ocr-spa`
  - **Windows:** instalador de UB-Mannheim (https://github.com/UB-Mannheim/tesseract/wiki). Al instalarlo, marque "Spanish".
  - **macOS:** `brew install tesseract tesseract-lang`

### 2. El proyecto

```bash
cd actas_municipales
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

### 3. El modelo de IA

**Opción A: gratis y local, con Ollama (recomendada para empezar).**

1. Instale Ollama desde https://ollama.com.
2. Descargue un modelo que entienda bien el español:

```bash
ollama pull qwen2.5:14b      # necesita unos 10 GB de RAM o de GPU
# Si su computadora es más modesta:
ollama pull qwen2.5:7b
```

Si usa el modelo de 7b, indíquelo antes de abrir la aplicación:
`export OLLAMA_MODEL=qwen2.5:7b` (en Windows: `set OLLAMA_MODEL=qwen2.5:7b`).

**Opción B: API de Claude.** Es más precisa con actas largas, pero tiene costo por uso.

```bash
pip install anthropic
export LLM_PROVIDER=anthropic
export ANTHROPIC_API_KEY=su_clave
```

### 4. Abrir la aplicación

```bash
streamlit run app.py
```

Se abre en el navegador en http://localhost:8501.

## Cómo usarla

1. **Tesauro.** Escriba sus temas, un subtema por línea:
   `Tema > Subtema | sinónimo; sinónimo`.
   También puede pegar tres columnas de Excel (tema, subtema, sinónimos). Los acuerdos que no encajen quedan como "Sin clasificar".
2. **Cargar actas.** Suba uno o varios archivos. El cantón se detecta solo, o lo puede escoger usted.
3. **Tablero.** Filtre, compare y pida el análisis con IA. Si un tema quedó mal asignado, corríjalo en la tabla y pulse "Guardar cambios".

### Mapa geográfico (opcional)

Para ver el mapa, guarde los límites cantonales de Costa Rica como `datos/cantones.geojson`. Se pueden descargar del SNIT (https://www.snitcr.go.cr) y convertir a GeoJSON con QGIS. La aplicación detecta sola qué campo del archivo trae el nombre del cantón.

## Publicarla como página web

- **En la red de la oficina:** corra `streamlit run app.py --server.address 0.0.0.0`. Así otras computadoras entran con `http://IP-del-servidor:8501`.
- **En internet, con servidor propio (Ubuntu):**
  - Instale todo como arriba.
  - Use `systemd` para que la aplicación arranque sola.
  - Ponga Nginx como proxy con HTTPS (Let's Encrypt).
  - Ollama puede correr en el mismo servidor si tiene suficiente memoria.
- **Streamlit Community Cloud (gratis):**
  - Suba el proyecto a GitHub y conéctelo en https://share.streamlit.io.
  - Ahí no se puede correr Ollama, así que use la opción B (API).
  - SQLite se borra cuando el servicio reinicia. Para guardar datos permanentes, cambie `almacen.py` a PostgreSQL (por ejemplo, Supabase o Neon).

## Consejos para mejorar la precisión

- Marque a mano los acuerdos de 20 o 30 actas y compárelos con lo que encuentra la IA.
- Si se le escapan acuerdos, agregue al `PROMPT_ACUERDOS` (en `extractor.py`) las fórmulas que usa su municipalidad.
- Con modelos locales pequeños, baje `TAM_FRAGMENTO` en `ia.py` (por ejemplo, a 8000).
- Revise con frecuencia los "Sin clasificar": le dicen qué términos le faltan al tesauro.

## Estructura

```
app.py          página web (Streamlit)
extractor.py    lectura de archivos, OCR y extracción de acuerdos
ia.py           conexión con Ollama o con la API de Claude
tesauro.py      lectura y validación del tesauro
tesauro.txt     su tesauro
almacen.py      base de datos SQLite
cantones.py     provincias y cantones de Costa Rica
```

## Licencia

MIT (ver `LICENSE`). Si prefiere que todas las versiones derivadas sigan siendo libres, puede cambiarla por GPL-3.0.
