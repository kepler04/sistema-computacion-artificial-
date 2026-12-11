# capa4 · núcleo de análisis (v1)

Proceso de siete pasos: entrada → decodificación (RGB, DCT, QT) → módulo 1 (captura) → FFDN oficial afinada → regiones → módulo 2 (contexto, rescore) → módulo 4 (veredicto calibrado, JSON). Sin entrenamiento en línea. Especificación: documento «Capa 4 como proceso · especificación operativa v1».

## Instalar y probar (Colab o PC)
```
pip install -r requirements.txt
# copiar a modelos/: capa4_rtm_B_ffdn.pth (de Drive rtm_runs/) y, si se tiene, ffdn_tdoc_pretrained.pth
python tests/run_regresion.py tests/regresion        # 1.ª vez crea los JSON de referencia; después compara
python tests/run_aceptacion.py <imgs> <mascaras>     # conteos sobre CP-RTM / CP-20
uvicorn capa4.api:app --port 8000                    # servicio
```
Uso directo:
```python
from capa4 import Capa4
c = Capa4()                                   # carga modelo y calibración una vez
rep = c.analizar(open('doc.jpg','rb').read(), doc_id='doc-1', opciones={'modo_contexto': 'rescore', 'alpha': 0.5})
rep['decision'], rep['doc_score'], rep['regions'][:3]
```
## Docker (CPU)
```
docker build -t capa4 . && docker run -p 8000:8000 -v $PWD/modelos:/app/modelos capa4
curl -X POST localhost:8000/analizar -H 'content-type: application/json' -d '{"doc_id":"d1","image_jpeg_b64":"<base64>"}'
```
## Archivos
- `capa4/pipeline.py` (`Capa4.analizar`), `capa4/config.py`, `capa4/api.py`; los demás módulos son los de los cuadernos sin cambios.
- `config.yaml` fijos y configurables; `modelos/calibracion.json` calibrados (viaja con el checkpoint; rellenar `checkpoint_sha256`).
- `tests/run_regresion.py` (regresión + contrato), `tests/run_aceptacion.py` (aceptación).
Primera ejecución: descarga el código oficial de TDOC (commit fijado) y, si faltan, los pesos (537 MiB); requiere red.
