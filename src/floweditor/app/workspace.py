from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from floweditor.core.graph import FlowGraph, NodeId, SocketAddress
from floweditor.core.nodes import TYPE_BOUNDARY, create_start_payload
from floweditor.core.project import FlowProject
from floweditor.core.registry import NodeRegistry
from floweditor.core.settings import EditorSettings
from floweditor.core.view import FlowView
from floweditor.io.save_load import load_project_from_path, save_project_to_path
from floweditor.ui.tab_split import TabSplitArea


@dataclass
class WorkspaceState:
    graph: FlowGraph


class Workspace(QWidget):
    selectionChanged = Signal(list)
    graphChanged = Signal()
    layoutChanged = Signal()
    nodeActivated = Signal(str)
    activeScriptChanged = Signal(str)
    variableCreateRequested = Signal(object)

    def __init__(
        self,
        registry: NodeRegistry,
        editor_settings: EditorSettings,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)

        self._project = FlowProject()
        self._project.ensure_default_script()
        self._registry = registry
        self._editor_settings = editor_settings

        self._undo_by_script: dict[str, QUndoStack] = {}

        self._script_tabs = QTabWidget(self)
        self._script_tabs.setDocumentMode(True)
        self._script_tabs.setTabsClosable(True)
        self._script_tabs.tabCloseRequested.connect(self._close_script_tab)
        self._script_tabs.currentChanged.connect(self._on_script_tab_changed)

        # Each tab widget is a TabSplitArea. Map area id -> script id.
        self._script_for_area: dict[int, str] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._script_tabs)

        # Ensure at least one script tab exists for the default/active script.
        self.open_script_in_tab(self._project.ensure_default_script(), focus=True)

    def _get_undo_for_script(self, script_id: str) -> QUndoStack:
        stack = self._undo_by_script.get(script_id)
        if stack is None:
            stack = QUndoStack(self)
            stack.indexChanged.connect(
                lambda _i, sid=script_id: self._safe_on_undo_index_changed(sid)
            )
            self._undo_by_script[script_id] = stack
        return stack

    def _safe_on_undo_index_changed(self, script_id: str) -> None:
        try:
            self._on_undo_index_changed(script_id)
        except RuntimeError:
            # Can happen during shutdown when underlying Qt widgets are already deleted.
            return

    def _make_view_for_script(
        self, script_id: str, undo_stack: QUndoStack, parent: QWidget | None = None
    ) -> QWidget:
        graph = self._project.scripts[script_id].graph
        view = FlowView(
            graph,
            registry=self._registry,
            editor_settings=self._editor_settings,
            undo_stack=undo_stack,
            script_id=script_id,
            project_settings_provider=lambda: dict(self._project.project_settings),
            parent=parent,
        )
        view.selectionChanged.connect(self._on_view_selection)
        view.nodeActivated.connect(self.nodeActivated)
        view.graphChanged.connect(self.graphChanged)
        view.extractMacroRequested.connect(
            lambda payload, sid=script_id: self._extract_macro_from_payload(
                sid, payload
            )
        )
        view.variableCreateRequested.connect(self.variableCreateRequested)
        return view

    def refresh_all_view_var_schema(self) -> None:
        """Refresh variable schema/type caches for all open graph views."""
        for view in self.findChildren(FlowView):
            try:
                view.refresh_var_schema()
            except Exception:
                pass

    def _extract_macro_from_payload(self, from_script_id: str, payload: dict) -> None:
        # Build a new script under Macros/ containing the provided nodes/edges.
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

        # Unique name: Macro N
        existing = {
            s.name for s in self._project.scripts.values() if isinstance(s.name, str)
        }
        n = 1
        name = f"Macro {n}"
        while name in existing:
            n += 1
            name = f"Macro {n}"

        sid = self._project.add_script(name=name, group_path=["Macros"])
        g = self._project.scripts[sid].graph

        # Map old ids -> new ids
        id_map: dict[str, str] = {}

        min_x = float(bbox.get("min_x", 0.0))
        min_y = float(bbox.get("min_y", 0.0))

        # Create copied nodes.
        for nobj in nodes:
            if not isinstance(nobj, dict):
                continue
            old_id = str(nobj.get("id") or "").strip()
            type_name = str(nobj.get("type") or "").strip()
            if not old_id or not type_name:
                continue
            node_name = str(nobj.get("name") or "")
            x = float(nobj.get("x", 0.0)) - min_x
            y = float(nobj.get("y", 0.0)) - min_y
            raw_payload = nobj.get("payload")
            payload_dict = dict(raw_payload) if isinstance(raw_payload, dict) else {}

            nn = g.add_node(type_name, x=x, y=y, name=node_name)
            nn.payload.update(payload_dict)
            id_map[old_id] = nn.id.value

        # Recreate edges.
        for eobj in edges:
            if not isinstance(eobj, dict):
                continue
            src = eobj.get("src") or {}
            dst = eobj.get("dst") or {}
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
            g.try_add_edge(
                SocketAddress(node_id=NodeId(src_new), socket_name=src_socket),
                SocketAddress(node_id=NodeId(dst_new), socket_name=dst_socket),
                allow_replace_incoming=True,
            )

        # Add Boundary(start) if needed and wire it to entry candidates.
        if not any(
            node.type_name == TYPE_BOUNDARY
            and str(node.payload.get("mode", "start") or "start").strip().lower()
            == "start"
            for node in g.nodes.values()
        ):
            # Entry candidates: nodes with no incoming edges (within this macro graph).
            incoming: dict[str, int] = {nid: 0 for nid in g.nodes.keys()}
            outgoing: dict[str, int] = {nid: 0 for nid in g.nodes.keys()}
            for e in g.edges:
                outgoing[e.src.node_id.value] = outgoing.get(e.src.node_id.value, 0) + 1
                incoming[e.dst.node_id.value] = incoming.get(e.dst.node_id.value, 0) + 1
            entry_nodes = [
                nid for nid, c in incoming.items() if c == 0 and g.nodes.get(nid)
            ]

            start = g.add_node(TYPE_BOUNDARY, x=0.0, y=-140.0, name="")
            start.payload.update(create_start_payload(tags=[]))
            for nid in entry_nodes:
                g.try_add_edge(
                    SocketAddress(node_id=start.id, socket_name="out"),
                    SocketAddress(node_id=NodeId(nid), socket_name="in"),
                    allow_replace_incoming=True,
                )

        # Add Boundary(end) nodes if the macro has no Ends.
        if not any(
            node.type_name == TYPE_BOUNDARY
            and str(node.payload.get("mode", "") or "").strip().lower() == "end"
            for node in g.nodes.values()
        ):
            incoming: dict[str, int] = {nid: 0 for nid in g.nodes.keys()}
            outgoing: dict[str, int] = {nid: 0 for nid in g.nodes.keys()}
            for e in g.edges:
                outgoing[e.src.node_id.value] = outgoing.get(e.src.node_id.value, 0) + 1
                incoming[e.dst.node_id.value] = incoming.get(e.dst.node_id.value, 0) + 1
            exit_nodes = [
                nid for nid, c in outgoing.items() if c == 0 and g.nodes.get(nid)
            ]
            for i, nid in enumerate(exit_nodes or []):
                end = g.add_node(
                    TYPE_BOUNDARY,
                    x=float(i) * 260.0,
                    y=(float(bbox.get("max_y", 0.0)) - min_y) + 180.0,
                    name="",
                )
                end.payload["mode"] = "end"
                end.payload["return"] = "default" if i == 0 else f"alt{i+1}"
                g.try_add_edge(
                    SocketAddress(node_id=NodeId(nid), socket_name="out"),
                    SocketAddress(node_id=end.id, socket_name="in"),
                    allow_replace_incoming=True,
                )

        # Open the macro script in a new tab.
        self.open_script_in_tab(sid, focus=True)
        self.refresh_script_tab_titles()
        self.graphChanged.emit()

    def _make_area_for_script(
        self, script_id: str, parent: QWidget | None = None
    ) -> TabSplitArea:
        undo_stack = self._get_undo_for_script(script_id)
        area = TabSplitArea(
            view_factory=lambda p, sid=script_id, u=undo_stack: self._make_view_for_script(
                sid, u, p
            ),
            parent=parent,
        )
        area.layoutChanged.connect(self.layoutChanged)
        self._script_for_area[id(area)] = script_id
        return area

    def _current_area(self) -> TabSplitArea | None:
        w = self._script_tabs.currentWidget()
        if isinstance(w, TabSplitArea):
            return w
        return None

    def _current_script_id(self) -> str | None:
        area = self._current_area()
        if area is None:
            return None
        return self._script_for_area.get(id(area))

    def _tab_index_for_script(self, script_id: str) -> int | None:
        for i in range(self._script_tabs.count()):
            w = self._script_tabs.widget(i)
            if (
                isinstance(w, TabSplitArea)
                and self._script_for_area.get(id(w)) == script_id
            ):
                return i
        return None

    def open_script_in_tab(self, script_id: str, *, focus: bool = True) -> None:
        if script_id not in self._project.scripts:
            return

        idx = self._tab_index_for_script(script_id)
        if idx is None:
            area = self._make_area_for_script(script_id, parent=self._script_tabs)
            label = self._project.scripts[script_id].name or "(script)"
            idx = self._script_tabs.addTab(area, label)
        if focus:
            self._script_tabs.setCurrentIndex(idx)
        self._update_project_active_from_tabs()

    def focus_script_if_open(self, script_id: str) -> None:
        idx = self._tab_index_for_script(script_id)
        if idx is None:
            return
        self._script_tabs.setCurrentIndex(idx)

    def refresh_script_tab_titles(self) -> None:
        for i in range(self._script_tabs.count()):
            w = self._script_tabs.widget(i)
            if not isinstance(w, TabSplitArea):
                continue
            sid = self._script_for_area.get(id(w))
            if not sid or sid not in self._project.scripts:
                continue
            self._script_tabs.setTabText(
                i, self._project.scripts[sid].name or "(script)"
            )

    def _update_project_active_from_tabs(self) -> None:
        sid = self._current_script_id()
        if not sid or sid not in self._project.scripts:
            return
        prev = self._project.active_script_id
        self._project.set_active(sid)
        if prev != self._project.active_script_id:
            self.activeScriptChanged.emit(str(self._project.active_script_id))

    def _on_script_tab_changed(self, _index: int) -> None:
        self._update_project_active_from_tabs()
        self.selectionChanged.emit([])
        self.graphChanged.emit()

    def _close_script_tab(self, index: int) -> None:
        w = self._script_tabs.widget(index)
        self._script_tabs.removeTab(index)
        if isinstance(w, QWidget):
            try:
                sid = self._script_for_area.pop(id(w), None)
                if sid is not None:
                    # Keep undo stacks cached; they are lightweight and preserving them
                    # keeps undo history if the tab is reopened.
                    pass
            except Exception:
                pass
            w.deleteLater()

        if self._script_tabs.count() == 0:
            # Keep at least one tab.
            self.open_script_in_tab(self._project.ensure_default_script(), focus=True)

        self._update_project_active_from_tabs()
        self.selectionChanged.emit([])
        self.graphChanged.emit()

    def undo_stack(self) -> QUndoStack:
        sid = self._current_script_id() or self._project.ensure_default_script()
        return self._get_undo_for_script(sid)

    def undo(self) -> None:
        try:
            self.undo_stack().undo()
        except Exception:
            pass

    def redo(self) -> None:
        try:
            self.undo_stack().redo()
        except Exception:
            pass

    def _on_undo_index_changed(self, script_id: str) -> None:
        # Repaint all views for the affected script.
        try:
            count = self._script_tabs.count()
        except RuntimeError:
            return

        for i in range(count):
            try:
                w = self._script_tabs.widget(i)
            except RuntimeError:
                return
            if (
                isinstance(w, TabSplitArea)
                and self._script_for_area.get(id(w)) == script_id
            ):
                for view in w.findChildren(FlowView):
                    view.refresh_from_graph()
        self.selectionChanged.emit([])
        self.graphChanged.emit()

    def set_editor_settings(self, settings: EditorSettings) -> None:
        self._editor_settings = settings
        for view in self.findChildren(FlowView):
            view.set_editor_settings(settings)

    @property
    def graph(self) -> FlowGraph:
        sid = self._current_script_id()
        if sid and sid in self._project.scripts:
            return self._project.scripts[sid].graph
        return self._project.active_graph()

    @property
    def project(self) -> FlowProject:
        return self._project

    def _on_view_selection(self, node_ids: list[str]) -> None:
        self.selectionChanged.emit(node_ids)

    def current_view(self) -> FlowView | None:
        area = self._current_area()
        if area is None:
            return None
        w = area.current_view_widget()
        return w if isinstance(w, FlowView) else None

    def copy(self) -> None:
        v = self.current_view()
        if v is not None:
            v.copy_selection_to_clipboard()

    def cut(self) -> None:
        v = self.current_view()
        if v is not None:
            v.cut_selection_to_clipboard()

    def paste(self) -> None:
        v = self.current_view()
        if v is not None:
            v.paste_clipboard()

    def delete_selection(self) -> None:
        v = self.current_view()
        if v is not None:
            v.delete_selection()

    def new_tab(self) -> None:
        area = self._current_area()
        if area is None:
            return
        area.new_tab()

    def split(self, orientation: Qt.Orientation) -> None:
        area = self._current_area()
        if area is None:
            return
        area.split(orientation)

    def close_split(self) -> None:
        area = self._current_area()
        if area is None:
            return
        area.close_split()

    def save_layout(self) -> dict:
        # Persist script tabs + each tab's internal split/tab layout.
        tabs: list[dict] = []
        for i in range(self._script_tabs.count()):
            w = self._script_tabs.widget(i)
            if not isinstance(w, TabSplitArea):
                continue
            sid = self._script_for_area.get(id(w))
            if not sid or sid not in self._project.scripts:
                continue
            try:
                tabs.append({"script_id": sid, "layout": w.save_layout()})
            except Exception:
                tabs.append({"script_id": sid, "layout": {}})

        return {
            "type": "script_tabs",
            "current": int(self._script_tabs.currentIndex()),
            "tabs": tabs,
        }

    def restore_layout(self, layout: dict) -> None:
        # Backward compatibility:
        # - old format was a TabSplitArea layout dict directly.
        # - new format is {type: script_tabs, current, tabs:[{script_id, layout}, ...]}.
        if not isinstance(layout, dict):
            return

        if layout.get("type") != "script_tabs":
            area = self._current_area()
            if area is None:
                return
            area.restore_layout(layout, emit_changed=False)
            return

        tabs_spec = layout.get("tabs")
        if not isinstance(tabs_spec, list) or not tabs_spec:
            return

        # Rebuild script tabs from the saved spec.
        self._script_tabs.blockSignals(True)
        try:
            while self._script_tabs.count() > 0:
                w = self._script_tabs.widget(0)
                self._script_tabs.removeTab(0)
                if w is not None:
                    self._script_for_area.pop(id(w), None)
                    w.deleteLater()

            for item in tabs_spec:
                if not isinstance(item, dict):
                    continue
                sid = item.get("script_id")
                if not isinstance(sid, str) or sid not in self._project.scripts:
                    continue
                area = self._make_area_for_script(sid, parent=self._script_tabs)
                label = self._project.scripts[sid].name or "(script)"
                self._script_tabs.addTab(area, label)
                spec = item.get("layout")
                if isinstance(spec, dict):
                    try:
                        area.restore_layout(spec, emit_changed=False)
                    except Exception:
                        pass

            if self._script_tabs.count() == 0:
                self.open_script_in_tab(
                    self._project.ensure_default_script(), focus=True
                )
        finally:
            self._script_tabs.blockSignals(False)

        try:
            cur = int(layout.get("current", 0))
        except Exception:
            cur = 0
        if self._script_tabs.count() > 0:
            self._script_tabs.setCurrentIndex(
                max(0, min(cur, self._script_tabs.count() - 1))
            )

        self._update_project_active_from_tabs()

    def reset_to_empty_graph(self) -> None:
        # Clear all scripts and return to a single default tab.
        self._project.scripts.clear()
        self._project.active_script_id = None
        self._project.ensure_default_script()

        self._undo_by_script.clear()

        # Rebuild tabs.
        self._script_tabs.blockSignals(True)
        try:
            while self._script_tabs.count() > 0:
                w = self._script_tabs.widget(0)
                self._script_tabs.removeTab(0)
                if w is not None:
                    self._script_for_area.pop(id(w), None)
                    w.deleteLater()
        finally:
            self._script_tabs.blockSignals(False)

        self.open_script_in_tab(self._project.ensure_default_script(), focus=True)

    def active_view(self) -> FlowView | None:
        area = self._current_area()
        if area is None:
            return None
        w = area.current_view_widget()
        if isinstance(w, FlowView):
            return w
        return None

    def focus_on_mean(self) -> None:
        view = self.active_view()
        if view is None:
            return
        view.focus_on_graph_mean()

    def focus_node(self, node_id_value: str) -> None:
        view = self.active_view()
        if view is None:
            return
        view.focus_node(node_id_value)

    def set_active_script(self, script_id: str) -> None:
        # Preserve historical API: activate by focusing an already-open tab.
        idx = self._tab_index_for_script(script_id)
        if idx is not None:
            self._script_tabs.setCurrentIndex(idx)
            return

        # If not open, open it in a new tab.
        self.open_script_in_tab(script_id, focus=True)

    def add_start_node(self) -> None:
        view = self.active_view()
        if view is None:
            return
        view.add_node_at_view_center(TYPE_BOUNDARY, payload=create_start_payload())

    def add_end_node(self) -> None:
        view = self.active_view()
        if view is None:
            return
        view.add_node_at_view_center(
            TYPE_BOUNDARY, payload={"mode": "end", "return": "default"}
        )

    def save_to_file(self, path: Path) -> None:
        save_project_to_path(self._project, path)

    def load_from_file(self, path: Path) -> None:
        load_project_from_path(self._project, path)

        # Loading establishes new undo baselines per script.
        self._undo_by_script.clear()

        # Rebuild script tabs around the loaded project's active script.
        self._script_tabs.blockSignals(True)
        try:
            while self._script_tabs.count() > 0:
                w = self._script_tabs.widget(0)
                self._script_tabs.removeTab(0)
                if w is not None:
                    self._script_for_area.pop(id(w), None)
                    w.deleteLater()
        finally:
            self._script_tabs.blockSignals(False)

        self.open_script_in_tab(self._project.ensure_default_script(), focus=True)
        self.selectionChanged.emit([])
        self.graphChanged.emit()
