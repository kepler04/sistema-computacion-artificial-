
# ============================================================
# rtm_core.py — RTM (Luo et al. 2024) dentro de la Capa 4: datos, entrenamiento y evaluación de ASC-Former
#   Formato oficial: JPEGImages/*.jpg, SegmentationClass/*.png (0 = intacto, >0 = alterado), train/val/test.txt
#   Convención de nombres: prefijo 'good_' = documento auténtico (EvalRTM lo usa para el nivel de imagen)
# ============================================================
import os, glob, math, time, json, hashlib
import numpy as np
import cv2
import torch, torch.nn as nn, torch.nn.functional as F
from torch.utils.data import Dataset

from core_data import apply_capture_chain, decode_jpeg, dct_coefs_from_jpeg_bytes
from core_modules import anomaly_map, IoUMeter
from ascformer import block_dct, ela, ASCFormer, param_groups

MEAN = np.array([0.485, 0.456, 0.406], np.float32); STD = np.array([0.229, 0.224, 0.225], np.float32)


# ---------------- índice del dataset ----------------
def index_rtm(root, seed=0, val_frac=0.1, test_frac=0.3):
    """Devuelve dict split -> lista de (ruta_imagen, ruta_máscara). Usa train/val/test.txt si existen;
    si no, parte por semilla manteniendo la proporción de auténticos ('good_') en cada partición."""
    cands = [('JPEGImages', 'SegmentationClass'), ('images', 'masks'), ('img', 'gt')]
    for a, b in cands:
        if os.path.isdir(os.path.join(root, a)) and os.path.isdir(os.path.join(root, b)):
            img_dir, msk_dir = os.path.join(root, a), os.path.join(root, b); break
    else:
        raise FileNotFoundError(f'No se encontró JPEGImages/SegmentationClass en {root}')
    imgs = sorted(glob.glob(os.path.join(img_dir, '*.jpg')) + glob.glob(os.path.join(img_dir, '*.png')) + glob.glob(os.path.join(img_dir, '*.jpeg')))
    def msk_of(p):
        stem = os.path.splitext(os.path.basename(p))[0]
        for ext in ('.png', '.jpg'):
            q = os.path.join(msk_dir, stem + ext)
            if os.path.exists(q): return q
        return None
    pairs = [(p, msk_of(p)) for p in imgs]; pairs = [x for x in pairs if x[1]]
    by_stem = {os.path.splitext(os.path.basename(p))[0]: (p, m) for p, m in pairs}
    splits = {}
    for s in ('train', 'val', 'test'):
        f = os.path.join(root, f'{s}.txt')
        if os.path.exists(f):
            stems = [l.strip().split()[0] for l in open(f) if l.strip()]
            splits[s] = [by_stem[os.path.splitext(os.path.basename(x))[0]] for x in stems if os.path.splitext(os.path.basename(x))[0] in by_stem]
    if len(splits) == 3:
        return splits, img_dir, msk_dir
    rng = np.random.default_rng(seed); out = {'train': [], 'val': [], 'test': []}
    for group in ('good', 'tamp'):
        items = [x for x in pairs if (os.path.basename(x[0]).startswith('good') == (group == 'good'))]
        rng.shuffle(items); n = len(items); nt, nv = int(n * test_frac), int(n * val_frac)
        out['test'] += items[:nt]; out['val'] += items[nt:nt + nv]; out['train'] += items[nt + nv:]
    for s in out: rng.shuffle(out[s])          # mezclar auténticos y alterados: cualquier prefijo [:N] queda estratificado
    return out, img_dir, msk_dir


