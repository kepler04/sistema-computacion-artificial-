"""Boletas falsificadas (de tiendas INVENTADAS) para probar el sistema subiéndolas a mano.

    python -m app.boletas_fraude                       # genera el lote, lo mide con la Capa 4 y deja las elegidas
    python -m app.boletas_fraude --por-caso 3 --semilla 7 --url http://127.0.0.1:8000

Imita cómo falsifica una persona de verdad. Parte de la foto de una boleta auténtica, cambia un dato con un editor
de imágenes y vuelve a guardar. El flujo de guardado decide qué huellas quedan:
  editor     foto JPEG 90-95 -> se edita -> se guarda a 85-90 (doble compresión suave)
  whatsapp   la foto llegó por WhatsApp (JPEG 70-75) -> se edita -> se guarda a 95 (de baja a alta calidad)
  captura    foto JPEG 80 -> se edita -> se guarda a 95

Cada boleta se mide con la Capa 4 por HTTP; no pasa por la base de datos. El resultado medido va en RESPUESTAS.txt,
así se sabe de antemano qué debería salir al subirla. Las boletas quedan en el registro del emisor simulado
(demo/registro_emisor.json), para que la consulta al emisor también funcione con ellas. Ninguna es de una tienda real.
"""
import argparse
import base64
import io
import json
import random
import shutil
import sys
from collections import defaultdict
from pathlib import Path

import httpx
from PIL import Image, ImageDraw

from .config import config
from .demo_tickets import DEMO, MOTIVOS, Boleta, _jpeg, alterar

TIPOS = ['total', 'precio', 'fecha', 'cantidad', 'linea_agregada', 'copia_digito', 'empalme']
FLUJOS = {'editor': ((90, 92, 95), (85, 88, 90)), 'whatsapp': ((70, 72, 75), (95,)), 'captura': ((80,), (95,))}
NOMBRE_TIPO = {'total': 'cambiaron el TOTAL', 'precio': 'cambiaron el precio de un producto', 'fecha': 'cambiaron la FECHA',
               'cantidad': 'cambiaron la cantidad de un producto', 'linea_agregada': 'agregaron un producto y subieron el total',
               'copia_digito': 'copiaron un dígito de otro importe sobre el total', 'empalme': 'pegaron un total recortado de otra boleta',
               'autentica': 'AUTÉNTICA, sin tocar'}
NOMBRE_FLUJO = {'editor': 'foto JPEG 90-95, editada y guardada a 85-90',
                'whatsapp': 'foto recibida por WhatsApp (JPEG 70-75), editada y guardada a 95',
                'captura': 'foto JPEG 80, editada y guardada a 95'}


def falsificar(rng: random.Random, tipo: str, flujo: str) -> dict:
    b = Boleta(rng)
    foto = b.foto()
    q1, q2 = rng.choice(FLUJOS[flujo][0]), rng.choice(FLUJOS[flujo][1])
    datos = _jpeg(foto, q1)
    cajas, info = [], {}
    if tipo != 'autentica':
        img = Image.open(io.BytesIO(datos)).convert('RGB')
        cajas, info = alterar(img, b, tipo, rng)
        datos = _jpeg(img, q2)
    mascara = Image.new('L', foto.size, 0)
    for cj in cajas:
        ImageDraw.Draw(mascara).rectangle(cj, fill=255)
    return {'datos': datos, 'mascara': mascara, 'tipo': tipo, 'flujo': flujo, 'q': (q1, None if tipo == 'autentica' else q2),
            'info': info, 'motivo': MOTIVOS.get(tipo, '').format(**info) if MOTIVOS.get(tipo) else '',
            'emitida': {'ruc': b.ruc, 'tienda': b.tienda, 'serie': b.serie, 'fecha': b.fecha, 'total': b.total},
            'tienda': b.tienda, 'serie': b.serie}


def medir(c: httpx.Client, url: str, b: dict) -> dict:
    r = c.post(f'{url}/analizar', json={'doc_id': 'prueba', 'image_jpeg_b64': base64.b64encode(b['datos']).decode(),
                                        'devolver_mascara': False}).json()
    m = b['mascara']
    zona = None
    if r.get('regions') and m.getbbox():
        x, y, w, h = max(r['regions'], key=lambda g: g.get('ffdn', g['score']))['bbox']
        zona = m.crop((x, y, x + w, y + h)).getbbox() is not None
    return {'decision': r.get('decision'), 'doc_score': r.get('doc_score') or 0.0, 'zona': zona, 'umbral': (r.get('calibration') or {}).get('doc_threshold_aplicado')}


