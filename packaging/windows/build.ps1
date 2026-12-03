# Genera el ejecutable de Windows (x64) con PyInstaller.
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
# Resultado: dist\windows\ThePerfectBoxscore.exe y dist\windows\ThePerfectBoxscore-windows-x64.zip
#
# Usa un entorno de Python aparte (en %TEMP%) con PySide6 y PyInstaller, para no
# tocar el .venv del proyecto. Python: el del .venv del proyecto o, si no hay,
# el "python" del PATH.
$ErrorActionPreference = "Stop"
$app = "ThePerfectBoxscore"
$pysideVersion = if ($env:PYSIDE_VERSION) { $env:PYSIDE_VERSION } else { "6.12.0" }
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$work = Join-Path $env:TEMP "perfect_boxscore_build"
$out = Join-Path $root "dist\windows"

$baseVenvCfg = Join-Path $root ".venv\pyvenv.cfg"
$python = "python"
if (Test-Path $baseVenvCfg) {
    $line = Get-Content $baseVenvCfg | Where-Object { $_ -match '^executable\s*=' } | Select-Object -First 1
    if ($line) { $python = ($line -split '=', 2)[1].Trim() }
}

Write-Host "==> Copia del codigo (no se escribe basura en el proyecto)"
if (Test-Path $work) { Remove-Item -Recurse -Force $work }
New-Item -ItemType Directory -Force (Join-Path $work "src") | Out-Null
Copy-Item (Join-Path $root "main.py") (Join-Path $work "src")
Copy-Item -Recurse (Join-Path $root "boxscore") (Join-Path $work "src\boxscore")
Get-ChildItem -Recurse -Directory -Filter "__pycache__" (Join-Path $work "src") |
    Remove-Item -Recurse -Force
# Fecha de compilacion para "Ayuda > Acerca de" (solo en la copia, no en el proyecto).
$buildDate = Get-Date -Format "dd/MM/yyyy"
Set-Content -Encoding utf8 (Join-Path $work "src\boxscore\_build_info.py") "BUILD_DATE = `"$buildDate`"`n"

Write-Host "==> Entorno de Python ($python)"
& $python -m venv (Join-Path $work "venv")
if ($LASTEXITCODE -ne 0) { throw "No se pudo crear el entorno de Python" }
$py = Join-Path $work "venv\Scripts\python.exe"
& $py -m pip install -q --upgrade pip
& $py -m pip install -q "PySide6==$pysideVersion" pyinstaller
if ($LASTEXITCODE -ne 0) { throw "Fallo la instalacion de PySide6 / PyInstaller" }

Write-Host "==> PyInstaller"
Push-Location (Join-Path $work "src")
try {
    & $py -m PyInstaller `
        --noconfirm --clean --onefile --windowed `
        --name $app `
        --add-data "boxscore\style.qss;boxscore" `
        --add-data "boxscore\icons;boxscore\icons" `
        --add-data "boxscore\fonts;boxscore\fonts" `
        --distpath (Join-Path $work "dist") --workpath (Join-Path $work "build") `
        --specpath (Join-Path $work "src") `
        main.py
    if ($LASTEXITCODE -ne 0) { throw "Fallo PyInstaller (codigo $LASTEXITCODE)" }
} finally {
    Pop-Location
}
$exe = Join-Path $work "dist\$app.exe"

Write-Host "==> Prueba de arranque (8 s sin pantalla)"
$env:QT_QPA_PLATFORM = "offscreen"
$smokeData = Join-Path $work "smoke_appdata"
New-Item -ItemType Directory -Force $smokeData | Out-Null
$oldAppData = $env:APPDATA
$env:APPDATA = $smokeData  # el partido de prueba no toca el del usuario
try {
    $proc = Start-Process -FilePath $exe -PassThru
    Start-Sleep -Seconds 8
    if ($proc.HasExited) { throw "El ejecutable termino con codigo $($proc.ExitCode) antes de 8 s" }
    taskkill /PID $proc.Id /T /F | Out-Null  # onefile: el exe lanza un proceso hijo
    Write-Host "    arranco y siguio corriendo: OK"
} finally {
    $env:APPDATA = $oldAppData
    Remove-Item Env:QT_QPA_PLATFORM
}

Write-Host "==> Paquete"
New-Item -ItemType Directory -Force $out | Out-Null
Copy-Item $exe (Join-Path $out "$app.exe") -Force
Copy-Item (Join-Path $PSScriptRoot "LEEME.txt") (Join-Path $out "LEEME.txt") -Force
$zip = Join-Path $out "$app-windows-x64.zip"
if (Test-Path $zip) { Remove-Item -Force $zip }
Compress-Archive -Path (Join-Path $out "$app.exe"), (Join-Path $out "LEEME.txt") -DestinationPath $zip
Get-ChildItem $out | Format-Table Name, @{ n = "MB"; e = { [math]::Round($_.Length / 1MB, 1) } }
