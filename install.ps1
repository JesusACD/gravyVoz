$ErrorActionPreference = "Stop"

$root = $PSScriptRoot
$venvDir = Join-Path $root ".venv"
$pyExe = Join-Path $venvDir "Scripts\python.exe"
$modelsDir = Join-Path $root "models"

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
  Write-Error "Python 3.10+ no esta disponible en PATH. Instalalo antes de continuar."
}

if (-not (Test-Path $pyExe)) {
  Write-Host "Creando entorno virtual en $venvDir..."
  python -m venv $venvDir
}

Write-Host "Instalando dependencias de Python..."
& $pyExe -m pip install --upgrade pip
& $pyExe -m pip install -r (Join-Path $root "requirements.txt")

New-Item -ItemType Directory -Force $modelsDir | Out-Null
$existingModels = Get-ChildItem $modelsDir -Filter "*.onnx" -ErrorAction SilentlyContinue
if (-not $existingModels) {
  Write-Host "Descargando voz local predeterminada (es_MX-claude-high)..."
  & $pyExe -m piper_tts.download_voices --download-dir $modelsDir es_MX-claude-high
}

$uiHtml = Join-Path $root "ui\dist\app.html"
if (-not (Test-Path $uiHtml) -and (Get-Command npm -ErrorAction SilentlyContinue)) {
  Write-Host "Compilando interfaz MCP App..."
  Push-Location (Join-Path $root "ui")
  try {
    npm install
    npm run build
  } finally {
    Pop-Location
  }
}

Write-Host "Sincronizando plugin en Antigravity..."
& powershell -ExecutionPolicy Bypass -File (Join-Path $root "sync_plugin.ps1")

Write-Host ""
Write-Host "GravyVoz instalado correctamente."
Write-Host "Reinicia o refresca los servidores MCP en Antigravity para abrir el panel y el boton flotante."
