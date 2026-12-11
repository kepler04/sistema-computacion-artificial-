# Sistema de localización de alteraciones en comprobantes

Las seis capas del proyecto alrededor del núcleo de análisis (`capa4/`, el paquete `capa4_v1.zip` sin cambios):

| Capa | Qué hace | Dónde |
|---|---|---|
| 1 · Captura | La web toma el archivo o la foto de la cámara y calcula su SHA-256 en el navegador | `frontend/src/componentes/Subir.jsx` |
| 2 · Ingesta | Recalcula el hash y rechaza si no coincide, identifica el formato por su firma y guarda el original intacto | `backend/app/capa1_2_ingesta.py` |
| 3 · Preproceso | PNG, PDF, WEBP o TIFF pasan a JPEG 95; reduce si el lado supera 4 000 px; endereza según EXIF. **Un JPEG válido se envía con sus bytes originales** para no borrar la evidencia de compresión | `backend/app/capa3_preproceso.py` |
| 4 · Análisis | FFDN afinada, contexto y veredicto calibrado (servicio aparte) | `capa4/` (real) o `capa4_simulada/` (desarrollo) |
| 5 · Persistencia | PostgreSQL: documentos, análisis con el JSON completo y su `model_version`, máscaras PNG, dictámenes y auditoría | `backend/app/models.py`, `capa5_persistencia.py` |
| 6 · Presentación | Web del revisor: tickets de reclamo, bandeja, imagen con las regiones marcadas, dictamen y respuesta al cliente | `frontend/` |

La Capa 4 atiende una petición a la vez, así que la ingesta deja cada documento **en cola** y un consumidor (`backend/app/worker.py`) lo envía. Si la Capa 4 se cae, el documento se reintenta 3 veces y luego queda como «no analizable».

## Estado al 10-dic-2026

- **La Capa 4 REAL funciona:** FFDN oficial afinada en RTM (`capa4_rtm_B_ffdn.pth`), en GPU (RTX 3050, ~1-2 s por documento), con los coeficientes DCT reales del archivo (`jpeglib` + `capa4_compat/jpegio.py`). La simulada queda solo para desarrollo.
- **Medición con el modelo real** (umbral 0,895, sin falsas alarmas en ninguna de las auténticas medidas):

  | Conjunto | Alteradas a revisión | Auténticas marcadas |
  |---|---|---|
  | Originales RTM/AIForge (`dataset_original/`) | 19 de 35 (54 %) | 0 de 5 |
  | Dataset ligero, recomprimido a JPEG 82 (`dataset_prueba/`) | 6 de 55 | 0 de 5 |
  | Boletas falsificadas (`app.boletas_fraude`) | 24 de 63 | 0 de 6 |

  Recomprimir o reescalar borra las huellas que mira el modelo. Detecta sobre todo cuando la imagen editada se guarda con más calidad que la original (foto de WhatsApp o JPEG 80 editada y guardada a 95). Un cambio de cantidad no lo detectó nunca (0 de 9). Ahí ayudan las cuentas y la consulta al emisor.
- **Informe de auditoría técnica** al subir un comprobante. Incluye la red FFDN **nivel por nivel** (sección 4) y la comparación con la máscara de referencia (F1 e IoU).
- **Documentos para probar:**
  - `docs_de_prueba/`: 12 de datasets reales.
  - `docs_de_prueba/boletas_fraude/`: 17 boletas falsificadas de tiendas inventadas.
  - Cada carpeta trae su `RESPUESTAS.txt` y sus máscaras.
- **Simulado:** la consulta al emisor (la real sería SUNAT) y el correo de respuesta de los tickets (no se envía).

## Llevarlo a otra PC (desde el zip)

La guía paso a paso está en **`GUIA_DE_INSTALACION.md`**, y la del link para compartir en **`GUIA_DEL_TUNEL.md`**.

El zip trae:
- los dos pesos del modelo en `capa4/modelos/` (2 × 537 MB);
- el código oficial de TDOC.

No trae `node_modules` ni la base de datos: arranca vacía y se crea sola en `backend/datos/`.

El repositorio de GitHub no trae los pesos: van en sus Releases.

