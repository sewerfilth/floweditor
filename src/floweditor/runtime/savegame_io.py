from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class SaveGameResume:
    script_id: str | None
    node_id: str | None
    call_stack: list[list[Any]]
    waiting_for_input: bool = False
    waiting_for_choice: bool = False


@dataclass(frozen=True)
class SaveGame:
    version: int
    saved_at: str
    title: str
    globals: dict[str, Any]
    locals_by_script: dict[str, dict[str, Any]]
    resume: SaveGameResume


@dataclass(frozen=True)
class RuntimeSettings:
    version: int
    variables: dict[str, Any]


def _now_iso8601() -> str:
    # Simple, stable timestamp for metadata/tooling.
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_dict(obj: Any) -> dict[str, Any]:
    return dict(obj) if isinstance(obj, dict) else {}


def _safe_dict_of_dict(obj: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(obj, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for k, v in obj.items():
        if not isinstance(k, str):
            continue
        if isinstance(v, dict):
            out[k] = dict(v)
    return out


def _read_json_dict(path: Path, *, label: str) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return dict(data) if isinstance(data, dict) else None
    except Exception:
        _LOG.debug("Failed to load %s: %s", label, path, exc_info=True)
        return None


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write JSON atomically, keeping a best-effort .bak of last-good content."""

    path.parent.mkdir(parents=True, exist_ok=True)

    bak = path.with_suffix(path.suffix + ".bak")
    if path.exists():
        try:
            shutil.copy2(path, bak)
        except Exception:
            _LOG.debug("Failed to backup file: %s", path, exc_info=True)

    text = json.dumps(payload, indent=2, sort_keys=True)
    fd, tmp_path_s = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:
                # Best-effort: some environments/filesystems don't support fsync.
                pass

        os.replace(tmp_path_s, path)

        # Best-effort: fsync the directory entry (mostly POSIX).
        try:
            dir_fd = os.open(str(path.parent), getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except Exception:
            pass
    finally:
        try:
            os.unlink(tmp_path_s)
        except FileNotFoundError:
            pass
        except Exception:
            _LOG.debug("Failed to remove temp file: %s", tmp_path_s, exc_info=True)


def load_savegame(path: Path) -> SaveGame | None:
    """Load a save slot.

    Back-compat:
    - Legacy runtime state format: {"version": 1, "variables": {...}}
      This becomes a savegame with globals=variables and empty resume.
    """

    if not path.exists():
        return None

    data = _read_json_dict(path, label="savegame")
    if data is None:
        bak = path.with_suffix(path.suffix + ".bak")
        if bak.exists():
            data = _read_json_dict(bak, label="savegame backup")
    if data is None:
        return None

    # Legacy vars-only file.
    if "variables" in data and "globals" not in data:
        vars_raw = data.get("variables", {})
        globals_ = _safe_dict(vars_raw)
        resume = SaveGameResume(script_id=None, node_id=None, call_stack=[])
        return SaveGame(
            version=int(data.get("version", 1) or 1),
            saved_at=str(data.get("saved_at", "") or ""),
            title=str(data.get("title", "") or ""),
            globals=globals_,
            locals_by_script={},
            resume=resume,
        )

    ver = int(data.get("version", 2) or 2)
    saved_at = str(data.get("saved_at", "") or "")
    title = str(data.get("title", "") or "")

    globals_ = _safe_dict(data.get("globals", {}))
    locals_by_script = _safe_dict_of_dict(data.get("locals_by_script", {}))

    resume_raw = data.get("resume", {})
    resume_d = resume_raw if isinstance(resume_raw, dict) else {}
    script_id = resume_d.get("script_id")
    node_id = resume_d.get("node_id")

    cs_raw = resume_d.get("call_stack", [])
    call_stack: list[list[Any]] = []
    if isinstance(cs_raw, list):
        for fr in cs_raw:
            if isinstance(fr, list):
                call_stack.append(list(fr))
            elif isinstance(fr, tuple):
                call_stack.append(list(fr))

    resume = SaveGameResume(
        script_id=str(script_id) if isinstance(script_id, str) and script_id else None,
        node_id=str(node_id) if isinstance(node_id, str) and node_id else None,
        call_stack=call_stack,
        waiting_for_input=bool(resume_d.get("waiting_for_input", False)),
        waiting_for_choice=bool(resume_d.get("waiting_for_choice", False)),
    )

    return SaveGame(
        version=ver,
        saved_at=saved_at,
        title=title,
        globals=globals_,
        locals_by_script=locals_by_script,
        resume=resume,
    )


def save_savegame(path: Path, save: SaveGame) -> None:
    payload = {
        "version": 2,
        "saved_at": save.saved_at or _now_iso8601(),
        "title": save.title or "",
        "globals": dict(save.globals),
        "locals_by_script": {
            k: dict(v) for k, v in (save.locals_by_script or {}).items()
        },
        "resume": {
            "script_id": save.resume.script_id,
            "node_id": save.resume.node_id,
            "call_stack": list(save.resume.call_stack or []),
            "waiting_for_input": bool(save.resume.waiting_for_input),
            "waiting_for_choice": bool(save.resume.waiting_for_choice),
        },
    }
    atomic_write_json(path, payload)


def load_settings(path: Path) -> RuntimeSettings | None:
    if not path.exists():
        return None

    data = _read_json_dict(path, label="runtime settings")
    if data is None:
        bak = path.with_suffix(path.suffix + ".bak")
        if bak.exists():
            data = _read_json_dict(bak, label="runtime settings backup")
    if data is None:
        return None

    ver = int(data.get("version", 1) or 1)
    vars_raw = data.get("variables", {})
    variables = _safe_dict(vars_raw)
    return RuntimeSettings(version=ver, variables=variables)


def save_settings(path: Path, *, variables: dict[str, Any]) -> None:
    payload = {
        "version": 1,
        "variables": dict(variables),
    }
    atomic_write_json(path, payload)
