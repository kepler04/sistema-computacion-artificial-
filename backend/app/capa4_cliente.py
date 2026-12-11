"""Cliente del servicio de la Capa 4 (contrato del documento «Capa 4 — arquitectura e interfaces para integración»).

POST {CAPA4_URL}/analizar   {doc_id, image_jpeg_b64, sha256_original, opciones, devolver_mascara, preproceso}
GET  {CAPA4_URL}/salud      {ok, device}
GET  {CAPA4_URL}/version    {model_version, calibration}

sha256_original que se envía es el del JPEG que viaja (la Capa 4 lo recalcula sobre esos bytes); el hash del
archivo capturado se conserva aparte en la Capa 5. Si no hubo conversión, ambos coinciden.
"""
import base64

import httpx

from .config import config

MODOS = ('rescore', 'filter', 'none')


class ErrorServicio(Exception):
    """La Capa 4 no respondió o respondió algo fuera del contrato (reintentable)."""


def normalizar_opciones(op: dict | None) -> dict:
    """Solo modo_contexto, alpha en [0,3; 0,7] y fpr_objetivo; cualquier otro parámetro se ignora (contrato)."""
    op = dict(op or {})
    salida = {}
    modo = op.get('modo_contexto')
    salida['modo_contexto'] = modo if modo in MODOS else 'rescore'
    try:
        alpha = float(op.get('alpha', 0.5))
    except (TypeError, ValueError):
        alpha = 0.5
    salida['alpha'] = round(min(0.7, max(0.3, alpha)), 3)
    salida['fpr_objetivo'] = 0.05     # hoy solo hay un umbral calibrado (FPR 5 %)
    return salida


def analizar(doc_id: str, jpeg: bytes, sha256_jpeg: str, opciones: dict, preproceso: dict | None) -> dict:
    cuerpo = {
        'doc_id': doc_id,
        'image_jpeg_b64': base64.b64encode(jpeg).decode('ascii'),
        'sha256_original': sha256_jpeg,
        'opciones': opciones,
        'devolver_mascara': True,
        'preproceso': {k: preproceso.get(k) for k in ('recorte', 'enderezado', 'reescalado')} if preproceso else None,
    }
    try:
        r = httpx.post(f'{config.capa4_url}/analizar', json=cuerpo, timeout=config.capa4_timeout_s)
    except httpx.HTTPError as e:
        raise ErrorServicio(f'no se pudo contactar a la Capa 4 en {config.capa4_url}: {e}') from e
    if r.status_code != 200:
        raise ErrorServicio(f'la Capa 4 respondió HTTP {r.status_code}: {r.text[:300]}')
    try:
        rep = r.json()
    except ValueError as e:
        raise ErrorServicio('la Capa 4 devolvió una respuesta que no es JSON') from e
    if rep.get('decision') not in ('REVISAR', 'SIN_EVIDENCIA', 'ERROR'):
        raise ErrorServicio(f'respuesta fuera del contrato (decision={rep.get("decision")!r})')
    return rep


def salud() -> dict:
    try:
        s = httpx.get(f'{config.capa4_url}/salud', timeout=10).json()
        v = httpx.get(f'{config.capa4_url}/version', timeout=10).json()
        return {'ok': bool(s.get('ok')), 'device': s.get('device'), 'model_version': v.get('model_version'),
                'calibration': v.get('calibration'), 'url': config.capa4_url}
    except Exception as e:
        return {'ok': False, 'error': str(e), 'url': config.capa4_url}
