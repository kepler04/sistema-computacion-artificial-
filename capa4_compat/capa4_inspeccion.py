"""Capa 4 + inspección de sus niveles internos, en el MISMO proceso y con el MISMO modelo cargado.

    cd sistema/capa4;  $env:PYTHONPATH = "..\\capa4_compat";  python -m uvicorn capa4_inspeccion:app --port 8000

No modifica el paquete de la Capa 4. Importa su servicio (capa4.api) tal cual, así que POST /analizar, GET /salud y
GET /version responden igual que siempre. Además:
  - POST /inspeccionar repite, paso a paso, las mismas funciones de la Capa 4 sobre un JPEG y devuelve cada nivel
    intermedio: captura, entradas de FFDN (mosaico, luminancia, DCT, QT, RGB normalizado), mosaicos, mapa de
    probabilidad por píxel, máscara cruda, contexto, regiones, tiempos por etapa, memoria de GPU y, si se manda la
    máscara de referencia, las métricas F1, IoU, precisión y recobrado. Sirve para auditar y explicar. NO cambia el
    veredicto, que sigue siendo el de /analizar.
  - Un cerrojo hace que las peticiones que usan la GPU vayan de una en una. Así la primera carga del modelo no se
    hace dos veces (el servicio original no tiene cerrojo, y con 4 GB se queda sin memoria) y una inspección no
    compite en memoria con un análisis.
"""
import asyncio
import base64
import io
import math
import time

import cv2
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt   # noqa: E402
import numpy as np                # noqa: E402
import torch                      # noqa: E402
from pydantic import BaseModel    # noqa: E402

from capa4.api import _get, app   # noqa: E402  (el servicio de la Capa 4, sin cambios)

_cerrojo = asyncio.Lock()
_CON_GPU = ('/analizar', '/inspeccionar', '/salud', '/version')


@app.middleware('http')
async def _de_a_uno(request, call_next):
    if request.url.path in _CON_GPU:
        async with _cerrojo:
            return await call_next(request)
    return await call_next(request)


class PeticionInspeccion(BaseModel):
    image_jpeg_b64: str
    opciones: dict | None = None
    mascara_referencia_png_b64: str | None = None


# ---------------------------------------------------------------- figuras
MAX_FIG = 900   # lado mayor de las figuras (las imágenes completas se reducen solo para mostrarlas)


def _png(arr: np.ndarray) -> str:
    ok, buf = cv2.imencode('.png', arr)
    return base64.b64encode(buf.tobytes()).decode()


def _reducir(img: np.ndarray, interp=cv2.INTER_AREA) -> np.ndarray:
    h, w = img.shape[:2]
    f = min(1.0, MAX_FIG / max(h, w))
    return img if f >= 1 else cv2.resize(img, (round(w * f), round(h * f)), interpolation=interp)


def _rgb(img_rgb: np.ndarray) -> str:
    """Fotos (documento, mosaicos, regiones) en JPEG 90: solo para mirarlas; el análisis usa el archivo original."""
    ok, buf = cv2.imencode('.jpg', cv2.cvtColor(_reducir(img_rgb), cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])
    return base64.b64encode(buf.tobytes()).decode()


def _gris(img: np.ndarray, interp=cv2.INTER_AREA) -> str:
    return _png(_reducir(np.clip(img, 0, 255).astype(np.uint8), interp))


def _color(valores: np.ndarray, vmin: float, vmax: float, cmap='magma', nan_gris=False, interp=cv2.INTER_AREA) -> str:
    v = (np.nan_to_num(valores, nan=vmin) - vmin) / max(vmax - vmin, 1e-9)
    rgba = (plt.get_cmap(cmap)(np.clip(v, 0, 1))[..., :3] * 255).astype(np.uint8)
    if nan_gris:
        rgba[np.isnan(valores)] = (221, 221, 221)
    return _rgb_desde(rgba, interp)


def _rgb_desde(rgb: np.ndarray, interp=cv2.INTER_AREA) -> str:
    return _png(cv2.cvtColor(_reducir(rgb, interp), cv2.COLOR_RGB2BGR))


def _fig_matplotlib(fig) -> str:
    b = io.BytesIO()
    fig.savefig(b, format='png', dpi=110, bbox_inches='tight', facecolor='white')
    plt.close(fig)
    return base64.b64encode(b.getvalue()).decode()


