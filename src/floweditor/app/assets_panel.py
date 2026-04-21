from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from floweditor.core.graph import FlowGraph
from floweditor.core.nodes import TYPE_UI_DISPLAY, TYPE_VN_SET_PROPERTY
from floweditor.core.settings import ProjectSettings


class AssetsPanel(QWidget):
    """Left sidebar: soft-referenced asset folders.

    This is intentionally lightweight:
    - Uses the project settings' asset folder list (no importing/copying).
    - Allows applying a selected file to the currently selected node(s) when
      the selection contains VN asset nodes.
    """

    nodesEdited = Signal(list)
    assetFoldersChanged = Signal(list)
    assetSelectionChanged = Signal(object)
    assetActivated = Signal(object)

    def __init__(
        self,
        graph: FlowGraph,
        *,
        project_dir: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._graph = graph
        self._project_dir = project_dir
        self._selected_node_ids: list[str] = []
        self._asset_folders: list[str] = []
        self._current_asset_ref: dict[str, str] | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)

        top = QHBoxLayout()
        self.btn_add = QPushButton("Add Folder", self)
        self.btn_remove = QPushButton("Remove", self)
        top.addWidget(self.btn_add)
        top.addWidget(self.btn_remove)
        layout.addLayout(top, 0)

        self._hint = QLabel("Double-click a file to apply it to selected nodes.", self)
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint, 0)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.itemExpanded.connect(self._populate_children)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self.tree, 1)

        self.btn_add.clicked.connect(self._on_add_folder)
        self.btn_remove.clicked.connect(self._on_remove_selected)

    def set_graph(self, graph: FlowGraph) -> None:
        self._graph = graph

    def set_project_dir(self, project_dir: Path | None) -> None:
        self._project_dir = project_dir
        self.refresh()

    def set_project_settings(self, settings: ProjectSettings) -> None:
        self._asset_folders = list(settings.asset_folders)
        self.refresh()

    def set_selection(self, node_ids: list[str]) -> None:
        self._selected_node_ids = list(node_ids)

    def refresh(self) -> None:
        self.tree.clear()
        self._current_asset_ref = None
        self.assetSelectionChanged.emit(None)

        for entry in self._asset_folders:
            root_path = self._resolve_folder(entry)
            label = entry.strip() or str(root_path)

            item = QTreeWidgetItem([label])
            item.setData(
                0, Qt.UserRole, {"kind": "root", "entry": entry, "path": str(root_path)}
            )
            item.setChildIndicatorPolicy(QTreeWidgetItem.ShowIndicator)
            self.tree.addTopLevelItem(item)

    def _on_add_folder(self) -> None:
        start_dir = str(self._project_dir) if self._project_dir is not None else ""
        picked = QFileDialog.getExistingDirectory(self, "Add Asset Folder", start_dir)
        if not picked:
            return

        p = Path(picked)
        # Store relative paths when possible to keep projects portable.
        if self._project_dir is not None:
            try:
                p = p.relative_to(self._project_dir)
            except Exception:
                pass

        entry = p.as_posix()
        if entry not in self._asset_folders:
            self._asset_folders.append(entry)
            self.refresh()
            self.assetFoldersChanged.emit(list(self._asset_folders))

    def _on_remove_selected(self) -> None:
        # Remove selected root folder entries.
        selected = self.tree.selectedItems()
        if not selected:
            return

        to_remove: set[str] = set()
        for it in selected:
            meta = it.data(0, Qt.UserRole)
            if isinstance(meta, dict) and meta.get("kind") == "root":
                entry = meta.get("entry")
                if isinstance(entry, str):
                    to_remove.add(entry)

        if not to_remove:
            return

        self._asset_folders = [e for e in self._asset_folders if e not in to_remove]
        self.refresh()
        self.assetFoldersChanged.emit(list(self._asset_folders))

    def _resolve_folder(self, entry: str) -> Path:
        p = Path(entry)
        if not p.is_absolute() and self._project_dir is not None:
            p = (self._project_dir / p).resolve()
        return p

    def _populate_children(self, item: QTreeWidgetItem) -> None:
        meta = item.data(0, Qt.UserRole)
        if not isinstance(meta, dict):
            return
        if meta.get("populated"):
            return

        base = Path(str(meta.get("path", "")))
        if not base.exists() or not base.is_dir():
            meta["populated"] = True
            item.setData(0, Qt.UserRole, meta)
            return

        try:
            entries = sorted(
                base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())
            )
        except Exception:
            entries = []

        for p in entries:
            child = QTreeWidgetItem([p.name])
            child_meta = {
                "kind": "dir" if p.is_dir() else "file",
                "path": str(p),
                "root_entry": meta.get("entry"),
            }
            child.setData(0, Qt.UserRole, child_meta)
            if p.is_dir():
                child.setChildIndicatorPolicy(QTreeWidgetItem.ShowIndicator)
            item.addChild(child)

        meta["populated"] = True
        item.setData(0, Qt.UserRole, meta)

    def _on_item_double_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        meta = item.data(0, Qt.UserRole)
        if not isinstance(meta, dict):
            return
        if meta.get("kind") != "file":
            return

        file_path = Path(str(meta.get("path", "")))
        root_entry = meta.get("root_entry")
        root_path = (
            self._resolve_folder(str(root_entry))
            if isinstance(root_entry, str)
            else None
        )

        if root_path is None:
            return

        # Store a relative path to the chosen root entry to keep projects portable.
        try:
            rel = file_path.relative_to(root_path)
            rel_str = rel.as_posix()
        except Exception:
            rel_str = file_path.as_posix()

        asset_ref = {"asset_root": str(root_entry), "path": rel_str}

        changed: list[str] = []
        for nid in self._selected_node_ids:
            node = self._graph.nodes.get(nid)
            if not node:
                continue
            if node.type_name == TYPE_VN_SET_PROPERTY:
                node.payload.update(asset_ref)
                changed.append(nid)
                continue
            if (
                node.type_name == TYPE_UI_DISPLAY
                and str(node.payload.get("kind", "") or "").strip().lower() == "image"
            ):
                node.payload.update(asset_ref)
                changed.append(nid)
                continue

        if changed:
            self.nodesEdited.emit(changed)
            return

        # No compatible selection: treat as an "activation" to spawn a node.
        self.assetActivated.emit(asset_ref)

    def current_asset_ref(self) -> dict[str, str] | None:
        """Return {'asset_root': <root_entry>, 'path': <relative_path>} if a file is selected."""
        if self._current_asset_ref is None:
            return None
        return dict(self._current_asset_ref)

    def _on_selection_changed(self) -> None:
        selected = self.tree.selectedItems()
        if not selected:
            self._current_asset_ref = None
            self.assetSelectionChanged.emit(None)
            return

        item = selected[0]
        meta = item.data(0, Qt.UserRole)
        if not isinstance(meta, dict) or meta.get("kind") != "file":
            self._current_asset_ref = None
            self.assetSelectionChanged.emit(None)
            return

        file_path = Path(str(meta.get("path", "")))
        root_entry = meta.get("root_entry")
        root_path = (
            self._resolve_folder(str(root_entry))
            if isinstance(root_entry, str)
            else None
        )
        if root_path is None:
            self._current_asset_ref = None
            self.assetSelectionChanged.emit(None)
            return

        try:
            rel = file_path.relative_to(root_path)
            rel_str = rel.as_posix()
        except Exception:
            rel_str = file_path.as_posix()

        self._current_asset_ref = {"asset_root": str(root_entry), "path": rel_str}
        self.assetSelectionChanged.emit(dict(self._current_asset_ref))
