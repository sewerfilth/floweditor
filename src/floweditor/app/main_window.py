from __future__ import annotations

import base64
import json
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QProcess, Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QDockWidget,
    QFileDialog,
    QGraphicsItem,
    QInputDialog,
    QMainWindow,
    QMessageBox,
    QSplitter,
    QStatusBar,
)

from floweditor.app.about_dialog import AboutLicensesDialog
from floweditor.app.assets_panel import AssetsPanel
from floweditor.app.details_panel import DetailsPanel
from floweditor.app.dialog_editor import DialogEditor
from floweditor.app.inline_dialog_editor import InlineDialogEditor
from floweditor.app.log_panel import LogPanel
from floweditor.app.preview_panel import PreviewPanel
from floweditor.app.project_panel import ProjectPanel
from floweditor.app.scripts_panel import ScriptsPanel
from floweditor.app.settings_dialog import SettingsDialog
from floweditor.app.settings_store import load_editor_settings, save_editor_settings
from floweditor.app.vars_panel import VarsPanel
from floweditor.app.workspace import Workspace
from floweditor.core.canonicalize import canonicalize_project
from floweditor.core.graph import NodeId
from floweditor.core.nodes import default_registry
from floweditor.core.settings import ProjectSettings
from floweditor.core.templates import all_templates, template_payload
from floweditor.core.undo import AddNodeCommand, NodeSnapshot, SetNodePayloadCommand
from floweditor.core.validate import validate_project
from floweditor.core.vars import schema_from_project_settings
from floweditor.core.view import FlowView
from floweditor.ui.collapsible import DockCollapsibleTitleBar


@dataclass
class FileState:
    path: Path | None = None


