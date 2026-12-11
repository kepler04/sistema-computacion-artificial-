"""Descarga fuentes fijadas; registra el único cambio de dependencia de FPN."""
import hashlib, json, pathlib, urllib.request

TDOC_COMMIT = 'c1597c96031786c7261f57bba113ace3010a3b54'
FILES = ('convnextv2.py', 'fph.py', 'timm_backbone.py', 'dwt_fpn.py')
EXPECTED = {'convnextv2.py': 'd324288e31fc5aced15502b373791b1214b43df9d850c3810c5f13b41e416a80', 'fph.py': '9431c57f5184708db4df60f7a179b8e03155e23ef2c897a2ce75f04d482c0646', 'timm_backbone.py': 'cc5e0c1e3cf47f0f4dfc173beed54983a5256fbfce0a9b07263a9073adacdfd4', 'dwt_fpn.py': '62b91d4ad13727ab64ece4642e26f55625cdb35bffe6f4080275d714756237ba'}

def prepare_vendor(folder):
    """Guarda los bloques oficiales y sustituye solamente el import de FPN."""
    folder = pathlib.Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder/'__init__.py').write_text('')
    hashes = {}
    for name in FILES:
        url = f'https://raw.githubusercontent.com/Mohamed-Dhouib/TDOC/{TDOC_COMMIT}/training/models/ffdn/{name}'
        raw_path = folder / (name+'.upstream')
        if raw_path.is_file():
            raw = raw_path.read_bytes()
        else:
            raw = urllib.request.urlopen(url, timeout=40).read()
        if hashlib.sha256(raw).hexdigest() != EXPECTED[name]:
            raise RuntimeError(f'La fuente fijada cambió: {name}')
        raw_path.write_bytes(raw)
        text = raw.decode('utf-8').replace('\r\n', '\n')
        original = 'from mmseg.models.necks.fpn import FPN  # type: ignore[import]'
        if name == 'dwt_fpn.py':
            if text.count(original) != 1:
                raise RuntimeError('La fuente FFDN cambió; revisar compatibilidad antes de continuar.')
            text = text.replace(original, 'from p24_compat import FPN  # misma configuración, PyTorch portable')
        (folder/name).write_text(text)
        hashes[name] = {'url': url, 'upstream_sha256': hashlib.sha256(raw).hexdigest(),
                        'local_sha256': hashlib.sha256(text.encode()).hexdigest(), 'patched_import': name == 'dwt_fpn.py'}
    return hashes

if __name__ == '__main__':
    print(json.dumps(prepare_vendor(pathlib.Path(__file__).parent/'p24_ffdn'), indent=2))
