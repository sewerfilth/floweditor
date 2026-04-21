# Packaging Guide — Flow Editor

This document explains how to package the Flow Editor and the runtime for distribution. The repository includes helper scripts under `scripts/packaging/` to build the runtime using PyInstaller and platform helpers.

Prerequisites
- Python 3.10+ (same major/minor as your target Python).
- A virtualenv for reproducible builds (recommended).
- Install packaging/dev deps:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# For build tooling (PyInstaller, Pillow):
pip install -e '.[build]'
```

Key scripts
- `scripts/packaging/build_runtime.py` — wrapper around PyInstaller to build the runtime executable. Supports `--onefile`, `--clean`, and `--mac-universal`.
- `scripts/packaging/pyinstaller_runtime.spec` — PyInstaller spec template used by the build script.
- `scripts/packaging/macos_build_pkg.sh` — macOS packaging helper (wraps PyInstaller + productbuild steps; may require signing tools).
- `scripts/packaging/linux_build_bin.sh` — Linux packaging helper.
- `scripts/packaging/windows_build_exe.ps1` — Windows packaging PowerShell helper.

Building the runtime (example)
- Build a folder distribution (default):

```bash
python scripts/packaging/build_runtime.py --project examples/sample_vn.flow.json
```

- Build a single-file executable:

```bash
python scripts/packaging/build_runtime.py --onefile --project examples/sample_vn.flow.json
```

- Clean previous builds:

```bash
python scripts/packaging/build_runtime.py --clean
```

Notes about icons and metadata
- If you provide a `.flow.json` project to `--project`, `build_runtime.py` will read optional runtime metadata fields from the project JSON (e.g. `runtime_bundle_identifier`, `runtime_version`, `runtime_icon_path`) and render them into a generated PyInstaller spec.
- Provide platform-appropriate icon files (`.icns` for macOS, `.ico` for Windows). The build script can convert common formats to `.ico` using Pillow when building on non-Windows hosts.

Dependencies to include
- `PySide6` is required for the editor UI.
- `pygame` is required for the runtime preview and packaged runtime.
- `pyinstaller` and `Pillow` are required for building the runtime (install as build extras).

Packaging the Editor UI
- The editor is a Python app using `PySide6`. Packaging a full macOS `.app`/Windows `.exe` for the editor can be done with PyInstaller similarly to the runtime, but extra care is needed for Qt plugins, icon resources, and frameworks.
- This repo focuses on packaging the runtime (`flowruntime`) as a small, self-contained artifact. If you need an editor `.app` or installer, add a PyInstaller spec that includes `floweditor.main:main` as the entry point and include Qt plugin directories. The `pyproject.toml` already exposes `floweditor` as a script entry (`floweditor = "floweditor.main:main"`).

We provide a helper script to render the editor spec and invoke PyInstaller:

- `scripts/packaging/build_editor.py` — wrapper to render `pyinstaller_editor.spec`, inject project metadata (bundle id/version/icon), and call PyInstaller. Usage examples below.

## Building the Editor (PyInstaller)

We also provide a PyInstaller spec for the editor executable: `scripts/packaging/pyinstaller_editor.spec`.

Build the editor (folder mode):

```bash
pyinstaller -y scripts/packaging/pyinstaller_editor.spec
```

Build a one-file editor bundle:

```bash
pyinstaller -y --onefile scripts/packaging/pyinstaller_editor.spec
```

Or use the provided build wrapper which can source metadata from a `.flow.json` project file:

```bash
python scripts/packaging/build_editor.py --project examples/sample_vn.flow.json
```

One-file build with metadata:

```bash
python scripts/packaging/build_editor.py --onefile --project examples/sample_vn.flow.json
```

Notes:
- On macOS the spec produces an app bundle named `floweditor.app` when run on macOS.
- You may need to include Qt plugin paths or data files depending on your platform; test the produced app and adjust `datas`/`binaries` in the spec as needed.
- To inject project-specific icon/metadata, you can copy the approach used by `build_runtime.py` (render a generated spec with replacements).

Platform notes and limitations
- PyInstaller builds must be run on the target OS. You cannot produce a Windows `.exe` while running PyInstaller on macOS, or vice-versa, without cross-compilation tooling (not covered here).
- Use the `--target` flag on the build wrappers to indicate your intended target; the wrapper will warn if the host OS doesn't match the requested target.

Example platform-specific build commands
- macOS (build a universal2 `.app`, run on macOS host):

```bash
python scripts/packaging/build_runtime.py --project examples/sample_vn.flow.json --mac-universal
python scripts/packaging/build_editor.py --project examples/sample_vn.flow.json --mac-universal
```

- Windows (run on Windows host):

```powershell
python scripts/packaging/build_runtime.py --project examples\sample_vn.flow.json
python scripts/packaging/build_editor.py --project examples\sample_vn.flow.json
```

- Linux (run on Linux host):

```bash
python scripts/packaging/build_runtime.py --project examples/sample_vn.flow.json
python scripts/packaging/build_editor.py --project examples/sample_vn.flow.json
```

Reproducible builds & CI
- Use a pinned environment (lock dependencies) for reproducible builds.
- Example CI job steps:
  - Set up Python, create venv, install `pip install -e '.[build]'`.
  - Run `python -m pytest -q` for tests.
  - Run `python scripts/packaging/build_runtime.py --project examples/sample_vn.flow.json --clean`.
  - Archive `dist/` artifacts.

Signing & Notarization (macOS)
- Code signing and notarization are platform-specific and may require Apple Developer credentials and proper entitlements. The macOS helper script is a starting point but signing steps are intentionally out of scope for this guide.

Troubleshooting
- PyInstaller missing: ensure `pip install pyinstaller` (or install `.[build]`).
- Missing Qt plugins at runtime: include `PySide6` plugins directory in the spec; see PyInstaller docs for Qt hooks.
- Missing assets in packaged runtime: ensure `pyinstaller_runtime.spec` lists `src/floweditor/runtime` and referenced resource files, or provide a data directory.

If you'd like, I can:
- Add an `examples/sample_vn.flow.json` file (used above) and update `docs/` to reference it.
- Create a PyInstaller spec for packaging the editor itself.
- Add a minimal CI workflow file to run tests and build artifacts.

CI build for all platforms
-------------------------
To produce binaries for Windows, macOS, and Linux without doing local multi-OS builds, a CI workflow can build on each platform and provide downloadable artifacts. This repository includes a GitHub Actions workflow at `.github/workflows/build_and_package.yml` which:

- Runs on `ubuntu-latest`, `windows-latest`, and `macos-latest`.
- Installs `.[build]`, runs `scripts/packaging/build_runtime.py` and `scripts/packaging/build_editor.py` on each runner, and uploads `dist/` as artifacts.

After the workflow runs you can download the zipped `dist/` outputs from the Actions run UI, or use `scripts/packaging/collect_dist.py` locally to gather `dist/` outputs into `dist_upload/` for manual upload.
