"""Comprobaciones independientes de la Capa 4: lectura del texto, cuentas, consulta al emisor, calidad JPEG,
calibración con los dictámenes y la herramienta que mide a la Capa 4."""
import dataclasses
import io
import os
import random
from pathlib import Path

import pytest
from PIL import Image

from app import capa3_preproceso, demo_tickets, lectura_texto, verificacion
from tests.test_flujo import _procesar_cola
from tests.test_tickets import _ticket

DEMO_TMP = Path(os.environ['CAPA4_SIM_VERDAD']).parent


def _ln(texto, x, y, w=60, h=20):
    return {'texto': texto, 'caja': [x, y, w, h], 'conf': 0.99}


BOLETA = [_ln('RUC20512345671', 300, 70), _ln('B003-00012345', 300, 140), _ln('FECHA:21/11/2026', 40, 190),
          _ln('CANT DESCRIPCION', 40, 280), _ln('IMPORTE', 650, 280),
          _ln('1', 40, 320, 10), _ln('ARROZ COSTEÑO 5KG', 85, 320), _ln('29.90', 677, 320),
          _ln('2', 40, 356, 10), _ln('ACEITE PRIMOR 1L', 85, 356), _ln('25.00', 677, 356),
          _ln('OP.GRAVADA', 36, 630), _ln('46.53', 666, 630), _ln('IGV18%', 36, 666), _ln('8.37', 676, 666),
          _ln('TOTAL S/', 38, 707), _ln('54.90', 636, 707)]


def test_campos_y_cuentas_de_una_boleta():
    c = lectura_texto.campos(BOLETA)
    assert c['ruc']['valor'] == '20512345671' and c['serie']['valor'] == 'B003-00012345' and c['fecha']['valor'] == '21/11/2026'
    assert [(i['cantidad'], i['descripcion'], i['importe']) for i in c['items']] == [(1, 'ARROZ COSTEÑO 5KG', 29.9), (2, 'ACEITE PRIMOR 1L', 25.0)]
    assert (c['gravada']['valor'], c['igv']['valor'], c['total']['valor']) == (46.53, 8.37, 54.9)
    assert all(r['ok'] for r in lectura_texto.cuentas(c))
    # el total inflado deja de cuadrar con los productos y con op. gravada + IGV
    inflado = [dict(l, texto='154.90') if l['texto'] == '54.90' else l for l in BOLETA]
    reglas = {r['regla']: r['ok'] for r in lectura_texto.cuentas(lectura_texto.campos(inflado))}
    assert reglas == {'suma_items': False, 'gravada_mas_igv': False, 'igv_18': True}
    # qué dato hay bajo una región
    assert lectura_texto.campos_en([630, 700, 70, 30], c) == ['el TOTAL (54.90)']
    assert lectura_texto.campos_en([670, 315, 70, 26], c) == ['el importe de ARROZ COSTEÑO 5KG (29.90)']


def test_calidad_jpeg_se_estima_de_la_tabla_de_cuantizacion():
    img = Image.new('RGB', (64, 64), 'white')
    for q in (70, 85, 95):
        b = io.BytesIO(); img.save(b, 'JPEG', quality=q)
        assert verificacion.calidad_jpeg(Image.open(b)) == q
    b = io.BytesIO(); img.save(b, 'PNG')
    assert verificacion.calidad_jpeg(Image.open(b)) is None


@pytest.mark.skipif(not lectura_texto.disponible(), reason='rapidocr_onnxruntime no está instalado')
def test_lector_cuentas_y_emisor_de_punta_a_punta(cliente, monkeypatch):
    from app import lector
    monkeypatch.setattr(capa3_preproceso, 'config', dataclasses.replace(capa3_preproceso.config, max_lado=4000))
    bol = demo_tickets.generar(random.Random(21), 'total', 'web')
    demo_tickets.guardar(bol, '201_total', DEMO_TMP)          # también la registra en el emisor simulado
    doc_id = _ticket(cliente, datos=bol['datos']).json()['documento_id']
    _procesar_cola()
    assert cliente.get(f'/api/documentos/{doc_id}').json()['texto']['estado'] == 'NO_DISPONIBLE'   # OCR_ACTIVO=0 en pruebas
    while (siguiente := lector._siguiente()) is not None:
        assert lector.leer_documento(siguiente) == 'LISTA'
    d = cliente.get(f'/api/documentos/{doc_id}').json()
    t = d['texto']
    assert t['estado'] == 'LISTA' and t['campos']['ruc']['valor'] == bol['emitida']['ruc']
    assert not all(r['ok'] for r in t['cuentas'])                          # el total no cuadra
    assert t['emisor']['encontrado'] and not t['emisor']['coincide']
    assert t['emisor']['diferencias'][0]['campo'] == 'total'
    assert t['emisor']['diferencias'][0]['emisor'] == f"{bol['emitida']['total']:.2f}"
    assert any(x.startswith('el TOTAL') for x in d['lectura'][0]['datos'])    # la zona cae sobre el total
    assert d['calidad_jpeg'] in range(84, 92)


def test_calibracion_con_los_dictamenes(cliente):
    from tests.imagenes import jpeg, recibo
    ids = []
    for k in range(3):
        ids.append(_ticket(cliente, datos=jpeg(recibo(600 + k, 900))).json())
    _procesar_cola()
    for t, dictamen in zip(ids, ('ALTERADO', 'SIN_ALTERACION', 'NO_CONCLUYENTE')):
        r = cliente.post(f"/api/tickets/{t['id']}/responder", json={'revisor': 'Ana', 'resolucion': 'FALTA_INFO',
                                                                    'dictamen': dictamen, 'respuesta': 'x'})
        assert r.status_code == 200, r.text
    cal = cliente.get('/api/calibracion').json()
    m = cal['modelos'][0]
    assert m['model_version'].startswith('SIMULADA') and m['n_alteradas'] >= 1 and m['n_sin_alteracion'] >= 1
    assert len(m['curva']) == 50 and any('SIMULADA' in a for a in m['avisos']) and any('Muestra chica' in a for a in m['avisos'])
    csv = cliente.get('/api/calibracion.csv')
    assert csv.status_code == 200 and csv.text.splitlines()[0].startswith('documento,sha256_jpeg,model_version,doc_score')


def test_medir_capa4_con_la_simulada(capa4_sim, monkeypatch, tmp_path):
    from app import medir_capa4
    rng = random.Random(5)
    for nombre, tipo in (('301_precio', 'precio'), ('good_302_autentica', 'autentica')):
        demo_tickets.guardar(demo_tickets.generar(rng, tipo), nombre, DEMO_TMP)   # la carpeta que lee la simulada
    monkeypatch.setattr(medir_capa4.httpx, 'Client', lambda **kw: capa4_sim)
    # medir pasa cada boleta por la Capa 3 como el sistema; con el límite real (4000 px) llegan intactas
    monkeypatch.setattr(capa3_preproceso, 'config', dataclasses.replace(capa3_preproceso.config, max_lado=4000))
    res = medir_capa4.medir('', DEMO_TMP, tmp_path / 'medicion')
    assert res['por_tipo']['precio'] == {**res['por_tipo']['precio'], 'n': 1, 'a_revision': 1, 'principal_acierta': 1}
    assert res['por_tipo']['autentica']['a_revision'] == 0
    assert res['por_tipo']['precio']['iou_medio'] > 0.3
    assert (tmp_path / 'medicion' / 'detalle.csv').exists()
