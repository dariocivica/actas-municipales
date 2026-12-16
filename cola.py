"""Cola de lectura: actas que esperan a que se renueve la cuota gratuita de la IA.

Solo se guarda el TEXTO del acta (nunca el PDF). Cuando la aplicación se abre y hay cuota, un proceso en
segundo plano lee las actas de la cola una por una y las deja en Revisión (o publicadas, si así se pidió).
"""
import hashlib
import threading
import time

import almacen
import extractor
import ia

_candado = threading.Lock()
ESTADO = {"hilo": None, "hilo_rec": None, "ultima_revision": 0.0, "pausa_hasta": 0.0, "procesadas": 0,
          "ultimo_error": "", "trabajando_en": "", "preparando": []}
RESULTADOS = []  # [{momento, archivo, quien, tipo, mensaje}] lo más reciente al final (máximo 200)


def _resultado(archivo: str, quien: str, tipo: str, mensaje: str) -> None:
    RESULTADOS.append({"momento": time.time(), "archivo": archivo, "quien": quien, "tipo": tipo, "mensaje": mensaje})
    del RESULTADOS[:-200]
REVISAR_CADA = 600      # segundos entre revisiones automáticas de la cola
PAUSA_SIN_CUOTA = 3600  # si se acabó la cuota, esperar al menos una hora antes de reintentar


def trabajando() -> bool:
    return any(h is not None and h.is_alive() for h in (ESTADO["hilo"], ESTADO["hilo_rec"]))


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
                _resultado(item["archivo"], item["subido_por"] or "", "cola",
                           "Se acabó la cuota gratuita de la IA de hoy. Quedó en la cola de lectura y se leerá sola "
                           "cuando se renueve.")
                break
            except Exception as e:  # el acta queda en la cola con el error; después de 3 intentos se deja
                almacen.error_en_cola(item["id"], str(e))
                ESTADO["ultimo_error"] = f"{item['archivo']}: {e}"
                _resultado(item["archivo"], item["subido_por"] or "", "error",
                           f"{e} (se reintentará{' una vez más' if item['intentos'] >= 1 else ''})"
                           if item["intentos"] < 2 else f"{e} (se dejó de intentar)")
                continue
            estado = "publicada" if item["publicar"] else "borrador"
            almacen.guardar_acta(item["archivo"], res, item["subido_por"] or "", item["huella"], estado)
            almacen.quitar_de_cola(item["id"])
            almacen.registrar(item["subido_por"] or "cola", "Cargó acta",
                              f"{item['archivo']} · {res['canton']} · {len(res['acuerdos'])} acuerdos · "
                              f"{'publicada' if item['publicar'] else 'pendiente de revisión'}")
            _resultado(item["archivo"], item["subido_por"] or "", "ok",
                       f"{len(res['acuerdos'])} acuerdos · {len(res.get('asistencia', []))} en la asistencia · "
                       f"{res['canton']}{(' · ' + res['fecha']) if res.get('fecha') else ''}"
                       f"{'' if item['publicar'] else ' · quedó en Revisión'}")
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


def _recibir(archivos: list, canton_dado: str, quien: str, publicar: bool, solo_asis: bool, terminos: list) -> None:
    """En el servidor: saca el texto de cada archivo, lo deja en la cola y luego lee la cola con la IA.
    Sigue trabajando aunque la persona cierre la página o se apague su pantalla."""
    for nombre, datos in archivos:
        ESTADO["preparando"].append(nombre)
        try:
            huella = hashlib.sha256(datos).hexdigest()
            previa = almacen.acta_por_huella(huella)
            if previa and solo_asis:
                try:
                    lista = extractor.solo_asistencia(nombre, datos)
                    n_p = almacen.guardar_asistencia(previa["id"], lista) if lista else 0
                    almacen.registrar(quien, "Agregó asistencia a un acta", f"{nombre} · {n_p} personas")
                    _resultado(nombre, quien, "ok" if n_p else "aviso",
                               f"Ya estaba cargada: se agregó la asistencia ({n_p} personas)" if n_p else
                               "Ya estaba cargada y no se encontró lista de asistencia")
                except Exception as e:
                    _resultado(nombre, quien, "error", str(e))
                continue
            if not previa:
                en_cola = almacen.cola_df()
                if len(en_cola) and huella in set(en_cola.huella):
                    _resultado(nombre, quien, "aviso", "Es el mismo archivo que otra acta que ya está en proceso. "
                                                       "No se volvió a agregar.")
                    continue
            if previa:
                almacen.registrar(quien, "Intentó cargar un acta repetida", nombre)
                _resultado(nombre, quien, "aviso", f"Ya se había cargado antes ({previa['canton']}). No se volvió a "
                                                   "procesar.")
                continue
            try:
                texto = extractor.extraer_texto(nombre, datos)
            except ia.CuotaAgotada:
                _resultado(nombre, quien, "error", "Es un escaneo y la IA ya no tiene cuota hoy para leerlo. "
                                                   "Vuelva a subirlo mañana.")
                continue
            except Exception as e:
                _resultado(nombre, quien, "error", str(e))
                continue
            if len("".join(texto.split())) < 200:
                _resultado(nombre, quien, "error", "No se encontró texto en el archivo.")
                continue
            almacen.encolar(nombre, texto, canton_dado, huella, quien, publicar)
        finally:
            ESTADO["preparando"].remove(nombre)
        del datos
    ESTADO["pausa_hasta"] = 0.0
    if not ia.cuota_agotada_hoy():
        _procesar(terminos)
    else:
        for item in almacen.cola_siguientes():
            if item["subido_por"] == quien:
                _resultado(item["archivo"], quien, "cola", "Se acabó la cuota gratuita de la IA de hoy. Quedó en la "
                                                         "cola de lectura y se leerá sola cuando se renueve.")


def recibir(archivos: list, canton_dado: str, quien: str, publicar: bool, solo_asis: bool, terminos: list) -> None:
    """Recibe los archivos [(nombre, bytes)] y los procesa en segundo plano. Vuelve de inmediato."""
    previo = ESTADO["hilo_rec"]

    def trabajo():
        if previo is not None and previo.is_alive():  # si ya hay una carga en curso, espera su turno
            previo.join()
        _recibir(archivos, canton_dado, quien, publicar, solo_asis, terminos)
    hilo = threading.Thread(target=trabajo, daemon=True, name="carga-actas")
    ESTADO["hilo_rec"] = hilo
    hilo.start()
