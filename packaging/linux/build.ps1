# Genera el ejecutable de Linux desde Windows usando Docker Desktop.
#   powershell -ExecutionPolicy Bypass -File packaging\linux\build.ps1
# Resultado: dist\linux\ThePerfectBoxscore y dist\linux\ThePerfectBoxscore-linux-x86_64.tar.gz
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
# "Continue": los avisos que el contenedor escribe en stderr no son errores;
# el resultado se decide por el codigo de salida de docker.
$ErrorActionPreference = "Continue"
$buildDate = Get-Date -Format "dd/MM/yyyy"
docker run --rm `
    -e "BUILD_DATE=$buildDate" `
    -v "${root}:/src" `
    ubuntu:22.04 `
    bash /src/packaging/linux/build_in_container.sh
if ($LASTEXITCODE -ne 0) { throw "Fallo la compilacion (codigo $LASTEXITCODE)" }
