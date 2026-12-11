
# ============================================================
# ascformer.py — Asymmetric Stream Contrastive Transformer (Luo et al., Pattern Recognition 2024), Fig. 8-9
#
#   RGB ──► MiT-B2 (flujo RGB) ──────────────────────────► f_rgb_i (i=1..4)
#   DCT / SRM / ELA ──► embeddings por dominio ──► CA Hub (CoVT, estadísticos, scorer, softmax) ──► flujo auxiliar MiT-B2 ──► f_aux_i
#   f_i = (1 − tanh λ)·f̂_rgb_i + tanh λ·FFN(CNA(f̂_rgb_i, f̂_aux_i, f̂_aux_i)),  i ∈ {2,3,4}    (ec. 10, GCNF)
#   {f_i} ──► fusión multiescala estilo SegFormer ──► F ──► decodificador ligero ──► mapa de probabilidad
#   Entrenamiento: L = CE + λ·TAC (ec. 11-12), λ = 0.05; muestreo desacoplado (Alg. 1) + banco de memoria (Alg. 2)
#
# Implementación standalone (sin MMSegmentation ni natten): la atención de vecindad se calcula con unfold.
# Las decisiones de diseño siguen el config oficial configs/ascformer/ascformer_rtm.py del repo DrLuo/RTM.
# ============================================================
import math
import numpy as np
import cv2
import torch, torch.nn as nn, torch.nn.functional as F
import segmentation_models_pytorch as smp


# ---------------- Dominios transformados (Sec. 4.2) ----------------
_ZZ = np.array([0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
                35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63])


