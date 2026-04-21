from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from floweditor.core.canonicalize import canonicalize_project
from floweditor.core.graph import EdgeData, FlowGraph, NodeData, NodeId, SocketAddress
from floweditor.core.nodes import (
    migrate_node_type_and_payload,
    normalize_payload_for_type,
    resolve_socket_spec,
)
from floweditor.core.project import FlowProject, Script, ScriptId

_LOG = logging.getLogger(__name__)


def graph_to_dict(graph: FlowGraph) -> dict[str, Any]:
    """Graph payload only (nodes/edges)."""
    return {
        "nodes": [
            {
                "id": n.id.value,
                "type": n.type_name,
                "name": n.name,
                "x": n.x,
                "y": n.y,
                "payload": n.payload,
            }
            for n in graph.nodes.values()
        ],
        "edges": [
            {
                "src": {"node": e.src.node_id.value, "socket": e.src.socket_name},
                "dst": {"node": e.dst.node_id.value, "socket": e.dst.socket_name},
            }
            for e in graph.edges
        ],
    }


def graph_from_dict(graph: FlowGraph, data: dict[str, Any]) -> None:
    # Enable typed socket validation for load-time sanitization.
    graph.set_socket_resolver(resolve_socket_spec)
    graph.clear()

    for n in data.get("nodes", []):
        node_id = NodeId(str(n.get("id")))
        type_name = str(n.get("type", ""))
        raw_payload = n.get("payload", {})

        # Hard-migrate legacy nodes into the consolidated schema.
        type_name, raw_payload = migrate_node_type_and_payload(type_name, raw_payload)

        normalized_payload = normalize_payload_for_type(type_name, raw_payload)

        # Internal return labels: managed under the hood (not user-editable).
        # Use the node id as a stable unique label within the script.
        try:
            mode = str(normalized_payload.get("mode", "") or "").strip().lower()
            is_endish = type_name == "flow.end" or (
                type_name == "flow.boundary" and mode == "end"
            )
            if is_endish:
                normalized_payload["return"] = node_id.value
        except Exception:
            _LOG.debug("Failed to set internal return label during load", exc_info=True)
        node = NodeData(
            id=node_id,
            type_name=type_name,
            name=str(n.get("name", "")),
            x=float(n.get("x", 0.0)),
            y=float(n.get("y", 0.0)),
            payload=normalized_payload,
        )
        graph.nodes[node.id.value] = node

    # Load edges through the model constraint system:
    # - skip edges referencing missing nodes
    # - enforce out->in (legacy) / typed sockets when resolver is present
    # - enforce single incoming per destination socket (last edge wins)
    # - prevent cycles (per kind when possible)
    for e in data.get("edges", []):
        if not isinstance(e, dict):
            continue
        src = e.get("src") or {}
        dst = e.get("dst") or {}
        if not isinstance(src, dict) or not isinstance(dst, dict):
            continue

        src_node = str(src.get("node") or "").strip()
        dst_node = str(dst.get("node") or "").strip()
        if not src_node or not dst_node:
            continue

        src_socket = str(src.get("socket") or "out").strip() or "out"
        dst_socket = str(dst.get("socket") or "in").strip() or "in"

        sa = SocketAddress(node_id=NodeId(src_node), socket_name=src_socket)
        da = SocketAddress(node_id=NodeId(dst_node), socket_name=dst_socket)

        # Replace incoming for the specific destination socket only when it's a single-in socket.
        # For multi-in sockets (max_in is None or >1), preserve all edges.
        try:
            dst_node_obj = graph.nodes.get(da.node_id.value)
            dst_spec = (
                resolve_socket_spec(dst_node_obj.type_name, da.socket_name)
                if dst_node_obj is not None
                else None
            )
            max_in = getattr(dst_spec, "max_in", 1) if dst_spec is not None else 1
            is_single_in = bool(max_in is not None and int(max_in) == 1)
        except Exception:
            _LOG.debug(
                "Failed to resolve destination socket spec; defaulting to multi-in (preserve edges)",
                exc_info=True,
            )
            is_single_in = False
        if is_single_in:
            graph.edges = [
                edge
                for edge in graph.edges
                if not (
                    edge.dst.node_id.value == da.node_id.value
                    and edge.dst.socket_name == da.socket_name
                )
            ]

        # Prefer model constraints, but be resilient to unknown node/socket types:
        # keep edges even if we cannot validate them against typed socket specs.
        if not graph.try_add_edge(sa, da, allow_replace_incoming=True):
            try:
                if sa.node_id.value == da.node_id.value:
                    continue
                if any(edge.src == sa and edge.dst == da for edge in graph.edges):
                    continue
                if (
                    sa.node_id.value not in graph.nodes
                    or da.node_id.value not in graph.nodes
                ):
                    continue
                graph.edges.append(EdgeData(src=sa, dst=da))
                _LOG.debug(
                    "Preserved edge without socket validation (unknown node/socket type)"
                )
            except Exception:
                _LOG.debug(
                    "Failed to preserve edge after validation rejection", exc_info=True
                )


def project_to_dict(project: FlowProject) -> dict[str, Any]:
    return {
        "version": 2,
        "project": dict(project.project_settings),
        "active_script": project.active_script_id,
        "scripts": [
            {
                "id": s.id.value,
                "name": s.name,
                "group_path": list(s.group_path),
                "graph": graph_to_dict(s.graph),
            }
            for s in project.scripts.values()
        ],
    }


def project_from_dict(project: FlowProject, data: dict[str, Any]) -> None:
    project.project_settings = {}
    project.scripts = {}
    project.active_script_id = None

    proj = data.get("project", {})
    project.project_settings = dict(proj) if isinstance(proj, dict) else {}
    project.active_script_id = (
        data.get("active_script")
        if isinstance(data.get("active_script"), str)
        else None
    )

    scripts = data.get("scripts", [])
    if isinstance(scripts, list):
        for s in scripts:
            if not isinstance(s, dict):
                continue
            sid = s.get("id")
            if not isinstance(sid, str) or not sid:
                continue
            name = str(s.get("name", "Script"))
            gp = s.get("group_path", [])
            group_path = [str(x) for x in gp] if isinstance(gp, list) else []

            g = FlowGraph()
            g_payload = s.get("graph", {})
            if isinstance(g_payload, dict):
                graph_from_dict(g, g_payload)

            project.scripts[sid] = Script(
                id=ScriptId(sid), name=name, group_path=group_path, graph=g
            )

    # Fix up active script.
    project.ensure_default_script()

    # Ensure everything is in canonical in-memory form (including cross-script mappings).
    try:
        canonicalize_project(project)
    except Exception:
        _LOG.debug(
            "canonicalize_project failed during load; continuing with non-canonical in-memory state",
            exc_info=True,
        )


def save_project_to_path(project: FlowProject, path: Path) -> None:
    # Persist in a stable canonical form to reduce churn and keep refs consistent.
    try:
        canonicalize_project(project)
    except Exception:
        _LOG.debug(
            "canonicalize_project failed before save; continuing with best-effort payload",
            exc_info=True,
        )
    payload = project_to_dict(project)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def load_project_from_path(project: FlowProject, path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Invalid project file")

    # Back-compat: legacy single-graph file
    if "scripts" not in data and "nodes" in data:
        project.project_settings = (
            dict(data.get("project", {}))
            if isinstance(data.get("project", {}), dict)
            else {}
        )
        project.scripts = {}
        project.active_script_id = None
        sid = project.add_script(name="Main")
        graph_from_dict(project.scripts[sid].graph, data)
        project.active_script_id = sid
        return

    project_from_dict(project, data)