class MainWindow(QMainWindow):
    def __init__(self, *, smoke_mode: bool = False) -> None:
        super().__init__()
        self.resize(1400, 900)

        self._smoke_mode = bool(smoke_mode)

        self._restoring_layout = False

        self._file_state = FileState()
        self._dirty = False
        self._update_title()

        self._registry = default_registry()
        self._editor_settings = load_editor_settings()
        self._workspace = Workspace(self._registry, self._editor_settings)
        self.setCentralWidget(self._workspace)
        self._workspace.variableCreateRequested.connect(
            self._on_variable_create_requested
        )

        self._details = DetailsPanel(self._workspace.graph, self._workspace.project)
        self._details.requestFocusNode.connect(self._workspace.focus_node)
        self._workspace.nodeActivated.connect(self._on_node_activated)
        self._workspace.activeScriptChanged.connect(
            lambda _sid: self._details.set_graph(self._workspace.graph)
        )
        self._details.nodesEdited.connect(self._on_nodes_edited)
        try:
            self._details.graphChangedRequested.connect(self._workspace.graphChanged)
        except Exception:
            pass
        self._details.requestApplySelectedAsset.connect(self._on_apply_selected_asset)
        self._details.requestPickAsset.connect(self._on_pick_asset)

        # Dockable Dialog Editor (hidden by default).
        self._dialog_editor = DialogEditor(self)
        self._dialog_editor_node_id: str | None = None
        self._dialog_editor_dock = QDockWidget("Dialog Editor", self)
        self._dialog_editor_dock.setObjectName("DialogEditorDock")
        self._dialog_editor_dock.setWidget(self._dialog_editor)
        self._dialog_editor_dock.setAllowedAreas(
            Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea | Qt.BottomDockWidgetArea
        )
        self.addDockWidget(Qt.RightDockWidgetArea, self._dialog_editor_dock)
        self._dialog_editor_dock.setVisible(False)

        # Wire DetailsPanel request -> show docked editor
        try:
            self._details.openDialogEditorRequested.connect(
                self._open_dialog_editor_for_node
            )
            # Connect inline dialog applied signal to perform an undoable payload update.
            try:
                self._details.dialogEditorApplied.connect(
                    self._on_dialog_editor_applied_with_undo
                )
            except Exception:
                pass
        except Exception:
            pass

        # Editor signals: apply/cancel
        try:
            self._dialog_editor.applied.connect(self._on_dialog_editor_applied)
            self._dialog_editor.canceled.connect(
                lambda: self._dialog_editor_dock.setVisible(False)
            )
        except Exception:
            pass

    def _on_preview_node_ui(self) -> None:
        # Preview the selected node's UI in the embedded Preview panel.
        node_id = None
        try:
            if self._selected_node_ids:
                node_id = self._selected_node_ids[0]
        except Exception:
            node_id = None

        if not node_id:
            try:
                self.statusBar().showMessage("No node selected for preview", 3000)
            except Exception:
                pass
            return

        try:
            # Ask the preview panel to render the node in head-view style.
            self._preview.show_node_head_preview(node_id)
            try:
                self._properties_dock.setVisible(True)
                self._properties_dock.raise_()
            except Exception:
                pass
        except Exception:
            try:
                self.statusBar().showMessage("Preview Node UI failed", 3000)
            except Exception:
                pass

        self._selected_node_ids: list[str] = []
        self._workspace.selectionChanged.connect(self._on_workspace_selection_changed)

        initial_proj_settings = ProjectSettings.from_dict(
            self._workspace.project.project_settings
        )

        self._project_panel = ProjectPanel(
            initial_proj_settings,
            project_dir=None,
        )
        self._project_panel.settingsChanged.connect(
            self._on_project_panel_settings_changed
        )
        self._project_panel.set_active_script_id(
            self._workspace.project.active_script_id
        )
        self._workspace.activeScriptChanged.connect(
            self._project_panel.set_active_script_id
        )

        # Project settings should live in the same tab bar as Params/Node.
        self._details.set_project_widget(self._project_panel, title="Project")

        # Variables panel lives on the left sidebar.
        self._vars_panel = VarsPanel(initial_proj_settings, parent=None)
        self._vars_panel.settingsChanged.connect(
            self._on_project_panel_settings_changed
        )
        self._vars_panel.set_active_script_id(self._workspace.project.active_script_id)
        self._workspace.activeScriptChanged.connect(
            self._vars_panel.set_active_script_id
        )

        self._preview = PreviewPanel(
            self._workspace.project,
            enable_audio=bool(self._editor_settings.preview_enable_audio),
        )
        self._preview.focusNodeRequested.connect(self._workspace.focus_node)
        self._workspace.graphChanged.connect(self._preview.refresh)

        # 1-9 hotkeys within the workspace: preview the Nth selected node.
        self._preview_shortcuts: list[QShortcut] = []
        for i in range(9):
            sc = QShortcut(QKeySequence(str(i + 1)), self._workspace)
            try:
                sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            except Exception:
                pass
            sc.activated.connect(lambda i=i: self._preview.preview_node_hotkey(i))
            self._preview_shortcuts.append(sc)

        # Right-side panel layout: details/project on top, preview on bottom.
        # (A vertical splitter produces a horizontal divider.)
        self._right_split = QSplitter(Qt.Vertical, self)
        self._right_split.setObjectName("RightPanelSplit")
        self._right_split.addWidget(self._details)
        self._right_split.addWidget(self._preview)
        self._right_split.setStretchFactor(0, 3)
        self._right_split.setStretchFactor(1, 2)
        # Give the preview a visible default height; user can adjust the splitter.
        self._right_split.setSizes([520, 380])

        self._properties_dock = QDockWidget("Properties", self)
        self._properties_dock.setObjectName("PropertiesDock")
        self._properties_dock.setWidget(self._right_split)
        self._properties_dock.setAllowedAreas(
            Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea
        )
        # Keep the Properties area visually lightweight (no extra outline/frame).
        self._properties_dock.setStyleSheet("QDockWidget { border: none; }")
        self.addDockWidget(Qt.RightDockWidgetArea, self._properties_dock)

        self._properties_dock.setTitleBarWidget(
            DockCollapsibleTitleBar(self._properties_dock, "Properties")
        )

        self._scripts = ScriptsPanel(self._workspace.project)
        # Selection is context-only (focus existing tab). Opening creates/activates a tab.
        self._scripts.scriptSelected.connect(self._workspace.focus_script_if_open)
        self._scripts.scriptOpened.connect(
            lambda sid: self._workspace.open_script_in_tab(sid, focus=True)
        )
        # Back-compat: scriptActivated now means "open".
        self._scripts.scriptActivated.connect(
            lambda sid: self._workspace.open_script_in_tab(sid, focus=True)
        )
        self._scripts.scriptsChanged.connect(self._workspace.refresh_script_tab_titles)
        self._scripts.scriptsChanged.connect(self._workspace.graphChanged)
        self._workspace.activeScriptChanged.connect(
            lambda _sid: self._scripts.refresh()
        )

        self._scripts_dock = QDockWidget("Scripts", self)
        self._scripts_dock.setObjectName("ScriptsDock")
        self._scripts_dock.setWidget(self._scripts)
        self._scripts_dock.setAllowedAreas(
            Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea
        )
        self.addDockWidget(Qt.LeftDockWidgetArea, self._scripts_dock)

        self._scripts_dock.setTitleBarWidget(
            DockCollapsibleTitleBar(self._scripts_dock, "Scripts")
        )

        self._assets = AssetsPanel(self._workspace.graph, project_dir=None)
        self._workspace.selectionChanged.connect(self._assets.set_selection)
        self._workspace.graphChanged.connect(
            lambda: self._assets.set_graph(self._workspace.graph)
        )
        self._assets.nodesEdited.connect(self._on_nodes_edited)
        self._assets.assetFoldersChanged.connect(self._on_asset_folders_changed)
        self._assets.assetSelectionChanged.connect(self._on_asset_selection_changed)
        self._assets.assetActivated.connect(self._on_asset_activated)

        self._asset_pick_target_node_id: str | None = None

        self._assets_dock = QDockWidget("Assets", self)
        self._assets_dock.setObjectName("AssetsDock")
        self._assets_dock.setWidget(self._assets)
        self._assets_dock.setAllowedAreas(
            Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea
        )
        self.addDockWidget(Qt.LeftDockWidgetArea, self._assets_dock)
        self.splitDockWidget(self._scripts_dock, self._assets_dock, Qt.Vertical)

        self._assets_dock.setTitleBarWidget(
            DockCollapsibleTitleBar(self._assets_dock, "Assets")
        )

        self._vars_dock = QDockWidget("Variables", self)
        self._vars_dock.setObjectName("VarsDock")
        self._vars_dock.setWidget(self._vars_panel)
        self._vars_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.LeftDockWidgetArea, self._vars_dock)
        self.splitDockWidget(self._assets_dock, self._vars_dock, Qt.Vertical)

        self._vars_dock.setTitleBarWidget(
            DockCollapsibleTitleBar(self._vars_dock, "Variables")
        )

        self._log_panel = LogPanel(self)
        self._log_dock = QDockWidget("Log", self)
        self._log_dock.setObjectName("LogDock")
        self._log_dock.setWidget(self._log_panel)
        self._log_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, self._log_dock)
        self._log_dock.setTitleBarWidget(DockCollapsibleTitleBar(self._log_dock, "Log"))
        # Hidden by default; enable from View → Panels.
        self._log_dock.setVisible(False)

        # Give left sidebar panels sane default heights. The user can still adjust
        # the draggable split handles between docks.
        try:
            self.resizeDocks(
                [self._scripts_dock, self._assets_dock, self._vars_dock],
                [260, 260, 340],
                Qt.Orientation.Vertical,
            )
        except Exception:
            pass

        self.setStatusBar(QStatusBar(self))

        self._runtime_proc: QProcess | None = None
        self._export_proc: QProcess | None = None

        self._build_actions()
        self._build_menus()
        self._build_toolbar()

        self._workspace.graphChanged.connect(self._mark_dirty)

        # Layout changes should be persisted in the project file.
        self._workspace.layoutChanged.connect(self._mark_dirty_layout)
        for d in (
            self._properties_dock,
            self._scripts_dock,
            self._assets_dock,
            self._vars_dock,
            self._log_dock,
        ):
            d.dockLocationChanged.connect(lambda _a, d=d: self._mark_dirty_layout())
            d.topLevelChanged.connect(lambda _f, d=d: self._mark_dirty_layout())
            d.visibilityChanged.connect(lambda _v, d=d: self._mark_dirty_layout())

        # If a loaded project contains UI layout, restore it.
        self._restore_layout_from_project_settings()

    def _apply_asset_ref_to_node(self, node_id: str, asset_ref: dict[str, str]) -> None:
        node = self._workspace.graph.nodes.get(node_id)
        if node is None:
            return
        asset_root = str(asset_ref.get("asset_root", "") or "")
        path = str(asset_ref.get("path", "") or "")
        node.payload["asset_root"] = asset_root
        node.payload["path"] = path
        self._workspace.graphChanged.emit()

    def _on_apply_selected_asset(self, node_id: str) -> None:
        asset_ref = self._assets.current_asset_ref()
        if asset_ref is None:
            return
        self._apply_asset_ref_to_node(node_id, asset_ref)

    def _on_pick_asset(self, node_id: str) -> None:
        # Eyedropper: next asset file selection will apply to this node.
        self._asset_pick_target_node_id = str(node_id)
        try:
            self.statusBar().showMessage(
                "Pick an asset file in the Assets panel…", 4000
            )
        except Exception:
            pass

    def _on_asset_selection_changed(self, asset_ref) -> None:
        if not self._asset_pick_target_node_id:
            return
        if not isinstance(asset_ref, dict):
            return
        self._apply_asset_ref_to_node(self._asset_pick_target_node_id, asset_ref)
        self._asset_pick_target_node_id = None

    def _on_asset_activated(self, asset_ref) -> None:
        if not isinstance(asset_ref, dict):
            return
        asset_root = str(asset_ref.get("asset_root", "") or "")
        path = str(asset_ref.get("path", "") or "")
        if not path:
            return

        # Heuristic based on extension.
        ext = (path.rsplit(".", 1)[-1].lower() if "." in path else "").strip()
        type_name: str | None = None
        payload: dict = {"asset_root": asset_root, "path": path}
        if ext in ("png", "jpg", "jpeg", "bmp", "webp", "gif"):
            type_name = "vn.set_background"
        elif ext in ("wav", "mp3", "ogg", "flac", "m4a"):
            type_name = "vn.set_sound"
            payload.setdefault("loop", False)
            payload.setdefault("volume", 1.0)

        if type_name is None:
            return

        # Spawn at the current view center (undoable).
        x = 0.0
        y = 0.0
        try:
            view = self._workspace.findChild(FlowView)
            if view is not None:
                c = view.mapToScene(view.viewport().rect().center())
                x = float(c.x())
                y = float(c.y())
        except Exception:
            pass

        snap = NodeSnapshot(
            id_value=NodeId.new().value,
            type_name=type_name,
            name="",
            x=x,
            y=y,
            payload=payload,
        )
        try:
            self._workspace.undo_stack().push(
                AddNodeCommand(self._workspace.graph, snap)
            )
        except Exception:
            # Fallback: mutate directly.
            n = self._workspace.graph.add_node(type_name, x=x, y=y)
            n.payload.update(payload)

        self._workspace.graphChanged.emit()

    def _open_dialog_editor_for_node(self, node_id: str) -> None:
        node = self._workspace.graph.nodes.get(node_id)
        if node is None:
            return
        try:
            self._dialog_editor_node_id = node_id
            self._dialog_editor.load_payload(dict(node.payload or {}))
            self._dialog_editor_dock.setVisible(True)
            self._dialog_editor.raise_()
        except Exception:
            pass

    def _on_dialog_editor_applied(self, payload: object) -> None:
        node_id = self._dialog_editor_node_id
        if not node_id:
            return
        node = self._workspace.graph.nodes.get(node_id)
        if node is None:
            return
        try:
            node.payload.update(dict(payload or {}))
        except Exception:
            node.payload = dict(payload or {})
        try:
            self._details.nodesEdited.emit([node.id.value])
        except Exception:
            pass
        try:
            self._workspace.graphChanged()
        except Exception:
            try:
                self._details.graphChangedRequested.emit()
            except Exception:
                pass
        # Hide dock after apply
        try:
            self._dialog_editor_dock.setVisible(False)
        except Exception:
            pass

    def _on_dialog_editor_applied_with_undo(self, node_id: str, payload: dict) -> None:
        """Handler for inline DetailsPanel dialog editor commits that pushes an undo command."""
        if not node_id:
            return
        node = self._workspace.graph.nodes.get(node_id)
        if node is None:
            return
        try:
            cmd = SetNodePayloadCommand(
                self._workspace.graph,
                node_id=node_id,
                new_payload=payload,
                text="Edit Dialog",
            )
            self._workspace.undo_stack().push(cmd)
            try:
                self._details.nodesEdited.emit([node.id.value])
            except Exception:
                pass
            try:
                self._workspace.graphChanged()
            except Exception:
                try:
                    self._details.graphChangedRequested.emit()
                except Exception:
                    pass
        except Exception:
            pass

    def _on_nodes_edited(self, node_ids: list[str]) -> None:
        # Update visible node titles across all views.
        for view in self._workspace.findChildren(FlowView):
            view.refresh_node_titles(node_ids)

        # Preview should reflect parameter/payload edits even when we don't emit a full graphChanged.
        try:
            self._preview.refresh()
        except Exception:
            pass

        # Parameter edits are still project edits.
        self._mark_dirty()

    def _on_node_activated(self, node_id: str) -> None:
        self._details.open_node(node_id)

        # Inline editor: if this is a VN dialog node, show an inline editor anchored to the node.
        try:
            node = self._workspace.graph.nodes.get(node_id)
            if node is None:
                return
            if node.type_name != "vn.dialog":
                return
            view = self._workspace.current_view()
            if view is None:
                return
            scene = view.scene()
            if scene is None:
                return
            # Try to locate the NodeItem in the scene so we can position the proxy editor.
            item = None
            try:
                # FlowScene provides node_item lookup; view._scene is the FlowScene instance.
                item = (
                    getattr(view, "_scene", None).node_item(node_id)
                    if getattr(view, "_scene", None) is not None
                    else None
                )
            except Exception:
                item = None
            if item is None:
                return

            editor = InlineDialogEditor(payload=dict(node.payload or {}), parent=self)
            proxy = scene.addWidget(editor)
            try:
                # Parent the proxy to the node item so it follows movement/transform.
                proxy.setParentItem(item)

                # Position the editor to the right of the node and vertically centered.
                br = item.boundingRect()
                # Place a small horizontal gap.
                gap = 8.0
                # Use item-local coordinates since proxy is parented to the item.
                x = br.right() + gap
                # Vertical center relative to node top.
                y = (br.top() + br.bottom()) / 2.0 - proxy.boundingRect().height() / 2.0
                proxy.setPos(QPointF(x, y))
                proxy.setZValue(9999)

                # Prevent the proxy from being movable independently and ignore scene transforms
                try:
                    proxy.setFlag(QGraphicsItem.ItemIsMovable, False)
                    proxy.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
                except Exception:
                    pass
            except Exception:
                pass

            def _cleanup():
                try:
                    scene.removeItem(proxy)
                except Exception:
                    pass

            def _on_applied(payload: dict) -> None:
                try:
                    cmd = SetNodePayloadCommand(
                        self._workspace.graph,
                        node_id=node_id,
                        new_payload=payload,
                        text="Edit Dialog",
                    )
                    self._workspace.undo_stack().push(cmd)
                    self._workspace.graphChanged.emit()
                except Exception:
                    pass
                _cleanup()

            def _on_canceled() -> None:
                _cleanup()

            try:
                editor.applied.connect(_on_applied)
                editor.canceled.connect(_on_canceled)
            except Exception:
                pass
        except Exception:
            pass

    def _on_workspace_selection_changed(self, node_ids: list[str]) -> None:
        self._selected_node_ids = list(node_ids)
        try:
            self._preview.set_preview_hotkey_nodes(self._selected_node_ids)
        except Exception:
            pass

    def _update_title(self) -> None:
        name = self._file_state.path.name if self._file_state.path else "Untitled"
        mark = " *" if self._dirty else ""
        self.setWindowTitle(f"floweditor — {name}{mark}")

    def _mark_dirty(self) -> None:
        if not self._dirty:
            self._dirty = True
            self._update_title()

    def _clear_dirty(self) -> None:
        if self._dirty:
            self._dirty = False
            self._update_title()

    def _maybe_prompt_save(self) -> bool:
        """Return True if it's OK to proceed (saved/discarded), False if cancelled."""
        if self._smoke_mode:
            return True
        if not self._dirty:
            return True

        res = QMessageBox.warning(
            self,
            "Unsaved changes",
            "This project has unsaved changes.\n\nDo you want to save them?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )

        if res == QMessageBox.StandardButton.Discard:
            return True
        if res == QMessageBox.StandardButton.Save:
            self._on_save()
            return not self._dirty
        return False

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if not self._maybe_prompt_save():
            event.ignore()
            return
        event.accept()

    def changeEvent(self, event) -> None:  # type: ignore[override]
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:
            # Ensure QGraphicsView/QGraphicsItems repaint with new palette.
            for view in self._workspace.findChildren(FlowView):
                view.apply_palette()
                view.viewport().update()

    def _build_actions(self) -> None:
        self.act_new = QAction("New", self)
        self.act_new.setShortcut(QKeySequence.New)
        self.act_new.triggered.connect(self._on_new)

        self.act_open = QAction("Open…", self)
        self.act_open.setShortcut(QKeySequence.Open)
        self.act_open.triggered.connect(self._on_open)

        self.act_save = QAction("Save", self)
        self.act_save.setShortcut(QKeySequence.Save)
        self.act_save.triggered.connect(self._on_save)

        self.act_save_as = QAction("Save As…", self)
        self.act_save_as.setShortcut(QKeySequence.SaveAs)
        self.act_save_as.triggered.connect(self._on_save_as)

        self.act_editor_settings = QAction("Editor Settings…", self)
        self.act_editor_settings.triggered.connect(self._on_editor_settings)

        self.act_project_settings = QAction("Project Settings…", self)
        self.act_project_settings.triggered.connect(self._on_project_settings)

        self.act_undo = QAction("Undo", self)
        self.act_undo.setShortcut(QKeySequence.Undo)
        self.act_undo.triggered.connect(self._workspace.undo)

        self.act_redo = QAction("Redo", self)
        self.act_redo.setShortcut(QKeySequence.Redo)
        self.act_redo.triggered.connect(self._workspace.redo)

        self.act_cut = QAction("Cut", self)
        self.act_cut.setShortcut(QKeySequence.Cut)
        self.act_cut.triggered.connect(self._workspace.cut)

        self.act_copy = QAction("Copy", self)
        self.act_copy.setShortcut(QKeySequence.Copy)
        self.act_copy.triggered.connect(self._workspace.copy)

        self.act_paste = QAction("Paste", self)
        self.act_paste.setShortcut(QKeySequence.Paste)
        self.act_paste.triggered.connect(self._workspace.paste)

        self.act_delete = QAction("Delete", self)
        self.act_delete.setShortcut(QKeySequence.Delete)
        self.act_delete.triggered.connect(self._workspace.delete_selection)

        self.act_save_user_macro = QAction("Save Selection as Macro…", self)
        self.act_save_user_macro.triggered.connect(
            self._on_save_selection_as_user_macro
        )

        self.act_export_user_macro = QAction("Export Macro…", self)
        self.act_export_user_macro.triggered.connect(self._on_export_user_macro)

        self.act_import_user_macro = QAction("Import Macro…", self)
        self.act_import_user_macro.triggered.connect(self._on_import_user_macro)

        self.act_delete_user_macro = QAction("Delete Macro…", self)
        self.act_delete_user_macro.triggered.connect(self._on_delete_user_macro)

        self.act_save_user_template = QAction("Save Selection as Template…", self)
        self.act_save_user_template.triggered.connect(
            self._on_save_selection_as_user_template
        )

        self.act_import_user_template = QAction("Import Template Pack…", self)
        self.act_import_user_template.triggered.connect(self._on_import_user_template)

        self.act_export_user_template = QAction("Export Template Pack…", self)
        self.act_export_user_template.triggered.connect(self._on_export_user_template)

        self.act_delete_user_template = QAction("Delete Imported Template…", self)
        self.act_delete_user_template.triggered.connect(self._on_delete_user_template)

        self.act_run_runtime = QAction("Run Runtime", self)
        self.act_run_runtime.triggered.connect(self._on_run_runtime)

        self.act_export_runtime = QAction("Export Runtime…", self)
        self.act_export_runtime.triggered.connect(self._on_export_runtime)

        self.act_validate_project = QAction("Validate Project", self)
        self.act_validate_project.triggered.connect(self._on_validate_project)

        self.act_new_tab = QAction("New Tab", self)
        self.act_new_tab.setShortcut(QKeySequence.AddTab)
        self.act_new_tab.triggered.connect(self._workspace.new_tab)

        self.act_focus = QAction("Focus", self)
        self.act_focus.setShortcut(QKeySequence("F"))
        self.act_focus.triggered.connect(self._workspace.focus_on_mean)

        self.act_preview_focus_selection = QAction("Preview: Focus to Selection", self)
        # Plain number keys are reserved for preview choice selection.
        self.act_preview_focus_selection.setShortcut(QKeySequence("Ctrl+1"))
        self.act_preview_focus_selection.triggered.connect(
            self._on_preview_focus_selection
        )

        self.act_split_h = QAction("Split Horizontal", self)
        self.act_split_h.triggered.connect(lambda: self._workspace.split(Qt.Horizontal))

        self.act_split_v = QAction("Split Vertical", self)
        self.act_split_v.triggered.connect(lambda: self._workspace.split(Qt.Vertical))

        self.act_close_split = QAction("Close Split", self)
        self.act_close_split.triggered.connect(self._workspace.close_split)

        self.act_clear_log = QAction("Clear Log", self)
        self.act_clear_log.triggered.connect(
            lambda _c=False: (
                getattr(self, "_log_panel", None).clear()
                if getattr(self, "_log_panel", None) is not None
                else None
            )
        )

        self.act_about_licenses = QAction("About / Licenses…", self)
        self.act_about_licenses.triggered.connect(self._on_about_licenses)
        self.act_preview_node_ui = QAction("Preview Node UI", self)
        self.act_preview_node_ui.setShortcut(QKeySequence("Ctrl+H"))
        self.act_preview_node_ui.triggered.connect(
            lambda _c=False: self._on_preview_node_ui()
        )

    def _build_toolbar(self) -> None:
        from PySide6.QtWidgets import QToolBar

        tb = QToolBar("Main", self)
        tb.setObjectName("MainToolbar")
        tb.addAction(self.act_run_runtime)
        # Shortcut for quick play
        try:
            self.act_run_runtime.setShortcut(QKeySequence("F5"))
        except Exception:
            pass
        self.addToolBar(tb)

    def _build_menus(self) -> None:
        menu_file = self.menuBar().addMenu("File")
        menu_file.addAction(self.act_new)
        menu_file.addAction(self.act_open)
        menu_file.addSeparator()
        menu_file.addAction(self.act_save)
        menu_file.addAction(self.act_save_as)
        menu_file.addSeparator()
        menu_file.addAction(self.act_editor_settings)
        menu_file.addAction(self.act_project_settings)

        menu_file.addSeparator()
        menu_file_templates = menu_file.addMenu("Templates")

        # Built-in templates (same list as Edit → Templates).
        sub_builtin = menu_file_templates.addMenu("Insert Built-in")
        templates_by_category: dict[str, list] = {}
        for spec in all_templates():
            cat = str(getattr(spec, "category", "General") or "General")
            templates_by_category.setdefault(cat, []).append(spec)

        for cat in sorted(templates_by_category.keys(), key=lambda s: s.casefold()):
            sub = sub_builtin.addMenu(cat)
            specs = sorted(
                templates_by_category[cat],
                key=lambda s: (str(getattr(s, "name", "") or "")).casefold(),
            )
            for spec in specs:
                act = QAction(spec.name, self)
                try:
                    act.setToolTip(spec.description)
                except Exception:
                    pass
                act.triggered.connect(
                    lambda _checked=False, tid=spec.template_id, name=spec.name: self._on_insert_template(
                        tid, name
                    )
                )
                sub.addAction(act)

        menu_file_templates.addSeparator()
        menu_file_templates.addAction(self.act_save_user_template)
        menu_file_templates.addSeparator()
        self._menu_insert_user_template = menu_file_templates.addMenu("Insert Imported")
        self._refresh_user_templates_menu()
        menu_file_templates.addSeparator()
        menu_file_templates.addAction(self.act_import_user_template)
        menu_file_templates.addAction(self.act_export_user_template)
        menu_file_templates.addAction(self.act_delete_user_template)

        menu_file.addSeparator()
        menu_file.addAction(self.act_run_runtime)
        menu_file.addAction(self.act_export_runtime)
        menu_file.addSeparator()
        menu_file.addAction(self.act_validate_project)

        menu_edit = self.menuBar().addMenu("Edit")
        menu_edit.addAction(self.act_undo)
        menu_edit.addAction(self.act_redo)
        menu_edit.addSeparator()
        menu_edit.addAction(self.act_cut)
        menu_edit.addAction(self.act_copy)
        menu_edit.addAction(self.act_paste)
        menu_edit.addSeparator()
        menu_edit.addAction(self.act_delete)

        menu_templates = menu_edit.addMenu("Templates")
        # Stable ordering: category A→Z, template name A→Z.
        templates_by_category: dict[str, list] = {}
        for spec in all_templates():
            cat = str(getattr(spec, "category", "General") or "General")
            templates_by_category.setdefault(cat, []).append(spec)

        for cat in sorted(templates_by_category.keys(), key=lambda s: s.casefold()):
            sub = menu_templates.addMenu(cat)
            specs = sorted(
                templates_by_category[cat],
                key=lambda s: (str(getattr(s, "name", "") or "")).casefold(),
            )
            for spec in specs:
                act = QAction(spec.name, self)
                try:
                    act.setToolTip(spec.description)
                except Exception:
                    pass
                act.triggered.connect(
                    lambda _checked=False, tid=spec.template_id, name=spec.name: self._on_insert_template(
                        tid, name
                    )
                )
                sub.addAction(act)

        # Nuke-style user macros: reusable node groups saved in editor settings.
        menu_macros = menu_edit.addMenu("Macros")
        menu_macros.addAction(self.act_save_user_macro)
        menu_macros.addAction(self.act_export_user_macro)
        menu_macros.addAction(self.act_import_user_macro)
        menu_macros.addAction(self.act_delete_user_macro)
        menu_macros.addSeparator()
        self._menu_insert_user_macro = menu_macros.addMenu("Insert")
        self._refresh_user_macros_menu()

        menu_view = self.menuBar().addMenu("View")
        menu_view.addAction(self.act_new_tab)
        menu_view.addAction(self.act_focus)
        menu_view.addAction(self.act_preview_focus_selection)
        menu_view.addSeparator()
        menu_view.addAction(self.act_preview_node_ui)
        menu_view.addAction(self.act_split_h)
        menu_view.addAction(self.act_split_v)
        menu_view.addAction(self.act_close_split)

        menu_view.addSeparator()
        menu_panels = menu_view.addMenu("Panels")

        def _show_details() -> None:
            try:
                self._properties_dock.setVisible(True)
                self._properties_dock.raise_()
                self._right_split.setSizes([520, 380])
                self._details.tabs.setCurrentIndex(0)
                self._details.setFocus(Qt.FocusReason.ShortcutFocusReason)
            except Exception:
                pass

        def _show_project() -> None:
            try:
                self._properties_dock.setVisible(True)
                self._properties_dock.raise_()
                idx = self._details.tabs.indexOf(self._project_panel)
                if idx >= 0:
                    self._details.tabs.setCurrentIndex(idx)
                self._details.setFocus(Qt.FocusReason.ShortcutFocusReason)
            except Exception:
                pass

        def _show_preview() -> None:
            try:
                self._properties_dock.setVisible(True)
                self._properties_dock.raise_()
                self._right_split.setSizes([340, 700])
                self._preview.setFocus(Qt.FocusReason.ShortcutFocusReason)
            except Exception:
                pass

        # Expose panel helpers and menu to instance scope so other methods can reuse them.
        self._menu_panels = menu_panels
        self._show_details = _show_details
        self._show_project = _show_project
        self._show_preview = _show_preview

        menu_help = self.menuBar().addMenu("Help")
        menu_help.addAction(self.act_about_licenses)

    def _on_about_licenses(self) -> None:
        dlg = AboutLicensesDialog(self)
        dlg.exec()
        act_details = QAction("Show Details", self)
        act_details.triggered.connect(lambda _c=False: self._show_details())
        self._menu_panels.addAction(act_details)

        act_project = QAction("Show Project", self)
        act_project.triggered.connect(lambda _c=False: self._show_project())
        self._menu_panels.addAction(act_project)

        act_preview = QAction("Show Preview", self)
        act_preview.triggered.connect(lambda _c=False: self._show_preview())
        self._menu_panels.addAction(act_preview)

        self._menu_panels.addSeparator()

        def _add_panel_actions(label: str, dock: QDockWidget) -> None:
            act_open = QAction(f"Open {label}", self)

            def _open() -> None:
                try:
                    dock.setVisible(True)
                    dock.raise_()
                except Exception:
                    pass

            act_open.triggered.connect(lambda _c=False: _open())
            self._menu_panels.addAction(act_open)

            act_toggle = QAction(f"Show {label}", self)
            act_toggle.setCheckable(True)
            act_toggle.setChecked(dock.isVisible())
            act_toggle.triggered.connect(
                lambda checked=False, d=dock: (
                    d.setVisible(bool(checked)),
                    d.raise_() if checked else None,
                )
            )
            dock.visibilityChanged.connect(
                lambda v, a=act_toggle: a.setChecked(bool(v))
            )
            self._menu_panels.addAction(act_toggle)

            sub_move = self._menu_panels.addMenu(f"Move {label}")
            act_left = QAction("To Left Sidebar", self)
            act_right = QAction("To Right Sidebar", self)

            def _move(area: Qt.DockWidgetArea) -> None:
                try:
                    self.addDockWidget(area, dock)
                    dock.setVisible(True)
                    dock.raise_()
                except Exception:
                    pass

            act_left.triggered.connect(lambda _c=False: _move(Qt.LeftDockWidgetArea))
            act_right.triggered.connect(lambda _c=False: _move(Qt.RightDockWidgetArea))
            sub_move.addAction(act_left)
            sub_move.addAction(act_right)

        _add_panel_actions("Scripts", self._scripts_dock)
        _add_panel_actions("Assets", self._assets_dock)
        _add_panel_actions("Variables", self._vars_dock)
        _add_panel_actions("Properties", self._properties_dock)
        _add_panel_actions("Log", self._log_dock)

        self._menu_panels.addSeparator()
        self._menu_panels.addAction(self.act_clear_log)

    def _on_preview_focus_selection(self) -> None:
        if not self._selected_node_ids:
            return
        node_id = self._selected_node_ids[0]
        # Preview is always visible in the bottom split; just bring the dock forward.
        self._properties_dock.raise_()
        self._preview.focus_to_node(node_id)

    def _on_insert_template(self, template_id: str, template_name: str) -> None:
        v = self._workspace.current_view()
        if v is None:
            return
        payload = template_payload(template_id)
        if payload is None:
            return
        v.insert_payload(
            payload, scene_pos=None, macro_text=f"Insert Template: {template_name}"
        )

    def _user_macros(self) -> dict[str, dict]:
        extra = (
            self._editor_settings.extra
            if isinstance(self._editor_settings.extra, dict)
            else {}
        )
        raw = extra.get("user_macros", {})
        return dict(raw) if isinstance(raw, dict) else {}

    def _set_user_macros(self, macros: dict[str, dict]) -> None:
        if not isinstance(self._editor_settings.extra, dict):
            self._editor_settings.extra = {}
        self._editor_settings.extra["user_macros"] = dict(macros)
        try:
            save_editor_settings(self._editor_settings)
        except Exception:
            pass

    def _refresh_user_macros_menu(self) -> None:
        m = getattr(self, "_menu_insert_user_macro", None)
        if m is None:
            return
        try:
            m.clear()
        except Exception:
            return

        macros = self._user_macros()
        for name in sorted(macros.keys(), key=lambda s: s.lower()):
            act = QAction(name, self)
            act.triggered.connect(
                lambda _checked=False, n=name: self._on_insert_user_macro(n)
            )
            m.addAction(act)

        if not macros:
            act = QAction("(none)", self)
            act.setEnabled(False)
            m.addAction(act)

    def _on_insert_user_macro(self, name: str) -> None:
        v = self._workspace.current_view()
        if v is None:
            return
        macros = self._user_macros()
        payload = macros.get(str(name))
        if not isinstance(payload, dict):
            return
        v.insert_payload(payload, scene_pos=None, macro_text=f"Insert Macro: {name}")

    def _on_save_selection_as_user_macro(self) -> None:
        v = self._workspace.current_view()
        if v is None:
            return
        payload = v.build_payload_from_selection()
        if not isinstance(payload, dict):
            try:
                self.statusBar().showMessage("No selection to save as macro", 3000)
            except Exception:
                pass
            return

        name, ok = QInputDialog.getText(self, "Save Macro", "Macro name:")
        if not ok:
            return
        name = str(name or "").strip()
        if not name:
            return

        macros = self._user_macros()
        macros[name] = payload
        self._set_user_macros(macros)
        self._refresh_user_macros_menu()
        try:
            self.statusBar().showMessage(f"Saved macro: {name}", 3000)
        except Exception:
            pass

    def _on_delete_user_macro(self) -> None:
        macros = self._user_macros()
        if not macros:
            return
        items = sorted(macros.keys(), key=lambda s: s.lower())
        name, ok = QInputDialog.getItem(self, "Delete Macro", "Macro:", items, 0, False)
        if not ok:
            return
        name = str(name or "").strip()
        if not name:
            return
        if name in macros:
            macros.pop(name, None)
            self._set_user_macros(macros)
            self._refresh_user_macros_menu()
            try:
                self.statusBar().showMessage(f"Deleted macro: {name}", 3000)
            except Exception:
                pass

    def _on_export_user_macro(self) -> None:
        macros = self._user_macros()
        if not macros:
            return

        items = sorted(macros.keys(), key=lambda s: s.lower())
        name, ok = QInputDialog.getItem(self, "Export Macro", "Macro:", items, 0, False)
        if not ok:
            return
        name = str(name or "").strip()
        if not name:
            return
        payload = macros.get(name)
        if not isinstance(payload, dict):
            return

        default_path = (
            self._file_state.path.parent if self._file_state.path else Path.cwd()
        ) / f"{name}.flowmacro.json"
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export Macro",
            str(default_path),
            "Flow Macro (*.flowmacro.json *.json);;All Files (*)",
        )
        if not path_str:
            return
        path = Path(path_str)
        if not path.name.endswith(".flowmacro.json") and path.suffix.lower() != ".json":
            path = path.with_suffix(".flowmacro.json")

        data = {
            "format": "floweditor.macro",
            "version": 1,
            "name": name,
            "payload": payload,
        }
        try:
            path.write_text(
                json.dumps(data, indent=2, sort_keys=True), encoding="utf-8"
            )
            try:
                self.statusBar().showMessage(f"Exported macro: {path.name}", 3000)
            except Exception:
                pass
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Export failed", str(exc))

    def _on_import_user_macro(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Import Macro",
            str(self._file_state.path.parent if self._file_state.path else Path.cwd()),
            "Flow Macro (*.flowmacro.json *.json);;All Files (*)",
        )
        if not path_str:
            return
        path = Path(path_str)

        try:
            raw = path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Import failed", str(exc))
            return

        payload: dict | None = None
        suggested_name = path.stem.replace(".flowmacro", "")
        if isinstance(data, dict) and isinstance(data.get("payload"), dict):
            payload = data.get("payload")
            suggested_name = str(data.get("name", suggested_name) or suggested_name)
        elif isinstance(data, dict):
            # Allow importing a raw clipboard payload.
            payload = data

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("nodes"), list)
            or not isinstance(payload.get("edges"), list)
        ):
            QMessageBox.critical(
                self, "Import failed", "File is not a valid macro payload"
            )
            return

        name, ok = QInputDialog.getText(
            self, "Import Macro", "Macro name:", text=str(suggested_name)
        )
        if not ok:
            return
        name = str(name or "").strip()
        if not name:
            return

        macros = self._user_macros()
        if name in macros:
            btn = QMessageBox.question(
                self,
                "Overwrite macro?",
                f"Macro '{name}' already exists. Overwrite?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if btn != QMessageBox.Yes:
                return

        macros[name] = payload
        self._set_user_macros(macros)
        self._refresh_user_macros_menu()

    def _user_templates(self) -> dict[str, dict]:
        extra = (
            self._editor_settings.extra
            if isinstance(self._editor_settings.extra, dict)
            else {}
        )
        raw = extra.get("user_templates", {})
        return dict(raw) if isinstance(raw, dict) else {}

    def _normalize_template_entry(self, entry: object) -> dict | None:
        if isinstance(entry, dict):
            # New-style: {payload, category?, description?}
            if isinstance(entry.get("payload"), dict):
                return {
                    "payload": entry.get("payload"),
                    "category": str(entry.get("category", "Imported") or "Imported"),
                    "description": str(entry.get("description", "") or ""),
                }
            # Old-style: raw clipboard payload
            if isinstance(entry.get("nodes"), list) and isinstance(
                entry.get("edges"), list
            ):
                return {"payload": entry, "category": "Imported", "description": ""}
        return None

    def _set_user_templates(self, templates: dict[str, dict]) -> None:
        if not isinstance(self._editor_settings.extra, dict):
            self._editor_settings.extra = {}
        self._editor_settings.extra["user_templates"] = dict(templates)
        try:
            save_editor_settings(self._editor_settings)
        except Exception:
            pass

    def _refresh_user_templates_menu(self) -> None:
        m = getattr(self, "_menu_insert_user_template", None)
        if m is None:
            return
        try:
            m.clear()
        except Exception:
            return

        templates = self._user_templates()
        grouped: dict[str, list[tuple[str, dict]]] = {}
        for name in sorted(templates.keys(), key=lambda s: s.lower()):
            entry = self._normalize_template_entry(templates.get(name))
            if entry is None:
                continue
            cat = str(entry.get("category", "Imported") or "Imported")
            grouped.setdefault(cat, []).append((name, entry))

        for cat in sorted(grouped.keys(), key=lambda s: s.casefold()):
            sub = m.addMenu(cat)
            for name, entry in sorted(grouped[cat], key=lambda x: x[0].casefold()):
                act = QAction(name, self)
                desc = str(entry.get("description", "") or "").strip()
                if desc:
                    try:
                        act.setToolTip(desc)
                    except Exception:
                        pass
                act.triggered.connect(
                    lambda _checked=False, n=name: self._on_insert_user_template(n)
                )
                sub.addAction(act)

        if not grouped:
            act = QAction("(none)", self)
            act.setEnabled(False)
            m.addAction(act)

    def _on_insert_user_template(self, name: str) -> None:
        v = self._workspace.current_view()
        if v is None:
            return
        templates = self._user_templates()
        entry = self._normalize_template_entry(templates.get(str(name)))
        if entry is None:
            return
        payload = entry.get("payload")
        if not isinstance(payload, dict):
            return
        v.insert_payload(payload, scene_pos=None, macro_text=f"Insert Template: {name}")

    def _on_save_selection_as_user_template(self) -> None:
        v = self._workspace.current_view()
        if v is None:
            return
        payload = v.build_payload_from_selection()
        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("nodes"), list)
            or not isinstance(payload.get("edges"), list)
        ):
            try:
                self.statusBar().showMessage("No selection to save as template", 3000)
            except Exception:
                pass
            return

        name, ok = QInputDialog.getText(self, "Save Template", "Template name:")
        if not ok:
            return
        name = str(name or "").strip()
        if not name:
            return

        templates = self._user_templates()
        if name in templates:
            btn = QMessageBox.question(
                self,
                "Overwrite template?",
                f"Template '{name}' already exists. Overwrite?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if btn != QMessageBox.Yes:
                return

        templates[name] = {"payload": payload, "category": "User", "description": ""}
        self._set_user_templates(templates)
        self._refresh_user_templates_menu()
        try:
            self.statusBar().showMessage(f"Saved template: {name}", 3000)
        except Exception:
            pass

    def _on_export_user_template(self) -> None:
        templates = self._user_templates()
        if not templates:
            return

        path_s, _flt = QFileDialog.getSaveFileName(
            self,
            "Export Template Pack",
            str(Path.home() / "templates.flow.templates.json"),
            "Flow Templates (*.json)",
        )
        if not path_s:
            return
        path = Path(path_s)
        if path.suffix.lower() != ".json":
            path = path.with_suffix(".json")

        # Normalize entries for export so packs can carry optional metadata.
        out_templates: dict[str, dict] = {}
        for name, raw in templates.items():
            entry = self._normalize_template_entry(raw)
            if entry is None:
                continue
            out_templates[str(name)] = entry

        pack = {"version": 1, "templates": out_templates}
        try:
            path.write_text(
                json.dumps(pack, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            self.statusBar().showMessage(f"Exported template pack: {path.name}", 3000)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Export Template Pack", str(exc))

    def _on_import_user_template(self) -> None:
        path_s, _flt = QFileDialog.getOpenFileName(
            self,
            "Import Template Pack",
            str(Path.home()),
            "Flow Templates (*.json)",
        )
        if not path_s:
            return
        path = Path(path_s)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self, "Import Template Pack", f"Failed to read JSON: {exc}"
            )
            return

        incoming = None
        if isinstance(data, dict):
            incoming = data.get("templates")
            if incoming is None and isinstance(data.get("payload"), dict):
                incoming = data.get("payload")

        if not isinstance(incoming, dict):
            QMessageBox.critical(
                self,
                "Import Template Pack",
                "Invalid template pack (missing templates dict)",
            )
            return

        templates = self._user_templates()
        added = 0
        for name, raw in incoming.items():
            n = str(name or "").strip()
            if not n:
                continue
            entry = self._normalize_template_entry(raw)
            if entry is None:
                continue
            templates[n] = entry
            added += 1

        if added:
            self._set_user_templates(templates)
            self._refresh_user_templates_menu()
            try:
                self.statusBar().showMessage(f"Imported {added} template(s)", 3000)
            except Exception:
                pass

    def _on_delete_user_template(self) -> None:
        templates = self._user_templates()
        if not templates:
            return
        items = sorted(templates.keys(), key=lambda s: s.lower())
        name, ok = QInputDialog.getItem(
            self, "Delete Imported Template", "Template:", items, 0, False
        )
        if not ok:
            return
        name = str(name or "").strip()
        if not name:
            return
        if name in templates:
            templates.pop(name, None)
            self._set_user_templates(templates)
            self._refresh_user_templates_menu()
            try:
                self.statusBar().showMessage(f"Deleted imported template: {name}", 3000)
            except Exception:
                pass

    def _on_new(self) -> None:
        if not self._maybe_prompt_save():
            return
        self._file_state = FileState()
        self._workspace.project.project_settings = {}
        self._workspace.reset_to_empty_graph()
        self._scripts.refresh()
        self._assets.set_project_dir(None)
        self._assets.set_project_settings(ProjectSettings())
        self._project_panel.set_project_dir(None)
        self._project_panel.set_settings(ProjectSettings())
        try:
            self._vars_panel.set_settings(ProjectSettings())
        except Exception:
            pass
        self._preview.set_project_dir(None)
        self._preview.refresh()
        self._clear_dirty()
        self._update_title()
        self.statusBar().showMessage("New graph", 2000)

    def _on_open(self) -> None:
        if not self._maybe_prompt_save():
            return
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Open Project",
            str(self._file_state.path.parent if self._file_state.path else Path.cwd()),
            "Flow Project (*.flow.json *.json);;All Files (*)",
        )
        if not path_str:
            return

        path = Path(path_str)
        try:
            self._workspace.load_from_file(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Open failed", str(exc))
            return

        self._scripts.refresh()

        self._file_state.path = path
        self._assets.set_project_dir(path.parent)
        proj_settings = ProjectSettings.from_dict(
            self._workspace.project.project_settings
        )
        self._assets.set_project_settings(proj_settings)
        self._project_panel.set_project_dir(path.parent)
        self._project_panel.set_settings(proj_settings)
        try:
            self._vars_panel.set_settings(proj_settings)
        except Exception:
            pass
        self._preview.set_project_dir(path.parent)
        self._preview.refresh()

        self._restore_layout_from_project_settings()
        self._clear_dirty()
        self._update_title()
        self.statusBar().showMessage(f"Opened {path.name}", 2500)

    def _on_save(self) -> None:
        if not self._file_state.path:
            self._on_save_as()
            return

        try:
            self._capture_layout_into_project_settings()
            self._workspace.save_to_file(self._file_state.path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Save failed", str(exc))
            return

        self._clear_dirty()
        self.statusBar().showMessage(f"Saved {self._file_state.path.name}", 2500)

    def _on_save_as(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Save Project",
            str(self._file_state.path or (Path.cwd() / "graph.json")),
            "Flow Project (*.flow.json *.json);;All Files (*)",
        )
        if not path_str:
            return

        path = Path(path_str)
        # Prefer .flow.json as the project 'script' file, but stay compatible with .json.
        if not path.name.endswith(".flow.json") and path.suffix.lower() != ".json":
            path = path.with_suffix(".flow.json")

        try:
            self._capture_layout_into_project_settings()
            self._workspace.save_to_file(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Save failed", str(exc))
            return

        self._file_state.path = path
        self._assets.set_project_dir(path.parent)
        proj_settings = ProjectSettings.from_dict(
            self._workspace.project.project_settings
        )
        self._assets.set_project_settings(proj_settings)
        self._project_panel.set_project_dir(path.parent)
        self._project_panel.set_settings(proj_settings)
        try:
            self._vars_panel.set_settings(proj_settings)
        except Exception:
            pass
        self._preview.set_project_dir(path.parent)
        self._clear_dirty()
        self._update_title()
        self.statusBar().showMessage(f"Saved {path.name}", 2500)

    def _ensure_saved_project_path(self) -> Path | None:
        if self._file_state.path:
            return self._file_state.path
        self._on_save_as()
        return self._file_state.path

    def _repo_root(self) -> Path:
        # main_window.py -> app/ -> floweditor/ -> src/ -> repo
        return Path(__file__).resolve().parents[3]

    def _start_process(self, *, label: str, args: list[str], on_done) -> QProcess:
        proc = QProcess(self)
        proc.setProgram(sys.executable)
        proc.setArguments(args)
        proc.setWorkingDirectory(str(self._repo_root()))
        proc.finished.connect(on_done)
        proc.start()  # Non-blocking; keep QProcess so we can receive signals.
        if not proc.waitForStarted(3000):
            QMessageBox.critical(self, label, "Failed to start process")
        return proc

    def _on_run_runtime(self) -> None:
        path = self._ensure_saved_project_path()
        if not path:
            return

        # Preflight: block running on known runtime blockers.
        log = logging.getLogger("floweditor.run")
        if log.level == logging.NOTSET:
            log.setLevel(logging.INFO)
        try:
            issues = validate_project(
                self._workspace.project, self._registry, project_dir=path.parent
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("Validation crashed during run")
            QMessageBox.critical(self, "Run Runtime", f"Validation failed: {exc}")
            try:
                self._log_dock.setVisible(True)
                self._log_dock.raise_()
            except Exception:
                pass
            return

        errors = 0
        warnings = 0
        for it in issues:
            sev = str(it.severity or "").strip().lower()
            if sev == "error":
                errors += 1
            elif sev == "warning":
                warnings += 1

        if issues:
            log.info("Run preflight: %d error(s), %d warning(s)", errors, warnings)
            for it in issues:
                suffix = ""
                if it.script_id:
                    suffix += f" script={it.script_id}"
                if it.node_id:
                    suffix += f" node={it.node_id}"
                sev = str(it.severity or "info").strip().upper()
                log.warning("[%s] %s%s", sev, it.message, suffix)

        if errors:
            try:
                self._log_dock.setVisible(True)
                self._log_dock.raise_()
            except Exception:
                pass
            QMessageBox.warning(
                self,
                "Run Runtime",
                (
                    f"Run blocked: {errors} validation error(s) found.\n\n"
                    "Fix the issues and try again (see View → Panels → Log)."
                ),
            )
            return

        # Launch runtime (pygame window) via module invocation to avoid depending
        # on console-script resolution.
        args = ["-m", "floweditor.runtime_main", str(path)]

        def _done(_exit_code: int, _status) -> None:
            self.statusBar().showMessage("Runtime exited", 2000)

        self._runtime_proc = self._start_process(
            label="Run Runtime", args=args, on_done=_done
        )
        if warnings:
            self.statusBar().showMessage(
                f"Runtime started ({warnings} warning(s); see Log)", 2500
            )
        else:
            self.statusBar().showMessage("Runtime started", 2000)

    def _on_export_runtime(self) -> None:
        path = self._ensure_saved_project_path()
        if not path:
            return

        # Preflight: block export on known runtime blockers.
        log = logging.getLogger("floweditor.export")
        if log.level == logging.NOTSET:
            log.setLevel(logging.INFO)
        try:
            issues = validate_project(
                self._workspace.project, self._registry, project_dir=path.parent
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("Validation crashed during export")
            QMessageBox.critical(self, "Export Runtime", f"Validation failed: {exc}")
            try:
                self._log_dock.setVisible(True)
                self._log_dock.raise_()
            except Exception:
                pass
            return

        errors = 0
        warnings = 0
        for it in issues:
            sev = str(it.severity or "").strip().lower()
            if sev == "error":
                errors += 1
            elif sev == "warning":
                warnings += 1

        if issues:
            log.info("Export preflight: %d error(s), %d warning(s)", errors, warnings)
            for it in issues:
                suffix = ""
                if it.script_id:
                    suffix += f" script={it.script_id}"
                if it.node_id:
                    suffix += f" node={it.node_id}"
                sev = str(it.severity or "info").strip().upper()
                log.warning("[%s] %s%s", sev, it.message, suffix)

        if errors:
            try:
                self._log_dock.setVisible(True)
                self._log_dock.raise_()
            except Exception:
                pass
            QMessageBox.warning(
                self,
                "Export Runtime",
                (
                    f"Export blocked: {errors} validation error(s) found.\n\n"
                    "Fix the issues and try again (see View → Panels → Log)."
                ),
            )
            return

        build_script = self._repo_root() / "scripts" / "packaging" / "build_runtime.py"
        if not build_script.exists():
            QMessageBox.critical(
                self,
                "Export Runtime",
                "Packaging scripts not found. This editor build may not include source packaging tools.",
            )
            return

        args = [str(build_script), "--clean", "--project", str(path)]
        # On macOS, default to universal2 so the output is usable on Intel+Apple Silicon.
        if sys.platform == "darwin":
            args.append("--mac-universal")

        def _done(_exit_code: int, _status) -> None:
            QMessageBox.information(
                self, "Export Runtime", "Build finished. See dist/ in the repo."
            )

        self._export_proc = self._start_process(
            label="Export Runtime", args=args, on_done=_done
        )
        if warnings:
            QMessageBox.information(
                self,
                "Export Runtime",
                (
                    f"Build started with {warnings} warning(s). It may take a while.\n\n"
                    "See View → Panels → Log for details."
                ),
            )
        else:
            QMessageBox.information(
                self, "Export Runtime", "Build started. It may take a while."
            )

    def _on_validate_project(self) -> None:
        log = logging.getLogger("floweditor.validate")
        if log.level == logging.NOTSET:
            log.setLevel(logging.INFO)

        project_dir: Path | None = None
        if self._file_state.path is not None:
            try:
                project_dir = self._file_state.path.parent
            except Exception:
                project_dir = None

        try:
            issues = validate_project(
                self._workspace.project, self._registry, project_dir=project_dir
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("Project validation crashed")
            QMessageBox.critical(self, "Validate Project", f"Validation failed: {exc}")
            try:
                self._log_dock.setVisible(True)
                self._log_dock.raise_()
            except Exception:
                pass
            return

        errors = 0
        warnings = 0
        for it in issues:
            sev = str(it.severity or "").strip().lower()
            if sev == "error":
                errors += 1
            elif sev == "warning":
                warnings += 1

        log.info("Validate Project: %d error(s), %d warning(s)", errors, warnings)
        if project_dir is None:
            log.info("Note: project is unsaved; asset checks may be less accurate")

        for it in issues:
            suffix = ""
            if it.script_id:
                suffix += f" script={it.script_id}"
            if it.node_id:
                suffix += f" node={it.node_id}"
            sev = str(it.severity or "info").strip().upper()
            log.warning("[%s] %s%s", sev, it.message, suffix)

        # Focus the first actionable issue (prefer errors).
        focus_issue = next(
            (x for x in issues if str(x.severity).lower() == "error" and x.node_id),
            None,
        )
        if focus_issue is None:
            focus_issue = next((x for x in issues if x.node_id), None)

        if focus_issue is not None and focus_issue.script_id and focus_issue.node_id:
            try:
                self._workspace.set_active_script(focus_issue.script_id)
                self._workspace.focus_node(focus_issue.node_id)
                self._details.open_node(focus_issue.node_id)
            except Exception:
                log.debug("Failed to focus validation issue", exc_info=True)

        # Show a compact summary; details go to the Log panel.
        if errors:
            try:
                self._log_dock.setVisible(True)
                self._log_dock.raise_()
            except Exception:
                pass
            QMessageBox.warning(
                self,
                "Validate Project",
                f"Found {errors} error(s) and {warnings} warning(s).\n\nSee View → Panels → Log for details.",
            )
            return

        if warnings:
            QMessageBox.information(
                self,
                "Validate Project",
                f"Found {warnings} warning(s).\n\nSee View → Panels → Log for details.",
            )
            return

        QMessageBox.information(self, "Validate Project", "No issues found.")

    def _on_editor_settings(self) -> None:
        dlg = SettingsDialog(
            title="Editor Settings", editor=self._editor_settings, parent=self
        )
        dlg.applied.connect(self._apply_editor_settings)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if dlg.editor_out is not None:
            self._apply_editor_settings(dlg.editor_out)

    def _on_project_settings(self) -> None:
        # The Project settings live in the Properties dock as a tab.
        try:
            self._details.tabs.setCurrentWidget(self._project_panel)
        except Exception:
            pass

    def _apply_editor_settings(self, settings) -> None:
        self._editor_settings = settings
        save_editor_settings(self._editor_settings)
        self._workspace.set_editor_settings(self._editor_settings)
        self._preview.set_preview_enable_audio(
            bool(self._editor_settings.preview_enable_audio)
        )

    def _apply_project_settings(self, settings) -> None:
        # Preserve unknown keys (e.g. UI layout) in the project settings dict.
        existing = dict(self._workspace.project.project_settings)
        ui = existing.get("ui")
        existing.update(settings.to_dict())
        if ui is not None:
            existing["ui"] = ui
        self._workspace.project.project_settings = existing

        # Keep node payloads and cross-script references canonical when settings change
        # (vars/assets/structures edits can indirectly affect node interpretation).
        try:
            mutated = bool(canonicalize_project(self._workspace.project))
        except Exception:
            mutated = False
        # Variable schema/type changes should be reflected in node pin coloring.
        try:
            self._workspace.refresh_all_view_var_schema()
        except Exception:
            pass
        self._assets.set_project_settings(settings)
        self._project_panel.set_settings(settings)
        try:
            self._vars_panel.set_settings(settings)
        except Exception:
            pass
        # Keep the Details panel in sync with schema/var edits.
        try:
            self._details.refresh()
        except Exception:
            pass
        self._preview.refresh()
        if mutated:
            # Ensure all views reflect any canonicalization changes.
            self._workspace.graphChanged.emit()
        self._mark_dirty()

    def _on_project_panel_settings_changed(self, settings: ProjectSettings) -> None:
        self._apply_project_settings(settings)

    def _on_variable_create_requested(self, payload) -> None:
        if not isinstance(payload, dict):
            return
        scope = str(payload.get("scope", "global") or "global").strip().lower()
        key = str(payload.get("key", "") or "").strip()
        var_type = str(payload.get("type", "text") or "text").strip().lower()
        script_id = payload.get("script_id")
        script_id = (
            str(script_id).strip()
            if isinstance(script_id, str) and script_id.strip()
            else None
        )

        if (
            not key
            or any(ch.isspace() for ch in key)
            or key.startswith(".")
            or key.endswith(".")
            or ".." in key
        ):
            try:
                QMessageBox.warning(
                    self,
                    "Invalid Variable Key",
                    "Variable keys cannot be empty and must not contain spaces.",
                )
            except Exception:
                pass
            return

        if var_type not in ("int", "float", "bool", "text", "json"):
            var_type = "text"

        settings = ProjectSettings.from_dict(self._workspace.project.project_settings)
        schema = schema_from_project_settings(settings.to_dict())

        existing_type: str | None = None
        if scope == "local" and script_id:
            existing_type = (schema.locals_types_by_script.get(script_id) or {}).get(
                key
            )
        if existing_type is None:
            existing_type = schema.types.get(key)

        if existing_type is not None:
            if str(existing_type).strip().lower() != var_type:
                try:
                    QMessageBox.warning(
                        self,
                        "Variable Type Mismatch",
                        f"Variable '{key}' already exists as type '{existing_type}'.",
                    )
                except Exception:
                    pass
                return
            # Already exists with the same type; nothing to do.
            return

        if var_type == "int":
            default_value = 0
        elif var_type == "float":
            default_value = 0.0
        elif var_type == "bool":
            default_value = False
        elif var_type == "json":
            default_value = {}
        else:
            default_value = ""

        typed = {"type": var_type, "value": default_value}

        # Avoid overwriting structure-derived variables.
        try:
            st = settings.structures or {}
            for group, items in (st.items() if isinstance(st, dict) else []):
                if not isinstance(group, str) or not isinstance(items, dict):
                    continue
                for name in items.keys():
                    if f"{group}.{name}" == key:
                        QMessageBox.warning(
                            self,
                            "Variable Exists",
                            f"'{key}' is defined in Structures; add it there or choose a different key.",
                        )
                        return
        except Exception:
            pass

        if scope == "local" and script_id:
            ld = dict(settings.locals_defaults or {})
            cur = ld.get(script_id, {})
            if not isinstance(cur, dict):
                cur = {}
            if key in cur:
                return
            cur = dict(cur)
            cur[key] = typed
            ld[script_id] = cur
            settings.locals_defaults = ld
        else:
            vd = dict(settings.vars_defaults or {})
            if key in vd:
                return
            vd[key] = typed
            settings.vars_defaults = vd

        self._apply_project_settings(settings)

    def _on_asset_folders_changed(self, folders: list[str]) -> None:
        current = ProjectSettings.from_dict(self._workspace.project.project_settings)
        current.asset_folders = list(folders)
        existing = dict(self._workspace.project.project_settings)
        ui = existing.get("ui")
        existing.update(current.to_dict())
        if ui is not None:
            existing["ui"] = ui
        self._workspace.project.project_settings = existing
        self._assets.set_project_settings(current)
        self._project_panel.set_settings(current)
        try:
            self._vars_panel.set_settings(current)
        except Exception:
            pass
        self._preview.refresh()
        self._mark_dirty()

    def _mark_dirty_layout(self) -> None:
        if self._restoring_layout:
            return
        self._mark_dirty()

    def _capture_layout_into_project_settings(self) -> None:
        # Store UI state in the project settings so the project can restore its layout.
        try:
            geom = bytes(self.saveGeometry())
            state = bytes(self.saveState())
        except Exception:
            return

        ui = {
            "qt_geometry_b64": base64.b64encode(geom).decode("ascii"),
            "qt_state_b64": base64.b64encode(state).decode("ascii"),
            "workspace": self._workspace.save_layout(),
        }
        existing = dict(self._workspace.project.project_settings)
        existing["ui"] = ui
        self._workspace.project.project_settings = existing

    def _restore_layout_from_project_settings(self) -> None:
        ui = self._workspace.project.project_settings.get("ui")
        if not isinstance(ui, dict):
            return

        self._restoring_layout = True
        try:
            ws = ui.get("workspace")
            if isinstance(ws, dict):
                self._workspace.restore_layout(ws)

            geom_b64 = ui.get("qt_geometry_b64")
            state_b64 = ui.get("qt_state_b64")
            if isinstance(geom_b64, str) and geom_b64:
                self.restoreGeometry(base64.b64decode(geom_b64.encode("ascii")))
            if isinstance(state_b64, str) and state_b64:
                self.restoreState(base64.b64decode(state_b64.encode("ascii")))
        except Exception:
            # Best-effort; corrupt or mismatched UI state should not block usage.
            pass
        finally:
            self._restoring_layout = False
