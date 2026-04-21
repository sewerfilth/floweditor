from __future__ import annotations

import logging

from floweditor.core.nodes import resolve_socket_spec
from floweditor.core.project import FlowProject
from floweditor.core.registry import NodeRegistry
from floweditor.runtime.ir import (
    RuntimeEdge,
    RuntimeNode,
    RuntimeProject,
    RuntimeScript,
)

_LOG = logging.getLogger(__name__)


def compile_project(project: FlowProject, registry: NodeRegistry) -> RuntimeProject:
    """Compile the editor project into a runtime-friendly representation.

    This is a scaffold: it keeps nodes mostly opaque (type+payload) and preserves
    connectivity. Runtime can then interpret known node types.

    Extension points:
    - NodeRegistry can be extended with new node types.
    - A future version can add per-node compilers for richer IR.
    """

    out = RuntimeProject(
        project_settings=dict(project.project_settings),
        scripts={},
        active_script=project.active_script_id,
    )

    for sid, script in project.scripts.items():
        rs = RuntimeScript(id=sid, name=script.name, group_path=list(script.group_path))

        for nid, node in script.graph.nodes.items():
            # Ensure node has a stable name even if empty.
            name = node.name.strip() or node.type_name
            rs.nodes[nid] = RuntimeNode(
                id=nid, type_name=node.type_name, name=name, payload=dict(node.payload)
            )

        for edge in script.graph.edges:
            kind = "flow"
            try:
                src_node = script.graph.nodes.get(edge.src.node_id.value)
                if src_node is not None:
                    ss = resolve_socket_spec(
                        src_node.type_name, edge.src.socket_name or "out"
                    )
                    if ss is not None:
                        kind = str(getattr(ss, "kind", "flow") or "flow")
            except Exception:
                _LOG.debug(
                    "Failed to resolve socket spec for edge kind; defaulting to flow",
                    exc_info=True,
                )
                kind = "flow"
            rs.edges.append(
                RuntimeEdge(
                    src_node=edge.src.node_id.value,
                    src_socket=edge.src.socket_name or "out",
                    dst_node=edge.dst.node_id.value,
                    dst_socket=edge.dst.socket_name or "in",
                    kind=kind,
                )
            )

        out.scripts[sid] = rs

    return out


def build_adjacency(script: RuntimeScript) -> dict[str, list[str]]:
    adj: dict[str, list[str]] = {nid: [] for nid in script.nodes}
    for e in script.edges:
        if getattr(e, "kind", "flow") != "flow":
            continue
        adj.setdefault(e.src_node, []).append(e.dst_node)
    return adj


def reachable_nodes(
    script: RuntimeScript, *, start_nodes: list[str] | None = None
) -> set[str]:
    adj = build_adjacency(script)
    starts = start_nodes or list(script.nodes.keys())

    seen: set[str] = set()
    stack = list(starts)
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        if n not in script.nodes:
            continue
        seen.add(n)
        stack.extend(adj.get(n, []))
    return seen


def enumerate_paths(
    script: RuntimeScript,
    *,
    start_node: str,
    max_paths: int = 200,
    max_steps: int = 2000,
) -> list[list[str]]:
    """Best-effort path enumeration.

    Visual novel graphs can branch/cycle; this is bounded and intended for tooling.
    """

    adj = build_adjacency(script)
    paths: list[list[str]] = []

    stack: list[tuple[str, list[str]]] = [(start_node, [start_node])]
    steps = 0

    while stack and len(paths) < max_paths and steps < max_steps:
        node, path = stack.pop()
        steps += 1

        outs = adj.get(node, [])
        if not outs:
            paths.append(path)
            continue

        for nxt in outs:
            if nxt in path:
                # Prevent infinite loops; represent cycle as a terminated path.
                paths.append(path + [nxt])
                continue
            stack.append((nxt, path + [nxt]))

    return paths
