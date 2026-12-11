"""Hilo que lee el texto de cada boleta (OCR), comprueba sus cuentas y consulta al emisor, en segundo plano.

Va aparte de la cola de la Capa 4: no la retrasa y un fallo aquí nunca afecta al análisis. Toma de a un documento
sin lectura (la fila de lecturas_texto hace de cerrojo) y guarda el resultado, que el detalle muestra cuando está.
"""
import logging
import os
import threading
import time

from sqlalchemy import delete, select

from . import emisor, lectura_texto
from .config import config
from .db import sesion
from .models import LEYENDO, LISTA, Documento, LecturaTexto

log = logging.getLogger('sistema.lector')


def _siguiente() -> int | None:
    with sesion() as s:
        doc_id = s.scalars(select(Documento.id).outerjoin(LecturaTexto)
                           .where(LecturaTexto.documento_id.is_(None), Documento.ruta_jpeg.is_not(None))
                           .order_by(Documento.id).limit(1)).first()
        if doc_id is None:
            return None
        s.add(LecturaTexto(documento_id=doc_id, estado=LEYENDO, motor=lectura_texto.MOTOR))
    return doc_id


def leer_documento(doc_id: int) -> str:
    with sesion() as s:
        ruta = os.path.join(config.almacen_dir, s.get(Documento, doc_id).ruta_jpeg)
    t = time.perf_counter()
    try:
        with open(ruta, 'rb') as f:
            lineas = lectura_texto.leer(f.read())
        campos = lectura_texto.campos(lineas)
        cuentas = lectura_texto.cuentas(campos)
        consulta = emisor.consultar(campos)
        estado, error = LISTA, None
    except Exception as e:      # una boleta ilegible no debe parar el hilo
        log.exception('no se pudo leer el texto del documento %s', doc_id)
        lineas = campos = cuentas = consulta = None
        estado, error = 'ERROR', str(e)[:500]
    with sesion() as s:
        lec = s.get(LecturaTexto, doc_id)
        lec.estado, lec.error = estado, error
        lec.lineas, lec.campos, lec.cuentas, lec.emisor = lineas, campos, cuentas, consulta
        lec.segundos = round(time.perf_counter() - t, 2)
    return estado


def bucle(parar: threading.Event) -> None:
    with sesion() as s:     # lo que quedó a medias al apagar se vuelve a leer
        s.execute(delete(LecturaTexto).where(LecturaTexto.estado == LEYENDO))
    log.info('lector de texto activo (%s)', lectura_texto.MOTOR)
    while not parar.is_set():
        try:
            doc_id = _siguiente()
            if doc_id is None:
                parar.wait(2)
                continue
            log.info('texto del documento %s -> %s', doc_id, leer_documento(doc_id))
        except Exception:
            log.exception('fallo inesperado en el lector de texto')
            parar.wait(5)


def iniciar_hilo() -> threading.Event | None:
    if not lectura_texto.disponible():
        log.warning('rapidocr_onnxruntime no está instalado: no se leerá el texto de las boletas')
        return None
    parar = threading.Event()
    threading.Thread(target=bucle, args=(parar,), name='lector-texto', daemon=True).start()
    return parar
