"""Flujo completo: subir -> cola -> Capa 4 (simulada) -> persistencia -> bandeja -> revisión -> auditoría."""
import hashlib
from app import worker
from app.models import ANALIZADO
from tests.imagenes import jpeg, png, recibo


def _subir(cliente, datos, nombre='r.jpg', **form):
    return cliente.post('/api/documentos', files={'archivo': (nombre, datos)}, data=form)


def _procesar_cola():
    while (i := worker._tomar_siguiente()) is not None:
        worker.procesar(i)


def test_flujo_completo(cliente):
    b = jpeg(recibo(color=(250, 248, 240)))
    r = _subir(cliente, b, sha256_captura=hashlib.sha256(b).hexdigest(), alpha='0.9')
    assert r.status_code == 201, r.text
    d = r.json()
    assert d['estado'] == 'EN_COLA' and d['doc_id'].startswith('CP-') and d['opciones']['alpha'] == 0.7
    assert d['sha256_jpeg'] == d['sha256_original']               # JPEG sin cambios

    _procesar_cola()
    det = cliente.get(f"/api/documentos/{d['id']}").json()
    assert det['estado'] == ANALIZADO
    an = det['analisis'][-1]
    assert an['decision'] in ('REVISAR', 'SIN_EVIDENCIA') and an['informe']['final_decision'] == 'HUMANA'
    assert 'mascara_png_b64' not in an['informe']                 # la máscara va a archivo, no al JSON
    assert cliente.get(f"/api/documentos/{d['id']}/imagen").content == b
    assert cliente.get(f"/api/documentos/{d['id']}/mascara").content[:4] == b'\x89PNG'

    rv = cliente.post(f"/api/documentos/{d['id']}/revision", json={'revisor': 'Ana', 'dictamen': 'SIN_ALTERACION'})
    assert rv.status_code == 201
    eventos = [e['evento'] for e in cliente.get(f"/api/documentos/{d['id']}/auditoria").json()]
    assert eventos == ['RECIBIDO', 'PREPROCESADO', 'ENVIADO_CAPA4', 'ANALIZADO', 'REVISION']

    lista = cliente.get('/api/documentos').json()
    assert any(x['id'] == d['id'] and x['ultima_revision']['dictamen'] == 'SIN_ALTERACION' for x in lista['documentos'])


def test_png_y_reanalisis(cliente):
    r = _subir(cliente, png(recibo()), nombre='r.png', modo_contexto='filter')
    d = r.json()
    assert d['preproceso']['recomprimido'] and d['sha256_jpeg'] != d['sha256_original']
    _procesar_cola()
    r2 = cliente.post(f"/api/documentos/{d['id']}/reanalizar", json={'modo_contexto': 'rescore', 'alpha': 0.3})
    assert r2.json()['estado'] == 'EN_COLA'
    _procesar_cola()
    det = cliente.get(f"/api/documentos/{d['id']}").json()
    assert len(det['analisis']) == 2 and det['analisis'][-1]['informe']['context_module']['mode'] == 'rescore'


def test_rechazos_de_ingesta(cliente):
    b = jpeg(recibo())
    assert _subir(cliente, b, sha256_captura='0' * 64).json()['detail']['codigo'] == 'HASH_NO_COINCIDE'
    assert _subir(cliente, b'texto', nombre='x.txt').status_code == 400
    assert cliente.post('/api/documentos/999999/revision', json={'revisor': 'a', 'dictamen': 'ALTERADO'}).status_code == 404


def test_capa4_caida_reintenta_y_marca_error(cliente, monkeypatch):
    from app import capa4_cliente
    def caida(*a, **k): raise capa4_cliente.ErrorServicio('conexión rechazada')
    monkeypatch.setattr(capa4_cliente, 'analizar', caida)
    d = _subir(cliente, jpeg(recibo(500, 700))).json()
    _procesar_cola()                                              # 3 intentos y queda en ERROR
    det = cliente.get(f"/api/documentos/{d['id']}").json()
    assert det['estado'] == 'ERROR' and det['intentos'] == 3 and det['ultimo_error']['codigo'] == 'ERROR_SERVICIO'


def test_estadisticas_y_salud(cliente):
    e = cliente.get('/api/estadisticas').json()
    assert e['total'] >= 3
    s = cliente.get('/api/salud').json()
    assert s['backend']['ok'] is True and 'capa4' in s


def test_fallo_inesperado_no_deja_el_documento_analizando(cliente, monkeypatch):
    from app import capa1_2_ingesta
    d = _subir(cliente, jpeg(recibo(520, 720))).json()
    def roto(rel): raise FileNotFoundError(rel)                  # p. ej. el JPEG desapareció del almacén
    monkeypatch.setattr(capa1_2_ingesta, 'leer', roto)
    while (i := worker._tomar_siguiente()) is not None:          # lo mismo que hace bucle() con cada documento
        try:
            worker.procesar(i)
        except Exception as e:
            worker.fallo_inesperado(i, e)
    det = cliente.get(f"/api/documentos/{d['id']}").json()
    assert det['estado'] == 'ERROR' and det['intentos'] == 3 and det['ultimo_error']['codigo'] == 'ERROR_INTERNO'


def test_interrumpido_sin_intentos_no_vuelve_a_la_cola(cliente):
    from app.db import sesion
    from app.models import Documento
    a = _subir(cliente, jpeg(recibo(530, 730))).json()['id']
    b = _subir(cliente, jpeg(recibo(540, 740))).json()['id']
    with sesion() as db:                                          # simula una caída a mitad de análisis
        db.get(Documento, a).estado, db.get(Documento, a).intentos = 'ANALIZANDO', 3
        db.get(Documento, b).estado, db.get(Documento, b).intentos = 'ANALIZANDO', 1
    assert worker.recuperar_interrumpidos() == 2
    assert cliente.get(f'/api/documentos/{a}').json()['estado'] == 'ERROR'
    assert cliente.get(f'/api/documentos/{b}').json()['estado'] == 'EN_COLA'
    _procesar_cola()


def test_fechas_llevan_zona_utc(cliente):
    docs = cliente.get('/api/documentos').json()['documentos']
    assert docs and all(x['creado_en'].endswith('+00:00') for x in docs)
