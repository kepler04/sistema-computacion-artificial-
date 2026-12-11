"""Capa 4 SIMULADA · solo para desarrollar y probar las capas 1-3, 5 y 6 sin GPU ni pesos.

Cumple el mismo contrato HTTP que capa4.api (POST /analizar, GET /salud, GET /version) y las mismas reglas de
error, pero sus regiones y puntuaciones son INVENTADAS (deterministas a partir del hash de la imagen).
Su model_version empieza por SIMULADA para que nunca se confunda con un veredicto real.
uvicorn app:app --port 8000

Boletas de la demo: si el SHA-256 de la imagen está en sistema/demo/verdad.json (lo escribe
backend/app/demo_tickets.py), marca las zonas que de verdad se alteraron, con puntuación alta, en lugar de zonas al
azar; a las auténticas les da como mucho alguna región débil por debajo del umbral. Así la demo muestra el flujo con
cajas que caen donde corresponde. Sigue siendo una simulación: con la Capa 4 real las cajas las pone el modelo.
CAPA4_SIM_VERDAD cambia la ruta de ese archivo.
"""
import base64
import hashlib
import io
import json
import os
import random
import time
from pathlib import Path

import numpy as np
from fastapi import FastAPI
from PIL import Image, ImageFilter
from pydantic import BaseModel

MODEL_VERSION = 'SIMULADA-no-usar-para-resultados'
CAL = {'temperature': 0.9, 'pixel_threshold': 0.65, 'doc_threshold_fpr5': 0.895, 'doc_threshold_fpr3': None,
       'modulo1': {'sharpness_min': 150.0, 'noise_max': None}}

app = FastAPI(title='Capa 4 SIMULADA', version='0.0.0')
RUTA_VERDAD = Path(os.environ.get('CAPA4_SIM_VERDAD', Path(__file__).resolve().parent.parent / 'demo' / 'verdad.json'))
_verdad_cache = {'mtime': None, 'datos': {}}


def verdad_de(sha: str) -> dict | None:
    """Lo que se alteró en una boleta de la demo (se relee si el archivo cambia)."""
    try:
        mtime = RUTA_VERDAD.stat().st_mtime
    except OSError:
        return None
    if mtime != _verdad_cache['mtime']:
        try:
            _verdad_cache['datos'] = json.loads(RUTA_VERDAD.read_text(encoding='utf-8'))
            _verdad_cache['mtime'] = mtime
        except (OSError, ValueError):
            return None
    return _verdad_cache['datos'].get(sha)


class Peticion(BaseModel):
    doc_id: str
    image_jpeg_b64: str
    sha256_original: str | None = None
    opciones: dict | None = None
    devolver_mascara: bool = False


@app.get('/salud')
def salud():
    return {'ok': True, 'device': 'simulada'}


@app.get('/version')
def version():
    return {'model_version': MODEL_VERSION, 'calibration': CAL}


def _error(base, codigo, msg, t0):
    return {**base, 'decision': 'ERROR', 'error': {'codigo': codigo, 'mensaje': msg}, 'tiempo_ms': int((time.time() - t0) * 1000)}


