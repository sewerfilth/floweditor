from __future__ import annotations

import platform
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from floweditor import __version__


def _find_project_root() -> Path:
    here = Path(__file__).resolve()
    for p in [here] + list(here.parents):
        if (p / "pyproject.toml").exists() or (p / "README.md").exists():
            return p
    # Best-effort fallback for typical src/floweditor/app layout.
    try:
        return here.parents[4]
    except Exception:
        return here.parent


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        try:
            return path.read_text(errors="replace")
        except Exception:
            return ""


def _collect_license_text() -> str:
    root = _find_project_root()
    candidates = [
        root / "LICENSE",
        root / "LICENSE.txt",
        root / "LICENSE.md",
        root / "COPYING",
        root / "NOTICE",
        root / "NOTICE.txt",
        root / "THIRD_PARTY_NOTICES",
        root / "THIRD_PARTY_NOTICES.txt",
    ]

    parts: list[str] = []
    for p in candidates:
        if not p.exists() or not p.is_file():
            continue
        txt = _read_text(p).strip()
        if not txt:
            continue
        parts.append(f"==== {p.name} ====\n{txt}\n")

    if parts:
        return "\n".join(parts).strip() + "\n"

    return (
        "No bundled license/notice files were found.\n\n"
        "To populate this dialog, add one or more of these files next to pyproject.toml:\n"
        "- LICENSE (or LICENSE.txt / LICENSE.md)\n"
        "- NOTICE (or NOTICE.txt)\n"
        "- THIRD_PARTY_NOTICES (or THIRD_PARTY_NOTICES.txt)\n"
    )


class AboutLicensesDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("About / Licenses")
        self.setModal(True)
        self.resize(720, 520)

        root = QVBoxLayout(self)

        tabs = QTabWidget(self)
        root.addWidget(tabs, 1)

        # About tab
        about_tab = QWidget(self)
        about_layout = QVBoxLayout(about_tab)
        about = QTextBrowser(about_tab)
        about.setOpenExternalLinks(True)
        about.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
            | Qt.TextInteractionFlag.LinksAccessibleByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
        )

        about.setHtml(
            "<h2>FlowEditor</h2>"
            f"<p><b>Version</b>: {__version__}</p>"
            f"<p><b>Python</b>: {platform.python_version()}</p>"
            f"<p><b>Platform</b>: {platform.platform()}</p>"
        )
        about_layout.addWidget(about, 1)
        tabs.addTab(about_tab, "About")

        # Licenses tab
        lic_tab = QWidget(self)
        lic_layout = QVBoxLayout(lic_tab)
        lic = QTextBrowser(lic_tab)
        lic.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        lic.setPlainText(_collect_license_text())
        lic_layout.addWidget(lic, 1)
        tabs.addTab(lic_tab, "Licenses")

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        close_btn = QPushButton("Close", self)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)