1. Descomprime donde quieras. Evita rutas lentas, como un disco de red o un USB.
2. Ten instalados **Python 3.11 o 3.12 de 64 bits** y **Node 20 o superior**. Para la GPU necesitas también el controlador de NVIDIA.
3. Desde `sistema/`, una sola vez (necesita internet para los paquetes; torch con CUDA pesa unos 2,5 GB):
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\instalar_en_pc_nueva.ps1
   ```
   Al final debe decir `GPU: True` y `Pesos del modelo: ok`.
4. Para arrancar todo:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\servir_para_companeros.ps1
   ```
   - El sistema queda en http://127.0.0.1:4173.
   - Si `cloudflared` está instalado, el script también saca el link para el equipo, que será otro distinto.
   - La primera carga del modelo tarda unos 20 s.

## Capa 4 real en esta PC (Windows)

- Necesita `capa4/modelos/capa4_rtm_B_ffdn.pth` (Drive del equipo, `rtm_runs/`), torch con CUDA y `pip install -r capa4/requirements.txt`. `jpegio` no tiene versión para Windows: quítalo de la lista e instala `jpeglib` en su lugar.
- **`capa4_compat/jpegio.py`** es un adaptador sobre `jpeglib`: le da a la Capa 4 los coeficientes DCT reales del archivo sin modificar su paquete. Solo actúa si esa carpeta está en `PYTHONPATH` del proceso de la Capa 4, como lo hace `servir_para_companeros.ps1`. Se comprobó que coincide al 100 % con la DCT calculada a mano. Sin el adaptador, la Capa 4 aproxima los coeficientes y lo declara con `dct_aproximada: true`.
- Los pesos TDOC (537 MiB) y el código oficial de TDOC (`capa4/modelos/p24_ffdn/`) ya vienen en el zip. Si faltaran, la Capa 4 los baja la primera vez de Drive y GitHub. Si Python falla con `CERTIFICATE_VERIFY_FAILED`, arranca esa primera vez con los certificados de `certifi`.
- Las dependencias para Windows están en `capa4_compat/requirements-windows.txt`, con `numpy==1.26.4` y la rueda de `jpeglib` en `capa4_compat/ruedas/`. Las instala `instalar_en_pc_nueva.ps1`.
- Para arrancarla a mano, desde `capa4/`:
  ```powershell
  $env:PYTHONPATH = "..\capa4_compat"; python -m uvicorn capa4_inspeccion:app --host 127.0.0.1 --port 8000
  ```
  Precaliéntala con `curl http://127.0.0.1:8000/version` **antes** de arrancar el backend.
- **`capa4_compat/capa4_inspeccion.py`** sirve el mismo servicio de la Capa 4 (importa `capa4.api` sin cambiarlo) y le añade:
  - `POST /inspeccionar`: repite el análisis con las mismas funciones, pesos y umbrales, y devuelve cada nivel interno de FFDN: captura, entradas (RGB normalizado, DCT, QT), mosaicos, mapa de probabilidad, máscaras, contexto, regiones, tiempos y memoria de GPU. Si recibe una máscara de referencia, calcula también F1, IoU, precisión y recobrado. No cambia el veredicto.
  - Un cerrojo que atiende de una en una las peticiones que usan la GPU. Así se evita la carga doble del modelo.
- Para medirla: `python -m app.medir_capa4 --carpeta ../dataset_prueba --salida ../dataset_prueba_medicion` (lee el `MANIFIESTO*.csv` del dataset del equipo). Cada imagen pasa antes por la Capa 3, igual que en el sistema: un JPEG va intacto y un PNG se convierte a JPEG 95. Mide con los originales (`../dataset_original`): la versión ligera está recomprimida y da resultados mucho peores.

## Informe de auditoría técnica

Al subir un comprobante («Subir comprobante») se abre su **informe de auditoría técnica**, que se completa en vivo. Muestra:
- cada capa del sistema con su hora y su duración;
- la cadena de custodia, con los hashes;
- lo que encontró la IA: puntuación frente al umbral, zonas marcadas y mapa de píxeles;
- las pruebas complementarias: nivel de error, ruido, compresión, OCR, cuentas y emisor;
- la conclusión con una recomendación (con indicios fuertes: «considerar la anulación»; la decide el revisor);
- el registro de eventos.

Se imprime o se guarda en PDF con el botón de arriba. Para probarlo hay documentos en `docs_de_prueba/`, con lo que debería salir en `RESPUESTAS.txt`.

