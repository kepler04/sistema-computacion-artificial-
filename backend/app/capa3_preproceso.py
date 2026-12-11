"""Capa 3 · preprocesamiento.

Deja la imagen como la Capa 4 debe analizarla y DECLARA lo que hizo (campo preproceso del contrato).
Regla principal: un JPEG que ya cumple el contrato se envía con sus bytes originales, sin tocarlos.
Recomprimir o re-escalar es en sí un cambio de captura y borra parte de la evidencia que leen las redes
(la rejilla 8×8 y los coeficientes DCT): re-escalar daña entre un 20 y un 44 %, recomprimir entre un 6 y un 14 %.
Por eso solo se reencoda cuando el contrato lo exige:
  · PNG / WEBP / TIFF / BMP -> JPEG calidad 95
  · PDF -> primera página rasterizada a PDF_DPI -> JPEG calidad 95
  · lado mayor > MAX_LADO (4 000 px) -> reducción a MAX_LADO + JPEG 95
  · orientación EXIF distinta de 1 -> se endereza + JPEG 95 (así píxeles, DCT y coordenadas coinciden)
La Capa 3 no recorta (recorte: false). Las coordenadas de las regiones de la Capa 4 se refieren al JPEG enviado.
"""
import io
from dataclasses import dataclass

from PIL import Image, ImageOps

from .config import config

Image.MAX_IMAGE_PIXELS = 200_000_000   # fotos grandes de teléfono; el límite real lo pone max_lado


class ErrorPreproceso(Exception):
    def __init__(self, codigo: str, mensaje: str):
        super().__init__(mensaje)
        self.codigo = codigo


@dataclass
class Resultado:
    jpeg: bytes
    ancho: int
    alto: int
    preproceso: dict


def _orientacion_exif(img: Image.Image) -> int:
    try:
        return int(img.getexif().get(0x0112, 1) or 1)
    except Exception:
        return 1


def _a_jpeg(img: Image.Image, calidad: int) -> bytes:
    if img.mode not in ('RGB', 'L'):
        if img.mode in ('RGBA', 'LA', 'P'):
            img = img.convert('RGBA')
            fondo = Image.new('RGB', img.size, (255, 255, 255))   # transparencia -> papel blanco
            fondo.paste(img, mask=img.split()[-1])
            img = fondo
        else:
            img = img.convert('RGB')
    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=calidad, subsampling=0, optimize=True)
    return buf.getvalue()


def _rasterizar_pdf(datos: bytes) -> tuple[Image.Image, int]:
    try:
        import pypdfium2 as pdfium
    except ImportError as e:  # pragma: no cover
        raise ErrorPreproceso('PDF_NO_SOPORTADO', 'falta pypdfium2 para rasterizar PDF') from e
    try:
        pdf = pdfium.PdfDocument(datos)
    except Exception as e:
        raise ErrorPreproceso('PDF_INVALIDO', f'no se pudo abrir el PDF: {e}') from e
    n = len(pdf)
    if n == 0:
        raise ErrorPreproceso('PDF_INVALIDO', 'el PDF no tiene páginas')
    pagina = pdf[0]
    img = pagina.render(scale=config.pdf_dpi / 72).to_pil()
    return img.convert('RGB'), n


def preprocesar(datos: bytes, formato: str) -> Resultado:
    q = config.calidad_jpeg_conversion
    pre = {'formato_original': formato, 'recorte': False, 'enderezado': False, 'reescalado': None,
           'recomprimido': False, 'calidad_jpeg': None, 'pdf_paginas': None, 'avisos': []}

    if formato == 'pdf':
        img, n = _rasterizar_pdf(datos)
        pre['pdf_paginas'] = n
        if n > 1:
            pre['avisos'].append(f'el PDF tiene {n} páginas; solo se analiza la primera')
        pre['avisos'].append(f'PDF rasterizado a {config.pdf_dpi} ppp: no hay rastros JPEG originales que analizar')
    else:
        try:
            img = Image.open(io.BytesIO(datos))
            img.load()
        except Exception as e:
            raise ErrorPreproceso('IMAGEN_INVALIDA', f'no se pudo decodificar la imagen: {e}') from e

    cambios = formato != 'jpeg'
    orient = _orientacion_exif(img) if formato == 'jpeg' else 1
    if orient != 1:
        img = ImageOps.exif_transpose(img)
        pre['enderezado'] = True
        cambios = True
        pre['avisos'].append('se enderezó según la orientación EXIF; la imagen se recomprimió a JPEG 95')

    w, h = img.size
    if max(w, h) > config.max_lado:
        f = config.max_lado / max(w, h)
        img = img.resize((max(1, round(w * f)), max(1, round(h * f))), Image.Resampling.LANCZOS)
        pre['reescalado'] = round(f, 4)
        cambios = True
        pre['avisos'].append(f'imagen reducida a {config.max_lado} px de lado (factor {f:.3f}): '
                             're-escalar degrada la evidencia y el veredicto es menos fiable')

    if cambios:
        jpeg = _a_jpeg(img, q)
        pre['recomprimido'] = True
        pre['calidad_jpeg'] = q
        if formato not in ('jpeg', 'pdf'):
            pre['avisos'].append(f'{formato.upper()} convertido a JPEG {q}')
    else:
        jpeg = datos   # bytes originales intactos: se conserva toda la evidencia de compresión

    if len(jpeg) > config.max_bytes:
        raise ErrorPreproceso('JPEG_GRANDE', f'el JPEG resultante supera {config.max_bytes // (1024 * 1024)} MB')
    w, h = img.size
    return Resultado(jpeg=jpeg, ancho=w, alto=h, preproceso=pre)
