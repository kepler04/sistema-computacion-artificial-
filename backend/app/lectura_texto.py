"""Lectura del texto de la boleta (OCR) y comprobación de sus cuentas. Ayuda al revisor; no cambia el veredicto.

1. leer(): RapidOCR (modelos ONNX, en CPU, ~3 s por boleta) devuelve cada línea de texto con su caja en píxeles del
   mismo JPEG que analizó la Capa 4, así que se puede cruzar con las regiones sospechosas.
2. campos(): reconoce lo que importa en una boleta peruana: RUC, serie y número, fecha, productos (cantidad,
   descripción, importe), op. gravada, IGV y total, cada uno con su caja.
3. cuentas(): comprueba lo que se puede comprobar con aritmética: que los importes sumen el total, que op. gravada
   + IGV = total y que el IGV sea el 18 % de la op. gravada. Una boleta con el total, un precio o una línea cambiados
   deja de cuadrar aunque el detector no vea nada. Cambiar una cantidad o la fecha no altera las sumas.
4. campos_en(): qué dato hay bajo una región sospechosa («el TOTAL», «el importe de BROCHA 3PULG»…).

El OCR también se equivoca (un 0 por una O, un punto perdido): el revisor debe confirmar los números en la imagen.
"""
import re
import threading

from .config import config

MOTOR = 'RapidOCR (onnxruntime, CPU)'
TOLERANCIA = 0.05          # soles: redondeos de la caja registradora
IGV = 0.18

_motor = None
_cerrojo = threading.Lock()


def disponible() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


def _ocr():
    global _motor
    with _cerrojo:
        if _motor is None:
            from rapidocr_onnxruntime import RapidOCR
            # pocos hilos: más rápido y estable que dejar que compitan todos los núcleos (medido: 3 s frente a 6-20 s)
            _motor = RapidOCR(intra_op_num_threads=config.ocr_hilos, inter_op_num_threads=1)
    return _motor


def leer(datos: bytes) -> list[dict]:
    """Líneas de texto: [{texto, caja [x, y, w, h], conf}]."""
    resultado, _ = _ocr()(datos, use_cls=False)      # el preproceso ya enderezó la imagen
    lineas = []
    for caja, texto, conf in resultado or []:
        xs, ys = [p[0] for p in caja], [p[1] for p in caja]
        x0, y0 = int(min(xs)), int(min(ys))
        lineas.append({'texto': str(texto).strip(), 'caja': [x0, y0, int(max(xs)) - x0, int(max(ys)) - y0],
                       'conf': round(float(conf), 3)})
    return lineas


# ---------------------------------------------------------------- campos de la boleta
def _monto(texto: str) -> float | None:
    m = re.fullmatch(r'(?:S/\.?)?(\d{1,6})[.,](\d{2})', texto.replace(' ', ''))
    return float(f'{m[1]}.{m[2]}') if m else None


def _union(cajas):
    x0 = min(c[0] for c in cajas); y0 = min(c[1] for c in cajas)
    x1 = max(c[0] + c[2] for c in cajas); y1 = max(c[1] + c[3] for c in cajas)
    return [x0, y0, x1 - x0, y1 - y0]


def filas(lineas: list[dict]) -> list[list[dict]]:
    """Agrupa las líneas del OCR en filas de la boleta (mismo renglón), de izquierda a derecha."""
    grupos = []
    for ln in sorted(lineas, key=lambda l: l['caja'][1] + l['caja'][3] / 2):
        cy, h = ln['caja'][1] + ln['caja'][3] / 2, ln['caja'][3]
        for g in grupos:
            if abs(g['cy'] - cy) < 0.6 * min(g['h'], h):
                g['lineas'].append(ln)
                break
        else:
            grupos.append({'cy': cy, 'h': h, 'lineas': [ln]})
    return [sorted(g['lineas'], key=lambda l: l['caja'][0]) for g in grupos]


