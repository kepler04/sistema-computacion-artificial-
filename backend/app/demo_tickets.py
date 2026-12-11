"""Simula la llegada de tickets de reclamo (el canal del cliente) y prepara las boletas de la demo.

    python -m app.demo_tickets                     # 12 tickets: alteraciones de contenido, retoques mínimos y auténticas
    python -m app.demo_tickets -n 20 --semilla 3   # más tickets, otra tanda de boletas
    python -m app.demo_tickets --sin-enviar        # solo genera las boletas y sus máscaras en sistema/demo/
    python -m app.demo_tickets --carpeta D:/rtm    # en lugar de sintéticas, fotos reales (jpg/png/pdf) de una carpeta

Cada boleta sintética se guarda en sistema/demo/boletas/ con su máscara en sistema/demo/mascaras/ (blanco = alterado;
las auténticas empiezan por good_, como en RTM, para usarlas con capa4/tests/run_aceptacion.py). sistema/demo/verdad.json
registra, por SHA-256, qué se alteró y dónde: la Capa 4 SIMULADA lo usa para marcar las zonas correctas en la demo.

Tipos de alteración (como las de RTM: tapar y reescribir, copiar-mover, empalme, inserción):
  total, fecha, precio, cantidad   tapar el dato y escribir otro encima (cambia el contenido)
  copia_digito                     un dígito del total reemplazado por otro copiado de la misma boleta (copiar-mover)
  empalme                          el total pegado desde otra boleta, con otra compresión
  linea_agregada                   un producto añadido en el hueco antes del total, y el total subido
  minima                           se borró una mancha del papel: hay retoque, pero el contenido no cambia
  autentica                        sin alterar

Los tickets se envían a POST /api/tickets como lo haría el formulario o el correo del cliente: el revisor no los crea.
Clientes y correos inventados (dominio example.com, reservado para ejemplos: nunca llega a nadie).
"""
import argparse
import glob
import hashlib
import io
import json
import os
import random
import sys
from pathlib import Path

import httpx
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

DEMO = Path(__file__).resolve().parents[2] / 'demo'

CLIENTES = ['María Quispe', 'José Huamán', 'Rosa Flores', 'Luis Mamani', 'Carmen Rojas', 'Jorge Sánchez',
            'Ana Torres', 'Pedro Castillo', 'Lucía Ramírez', 'Miguel Chávez', 'Elena Vargas', 'Raúl Mendoza',
            'Sofía Paredes', 'Diego Salazar', 'Valeria Cárdenas', 'Andrés Poma']
TIENDAS = {
    'MINIMARKET LA ESQUINA': ['ARROZ COSTEÑO 5KG', 'ACEITE PRIMOR 1L', 'LECHE GLORIA X6', 'AZUCAR RUBIA 1KG',
                              'FIDEOS DON VITTORIO', 'DETERGENTE ACE 2KG', 'ATUN FLORIDA X3', 'GASEOSA 3L'],
    'FERRETERIA EL MARTILLO': ['MARTILLO 16OZ', 'CLAVOS 2PULG 1KG', 'CINTA AISLANTE', 'BROCHA 3PULG',
                               'PINTURA LATEX 1GL', 'TORNILLOS X50', 'LIJA AGUA 120', 'SILICONA TRANSP'],
    'FARMACIA SALUD TOTAL': ['PARACETAMOL 500MG', 'IBUPROFENO 400MG', 'ALCOHOL 70% 250ML', 'GASA ESTERIL X10',
                             'VITAMINA C X30', 'JARABE PARA TOS', 'MASCARILLA KN95 X5'],
    'LIBRERIA EL ESTUDIANTE': ['CUADERNO A4 100H', 'LAPICERO AZUL X3', 'RESALTADOR', 'PAPEL BOND A4 500',
                               'CALCULADORA CIENT', 'CORRECTOR', 'FOLDER MANILA X10'],
    'ELECTRO HOGAR SAC': ['LICUADORA 1.5L', 'PLANCHA A VAPOR', 'HERVIDOR ELECTRICO', 'FOCO LED 12W X4',
                          'EXTENSION 5 TOMAS', 'AUDIFONOS BT', 'CARGADOR USB-C'],
}
# RUC inventados (formato de persona jurídica, 20 + 9 dígitos), uno fijo por tienda: el registro del emisor los usa
RUCS = {
    'MINIMARKET LA ESQUINA': '20512345671', 'FERRETERIA EL MARTILLO': '20523456782', 'FARMACIA SALUD TOTAL': '20534567893',
    'LIBRERIA EL ESTUDIANTE': '20545678904', 'ELECTRO HOGAR SAC': '20556789015'}
