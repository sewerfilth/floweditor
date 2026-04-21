from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

# dialog editor not used here directly; inline editor is embedded instead
from floweditor.core.graph import FlowGraph, NodeId
from floweditor.core.nodes import (
    TYPE_BOUNDARY,
    TYPE_END,
    TYPE_INVOKE,
    TYPE_START,
    TYPE_UI_CONTAINER,
    TYPE_UI_DISPLAY,
    TYPE_UI_INPUT,
    TYPE_UI_MERGE,
    TYPE_UTIL_SET_PROPERTY,
    TYPE_VN_SET_PROPERTY,
    ParamSpec,
    get_node_spec,
    resolve_upstream_start_tags,
)
from floweditor.core.project import FlowProject
from floweditor.core.vars import schema_from_project_settings


class _AssetPathEditor(QWidget):
    pickRequested = Signal()
    applyRequested = Signal()
    changed = Signal()

    def __init__(self, *, placeholder: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText(placeholder)
        self.edit.textEdited.connect(lambda _t: self.changed.emit())
        row.addWidget(self.edit, 1)

        self.btn_pick = QToolButton(self)
        self.btn_pick.setText("Pick")
        self.btn_pick.setToolTip("Eyedropper: click a file in the Assets panel")
        self.btn_pick.clicked.connect(self.pickRequested.emit)
        row.addWidget(self.btn_pick, 0)

        self.btn_apply = QToolButton(self)
        self.btn_apply.setText("★")
        self.btn_apply.setToolTip("Star: apply the currently selected asset")
        self.btn_apply.clicked.connect(self.applyRequested.emit)
        row.addWidget(self.btn_apply, 0)

    def text(self) -> str:
        return self.edit.text()

    def setText(self, text: str) -> None:  # noqa: N802
        self.edit.setText(text)


class _PrecompReturnEndsEditor(QWidget):
    changed = Signal()

    def __init__(self, project: FlowProject, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._project = project
        self._available: list[tuple[str, str]] = []
        self._available_by_id: dict[str, str] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)

        self.combo = QComboBox(self)
        self.combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_add = QPushButton("Add", self)
        self.btn_add.clicked.connect(self._on_add)
        top.addWidget(self.combo, 1)
        top.addWidget(self.btn_add, 0)
        root.addLayout(top)

        self.list = QListWidget(self)
        self.list.setSelectionMode(QListWidget.SingleSelection)
        self.list.setDragDropMode(QListWidget.InternalMove)
        # Emit changed when items are reordered.
        self.list.model().rowsMoved.connect(lambda *_a: self.changed.emit())
        root.addWidget(self.list, 1)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        self.btn_remove = QPushButton("Remove", self)
        self.btn_remove.clicked.connect(self._on_remove)
        bottom.addStretch(1)
        bottom.addWidget(self.btn_remove, 0)
        root.addLayout(bottom)

        self._set_enabled(False)
        self._set_available([])

    def _set_enabled(self, enabled: bool) -> None:
        self.combo.setEnabled(enabled)
        self.btn_add.setEnabled(enabled)
        self.list.setEnabled(enabled)
        self.btn_remove.setEnabled(enabled)

    def _set_available(self, items: list[tuple[str, str]]) -> None:
        self._available = list(items)
        self._available_by_id = {i: label for i, label in items}
        self.combo.blockSignals(True)
        try:
            self.combo.clear()
            if not items:
                self.combo.addItem("(no return Ends found)", "")
            else:
                self.combo.addItem("(pick an End to add)", "")
                for end_id, label in items:
                    self.combo.addItem(label, end_id)
        finally:
            self.combo.blockSignals(False)

    def set_target(self, script_id: str, entry_tag: str) -> None:
        script_id = str(script_id or "").strip()
        entry_tag = str(entry_tag or "").strip()

        if not script_id or script_id not in self._project.scripts:
            self._set_enabled(False)
            self._set_available([])
            return

        graph = self._project.scripts[script_id].graph
        candidates: list[tuple[str, str]] = []
        for nid, node in graph.nodes.items():
            if node.type_name == TYPE_END:
                is_end = True
            elif node.type_name == TYPE_BOUNDARY:
                is_end = (
                    str(node.payload.get("mode", "") or "").strip().lower() == "end"
                )
            else:
                is_end = False
            if not is_end:
                continue
            tags = resolve_upstream_start_tags(graph, NodeId(node.id.value))
            if entry_tag and entry_tag not in tags:
                continue
            name = (node.name or "").strip() or "End"
            short = node.id.value[:8]
            disp = f"{name} ({short})"
            candidates.append((node.id.value, disp))

        # Stable-ish ordering: by display label.
        candidates.sort(key=lambda x: x[1].lower())
        self._set_enabled(True)
        self._set_available(candidates)

    def set_value(self, end_ids: list[str]) -> None:
        self.list.blockSignals(True)
        try:
            self.list.clear()
            for raw in end_ids:
                end_id = str(raw or "").strip()
                if not end_id:
                    continue
                label = (
                    self._available_by_id.get(end_id) or f"(unknown End) ({end_id[:8]})"
                )
                it = QListWidgetItem(label)
                it.setData(Qt.UserRole, end_id)
                self.list.addItem(it)
        finally:
            self.list.blockSignals(False)

    def value(self) -> list[str]:
        out: list[str] = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            end_id = it.data(Qt.UserRole)
            if isinstance(end_id, str) and end_id.strip():
                out.append(end_id.strip())
        return out

    def _on_add(self) -> None:
        end_id = str(self.combo.currentData() or "").strip()
        if not end_id:
            return
        existing = {
            str(self.list.item(i).data(Qt.UserRole) or "")
            for i in range(self.list.count())
        }
        if end_id in existing:
            return
        label = self._available_by_id.get(end_id) or f"(unknown End) ({end_id[:8]})"
        it = QListWidgetItem(label)
        it.setData(Qt.UserRole, end_id)
        self.list.addItem(it)
        self.changed.emit()

    def _on_remove(self) -> None:
        row = self.list.currentRow()
        if row < 0:
            return
        self.list.takeItem(row)
        self.changed.emit()


class _JsonListEditor(QWidget):
    """Structured editor for list-ish JSON params.

    Uses a table instead of a raw JSON blob.
    """

    changed = Signal()

    def __init__(
        self,
        *,
        dict_items: bool,
        default_columns: list[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._dict_items = bool(dict_items)
        self._default_columns = list(default_columns or [])
        self._updating = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)

        self.btn_add = QPushButton("Add", self)
        self.btn_add.clicked.connect(self._on_add)
        top.addWidget(self.btn_add, 0)

        self.btn_remove = QPushButton("Remove", self)
        self.btn_remove.clicked.connect(self._on_remove)
        top.addWidget(self.btn_remove, 0)

        top.addStretch(1)

        self._field_edit: QLineEdit | None = None
        if self._dict_items:
            self._field_edit = QLineEdit(self)
            self._field_edit.setPlaceholderText("New field (e.g. text, if, effects)")
            top.addWidget(self._field_edit, 0)

            self.btn_add_field = QPushButton("Add Field", self)
            self.btn_add_field.clicked.connect(self._on_add_field)
            top.addWidget(self.btn_add_field, 0)

        root.addLayout(top)

        self.table = QTableWidget(self)
        self.table.setColumnCount(0)
        self.table.setRowCount(0)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(True)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setAlternatingRowColors(True)
        self.table.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.table, 1)

        if self._dict_items:
            if self._default_columns:
                self._set_columns(self._default_columns)
        else:
            self._set_columns(["value"])

    def _on_item_changed(self, _it: QTableWidgetItem) -> None:
        if self._updating:
            return
        self.changed.emit()

    def _set_columns(self, cols: list[str]) -> None:
        cols = [str(c).strip() for c in cols if str(c).strip()]
        if not cols:
            cols = [] if self._dict_items else ["value"]

        self._updating = True
        try:
            self.table.setColumnCount(len(cols))
            self.table.setHorizontalHeaderLabels(cols)
        finally:
            self._updating = False

    def _ensure_columns_for_dicts(self, items: list[dict[str, object]]) -> None:
        cols: set[str] = set()
        for d in items:
            for k in d.keys():
                if isinstance(k, str) and k.strip():
                    cols.add(k.strip())
        ordered = sorted(cols, key=lambda x: x.lower())
        if not ordered:
            ordered = list(self._default_columns)
        self._set_columns(ordered)

    def set_value(self, value: object) -> None:
        if not isinstance(value, list):
            value = []

        self._updating = True
        try:
            if self._dict_items:
                dict_items: list[dict[str, object]] = [
                    it for it in value if isinstance(it, dict)
                ]
                self._ensure_columns_for_dicts(dict_items)
                cols = [
                    self.table.horizontalHeaderItem(i).text()
                    for i in range(self.table.columnCount())
                ]
                self.table.setRowCount(len(dict_items))
                for r, d in enumerate(dict_items):
                    for c, key in enumerate(cols):
                        raw = d.get(key)
                        txt = "" if raw is None else self._to_cell_text(raw)
                        self.table.setItem(r, c, QTableWidgetItem(txt))
            else:
                self._set_columns(["value"])
                self.table.setRowCount(len(value))
                for r, it in enumerate(value):
                    txt = "" if it is None else self._to_cell_text(it)
                    self.table.setItem(r, 0, QTableWidgetItem(txt))
        finally:
            self._updating = False

    def value(self) -> list[object]:
        out: list[object] = []
        if self._dict_items:
            cols = [
                self.table.horizontalHeaderItem(i).text()
                for i in range(self.table.columnCount())
            ]
            for r in range(self.table.rowCount()):
                d: dict[str, object] = {}
                for c, key in enumerate(cols):
                    it = self.table.item(r, c)
                    txt = (it.text() if it else "").strip()
                    if not txt:
                        continue
                    d[key] = self._parse_cell_value(txt)
                if d:
                    out.append(d)
        else:
            for r in range(self.table.rowCount()):
                it = self.table.item(r, 0)
                txt = (it.text() if it else "").strip()
                if not txt:
                    continue
                out.append(self._parse_cell_value(txt))
        return out

    def _to_cell_text(self, v: object) -> str:
        if isinstance(v, (dict, list)):
            import json

            try:
                return json.dumps(v, ensure_ascii=False)
            except Exception:
                return str(v)
        return str(v)

    def _parse_cell_value(self, txt: str) -> object:
        import json

        s = txt.strip()
        if not s:
            return ""
        try:
            return json.loads(s)
        except Exception:
            return txt

    def _on_add(self) -> None:
        self.table.insertRow(self.table.rowCount())
        self.changed.emit()

    def _on_remove(self) -> None:
        r = self.table.currentRow()
        if r < 0:
            return
        self.table.removeRow(r)
        self.changed.emit()

    def _on_add_field(self) -> None:
        if not self._dict_items or self._field_edit is None:
            return
        name = self._field_edit.text().strip()
        if not name:
            return
        existing = {
            self.table.horizontalHeaderItem(i).text()
            for i in range(self.table.columnCount())
        }
        if name in existing:
            return
        col = self.table.columnCount()
        self.table.insertColumn(col)
        self.table.setHorizontalHeaderItem(col, QTableWidgetItem(name))
        self._field_edit.setText("")
        self.changed.emit()


class _JsonDictEditor(QWidget):
    """Structured editor for dict-ish payloads.

    Avoids a raw JSON blob while preserving the ability to edit unknown node types.
    """

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._updating = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)

        self.btn_add = QPushButton("Add", self)
        self.btn_add.clicked.connect(self._on_add)
        top.addWidget(self.btn_add, 0)

        self.btn_remove = QPushButton("Remove", self)
        self.btn_remove.clicked.connect(self._on_remove)
        top.addWidget(self.btn_remove, 0)

        top.addStretch(1)
        root.addLayout(top)

        self.table = QTableWidget(self)
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels(["key", "value"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(True)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setAlternatingRowColors(True)
        self.table.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.table, 1)

    def _on_item_changed(self, _it: QTableWidgetItem) -> None:
        if self._updating:
            return
        self.changed.emit()

    def set_value(self, value: object) -> None:
        if not isinstance(value, dict):
            value = {}

        self._updating = True
        try:
            items = [(str(k), value[k]) for k in value.keys()]
            items.sort(key=lambda kv: kv[0].lower())
            self.table.setRowCount(len(items))
            for r, (k, v) in enumerate(items):
                self.table.setItem(r, 0, QTableWidgetItem(k))
                self.table.setItem(r, 1, QTableWidgetItem(self._to_cell_text(v)))
        finally:
            self._updating = False

    def value(self) -> dict[str, object]:
        out: dict[str, object] = {}
        for r in range(self.table.rowCount()):
            k_it = self.table.item(r, 0)
            v_it = self.table.item(r, 1)
            key = (k_it.text() if k_it else "").strip()
            if not key:
                continue
            txt = (v_it.text() if v_it else "").strip()
            out[key] = self._parse_cell_value(txt)
        return out

    def _to_cell_text(self, v: object) -> str:
        if isinstance(v, (dict, list)):
            import json

            try:
                return json.dumps(v, ensure_ascii=False)
            except Exception:
                return str(v)
        return "" if v is None else str(v)

    def _parse_cell_value(self, txt: str) -> object:
        import json

        s = txt.strip()
        if not s:
            return ""
        try:
            return json.loads(s)
        except Exception:
            return txt

    def _on_add(self) -> None:
        self.table.insertRow(self.table.rowCount())
        self.changed.emit()

    def _on_remove(self) -> None:
        r = self.table.currentRow()
        if r < 0:
            return
        self.table.removeRow(r)
        self.changed.emit()


class _CollapsibleHelp(QWidget):
    def __init__(self, title: str, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        header = QWidget(self)
        h = QHBoxLayout(header)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)

        self._btn = QToolButton(header)
        self._btn.setCheckable(True)
        self._btn.setChecked(False)
        self._btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._btn.setArrowType(Qt.ArrowType.RightArrow)
        self._btn.setText(title)
        self._btn.clicked.connect(self._on_toggled)
        h.addWidget(self._btn, 0)

        h.addStretch(1)
        root.addWidget(header, 0)

        self._lbl = QLabel(text, self)
        self._lbl.setWordWrap(True)
        self._lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._lbl.setVisible(False)
        root.addWidget(self._lbl, 0)

    def _on_toggled(self) -> None:
        expanded = bool(self._btn.isChecked())
        self._btn.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self._lbl.setVisible(expanded)


def _is_var_key_param(p: ParamSpec) -> bool:
    # Keep this conservative: only treat explicitly labeled fields as var keys.
    return str(getattr(p, "label", "") or "").strip() == "Var Key"


class _ParamField(QWidget):
    def __init__(
        self, editor: QWidget, help_text: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.editor = editor

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        top = QWidget(self)
        row = QHBoxLayout(top)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(editor, 1)

        self._help_btn = QToolButton(top)
        self._help_btn.setText("?")
        self._help_btn.setCheckable(True)
        self._help_btn.setChecked(False)
        self._help_btn.setToolTip("Show help")
        self._help_btn.setVisible(bool((help_text or "").strip()))
        self._help_btn.clicked.connect(self._on_help_toggled)
        row.addWidget(self._help_btn, 0)
        root.addWidget(top, 0)

        self._help_lbl = QLabel(help_text, self)
        self._help_lbl.setWordWrap(True)
        self._help_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._help_lbl.setVisible(False)
        root.addWidget(self._help_lbl, 0)

    def _on_help_toggled(self) -> None:
        self._help_lbl.setVisible(bool(self._help_btn.isChecked()))


class _StringListEditor(QWidget):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self.list = QListWidget(self)
        root.addWidget(self.list, 1)

        bar = QWidget(self)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self.edit = QLineEdit(bar)
        self.edit.setPlaceholderText("Add item")
        self.edit.returnPressed.connect(self._on_add)
        row.addWidget(self.edit, 1)

        btn_add = QPushButton("Add", bar)
        btn_add.clicked.connect(self._on_add)
        row.addWidget(btn_add, 0)

        btn_del = QPushButton("Remove", bar)
        btn_del.clicked.connect(self._on_remove)
        row.addWidget(btn_del, 0)

        root.addWidget(bar, 0)
        self.list.itemChanged.connect(lambda _it: self.changed.emit())

    def _on_add(self) -> None:
        s = self.edit.text().strip()
        if not s:
            return
        it = QListWidgetItem(s)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        self.list.addItem(it)
        self.edit.setText("")
        self.changed.emit()

    def _on_remove(self) -> None:
        row = self.list.currentRow()
        if row < 0:
            return
        self.list.takeItem(row)
        self.changed.emit()

    def set_value(self, items: list[object]) -> None:
        self.list.blockSignals(True)
        try:
            self.list.clear()
            for x in items:
                s = str(x).strip()
                if not s:
                    continue
                it = QListWidgetItem(s)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
                self.list.addItem(it)
        finally:
            self.list.blockSignals(False)

    def value(self) -> list[str]:
        out: list[str] = []
        for i in range(self.list.count()):
            s = str(self.list.item(i).text() or "").strip()
            if s:
                out.append(s)
        return out


class _EffectsEditor(QWidget):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._loading = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self.table = QTableWidget(self)
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Kind", "Key", "Value"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(True)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setAlternatingRowColors(True)
        self.table.cellChanged.connect(
            lambda _r, _c: (None if self._loading else self.changed.emit())
        )
        root.addWidget(self.table, 1)

        bar = QWidget(self)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        btn_add = QPushButton("Add", bar)
        btn_add.clicked.connect(self._add_row)
        row.addWidget(btn_add, 0)

        btn_del = QPushButton("Remove", bar)
        btn_del.clicked.connect(self._remove_row)
        row.addWidget(btn_del, 0)

        row.addStretch(1)
        root.addWidget(bar, 0)

    def _add_row(self) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)

        kind = QComboBox(self.table)
        kind.addItem("add", "add")
        kind.addItem("set", "set")
        kind.currentIndexChanged.connect(
            lambda _i: (None if self._loading else self.changed.emit())
        )
        self.table.setCellWidget(r, 0, kind)

        self.table.setItem(r, 1, QTableWidgetItem(""))
        self.table.setItem(r, 2, QTableWidgetItem(""))
        self.changed.emit()

    def _remove_row(self) -> None:
        r = self.table.currentRow()
        if r < 0:
            return
        self.table.removeRow(r)
        self.changed.emit()

    def set_value(self, effects: list[object]) -> None:
        self._loading = True
        try:
            self.table.setRowCount(0)
            for it in effects:
                if not isinstance(it, dict):
                    continue
                kind_s = ""
                key_s = ""
                val: object = ""

                if "add" in it and isinstance(it.get("add"), dict) and it["add"]:
                    kind_s = "add"
                    k2 = next(iter(it["add"].keys()))
                    key_s = str(k2)
                    val = it["add"].get(k2)
                elif "set" in it and isinstance(it.get("set"), dict) and it["set"]:
                    kind_s = "set"
                    k2 = next(iter(it["set"].keys()))
                    key_s = str(k2)
                    val = it["set"].get(k2)
                else:
                    continue

                r = self.table.rowCount()
                self.table.insertRow(r)
                kind = QComboBox(self.table)
                kind.addItem("add", "add")
                kind.addItem("set", "set")
                kind.setCurrentIndex(0 if kind_s == "add" else 1)
                kind.currentIndexChanged.connect(
                    lambda _i: (None if self._loading else self.changed.emit())
                )
                self.table.setCellWidget(r, 0, kind)
                self.table.setItem(r, 1, QTableWidgetItem(key_s))
                self.table.setItem(
                    r, 2, QTableWidgetItem("" if val is None else str(val))
                )
        finally:
            self._loading = False

    def value(self) -> list[dict[str, object]]:
        out: list[dict[str, object]] = []
        for r in range(self.table.rowCount()):
            kind_w = self.table.cellWidget(r, 0)
            kind = str(kind_w.currentData() if isinstance(kind_w, QComboBox) else "")
            key_it = self.table.item(r, 1)
            val_it = self.table.item(r, 2)
            key = str(key_it.text() if key_it is not None else "").strip()
            raw_val = str(val_it.text() if val_it is not None else "")
            if not key:
                continue

            if kind == "add":
                try:
                    v = float(raw_val)
                except Exception:
                    continue
                out.append({"add": {key: v}})
            else:
                s = raw_val.strip().lower()
                if s in ("true", "false"):
                    v2: object = s == "true"
                else:
                    try:
                        v2 = float(raw_val)
                        if abs(v2 - round(v2)) < 1e-9:
                            v2 = int(round(v2))
                    except Exception:
                        v2 = raw_val
                out.append({"set": {key: v2}})
        return out


class _ChoicesEditor(QWidget):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._loading = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self.table = QTableWidget(self)
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels(["Text", "If"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(True)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setAlternatingRowColors(True)
        self.table.cellChanged.connect(
            lambda _r, _c: (None if self._loading else self.changed.emit())
        )
        root.addWidget(self.table, 1)

        bar = QWidget(self)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        btn_add = QPushButton("Add", bar)
        btn_add.clicked.connect(self._add_row)
        row.addWidget(btn_add, 0)
        btn_del = QPushButton("Remove", bar)
        btn_del.clicked.connect(self._remove_row)
        row.addWidget(btn_del, 0)
        row.addStretch(1)
        root.addWidget(bar, 0)

    def _add_row(self) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(""))
        self.table.setItem(r, 1, QTableWidgetItem(""))
        self.changed.emit()

    def _remove_row(self) -> None:
        r = self.table.currentRow()
        if r < 0:
            return
        self.table.removeRow(r)
        self.changed.emit()

    def set_value(self, choices: list[object]) -> None:
        self._loading = True
        try:
            self.table.setRowCount(0)
            for it in choices:
                if not isinstance(it, dict):
                    continue
                text = str(it.get("text", "") or "")
                cond = str(it.get("if", "") or "")
                if not text.strip():
                    continue
                r = self.table.rowCount()
                self.table.insertRow(r)
                self.table.setItem(r, 0, QTableWidgetItem(text))
                self.table.setItem(r, 1, QTableWidgetItem(cond))
        finally:
            self._loading = False

    def value(self) -> list[dict[str, object]]:
        out: list[dict[str, object]] = []
        for r in range(self.table.rowCount()):
            t_it = self.table.item(r, 0)
            c_it = self.table.item(r, 1)
            text = str(t_it.text() if t_it is not None else "").strip()
            cond = str(c_it.text() if c_it is not None else "").strip()
            if not text:
                continue
            d: dict[str, object] = {"text": text}
            if cond:
                d["if"] = cond
            out.append(d)
        return out


class DetailsPanel(QWidget):
    """Right sidebar panel: selection stack + editable properties.

    No popups: node configuration is done here.
    """

    requestFocusNode = Signal(str)
    nodesEdited = Signal(list)
    graphChangedRequested = Signal()
    requestApplySelectedAsset = Signal(str)
    requestPickAsset = Signal(str)
    openDialogEditorRequested = Signal(str)
    dialogEditorApplied = Signal(str, dict)

    def __init__(
        self,
        graph: FlowGraph,
        project: FlowProject | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._graph = graph
        self._project = project
        self._opened: list[str] = []
        self._updating_ui = False
        self._max_opened = 20
        self._project_tab_index: int | None = None
        self._project_widget: QWidget | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)

        self.tabs = QTabWidget(self)
        self.tabs.setDocumentMode(True)
        layout.addWidget(self.tabs, 3)

        # Params tab
        self.params_wrap = QWidget(None)
        self.params_scroll = QScrollArea(self)
        self.params_scroll.setWidgetResizable(True)
        self.params_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.params_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.params_scroll.setWidget(self.params_wrap)

        params_root = QVBoxLayout(self.params_wrap)
        params_root.setContentsMargins(8, 8, 8, 8)
        params_root.setSpacing(10)
        self._params_rows = params_root

        self.tabs.addTab(self.params_scroll, "Params")

        # Node tab
        self.nodes_wrap = QWidget(None)
        self.nodes_scroll = QScrollArea(self)
        self.nodes_scroll.setWidgetResizable(True)
        self.nodes_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.nodes_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.nodes_scroll.setWidget(self.nodes_wrap)

        nodes_root = QVBoxLayout(self.nodes_wrap)
        nodes_root.setContentsMargins(8, 8, 8, 8)
        nodes_root.setSpacing(10)
        self._nodes_rows = nodes_root

        self.tabs.addTab(self.nodes_scroll, "Node")

        # Safe to hook now that layouts exist.
        self.tabs.currentChanged.connect(lambda _i: self.refresh())

    def open_node(self, node_id: str) -> None:
        node_id = str(node_id or "").strip()
        if not node_id:
            return

        # LRU behavior: move to end when opened.
        if node_id in self._opened:
            self._opened.remove(node_id)
        self._opened.append(node_id)

        # Enforce stack size limit.
        if len(self._opened) > self._max_opened:
            self._opened = self._opened[-self._max_opened:]

        self.refresh()
        self.tabs.setCurrentIndex(0)

    def close_node(self, node_id: str) -> None:
        if node_id in self._opened:
            self._opened.remove(node_id)
        self.refresh()

    def close_all(self) -> None:
        self._opened = []
        self.refresh()

    def set_graph(self, graph: FlowGraph) -> None:
        self._graph = graph
        # Prune opened list.
        self._opened = [nid for nid in self._opened if nid in self._graph.nodes]
        self.refresh()

    def set_active_node(self, node_id: str) -> None:
        # Back-compat for callers: treat as opening.
        self.open_node(node_id)

    def refresh(self) -> None:
        self._updating_ui = True
        try:
            self._rebuild_params_rows()
            self._rebuild_node_rows()
        finally:
            self._updating_ui = False

    def set_project_widget(self, widget: QWidget, *, title: str = "Project") -> None:
        """Place project settings into the same tab bar as Params/Node."""
        self._project_widget = widget
        if self._project_tab_index is not None:
            try:
                self.tabs.removeTab(self._project_tab_index)
            except Exception:
                pass
            self._project_tab_index = None
        self._project_tab_index = self.tabs.addTab(widget, title)

    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count():
            it = layout.takeAt(0)
            w = it.widget() if it is not None else None
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _iter_open_nodes_for_display(self) -> list[str]:
        # Most recently opened at top.
        out: list[str] = []
        for nid in reversed(self._opened):
            if nid in self._graph.nodes and nid not in out:
                out.append(nid)
        return out

    def _make_row_header(self, node_id: str) -> tuple[QWidget, QLabel]:
        node = self._graph.nodes.get(node_id)
        title = node.name.strip() if node is not None else ""
        if not title:
            title = node.type_name if node is not None else node_id

        header = QWidget(self)
        row = QHBoxLayout(header)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        lbl = QLabel(title, header)
        lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row.addWidget(lbl, 1)

        btn_close = QToolButton(header)
        btn_close.setText("x")
        btn_close.setToolTip("Close")
        btn_close.clicked.connect(lambda _c=False, nid=node_id: self.close_node(nid))
        row.addWidget(btn_close, 0)

        return header, lbl

    def _rebuild_params_rows(self) -> None:
        self._clear_layout(self._params_rows)

        for nid in self._iter_open_nodes_for_display():
            row = self._build_params_row(nid)
            self._params_rows.addWidget(row, 0)

            sep = QFrame(self)
            sep.setFrameShape(QFrame.Shape.HLine)
            sep.setFrameShadow(QFrame.Shadow.Sunken)
            self._params_rows.addWidget(sep, 0)

        self._params_rows.addStretch(1)

    def _rebuild_node_rows(self) -> None:
        self._clear_layout(self._nodes_rows)

        for nid in self._iter_open_nodes_for_display():
            row = self._build_node_row(nid)
            self._nodes_rows.addWidget(row, 0)

            sep = QFrame(self)
            sep.setFrameShape(QFrame.Shape.HLine)
            sep.setFrameShadow(QFrame.Shadow.Sunken)
            self._nodes_rows.addWidget(sep, 0)

        self._nodes_rows.addStretch(1)

    def _build_params_row(self, node_id: str) -> QWidget:
        node = self._graph.nodes.get(node_id)
        wrap = QWidget(self)
        root = QVBoxLayout(wrap)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        header, header_lbl = self._make_row_header(node_id)
        root.addWidget(header, 0)

        if node is None:
            note = QLabel("(missing node)", wrap)
            note.setWordWrap(True)
            root.addWidget(note, 0)
            return wrap

        spec = get_node_spec(node.type_name)
        if spec is not None and spec.description:
            root.addWidget(_CollapsibleHelp("Help", spec.description, wrap), 0)

        form_wrap = QWidget(wrap)
        form = QFormLayout(form_wrap)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(8)
        root.addWidget(form_wrap, 0)

        widgets: dict[str, object] = {}

        if spec is None:
            note = QLabel("(no structured editor for this node type)", wrap)
            note.setWordWrap(True)
            form.addRow(note)

            unk = _JsonDictEditor(wrap)
            unk.changed.connect(
                lambda nid=node_id, ed=unk: self._on_unknown_payload_changed_for_node(
                    nid, ed
                )
            )
            lbl = QLabel("Payload", wrap)
            lbl.setWordWrap(True)
            form.addRow(lbl, unk)
            try:
                unk.set_value(node.payload)
            except Exception:
                pass
            return wrap

        if not spec.params:
            note = QLabel("(no parameters)", wrap)
            note.setWordWrap(True)
            form.addRow(note)
            return wrap

        params_to_show = list(spec.params)

        # Dynamic property nodes: filter params based on selected property.
        if node.type_name in (TYPE_UTIL_SET_PROPERTY, TYPE_VN_SET_PROPERTY):
            prop = str(node.payload.get("property", "") or "").strip().lower()

            if node.type_name == TYPE_UTIL_SET_PROPERTY:
                allowed: set[str] = {"property", "effects"}
                if prop == "ui_scale":
                    allowed |= {"scale"}
                elif prop == "audio":
                    allowed |= {"mute", "master", "music"}
                else:
                    # default: window
                    allowed |= {"width", "height"}
            else:
                # VN
                allowed = {"property", "asset_root", "path", "effects"}
                if prop == "sound":
                    allowed |= {"loop", "volume"}
                else:
                    # default: background
                    allowed |= {"transition", "transition_ticks"}

            params_to_show = [
                p for p in params_to_show if str(getattr(p, "key", "") or "") in allowed
            ]

        node_type = str(getattr(spec, "type_name", "") or "")
        for p in params_to_show:
            editor = self._make_param_widget_for_node(
                node_id, p, node_type=node_type, widgets=widgets
            )
            help_text = str(getattr(p, "help", "") or "")
            w = _ParamField(editor, help_text, wrap) if help_text.strip() else editor
            widgets[p.key] = w
            lbl = QLabel(p.label, wrap)
            lbl.setWordWrap(True)
            form.addRow(lbl, w)

        self._load_params_into_widgets(node, spec, widgets)

        # Add external editor access for VN Dialog nodes.
        try:
            if node.type_name == "vn.dialog":
                btn = QPushButton("Open Dialog Editor", wrap)

                def _open_inline(n=node, b=btn, f=form):
                    try:
                        # Disable the button and insert the inline editor below it.
                        b.setEnabled(False)
                        from floweditor.app.inline_dialog_editor import (
                            InlineDialogEditor,
                        )

                        editor = InlineDialogEditor(
                            payload=dict(n.payload or {}), parent=self
                        )
                        f.addRow("Inline Editor", editor)

                        def _applied(payload: dict) -> None:
                            try:
                                # Update node payload in-memory and emit signals for external handlers.
                                try:
                                    n.payload.update(dict(payload or {}))
                                except Exception:
                                    n.payload = dict(payload or {})
                                self.nodesEdited.emit([n.id.value])
                                try:
                                    self.graphChangedRequested.emit()
                                except Exception:
                                    pass
                                # Also emit a higher-level signal so MainWindow can push an undo command.
                                try:
                                    self.dialogEditorApplied.emit(
                                        n.id.value, dict(payload or {})
                                    )
                                except Exception:
                                    pass
                            finally:
                                # re-enable button and remove editor widget
                                try:
                                    editor.setParent(None)
                                    editor.deleteLater()
                                except Exception:
                                    pass
                                try:
                                    b.setEnabled(True)
                                except Exception:
                                    pass

                        def _canceled() -> None:
                            try:
                                editor.setParent(None)
                                editor.deleteLater()
                            except Exception:
                                pass
                            try:
                                b.setEnabled(True)
                            except Exception:
                                pass

                        editor.applied.connect(_applied)
                        editor.canceled.connect(_canceled)
                    except Exception:
                        pass

                btn.clicked.connect(_open_inline)
                form.addRow("Editor", btn)
        except Exception:
            pass

        try:
            header_lbl.setText(node.name.strip() or node.type_name)
        except Exception:
            pass

        return wrap

    def _build_node_row(self, node_id: str) -> QWidget:
        node = self._graph.nodes.get(node_id)
        wrap = QWidget(self)
        root = QVBoxLayout(wrap)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        header, header_lbl = self._make_row_header(node_id)
        root.addWidget(header, 0)

        if node is None:
            note = QLabel("(missing node)", wrap)
            note.setWordWrap(True)
            root.addWidget(note, 0)
            return wrap

        form_wrap = QWidget(wrap)
        form = QFormLayout(form_wrap)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(8)
        root.addWidget(form_wrap, 0)

        name_edit = QLineEdit(wrap)
        name_edit.setPlaceholderText("Node name")
        name_edit.setText(node.name)
        name_edit.textEdited.connect(
            lambda txt, nid=node_id, hl=header_lbl: self._on_name_edited_for_node(
                nid, txt, hl
            )
        )
        form.addRow("Name", name_edit)

        spec = get_node_spec(node.type_name)
        disp = spec.display_name if spec is not None else node.type_name
        type_lbl = QLabel(f"Type: {disp}\nId: {node.id.value}", wrap)
        type_lbl.setWordWrap(True)
        form.addRow("Type", type_lbl)

        tags_lbl = QLabel("", wrap)
        tags_lbl.setWordWrap(True)
        tags_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        if node.type_name == TYPE_END or (
            node.type_name == TYPE_BOUNDARY
            and str(node.payload.get("mode", "") or "").strip().lower() == "end"
        ):
            tags = resolve_upstream_start_tags(self._graph, NodeId(node.id.value))
            tags_lbl.setText(", ".join(sorted(tags)))
        form.addRow("End Tags", tags_lbl)

        return wrap

    def _on_name_edited_for_node(
        self, node_id: str, text: str, header_label: QLabel
    ) -> None:
        if self._updating_ui:
            return
        node = self._graph.nodes.get(node_id)
        if node is None:
            return
        node.name = str(text)
        try:
            header_label.setText(node.name.strip() or node.type_name)
        except Exception:
            pass
        self.nodesEdited.emit([node.id.value])

    def _make_param_widget_for_node(
        self,
        node_id: str,
        p: ParamSpec,
        *,
        node_type: str,
        widgets: dict[str, object],
    ):
        if p.kind == "precomp_returns" and self._project is not None:
            w = _PrecompReturnEndsEditor(self._project, self)
            w.changed.connect(
                lambda nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if p.key == "entry_tag" and self._project is not None:
            w = QComboBox(self)
            w.setProperty("param_key", "entry_tag")
            w.addItem("(any)", "")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if p.kind == "json":
            default = p.default
            if isinstance(default, dict):
                w = _JsonDictEditor(self)
                w.changed.connect(
                    lambda nid=node_id, key=p.key: self._on_param_changed_for_node(
                        nid, key, widgets
                    )
                )
                return w

            dict_items = False
            if isinstance(default, list) and default:
                dict_items = any(isinstance(it, dict) for it in default)
            else:
                dict_items = "{" in (p.placeholder or "")

            cols: list[str] = []
            ph = p.placeholder or ""
            if dict_items:
                if '"text"' in ph:
                    cols = ["text", "if", "effects"]
                elif '"set"' in ph:
                    cols = ["set"]
                elif '"add"' in ph:
                    cols = ["add"]
                else:
                    cols = ["key", "value"]

            w = _JsonListEditor(
                dict_items=dict_items, default_columns=cols, parent=self
            )
            w.changed.connect(
                lambda nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if p.kind == "effects":
            w = _EffectsEditor(self)
            w.changed.connect(
                lambda nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if p.kind == "choices":
            w = _ChoicesEditor(self)
            w.changed.connect(
                lambda nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if p.kind == "str_list":
            w = _StringListEditor(self)
            w.changed.connect(
                lambda nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if p.kind == "text":
            w = QTextEdit(self)
            w.setPlaceholderText(p.placeholder)
            w.textChanged.connect(
                lambda nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            w.setMinimumHeight(80)
            return w

        if p.kind == "bool":
            w = QCheckBox(self)
            w.stateChanged.connect(
                lambda _v, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if p.kind == "script" and self._project is not None:
            w = QComboBox(self)
            w.addItem("(none)", "")
            for sid, s in self._project.scripts.items():
                w.addItem(s.name, sid)
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if _is_var_key_param(p):
            w = QComboBox(self)
            w.setEditable(True)
            w.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            w.setProperty("param_kind", "var_key")
            w.setToolTip(
                "Type a variable key, or pick an existing one from Globals/Locals defaults."
            )
            self._populate_var_key_suggestions(w)
            w.currentTextChanged.connect(
                lambda _t, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        # Enum-like fields: use comboboxes instead of free text.
        if node_type == TYPE_BOUNDARY and p.key == "mode":
            w = QComboBox(self)
            w.addItem("Start", "start")
            w.addItem("End", "end")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if node_type == TYPE_INVOKE and p.key == "mode":
            w = QComboBox(self)
            w.addItem("Call", "call")
            w.addItem("Jump", "jump")
            w.addItem("Precomp", "precomp")
            w.addItem("Open Precomp", "open_precomp")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if node_type == TYPE_UI_MERGE and p.key == "mode":
            w = QComboBox(self)
            w.addItem("Schema", "schema")
            w.addItem("Upstream", "upstream")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if node_type == TYPE_UI_DISPLAY and p.key == "kind":
            w = QComboBox(self)
            w.addItem("Label", "label")
            w.addItem("Image", "image")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if node_type == TYPE_UI_DISPLAY and p.key == "fit":
            w = QComboBox(self)
            w.addItem("Contain", "contain")
            w.addItem("Cover", "cover")
            w.addItem("Stretch", "stretch")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if node_type == TYPE_UI_INPUT and p.key == "kind":
            w = QComboBox(self)
            w.addItem("Button", "button")
            w.addItem("Checkbox", "checkbox")
            w.addItem("Slider", "slider")
            w.addItem("Radio", "radio")
            w.addItem("Dropdown", "dropdown")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if node_type == TYPE_UI_CONTAINER and p.key == "kind":
            w = QComboBox(self)
            w.addItem("VBox", "vbox")
            w.addItem("HBox", "hbox")
            w.addItem("Panel", "panel")
            w.addItem("Spacer", "spacer")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if node_type == "vars.branch" and p.key == "op":
            w = QComboBox(self)
            for op in ("==", "!=", ">", ">=", "<", "<="):
                w.addItem(op, op)
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if (
            node_type in (TYPE_UTIL_SET_PROPERTY, TYPE_VN_SET_PROPERTY)
            and p.key == "property"
        ):
            w = QComboBox(self)
            if node_type == TYPE_UTIL_SET_PROPERTY:
                w.addItem("Window", "window")
                w.addItem("UI Scale", "ui_scale")
                w.addItem("Audio", "audio")
            else:
                w.addItem("Background", "background")
                w.addItem("Sound", "sound")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if node_type == "ui.widget" and p.key == "mode":
            w = QComboBox(self)
            w.addItem("Schema", "schema")
            w.addItem("Upstream", "upstream")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if p.kind == "float":
            w = QDoubleSpinBox(self)
            w.setDecimals(3)
            w.setSingleStep(0.1)
            w.setRange(-1_000_000_000.0, 1_000_000_000.0)

            ph = (p.placeholder or "").strip()
            if "0.0 - 1.0" in ph:
                w.setRange(0.0, 1.0)
                w.setSingleStep(0.05)
                w.setDecimals(3)

            if p.key in ("transition_ticks", "width", "height"):
                w.setDecimals(0)
                w.setSingleStep(1.0)
                w.setRange(0.0, 1_000_000_000.0)

            w.valueChanged.connect(
                lambda _v, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if node_type == "vn.set_background" and p.key == "transition":
            w = QComboBox(self)
            w.addItem("Instant", "instant")
            w.addItem("Crossfade", "crossfade")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if node_type == TYPE_VN_SET_PROPERTY and p.key == "transition":
            w = QComboBox(self)
            w.addItem("Instant", "instant")
            w.addItem("Crossfade", "crossfade")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if node_type == "ui.image" and p.key == "fit":
            w = QComboBox(self)
            w.addItem("Contain", "contain")
            w.addItem("Cover", "cover")
            w.addItem("Stretch", "stretch")
            w.currentIndexChanged.connect(
                lambda _i, nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            return w

        if (
            node_type in ("vn.set_background", "vn.set_sound", TYPE_VN_SET_PROPERTY)
            and p.key == "path"
            and p.kind == "path"
        ):
            w2 = _AssetPathEditor(placeholder=p.placeholder or "", parent=self)
            w2.changed.connect(
                lambda nid=node_id, key=p.key: self._on_param_changed_for_node(
                    nid, key, widgets
                )
            )
            w2.applyRequested.connect(
                lambda nid=node_id: self.requestApplySelectedAsset.emit(nid)
            )
            w2.pickRequested.connect(
                lambda nid=node_id: self.requestPickAsset.emit(nid)
            )
            return w2

        w = QLineEdit(self)
        w.setPlaceholderText(p.placeholder)
        w.textEdited.connect(
            lambda _t, nid=node_id, key=p.key: self._on_param_changed_for_node(
                nid, key, widgets
            )
        )
        return w

    def _unwrap_param_widget(self, w: object) -> object:
        if isinstance(w, _ParamField):
            return w.editor
        return w

    def _load_params_into_widgets(self, node, spec, widgets: dict[str, object]) -> None:
        for p in spec.params:
            v = node.payload.get(p.key, p.default)
            w = widgets.get(p.key)
            if w is None:
                continue

            w2 = self._unwrap_param_widget(w)

            if isinstance(w2, QTextEdit):
                w2.setPlainText(str(v) if v is not None else "")
            elif isinstance(w2, _JsonListEditor):
                w2.set_value(
                    v
                    if isinstance(v, list)
                    else (p.default if isinstance(p.default, list) else [])
                )
            elif isinstance(w2, _JsonDictEditor):
                w2.set_value(
                    v
                    if isinstance(v, dict)
                    else (p.default if isinstance(p.default, dict) else {})
                )
            elif isinstance(w2, _EffectsEditor):
                w2.set_value(
                    v
                    if isinstance(v, list)
                    else (p.default if isinstance(p.default, list) else [])
                )
            elif isinstance(w2, _ChoicesEditor):
                w2.set_value(
                    v
                    if isinstance(v, list)
                    else (p.default if isinstance(p.default, list) else [])
                )
            elif isinstance(w2, _StringListEditor):
                w2.set_value(
                    v
                    if isinstance(v, list)
                    else (p.default if isinstance(p.default, list) else [])
                )
            elif isinstance(w2, QLineEdit):
                if p.kind == "tags":
                    if isinstance(v, list):
                        w2.setText(", ".join([str(x) for x in v if str(x).strip()]))
                    else:
                        w2.setText("")
                else:
                    w2.setText(str(v) if v is not None else "")
            elif isinstance(w2, QDoubleSpinBox):
                try:
                    w2.setValue(float(v))
                except Exception:
                    w2.setValue(float(p.default or 0.0))
            elif isinstance(w2, _AssetPathEditor):
                w2.setText(str(v) if v is not None else "")
            elif isinstance(w2, QCheckBox):
                w2.setChecked(bool(v))
            elif isinstance(w2, QComboBox):
                if str(w2.property("param_kind") or "") == "var_key":
                    # Preserve free-form keys even if they are not in the suggestion list.
                    try:
                        self._populate_var_key_suggestions(w2)
                    except Exception:
                        pass
                    w2.blockSignals(True)
                    try:
                        w2.setEditText(str(v) if v is not None else "")
                    finally:
                        w2.blockSignals(False)
                    continue
                if (
                    p.key == "entry_tag"
                    and node.type_name == TYPE_INVOKE
                    and str(node.payload.get("mode", "") or "").strip().lower()
                    in ("precomp", "open_precomp")
                    and self._project is not None
                ):
                    self._populate_precomp_entry_tags(
                        w2, str(node.payload.get("script_id", "") or "")
                    )
                idx = w2.findData(str(v))
                w2.setCurrentIndex(idx if idx >= 0 else 0)
            elif isinstance(w2, _PrecompReturnEndsEditor):
                if node.type_name == TYPE_INVOKE and str(
                    node.payload.get("mode", "") or ""
                ).strip().lower() in ("precomp", "open_precomp"):
                    script_id = str(node.payload.get("script_id", "") or "")
                    entry_tag = str(node.payload.get("entry_tag", "") or "")
                    w2.set_target(script_id, entry_tag)
                if isinstance(v, list):
                    w2.set_value([str(x) for x in v if str(x).strip()])
                else:
                    w2.set_value([])

    def _on_param_changed_for_node(
        self, node_id: str, key: str, widgets: dict[str, object]
    ) -> None:
        if self._updating_ui:
            return

        node = self._graph.nodes.get(node_id)
        if node is None:
            return

        spec = get_node_spec(node.type_name)
        if spec is None:
            return

        p = next((x for x in spec.params if x.key == key), None)
        if p is None:
            return

        w = widgets.get(key)
        if w is None:
            return

        w2 = self._unwrap_param_widget(w)

        val: Any
        if isinstance(w2, QTextEdit):
            val = w2.toPlainText()
        elif isinstance(w2, _JsonListEditor):
            val = w2.value()
        elif isinstance(w2, _JsonDictEditor):
            val = w2.value()
        elif isinstance(w2, _EffectsEditor):
            val = w2.value()
        elif isinstance(w2, _ChoicesEditor):
            val = w2.value()
        elif isinstance(w2, _StringListEditor):
            val = w2.value()
        elif isinstance(w2, QLineEdit):
            txt = w2.text()
            if p.kind == "tags":
                val = [t.strip() for t in txt.split(",") if t.strip()]
            else:
                val = txt
        elif isinstance(w2, QDoubleSpinBox):
            val = float(w2.value())
        elif isinstance(w2, _AssetPathEditor):
            val = w2.text()
        elif isinstance(w2, QCheckBox):
            val = bool(w2.isChecked())
        elif isinstance(w2, QComboBox):
            if str(w2.property("param_kind") or "") == "var_key":
                val = str(w2.currentText() or "").strip()
            else:
                val = str(w2.currentData() or "")
        elif isinstance(w2, _PrecompReturnEndsEditor):
            val = w2.value()
        else:
            return

        node.payload[key] = val

        # Some edits affect node shape/sockets and which params should be shown.
        if (
            node.type_name in (TYPE_UTIL_SET_PROPERTY, TYPE_VN_SET_PROPERTY)
            and key == "property"
        ):
            try:
                self.graphChangedRequested.emit()
            except Exception:
                pass
            try:
                self.refresh()
            except Exception:
                pass

        if (
            node.type_name == TYPE_INVOKE
            and str(node.payload.get("mode", "") or "").strip().lower()
            in ("precomp", "open_precomp")
            and key in ("script_id", "entry_tag")
        ):
            ent = widgets.get("entry_tag")
            if isinstance(ent, QComboBox):
                self._populate_precomp_entry_tags(
                    ent, str(node.payload.get("script_id", "") or "")
                )
            rets = widgets.get("return_end_ids")
            if isinstance(rets, _PrecompReturnEndsEditor):
                script_id = str(node.payload.get("script_id", "") or "")
                entry_tag = str(node.payload.get("entry_tag", "") or "")
                rets.set_target(script_id, entry_tag)

        self.nodesEdited.emit([node.id.value])

    def _on_unknown_payload_changed_for_node(
        self, node_id: str, editor: _JsonDictEditor
    ) -> None:
        if self._updating_ui:
            return
        node = self._graph.nodes.get(node_id)
        if node is None:
            return
        node.payload = dict(editor.value())
        self.nodesEdited.emit([node.id.value])

    def _populate_precomp_entry_tags(self, combo: QComboBox, script_id: str) -> None:
        if self._project is None:
            return

        script_id = str(script_id or "").strip()
        tags: set[str] = set()
        if script_id and script_id in self._project.scripts:
            graph = self._project.scripts[script_id].graph
            for _nid, n in graph.nodes.items():
                if n.type_name == TYPE_START:
                    pass
                elif (
                    n.type_name == TYPE_BOUNDARY
                    and str(n.payload.get("mode", "start") or "start").strip().lower()
                    == "start"
                ):
                    pass
                else:
                    continue
                raw = n.payload.get("tags", [])
                if isinstance(raw, list):
                    for t in raw:
                        s = str(t).strip()
                        if s:
                            tags.add(s)

        current = str(combo.currentData() or "")
        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem("(any)", "")
            for t in sorted(tags, key=lambda x: x.lower()):
                combo.addItem(t, t)
            idx = combo.findData(current)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            combo.blockSignals(False)

    def _populate_var_key_suggestions(self, combo: QComboBox) -> None:
        if self._project is None:
            return

        try:
            schema = schema_from_project_settings(self._project.project_settings)
        except Exception:
            return

        sid = self._project.active_script_id
        local_defaults = (
            (schema.locals_defaults_by_script or {}).get(str(sid or ""), {})
            if sid
            else {}
        )
        local_keys = sorted(
            {
                str(k).strip()
                for k in (local_defaults or {}).keys()
                if isinstance(k, str) and str(k).strip()
            },
            key=lambda x: x.lower(),
        )
        global_keys = sorted(
            {
                str(k).strip()
                for k in (schema.defaults or {}).keys()
                if isinstance(k, str) and str(k).strip()
            },
            key=lambda x: x.lower(),
        )

        current = combo.currentText()
        combo.blockSignals(True)
        try:
            combo.clear()
            # Locals first because they shadow globals by design.
            for k in local_keys:
                combo.addItem(f"{k}  (local)", k)
            for k in global_keys:
                if k in local_defaults:
                    continue
                combo.addItem(f"{k}  (global)", k)
            # Restore current free-text.
            combo.setEditText(current)
        finally:
            combo.blockSignals(False)
