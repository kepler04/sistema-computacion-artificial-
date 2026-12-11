"""Compatibilidad PyTorch para FFDN–TDOC (ChatGPT v2.4).

FPN y FPNHead implementan únicamente la configuración fija publicada por TDOC.
Se conservan los nombres de los parámetros de OpenMMLab y se exige la carga
completa del checkpoint. No se requiere compilar MMCV ni reinstalar CUDA.
Referencias: mmsegmentation v1.2.2, necks/fpn.py y decode_heads/fpn_head.py.
"""
import math
import torch
from torch import nn
from torch.nn import functional as F


class ConvModule(nn.Module):
    """Conv2D y, cuando corresponde, BatchNorm/ReLU con nombres compatibles."""
    def __init__(self, cin, cout, kernel_size, padding=0, norm=False, activate=False):
        super().__init__()
        self.conv = nn.Conv2d(cin, cout, kernel_size, padding=padding, bias=not norm)
        if norm:
            self.bn = nn.BatchNorm2d(cout, eps=1e-5, momentum=0.1)
        self.norm = norm
        self.activate = activate

    def forward(self, x):
        x = self.conv(x)
        if self.norm:
            x = self.bn(x)
        return F.relu(x, inplace=True) if self.activate else x


class FPN(nn.Module):
    """Pirámide FPN de cuatro escalas: laterales 1×1 y salidas 3×3."""
    def __init__(self, in_channels, out_channels, num_outs=4, **kwargs):
        super().__init__()
        if len(in_channels) != 4 or num_outs != 4:
            raise ValueError('Esta compatibilidad solo admite la FPN publicada de 4 escalas.')
        unsupported = set(kwargs) - {'init_cfg'}
        if unsupported:
            raise ValueError(f'Configuración FPN no verificada: {unsupported}')
        self.lateral_convs = nn.ModuleList([ConvModule(c, out_channels, 1) for c in in_channels])
        self.fpn_convs = nn.ModuleList([ConvModule(out_channels, out_channels, 3, padding=1) for _ in in_channels])

    def forward(self, inputs):
        laterals = [layer(x) for layer, x in zip(self.lateral_convs, inputs)]
        for i in range(3, 0, -1):
            laterals[i-1] = laterals[i-1] + F.interpolate(laterals[i], size=laterals[i-1].shape[-2:], mode='nearest')
        return tuple(layer(x) for layer, x in zip(self.fpn_convs, laterals))


class FPNHead(nn.Module):
    """Cabeza semántica fija de TDOC: cuatro entradas de 256 y dos clases."""
    def __init__(self):
        super().__init__()
        self.conv_seg = nn.Conv2d(512, 2, 1)
        self.scale_heads = nn.ModuleList()
        for i in range(4):
            layers = []
            for k in range(max(1, i)):
                layers.append(ConvModule(256 if k == 0 else 512, 512, 3, padding=1, norm=True, activate=True))
                if i != 0:
                    layers.append(nn.Upsample(scale_factor=2, mode='bilinear', align_corners=False))
            self.scale_heads.append(nn.Sequential(*layers))

    def forward(self, xs):
        out = self.scale_heads[0](xs[0])
        for i in range(1, 4):
            out = out + F.interpolate(self.scale_heads[i](xs[i]), size=out.shape[-2:], mode='bilinear', align_corners=False)
        return self.conv_seg(out)


class Last3DecoderClassifier(nn.Module):
    """Clasificador auxiliar de TDOC; distinto de la regla «cualquier píxel»."""
    def __init__(self):
        super().__init__()
        self.mlp = nn.Sequential(nn.Linear(1539, 512), nn.GELU(), nn.Identity(), nn.Linear(512, 2))

    def forward(self, feats, logits):
        pooled = [torch.cat([F.adaptive_avg_pool2d(x, 1), F.adaptive_max_pool2d(x, 1)], 1).flatten(1) for x in feats[-3:]]
        p = logits.float().softmax(1)[:, 1].flatten(1)
        stats = torch.stack([p.mean(1), p.amax(1), p.topk(max(1, int(p.shape[1]*0.05)), dim=1).values.mean(1)], 1)
        return self.mlp(torch.cat(pooled + [stats.to(pooled[0].dtype)], 1))


class FFDNPortable(nn.Module):
    """FFDN con bloques publicados y cabezas equivalentes para una sola GPU."""
    def __init__(self):
        super().__init__()
        from p24_ffdn.timm_backbone import TimmDct
        from p24_ffdn.dwt_fpn import DWTFPN
        self.backbone = TimmDct(out_indices=(0, 1, 2, 3), fusion='ZERO')
        self.neck = DWTFPN(in_channels=[128, 256, 512, 1024], out_channels=256, num_outs=4)
        self.decode_head = FPNHead()
        self.classifier = Last3DecoderClassifier()

    def forward(self, inputs):
        features = self.neck(self.backbone(inputs))
        logits = F.interpolate(self.decode_head(features), size=inputs['x'].shape[-2:], mode='bilinear', align_corners=False)
        return logits, self.classifier(features, logits)


def load_ffdn_weights(model, path):
    """Quita solo prefijos de envoltura y carga todos los tensores sin recortar pesos."""
    source = torch.load(path, map_location='cpu', weights_only=True, mmap=True)
    if 'state_dict' in source:
        source = source['state_dict']
    prefixes = ('module.model.encoder._orig_mod.model.', 'module.model.encoder.model.',
                'model.encoder._orig_mod.model.', 'model.encoder.model.', 'module.', '')
    expected = model.state_dict()
    mapped = {}
    for key in expected:
        candidates = [prefix + key for prefix in prefixes if prefix + key in source]
        if len(candidates) != 1:
            raise ValueError(f'Peso ausente o ambiguo: {key}')
        tensor = source[candidates[0]]
        if tuple(tensor.shape) != tuple(expected[key].shape):
            raise ValueError(f'Dimensiones incompatibles en {key}: {tuple(tensor.shape)} != {tuple(expected[key].shape)}')
        mapped[key] = tensor
    result = model.load_state_dict(mapped, strict=True)
    return {'tensors_loaded': len(mapped), 'model_tensors': len(expected),
            'missing': list(result.missing_keys), 'unexpected': list(result.unexpected_keys)}
