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

### Mapa por cantón

El proyecto incluye `cantones_cr.geojson`, con los límites de 81 cantones (fuente: Who's On First / Mesoshapes, licencia CC BY 4.0). No incluye los tres cantones más nuevos: Monteverde, Puerto Jiménez y Río Cuarto. Para usar los límites oficiales completos, siga las instrucciones de abajo.

### Reclasificar

En la pestaña Tesauro, la sección **Reclasificar acuerdos ya guardados** vuelve a clasificar con el tesauro actual. Puede escoger todos los acuerdos, solo los "Sin clasificar" o solo los de un tema. Los acuerdos que usted corrigió a mano se respetan.

### Límites oficiales (opcional)

Para ver el mapa, guarde los límites cantonales de Costa Rica como `datos/cantones.geojson`. Se pueden descargar del SNIT (https://www.snitcr.go.cr) y convertir a GeoJSON con QGIS. La aplicación detecta sola qué campo del archivo trae el nombre del cantón.

## Publicarla en la nube (Streamlit Community Cloud + Supabase + API de Claude)

1. **Supabase.** Cree un proyecto en https://supabase.com. Luego, en el botón **Connect**, copie la cadena de conexión **Session pooler**.
2. **IA gratis:** en https://aistudio.google.com/apikey cree una clave de Gemini. (O, de pago, una clave de Claude en https://console.anthropic.com.)
3. **GitHub.** Cree un repositorio y suba todos estos archivos.
4. **Streamlit Cloud.** En https://share.streamlit.io, haga clic en **Create app** y escoja su repositorio. Como archivo principal ponga `app.py`. En **Advanced settings > Secrets**, pegue el contenido de `.streamlit/secrets.toml.ejemplo` con sus datos reales.
5. El archivo `packages.txt` instala Tesseract en la nube automáticamente.

Con `APP_PASSWORD`, cualquiera puede ver el tablero, pero solo quien tenga la contraseña puede cargar actas, editar o usar la IA.

Sin `DATABASE_URL`, la aplicación usa SQLite local, como antes.

## Consejos para mejorar la precisión

- Marque a mano los acuerdos de 20 o 30 actas y compárelos con lo que encuentra la IA.
- Si se le escapan acuerdos, agregue al `PROMPT_ACUERDOS` (en `extractor.py`) las fórmulas que usa su municipalidad.
- Con modelos locales pequeños, baje `TAM_FRAGMENTO` en `ia.py` (por ejemplo, a 8000).
- Revise con frecuencia los "Sin clasificar": le dicen qué términos le faltan al tesauro.

## Organización de la plataforma

La plataforma tiene un menú arriba con cuatro secciones:
- **Explorar**: filtros, temas, mapa, acuerdos por mes, tabla de cantones y temas, y análisis con IA.
- **Mi cantón**: perfil del cantón, comparación con el país, acuerdos recientes, compartir en redes e informe PDF.
- **Preguntar**: «Pregúntele a las actas».
- **Datos**: datos abiertos, acerca de y tesauro.

**Administrar** solo aparece en el menú para el equipo con sesión iniciada (botón **Equipo**, arriba a la derecha). La corrección de temas de los acuerdos publicados está en **Administrar › Acuerdos publicados**.

**Guía y ayuda:**
- En la primera visita se abre una **guía rápida** de 5 pasos. No se abre para el despertador, para el equipo con sesión iniciada ni para quien llega por el enlace de un cantón.
- El botón **¿Cómo funciona?** la vuelve a abrir.
- Cada título importante tiene un ícono **ⓘ** con una explicación corta.

## Usuarios y niveles de acceso

Hay dos roles, que se administran en **Administrar > Usuarios**:
- **Administrador:** hace todo, incluido crear y administrar usuarios y ver la bitácora.
- **Editor:** carga y borra actas, edita el tesauro, reclasifica, corrige temas y usa la IA sin límite.

Las personas sin usuario solo consultan: tablero, mapa, perfiles, informes PDF, datos abiertos y hasta 15 preguntas por visita.

**Acceso de emergencia:** el usuario `admin`, con la contraseña definida en `APP_PASSWORD` (Secrets), siempre entra como Administrador. Con él se crean las primeras cuentas.

Las contraseñas se guardan cifradas (PBKDF2) y cada acción importante queda registrada en la **bitácora**.

## Revisión antes de publicar

Las actas nuevas quedan **pendientes de aprobación** y el público no las ve. Un Administrador las revisa en **Administrar > Revisión**: corrige temas o títulos, quita lo que no es un acuerdo y aprueba o rechaza el acta. Si el archivo ya se había cargado (misma huella digital), no se vuelve a procesar. Si ya existe otra acta del mismo cantón con la misma fecha, aparece un aviso de posible repetida.

**Los archivos originales no se guardan**: solo el texto de los acuerdos y una huella digital (SHA-256) de cada archivo. Así se ocupa muy poco espacio.

## Panel de calidad

En **Administrar > Calidad** se ven:
- El porcentaje de acuerdos sin clasificar.
- Las actas con pocos acuerdos o sin fecha.
- Los cantones desactualizados.
- El uso del tesauro.
- El espacio usado en la base de datos.

## Despertador automático

El archivo `.github/workflows/despertador.yml` le indica a GitHub que abra la plataforma cada 8 horas con `scripts/despertar.py`. Así Streamlit no la pone a dormir y Supabase ve actividad en la base de datos. GitHub Actions es gratis en repositorios públicos.

## Compartir y visitas

- **Compartir sin descargar:** el botón «Compartir imagen» abre una ventana propia con la imagen y un botón «Compartir», que abre el menú del teléfono (Instagram, WhatsApp, Facebook…). Hace falta esa ventana porque Streamlit Cloud carga la aplicación dentro de un marco que no tiene permiso para compartir. También hay botones directos a WhatsApp, Facebook, X y LinkedIn, y un botón para copiar el enlace.
- **Visitas:** cada visita y algunas acciones (consultas de cantón, informes, preguntas, descargas) se guardan en la tabla `eventos`, sin datos personales. Las visitas del despertador no se cuentan. El total aparece al pie de la página y en *Acerca de*; el detalle está en **Administrar > Visitas**.

## Funciones para el público

- **Informe del cantón (PDF):** en *Perfil del cantón*, el botón *Preparar informe PDF* genera un informe con el diseño de Cívica.
- **Pregúntele a las actas:** preguntas en lenguaje natural; la IA responde citando los acuerdos. Cada visitante puede hacer hasta 15 preguntas por visita. Para cambiar el límite, agregue `LIMITE_PREGUNTAS` en los Secrets.
- **Datos abiertos:** descargas en CSV, Excel y JSON, diccionario de datos, licencia y forma de citar. La licencia se cambia con `LICENCIA_DATOS` en los Secrets (por defecto, CC BY 4.0).

## Diseño

La aplicación usa la identidad de Cívica: los colores Azul Fresco, Verde Sostenible, Amarillo Colaborativo, Naranja Creativa y Blanco Aire, y la tipografía Figtree. Los colores se definen al inicio de `app.py` y el tema en `.streamlit/config.toml`. El logo está en `assets/`.

## Estructura

```
app.py          página web (Streamlit)
informe.py      informe del cantón en PDF
consulta.py     «Pregúntele a las actas»
tarjeta.py      imagen para historias de redes sociales
compartir.py    botones para compartir en redes
scripts/        despertador automático
assets/         logo, marca y tipografía Figtree (licencia OFL)
.streamlit/     tema de colores
extractor.py    lectura de archivos, OCR y extracción de acuerdos
ia.py           conexión con Ollama o con la API de Claude
tesauro.py      lectura y validación del tesauro
tesauro.txt     su tesauro
almacen.py      base de datos (PostgreSQL en la nube o SQLite local)
cantones.py     provincias y cantones de Costa Rica
cantones_cr.geojson  límites cantonales para el mapa
packages.txt    programas del sistema para la nube (Tesseract)
```

## Licencia

MIT (ver `LICENSE`). Si prefiere que todas las versiones derivadas sigan siendo libres, puede cambiarla por GPL-3.0.