# ---------------- Dataset PyTorch ----------------
class RTMDataset(Dataset):
    """Produce lo que ASC-Former necesita: RGB normalizado, RGB crudo (SRM), DCT por bloques (64 canales), ELA,
    y opcionalmente el mapa contextual del módulo 2 como canal extra. degrade=True aplica cambios de captura
    (recompresión/desenfoque/ruido/re-escalado) a la imagen completa; la máscara no cambia."""
    def __init__(self, pairs, crop=512, train=True, degrade=False, extra=None, use_context=False, minq=75, seed=0, ela_q=80, p_tamper=0.7):
        self.pairs, self.crop, self.train, self.degrade, self.extra, self.use_context, self.minq, self.seed, self.ela_q, self.p_tamper = pairs, crop, train, degrade, extra, use_context, minq, seed, ela_q, p_tamper

    def __len__(self):
        return len(self.pairs)

    def __getitem__(self, i):
        p, m = self.pairs[i]
        rng = np.random.default_rng(None if self.train else self.seed + i)
        with open(p, 'rb') as f: raw = f.read()
        img = cv2.imread(p, cv2.IMREAD_COLOR)
        mask = (cv2.imread(m, cv2.IMREAD_GRAYSCALE) > 0).astype(np.uint8)
        if mask.shape != img.shape[:2]:
            mask = cv2.resize(mask, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST)
        jpeg_bytes = raw if p.lower().endswith(('.jpg', '.jpeg')) else cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()
        record = [100]
        if self.degrade:
            k = int(rng.integers(1, 3)); record = [int(x) for x in rng.integers(self.minq, 101, size=k)]
            jpeg_bytes, _ = apply_capture_chain(img, record, extra=self.extra, rng=rng)
            img = decode_jpeg(jpeg_bytes)
        H, W = mask.shape
        c = self.crop
        if self.train:
            if H > c or W > c:
                # Recorte guiado: con probabilidad p_tamper el recorte se centra en un píxel alterado. Equivale al
                # cat_max_ratio=0.75 del config oficial: evita que casi todos los recortes sean solo fondo (0,8 % de
                # píxeles alterados en RTM), lo que colapsa la red a predecir "intacto" en todas partes.
                ys_t, xs_t = np.where(mask > 0)
                if len(ys_t) and rng.random() < self.p_tamper:
                    k = int(rng.integers(len(ys_t)))
                    y = int(np.clip(ys_t[k] - rng.integers(0, c), 0, max(0, H - c))) // 8 * 8
                    x = int(np.clip(xs_t[k] - rng.integers(0, c), 0, max(0, W - c))) // 8 * 8
                else:
                    y = int(rng.integers(0, max(1, H - c + 1)) // 8 * 8); x = int(rng.integers(0, max(1, W - c + 1)) // 8 * 8)
                img, mask = img[y:y + c, x:x + c], mask[y:y + c, x:x + c]
            if rng.random() < 0.5: img, mask = img[:, ::-1], mask[:, ::-1]
            if rng.random() < 0.5: img, mask = img[::-1], mask[::-1]
            img, mask = np.ascontiguousarray(img), np.ascontiguousarray(mask)
        H, W = mask.shape
        Hp, Wp = (c, c) if self.train else (math.ceil(H / 32) * 32, math.ceil(W / 32) * 32)
        pad = ((0, Hp - H), (0, Wp - W))
        img = np.pad(img, pad + ((0, 0),), constant_values=0); mask_p = np.pad(mask, pad, constant_values=255 if False else 0)
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        chans = [(rgb.astype(np.float32) / 255.0 - MEAN) / STD]
        coef, qt = dct_coefs_from_jpeg_bytes(cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 100])[1].tobytes() if self.train else jpeg_bytes)
        d = np.zeros((Hp, Wp), np.int64); hh, ww = min(Hp, coef.shape[0]), min(Wp, coef.shape[1]); d[:hh, :ww] = np.clip(np.abs(coef[:hh, :ww]), 0, 20)
        if self.use_context:
            amap, _, _ = anomaly_map(rgb, d); chans.append(amap[..., None].astype(np.float32))
        return {
            'image': torch.from_numpy(np.concatenate(chans, 2).transpose(2, 0, 1).copy()),
            'image_raw': torch.from_numpy(rgb.transpose(2, 0, 1).astype(np.float32).copy()),
            'dct': torch.from_numpy(block_dct(img)).float(),
            'ela': torch.from_numpy(cv2.cvtColor(ela(img, self.ela_q), cv2.COLOR_BGR2RGB).transpose(2, 0, 1).astype(np.float32).copy()),
            'dct_q': torch.from_numpy(d), 'qtb': torch.from_numpy(np.asarray(qt, np.int64).reshape(8, 8)),   # tabla QT: la FPH de FFDN la necesita
            'label': torch.from_numpy(mask_p.astype(np.int64)), 'valid_hw': torch.tensor([H, W]),
            'name': os.path.basename(p), 'authentic': os.path.basename(p).startswith('good'), 'record': str(record),
            'sha256': hashlib.sha256(raw).hexdigest(),
        }


