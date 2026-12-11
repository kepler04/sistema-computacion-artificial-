"""Cola de análisis: la Capa 4 es síncrona (una petición a la vez por proceso), así que la ingesta no la llama
directamente; deja el documento EN_COLA y este consumidor lo envía. La cola vive en la propia tabla
documentos (SELECT ... FOR UPDATE SKIP LOCKED en PostgreSQL), sin Redis ni RabbitMQ.

Se ejecuta como hilo dentro del backend (WORKER_ACTIVO=1) o como proceso aparte:  python -m app.worker
"""
import logging
import threading
import time

from sqlalchemy import select, update

from . import capa1_2_ingesta as almacen
from . import capa4_cliente, capa5_persistencia as c5
from .config import config
from .db import sesion
from .models import ANALIZADO, ANALIZANDO, EN_COLA, ERROR, Documento

log = logging.getLogger('sistema.worker')


def recuperar_interrumpidos() -> int:
    """Al arrancar: lo que quedó ANALIZANDO por una caída vuelve a la cola, salvo que ya agotara sus intentos
    (un documento que tumba el proceso no debe reencolarse para siempre)."""
    with sesion() as db:
        agotados = db.execute(
            update(Documento).where(Documento.estado == ANALIZANDO, Documento.intentos >= config.max_intentos)
            .values(estado=ERROR, ultimo_error={'codigo': 'INTERRUMPIDO',
                                                'mensaje': 'el análisis se interrumpió en todos los intentos'})
        ).rowcount or 0
        r = db.execute(update(Documento).where(Documento.estado == ANALIZANDO).values(estado=EN_COLA))
        if agotados:
            log.warning('%s documentos interrumpidos agotaron sus intentos y quedan como no analizables', agotados)
        return (r.rowcount or 0) + agotados


def _tomar_siguiente() -> int | None:
    with sesion() as db:
        doc = db.execute(
            select(Documento).where(Documento.estado == EN_COLA).order_by(Documento.id)
            .limit(1).with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if doc is None:
            return None
        doc.estado = ANALIZANDO
        doc.intentos += 1
        c5.auditar(db, doc.id, 'ENVIADO_CAPA4', intento=doc.intentos, sha256_jpeg=doc.sha256_jpeg,
                   opciones=doc.opciones)
        return doc.id


def procesar(doc_id: int) -> str:
    """Envía un documento a la Capa 4 y guarda el resultado. Devuelve el estado final."""
    with sesion() as db:
        doc = db.get(Documento, doc_id)
        jpeg = almacen.leer(doc.ruta_jpeg)
        datos = (doc.doc_id, doc.sha256_jpeg, doc.opciones or {}, doc.preproceso, doc.intentos)
    nombre, sha_jpeg, opciones, pre, intentos = datos

    try:
        rep = capa4_cliente.analizar(nombre, jpeg, sha_jpeg, opciones, pre)
    except capa4_cliente.ErrorServicio as e:
        with sesion() as db:
            doc = db.get(Documento, doc_id)
            doc.ultimo_error = {'codigo': 'ERROR_SERVICIO', 'mensaje': str(e)}
            definitivo = intentos >= config.max_intentos
            doc.estado = ERROR if definitivo else EN_COLA
            c5.auditar(db, doc.id, 'ERROR_SERVICIO', mensaje=str(e), intento=intentos, definitivo=definitivo)
        log.warning('Capa 4 no disponible (%s), intento %s/%s', e, intentos, config.max_intentos)
        time.sleep(min(30, 2 ** intentos))
        return ERROR if definitivo else EN_COLA

    with sesion() as db:
        doc = db.get(Documento, doc_id)
        if rep['decision'] == 'ERROR':
            codigo = (rep.get('error') or {}).get('codigo', 'ERROR_MODELO')
            reintentar = codigo == 'ERROR_MODELO' and intentos < config.max_intentos
            doc.ultimo_error = rep.get('error')
            if reintentar:
                doc.estado = EN_COLA
                c5.auditar(db, doc.id, 'ERROR_CAPA4', codigo=codigo, intento=intentos, reintento=True)
                return EN_COLA
            an = c5.guardar_analisis(db, doc, rep)
            doc.estado = ERROR
            c5.auditar(db, doc.id, 'ERROR_CAPA4', codigo=codigo, analisis_id=an.id,
                       mensaje=(rep.get('error') or {}).get('mensaje'))
            return ERROR

        an = c5.guardar_analisis(db, doc, rep)
        doc.estado = ANALIZADO
        doc.ultimo_error = None
        # misma línea que el registro de la Capa 4: doc_id, sha256, model_version, decision, doc_score, tiempo_ms
        c5.auditar(db, doc.id, 'ANALIZADO', analisis_id=an.id, doc_id=doc.doc_id,
                   sha256=rep.get('sha256_original'), model_version=rep.get('model_version'),
                   decision=rep.get('decision'), doc_score=rep.get('doc_score'), tiempo_ms=rep.get('tiempo_ms'))
        return ANALIZADO


def fallo_inesperado(doc_id: int, exc: Exception) -> str:
    """Un error que no es de la Capa 4 (archivo ausente, máscara corrupta, fallo de base de datos...). Sin esto el
    documento quedaba ANALIZANDO para siempre. Se reintenta como cualquier otro fallo y al final queda en ERROR."""
    with sesion() as db:
        doc = db.get(Documento, doc_id)
        if doc is None:
            return ERROR
        definitivo = doc.intentos >= config.max_intentos
        doc.estado = ERROR if definitivo else EN_COLA
        doc.ultimo_error = {'codigo': 'ERROR_INTERNO', 'mensaje': f'{type(exc).__name__}: {exc}'[:500]}
        c5.auditar(db, doc.id, 'ERROR_INTERNO', mensaje=doc.ultimo_error['mensaje'], intento=doc.intentos,
                   definitivo=definitivo)
        return doc.estado


def bucle(parar: threading.Event | None = None) -> None:
    parar = parar or threading.Event()
    n = recuperar_interrumpidos()
    if n:
        log.info('%s documentos interrumpidos vuelven a la cola', n)
    log.info('worker de análisis activo contra %s', config.capa4_url)
    while not parar.is_set():
        try:
            doc_id = _tomar_siguiente()
            if doc_id is None:
                parar.wait(config.worker_espera_s)
                continue
            try:
                estado = procesar(doc_id)
            except Exception as e:
                log.exception('fallo inesperado al procesar el documento %s', doc_id)
                estado = fallo_inesperado(doc_id, e)
                parar.wait(2)
            log.info('documento %s -> %s', doc_id, estado)
        except Exception:  # el worker nunca debe morir por un documento
            log.exception('fallo inesperado en el worker')
            parar.wait(5)


def iniciar_hilo() -> threading.Event:
    parar = threading.Event()
    threading.Thread(target=bucle, args=(parar,), name='worker-capa4', daemon=True).start()
    return parar


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(name)s %(levelname)s %(message)s')
    from .db import crear_tablas
    crear_tablas()
    bucle()
