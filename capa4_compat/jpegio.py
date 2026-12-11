"""Adaptador: ofrece la parte de `jpegio` que usa la Capa 4, leyendo el JPEG con `jpeglib` (que sí trae wheel para Windows).

La Capa 4 (capa4/core_data.py) solo usa:
    jpg = jpegio.read(ruta); jpg.coef_arrays[0]; jpg.quant_tables[0]
Sin jpegio aproxima los coeficientes DCT recalculándolos desde los píxeles (`dct_aproximada: true`).
Con este adaptador lee los coeficientes cuantizados REALES del archivo, como el repositorio oficial.

No se instala en el sistema ni modifica el paquete de la Capa 4: solo se carga si esta carpeta está en PYTHONPATH
del proceso de la Capa 4 (lo hace servir_para_companeros.ps1). Formato igual que jpegio:
  - coef_arrays[c]: matriz 2D (bloques_alto*8, bloques_ancho*8); el coeficiente (u, v) del bloque (i, j) está en [8i+u, 8j+v]
  - quant_tables[k]: tabla 8x8 [u, v]; la del componente c es quant_tables[quant_tbl_no[c]]
Comprobado: coincide al 100 % con la DCT calculada a mano sobre los píxeles (ver README, «Capa 4 real»).
"""
import numpy as np
import jpeglib

__adaptador__ = 'jpeglib ' + getattr(jpeglib, '__version__', '?')


class _Imagen:
    def __init__(self, ruta):
        im = jpeglib.read_dct(str(ruta))
        bloques = [im.Y] + [c for c in (im.Cb, im.Cr) if c is not None]
        # (bh, bw, 8, 8) -> (bh*8, bw*8), con el bloque (i, j) en [8i:8i+8, 8j:8j+8]
        self.coef_arrays = [np.ascontiguousarray(b.transpose(0, 2, 1, 3).reshape(b.shape[0] * 8, b.shape[1] * 8)).astype(np.int32)
                            for b in bloques]
        self.quant_tables = [np.asarray(q, dtype=np.int32) for q in im.qt]
        self.quant_tbl_no = [int(n) for n in im.quant_tbl_no]
        self.image_height, self.image_width = im.height, im.width


def read(ruta):
    return _Imagen(ruta)
