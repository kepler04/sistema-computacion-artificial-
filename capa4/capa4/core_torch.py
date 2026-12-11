
# ============================================================
# core_torch.py — Capa 4, módulos 3 y 4 (PyTorch)
#   Módulo 3: segmentación por píxel (2 clases) con FFDN (Chen et al., ECCV 2024): ConvNeXtV2 + FPH + VEM + WFE + FPN.
#   Módulo 4: veredicto calibrado por región + umbral operativo + contrato JSON para la capa 5.
# ============================================================
import math, json, time, os
import numpy as np
import torch, torch.nn as nn, torch.nn.functional as F
import segmentation_models_pytorch as smp   # solo para la pérdida de Lovász
from torch.utils.data import Dataset

from core_data import DocTamperLMDB
from core_modules import anomaly_map, characterize_capture, IoUMeter

MEAN = np.array([0.485, 0.456, 0.406], np.float32); STD = np.array([0.229, 0.224, 0.225], np.float32)


# ---------------- Dataset PyTorch ----------------
class TamperTorchDataset(Dataset):
    """Envuelve DocTamperLMDB. Abre el LMDB de forma perezosa (seguro con num_workers>0).
    degrade=True aplica la cadena de compresión del protocolo (pks oficial si existe).
    use_context=True añade el mapa del módulo 2 como 4º canal de entrada."""

    def __init__(self, root, repo_dir, minq=75, crop=512, train=True, degrade=True,
                 use_context=False, max_nums=None, extra=None, seed=0):
        self.root, self.repo_dir, self.minq = root, repo_dir, minq
        self.crop, self.train, self.degrade, self.use_context, self.extra = crop, train, degrade, use_context, extra
        self._ds = None
        tmp = DocTamperLMDB(root, repo_dir, minq)        # el entorno queda cacheado (no se cierra)
        self.n = len(tmp) if max_nums is None else min(max_nums, len(tmp))
        self.seed = seed

    def __len__(self):
        return self.n

    def _get(self):
        if self._ds is None:
            self._ds = DocTamperLMDB(self.root, self.repo_dir, self.minq)
        return self._ds

    def __getitem__(self, i):
        rng = np.random.default_rng(None if self.train else self.seed + i)
        s = self._get().sample(i, degrade=self.degrade, extra=self.extra, rng=rng)
        rgb, mask, dct = s['rgb'], s['mask'], s['dct']
        H, W = mask.shape
        # recorte / relleno a múltiplos de 8 (alineado con la rejilla JPEG) y tamaño fijo
        c = self.crop
        if self.train and (H > c or W > c):
            y = int(rng.integers(0, max(1, H - c + 1)) // 8 * 8); x = int(rng.integers(0, max(1, W - c + 1)) // 8 * 8)
            rgb, mask, dct = rgb[y:y + c, x:x + c], mask[y:y + c, x:x + c], dct[y:y + c, x:x + c]
        H, W = mask.shape
        Hp, Wp = math.ceil(H / 8) * 8, math.ceil(W / 8) * 8
        if self.train:
            Hp, Wp = c, c
        pad = ((0, Hp - H), (0, Wp - W))
        rgb = np.pad(rgb, pad + ((0, 0),), mode='constant', constant_values=255)
        mask = np.pad(mask, pad); dct = np.pad(dct, pad)
        chans = [(rgb.astype(np.float32) / 255.0 - MEAN) / STD]
        if self.use_context:
            amap, _, _ = anomaly_map(rgb, dct)
            chans.append(amap[..., None].astype(np.float32))
        x = torch.from_numpy(np.concatenate(chans, 2).transpose(2, 0, 1).copy())
        return {
            'image': x, 'label': torch.from_numpy(mask.astype(np.int64)),
            'dct': torch.from_numpy(dct.astype(np.int64)), 'qtb': torch.from_numpy(s['qtb'].astype(np.int64)),
            'q': s['q'], 'index': i, 'valid_hw': torch.tensor([H, W]),
        }


# ---------------- Modelo: FFDN (ffdn.py) ----------------
from ffdn import FFDN, build_ffdn   # arquitectura del paper, con interruptores de ablación


# ---------------- Entrenamiento / evaluación ----------------
class Loss(nn.Module):
    def __init__(self):
        super().__init__(); self.ce = nn.CrossEntropyLoss(); self.lov = smp.losses.LovaszLoss(mode='multiclass')

    def forward(self, p, y):
        return self.ce(p, y) + self.lov(p, y)


def poly_lr(opt, base_lr, it, max_it, power=0.9):
    lr = base_lr * (1 - it / max_it) ** power
    for g in opt.param_groups: g['lr'] = lr
    return lr


@torch.no_grad()
def evaluate(model, loader, device, max_batches=None, T=1.0):
    """IoU/P/R/F con la MISMA regla que metrics.py oficial. Devuelve también probabilidades para el módulo 4."""
    model.eval(); m = IoUMeter(); probs = []; gts = []
    for b, batch in enumerate(loader):
        if max_batches and b >= max_batches: break
        with torch.autocast(device_type=device.type, enabled=(device.type == 'cuda')):
            out = model(batch['image'].to(device), batch['dct'].to(device), batch['qtb'].to(device))
        pr = torch.softmax(out.float() / T, 1)[:, 1].cpu().numpy()
        y = batch['label'].numpy()
        for k in range(pr.shape[0]):
            h, w = batch['valid_hw'][k].tolist()
            m.add((pr[k, :h, :w] > 0.5).astype(np.uint8), y[k, :h, :w]); probs.append(pr[k, :h, :w]); gts.append(y[k, :h, :w])
    return m.result(), probs, gts


def train(model, loader, val_loader, device, max_iters=2000, lr=1e-4, wd=0.05, accum=2, eval_every=500,
          ckpt='model.pth', log=print):
    opt = torch.optim.AdamW(model.parameters(), lr=lr, betas=(0.9, 0.999), weight_decay=wd)
    scaler = torch.cuda.amp.GradScaler(enabled=(device.type == 'cuda')); crit = Loss()
    it, best, t0 = 0, -1, time.time(); model.train(); hist = []
    while it < max_iters:
        for batch in loader:
            with torch.autocast(device_type=device.type, enabled=(device.type == 'cuda')):
                out = model(batch['image'].to(device), batch['dct'].to(device), batch['qtb'].to(device))
                loss = crit(out.float(), batch['label'].to(device)) / accum
            scaler.scale(loss).backward()
            if (it + 1) % accum == 0:
                scaler.step(opt); scaler.update(); opt.zero_grad(set_to_none=True)
            cur_lr = poly_lr(opt, lr, it, max_iters); it += 1
            if it % 50 == 0:
                log(f'it {it}/{max_iters} loss {loss.item()*accum:.4f} lr {cur_lr:.2e} {(time.time()-t0)/60:.1f} min')
            if it % eval_every == 0 or it == max_iters:
                res, _, _ = evaluate(model, val_loader, device, max_batches=50); model.train()
                hist.append({'iter': it, **res}); log(f'  [val] {res}')
                if res['iou'] > best:
                    best = res['iou']; torch.save({'model': model.state_dict(), 'iter': it, 'val': res}, ckpt)
            if it >= max_iters: break
    return hist


# ---------------- Módulo 4 · Veredicto calibrado ----------------
def fit_temperature(probs, gts, grid=np.linspace(0.5, 3.0, 26)):
    """Escalado de temperatura sobre los logits binarios (mínima NLL en validación)."""
    # muestreo de hasta max_px píxeles por imagen: la NLL es un promedio y con 20 k píxeles por imagen la T elegida es la misma,
    # pero concatenar los 3 Mpx de cada imagen de RTM (120 imágenes) agotaba la RAM de Colab
    rng = np.random.default_rng(0); max_px = 20000; ps, ys = [], []
    for x, g in zip(probs, gts):
        x = x.ravel(); g = g.ravel()
        idx = rng.choice(x.size, min(max_px, x.size), replace=False) if x.size > max_px else slice(None)
        ps.append(x[idx].astype(np.float32)); ys.append(g[idx].astype(np.float32))
    p = np.concatenate(ps); y = np.concatenate(ys)
    p = np.clip(p, 1e-6, 1 - 1e-6); logit = np.log(p / (1 - p))
    best = (None, 1e9)
    for T in grid:
        q = 1 / (1 + np.exp(-logit / T)); nll = -np.mean(y * np.log(q + 1e-9) + (1 - y) * np.log(1 - q + 1e-9))
        if nll < best[1]: best = (float(T), nll)
    return best[0]


def choose_threshold(probs, gts, grid=np.linspace(0.2, 0.9, 15), metric='iou'):
    """Umbral operativo por píxel que maximiza en validación la métrica indicada ('iou', la del paper, por defecto; 'f1' infla
    el recobrado y bajaba el IoU con redes fuertes). Con documentos auténticos, fijar en su lugar por FPR documental."""
    best = (0.5, -1)
    for t in grid:
        m = IoUMeter()
        for p, y in zip(probs, gts): m.add((p > t).astype(np.uint8), y)
        f = m.result()[metric]
        if f > best[1]: best = (float(t), f)
    return best[0]


def region_verdict(prob, thr, min_area=16):
    """Puntuación por región conectada de la máscara predicha. doc_score = máximo regional."""
    import cv2
    pred = (prob > thr).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(pred, connectivity=8)
    regions = []
    for r in range(1, n):
        x, y, w, h, a = stats[r]
        if a < min_area: pred[lab == r] = 0; continue
        regions.append({'bbox': [int(x), int(y), int(w), int(h)], 'area': int(a), 'score': float(prob[lab == r].mean())})
    regions.sort(key=lambda d: -d['score'])
    return pred, regions, (max([r['score'] for r in regions]) if regions else 0.0)


def make_report(sample, capture, prob, thr, T, model_version, regions, doc_score, context_scores=None):
    """Contrato de salida de la capa 4 hacia la capa 5 (PostgreSQL) y la capa 6 (revisión humana)."""
    return {
        'sha256_original': sample['sha256'], 'model_version': model_version,
        'calibration': {'temperature': T, 'pixel_threshold': thr},
        'capture': capture, 'compression_chain': sample['record'],
        'doc_score': doc_score, 'n_regions': len(regions), 'regions': regions[:20],
        'context_module': {'max_region_z': float(np.max(context_scores)) if context_scores is not None and len(context_scores) else None},
        'decision': 'REVISAR' if doc_score >= 0.5 else 'SIN_EVIDENCIA',
        'final_decision': 'HUMANA',
    }


# ---------------- Tubería D: evaluación de la fusión tardía (misma red, con/sin módulo 2 después) ----------------
def _ffdn_predict(model, device, T, thr):
    def f(batch):
        with torch.autocast(device_type=device.type, enabled=(device.type == 'cuda')):
            out = model(batch['image'].to(device), batch['dct'].to(device), batch['qtb'].to(device))
        h, w = batch['valid_hw'][0].tolist()
        prob = torch.softmax(out.float() / T, 1)[:, 1].cpu().numpy()[0, :h, :w]
        rgb = ((batch['image'][0, :3].numpy().transpose(1, 2, 0) * STD + MEAN) * 255).clip(0, 255).astype(np.uint8)[:h, :w]
        return prob, rgb, batch['dct'].numpy()[0, :h, :w], batch['label'].numpy()[0, :h, :w], False
    return f


@torch.no_grad()
def evaluate_late_fn(predict_fn, loader, thr=0.5, alphas=(0.3, 0.5, 0.7), zcuts=(0.1, 0.2, 0.3), max_batches=None):
    """Compara sobre la MISMA red: B (sin módulo 2), D-rescore, D-filter, D-expand.
    predict_fn(batch) -> (prob HxW calibrada, rgb HxWx3 uint8, dct_q HxW (|DCT| 0..20), gt HxW, es_autentico).
    Métricas de píxel (sobre alterados), de región (AP, precisión de regiones con score>=0.5) y de documento
    (doc_score medio; FPR documental en auténticos si los hay)."""
    from sklearn.metrics import average_precision_score
    from core_modules import context_for_predictions, apply_late_fusion, region_hits, IoUMeter
    confs = {'B': ('none', None), 'D-expand': ('expand', None)}
    confs.update({f'D-filter z<{z}': ('filter', z) for z in zcuts}); confs.update({f'D-rescore a={a}': ('rescore', a) for a in alphas})
    pix = {k: IoUMeter() for k in confs}; sc = {k: [] for k in confs}; ht = {k: [] for k in confs}; docs = {k: [] for k in confs}; fp_auth = {k: [] for k in confs}
    for b, batch in enumerate(loader):
        if max_batches and b >= max_batches: break
        prob, rgb, dctq, gt, auth = predict_fn(batch)
        pred = (prob > thr).astype(np.uint8)
        lab, regs, pexp = context_for_predictions(rgb, dctq, pred, expand=True)
        hits = region_hits(lab, regs, gt)
        for k, (mode, par) in confs.items():
            outm, R, dsc = apply_late_fusion(prob, pred, lab, regs, mode=mode, alpha=par or 0.5, zcut=par or 0.0, pred_exp=pexp)
            docs[k].append(dsc)
            if auth: fp_auth[k].append(outm.max() > 0); continue
            pix[k].add(outm, gt)
            if mode in ('none', 'rescore', 'expand'):
                sc[k] += [r['score'] for r in R]; ht[k] += hits
            elif mode == 'filter':
                sc[k] += [r['score'] for r in R]; ht[k] += [hh for r0, hh in zip(regs, hits) if r0['ctx'] >= par]
    rows = []
    for k in confs:
        r = pix[k].result() if pix[k].p else {'iou': 0.0, 'precision': 0.0, 'recall': 0.0, 'f1': 0.0}
        s, hh = np.array(sc[k]), np.array(ht[k], bool)
        rows.append({'tuberia': k, **{m: round(v, 3) for m, v in r.items()},
                     'AP_region': round(float(average_precision_score(hh, s)), 3) if len(s) and hh.any() and (~hh).any() else None,
                     'prec_region@0.5': round(float(hh[s >= 0.5].mean()), 3) if (s >= 0.5).any() else None,
                     'n_regiones': int(len(s)), 'doc_score_medio': round(float(np.mean(docs[k])), 3),
                     'fpr_doc_autenticos': round(float(np.mean(fp_auth[k])), 3) if fp_auth[k] else None})
    return rows


def evaluate_late(model, loader, device, T=1.0, thr=0.5, **kw):
    return evaluate_late_fn(_ffdn_predict(model, device, T, thr), loader, thr=thr, **kw)


@torch.no_grad()
def ffdn_logits_tiled(model, x, dct, qtb, tile=512, overlap=64, max_side=1024):
    """Inferencia de FFDN para documentos grandes (fuera del dataset): ventanas tile x tile alineadas a 8 px con
    solape y promedio de logits. Para imágenes <= max_side llama a la red directamente."""
    B, _, H, W = x.shape
    if max(H, W) <= max_side:
        return model(x, dct, qtb).float()
    stride = tile - overlap
    ys = sorted(set(list(range(0, max(1, H - tile + 1), stride)) + [max(0, H - tile)]))
    xs = sorted(set(list(range(0, max(1, W - tile + 1), stride)) + [max(0, W - tile)]))
    out = torch.zeros(B, 2, H, W, device=x.device); cnt = torch.zeros(1, 1, H, W, device=x.device)
    for y in ys:
        for xx in xs:
            y1, x1 = min(H, y + tile), min(W, xx + tile)
            out[:, :, y:y1, xx:x1] += model(x[:, :, y:y1, xx:x1], dct[:, y:y1, xx:x1], qtb).float(); cnt[:, :, y:y1, xx:x1] += 1
    return out / cnt
