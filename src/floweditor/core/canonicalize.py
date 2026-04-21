from __future__ import annotations

import logging
from pathlib import PurePosixPath
from typing import Any

from floweditor.core.graph import FlowGraph, NodeData
from floweditor.core.nodes import (
    TYPE_BOUNDARY,
    TYPE_END,
    TYPE_INVOKE,
    TYPE_OPEN_PRECOMP,
    TYPE_PRECOMP,
    TYPE_UI_PRECOMP,
    migrate_node_type_and_payload,
    normalize_payload_for_type,
    resolve_socket_spec,
)
from floweditor.core.project import FlowProject

_LOG = logging.getLogger(__name__)


def _canon_text(x: Any) -> str:
    return str(x or "").strip()


def _canon_posix_relpath(x: Any) -> str:
    s = _canon_text(x)
    if not s:
        return ""
    s = s.replace("\\", "/")
    # Keep relative (portable) semantics; avoid accidental absolute paths.
    while s.startswith("/"):
        s = s[1:]
    # Collapse '.' segments conservatively.
    try:
        p = PurePosixPath(s)
        s = p.as_posix()
    except Exception:
        _LOG.debug("Failed to canonicalize POSIX relpath", exc_info=True)
    if s == ".":
        return ""
    return s


def _canon_asset_root(x: Any) -> str:
    # Asset roots are stored as project-portable POSIX-ish paths (often relative).
    s = _canon_text(x)
    if not s:
        return ""
    s = s.replace("\\", "/")
    # Avoid trailing slash noise.
    while s.endswith("/") and len(s) > 1:
        s = s[:-1]
    return s


def _canon_var_key(x: Any) -> str:
    # Keep the key stable; higher-level UI can validate more strictly.
    return _canon_text(x)


def _canon_str_list(x: Any) -> list[str]:
    if not isinstance(x, list):
        return []
    out: list[str] = []
    for v in x:
        s = _canon_text(v)
        if s:
            out.append(s)
    return out


def canonicalize_node_payload(node: NodeData, *, script_id: str | None = None) -> bool:
    """Canonicalize a single node in-place.

    Returns True if the payload changed.
    """

    changed = False
    type_name, raw_payload = migrate_node_type_and_payload(node.type_name, node.payload)
    if type_name != node.type_name:
        node.type_name = type_name
        changed = True

    p = normalize_payload_for_type(node.type_name, raw_payload)

    # Common fields.
    if "script_id" in p:
        v = _canon_text(p.get("script_id"))
        if v != p.get("script_id"):
            p["script_id"] = v
            changed = True
    if "entry_tag" in p:
        v = _canon_text(p.get("entry_tag"))
        if v != p.get("entry_tag"):
            p["entry_tag"] = v
            changed = True

    # Assets.
    if "asset_root" in p:
        v = _canon_asset_root(p.get("asset_root"))
        if v != p.get("asset_root"):
            p["asset_root"] = v
            changed = True
    if "path" in p:
        v = _canon_posix_relpath(p.get("path"))
        if v != p.get("path"):
            p["path"] = v
            changed = True

    # Vars.
    if "key" in p:
        v = _canon_var_key(p.get("key"))
        if v != p.get("key"):
            p["key"] = v
            changed = True

    # Enum-ish fields.
    if "property" in p:
        v = _canon_text(p.get("property")).lower()
        if v != p.get("property"):
            p["property"] = v
            changed = True
    if "mode" in p:
        v = _canon_text(p.get("mode")).lower()
        if v != p.get("mode"):
            p["mode"] = v
            changed = True
    if "op" in p:
        op = _canon_text(p.get("op") or "==")
        if op == "≠":
            op = "!="
        if op != p.get("op"):
            p["op"] = op
            changed = True

    # Precomp return selection.
    if "return_end_ids" in p:
        v = _canon_str_list(p.get("return_end_ids"))
        if v != p.get("return_end_ids"):
            p["return_end_ids"] = v
            changed = True

    # Internal: End/Boundary(end) return label.
    try:
        mode = _canon_text(p.get("mode", ""))
        is_endish = node.type_name == TYPE_END or (
            node.type_name == TYPE_BOUNDARY and mode.lower() == "end"
        )
        if is_endish:
            # Use node id as canonical stable unique return label.
            if p.get("return") != node.id.value:
                p["return"] = node.id.value
                changed = True
    except Exception:
        _LOG.debug("Failed to canonicalize endish return label", exc_info=True)

    if p != node.payload:
        node.payload = p
        changed = True

    return changed


