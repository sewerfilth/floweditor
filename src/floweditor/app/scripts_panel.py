from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from floweditor.core.project import FlowProject


class ScriptsPanel(QWidget):
    """Left sidebar showing scripts grouped by group_path.

    No popups: new scripts/groups get default names and can be renamed inline.
    """

    # Back-compat: scriptActivated previously fired on selection; it now matches "open".
    scriptActivated = Signal(str)
    scriptSelected = Signal(str)
    scriptOpened = Signal(str)
    scriptsChanged = Signal()

    def __init__(self, project: FlowProject, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._project = project

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self.btn_new_script = QPushButton("New Script", self)
        self.btn_new_group = QPushButton("New Group", self)
        top.addWidget(self.btn_new_script)
        top.addWidget(self.btn_new_group)
        layout.addLayout(top)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setEditTriggers(
            QTreeWidget.DoubleClicked | QTreeWidget.EditKeyPressed
        )
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self.tree, 1)

        self.btn_new_script.clicked.connect(self._add_script)
        self.btn_new_group.clicked.connect(self._add_group)

        self.refresh()

    def refresh(self) -> None:
        self.tree.blockSignals(True)
        try:
            self.tree.clear()

            # Build group nodes.
            groups: dict[tuple[str, ...], QTreeWidgetItem] = {}

            def ensure_group(path: tuple[str, ...]) -> QTreeWidgetItem:
                if path in groups:
                    return groups[path]
                if not path:
                    item = QTreeWidgetItem(self.tree, ["Scripts"])
                    item.setData(0, Qt.UserRole, {"kind": "root"})
                    item.setExpanded(True)
                    groups[path] = item
                    return item

                parent = ensure_group(path[:-1])
                item = QTreeWidgetItem(parent, [path[-1]])
                item.setFlags(item.flags() | Qt.ItemIsEditable)
                item.setData(0, Qt.UserRole, {"kind": "group", "path": list(path)})
                item.setExpanded(True)
                groups[path] = item
                return item

            root = ensure_group(())

            # Insert scripts.
            for sid, script in self._project.scripts.items():
                parent = ensure_group(tuple(script.group_path))
                label = script.name
                item = QTreeWidgetItem(parent, [label])
                item.setFlags(item.flags() | Qt.ItemIsEditable)
                item.setData(0, Qt.UserRole, {"kind": "script", "id": sid})

                if sid == self._project.active_script_id:
                    self.tree.setCurrentItem(item)

            root.setExpanded(True)
        finally:
            self.tree.blockSignals(False)

    def _add_script(self) -> None:
        base_name = "Script"
        n = 1
        existing = {s.name for s in self._project.scripts.values()}
        name = f"{base_name} {n}"
        while name in existing:
            n += 1
            name = f"{base_name} {n}"

        sid = self._project.add_script(name=name)
        self._project.set_active(sid)
        self.refresh()
        self.scriptsChanged.emit()
        # Creating a script implies opening it.
        self.scriptOpened.emit(sid)
        self.scriptActivated.emit(sid)

    def _add_group(self) -> None:
        # Groups are implicit via script.group_path; scaffold by creating an empty group node.
        base = "Group"
        n = 1
        used = set()
        for s in self._project.scripts.values():
            if s.group_path:
                used.add(s.group_path[-1])
        name = f"{base} {n}"
        while name in used:
            n += 1
            name = f"{base} {n}"

        # Create a placeholder group item under root; user can rename and then drag scripts later.
        root = self.tree.topLevelItem(0)
        if root is None:
            return
        item = QTreeWidgetItem(root, [name])
        item.setFlags(item.flags() | Qt.ItemIsEditable)
        item.setData(0, Qt.UserRole, {"kind": "group", "path": [name]})
        item.setExpanded(True)
        self.tree.editItem(item, 0)

    def _on_selection_changed(self) -> None:
        items = self.tree.selectedItems()
        if len(items) != 1:
            return
        meta = items[0].data(0, Qt.UserRole)
        if isinstance(meta, dict) and meta.get("kind") == "script":
            sid = meta.get("id")
            if isinstance(sid, str):
                self.scriptSelected.emit(sid)

    def _on_item_double_clicked(self, item: QTreeWidgetItem, col: int) -> None:
        meta = item.data(0, Qt.UserRole)
        if isinstance(meta, dict) and meta.get("kind") == "script":
            sid = meta.get("id")
            if isinstance(sid, str):
                self.scriptOpened.emit(sid)
                self.scriptActivated.emit(sid)

    def _on_item_changed(self, item: QTreeWidgetItem, col: int) -> None:
        meta = item.data(0, Qt.UserRole)
        if not isinstance(meta, dict):
            return

        text = item.text(0).strip()
        if meta.get("kind") == "script":
            sid = meta.get("id")
            if isinstance(sid, str) and sid in self._project.scripts:
                self._project.scripts[sid].name = (
                    text or self._project.scripts[sid].name
                )
                self.scriptsChanged.emit()
        elif meta.get("kind") == "group":
            # Group rename is a scaffold only (no automatic reparenting yet).
            self.scriptsChanged.emit()
