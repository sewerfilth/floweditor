from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from floweditor.core.nodes import (
    TYPE_BOUNDARY,
    TYPE_CALL_SCRIPT,
    TYPE_HEAD_VIEWER,
    TYPE_INVOKE,
    TYPE_JUMP_SCRIPT,
    TYPE_OPEN_PRECOMP,
    TYPE_PRECOMP,
    TYPE_START,
    TYPE_UI_PRECOMP,
)
from floweditor.core.project import FlowProject
from floweditor.core.registry import NodeRegistry
from floweditor.core.settings import ProjectSettings
from floweditor.runtime.compiler import compile_project, reachable_nodes

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class ValidationIssue:
    severity: str  # "error" | "warning" | "info"
    message: str
    script_id: str | None = None
    node_id: str | None = None


def _is_start_node(type_name: str, payload: dict[str, Any]) -> bool:
    if type_name == TYPE_START:
        return True
    if type_name == TYPE_BOUNDARY:
        mode = str(payload.get("mode", "start") or "start").strip().lower()
        return mode == "start"
    return False


def _iter_asset_paths(
    project_settings: dict[str, Any], *, project_dir: Path | None
) -> list[Path]:
    ps = ProjectSettings.from_dict(project_settings)
    out: list[Path] = []
    for raw in ps.asset_folders:
        p = Path(str(raw)).expanduser()
        if not p.is_absolute() and project_dir is not None:
            p = (project_dir / p).resolve()
        out.append(p)
    return out


def _asset_exists(
    rel_or_abs: str,
    *,
    project_dir: Path | None,
    asset_folders: list[Path],
) -> bool:
    s = str(rel_or_abs or "").strip()
    if not s:
        return True

    p = Path(s).expanduser()
    if p.is_absolute():
        return p.exists()

    if project_dir is not None:
        try:
            if (project_dir / p).exists():
                return True
        except Exception:
            pass

    for root in asset_folders:
        try:
            if (root / p).exists():
                return True
        except Exception:
            continue

    return False


def validate_project(
    project: FlowProject,
    registry: NodeRegistry,
    *,
    project_dir: Path | None = None,
) -> list[ValidationIssue]:
    """Validate a project for common runtime/export blockers.

    Conservative rules:
    - Do not require every node to be known (extensions are allowed).
    - Focus on things that usually break runtime: missing Starts, missing targets,
      obviously missing assets, and unreachable nodes.
    """

    issues: list[ValidationIssue] = []

    rt = compile_project(project, registry)
    asset_folders = _iter_asset_paths(rt.project_settings, project_dir=project_dir)

    for sid, script in rt.scripts.items():
        # Starts
        start_nodes = [
            nid
            for nid, n in script.nodes.items()
            if _is_start_node(n.type_name, n.payload)
        ]
        if not start_nodes:
            issues.append(
                ValidationIssue(
                    severity="error",
                    message=f"Script has no Start node: {script.name} ({sid})",
                    script_id=sid,
                )
            )
            # Still continue; reachability doesn't mean much without a start.
            continue

        # Reachability (flow graph)
        try:
            reachable: set[str] = set()
            for st in start_nodes:
                reachable |= reachable_nodes(script, start_nodes=[st])
            unreachable = sorted(
                [nid for nid in script.nodes.keys() if nid not in reachable]
            )
            if unreachable:
                issues.append(
                    ValidationIssue(
                        severity="warning",
                        message=f"Script has {len(unreachable)} unreachable node(s): {script.name} ({sid})",
                        script_id=sid,
                        node_id=unreachable[0],
                    )
                )
        except Exception:
            _LOG.debug("Reachability analysis failed", exc_info=True)

        # Node-level validations
        for nid, node in script.nodes.items():
            t = node.type_name

            if t == TYPE_HEAD_VIEWER:
                try:
                    has_view = False
                    for e in getattr(script, "edges", []) or []:
                        if str(getattr(e, "kind", "flow") or "flow") != "viewer":
                            continue
                        if str(getattr(e, "dst_node", "") or "") != str(nid):
                            continue
                        if str(getattr(e, "dst_socket", "in") or "in") != "in":
                            continue
                        has_view = True
                        break
                    if not has_view:
                        issues.append(
                            ValidationIssue(
                                severity="warning",
                                message="Head Viewer has no View connection",
                                script_id=sid,
                                node_id=nid,
                            )
                        )
                except Exception:
                    _LOG.debug("Head Viewer validation failed", exc_info=True)

            # Missing target scripts.
            if t in (
                TYPE_CALL_SCRIPT,
                TYPE_JUMP_SCRIPT,
                TYPE_INVOKE,
                TYPE_PRECOMP,
                TYPE_UI_PRECOMP,
                TYPE_OPEN_PRECOMP,
            ):
                mode = str(node.payload.get("mode", "call") or "call").strip().lower()
                target = str(node.payload.get("script_id", "") or "").strip()

                # open_precomp: empty target means "current script".
                if t in (TYPE_OPEN_PRECOMP,) or mode == "open_precomp":
                    if not target:
                        continue

                if target and target not in rt.scripts:
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            message=f"Missing target script {target!r} referenced by {t}",
                            script_id=sid,
                            node_id=nid,
                        )
                    )

            # Assets: payload-driven heuristic.
            # Many VN nodes store a file path in payload["path"].
            raw_path = node.payload.get("path")
            if isinstance(raw_path, str) and raw_path.strip():
                if not _asset_exists(
                    raw_path, project_dir=project_dir, asset_folders=asset_folders
                ):
                    issues.append(
                        ValidationIssue(
                            severity="warning",
                            message=f"Missing asset file: {raw_path}",
                            script_id=sid,
                            node_id=nid,
                        )
                    )

    return issues