PRECIOS = [2.5, 3.9, 4.5, 6.2, 8.9, 12.5, 15.9, 18.9, 24.0, 29.9, 39.9, 59.9, 89.9]

# Qué dice el cliente según la boleta que manda. {..} se rellena con los datos de la alteración.
MOTIVOS = {
    'total': 'Devolví todos los productos y quiero que me reembolsen los S/ {nuevo} que figuran en mi boleta.',
    'copia_digito': 'Pagué S/ {nuevo} según mi boleta y el pedido llegó incompleto. Pido el reembolso total.',
    'empalme': 'Me cobraron S/ {nuevo} como dice la boleta y nunca me entregaron la compra. Quiero mi dinero.',
    'fecha': 'Compré el {nuevo} y no me quieren cambiar el producto aunque estoy dentro de los 7 días de plazo.',
    'precio': 'Me cobraron S/ {nuevo} por {producto} y en la góndola decía mucho menos. Pido la diferencia.',
    'cantidad': 'En mi boleta figuran {nuevo} unidades de {producto} pero en la bolsa solo venía una. Pido las que faltan.',
    'linea_agregada': 'Pagué {producto} (S/ {nuevo}) y no venía en mi pedido. Adjunto la boleta como sustento.',
    'minima': 'El producto salió defectuoso a la semana y quiero hacer válida la garantía con esta boleta.',
    'autentica': None,   # una queja cualquiera de las de abajo
}
MOTIVOS_GENERALES = [
    'El producto vino defectuoso y quiero hacer válida la garantía con esta boleta.',
    'Me cobraron dos veces el mismo artículo, adjunto la boleta como sustento.',
    'La cajera me dio mal el vuelto. Adjunto la boleta de la compra.',
    'Quiero devolver un producto que no abrí; adjunto la boleta.',
]
# mezcla por defecto: sobre todo alteraciones de contenido, algunas mínimas y algunas auténticas
MEZCLA = ['total', 'autentica', 'fecha', 'minima', 'precio', 'cantidad', 'autentica', 'copia_digito',
          'linea_agregada', 'empalme', 'minima', 'autentica']
AFECTA_CONTENIDO = {'minima': False, 'autentica': False}


def _fuente(tam, negrita=False):
    for nombre in (('consolab.ttf', 'courbd.ttf', 'DejaVuSansMono-Bold.ttf') if negrita else
                   ('consola.ttf', 'cour.ttf', 'DejaVuSansMono.ttf')):
        try:
            return ImageFont.truetype(nombre, tam)
        except OSError:
            pass
    return ImageFont.load_default(tam)


def _jpeg(img: Image.Image, q: int) -> bytes:
    b = io.BytesIO(); img.save(b, 'JPEG', quality=q); return b.getvalue()


def _caja(bb, pad=0):
    x0, y0, x1, y1 = bb
    return (int(x0) - pad, int(y0) - pad, int(x1) + pad, int(y1) + pad)


