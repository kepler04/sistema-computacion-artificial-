
# ============================================================
# core_modules.py — Capa 4, módulos 1 y 2 (OpenCV / NumPy, sin GPU)
#   Módulo 1: caracterización de captura (global, por documento)
#   Módulo 2: comparación contextual (regional, la contribución del proyecto)
# ============================================================
import numpy as np
import cv2


# ---------------- Módulo 1 · Caracterización de captura ----------------
def estimate_jpeg_quality(qt):
    """Estimación del factor de calidad a partir de la tabla de cuantización Y (inversa de la escala IJG)."""
    base = np.array([[16, 11, 10, 16, 24, 40, 51, 61], [12, 12, 14, 19, 26, 58, 60, 55],
                     [14, 13, 16, 24, 40, 57, 69, 56], [14, 17, 22, 29, 51, 87, 80, 62],
                     [18, 22, 37, 56, 68, 109, 103, 77], [24, 35, 55, 64, 81, 104, 113, 92],
                     [49, 64, 78, 87, 103, 121, 120, 101], [72, 92, 95, 98, 112, 100, 103, 99]], np.float64)
    s = np.median(100.0 * np.asarray(qt, np.float64) / base)   # escala %
    return float(np.clip((200 - s) / 2 if s <= 100 else 5000 / s, 1, 100))


def bag_residual(gray):
    """Energía de la rejilla de bloques 8x8 (BAG): media de |grad| en fronteras de bloque / media fuera de ellas.
    ≈1 sin rejilla; >1 cuando la compresión dejó huella (P5 del proyecto)."""
    g = gray.astype(np.float32)
    dx = np.abs(np.diff(g, axis=1)); dy = np.abs(np.diff(g, axis=0))
    bx = np.zeros(dx.shape[1], bool); bx[7::8] = True
    by = np.zeros(dy.shape[0], bool); by[7::8] = True
    on = (dx[:, bx].mean() + dy[by, :].mean()) / 2
    off = (dx[:, ~bx].mean() + dy[~by, :].mean()) / 2
    return float(on / (off + 1e-6))


def characterize_capture(rgb, qt=None):
    """Firma global de adquisición del documento (entrada para el módulo 2 y para la auditoría de la capa 5)."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    noise = cv2.GaussianBlur(gray, (0, 0), 1.0).astype(np.float32) - gray.astype(np.float32)
    bg = cv2.medianBlur(gray, 31)
    feats = {
        'jpeg_quality_est': estimate_jpeg_quality(qt) if qt is not None else None,
        'bag_residual': bag_residual(gray),
        'sharpness_lapvar': float(lap.var()),
        'noise_std': float(noise.std()),
        'illum_mean': float(bg.mean()),
        'illum_range': float(np.percentile(bg, 95) - np.percentile(bg, 5)),
        'height': int(gray.shape[0]), 'width': int(gray.shape[1]),
    }
    return feats


# ---------------- Módulo 2 · Comparación contextual ----------------
def text_regions(rgb, min_area=40, dilate=(9, 3)):
    """Segmenta regiones candidatas (palabras/líneas) con operaciones morfológicas clásicas.
    Devuelve (labels, n, bboxes). dilate=(ancho,alto) agrupa caracteres horizontalmente."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    bw = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    k = cv2.getStructuringElement(cv2.MORPH_RECT, dilate)
    bw = cv2.dilate(bw, k, iterations=1)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(bw, connectivity=8)
    keep = [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= min_area]
    lut = np.zeros(n, labels.dtype); lut[keep] = np.arange(1, len(keep) + 1)   # reetiquetado en una pasada (antes: un barrido de la imagen por región)
    relabel = lut[labels]
    bboxes = [(int(x), int(y), int(w), int(h), int(a)) for x, y, w, h, a in stats[keep]] if keep else []
    return relabel, len(keep), bboxes


