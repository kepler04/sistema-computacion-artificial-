import importlib.util, os, sys, tempfile
_tmp = tempfile.mkdtemp(prefix='sistema_test_')
os.environ['DATABASE_URL'] = f"sqlite:///{_tmp}/test.db"
os.environ['ALMACEN_DIR'] = os.path.join(_tmp, 'almacen')
os.environ['WORKER_ACTIVO'] = '0'
os.environ['OCR_ACTIVO'] = '0'             # las pruebas leen el texto a mano (lector.leer_documento)
os.environ['EMISOR_REGISTRO'] = os.path.join(_tmp, 'demo', 'registro_emisor.json')
os.environ['MAX_LADO'] = '1000'          # para probar la reducción con imágenes pequeñas
os.environ['CAPA4_SIM_VERDAD'] = os.path.join(_tmp, 'demo', 'verdad.json')   # verdad de la demo aislada
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from fastapi.testclient import TestClient


def _simulada():
    ruta = os.path.join(os.path.dirname(__file__), '..', '..', 'capa4_simulada', 'app.py')
    spec = importlib.util.spec_from_file_location('capa4_simulada', ruta)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return TestClient(mod.app)


@pytest.fixture(scope='session')
def capa4_sim():
    return _simulada()


@pytest.fixture(scope='session')
def cliente(capa4_sim):
    from app import capa4_cliente, worker
    from app.main import app
    worker.time.sleep = lambda s: None          # sin esperas de reintento en las pruebas

    def analizar(doc_id, jpeg, sha, opciones, pre):
        import base64
        r = capa4_sim.post('/analizar', json={'doc_id': doc_id, 'image_jpeg_b64': base64.b64encode(jpeg).decode(),
                                              'sha256_original': sha, 'opciones': opciones, 'devolver_mascara': True})
        return r.json()
    capa4_cliente.analizar = analizar
    with TestClient(app) as c:
        yield c
