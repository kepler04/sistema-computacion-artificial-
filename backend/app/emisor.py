"""Consulta al emisor: ¿esta boleta existe y dice lo mismo que lo que el emisor declaró?

Es la verificación más fuerte de una boleta electrónica: no mira píxeles, compara con el registro del que la emitió.
En Perú la haría el servicio de consulta de validez de comprobantes electrónicos de SUNAT (RUC del emisor, tipo,
serie, número, fecha y total), que pide credenciales de un contribuyente y conexión: queda fuera de la demo local.

Aquí la consulta es SIMULADA: un registro de ventas de las tiendas de la demo que escribe demo_tickets con los datos
verdaderos de cada boleta, antes de alterarla (sistema/demo/registro_emisor.json). La web lo rotula como simulado.
EMISOR_MODO=desactivado la apaga.
"""
import json
from pathlib import Path

from .config import config

MODO = 'SIMULADO'


def _registro() -> dict:
    ruta = Path(config.emisor_registro)
    try:
        return json.loads(ruta.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def consultar(campos: dict) -> dict | None:
    """Compara RUC, serie, fecha y total leídos con el registro del emisor."""
    if config.emisor_modo != 'simulado':
        return None
    ruc = (campos.get('ruc') or {}).get('valor')
    serie = (campos.get('serie') or {}).get('valor')
    if not ruc or not serie:
        return {'modo': MODO, 'consultado': False, 'texto': 'No se leyó el RUC o la serie y número: no se pudo consultar al emisor.'}
    emisor = _registro().get(ruc)
    if emisor is None:
        return {'modo': MODO, 'consultado': False, 'ruc': ruc, 'serie': serie,
                'texto': f'El RUC {ruc} no está en el registro simulado de la demo: no se pudo consultar.'}
    emitido = emisor.get('comprobantes', {}).get(serie)
    if emitido is None:
        return {'modo': MODO, 'consultado': True, 'encontrado': False, 'ruc': ruc, 'serie': serie, 'emisor': emisor.get('nombre'),
                'texto': f'{emisor.get("nombre", ruc)} no tiene registrada la boleta {serie}.'}
    diferencias = []
    fecha = (campos.get('fecha') or {}).get('valor')
    total = (campos.get('total') or {}).get('valor')
    if fecha and fecha != emitido['fecha']:
        diferencias.append({'campo': 'fecha', 'boleta': fecha, 'emisor': emitido['fecha']})
    if total is not None and abs(total - emitido['total']) > 0.009:
        diferencias.append({'campo': 'total', 'boleta': f'{total:.2f}', 'emisor': f'{emitido["total"]:.2f}'})
    if diferencias:
        texto = f'{emisor.get("nombre", ruc)} registró la boleta {serie} con ' + ' y '.join(
            f'{d["campo"]} {"S/ " if d["campo"] == "total" else ""}{d["emisor"]}' for d in diferencias) + \
            ', pero la imagen dice ' + ' y '.join(f'{"S/ " if d["campo"] == "total" else ""}{d["boleta"]}' for d in diferencias) + '.'
    else:
        texto = f'{emisor.get("nombre", ruc)} registró la boleta {serie} con la misma fecha y el mismo total.'
    return {'modo': MODO, 'consultado': True, 'encontrado': True, 'ruc': ruc, 'serie': serie, 'emisor': emisor.get('nombre'),
            'registrado': emitido, 'coincide': not diferencias, 'diferencias': diferencias, 'texto': texto}