def region_indicators(rgb, dct, labels, n, bboxes):
    """Vector de indicios por región (valores que una manipulación local suele alterar
    aunque el cambio global de captura los desplace para TODO el documento):
      hf_energy  : energía DCT de alta frecuencia dentro de la región
      zero_ratio : proporción de coeficientes AC nulos (grado de cuantización efectivo)
      noise_std  : desviación del residuo de alta frecuencia en píxeles
      bag        : residuo de rejilla 8x8 local
      ink_mean   : intensidad media de la tinta (color/contraste del trazo)
      bg_mean    : fondo local alrededor de la región
      stroke     : grosor medio de trazo (área tinta / perímetro)
    """
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    resid = gray - cv2.GaussianBlur(gray, (0, 0), 1.0)
    ink = (cv2.adaptiveThreshold(gray.astype(np.uint8), 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                 cv2.THRESH_BINARY_INV, 25, 15) > 0)
    # posición de frecuencia dentro de cada bloque 8x8 (u+v) para separar baja/alta frecuencia
    H, W = gray.shape
    uv = (np.arange(H)[:, None] % 8) + (np.arange(W)[None, :] % 8)
    hf_mask = uv >= 6
    ac_mask = uv > 0
    feats = np.zeros((n, 7), np.float32)
    for r in range(1, n + 1):
        x, y, w, h, a = bboxes[r - 1]
        pad = 8
        y0, y1 = max(0, y - pad), min(H, y + h + pad); x0, x1 = max(0, x - pad), min(W, x + w + pad)
        sl = (slice(y0, y1), slice(x0, x1))
        reg = labels[sl] == r
        d = dct[sl].astype(np.float32)
        hf = d[hf_mask[sl]]; ac = d[ac_mask[sl]]
        g = gray[sl]
        ink_r = ink[sl] & reg
        bg_r = (~ink[sl]) & reg
        per = cv2.countNonZero(cv2.Canny((ink_r * 255).astype(np.uint8), 50, 150))
        feats[r - 1] = [
            hf.mean() if hf.size else 0,
            (ac == 0).mean() if ac.size else 0,
            resid[sl][reg].std() if reg.any() else 0,
            bag_residual(g) if min(g.shape) >= 16 else 1.0,
            g[ink_r].mean() if ink_r.any() else g.mean(),
            g[bg_r].mean() if bg_r.any() else g.mean(),
            ink_r.sum() / (per + 1e-6),
        ]
    return feats


def contextual_anomaly(feats, bboxes, k_context=12, min_context=5, exclude=None):
    """Puntaje de anomalía por región COMPARANDO contra regiones de contexto comparable del mismo documento.
    Contexto comparable = las k regiones más parecidas en (altura de caja, fondo local), es decir,
    mismo tipo de texto y misma zona de iluminación. Un cambio GLOBAL de captura desplaza a todas por
    igual y no genera anomalía; una alteración LOCAL sí. Score = mediana de |z| robustos (MAD)."""
    n = feats.shape[0]
    if n == 0:
        return np.zeros(0, np.float32)
    hgt = np.array([b[3] for b in bboxes], np.float32)
    bg = feats[:, 5]
    ctx_key = np.stack([hgt / (hgt.std() + 1e-6), bg / (bg.std() + 1e-6)], 1)
    scores = np.zeros(n, np.float32)
    excl = np.zeros(n, bool)
    if exclude is not None and len(exclude): excl[np.asarray(exclude, int)] = True   # regiones que no forman parte de la norma
    for i in range(n):
        d = np.linalg.norm(ctx_key - ctx_key[i], axis=1); d[i] = np.inf; d[excl] = np.inf
        idx = np.argsort(d)[:k_context]
        idx = idx[np.isfinite(d[idx])]
        if idx.size < min_context:
            idx = np.array([j for j in range(n) if j != i and not excl[j]])
        if idx.size == 0:
            continue
        ref = feats[idx]
        med = np.median(ref, 0)
        mad = np.median(np.abs(ref - med), 0) * 1.4826 + 1e-6
        z = np.abs(feats[i] - med) / mad
        scores[i] = float(np.median(z[:4]) * 0.7 + np.median(z[4:]) * 0.3)  # indicios de frecuencia pesan más
    return scores


def anomaly_map(rgb, dct, **kw):
    """Mapa por píxel (float32 en [0,1]) de anomalía contextual: salida del módulo 2."""
    labels, n, bboxes = text_regions(rgb)
    if n == 0:
        return np.zeros(rgb.shape[:2], np.float32), labels, np.zeros(0)
    feats = region_indicators(rgb, dct, labels, n, bboxes)
    scores = contextual_anomaly(feats, bboxes, **kw)
    s = np.clip(scores / 6.0, 0, 1)   # |z|≈6 → anomalía máxima
    lut = np.concatenate([[0.0], s]).astype(np.float32)   # pintado en una pasada: etiqueta -> puntaje
    amap = lut[labels]
    return amap, labels, scores


# ---------------- Evaluación (misma regla que la literatura: metrics.py oficial) ----------------
class IoUMeter:
    """IoU de la clase 'alterado' acumulado por histograma (idéntico a IOUMetric(2) del repo oficial)
    + precisión/recall promediados por imagen como en metrics.py."""

    def __init__(self):
        self.hist = np.zeros((2, 2), np.int64); self.p = []; self.r = []

    def add(self, pred, gt):
        pred = pred.astype(np.int64).ravel(); gt = gt.astype(np.int64).ravel()
        self.hist += np.bincount(2 * gt + pred, minlength=4).reshape(2, 2)
        match = (pred * gt).sum()
        self.p.append(match / (pred.sum() + 1e-8)); self.r.append(match / (gt.sum() + 1e-8))

    def result(self):
        h = self.hist
        iou = h[1, 1] / (h[1].sum() + h[:, 1].sum() - h[1, 1] + 1e-8)
        p = float(np.mean(self.p)); r = float(np.mean(self.r))
        return {'iou': float(iou), 'precision': p, 'recall': r, 'f1': 2 * p * r / (p + r + 1e-8)}


