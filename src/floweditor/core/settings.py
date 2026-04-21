from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

_LOG = logging.getLogger(__name__)


@dataclass
class EditorSettings:
    """Per-user editor settings.

    Keep this extension-friendly: stable, JSON/QSettings serializable primitives.
    """

    zoom_min: float = 0.1
    zoom_max: float = 5.0
    zoom_step_base: float = 1.15
    trackpad_zoom_base: float = 1.0015
    alt_wheel_horizontal_scroll: bool = True
    preview_enable_audio: bool = False

    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "zoom_min": self.zoom_min,
            "zoom_max": self.zoom_max,
            "zoom_step_base": self.zoom_step_base,
            "trackpad_zoom_base": self.trackpad_zoom_base,
            "alt_wheel_horizontal_scroll": self.alt_wheel_horizontal_scroll,
            "preview_enable_audio": self.preview_enable_audio,
            "extra": self.extra,
        }

    @staticmethod
    def from_dict(data: dict[str, Any] | None) -> "EditorSettings":
        d = dict(data or {})
        s = EditorSettings()
        s.zoom_min = float(d.get("zoom_min", s.zoom_min))
        s.zoom_max = float(d.get("zoom_max", s.zoom_max))
        s.zoom_step_base = float(d.get("zoom_step_base", s.zoom_step_base))
        s.trackpad_zoom_base = float(d.get("trackpad_zoom_base", s.trackpad_zoom_base))
        s.alt_wheel_horizontal_scroll = bool(
            d.get("alt_wheel_horizontal_scroll", s.alt_wheel_horizontal_scroll)
        )
        s.preview_enable_audio = bool(
            d.get("preview_enable_audio", s.preview_enable_audio)
        )
        extra = d.get("extra", {})
        s.extra = dict(extra) if isinstance(extra, dict) else {}
        return s


@dataclass
class ProjectSettings:
    """Per-project settings stored alongside the graph file."""

    name: str = ""
    runtime_version: str = "0.1.0"
    runtime_bundle_identifier: str = "local.floweditor.flowruntime"
    runtime_icon_path: str = ""
    asset_folders: list[str] = field(default_factory=list)

    # Compilation/tooling defaults (used by runtime/compiler tooling).
    compile_max_paths: int = 200
    compile_max_steps: int = 2000

    # Runtime defaults.
    runtime_keep_open: bool = False
    # Flow control: variable schema.
    # structures: {"flags": {"seen_intro": false}, "stats": {"affinity": 0}}
    structures: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Optional flat defaults, keyed by dot notation (overrides structure-derived defaults).
    vars_defaults: dict[str, Any] = field(default_factory=dict)
    # Optional per-script local defaults: {"<script_id>": {"var": default, ...}, ...}
    locals_defaults: dict[str, dict[str, Any]] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "runtime_version": self.runtime_version,
            "runtime_bundle_identifier": self.runtime_bundle_identifier,
            "runtime_icon_path": self.runtime_icon_path,
            "asset_folders": list(self.asset_folders),
            "compile_max_paths": int(self.compile_max_paths),
            "compile_max_steps": int(self.compile_max_steps),
            "runtime_keep_open": bool(self.runtime_keep_open),
            "structures": self.structures,
            "vars_defaults": self.vars_defaults,
            "locals_defaults": self.locals_defaults,
            "extra": self.extra,
        }

    @staticmethod
    def from_dict(data: dict[str, Any] | None) -> "ProjectSettings":
        d = dict(data or {})
        s = ProjectSettings()
        s.name = str(d.get("name", s.name))
        s.runtime_version = str(d.get("runtime_version", s.runtime_version))
        s.runtime_bundle_identifier = str(
            d.get("runtime_bundle_identifier", s.runtime_bundle_identifier)
        )
        s.runtime_icon_path = str(d.get("runtime_icon_path", s.runtime_icon_path))
        af = d.get("asset_folders", [])
        if isinstance(af, list):
            s.asset_folders = [str(x) for x in af if str(x).strip()]

        try:
            s.compile_max_paths = int(
                d.get("compile_max_paths", s.compile_max_paths) or s.compile_max_paths
            )
        except Exception:
            _LOG.debug(
                "Invalid compile_max_paths in project settings; keeping default",
                exc_info=True,
            )
        try:
            s.compile_max_steps = int(
                d.get("compile_max_steps", s.compile_max_steps) or s.compile_max_steps
            )
        except Exception:
            _LOG.debug(
                "Invalid compile_max_steps in project settings; keeping default",
                exc_info=True,
            )
        s.compile_max_paths = max(1, s.compile_max_paths)
        s.compile_max_steps = max(1, s.compile_max_steps)

        s.runtime_keep_open = bool(d.get("runtime_keep_open", s.runtime_keep_open))

        st = d.get("structures", {})
        s.structures = dict(st) if isinstance(st, dict) else {}

        vd = d.get("vars_defaults", {})
        s.vars_defaults = dict(vd) if isinstance(vd, dict) else {}

        ld = d.get("locals_defaults", {})
        if isinstance(ld, dict):
            clean: dict[str, dict[str, Any]] = {}
            for sid, defaults in ld.items():
                if not isinstance(sid, str) or not sid.strip():
                    continue
                if not isinstance(defaults, dict):
                    continue
                clean[sid.strip()] = dict(defaults)
            s.locals_defaults = clean

        extra = d.get("extra", {})
        s.extra = dict(extra) if isinstance(extra, dict) else {}
        return s