def registrar_emisor(b: dict, ruta: Path):
    e = b['emitida']
    reg = json.loads(ruta.read_text(encoding='utf-8')) if ruta.exists() else {}
    reg.setdefault(e['ruc'], {'nombre': e['tienda'], 'comprobantes': {}})['comprobantes'][e['serie']] = {'fecha': e['fecha'], 'total': e['total']}
    ruta.write_text(json.dumps(reg, indent=1, ensure_ascii=False), encoding='utf-8')


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--url', default=config.capa4_url)
    ap.add_argument('--por-caso', type=int, default=3, help='boletas por cada tipo y flujo')
    ap.add_argument('--semilla', type=int, default=2026)
    ap.add_argument('--destino', default=str(DEMO.parent / 'docs_de_prueba' / 'boletas_fraude'))
    ap.add_argument('--elegidas', type=int, default=14, help='falsificadas que se dejan para subir (más 3 auténticas)')
    a = ap.parse_args()
    url, rng, destino = a.url.rstrip('/'), random.Random(a.semilla), Path(a.destino)

    lote = []
    with httpx.Client(timeout=120) as c:
        version = c.get(f'{url}/version').json().get('model_version', '?')
        if str(version).startswith('SIMULADA'):
            raise SystemExit('La Capa 4 en esa URL es la SIMULADA: estas mediciones no dirían nada del modelo.')
        casos = [(t, f) for t in TIPOS for f in FLUJOS for _ in range(a.por_caso)] + [('autentica', f) for f in FLUJOS for _ in range(2)]
        for i, (tipo, flujo) in enumerate(casos, 1):
            b = falsificar(rng, tipo, flujo)
            b['medida'] = medir(c, url, b)
            lote.append(b)
            m = b['medida']
            print(f"{i:3}/{len(casos)} {tipo:15} {flujo:9} q{b['q'][0]}->{b['q'][1]}  {m['decision']:13} {m['doc_score']:.3f}"
                  f"{'' if m['zona'] is None else '  zona ' + ('acierta' if m['zona'] else 'falla')}", flush=True)

    # resumen: qué flujo y qué tipo detecta el modelo
    print(f'\nCapa 4: {version}\n\nDetectadas (van a REVISAR) por flujo y tipo:')
    tabla = defaultdict(lambda: [0, 0])
    for b in lote:
        k = tabla[(b['flujo'], b['tipo'])]; k[0] += b['medida']['decision'] == 'REVISAR'; k[1] += 1
    print(f"{'':16}" + ''.join(f'{f:>11}' for f in FLUJOS))
    for t in TIPOS + ['autentica']:
        print(f'{t:16}' + ''.join(f"{tabla[(f, t)][0]:>8}/{tabla[(f, t)][1]:<2}" for f in FLUJOS))

    # elegir: las falsificadas detectadas con la zona correcta primero (una por tipo si se puede), luego algunas que el
    # modelo NO detecta (para mostrar el límite), y 3 auténticas
    alteradas = [b for b in lote if b['tipo'] != 'autentica']
    buenas = sorted([b for b in alteradas if b['medida']['decision'] == 'REVISAR' and b['medida']['zona']], key=lambda b: -b['medida']['doc_score'])
    elegidas, vistos = [], set()
    for b in buenas:
        if b['tipo'] not in vistos:
            elegidas.append(b); vistos.add(b['tipo'])
    elegidas += [b for b in buenas if b not in elegidas][:max(0, a.elegidas - 3 - len(elegidas))]
    no_vistas = [b for b in alteradas if b['medida']['decision'] != 'REVISAR']
    elegidas += rng.sample(no_vistas, min(3, len(no_vistas)))
    elegidas += [b for b in lote if b['tipo'] == 'autentica'][:3]
    rng.shuffle(elegidas)

    if destino.exists():
        shutil.rmtree(destino)
    (destino / 'respuestas_mascaras').mkdir(parents=True)
    registro = Path(config.emisor_registro)
    detect = sum(b['medida']['decision'] == 'REVISAR' for b in alteradas)
    lineas = ['BOLETAS FALSIFICADAS PARA PROBAR «SUBIR COMPROBANTE»', '',
              'Son de tiendas INVENTADAS, hechas solo para probar el sistema. Los nombres no dicen la respuesta.',
              f'Se generaron {len(lote)} y se midieron con la Capa 4 REAL ({version}).',
              f'Detectó {detect} de {len(alteradas)} falsificadas; de las auténticas marcó {sum(b["medida"]["decision"] == "REVISAR" for b in lote if b["tipo"] == "autentica")} de {len(lote) - len(alteradas)}.',
              'Aquí quedan las detectadas con la zona correcta (una por tipo de fraude cuando se pudo), 3 que el modelo NO',
              'detecta, para mostrar su límite, y 3 auténticas. Las máscaras con la zona falsificada están en respuestas_mascaras/.',
              'Están registradas en el emisor SIMULADO: al subirlas, la consulta al emisor compara con los datos verdaderos.', '']
    for i, b in enumerate(elegidas, 1):
        nombre = f'boleta_{i:02d}.jpg'
        (destino / nombre).write_bytes(b['datos'])
        if b['tipo'] != 'autentica':
            b['mascara'].save(destino / 'respuestas_mascaras' / f'boleta_{i:02d}.png')
        registrar_emisor(b, registro)
        m, e = b['medida'], b['emitida']
        res = ('REVISAR' if m['decision'] == 'REVISAR' else 'SIN EVIDENCIA') + f" ({m['doc_score']:.2f})".replace('.', ',')
        if m['zona'] is not None:
            res += ', zona principal ' + ('sobre lo falsificado' if m['zona'] else 'en otro lugar')
        lineas += [f'{nombre}  {b["tienda"]} · {b["serie"]}',
                   f'   Qué es:    {NOMBRE_TIPO[b["tipo"]]}' + (f' ({b["motivo"]})' if b['motivo'] else ''),
                   f'   Datos verdaderos: fecha {e["fecha"]}, total S/ {e["total"]:.2f}',
                   f'   Cómo se hizo: {NOMBRE_FLUJO[b["flujo"]]}' if b['tipo'] != 'autentica' else f'   Foto: JPEG {b["q"][0]}',
                   f'   Capa 4 real: {res}', '']
    (destino / 'RESPUESTAS.txt').write_text('\n'.join(lineas), encoding='utf-8')
    print(f'\n{len(elegidas)} boletas en {destino}')


if __name__ == '__main__':
    main()
