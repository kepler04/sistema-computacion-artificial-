# Localización de alteraciones en comprobantes

**Localización de alteraciones en documentos financieros mediante evidencia visual contextual bajo cambios de captura.**
Proyecto del curso Tópicos Avanzados en Computación, UNMSM.

El sistema recibe la foto o el archivo de una boleta o factura y responde **qué zona pudo ser alterada y con qué confianza**. Una IA local (red FFDN) hace el análisis; **la decisión final la toma siempre una persona**.

> **Qué es real y qué es simulado**
> - **Real:** el análisis con la IA, que corre en la GPU de la PC.
> - **Simulado:** la consulta al emisor (en un sistema real sería SUNAT) y el correo de respuesta al cliente, que se guarda pero no se envía.

## Cómo funciona

```mermaid
flowchart LR
    A[1 · Captura<br/>web o cámara<br/>+ huella SHA-256] --> B[2 · Ingesta<br/>verifica la huella<br/>guarda el original]
    B --> C[3 · Preproceso<br/>JPEG intacto<br/>PNG/PDF → JPEG 95]
    C --> Q[(cola en la<br/>base de datos)]
    Q --> D[4 · IA local FFDN<br/>imagen + coeficientes DCT<br/>→ zonas + puntuación]
    D --> E[5 · Persistencia<br/>análisis, máscaras,<br/>auditoría]
    E --> F[6 · Web del revisor<br/>informe de auditoría<br/>y dictamen humano]
```

| Resultado de la IA | Se muestra como | Significado |
|---|---|---|
| `REVISAR` | Revisar (en rojo) | Hay indicios de alteración en las zonas marcadas. |
| `SIN_EVIDENCIA` | Sin evidencia de alteración | No encontró indicios. **No certifica que sea auténtico.** |
| `ERROR` | No analizable | No se pudo analizar el archivo. |

Al subir un comprobante se abre un **informe de auditoría técnica** que se llena en vivo. Muestra:
- cada capa;
- la cadena de custodia;
- la red FFDN nivel por nivel;
- las pruebas complementarias: ELA, ruido, compresión, OCR y cuentas de la boleta;
- la conclusión.

Se puede guardar en PDF.

## Empezar

**Requisitos:** Windows 10/11, Python 3.11 o 3.12 (64 bits) y Node 20 o superior. La tarjeta NVIDIA es opcional: sin ella funciona en CPU, pero más lento.

1. **Pesos del modelo.** Si clonaste el repositorio, descarga de la sección **Releases** los archivos `capa4_rtm_B_ffdn.pth` y `ffdn_tdoc_pretrained.pth`, y ponlos en `capa4/modelos/`. El zip ya los trae.
2. **Instalar**, una sola vez:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\instalar.ps1
   ```
3. **Arrancar:**
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\iniciar.ps1
   ```
4. Abrir **http://127.0.0.1:4173** y subir un comprobante de `docs_de_prueba/`.

Con una tarjeta **RTX 50** (5070, 5080, 5090…) hace falta torch con CUDA 12.8: está explicado en la guía de instalación.

## Documentación

| Documento | Para qué |
|---|---|
| [Guía de instalación](docs/GUIA_DE_INSTALACION.md) | Instalar, arrancar, primer uso y problemas comunes. |
| [Información del sistema](docs/INFORMACION_DEL_SISTEMA.md) | Qué hace, las 6 capas, el informe, los resultados medidos y la tecnología. |
| [Guía del túnel](docs/GUIA_DEL_TUNEL.md) | Compartir el sistema con un link de Cloudflare, sin que los demás instalen nada. |
| [Guía de desarrollo](docs/DESARROLLO.md) | Arrancar cada parte a mano, Docker con PostgreSQL, pruebas, cómo medir la IA y los problemas conocidos. |

## Estructura

```
├── instalar.ps1        instala todo (una sola vez)
├── iniciar.ps1         arranca el sistema (y el link de Cloudflare si está instalado)
├── docs/               guías y documentación
├── backend/            capas 1, 2, 3 y 5 + pruebas complementarias (FastAPI, SQLite/PostgreSQL)
├── frontend/           capa 6: la web del revisor (React 19 + Vite)
├── capa4/              capa 4: la IA (FFDN afinada en RTM), paquete del equipo sin cambios
├── capa4_compat/       adaptadores de la capa 4 para Windows e inspección nivel por nivel
├── capa4_simulada/     capa 4 de mentira, solo para desarrollar sin GPU
├── docs_de_prueba/     comprobantes para subir, con sus respuestas y máscaras
├── demo/               boletas sintéticas para los tickets de reclamo
└── mediciones/         resultados de medir la IA real
```

## Resultados medidos con la IA real

| Conjunto | Alteradas enviadas a revisión | Auténticas marcadas por error |
|---|---|---|
| Originales RTM / AIForge | 19 de 35 (54 %) | 0 de 5 |
| Boletas falsificadas de prueba | 24 de 63 | 0 de 6 |

- **Detecta mejor** cuando la imagen editada se guardó con más calidad que la original. Es el caso típico de una foto de WhatsApp que se edita y se guarda a calidad alta.
- **Le cuesta** cuando la imagen se recomprime o se reescala.
- **No detectó** los cambios de cantidad: ahí ayudan las cuentas de la boleta y la consulta al emisor.

La Capa 4 (el núcleo de IA) la desarrolló otra parte del equipo y se usa sin modificar. Este repositorio construye las capas 1-3, 5 y 6 alrededor de ella.
