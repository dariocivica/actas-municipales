"""Cola de lectura: actas que esperan a que se renueve la cuota gratuita de la IA.

Solo se guarda el TEXTO del acta (nunca el PDF). Cuando la aplicación se abre y hay cuota, un proceso en
segundo plano lee las actas de la cola una por una y las deja en Revisión (o publicadas, si así se pidió).
"""
import threading
import time

import almacen
import extractor
import ia

_candado = threading.Lock()
ESTADO = {"hilo": None, "ultima_revision": 0.0, "pausa_hasta": 0.0, "procesadas": 0, "ultimo_error": "",
          "trabajando_en": ""}
REVISAR_CADA = 600      # segundos entre revisiones automáticas de la cola
PAUSA_SIN_CUOTA = 3600  # si se acabó la cuota, esperar al menos una hora antes de reintentar


def trabajando() -> bool:
    h = ESTADO["hilo"]
    return bool(h and h.is_alive())


def _procesar(terminos: list) -> None:
    with _candado:
        for item in almacen.cola_siguientes():
            if almacen.acta_por_huella(item["huella"]):  # ya se cargó por otro lado
                almacen.quitar_de_cola(item["id"])
                continue
            ESTADO["trabajando_en"] = item["archivo"]
            try:
                res = extractor.procesar_texto(item["archivo"], item["texto"], terminos, item["canton_dado"] or "")
            except ia.CuotaAgotada:
                ESTADO["pausa_hasta"] = time.time() + PAUSA_SIN_CUOTA
                break
            except Exception as e:  # el acta queda en la cola con el error; después de 3 intentos se deja
                almacen.error_en_cola(item["id"], str(e))
                ESTADO["ultimo_error"] = f"{item['archivo']}: {e}"
                continue
            estado = "publicada" if item["publicar"] else "borrador"
            almacen.guardar_acta(item["archivo"], res, item["subido_por"] or "", item["huella"], estado)
            almacen.quitar_de_cola(item["id"])
            almacen.registrar(item["subido_por"] or "cola", "Cargó acta desde la cola",
                              f"{item['archivo']} · {res['canton']} · {len(res['acuerdos'])} acuerdos")
            ESTADO["procesadas"] += 1
        ESTADO["trabajando_en"] = ""


def iniciar(terminos: list, forzar: bool = False) -> bool:
    """Arranca el proceso en segundo plano si hay actas en la cola y cuota disponible. Devuelve True si arrancó."""
    ahora = time.time()
    if trabajando() or not terminos:
        return False
    if not forzar:
        if ahora - ESTADO["ultima_revision"] < REVISAR_CADA or ahora < ESTADO["pausa_hasta"]:
            return False
        ESTADO["ultima_revision"] = ahora
        if ia.cuota_agotada_hoy():
            return False
    try:
        if not almacen.cola_siguientes(1):
            return False
    except Exception:
        return False
    if forzar:
        ESTADO["pausa_hasta"] = 0.0
    hilo = threading.Thread(target=_procesar, args=(terminos,), daemon=True, name="cola-actas")
    ESTADO["hilo"] = hilo
    hilo.start()
    return True
