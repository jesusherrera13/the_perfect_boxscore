#!/usr/bin/env bash
# Genera el ejecutable de Linux con Docker (desde Linux, macOS o WSL).
#   bash packaging/linux/build.sh
# Resultado: dist/linux/ThePerfectBoxscore y dist/linux/ThePerfectBoxscore-linux-x86_64.tar.gz
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
docker run --rm \
    -e "BUILD_DATE=$(date +%d/%m/%Y)" \
    -v "$root:/src" \
    ubuntu:22.04 \
    bash /src/packaging/linux/build_in_container.sh
