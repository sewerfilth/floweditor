from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from floweditor.core.settings import ProjectSettings


class ProjectPanel(QWidget):
    """Project settings editor shown as a tab next to the node properties panel."""

    settingsChanged = Signal(object)

    def __init__(
        self,
        settings: ProjectSettings,
        *,
        project_dir: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._project_dir = project_dir
        self._updating = False
        self._active_script_id: str | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        layout.addWidget(QLabel("Project", self))

        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("Project name")
        layout.addWidget(QLabel("Name", self))
        layout.addWidget(self.name_edit)

        layout.addWidget(QLabel("Runtime", self))

        self.runtime_version_edit = QLineEdit(self)
        self.runtime_version_edit.setPlaceholderText("0.1.0")
        layout.addWidget(QLabel("Version", self))
        layout.addWidget(self.runtime_version_edit)

        self.bundle_id_edit = QLineEdit(self)
        self.bundle_id_edit.setPlaceholderText("com.example.myvn")
        layout.addWidget(QLabel("Bundle Identifier", self))
        layout.addWidget(self.bundle_id_edit)

        self.icon_path_edit = QLineEdit(self)
        self.icon_path_edit.setPlaceholderText(
            "Relative or absolute path to icon (.icns/.ico)"
        )
        layout.addWidget(QLabel("Icon Path", self))
        layout.addWidget(self.icon_path_edit)

        self.asset_folders_edit = QTextEdit(self)
        self.asset_folders_edit.setPlaceholderText("One folder path per line")
        self.asset_folders_edit.setMinimumHeight(120)
        layout.addWidget(QLabel("Asset Folders", self))
        layout.addWidget(self.asset_folders_edit, 1)

        # --- Compilation (collapsible) ---
        header = QWidget(self)
        header_row = QHBoxLayout(header)
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(6)

        self.compile_toggle = QToolButton(header)
        self.compile_toggle.setCheckable(True)
        self.compile_toggle.setChecked(False)
        self.compile_toggle.setText("Compilation")
        self.compile_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.compile_toggle.setArrowType(Qt.RightArrow)
        self.compile_toggle.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        header_row.addWidget(self.compile_toggle, 1)
        layout.addWidget(header)

        self.compile_section = QWidget(self)
        cs = QVBoxLayout(self.compile_section)
        cs.setContentsMargins(16, 0, 0, 0)
        cs.setSpacing(6)

        self.compile_max_paths_edit = QLineEdit(self.compile_section)
        self.compile_max_paths_edit.setPlaceholderText("200")
        cs.addWidget(QLabel("Max Enumerated Paths (per Start)", self.compile_section))
        cs.addWidget(self.compile_max_paths_edit)

        self.compile_max_steps_edit = QLineEdit(self.compile_section)
        self.compile_max_steps_edit.setPlaceholderText("2000")
        cs.addWidget(QLabel("Max Steps (path enumeration)", self.compile_section))
        cs.addWidget(self.compile_max_steps_edit)

        self.runtime_keep_open_check = QCheckBox(
            "Keep runtime window open on finish", self.compile_section
        )
        cs.addWidget(self.runtime_keep_open_check)

        self.compile_section.setVisible(False)
        layout.addWidget(self.compile_section)

        self._wire_signals()
        self.set_settings(settings)

    def set_active_script_id(self, script_id: str | None) -> None:
        sid = str(script_id) if script_id is not None else None
        if sid == self._active_script_id:
            return
        self._active_script_id = sid
        # Vars editing moved to VarsPanel.

    def set_project_dir(self, project_dir: Path | None) -> None:
        self._project_dir = project_dir

    def set_settings(self, settings: ProjectSettings) -> None:
        self._updating = True
        try:
            self._settings = settings
            self.name_edit.setText(settings.name)
            self.runtime_version_edit.setText(settings.runtime_version)
            self.bundle_id_edit.setText(settings.runtime_bundle_identifier)
            self.icon_path_edit.setText(settings.runtime_icon_path)
            self.asset_folders_edit.setPlainText("\n".join(settings.asset_folders))

            self.compile_max_paths_edit.setText(str(int(settings.compile_max_paths)))
            self.compile_max_steps_edit.setText(str(int(settings.compile_max_steps)))
            self.runtime_keep_open_check.setChecked(bool(settings.runtime_keep_open))
        finally:
            self._updating = False

    def _wire_signals(self) -> None:
        self.name_edit.textEdited.connect(lambda _t: self._emit_changed())
        self.runtime_version_edit.textEdited.connect(lambda _t: self._emit_changed())
        self.bundle_id_edit.textEdited.connect(lambda _t: self._emit_changed())
        self.icon_path_edit.textEdited.connect(lambda _t: self._emit_changed())
        self.asset_folders_edit.textChanged.connect(self._emit_changed)

        self.compile_toggle.toggled.connect(self._on_compile_toggled)
        self.compile_max_paths_edit.textEdited.connect(lambda _t: self._emit_changed())
        self.compile_max_steps_edit.textEdited.connect(lambda _t: self._emit_changed())
        self.runtime_keep_open_check.toggled.connect(lambda _v: self._emit_changed())

    def _on_compile_toggled(self, open_: bool) -> None:
        self.compile_section.setVisible(bool(open_))
        self.compile_toggle.setArrowType(Qt.DownArrow if open_ else Qt.RightArrow)

    def _emit_changed(self) -> None:
        if self._updating:
            return

        folders = [
            ln.strip()
            for ln in self.asset_folders_edit.toPlainText().splitlines()
            if ln.strip()
        ]

        def _read_int(line: QLineEdit, fallback: int) -> int:
            try:
                return int(float(line.text().strip()))
            except Exception:
                return fallback

        compile_max_paths = max(
            1, _read_int(self.compile_max_paths_edit, self._settings.compile_max_paths)
        )
        compile_max_steps = max(
            1, _read_int(self.compile_max_steps_edit, self._settings.compile_max_steps)
        )

        s = ProjectSettings(
            name=self.name_edit.text().strip(),
            runtime_version=self.runtime_version_edit.text().strip()
            or self._settings.runtime_version,
            runtime_bundle_identifier=self.bundle_id_edit.text().strip()
            or self._settings.runtime_bundle_identifier,
            runtime_icon_path=self.icon_path_edit.text().strip(),
            asset_folders=folders,
            compile_max_paths=compile_max_paths,
            compile_max_steps=compile_max_steps,
            runtime_keep_open=bool(self.runtime_keep_open_check.isChecked()),
            structures=dict(self._settings.structures),
            vars_defaults=dict(self._settings.vars_defaults),
            locals_defaults=dict(self._settings.locals_defaults),
            extra=dict(self._settings.extra),
        )

        self._settings = s
        self.settingsChanged.emit(s)