La sección 4, «Procesamiento interno de la red FFDN», muestra la red nivel por nivel (pide `GET /api/documentos/{id}/inspeccion`, que se guarda en `almacen/inspeccion/<sha256_jpeg>/`):
- 4.1 captura;
- 4.2 entradas que recibe FFDN;
- 4.3 mosaicos y contexto;
- 4.4 mapa, máscaras y regiones;
- 4.5 resumen de la inferencia;
- 4.6 tiempos;
- 4.7 comparación con una máscara de referencia (se sube desde el informe; las de `docs_de_prueba/**/respuestas_mascaras/` sirven).

Solo existe con la Capa 4 real servida con `capa4_inspeccion:app`.

## Compartir con el equipo por un link (desde esta PC)

Para que otros lo prueben desde su casa sin instalar nada, esta PC sirve el sistema por un túnel rápido de Cloudflare (sin cuenta y sin abrir puertos). Hace falta `cloudflared` una vez (`winget install --id Cloudflare.cloudflared`). Luego:
```powershell
powershell -ExecutionPolicy Bypass -File .\servir_para_companeros.ps1
```
El script levanta lo que no esté corriendo (Capa 4 en 8000, backend en 8080 y la web compilada en 4173, todo solo en `127.0.0.1`), abre el túnel y muestra el link `https://….trycloudflare.com`, que además copia al portapapeles. Mientras la ventana esté abierta la PC no se suspende; Ctrl+C cierra el túnel y el link deja de existir. Cada vez que se abre, el link es otro. Si están `capa4/modelos/capa4_rtm_B_ffdn.pth` y torch, el script arranca la Capa 4 REAL y la precalienta antes del backend; si falta alguno, avisa en rojo y usa la simulada. No hay inicio de sesión: cualquiera con el link puede ver y responder tickets, así que pásalo solo al equipo.

## Tickets de reclamo (el escenario de la demo)

Un cliente reclama (cobro mal hecho, monto que no corresponde, garantía…) y adjunta la foto de su boleta. El ticket **llega solo** al sistema por `POST /api/tickets`, que hace de canal del cliente: el revisor no crea tickets. La boleta pasa por las capas 1-4 como cualquier documento.

El revisor abre la sección **Tickets de reclamo**, atiende los pendientes por orden de llegada y, para cada uno:
1. Mira la boleta con las zonas sospechosas y dictamina: alterada, sin alteración o no concluyente.
2. Decide si el reclamo **procede**, **no procede** (boleta adulterada: el cliente no tiene derecho a reclamar con ella) o si **falta información** (otra foto). Una alteración mínima que no cambia el contenido puede no quitarle la razón al cliente: la decisión es suya.
3. Revisa el mensaje (se carga una plantilla según la resolución) y pulsa **Responder y enviar correo**. El ticket pasa a **Atendidos** (el historial) y aparece el botón al siguiente pendiente.

El correo es **simulado**: se guarda tal como saldría (para, asunto, texto) en la tabla `correos` y se muestra en el ticket, pero no se envía. El dictamen queda además como revisión del documento, con su auditoría. El revisor puede seguir subiendo documentos sueltos en la sección **Documentos**.

Para preparar la demo, con el backend en marcha:
```powershell
cd backend
python -m app.demo_tickets                             # 12 tickets con boletas sintéticas (mezcla de abajo)
python -m app.demo_tickets -n 20 --semilla 3           # más tickets, otra tanda
python -m app.demo_tickets --tipos total,empalme -n 4  # solo ciertos tipos
python -m app.demo_tickets --carpeta C:\ruta\fotos     # fotos reales (por ejemplo, alteradas de RTM)
```
Las boletas sintéticas imitan fotos de boletas térmicas de cinco tiendas y traen alteraciones como las de RTM:

| Tipo | Qué se hizo | ¿Cambia el contenido? |
|---|---|---|
| `total`, `fecha`, `precio`, `cantidad` | se tapó el dato y se escribió otro encima | sí |
| `copia_digito` | un dígito del total se reemplazó por otro copiado de la misma boleta (copiar-mover) | sí |
| `empalme` | el total se pegó desde otra boleta, con otro papel y otra compresión | sí |
| `linea_agregada` | se añadió un producto en el hueco antes del total y se subió el total | sí |
| `minima` | se borró una mancha del papel: hay retoque, pero el contenido no cambia (el reclamo puede proceder) | no |
| `autentica` | sin alterar | — |

