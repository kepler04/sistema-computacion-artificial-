# Información del sistema

**Localización de alteraciones en documentos financieros mediante evidencia visual contextual bajo cambios de captura**
Tópicos Avanzados en Computación, UNMSM. Versión del 10 de diciembre de 2026.

> **Real y simulado:** el análisis con la red FFDN es real y usa el modelo afinado, que viene incluido.
> Hay dos partes simuladas:
> - **la consulta al emisor:** un sistema real consultaría a SUNAT;
> - **el correo al cliente:** se guarda, pero no se envía.

## Qué hace

El sistema recibe la foto o el archivo de un comprobante (boleta o factura) y responde:
- **qué zona** pudo ser alterada, con un recuadro sobre la imagen y un mapa de píxeles;
- **con qué confianza**: una puntuación frente a un umbral calibrado.

El resultado es uno de tres:

| Resultado | Se muestra como | Significado |
|---|---|---|
| `REVISAR` | «Revisar» (en rojo) | Hay indicios de alteración en las zonas marcadas. |
| `SIN_EVIDENCIA` | «Sin evidencia de alteración» | No encontró indicios. **No certifica que el documento sea auténtico.** |
| `ERROR` | «No analizable» | No se pudo analizar el archivo. |

**La decisión final siempre la toma una persona.** El sistema propone y el revisor dictamina: alterado, sin alteración o no concluyente.

## Las 6 capas

| Capa | Qué hace |
|---|---|
| **1 · Captura** | La web recibe el archivo o la foto de la cámara y calcula su SHA-256 en el navegador. |
| **2 · Ingesta** | El servidor recalcula el hash y rechaza el archivo si no coincide. Identifica el formato por su firma y guarda el original intacto. |
| **3 · Preproceso** | Un JPEG válido se envía **con sus bytes originales**, porque recomprimirlo borraría la evidencia. PNG, PDF, WEBP, TIFF o BMP pasan a JPEG 95. Se reduce el archivo si mide más de 4 000 px y se endereza según el EXIF. Todo queda declarado. |
| **4 · Análisis (IA)** | Red **FFDN** oficial (TDOC), afinada en el dataset RTM. Analiza la imagen RGB y los coeficientes DCT del JPEG en mosaicos de 512 px. Luego el contexto del documento reordena las zonas y un umbral calibrado (0,895) da el veredicto. |
| **5 · Persistencia** | Base de datos con los documentos, cada análisis con su JSON completo y su `model_version`, las máscaras, los dictámenes y la auditoría. Un reanálisis se **añade**, no reemplaza. |
| **6 · Presentación** | Web del revisor: bandeja, detalle con las zonas marcadas, informe de auditoría técnica, tickets de reclamo y estadísticas. |

La Capa 4 atiende un documento a la vez. Los documentos esperan en una cola dentro de la base de datos. Si la Capa 4 falla, cada documento se reintenta 3 veces y luego queda como «no analizable».

## Informe de auditoría técnica

Al subir un comprobante se abre su informe, que se completa en vivo y se puede imprimir o guardar en PDF. Tiene 7 secciones:

1. **Cada capa**, con su hora y duración.
2. **Cadena de custodia**: el hash del archivo original y el del JPEG analizado.
3. **Análisis forense**: puntuación frente al umbral, imagen con las zonas, máscara y tabla de zonas.
4. **Procesamiento interno de la red FFDN, nivel por nivel**:
   - lo que entra a la red: RGB normalizado, coeficientes DCT y tabla de cuantización;
   - los mosaicos;
   - el mapa de probabilidad;
   - las máscaras;
   - el contexto;
   - las regiones;
   - los tiempos y la memoria de GPU;
   - la comparación con una máscara de referencia (F1 e IoU).
5. **Pruebas complementarias**:
   - nivel de error JPEG (ELA);
   - ruido local;
   - calidad de compresión (avisa si la foto pasó por WhatsApp);
   - nitidez;
   - lectura del texto (OCR);
   - cuentas de la boleta (productos = total, IGV 18 %);
   - consulta al emisor (*simulada*).
6. **Hallazgos y conclusión**. Si la IA marca REVISAR y además fallan otras pruebas, recomienda «considerar la anulación». Esa decisión la confirma el revisor.
7. **Trazabilidad**: el registro de eventos.

Las pruebas complementarias **no cambian** el veredicto de la IA: solo ayudan al revisor.

## Tickets de reclamo (escenario de la demo)

1. Un cliente reclama adjuntando la foto de su boleta. El ticket llega solo al sistema.
2. El revisor mira la boleta analizada y resuelve una de tres cosas:
   - **Procede.**
   - **No procede**: la boleta está adulterada.
   - **Falta información**: hay que pedir otra foto.
