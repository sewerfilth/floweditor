from __future__ import annotations

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, collect_data_files

block_cipher = None

# Collect hidden imports for the application and PySide6 so PyInstaller
# includes Qt bindings and plugins. Additional plugin directories are
# gathered via collect_data_files which works for most PySide6 installations.
hiddenimports = collect_submodules("floweditor") + collect_submodules("PySide6")

IS_DARWIN = sys.platform == "darwin"

# These may be replaced by build scripts when generating from a project file.
EDITOR_BUNDLE_IDENTIFIER = "local.floweditor.editor"
EDITOR_VERSION = "0.1.0"
EDITOR_ICON_FILE = None


# Try to collect PySide6 data (plugins, translations, etc.). This is best-effort
# and will be supplemented by the build wrapper if needed.
datas = []
try:
    datas += collect_data_files("PySide6")
except Exception:
    # If PySide6 isn't importable at spec render time, leave datas empty.
    datas = datas

# The build wrapper may inject additional PySide6 plugin directory trees here
# to ensure Qt plugins (platforms, imageformats, styles) are bundled.
# PYSIDE6_PLUGIN_INCLUDES_PLACEHOLDER

# Include repository license/notice files in the packaged app
try:
    root = Path(__file__).resolve().parents[2]
    for fname in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.txt", "THIRD_PARTY_NOTICES"):
        p = root / fname
        if p.exists() and p.is_file():
            # (src, dest) where dest is root of the bundle
            datas.append((str(p), "."))
except Exception:
    pass


a = Analysis(
    ["src/floweditor/main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)


pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)


exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="floweditor",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    icon=EDITOR_ICON_FILE,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

if IS_DARWIN:
    app = BUNDLE(
        exe,
        name="floweditor.app",
        icon=EDITOR_ICON_FILE,
        bundle_identifier=EDITOR_BUNDLE_IDENTIFIER,
        info_plist={
            "CFBundleShortVersionString": EDITOR_VERSION,
            "CFBundleVersion": EDITOR_VERSION,
        },
    )
