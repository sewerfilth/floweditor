from __future__ import annotations

import hashlib
import logging
import os
import sys
from pathlib import Path

_LOG = logging.getLogger(__name__)


def user_data_dir(app_name: str) -> Path:
    """Return a per-user writable data directory.

    Uses platform conventions without external dependencies:
    - macOS: ~/Library/Application Support/<app_name>
    - Windows: %APPDATA%/<app_name>
    - Linux: $XDG_DATA_HOME/<app_name> or ~/.local/share/<app_name>

    This is appropriate for packaged apps (pyinstaller, mac .app, etc.).
    """

    app = (app_name or "floweditor").strip() or "floweditor"

    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / app

    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA")
        if base:
            return Path(base) / app
        return Path.home() / "AppData" / "Roaming" / app

    base = os.environ.get("XDG_DATA_HOME")
    if base:
        return Path(base) / app
    return Path.home() / ".local" / "share" / app


def project_storage_dir(*, app_name: str, project_path: Path) -> Path:
    """Return a stable per-project storage directory under the user data dir."""

    try:
        resolved = project_path.expanduser().resolve()
    except Exception:
        _LOG.debug(
            "Failed to resolve project path for storage dir; using raw path",
            exc_info=True,
        )
        resolved = project_path

    stem = (project_path.stem or "project").strip() or "project"
    digest = hashlib.sha1(
        str(resolved).encode("utf-8"), usedforsecurity=False
    ).hexdigest()[:10]
    return user_data_dir(app_name) / f"{stem}-{digest}"


def default_settings_path(*, app_name: str, project_path: Path) -> Path:
    return (
        project_storage_dir(app_name=app_name, project_path=project_path)
        / "settings.json"
    )


def default_save_dir(*, app_name: str, project_path: Path) -> Path:
    return project_storage_dir(app_name=app_name, project_path=project_path) / "saves"


def default_save_path(*, app_name: str, project_path: Path, slot: int) -> Path:
    s = max(1, int(slot or 1))
    return (
        default_save_dir(app_name=app_name, project_path=project_path) / f"slot{s}.json"
    )
