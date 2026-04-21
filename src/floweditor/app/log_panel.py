from __future__ import annotations

import logging
import time
from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QTextEdit, QVBoxLayout, QWidget


class _LogEmitter(QObject):
    lineEmitted = Signal(str)


class _QtLogHandler(logging.Handler):
    def __init__(self, emitter: _LogEmitter) -> None:
        super().__init__()
        self._emitter = emitter

    def emit(self, record: logging.LogRecord) -> None:  # type: ignore[override]
        try:
            msg = self.format(record)
        except Exception:
            try:
                msg = str(record.getMessage())
            except Exception:
                msg = "(log formatting failed)"
        try:
            self._emitter.lineEmitted.emit(msg)
        except Exception:
            # Best-effort: never raise from logging.
            return


class LogPanel(QWidget):
    """A dockable log viewer for editor diagnostics.

    This is intentionally minimal: it mirrors Python logging output and is hidden
    by default (toggled from View → Panels).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.addStretch(1)
        self._btn_clear = QPushButton("Clear", self)
        self._btn_clear.clicked.connect(self.clear)
        top.addWidget(self._btn_clear)
        layout.addLayout(top, 0)

        self._text = QTextEdit(self)
        self._text.setReadOnly(True)
        try:
            self._text.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        except Exception:
            pass
        layout.addWidget(self._text, 1)

        self._emitter = _LogEmitter(self)
        self._emitter.lineEmitted.connect(self._append_line)

        self._handler: logging.Handler | None = None
        self._install_handler()

    def clear(self) -> None:
        try:
            self._text.clear()
        except Exception:
            return

    def _install_handler(self) -> None:
        root = logging.getLogger()

        # Avoid installing multiple handlers of the same kind.
        for h in list(getattr(root, "handlers", []) or []):
            if isinstance(h, _QtLogHandler):
                self._handler = h
                return

        handler = _QtLogHandler(self._emitter)
        handler.setLevel(logging.DEBUG)

        class _Formatter(logging.Formatter):
            def format(self, record: logging.LogRecord) -> str:  # type: ignore[override]
                ts = time.strftime("%H:%M:%S")
                lvl = str(getattr(record, "levelname", "INFO"))
                name = str(getattr(record, "name", ""))
                msg = record.getMessage()
                return f"{ts} {lvl:>8} {name}: {msg}"

        handler.setFormatter(_Formatter())

        root.addHandler(handler)
        self._handler = handler

    def _append_line(self, line: str) -> None:
        try:
            self._text.append(str(line or ""))
        except Exception:
            return

    def closeEvent(self, event: Any) -> None:  # type: ignore[override]
        try:
            if self._handler is not None:
                logging.getLogger().removeHandler(self._handler)
        except Exception:
            pass
        self._handler = None
        super().closeEvent(event)