def canonicalize_graph(graph: FlowGraph, *, script_id: str | None = None) -> bool:
    changed = False
    for n in list(graph.nodes.values()):
        if canonicalize_node_payload(n, script_id=script_id):
            changed = True

    # Sanitize edges after any type/payload migration.
    # This keeps long-lived in-memory projects resilient across upgrades
    # (e.g. when a node's socket schema changes).
    if graph.edges:
        new_edges: list = []
        for e in list(graph.edges):
            try:
                src_id = str(getattr(e.src.node_id, "value", "") or "")
                dst_id = str(getattr(e.dst.node_id, "value", "") or "")
                if not src_id or not dst_id:
                    continue
                if src_id == dst_id:
                    continue
                src_node = graph.nodes.get(src_id)
                dst_node = graph.nodes.get(dst_id)
                if src_node is None or dst_node is None:
                    continue

                src_sock = (
                    str(getattr(e.src, "socket_name", "") or "out").strip() or "out"
                )
                dst_sock = (
                    str(getattr(e.dst, "socket_name", "") or "in").strip() or "in"
                )

                ss = resolve_socket_spec(src_node.type_name, src_sock)
                ds = resolve_socket_spec(dst_node.type_name, dst_sock)
                if ss is None or ds is None:
                    continue
                if str(getattr(ss, "direction", "")) != "out":
                    continue
                if str(getattr(ds, "direction", "")) != "in":
                    continue
                if str(getattr(ss, "kind", "flow") or "flow") != str(
                    getattr(ds, "kind", "flow") or "flow"
                ):
                    continue

                # De-dup exact edges.
                if any(
                    getattr(x.src.node_id, "value", None) == src_node.id.value
                    and getattr(x.src, "socket_name", None) == src_sock
                    and getattr(x.dst.node_id, "value", None) == dst_node.id.value
                    and getattr(x.dst, "socket_name", None) == dst_sock
                    for x in new_edges
                ):
                    continue

                # Single-in sockets: last edge wins.
                max_in = getattr(ds, "max_in", 1)
                is_single_in = False
                try:
                    is_single_in = bool(max_in is not None and int(max_in) == 1)
                except Exception:
                    _LOG.debug(
                        "Failed to interpret max_in; defaulting to multi-in (preserve edges)",
                        exc_info=True,
                    )
                    is_single_in = False
                if is_single_in:
                    new_edges = [
                        x
                        for x in new_edges
                        if not (
                            getattr(x.dst.node_id, "value", None) == dst_node.id.value
                            and getattr(x.dst, "socket_name", None) == dst_sock
                        )
                    ]

                new_edges.append(e)
            except Exception:
                _LOG.debug("Edge canonicalization failed; skipping edge", exc_info=True)
                continue

        if len(new_edges) != len(graph.edges) or any(
            a is not b for a, b in zip(new_edges, graph.edges)
        ):
            graph.edges = list(new_edges)
            changed = True
    return changed


def _is_endish_node(n: NodeData) -> bool:
    if n.type_name == TYPE_END:
        return True
    if n.type_name == TYPE_BOUNDARY:
        try:
            return _canon_text(n.payload.get("mode", "")).lower() == "end"
        except Exception:
            _LOG.debug("Failed to read boundary mode", exc_info=True)
            return False
    return False


def canonicalize_project(project: FlowProject) -> bool:
    """Canonicalize all scripts and cross-script references.

    This is safe to call frequently; it is conservative and resilient.
    Returns True if any in-memory project data was changed.
    """

    changed = False

    # First pass: per-script node payloads.
    for sid, script in list(project.scripts.items()):
        if canonicalize_graph(script.graph, script_id=str(sid)):
            changed = True

    # Second pass: keep precomp return mapping consistent with end nodes.
    # - prune missing end ids
    # - update legacy `returns` to match the current End.return values
    for sid, script in list(project.scripts.items()):
        g = script.graph
        for node in list(g.nodes.values()):
            if node.type_name not in (
                TYPE_PRECOMP,
                TYPE_OPEN_PRECOMP,
                TYPE_UI_PRECOMP,
                TYPE_INVOKE,
            ):
                continue
            target = _canon_text(node.payload.get("script_id", ""))
            if not target or target not in project.scripts:
                continue

            ids = _canon_str_list(node.payload.get("return_end_ids"))
            if not ids:
                continue

            target_graph = project.scripts[target].graph
            # Valid ends in the target script.
            valid_end_ids: set[str] = set()
            end_returns_by_id: dict[str, str] = {}
            for tn in target_graph.nodes.values():
                if not _is_endish_node(tn):
                    continue
                valid_end_ids.add(tn.id.value)
                end_returns_by_id[tn.id.value] = (
                    _canon_text(tn.payload.get("return", "")) or tn.id.value
                )

            pruned = [x for x in ids if x in valid_end_ids]
            if pruned != ids:
                node.payload["return_end_ids"] = pruned
                changed = True

            # Keep legacy label list aligned for back-compat consumers.
            returns = [end_returns_by_id.get(x, x) for x in pruned]
            if returns and node.payload.get("returns") != returns:
                node.payload["returns"] = returns
                changed = True

    return changed
