from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtGui import QUndoCommand

from floweditor.core.graph import EdgeData, FlowGraph, NodeData, NodeId, SocketAddress


@dataclass(frozen=True)
class NodeSnapshot:
    id_value: str
    type_name: str
    name: str
    x: float
    y: float
    payload: dict[str, Any]


class AddNodeCommand(QUndoCommand):
    def __init__(
        self, graph: FlowGraph, snapshot: NodeSnapshot, *, text: str = "Add Node"
    ) -> None:
        super().__init__(text)
        self._graph = graph
        self._snap = snapshot

    def redo(self) -> None:
        if self._snap.id_value in self._graph.nodes:
            return
        node = NodeData(
            id=NodeId(self._snap.id_value),
            type_name=self._snap.type_name,
            name=self._snap.name,
            x=self._snap.x,
            y=self._snap.y,
            payload=dict(self._snap.payload),
        )
        try:
            mode = str(node.payload.get("mode", "") or "").strip().lower()
            is_endish = node.type_name == "flow.end" or (
                node.type_name == "flow.boundary" and mode == "end"
            )
            if is_endish:
                node.payload["return"] = node.id.value
        except Exception:
            pass
        self._graph.nodes[node.id.value] = node

    def undo(self) -> None:
        self._graph.remove_node(NodeId(self._snap.id_value))


class MoveNodeCommand(QUndoCommand):
    def __init__(
        self,
        graph: FlowGraph,
        *,
        node_id: str,
        from_xy: tuple[float, float],
        to_xy: tuple[float, float],
        text: str = "Move Node",
    ) -> None:
        super().__init__(text)
        self._graph = graph
        self._node_id = node_id
        self._from = from_xy
        self._to = to_xy

    def redo(self) -> None:
        self._graph.set_node_pos(NodeId(self._node_id), self._to[0], self._to[1])

    def undo(self) -> None:
        self._graph.set_node_pos(NodeId(self._node_id), self._from[0], self._from[1])


class AddEdgeCommand(QUndoCommand):
    def __init__(
        self,
        graph: FlowGraph,
        *,
        src_node: str,
        src_socket: str,
        dst_node: str,
        dst_socket: str,
        text: str = "Add Connection",
    ) -> None:
        super().__init__(text)
        self._graph = graph
        self._src = SocketAddress(node_id=NodeId(src_node), socket_name=src_socket)
        self._dst = SocketAddress(node_id=NodeId(dst_node), socket_name=dst_socket)

    def redo(self) -> None:
        # FlowGraph enforces duplicates, single-incoming, and acyclic topology.
        self._graph.try_add_edge(self._src, self._dst)

    def undo(self) -> None:
        self._graph.remove_edge(self._src, self._dst)


class ReplaceIncomingEdgeCommand(QUndoCommand):
    def __init__(
        self,
        graph: FlowGraph,
        *,
        src_node: str,
        src_socket: str,
        dst_node: str,
        dst_socket: str,
        text: str = "Replace Connection",
    ) -> None:
        super().__init__(text)
        self._graph = graph
        self._src = SocketAddress(node_id=NodeId(src_node), socket_name=src_socket)
        self._dst = SocketAddress(node_id=NodeId(dst_node), socket_name=dst_socket)
        self._prev_edges: list[tuple[SocketAddress, SocketAddress]] = []

    def redo(self) -> None:
        # Validate first; if invalid, do nothing.
        if not self._graph.can_add_edge(
            self._src, self._dst, allow_replace_incoming=True
        ):
            self._prev_edges = []
            return

        # Snapshot and remove any existing incoming edges to this dst socket.
        self._prev_edges = [
            (e.src, e.dst)
            for e in self._graph.edges
            if e.dst.node_id.value == self._dst.node_id.value
            and e.dst.socket_name == self._dst.socket_name
        ]
        if self._prev_edges:
            self._graph.edges = [
                e
                for e in self._graph.edges
                if not (
                    e.dst.node_id.value == self._dst.node_id.value
                    and e.dst.socket_name == self._dst.socket_name
                )
            ]

        # Add the new edge.
        if not self._graph.try_add_edge(
            self._src, self._dst, allow_replace_incoming=True
        ):
            # Shouldn't happen after can_add_edge, but be resilient.
            for src, dst in self._prev_edges:
                self._graph.try_add_edge(src, dst, allow_replace_incoming=True)
            self._prev_edges = []

    def undo(self) -> None:
        # Remove the new edge.
        self._graph.remove_edge(self._src, self._dst)
        # Restore previous incoming edges.
        for src, dst in self._prev_edges:
            if any(e.src == src and e.dst == dst for e in self._graph.edges):
                continue
            self._graph.try_add_edge(src, dst, allow_replace_incoming=True)


