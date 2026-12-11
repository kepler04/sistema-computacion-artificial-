# Instala todo lo que el sistema necesita en una PC nueva con Windows (una sola vez).
#   powershell -ExecutionPolicy Bypass -File .\instalar_en_pc_nueva.ps1
# Requisitos previos: Python 3.11 o 3.12 (64 bits) y Node 20 o superior en el PATH.
# Para la Capa 4 real hace falta una GPU NVIDIA con su controlador. Sin GPU funciona en CPU, más lento.
# Necesita internet para bajar los paquetes (los pesos del modelo ya vienen en capa4/modelos/).

$ErrorActionPreference = 'Stop'
$raiz = $PSScriptRoot

function Paso($texto) { Write-Host "`n== $texto" -ForegroundColor Cyan }

Paso 'Comprobando Python y Node'
python --version
node --version

Paso 'Backend (capas 1-3, 5 y OCR)'
python -m pip install -r "$raiz\backend\requirements-dev.txt"

Paso 'Capa 4 simulada (solo para desarrollo)'
python -m pip install -r "$raiz\capa4_simulada\requirements.txt"

Paso 'Capa 4 real: torch con CUDA (unos 2,5 GB)'
python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu126

Paso 'Capa 4 real: el resto (jpeglib viene incluido en capa4_compat\ruedas)'
Push-Location "$raiz\capa4_compat"
try { python -m pip install -r requirements-windows.txt } finally { Pop-Location }
# rapidocr o mediapipe pueden subir numpy a 2.x: la Capa 4 necesita 1.26.4
python -m pip install "numpy==1.26.4"

Paso 'Web'
Push-Location "$raiz\frontend"
try { npm install; npm run build } finally { Pop-Location }

Paso 'Comprobaciones'
python -c "import torch; print('torch', torch.__version__, '| GPU:', torch.cuda.is_available())"
python -c "import jpeglib, numpy; print('jpeglib ok | numpy', numpy.__version__)"
$faltan = @('capa4_rtm_B_ffdn.pth', 'ffdn_tdoc_pretrained.pth') | Where-Object { -not (Test-Path "$raiz\capa4\modelos\$_") }
if ($faltan) { Write-Host "FALTAN los pesos en capa4\modelos: $($faltan -join ', ')" -ForegroundColor Red }
else { Write-Host 'Pesos del modelo: ok' -ForegroundColor Green }

Write-Host "`nListo. Para arrancar todo (y, si quieres, el link para el equipo):" -ForegroundColor Green
Write-Host '  powershell -ExecutionPolicy Bypass -File .\servir_para_companeros.ps1'
