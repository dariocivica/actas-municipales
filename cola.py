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
ESTADO = {"lotes": {}, "hilo": None, "hilo_rec": None, "ultima_revision": 0.0, "pausa_hasta": 0.0, "procesadas": 0,
          "ultimo_error": "", "trabajando_en": "", "preparando": []}
RESULTADOS = []  # [{momento, archivo, quien, tipo, mensaje}] lo más reciente al final (máximo 200)


def _resultado(archivo: str, quien: str, tipo: str, mensaje: str) -> None:
    RESULTADOS.append({"momento": time.time(), "archivo": archivo, "quien": quien, "tipo": tipo, "mensaje": mensaje})
    del RESULTADOS[:-200]
REVISAR_CADA = 600      # segundos entre revisiones automáticas de la cola
PAUSA_SIN_CUOTA = 3600  # si se acabó la cuota, esperar al menos una hora antes de reintentar


def trabajando() -> bool:
    return any(h is not None and h.is_alive() for h in (ESTADO["hilo"], ESTADO["hilo_rec"]))


def _leer_con_espera(item: dict, terminos: list) -> dict:
    """Lee un acta con la IA. Si se alcanzó el límite por minuto, espera y reintenta (hasta ~8 minutos)."""
    for _ in range(8):
        try:
            return extractor.procesar_texto(item["archivo"], item["texto"], terminos, item["canton_dado"] or "")
        except ia.LimiteMinuto:
            ESTADO["trabajando_en"] = f"{item['archivo']} (esperando el límite por minuto de la IA)"
            time.sleep(60)
            ESTADO["trabajando_en"] = item["archivo"]
    raise ia.LimiteMinuto("La IA siguió ocupada varios minutos.")


def _procesar(terminos: list) -> None:
    with _candado:
        for _pasada in range(3):  # las que fallan se reintentan en la siguiente pasada (máximo 3 intentos)
            items = almacen.cola_siguientes()
            if not items:
                break
            avanzo = False
            for item in items:
                if almacen.acta_por_huella(item["huella"]):  # ya se cargó por otro lado
                    almacen.quitar_de_cola(item["id"])
                    continue
                ESTADO["trabajando_en"] = item["archivo"]
                try:
                    res = _leer_con_espera(item, terminos)
                except ia.CuotaAgotada:
                    ESTADO["pausa_hasta"] = time.time() + PAUSA_SIN_CUOTA
                    for resto in almacen.cola_siguientes():
                        _resultado(resto["archivo"], resto["subido_por"] or "", "cola",
                                   "Se acabó la cuota gratuita de la IA de hoy. Quedó en la cola de lectura y se "
                                   "leerá sola cuando se renueve.")
                    ESTADO["trabajando_en"] = ""
                    return
                except Exception as e:  # queda en la cola con el error; después de 3 intentos se deja
                    almacen.error_en_cola(item["id"], str(e))
                    ESTADO["ultimo_error"] = f"{item['archivo']}: {e}"
                    final = item["intentos"] >= 2
                    _resultado(item["archivo"], item["subido_por"] or "", "error" if final else "reintento",
                               f"{e} (se dejó de intentar: revíselo en la cola de lectura)" if final else
                               f"{e} (se volverá a intentar)")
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
                avanzo = True
                time.sleep(3)  # una pequeña pausa entre actas ayuda a no chocar con el límite por minuto
            if not avanzo:
                break
        for resto in almacen.cola_siguientes():  # lo que no se pudo leer queda esperando, con aviso claro
            _resultado(resto["archivo"], resto["subido_por"] or "", "cola",
                       "No se pudo leer todavía (la IA estaba ocupada o hubo un error). Quedó en la cola de lectura "
                       "y se reintentará automáticamente.")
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


def avance_lote(quien: str):
    """{total, leidas, avisos, errores, en_cola, faltan, detalle:[último resultado por archivo]} de la última tanda."""
    lote = ESTADO["lotes"].get(quien)
    if not lote:
        return None
    ultimo = {}
    for r in RESULTADOS:
        if r["quien"] == quien and r["momento"] >= lote["inicio"] - 1 and r["archivo"] in lote["nombres"]:
            ultimo[r["archivo"]] = r
    tipos = [r["tipo"] for r in ultimo.values()]
    leidas, avisos = tipos.count("ok"), tipos.count("aviso")
    errores, en_cola = tipos.count("error"), tipos.count("cola")
    hechas = leidas + avisos + errores + en_cola
    return {"total": lote["total"], "leidas": leidas, "avisos": avisos, "errores": errores, "en_cola": en_cola,
            "faltan": max(lote["total"] - hechas, 0), "inicio": lote["inicio"], "activo": lote.get("activo"),
            "detalle": sorted(ultimo.values(), key=lambda r: -r["momento"])}


def recibir(archivos: list, canton_dado: str, quien: str, publicar: bool, solo_asis: bool, terminos: list) -> None:
    """Recibe los archivos [(nombre, bytes)] y los procesa en segundo plano. Vuelve de inmediato."""
    previo = ESTADO["hilo_rec"]
    lote = ESTADO["lotes"].get(quien)
    if lote and lote.get("activo"):  # se suman a la tanda que ya está en curso
        lote["total"] += len(archivos)
        lote["nombres"] += [n for n, _ in archivos]
    else:
        ESTADO["lotes"][quien] = {"total": len(archivos), "inicio": time.time(), "nombres": [n for n, _ in archivos],
                                  "activo": True}

    def trabajo():
        if previo is not None and previo.is_alive():  # si ya hay una carga en curso, espera su turno
            previo.join()
        try:
            _recibir(archivos, canton_dado, quien, publicar, solo_asis, terminos)
        finally:
            if ESTADO["hilo_rec"] is threading.current_thread() and quien in ESTADO["lotes"]:
                ESTADO["lotes"][quien]["activo"] = False
    hilo = threading.Thread(target=trabajo, daemon=True, name="carga-actas")
    ESTADO["hilo_rec"] = hilo
    hilo.start()