def campos(lineas: list[dict]) -> dict:
    """Campos de una boleta peruana. Cada uno: {valor, caja}. Faltan los que no se pudieron leer."""
    c: dict = {}
    for ln in lineas:
        t = ln['texto'].replace(' ', '').upper()
        if 'ruc' not in c and (m := re.search(r'RUC:?(\d{11})', t)):
            c['ruc'] = {'valor': m[1], 'caja': ln['caja']}
        if 'serie' not in c and (m := re.search(r'\b([BFE][A-Z0-9]{3})-(\d{1,8})\b', t)):
            c['serie'] = {'valor': f'{m[1]}-{m[2].zfill(8)}', 'caja': ln['caja']}
        if 'fecha' not in c and (m := re.search(r'(\d{2})/(\d{2})/(\d{4})', t)):
            c['fecha'] = {'valor': f'{m[1]}/{m[2]}/{m[3]}', 'caja': ln['caja']}

    fs = filas(lineas)
    textos = [' '.join(l['texto'] for l in f).upper() for f in fs]
    cabecera = next((i for i, t in enumerate(textos) if 'DESCRIPCION' in t.replace('Ó', 'O') or 'IMPORTE' in t), None)
    fin = None
    for i, (f, t) in enumerate(zip(fs, textos)):
        monto = _monto(f[-1]['texto'])
        clave = 'gravada' if 'GRAVADA' in t else 'igv' if 'IGV' in t else \
                'total' if re.search(r'(?<!SUB)TOTAL', t.replace(' ', '')) else None
        if clave and monto is not None and clave not in c:
            c[clave] = {'valor': monto, 'caja': f[-1]['caja']}
            fin = i if fin is None else min(fin, i)
    if cabecera is not None:
        items = []
        for f in fs[cabecera + 1:fin if fin is not None else len(fs)]:
            importe = _monto(f[-1]['texto'])
            if importe is None or len(f) < 2:
                continue
            item = {'importe': importe, 'caja_importe': f[-1]['caja'], 'caja': _union([l['caja'] for l in f])}
            resto = f[:-1]
            if re.fullmatch(r'\d{1,3}', resto[0]['texto']):
                item['cantidad'] = int(resto[0]['texto'])
                item['caja_cantidad'] = resto[0]['caja']
                resto = resto[1:]
            item['descripcion'] = ' '.join(l['texto'] for l in resto) or '(sin descripción)'
            items.append(item)
        if items:
            c['items'] = items
    return c


def cuentas(c: dict) -> list[dict]:
    """Reglas aritméticas de la boleta: [{regla, ok, texto}]. Solo las que se pudieron leer."""
    reglas = []
    total, grav, igv, items = (c.get(k, {}).get('valor') if k != 'items' else c.get('items')
                               for k in ('total', 'gravada', 'igv', 'items'))
    if items and total is not None:
        suma = round(sum(i['importe'] for i in items), 2)
        reglas.append({'regla': 'suma_items', 'ok': abs(suma - total) <= TOLERANCIA,
                       'texto': f'Los {len(items)} productos suman S/ {suma:.2f} y el total dice S/ {total:.2f}.'})
    if grav is not None and igv is not None and total is not None:
        s = round(grav + igv, 2)
        reglas.append({'regla': 'gravada_mas_igv', 'ok': abs(s - total) <= TOLERANCIA,
                       'texto': f'Op. gravada S/ {grav:.2f} + IGV S/ {igv:.2f} = S/ {s:.2f}, y el total dice S/ {total:.2f}.'})
    if grav is not None and igv is not None:
        esperado = round(grav * IGV, 2)
        reglas.append({'regla': 'igv_18', 'ok': abs(esperado - igv) <= max(TOLERANCIA, 0.01 * igv),
                       'texto': f'El IGV debería ser el 18 % de la op. gravada (S/ {esperado:.2f}) y dice S/ {igv:.2f}.'})
    return reglas


# ---------------------------------------------------------------- qué dato hay bajo una región
def _solape(a, b) -> float:
    """Intersección sobre el área menor: 1 si una caja contiene a la otra."""
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    menor = min(a[2] * a[3], b[2] * b[3])
    return ix * iy / menor if menor else 0.0


def campos_en(bbox, c: dict) -> list[str]:
    """Nombres de los datos de la boleta que caen bajo la región, del más importante al menos."""
    nombres = []
    for clave, nombre in (('total', 'el TOTAL'), ('igv', 'el IGV'), ('gravada', 'la op. gravada'),
                          ('fecha', 'la FECHA'), ('serie', 'la serie y número'), ('ruc', 'el RUC')):
        if clave in c and _solape(bbox, c[clave]['caja']) >= 0.3:
            v = c[clave]['valor']
            nombres.append(f'{nombre} ({v:.2f})' if isinstance(v, float) else f'{nombre} ({v})')
    for it in c.get('items', []):
        partes = [n for n, k in (('cantidad', 'caja_cantidad'), ('importe', 'caja_importe')) if k in it and _solape(bbox, it[k]) >= 0.3]
        desc = it['descripcion']
        if _solape(bbox, it['caja']) >= 0.6 and len(partes) == 2:
            nombres.append(f'la línea «{desc}» completa')
        elif 'importe' in partes:
            nombres.append(f'el importe de {desc} ({it["importe"]:.2f})')
        elif 'cantidad' in partes:
            nombres.append(f'la cantidad de {desc} ({it["cantidad"]})')
        elif _solape(bbox, it['caja']) >= 0.3:
            nombres.append(f'la descripción «{desc}»')
    return nombres
