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

    # Replace only the exact assignment lines to keep the spec readable.
    if bundle_identifier:
        src = src.replace(
            'RUNTIME_BUNDLE_IDENTIFIER = "local.floweditor.flowruntime"',
            f'RUNTIME_BUNDLE_IDENTIFIER = {bundle_identifier!r}',
        )
    if version:
        src = src.replace(
            'RUNTIME_VERSION = "0.1.0"',
            f'RUNTIME_VERSION = {version!r}',
        )
    if icon_file:
        src = src.replace(
            "RUNTIME_ICON_FILE = None",
            f"RUNTIME_ICON_FILE = {icon_file!r}",
        )

    out_path.write_text(src, encoding="utf-8")



def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="build_runtime")
    parser.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Optional .flow.json project file; used to source runtime icon/bundle id/version.",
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
    spec_template = repo / "scripts" / "packaging" / "pyinstaller_runtime.spec"
    spec_to_use = spec_template

    if args.clean:
        shutil.rmtree(repo / "build", ignore_errors=True)
        shutil.rmtree(repo / "dist", ignore_errors=True)

    project_settings: dict[str, object] = {}
    if args.project is not None:
        project_settings = _load_project_settings(args.project)

        bundle_id = project_settings.get("runtime_bundle_identifier")
        bundle_id_str = str(bundle_id).strip() if isinstance(bundle_id, str) else None

        version_value = project_settings.get("runtime_version")
        version_str = str(version_value).strip() if isinstance(version_value, str) else None

        icon = _resolve_icon_path(args.project, project_settings.get("runtime_icon_path"))

        # Platform-friendly icon handling:
        # - macOS prefers .icns
        # - Windows prefers .ico (convert from .icns/.png if needed)
        system = platform.system()
        if icon is not None:
            icon_path = Path(icon)
            if system == "Windows" and icon_path.suffix.lower() != ".ico":
                try:
                    from PIL import Image  # type: ignore

                    out_icon = repo / "build" / "icons" / f"{icon_path.stem}.ico"
                    out_icon.parent.mkdir(parents=True, exist_ok=True)

                    im = Image.open(icon_path)
                    # ICNS may contain multiple sizes; choose the largest.
                    sizes = getattr(im, "sizes", None)
                    if sizes:
                        largest = max(sizes, key=lambda s: int(s[0]) * int(s[1]))
                        im = im.getimage(largest)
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

        generated = repo / "build" / "pyinstaller_runtime.generated.spec"
        generated.parent.mkdir(parents=True, exist_ok=True)
        _render_spec(
            template_path=spec_template,
            out_path=generated,
            bundle_identifier=bundle_id_str,
            version=version_str,
            icon_file=icon,
        )
        # Ensure pathex in generated spec points to repo root for correct script resolution
        try:
            txt = generated.read_text(encoding="utf-8")
            repo_root = str(spec_template.resolve().parents[2])
            txt = txt.replace("pathex=[]", f"pathex=[{repo_root!r}]")
            # Make script path absolute so PyInstaller finds it regardless of spec location
            script_rel = "src/floweditor/runtime_main.py"
            script_abs = str(Path(repo_root) / script_rel)
            txt = txt.replace(f"[\"{script_rel}\"]", f"[{script_abs!r}]")
            generated.write_text(txt, encoding="utf-8")
        except Exception:
            pass
        spec_to_use = generated

    # If no project was provided, still render a generated spec so we can
    # inject absolute paths and plugin includes and use that when invoking
    # PyInstaller.
    if spec_to_use == spec_template:
        generated = repo / "build" / "pyinstaller_runtime.generated.spec"
        generated.parent.mkdir(parents=True, exist_ok=True)
        _render_spec(
            template_path=spec_template,
            out_path=generated,
            bundle_identifier=None,
            version=None,
            icon_file=None,
        )
        try:
            txt = generated.read_text(encoding="utf-8")
            repo_root = str(spec_template.resolve().parents[2])
            txt = txt.replace("pathex=[]", f"pathex=[{repo_root!r}]")
            script_rel = "src/floweditor/runtime_main.py"
            script_abs = str(Path(repo_root) / script_rel)
            txt = txt.replace(f"[\"{script_rel}\"]", f"[{script_abs!r}]")
            generated.write_text(txt, encoding="utf-8")
        except Exception:
            pass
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

    # Allow CLI override without editing the spec.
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
