from __future__ import annotations

import json
from typing import Any, Callable

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
    QUndoStack,
)
from PySide6.QtWidgets import (
    QGraphicsScene,
    QGraphicsView,
    QInputDialog,
    QLineEdit,
    QMenu,
    QMessageBox,
    QWidgetAction,
)

try:
    from shiboken6 import isValid as _qt_is_valid
except Exception:  # pragma: no cover

    def _qt_is_valid(obj) -> bool:  # type: ignore[no-redef]
        return obj is not None


from floweditor.core.graph import FlowGraph, NodeId, SocketAddress
from floweditor.core.nodes import (
    TYPE_HEAD_VIEWER,
    default_payload_for_type,
    get_node_spec,
    resolve_socket_spec,
)
from floweditor.core.registry import NodeRegistry
from floweditor.core.scene_items import ConnectionItem, NodeItem
from floweditor.core.settings import EditorSettings
from floweditor.core.undo import (
    AddEdgeCommand,
    AddNodeCommand,
    DeleteEdgeCommand,
    DeleteNodesCommand,
    MoveNodeCommand,
    NodeSnapshot,
    ReplaceIncomingEdgeCommand,
)


class FlowScene(QGraphicsScene):
    nodeMoved = Signal(str)

    def __init__(
        self,
        graph: FlowGraph,
        *,
        var_type_resolver: Callable[[str], str | None] | None = None,
    ) -> None:
        super().__init__()
        self._graph = graph
        self._var_type_resolver = var_type_resolver
        self._data_type_hints: dict[tuple[str, str], str] = {}

        # When True, node drags update connection visuals but do not write to the graph
        # or emit nodeMoved (prevents expensive downstream refresh during interactive move).
        self.suppress_live_node_pos_updates: bool = False

        self._node_items: dict[str, NodeItem] = {}
        self._edge_items: list[tuple[str, str, str, str, ConnectionItem]] = []

        self.setSceneRect(-5000, -5000, 10000, 10000)
        self.refresh_from_graph()

    def refresh_from_graph(self) -> None:
        self._data_type_hints = self._build_data_type_hints()

        connected: dict[str, set[str]] = {}
        for edge in self._graph.edges:
            try:
                src_sock = edge.src.socket_name or "out"
                dst_sock = edge.dst.socket_name or "in"
                connected.setdefault(edge.src.node_id.value, set()).add(str(src_sock))
                connected.setdefault(edge.dst.node_id.value, set()).add(str(dst_sock))
            except Exception:
                pass

        self.clear()
        self._node_items.clear()
        self._edge_items.clear()
        for node in self._graph.nodes.values():
            item = NodeItem(
                node,
                var_type_resolver=self._var_type_resolver,
                data_type_resolver=self._resolve_data_socket_type_hint,
                connected_socket_names=connected.get(node.id.value, set()),
            )
            self._node_items[node.id.value] = item
            self.addItem(item)

        for edge in self._graph.edges:
            src_item = self._node_items.get(edge.src.node_id.value)
            dst_item = self._node_items.get(edge.dst.node_id.value)
            if not src_item or not dst_item:
                continue
            src_socket = edge.src.socket_name or "out"
            dst_socket = edge.dst.socket_name or "in"

            kind = "flow"
            try:
                src_node = self._graph.nodes.get(edge.src.node_id.value)
                if src_node is not None:
                    ss = resolve_socket_spec(src_node.type_name, str(src_socket))
                    if ss is not None:
                        kind = str(getattr(ss, "kind", "flow") or "flow")
            except Exception:
                kind = "flow"

            p0 = src_item.socket_scene_pos(src_socket)
            p1 = dst_item.socket_scene_pos(dst_socket)
            conn = ConnectionItem(
                p0,
                p1,
                src_node_id=edge.src.node_id.value,
                src_socket=src_socket,
                dst_node_id=edge.dst.node_id.value,
                dst_socket=dst_socket,
                kind=kind,
            )
            self.addItem(conn)
            self._edge_items.append(
                (
                    edge.src.node_id.value,
                    src_socket,
                    edge.dst.node_id.value,
                    dst_socket,
                    conn,
                )
            )

    def add_node_item(self, node_id_value: str) -> None:
        node = self._graph.nodes.get(node_id_value)
        if not node:
            return
        # Recompute type hints (cheap) so newly-created nodes participate in propagation.
        self._data_type_hints = self._build_data_type_hints()

        connected: set[str] = set()
        for edge in self._graph.edges:
            try:
                if edge.src.node_id.value == node.id.value:
                    connected.add(str(edge.src.socket_name or "out"))
                if edge.dst.node_id.value == node.id.value:
                    connected.add(str(edge.dst.socket_name or "in"))
            except Exception:
                pass
        item = NodeItem(
            node,
            var_type_resolver=self._var_type_resolver,
            data_type_resolver=self._resolve_data_socket_type_hint,
            connected_socket_names=connected,
        )
        self._node_items[node.id.value] = item
        self.addItem(item)

    def set_var_type_resolver(
        self, resolver: Callable[[str], str | None] | None
    ) -> None:
        self._var_type_resolver = resolver
        self._data_type_hints = self._build_data_type_hints()

    def _resolve_data_socket_type_hint(
        self, node_id_value: str, socket_name: str
    ) -> str | None:
        return self._data_type_hints.get((str(node_id_value), str(socket_name)))

    def _build_data_type_hints(self) -> dict[tuple[str, str], str]:
        """Best-effort data type propagation for pin coloring.

        Propagates concrete types (int/float/bool/text/json) through connected
        data sockets that are unspecified/auto.
        """

        allowed = {"int", "float", "bool", "text", "json"}

        def _is_known(t: str | None) -> bool:
            if not t:
                return False
            return str(t).strip().lower() in allowed

        def _norm(t: str | None) -> str | None:
            if not t:
                return None
            tn = str(t).strip().lower()
            return tn if tn in allowed else None

        # Seed hints from node specs and node payload (vars.value as=..., var schema, etc).
        hints: dict[tuple[str, str], str] = {}
        for node in (self._graph.nodes or {}).values():
            spec = get_node_spec(str(node.type_name or ""))
            if spec is None or not getattr(spec, "sockets", None):
                continue
            for ss in spec.sockets or ():
                if str(getattr(ss, "kind", "flow") or "flow") != "data":
                    continue
                nid = node.id.value
                sn = str(getattr(ss, "name", "") or "")
                base = _norm(getattr(ss, "data_type", None))
                if base is not None:
                    hints[(nid, sn)] = base

            # Dynamic per-node hints.
            try:
                tn = str(node.type_name or "").strip().lower()
                if tn == "vars.value":
                    # Explicit As type wins.
                    as_t = (
                        str((node.payload or {}).get("as", "auto") or "auto")
                        .strip()
                        .lower()
                    )
                    if as_t in allowed:
                        hints[(node.id.value, "value")] = as_t
                    elif as_t == "auto" and self._var_type_resolver is not None:
                        key = str((node.payload or {}).get("key", "") or "").strip()
                        if key:
                            vt = _norm(self._var_type_resolver(key))
                            if vt is not None:
                                hints[(node.id.value, "value")] = vt

                if tn == "vars.set" and self._var_type_resolver is not None:
                    key = str((node.payload or {}).get("key", "") or "").strip()
                    if key:
                        vt = _norm(self._var_type_resolver(key))
                        if vt is not None:
                            hints[(node.id.value, "value")] = vt

                # Cast nodes: treat their input as the cast target type (for upstream coloring).
                if tn in (
                    "vars.to_int",
                    "vars.to_float",
                    "vars.to_bool",
                    "vars.to_text",
                ):
                    out_t = (
                        "int"
                        if tn.endswith("_int")
                        else (
                            "float"
                            if tn.endswith("_float")
                            else "bool" if tn.endswith("_bool") else "text"
                        )
                    )
                    hints[(node.id.value, "in")] = out_t
            except Exception:
                pass

        # Iterate until fixed point (small graphs; keep it cheap).
        for _ in range(8):
            changed = False
            for e in self._graph.edges or []:
                src_n = str(e.src.node_id.value)
                src_s = str(e.src.socket_name)
                dst_n = str(e.dst.node_id.value)
                dst_s = str(e.dst.socket_name)

                try:
                    src_node = self._graph.nodes.get(src_n)
                    dst_node = self._graph.nodes.get(dst_n)
                    if src_node is None or dst_node is None:
                        continue
                    src_spec = resolve_socket_spec(src_node.type_name, src_s)
                    dst_spec = resolve_socket_spec(dst_node.type_name, dst_s)
                    if src_spec is None or dst_spec is None:
                        continue
                    if str(getattr(src_spec, "kind", "flow") or "flow") != "data":
                        continue
                    if str(getattr(dst_spec, "kind", "flow") or "flow") != "data":
                        continue
                except Exception:
                    continue

                a = hints.get((src_n, src_s))
                b = hints.get((dst_n, dst_s))
                if _is_known(a) and not _is_known(b):
                    hints[(dst_n, dst_s)] = str(a).strip().lower()
                    changed = True
                elif _is_known(b) and not _is_known(a):
                    hints[(src_n, src_s)] = str(b).strip().lower()
                    changed = True

            if not changed:
                break

        return hints

    def node_item(self, node_id_value: str) -> NodeItem | None:
        return self._node_items.get(node_id_value)

    def node_items(self) -> list[NodeItem]:
        return list(self._node_items.values())

    def update_connections_for_node(self, node_id_value: str) -> None:
        item = self._node_items.get(node_id_value)
        if not item:
            return

        for src_id, src_socket, dst_id, dst_socket, conn in self._edge_items:
            if src_id != node_id_value and dst_id != node_id_value:
                continue
            src_item = self._node_items.get(src_id)
            dst_item = self._node_items.get(dst_id)
            if not src_item or not dst_item:
                continue
            conn.set_points(
                src_item.socket_scene_pos(src_socket),
                dst_item.socket_scene_pos(dst_socket),
            )

    def on_node_item_moved(self, item: NodeItem) -> None:
        self.update_connections_for_node(item.node_id.value)
        if self.suppress_live_node_pos_updates:
            return
        p = item.pos()
        self._graph.set_node_pos(item.node_id, p.x(), p.y())
        self.nodeMoved.emit(item.node_id.value)


