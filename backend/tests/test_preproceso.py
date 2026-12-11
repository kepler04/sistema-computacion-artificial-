import io
from PIL import Image
from app import capa1_2_ingesta as c12, capa3_preproceso as c3
from tests.imagenes import jpeg, pdf, png, recibo


def test_jpeg_valido_se_envia_sin_tocar():
    b = jpeg(recibo())
    r = c3.preprocesar(b, 'jpeg')
    assert r.jpeg is b                                   # mismos bytes: se conserva la evidencia de compresión
    assert r.preproceso['recomprimido'] is False and r.preproceso['reescalado'] is None


def test_png_se_convierte_a_jpeg_95():
    r = c3.preprocesar(png(recibo()), 'png')
    assert r.jpeg[:2] == b'\xff\xd8' and r.preproceso['recomprimido'] and r.preproceso['calidad_jpeg'] == 95


def test_exif_se_endereza():
    r = c3.preprocesar(jpeg(recibo(600, 900), exif_orient=6), 'jpeg')   # 6 = rotar 90°
    assert r.preproceso['enderezado'] and (r.ancho, r.alto) == (900, 600)


def test_imagen_grande_se_reduce_y_avisa():          # MAX_LADO=1000 en conftest
    r = c3.preprocesar(jpeg(recibo(800, 2000)), 'jpeg')
    assert max(r.ancho, r.alto) == 1000 and r.preproceso['reescalado'] == 0.5 and r.preproceso['avisos']


def test_pdf_primera_pagina():
    r = c3.preprocesar(pdf(recibo(), paginas=2), 'pdf')
    assert r.jpeg[:2] == b'\xff\xd8' and r.preproceso['pdf_paginas'] == 2
    Image.open(io.BytesIO(r.jpeg)).verify()


def test_ingesta_detecta_formato_y_hash():
    b = jpeg(recibo())
    sha, fmt = c12.validar(b, None)
    assert fmt == 'jpeg' and sha == c12.sha256(b)
    for datos, sha_decl, codigo in [(b'', None, 'ARCHIVO_VACIO'), (b'hola mundo', None, 'FORMATO_NO_SOPORTADO'),
                                    (b, '0' * 64, 'HASH_NO_COINCIDE')]:
        try:
            c12.validar(datos, sha_decl); assert False
        except c12.ErrorIngesta as e:
            assert e.codigo == codigo
