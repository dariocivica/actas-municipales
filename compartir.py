"""Botones para compartir en redes sociales sin descargar la imagen.

Streamlit Cloud carga la aplicación dentro de un marco que no tiene permiso para usar el menú «Compartir»
del teléfono. Por eso el botón principal abre una ventana propia (fuera del marco) con la imagen y un botón
«Compartir», que sí puede abrir ese menú (Instagram, WhatsApp, Facebook…).
"""
import base64
import json
from urllib.parse import quote

AZUL, VERDE, NARANJA = "#0B3954", "#4A9C93", "#EB6E38"


def html_botones(png: bytes, canton: str, enlace: str) -> str:
    img = "data:image/png;base64," + base64.b64encode(png).decode()
    texto = f"¿Qué decide el concejo municipal de {canton}? Vea los acuerdos y temas en la plataforma de Cívica:"
    t, u = quote(texto), quote(enlace)
    redes = [  # (sigla, nombre, enlace, color)
        ("WA", "WhatsApp", f"https://wa.me/?text={quote(texto + ' ' + enlace)}", "#25D366"),
        ("f", "Facebook", f"https://www.facebook.com/sharer/sharer.php?u={u}", "#1877F2"),
        ("X", "X", f"https://twitter.com/intent/tweet?text={t}&url={u}", "#111111"),
        ("in", "LinkedIn", f"https://www.linkedin.com/sharing/share-offsite/?url={u}", "#0A66C2"),
    ]
    enlaces = "".join(
        f'<a class="red" href="{h}" target="_blank" rel="noopener" style="background:{col}" title="Compartir en {n}" '
        f'aria-label="Compartir en {n}">{sig}</a>' for sig, n, h, col in redes)
    datos = json.dumps({"img": img, "texto": texto, "enlace": enlace, "nombre": f"Historia {canton}.png",
                        "canton": canton}).replace("<", "\\u003c")  # que ningún texto pueda cerrar el <script>
    return f"""
<link href="https://fonts.googleapis.com/css2?family=Figtree:wght@400;600;800&display=swap" rel="stylesheet">
<style>
  body {{ margin: 0; font-family: Figtree, system-ui, sans-serif; color: {AZUL}; }}
  .fila {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
  .fila {{ gap: 6px; flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; }}
  button, .red {{ font: 700 13px Figtree, system-ui, sans-serif; border: 0; border-radius: 50%; padding: 0;
                 cursor: pointer; text-decoration: none; color: #fff; width: 36px; height: 36px; flex: none;
                 box-sizing: border-box; display: inline-flex; align-items: center; justify-content: center;
                 line-height: 1; white-space: nowrap; }}
  button:hover, .red:hover {{ filter: brightness(1.08); }}
  #instagram {{ background: linear-gradient(45deg, #F58529, #DD2A7B 50%, #8134AF); }}
  #compartir {{ background: {NARANJA}; }}
  #copiar {{ background: #F3F3F3; color: {AZUL}; }}
  #msg {{ font-size: 12px; color: #5A7184; margin-top: 4px; min-height: 16px; line-height: 1.3;
          white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
</style>
<div class="fila">
  <button id="instagram" title="Compartir en Instagram" aria-label="Compartir en Instagram">IG</button>
  {enlaces}
  <button id="compartir" title="Más aplicaciones" aria-label="Más aplicaciones">⋯</button>
  <button id="copiar" title="Copiar enlace" aria-label="Copiar enlace">🔗</button>
</div>
<div id="msg"></div>
<script>
const D = {datos};
const msg = t => document.getElementById("msg").textContent = t;

async function archivo() {{
  const b = await (await fetch(D.img)).blob();
  return new File([b], D.nombre, {{ type: "image/png" }});
}}

function ventana(aviso) {{
  // Página propia, fuera del marco de Streamlit, donde el menú «Compartir» del teléfono sí funciona
  const pag = `<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Compartir · ${{D.canton}}</title>
<style>body{{margin:0;background:#0B3954;color:#fff;font-family:system-ui,sans-serif;text-align:center;padding:18px}}
img{{max-width:100%;max-height:68vh;border-radius:14px;box-shadow:0 6px 24px rgba(0,0,0,.35)}}
button,a{{display:block;width:100%;max-width:380px;margin:12px auto 0;font:600 17px system-ui;border:0;border-radius:999px;
padding:15px;cursor:pointer;text-decoration:none}}#s{{background:#EB6E38;color:#fff}}#d{{background:#fff;color:#0B3954}}
p{{font-size:14px;color:#C9DBE6;max-width:380px;margin:12px auto}}</style></head><body>
<img id="i" alt="Imagen para compartir"><button id="s">📤 Compartir</button>
<a id="d" download="${{D.nombre}}">Guardar imagen</a>
<p id="m">${{aviso || "Toque «Compartir» y elija Instagram, WhatsApp, Facebook u otra aplicación."}}</p>
<script>
const D=${{JSON.stringify(D).replace(/</g,"\\\\u003c")}};
document.getElementById("i").src=D.img; document.getElementById("d").href=D.img;
document.getElementById("s").onclick=async()=>{{
  try{{const b=await (await fetch(D.img)).blob();const f=new File([b],D.nombre,{{type:"image/png"}});
    if(navigator.canShare&&navigator.canShare({{files:[f]}})){{await navigator.share({{files:[f],text:D.texto+" "+D.enlace}});}}
    else if(navigator.share){{await navigator.share({{title:"Cívica",text:D.texto,url:D.enlace}});
      document.getElementById("m").textContent="Este navegador comparte el enlace pero no la imagen: use «Guardar imagen».";}}
    else{{document.getElementById("m").textContent="Este navegador no permite compartir: use «Guardar imagen» o, en el teléfono, mantenga presionada la imagen.";}}
  }}catch(e){{if(e.name!=="AbortError")document.getElementById("m").textContent="No se pudo compartir: "+e.message;}}
}};
<\\/script></body></html>`;
  const url = URL.createObjectURL(new Blob([pag], {{ type: "text/html" }}));
  const w = window.open(url, "_blank");
  if (!w) msg("Su navegador bloqueó la ventana. Permita ventanas emergentes para este sitio e intente de nuevo.");
  else msg("Se abrió una ventana para compartir la imagen.");
}}

async function compartirImagen(aviso) {{
  // 1) Si el navegador lo permite aquí mismo, se comparte directo
  try {{
    const f = await archivo();
    if (navigator.canShare && navigator.canShare({{ files: [f] }})) {{
      await navigator.share({{ files: [f], text: D.texto + " " + D.enlace }});
      msg("¡Gracias por compartir!");
      return;
    }}
  }} catch (e) {{
    if (e.name === "AbortError") return;
  }}
  // 2) Si no, se abre una ventana propia donde sí se puede
  ventana(aviso);
}}

document.getElementById("compartir").onclick = () => compartirImagen();
// Instagram no tiene enlace para compartir desde la web: se usa el menú «Compartir» del teléfono
document.getElementById("instagram").onclick = () => {{
  const movil = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
  compartirImagen(movil
    ? "Toque «Compartir» y elija Instagram para subirla a su historia."
    : "Instagram solo permite publicar historias desde el teléfono. Toque «Guardar imagen» y súbala desde la aplicación de Instagram.");
  if (!movil) msg("Instagram solo permite publicar historias desde el teléfono: guarde la imagen y súbala desde la aplicación.");
}};

document.getElementById("copiar").onclick = async () => {{
  try {{ await navigator.clipboard.writeText(D.enlace); msg("Enlace copiado: " + D.enlace); }}
  catch (e) {{ msg("Copie este enlace: " + D.enlace); }}
}};
</script>
"""
