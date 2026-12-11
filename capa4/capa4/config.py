"""Configuración de la Capa 4: config.yaml (fijos y configurables) + calibracion.json (calibrados, viaja con el checkpoint)."""
import os, json, hashlib
try:
    import yaml
except ImportError:
    yaml = None

DEFAULTS = {
    'device': 'auto', 'tile': 512, 'overlap': 64, 'max_side': 768, 'min_area': 16, 'k_context': 12, 'max_regiones': 20,
    'modo_contexto': 'rescore', 'alpha': 0.5, 'zcut': 0.1, 'fpr_objetivo': 0.05,
    'max_bytes': 25 * 1024 * 1024, 'max_lado': 4000,
    'modelos_dir': 'modelos', 'pesos_tdoc': 'ffdn_tdoc_pretrained.pth', 'checkpoint': 'capa4_rtm_B_ffdn.pth', 'calibracion': 'calibracion.json',
}

def _sha256(path, chunk=8 << 20):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while b := f.read(chunk): h.update(b)
    return h.hexdigest()

def cargar(config_path=None, modelos_dir=None):
    cfg = dict(DEFAULTS)
    config_path = config_path or os.environ.get('CAPA4_CONFIG', 'config.yaml')
    if os.path.exists(config_path):
        with open(config_path) as f:
            cfg.update(yaml.safe_load(f) if yaml else json.load(f))
    cfg['modelos_dir'] = modelos_dir or os.environ.get('CAPA4_MODELOS', cfg['modelos_dir'])
    cfg['device'] = os.environ.get('CAPA4_DEVICE', cfg['device'])
    cal_path = os.path.join(cfg['modelos_dir'], cfg['calibracion'])
    with open(cal_path) as f: cal = json.load(f)
    cfg['calibracion_valores'] = cal
    ck = os.path.join(cfg['modelos_dir'], cfg['checkpoint'])
    cfg['checkpoint_path'] = ck; cfg['pesos_tdoc_path'] = os.path.join(cfg['modelos_dir'], cfg['pesos_tdoc'])
    if cal.get('checkpoint_sha256') and os.path.exists(ck):
        real = _sha256(ck)
        if real != cal['checkpoint_sha256']:
            raise RuntimeError(f'El checkpoint {ck} no coincide con calibracion.json (SHA-256 {real[:12]} != {cal["checkpoint_sha256"][:12]}): calibración y pesos deben desplegarse juntos')
    cfg['model_version'] = f"ffdn_oficial-{cal.get('etiqueta', 'B')}-fusion_late-{cfg['modo_contexto']}{cfg['alpha']}-cal{cal.get('fecha', '')}"
    return cfg