class FlowView(QGraphicsView):
    selectionChanged = Signal(list)

    nodeActivated = Signal(str)

    graphChanged = Signal()

    extractMacroRequested = Signal(dict)

    # Request the app layer create/ensure a variable in project settings.
    # Payload shape (dict):
    #   {"scope": "global"|"local", "script_id": str|None, "key": str, "type": str}
    variableCreateRequested = Signal(object)

    def __init__(
        self,
        graph: FlowGraph,
        *,
        registry: NodeRegistry,
        editor_settings: EditorSettings,
        undo_stack: QUndoStack | None = None,
        script_id: str | None = None,
        project_settings_provider: Callable[[], dict] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._graph = graph
        self._registry = registry
        self._editor_settings = editor_settings
        self._scene: FlowScene | None = None

        # Initialize undo reference early; Qt can deliver events during construction.
        self._undo = undo_stack

        self._script_id = str(script_id) if script_id is not None else None
        self._project_settings_provider = project_settings_provider
        self._var_types_global: dict[str, str] = {}
        self._var_types_locals: dict[str, str] = {}

        # Initialize pan state early; Qt may deliver focus/leave events during construction.
        self._panning = False
        self._pan_start = QPointF()
        self._space_down = False
        self._space_pan = False

        self._connecting = False
        self._temp_connection: ConnectionItem | None = None
        self._connect_src_node_id: str | None = None
        self._connect_src_socket: str | None = None
        self._connect_src_kind: str | None = None
        self._connect_src_dir: str | None = None  # "in" | "out"
        self._connect_hover_dst_node_id: str | None = None
        self._connect_hover_dst_socket: str | None = None
        self._connect_hover_dst_dir: str | None = None  # "in" | "out"

        self._reconnect_macro_open: bool = False

        self._attach_scene(FlowScene(graph, var_type_resolver=None))

        # Prime variable typing if a provider was supplied.
        if self._project_settings_provider is not None:
            try:
                self.refresh_var_schema()
            except Exception:
                pass

    def refresh_var_schema(self) -> None:
        """Refresh cached variable type maps from current project settings."""
        if self._project_settings_provider is None:
            return
        try:
            from floweditor.core.vars import schema_from_project_settings
        except Exception:
            return

        settings = self._project_settings_provider()
        schema = schema_from_project_settings(
            settings if isinstance(settings, dict) else {}
        )
        self._var_types_global = dict(getattr(schema, "types", {}) or {})
        sid = self._script_id
        locals_by = getattr(schema, "locals_types_by_script", {}) or {}
        self._var_types_locals = dict(locals_by.get(sid, {}) or {}) if sid else {}

        def _resolver(key: str) -> str | None:
            k = str(key or "").strip()
            if not k:
                return None
            if sid and k in self._var_types_locals:
                return str(self._var_types_locals.get(k) or "")
            if k in self._var_types_global:
                return str(self._var_types_global.get(k) or "")
            return None

        if self._scene is not None and _qt_is_valid(self._scene):
            self._scene.set_var_type_resolver(_resolver)

        # Rebuild node items so pins repaint with correct types.
        self.refresh_from_graph()

        # Enable typed socket validation in the underlying model.
        try:
            self._graph.set_socket_resolver(resolve_socket_spec)
        except Exception:
            pass

        self.setRenderHint(QPainter.Antialiasing, True)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setDragMode(QGraphicsView.RubberBandDrag)

        self.apply_palette()

        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)

        self._panning = False
        self._pan_start = QPointF()
        self._space_down = False
        self._space_pan = False

        # signals wired in _attach_scene

        self._drag_node_id: str | None = None
        self._drag_start_xy: tuple[float, float] | None = None
        self._drag_start_positions: dict[str, tuple[float, float]] | None = None
        self._drag_mouse_down_scene_pos: QPointF | None = None
        self._drag_press_viewport_pos: QPointF | None = None
        self._drag_started: bool = False
        self._drag_threshold_px: float = 4.0

        # Hover-hold insertion (node into wire).
        self._hover_insert_timer: QTimer | None = None
        self._hover_insert_candidate: tuple[str, str, str, str] | None = None
        self._hover_insert_node_id: str | None = None

    def _event_viewport_pos(self, event) -> QPointF:
        # Prefer Qt6's floating-point API when available; fall back to integer coords.
        try:
            return QPointF(event.position())
        except Exception:
            try:
                return QPointF(event.pos())
            except Exception:
                return QPointF(0.0, 0.0)

    def _viewport_to_scene(self, viewport_pos: QPointF) -> QPointF:
        # Avoid rounding errors under HiDPI / zoom by mapping via the inverted viewport transform.
        try:
            inv, ok = self.viewportTransform().inverted()
            if ok:
                return inv.map(viewport_pos)
        except Exception:
            pass

        # Fallback (will round to integer viewport pixels).
        return self.mapToScene(QPoint(int(viewport_pos.x()), int(viewport_pos.y())))

    def _event_scene_pos(self, event) -> QPointF:
        return self._viewport_to_scene(self._event_viewport_pos(event))

    def refresh_from_graph(self) -> None:
        # If the scene is about to be cleared/refreshed, any temporary connection
        # items may get deleted by Qt. Cancel connect mode first.
        self._cancel_temp_connection()
        if self._scene is not None and _qt_is_valid(self._scene):
            self._scene.refresh_from_graph()

    def _cancel_temp_connection(self) -> None:
        if self._temp_connection is not None and not _qt_is_valid(
            self._temp_connection
        ):
            # Underlying C++ object already deleted.
            self._temp_connection = None

        if self._temp_connection is not None:
            try:
                if self.scene() is not None:
                    self.scene().removeItem(self._temp_connection)
            except Exception:
                pass
            self._temp_connection = None

        self._connecting = False
        self._connect_src_node_id = None
        self._connect_src_socket = None
        self._connect_src_kind = None
        self._connect_src_dir = None
        self._connect_hover_dst_node_id = None
        self._connect_hover_dst_socket = None
        self._connect_hover_dst_dir = None
        try:
            if self.cursor().shape() == Qt.ForbiddenCursor:
                self.setCursor(Qt.ArrowCursor)
        except Exception:
            pass

    def _cancel_hover_insert(self) -> None:
        if self._hover_insert_timer is not None:
            try:
                self._hover_insert_timer.stop()
            except Exception:
                pass
        self._hover_insert_timer = None
        self._hover_insert_candidate = None
        self._hover_insert_node_id = None

    def _best_socket_for_kind(
        self, *, type_name: str, kind: str, direction: str
    ) -> str | None:
        spec = get_node_spec(str(type_name or ""))
        if spec is None or not getattr(spec, "sockets", None):
            return None
        want_kind = str(kind or "flow")
        want_dir = str(direction or "in")
        candidates = [
            s
            for s in (spec.sockets or ())
            if str(getattr(s, "kind", "flow") or "flow") == want_kind
            and str(getattr(s, "direction", "")) == want_dir
        ]
        if not candidates:
            return None

        # Prefer conventional names.
        prefer = "in" if want_dir == "in" else "out"
        for s in candidates:
            if str(getattr(s, "name", "")) == prefer:
                return str(getattr(s, "name", ""))
        return str(getattr(candidates[0], "name", ""))

    def _on_hover_insert_timeout(self) -> None:
        cand = self._hover_insert_candidate
        nid = self._hover_insert_node_id
        if not cand or not nid:
            self._cancel_hover_insert()
            return
        if self._connecting or not self._drag_start_positions:
            self._cancel_hover_insert()
            return

        # Ensure we're still hovering the same connection.
        try:
            vp = self.mapFromGlobal(QCursor.pos())
            item = self.itemAt(vp)
        except Exception:
            item = None
        if not isinstance(item, ConnectionItem):
            self._cancel_hover_insert()
            return

        # Only allow hover-insert on flow wires; viewer/data/ui connections should
        # not be mutated by this UX.
        try:
            if str(getattr(item, "kind", "flow") or "flow") != "flow":
                self._cancel_hover_insert()
                return
        except Exception:
            pass
        src_n = str(getattr(item, "src_node_id", "") or "")
        src_s = str(getattr(item, "src_socket", "") or "")
        dst_n = str(getattr(item, "dst_node_id", "") or "")
        dst_s = str(getattr(item, "dst_socket", "") or "")
        if (src_n, src_s, dst_n, dst_s) != cand:
            self._cancel_hover_insert()
            return

        src_node = self._graph.nodes.get(src_n)
        dst_node = self._graph.nodes.get(dst_n)
        mid_node = self._graph.nodes.get(str(nid))
        if src_node is None or dst_node is None or mid_node is None:
            self._cancel_hover_insert()
            return

        # Determine edge kind.
        try:
            ss = resolve_socket_spec(src_node.type_name, src_s)
            kind = (
                str(getattr(ss, "kind", "flow") or "flow") if ss is not None else "flow"
            )
        except Exception:
            kind = "flow"

        if kind != "flow":
            self._cancel_hover_insert()
            return

        mid_in = self._best_socket_for_kind(
            type_name=mid_node.type_name, kind=kind, direction="in"
        )
        mid_out = self._best_socket_for_kind(
            type_name=mid_node.type_name, kind=kind, direction="out"
        )
        if not mid_in or not mid_out:
            self._cancel_hover_insert()
            return

        src_addr = SocketAddress(node_id=NodeId(src_n), socket_name=src_s)
        dst_addr = SocketAddress(node_id=NodeId(dst_n), socket_name=dst_s)
        mid_in_addr = SocketAddress(
            node_id=NodeId(mid_node.id.value), socket_name=str(mid_in)
        )
        mid_out_addr = SocketAddress(
            node_id=NodeId(mid_node.id.value), socket_name=str(mid_out)
        )

        # Validate without mutating.
        try:
            ok1 = bool(
                self._graph.can_add_edge(
                    src_addr, mid_in_addr, allow_replace_incoming=True
                )
            )
            ok2 = bool(
                self._graph.can_add_edge(
                    mid_out_addr, dst_addr, allow_replace_incoming=True
                )
            )
        except Exception:
            ok1 = ok2 = False
        if not (ok1 and ok2):
            self._cancel_hover_insert()
            return

        # Perform insertion as a single undo step.
        if self._undo is not None:
            try:
                self._undo.beginMacro("Insert Node")
            except Exception:
                pass
            self._undo.push(
                DeleteEdgeCommand(
                    self._graph,
                    src_node=src_n,
                    src_socket=src_s,
                    dst_node=dst_n,
                    dst_socket=dst_s,
                )
            )
            self._undo.push(
                ReplaceIncomingEdgeCommand(
                    self._graph,
                    src_node=src_n,
                    src_socket=src_s,
                    dst_node=mid_node.id.value,
                    dst_socket=str(mid_in),
                )
            )
            self._undo.push(
                ReplaceIncomingEdgeCommand(
                    self._graph,
                    src_node=mid_node.id.value,
                    src_socket=str(mid_out),
                    dst_node=dst_n,
                    dst_socket=dst_s,
                )
            )
            try:
                self._undo.endMacro()
            except Exception:
                pass
        else:
            # Manual mutation.
            self._graph.remove_edge(src_addr, dst_addr)
            self._graph.edges = [
                e
                for e in self._graph.edges
                if not (
                    e.dst.node_id.value == mid_node.id.value
                    and e.dst.socket_name == str(mid_in)
                )
            ]
            self._graph.try_add_edge(src_addr, mid_in_addr, allow_replace_incoming=True)
            self._graph.edges = [
                e
                for e in self._graph.edges
                if not (e.dst.node_id.value == dst_n and e.dst.socket_name == dst_s)
            ]
            self._graph.try_add_edge(
                mid_out_addr, dst_addr, allow_replace_incoming=True
            )

        if self._scene is not None and _qt_is_valid(self._scene):
            self._scene.refresh_from_graph()
        self._emit_selection()
        self.graphChanged.emit()
        self._cancel_hover_insert()

    def _update_hover_insert(self, viewport_pos: QPointF) -> None:
        if self._connecting or not self._drag_start_positions or not self._drag_node_id:
            self._cancel_hover_insert()
            return
        try:
            item = self.itemAt(viewport_pos.toPoint())
        except Exception:
            item = None
        if not isinstance(item, ConnectionItem):
            self._cancel_hover_insert()
            return

        # Do not trigger hover-insert on viewer/data/ui wires.
        try:
            if str(getattr(item, "kind", "flow") or "flow") != "flow":
                self._cancel_hover_insert()
                return
        except Exception:
            pass
        src_n = getattr(item, "src_node_id", None)
        src_s = getattr(item, "src_socket", None)
        dst_n = getattr(item, "dst_node_id", None)
        dst_s = getattr(item, "dst_socket", None)
        if not (src_n and src_s and dst_n and dst_s):
            self._cancel_hover_insert()
            return
        cand = (str(src_n), str(src_s), str(dst_n), str(dst_s))
        if cand == self._hover_insert_candidate and self._hover_insert_node_id == str(
            self._drag_node_id
        ):
            return

        # Start/restart timer.
        self._hover_insert_candidate = cand
        self._hover_insert_node_id = str(self._drag_node_id)
        if self._hover_insert_timer is None:
            self._hover_insert_timer = QTimer(self)
            self._hover_insert_timer.setSingleShot(True)
            self._hover_insert_timer.timeout.connect(self._on_hover_insert_timeout)
        try:
            self._hover_insert_timer.stop()
            self._hover_insert_timer.start(900)
        except Exception:
            pass

    def _connection_hit_radius_scene(self) -> float:
        # Use a pixel-based target size so sockets remain easy to hit at any zoom.
        try:
            scale = float(self.transform().m11())
        except Exception:
            scale = 1.0
        if scale <= 1e-6:
            scale = 1.0
        return 18.0 / scale

    def _find_nearest_compatible_socket(
        self,
        scene_pos: QPointF,
        *,
        prefer_below: bool = False,
    ) -> tuple[str, str, str, QPointF] | None:
        if self._scene is None or not _qt_is_valid(self._scene):
            return None

        radius = self._connection_hit_radius_scene() * (1.45 if prefer_below else 1.0)
        want_kind = str(self._connect_src_kind or "")
        want_dir = str(self._connect_src_dir or "out")
        target_dir = "in" if want_dir == "out" else "out"

        src_y: float | None = None
        if (
            prefer_below
            and target_dir == "in"
            and self._connect_src_node_id
            and self._connect_src_socket
        ):
            src_item = self._scene.node_item(self._connect_src_node_id)
            if src_item is not None:
                try:
                    src_y = float(
                        src_item.socket_scene_pos(self._connect_src_socket).y()
                    )
                except Exception:
                    src_y = None

        best: tuple[float, str, str, QPointF] | None = None
        for item in self._scene.node_items():
            if (
                self._connect_src_node_id
                and item.node_id.value == self._connect_src_node_id
            ):
                continue

            # Consider known sockets in this editor.
            for sock_name in item.socket_names():
                ss = resolve_socket_spec(item.type_name, sock_name)
                if ss is None:
                    continue
                if str(getattr(ss, "direction", "")) != target_dir:
                    continue
                if (
                    want_kind
                    and str(getattr(ss, "kind", "flow") or "flow") != want_kind
                ):
                    continue

                p = item.socket_scene_pos(sock_name)
                dx = scene_pos.x() - p.x()
                dy = scene_pos.y() - p.y()
                d2 = dx * dx + dy * dy
                if d2 <= radius * radius:
                    score = d2
                    if prefer_below and src_y is not None:
                        dy_from_src = float(p.y()) - float(src_y)
                        if dy_from_src < 0:
                            score = d2 + (dy_from_src * dy_from_src) * 4.0
                    if best is None or score < best[0]:
                        best = (score, item.node_id.value, sock_name, p)
        if best is None:
            return None
        return (best[1], best[2], target_dir, best[3])

    def _emit_selection(self) -> None:
        ids: list[str] = []
        if self._scene is None or not _qt_is_valid(self._scene):
            self.selectionChanged.emit(ids)
            return

        try:
            items = self._scene.selectedItems()
        except RuntimeError:
            # Can occur during shutdown / scene replacement.
            self.selectionChanged.emit(ids)
            return

        for item in items:
            if isinstance(item, NodeItem):
                ids.append(item.node_id.value)
        self.selectionChanged.emit(ids)

    def _attach_scene(self, scene: FlowScene) -> None:
        # Replacing the scene will delete items owned by the old scene.
        self._cancel_temp_connection()
        if self._scene is not None:
            try:
                self._scene.selectionChanged.disconnect(self._emit_selection)
            except Exception:
                pass
        self._scene = scene
        self.setScene(scene)
        scene.selectionChanged.connect(self._emit_selection)
        scene.nodeMoved.connect(lambda _nid: self.graphChanged.emit())

    def set_graph(self, graph: FlowGraph) -> None:
        self._cancel_temp_connection()
        self._graph = graph
        self._attach_scene(FlowScene(graph))
        self.graphChanged.emit()

    def focus_on_graph_mean(self) -> None:
        mean = self._graph.mean_node_position()
        if mean is None:
            self.centerOn(QPointF(0.0, 0.0))
            return
        x, y = mean
        self.centerOn(QPointF(x, y))

    def focus_node(self, node_id_value: str) -> None:
        """Center the view on a node.

        Prefer centering on the actual `NodeItem` (scene truth) so focusing works
        even if the graph positions are temporarily stale (e.g., during drag).
        """

        # If a temporary connection is being dragged, cancel it before changing the view.
        self._cancel_temp_connection()

        if self._scene is not None and _qt_is_valid(self._scene):
            item = self._scene.node_item(node_id_value)
            if item is not None:
                self.centerOn(item)
                return

        node = self._graph.nodes.get(node_id_value)
        if not node:
            return
        self.centerOn(QPointF(float(node.x), float(node.y)))

    def refresh_node_titles(self, node_ids: list[str] | None = None) -> None:
        if self._scene is None or not _qt_is_valid(self._scene):
            return
        ids = node_ids or list(self._graph.nodes.keys())
        for nid in ids:
            node = self._graph.nodes.get(nid)
            item = self._scene.node_item(nid)
            if node and item:
                item.set_name(node.name)
                try:
                    item.set_payload(node.payload)
                except Exception:
                    pass

    def add_node_at_view_center(
        self, type_name: str, *, payload: dict | None = None
    ) -> str:
        center_scene = self.mapToScene(self.viewport().rect().center())
        node_name = self._unique_new_node_name(type_name)
        base_payload = default_payload_for_type(type_name) if payload is None else {}
        snap = NodeSnapshot(
            id_value=NodeId.new().value,
            type_name=type_name,
            name=node_name,
            x=center_scene.x(),
            y=center_scene.y(),
            payload=dict(base_payload | dict(payload or {})),
        )
        if self._undo is not None:
            self._undo.push(AddNodeCommand(self._graph, snap))
        else:
            node = self._graph.add_node(type_name, x=snap.x, y=snap.y, name=snap.name)
            node.payload.update(snap.payload)
            try:
                mode = str(node.payload.get("mode", "") or "").strip().lower()
                is_endish = node.type_name == "flow.end" or (
                    node.type_name == "flow.boundary" and mode == "end"
                )
                if is_endish:
                    node.payload["return"] = node.id.value
            except Exception:
                pass
            if self._scene is not None and _qt_is_valid(self._scene):
                self._scene.add_node_item(node.id.value)
            self.graphChanged.emit()
            return node.id.value
        return snap.id_value

    def add_node_at_scene_pos(
        self, pos: QPointF, type_name: str, *, payload: dict | None = None
    ) -> str:
        node_name = self._unique_new_node_name(type_name)
        base_payload = default_payload_for_type(type_name) if payload is None else {}
        snap = NodeSnapshot(
            id_value=NodeId.new().value,
            type_name=type_name,
            name=node_name,
            x=pos.x(),
            y=pos.y(),
            payload=dict(base_payload | dict(payload or {})),
        )
        if self._undo is not None:
            self._undo.push(AddNodeCommand(self._graph, snap))
        else:
            node = self._graph.add_node(type_name, x=snap.x, y=snap.y, name=snap.name)
            node.payload.update(snap.payload)
            try:
                mode = str(node.payload.get("mode", "") or "").strip().lower()
                is_endish = node.type_name == "flow.end" or (
                    node.type_name == "flow.boundary" and mode == "end"
                )
                if is_endish:
                    node.payload["return"] = node.id.value
            except Exception:
                pass
            if self._scene is not None and _qt_is_valid(self._scene):
                self._scene.add_node_item(node.id.value)
            self.graphChanged.emit()
            return node.id.value
        return snap.id_value

    def _unique_new_node_name(self, type_name: str) -> str:
        base = type_name
        for nt in self._registry:
            if nt.type_name == type_name:
                base = nt.display_name
                break

        used = {n.name.strip() for n in self._graph.nodes.values() if n.name.strip()}
        if base not in used:
            return base

        i = 2
        while True:
            cand = f"{base} {i}"
            if cand not in used:
                return cand
            i += 1

    def contextMenuEvent(self, event) -> None:  # type: ignore[override]
        menu = QMenu(self)

        # UE-style: live search inside the context menu (no popup dialog).
        search_edit = QLineEdit(menu)
        search_edit.setPlaceholderText("Search…")
        search_act = QWidgetAction(menu)
        search_act.setDefaultWidget(search_edit)
        menu.addAction(search_act)
        menu.addSeparator()

        scene_pos = self._event_scene_pos(event)

        def _is_valid_var_key(key: str) -> bool:
            k = str(key or "").strip()
            if not k:
                return False
            if any(ch.isspace() for ch in k):
                return False
            if k.startswith(".") or k.endswith("."):
                return False
            if ".." in k:
                return False
            return True

        def _infer_data_type_for_socket(type_name: str, socket_name: str) -> str | None:
            try:
                ss = resolve_socket_spec(type_name, socket_name)
            except Exception:
                ss = None
            if ss is None:
                return None
            dt = getattr(ss, "data_type", None)
            if not isinstance(dt, str) or not dt.strip():
                return None
            t = dt.strip().lower()
            if t in ("auto", ""):
                return None
            if t in ("int", "float", "bool", "text", "json"):
                return t
            return None

        def _has_incoming(node_id_value: str, socket_name: str) -> bool:
            nid = str(node_id_value or "").strip()
            sn = str(socket_name or "").strip() or "in"
            if not nid:
                return False
            return any(
                e.dst.node_id.value == nid and e.dst.socket_name == sn
                for e in (self._graph.edges or [])
            )

        def _existing_var_keys(*, scope: str) -> set[str]:
            s = str(scope or "global").strip().lower()
            settings = (
                self._project_settings_provider()
                if self._project_settings_provider is not None
                else {}
            )
            ps = dict(settings) if isinstance(settings, dict) else {}

            keys: set[str] = set()
            vd = ps.get("vars_defaults", {})
            if isinstance(vd, dict):
                keys |= {str(k) for k in vd.keys() if isinstance(k, str) and k.strip()}

            st = ps.get("structures", {})
            if isinstance(st, dict):
                for group, items in st.items():
                    if (
                        not isinstance(group, str)
                        or not group.strip()
                        or not isinstance(items, dict)
                    ):
                        continue
                    for name in items.keys():
                        if not isinstance(name, str) or not name.strip():
                            continue
                        keys.add(f"{group.strip()}.{name.strip()}")

            if s == "local" and self._script_id:
                ld = ps.get("locals_defaults", {})
                if isinstance(ld, dict):
                    local_for = ld.get(self._script_id, {})
                    if isinstance(local_for, dict):
                        keys |= {
                            str(k)
                            for k in local_for.keys()
                            if isinstance(k, str) and k.strip()
                        }

            return keys

        def _prompt_var_key(*, default: str) -> str | None:
            text, ok = QInputDialog.getText(
                self, "Create Variable", "Variable key:", text=str(default or "")
            )
            if not ok:
                return None
            k = str(text or "").strip()
            return k

        def _suggest_unique_key(base: str, *, scope: str) -> str:
            b = str(base or "var").strip() or "var"
            existing = _existing_var_keys(scope=scope)
            if b not in existing:
                return b
            i = 2
            while True:
                cand = f"{b}_{i}"
                if cand not in existing:
                    return cand
                i += 1

        def _emit_var_create(*, scope: str, key: str, var_type: str) -> None:
            self.variableCreateRequested.emit(
                {
                    "scope": str(scope or "global"),
                    "script_id": self._script_id,
                    "key": str(key),
                    "type": str(var_type or "text"),
                }
            )

        def _promote_input_to_variable(
            *, dst_node_id: str, dst_socket: str, scope: str, prefer_type: str | None
        ) -> None:
            if not dst_node_id or not dst_socket:
                return
            if _has_incoming(dst_node_id, dst_socket):
                return

            vt = str(prefer_type or "").strip().lower() or "text"
            if vt not in ("int", "float", "bool", "text", "json"):
                vt = "text"

            default_key = _suggest_unique_key(
                dst_socket if dst_socket not in ("in", "out") else "var", scope=scope
            )
            key = _prompt_var_key(default=default_key)
            if key is None:
                return
            if not _is_valid_var_key(key):
                try:
                    QMessageBox.warning(
                        self,
                        "Invalid Variable Key",
                        "Variable keys cannot be empty and must not contain spaces.",
                    )
                except Exception:
                    pass
                return

            if key in _existing_var_keys(scope=scope):
                try:
                    QMessageBox.information(
                        self,
                        "Variable Exists",
                        f"A {scope} variable named '{key}' already exists.",
                    )
                except Exception:
                    pass
                return

            _emit_var_create(scope=scope, key=key, var_type=vt)

            # Spawn a Get Var node and wire it into the input.
            node_item = (
                self._scene.node_item(dst_node_id)
                if (self._scene is not None and _qt_is_valid(self._scene))
                else None
            )
            base_pos = QPointF(scene_pos)
            try:
                if node_item is not None:
                    base_pos = QPointF(node_item.pos())
            except Exception:
                pass

            as_t = vt if vt in ("int", "float", "bool", "text") else "auto"
            new_id = self.add_node_at_scene_pos(
                base_pos + QPointF(-260.0, 0.0),
                "vars.value",
                payload={"key": key, "as": as_t},
            )

            src = SocketAddress(node_id=NodeId(new_id), socket_name="value")
            dst = SocketAddress(
                node_id=NodeId(dst_node_id), socket_name=str(dst_socket)
            )
            if self._undo is not None:
                self._undo.push(
                    ReplaceIncomingEdgeCommand(
                        self._graph,
                        src_node=src.node_id.value,
                        src_socket=src.socket_name,
                        dst_node=dst.node_id.value,
                        dst_socket=dst.socket_name,
                    )
                )
            else:
                # Manual replace.
                self._graph.edges = [
                    e
                    for e in self._graph.edges
                    if not (
                        e.dst.node_id.value == dst.node_id.value
                        and e.dst.socket_name == dst.socket_name
                    )
                ]
                self._graph.try_add_edge(src, dst, allow_replace_incoming=True)

            if self._scene is not None and _qt_is_valid(self._scene):
                self._scene.refresh_from_graph()
            self._emit_selection()
            self.graphChanged.emit()

        def _infer_get_var_output_type(node_id_value: str) -> str:
            node = self._graph.nodes.get(str(node_id_value))
            if node is None:
                return "text"
            as_t = str(node.payload.get("as", "auto") or "auto").strip().lower()
            if as_t in ("int", "float", "bool", "text"):
                return as_t

            # Infer from connected destination socket(s).
            hinted: set[str] = set()
            for e in self._graph.edges:
                if e.src.node_id.value != node.id.value:
                    continue
                if str(e.src.socket_name or "") != "value":
                    continue
                dst_node = self._graph.nodes.get(e.dst.node_id.value)
                if dst_node is None:
                    continue
                t = _infer_data_type_for_socket(dst_node.type_name, e.dst.socket_name)
                if t is not None:
                    hinted.add(t)
            if len(hinted) == 1:
                t = next(iter(hinted))
                if t in ("int", "float", "bool", "text", "json"):
                    return t
            return "text"

        def _create_var_for_get_var_node(*, node_id_value: str, scope: str) -> None:
            node = self._graph.nodes.get(str(node_id_value))
            if node is None or str(node.type_name or "") != "vars.value":
                return

            vt = _infer_get_var_output_type(node_id_value)
            key = str(node.payload.get("key", "") or "").strip()
            if not key:
                key = (
                    _prompt_var_key(default=_suggest_unique_key("var", scope=scope))
                    or ""
                )
                key = key.strip()
            if not _is_valid_var_key(key):
                try:
                    QMessageBox.warning(
                        self,
                        "Invalid Variable Key",
                        "Variable keys cannot be empty and must not contain spaces.",
                    )
                except Exception:
                    pass
                return

            if key in _existing_var_keys(scope=scope):
                try:
                    QMessageBox.information(
                        self,
                        "Variable Exists",
                        f"A {scope} variable named '{key}' already exists.",
                    )
                except Exception:
                    pass
                return

            _emit_var_create(scope=scope, key=key, var_type=vt)
            node.payload["key"] = key
            if vt in ("int", "float", "bool", "text"):
                node.payload["as"] = vt
            if self._scene is not None and _qt_is_valid(self._scene):
                self._scene.refresh_from_graph()
            self.graphChanged.emit()

        # Socket-aware extras: promote unconnected data inputs to variables.
        promote_actions: dict[object, tuple[str, str, str, str | None]] = {}
        if self._scene is not None and _qt_is_valid(self._scene):
            # Prefer a socket under cursor over selection.
            best: tuple[float, str, str] | None = None
            # `hit_test_socket` compares in item-local units; keep this constant.
            radius = 16.0
            for it in self._scene.node_items():
                sock = it.hit_test_socket(scene_pos, radius=radius, outside_only=False)
                if not sock:
                    continue
                try:
                    p = it.socket_scene_pos(sock)
                    d2 = (p.x() - scene_pos.x()) ** 2 + (p.y() - scene_pos.y()) ** 2
                except Exception:
                    d2 = 0.0
                if best is None or d2 < best[0]:
                    best = (d2, it.node_id.value, sock)

            if best is not None:
                nid, sock = best[1], best[2]
                ss = (
                    resolve_socket_spec(self._graph.nodes.get(nid).type_name, sock)
                    if self._graph.nodes.get(nid)
                    else None
                )
                kind = str(getattr(ss, "kind", "") or "")
                direction = str(getattr(ss, "direction", "") or "")
                if (
                    kind == "data"
                    and direction == "in"
                    and not _has_incoming(nid, sock)
                ):
                    vt_hint = _infer_data_type_for_socket(
                        self._graph.nodes[nid].type_name, sock
                    )
                    promote_menu = menu.addMenu("Promote to Variable")
                    act_g = promote_menu.addAction("New Global Variable")
                    promote_actions[act_g] = (nid, sock, "global", vt_hint)
                    if self._script_id:
                        act_l = promote_menu.addAction("New Local Variable")
                        promote_actions[act_l] = (nid, sock, "local", vt_hint)
                    menu.addSeparator()

        # Get Var helper: create backing variable from its connected type.
        getvar_actions: dict[object, tuple[str, str]] = {}
        if self._scene is not None and _qt_is_valid(self._scene):
            try:
                sel = [
                    it for it in self._scene.selectedItems() if isinstance(it, NodeItem)
                ]
            except Exception:
                sel = []
            if len(sel) == 1:
                node = self._graph.nodes.get(sel[0].node_id.value)
                if node is not None and str(node.type_name or "") == "vars.value":
                    gv = menu.addMenu("Get Var")
                    a1 = gv.addAction("Create Backing Global Variable")
                    getvar_actions[a1] = (node.id.value, "global")
                    if self._script_id:
                        a2 = gv.addAction("Create Backing Local Variable")
                        getvar_actions[a2] = (node.id.value, "local")
                    menu.addSeparator()

        # Selection actions
        has_selection = False
        if self._scene is not None and _qt_is_valid(self._scene):
            try:
                has_selection = any(
                    isinstance(it, NodeItem) for it in self._scene.selectedItems()
                )
            except Exception:
                has_selection = False

        act_copy = None
        act_cut = None
        act_delete = None
        act_extract = None
        if has_selection:
            act_copy = menu.addAction("Copy")
            act_cut = menu.addAction("Cut")
            act_delete = menu.addAction("Delete")
            act_extract = menu.addAction("Extract to Macro Script")

        act_paste = menu.addAction("Paste")
        act_paste.setEnabled(self._clipboard_has_flow_nodes())

        if has_selection:
            menu.addSeparator()

        type_actions: dict[object, tuple[str, dict | None]] = {}

        # Node insertion section is rebuilt live as the user types.
        submenus: dict[tuple[str, ...], QMenu] = {}

        def _submenu(path: list[str]) -> QMenu:
            parent: QMenu = menu
            key: tuple[str, ...] = ()
            for title in path:
                key = key + (title,)
                existing = submenus.get(key)
                if existing is None:
                    existing = parent.addMenu(title)
                    submenus[key] = existing
                parent = existing
            return parent

        def _node_searchable_text(nt) -> str:
            def _extra_search_terms(type_name: str) -> list[str]:
                tn = str(type_name or "").strip().lower()
                if tn == "flow.start":
                    return ["start", "begin", "entry", "entrypoint"]
                if tn == "flow.end":
                    return ["end", "exit", "return", "finish"]
                if tn in ("math.compare", "vars.branch"):
                    return [
                        "==",
                        "!=",
                        ">=",
                        "<=",
                        ">",
                        "<",
                        "eq",
                        "neq",
                        "ge",
                        "le",
                        "gt",
                        "lt",
                        "compare",
                        "if",
                    ]
                return []

            parts: list[str] = []
            try:
                parts.append(str(getattr(nt, "display_name", "") or ""))
                parts.append(str(getattr(nt, "type_name", "") or ""))
                parts.append(str(getattr(nt, "category", "") or ""))
            except Exception:
                pass
            tnn = str(getattr(nt, "type_name", "") or "").strip().lower()
            if tnn in ("math.compare", "vars.branch"):
                parts.append("== != >= <= > <")
            parts.extend(_extra_search_terms(tnn))
            return " ".join([p for p in parts if p]).strip()

        def _matches_query(nt, q: str) -> bool:
            qq = str(q or "").strip().lower()
            if not qq:
                return True
            return qq in _node_searchable_text(nt).lower()

        def _node_type_var_hint(type_name: str) -> str | None:
            # Prefer data socket metadata from NodeSpec.
            try:
                spec = get_node_spec(type_name)
                if spec is not None:
                    for ss in getattr(spec, "sockets", ()):
                        if str(getattr(ss, "kind", "flow") or "flow") != "data":
                            continue
                        if str(getattr(ss, "direction", "")) != "out":
                            continue
                        dt = getattr(ss, "data_type", None)
                        if (
                            isinstance(dt, str)
                            and dt.strip()
                            and dt.strip().lower() != "auto"
                        ):
                            return dt.strip().lower()
            except Exception:
                pass
            return None

        def _palette_color_for_var_type(type_name: str) -> QColor:
            pal = QGuiApplication.palette()

            def _luma(c: QColor) -> float:
                r = float(c.red()) / 255.0
                g = float(c.green()) / 255.0
                b = float(c.blue()) / 255.0
                return 0.2126 * r + 0.7152 * g + 0.0722 * b

            def _pastelize(c: QColor) -> QColor:
                try:
                    bg = QColor(pal.base().color())
                except Exception:
                    bg = QColor(pal.window().color())
                lum = _luma(bg)
                if lum >= 0.72:
                    k = 0.22
                elif lum >= 0.55:
                    k = 0.32
                else:
                    k = 0.55
                out = QColor(c)
                out.setRed(int(c.red() * (1.0 - k) + bg.red() * k))
                out.setGreen(int(c.green() * (1.0 - k) + bg.green() * k))
                out.setBlue(int(c.blue() * (1.0 - k) + bg.blue() * k))
                out.setAlpha(255)
                return out

            tn = str(type_name or "").strip().lower()
            if tn == "float":
                return _pastelize(QColor(Qt.green))
            if tn == "int":
                return _pastelize(QColor(Qt.cyan))
            if tn == "text":
                return _pastelize(QColor(Qt.yellow))
            if tn == "bool":
                return _pastelize(QColor(Qt.red))
            try:
                return QColor(pal.link().color())
            except Exception:
                return QColor(pal.highlight().color())

        def _make_color_icon(color: QColor) -> QIcon:
            pm = QPixmap(12, 12)
            pm.fill(Qt.transparent)
            try:
                p = QPainter(pm)
                p.setRenderHint(QPainter.Antialiasing, True)
                c = QColor(color)
                c.setAlpha(230)
                p.setBrush(QBrush(c))
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(0, 0, 12, 12, 3, 3)
                p.end()
            except Exception:
                pm.fill(color)
            return QIcon(pm)

        def _infer_compare_op_from_query(q: str) -> str | None:
            qq = str(q or "").strip().lower()
            if not qq:
                return None
            # Prefer longer operator tokens first.
            for tok in (">=", "<=", "!=", "=="):
                if tok in qq:
                    return tok
            for tok in (">", "<"):
                if tok in qq:
                    return tok
            # Text aliases.
            if qq in ("=", "eq"):
                return "=="
            if qq in ("ne", "neq"):
                return "!="
            if qq == "ge":
                return ">="
            if qq == "le":
                return "<="
            if qq == "gt":
                return ">"
            if qq == "lt":
                return "<"
            return None

        def _payload_for_node_type(type_name: str, q: str) -> dict | None:
            tn = str(type_name or "").strip().lower()
            if tn not in ("math.compare", "vars.branch"):
                return None
            op = _infer_compare_op_from_query(q)
            if op is None:
                return None
            return {"op": op}

        def _add_node_action(target_menu: QMenu, node_type, *, query: str = "") -> None:
            disp = str(node_type.display_name or "Node")
            cat = str(getattr(node_type, "category", "") or "").strip()
            # When searching, we flatten results; add a tiny category hint.
            label = f"{disp} ({cat})" if cat else disp
            act = target_menu.addAction(label)
            hint = _node_type_var_hint(node_type.type_name)
            if hint:
                try:
                    act.setIcon(_make_color_icon(_palette_color_for_var_type(hint)))
                except Exception:
                    pass
            type_actions[act] = (
                node_type.type_name,
                _payload_for_node_type(node_type.type_name, query),
            )

        def _add_nodes_submenu(path: list[str], nodes: list) -> bool:
            if not nodes:
                return False
            m = _submenu(path)
            for nt in sorted(
                nodes, key=lambda n: str(getattr(n, "display_name", "") or "").lower()
            ):
                _add_node_action(m, nt)
            return True

        # Collapsible submenus (Nuke-style) by default, but when searching we show
        # a flat first-level list of matches (UE-style).
        all_types = [
            nt
            for nt in self._registry
            if str(getattr(nt, "type_name", "") or "") != str(TYPE_HEAD_VIEWER)
        ]
        nodes_anchor = menu.addSeparator() if all_types else None

        def _clear_node_section() -> None:
            if nodes_anchor is None:
                return
            acts = list(menu.actions())
            if nodes_anchor not in acts:
                return
            idx = acts.index(nodes_anchor)
            # Remove everything after the anchor (node insertion section).
            for a in list(acts[idx + 1:]):
                try:
                    if a.menu() is not None:
                        a.menu().deleteLater()
                except Exception:
                    pass
                try:
                    menu.removeAction(a)
                except Exception:
                    pass

        def _rebuild_node_section() -> None:
            # Rebuild ONLY the node insertion part.
            type_actions.clear()
            submenus.clear()
            _clear_node_section()

            q = str(search_edit.text() or "").strip().lower()
            if not all_types or nodes_anchor is None:
                return

            if q:
                matches = [nt for nt in all_types if _matches_query(nt, q)]
                for nt in sorted(
                    matches,
                    key=lambda n: str(getattr(n, "display_name", "") or "").lower(),
                ):
                    _add_node_action(menu, nt, query=q)
                if not matches:
                    na = menu.addAction("(no matches)")
                    na.setEnabled(False)
                return

            # Nested menus when not searching.
            vars_nodes = [
                nt
                for nt in all_types
                if str(getattr(nt, "category", "") or "") == "Vars"
            ]
            cast_nodes = [
                nt
                for nt in all_types
                if str(getattr(nt, "category", "") or "") == "Type"
            ]
            math_nodes = [
                nt
                for nt in all_types
                if str(getattr(nt, "category", "") or "") == "Math"
            ]
            text_nodes = [
                nt
                for nt in all_types
                if str(getattr(nt, "category", "") or "") == "Text"
            ]

            _add_nodes_submenu(["Script Logic", "Variables"], vars_nodes)
            _add_nodes_submenu(["Script Logic", "Casting"], cast_nodes)
            _add_nodes_submenu(["Script Logic", "Math"], math_nodes)
            _add_nodes_submenu(["Script Logic", "Text"], text_nodes)

            flow_nodes = [
                nt
                for nt in all_types
                if str(getattr(nt, "category", "") or "") == "Flow"
            ]
            _add_nodes_submenu(["Execution"], flow_nodes)

            latent_nodes = [
                nt
                for nt in all_types
                if str(getattr(nt, "type_name", "") or "").strip().lower()
                == "util.sleep"
            ]
            _add_nodes_submenu(["Latent Actions"], latent_nodes)

            vn_nodes = [
                nt for nt in all_types if str(getattr(nt, "category", "") or "") == "VN"
            ]
            ui_nodes = [
                nt for nt in all_types if str(getattr(nt, "category", "") or "") == "UI"
            ]
            util_nodes = [
                nt
                for nt in all_types
                if str(getattr(nt, "category", "") or "") == "Utility"
                and str(getattr(nt, "type_name", "") or "").strip().lower()
                != "util.sleep"
            ]
            _add_nodes_submenu(["Framework", "VN"], vn_nodes)
            _add_nodes_submenu(["Framework", "UI"], ui_nodes)
            _add_nodes_submenu(["Framework", "Utility"], util_nodes)

            known = set(
                vars_nodes
                + cast_nodes
                + math_nodes
                + text_nodes
                + flow_nodes
                + latent_nodes
                + vn_nodes
                + ui_nodes
                + util_nodes
            )
            other_nodes = [nt for nt in all_types if nt not in known]
            _add_nodes_submenu(["Other"], other_nodes)

        try:
            search_edit.textChanged.connect(lambda _t=None: _rebuild_node_section())
            QTimer.singleShot(0, search_edit.setFocus)
            _rebuild_node_section()
        except Exception:
            pass

        picked = menu.exec(event.globalPos())
        if picked is None:
            return

        picked_promote = promote_actions.get(picked)
        if picked_promote is not None:
            nid, sock, scope, vt_hint = picked_promote
            _promote_input_to_variable(
                dst_node_id=nid, dst_socket=sock, scope=scope, prefer_type=vt_hint
            )
            event.accept()
            return

        picked_getvar = getvar_actions.get(picked)
        if picked_getvar is not None:
            nid, scope = picked_getvar
            _create_var_for_get_var_node(node_id_value=nid, scope=scope)
            event.accept()
            return

        if act_copy is not None and picked == act_copy:
            self.copy_selection_to_clipboard()
            event.accept()
            return

        if act_cut is not None and picked == act_cut:
            self.cut_selection_to_clipboard()
            event.accept()
            return

        if act_delete is not None and picked == act_delete:
            self.delete_selection()
            event.accept()
            return

        if picked == act_paste:
            scene_pos = self._event_scene_pos(event)
            self.paste_from_clipboard(scene_pos=scene_pos)
            event.accept()
            return

        if act_extract is not None and picked == act_extract:
            payload = self._build_clipboard_payload_from_selection()
            if payload:
                self.extractMacroRequested.emit(payload)
            event.accept()
            return

        scene_pos = self._event_scene_pos(event)

        picked_type = type_actions.get(picked)
        if picked_type:
            type_name, payload = picked_type
            if payload is None:
                self.add_node_at_scene_pos(scene_pos, type_name)
            else:
                self.add_node_at_scene_pos(scene_pos, type_name, payload=payload)
            event.accept()
            return

    def _show_spawn_menu_for_connection(
        self,
        *,
        scene_pos: QPointF,
        global_pos,
        src_node_id: str,
        src_socket: str,
        src_kind: str,
        src_dir: str,
    ) -> bool:
        """Show a filtered node menu during a connection drag.

        Returns True if a node was created (and we attempted to wire it).
        """

        want_kind = str(src_kind or "flow")
        want_dir = str(src_dir or "out")
        target_dir = "in" if want_dir == "out" else "out"

        def _searchable_text(nt) -> str:
            def _extra_search_terms(type_name: str) -> list[str]:
                tn = str(type_name or "").strip().lower()
                if tn == "flow.start":
                    return ["start", "begin", "entry", "entrypoint"]
                if tn == "flow.end":
                    return ["end", "exit", "return", "finish"]
                if tn in ("math.compare", "vars.branch"):
                    return [
                        "==",
                        "!=",
                        ">=",
                        "<=",
                        ">",
                        "<",
                        "eq",
                        "neq",
                        "ge",
                        "le",
                        "gt",
                        "lt",
                        "compare",
                        "if",
                    ]
                return []

            parts: list[str] = []
            try:
                parts.append(str(getattr(nt, "display_name", "") or ""))
                parts.append(str(getattr(nt, "type_name", "") or ""))
                parts.append(str(getattr(nt, "category", "") or ""))
            except Exception:
                pass
            tnn = str(getattr(nt, "type_name", "") or "").strip().lower()
            if tnn in ("math.compare", "vars.branch"):
                parts.append("== != >= <= > <")
            parts.extend(_extra_search_terms(tnn))
            return " ".join([p for p in parts if p])

        def _matches_query(nt, q: str | None) -> bool:
            qq = str(q or "").strip().lower()
            if not qq:
                return True
            return qq in _searchable_text(nt).lower()

        def _source_data_type_hint() -> str | None:
            if want_kind != "data":
                return None
            node = self._graph.nodes.get(str(src_node_id))
            if node is None:
                return None
            t = str(node.type_name or "").strip().lower()
            s = str(src_socket or "").strip()
            if t == "vars.to_int":
                return "int"
            if t == "vars.to_float":
                return "float"
            if t == "vars.to_bool":
                return "bool"
            if t == "vars.to_text":
                return "text"
            if t == "text.format":
                return "text"
            if t in ("text.split", "text.replace", "text.trim", "text.concat"):
                return "text"
            if t == "text.len":
                return "int"
            if t == "vars.value" and s == "value":
                as_t = str(node.payload.get("as", "auto") or "auto").strip().lower()
                if as_t in ("int", "float", "bool", "text"):
                    return as_t
            if t in ("math.add", "math.sub", "math.mul", "math.div"):
                return "float"
            if t == "math.compare":
                return "bool"
            return None

        def _best_socket_for_type(type_name: str) -> str | None:
            # Viewer-kind outputs are implicit on all nodes ("view"), so allow
            # spawning any node when the user is dragging from a viewer input.
            if want_kind == "viewer" and target_dir == "out":
                if (
                    str(type_name or "").strip().lower()
                    == str(TYPE_HEAD_VIEWER or "").strip().lower()
                ):
                    return None
                return "view"

            spec = get_node_spec(type_name)
            if spec is None or not getattr(spec, "sockets", None):
                return None
            candidates = [
                s
                for s in (spec.sockets or ())
                if str(getattr(s, "direction", "")) == target_dir
                and str(getattr(s, "kind", "flow") or "flow") == want_kind
            ]
            if not candidates:
                return None
            # Prefer the conventional socket name when present.
            prefer = "in" if target_dir == "in" else "out"
            for s in candidates:
                if str(getattr(s, "name", "")) == prefer:
                    return str(s.name)
            return str(candidates[0].name)

        menu = QMenu(self)

        # UE-style: live search inside the spawn menu (no popup dialog).
        search_edit = QLineEdit(menu)
        search_edit.setPlaceholderText("Search…")
        search_act = QWidgetAction(menu)
        search_act.setDefaultWidget(search_edit)
        menu.addAction(search_act)
        nodes_anchor = menu.addSeparator()

        type_actions: dict[object, tuple[str, dict | None, str | None]] = {}

        submenus: dict[tuple[str, ...], QMenu] = {}

        def _submenu(path: list[str]) -> QMenu:
            parent: QMenu = menu
            key: tuple[str, ...] = ()
            for title in path:
                key = key + (title,)
                existing = submenus.get(key)
                if existing is None:
                    existing = parent.addMenu(title)
                    submenus[key] = existing
                parent = existing
            return parent

        def _palette_color_for_var_type(type_name: str) -> QColor:
            pal = QGuiApplication.palette()

            def _luma(c: QColor) -> float:
                r = float(c.red()) / 255.0
                g = float(c.green()) / 255.0
                b = float(c.blue()) / 255.0
                return 0.2126 * r + 0.7152 * g + 0.0722 * b

            def _pastelize(c: QColor) -> QColor:
                try:
                    bg = QColor(pal.base().color())
                except Exception:
                    bg = QColor(pal.window().color())
                lum = _luma(bg)
                if lum >= 0.72:
                    k = 0.22
                elif lum >= 0.55:
                    k = 0.32
                else:
                    k = 0.55
                out = QColor(c)
                out.setRed(int(c.red() * (1.0 - k) + bg.red() * k))
                out.setGreen(int(c.green() * (1.0 - k) + bg.green() * k))
                out.setBlue(int(c.blue() * (1.0 - k) + bg.blue() * k))
                out.setAlpha(255)
                return out

            tn = str(type_name or "").strip().lower()
            if tn == "float":
                return _pastelize(QColor(Qt.green))
            if tn == "int":
                return _pastelize(QColor(Qt.cyan))
            if tn == "text":
                return _pastelize(QColor(Qt.yellow))
            if tn == "bool":
                return _pastelize(QColor(Qt.red))
            try:
                return QColor(pal.link().color())
            except Exception:
                return QColor(pal.highlight().color())

        def _make_color_icon(color: QColor) -> QIcon:
            pm = QPixmap(12, 12)
            pm.fill(Qt.transparent)
            try:
                p = QPainter(pm)
                p.setRenderHint(QPainter.Antialiasing, True)
                c = QColor(color)
                c.setAlpha(230)
                p.setBrush(QBrush(c))
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(0, 0, 12, 12, 3, 3)
                p.end()
            except Exception:
                pm.fill(color)
            return QIcon(pm)

        def _infer_compare_op_from_query(q: str) -> str | None:
            qq = str(q or "").strip().lower()
            if not qq:
                return None
            for tok in (">=", "<=", "!=", "=="):
                if tok in qq:
                    return tok
            for tok in (">", "<"):
                if tok in qq:
                    return tok
            if qq in ("=", "eq"):
                return "=="
            if qq in ("ne", "neq"):
                return "!="
            if qq == "ge":
                return ">="
            if qq == "le":
                return "<="
            if qq == "gt":
                return ">"
            if qq == "lt":
                return "<"
            return None

        def _payload_for_node_type(type_name: str, q: str) -> dict | None:
            tn = str(type_name or "").strip().lower()
            if tn not in ("math.compare", "vars.branch"):
                return None
            op = _infer_compare_op_from_query(q)
            if op is None:
                return None
            return {"op": op}

        def _add_node_action(
            target_menu: QMenu,
            node_type,
            socket_name: str,
            *,
            include_category: bool = False,
            query: str = "",
        ) -> None:
            disp = str(node_type.display_name or "Node")
            cat = str(getattr(node_type, "category", "") or "").strip()
            label = f"{disp} ({cat})" if include_category and cat else disp
            act = target_menu.addAction(label)
            # Color relevance for data nodes: tint by source type when we have one.
            if want_kind == "data":
                hint = _source_data_type_hint()
                if hint:
                    try:
                        act.setIcon(_make_color_icon(_palette_color_for_var_type(hint)))
                    except Exception:
                        pass
            type_actions[act] = (
                node_type.type_name,
                _payload_for_node_type(node_type.type_name, query),
                socket_name,
            )

        def _add_nodes_submenu(path: list[str], nodes: list[tuple[Any, str]]) -> bool:
            if not nodes:
                return False
            m = _submenu(path)
            for nt, sock in sorted(
                nodes,
                key=lambda p: str(getattr(p[0], "display_name", "") or "").lower(),
            ):
                _add_node_action(m, nt, sock)
            return True

        # Precompute all compatible candidates once; search just filters display.
        all_candidates: list[tuple[Any, str]] = []
        for node_type in self._registry:
            socket_name = _best_socket_for_type(node_type.type_name)
            if socket_name is None:
                continue
            all_candidates.append((node_type, socket_name))

        def _clear_node_section() -> None:
            acts = list(menu.actions())
            if nodes_anchor not in acts:
                return
            idx = acts.index(nodes_anchor)
            for a in list(acts[idx + 1:]):
                try:
                    if a.menu() is not None:
                        a.menu().deleteLater()
                except Exception:
                    pass
                try:
                    menu.removeAction(a)
                except Exception:
                    pass

        def _rebuild_node_section() -> None:
            type_actions.clear()
            submenus.clear()
            _clear_node_section()

            q = str(search_edit.text() or "").strip().lower()
            if q:
                matches = [
                    (nt, sn) for (nt, sn) in all_candidates if _matches_query(nt, q)
                ]
                for nt, sn in sorted(
                    matches,
                    key=lambda p: str(getattr(p[0], "display_name", "") or "").lower(),
                ):
                    _add_node_action(menu, nt, sn, include_category=True, query=q)
                if not matches:
                    na = menu.addAction("(no matches)")
                    na.setEnabled(False)
                return

            # Nested menus when not searching.
            candidates = list(all_candidates)

            vars_nodes = [
                (nt, sn)
                for (nt, sn) in candidates
                if str(getattr(nt, "category", "") or "") == "Vars"
            ]
            cast_nodes = [
                (nt, sn)
                for (nt, sn) in candidates
                if str(getattr(nt, "category", "") or "") == "Type"
            ]
            math_nodes = [
                (nt, sn)
                for (nt, sn) in candidates
                if str(getattr(nt, "category", "") or "") == "Math"
            ]
            text_nodes = [
                (nt, sn)
                for (nt, sn) in candidates
                if str(getattr(nt, "category", "") or "") == "Text"
            ]

            _add_nodes_submenu(["Script Logic", "Variables"], vars_nodes)
            _add_nodes_submenu(["Script Logic", "Casting"], cast_nodes)
            _add_nodes_submenu(["Script Logic", "Math"], math_nodes)
            _add_nodes_submenu(["Script Logic", "Text"], text_nodes)

            flow_nodes = [
                (nt, sn)
                for (nt, sn) in candidates
                if str(getattr(nt, "category", "") or "") == "Flow"
            ]
            _add_nodes_submenu(["Execution"], flow_nodes)

            latent_nodes = [
                (nt, sn)
                for (nt, sn) in candidates
                if str(getattr(nt, "type_name", "") or "").strip().lower()
                == "util.sleep"
            ]
            _add_nodes_submenu(["Latent Actions"], latent_nodes)

            vn_nodes = [
                (nt, sn)
                for (nt, sn) in candidates
                if str(getattr(nt, "category", "") or "") == "VN"
            ]
            ui_nodes = [
                (nt, sn)
                for (nt, sn) in candidates
                if str(getattr(nt, "category", "") or "") == "UI"
            ]
            util_nodes = [
                (nt, sn)
                for (nt, sn) in candidates
                if str(getattr(nt, "category", "") or "") == "Utility"
                and str(getattr(nt, "type_name", "") or "").strip().lower()
                != "util.sleep"
            ]
            _add_nodes_submenu(["Framework", "VN"], vn_nodes)
            _add_nodes_submenu(["Framework", "UI"], ui_nodes)
            _add_nodes_submenu(["Framework", "Utility"], util_nodes)

            known: set[tuple[Any, str]] = set(
                vars_nodes
                + cast_nodes
                + math_nodes
                + text_nodes
                + flow_nodes
                + latent_nodes
                + vn_nodes
                + ui_nodes
                + util_nodes
            )
            other_nodes = [(nt, sn) for (nt, sn) in candidates if (nt, sn) not in known]
            _add_nodes_submenu(["Other"], other_nodes)

        try:
            search_edit.textChanged.connect(lambda _t=None: _rebuild_node_section())
            QTimer.singleShot(0, search_edit.setFocus)
            _rebuild_node_section()
        except Exception:
            pass

        picked = menu.exec(global_pos)
        if picked is None:
            return False

        picked_type = type_actions.get(picked)
        if picked_type is None:
            return False

        type_name, payload, new_socket = picked_type
        if new_socket is None:
            return False

        new_node_id = (
            self.add_node_at_scene_pos(scene_pos, type_name)
            if payload is None
            else self.add_node_at_scene_pos(scene_pos, type_name, payload=payload)
        )

        # Wire it up.
        if want_dir == "out":
            src = SocketAddress(
                node_id=NodeId(src_node_id), socket_name=str(src_socket)
            )
            dst = SocketAddress(
                node_id=NodeId(new_node_id), socket_name=str(new_socket)
            )
        else:
            src = SocketAddress(
                node_id=NodeId(new_node_id), socket_name=str(new_socket)
            )
            dst = SocketAddress(
                node_id=NodeId(src_node_id), socket_name=str(src_socket)
            )

        try:
            can_add = bool(
                self._graph.can_add_edge(src, dst, allow_replace_incoming=True)
            )
        except Exception:
            can_add = False

        if can_add:
            if self._undo is not None:
                self._undo.push(
                    AddEdgeCommand(
                        self._graph,
                        src_node=src.node_id.value,
                        src_socket=src.socket_name,
                        dst_node=dst.node_id.value,
                        dst_socket=dst.socket_name,
                    )
                )
            else:
                self._graph.try_add_edge(src, dst, allow_replace_incoming=True)

        if self._scene is not None and _qt_is_valid(self._scene):
            self._scene.refresh_from_graph()

        return True

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        # DPI/trackpad friendly:
        # - Ctrl+wheel: zoom
        # - plain wheel: default scrolling
        mods = event.modifiers()
        if mods & Qt.ControlModifier:
            angle_y = event.angleDelta().y()
            pixel_y = event.pixelDelta().y()

            if angle_y:
                steps = angle_y / 120.0
                factor = pow(self._editor_settings.zoom_step_base, steps)
            elif pixel_y:
                # Trackpads often send pixelDelta; use a gentle exponential.
                factor = pow(self._editor_settings.trackpad_zoom_base, pixel_y)
            else:
                return

            # Clamp zoom scale.
            t = self.transform()
            current = t.m11()
            new = current * factor
            if new < self._editor_settings.zoom_min:
                factor = self._editor_settings.zoom_min / max(current, 1e-9)
            elif new > self._editor_settings.zoom_max:
                factor = self._editor_settings.zoom_max / max(current, 1e-9)

            self.scale(factor, factor)
            return

        # Alt+wheel: horizontal scroll (handy on trackpads).
        if (
            mods & Qt.AltModifier
        ) and self._editor_settings.alt_wheel_horizontal_scroll:
            angle = event.angleDelta()
            pixel = event.pixelDelta()

            dx = pixel.x() or angle.x()
            dy = pixel.y() or angle.y()

            # Prefer explicit horizontal delta; otherwise treat vertical as horizontal.
            delta = dx if dx else dy
            if delta:
                self.horizontalScrollBar().setValue(
                    self.horizontalScrollBar().value() - int(delta)
                )
                event.accept()
                return

        return super().wheelEvent(event)

    def set_editor_settings(self, settings: EditorSettings) -> None:
        self._editor_settings = settings

    def apply_palette(self) -> None:
        # Keep the canvas background consistent with OS light/dark mode.
        try:
            pal = QGuiApplication.palette()
            self.setBackgroundBrush(pal.window())
        except Exception:
            pass

    def dragEnterEvent(self, event) -> None:  # type: ignore[override]
        md = event.mimeData()
        if md is not None and md.hasFormat("application/x-floweditor-var"):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # type: ignore[override]
        md = event.mimeData()
        if md is not None and md.hasFormat("application/x-floweditor-var"):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:  # type: ignore[override]
        md = event.mimeData()
        if md is None or not md.hasFormat("application/x-floweditor-var"):
            super().dropEvent(event)
            return

        try:
            raw = bytes(md.data("application/x-floweditor-var")).decode("utf-8")
            payload = json.loads(raw) if raw else {}
        except Exception:
            payload = {}

        key = str(payload.get("key", "") or "").strip()
        vt = str(payload.get("type", "text") or "text").strip().lower()
        if not key:
            super().dropEvent(event)
            return

        scene_pos = self._event_scene_pos(event)
        menu = QMenu(self)
        act_get = menu.addAction(f"Get {key}")
        act_set = menu.addAction(f"Set {key}")

        picked = menu.exec(event.globalPos())
        if picked is None:
            event.acceptProposedAction()
            return

        if picked == act_get:
            as_t = vt if vt in ("int", "float", "bool", "text") else "auto"
            self.add_node_at_scene_pos(
                scene_pos, "vars.value", payload={"key": key, "as": as_t}
            )
            event.acceptProposedAction()
            return

        if picked == act_set:
            default_value = ""
            if vt == "int":
                default_value = "0"
            elif vt == "float":
                default_value = "0.0"
            elif vt == "bool":
                default_value = "false"
            elif vt == "json":
                default_value = "{}"
            self.add_node_at_scene_pos(
                scene_pos, "vars.set", payload={"key": key, "value": default_value}
            )
            event.acceptProposedAction()
            return

        event.acceptProposedAction()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        vp = self._event_viewport_pos(event)

        # Alt+click on a connection to disconnect it.
        if event.button() == Qt.LeftButton and (event.modifiers() & Qt.AltModifier):
            item = self.itemAt(vp.toPoint())
            if isinstance(item, ConnectionItem):
                src_n = getattr(item, "src_node_id", None)
                src_s = getattr(item, "src_socket", None)
                dst_n = getattr(item, "dst_node_id", None)
                dst_s = getattr(item, "dst_socket", None)
                if src_n and src_s and dst_n and dst_s:
                    if self._undo is not None:
                        self._undo.push(
                            DeleteEdgeCommand(
                                self._graph,
                                src_node=str(src_n),
                                src_socket=str(src_s),
                                dst_node=str(dst_n),
                                dst_socket=str(dst_s),
                            )
                        )
                    else:
                        self._graph.remove_edge(
                            SocketAddress(
                                node_id=NodeId(str(src_n)), socket_name=str(src_s)
                            ),
                            SocketAddress(
                                node_id=NodeId(str(dst_n)), socket_name=str(dst_s)
                            ),
                        )
                    if self._scene is not None and _qt_is_valid(self._scene):
                        self._scene.refresh_from_graph()
                    self._emit_selection()
                    self.graphChanged.emit()
                    event.accept()
                    return

        if event.button() == Qt.MiddleButton:
            self._panning = True
            self._pan_start = vp
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return

        # Space + LMB pan (Nuke-like).
        if event.button() == Qt.LeftButton and self._space_down:
            self._panning = True
            self._space_pan = True
            self._pan_start = vp
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return

        # Drag-to-connect from output socket.
        if event.button() == Qt.LeftButton:
            scene_pos = self._viewport_to_scene(vp)
            item = self.itemAt(vp.toPoint())

            # Drag an endpoint of an existing connection to reconnect.
            if (
                isinstance(item, ConnectionItem)
                and self._scene is not None
                and _qt_is_valid(self._scene)
            ):
                src_n = getattr(item, "src_node_id", None)
                src_s = getattr(item, "src_socket", None)
                dst_n = getattr(item, "dst_node_id", None)
                dst_s = getattr(item, "dst_socket", None)
                if src_n and src_s and dst_n and dst_s:
                    p0, p1 = item.endpoints()
                    r = self._connection_hit_radius_scene() * 1.25
                    d0 = p0 - scene_pos
                    d1 = p1 - scene_pos
                    near_src = (d0.x() * d0.x() + d0.y() * d0.y()) <= r * r
                    near_dst = (d1.x() * d1.x() + d1.y() * d1.y()) <= r * r
                    if near_src or near_dst:
                        # If grabbing the dst end, keep src fixed (out) and drag the dst.
                        # If grabbing the src end, keep dst fixed (in) and drag the src.
                        keep_node = str(src_n) if near_dst else str(dst_n)
                        keep_sock = str(src_s) if near_dst else str(dst_s)

                        keep_item = self._scene.node_item(keep_node)
                        if keep_item is not None:
                            ss = resolve_socket_spec(keep_item.type_name, keep_sock)
                            if ss is not None and str(getattr(ss, "direction", "")) in (
                                "in",
                                "out",
                            ):
                                # Remove the old edge first.
                                if self._undo is not None:
                                    self._undo.beginMacro("Reconnect")
                                    self._reconnect_macro_open = True
                                    self._undo.push(
                                        DeleteEdgeCommand(
                                            self._graph,
                                            src_node=str(src_n),
                                            src_socket=str(src_s),
                                            dst_node=str(dst_n),
                                            dst_socket=str(dst_s),
                                        )
                                    )
                                else:
                                    self._graph.remove_edge(
                                        SocketAddress(
                                            node_id=NodeId(str(src_n)),
                                            socket_name=str(src_s),
                                        ),
                                        SocketAddress(
                                            node_id=NodeId(str(dst_n)),
                                            socket_name=str(dst_s),
                                        ),
                                    )

                                # Remove the old visual immediately.
                                try:
                                    if self.scene() is not None:
                                        self.scene().removeItem(item)
                                except Exception:
                                    pass

                                self._connecting = True
                                self._connect_src_node_id = keep_node
                                self._connect_src_socket = keep_sock
                                self._connect_src_kind = str(
                                    getattr(ss, "kind", "flow") or "flow"
                                )
                                self._connect_src_dir = str(
                                    getattr(ss, "direction", "out") or "out"
                                )
                                self._connect_hover_dst_node_id = None
                                self._connect_hover_dst_socket = None
                                self._connect_hover_dst_dir = None

                                p_keep = keep_item.socket_scene_pos(keep_sock)
                                self._temp_connection = ConnectionItem(
                                    p_keep, scene_pos
                                )
                                if self.scene() is not None:
                                    self.scene().addItem(self._temp_connection)
                                event.accept()
                                return
            if isinstance(item, NodeItem):
                socket = item.hit_test_socket(
                    scene_pos,
                    radius=self._connection_hit_radius_scene(),
                    outside_only=True,
                )
                if socket is not None:
                    ss = resolve_socket_spec(item.type_name, socket)
                    if ss is not None and str(getattr(ss, "direction", "")) in (
                        "in",
                        "out",
                    ):
                        self._connecting = True
                        self._connect_src_node_id = item.node_id.value
                        self._connect_src_socket = socket
                        self._connect_src_kind = str(
                            getattr(ss, "kind", "flow") or "flow"
                        )
                        self._connect_src_dir = str(
                            getattr(ss, "direction", "out") or "out"
                        )
                        self._connect_hover_dst_node_id = None
                        self._connect_hover_dst_socket = None
                        self._connect_hover_dst_dir = None
                        p0 = item.socket_scene_pos(socket)
                        self._temp_connection = ConnectionItem(p0, scene_pos)
                        if self.scene() is not None:
                            self.scene().addItem(self._temp_connection)
                        event.accept()
                        return

                # Track move start for undo.
                if socket is None:
                    self._drag_node_id = item.node_id.value
                    p = item.pos()
                    self._drag_start_xy = (p.x(), p.y())
                    self._drag_mouse_down_scene_pos = scene_pos
                    self._drag_press_viewport_pos = QPointF(vp)
                    self._drag_started = False
                    # Capture positions for all currently-selected nodes so multi-drag is undoable
                    # and so graph positions are kept in sync even if Qt doesn't emit per-item moves.
                    start: dict[str, tuple[float, float]] = {}
                    if self._scene is not None and _qt_is_valid(self._scene):
                        try:
                            for it2 in self._scene.selectedItems():
                                if isinstance(it2, NodeItem):
                                    p2 = it2.pos()
                                    start[it2.node_id.value] = (p2.x(), p2.y())
                        except Exception:
                            start = {}
                    # Ensure the clicked node is included (it may become selected after super()).
                    start.setdefault(item.node_id.value, (p.x(), p.y()))
                    self._drag_start_positions = start

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        vp = self._event_viewport_pos(event)
        if self._panning:
            delta = vp - self._pan_start
            self._pan_start = vp
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - int(delta.x())
            )
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().value() - int(delta.y())
            )
            event.accept()
            return

        # Robust node dragging: apply delta since click to selected nodes.
        # This avoids "jump" behavior caused by selection changes or Qt's internal move handling.
        if (
            not self._connecting
            and self._drag_start_positions
            and self._drag_mouse_down_scene_pos is not None
            and (event.buttons() & Qt.LeftButton)
            and self._scene is not None
            and _qt_is_valid(self._scene)
        ):
            # Do not treat a click (or tiny jitter) as a drag; otherwise releasing
            # after a click-hold can interfere with selection/focus behavior.
            if not self._drag_started:
                try:
                    p0 = self._drag_press_viewport_pos
                    if p0 is not None:
                        dp = vp - p0
                        if (dp.x() * dp.x() + dp.y() * dp.y()) < (
                            self._drag_threshold_px * self._drag_threshold_px
                        ):
                            return super().mouseMoveEvent(event)
                except Exception:
                    return super().mouseMoveEvent(event)

                self._drag_started = True
                if self._scene is not None and _qt_is_valid(self._scene):
                    self._scene.suppress_live_node_pos_updates = True

            scene_pos = self._viewport_to_scene(vp)
            delta = scene_pos - self._drag_mouse_down_scene_pos
            try:
                for nid, (sx, sy) in self._drag_start_positions.items():
                    it = self._scene.node_item(nid)
                    if it is None:
                        continue
                    it.setPos(
                        QPointF(
                            float(sx) + float(delta.x()), float(sy) + float(delta.y())
                        )
                    )
            except Exception:
                pass
            # Hover-hold insertion target update.
            try:
                self._update_hover_insert(vp)
            except Exception:
                pass
            event.accept()
            return

        if self._connecting and self._temp_connection is not None:
            if not _qt_is_valid(self._temp_connection):
                self._cancel_temp_connection()
                event.accept()
                return
            scene_pos = self._viewport_to_scene(vp)
            if self._scene is None or not _qt_is_valid(self._scene):
                event.accept()
                return

            snapped = self._find_nearest_compatible_socket(
                scene_pos, prefer_below=not self._reconnect_macro_open
            )
            if snapped is not None:
                (
                    self._connect_hover_dst_node_id,
                    self._connect_hover_dst_socket,
                    self._connect_hover_dst_dir,
                    snap_pos,
                ) = snapped
                end_pos = snap_pos
            else:
                self._connect_hover_dst_node_id = None
                self._connect_hover_dst_socket = None
                self._connect_hover_dst_dir = None
                end_pos = scene_pos

            # Clear all existing socket highlights; we'll re-apply for the current frame.
            try:
                for it in self._scene.node_items():
                    it.set_highlight_sockets(set())
            except Exception:
                pass

            src_item = self._scene.node_item(self._connect_src_node_id or "")
            if src_item:
                src_sock = self._connect_src_socket or "out"
                try:
                    src_item.set_highlight_sockets({str(src_sock)})
                except Exception:
                    pass
                self._temp_connection.set_points(
                    src_item.socket_scene_pos(src_sock), end_pos
                )

                # Validate candidate edge (for feedback only).
                invalid = False
                can_add = False
                if (
                    self._connect_hover_dst_node_id
                    and self._connect_src_node_id
                    and self._connect_src_socket
                    and self._connect_src_dir
                    and self._connect_hover_dst_socket
                    and self._connect_hover_dst_dir
                ):
                    # Normalize to out->in for validation.
                    if (
                        self._connect_src_dir == "out"
                        and self._connect_hover_dst_dir == "in"
                    ):
                        src = SocketAddress(
                            node_id=NodeId(self._connect_src_node_id),
                            socket_name=str(self._connect_src_socket),
                        )
                        dst = SocketAddress(
                            node_id=NodeId(self._connect_hover_dst_node_id),
                            socket_name=str(self._connect_hover_dst_socket),
                        )
                    elif (
                        self._connect_src_dir == "in"
                        and self._connect_hover_dst_dir == "out"
                    ):
                        src = SocketAddress(
                            node_id=NodeId(self._connect_hover_dst_node_id),
                            socket_name=str(self._connect_hover_dst_socket),
                        )
                        dst = SocketAddress(
                            node_id=NodeId(self._connect_src_node_id),
                            socket_name=str(self._connect_src_socket),
                        )
                    else:
                        src = None
                        dst = None

                    if (
                        src is None
                        or dst is None
                        or not self._graph.can_add_edge(
                            src, dst, allow_replace_incoming=True
                        )
                    ):
                        invalid = True
                        can_add = False
                    else:
                        can_add = True

                if (
                    can_add
                    and self._connect_hover_dst_node_id
                    and self._connect_hover_dst_socket
                ):
                    try:
                        dst_item = self._scene.node_item(
                            self._connect_hover_dst_node_id
                        )
                        if dst_item is not None:
                            dst_item.set_highlight_sockets(
                                {str(self._connect_hover_dst_socket)}
                            )
                    except Exception:
                        pass
                self._temp_connection.set_preview_invalid(invalid)
                try:
                    self.setCursor(Qt.ForbiddenCursor if invalid else Qt.ArrowCursor)
                except Exception:
                    pass
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        vp = self._event_viewport_pos(event)
        if event.button() == Qt.MiddleButton and self._panning:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)
            event.accept()
            return

        if event.button() == Qt.LeftButton and self._panning and self._space_pan:
            self._panning = False
            self._space_pan = False
            self.setCursor(Qt.ArrowCursor)
            event.accept()
            return

        if event.button() == Qt.LeftButton and self._connecting:
            scene_pos = self._viewport_to_scene(vp)
            # Prefer the top-most NodeItem under cursor, even if a connection line is on top.
            dst_item = None
            for it in self.items(vp.toPoint()):
                if isinstance(it, NodeItem):
                    dst_item = it
                    break
            created = False
            rejected = False

            # If the user releases on empty space (no compatible dst), open a filtered
            # spawn menu and auto-wire the created node.
            want_spawn_menu = False
            spawn_src: tuple[str, str, str, str] | None = None

            if (
                self._connect_src_node_id
                and self._connect_src_socket
                and self._connect_src_dir
            ):
                # Prefer the snapped dst socket if we have one.
                resolved_dst: NodeItem | None = None
                if (
                    self._connect_hover_dst_node_id
                    and self._scene is not None
                    and _qt_is_valid(self._scene)
                ):
                    resolved_dst = self._scene.node_item(
                        self._connect_hover_dst_node_id
                    )
                if resolved_dst is None and isinstance(dst_item, NodeItem):
                    resolved_dst = dst_item

                if (
                    resolved_dst is not None
                    and resolved_dst.node_id.value != self._connect_src_node_id
                ):
                    sock = self._connect_hover_dst_socket
                    if sock is None:
                        cand = resolved_dst.hit_test_socket(
                            scene_pos, radius=self._connection_hit_radius_scene()
                        )
                        if cand is not None:
                            ds = resolve_socket_spec(resolved_dst.type_name, cand)
                            want_kind = str(self._connect_src_kind or "flow")
                            want_dir = str(self._connect_src_dir or "out")
                            target_dir = "in" if want_dir == "out" else "out"
                            if (
                                ds is not None
                                and str(getattr(ds, "direction", "")) == target_dir
                            ):
                                if (
                                    str(getattr(ds, "kind", "flow") or "flow")
                                    == want_kind
                                ):
                                    sock = cand
                                    self._connect_hover_dst_dir = target_dir

                    if sock is not None:
                        # Normalize to out->in edge creation.
                        if (
                            self._connect_src_dir == "out"
                            and str(self._connect_hover_dst_dir or "") == "in"
                        ):
                            src = SocketAddress(
                                node_id=NodeId(self._connect_src_node_id),
                                socket_name=str(self._connect_src_socket),
                            )
                            dst = SocketAddress(
                                node_id=resolved_dst.node_id, socket_name=str(sock)
                            )
                        elif (
                            self._connect_src_dir == "in"
                            and str(self._connect_hover_dst_dir or "") == "out"
                        ):
                            src = SocketAddress(
                                node_id=resolved_dst.node_id, socket_name=str(sock)
                            )
                            dst = SocketAddress(
                                node_id=NodeId(self._connect_src_node_id),
                                socket_name=str(self._connect_src_socket),
                            )
                        else:
                            src = None
                            dst = None

                        # Enforce topo rules in the model.
                        can_add = bool(
                            src is not None
                            and dst is not None
                            and self._graph.can_add_edge(
                                src, dst, allow_replace_incoming=True
                            )
                        )
                        if can_add:
                            has_incoming = any(
                                e.dst.node_id.value == dst.node_id.value
                                and e.dst.socket_name == dst.socket_name
                                for e in self._graph.edges
                            )

                            dst_node = self._graph.nodes.get(dst.node_id.value)
                            dst_spec = (
                                resolve_socket_spec(dst_node.type_name, dst.socket_name)
                                if dst_node is not None
                                else None
                            )
                            max_in = (
                                getattr(dst_spec, "max_in", 1)
                                if dst_spec is not None
                                else 1
                            )
                            replace = bool(
                                has_incoming
                                and (max_in is not None and int(max_in) == 1)
                            )
                            if self._undo is not None:
                                if replace:
                                    self._undo.push(
                                        ReplaceIncomingEdgeCommand(
                                            self._graph,
                                            src_node=src.node_id.value,
                                            src_socket=src.socket_name,
                                            dst_node=dst.node_id.value,
                                            dst_socket=dst.socket_name,
                                        )
                                    )
                                else:
                                    self._undo.push(
                                        AddEdgeCommand(
                                            self._graph,
                                            src_node=src.node_id.value,
                                            src_socket=src.socket_name,
                                            dst_node=dst.node_id.value,
                                            dst_socket=dst.socket_name,
                                        )
                                    )
                            else:
                                if replace:
                                    self._graph.edges = [
                                        e
                                        for e in self._graph.edges
                                        if not (
                                            e.dst.node_id.value == dst.node_id.value
                                            and e.dst.socket_name == dst.socket_name
                                        )
                                    ]
                                created = self._graph.try_add_edge(
                                    src, dst, allow_replace_incoming=True
                                )
                        else:
                            rejected = True
                    else:
                        # Released with no dst socket.
                        want_spawn_menu = True
                else:
                    # Released over the source node or empty canvas.
                    want_spawn_menu = True

            if (
                want_spawn_menu
                and self._connect_src_node_id
                and self._connect_src_socket
                and self._connect_src_dir
            ):
                spawn_src = (
                    str(self._connect_src_node_id),
                    str(self._connect_src_socket),
                    str(self._connect_src_kind or "flow"),
                    str(self._connect_src_dir or "out"),
                )

            # Cleanup temporary connection.
            if self._temp_connection is not None:
                if rejected:
                    # Leave the dashed preview wire briefly as feedback.
                    self._temp_connection.set_preview_invalid(True)
                    tmp = self._temp_connection
                    self._temp_connection = None
                    QTimer.singleShot(
                        120,
                        lambda tmp=tmp: (
                            self.scene().removeItem(tmp)
                            if (self.scene() is not None)
                            else None
                        ),
                    )
                else:
                    if self.scene() is not None:
                        self.scene().removeItem(self._temp_connection)
                    self._temp_connection = None

            self._connecting = False
            self._connect_src_node_id = None
            self._connect_src_socket = None
            self._connect_src_kind = None
            self._connect_src_dir = None
            self._connect_hover_dst_node_id = None
            self._connect_hover_dst_socket = None
            self._connect_hover_dst_dir = None

            try:
                if self.cursor().shape() == Qt.ForbiddenCursor:
                    self.setCursor(Qt.ArrowCursor)
            except Exception:
                pass

            if created:
                if self._scene is not None and _qt_is_valid(self._scene):
                    self._scene.refresh_from_graph()
                self._emit_selection()
                self.graphChanged.emit()

            if self._reconnect_macro_open and self._undo is not None:
                try:
                    self._undo.endMacro()
                except Exception:
                    pass
                self._reconnect_macro_open = False

            # Clear any socket highlights.
            try:
                if self._scene is not None and _qt_is_valid(self._scene):
                    for it in self._scene.node_items():
                        it.set_highlight_sockets(set())
            except Exception:
                pass

            event.accept()

            # Show spawn menu after we exit connect mode (prevents stuck state).
            if (not created) and (not rejected) and spawn_src is not None:
                try:
                    src_nid, src_sock, src_kind, src_dir = spawn_src
                    self._show_spawn_menu_for_connection(
                        scene_pos=scene_pos,
                        global_pos=event.globalPos(),
                        src_node_id=src_nid,
                        src_socket=src_sock,
                        src_kind=src_kind,
                        src_dir=src_dir,
                    )
                except Exception:
                    pass
            return

        # Finish a node move and push undo command(s).
        if (
            event.button() == Qt.LeftButton
            and self._undo is not None
            and self._drag_start_positions
            and self._drag_started
        ):
            # Re-enable live updates after the interaction.
            if self._scene is not None and _qt_is_valid(self._scene):
                self._scene.suppress_live_node_pos_updates = False

            # Compute deltas from scene truth first; only commit if anything actually moved.
            moved: list[tuple[str, tuple[float, float], tuple[float, float]]] = []
            if self._scene is not None and _qt_is_valid(self._scene):
                for nid, from_xy in self._drag_start_positions.items():
                    it = self._scene.node_item(nid)
                    if it is None:
                        continue
                    p = it.pos()
                    to_xy = (float(p.x()), float(p.y()))
                    if (
                        abs(from_xy[0] - to_xy[0]) > 0.001
                        or abs(from_xy[1] - to_xy[1]) > 0.001
                    ):
                        moved.append((nid, from_xy, to_xy))

            if moved:
                # Sync graph positions from current scene item positions (defensive against cases where
                # QGraphicsItem doesn't emit per-item move changes for group drags).
                for nid, _from_xy, to_xy in moved:
                    self._graph.set_node_pos(NodeId(nid), to_xy[0], to_xy[1])

            if moved:
                if len(moved) == 1:
                    nid, from_xy, to_xy = moved[0]
                    self._undo.push(
                        MoveNodeCommand(
                            self._graph, node_id=nid, from_xy=from_xy, to_xy=to_xy
                        )
                    )
                else:
                    self._undo.beginMacro("Move Nodes")
                    try:
                        for nid, from_xy, to_xy in moved:
                            self._undo.push(
                                MoveNodeCommand(
                                    self._graph,
                                    node_id=nid,
                                    from_xy=from_xy,
                                    to_xy=to_xy,
                                )
                            )
                    finally:
                        self._undo.endMacro()

        self._drag_node_id = None
        self._drag_start_xy = None
        self._drag_start_positions = None
        self._drag_mouse_down_scene_pos = None
        self._drag_press_viewport_pos = None
        self._drag_started = False
        self._cancel_hover_insert()

        if (
            event.button() == Qt.LeftButton
            and self._scene is not None
            and _qt_is_valid(self._scene)
        ):
            # Safety: ensure we never leave suppression enabled.
            self._scene.suppress_live_node_pos_updates = False

        # Safety: if we aborted a connection drag via other paths, clear highlights.
        try:
            if (
                self._scene is not None
                and _qt_is_valid(self._scene)
                and not self._connecting
            ):
                for it in self._scene.node_items():
                    it.set_highlight_sockets(set())
        except Exception:
            pass

        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        vp = self._event_viewport_pos(event)
        item = self.itemAt(vp.toPoint())
        if isinstance(item, NodeItem):
            self.nodeActivated.emit(item.node_id.value)
            event.accept()
            return

        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_selection_to_clipboard()
            event.accept()
            return

        if event.matches(QKeySequence.StandardKey.Cut):
            self.cut_selection_to_clipboard()
            event.accept()
            return

        if event.matches(QKeySequence.StandardKey.Paste):
            self.paste_from_clipboard(scene_pos=None)
            event.accept()
            return

        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selection()
            event.accept()
            return

        if event.key() == Qt.Key_Space:
            self._space_down = True
            event.accept()
            return
        super().keyPressEvent(event)

    def delete_selection(self) -> None:
        node_ids = self._selected_node_ids()
        if not node_ids:
            return

        if self._undo is not None:
            self._undo.push(DeleteNodesCommand(self._graph, node_ids=node_ids))
            return

        # No undo stack: mutate directly.
        for nid in node_ids:
            self._graph.remove_node(NodeId(nid))
        self.refresh_from_graph()
        self.graphChanged.emit()

    def cut_selection_to_clipboard(self) -> None:
        payload = self._build_clipboard_payload_from_selection()
        if not payload:
            return
        self.copy_selection_to_clipboard()
        self.delete_selection()

    # Convenience for menu actions.
    def paste_clipboard(self) -> None:
        self.paste_from_clipboard(scene_pos=None)

    def _clipboard_mime_type(self) -> str:
        return "application/x-floweditor-nodes"

    def _clipboard_has_flow_nodes(self) -> bool:
        cb = QGuiApplication.clipboard()
        md = cb.mimeData()
        if md is None:
            return False
        return md.hasFormat(self._clipboard_mime_type())

    def _selected_node_ids(self) -> list[str]:
        if self._scene is None or not _qt_is_valid(self._scene):
            return []
        try:
            items = self._scene.selectedItems()
        except Exception:
            return []
        out: list[str] = []
        for it in items:
            if isinstance(it, NodeItem):
                out.append(it.node_id.value)
        return out

    def _build_clipboard_payload_from_selection(self) -> dict | None:
        node_ids = self._selected_node_ids()
        if not node_ids:
            return None

        selected = set(node_ids)
        nodes = []
        xs: list[float] = []
        ys: list[float] = []
        for nid in node_ids:
            n = self._graph.nodes.get(nid)
            if n is None:
                continue
            nodes.append(
                {
                    "id": n.id.value,
                    "type": n.type_name,
                    "name": n.name,
                    "x": float(n.x),
                    "y": float(n.y),
                    "payload": dict(n.payload or {}),
                }
            )
            xs.append(float(n.x))
            ys.append(float(n.y))

        edges = []
        for e in self._graph.edges:
            if e.src.node_id.value in selected and e.dst.node_id.value in selected:
                edges.append(
                    {
                        "src": {
                            "node": e.src.node_id.value,
                            "socket": e.src.socket_name,
                        },
                        "dst": {
                            "node": e.dst.node_id.value,
                            "socket": e.dst.socket_name,
                        },
                    }
                )

        bbox = {
            "min_x": min(xs) if xs else 0.0,
            "min_y": min(ys) if ys else 0.0,
            "max_x": max(xs) if xs else 0.0,
            "max_y": max(ys) if ys else 0.0,
        }

        return {"version": 1, "nodes": nodes, "edges": edges, "bbox": bbox}

    def copy_selection_to_clipboard(self) -> None:
        payload = self._build_clipboard_payload_from_selection()
        if not payload:
            return

        md = QMimeData()
        raw = json.dumps(payload).encode("utf-8")
        md.setData(self._clipboard_mime_type(), raw)
        # A readable fallback.
        md.setText(json.dumps(payload, indent=2, sort_keys=True))
        QGuiApplication.clipboard().setMimeData(md)

    def build_payload_from_selection(self) -> dict | None:
        """Return a clipboard-compatible payload for the current selection."""

        return self._build_clipboard_payload_from_selection()

    def paste_from_clipboard(self, *, scene_pos: QPointF | None) -> None:
        cb = QGuiApplication.clipboard()
        md = cb.mimeData()
        if md is None or not md.hasFormat(self._clipboard_mime_type()):
            return

        try:
            payload = json.loads(
                bytes(md.data(self._clipboard_mime_type())).decode("utf-8")
            )
        except Exception:
            return
        if not isinstance(payload, dict):
            return
        self.insert_payload(payload, scene_pos=scene_pos, macro_text="Paste")

    def insert_payload(
        self, payload: dict, *, scene_pos: QPointF | None, macro_text: str = "Insert"
    ) -> None:
        if not isinstance(payload, dict):
            return
        nodes = payload.get("nodes")
        edges = payload.get("edges")
        bbox = payload.get("bbox")
        if (
            not isinstance(nodes, list)
            or not isinstance(edges, list)
            or not isinstance(bbox, dict)
        ):
            return

        if scene_pos is None:
            scene_pos = self.mapToScene(self.viewport().rect().center())

        # Offset: keep relative layout, anchor by bbox top-left.
        min_x = float(bbox.get("min_x", 0.0))
        min_y = float(bbox.get("min_y", 0.0))
        base_x = scene_pos.x() - min_x + 20.0
        base_y = scene_pos.y() - min_y + 20.0

        id_map: dict[str, str] = {}
        new_node_ids: list[str] = []

        if self._undo is not None:
            self._undo.beginMacro(macro_text)

        try:
            for n in nodes:
                if not isinstance(n, dict):
                    continue
                old_id = str(n.get("id") or "").strip()
                type_name = str(n.get("type") or "").strip()
                if not old_id or not type_name:
                    continue

                name = str(n.get("name") or "")
                x = float(n.get("x", 0.0))
                y = float(n.get("y", 0.0))
                pl = n.get("payload")
                payload_dict = dict(pl) if isinstance(pl, dict) else {}

                new_id = NodeId.new().value
                id_map[old_id] = new_id
                new_node_ids.append(new_id)

                snap = NodeSnapshot(
                    id_value=new_id,
                    type_name=type_name,
                    name=name,
                    x=base_x + x,
                    y=base_y + y,
                    payload=payload_dict,
                )
                if self._undo is not None:
                    self._undo.push(AddNodeCommand(self._graph, snap))
                else:
                    node = self._graph.add_node(
                        type_name, x=snap.x, y=snap.y, name=snap.name
                    )
                    node.payload.update(snap.payload)

            for e in edges:
                if not isinstance(e, dict):
                    continue
                src = e.get("src") or {}
                dst = e.get("dst") or {}
                if not isinstance(src, dict) or not isinstance(dst, dict):
                    continue
                src_old = str(src.get("node") or "").strip()
                dst_old = str(dst.get("node") or "").strip()
                if not src_old or not dst_old:
                    continue
                src_new = id_map.get(src_old)
                dst_new = id_map.get(dst_old)
                if not src_new or not dst_new:
                    continue
                src_socket = str(src.get("socket") or "out")
                dst_socket = str(dst.get("socket") or "in")

                if self._undo is not None:
                    self._undo.push(
                        AddEdgeCommand(
                            self._graph,
                            src_node=src_new,
                            src_socket=src_socket,
                            dst_node=dst_new,
                            dst_socket=dst_socket,
                        )
                    )
                else:
                    self._graph.try_add_edge(
                        SocketAddress(node_id=NodeId(src_new), socket_name=src_socket),
                        SocketAddress(node_id=NodeId(dst_new), socket_name=dst_socket),
                        allow_replace_incoming=True,
                    )
        finally:
            if self._undo is not None:
                self._undo.endMacro()

        self.refresh_from_graph()
        if self._scene is not None and _qt_is_valid(self._scene):
            try:
                self._scene.clearSelection()
            except Exception:
                pass
            for nid in new_node_ids:
                it = self._scene.node_item(nid)
                if it is not None:
                    try:
                        it.setSelected(True)
                    except Exception:
                        pass
            self._emit_selection()
        self.graphChanged.emit()

    def keyReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.key() == Qt.Key_Space:
            self._space_down = False
            # If space is released mid-pan, stop panning.
            if self._space_pan:
                self._space_pan = False
                self._panning = False
                self.setCursor(Qt.ArrowCursor)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        # Defensive: if the mouse leaves mid-drag (e.g., panning or connecting),
        # ensure we don't get stuck in a mode that makes navigation feel "abnormal".
        if self._panning:
            self._panning = False
            self._space_pan = False
            try:
                self.setCursor(Qt.ArrowCursor)
            except Exception:
                pass

        if self._connecting:
            self._cancel_temp_connection()
            # Clear any socket highlights.
            try:
                if self._scene is not None and _qt_is_valid(self._scene):
                    for it in self._scene.node_items():
                        it.set_highlight_sockets(set())
            except Exception:
                pass

        return super().leaveEvent(event)

    def focusOutEvent(self, event) -> None:  # type: ignore[override]
        # Defensive: if the app loses focus while space is held or mid-pan/connection,
        # reset transient interaction state.
        self._space_down = False
        self._space_pan = False
        if self._panning:
            self._panning = False
            try:
                self.setCursor(Qt.ArrowCursor)
            except Exception:
                pass

        if self._connecting:
            self._cancel_temp_connection()
            try:
                if self._scene is not None and _qt_is_valid(self._scene):
                    for it in self._scene.node_items():
                        it.set_highlight_sockets(set())
            except Exception:
                pass

        return super().focusOutEvent(event)