**Comprobaciones independientes de la Capa 4.** Cada boleta se verifica también por otras vías, y el resumen para el revisor las junta:
- **Lectura del texto (OCR):** un hilo del backend lee cada boleta con RapidOCR (en CPU, unos 3-6 s, sin instalar nada aparte de `pip install -r requirements.txt`) y reconoce RUC, serie, fecha, productos, op. gravada, IGV y total. Así el resumen dice qué dato hay bajo cada zona: «cae sobre el TOTAL (600.13)».
- **Cuentas:** que los productos sumen el total, que op. gravada + IGV = total y que el IGV sea el 18 %. Delatan cambios de total, precio o líneas aunque el detector falle; un cambio de fecha o de cantidad no altera las sumas.
- **Consulta al emisor (SIMULADA):** compara RUC, serie, fecha y total con lo que la tienda declaró. En la demo es un registro que escribe `demo_tickets` (`demo/registro_emisor.json`); la real sería la consulta de validez de comprobantes de SUNAT, que pide credenciales y red. `EMISOR_MODO=desactivado` la apaga.
- **Calidad JPEG:** se estima de la tabla de cuantización del archivo. Bajo 80 avisa que la foto se recomprimió (WhatsApp lo hace) y sugiere pedir el original; la plantilla «Falta información» lo pide.
- **Calibración** (pestaña de la web): compara el umbral de la Capa 4 con los dictámenes de los revisores, por `model_version`, sugiere un umbral con ≤ 5 % de falsas alarmas y exporta los datos en CSV para el equipo de la Capa 4. No cambia su umbral.

**Medir a la Capa 4** sobre las boletas de la demo (aciertos por tipo de alteración, falsas alarmas, zona principal, IoU y F1 por píxel, otros umbrales):
```powershell
cd backend
python -m app.medir_capa4
```
Habla con la Capa 4 por HTTP (`CAPA4_URL`), así que mide la real o la simulada; con la simulada los números no significan nada (lee `verdad.json`) y lo avisa. Deja el detalle en `demo/medicion/`.

**Ayudas para verificar a mano.** En el detalle de cada documento, además de la Capa 4, el revisor tiene:
- un **resumen en palabras** de lo encontrado (puntuación frente al umbral, cuántas zonas, si caen sobre texto impreso o sobre papel en blanco, dónde están y cuáles son débiles);
- **«Ver como»**: la foto, el **nivel de error JPEG (ELA)** o el **ruido local** (un parche tapado con un editor sale como bloque oscuro);
- una **lupa** con la zona elegida de cerca, en la vista que esté activa.

Se calculan en el backend (`app/verificacion.py`) sobre el mismo JPEG que analizó la Capa 4. No cambian el veredicto y no lo revelan todo: sin OCR el sistema no sabe *qué* dato hay bajo una zona, solo si hay texto.

El motivo del cliente corresponde a lo alterado (por ejemplo, pide el reembolso del total inflado). Cada boleta queda en `demo/boletas/`, con su máscara en `demo/mascaras/` (las auténticas empiezan por `good_`, como en RTM, para `capa4/tests/run_aceptacion.py`). `demo/verdad.json` registra por SHA-256 qué se alteró y dónde. La **Capa 4 simulada** lo lee para marcar las zonas que de verdad se alteraron en estas boletas; con cualquier otra imagen sigue inventando zonas. Con la Capa 4 real, las cajas las pone el modelo.

Los clientes son inventados y sus correos usan `example.com`, un dominio reservado para ejemplos.

## Arrancar en desarrollo (sin Docker)

Requisitos: Python 3.11 o superior y Node 20 o superior. Hay que abrir tres terminales.

```powershell
pip install -r backend/requirements-dev.txt -r capa4_simulada/requirements.txt
cd frontend; npm install; cd ..
```

