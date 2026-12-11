
# ============================================================
# ffdn.py — Feature Fusion and Decomposition Network (Chen et al., ECCV 2024), Fig. 2 y Fig. 4
#
#   Imagen ─► ConvNeXtV2 (E1,E2) ─► Fv1 (H/4), Fv2 (H/8) ──┐
#   DCT·T  ─► FPH (de DTD, Qu et al. 2023) ─► Fd (H/8) ────┤ VEM (ec. 2-3) ─► F2 ─► E3 ─► F3 ─► E4 ─► F4
#   {F1,F2,F3,F4} ─► WFE: LWD (Haar aprendible, ec. 4-5) ─► FFM (GFA/WLM) ─► F1', F4' (ec. 6)
#   {F1',F2,F3,F4'} ─► cabeza FPN ─► p (ec. 7)      pérdida: CE + Lovász (ec. 8)
#
# Interruptores use_fph / use_vem / use_wfe reproducen las filas de la Tabla 2 (ablación).
# El canal de contexto (módulo 2 del proyecto) entra como 4º canal de la imagen (variante C).
# ============================================================
import torch, torch.nn as nn, torch.nn.functional as F
import timm


# ---------------- bloques básicos ----------------
class ConvBlock(nn.Sequential):
    """Conv + BN + ReLU (k=1 en el VEM, k=3 en el WFE, como indica el paper)."""
    def __init__(self, cin, cout, k=1, d=1, groups=1):
        super().__init__(nn.Conv2d(cin, cout, k, padding=d * (k - 1) // 2, dilation=d, groups=groups, bias=False),
                         nn.BatchNorm2d(cout), nn.ReLU(inplace=True))


class ChannelAttention(nn.Module):
    def __init__(self, c, r=8):
        super().__init__()
        self.fc = nn.Sequential(nn.Conv2d(c, max(c // r, 8), 1), nn.ReLU(inplace=True), nn.Conv2d(max(c // r, 8), c, 1))
    def forward(self, x):
        return x * torch.sigmoid(self.fc(F.adaptive_avg_pool2d(x, 1)) + self.fc(F.adaptive_max_pool2d(x, 1)))


class SpatialAttention(nn.Module):
    def __init__(self, k=7):
        super().__init__(); self.conv = nn.Conv2d(2, 1, k, padding=k // 2)
    def forward(self, x):
        return x * torch.sigmoid(self.conv(torch.cat([x.mean(1, keepdim=True), x.amax(1, keepdim=True)], 1)))


class MBConv(nn.Module):
    """Bloque MBConv (EfficientNet) usado en la FPH oficial de DTD: expand 1x1 x6, depthwise 3x3, SE 0.25, proyección, residual."""
    def __init__(self, c, expand=6, se=0.25):
        super().__init__()
        h = c * expand
        self.expand = nn.Sequential(nn.Conv2d(c, h, 1, bias=False), nn.BatchNorm2d(h), nn.SiLU(inplace=True))
        self.dw = nn.Sequential(nn.Conv2d(h, h, 3, padding=1, groups=h, bias=False), nn.BatchNorm2d(h), nn.SiLU(inplace=True))
        s = max(1, int(c * se))
        self.se = nn.Sequential(nn.AdaptiveAvgPool2d(1), nn.Conv2d(h, s, 1), nn.SiLU(inplace=True), nn.Conv2d(s, h, 1), nn.Sigmoid())
        self.proj = nn.Sequential(nn.Conv2d(h, c, 1, bias=False), nn.BatchNorm2d(c))
    def forward(self, x):
        y = self.dw(self.expand(x)); y = y * self.se(y)
        return self.proj(y) + x


class AddCoords(nn.Module):
    """CoordConv (como en la FPH oficial): añade canales x, y, r normalizados."""
    def forward(self, x):
        B, _, H, W = x.shape
        yy = torch.linspace(-1, 1, H, device=x.device, dtype=x.dtype).view(1, 1, H, 1).expand(B, 1, H, W)
        xx = torch.linspace(-1, 1, W, device=x.device, dtype=x.dtype).view(1, 1, 1, W).expand(B, 1, H, W)
        rr = torch.sqrt((xx - 0.5) ** 2 + (yy - 0.5) ** 2)
        return torch.cat([x, xx, yy, rr], 1)


# ---------------- Frequency Perception Head (heredada de DTD, Sec. 3.2) ----------------
class FPH(nn.Module):
    """Réplica de models/fph.py del repo oficial de DocTamper:
       one-hot(|DCT| 0..20) ─► conv 3x3 dilatación 8 ─► 1x1 (16 ch)
       × embedding de la tabla de cuantización T (por posición 8x8)  = 'frecuencia decodificada' D·T
       concat[D·T, D] + coordenadas ─► conv 8x8 paso 8 (alineada con el BAG) ─► 3×MBConv ─► Fd (256 ch, H/8)."""
    def __init__(self, c_out=256, qt_max=256):
        super().__init__()
        self.obembed = nn.Embedding.from_pretrained(torch.eye(21), freeze=True)
        self.qtembed = nn.Embedding(qt_max, 16)
        self.conv1 = nn.Sequential(nn.Conv2d(21, 64, 3, padding=8, dilation=8), nn.BatchNorm2d(64, momentum=0.01), nn.ReLU(inplace=True))
        self.conv2 = nn.Sequential(nn.Conv2d(64, 16, 1, bias=False), nn.BatchNorm2d(16, momentum=0.01), nn.ReLU(inplace=True))
        self.addcoords = AddCoords()
        self.conv0 = nn.Sequential(nn.Conv2d(35, c_out, 8, stride=8, bias=False), nn.BatchNorm2d(c_out, momentum=0.01), nn.ReLU(inplace=True),
                                   MBConv(c_out), MBConv(c_out), MBConv(c_out))
        self.qt_max = qt_max

    def forward(self, dct, qtb):
        x = self.conv2(self.conv1(self.obembed(dct.clamp(0, 20)).permute(0, 3, 1, 2).contiguous()))  # B,16,H,W
        B, C, H, W = x.shape
        q = self.qtembed(qtb.clamp(0, self.qt_max - 1).long()).permute(0, 3, 1, 2)                   # B,16,8,8
        q = q.repeat(1, 1, H // 8, W // 8)                                                              # tabla tejada
        return self.conv0(self.addcoords(torch.cat([x * q, x], 1)))


# ---------------- Visual Enhancement Module (Sec. 3.3, ec. 2-3) ----------------
class VEM(nn.Module):
    def __init__(self, c_v, c_d):
        super().__init__()
        c = c_v + c_d
        self.ca, self.sa = ChannelAttention(c), SpatialAttention()
        self.block = ConvBlock(c, c_v, k=1)
        self.zero = nn.Conv2d(c_v, c_v, 1)
        nn.init.zeros_(self.zero.weight); nn.init.zeros_(self.zero.bias)   # ec. 3: el RGB manda al inicio

    def forward(self, fv2, fd):
        if fd.shape[-2:] != fv2.shape[-2:]:
            fd = F.interpolate(fd, size=fv2.shape[-2:], mode='bilinear', align_corners=False)
        x = torch.cat([fv2, fd], 1)
        f_enh = self.block(self.ca(x) + self.sa(x))                        # ec. 2
        return self.zero(f_enh) + fv2                                       # ec. 3


# ---------------- Wavelet-like Frequency Enhancement (Sec. 3.4, Fig. 4) ----------------
class LWD(nn.Module):
    """Learnable Wavelet-like Decomposition (ec. 4-5): núcleos 2x2 de paso 2 inicializados como Haar
    ([[1,1],[1,1]] → LL, [[1,-1],[-1,1]] → HH), aprendibles por canal (Tabla 4a: fijarlos empeora).
    Cada componente pasa por ConvBlock 3x3 → CA → SA y se proyecta a c_out."""
    def __init__(self, c_in, c_out):
        super().__init__()
        self.ll = nn.Conv2d(c_in, c_in, 2, stride=2, groups=c_in, bias=False)
        self.hh = nn.Conv2d(c_in, c_in, 2, stride=2, groups=c_in, bias=False)
        with torch.no_grad():
            self.ll.weight.copy_(torch.tensor([[1., 1.], [1., 1.]]).view(1, 1, 2, 2).repeat(c_in, 1, 1, 1) / 2)
            self.hh.weight.copy_(torch.tensor([[1., -1.], [-1., 1.]]).view(1, 1, 2, 2).repeat(c_in, 1, 1, 1) / 2)
        self.lf = nn.Sequential(ConvBlock(c_in, c_out, k=3), ChannelAttention(c_out), SpatialAttention())
        self.hf = nn.Sequential(ConvBlock(c_in, c_out, k=3), ChannelAttention(c_out), SpatialAttention())

    def forward(self, x):
        if x.shape[-1] % 2 or x.shape[-2] % 2:
            x = F.pad(x, (0, x.shape[-1] % 2, 0, x.shape[-2] % 2))
        return self.lf(self.ll(x)), self.hf(self.hh(x))                    # F_i^LF, F_i^HF


class GFA(nn.Module):
    """Guidance-based Feature Aggregation (He et al., CVPR 2023) con Window-based Linear Model:
    alinea el nivel inferior F_{i-1} (p) con el superior F_i (guía I) mediante un modelo lineal por ventana
    (filtro guiado): a = cov(I,p)/(var(I)+eps) [σ], b = mean(p) − a·mean(I) [μ]; q = mean(a)·I + mean(b).
    Salida = ConvBlock(q + p), que se aplica recursivamente al siguiente nivel (Fig. 4)."""
    def __init__(self, c, win=5, eps=1e-3):
        super().__init__(); self.win, self.eps = win, eps
        self.out = ConvBlock(c, c, k=3)

    def _mean(self, x):
        return F.avg_pool2d(x, self.win, stride=1, padding=self.win // 2, count_include_pad=False)

    def forward(self, f_low, f_high):
        I = F.interpolate(f_high, size=f_low.shape[-2:], mode='bilinear', align_corners=False)
        p = f_low
        mI, mp = self._mean(I), self._mean(p)
        cov = self._mean(I * p) - mI * mp
        var = self._mean(I * I) - mI * mI
        a = cov / (var + self.eps)                                          # σ
        b = mp - a * mI                                                     # μ
        q = self._mean(a) * I + self._mean(b)
        return self.out(q + p)


class WFE(nn.Module):
    """Entrada {F1,F2,F3,F4}; salida F1', F4' (ec. 6). Dos FFM (LF y HF), cada una con 3 GFA en cascada
    F4→F3→F2→F1. Siguiendo el texto de la Sec. 3.4: F1 (alta resolución) se fusiona con F̂^HF y
    F4 (escala amplia) con F̂^LF (la ec. 6 impresa los tiene intercambiados)."""
    def __init__(self, chans, c_w=128):
        super().__init__()
        self.lwd = nn.ModuleList([LWD(c, c_w) for c in chans])
        self.ffm_lf = nn.ModuleList([GFA(c_w) for _ in range(3)])
        self.ffm_hf = nn.ModuleList([GFA(c_w) for _ in range(3)])
        self.fuse1 = nn.Conv2d(c_w + chans[0], chans[0], 1)
        self.fuse4 = nn.Conv2d(c_w + chans[3], chans[3], 1)

    def _ffm(self, feats, gfas):
        x = feats[3]
        for gfa, f in zip(gfas, feats[2::-1]):                            # F3, F2, F1
            x = gfa(f, x)
        return x

    def forward(self, f1, f2, f3, f4):
        lf, hf = zip(*[m(f) for m, f in zip(self.lwd, (f1, f2, f3, f4))])
        hf_hat = self._ffm(hf, self.ffm_hf)                                 # resolución de F1^HF (H/8)
        lf_hat = self._ffm(lf, self.ffm_lf)
        hf_up = F.interpolate(hf_hat, size=f1.shape[-2:], mode='bilinear', align_corners=False)
        lf_dn = F.interpolate(lf_hat, size=f4.shape[-2:], mode='bilinear', align_corners=False)
        f1p = self.fuse1(torch.cat([hf_up, f1], 1))
        f4p = self.fuse4(torch.cat([lf_dn, f4], 1))
        return f1p, f4p


# ---------------- Cabeza FPN (Lin et al. 2017; configuración tipo MMSeg/smp) ----------------
class FPNHead(nn.Module):
    def __init__(self, chans, c=256, seg_c=128, classes=2, dropout=0.1):
        super().__init__()
        self.lateral = nn.ModuleList([nn.Conv2d(ch, c, 1) for ch in chans])
        self.smooth = nn.ModuleList([nn.Conv2d(c, c, 3, padding=1) for _ in chans])
        self.seg = nn.ModuleList([nn.Sequential(nn.Conv2d(c, seg_c, 3, padding=1, bias=False), nn.GroupNorm(32, seg_c), nn.ReLU(inplace=True)) for _ in chans])
        self.drop = nn.Dropout2d(dropout)
        self.cls = nn.Conv2d(seg_c, classes, 1)

    def forward(self, feats):
        lat = [l(f) for l, f in zip(self.lateral, feats)]
        for i in range(len(lat) - 2, -1, -1):
            lat[i] = lat[i] + F.interpolate(lat[i + 1], size=lat[i].shape[-2:], mode='nearest')
        out = 0
        for i, (s, g) in enumerate(zip(self.smooth, self.seg)):
            x = g(s(lat[i]))
            out = out + (x if i == 0 else F.interpolate(x, size=lat[0].shape[-2:], mode='bilinear', align_corners=False))
        return self.cls(self.drop(out))


# ---------------- FFDN completo ----------------
class FFDN(nn.Module):
    """backbone: 'convnextv2_base' (paper) o 'convnextv2_tiny' (para T4). in_channels=4 añade el canal contextual."""
    def __init__(self, backbone='convnextv2_tiny', in_channels=3, classes=2, use_fph=True, use_vem=True, use_wfe=True,
                 pretrained=True, c_w=128):
        super().__init__()
        name = {'convnextv2_base': 'convnextv2_base.fcmae_ft_in22k_in1k', 'convnextv2_tiny': 'convnextv2_tiny.fcmae_ft_in22k_in1k',
                'convnextv2_nano': 'convnextv2_nano.fcmae_ft_in22k_in1k'}.get(backbone, backbone)
        self.backbone = timm.create_model(name, pretrained=pretrained, in_chans=in_channels, num_classes=0)
        with torch.no_grad():
            x = self.backbone.stem(torch.zeros(1, in_channels, 64, 64)); chans = []
            for st in self.backbone.stages:
                x = st(x); chans.append(x.shape[1])
        self.chans = chans                                                  # tiny: (96,192,384,768); base: (128,256,512,1024)
        self.use_fph, self.use_vem, self.use_wfe = use_fph, use_vem, use_wfe
        if use_fph:
            self.fph = FPH(256)
            if use_vem:
                self.vem = VEM(chans[1], 256)
            else:                                                           # fila 'FPH sin VEM' de la Tabla 2: fusión directa estilo DTD
                self.fuse = ConvBlock(chans[1] + 256, chans[1], k=1)
        if use_wfe:
            self.wfe = WFE(chans, c_w)
        self.head = FPNHead(chans, classes=classes)

    def forward(self, img, dct=None, qtb=None):
        H, W = img.shape[-2:]
        st = self.backbone.stages
        x = self.backbone.stem(img)
        f1 = st[0](x)                                                       # Fv1 = E1(I)   H/4
        fv2 = st[1](f1)                                                     # Fv2 = E2(Fv1) H/8
        if self.use_fph:
            fd = self.fph(dct, qtb)                                         # Fd = FPH(D,T) H/8
            f2 = self.vem(fv2, fd) if self.use_vem else self.fuse(torch.cat([fv2, F.interpolate(fd, size=fv2.shape[-2:], mode='bilinear', align_corners=False)], 1))
        else:
            f2 = fv2
        f3 = st[2](f2); f4 = st[3](f3)                                      # H/16, H/32
        if self.use_wfe:
            f1, f4 = self.wfe(f1, f2, f3, f4)                               # F1', F4'
        p = self.head([f1, f2, f3, f4])                                     # ec. 7
        return F.interpolate(p, size=(H, W), mode='bilinear', align_corners=False)


def build_ffdn(variant='B', backbone='convnextv2_tiny', pretrained=True):
    """A: solo ConvNeXtV2+FPN (fila 1 Tabla 2) · B: FFDN completo (paper) · C: FFDN + canal contextual (proyecto).
    Para otras filas de la ablación usar FFDN(...) con los interruptores directamente."""
    if variant == 'A':
        return FFDN(backbone, 3, use_fph=False, use_vem=False, use_wfe=False, pretrained=pretrained)
    if variant == 'B':
        return FFDN(backbone, 3, pretrained=pretrained)
    if variant == 'C':
        return FFDN(backbone, 4, pretrained=pretrained)
    raise ValueError(variant)
