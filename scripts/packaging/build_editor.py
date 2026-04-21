from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
from pathlib import Path


def _run(cmd: list[str], *, cwd: Path) -> None:
    print("+", " ".join(cmd))
    subprocess.check_call(cmd, cwd=str(cwd))


def _load_project_settings(project_path: Path) -> dict[str, object]:
    data = json.loads(project_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return {}
    proj = data.get("project", {})
    return dict(proj) if isinstance(proj, dict) else {}


def _resolve_icon_path(project_path: Path, icon_value: object) -> str | None:
    if not isinstance(icon_value, str):
        return None
    icon_value = icon_value.strip()
    if not icon_value:
        return None
    icon_path = Path(icon_value)
    if not icon_path.is_absolute():
        icon_path = (project_path.parent / icon_path).resolve()
    if icon_path.exists():
        return str(icon_path)
    return None


def _render_spec(
    *,
    template_path: Path,
    out_path: Path,
    bundle_identifier: str | None,
    version: str | None,
    icon_file: str | None,
) -> None:
    src = template_path.read_text(encoding="utf-8")

    if bundle_identifier:
        src = src.replace(
            'EDITOR_BUNDLE_IDENTIFIER = "local.floweditor.editor"',
            f'EDITOR_BUNDLE_IDENTIFIER = {bundle_identifier!r}',
        )
    if version:
        src = src.replace(
            'EDITOR_VERSION = "0.1.0"',
            f'EDITOR_VERSION = {version!r}',
        )
    if icon_file:
        src = src.replace(
            "EDITOR_ICON_FILE = None",
            f"EDITOR_ICON_FILE = {icon_file!r}",
        )

    # Inject PySide6 plugin-tree detection to ensure Qt plugins are bundled.
    plugin_snippet = """
try:
    import os
    from PyInstaller.utils.hooks import Tree
    from PySide6.QtCore import QLibraryInfo

    # Common plugin subdirs we want to include
    common_subs = [
        "platforms",
        "imageformats",
        "styles",
        "iconengines",
        "audio",
    ]
    try:
        plugins_path = QLibraryInfo.path(QLibraryInfo.Paths.PluginsPath)
    except Exception:
        plugins_path = None

    if plugins_path and os.path.isdir(plugins_path):
        for sub in common_subs:
            d = os.path.join(plugins_path, sub)
            if os.path.isdir(d):
                try:
                    datas += Tree(d, prefix=os.path.join("PySide6", "plugins", sub))
                except Exception:
                    pass
except Exception:
    pass
"""

    if "# PYSIDE6_PLUGIN_INCLUDES_PLACEHOLDER" in src:
        src = src.replace("# PYSIDE6_PLUGIN_INCLUDES_PLACEHOLDER", plugin_snippet)

    # Ensure pathex points to the repository root so script paths resolve
    # correctly when PyInstaller executes the generated .spec file.
    try:
        repo_root = str(template_path.resolve().parents[2])
        src = src.replace("pathex=[]", f"pathex=[{repo_root!r}]")
        # Make script path absolute so PyInstaller finds it regardless of the
        # spec file location.
        script_rel = "src/floweditor/main.py"
        script_abs = str(Path(repo_root) / script_rel)
        src = src.replace(f"[\"{script_rel}\"]", f"[{script_abs!r}]")
    except Exception:
        pass

    out_path.write_text(src, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="build_editor")
    parser.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Optional .flow.json project file; used to source icon/bundle id/version.",
    )
    parser.add_argument(
        "--onefile",
        action="store_true",
        help="Build a single-file executable (default builds a folder).",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Remove build/ dist/ before building.",
    )
    parser.add_argument(
        "--mac-universal",
        action="store_true",
        help="On macOS, request a universal2 build (requires universal Python toolchain).",
    )
    parser.add_argument(
        "--target",
        choices=["auto", "windows", "macos", "linux"],
        default="auto",
        help=(
            "Intended target platform. 'auto' uses the current host. "
            "PyInstaller must be run on the target OS; this flag only validates intent."
        ),
    )
    args = parser.parse_args(argv)

    repo = Path(__file__).resolve().parents[2]
    spec_template = repo / "scripts" / "packaging" / "pyinstaller_editor.spec"
    spec_to_use = spec_template

    if args.clean:
        shutil.rmtree(repo / "build", ignore_errors=True)
        shutil.rmtree(repo / "dist", ignore_errors=True)

    project_settings: dict[str, object] = {}
    if args.project is not None:
        project_settings = _load_project_settings(args.project)

        bundle_id = project_settings.get("editor_bundle_identifier")
        bundle_id_str = str(bundle_id).strip() if isinstance(bundle_id, str) else None

        version_value = project_settings.get("editor_version")
        version_str = str(version_value).strip() if isinstance(version_value, str) else None

        icon = _resolve_icon_path(args.project, project_settings.get("editor_icon_path"))

        # Platform-friendly icon handling similar to runtime builder.
        system = platform.system()
        if icon is not None:
            icon_path = Path(icon)
            if system == "Windows" and icon_path.suffix.lower() != ".ico":
                try:
                    from PIL import Image  # type: ignore

                    out_icon = repo / "build" / "icons" / f"{icon_path.stem}.ico"
                    out_icon.parent.mkdir(parents=True, exist_ok=True)

                    im = Image.open(icon_path)
                    if im.mode != "RGBA":
                        im = im.convert("RGBA")

                    ico_sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
                    im.save(out_icon, format="ICO", sizes=ico_sizes)
                    icon = str(out_icon)
                except Exception as exc:
                    raise SystemExit(
                        f"Icon conversion failed ({icon_path.name} -> .ico). "
                        f"Install Pillow (pip install -e '.[build]') or provide a .ico. Error: {exc}"
                    )

        generated = repo / "build" / "pyinstaller_editor.generated.spec"
        generated.parent.mkdir(parents=True, exist_ok=True)
        _render_spec(
            template_path=spec_template,
            out_path=generated,
            bundle_identifier=bundle_id_str,
            version=version_str,
            icon_file=icon,
        )
        spec_to_use = generated

    # Always produce a generated spec (even without a project) so we can
    # ensure absolute paths and plugin includes are present.
    if spec_to_use == spec_template:
        generated = repo / "build" / "pyinstaller_editor.generated.spec"
        generated.parent.mkdir(parents=True, exist_ok=True)
        _render_spec(
            template_path=spec_template,
            out_path=generated,
            bundle_identifier=None,
            version=None,
            icon_file=None,
        )
        spec_to_use = generated

    pyinstaller = shutil.which("pyinstaller")
    if not pyinstaller:
        raise SystemExit(
            "pyinstaller not found. Install with: pip install -e '.[build]' (or pip install pyinstaller)"
        )

    cmd = [pyinstaller, "-y"]

    # Validate target intent vs host platform and warn the user if mismatched.
    host = platform.system()
    target = args.target
    if target != "auto":
        host_map = {"Windows": "windows", "Darwin": "macos", "Linux": "linux"}
        host_normal = host_map.get(host, host.lower())
        if host_normal != target:
            print(
                f"Warning: target={target} does not match host={host_normal}. "
                "PyInstaller cannot cross-build; run this on the target OS."
            )

    if args.onefile:
        cmd.append("--onefile")

    # Note: passing --target-arch together with a .spec file may be rejected
    # by PyInstaller. Building universal2 artifacts is best done on a universal
    # Python runtime or by invoking PyInstaller without a pre-rendered spec.

    cmd.append(str(spec_to_use))

    _run(cmd, cwd=repo)
    print("Built artifacts in:", repo / "dist")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
