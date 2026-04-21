#!/usr/bin/env bash
set -euo pipefail

# Builds a Linux unix executable via PyInstaller.
#
# Prereqs:
# - Run on Linux
# - pyinstaller installed (pip install -e '.[build]')

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

python scripts/packaging/build_runtime.py --clean --onefile

echo "Built artifacts in dist/"