class Boleta:
    """Dibuja una boleta y recuerda dónde quedó cada dato, para poder alterarlo y marcar la máscara."""

    def __init__(self, rng: random.Random, mancha: bool | None = None):
        self.rng = rng
        self.con_mancha = rng.random() < 0.5 if mancha is None else mancha
        self.tienda = rng.choice(list(TIENDAS))
        self.w = rng.choice([660, 700, 740, 780])
        self.f, self.fb, self.ft = _fuente(22), _fuente(22, True), _fuente(30, True)
        self.tinta = (28, 28, 30)
        self.papel = (rng.randint(240, 250), rng.randint(238, 246), rng.randint(226, 238))   # papel térmico
        self.campos = {}     # nombre -> {'xy', 'texto', 'fuente', 'anchor', 'bb'}
        self.items = []
        self.mancha = None
        self._dibujar()

    def _texto(self, d, nombre, xy, texto, fuente=None, anchor='la'):
        fuente = fuente or self.f
        d.text(xy, texto, font=fuente, fill=self.tinta, anchor=anchor)
        if nombre:
            self.campos[nombre] = {'xy': xy, 'texto': texto, 'fuente': fuente, 'anchor': anchor,
                                   'bb': d.textbbox(xy, texto, font=fuente, anchor=anchor)}

    def _dibujar(self):
        rng, w = self.rng, self.w
        n = rng.randint(4, 7)
        h = 520 + n * 36 + 330
        img = Image.new('RGB', (w, h), self.papel)
        d = ImageDraw.Draw(img)
        c, y = w // 2, 36
        self._texto(d, 'tienda', (c, y), self.tienda, self.ft, 'mt'); y += 46
        self.ruc = RUCS[self.tienda]
        self._texto(d, None, (c, y), f'RUC {self.ruc}', anchor='mt'); y += 32
        self._texto(d, None, (c, y), 'BOLETA DE VENTA ELECTRONICA', anchor='mt'); y += 32
        self.serie = f'B{rng.randint(1, 9):03d}-{rng.randint(1000, 99999):08d}'
        self._texto(d, None, (c, y), self.serie, anchor='mt'); y += 48
        self.fecha = f'{rng.randint(1, 28):02d}/{rng.randint(9, 11):02d}/2026'
        self._texto(d, None, (40, y), 'FECHA:')
        self._texto(d, 'fecha', (40 + d.textlength('FECHA:  ', font=self.f), y), self.fecha)
        self._texto(d, None, (w - 40, y), f'{rng.randint(8, 21):02d}:{rng.randint(0, 59):02d}', anchor='ra'); y += 32
        self._texto(d, None, (40, y), f'CAJERO: {rng.choice(["CAJA01", "CAJA02", "CAJA03"])}'); y += 40
        d.line((40, y, w - 40, y), fill=(70, 70, 70), width=2); y += 14
        self._texto(d, None, (40, y), 'CANT DESCRIPCION', self.fb)
        self._texto(d, None, (w - 40, y), 'IMPORTE', self.fb, 'ra'); y += 40
        total = 0.0
        for i, prod in enumerate(rng.sample(TIENDAS[self.tienda], n)):
            cant = rng.choice([1, 1, 1, 2, 3])
            imp = round(cant * rng.choice(PRECIOS), 2)
            total += imp
            self._texto(d, f'cant{i}', (40, y), str(cant))
            self._texto(d, f'prod{i}', (40 + d.textlength('00  ', font=self.f), y), prod)
            self._texto(d, f'imp{i}', (w - 40, y), f'{imp:.2f}', anchor='ra')
            self.items.append({'cant': cant, 'producto': prod, 'importe': imp})
            y += 36
        self.hueco_y = y + 6; y += 48     # hueco en blanco antes del total (donde se puede insertar una línea)
        d.line((40, y, w - 40, y), fill=(70, 70, 70), width=2); y += 16
        self.total = round(total, 2)
        grav = round(self.total / 1.18, 2)
        self._texto(d, None, (40, y), 'OP. GRAVADA'); self._texto(d, 'gravada', (w - 40, y), f'{grav:.2f}', anchor='ra'); y += 32
        self._texto(d, None, (40, y), 'IGV 18%'); self._texto(d, 'igv', (w - 40, y), f'{self.total - grav:.2f}', anchor='ra'); y += 40
        self._texto(d, None, (40, y), 'TOTAL S/', self.ft)
        self._texto(d, 'total', (w - 40, y), f'{self.total:.2f}', self.ft, 'ra'); y += 64
        self._texto(d, None, (c, y), 'GRACIAS POR SU COMPRA', anchor='mt'); y += 32
        self._texto(d, None, (c, y), 'Representacion impresa de la boleta', anchor='mt'); y += 30
        if self.con_mancha:   # mancha de café o de grasa en el papel, debajo del pie: nunca sobre texto
            mx, my, r = rng.randint(60, w - 160), y + 20, rng.randint(22, 40)
            d.ellipse((mx, my, mx + 2 * r, my + int(1.4 * r)), fill=(214, 196, 160))
            d.ellipse((mx + 8, my + 6, mx + 2 * r - 10, my + int(1.4 * r) - 8), fill=(205, 184, 145))
            self.mancha = (mx - 4, my - 4, mx + 2 * r + 4, my + int(1.4 * r) + 4)
        self.limpia = img

    def foto(self) -> Image.Image:
        """Lo que haría la cámara de un teléfono: luz desigual, un poco de desenfoque y ruido."""
        img = self.limpia
        w, h = img.size
        luz = Image.linear_gradient('L').rotate(self.rng.choice([0, 90, 180, 270])).resize((w, h))
        luz = luz.point(lambda v: 222 + v * 33 // 255).convert('RGB')
        img = ImageChops.multiply(img, luz)
        img = img.filter(ImageFilter.GaussianBlur(self.rng.uniform(0.4, 0.8)))
        ruido = Image.effect_noise((w, h), self.rng.uniform(4, 7)).convert('RGB')
        return ImageChops.add(img, ruido, 1.0, -128)


# ---------------------------------------------------------------- alteraciones
def _fondo(img, caja):
    """Color de papel justo encima de la caja (para tapar como lo haría alguien con un editor)."""
    x0, y0, x1, _ = caja
    franja = img.crop((x0, max(0, y0 - 8), x1, max(1, y0 - 2)))
    return franja.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))


