
# ============================================================
# ffdn_oficial.py — Variante B-oficial: FFDN con el código y los pesos publicados (TDOC, Dhouib et al. 2026)
#
#   Reutiliza, tal cual, los dos adaptadores de la línea paralela (cuaderno v26):
#     prepare_vendor.py : descarga los 4 archivos oficiales de TDOC fijados a un commit y verificados por SHA-256
#                         (convnextv2.py, fph.py, timm_backbone.py, dwt_fpn.py) y sustituye el único import de MMSeg.
#     p24_compat.py     : FPN y FPNHead equivalentes en PyTorch puro + FFDNPortable + load_ffdn_weights (carga estricta).
#   Pesos: checkpoint público de preentrenamiento TDOC (537 MiB, Drive id 1NlBfM3HuTk2QGuFFw-gBPOWkUOyvu-bo,
#          SHA-256 393e60d6…). No está afinado en RTM ni en DocTamper.
#
#   Este módulo envuelve FFDNPortable con la MISMA firma que ffdn.FFDN: forward(img, dct, qtb) -> logits (B,2,H,W),
#   para que los seis cuadernos (B / C / D) funcionen sin cambios con CFG['BACKBONE'] = 'ffdn_oficial'.
#   Diferencias de entrada respecto a la FFDN propia (resueltas aquí):
#     · la tabla de cuantización va a un embedding de 64 entradas -> se recorta a [0, 63]
#     · ConvNeXtV2-base (128–1024 canales), no tiny; stride 32 -> relleno a múltiplos de 32
#     · variante C (4.º canal): se adapta la primera convolución (pesos RGB copiados, canal nuevo en cero)
# ============================================================
import os, sys, hashlib, shutil, time, urllib.request
from pathlib import Path
import torch, torch.nn as nn, torch.nn.functional as F

PRETRAIN_ID = '1NlBfM3HuTk2QGuFFw-gBPOWkUOyvu-bo'
PRETRAIN_SHA = '393e60d654244179cab7d4ae2012dac962ee4211076f73d8eac9fc4f5060d182'
PRETRAIN_BYTES = 562691229


def _sha256(path, chunk=8 << 20):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while b := f.read(chunk): h.update(b)
    return h.hexdigest()


def download_pretrained(dest_dir, persistent_dir=None):
    """Descarga (una vez) y verifica los pesos oficiales. persistent_dir: carpeta en Drive para no repetir la descarga.
    Si Drive devuelve HTML por cuota, descárguelos a mano desde el enlace y copie el .pth a persistent_dir."""
    dest_dir = Path(dest_dir); dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / 'ffdn_tdoc_pretrained.pth'
    saved = Path(persistent_dir) / 'ffdn_tdoc_pretrained.pth' if persistent_dir else None
    if not dest.is_file():
        if saved and saved.is_file():
            shutil.copyfile(saved, dest)
        else:
            url = f'https://drive.usercontent.google.com/download?id={PRETRAIN_ID}&export=download&confirm=t'
            tmp = dest.with_suffix('.part'); n = 0; t0 = time.time()
            print('Descargando pesos oficiales FFDN/TDOC (537 MiB)…', flush=True)
            with urllib.request.urlopen(url, timeout=60) as r:
                if 'text/html' in r.headers.get('Content-Type', ''):
                    raise RuntimeError('Drive devolvió una página (cuota). Descargue manualmente: '
                                       f'https://drive.google.com/uc?id={PRETRAIN_ID} y copie el .pth a {persistent_dir or dest_dir}')
                with open(tmp, 'wb') as f:
                    while chunk := r.read(8 << 20):
                        f.write(chunk); n += len(chunk)
                        if n % (64 << 20) == 0: print(f'  {n >> 20} MiB · {time.time() - t0:.0f} s', flush=True)
            tmp.replace(dest)
    if dest.stat().st_size != PRETRAIN_BYTES or _sha256(dest) != PRETRAIN_SHA:
        raise RuntimeError('Los pesos no coinciden con el checkpoint publicado (SHA-256). No se usan pesos no verificados.')
    if saved and not saved.is_file():
        saved.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(dest, saved)
    return str(dest)


def prepare_official_code(code_dir):
    """Descarga los archivos oficiales de TDOC (commit fijado, SHA verificado) en code_dir/p24_ffdn y los hace importables."""
    code_dir = Path(code_dir)
    sys.path.insert(0, str(code_dir)) if str(code_dir) not in sys.path else None
    from prepare_vendor import prepare_vendor          # de la línea paralela (v26)
    hashes = prepare_vendor(code_dir / 'p24_ffdn')
    return hashes


class FFDNOficial(nn.Module):
    """FFDN publicada (ConvNeXtV2-base + FPH + fusión zero-init + DWT-FPN + FPNHead) con la firma de ffdn.FFDN."""
    def __init__(self, weights_path, in_channels=3, code_dir='.'):
        super().__init__()
        prepare_official_code(code_dir)
        from p24_compat import FFDNPortable, load_ffdn_weights
        self.net = FFDNPortable()
        info = load_ffdn_weights(self.net, weights_path)
        assert not info['missing'] and not info['unexpected'], info
        self.chans = [128, 256, 512, 1024]
        self.use_fph = self.use_vem = self.use_wfe = True      # solo informativo (misma interfaz que ffdn.FFDN)
        if in_channels != 3:                                   # variante C: 4.º canal (mapa contextual)
            stem = self.net.backbone.timm_model.downsample_layers[0][0]   # Conv2d(3, 128, 4, 4)
            new = nn.Conv2d(in_channels, stem.out_channels, stem.kernel_size, stem.stride, stem.padding, bias=stem.bias is not None)
            with torch.no_grad():
                new.weight.zero_(); new.weight[:, :3] = stem.weight
                if stem.bias is not None: new.bias.copy_(stem.bias)
            self.net.backbone.timm_model.downsample_layers[0][0] = new

    def forward(self, img, dct, qtb):
        H, W = img.shape[-2:]
        Hp, Wp = -(-H // 64) * 64, -(-W // 64) * 64            # stride 32 del backbone x 2 de la DWT (WFE): múltiplos de 64
        if (Hp, Wp) != (H, W):
            img = F.pad(img, (0, Wp - W, 0, Hp - H)); dct = F.pad(dct, (0, Wp - W, 0, Hp - H))
        if qtb.dim() == 3: qtb = qtb.unsqueeze(1)          # la FPH oficial espera (B, 1, 8, 8)
        inputs = {'x': img, 'dct': dct.clamp(0, 20).long(), 'qtb': qtb.clamp(0, 63).long()}
        logits, _cls = self.net(inputs)
        return logits[:, :, :H, :W]


def build_ffdn_oficial(variant, weights_path, code_dir='.'):
    """A no aplica (la red publicada ya incluye frecuencia); B = pesos oficiales; C = + canal contextual."""
    if variant == 'A':
        raise ValueError("La variante A (solo RGB) no existe para los pesos oficiales; use BACKBONE='convnextv2_tiny'.")
    return FFDNOficial(weights_path, in_channels=4 if variant == 'C' else 3, code_dir=code_dir)