3. La respuesta al cliente se guarda como correo **simulado**.
4. El ticket pasa al historial de atendidos.

## Resultados medidos con el modelo real

| Conjunto | Alteradas enviadas a revisión | Auténticas marcadas por error |
|---|---|---|
| Originales RTM / AIForge | 19 de 35 (54 %) | 0 de 5 |
| Dataset recomprimido a JPEG 82 | 6 de 55 | 0 de 5 |
| Boletas falsificadas de prueba | 24 de 63 | 0 de 6 |

- **Detecta mejor** cuando la imagen editada se guardó con más calidad que la original. Es el caso típico de una foto de WhatsApp o un JPEG 80 que se editan y se guardan a 95.
- **Le cuesta** cuando se recomprime o se reescala la imagen, porque eso borra las huellas que busca. Tampoco detectó ningún cambio de cantidad (0 de 9); para eso sirven las cuentas y la consulta al emisor.
- **No tuvo falsas alarmas** en ninguna de las auténticas medidas. Aun así son pocas, así que el umbral todavía no está calibrado con documentos propios.

## Tecnología

- **Backend:** Python, FastAPI, SQLAlchemy y SQLite. Admite PostgreSQL. El OCR usa RapidOCR.
- **IA (Capa 4):** PyTorch (CUDA si hay GPU NVIDIA) y FFDN/TDOC con ConvNeXt V2. Lee los coeficientes DCT reales con `jpeglib`.
- **Web:** React 19 y Vite.
- **Puertos, solo en esta PC (127.0.0.1):**
  - 8000: Capa 4;
  - 8080: backend (la documentación de la API está en `/docs`);
  - 4173: la web.

## Contenido de la carpeta

```
├── README.md              portada: qué es y cómo empezar
├── instalar.ps1           instala todo (una sola vez)
├── iniciar.ps1            arranca el sistema (y el link de Cloudflare si está instalado)
├── docs/                  guías y documentación
├── backend/               capas 1, 2, 3 y 5 + pruebas complementarias (FastAPI)
├── frontend/              capa 6: la web del revisor (React)
├── capa4/                 capa 4: la IA del equipo, sin cambios
├── capa4_compat/          adaptadores de la capa 4 para Windows e inspección nivel por nivel
├── capa4_simulada/        capa 4 de mentira, solo para desarrollar sin GPU
├── docs_de_prueba/        comprobantes para subir y probar, con sus respuestas
├── demo/                  boletas sintéticas de los tickets de reclamo
├── mediciones/            resultados de medir la IA real
└── datasets/              casos RTM y AIForge del equipo (solo en el zip)
```

| Carpeta o archivo | Qué es |
|---|---|
| `instalar.ps1` | Instala todo, una sola vez. |
| `iniciar.ps1` | Arranca el sistema y, si está `cloudflared`, saca un link para compartirlo. |
| `docs/` | Esta ficha, [la guía de instalación](GUIA_DE_INSTALACION.md), [la del túnel](GUIA_DEL_TUNEL.md) y [la de desarrollo](DESARROLLO.md). |
| `backend/` | Capas 1, 2, 3 y 5, más las pruebas complementarias. La base de datos se crea sola en `backend/datos/`. Las 25 pruebas automáticas están en `backend/tests/` (`python -m pytest -q`). |
| `frontend/` | La web del revisor. |
| `capa4/` | Núcleo de IA del equipo, sin cambios. Los pesos del modelo van en `capa4/modelos/` (2 × 537 MB). |
| `capa4_compat/` | Lectura de los coeficientes DCT en Windows y el servicio que muestra la red nivel por nivel. |
| `capa4_simulada/` | Capa 4 de resultados inventados, solo para desarrollar sin GPU. Si se usa, el sistema avisa en rojo. |
| `docs_de_prueba/` | 12 documentos de datasets reales y, en `boletas_fraude/`, 17 boletas falsificadas de tiendas inventadas. Cada carpeta trae su `RESPUESTAS.txt` y sus máscaras. |
| `demo/` | Boletas sintéticas de los tickets, con sus máscaras, y el registro del emisor simulado. |
| `mediciones/` | Resultados de medir la IA real: un `resumen.json` y un `detalle.csv` por conjunto. Los que terminan en `_dct_aproximada` son de antes de leer los coeficientes reales del JPEG. |
| `datasets/` | Casos de RTM y AIForge del equipo, para medir la IA con `python -m app.medir_capa4`. Solo vienen en el zip. |
| `docker-compose*.yml` | Despliegue con Docker y PostgreSQL (configurado, sin probar todavía). |