class DeleteEdgeCommand(QUndoCommand):
    def __init__(
        self,
        graph: FlowGraph,
        *,
        src_node: str,
        src_socket: str,
        dst_node: str,
        dst_socket: str,
        text: str = "Delete Connection",
    ) -> None:
        super().__init__(text)
        self._graph = graph
        self._src = SocketAddress(node_id=NodeId(src_node), socket_name=src_socket)
        self._dst = SocketAddress(node_id=NodeId(dst_node), socket_name=dst_socket)

    def redo(self) -> None:
        self._graph.remove_edge(self._src, self._dst)

    def undo(self) -> None:
        # Defensive: only restore if endpoints still exist.
        if (
            self._src.node_id.value not in self._graph.nodes
            or self._dst.node_id.value not in self._graph.nodes
        ):
            return
        if any(e.src == self._src and e.dst == self._dst for e in self._graph.edges):
            return
        # Use model validation; undo order should make this succeed.
        self._graph.try_add_edge(self._src, self._dst, allow_replace_incoming=True)


class DeleteNodesCommand(QUndoCommand):
    """Delete a set of nodes (and incident edges) with undo support."""

    def __init__(
        self, graph: FlowGraph, *, node_ids: list[str], text: str = "Delete"
    ) -> None:
        super().__init__(text)
        self._graph = graph
        # Preserve order but de-dupe.
        seen: set[str] = set()
        self._node_ids: list[str] = []
        for nid in node_ids:
            s = str(nid or "").strip()
            if not s or s in seen:
                continue
            seen.add(s)
            self._node_ids.append(s)

        self._node_snaps: list[NodeSnapshot] = []
        self._edge_snaps: list[EdgeData] = []

    def _capture_if_needed(self) -> None:
        if self._node_snaps or self._edge_snaps:
            return

        # Snapshot nodes.
        for nid in self._node_ids:
            n = self._graph.nodes.get(nid)
            if n is None:
                continue
            self._node_snaps.append(
                NodeSnapshot(
                    id_value=n.id.value,
                    type_name=n.type_name,
                    name=n.name,
                    x=float(n.x),
                    y=float(n.y),
                    payload=dict(n.payload or {}),
                )
            )

        removed = {s.id_value for s in self._node_snaps}
        if not removed:
            return

        # Snapshot all edges touching the removed nodes.
        for e in self._graph.edges:
            if e.src.node_id.value in removed or e.dst.node_id.value in removed:
                self._edge_snaps.append(EdgeData(src=e.src, dst=e.dst))

    def redo(self) -> None:
        self._capture_if_needed()
        for snap in self._node_snaps:
            self._graph.remove_node(NodeId(snap.id_value))

    def undo(self) -> None:
        # Restore nodes first.
        for snap in self._node_snaps:
            if snap.id_value in self._graph.nodes:
                continue
            self._graph.nodes[snap.id_value] = NodeData(
                id=NodeId(snap.id_value),
                type_name=snap.type_name,
                name=snap.name,
                x=snap.x,
                y=snap.y,
                payload=dict(snap.payload),
            )

        # Restore edges exactly as they were.
        existing = {(e.src, e.dst) for e in self._graph.edges}
        for e in self._edge_snaps:
            if (e.src, e.dst) in existing:
                continue
            # Only restore if endpoints exist.
            if (
                e.src.node_id.value not in self._graph.nodes
                or e.dst.node_id.value not in self._graph.nodes
            ):
                continue
            self._graph.edges.append(EdgeData(src=e.src, dst=e.dst))
            existing.add((e.src, e.dst))


class SetNodePayloadCommand(QUndoCommand):
    def __init__(
        self,
        graph: FlowGraph,
        *,
        node_id: str,
        new_payload: dict[str, Any],
        text: str = "Edit Node",
    ) -> None:
        super().__init__(text)
        self._graph = graph
        self._node_id = node_id
        self._new = dict(new_payload or {})
        self._old: dict[str, Any] | None = None

    def redo(self) -> None:
        node = self._graph.nodes.get(self._node_id)
        if node is None:
            return
        if self._old is None:
            self._old = dict(node.payload or {})
        node.payload = dict(self._new)

    def undo(self) -> None:
        node = self._graph.nodes.get(self._node_id)
        if node is None:
            return
        if self._old is not None:
            node.payload = dict(self._old)
