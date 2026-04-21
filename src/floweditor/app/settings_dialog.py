from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from floweditor.core.settings import EditorSettings, ProjectSettings


class SettingsDialog(QDialog):
    """OBS-style settings dialog: categories on the left, pages on the right."""

    applied = Signal(object)

    def __init__(
        self,
        *,
        title: str,
        editor: EditorSettings | None = None,
        project: ProjectSettings | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(760, 520)

        self._editor_in = editor
        self._project_in = project

        self.editor_out = editor
        self.project_out = project

        root = QVBoxLayout(self)
        body = QHBoxLayout()
        root.addLayout(body, 1)

        self.categories = QListWidget(self)
        self.categories.setFixedWidth(200)
        body.addWidget(self.categories, 0)

        self.pages = QStackedWidget(self)
        body.addWidget(self.pages, 1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.Apply,
            parent=self,
        )
        self.buttons.accepted.connect(self._on_ok)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.Apply).clicked.connect(self._on_apply)
        root.addWidget(self.buttons, 0)

        self._build_pages()
        self.categories.currentRowChanged.connect(self.pages.setCurrentIndex)
        if self.categories.count() > 0:
            self.categories.setCurrentRow(0)

    def _add_category(self, name: str, page: QWidget) -> None:
        self.categories.addItem(QListWidgetItem(name))
        self.pages.addWidget(page)

    def _build_pages(self) -> None:
        if self._editor_in is not None:
            self._build_editor_pages(self._editor_in)
        if self._project_in is not None:
            self._build_project_pages(self._project_in)

    # --- Editor pages ---

    def _build_editor_pages(self, s: EditorSettings) -> None:
        self._ed_general = QWidget(self)
        vg = QVBoxLayout(self._ed_general)
        vg.setContentsMargins(12, 12, 12, 12)
        vg.setSpacing(8)

        vg.addWidget(QLabel("Preview", self._ed_general))
        self.ed_preview_enable_audio = QCheckBox(
            "Enable audio in Preview", self._ed_general
        )
        self.ed_preview_enable_audio.setChecked(bool(s.preview_enable_audio))
        vg.addWidget(self.ed_preview_enable_audio)

        vg.addStretch(1)
        self._add_category("General", self._ed_general)

        self._ed_canvas = QWidget(self)
        v = QVBoxLayout(self._ed_canvas)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)

        v.addWidget(QLabel("Canvas", self._ed_canvas))

        self.ed_zoom_min = QLineEdit(str(s.zoom_min), self._ed_canvas)
        self.ed_zoom_min.setPlaceholderText("zoom_min")
        v.addWidget(QLabel("Min Zoom", self._ed_canvas))
        v.addWidget(self.ed_zoom_min)

        self.ed_zoom_max = QLineEdit(str(s.zoom_max), self._ed_canvas)
        self.ed_zoom_max.setPlaceholderText("zoom_max")
        v.addWidget(QLabel("Max Zoom", self._ed_canvas))
        v.addWidget(self.ed_zoom_max)

        self.ed_zoom_step = QLineEdit(str(s.zoom_step_base), self._ed_canvas)
        self.ed_zoom_step.setPlaceholderText("zoom_step_base")
        v.addWidget(QLabel("Wheel Zoom Step Base", self._ed_canvas))
        v.addWidget(self.ed_zoom_step)

        self.ed_trackpad_base = QLineEdit(str(s.trackpad_zoom_base), self._ed_canvas)
        self.ed_trackpad_base.setPlaceholderText("trackpad_zoom_base")
        v.addWidget(QLabel("Trackpad Zoom Base", self._ed_canvas))
        v.addWidget(self.ed_trackpad_base)

        v.addStretch(1)
        self._add_category("Canvas", self._ed_canvas)

    def _read_editor(self) -> EditorSettings:
        base = self._editor_in or EditorSettings()

        def f(line: QLineEdit, fallback: float) -> float:
            try:
                return float(line.text().strip())
            except Exception:
                return fallback

        return replace(
            base,
            zoom_min=f(self.ed_zoom_min, base.zoom_min),
            zoom_max=f(self.ed_zoom_max, base.zoom_max),
            zoom_step_base=f(self.ed_zoom_step, base.zoom_step_base),
            trackpad_zoom_base=f(self.ed_trackpad_base, base.trackpad_zoom_base),
            preview_enable_audio=(
                bool(getattr(self, "ed_preview_enable_audio", None).isChecked())
                if getattr(self, "ed_preview_enable_audio", None) is not None
                else base.preview_enable_audio
            ),
        )

    # --- Project pages ---

    def _build_project_pages(self, s: ProjectSettings) -> None:
        self._pr_general = QWidget(self)
        v = QVBoxLayout(self._pr_general)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)

        v.addWidget(QLabel("Project", self._pr_general))

        self.pr_name = QLineEdit(s.name, self._pr_general)
        self.pr_name.setPlaceholderText("Project name")
        v.addWidget(QLabel("Project Name", self._pr_general))
        v.addWidget(self.pr_name)

        v.addWidget(QLabel("Runtime", self._pr_general))

        self.pr_runtime_version = QLineEdit(s.runtime_version, self._pr_general)
        self.pr_runtime_version.setPlaceholderText("0.1.0")
        v.addWidget(QLabel("Runtime Version", self._pr_general))
        v.addWidget(self.pr_runtime_version)

        self.pr_runtime_bundle_id = QLineEdit(
            s.runtime_bundle_identifier, self._pr_general
        )
        self.pr_runtime_bundle_id.setPlaceholderText("com.example.myvn")
        v.addWidget(QLabel("Runtime Bundle Identifier", self._pr_general))
        v.addWidget(self.pr_runtime_bundle_id)

        self.pr_runtime_icon_path = QLineEdit(s.runtime_icon_path, self._pr_general)
        self.pr_runtime_icon_path.setPlaceholderText(
            "Relative or absolute path to icon (.icns/.ico)"
        )
        v.addWidget(QLabel("Runtime Icon Path", self._pr_general))
        v.addWidget(self.pr_runtime_icon_path)

        self.pr_asset_folders = QTextEdit(self._pr_general)
        self.pr_asset_folders.setPlaceholderText("One folder path per line")
        self.pr_asset_folders.setMinimumHeight(90)
        self.pr_asset_folders.setPlainText("\n".join(s.asset_folders))
        v.addWidget(QLabel("Asset Folders", self._pr_general))
        v.addWidget(self.pr_asset_folders)

        v.addStretch(1)
        self._add_category("Project", self._pr_general)

    def _read_project(self) -> ProjectSettings:
        base = self._project_in or ProjectSettings()
        folders = [
            ln.strip()
            for ln in self.pr_asset_folders.toPlainText().splitlines()
            if ln.strip()
        ]
        return replace(
            base,
            name=self.pr_name.text(),
            runtime_version=self.pr_runtime_version.text().strip()
            or base.runtime_version,
            runtime_bundle_identifier=self.pr_runtime_bundle_id.text().strip()
            or base.runtime_bundle_identifier,
            runtime_icon_path=self.pr_runtime_icon_path.text().strip(),
            asset_folders=folders,
            structures=dict(base.structures),
            vars_defaults=dict(base.vars_defaults),
        )

    # --- Buttons ---

    def _on_apply(self) -> None:
        if self._editor_in is not None:
            self.editor_out = self._read_editor()
            self.applied.emit(self.editor_out)
        if self._project_in is not None:
            self.project_out = self._read_project()
            self.applied.emit(self.project_out)

    def _on_ok(self) -> None:
        self._on_apply()
        self.accept()


def _label_page(title: str, text: str) -> QWidget:
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(12, 12, 12, 12)
    lbl = QLabel(title, w)
    lbl.setAlignment(Qt.AlignLeft | Qt.AlignTop)
    v.addWidget(lbl)

    body = QLabel(text, w)
    body.setWordWrap(True)
    v.addWidget(body)
    v.addStretch(1)
    return w
