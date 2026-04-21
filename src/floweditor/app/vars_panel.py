from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import QMimeData, Qt, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from floweditor.core.settings import ProjectSettings
from floweditor.ui.collapsible import CollapsibleSection


class _VarsTable(QTableWidget):
    """Table that supports dragging variable references into the graph."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)

    def startDrag(self, supportedActions: Qt.DropActions) -> None:  # type: ignore[override]
        row = self.currentRow()
        if row < 0:
            return
        name_item = self.item(row, 0)
        if name_item is None:
            return
        key = str(name_item.text() or "").strip()
        if not key:
            return

        var_type = "text"
        cb = self.cellWidget(row, 1)
        if isinstance(cb, QComboBox):
            var_type = str(cb.currentData() or "text")

        payload = {"key": key, "type": str(var_type or "text")}
        md = QMimeData()
        md.setData("application/x-floweditor-var", json.dumps(payload).encode("utf-8"))

        drag = QDrag(self)
        drag.setMimeData(md)
        drag.exec(Qt.DropAction.CopyAction)


class VarsPanel(QWidget):
    """Variables editor docked on the left.

    Edits:
    - ProjectSettings.vars_defaults (globals)
    - ProjectSettings.locals_defaults[active_script_id] (locals)

    Other ProjectSettings fields are preserved and passed through.
    """

    settingsChanged = Signal(object)

    def __init__(
        self, settings: ProjectSettings, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._updating = False
        self._active_script_id: str | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Keep the panel compact: the dock already has a title.
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        layout.addWidget(scroll, 1)

        body = QWidget(scroll)
        scroll.setWidget(body)

        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(8)

        # Global vars (shared): stored in vars_defaults.
        self._sec_globals = CollapsibleSection("Global", parent=self)
        g_row = QHBoxLayout()
        g_row.setContentsMargins(0, 0, 0, 0)
        g_row.addStretch(1)
        self.btn_add_global = QPushButton("Add", self)
        self.btn_del_global = QPushButton("Remove", self)
        g_row.addWidget(self.btn_add_global)
        g_row.addWidget(self.btn_del_global)
        self._sec_globals.content_layout().addLayout(g_row, 0)

        self.globals_table = _VarsTable(self)
        self.globals_table.setColumnCount(3)
        self.globals_table.setHorizontalHeaderLabels(["Name", "Type", "Default"])
        self.globals_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.globals_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.globals_table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.globals_table.verticalHeader().setVisible(False)
        self.globals_table.setAlternatingRowColors(True)
        self.globals_table.setShowGrid(False)
        self.globals_table.setMinimumHeight(160)
        try:
            hh = self.globals_table.horizontalHeader()
            hh.setStretchLastSection(True)
            hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        except Exception:
            pass
        self._sec_globals.content_layout().addWidget(self.globals_table, 1)
        body_layout.addWidget(self._sec_globals, 0)

        # Local vars (per active script): stored in locals_defaults[script_id].
        self._sec_locals = CollapsibleSection("Local (active script)", parent=self)
        l_row = QHBoxLayout()
        l_row.setContentsMargins(0, 0, 0, 0)
        l_row.addStretch(1)
        self.btn_add_local = QPushButton("Add", self)
        self.btn_del_local = QPushButton("Remove", self)
        l_row.addWidget(self.btn_add_local)
        l_row.addWidget(self.btn_del_local)
        self._sec_locals.content_layout().addLayout(l_row, 0)

        self.locals_table = _VarsTable(self)
        self.locals_table.setColumnCount(3)
        self.locals_table.setHorizontalHeaderLabels(["Name", "Type", "Default"])
        self.locals_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.locals_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.locals_table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.locals_table.verticalHeader().setVisible(False)
        self.locals_table.setAlternatingRowColors(True)
        self.locals_table.setShowGrid(False)
        self.locals_table.setMinimumHeight(160)
        try:
            hh = self.locals_table.horizontalHeader()
            hh.setStretchLastSection(True)
            hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        except Exception:
            pass
        self._sec_locals.content_layout().addWidget(self.locals_table, 1)
        body_layout.addWidget(self._sec_locals, 0)

        body_layout.addStretch(1)

        # Back-compat label alias.
        self.locals_label = QLabel("Local (active script)", self)
        self.locals_label.setVisible(False)

        self._wire_signals()
        self.set_settings(settings)

    def set_active_script_id(self, script_id: str | None) -> None:
        sid = str(script_id) if script_id is not None else None
        if sid == self._active_script_id:
            return
        self._active_script_id = sid
        self._rebuild_tables()

    def set_settings(self, settings: ProjectSettings) -> None:
        self._updating = True
        try:
            self._settings = settings
            self._rebuild_tables(force=True)
        finally:
            self._updating = False

    def _infer_type(self, v: Any) -> str:
        if isinstance(v, bool):
            return "bool"
        if isinstance(v, int):
            return "int"
        if isinstance(v, float):
            return "float"
        if isinstance(v, (dict, list)):
            return "json"
        return "text"

    def _parse_type(self, raw: Any) -> str:
        s = str(raw or "").strip().lower()
        if s in ("int", "integer"):
            return "int"
        if s in ("float", "double", "number"):
            return "float"
        if s in ("bool", "boolean"):
            return "bool"
        if s in ("text", "string", "str"):
            return "text"
        if s in ("json", "map", "dict", "object"):
            return "json"
        return "text"

    def _parse_default(self, text: str, *, var_type: str) -> Any:
        t = (text or "").strip()
        vt = self._parse_type(var_type)

        if vt == "json":
            if not t:
                return {}
            try:
                return json.loads(t)
            except Exception:
                # Keep as empty map on parse failure (robust).
                return {}

        if vt == "text":
            if (t.startswith('"') and t.endswith('"')) or (
                t.startswith("'") and t.endswith("'")
            ):
                return t[1:-1]
            return t

        if vt == "bool":
            tt = t.lower()
            if tt in ("true", "1", "yes", "y", "on"):
                return True
            if tt in ("false", "0", "no", "n", "off", ""):
                return False
            return False

        if vt == "int":
            if not t:
                return 0
            try:
                return int(float(t))
            except Exception:
                return 0

        if vt == "float":
            if not t:
                return 0.0
            try:
                return float(t)
            except Exception:
                return 0.0

        return t

    def _render_default(self, v: Any, *, var_type: str) -> str:
        vt = self._parse_type(var_type)
        if vt == "json":
            try:
                return json.dumps(v if v is not None else {}, ensure_ascii=False)
            except Exception:
                return "{}"
        if vt == "bool":
            return "true" if bool(v) else "false"
        if vt == "int":
            try:
                return str(int(float(v)))
            except Exception:
                return "0"
        if vt == "float":
            try:
                return str(float(v))
            except Exception:
                return "0.0"
        # text
        return "" if v is None else str(v)

    def _new_type_combo(self, current: str) -> QComboBox:
        cb = QComboBox(self)
        cb.addItem("Int", "int")
        cb.addItem("Float", "float")
        cb.addItem("Bool", "bool")
        cb.addItem("Text", "text")
        cb.addItem("JSON", "json")

        cur = self._parse_type(current)
        idx = cb.findData(cur)
        if idx >= 0:
            cb.setCurrentIndex(idx)

        cb.currentIndexChanged.connect(lambda _i: self._emit_changed())
        return cb

    def _unpack_stored(self, raw: Any) -> tuple[str, Any]:
        # Stored values may be legacy primitives or typed dicts.
        if isinstance(raw, dict):
            vt = self._parse_type(raw.get("type", raw.get("t")))
            if "value" in raw:
                v = raw.get("value")
            elif "v" in raw:
                v = raw.get("v")
            else:
                v = raw.get("default")
            return vt, v
        return self._infer_type(raw), raw

    def _table_to_dict(self, table: QTableWidget) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for r in range(table.rowCount()):
            name_item = table.item(r, 0)
            def_item = table.item(r, 2)
            name = (name_item.text() if name_item is not None else "").strip()
            if not name:
                continue
            if not self._is_valid_var_key(name):
                continue
            cb = table.cellWidget(r, 1)
            if isinstance(cb, QComboBox):
                var_type = str(cb.currentData() or "text")
            else:
                var_type = "text"
            default_text = def_item.text() if def_item is not None else ""
            out[name] = {
                "type": self._parse_type(var_type),
                "value": self._parse_default(default_text, var_type=var_type),
            }
        return out

    def _dict_to_table(self, table: QTableWidget, data: dict[str, Any]) -> None:
        table.blockSignals(True)
        try:
            table.setRowCount(0)
            for k in sorted(data.keys()):
                table.insertRow(table.rowCount())
                r = table.rowCount() - 1
                raw = data.get(k)
                vt, v = self._unpack_stored(raw)

                table.setItem(r, 0, QTableWidgetItem(str(k)))
                table.setCellWidget(r, 1, self._new_type_combo(vt))
                table.setItem(
                    r, 2, QTableWidgetItem(self._render_default(v, var_type=vt))
                )
        finally:
            table.blockSignals(False)

    def _rebuild_tables(self, *, force: bool = False) -> None:
        if self._updating and not force:
            return

        prev = self._updating
        self._updating = True
        try:
            self._dict_to_table(
                self.globals_table, dict(self._settings.vars_defaults or {})
            )

            sid = self._active_script_id
            locals_all = dict(self._settings.locals_defaults or {})
            locals_for = locals_all.get(sid, {}) if sid else {}
            if not isinstance(locals_for, dict):
                locals_for = {}
            self._dict_to_table(self.locals_table, dict(locals_for))
        finally:
            self._updating = prev

    def _wire_signals(self) -> None:
        self.globals_table.itemChanged.connect(lambda _it: self._emit_changed())
        self.locals_table.itemChanged.connect(lambda _it: self._emit_changed())
        self.btn_add_global.clicked.connect(lambda: self._add_variable(scope="global"))
        self.btn_del_global.clicked.connect(
            lambda: self._remove_selected(self.globals_table)
        )
        self.btn_add_local.clicked.connect(lambda: self._add_variable(scope="local"))
        self.btn_del_local.clicked.connect(
            lambda: self._remove_selected(self.locals_table)
        )

    def _is_valid_var_key(self, key: str) -> bool:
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

    def _existing_keys(self, *, scope: str) -> set[str]:
        keys: set[str] = set()
        vd = self._settings.vars_defaults
        if isinstance(vd, dict):
            keys |= {str(k) for k in vd.keys() if isinstance(k, str) and k.strip()}

        if str(scope or "global").strip().lower() == "local":
            sid = self._active_script_id
            ld = self._settings.locals_defaults
            if sid and isinstance(ld, dict):
                cur = ld.get(sid, {})
                if isinstance(cur, dict):
                    keys |= {
                        str(k) for k in cur.keys() if isinstance(k, str) and k.strip()
                    }

        # Also include structure-derived keys to prevent accidental overrides.
        st = self._settings.structures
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
        return keys

    def _prompt_new_var(self, *, scope: str) -> tuple[str, str] | None:
        s = str(scope or "global").strip().lower()
        if s == "local" and not self._active_script_id:
            try:
                QMessageBox.information(
                    self,
                    "Local Variable",
                    "Open/select a script to add local variables.",
                )
            except Exception:
                pass
            return None

        key, ok = QInputDialog.getText(self, "Add Variable", "Variable key:")
        if not ok:
            return None
        k = str(key or "").strip()
        if not self._is_valid_var_key(k):
            try:
                QMessageBox.warning(
                    self,
                    "Invalid Variable Key",
                    "Variable keys cannot be empty and must not contain spaces.",
                )
            except Exception:
                pass
            return None

        if k in self._existing_keys(scope=s):
            try:
                QMessageBox.information(
                    self, "Variable Exists", f"A variable named '{k}' already exists."
                )
            except Exception:
                pass
            return None

        items = ["Text", "Int", "Float", "Bool", "JSON"]
        choice, ok2 = QInputDialog.getItem(
            self, "Add Variable", "Type:", items, 0, False
        )
        if not ok2:
            return None

        t = str(choice or "Text").strip().lower()
        var_type = "text"
        if t.startswith("int"):
            var_type = "int"
        elif t.startswith("float"):
            var_type = "float"
        elif t.startswith("bool"):
            var_type = "bool"
        elif t.startswith("json"):
            var_type = "json"

        return k, var_type

    def _add_variable(self, *, scope: str) -> None:
        picked = self._prompt_new_var(scope=scope)
        if picked is None:
            return
        key, var_type = picked

        # Insert row into the relevant table (without relying on itemChanged timing), then emit.
        table = (
            self.globals_table
            if str(scope).strip().lower() != "local"
            else self.locals_table
        )
        prev = self._updating
        self._updating = True
        try:
            table.insertRow(table.rowCount())
            r = table.rowCount() - 1
            table.setItem(r, 0, QTableWidgetItem(str(key)))
            table.setCellWidget(r, 1, self._new_type_combo(var_type))
            # Default value by type.
            dv: Any
            if var_type == "int":
                dv = 0
            elif var_type == "float":
                dv = 0.0
            elif var_type == "bool":
                dv = False
            elif var_type == "json":
                dv = {}
            else:
                dv = ""
            table.setItem(
                r, 2, QTableWidgetItem(self._render_default(dv, var_type=var_type))
            )
            try:
                table.setCurrentCell(r, 0)
            except Exception:
                pass
        finally:
            self._updating = prev

        self._emit_changed()

    def _add_row(self, table: QTableWidget) -> None:
        table.insertRow(table.rowCount())
        r = table.rowCount() - 1
        table.setItem(r, 0, QTableWidgetItem(""))
        table.setCellWidget(r, 1, self._new_type_combo("text"))
        table.setItem(r, 2, QTableWidgetItem(""))
        try:
            table.setCurrentCell(r, 0)
            table.editItem(table.item(r, 0))
        except Exception:
            pass

    def _remove_selected(self, table: QTableWidget) -> None:
        sel = (
            table.selectionModel().selectedRows()
            if table.selectionModel() is not None
            else []
        )
        if not sel:
            return
        r = int(sel[0].row())
        if 0 <= r < table.rowCount():
            table.removeRow(r)
            self._emit_changed()

    def _emit_changed(self) -> None:
        if self._updating:
            return

        s = ProjectSettings(
            name=self._settings.name,
            runtime_version=self._settings.runtime_version,
            runtime_bundle_identifier=self._settings.runtime_bundle_identifier,
            runtime_icon_path=self._settings.runtime_icon_path,
            asset_folders=list(self._settings.asset_folders),
            compile_max_paths=int(
                getattr(self._settings, "compile_max_paths", 200) or 200
            ),
            compile_max_steps=int(
                getattr(self._settings, "compile_max_steps", 2000) or 2000
            ),
            runtime_keep_open=bool(getattr(self._settings, "runtime_keep_open", False)),
            structures=dict(self._settings.structures),
            vars_defaults=self._table_to_dict(self.globals_table),
            locals_defaults=dict(self._settings.locals_defaults),
            extra=dict(self._settings.extra),
        )

        sid = self._active_script_id
        if sid:
            locals_all = dict(s.locals_defaults)
            locals_all[sid] = self._table_to_dict(self.locals_table)
            s.locals_defaults = locals_all

        self._settings = s
        self.settingsChanged.emit(s)