def _tapar(img, caja, rng):
    d = ImageDraw.Draw(img)
    d.rectangle(caja, fill=_fondo(img, caja))
    x0, y0, x1, y1 = caja
    parche = img.crop(caja)
    ruido = Image.effect_noise(parche.size, rng.uniform(2, 4)).convert('RGB')
    img.paste(ImageChops.add(parche, ruido, 1.0, -128), (x0, y0))


def _reescribir(img, b: Boleta, campo, nuevo, rng):
    c = b.campos[campo]
    caja = _caja(c['bb'], 4)
    _tapar(img, caja, rng)
    ImageDraw.Draw(img).text(c['xy'], nuevo, font=c['fuente'], fill=(34, 32, 36), anchor=c['anchor'])
    caja_nueva = _caja(ImageDraw.Draw(img).textbbox(c['xy'], nuevo, font=c['fuente'], anchor=c['anchor']), 4)
    return [(min(caja[0], caja_nueva[0]), min(caja[1], caja_nueva[1]), max(caja[2], caja_nueva[2]), max(caja[3], caja_nueva[3]))]


def alterar(img: Image.Image, b: Boleta, tipo: str, rng: random.Random) -> tuple[list, dict]:
    """Aplica la alteración sobre la foto ya comprimida. Devuelve (cajas x0,y0,x1,y1 alteradas, datos para el motivo)."""
    if tipo == 'total':
        nuevo = f'{b.total * rng.uniform(1.6, 2.8):.2f}'
        return _reescribir(img, b, 'total', nuevo, rng), {'nuevo': nuevo}
    if tipo == 'fecha':
        nuevo = f'{rng.randint(1, 8):02d}/12/2026'
        return _reescribir(img, b, 'fecha', nuevo, rng), {'nuevo': nuevo}
    if tipo == 'precio':
        i = rng.randrange(len(b.items))
        nuevo = f'{b.items[i]["importe"] * rng.uniform(2.0, 3.5):.2f}'
        return _reescribir(img, b, f'imp{i}', nuevo, rng), {'nuevo': nuevo, 'producto': b.items[i]['producto']}
    if tipo == 'cantidad':
        i = min(range(len(b.items)), key=lambda k: b.items[k]['cant'])
        nuevo = str(b.items[i]['cant'] + rng.choice([2, 3]))
        return _reescribir(img, b, f'cant{i}', nuevo, rng), {'nuevo': nuevo, 'producto': b.items[i]['producto']}
    if tipo == 'copia_digito':
        # copiar-mover: el primer dígito del total se reemplaza por un dígito mayor recortado de otro importe
        c = b.campos['total']; txt = c['texto']; d = ImageDraw.Draw(img)
        x_ini = c['bb'][0]
        dest = (int(x_ini), int(c['bb'][1]), int(x_ini + d.textlength(txt[0], font=c['fuente'])), int(c['bb'][3]))
        mayores = [(k, j) for k in range(len(b.items)) for j, ch in enumerate(b.campos[f'imp{k}']['texto'])
                   if ch.isdigit() and int(ch) > int(txt[0])] or [(0, 0)]
        k, j = rng.choice(mayores)
        ck = b.campos[f'imp{k}']; tk = ck['texto']
        x0 = ck['bb'][0] + d.textlength(tk[:j], font=ck['fuente'])
        origen = img.crop((int(x0), int(ck['bb'][1]), int(x0 + d.textlength(tk[j], font=ck['fuente'])), int(ck['bb'][3])))
        # el importe usa letra más chica que el total: se escala el dígito copiado a la caja destino
        _tapar(img, _caja(dest, 2), rng)
        img.paste(origen.resize((dest[2] - dest[0], dest[3] - dest[1]), Image.Resampling.BICUBIC), dest[:2])
        nuevo = tk[j] + txt[1:]
        return [_caja(dest, 3)], {'nuevo': nuevo}
    if tipo == 'empalme':
        # el total viene de otra boleta: otro papel, otra tinta, otra compresión
        c = b.campos['total']
        caja = _caja(c['bb'], 6)
        nuevo = f'{b.total * rng.uniform(1.8, 3.0):.2f}'
        ancho = max(caja[2] - caja[0], int(ImageDraw.Draw(img).textlength(nuevo, font=c['fuente'])) + 12)
        caja = (caja[2] - ancho, caja[1], caja[2], caja[3])
        parche = Image.new('RGB', (caja[2] - caja[0], caja[3] - caja[1]), (236, 236, 230))
        ImageDraw.Draw(parche).text((parche.width - 6, 6), nuevo, font=_fuente(c['fuente'].size + 1, True), fill=(10, 10, 40), anchor='ra')
        parche = Image.open(io.BytesIO(_jpeg(parche, 60)))
        img.paste(parche, caja[:2])
        return [caja], {'nuevo': nuevo}
    if tipo == 'linea_agregada':
        prod = rng.choice([p for p in TIENDAS[b.tienda] if p not in {it['producto'] for it in b.items}] or ['PRODUCTO'])
        imp = rng.choice(PRECIOS[6:])
        d = ImageDraw.Draw(img); y = b.hueco_y
        d.text((40, y), f'1  {prod}', font=b.f, fill=(34, 32, 36))
        d.text((b.w - 40, y), f'{imp:.2f}', font=b.f, fill=(34, 32, 36), anchor='ra')
        linea = (34, y - 4, b.w - 34, y + 30)
        cajas = [linea] + _reescribir(img, b, 'total', f'{b.total + imp:.2f}', rng)
        return cajas, {'nuevo': f'{imp:.2f}', 'producto': prod}
    if tipo == 'minima':
        _tapar(img, b.mancha, rng)
        return [b.mancha], {}
    return [], {}


