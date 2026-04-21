#!/usr/bin/env bash
set -euo pipefail

# Builds a macOS universal2 .app via PyInstaller, then wraps it into a .pkg.
#
# Prereqs:
# - Run on macOS
# - Xcode command line tools (pkgbuild/productbuild)
# - pyinstaller installed (pip install -e '.[build]')
#
# Notes:
# - Signing/notarization is intentionally left as placeholders.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

python scripts/packaging/build_runtime.py --clean --mac-universal

APP_NAME="flowruntime"
APP_SRC="dist/${APP_NAME}.app"

if [[ ! -d "$APP_SRC" ]]; then
  echo "Expected $APP_SRC."
  echo "If you are on macOS and didn't get an .app, check scripts/packaging/pyinstaller_runtime.spec."
  exit 2
fi

PKG_ROOT="build/pkgroot"
rm -rf "$PKG_ROOT"
mkdir -p "$PKG_ROOT/Applications"
cp -R "$APP_SRC" "$PKG_ROOT/Applications/"

PROJECT_PATH="${1:-}"

IDENTIFIER="local.floweditor.flowruntime"
VERSION="0.1.0"

if [[ -n "$PROJECT_PATH" ]]; then
  IDENTIFIER="$(python - <<'PY'
import json
import sys
from pathlib import Path

p = Path(sys.argv[1])
d = json.loads(p.read_text(encoding='utf-8'))
proj = d.get('project', {}) if isinstance(d, dict) else {}
bid = proj.get('runtime_bundle_identifier', 'local.floweditor.flowruntime') if isinstance(proj, dict) else 'local.floweditor.flowruntime'
print(str(bid))
PY
"$PROJECT_PATH")"

  VERSION="$(python - <<'PY'
import json
import sys
from pathlib import Path

p = Path(sys.argv[1])
d = json.loads(p.read_text(encoding='utf-8'))
proj = d.get('project', {}) if isinstance(d, dict) else {}
v = proj.get('runtime_version', '0.1.0') if isinstance(proj, dict) else '0.1.0'
print(str(v))
PY
"$PROJECT_PATH")"
fi

pkgbuild \
  --root "$PKG_ROOT" \
  --identifier "$IDENTIFIER" \
  --version "$VERSION" \
  "dist/${APP_NAME}-macos-universal.pkg"

echo "Wrote dist/${APP_NAME}-macos-universal.pkg"

echo "TODO: codesign/notarize if distributing outside your machine."