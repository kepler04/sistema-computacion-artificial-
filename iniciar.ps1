# Arranca el sistema en esta PC y, si esta cloudflared, lo comparte con un link (tunel rapido: sin cuenta, sin abrir puertos).
#
#   powershell -ExecutionPolicy Bypass -File .\iniciar.ps1
#
# 1. Levanta lo que no este corriendo: Capa 4 (la real si estan el modelo y torch; si no, la simulada; puerto 8000),
#    backend (8080) y la web compilada (4173).
#    Si ya corre algo en esos puertos, lo usa tal cual. La Capa 4 se precalienta antes de arrancar el backend.
# 2. Abre el tunel y muestra el link https://....trycloudflare.com que hay que pasarles.
# 3. Mientras esta ventana siga abierta, la PC no se suspende. Para terminar: Ctrl+C aqui (el link deja de existir)
#    y cierra las otras ventanas.
#
# Todo escucha solo en esta PC (127.0.0.1): desde internet solo se llega por el tunel, y solo a la web.
# No hay inicio de sesion: cualquiera con el link puede ver y responder tickets. Pasalo solo a tu equipo.

$ErrorActionPreference = 'Stop'
$raiz = $PSScriptRoot
# Si hay un entorno virtual .venv en la raiz, todo (y las ventanas que se abren) usa su python.
$venv = Join-Path $raiz '.venv\Scripts'
if (Test-Path (Join-Path $venv 'python.exe')) { $env:PATH = "$venv;$env:PATH"; $env:VIRTUAL_ENV = Split-Path $venv }

function Test-Puerto([int]$puerto) {
    [bool](Get-NetTCPConnection -LocalPort $puerto -State Listen -ErrorAction SilentlyContinue)
}

function Start-Servicio([string]$titulo, [string]$carpeta, [string]$comando, [int]$puerto) {
    if (Test-Puerto $puerto) { Write-Host "  $titulo ya esta corriendo (puerto $puerto)"; return }
    Write-Host "  arrancando $titulo (puerto $puerto)..."
    Start-Process powershell -WorkingDirectory $carpeta -ArgumentList '-NoExit', '-Command',
        "`$host.UI.RawUI.WindowTitle = '$titulo'; $comando"
    $limite = (Get-Date).AddSeconds(90)
    while (-not (Test-Puerto $puerto)) {
        if ((Get-Date) -gt $limite) { throw "$titulo no arranco en 90 s: revisa su ventana" }
        Start-Sleep -Milliseconds 500
    }
}

Write-Host "`n1. Servicios"
# Capa 4: la REAL si estan el modelo afinado y torch; si no, la simulada (resultados inventados) y se avisa.
$capa4 = Join-Path $raiz 'capa4'
$hayModelo = Test-Path (Join-Path $capa4 'modelos\capa4_rtm_B_ffdn.pth')
python -c "import torch" 2>$null; $hayTorch = ($LASTEXITCODE -eq 0)
if (Test-Puerto 8000) {
    Write-Host '  Capa 4 ya esta corriendo (puerto 8000)'
} elseif ($hayModelo -and $hayTorch) {
    # capa4_compat/jpegio.py da a la Capa 4 los coeficientes DCT reales del JPEG (via jpeglib) sin tocar su paquete
    $compat = Join-Path $raiz 'capa4_compat'
    Start-Servicio 'Capa 4 REAL' $capa4 "`$env:PYTHONPATH = '$compat'; python -m uvicorn capa4_inspeccion:app --host 127.0.0.1 --port 8000" 8000
} else {
    Write-Host '  OJO: falta el modelo afinado o torch. Se usa la Capa 4 SIMULADA: sus resultados son INVENTADOS.' -ForegroundColor Red
    Start-Servicio 'Capa 4 simulada' (Join-Path $raiz 'capa4_simulada') 'python -m uvicorn app:app --host 127.0.0.1 --port 8000' 8000
}
# Precalentar ANTES del backend: la Capa 4 real carga el modelo con la primera peticion y sin cerrojo; si varias
# llegan mientras carga, carga varias copias y en 4 GB de GPU se queda sin memoria. La primera vez tambien descarga
# los pesos base de TDOC (537 MiB) y su codigo oficial: puede tardar varios minutos.
Write-Host '  precalentando la Capa 4 (la primera vez puede tardar varios minutos)...'
$v = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/version' -TimeoutSec 1800
if ($v.model_version -like 'SIMULADA*') { Write-Host "  Capa 4: $($v.model_version)  (SIMULADA: resultados inventados)" -ForegroundColor Red }
else { Write-Host "  Capa 4: $($v.model_version)" -ForegroundColor Green }
Start-Servicio 'Backend' (Join-Path $raiz 'backend') 'python -m uvicorn app.main:app --host 127.0.0.1 --port 8080' 8080
if (-not (Test-Puerto 4173)) {
    Write-Host '  compilando la web...'
    Push-Location (Join-Path $raiz 'frontend')
    try { npm run build --silent; if ($LASTEXITCODE -ne 0) { throw 'fallo la compilacion de la web' } } finally { Pop-Location }
}
Start-Servicio 'Web (compilada)' (Join-Path $raiz 'frontend') 'npx vite preview' 4173

Write-Host "`n2. Tunel"
$cf = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $cf) {
    $cf = @("$env:ProgramFiles\cloudflared\cloudflared.exe", "${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $cf) {
    Write-Host '  El sistema ya funciona en ESTA PC: abre http://127.0.0.1:4173' -ForegroundColor Green
    Write-Host '  Para el link del equipo falta cloudflared. Instalalo una vez con:  winget install --id Cloudflare.cloudflared' -ForegroundColor Yellow
    exit 0
}

# que la PC no se suspenda mientras el tunel este abierto (solo dura lo que dure esta ventana)
Add-Type -Namespace Sistema -Name Energia -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint f);'
[void][Sistema.Energia]::SetThreadExecutionState([uint32]'0x80000001')   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED

$log = Join-Path $env:TEMP 'sistema-tunel.log'
$archivoLink = Join-Path $env:TEMP 'sistema-tunel-link.txt'
Remove-Item $log, $archivoLink -ErrorAction SilentlyContinue
$proc = Start-Process $cf -ArgumentList 'tunnel', '--no-autoupdate', '--url', 'http://127.0.0.1:4173', '--logfile', "`"$log`"" -NoNewWindow -PassThru
$link = $null
$limite = (Get-Date).AddSeconds(60)
while (-not $link -and -not $proc.HasExited -and (Get-Date) -lt $limite) {
    Start-Sleep -Milliseconds 500
    if (Test-Path $log) {
        $m = Select-String -Path $log -Pattern 'https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com' | Select-Object -First 1
        if ($m) { $link = $m.Matches[0].Value }
    }
}
if (-not $link) { Write-Host '  No aparecio el link: revisa los mensajes de arriba (sin internet?).' -ForegroundColor Red; exit 1 }
Set-Content -Path $archivoLink -Value $link -Encoding ascii
try { Set-Clipboard -Value $link } catch {}
Write-Host ''
Write-Host '  ============================================================' -ForegroundColor Green
Write-Host "   LINK PARA TU EQUIPO:  $link" -ForegroundColor Green
Write-Host '   (ya esta copiado al portapapeles)' -ForegroundColor Green
Write-Host '  ============================================================' -ForegroundColor Green
Write-Host '  Deja esta ventana abierta. Ctrl+C la cierra y el link deja de existir.' -ForegroundColor Yellow
Wait-Process -Id $proc.Id
