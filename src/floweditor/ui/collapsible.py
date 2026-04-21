from __future__ import annotations

import logging

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

_LOG = logging.getLogger(__name__)


class CollapsibleSection(QWidget):
    """A lightweight collapsible section (header + content).

    Intended for side panels where vertical space is tight.
    """

    collapsedChanged = Signal(bool)

    def __init__(self, title: str, *, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._collapsed = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        header = QWidget(self)
        header_row = QHBoxLayout(header)
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(6)

        self._toggle = QToolButton(header)
        self._toggle.setCheckable(True)
        self._toggle.setChecked(True)
        self._toggle.setArrowType(Qt.DownArrow)
        self._toggle.setToolTip("Collapse/Expand")
        self._toggle.setAutoRaise(True)
        # Keep the affordance compact; the default toolbutton size is too chunky
        # for tight sidebars.
        try:
            self._toggle.setFixedSize(14, 14)
        except Exception:
            _LOG.debug(
                "Failed to set CollapsibleSection toggle fixed size", exc_info=True
            )
        self._toggle.clicked.connect(
            lambda _c=False: self.set_collapsed(not self._toggle.isChecked())
        )
        header_row.addWidget(self._toggle, 0)

        self._title = QLabel(str(title or ""), header)
        self._title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        header_row.addWidget(self._title, 1)

        root.addWidget(header, 0)

        self._content = QWidget(self)
        self._content.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.setSpacing(6)
        root.addWidget(self._content, 1)

    def content_layout(self) -> QVBoxLayout:
        return self._content_layout

    def set_collapsed(self, collapsed: bool) -> None:
        c = bool(collapsed)
        if c == self._collapsed:
            return
        self._collapsed = c
        self._content.setVisible(not c)
        self._toggle.blockSignals(True)
        try:
            self._toggle.setChecked(not c)
            self._toggle.setArrowType(Qt.RightArrow if c else Qt.DownArrow)
        finally:
            self._toggle.blockSignals(False)
        self.collapsedChanged.emit(c)

    def is_collapsed(self) -> bool:
        return bool(self._collapsed)


class DockCollapsibleTitleBar(QWidget):
    """Custom dock titlebar with a collapse toggle.

    Collapse hides the dock's main widget without closing the dock.
    """

    def __init__(
        self, dock, title: str | None = None, *, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._dock = dock
        self._collapsed = False
        self._saved_min_width: int | None = None

        row = QHBoxLayout(self)
        row.setContentsMargins(6, 2, 6, 2)
        row.setSpacing(6)

        self._btn = QToolButton(self)
        self._btn.setCheckable(True)
        self._btn.setChecked(True)
        self._btn.setArrowType(Qt.DownArrow)
        self._btn.setAutoRaise(True)
        try:
            self._btn.setFixedSize(14, 14)
        except Exception:
            _LOG.debug(
                "Failed to set DockCollapsibleTitleBar collapse button fixed size",
                exc_info=True,
            )
        self._btn.clicked.connect(
            lambda _c=False: self.set_collapsed(not self._btn.isChecked())
        )
        row.addWidget(self._btn, 0)

        self._label = QLabel(
            str(title or (dock.windowTitle() if dock is not None else "")) or "", self
        )
        self._label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row.addWidget(self._label, 1)

        self._close = QToolButton(self)
        self._close.setText("x")
        self._close.setToolTip("Hide")
        self._close.setAutoRaise(True)
        try:
            self._close.setFixedSize(14, 14)
        except Exception:
            _LOG.debug(
                "Failed to set DockCollapsibleTitleBar close button fixed size",
                exc_info=True,
            )
        self._close.clicked.connect(self._on_close)
        row.addWidget(self._close, 0)

    def _on_close(self) -> None:
        try:
            if self._dock is not None:
                self._dock.setVisible(False)
        except Exception:
            _LOG.debug("Failed to hide dock", exc_info=True)

    def set_collapsed(self, collapsed: bool) -> None:
        c = bool(collapsed)
        if c == self._collapsed:
            return
        self._collapsed = c

        # Prevent dock width from shrinking when content is hidden.
        try:
            if self._dock is not None:
                if c:
                    if self._saved_min_width is None:
                        self._saved_min_width = int(self._dock.minimumWidth())
                    w = int(self._dock.width())
                    if w > 0:
                        self._dock.setMinimumWidth(
                            max(int(self._dock.minimumWidth()), w)
                        )
                else:
                    if self._saved_min_width is not None:
                        self._dock.setMinimumWidth(int(self._saved_min_width))
                    self._saved_min_width = None
        except Exception:
            _LOG.debug(
                "Failed to update dock minimum width during collapse", exc_info=True
            )

        try:
            w = self._dock.widget() if self._dock is not None else None
            if w is not None:
                w.setVisible(not c)
        except Exception:
            _LOG.debug("Failed to toggle dock content visibility", exc_info=True)

        self._btn.blockSignals(True)
        try:
            self._btn.setChecked(not c)
            self._btn.setArrowType(Qt.RightArrow if c else Qt.DownArrow)
        finally:
            self._btn.blockSignals(False)

    def is_collapsed(self) -> bool:
        return bool(self._collapsed)