def _fig_qt(qt: np.ndarray) -> str:
    fig, ax = plt.subplots(figsize=(3.6, 3.6))
    ax.imshow(qt, cmap='gray', vmin=qt.min(), vmax=max(qt.max(), qt.min() + 1))
    for (i, j), v in np.ndenumerate(qt):
        ax.text(j, i, str(int(v)), ha='center', va='center', fontsize=8, color='white' if v < (qt.min() + qt.max()) / 2 else 'black')
    ax.set_xticks([]); ax.set_yticks([])
    return _fig_matplotlib(fig)


def _fig_histograma(norm: np.ndarray) -> str:
    fig, ax = plt.subplots(figsize=(4.6, 3.2))
    for c, (nombre, color) in enumerate((('R', '#C2262E'), ('G', '#3D7A57'), ('B', '#2F5D8A'))):
        ax.hist(norm[..., c].ravel(), bins=60, range=(-2.2, 2.7), histtype='step', color=color, label=nombre, linewidth=1.3)
    ax.set_xlabel('valor normalizado'); ax.set_ylabel('píxeles'); ax.legend(loc='upper left', fontsize=8)
    ax.spines[['top', 'right']].set_visible(False)
    return _fig_matplotlib(fig)


def _cajas(img_rgb: np.ndarray, cajas, color=(194, 38, 46), grosor=2, numeros=True) -> np.ndarray:
    out = img_rgb.copy()
    for i, (x, y, w, h) in enumerate(cajas, 1):
        cv2.rectangle(out, (x, y), (x + w - 1, y + h - 1), color, grosor)
        if numeros:
            cv2.rectangle(out, (x, max(0, y - 18)), (x + 18 + 8 * (i >= 10), y), color, -1)
            cv2.putText(out, str(i), (x + 4, y - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
    return out


def _metricas(pred: np.ndarray, ref: np.ndarray) -> dict:
    tp = int((pred & ref).sum()); fp = int((pred & ~ref).sum()); fn = int((~pred & ref).sum()); tn = int((~pred & ~ref).sum())
    p = tp / (tp + fp) if tp + fp else 0.0; r = tp / (tp + fn) if tp + fn else 0.0
    return {'TP': tp, 'FP': fp, 'FN': fn, 'TN': tn, 'precision': p, 'recall': r,
            'F1': 2 * p * r / (p + r) if p + r else 0.0, 'IoU': tp / (tp + fp + fn) if tp + fp + fn else 0.0,
            'GT_pixeles': int(ref.sum()), 'falsa_area_pct': 100.0 * fp / pred.size}


# ---------------------------------------------------------------- inspección
def inspeccionar(c, jpeg: bytes, opciones: dict | None, ref_png: bytes | None) -> dict:
    from core_data import dct_coefs_from_jpeg_bytes, decode_jpeg
    from core_modules import apply_late_fusion, context_for_predictions, contextual_anomaly, region_indicators, text_regions
    from core_torch import region_verdict
    from capa4.pipeline import MEAN, STD

    cfg, tiempos, fig = c.cfg, [], {}
    op = dict(opciones or {}); modo = op.get('modo_contexto', cfg['modo_contexto'])
    alpha = min(0.7, max(0.3, float(op.get('alpha', cfg['alpha'])))); zcut = float(op.get('zcut', cfg['zcut']))
    t = time.perf_counter()

    # 1. lectura y preparación: lo mismo que hace la Capa 4 (pasos 1 y 2)
    sha = c._validar(jpeg, None)
    rgb_p, dct_q, qtb, (H, W), jpegio_ok = c._decodificar(jpeg)
    Hp, Wp = rgb_p.shape[:2]
    coef, qt_archivo = dct_coefs_from_jpeg_bytes(jpeg)
    tiempos.append(('Lectura del JPEG, coeficientes DCT y tabla QT', time.perf_counter() - t)); t = time.perf_counter()

    # 2. captura (módulo 1) e inspecciones que NO entran al detector
    rgb = rgb_p[:H, :W]
    cap = c._modulo1(rgb, qtb)
    gris = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    bordes = cv2.Canny(gris, 80, 160)
    re95 = decode_jpeg(cv2.imencode('.jpg', cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes())
    residuo95 = np.abs(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR).astype(np.int16) - re95.astype(np.int16)).mean(2)
    captura = {
        'ancho': W, 'alto': H, 'megapixeles': round(W * H / 1e6, 4), 'bytes': len(jpeg), 'sha256_analizado': sha,
        'qt_procedencia': 'leída del archivo (coeficientes reales)' if jpegio_ok else 'estimada desde los marcadores (DCT aproximada)',
        'qt_min': int(np.asarray(qt_archivo).min()), 'qt_max': int(np.asarray(qt_archivo).max()),
        'calidad_jpeg_estimada': cap.get('jpeg_quality_est'),
        'luminancia_media': float(gris.mean()), 'contraste_desviacion': float(gris.std()),
        'nitidez_varianza_laplaciano': cap.get('sharpness_lapvar'), 'ruido_desviacion': cap.get('noise_std'),
        'residuo_rejilla_8x8': cap.get('bag_residual'),
        'residuo_mediana_absoluto': float(np.median(np.abs(gris.astype(np.int16) - cv2.medianBlur(gris, 3).astype(np.int16)))),
        'residuo_JPEG95_medio': float(residuo95.mean()), 'fraccion_bordes': float((bordes > 0).mean()),
        'iluminacion_media': cap.get('illum_mean'), 'iluminacion_rango': cap.get('illum_range'),
        'captura_degradada': cap.get('captura_degradada'),
    }
    fig['captura_rgb'] = _rgb(rgb)
    fig['captura_bordes'] = _gris(bordes)
    fig['captura_residuo95'] = _gris(residuo95 * 15)
    tiempos.append(('Inspección de la captura (módulo 1)', time.perf_counter() - t)); t = time.perf_counter()

    # 3. entradas que SÍ recibe FFDN y su recorrido en mosaicos
    norm = (rgb_p.astype(np.float32) / 255.0 - MEAN) / STD
    tile, overlap, max_side = cfg['tile'], cfg['overlap'], cfg['max_side']
    if max(Hp, Wp) <= max_side:
        mosaicos = [(0, 0, Wp, Hp)]
        union = f'imagen completa en una sola pasada (lado mayor {max(Hp, Wp)} ≤ {max_side} px)'
    else:
        paso = tile - overlap
        ys = sorted(set(list(range(0, max(1, Hp - tile + 1), paso)) + [max(0, Hp - tile)]))
        xs = sorted(set(list(range(0, max(1, Wp - tile + 1), paso)) + [max(0, Wp - tile)]))
        mosaicos = [(x, y, min(Wp, x + tile) - x, min(Hp, y + tile) - y) for y in ys for x in xs]
        union = f'promedio de logits donde los mosaicos se solapan ({overlap} px)'
    x0, y0, w0, h0 = mosaicos[0]
    m_rgb = rgb_p[y0:y0 + h0, x0:x0 + w0]
    ch, cw = coef.shape[:2]   # |coeficiente| x QT = magnitud de la DCT (lo que la cuantización dividió)
    deq = np.zeros((Hp, Wp), np.float64)
    deq[:min(Hp, ch), :min(Wp, cw)] = (np.abs(coef.astype(np.float64)) * np.tile(np.asarray(qt_archivo, np.float64).reshape(8, 8), (ch // 8, cw // 8)))[:Hp, :Wp]
    fig['entrada_mosaico'] = _rgb(m_rgb)
    fig['entrada_luminancia'] = _gris(cv2.cvtColor(m_rgb, cv2.COLOR_RGB2GRAY))
    dlog = np.log1p(deq)[y0:y0 + h0, x0:x0 + w0]
    fig['entrada_dct_log'] = _color(dlog, 0, max(float(dlog.max()), 1e-6), 'magma', interp=cv2.INTER_NEAREST)
    fig['entrada_dct_cuantizada'] = _color(dct_q[y0:y0 + h0, x0:x0 + w0].astype(np.float32), 0, 20, 'viridis', interp=cv2.INTER_NEAREST)
    fig['entrada_qt'] = _fig_qt(np.clip(qtb, 0, 63))
    fig['entrada_histograma'] = _fig_histograma(norm[y0:y0 + h0, x0:x0 + w0])
    rejilla = rgb_p.copy()
    for i, (x, y, w, h) in enumerate(mosaicos[:30], 1):
        cv2.rectangle(rejilla, (x, y), (x + w - 1, y + h - 1), (47, 93, 138), 3)
        cv2.putText(rejilla, str(i), (x + 10, y + 34), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (47, 93, 138), 2, cv2.LINE_AA)
    fig['mosaicos'] = _rgb(rejilla)
    tiempos.append(('Preparación de las entradas de FFDN', time.perf_counter() - t)); t = time.perf_counter()

    # 4. inferencia FFDN (la misma función de la Capa 4)
    gpu = c.device.type == 'cuda'
    if gpu:
        torch.cuda.synchronize(); torch.cuda.reset_peak_memory_stats()
    prob = c._ffdn(rgb_p, dct_q, qtb)[:H, :W]
    if gpu:
        torch.cuda.synchronize()
    pico = torch.cuda.max_memory_allocated() / 2**30 if gpu else None
    tiempos.append((f'Inferencia FFDN ({len(mosaicos)} {"mosaico" if len(mosaicos) == 1 else "mosaicos"}, {"GPU" if gpu else "CPU"})', time.perf_counter() - t)); t = time.perf_counter()

    # 5. máscara cruda, regiones y contexto (mismas funciones y parámetros que /analizar)
    thr = c.thr
    cruda = (prob > thr)
    n_crudos = cv2.connectedComponentsWithStats(cruda.astype(np.uint8), connectivity=8)[0] - 1
    pred, regs0, dsc0 = region_verdict(prob, thr, min_area=cfg['min_area'])
    dct_h = dct_q[:H, :W]
    labels_txt, n_txt, bboxes = text_regions(rgb)
    mapa_ctx = np.full((H, W), np.nan, np.float32)
    if n_txt:
        feats = region_indicators(rgb, dct_h, labels_txt, n_txt, bboxes)
        tocadas = set(np.unique(labels_txt[pred > 0]).tolist()) - {0}
        z = contextual_anomaly(feats, bboxes, k_context=cfg['k_context'], exclude=np.array(sorted(i - 1 for i in tocadas), dtype=int))
        lut = np.concatenate([[np.nan], z]).astype(np.float32)
        mapa_ctx = lut[labels_txt]
    if modo == 'none' or not regs0:
        final, regiones, doc_score = pred, regs0, dsc0
    else:
        lab, regs, _ = context_for_predictions(rgb, dct_h, pred, min_area=cfg['min_area'], k_context=cfg['k_context'])
        final, regiones, _ = apply_late_fusion(prob, pred, lab, regs, mode=modo, alpha=alpha, zcut=zcut)
        doc_score = max([r['ffdn'] for r in regiones], default=0.0) if modo == 'rescore' else max([r['score'] for r in regiones], default=0.0)
    thr_doc = c.thr_doc_deg if cap['captura_degradada'] else c.thr_doc
    tabla = []
    for i, r in enumerate(regiones[:30], 1):
        x, y, w, h = r['bbox']
        zona = pred[y:y + h, x:x + w] > 0
        p = prob[y:y + h, x:x + w][zona] if zona.any() else prob[y:y + h, x:x + w].ravel()
        zc = mapa_ctx[y:y + h, x:x + w][zona] if zona.any() else np.array([])
        zc = zc[~np.isnan(zc)]
        tabla.append({'region': i, 'x': x, 'y': y, 'ancho': w, 'alto': h, 'area_pixeles': r['area'],
                      'area_pagina_pct': 100.0 * r['area'] / (H * W), 'p_media': float(p.mean()), 'p_max': float(p.max()),
                      'detector': r.get('ffdn', r['score']), 'contexto': r.get('ctx'), 'puntuacion_final': r['score'],
                      'z_contextual_mediana': float(np.median(zc)) if zc.size else None, 'pixeles_contexto_disponible': int(zc.size)})
    fig['mapa_probabilidad'] = _color(prob, 0, 1, 'magma')
    fig['mascara_cruda'] = _gris(cruda.astype(np.uint8) * 255, cv2.INTER_NEAREST)
    fig['mascara_final'] = _gris((final > 0).astype(np.uint8) * 255, cv2.INTER_NEAREST)
    fig['contexto_z'] = _color(mapa_ctx, 0, 6, 'magma', nan_gris=True, interp=cv2.INTER_NEAREST)
    sobre = rgb.copy()
    sobre[final > 0] = (0.55 * sobre[final > 0] + 0.45 * np.array([194, 38, 46])).astype(np.uint8)
    fig['regiones'] = _rgb(_cajas(sobre, [r['bbox'] for r in regiones[:30]]))
    tiempos.append(('Máscara, regiones y contexto (módulo 2)', time.perf_counter() - t)); t = time.perf_counter()

    # 6. comparación con la máscara de referencia, si la hay
    metricas = None
    if ref_png:
        ref = cv2.imdecode(np.frombuffer(ref_png, np.uint8), cv2.IMREAD_GRAYSCALE)
        if ref is not None:
            if ref.shape != (H, W):
                ref = cv2.resize(ref, (W, H), interpolation=cv2.INTER_NEAREST)
            ref = ref > 127
            metricas = [{'mascara': 'cruda (prob > umbral de píxel)', **_metricas(cruda, ref)},
                        {'mascara': 'final (regiones ≥ área mínima, tras el contexto)', **_metricas(final > 0, ref)}]
            comp = np.full((H, W, 3), 244, np.uint8)
            comp[cruda & ref] = (0, 168, 90); comp[cruda & ~ref] = (194, 38, 46); comp[~cruda & ref] = (47, 93, 200)
            fig['referencia'] = _gris(ref.astype(np.uint8) * 255, cv2.INTER_NEAREST)
            fig['comparacion'] = _rgb_desde(comp, cv2.INTER_NEAREST)
            tiempos.append(('Comparación con la referencia', time.perf_counter() - t))

    resumen = {
        'modelo': cfg['model_version'], 'dispositivo': str(c.device), 'pico_gpu_gib': pico,
        'umbral_pixel': thr, 'temperatura': c.T, 'umbral_documento': thr_doc, 'area_minima': cfg['min_area'],
        'ancho': W, 'alto': H, 'ancho_con_relleno': Wp, 'alto_con_relleno': Hp,
        'mosaicos': len(mosaicos), 'lado_mosaico': tile if len(mosaicos) > 1 else max(Hp, Wp), 'solape': overlap if len(mosaicos) > 1 else 0,
        'lado_max_sin_mosaicos': max_side, 'union': union,
        'probabilidad_maxima_pixel': float(prob.max()), 'probabilidad_media_pixel': float(prob.mean()),
        'pixeles_marcados_crudos': int(cruda.sum()), 'area_marcada_cruda_pct': 100.0 * cruda.mean(), 'componentes_crudos': n_crudos,
        'regiones_finales': len(regiones), 'pixeles_marcados_finales': int((final > 0).sum()),
        'area_final_pct': 100.0 * (final > 0).mean(),
        'modo_contexto': modo, 'alpha': alpha if modo == 'rescore' else None, 'zcut': zcut if modo == 'filter' else None,
        'regiones_texto': int(n_txt), 'contexto_cobertura_pct': 100.0 * float((~np.isnan(mapa_ctx)).mean()),
        'contexto_modifica_mascara': bool(((final > 0) != (pred > 0)).any()),
        'doc_score': float(doc_score), 'decision': 'REVISAR' if doc_score >= thr_doc else 'SIN_EVIDENCIA',
        'dct_aproximada': not jpegio_ok, 'segundos_total': sum(s for _, s in tiempos),
        'mosaicos_lista': [list(m) for m in mosaicos[:30]],
    }
    return {'resumen': resumen, 'captura': captura, 'regiones': tabla, 'metricas': metricas,
            'tiempos': [{'etapa': e, 'segundos': s} for e, s in tiempos], 'figuras': fig}


@app.post('/inspeccionar')
def inspeccionar_ruta(p: PeticionInspeccion):
    c = _get()
    ref = base64.b64decode(p.mascara_referencia_png_b64) if p.mascara_referencia_png_b64 else None
    try:
        return inspeccionar(c, base64.b64decode(p.image_jpeg_b64), p.opciones, ref)
    except torch.cuda.OutOfMemoryError:
        torch.cuda.empty_cache()
        return {'error': {'codigo': 'ERROR_MODELO', 'mensaje': 'sin memoria en la GPU'}}
    except Exception as e:   # la inspección es una ayuda: un fallo aquí no debe tumbar el servicio
        return {'error': {'codigo': 'ERROR_INSPECCION', 'mensaje': f'{type(e).__name__}: {e}'}}