def block_dct(img_bgr):
    """BlockDCT oficial: DCT 8x8 del canal Y (YCrCb), coeficientes en orden zigzag → (64, H/8, W/8) float32."""
    y = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2YCrCb)[:, :, 0].astype(np.float32)
    H, W = y.shape
    Hp, Wp = math.ceil(H / 8) * 8, math.ceil(W / 8) * 8
    y = np.pad(y, ((0, Hp - H), (0, Wp - W)), mode='edge')
    blocks = y.reshape(Hp // 8, 8, Wp // 8, 8).transpose(0, 2, 1, 3).reshape(-1, 8, 8)
    out = np.empty_like(blocks)
    for i in range(blocks.shape[0]):
        out[i] = cv2.dct(blocks[i])
    out = out.reshape(Hp // 8, Wp // 8, 64)[:, :, _ZZ]                  # zigzag
    return np.ascontiguousarray(out.transpose(2, 0, 1)) / 64.0          # escala suave


def ela(img_bgr, quality=80):
    """Error Level Analysis: |I − JPEG_q(I)| (3 canales, uint8). quality=80 como en el config oficial."""
    ok, enc = cv2.imencode('.jpg', img_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    dec = cv2.imdecode(enc, 1)
    return cv2.absdiff(img_bgr, dec)


class SRMConv(nn.Module):
    """SRMConv2d_simple oficial: 3 filtros fijos de 5x5 (KB/4, KV/12, 2º orden horizontal/2) sobre RGB, Hardtanh(-3,3)."""
    def __init__(self, inc=3, learnable=False):
        super().__init__()
        f1 = np.array([[0, 0, 0, 0, 0], [0, -1, 2, -1, 0], [0, 2, -4, 2, 0], [0, -1, 2, -1, 0], [0, 0, 0, 0, 0]], float) / 4
        f2 = np.array([[-1, 2, -2, 2, -1], [2, -6, 8, -6, 2], [-2, 8, -12, 8, -2], [2, -6, 8, -6, 2], [-1, 2, -2, 2, -1]], float) / 12
        f3 = np.array([[0, 0, 0, 0, 0], [0, 0, 0, 0, 0], [0, 1, -2, 1, 0], [0, 0, 0, 0, 0], [0, 0, 0, 0, 0]], float) / 2
        k = torch.tensor(np.repeat(np.array([[f1], [f2], [f3]]), inc, axis=1), dtype=torch.float32)   # (3, inc, 5, 5)
        self.kernel = nn.Parameter(k, requires_grad=learnable)

    def forward(self, x):                                                   # x: imagen RGB [0,255]
        return F.hardtanh(F.conv2d(x, self.kernel, padding=2), -3, 3)


# ---------------- MiT-B2 por etapas (flujo RGB y auxiliar) ----------------
class MiT(nn.Module):
    """Envoltorio de MixVisionTransformer de segmentation_models_pytorch (mit_b2, ImageNet) que expone cada etapa:
    stage(i, x[, embedded]) → (B, C_i, H/2^(i+1), W/2^(i+1)); canales (64,128,320,512)."""
    def __init__(self, name='mit_b2', weights='imagenet'):
        super().__init__()
        self.enc = smp.encoders.get_encoder(name, in_channels=3, depth=5, weights=weights)
        self.chans = [64, 128, 320, 512] if name == 'mit_b2' else list(self.enc.out_channels[2:])

    def stage(self, i, x, embedded=False):
        """Compatible con las dos API de smp: la antigua (patch_embed -> (tokens, H, W); bloques en ModuleList con
        forward(x, H, W)) y la actual (>=0.4: todo en NCHW, bloques en nn.Sequential)."""
        e = self.enc
        pe, blocks, norm = getattr(e, f'patch_embed{i}'), getattr(e, f'block{i}'), getattr(e, f'norm{i}')
        new_api = isinstance(blocks, nn.Sequential)
        if new_api:
            x = x if embedded else pe(x)                                      # NCHW en ambos casos
            return norm(blocks(x)).contiguous()
        if embedded:
            B, C, H, W = x.shape
            x = x.flatten(2).transpose(1, 2)
        else:
            x, H, W = pe(x)
        for blk in blocks:
            x = blk(x, H, W)
        x = norm(x)
        return x.reshape(x.shape[0], H, W, -1).permute(0, 3, 1, 2).contiguous()


# ---------------- Consistency-aware Aggregation Hub (Sec. 4.2, Fig. 9a-b) ----------------
class CoVT(nn.Module):
    """Consistency Volume Transformation (ec. 6): q,k = proyecciones 1x1; volumen de similitud coseno (HW×HW) con
    reducción espacial sr; estadísticos por posición (media, varianza, máx, mín) → (B,4,h,w)."""
    def __init__(self, c, sr=4):
        super().__init__()
        self.q, self.k, self.sr = nn.Conv2d(c, c, 1), nn.Conv2d(c, c, 1), sr

    def forward(self, x):
        B, C, H, W = x.shape
        xs = F.avg_pool2d(x, self.sr) if self.sr > 1 else x
        q = F.normalize(self.q(xs).flatten(2), dim=1)                        # B,C,N
        k = F.normalize(self.k(xs).flatten(2), dim=1)
        sim = torch.einsum('bcn,bcm->bnm', q, k)                             # B,N,N (coseno)
        stats = torch.stack([sim.mean(2), sim.var(2), sim.amax(2), sim.amin(2)], 1)   # B,4,N
        stats = stats.view(B, 4, xs.shape[2], xs.shape[3])
        return F.interpolate(stats, size=(H, W), mode='nearest') if self.sr > 1 else stats


class CAHub(nn.Module):
    """ModalSelectorV2 oficial: CoVT por dominio + scorer compartido (conv3x3→ReLU→1x1) + softmax entre dominios.
    Salida: embedding agregado Σ_m w_m·x_m y los pesos w (B,M,H,W)."""
    def __init__(self, c, n_modals, sr=4):
        super().__init__()
        self.covt = nn.ModuleList([CoVT(c, sr) for _ in range(n_modals)])
        self.scorer = nn.Sequential(nn.Conv2d(4, 16, 3, padding=1), nn.ReLU(inplace=True), nn.Conv2d(16, 1, 1))

    def forward(self, xs):
        w = torch.softmax(torch.cat([self.scorer(cv(x)) for cv, x in zip(self.covt, xs)], 1), 1)
        return sum(w[:, i:i + 1] * x for i, x in enumerate(xs)), w


# ---------------- Gated Cross Neighborhood-attention Fusion (Sec. 4.3, ec. 7-10) ----------------
class NeighborhoodAttention(nn.Module):
    """Atención de vecindad k×k (Hassani et al. 2023) con unfold: query en p, claves/valores en los k² vecinos de p,
    sesgo posicional relativo B(p, n(p)) aprendible. Modo 'self' (q=k=v) o 'cross' (q de un flujo, k/v de otro)."""
    def __init__(self, c, heads=4, k=5):
        super().__init__()
        self.h, self.k, self.d = heads, k, c // heads
        self.q, self.kv, self.proj = nn.Linear(c, c), nn.Linear(c, 2 * c), nn.Linear(c, c)
        self.rpb = nn.Parameter(torch.zeros(heads, k * k)); nn.init.trunc_normal_(self.rpb, std=0.02)

    def forward(self, xq, xkv):
        B, C, H, W = xq.shape
        q = self.q(xq.flatten(2).transpose(1, 2)).view(B, H * W, self.h, self.d)                       # B,N,h,d
        kv = self.kv(xkv.flatten(2).transpose(1, 2)).transpose(1, 2).reshape(B, 2 * C, H, W)
        kv = F.unfold(kv, self.k, padding=self.k // 2).view(B, 2, self.h, self.d, self.k * self.k, H * W)   # B,2,h,d,k²,N
        k, v = kv[:, 0], kv[:, 1]
        attn = torch.einsum('bnhd,bhdkn->bhnk', q, k) / math.sqrt(self.d) + self.rpb[None, :, None, :]
        attn = attn.softmax(-1)
        out = torch.einsum('bhnk,bhdkn->bnhd', attn, v).reshape(B, H * W, C)
        return self.proj(out).transpose(1, 2).reshape(B, C, H, W)


class GCNF(nn.Module):
    """NATFuserBlock oficial (kernel 5, gated, cross): NSA en cada flujo, CNA(q=RGB, k=v=Aux), FFN y compuerta tanh(λ).
    f = (1 − tanh λ)·f̂_rgb + tanh λ·FFN(CNA(f̂_rgb, f̂_aux, f̂_aux))   (ec. 10)."""
    def __init__(self, c, heads=4, k=5, mlp_ratio=4):
        super().__init__()
        self.n1, self.n2, self.n3, self.n4 = nn.LayerNorm(c), nn.LayerNorm(c), nn.LayerNorm(c), nn.LayerNorm(c)
        self.nsa_rgb, self.nsa_aux, self.cna = NeighborhoodAttention(c, heads, k), NeighborhoodAttention(c, heads, k), NeighborhoodAttention(c, heads, k)
        self.ffn = nn.Sequential(nn.Linear(c, c * mlp_ratio), nn.GELU(), nn.Linear(c * mlp_ratio, c))
        self.gate = nn.Parameter(torch.zeros(1))                            # λ aprendible (tanh(0)=0: arranca en RGB puro)

    @staticmethod
    def _ln(ln, x):
        return ln(x.flatten(2).transpose(1, 2)).transpose(1, 2).reshape(x.shape)

    def forward(self, f_rgb, f_aux):
        f_rgb = f_rgb + self.nsa_rgb(self._ln(self.n1, f_rgb), self._ln(self.n1, f_rgb))     # NSA (intra-adyacente)
        f_aux = f_aux + self.nsa_aux(self._ln(self.n2, f_aux), self._ln(self.n2, f_aux))
        a = self.cna(self._ln(self.n3, f_rgb), self._ln(self.n3, f_aux))                         # CNA (ec. 7-9)
        a = self.ffn(self._ln(self.n4, a).flatten(2).transpose(1, 2)).transpose(1, 2).reshape(a.shape)
        g = torch.tanh(self.gate)
        return (1 - g) * f_rgb + g * a


# ---------------- Decodificador (SegFormer-style) + cabeza contrastiva ----------------
class SegFormerFusion(nn.Module):
    def __init__(self, chans, c=256):
        super().__init__()
        self.proj = nn.ModuleList([nn.Conv2d(ch, c, 1) for ch in chans])
        self.fuse = nn.Sequential(nn.Conv2d(c * len(chans), c, 1, bias=False), nn.BatchNorm2d(c), nn.ReLU(inplace=True))

    def forward(self, feats):
        size = feats[0].shape[-2:]
        xs = [F.interpolate(p(f), size=size, mode='bilinear', align_corners=False) if f.shape[-2:] != size else p(f) for p, f in zip(self.proj, feats)]
        return self.fuse(torch.cat(xs, 1))                                   # F (B,256,H/4,W/4)


# ---------------- Tampered-Authentic Contrastive Learning (Sec. 4.4) ----------------
class TACModule(nn.Module):
    """Proyección de F a 128-d (L2), muestreo desacoplado (Alg. 1: Pmin, Pmax), banco de memoria por clase (Alg. 2)
    y pérdida SupCon multi-positivo (ec. 11, τ=0.07). Solo en entrenamiento."""
    def __init__(self, c=256, dim=128, p_min=512, p_max=1024, mem=256, tau=0.07):
        super().__init__()
        self.proj = nn.Sequential(nn.Conv2d(c, c, 1), nn.ReLU(inplace=True), nn.Conv2d(c, dim, 1))
        self.p_min, self.p_max, self.mem, self.tau = p_min, p_max, mem, tau
        # bancos de memoria del TAC: solo existen durante el entrenamiento; persistent=False evita que su tamaño variable rompa load_state_dict
        self.register_buffer('bank_t', torch.zeros(0, dim), persistent=False); self.register_buffer('bank_a', torch.zeros(0, dim), persistent=False)

    def _sample(self, z, y):                                                 # Alg. 1 (DSS)
        t_idx, a_idx = torch.where(y == 1)[0], torch.where(y == 0)[0]
        nt, na = len(t_idx), len(a_idx)
        if min(nt, na) < self.p_min:
            return None, None
        if nt < self.p_max:
            kt, ka = nt, min(na, 2 * self.p_max - nt)
        elif na < self.p_max:
            kt, ka = min(nt, 2 * self.p_max - na), na
        else:
            kt, ka = self.p_max, self.p_max
        st = t_idx[torch.randperm(nt, device=z.device)[:kt]]; sa = a_idx[torch.randperm(na, device=z.device)[:ka]]
        return (z[st], z[sa]), (t_idx, a_idx, st, sa)

    @torch.no_grad()
    def _update_bank(self, z, idx_all, idx_s, bank):                         # Alg. 2 (prioriza los no muestreados)
        uns = idx_all[~torch.isin(idx_all, idx_s)]
        if len(uns) >= self.mem:
            pick = uns[torch.randperm(len(uns), device=z.device)[:self.mem]]
        else:
            extra = idx_s[torch.randperm(len(idx_s), device=z.device)[:self.mem - len(uns)]]
            pick = torch.cat([uns, extra])
        return z[pick].detach()

    def forward(self, Fmap, mask):
        z = F.normalize(self.proj(Fmap), dim=1)                              # B,dim,h,w
        y = F.interpolate(mask[:, None].float(), size=z.shape[-2:], mode='nearest')[:, 0]
        z = z.permute(0, 2, 3, 1).reshape(-1, z.shape[1]); y = y.reshape(-1).long()
        samples, idx = self._sample(z, y)
        if samples is None:
            return z.new_zeros(())
        zt, za = samples
        t_idx, a_idx, st, sa = idx
        St = torch.cat([zt, self.bank_t.to(z.dtype)]); Sa = torch.cat([za, self.bank_a.to(z.dtype)])
        x = torch.cat([St, Sa]); lab = torch.cat([torch.ones(len(St)), torch.zeros(len(Sa))]).to(z.device)
        logits = x @ x.t() / self.tau
        logits = logits - logits.amax(1, keepdim=True).detach()
        self_mask = torch.eye(len(x), device=z.device, dtype=torch.bool)
        pos = (lab[:, None] == lab[None, :]) & ~self_mask
        exp = torch.exp(logits).masked_fill(self_mask, 0)
        log_prob = logits - torch.log(exp.sum(1, keepdim=True) + 1e-12)
        loss = -(log_prob * pos).sum(1) / pos.sum(1).clamp(min=1)
        loss = loss[:len(zt) + len(za)].mean()                                # anclas: solo muestras actuales
        self.bank_t = self._update_bank(z, t_idx, st, self.bank_t); self.bank_a = self._update_bank(z, a_idx, sa, self.bank_a)
        return loss


# ---------------- ASC-Former ----------------
class ASCFormer(nn.Module):
    """variant: 'rgb'  = SegFormer-B2 solo (línea base, fila 1 Tabla 3)
                'asc'  = ASC-Former completo (Aux + CA Hub + GCNF + TAC)
       modals: subconjunto de ('dct','srm','ela') (Tabla 4).  use_gcnf=False → fusión por concatenación (Tabla 5).
       in_extra: canales adicionales en la imagen RGB (p. ej. el mapa contextual del proyecto, variante C)."""
    def __init__(self, variant='asc', modals=('dct', 'srm', 'ela'), use_gcnf=True, use_tac=True, in_extra=0,
                 backbone='mit_b2', weights='imagenet', hub_stages=(1, 2), tac_pmin=512, tac_pmax=1024):
        super().__init__()
        self.variant, self.modals, self.use_gcnf, self.use_tac, self.hub_stages = variant, list(modals), use_gcnf, use_tac, hub_stages
        self.rgb = MiT(backbone, weights)
        ch = self.rgb.chans
        if in_extra:                                                         # adapta el primer patch embed a 3+in_extra canales
            pe = self.rgb.enc.patch_embed1.proj
            new = nn.Conv2d(3 + in_extra, pe.out_channels, pe.kernel_size, pe.stride, pe.padding)
            with torch.no_grad():
                new.weight[:, :3] = pe.weight; new.weight[:, 3:] = 0; new.bias.copy_(pe.bias)
            self.rgb.enc.patch_embed1.proj = new
        if variant == 'asc':
            self.aux = MiT(backbone, weights)
            self.srm = SRMConv()
            self.embed = nn.ModuleDict()                                     # embeddings por dominio a H/4, 64 ch (Fig. 8, I¹_A)
            for m in self.modals:
                if m == 'dct':
                    self.embed[m] = nn.Sequential(nn.Conv2d(64, 64, 3, padding=1, bias=False), nn.BatchNorm2d(64), nn.GELU(),
                                                  nn.Conv2d(64, 128, 3, padding=1, groups=64, bias=False), nn.BatchNorm2d(128), nn.GELU(),
                                                  nn.Conv2d(128, ch[0], 1), nn.Upsample(scale_factor=2, mode='bilinear', align_corners=False))   # DCTProcessor: H/8 → H/4
                else:
                    self.embed[m] = nn.Sequential(nn.Conv2d(3, ch[0], 7, stride=4, padding=3), nn.BatchNorm2d(ch[0]), nn.GELU())
            self.hub1 = CAHub(ch[0], len(self.modals), sr=4)
            self.down = nn.ModuleDict({m: nn.Conv2d(ch[0], ch[1], 3, stride=2, padding=1) for m in self.modals})   # I²_A (Fig. 8)
            self.hub2 = CAHub(ch[1], len(self.modals), sr=2)
            if use_gcnf:
                self.fuse = nn.ModuleList([GCNF(ch[i]) for i in (1, 2, 3)])          # etapas 2,3,4 (ec. 10)
            else:
                self.fuse = nn.ModuleList([nn.Conv2d(2 * ch[i], ch[i], 1) for i in (1, 2, 3)])
        self.decoder = SegFormerFusion(ch, 256)
        self.cls = nn.Sequential(nn.Dropout2d(0.1), nn.Conv2d(256, 2, 1))
        if variant == 'asc' and use_tac:
            self.tac = TACModule(256, p_min=tac_pmin, p_max=tac_pmax)

    def _fuse(self, i, fr, fa):
        return self.fuse[i](fr, fa) if self.use_gcnf else self.fuse[i](torch.cat([fr, fa], 1))

    def forward(self, img, img_raw=None, dct=None, ela_img=None, mask=None):
        """img: RGB normalizado (+ canales extra); img_raw: RGB [0,255] para SRM; dct: (B,64,H/8,W/8); ela_img: (B,3,H,W) [0,255].
        Devuelve (logits a resolución completa, F, pérdida TAC o None)."""
        H, W = img.shape[-2:]
        f1 = self.rgb.stage(1, img)
        if self.variant != 'asc':
            f2 = self.rgb.stage(2, f1); f3 = self.rgb.stage(3, f2); f4 = self.rgb.stage(4, f3)
            Fm = self.decoder([f1, f2, f3, f4])
            return F.interpolate(self.cls(Fm), size=(H, W), mode='bilinear', align_corners=False), Fm, None
        dom = {}
        if 'dct' in self.modals: dom['dct'] = self.embed['dct'](dct)
        if 'srm' in self.modals: dom['srm'] = self.embed['srm'](self.srm(img_raw / 255.0))
        if 'ela' in self.modals: dom['ela'] = self.embed['ela'](ela_img / 255.0)
        xs = [F.interpolate(dom[m], size=f1.shape[-2:], mode='bilinear', align_corners=False) if dom[m].shape[-2:] != f1.shape[-2:] else dom[m] for m in self.modals]
        agg1, self.w1 = self.hub1(xs)
        a1 = self.aux.stage(1, agg1, embedded=True)                          # flujo auxiliar, etapa 1
        if 2 in self.hub_stages:
            xs2 = [self.down[m](x + a1) for m, x in zip(self.modals, xs)]     # embeddings actualizados por f_aux y reducidos
            agg2, self.w2 = self.hub2(xs2)
            a2 = self.aux.stage(2, agg2, embedded=True)
        else:
            a2 = self.aux.stage(2, a1)
        f2 = self._fuse(0, self.rgb.stage(2, f1), a2)
        a3 = self.aux.stage(3, a2); f3 = self._fuse(1, self.rgb.stage(3, f2), a3)
        a4 = self.aux.stage(4, a3); f4 = self._fuse(2, self.rgb.stage(4, f3), a4)
        Fm = self.decoder([f1, f2, f3, f4])
        logits = F.interpolate(self.cls(Fm), size=(H, W), mode='bilinear', align_corners=False)
        tac = self.tac(Fm, mask) if (self.training and self.use_tac and mask is not None) else None
        return logits, Fm, tac


def param_groups(model, lr, wd=0.01, head_mult=10.0):
    """paramwise_cfg oficial: sin decay en normas/sesgos/rpb; lr×10 en la cabeza (decoder+cls)."""
    decay, no_decay, head = [], [], []
    for n, p in model.named_parameters():
        if not p.requires_grad: continue
        if n.startswith('decoder') or n.startswith('cls') or n.startswith('tac'): head.append(p)
        elif p.ndim <= 1 or 'rpb' in n or 'gate' in n or 'norm' in n: no_decay.append(p)
        else: decay.append(p)
    return [{'params': decay, 'lr': lr, 'weight_decay': wd}, {'params': no_decay, 'lr': lr, 'weight_decay': 0.0},
            {'params': head, 'lr': lr * head_mult, 'weight_decay': wd}]


def load_asc_checkpoint(model, path, device='cpu'):
    """Carga un checkpoint de ASCFormer ignorando los bancos de memoria del TAC (tac.bank_*), que son estado
    transitorio de entrenamiento de tamaño variable y no intervienen en la inferencia."""
    ck = torch.load(path, map_location=device)
    sd = ck['model'] if isinstance(ck, dict) and 'model' in ck else ck
    sd = {k: v for k, v in sd.items() if not k.startswith('tac.bank_')}
    info = model.load_state_dict(sd, strict=False)
    bad = [k for k in info.missing_keys if not k.startswith('tac.bank_')] + list(info.unexpected_keys)
    assert not bad, f'Claves inesperadas o ausentes al cargar {path}: {bad}'
    return ck
