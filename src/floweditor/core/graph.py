from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

SocketResolver = Any  # Callable[[str, str], Any] (kept loose to avoid circular imports)


@dataclass(frozen=True)
class NodeId:
    value: str

    @staticmethod
    def new() -> "NodeId":
        return NodeId(str(uuid4()))


@dataclass
class NodeData:
    id: NodeId
    type_name: str
    name: str = ""
    x: float = 0.0
    y: float = 0.0
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SocketAddress:
    node_id: NodeId
    socket_name: str


@dataclass
class EdgeData:
    src: SocketAddress
    dst: SocketAddress


class FlowGraph:
    """Pure data model for nodes/edges.

    UI code should mirror this model; concrete node types can interpret `payload`.
    """

    def __init__(self) -> None:
        self.nodes: dict[str, NodeData] = {}
        self.edges: list[EdgeData] = []
        self.project: dict[str, Any] = {}

        # VN-style flows frequently loop (menus, hubs). Keep self-loops disallowed,
        # but allow cycles by default.
        self.prevent_cycles: bool = False

        # Optional hook to enforce richer socket compatibility without coupling the graph
        # module to node spec definitions (avoids import cycles).
        # Resolver contract: resolver(type_name, socket_name) -> object with attrs:
        #   - direction: "in"|"out"
        #   - kind: "flow"|"ui"|...
        #   - max_in: int|None (only meaningful for direction == "in")
        self._socket_resolver: SocketResolver | None = None

    def set_socket_resolver(self, resolver: SocketResolver | None) -> None:
        self._socket_resolver = resolver

    def clear(self) -> None:
        self.nodes.clear()
        self.edges.clear()
        self.project.clear()

    def add_node(
        self,
        type_name: str,
        x: float = 0.0,
        y: float = 0.0,
        *,
        name: str = "",
    ) -> NodeData:
        node = NodeData(id=NodeId.new(), type_name=type_name, name=name, x=x, y=y)
        self.nodes[node.id.value] = node
        return node

    def set_node_name(self, node_id: NodeId, name: str) -> None:
        node = self.nodes.get(node_id.value)
        if not node:
            return
        node.name = name

    def remove_node(self, node_id: NodeId) -> None:
        self.nodes.pop(node_id.value, None)
        self.edges = [
            e
            for e in self.edges
            if e.src.node_id.value != node_id.value
            and e.dst.node_id.value != node_id.value
        ]

    def set_node_pos(self, node_id: NodeId, x: float, y: float) -> None:
        node = self.nodes.get(node_id.value)
        if not node:
            return
        node.x = x
        node.y = y

    def add_edge(self, src: SocketAddress, dst: SocketAddress) -> None:
        # Backwards-compatible: callers may ignore the return value.
        self.try_add_edge(src, dst)

    def try_add_edge(
        self,
        src: SocketAddress,
        dst: SocketAddress,
        *,
        allow_replace_incoming: bool = False,
    ) -> bool:
        if not self.can_add_edge(
            src, dst, allow_replace_incoming=allow_replace_incoming
        ):
            return False
        self.edges.append(EdgeData(src=src, dst=dst))
        return True

    def can_add_edge(
        self,
        src: SocketAddress,
        dst: SocketAddress,
        *,
        allow_replace_incoming: bool = False,
    ) -> bool:
        # Validate nodes exist.
        if src.node_id.value not in self.nodes or dst.node_id.value not in self.nodes:
            return False

        # If a socket resolver is configured, enforce per-socket direction + kind.
        if self._socket_resolver is not None:
            try:
                src_node = self.nodes.get(src.node_id.value)
                dst_node = self.nodes.get(dst.node_id.value)
                if src_node is None or dst_node is None:
                    return False

                src_spec = self._socket_resolver(src_node.type_name, src.socket_name)
                dst_spec = self._socket_resolver(dst_node.type_name, dst.socket_name)
                if src_spec is None or dst_spec is None:
                    return False

                if getattr(src_spec, "direction", None) != "out":
                    return False
                if getattr(dst_spec, "direction", None) != "in":
                    return False

                src_kind = str(getattr(src_spec, "kind", "flow") or "flow")
                dst_kind = str(getattr(dst_spec, "kind", "flow") or "flow")
                if src_kind != dst_kind:
                    return False
            except Exception:
                # If resolver is misbehaving, fall back to legacy behavior.
                src_spec = None
                dst_spec = None
        else:
            src_spec = None
            dst_spec = None

        # Legacy fallback: only support `out -> in`.
        if src_spec is None and dst_spec is None:
            if src.socket_name != "out" or dst.socket_name != "in":
                return False

        # No self loops.
        if src.node_id.value == dst.node_id.value:
            return False

        # Avoid exact duplicates.
        if any(e.src == src and e.dst == dst for e in self.edges):
            return False

        # Constraint: allow fan-out, but incoming may be limited per-destination socket.
        # max_in semantics:
        # - None => unlimited incoming
        # - 0/negative => treated as unlimited (defensive)
        # - positive => maximum incoming count
        max_in = getattr(dst_spec, "max_in", 1) if dst_spec is not None else 1
        if max_in is not None:
            try:
                max_in_i = int(max_in)
            except Exception:
                max_in_i = 1
            if max_in_i > 0:
                # Only allow "replace incoming" behavior for true single-in sockets.
                if not (allow_replace_incoming and max_in_i == 1):
                    incoming = [
                        e
                        for e in self.edges
                        if e.dst.node_id.value == dst.node_id.value
                        and e.dst.socket_name == dst.socket_name
                    ]
                    if len(incoming) >= max_in_i:
                        return False

        # Topology constraint: optionally prevent cycles.
        if self.prevent_cycles:
            if self._socket_resolver is not None and src_spec is not None:
                try:
                    kind = str(getattr(src_spec, "kind", "flow") or "flow")
                except Exception:
                    kind = "flow"
                if self._would_create_cycle(
                    src.node_id.value, dst.node_id.value, kind=kind
                ):
                    return False
            else:
                if self._would_create_cycle(
                    src.node_id.value, dst.node_id.value, kind="flow"
                ):
                    return False

        return True

    def _edge_kind(self, e: EdgeData) -> str:
        if self._socket_resolver is None:
            return "flow"
        try:
            src_node = self.nodes.get(e.src.node_id.value)
            if src_node is None:
                return "flow"
            s = self._socket_resolver(src_node.type_name, e.src.socket_name)
            k = getattr(s, "kind", "flow") if s is not None else "flow"
            return str(k or "flow")
        except Exception:
            return "flow"

    def _would_create_cycle(
        self, src_node_id_value: str, dst_node_id_value: str, *, kind: str = "flow"
    ) -> bool:
        # Adding src -> dst creates a cycle iff src is reachable from dst.
        if src_node_id_value == dst_node_id_value:
            return True

        stack = [dst_node_id_value]
        seen: set[str] = set()
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            if cur == src_node_id_value:
                return True
            for e in self.edges:
                if kind and self._edge_kind(e) != kind:
                    continue
                if e.src.node_id.value == cur:
                    nxt = e.dst.node_id.value
                    if nxt not in seen:
                        stack.append(nxt)
        return False

    def remove_edge(self, src: SocketAddress, dst: SocketAddress) -> None:
        self.edges = [e for e in self.edges if not (e.src == src and e.dst == dst)]

    def mean_node_position(self) -> tuple[float, float] | None:
        if not self.nodes:
            return None

        sx = 0.0
        sy = 0.0
        for n in self.nodes.values():
            sx += n.x
            sy += n.y

        count = float(len(self.nodes))
        return (sx / count, sy / count)
