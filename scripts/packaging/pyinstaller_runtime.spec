# PyInstaller spec for the runtime executable.
#
# Build (mac/linux):
#   pyinstaller -y scripts/packaging/pyinstaller_runtime.spec
# Build (windows):
#   pyinstaller -y scripts\packaging\pyinstaller_runtime.spec

from __future__ import annotations

import sys

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

hiddenimports = collect_submodules("floweditor")

IS_DARWIN = sys.platform == "darwin"

# These are intended to be replaced by scripts/packaging/build_runtime.py when
# building from a specific project file.
RUNTIME_BUNDLE_IDENTIFIER = "local.floweditor.flowruntime"
RUNTIME_VERSION = "0.1.0"
RUNTIME_ICON_FILE = None


a = Analysis(
    ["src/floweditor/runtime_main.py"],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
    # Include repository license/notice files in the packaged runtime
    try:
        root = Path(__file__).resolve().parents[2]
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="flowruntime",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    icon=RUNTIME_ICON_FILE,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

if IS_DARWIN:
        for fname in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.txt", "THIRD_PARTY_NOTICES"):
            p = root / fname
            if p.exists() and p.is_file():
                datas.append((str(p), "."))
    except Exception:
        pass
    app = BUNDLE(
        exe,
        name="flowruntime.app",
        icon=RUNTIME_ICON_FILE,
        bundle_identifier=RUNTIME_BUNDLE_IDENTIFIER,
        info_plist={
            "CFBundleShortVersionString": RUNTIME_VERSION,
            "CFBundleVersion": RUNTIME_VERSION,
        },
    )
