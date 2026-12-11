"""Servicio HTTP de la Capa 4.  uvicorn capa4.api:app --host 0.0.0.0 --port 8000
POST /analizar  {doc_id, image_jpeg_b64, sha256_original?, opciones?}  ->  JSON de veredicto (+ mascara_png_b64 si se pide)
GET  /salud     GET /version"""
import base64, io, os
from fastapi import FastAPI
from pydantic import BaseModel
import cv2, numpy as np
from .pipeline import Capa4

app = FastAPI(title='Capa 4 · núcleo de análisis', version='1.0.0')
_c4 = None
def _get():
    global _c4
    if _c4 is None: _c4 = Capa4()
    return _c4

class Peticion(BaseModel):
    doc_id: str
    image_jpeg_b64: str
    sha256_original: str | None = None
    opciones: dict | None = None
    devolver_mascara: bool = False

@app.get('/salud')
def salud(): return {'ok': True, 'device': str(_get().device)}

@app.get('/version')
def version(): c = _get(); return {'model_version': c.cfg['model_version'], 'calibration': c.cfg['calibracion_valores']}

@app.post('/analizar')
def analizar(p: Peticion):
    rep = _get().analizar(base64.b64decode(p.image_jpeg_b64), p.doc_id, p.sha256_original, p.opciones, devolver_mascara=p.devolver_mascara)
    m = rep.pop('_mascara', None)
    if m is not None:
        ok, png = cv2.imencode('.png', m); rep['mascara_png_b64'] = base64.b64encode(png.tobytes()).decode()
    return rep
