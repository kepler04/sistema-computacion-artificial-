
# ============================================================
# core_data.py — Acceso a DocTamper (LMDB) y protocolo de "cambios de captura"
# Convenciones tomadas del repositorio oficial (dataloader.py / vizlmdb.py):
#   claves  : 'num-samples', 'image-%09d' (bytes JPEG), 'label-%09d' (bytes PNG)
#   máscara : 0 = intacto, !=0 = alterado  -> se binariza a {0,1}
#   DCT     : jpegio.read(...).coef_arrays[0]  -> np.clip(np.abs(dct), 0, 20)
#   qtb     : qt_table.pk[q] (8x8, q en 75..100)
#   pks/    : cadena de recompresiones fijada por los autores (comparación justa)
# ============================================================
import io, os, pickle, tempfile, hashlib
import numpy as np
import cv2
try:
    import lmdb                      # solo para DocTamper (LMDB); la Capa 4 operativa no lo usa
except ImportError:
    lmdb = None
from PIL import Image

try:
    import jpegio
    HAS_JPEGIO = True
except Exception:
    HAS_JPEGIO = False


# ---------- utilidades JPEG ----------
def jpeg_bytes(img_rgb_or_gray, quality):
    """Codifica una imagen numpy a bytes JPEG con OpenCV (tabla estándar IJG)."""
    ok, buf = cv2.imencode('.jpg', img_rgb_or_gray, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
    assert ok
    return buf.tobytes()


def decode_jpeg(b, gray=False):
    arr = np.frombuffer(b, np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE if gray else cv2.IMREAD_COLOR)


def std_luma_qtable(quality):
    """Tabla de cuantización de luminancia estándar (IJG) escalada a `quality`.
    Reproduce lo que hace OpenCV/libjpeg; se usa como fallback si no está jpegio."""
    base = np.array([
        [16, 11, 10, 16, 24, 40, 51, 61], [12, 12, 14, 19, 26, 58, 60, 55],
        [14, 13, 16, 24, 40, 57, 69, 56], [14, 17, 22, 29, 51, 87, 80, 62],
        [18, 22, 37, 56, 68, 109, 103, 77], [24, 35, 55, 64, 81, 104, 113, 92],
        [49, 64, 78, 87, 103, 121, 120, 101], [72, 92, 95, 98, 112, 100, 103, 99]], np.float64)
    q = int(quality)
    s = 5000 / q if q < 50 else 200 - 2 * q
    t = np.floor((base * s + 50) / 100)
    return np.clip(t, 1, 255).astype(np.int64)


def dct_coefs_from_jpeg_bytes(b):
    """Devuelve (coef_arrays[0] del canal Y, tabla de cuantización Y) leídos del archivo.
    Con jpegio se leen los coeficientes REALES del flujo JPEG (como en el repo oficial).
    Sin jpegio: se re-calculan por bloques 8x8 a partir de los píxeles decodificados;
    es una aproximación válida porque la última compresión la hicimos nosotros."""
    if HAS_JPEGIO:
        with tempfile.NamedTemporaryFile(suffix='.jpg', delete=False) as tmp:
            tmp.write(b); name = tmp.name
        try:
            jpg = jpegio.read(name)
            coef = jpg.coef_arrays[0].copy()
            qt = np.array(jpg.quant_tables[0]).copy()
        finally:
            os.remove(name)
        return coef, qt
    # ---- fallback ----
    gray = decode_jpeg(b, gray=True).astype(np.float32) - 128.0
    H, W = gray.shape
    H8, W8 = (H // 8) * 8, (W // 8) * 8
    g = gray[:H8, :W8]
    blocks = g.reshape(H8 // 8, 8, W8 // 8, 8).transpose(0, 2, 1, 3)  # (nb_y, nb_x, 8, 8)
    out = np.zeros_like(blocks)
    for i in range(blocks.shape[0]):
        for j in range(blocks.shape[1]):
            out[i, j] = cv2.dct(blocks[i, j])
    qt = _estimate_qtable_fallback(b)
    coef = np.round(out / qt[None, None]).transpose(0, 2, 1, 3).reshape(H8, W8)
    return coef.astype(np.int64), qt


def _estimate_qtable_fallback(b):
    """Lee la tabla DQT de luminancia directamente de los marcadores JPEG (sin jpegio)."""
    i = 2
    n = len(b)
    while i < n - 4:
        if b[i] != 0xFF:
            i += 1; continue
        marker = b[i + 1]
        if marker == 0xDB:  # DQT
            L = (b[i + 2] << 8) | b[i + 3]
            p = i + 4
            end = i + 2 + L
            while p < end:
                pq = b[p] >> 4; tq = b[p] & 0x0F; p += 1
                vals = []
                for _ in range(64):
                    if pq == 0:
                        vals.append(b[p]); p += 1
                    else:
                        vals.append((b[p] << 8) | b[p + 1]); p += 2
                if tq == 0:
                    return _unzigzag(np.array(vals, np.int64))
            i = end
        elif marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
        else:
            L = (b[i + 2] << 8) | b[i + 3]
            i += 2 + L
    return std_luma_qtable(90)


_ZZ = np.array([0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48,
                41, 34, 27, 20, 13, 6, 7, 14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23,
                30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63])


def _unzigzag(v):
    t = np.zeros(64, np.int64); t[_ZZ] = v
    return t.reshape(8, 8)


# ---------- protocolo de cambios de captura ----------
def apply_capture_chain(img_bgr, record, extra=None, rng=None):
    """Aplica la cadena de recompresiones del protocolo oficial (record = [q2, q1, q] o [q1, q] o [q])
    y, opcionalmente, degradaciones adicionales ("cambios de captura" del proyecto):
      extra = {'blur': sigma, 'noise': std, 'resize': factor, 'gamma': g}
    Devuelve bytes JPEG finales (lo que recibiría la capa 2) y el factor q final."""
    img = img_bgr
    if extra:
        if extra.get('resize') and extra['resize'] != 1.0:
            f = extra['resize']
            img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)
            img = cv2.resize(img, (img_bgr.shape[1], img_bgr.shape[0]), interpolation=cv2.INTER_CUBIC)
        if extra.get('gamma') and extra['gamma'] != 1.0:
            lut = ((np.arange(256) / 255.0) ** extra['gamma'] * 255).astype(np.uint8)
            img = cv2.LUT(img, lut)
        if extra.get('blur'):
            img = cv2.GaussianBlur(img, (0, 0), extra['blur'])
        if extra.get('noise'):
            rng = rng or np.random.default_rng(0)
            img = np.clip(img.astype(np.float32) + rng.normal(0, extra['noise'], img.shape), 0, 255).astype(np.uint8)
    b = None
    for q in [int(x) for x in record]:
        b = jpeg_bytes(img, q)
        img = decode_jpeg(b)
    return b, int(record[-1])


# ---------- acceso LMDB ----------
import sys as _sys
# El registro vive fuera del módulo para sobrevivir a importlib.reload(): si se recargara core_data,
# un diccionario local se vaciaría pero los entornos LMDB seguirían abiertos y la reapertura fallaría.
_ENVS = _sys.modules.setdefault('_lmdb_env_registry', type('R', (), {})()).__dict__.setdefault('envs', {})


def _open_env(root, max_readers=32):
    """LMDB no permite abrir el mismo entorno dos veces en un proceso: se cachea por ruta y se reutiliza.
    Los workers del DataLoader (fork) heredan el entorno ya abierto y lo reutilizan tal cual, que es lo que hace
    el dataloader oficial de DocTamper (abre en __init__, lee en los workers; lock=False lo permite en solo lectura)."""
    key = os.path.abspath(root)
    if key not in _ENVS:
        _ENVS[key] = lmdb.open(root, readonly=True, lock=False, readahead=False, meminit=False, max_readers=max_readers)
    return _ENVS[key]

class DocTamperLMDB:
    """Lectura de un subconjunto (DocTamperV1-TrainingSet / TestingSet / FCD / SCD)."""

    def __init__(self, root, repo_dir='DocTamper', minq=75, max_readers=32):
        self.root = root
        self.name = os.path.basename(root.rstrip('/'))
        self.env = _open_env(root, max_readers)
        with self.env.begin(write=False) as txn:
            self.n = int(txn.get(b'num-samples'))
        self.qtables = None
        self.records = None
        qt = os.path.join(repo_dir, 'qt_table.pk')
        if os.path.exists(qt):
            with open(qt, 'rb') as f:
                self.qtables = {int(k): np.array(v, np.int64) for k, v in pickle.load(f).items()}
        pk = os.path.join(repo_dir, 'pks', f'{self.name}_{minq}.pk')
        if os.path.exists(pk):
            with open(pk, 'rb') as f:
                self.records = pickle.load(f)   # dict idx -> array de factores
        self.minq = minq

    def __len__(self):
        return self.n

    def raw(self, i):
        """bytes JPEG originales + máscara binaria {0,1} (uint8)."""
        with self.env.begin(write=False) as txn:
            ib = txn.get(('image-%09d' % i).encode())
            lb = txn.get(('label-%09d' % i).encode())
        mask = (cv2.imdecode(np.frombuffer(lb, np.uint8), 0) != 0).astype(np.uint8)
        return ib, mask

    def record_for(self, i, rng=None):
        """Factor(es) de compresión para el índice i: el oficial si existe el .pk; si no, aleatorio en [minq,100]."""
        if self.records is not None and i in self.records:
            return [int(x) for x in np.atleast_1d(self.records[i])]
        rng = rng or np.random.default_rng(i)
        k = int(rng.integers(1, 4))
        return [int(x) for x in rng.integers(self.minq, 101, size=k)]

    def qtable(self, q):
        if self.qtables is not None and int(q) in self.qtables:
            return self.qtables[int(q)]
        return std_luma_qtable(q)

    def sample(self, i, degrade=True, extra=None, rng=None):
        """Devuelve un diccionario listo para los módulos de la capa 4."""
        ib, mask = self.raw(i)
        img = decode_jpeg(ib)
        record = self.record_for(i, rng) if degrade else [100]
        b, q = apply_capture_chain(img, record, extra=extra, rng=rng)
        dct, qt_file = dct_coefs_from_jpeg_bytes(b)
        rgb = cv2.cvtColor(decode_jpeg(b), cv2.COLOR_BGR2RGB)
        H, W = mask.shape
        dct_full = np.zeros((H, W), np.int64); h8, w8 = dct.shape
        dct_full[:min(H, h8), :min(W, w8)] = dct[:min(H, h8), :min(W, w8)]
        return {
            'index': i, 'sha256': hashlib.sha256(ib).hexdigest(),
            'rgb': rgb, 'mask': mask, 'jpeg_bytes': b,
            'dct': np.clip(np.abs(dct_full), 0, 20).astype(np.int64),
            'qtb': self.qtable(q), 'q': q, 'record': record,
        }
