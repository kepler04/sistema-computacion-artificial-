"""Mide cuánto acierta la Capa 4 sobre las boletas de la demo (sistema/demo/), a través de su API HTTP.

    python -m app.medir_capa4                              # contra CAPA4_URL (por defecto http://127.0.0.1:8000)
    python -m app.medir_capa4 --url http://127.0.0.1:8001  # otra instancia
    python -m app.medir_capa4 --carpeta D:/rtm             # imágenes <id>.jpg + mascaras/<id>.png (good_* = auténtica)
    python -m app.medir_capa4 --carpeta ../datasets/prueba --salida ../mediciones/dataset_prueba   # con MANIFIESTO*.csv

Habla con la Capa 4 por el mismo contrato que usa el backend, así que mide la real o la simulada sin tocar su paquete.
Por cada boleta compara lo que devuelve con lo que se sabe que se hizo (demo/verdad.json y la máscara):
  - documento: ¿fue a REVISAR? (alteradas: acierto; auténticas: falsa alarma)
  - región principal: ¿la caja con más puntuación toca la zona alterada?
  - píxeles: IoU y F1 entre la máscara de la Capa 4 y la verdadera
Resume por tipo de alteración y prueba otros umbrales del documento. Deja el detalle en demo/medicion/.

Con la Capa 4 SIMULADA los números salen perfectos a propósito (lee verdad.json): sirven para probar este script, no
dicen nada del modelo. Para medir de verdad hace falta la Capa 4 real con capa4_rtm_B_ffdn.pth en capa4/modelos/.
"""
import argparse
import base64
import csv
import io
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import httpx
import numpy as np
from PIL import Image

from .capa3_preproceso import preprocesar
from .config import config
from .demo_tickets import DEMO

UMBRALES = (0.80, 0.85, 0.90, 0.95)


def _mascara(ruta: Path, tam) -> np.ndarray | None:
    if not ruta.exists():
        return None
    m = Image.open(ruta).convert('L')
    if m.size != tam:
        m = m.resize(tam, Image.Resampling.NEAREST)
    return np.asarray(m) > 127


def _pixeles(pred: np.ndarray, real: np.ndarray) -> tuple[float | None, float | None]:
    inter, union = (pred & real).sum(), (pred | real).sum()
    if not real.any():
        return None, None
    iou = inter / union if union else 0.0
    p = inter / pred.sum() if pred.sum() else 0.0
    r = inter / real.sum()
    return float(iou), float(2 * p * r / (p + r)) if p + r else 0.0


def casos(carpeta: Path) -> list[dict]:
    """Boletas a medir. Admite tres formas de carpeta:
    - un MANIFIESTO*.csv con columnas imagen, mascara, estado (alterado/autentico), fuente y category (dataset del equipo);
    - boletas/ + mascaras/ + verdad.json (las de la demo, con el tipo de alteración);
    - una carpeta de .jpg con mascaras/<id>.png al lado (good_* = auténtica)."""
    manifiestos = sorted(carpeta.glob('MANIFIESTO*.csv'))
    if manifiestos:
        salida = []
        with open(manifiestos[0], encoding='utf-8-sig', newline='') as f:
            for r in csv.DictReader(f):
                autentica = r['estado'].strip().lower().startswith('autent')
                tipo = 'autentica' if autentica else f"{r.get('fuente', '')}/{r.get('category', '')}".strip('/')
                salida.append({'id': r.get('id') or Path(r['imagen']).stem, 'ruta': carpeta / r['imagen'], 'tipo': tipo,
                               'autentica': autentica, 'afecta_contenido': not autentica,
                               'mascara': carpeta / r['mascara'] if r.get('mascara') else carpeta / '-'})
        return [k for k in salida if k['ruta'].suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp', '.tif', '.tiff', '.bmp')
                and k['ruta'].is_file()]
    verdad = {}
    if (carpeta / 'verdad.json').exists():
        verdad = {e['archivo']: e for e in json.loads((carpeta / 'verdad.json').read_text(encoding='utf-8')).values()}
    dir_img = carpeta / 'boletas' if (carpeta / 'boletas').exists() else carpeta
    salida = []
    for img in sorted(dir_img.glob('*.jpg')):
        e = verdad.get(img.name, {})
        tipo = e.get('tipo') or ('autentica' if img.stem.startswith('good') else 'alterada')
        salida.append({'id': img.stem, 'ruta': img, 'tipo': tipo, 'autentica': tipo == 'autentica',
                       'afecta_contenido': e.get('afecta_contenido', tipo != 'autentica'),
                       'mascara': carpeta / 'mascaras' / f'{img.stem}.png'})
    return salida


