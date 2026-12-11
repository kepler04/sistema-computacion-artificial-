"""Capa 5 · persistencia y auditoría.

Guarda el JSON de la Capa 4 completo (no solo la decisión) junto con su model_version y la máscara PNG,
y escribe una línea de auditoría por evento. Sin model_version un veredicto no es auditable.
"""
import base64
import logging

from sqlalchemy.orm import Session

from . import capa1_2_ingesta as almacen
from .models import Analisis, Documento, EventoAuditoria, ahora

log = logging.getLogger('sistema.auditoria')


def auditar(db: Session, documento_id: int | None, evento: str, **detalle) -> None:
    db.add(EventoAuditoria(documento_id=documento_id, evento=evento, detalle=detalle or None))
    log.info('%s doc=%s %s', evento, documento_id, detalle)


def asignar_doc_id(doc: Documento) -> None:
    """doc_id legible y único: CP-<año>-<id con 6 dígitos>. Requiere que el documento ya tenga id (flush)."""
    doc.doc_id = f'CP-{doc.creado_en.year if doc.creado_en else ahora().year}-{doc.id:06d}'


def guardar_analisis(db: Session, doc: Documento, rep: dict) -> Analisis:
    rep = dict(rep)
    mascara_b64 = rep.pop('mascara_png_b64', None)
    an = Analisis(
        documento_id=doc.id,
        model_version=rep.get('model_version'),
        decision=rep.get('decision', 'ERROR'),
        doc_score=rep.get('doc_score'),
        umbral_aplicado=(rep.get('calibration') or {}).get('doc_threshold_aplicado'),
        captura_degradada=(rep.get('capture') or {}).get('captura_degradada'),
        n_regiones=rep.get('n_regions'),
        tiempo_ms=rep.get('tiempo_ms'),
        informe=rep,
    )
    db.add(an)
    db.flush()
    if mascara_b64:
        an.ruta_mascara = almacen.guardar(f'mascaras/{doc.id}/{an.id}.png', base64.b64decode(mascara_b64))
    return an
