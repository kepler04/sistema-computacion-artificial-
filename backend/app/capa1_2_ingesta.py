"""Capas 1 y 2 · captura e ingesta.

Capa 1 (captura): la web calcula el SHA-256 del archivo en el navegador antes de enviarlo (o lo hace la app
del cliente). Capa 2 (ingesta): recibe los bytes, recalcula el hash, rechaza si no coincide con el declarado,
identifica el formato por su firma (no por la extensión) y guarda el original intacto, direccionado por hash.
Integridad verificable desde la captura hasta el almacén: el original nunca se modifica.
"""
import hashlib
import os

from .config import config

FIRMAS = [
    (b'\xff\xd8\xff', 'jpeg'),
    (b'\x89PNG\r\n\x1a\n', 'png'),
    (b'%PDF', 'pdf'),
    (b'II*\x00', 'tiff'),
    (b'MM\x00*', 'tiff'),
    (b'BM', 'bmp'),
]


class ErrorIngesta(Exception):
    def __init__(self, codigo: str, mensaje: str):
        super().__init__(mensaje)
        self.codigo = codigo


def sha256(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def detectar_formato(datos: bytes) -> str | None:
    for firma, nombre in FIRMAS:
        if datos.startswith(firma):
            return nombre
    if datos[:4] == b'RIFF' and datos[8:12] == b'WEBP':
        return 'webp'
    return None


def validar(datos: bytes, sha_declarado: str | None) -> tuple[str, str]:
    """Devuelve (sha256, formato) o lanza ErrorIngesta."""
    if not datos:
        raise ErrorIngesta('ARCHIVO_VACIO', 'el archivo está vacío')
    if len(datos) > config.max_bytes_subida:
        raise ErrorIngesta('ARCHIVO_GRANDE', f'el archivo supera {config.max_bytes_subida // (1024 * 1024)} MB')
    sha = sha256(datos)
    if sha_declarado and sha_declarado.strip().lower() != sha:
        raise ErrorIngesta('HASH_NO_COINCIDE',
                           'el SHA-256 calculado en la captura no coincide con el recibido: el archivo cambió en el camino')
    formato = detectar_formato(datos)
    if formato is None:
        raise ErrorIngesta('FORMATO_NO_SOPORTADO', 'formato no reconocido; se aceptan JPEG, PNG, PDF, WEBP, TIFF y BMP')
    return sha, formato


def ruta_almacen(*partes: str) -> str:
    ruta = os.path.join(config.almacen_dir, *partes)
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    return ruta


def guardar_original(datos: bytes, sha: str, formato: str) -> str:
    """Guarda el original por su hash (dos subidas idénticas comparten archivo). Devuelve la ruta relativa al almacén."""
    rel = os.path.join('originales', sha[:2], f'{sha}.{formato}')
    ruta = ruta_almacen(rel)
    if not os.path.exists(ruta):
        tmp = ruta + '.tmp'
        with open(tmp, 'wb') as f:
            f.write(datos)
        os.replace(tmp, ruta)
    return rel.replace(os.sep, '/')


def leer(rel: str) -> bytes:
    with open(os.path.join(config.almacen_dir, rel), 'rb') as f:
        return f.read()


def guardar(rel: str, datos: bytes) -> str:
    ruta = ruta_almacen(rel)
    tmp = ruta + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(datos)
    os.replace(tmp, ruta)
    return rel.replace(os.sep, '/')