1. **Capa 4.** Para desarrollar, usa la simulada (resultados inventados, la web lo avisa en amarillo):
   ```powershell
   cd capa4_simulada; python -m uvicorn app:app --port 8000
   ```
   Para la real con tu GPU, copia `capa4_rtm_B_ffdn.pth` (está en Drive, en `rtm_runs/`) a `capa4/modelos/`. **Comprueba que está ahí:** si falta, la Capa 4 analiza igual con los pesos sin afinar y no avisa.

   En Windows, `pip install torch` instala la versión **sin CUDA**. Instala primero torch desde el índice de PyTorch y después el resto:
   ```powershell
   cd capa4
   pip install torch torchvision --index-url https://download.pytorch.org/whl/cu126
   pip install -r requirements.txt
   python -c "import torch; print(torch.cuda.is_available())"   # debe decir True
   $env:CAPA4_DEVICE='cuda'; $env:PYTHONPATH='..\capa4_compat'; python -m uvicorn capa4_inspeccion:app --host 127.0.0.1 --port 8000
   ```
   Con los pesos y el código de TDOC ya en `capa4/modelos/` (vienen en el zip), no necesita internet.

   **Antes de arrancar el backend, precalienta la Capa 4:** abre http://localhost:8000/salud y espera a que responda. El modelo se carga con la primera petición y sin protección contra cargas simultáneas; si el backend y la web la consultan mientras carga, se lanzan varias cargas a la vez y en una GPU de 4 GB se queda sin memoria.
2. **Backend** (usa SQLite en `backend/datos/` si no defines `DATABASE_URL`, se arranque desde donde se arranque):
   ```powershell
   cd backend; python -m uvicorn app.main:app --port 8080
   ```
3. **Web:**
   ```powershell
   cd frontend; npm run dev
   ```
   Abre http://localhost:5173. La documentación de la API está en http://localhost:8080/docs.

## Arrancar con Docker (PostgreSQL incluido)

Primero enciende Docker Desktop y copia `.env.example` a `.env` (cambia la clave).

```powershell
docker compose --profile simulada up --build
```
Ese comando usa la Capa 4 simulada. Hay otras tres formas de arrancar:
- Capa 4 real en CPU (20 a 40 s por documento): `docker compose --profile capa4 up --build`
- Capa 4 real en GPU: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile capa4 up --build`
- Capa 4 corriendo fuera de Docker: define `CAPA4_URL=http://host.docker.internal:8000` en `.env` y ejecuta `docker compose up --build`

La web queda en http://localhost:8088 y la API en http://localhost:8080.

## Pruebas

```powershell
cd backend; python -m pytest -q
```
Hay 25 pruebas. Cubren el preprocesamiento (JPEG intacto, PNG, PDF, EXIF, reducción), los rechazos de ingesta y el flujo completo con la Capa 4 simulada: subir, cola, análisis, máscara, dictamen y auditoría. También prueban los reintentos cuando la Capa 4 está caída, que un fallo inesperado no deje un documento «analizando» para siempre y que las fechas salgan en UTC. Las de `test_tickets.py` cubren el ticket de punta a punta: llega, se analiza, se responde, queda el correo simulado y pasa al historial; además, que el generador produzca los 8 tipos de boleta y que la simulada marque sus zonas alteradas.

## Reglas del contrato que el sistema respeta

- `SIN_EVIDENCIA` se muestra como «sin evidencia de alteración», nunca como «auténtico». `ERROR` se muestra como «no analizable».
- La decisión final es siempre humana: la Capa 4 no cierra casos y el dictamen se registra aparte.
- Cada análisis guarda el JSON completo y su `model_version`. Un reanálisis se añade junto al anterior, no lo reemplaza.
- Las coordenadas de las regiones se refieren al JPEG enviado a la Capa 4. La web dibuja sobre ese mismo archivo.
- Se guardan dos hashes: el del archivo capturado (`sha256_original`) y el del JPEG analizado (`sha256_jpeg`). Coinciden cuando no hubo conversión.

## Pendiente

- **Calibrar el umbral con auténticos propios.** Solo hay 16 auténticas medidas con el modelo real (5 del dataset, 5 de la demo y 6 boletas); son muy pocas para fijar un umbral.
- **Probar `docker compose`** con Docker Desktop encendido. La configuración ya está validada. El `Dockerfile` de la Capa 4 todavía arranca `capa4.api:app`, sin la sección 4 del informe.
- **Reportar al equipo de la Capa 4** los problemas encontrados:
  - Con el `.pth` ausente, analiza con pesos sin afinar y no avisa.
  - No tiene cerrojo en la carga del modelo.
  - `model_version` no cambia con el modo de contexto.
  - Las carpetas de pruebas vienen vacías.
- **Autenticación de revisores:** hoy el nombre del revisor se escribe a mano. Para la demo no hace falta.
