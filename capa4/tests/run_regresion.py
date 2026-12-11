"""Prueba de regresión y de contrato.
  python tests/run_regresion.py tests/regresion            # compara con los JSON de referencia (los crea si no existen)
Carpeta: <id>.jpg por documento; <id>.esperado.json con el JSON de referencia producido por el cuaderno o por una corrida aprobada."""
import sys, os, json, glob, hashlib
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from capa4 import Capa4

def iou_bbox(a, b):
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx)); iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy; return inter / (aw * ah + bw * bh - inter + 1e-9)

carpeta = sys.argv[1] if len(sys.argv) > 1 else 'tests/regresion'
c4 = Capa4(); fallos = 0; n = 0
for jpg in sorted(glob.glob(os.path.join(carpeta, '*.jpg'))):
    n += 1; stem = os.path.splitext(os.path.basename(jpg))[0]; esp = os.path.join(carpeta, stem + '.esperado.json')
    b = open(jpg, 'rb').read(); rep = c4.analizar(b, doc_id=stem, sha256_original=hashlib.sha256(b).hexdigest())
    if rep['decision'] == 'ERROR': print('ERROR', stem, rep['error']); fallos += 1; continue
    if not os.path.exists(esp):
        json.dump(rep, open(esp, 'w'), indent=1, ensure_ascii=False); print('referencia creada:', stem, rep['decision'], round(rep['doc_score'], 3)); continue
    ref = json.load(open(esp)); ok = abs(ref['doc_score'] - rep['doc_score']) <= 0.01 and ref['decision'] == rep['decision']
    if ok and ref['regions'] and rep['regions']: ok = iou_bbox(ref['regions'][0]['bbox'], rep['regions'][0]['bbox']) > 0.9
    print('OK ' if ok else 'FALLA', stem, f"doc_score {ref['doc_score']:.3f} -> {rep['doc_score']:.3f}", ref['decision'], '->', rep['decision'], f"{rep['tiempo_ms']} ms")
    fallos += (not ok)
# contrato: entradas inválidas
for nombre, datos, sha in [('no_jpeg', b'\x89PNG....', None), ('sha_malo', open(jpg, 'rb').read(), '0' * 64), ('vacio', b'', None)]:
    rep = c4.analizar(datos, doc_id=nombre, sha256_original=sha)
    ok = rep['decision'] == 'ERROR' and rep['error']['codigo'] == 'ERROR_ENTRADA'; print('OK ' if ok else 'FALLA', 'contrato', nombre); fallos += (not ok)
print(f'\n{n} documentos · {fallos} fallos'); sys.exit(1 if fallos else 0)
