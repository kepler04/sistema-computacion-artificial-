"""Inspección paso a paso de FFDN: pide a la Capa 4 sus niveles internos y los guarda en el almacén.

La Capa 4 real se sirve con `capa4_inspeccion:app` (sistema/capa4_compat), que añade POST /inspeccionar sin tocar el
paquete. Esta ayuda NO cambia el veredicto: el veredicto es el del análisis guardado.

Se guarda una vez por JPEG (sha256_jpeg) y por máscara de referencia: inspeccion/<sha>/<clave>/resultado.json más
las figuras como archivos, para que el informe no viaje con megas de base64.
"""
import base64
import hashlib
import json
import logging
import os
import threading

import httpx

from . import capa1_2_ingesta as c12
from .config import config

log = logging.getLogger(__name__)
_cerrojos: dict[str, threading.Lock] = {}
_cerrojo_global = threading.Lock()


class InspeccionNoDisponible(Exception):
    pass


def _cerrojo(clave: str) -> threading.Lock:
    with _cerrojo_global:
        return _cerrojos.setdefault(clave, threading.Lock())


def _dir(sha_jpeg: str, clave: str) -> str:
    return f'inspeccion/{sha_jpeg}/{clave}'


def _leer(rel_dir: str) -> dict | None:
    ruta = os.path.join(config.almacen_dir, rel_dir, 'resultado.json')
    if not os.path.exists(ruta):
        return None
    with open(ruta, encoding='utf-8') as f:
        return json.load(f)


def ruta_figura(sha_jpeg: str, clave: str, nombre: str) -> str | None:
    if not all(c.isalnum() or c in '-_.' for c in clave + nombre) or '..' in clave + nombre:
        return None
    return f'{_dir(sha_jpeg, clave)}/{nombre}'


def obtener(sha_jpeg: str, ruta_jpeg: str, mascara_png: bytes | None = None) -> dict:
    """Con máscara: inspección comparada con ella. Sin máscara: la última que haya (con referencia si se hizo) o una
    nueva sin referencia."""
    if mascara_png is None:
        ult = os.path.join(config.almacen_dir, 'inspeccion', sha_jpeg, 'ultima.txt')
        if os.path.exists(ult):
            with open(ult, encoding='utf-8') as f:
                previa = _leer(_dir(sha_jpeg, f.read().strip()))
            if previa:
                return previa
        clave = 'sin-referencia'
    else:
        clave = 'ref-' + hashlib.sha256(mascara_png).hexdigest()[:16]
    rel = _dir(sha_jpeg, clave)
    with _cerrojo(rel):
        hecho = _leer(rel)
        if hecho:
            _marcar_ultima(sha_jpeg, clave)
            return hecho
        cuerpo = {'image_jpeg_b64': base64.b64encode(c12.leer(ruta_jpeg)).decode()}
        if mascara_png:
            cuerpo['mascara_referencia_png_b64'] = base64.b64encode(mascara_png).decode()
        try:
            r = httpx.post(f'{config.capa4_url}/inspeccionar', json=cuerpo, timeout=config.capa4_timeout_s)
        except httpx.HTTPError as e:
            raise InspeccionNoDisponible(f'no se pudo contactar a la Capa 4 en {config.capa4_url}: {e}') from e
        if r.status_code == 404:
            raise InspeccionNoDisponible('La inspección paso a paso solo existe en la Capa 4 real servida con '
                                         'capa4_inspeccion:app (la simulada no tiene red neuronal que inspeccionar).')
        r.raise_for_status()
        datos = r.json()
        if 'error' in datos:
            raise InspeccionNoDisponible(datos['error'].get('mensaje', 'error en la inspección'))
        figuras = {}
        for nombre, b64 in (datos.pop('figuras', None) or {}).items():
            crudo = base64.b64decode(b64)
            ext = 'jpg' if crudo[:2] == b'\xff\xd8' else 'png'
            archivo = f'{nombre}.{ext}'
            c12.guardar(f'{rel}/{archivo}', crudo)
            figuras[nombre] = f'{clave}/{archivo}'
        datos['figuras'] = figuras
        datos['clave'] = clave
        datos['con_referencia'] = mascara_png is not None
        c12.guardar(f'{rel}/resultado.json', json.dumps(datos, ensure_ascii=False).encode('utf-8'))
        _marcar_ultima(sha_jpeg, clave)
        return datos


def _marcar_ultima(sha_jpeg: str, clave: str) -> None:
    c12.guardar(f'inspeccion/{sha_jpeg}/ultima.txt', clave.encode())