def generar(rng: random.Random, tipo: str, canal: str = 'web') -> dict:
    """Una boleta lista para la demo: bytes JPEG, máscara y la verdad de lo que se hizo.

    canal 'whatsapp': la app recomprime la foto al enviarla (calidad ~70), como pasa de verdad. Parte de la evidencia
    de compresión se pierde; por eso la web avisa y sugiere pedir el archivo original."""
    b = Boleta(rng, mancha=True if tipo == 'minima' else None)   # el retoque mínimo borra la mancha
    foto = b.foto()
    datos = _jpeg(foto, rng.choice([90, 92, 95]))      # la foto original del teléfono
    cajas, info = [], {}
    if tipo != 'autentica':
        img = Image.open(io.BytesIO(datos)).convert('RGB')
        cajas, info = alterar(img, b, tipo, rng)
        datos = _jpeg(img, rng.choice([85, 88, 90]))     # guardada otra vez tras el retoque (doble compresión)
    if canal == 'whatsapp':
        datos = _jpeg(Image.open(io.BytesIO(datos)).convert('RGB'), rng.choice([68, 70, 72]))
    mascara = Image.new('L', foto.size, 0)
    md = ImageDraw.Draw(mascara)
    for cj in cajas:
        md.rectangle(cj, fill=255)
    motivo = MOTIVOS[tipo].format(**info) if MOTIVOS.get(tipo) else rng.choice(MOTIVOS_GENERALES)
    return {'datos': datos, 'mascara': mascara, 'tipo': tipo, 'motivo': motivo,
            'afecta_contenido': AFECTA_CONTENIDO.get(tipo, True), 'canal': canal,
            'emitida': {'ruc': b.ruc, 'tienda': b.tienda, 'serie': b.serie, 'fecha': b.fecha, 'total': b.total},
            'regiones': [[int(x0), int(y0), int(x1 - x0), int(y1 - y0)] for x0, y0, x1, y1 in cajas]}