# ---------------- Módulo 2 en modo "tardío": evidencia contextual sobre regiones ya identificadas ----------------
def context_for_predictions(rgb, dct, pred, min_area=16, k_context=12, expand=False):
    """Aplica la comparación contextual DESPUÉS del segmentador.
    pred: máscara binaria (uint8) producida por FFDN. Para cada componente conexa de pred se calcula:
      ctx  : anomalía contextual media (0..1) de las regiones de texto que caen dentro de ella, medida contra
             regiones comparables que FFDN NO señaló (la norma se construye solo con texto presuntamente intacto).
    Devuelve (labels_pred, lista de dicts por región, pred_expandida) donde pred_expandida extiende cada componente
    a la palabra/cifra completa que la contiene (solo si expand=True; si no, es igual a pred)."""
    labels_txt, n_txt, bboxes = text_regions(rgb)
    n_pred, lab_pred, stats, _ = cv2.connectedComponentsWithStats(pred.astype(np.uint8), connectivity=8)
    regs = []
    if n_txt == 0:
        for r in range(1, n_pred):
            x, y, w, h, a = stats[r]
            if a >= min_area: regs.append({'id': r, 'bbox': [int(x), int(y), int(w), int(h)], 'area': int(a), 'ctx': 0.0, 'txt': []})
        return lab_pred, regs, pred.copy()
    feats = region_indicators(rgb, dct, labels_txt, n_txt, bboxes)
    # regiones de texto tocadas por alguna predicción -> excluidas de la norma
    touched = set(np.unique(labels_txt[pred > 0]).tolist()) - {0}
    exclude = np.array(sorted(i - 1 for i in touched), dtype=int)
    scores = contextual_anomaly(feats, bboxes, k_context=k_context, exclude=exclude)
    s01 = np.clip(scores / 6.0, 0, 1)
    pred_exp = pred.copy()
    for r in range(1, n_pred):
        x, y, w, h, a = stats[r]
        if a < min_area: continue
        comp = lab_pred == r
        ids = [i for i in np.unique(labels_txt[comp]).tolist() if i > 0]
        ctx = float(np.mean([s01[i - 1] for i in ids])) if ids else 0.0
        regs.append({'id': r, 'bbox': [int(x), int(y), int(w), int(h)], 'area': int(a), 'ctx': ctx, 'txt': ids})
        if expand:
            for i in ids: pred_exp[labels_txt == i] = 1
    return lab_pred, regs, pred_exp


def apply_late_fusion(prob, pred, lab_pred, regs, mode='none', alpha=0.5, zcut=0.1, pred_exp=None):
    """Combina la salida del segmentador con la evidencia contextual de cada región (tubería D).
      mode='none'    : regiones puntuadas solo por FFDN (tubería B)
      mode='rescore' : score' = (1-alpha)*p_FFDN + alpha*ctx   (la máscara no cambia)
      mode='filter'  : se eliminan de la máscara las regiones con ctx < zcut
      mode='expand'  : cada región se extiende a la palabra completa (usa pred_exp)
    Devuelve (máscara final, lista de regiones con 'score' final ordenadas, doc_score)."""
    out = pred.copy() if mode != 'expand' else pred_exp.copy()
    regions = []
    for r in regs:
        comp = lab_pred == r['id']
        p = float(prob[comp].mean()) if comp.any() else 0.0
        if mode == 'rescore': s = (1 - alpha) * p + alpha * r['ctx']
        else: s = p
        if mode == 'filter' and r['ctx'] < zcut:
            out[comp] = 0; continue
        regions.append({'bbox': r['bbox'], 'area': int(comp.sum()), 'score': s, 'ffdn': p, 'ctx': r['ctx']})
    regions.sort(key=lambda d: -d['score'])
    return out, regions, (max(d['score'] for d in regions) if regions else 0.0)


def region_hits(lab_pred, regs, gt, iou_min=0.3):
    """Para métricas de región: una región predicha 'acierta' si solapa una alteración real (IoU>=iou_min o
    >=50% de sus píxeles sobre GT). Devuelve lista de booleanos alineada con regs."""
    g = gt > 0; hits = []
    for r in regs:
        m = lab_pred == r['id']; inter = (m & g).sum(); union = (m | g).sum()
        hits.append(bool(inter / max(1, union) >= iou_min or inter / max(1, m.sum()) >= 0.5))
    return hits