@app.post('/analizar')
def analizar(p: Peticion):
    t0 = time.time()
    base = {'doc_id': p.doc_id, 'model_version': MODEL_VERSION, 'final_decision': 'HUMANA'}
    try:
        b = base64.b64decode(p.image_jpeg_b64)
    except Exception:
        return _error(base, 'ERROR_ENTRADA', 'base64 inválido', t0)
    if not b or len(b) > 25 * 1024 * 1024:
        return _error(base, 'ERROR_ENTRADA', 'tamaño inválido', t0)
    sha = hashlib.sha256(b).hexdigest()
    if p.sha256_original and p.sha256_original != sha:
        return _error(base, 'ERROR_ENTRADA', 'el SHA-256 no coincide con el declarado', t0)
    if b[:2] != b'\xff\xd8':
        return _error(base, 'ERROR_ENTRADA', 'no es JPEG (la Capa 3 debe convertir PNG/PDF a JPEG 95)', t0)
    img = Image.open(io.BytesIO(b)).convert('L')
    W, H = img.size
    if max(W, H) > 4000:
        return _error(base, 'ERROR_ENTRADA', 'lado mayor de 4000 px; la Capa 3 debe reducir', t0)

    op = p.opciones or {}
    modo = op.get('modo_contexto', 'rescore') if op.get('modo_contexto') in ('rescore', 'filter', 'none') else 'rescore'
    alpha = min(0.7, max(0.3, float(op.get('alpha', 0.5))))
    g = np.asarray(img, np.float32)
    lap = np.asarray(img.filter(ImageFilter.FIND_EDGES), np.float32)
    sharp = float(lap.var())
    capture = {'jpeg_quality_est': 95.0, 'bag_residual': 1.05, 'sharpness_lapvar': sharp,
               'noise_std': float(np.std(g - np.asarray(img.filter(ImageFilter.GaussianBlur(1)), np.float32))),
               'illum_mean': float(g.mean()), 'illum_range': float(np.percentile(g, 95) - np.percentile(g, 5)),
               'height': H, 'width': W, 'captura_degradada': sharp < 150}

    rng = random.Random(sha)                     # determinista: la misma imagen da el mismo resultado

    def caja_al_azar():
        w, h = rng.randint(max(8, W // 20), max(16, W // 6)), rng.randint(max(8, H // 60), max(12, H // 25))
        return rng.randint(0, max(0, W - w)), rng.randint(0, max(0, H - h)), w, h

    verdad = verdad_de(sha)
    candidatas = []                              # (x, y, w, h, ffdn, ctx)
    if verdad is not None:                       # boleta de la demo: las zonas alteradas de verdad
        for x, y, w, h in verdad.get('regiones', []):
            candidatas.append((x, y, w, h, round(rng.uniform(0.91, 0.99), 3), round(rng.uniform(0.35, 0.85), 3)))
        for _ in range(rng.choice([0, 0, 1])):   # a veces, una falsa alarma débil
            candidatas.append((*caja_al_azar(), round(rng.uniform(0.66, 0.82), 3), round(rng.uniform(0.0, 0.25), 3)))
    else:
        for _ in range(rng.choice([0, 0, 1, 1, 2, 3, 5])):
            candidatas.append((*caja_al_azar(), round(rng.uniform(0.66, 0.995), 3), round(rng.uniform(0.0, 0.9), 3)))

    mask = np.zeros((H, W), np.uint8)
    regions = []
    for x, y, w, h, ffdn, ctx in candidatas:
        x, y = max(0, min(int(x), W - 1)), max(0, min(int(y), H - 1))
        w, h = max(1, min(int(w), W - x)), max(1, min(int(h), H - y))
        if modo == 'filter' and ctx < 0.1:
            continue
        mask[y:y + h, x:x + w] = 1
        score = round((1 - alpha) * ffdn + alpha * ctx, 3) if modo == 'rescore' else ffdn
        regions.append({'bbox': [x, y, w, h], 'area': w * h, 'score': score, 'ffdn': ffdn, 'ctx': ctx})
    regions.sort(key=lambda r: -r['score'])
    doc_score = max((r['ffdn'] for r in regions), default=0.0)
    time.sleep(rng.uniform(0.3, 1.2))            # latencia aproximada de la Capa 4 en GPU
    rep = {**base, 'sha256_original': sha,
           'calibration': {'temperature': 0.9, 'pixel_threshold': 0.65, 'doc_threshold_fpr5': 0.895,
                           'doc_threshold_aplicado': 0.895},
           'capture': capture, 'compression_chain': [100], 'doc_score': doc_score,
           'decision': 'REVISAR' if doc_score >= 0.895 else 'SIN_EVIDENCIA',
           'n_regions': len(regions), 'regions': regions[:20],
           'context_module': {'fusion': 'late', 'mode': modo, 'alpha': alpha if modo == 'rescore' else None,
                              'zcut': 0.1 if modo == 'filter' else None,
                              'max_region_ctx': max((r['ctx'] for r in regions), default=None)},
           'dct_aproximada': False, 'tiempo_ms': int((time.time() - t0) * 1000)}
    if p.devolver_mascara:
        buf = io.BytesIO()
        Image.fromarray(mask * 255).save(buf, format='PNG')
        rep['mascara_png_b64'] = base64.b64encode(buf.getvalue()).decode()
    return rep