def medir(url: str, carpeta: Path, salida: Path) -> dict:
    with httpx.Client(timeout=120) as c:
        version = c.get(f'{url}/version').json()
        filas = []
        for k in casos(carpeta):
            datos = k['ruta'].read_bytes()
            # lo mismo que hace el sistema al recibirla (Capa 3): un JPEG pasa intacto; PNG/WEBP/TIFF/BMP -> JPEG 95
            formato = (Image.open(io.BytesIO(datos)).format or '').lower()
            datos = preprocesar(datos, formato).jpeg
            t = time.perf_counter()
            r = c.post(f'{url}/analizar', json={'doc_id': k['id'], 'image_jpeg_b64': base64.b64encode(datos).decode(),
                                               'devolver_mascara': True}).json()
            seg = time.perf_counter() - t
            tam = Image.open(io.BytesIO(datos)).size
            real = None if k['autentica'] else _mascara(k['mascara'], tam)
            principal = iou = f1 = None
            if real is not None and r.get('regions'):
                x, y, w, h = max(r['regions'], key=lambda g: g['score'])['bbox']
                principal = bool(real[y:y + h, x:x + w].any())
            if real is not None and r.get('mascara_png_b64'):
                pred = np.asarray(Image.open(io.BytesIO(base64.b64decode(r['mascara_png_b64']))).convert('L')) > 127
                if pred.shape == real.shape:
                    iou, f1 = _pixeles(pred, real)
            filas.append({'id': k['id'], 'tipo': k['tipo'], 'autentica': k['autentica'],
                          'afecta_contenido': k['afecta_contenido'], 'decision': r.get('decision'),
                          'doc_score': r.get('doc_score'), 'n_regiones': len(r.get('regions') or []),
                          'principal_acierta': principal, 'iou': iou, 'f1': f1, 'segundos': round(seg, 2),
                          'dct_aproximada': r.get('dct_aproximada'), 'formato': formato})
            print(f"{k['id'][-26:]:26} {k['tipo'][-22:]:22} {r.get('decision', '?'):14} {r.get('doc_score') or 0:.3f}"
                  f"{'' if principal is None else '  principal ' + ('acierta' if principal else 'falla')}"
                  f"{'' if iou is None else f'  IoU {iou:.2f}'}")

    salida.mkdir(parents=True, exist_ok=True)
    with open(salida / 'detalle.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader(); w.writerows(filas)

    por_tipo = defaultdict(list)
    for f in filas:
        por_tipo[f['tipo']].append(f)
    resumen = {'model_version': version.get('model_version'), 'url': url, 'carpeta': str(carpeta), 'n': len(filas),
               'dct_aproximada': sum(bool(f['dct_aproximada']) for f in filas),
               'segundos_medio': round(float(np.mean([f['segundos'] for f in filas])), 2), 'por_tipo': {}, 'umbrales': {}}
    for tipo, fs in sorted(por_tipo.items()):
        con_p = [f for f in fs if f['principal_acierta'] is not None]
        ious = [f['iou'] for f in fs if f['iou'] is not None]
        f1s = [f['f1'] for f in fs if f['f1'] is not None]
        resumen['por_tipo'][tipo] = {
            'n': len(fs), 'a_revision': sum(f['decision'] == 'REVISAR' for f in fs),
            'principal_acierta': sum(bool(f['principal_acierta']) for f in con_p), 'con_mascara': len(con_p),
            'iou_medio': round(float(np.mean(ious)), 3) if ious else None,
            'f1_medio': round(float(np.mean(f1s)), 3) if f1s else None}
    alt = [f for f in filas if not f['autentica']]
    aut = [f for f in filas if f['autentica']]
    for u in UMBRALES:
        resumen['umbrales'][u] = {'alteradas_detectadas': sum((f['doc_score'] or 0) >= u for f in alt), 'alteradas': len(alt),
                                  'autenticas_marcadas': sum((f['doc_score'] or 0) >= u for f in aut), 'autenticas': len(aut)}
    (salida / 'resumen.json').write_text(json.dumps(resumen, indent=1, ensure_ascii=False), encoding='utf-8')
    return resumen


def imprimir(res: dict):
    print(f"\nCapa 4: {res['model_version']}  ({res['url']}), {res['n']} boletas")
    if str(res['model_version']).startswith('SIMULADA'):
        print('AVISO: es la Capa 4 SIMULADA, que lee verdad.json. Estos números no miden ningún modelo.')
    if res.get('dct_aproximada'):
        print(f"AVISO: en {res['dct_aproximada']}/{res['n']} la Capa 4 aproximó los coeficientes DCT (falta jpegio); "
              'el modelo se afinó con los coeficientes reales, así que puede rendir menos que en el informe.')
    print(f"tiempo medio por documento: {res['segundos_medio']} s")
    print(f"\n{'tipo':22} {'n':>3} {'a revisión':>11} {'zona principal':>15} {'IoU':>6} {'F1':>6}")
    for tipo, t in res['por_tipo'].items():
        zona = f"{t['principal_acierta']}/{t['con_mascara']}" if t['con_mascara'] else '—'
        print(f"{tipo[-22:]:22} {t['n']:>3} {t['a_revision']:>7}/{t['n']:<3} {zona:>15} "
              f"{'—' if t['iou_medio'] is None else t['iou_medio']:>6} {'—' if t['f1_medio'] is None else t['f1_medio']:>6}")
    print('\nCon otros umbrales del documento:')
    for u, t in res['umbrales'].items():
        print(f"  {u:.2f}: alteradas detectadas {t['alteradas_detectadas']}/{t['alteradas']} · "
              f"auténticas marcadas (falsas alarmas) {t['autenticas_marcadas']}/{t['autenticas']}")


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--url', default=config.capa4_url)
    ap.add_argument('--carpeta', default=str(DEMO), help='boletas/ + mascaras/ + verdad.json, o una carpeta de .jpg')
    ap.add_argument('--salida', default=str(DEMO / 'medicion'))
    a = ap.parse_args()
    if not casos(Path(a.carpeta)):
        raise SystemExit(f'no hay boletas en {a.carpeta}: genérelas con  python -m app.demo_tickets --sin-enviar')
    imprimir(medir(a.url.rstrip('/'), Path(a.carpeta), Path(a.salida)))
    print(f'\ndetalle en {a.salida}')


if __name__ == '__main__':
    main()