# ---------------- entrenamiento ----------------
def run_model(model, batch, device, tile=512, overlap=64, max_side=768):
    """En entrenamiento (recortes 512) llama a la red directamente. En evaluación, si la imagen supera max_side,
    la procesa por ventanas deslizantes de tile x tile (múltiplos de 8, alineadas con los bloques DCT) y promedia
    los logits en los solapes: las imágenes de RTM llegan hasta 2000 px y la atención de MiT a resolución completa
    no cabe en una T4 (el paper usa ventana deslizante en T-SROIE por la misma razón)."""
    img, raw, dct, ela_t = batch['image'], batch['image_raw'], batch['dct'], batch['ela']
    B, _, H, W = img.shape
    def call(y0, y1, x0, x1, label):
        if hasattr(model, 'rtm_forward'):                                   # adaptador (p. ej. FFDN oficial): recibe el lote recortado
            sub = {'image': img[:, :, y0:y1, x0:x1], 'dct_q': batch['dct_q'][:, y0:y1, x0:x1], 'qtb': batch['qtb']}
            return model.rtm_forward(sub, device)
        return model(img[:, :, y0:y1, x0:x1].to(device), raw[:, :, y0:y1, x0:x1].to(device),
                     dct[:, :, y0 // 8:y1 // 8, x0 // 8:x1 // 8].to(device), ela_t[:, :, y0:y1, x0:x1].to(device), label)
    if model.training or max(H, W) <= max_side:
        return call(0, H, 0, W, batch['label'].to(device) if model.training else None)
    stride = tile - overlap
    ys = sorted(set(list(range(0, max(1, H - tile + 1), stride)) + [max(0, H - tile)]))
    xs = sorted(set(list(range(0, max(1, W - tile + 1), stride)) + [max(0, W - tile)]))
    logits = torch.zeros(B, 2, H, W, device=device); cnt = torch.zeros(1, 1, H, W, device=device)
    for y in ys:
        for x in xs:
            y1, x1 = min(H, y + tile), min(W, x + tile)
            out, _, _ = call(y, y1, x, x1, None)
            logits[:, :, y:y1, x:x1] += out.float(); cnt[:, :, y:y1, x:x1] += 1
    return logits / cnt, None, None


class FFDNOnRTM(nn.Module):
    """Adaptador: la FFDN oficial (ffdn_oficial.FFDNOficial) con la interfaz que esperan run_model / train_asc / evaluate_asc.
    Entradas tomadas del lote de RTMDataset: image (RGB normalizado [+ canal contextual]), dct_q (|coef| recortado a 20), qtb (8x8)."""
    def __init__(self, weights_path, code_dir='.', with_context=False):
        super().__init__()
        from ffdn_oficial import FFDNOficial
        self.net = FFDNOficial(weights_path, in_channels=4 if with_context else 3, code_dir=code_dir)
    def rtm_forward(self, sub, device):
        logits = self.net(sub['image'].to(device), sub['dct_q'].to(device), sub['qtb'].to(device))
        return logits, None, None
    def forward(self, *a, **k): raise RuntimeError('use run_model(), que llama a rtm_forward()')


def param_groups_generic(model, lr, wd=0.01):
    decay, no_decay = [], []
    for n, p in model.named_parameters():
        if not p.requires_grad: continue
        (no_decay if p.ndim <= 1 or 'norm' in n else decay).append(p)
    return [{'params': decay, 'lr': lr, 'weight_decay': wd}, {'params': no_decay, 'lr': lr, 'weight_decay': 0.0}]


def train_asc(model, loader, val_loader, device, max_iters=3000, lr=6e-5, wd=0.01, lam_tac=0.05, warmup=800, accum=3,
              eval_every=500, ckpt='ascformer.pth', log=print):
    groups = param_groups(model, lr, wd) if isinstance(model, ASCFormer) else param_groups_generic(model, lr, wd)
    opt = torch.optim.AdamW(groups, betas=(0.9, 0.999))
    base = [g['lr'] for g in opt.param_groups]
    import segmentation_models_pytorch as smp
    scaler = torch.amp.GradScaler('cuda', enabled=(device.type == 'cuda'))
    ce_fn, lov = nn.CrossEntropyLoss(), smp.losses.LovaszLoss(mode='multiclass')
    ce = lambda logits, y: ce_fn(logits, y) + lov(logits, y)   # CE + Lovász: la Lovász optimiza el IoU de la clase 'alterado' y resiste el desbalance (0,8 %)
    it, best, t0, hist = 0, -1, time.time(), []; model.train()
    while it < max_iters:
        for batch in loader:
            with torch.autocast(device_type=device.type, enabled=(device.type == 'cuda')):
                logits, Fm, tac = run_model(model, batch, device)
                loss = ce(logits.float(), batch['label'].to(device))
                if tac is not None: loss = loss + lam_tac * tac.float()
            scaler.scale(loss / accum).backward()
            if (it + 1) % accum == 0:
                scaler.step(opt); scaler.update(); opt.zero_grad(set_to_none=True)
            f = (it + 1) / warmup if it < warmup else max(0.0, 1 - (it - warmup) / max(1, max_iters - warmup))   # LinearLR + PolyLR(power=1)
            for g, b in zip(opt.param_groups, base): g['lr'] = b * f
            it += 1
            if it % 50 == 0:
                log(f'it {it}/{max_iters} loss {loss.item():.4f} tac {0 if tac is None else tac.item():.3f} {(time.time()-t0)/60:.1f} min')
            if it % eval_every == 0 or it == max_iters:
                res = evaluate_asc(model, val_loader, device, max_batches=60)[0]; model.train()
                hist.append({'iter': it, **res}); log(f'  [val] {res}')
                if res['iou_tamp'] > best:
                    best = res['iou_tamp']; torch.save({'model': model.state_dict(), 'iter': it, 'val': res}, ckpt)
            if it >= max_iters: break
    return hist


# ---------------- evaluación (regla de EvalRTM) ----------------
@torch.no_grad()
def evaluate_asc(model, loader, device, max_batches=None, thr=0.5, save_dir=None, T=1.0, keep_probs=False):
    """Píxel: IoU/P/R/F1 acumulados sobre documentos alterados (confusión 'tamp' de EvalRTM) + IoU medio por imagen.
    Imagen: F1 de clasificación con score = pred.max() (un documento se declara alterado si predice algún píxel).
    save_dir: guarda las máscaras PNG (0/255) con el nombre original para `EvalRTM/run_eval.py`."""
    model.eval(); m = IoUMeter(); per_img = []; img_tp = img_fp = img_fn = img_tn = 0; probs, gts = [], []
    if save_dir: os.makedirs(save_dir, exist_ok=True)
    for b, batch in enumerate(loader):
        if max_batches and b >= max_batches: break
        with torch.autocast(device_type=device.type, enabled=(device.type == 'cuda')):
            logits, _, _ = run_model(model, batch, device)
        pr = torch.softmax(logits.float() / T, 1)[:, 1].cpu().numpy(); y = batch['label'].numpy()
        for k in range(pr.shape[0]):
            h, w = batch['valid_hw'][k].tolist(); p = pr[k, :h, :w]; g = y[k, :h, :w]; pred = (p > thr).astype(np.uint8)
            auth = bool(batch['authentic'][k]); tam_pred = pred.max() > 0
            if auth:
                img_fp += tam_pred; img_tn += (not tam_pred)
            else:
                img_tp += tam_pred; img_fn += (not tam_pred)
                m.add(pred, g); tp = (pred & g).sum(); per_img.append(tp / (pred.sum() + g.sum() - tp + 1e-6))
                if keep_probs: probs.append(p.astype(np.float16)); gts.append(g.astype(np.uint8))   # solo para calibrar (validación); float16 = mitad de RAM
            if save_dir:
                cv2.imwrite(os.path.join(save_dir, os.path.splitext(batch['name'][k])[0] + '.png'), pred * 255)
        if b % 50 == 0 and device.type == 'cuda': torch.cuda.empty_cache()
    r = m.result() if per_img else {'iou': 0.0, 'precision': 0.0, 'recall': 0.0, 'f1': 0.0}
    ip = img_tp / (img_tp + img_fp + 1e-8); ir = img_tp / (img_tp + img_fn + 1e-8)
    out = {'iou_tamp': r['iou'], 'pixel_precision': r['precision'], 'pixel_recall': r['recall'], 'pixel_f1': r['f1'],
           'iou_per_image': float(np.mean(per_img)) if per_img else 0.0,
           'image_f1': float(2 * ip * ir / (ip + ir + 1e-8)), 'image_fpr_authentic': float(img_fp / (img_fp + img_tn + 1e-8)),
           'n_tamp': len(per_img), 'n_auth': int(img_fp + img_tn)}
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in out.items()}, probs, gts


def asc_predict(model, device, T=1.0):
    """predict_fn para evaluate_late_fn: salida calibrada de ASC-Former + lo que necesita el módulo 2."""
    def f(batch):
        model.eval()
        with torch.no_grad(), torch.autocast(device_type=device.type, enabled=(device.type == 'cuda')):
            logits, _, _ = run_model(model, batch, device)
        h, w = batch['valid_hw'][0].tolist()
        prob = torch.softmax(logits.float() / T, 1)[0, 1].cpu().numpy()[:h, :w]
        rgb = batch['image_raw'][0].numpy().transpose(1, 2, 0).astype(np.uint8)[:h, :w]
        return prob, rgb, batch['dct_q'].numpy()[0, :h, :w], batch['label'].numpy()[0, :h, :w], bool(batch['authentic'][0])
    return f
