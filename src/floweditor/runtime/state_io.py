"""Legacy runtime state IO.

This module is kept for backward compatibility.

New save-slot functionality lives in `floweditor.runtime.savegame_io`.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .savegame_io import atomic_write_json

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class RuntimeState:
    version: int
    variables: dict[str, Any]


def load_runtime_state(path: Path) -> RuntimeState | None:
    try:
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        ver = int(data.get("version", 1) or 1)
        vars_raw = data.get("variables", {})
        variables = dict(vars_raw) if isinstance(vars_raw, dict) else {}
        return RuntimeState(version=ver, variables=variables)
    except Exception:
        _LOG.debug("Failed to load legacy runtime state", exc_info=True)
        return None


def save_runtime_state(path: Path, *, variables: dict[str, Any]) -> None:
    payload = {
        "version": 1,
        "variables": dict(variables),
    }
    atomic_write_json(path, payload)
