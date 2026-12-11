"""Ayudas para que el revisor verifique por su cuenta lo que marcó la Capa 4 (Capa 6, lado servidor).

No son un segundo detector ni cambian el veredicto: son vistas clásicas de análisis forense y una lectura sencilla
de cada región, calculadas sobre el mismo JPEG que analizó la Capa 4 (las coordenadas coinciden).

- Nivel de error (ELA): se vuelve a comprimir la imagen en JPEG 90 y se muestra cuánto cambia cada píxel. Lo que
  se pegó o se escribió después de la foto suele haber pasado por menos compresiones y responde distinto.
- Ruido local: cuánto ruido de cámara hay en cada bloque de 8x8. Un parche tapado o pintado con un editor queda
  más liso (oscuro) que el papel fotografiado de alrededor.
- Lectura de región: si dentro de la caja hay tinta (texto impreso) o es papel en blanco, y en qué parte de la
  boleta está. Sin OCR no se sabe QUÉ dato es: eso lo mira el revisor.
"""
import io

import numpy as np
from PIL import Image, ImageFilter

TINTA_MIN = 0.02      # fracción de píxeles de tinta para decir que la región cae sobre texto
VISTAS = ('ela', 'ruido')


def _png(a: np.ndarray) -> bytes:
    b = io.BytesIO()
    Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(b, 'PNG', optimize=True)
    return b.getvalue()


def mapa_ela(img: Image.Image, calidad: int = 90) -> bytes:
    img = img.convert('RGB')
    b = io.BytesIO()
    img.save(b, 'JPEG', quality=calidad)
    dif = np.abs(np.asarray(img, np.int16) - np.asarray(Image.open(b).convert('RGB'), np.int16)).max(axis=2)
    escala = max(float(np.percentile(dif, 99.5)), 3.0)   # una imagen uniforme queda oscura, no amplificada
    return _png(dif / escala * 255)


def mapa_ruido(img: Image.Image, lado: int = 8) -> bytes:
    g = img.convert('L')
    r = np.asarray(g, np.float32) - np.asarray(g.filter(ImageFilter.MedianFilter(3)), np.float32)
    r = np.clip(r, -12, 12)                       # que los bordes del texto no dominen el mapa
    H, W = r.shape
    h, w = -(-H // lado) * lado, -(-W // lado) * lado      # hasta el siguiente múltiplo: el mapa mide lo mismo que la foto
    r = np.pad(r, ((0, h - H), (0, w - W)), mode='reflect')
    bloques = r.reshape(h // lado, lado, w // lado, lado).std(axis=(1, 3))
    tipico = float(np.median(bloques)) or 1.0
    m = np.clip(bloques / (2 * tipico), 0, 1) * 255   # gris medio = ruido típico de la foto; oscuro = más liso
    return _png(np.kron(m, np.ones((lado, lado)))[:H, :W])


def vista(img: Image.Image, tipo: str) -> bytes:
    if tipo == 'ela':
        return mapa_ela(img)
    if tipo == 'ruido':
        return mapa_ruido(img)
    raise ValueError(tipo)


def _zona(cx: float, cy: float) -> str:
    v = 'superior' if cy < 1 / 3 else 'central' if cy < 2 / 3 else 'inferior'
    h = 'izquierda' if cx < 1 / 3 else 'derecha' if cx > 2 / 3 else 'centro'
    return f'parte {v}, {"al centro" if h == "centro" else "a la " + h}'


def lectura_regiones(img: Image.Image, regiones: list[dict], campos: dict | None = None) -> list[dict]:
    """Por cada región del contrato (bbox [x, y, w, h]): ¿cae sobre texto o sobre papel en blanco? ¿dónde está?
    Si ya se leyó el texto de la boleta (campos), también qué dato hay debajo: «el TOTAL (600.13)»."""
    from .lectura_texto import campos_en
    g = np.asarray(img.convert('L'), np.float32)
    H, W = g.shape
    salida = []
    for r in regiones:
        x, y, w, h = (int(v) for v in r['bbox'])
        x, y = max(0, min(x, W - 1)), max(0, min(y, H - 1))
        w, h = max(1, min(w, W - x)), max(1, min(h, H - y))
        m = 6
        alrededor = g[max(0, y - m):y + h + m, max(0, x - m):x + w + m]
        fondo = float(np.percentile(alrededor, 90))           # el papel
        tinta = float((g[y:y + h, x:x + w] < fondo - 70).mean())
        salida.append({'tinta': round(tinta, 3), 'sobre_texto': tinta >= TINTA_MIN,
                       'zona': _zona((x + w / 2) / W, (y + h / 2) / H),
                       'datos': campos_en([x, y, w, h], campos) if campos else None})
    return salida


# Tabla de cuantización de luminancia del estándar JPEG (calidad 50), fila por fila (orden natural, como la da Pillow)
_LUMA_50 = [16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56,
            14, 17, 22, 29, 51, 87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
            49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99]


def calidad_jpeg(img: Image.Image) -> int | None:
    """Calidad JPEG con que se guardó el archivo, estimada de su tabla de cuantización (escala IJG). WhatsApp y otras
    apps de mensajería recomprimen alrededor de 70-80; una foto directa del teléfono suele estar en 90 o más."""
    tablas = getattr(img, 'quantization', None)
    if not tablas or 0 not in tablas:
        return None
    escala = float(np.mean([q / s for q, s in zip(list(tablas[0])[:64], _LUMA_50)])) * 100
    if escala <= 0:
        return None
    calidad = (200 - escala) / 2 if escala <= 100 else 5000 / escala
    return int(round(max(1, min(100, calidad))))
