# Guía de instalación

Sistema de localización de alteraciones en comprobantes (Tópicos Avanzados en Computación, UNMSM).

> **Lee esto primero. Qué es real y qué es simulado:**
> - **Real:** el análisis con la red FFDN (Capa 4). Usa el modelo afinado, que viene incluido.
> - **Simulado:** la consulta al emisor (en un sistema real sería SUNAT) y el correo de respuesta de los tickets, que se guarda pero no se envía.
> - Si al arrancar aparece en rojo «Capa 4 SIMULADA», el modelo no se cargó y los resultados son **inventados**. Revisa el paso 3.

## 1. Requisitos (instálalos antes)

| Qué | Versión | Nota |
|---|---|---|
| Windows | 10 u 11, de 64 bits | |
| **Python** | 3.11 o 3.12, de 64 bits | En el instalador marca **«Add python.exe to PATH»**. |
| **Node.js** | 20 o superior (la LTS sirve) | https://nodejs.org |
| Tarjeta NVIDIA | opcional | Con GPU tarda de 1 a 4 s por documento. Sin GPU funciona igual en CPU, pero tarda de 20 a 40 s. Actualiza el controlador de NVIDIA. |
| Espacio libre | unos 8 GB | Torch con CUDA pesa unos 2,5 GB. |
| Internet | solo para instalar | Los pesos del modelo ya vienen en el zip. |

Para comprobarlo, abre PowerShell y escribe:
```powershell
python --version
node --version
```
Las dos órdenes tienen que responder con un número de versión. Si `python` abre la Microsoft Store, Python no está instalado o no se agregó al PATH.

**Tarjetas RTX 50 (5070, 5080, 5090…):** necesitan CUDA 12.8 o superior y un controlador NVIDIA 570 o más nuevo. Después del paso 3, reinstala torch:
```powershell
python -m pip install --force-reinstall torch torchvision --index-url https://download.pytorch.org/whl/cu128
python -m pip install "numpy==1.26.4"
```
Las RTX 20, 30 y 40 funcionan con lo que instala el script (CUDA 12.6).

## 2. Descomprimir (o clonar)

Descomprime el zip en una carpeta local, por ejemplo `C:\SISTEMA_ALTERACIONES`. Evita un USB, un disco de red o una carpeta de OneDrive, porque son lentos.

**Si lo bajaste de GitHub en vez del zip:** el repositorio no trae los dos pesos del modelo, porque cada uno pesa 537 MB. Descarga `capa4_rtm_B_ffdn.pth` y `ffdn_tdoc_pretrained.pth` de la sección **Releases** del repositorio, o del enlace que te pasen, y ponlos en `capa4\modelos\`. El código oficial de TDOC (`capa4\modelos\p24_ffdn\`) se descarga solo la primera vez que arranca la IA.

## 3. Instalar (una sola vez, tarda de 10 a 20 minutos)

1. Abre en el Explorador la carpeta principal del sistema, la que contiene `instalar.ps1`.
2. En la barra de direcciones escribe `powershell` y presiona Enter.
3. En la ventana que se abre ejecuta:

```powershell
powershell -ExecutionPolicy Bypass -File .\instalar.ps1
```

El script instala, en este orden:
- el backend;
- torch (con CUDA);
- las dependencias del modelo (incluye `jpeglib`, que viene en `capa4_compat\ruedas\`);
- la web, que además compila.

Al final debe mostrar:
- `torch ... | GPU: True` (o `False` si la PC no tiene NVIDIA; también funciona);
- `jpeglib ok | numpy 1.26.4`;
- `Pesos del modelo: ok`.

## 4. Arrancar

En la misma carpeta:
```powershell
powershell -ExecutionPolicy Bypass -File .\iniciar.ps1
```
- Se abren tres ventanas: **Capa 4 REAL**, **Backend** y **Web**. Déjalas abiertas mientras uses el sistema.
- La primera vez el modelo tarda unos 20 a 60 s en cargar.
- Cuando termine, abre en el navegador: **http://127.0.0.1:4173**
- Para apagar el sistema, cierra esas ventanas.

Si `cloudflared` está instalado, el mismo script da además un link `https://….trycloudflare.com` para que otros entren desde su casa. Todo el detalle está en **[GUIA_DEL_TUNEL.md](GUIA_DEL_TUNEL.md)**.

## 5. Primer uso

1. En **Documentos**, pulsa **Subir comprobante** y elige una imagen de `docs_de_prueba\` o de `docs_de_prueba\boletas_fraude\`.
2. Se abre el **informe de auditoría técnica**, que se va llenando en vivo:
   - capas 1 a 4;
   - la red FFDN nivel por nivel;
   - pruebas complementarias;
   - conclusión.
3. En cada carpeta, `RESPUESTAS.txt` dice qué debería salir para cada archivo.
4. En `respuestas_mascaras\` están las máscaras de referencia. Súbelas en la sección 4.7 del informe para ver F1 e IoU.
5. **Tickets de reclamo (opcional):** con el sistema ya arrancado, abre otra ventana de PowerShell en la carpeta y ejecuta:
   ```powershell
   cd backend
   python -m app.demo_tickets
   ```
   Crea 12 tickets con boletas inventadas para atenderlos desde la sección **Tickets de reclamo**.

## 6. Problemas comunes

| Síntoma | Solución |
|---|---|
| «no se puede ejecutar scripts» | Usa la orden completa con `-ExecutionPolicy Bypass`, como en los pasos 3 y 4. |
| `GPU: False` en una PC con NVIDIA | Actualiza el controlador de NVIDIA y vuelve a ejecutar el instalador. |
| En rojo «Capa 4 SIMULADA» | Falta torch o el archivo `capa4\modelos\capa4_rtm_B_ffdn.pth`. Vuelve a ejecutar el paso 3 y revisa sus mensajes. |
| Error con `numpy` 2.x en la ventana de la Capa 4 | `python -m pip install "numpy==1.26.4"` |
| «sin conexión al backend» en la web | La ventana **Backend** se cerró o muestra un error. Vuelve a ejecutar el paso 4: solo levanta lo que falta. |
| Un puerto ocupado (8000, 8080 o 4173) | Otro programa lo usa. Ciérralo o reinicia la PC. |
| La GPU se queda sin memoria | Cierra los juegos y otros programas que usen la GPU. Basta con 4 GB. |

## 7. Más documentación

Todos estos documentos están en la carpeta `docs/`:

| Archivo | Qué tiene |
|---|---|
| [INFORMACION_DEL_SISTEMA.md](INFORMACION_DEL_SISTEMA.md) | Qué hace el sistema y cómo funciona. |
| [GUIA_DEL_TUNEL.md](GUIA_DEL_TUNEL.md) | Cómo compartirlo con un link. |
| [DESARROLLO.md](DESARROLLO.md) | Para desarrollar: cómo arrancar cada parte a mano, Docker con PostgreSQL, pruebas (`cd backend; python -m pytest -q`), cómo medir la IA (`python -m app.medir_capa4`) y los problemas conocidos de la Capa 4. |

En el zip viene además `documentos_del_proyecto/`, con el informe, la especificación y el contrato de integración de la Capa 4.
