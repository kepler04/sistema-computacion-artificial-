"""Proceso de la Capa 4 (v1), siete pasos: entrada -> decodificación -> módulo 1 -> FFDN -> regiones -> módulo 2 (rescore) -> módulo 4.
Uso:  c = Capa4(); informe = c.analizar(jpeg_bytes, doc_id='...', opciones={...})
El modelo se carga una vez; cada documento recorre los siete pasos sin entrenamiento."""
import os, io, time, json, hashlib, math
import numpy as np, cv2, torch
from . import config as _config

MEAN = np.array([0.485, 0.456, 0.406], np.float32); STD = np.array([0.229, 0.224, 0.225], np.float32)


class ErrorCapa4(Exception):
    def __init__(self, codigo, msg): super().__init__(msg); self.codigo = codigo


class Capa4:
    def __init__(self, config_path=None, modelos_dir=None):
        self.cfg = _config.cargar(config_path, modelos_dir); cfg = self.cfg; cal = cfg['calibracion_valores']
        dev = cfg['device']
        self.device = torch.device('cuda' if (dev == 'auto' and torch.cuda.is_available()) or dev == 'cuda' else 'cpu')
        from rtm_core import FFDNOnRTM
        from ascformer import load_asc_checkpoint
        from ffdn_oficial import download_pretrained
        pesos = cfg['pesos_tdoc_path'] if os.path.exists(cfg['pesos_tdoc_path']) else download_pretrained(cfg['modelos_dir'])
        self.model = FFDNOnRTM(pesos, code_dir=cfg['modelos_dir'], with_context=False).to(self.device)
        if os.path.exists(cfg['checkpoint_path']): load_asc_checkpoint(self.model, cfg['checkpoint_path'], self.device)
        self.model.eval()
        self.T = float(cal['temperature']); self.thr = float(cal['pixel_threshold'])
        self.thr_doc = float(cal['doc_threshold_fpr5']); self.thr_doc_deg = float(cal['doc_threshold_fpr3']) if cal.get('doc_threshold_fpr3') else self.thr_doc   # sin salto automático: solo si está calibrado (x1,1 dejaba 1/127 alterados a revisión en CP-RTM)
        self.m1 = cal.get('modulo1', {'sharpness_min': 150.0, 'noise_max': 8.0})

    # ---- paso 1 ----
    def _validar(self, jpeg_bytes, sha_esperado):
        if not jpeg_bytes or len(jpeg_bytes) > self.cfg['max_bytes']: raise ErrorCapa4('ERROR_ENTRADA', 'tamaño inválido')
        sha = hashlib.sha256(jpeg_bytes).hexdigest()
        if sha_esperado and sha != sha_esperado: raise ErrorCapa4('ERROR_ENTRADA', 'el SHA-256 no coincide con el declarado')
        if not jpeg_bytes[:2] == b'\xff\xd8': raise ErrorCapa4('ERROR_ENTRADA', 'no es JPEG (la Capa 3 debe convertir PNG/PDF a JPEG 95)')
        return sha

    # ---- paso 2 ----
    def _decodificar(self, jpeg_bytes):
        from core_data import decode_jpeg, dct_coefs_from_jpeg_bytes, HAS_JPEGIO
        img = decode_jpeg(jpeg_bytes)                      # BGR uint8
        H, W = img.shape[:2]
        if max(H, W) > self.cfg['max_lado']: raise ErrorCapa4('ERROR_ENTRADA', f'lado mayor de {self.cfg["max_lado"]} px; la Capa 3 debe reducir')
        coef, qt = dct_coefs_from_jpeg_bytes(jpeg_bytes)
        Hp, Wp = math.ceil(H / 32) * 32, math.ceil(W / 32) * 32
        img_p = np.pad(img, ((0, Hp - H), (0, Wp - W), (0, 0)))
        rgb = cv2.cvtColor(img_p, cv2.COLOR_BGR2RGB)
        d = np.zeros((Hp, Wp), np.int64); hh, ww = min(Hp, coef.shape[0]), min(Wp, coef.shape[1]); d[:hh, :ww] = np.clip(np.abs(coef[:hh, :ww]), 0, 20)
        return rgb, d, np.asarray(qt, np.int64).reshape(8, 8), (H, W), bool(HAS_JPEGIO)

    # ---- paso 3 ----
    def _modulo1(self, rgb, qt):
        from core_modules import characterize_capture
        cap = characterize_capture(rgb, qt); m1 = self.m1
        sharp = cap.get('sharpness_lapvar'); noise = cap.get('noise_std')
        # v1: solo nitidez. El ruido medido en papel térmico es textura del papel (10-12 en fotos nítidas), no de la cámara;
        # el criterio de ruido queda informativo hasta calibrarlo con auténticos propios (noise_max: null lo desactiva).
        cap['captura_degradada'] = bool((sharp is not None and sharp < m1['sharpness_min']) or
                                        (m1.get('noise_max') is not None and noise is not None and noise > m1['noise_max']))
        return cap

    # ---- paso 4 ----
    @torch.no_grad()
    def _ffdn(self, rgb, dct_q, qtb):
        from core_torch import ffdn_logits_tiled
        x = torch.from_numpy(((rgb.astype(np.float32) / 255.0 - MEAN) / STD).transpose(2, 0, 1).copy())[None].to(self.device)
        d = torch.from_numpy(dct_q)[None].to(self.device); q = torch.from_numpy(qtb)[None].to(self.device)
        with torch.autocast(device_type=self.device.type, enabled=(self.device.type == 'cuda')):
            logits = ffdn_logits_tiled(self.model.net, x, d, q, tile=self.cfg['tile'], overlap=self.cfg['overlap'], max_side=self.cfg['max_side'])
        return torch.softmax(logits.float() / self.T, 1)[0, 1].cpu().numpy()

    # ---- pasos 5-7 ----
    def analizar(self, jpeg_bytes, doc_id=None, sha256_original=None, opciones=None, devolver_mascara=False):
        from core_torch import region_verdict, make_report
        from core_modules import context_for_predictions, apply_late_fusion
        t0 = time.time(); op = dict(opciones or {}); modo = op.get('modo_contexto', self.cfg['modo_contexto']); alpha = float(op.get('alpha', self.cfg['alpha']))
        alpha = min(0.7, max(0.3, alpha)); zcut = float(op.get('zcut', self.cfg['zcut']))
        if modo not in ('rescore', 'filter', 'none'): modo = 'rescore'
        base = {'doc_id': doc_id, 'model_version': self.cfg['model_version'], 'final_decision': 'HUMANA'}
        try:
            sha = self._validar(jpeg_bytes, sha256_original)
            rgb, dct_q, qtb, (H, W), jpegio_ok = self._decodificar(jpeg_bytes)
            cap = self._modulo1(rgb[:H, :W], qtb)
            prob = self._ffdn(rgb, dct_q, qtb)[:H, :W]; rgb = rgb[:H, :W]; dct_q = dct_q[:H, :W]
            pred, regs0, dsc0 = region_verdict(prob, self.thr, min_area=self.cfg['min_area'])
            ctx_max = None
            if modo == 'none' or not regs0:
                final, regions, doc_score = pred, regs0, dsc0
            else:
                lab, regs, _ = context_for_predictions(rgb, dct_q, pred, min_area=self.cfg['min_area'], k_context=self.cfg['k_context'])
                final, regions, _ = apply_late_fusion(prob, pred, lab, regs, mode=modo, alpha=alpha, zcut=zcut)
                ctx_max = max([r['ctx'] for r in regs], default=0.0)
                # doc_score SIN mezclar con el contexto: el contexto reordena regiones, no decide el documento
                # (con la ASC-Former oficial, mezclarlo bajaba el recobrado documental a FPR 5 % de 0,355 a 0,228)
                doc_score = max([r['ffdn'] for r in regions], default=0.0) if modo == 'rescore' else (max([r['score'] for r in regions], default=0.0))
            thr_doc = self.thr_doc_deg if cap['captura_degradada'] else self.thr_doc
            rep = make_report({'sha256': sha, 'record': [100]}, cap, prob, self.thr, self.T, self.cfg['model_version'], regions[:self.cfg['max_regiones']], doc_score)
            rep.update(base); rep['sha256_original'] = sha
            rep['decision'] = 'REVISAR' if doc_score >= thr_doc else 'SIN_EVIDENCIA'
            rep['calibration']['doc_threshold_fpr5'] = self.thr_doc; rep['calibration']['doc_threshold_aplicado'] = thr_doc
            rep['context_module'] = {'fusion': 'late', 'mode': modo, 'alpha': alpha if modo == 'rescore' else None, 'zcut': zcut if modo == 'filter' else None, 'max_region_ctx': ctx_max}
            rep['dct_aproximada'] = not jpegio_ok; rep['tiempo_ms'] = int((time.time() - t0) * 1000)
            if devolver_mascara: rep['_mascara'] = (final * 255).astype(np.uint8)
            return rep
        except ErrorCapa4 as e:
            return {**base, 'decision': 'ERROR', 'error': {'codigo': e.codigo, 'mensaje': str(e)}, 'tiempo_ms': int((time.time() - t0) * 1000)}
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            return {**base, 'decision': 'ERROR', 'error': {'codigo': 'ERROR_MODELO', 'mensaje': 'sin memoria en GPU; reduzca max_side o use CPU'}, 'tiempo_ms': int((time.time() - t0) * 1000)}


_instancia = None
def analizar_documento(jpeg_bytes, doc_id=None, sha256_original=None, opciones=None, **kw):
    """Función de conveniencia con una instancia global (carga perezosa del modelo)."""
    global _instancia
    if _instancia is None: _instancia = Capa4(**kw)
    return _instancia.analizar(jpeg_bytes, doc_id, sha256_original, opciones)
