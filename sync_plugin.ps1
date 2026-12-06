$ErrorActionPreference = "Stop"

$src = $PSScriptRoot
$dst = Join-Path $env:USERPROFILE ".gemini\config\plugins\gravy-voz"

New-Item -ItemType Directory -Force $dst | Out-Null

Copy-Item `
  (Join-Path $src "plugin.json"), `
  (Join-Path $src "hooks.json"), `
  (Join-Path $src "README.md"), `
  (Join-Path $src "stop_voz.bat"), `
  (Join-Path $src "boton_flotante.bat") `
  $dst -Force

$venvDst = Join-Path $dst ".venv"
if (-not (Test-Path $venvDst)) {
  cmd /c mklink /J "$venvDst" (Join-Path $src ".venv") | Out-Null
}

$modelsDst = Join-Path $dst "models"
if (-not (Test-Path $modelsDst)) {
  cmd /c mklink /J "$modelsDst" (Join-Path $src "models") | Out-Null
}

$pyExeFwd = ($venvDst -replace '\\', '/') + "/Scripts/python.exe"
$mcpCfg = @{
  mcpServers = @{
    gravyvoz = @{
      command = $pyExeFwd
      args = @('${PLUGIN_ROOT}/scripts/mcp_server.py')
    }
  }
} | ConvertTo-Json -Depth 4
[System.IO.File]::WriteAllText((Join-Path $dst "mcp_config.json"), $mcpCfg + "`n", [System.Text.UTF8Encoding]::new($false))

foreach ($dirName in @("scripts", "skills", "assets")) {
  $srcDir = Join-Path $src $dirName
  if (Test-Path $srcDir) {
    $targetDir = Join-Path $dst $dirName
    if (Test-Path $targetDir) {
      Remove-Item $targetDir -Recurse -Force
    }
    Copy-Item $srcDir $targetDir -Recurse -Force
  }
}

$uiDst = Join-Path $dst "ui\dist"
New-Item -ItemType Directory -Force $uiDst | Out-Null
Copy-Item (Join-Path $src "ui\dist\app.html") (Join-Path $uiDst "app.html") -Force

Write-Host "Plugin GravyVoz sincronizado en $dst"
