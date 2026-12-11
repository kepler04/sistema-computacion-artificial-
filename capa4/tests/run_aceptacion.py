"""Prueba de aceptación sobre comprobantes (CP-RTM o CP-20): conteos por documento.
  python tests/run_aceptacion.py <carpeta_imagenes> <carpeta_mascaras_o_vacia> [registro.csv]
Imágenes <id>.jpg; auténtico si el nombre empieza por good_ (RTM) o la columna 'estado' del registro dice aut; máscara <id>.png opcional."""
import sys, os, glob, csv, hashlib, numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from capa4 import Capa4
imgs, msks = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else '')
reg = {}
if len(sys.argv) > 3:
    for r in csv.DictReader(open(sys.argv[3])): reg[r['id']] = r
c4 = Capa4(); filas = []
for jpg in sorted(glob.glob(os.path.join(imgs, '*.jpg'))):
    stem = os.path.splitext(os.path.basename(jpg))[0]
    aut = reg[stem]['estado'] == 'aut' if stem in reg else stem.startswith('good')
    b = open(jpg, 'rb').read(); rep = c4.analizar(b, doc_id=stem, devolver_mascara=False)
    top_ok = None
    m = os.path.join(msks, stem + '.png') if msks else ''
    if not aut and rep.get('regions') and os.path.exists(m):
        gt = cv2.imread(m, 0) > 0; x, y, w, h = rep['regions'][0]['bbox']; top_ok = bool(gt[y:y + h, x:x + w].any())
    deg = rep.get('capture', {}).get('captura_degradada', False)
    filas.append((stem, aut, rep.get('doc_score', 0), rep['decision'], top_ok, deg)); print(stem, 'AUT' if aut else 'ALT', rep['decision'], round(rep.get('doc_score', 0), 3), 'principal acierta' if top_ok else '', 'degradada' if deg else '')
alt = [f for f in filas if not f[1]]; aut = [f for f in filas if f[1]]
print(f"\nalterados {len(alt)}: a revisión {sum(f[3]=='REVISAR' for f in alt)}, región principal acierta {sum(bool(f[4]) for f in alt)} (de {sum(f[4] is not None for f in alt)} con máscara)")
print(f"auténticos {len(aut)}: a revisión {sum(f[3]=='REVISAR' for f in aut)}")
print(f"módulo 1 marcó captura_degradada en {sum(f[5] for f in filas)} de {len(filas)} documentos")
print('conteos a otros umbrales documentales (doc_score de la red):')
for t in (0.8, 0.85, 0.9, 0.95):
    print(f"  umbral {t}: alterados a revisión {sum(f[2] >= t for f in alt)}/{len(alt)} · auténticos a revisión {sum(f[2] >= t for f in aut)}/{len(aut)}")
