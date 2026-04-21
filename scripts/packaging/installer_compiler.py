#!/usr/bin/env python3
from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QProcess, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QTextEdit,
    QWidget,
)


class InstallerCompilerWindow(QMainWindow):
    def __init__(self, repo_root: Path) -> None:
        super().__init__()
        self.repo_root = repo_root
        self.setWindowTitle("FlowEditor Installer Compiler")
        w = QWidget()
        self.setCentralWidget(w)

        layout = QGridLayout()

        layout.addWidget(QLabel("Project (.flow.json):"), 0, 0)
        self.project_edit = QLineEdit()
        layout.addWidget(self.project_edit, 0, 1)
        btn_browse = QPushButton("Browse…")
        btn_browse.clicked.connect(self.browse_project)
        layout.addWidget(btn_browse, 0, 2)

        layout.addWidget(QLabel("Build Target:"), 1, 0)
        self.target_combo = QComboBox()
        self.target_combo.addItems(["auto", "windows", "macos", "linux"])
        layout.addWidget(self.target_combo, 1, 1)

        layout.addWidget(QLabel("Build Type:"), 2, 0)
        self.type_combo = QComboBox()
        self.type_combo.addItems(["runtime", "editor"])
        layout.addWidget(self.type_combo, 2, 1)

        self.onefile_cb = QCheckBox("One-file bundle (--onefile)")
        layout.addWidget(self.onefile_cb, 3, 0, 1, 2)

        self.mac_universal_cb = QCheckBox("macOS universal2 (--mac-universal)")
        layout.addWidget(self.mac_universal_cb, 4, 0, 1, 2)

        self.start_btn = QPushButton("Start Build")
        self.start_btn.clicked.connect(self.start_build)
        layout.addWidget(self.start_btn, 5, 0, 1, 3)

        layout.addWidget(QLabel("Build Output:"), 6, 0)
        self.output = QTextEdit()
        self.output.setReadOnly(True)
        layout.addWidget(self.output, 7, 0, 1, 3)

        w.setLayout(layout)

        self.proc: QProcess | None = None

    def browse_project(self) -> None:
        p, _ = QFileDialog.getOpenFileName(
            self, "Select .flow.json project", str(self.repo_root), "JSON Files (*.json *.flow.json)"
        )
        if p:
            self.project_edit.setText(p)

    def append(self, text: str) -> None:
        self.output.append(text)

    def _script_for_type(self, build_type: str) -> Path:
        if build_type == "editor":
            return self.repo_root / "scripts" / "packaging" / "build_editor.py"
        return self.repo_root / "scripts" / "packaging" / "build_runtime.py"

    def start_build(self) -> None:
        proj = self.project_edit.text().strip()
        if not proj:
            self.append("Select a project file first.")
            return
        proj_path = Path(proj)
        if not proj_path.exists():
            self.append(f"Project not found: {proj}")
            return

        build_type = self.type_combo.currentText()
        script = self._script_for_type(build_type)
        if not script.exists():
            self.append(f"Build script missing: {script}")
            return

        args = [sys.executable, str(script), "--project", str(proj_path), "--target", self.target_combo.currentText()]
        if self.onefile_cb.isChecked():
            args.append("--onefile")
        if self.mac_universal_cb.isChecked():
            args.append("--mac-universal")

        self.append("Running: " + shlex.join(args))

        # Use QProcess so output can be streamed to the UI.
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._on_stdout)
        self.proc.finished.connect(self._on_finished)
        self.proc.start(sys.executable, args[1:])

    @Slot()
    def _on_stdout(self) -> None:
        if not self.proc:
            return
        data = self.proc.readAllStandardOutput().data().decode("utf-8", errors="replace")
        if data:
            for line in data.splitlines():
                self.append(line)

    @Slot(int, QProcess.ExitStatus)
    def _on_finished(self, exit_code: int, status: QProcess.ExitStatus) -> None:
        self.append(f"Build finished: exit={exit_code} status={status}")


def main() -> int:
    repo = Path(__file__).resolve().parents[2]
    app = QApplication([])
    w = InstallerCompilerWindow(repo)
    w.resize(800, 600)
    w.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
