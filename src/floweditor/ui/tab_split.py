from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QSplitter, QTabWidget, QWidget


class TabSplitArea(QWidget):
    """A minimal tabbed canvas container with split (H/V) support.

    Implementation keeps things intentionally simple:
    - Starts with a single QTabWidget
    - Split replaces the *active* tab widget with a QSplitter containing it + a new tab widget
    - Close split collapses the active tab widget's parent splitter if it has two children
    """

    layoutChanged = Signal()

    def __init__(
        self,
        view_factory: Callable[[QWidget | None], QWidget],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._view_factory = view_factory

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._root: QWidget = self._make_tab_widget()
        layout.addWidget(self._root)

        self._active_tabs: QTabWidget | None = None
        self._install_focus_tracking(self._root)

        # Ensure at least one tab exists.
        self.new_tab()

    def _install_focus_tracking(self, widget: QWidget) -> None:
        widget.installEventFilter(self)
        for child in widget.findChildren(QWidget):
            child.installEventFilter(self)

    def eventFilter(self, watched, event):  # type: ignore[override]
        if isinstance(watched, QTabWidget) and event.type() == QEvent.FocusIn:
            self._active_tabs = watched
        return super().eventFilter(watched, event)

    def _make_tab_widget(self) -> QTabWidget:
        tabs = QTabWidget()
        tabs.setTabsClosable(True)
        # Avoid extra chrome when there's only one tab.
        try:
            tabs.setTabBarAutoHide(True)
        except Exception:
            pass
        tabs.tabCloseRequested.connect(lambda idx: self._close_tab(tabs, idx))
        tabs.currentChanged.connect(lambda _: tabs.setFocus(Qt.TabFocusReason))
        return tabs

    def _close_tab(self, tabs: QTabWidget, index: int) -> None:
        w = tabs.widget(index)
        tabs.removeTab(index)
        if w is not None:
            w.deleteLater()

        if tabs.count() == 0:
            self.new_tab(target=tabs)

        self.layoutChanged.emit()

    def _current_tabs(self) -> QTabWidget:
        if self._active_tabs is not None:
            return self._active_tabs

        # Fallback to first tab widget found.
        tabs = self.findChild(QTabWidget)
        if tabs is None:
            raise RuntimeError("No tab widget found")
        self._active_tabs = tabs
        return tabs

    def new_tab(self, *, target: QTabWidget | None = None) -> None:
        tabs = target or self._current_tabs()
        view = self._view_factory(tabs)
        idx = tabs.addTab(view, f"Graph {tabs.count() + 1}")
        tabs.setCurrentIndex(idx)
        tabs.setFocus(Qt.TabFocusReason)
        self.layoutChanged.emit()

    def current_view_widget(self) -> QWidget | None:
        tabs = self._current_tabs()
        w = tabs.currentWidget()
        return w

    def split(self, orientation: Qt.Orientation) -> None:
        tabs = self._current_tabs()
        parent = tabs.parentWidget()

        splitter = QSplitter(orientation)
        splitter.setChildrenCollapsible(False)

        # Replace tabs in its current parent with splitter.
        if parent is self:
            self.layout().removeWidget(self._root)  # type: ignore[union-attr]
            self._root.setParent(None)
            self._root = splitter
            self.layout().addWidget(self._root)  # type: ignore[union-attr]
        elif isinstance(parent, QSplitter):
            idx = parent.indexOf(tabs)
            parent.replaceWidget(idx, splitter)
        else:
            return

        splitter.addWidget(tabs)
        new_tabs = self._make_tab_widget()
        splitter.addWidget(new_tabs)

        self._install_focus_tracking(splitter)
        self.new_tab(target=new_tabs)
        new_tabs.setFocus(Qt.TabFocusReason)
        self._active_tabs = new_tabs
        self.layoutChanged.emit()

    def close_split(self) -> None:
        tabs = self._current_tabs()
        parent = tabs.parentWidget()
        if not isinstance(parent, QSplitter):
            return

        splitter: QSplitter = parent
        if splitter.count() != 2:
            return

        other = splitter.widget(0) if splitter.widget(1) is tabs else splitter.widget(1)
        grand = splitter.parentWidget()

        # Promote the other widget into the splitter's place.
        if grand is self:
            self.layout().removeWidget(splitter)  # type: ignore[union-attr]
            self._root = other
            other.setParent(self)
            self.layout().addWidget(other)  # type: ignore[union-attr]
        elif isinstance(grand, QSplitter):
            idx = grand.indexOf(splitter)
            grand.replaceWidget(idx, other)
            other.setParent(grand)
        else:
            return

        splitter.setParent(None)
        splitter.deleteLater()

        # Update focus tracking.
        tabs2 = self.findChild(QTabWidget)
        self._active_tabs = tabs2

        self.layoutChanged.emit()

    def save_layout(self) -> dict:
        def _save(w: QWidget) -> dict:
            if isinstance(w, QTabWidget):
                return {
                    "type": "tabs",
                    "count": int(w.count()),
                    "current": int(w.currentIndex()),
                }
            if isinstance(w, QSplitter):
                children: list[dict] = []
                for i in range(w.count()):
                    child = w.widget(i)
                    if isinstance(child, QWidget):
                        children.append(_save(child))
                return {
                    "type": "split",
                    "orientation": "H" if w.orientation() == Qt.Horizontal else "V",
                    "sizes": [int(x) for x in w.sizes()],
                    "children": children,
                }
            # Fallback: treat as a single tab.
            return {"type": "tabs", "count": 1, "current": 0}

        return _save(self._root)

    def restore_layout(self, layout: dict, *, emit_changed: bool = True) -> None:
        def _build(spec: dict) -> QWidget:
            t = spec.get("type")
            if t == "split":
                orient = (
                    Qt.Horizontal if spec.get("orientation") == "H" else Qt.Vertical
                )
                splitter = QSplitter(orient)
                splitter.setChildrenCollapsible(False)
                kids = spec.get("children")
                if isinstance(kids, list) and kids:
                    for child_spec in kids[:2]:
                        if isinstance(child_spec, dict):
                            splitter.addWidget(_build(child_spec))
                # Ensure exactly two children.
                while splitter.count() < 2:
                    splitter.addWidget(
                        _build({"type": "tabs", "count": 1, "current": 0})
                    )
                sizes = spec.get("sizes")
                if isinstance(sizes, list) and sizes:
                    try:
                        splitter.setSizes([int(x) for x in sizes])
                    except Exception:
                        pass
                return splitter

            # Default: tabs
            tabs = self._make_tab_widget()
            count = spec.get("count")
            cur = spec.get("current")
            try:
                count_i = max(1, int(count))
            except Exception:
                count_i = 1
            for i in range(count_i):
                view = self._view_factory(tabs)
                tabs.addTab(view, f"Graph {i + 1}")
            try:
                tabs.setCurrentIndex(max(0, min(int(cur), tabs.count() - 1)))
            except Exception:
                tabs.setCurrentIndex(0)
            return tabs

        # Replace root widget.
        old = self._root
        self.layout().removeWidget(old)  # type: ignore[union-attr]
        old.setParent(None)
        old.deleteLater()

        self._root = _build(
            layout
            if isinstance(layout, dict)
            else {"type": "tabs", "count": 1, "current": 0}
        )
        self.layout().addWidget(self._root)  # type: ignore[union-attr]

        self._active_tabs = None
        self._install_focus_tracking(self._root)
        # Ensure focus tracking has a current tab widget.
        _ = self._current_tabs()

        if emit_changed:
            self.layoutChanged.emit()
