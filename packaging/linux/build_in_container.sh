#!/usr/bin/env bash
# Compila el ejecutable de Linux dentro del contenedor (lo llama build.sh / build.ps1).
#
# Se usa Ubuntu 22.04 (glibc 2.35): PySide6 6.10+ pide glibc >= 2.34, y es la
# base más antigua y común que lo cumple. El ejecutable corre en Ubuntu 22.04+,
# Debian 12+, Fedora 36+, Linux Mint 21+ y similares.
#
# Entradas:  /src  = carpeta del proyecto (solo se escribe en dist/linux)
# Salida:    /src/dist/linux/ThePerfectBoxscore  y  ThePerfectBoxscore-linux-x86_64.tar.gz
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

APP=ThePerfectBoxscore
PYSIDE_VERSION="${PYSIDE_VERSION:-6.12.0}"
PYTHON_VERSION="${PYTHON_VERSION:-3.14}"

echo "==> Dependencias del sistema"
apt-get update -qq
# python3-venv: solo para instalar uv (el Python de la app es otro, ver abajo);
# binutils para PyInstaller; libxcb-*/libxkbcommon-x11: el plugin X11 de Qt las
# necesita y así PyInstaller las mete en el ejecutable (libxcb-cursor0 no viene
# por defecto en Ubuntu 22.04); el resto, para la prueba de arranque.
apt-get install -y -qq --no-install-recommends \
    python3 python3-venv binutils ca-certificates \
    libgl1 libegl1 libxkbcommon0 libfontconfig1 libfreetype6 libdbus-1-3 libglib2.0-0 \
    libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 \
    libxcb-shape0 libxcb-xkb1 libxcb-util1 libxcb-render0 libxkbcommon-x11-0 \
    > /dev/null

echo "==> Copia del código (no se escribe basura en el proyecto)"
rm -rf /build && mkdir -p /build
cp /src/main.py /build/
cp -r /src/boxscore /build/boxscore
find /build -name '__pycache__' -prune -exec rm -rf {} +
# Fecha de compilación para "Ayuda > Acerca de" (solo en la copia, no en el proyecto).
# BUILD_DATE llega desde build.sh / build.ps1 (fecha local); si no, la del contenedor.
printf 'BUILD_DATE = "%s"\n' "${BUILD_DATE:-$(date +%d/%m/%Y)}" > /build/boxscore/_build_info.py

echo "==> Entorno de Python ${PYTHON_VERSION}"
# No se usa el Python 3.10 de Ubuntu 22.04: con él, PySide6 pierde referencias a
# None (QObject.property() de una propiedad que no existe) y tras un rato de uso
# el programa aborta con "Fatal Python error: none_dealloc". Desde Python 3.12
# None es inmortal. Se usa el Python independiente de uv (python-build-standalone),
# la misma versión que el ejecutable de Windows, sin subir la glibc mínima.
python3 -m venv /uv && /uv/bin/pip install -q uv
/uv/bin/uv python install -q "$PYTHON_VERSION"
/uv/bin/uv venv -q --python "$PYTHON_VERSION" /venv
/uv/bin/uv pip install -q --python /venv/bin/python "PySide6==${PYSIDE_VERSION}" pyinstaller
/venv/bin/python -c 'import sys; assert sys.version_info >= (3, 12), sys.version' \
    || { echo "ERROR: se necesita Python >= 3.12 (None inmortal)" >&2; exit 1; }

echo "==> PyInstaller"
cd /build
/venv/bin/pyi-makespec \
    --onefile --windowed \
    --name "$APP" \
    --add-data "boxscore/style.qss:boxscore" \
    --add-data "boxscore/icons:boxscore/icons" \
    --add-data "boxscore/fonts:boxscore/fonts" \
    --specpath /build \
    main.py > /dev/null
# Fontconfig y FreeType se toman del sistema: el fontconfig de Ubuntu 22.04 no
# entiende la configuración de fuentes de distribuciones más nuevas (Arch, Fedora
# reciente...) y llena la terminal de "Fontconfig error/warning". FreeType va
# junto porque el fontconfig del sistema necesita el FreeType del sistema.
sed -i '/^pyz = PYZ(/i a.binaries = [b for b in a.binaries if not b[0].startswith(("libfontconfig.so", "libfreetype.so"))]' \
    "/build/$APP.spec"
grep -q '^a.binaries = ' "/build/$APP.spec" || { echo "ERROR: no se pudo ajustar el .spec" >&2; exit 1; }
/venv/bin/pyinstaller --noconfirm --clean \
    --distpath /build/dist --workpath /build/work \
    "/build/$APP.spec"
if find /build/work -name 'PKG-00.toc' -exec grep -lE 'libfontconfig\.so|libfreetype\.so' {} + | grep -q .; then
    echo "ERROR: fontconfig/freetype quedaron dentro del ejecutable" >&2
    exit 1
fi

echo "==> Prueba de arranque (5 s sin pantalla)"
set +e
QT_QPA_PLATFORM=offscreen HOME=/tmp/smoke timeout 5 "/build/dist/$APP"
status=$?
set -e
if [ "$status" -ne 124 ]; then
    echo "ERROR: el ejecutable terminó con código $status antes de 5 s" >&2
    exit 1
fi
echo "    arrancó y siguió corriendo: OK"

echo "==> Paquete"
out=/src/dist/linux
mkdir -p "$out"
cp "/build/dist/$APP" "$out/$APP"
chmod +x "$out/$APP"
cp /src/packaging/linux/LEEME.txt "$out/LEEME.txt"
tar -C "$out" -czf "$out/$APP-linux-x86_64.tar.gz" "$APP" LEEME.txt
ls -lh "$out"