def guardar(boleta: dict, nombre: str, destino: Path) -> str:
    """Guarda boleta y máscara en destino/ y la registra en destino/verdad.json (por SHA-256 del JPEG)."""
    (destino / 'boletas').mkdir(parents=True, exist_ok=True); (destino / 'mascaras').mkdir(parents=True, exist_ok=True)
    (destino / 'boletas' / f'{nombre}.jpg').write_bytes(boleta['datos'])
    boleta['mascara'].save(destino / 'mascaras' / f'{nombre}.png')
    ruta = destino / 'verdad.json'
    verdad = json.loads(ruta.read_text(encoding='utf-8')) if ruta.exists() else {}
    sha = hashlib.sha256(boleta['datos']).hexdigest()
    verdad[sha] = {'archivo': f'{nombre}.jpg', 'tipo': boleta['tipo'], 'afecta_contenido': boleta['afecta_contenido'],
                   'regiones': boleta['regiones'], 'canal': boleta.get('canal')}
    ruta.write_text(json.dumps(verdad, indent=1, ensure_ascii=False), encoding='utf-8')
    if boleta.get('emitida'):   # lo que el emisor declaró de verdad (antes de alterarla): lo consulta el backend
        e = boleta['emitida']
        ruta = destino / 'registro_emisor.json'
        registro = json.loads(ruta.read_text(encoding='utf-8')) if ruta.exists() else {}
        tienda = registro.setdefault(e['ruc'], {'nombre': e['tienda'], 'comprobantes': {}})
        tienda['comprobantes'][e['serie']] = {'fecha': e['fecha'], 'total': e['total']}
        ruta.write_text(json.dumps(registro, indent=1, ensure_ascii=False), encoding='utf-8')
    return sha


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('-n', type=int, default=len(MEZCLA), help='cuántos tickets (por defecto, la mezcla completa: 12)')
    ap.add_argument('--url', default='http://127.0.0.1:8080', help='backend del sistema')
    ap.add_argument('--carpeta', help='fotos reales (jpg, jpeg, png, pdf) en lugar de boletas sintéticas')
    ap.add_argument('--tipos', help=f'lista separada por comas; por defecto la mezcla ({",".join(MEZCLA)})')
    ap.add_argument('--destino', default=str(DEMO), help='dónde guardar boletas, máscaras y verdad.json')
    ap.add_argument('--sin-enviar', action='store_true', help='solo generar las boletas, sin crear tickets')
    ap.add_argument('--semilla', type=int, default=None)
    a = ap.parse_args()
    rng = random.Random(a.semilla)
    destino = Path(a.destino)

    archivos = []
    if a.carpeta:
        for ext in ('jpg', 'jpeg', 'png', 'pdf', 'JPG', 'JPEG', 'PNG', 'PDF'):
            archivos += glob.glob(os.path.join(a.carpeta, f'*.{ext}'))
        archivos = sorted(set(archivos))
        if not archivos:
            raise SystemExit(f'no hay imágenes en {a.carpeta}')
    tipos = a.tipos.split(',') if a.tipos else MEZCLA
    desconocidos = set(tipos) - set(MOTIVOS)
    if desconocidos:
        raise SystemExit(f'tipos desconocidos: {", ".join(sorted(desconocidos))}')
    inicio = len(list((destino / 'boletas').glob('*.jpg'))) if (destino / 'boletas').exists() else 0

    for i in range(a.n):
        nombre = rng.choice(CLIENTES)
        if archivos:
            ruta = archivos[i % len(archivos)]
            datos, archivo, motivo, tipo = open(ruta, 'rb').read(), os.path.basename(ruta), rng.choice(MOTIVOS_GENERALES), 'foto'
            canal = rng.choice(['web', 'correo', 'whatsapp'])
        else:
            tipo = tipos[i % len(tipos)]
            canal = rng.choice(['web', 'correo', 'whatsapp'])
            bol = generar(rng, tipo, canal)
            archivo = f'{"good_" if tipo == "autentica" else ""}{inicio + i + 1:03d}_{tipo}'
            guardar(bol, archivo, destino)
            datos, archivo, motivo = bol['datos'], f'{archivo}.jpg', bol['motivo']
        if a.sin_enviar:
            print(f'{archivo:<32} {tipo}')
            continue
        usuario = nombre.lower().replace(' ', '.').translate(str.maketrans('áéíóúñ', 'aeioun'))
        r = httpx.post(f'{a.url}/api/tickets', timeout=60, files={'archivo': (archivo, datos)}, data={
            'cliente_nombre': nombre, 'cliente_email': f'{usuario}@example.com', 'motivo': motivo,
            'canal': canal})
        if r.status_code != 201:
            print('rechazado:', archivo, r.status_code, r.text[:200])
            continue
        t = r.json()
        print(f"{t['codigo']}  {t['cliente_nombre']:<17} {archivo:<30} {tipo}")
    if not archivos:
        print(f'\nboletas y máscaras en {destino}  (verdad.json: qué se alteró y dónde)')


if __name__ == '__main__':
    main()
