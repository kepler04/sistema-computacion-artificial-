"""Tickets de reclamo: llega el ticket con la boleta -> se analiza -> el revisor responde -> correo simulado."""
import random

from app import demo_tickets
from tests.imagenes import jpeg, recibo
from tests.test_flujo import _procesar_cola


def _ticket(cliente, datos=None, **extra):
    campos = {'cliente_nombre': 'Rosa Flores', 'cliente_email': 'rosa.flores@example.com',
              'motivo': 'El total no corresponde con lo que pagué', **extra}
    return cliente.post('/api/tickets', files={'archivo': ('boleta.jpg', datos or jpeg(recibo(610, 910)))}, data=campos)


def test_ticket_entra_se_analiza_y_se_responde(cliente):
    r = _ticket(cliente)
    assert r.status_code == 201, r.text
    t = r.json()
    assert t['codigo'].startswith('TK-') and t['estado'] == 'ABIERTO' and t['documento']['estado'] == 'EN_COLA'
    assert t['documento']['origen'] == 'ticket'

    # no se puede responder mientras la boleta está en análisis
    cuerpo = {'revisor': 'Ana', 'resolucion': 'NO_PROCEDE', 'dictamen': 'ALTERADO', 'region_confirmada': 0,
              'respuesta': 'Estimada Rosa: su reclamo no procede.'}
    assert cliente.post(f"/api/tickets/{t['id']}/responder", json=cuerpo).status_code == 409

    _procesar_cola()
    pendientes = cliente.get('/api/tickets', params={'estado': 'ABIERTO'}).json()
    assert any(x['id'] == t['id'] for x in pendientes['tickets'])

    r = cliente.post(f"/api/tickets/{t['id']}/responder", json=cuerpo)
    assert r.status_code == 200, r.text
    det = r.json()
    assert det['estado'] == 'RESPONDIDO' and det['resolucion'] == 'NO_PROCEDE' and det['respondido_en'].endswith('+00:00')
    assert det['correos'] == [{**det['correos'][0], 'para': 'rosa.flores@example.com', 'modo': 'SIMULADO',
                               'asunto': f"Respuesta a su reclamo {t['codigo']}",
                               'cuerpo': 'Estimada Rosa: su reclamo no procede.'}]
    # el dictamen sobre la boleta queda como revisión humana del documento, ligada al último análisis
    doc = cliente.get(f"/api/documentos/{t['documento_id']}").json()
    assert doc['revisiones'][-1]['dictamen'] == 'ALTERADO' and doc['revisiones'][-1]['region_confirmada'] == 0
    assert doc['revisiones'][-1]['analisis_id'] == doc['analisis'][-1]['id']
    eventos = [e['evento'] for e in cliente.get(f"/api/documentos/{t['documento_id']}/auditoria").json()]
    assert eventos[:2] == ['RECIBIDO', 'PREPROCESADO'] and 'TICKET_RECIBIDO' in eventos
    assert eventos[-2:] == ['REVISION', 'TICKET_RESPONDIDO']

    # no se responde dos veces y pasa al historial
    assert cliente.post(f"/api/tickets/{t['id']}/responder", json=cuerpo).status_code == 409
    historial = cliente.get('/api/tickets', params={'estado': 'RESPONDIDO'}).json()
    assert historial['tickets'][0]['id'] == t['id'] and historial['conteos']['RESPONDIDO'] >= 1


def test_ticket_validaciones(cliente):
    assert _ticket(cliente, cliente_email='no-es-correo').status_code == 422
    assert _ticket(cliente, datos=b'texto plano').status_code == 400
    t = _ticket(cliente).json()
    _procesar_cola()
    malo = {'revisor': 'Ana', 'resolucion': 'TAL_VEZ', 'respuesta': 'x'}
    assert cliente.post(f"/api/tickets/{t['id']}/responder", json=malo).status_code == 422
    assert cliente.post('/api/tickets/999999/responder', json={**malo, 'resolucion': 'PROCEDE'}).status_code == 404
    # sin dictamen también se puede responder (p. ej. pedir otra foto)
    r = cliente.post(f"/api/tickets/{t['id']}/responder",
                     json={'revisor': 'Ana', 'resolucion': 'FALTA_INFO', 'respuesta': 'Envíenos una foto nítida.'})
    assert r.status_code == 200 and r.json()['revision_id'] is None


