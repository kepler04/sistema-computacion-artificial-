import io
from PIL import Image, ImageDraw


def recibo(w=600, h=900, color='white'):
    img = Image.new('RGB', (w, h), color)
    d = ImageDraw.Draw(img)
    for i in range(20):
        d.text((40, 40 + i * 40), f'ITEM {i:02d} ........ {i * 3.5:7.2f}', fill='black')
    return img


def jpeg(img, q=90, exif_orient=None):
    buf = io.BytesIO()
    kw = {}
    if exif_orient:
        ex = Image.Exif(); ex[0x0112] = exif_orient; kw['exif'] = ex.tobytes()
    img.save(buf, format='JPEG', quality=q, **kw)
    return buf.getvalue()


def png(img):
    buf = io.BytesIO(); img.save(buf, format='PNG'); return buf.getvalue()


def pdf(img, paginas=1):
    buf = io.BytesIO()
    img.save(buf, format='PDF', save_all=paginas > 1, append_images=[img] * (paginas - 1))
    return buf.getvalue()