def test_busqueda_de_tickets(cliente):
    _ticket(cliente, cliente_nombre='Teodoro Unico')
    encontrados = cliente.get('/api/tickets', params={'q': 'teodoro'}).json()['tickets']
    assert [x['cliente_nombre'] for x in encontrados] == ['Teodoro Unico']
    _procesar_cola()


def test_boletas_de_demostracion_todos_los_tipos():
    rng = random.Random(1)
    for tipo in demo_tickets.MOTIVOS:
        b = demo_tickets.generar(rng, tipo)
        assert b['datos'][:2] == b'\xff\xd8' and b['motivo']
        assert bool(b['regiones']) == (tipo != 'autentica'), tipo                 # máscara vacía solo si auténtica
        assert b['afecta_contenido'] == (tipo not in ('autentica', 'minima')), tipo
        assert b['mascara'].getbbox() is not None or tipo == 'autentica'


def test_simulada_marca_las_zonas_alteradas_de_la_demo(cliente, monkeypatch):
    import dataclasses
    from pathlib import Path
    from app import capa3_preproceso
    # con el límite real (4000 px) la boleta llega intacta a la Capa 4; el MAX_LADO=1000 de las pruebas la reduciría
    monkeypatch.setattr(capa3_preproceso, 'config', dataclasses.replace(capa3_preproceso.config, max_lado=4000))
    import os
    demo = Path(os.environ['CAPA4_SIM_VERDAD']).parent     # la misma ruta que lee la Capa 4 simulada
    rng = random.Random(4)
    alterada, autentica = demo_tickets.generar(rng, 'total'), demo_tickets.generar(rng, 'autentica')
    demo_tickets.guardar(alterada, '001_total', demo)
    demo_tickets.guardar(autentica, 'good_002_autentica', demo)
    ids = [_ticket(cliente, datos=b['datos']).json()['documento_id'] for b in (alterada, autentica)]
    _procesar_cola()
    an_alt = cliente.get(f'/api/documentos/{ids[0]}').json()['analisis'][-1]['informe']
    an_aut = cliente.get(f'/api/documentos/{ids[1]}').json()['analisis'][-1]['informe']
    assert an_alt['decision'] == 'REVISAR' and an_alt['regions'][0]['bbox'] == alterada['regiones'][0]
    assert an_aut['decision'] == 'SIN_EVIDENCIA'


def test_lectura_de_regiones_y_vistas_de_verificacion(cliente, monkeypatch):
    import dataclasses
    import io
    import os
    from pathlib import Path
    from PIL import Image
    from app import capa3_preproceso
    monkeypatch.setattr(capa3_preproceso, 'config', dataclasses.replace(capa3_preproceso.config, max_lado=4000))
    demo = Path(os.environ['CAPA4_SIM_VERDAD']).parent
    rng = random.Random(7)
    total, minima = demo_tickets.generar(rng, 'total'), demo_tickets.generar(rng, 'minima')
    demo_tickets.guardar(total, '101_total', demo)
    demo_tickets.guardar(minima, '102_minima', demo)
    ids = [_ticket(cliente, datos=b['datos']).json()['documento_id'] for b in (total, minima)]
    _procesar_cola()
    d_total, d_minima = (cliente.get(f'/api/documentos/{i}').json() for i in ids)
    # el total reescrito cae sobre texto; la mancha borrada, sobre papel en blanco
    assert d_total['lectura'][0]['sobre_texto'] is True
    assert d_minima['lectura'][0]['sobre_texto'] is False
    assert d_total['lectura'][0]['zona'].startswith('parte ')
    for tipo in ('ela', 'ruido'):
        r = cliente.get(f'/api/documentos/{ids[0]}/vista/{tipo}')
        assert r.status_code == 200 and r.headers['content-type'] == 'image/png'
        assert Image.open(io.BytesIO(r.content)).size == (d_total['ancho'], d_total['alto'])
    assert cliente.get(f'/api/documentos/{ids[0]}/vista/otra').status_code == 404
