from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
)
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject

from floweditor.core.graph import NodeData, NodeId
from floweditor.core.nodes import (
    TYPE_BOUNDARY,
    TYPE_END,
    TYPE_HEAD_VIEWER,
    TYPE_START,
    TYPE_UI_MERGE,
    get_node_spec,
    node_summary_text,
)


@dataclass
class NodeStyle:
    width: float = 220.0
    height: float = 120.0
    title_height: float = 28.0
    radius: float = 6.0
    socket_radius: float = 6.0
    socket_offset: float = 10.0


class NodeItem(QGraphicsObject):
    """Graphics item representing a node. No sockets are instantiated by default."""

    def __init__(
        self,
        node: NodeData,
        style: NodeStyle | None = None,
        *,
        var_type_resolver: Callable[[str], str | None] | None = None,
        data_type_resolver: Callable[[str, str], str | None] | None = None,
        connected_socket_names: set[str] | None = None,
    ) -> None:
        super().__init__()
        self.node_id: NodeId = node.id
        self.type_name: str = node.type_name
        self.name: str = node.name
        self.payload: dict[str, Any] = dict(node.payload)

        self._var_type_resolver = var_type_resolver
        self._data_type_resolver = data_type_resolver
        self._connected_socket_names: set[str] = set(connected_socket_names or set())

        self._style = style or NodeStyle()
        # Per-type sizing tweaks (VN flow-graph friendly, UE-like for vars).
        # - vars.set is intentionally taller (vertical orientation).
        if self.type_name == "vars.set":
            self._style.width = 200.0
            self._style.height = 170.0
        # Pure data nodes: a bit more compact.
        else:
            try:
                kinds = self._socket_kinds_present()
                if "data" in kinds and "flow" not in kinds and "ui" not in kinds:
                    self._style.height = 96.0
            except Exception:
                pass
        self._highlight_sockets: set[str] = set()
        self.setFlag(QGraphicsItem.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)

        self.setPos(QPointF(node.x, node.y))

    def set_highlight_sockets(self, sockets: set[str] | None) -> None:
        new = set(sockets or set())
        if new == self._highlight_sockets:
            return
        self._highlight_sockets = new
        self.update()

    def boundingRect(self) -> QRectF:
        # Include socket hit areas and left/right label text.
        label_margin = 84.0
        margin = self._style.socket_radius + self._style.socket_offset + label_margin
        # Include socket hit areas; sockets are drawn outside the main rect.
        return QRectF(
            -margin,
            -margin,
            self._style.width + 2 * margin,
            self._style.height + 2 * margin,
        )

    def _main_rect(self) -> QRectF:
        return QRectF(0, 0, self._style.width, self._style.height)

    def _node_category(self) -> str:
        spec = get_node_spec(self.type_name)
        if spec is None:
            return ""
        return str(getattr(spec, "category", "") or "")

    def _socket_kinds_present(self) -> set[str]:
        spec = get_node_spec(self.type_name)
        if spec is None or not getattr(spec, "sockets", None):
            return set()
        out: set[str] = set()
        for s in spec.sockets:
            out.add(str(getattr(s, "kind", "flow") or "flow"))
        return out

    def _node_shape(self) -> str:
        # UE-like: keep nodes as rounded rects; differentiate via pin layout + tint.
        return "rect"

    def _data_socket_type_hint(self, socket_name: str) -> str | None:
        """Best-effort type hint for data sockets to color pins (int/float/bool/text)."""
        t = str(self.type_name or "")
        s = str(socket_name or "")

        # Graph-derived type propagation (best-effort) can override wildcard/auto sockets.
        if self._data_type_resolver is not None:
            try:
                hinted = self._data_type_resolver(self.node_id.value, s)
                if isinstance(hinted, str):
                    hn = hinted.strip().lower()
                    if hn in ("int", "float", "bool", "text", "json"):
                        return hn
            except Exception:
                pass

        # Vars: Set Var's input pin should reflect the selected variable type.
        if t == "vars.set" and s == "value" and self._var_type_resolver is not None:
            try:
                key = str(self.payload.get("key", "") or "").strip()
                if key:
                    vt = self._var_type_resolver(key)
                    if isinstance(vt, str):
                        vt_norm = vt.strip().lower()
                        if vt_norm in ("int", "float", "bool", "text", "json"):
                            return vt_norm
            except Exception:
                pass

        # Vars: Get Var's output pin should reflect the selected variable type when As=auto.
        if t == "vars.value" and s == "value" and self._var_type_resolver is not None:
            try:
                as_t = str(self.payload.get("as", "auto") or "auto").strip().lower()
                if as_t == "auto":
                    key = str(self.payload.get("key", "") or "").strip()
                    if key:
                        vt = self._var_type_resolver(key)
                        if isinstance(vt, str):
                            vt_norm = vt.strip().lower()
                            if vt_norm in ("int", "float", "bool", "text", "json"):
                                return vt_norm
            except Exception:
                pass

        # Prefer explicit per-socket metadata from NodeSpec.
        try:
            spec = get_node_spec(self.type_name)
            if spec is not None:
                for ss in getattr(spec, "sockets", ()):
                    if (
                        getattr(ss, "name", None) == socket_name
                        and str(getattr(ss, "kind", "flow") or "flow") == "data"
                    ):
                        dt = getattr(ss, "data_type", None)
                        if isinstance(dt, str) and dt.strip():
                            hint = dt.strip().lower()
                            if hint != "auto":
                                return hint
                            # Dynamic (payload-driven) types.
                            if t == "vars.value" and s == "value":
                                as_t = (
                                    str(self.payload.get("as", "auto") or "auto")
                                    .strip()
                                    .lower()
                                )
                                if as_t in ("int", "float", "bool", "text", "json"):
                                    return as_t
        except Exception:
            pass

        if t == "vars.to_int":
            return "int"
        if t == "vars.to_float":
            return "float"
        if t == "vars.to_bool":
            return "bool"
        if t == "vars.to_text":
            return "text"
        if t == "text.format":
            return "text"

        if t in ("math.add", "math.sub", "math.mul", "math.div"):
            if s == "out":
                return "float"
            return "float"

        if t == "math.compare":
            return "bool"

        if t in ("text.split", "text.replace", "text.trim"):
            return "text"

        if t in ("text.concat",):
            return "text"

        if t in ("text.len",):
            return "int"
        if t == "vn.dialog" and s in ("speaker", "text"):
            return "text"
        if t == "flow.branch" and s == "condition":
            return "bool"
        if t == "vn.set_property":
            if s in ("path", "transition"):
                return "text"
            if s == "transition_ticks":
                return "float"
            if s == "loop":
                return "bool"
            if s == "volume":
                return "float"
        if t == "util.set_property":
            if s in ("width", "height", "scale", "master", "music"):
                return "float"
            if s == "mute":
                return "bool"
        if t == "vars.value" and s == "value":
            as_t = str(self.payload.get("as", "auto") or "auto").strip().lower()
            if as_t in ("int", "float", "bool", "text", "json"):
                return as_t

        return None

    def _palette_color_for_var_type(self, pal, type_name: str) -> QColor:
        """Colors for variable types.

        Intentionally uses a stable, high-contrast mapping (Blueprint-ish):
        - float: green
        - int: turquoise
        - text: yellow
        - bool: red

        JSON remains neutral/palette-derived.
        """
        tn = str(type_name or "").strip().lower()

        def _luma(c: QColor) -> float:
            # Relative luminance approximation in 0..1.
            r = float(c.red()) / 255.0
            g = float(c.green()) / 255.0
            b = float(c.blue()) / 255.0
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        def _pastelize(c: QColor) -> QColor:
            # Blend toward the UI background so colors are less saturated but remain
            # consistent across light/dark themes.
            try:
                bg = QColor(pal.base().color())
            except Exception:
                bg = QColor(pal.window().color())
            # In light mode, too much pasteling makes pins unreadable. In dark mode,
            # higher pasteling looks nicer and still has contrast.
            lum = _luma(bg)
            if lum >= 0.72:
                k = 0.22
            elif lum >= 0.55:
                k = 0.32
            else:
                k = 0.55
            out = QColor(c)
            out.setRed(int(c.red() * (1.0 - k) + bg.red() * k))
            out.setGreen(int(c.green() * (1.0 - k) + bg.green() * k))
            out.setBlue(int(c.blue() * (1.0 - k) + bg.blue() * k))
            out.setAlpha(255)
            return out

        if tn == "float":
            return _pastelize(QColor(Qt.green))
        if tn == "int":
            # Turquoise.
            return _pastelize(QColor(Qt.cyan))
        if tn == "text":
            return _pastelize(QColor(Qt.yellow))
        if tn == "bool":
            return _pastelize(QColor(Qt.red))
        if tn == "json":
            try:
                return QColor(pal.link().color())
            except Exception:
                return QColor(pal.highlight().color())
        try:
            return QColor(pal.link().color())
        except Exception:
            return QColor(pal.highlight().color())

    def _tinted(self, base: QColor, tint: QColor, *, alpha: int) -> QColor:
        # Blend using only palette-derived colors.
        a = max(0, min(int(alpha), 255))
        if a <= 0:
            return QColor(base)
        out = QColor(base)
        out.setRed(int((base.red() * (255 - a) + tint.red() * a) / 255))
        out.setGreen(int((base.green() * (255 - a) + tint.green() * a) / 255))
        out.setBlue(int((base.blue() * (255 - a) + tint.blue() * a) / 255))
        out.setAlpha(base.alpha())
        return out

    def paint(self, painter: QPainter, option, widget=None) -> None:  # type: ignore[override]
        r = self._main_rect()

        pal = QGuiApplication.palette()
        base = pal.base().color()
        title = pal.alternateBase().color()
        outline = pal.mid().color()
        selected = pal.highlight().color()
        text = pal.windowText().color()

        # Kind-based tinting (palette-derived only).
        kinds = self._socket_kinds_present()
        try:
            link = pal.link().color()
        except Exception:
            link = QColor(selected)
        if "ui" in kinds:
            base = self._tinted(base, selected, alpha=42)
            title = self._tinted(title, selected, alpha=70)
        elif "data" in kinds:
            base = self._tinted(base, link, alpha=30)
            title = self._tinted(title, link, alpha=52)
        elif "viewer" in kinds:
            base = self._tinted(base, outline, alpha=36)
            title = self._tinted(title, outline, alpha=56)

        painter.setRenderHint(QPainter.Antialiasing, True)

        pen = QPen(selected if self.isSelected() else outline)
        pen.setWidthF(1.5)
        painter.setPen(pen)
        painter.setBrush(QBrush(base))

        # shape not used directly here; renderer draws with rounded rect path
        title_rect = QRectF(r.left(), r.top(), r.width(), self._style.title_height)

        path = QPainterPath()
        path.addRoundedRect(r, self._style.radius, self._style.radius)
        painter.drawPath(path)

        painter.setBrush(QBrush(title))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(title_rect, self._style.radius, self._style.radius)

        painter.setPen(text)
        spec = get_node_spec(self.type_name)
        label = self.name.strip() or (
            spec.display_name if spec is not None else self.type_name
        )
        painter.drawText(
            title_rect.adjusted(10, 0, -10, 0), Qt.AlignVCenter | Qt.AlignLeft, label
        )

        def _shorten(v: str, n: int) -> str:
            t = " ".join(str(v or "").strip().split())
            if len(t) <= n:
                return t
            return t[: max(0, n - 1)].rstrip() + "…"

        def _format_value(kind: str, v: Any) -> str:
            k = str(kind or "").strip().lower()
            if v is None:
                return ""
            if k in ("effects", "choices", "precomp_returns"):
                return ""
            if k == "bool":
                return "true" if bool(v) else "false"
            if k == "float":
                try:
                    return f"{float(v):.4g}"
                except Exception:
                    return ""
            if k in ("tags", "str_list"):
                if isinstance(v, list):
                    parts = [str(x) for x in v if str(x).strip()]
                    return _shorten(", ".join(parts), 42)
                return _shorten(str(v), 42)
            if k in ("path",):
                s = str(v).replace("\\", "/")
                if "/" in s:
                    s = "/".join(s.split("/")[-2:])
                return _shorten(s, 48)
            if k in ("json",):
                # JSON params are often large; show only if small.
                try:
                    s = json.dumps(v, ensure_ascii=False)
                except Exception:
                    s = str(v)
                s = _shorten(s, 56)
                return s
            if k in ("text",):
                return _shorten(str(v), 56)
            return _shorten(str(v), 56)

        def _is_default_value(v: Any, default: Any) -> bool:
            try:
                return v == default
            except Exception:
                return False

        # Body text: short summary + a few key params.
        body_lines: list[str] = []
        summary = node_summary_text(self.type_name, self.payload)
        if summary:
            body_lines.extend([ln for ln in str(summary).splitlines() if ln.strip()])

        # Inline params: show non-default/non-empty (up to a small cap).
        if spec is not None and getattr(spec, "params", None):
            defaults = dict(getattr(spec, "default_payload", None) or {})
            for ps in spec.params or ():
                key = str(getattr(ps, "key", "") or "").strip()
                if not key:
                    continue
                if key in ("effects", "choices"):
                    continue
                cur = self.payload.get(key)
                dflt = defaults.get(key, getattr(ps, "default", None))

                # Only show when configured (differs from default) or when it is a key selector.
                if _is_default_value(cur, dflt):
                    continue
                s = _format_value(getattr(ps, "kind", ""), cur)
                if not s:
                    continue
                label_txt = str(getattr(ps, "label", "") or key).strip()
                body_lines.append(f"{label_txt}: {s}")
                if len(body_lines) >= 4:
                    break

        body_text = "\n".join([ln for ln in body_lines if ln.strip()]).strip()
        if body_text:
            body = QRectF(
                r.left() + 8,
                title_rect.bottom() + 6,
                r.width() - 16,
                r.height() - self._style.title_height - 10,
            )
            font = painter.font()
            try:
                if font.pointSizeF() > 0:
                    font.setPointSizeF(max(6.0, font.pointSizeF() * 0.9))
                else:
                    font.setPointSize(max(6, int(font.pointSize() * 0.9)))
            except Exception:
                pass
            painter.save()
            painter.setFont(font)
            painter.setPen(text)
            painter.setOpacity(0.85)
            painter.drawText(
                body, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, body_text
            )
            painter.restore()

        # Minimal sockets for connectability.
        socket_r = self._style.socket_radius
        sockets = self.socket_names()

        def _luma(c: QColor) -> float:
            r = float(c.red()) / 255.0
            g = float(c.green()) / 255.0
            b = float(c.blue()) / 255.0
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        # More opaque sockets in light mode for readability.
        try:
            fill_alpha = 220 if _luma(QColor(pal.base().color())) >= 0.6 else 180
        except Exception:
            fill_alpha = 200

        # Ensure good contrast in both light/dark palettes.
        # Color sockets by kind using only palette-derived colors.
        default_flow = QColor(pal.highlight().color())
        try:
            default_data = QColor(pal.link().color())
        except Exception:
            default_data = QColor(default_flow)
        try:
            default_ui = QColor(pal.linkVisited().color())
        except Exception:
            default_ui = QColor(default_flow)

        # Viewer wires: neutral/utility.
        try:
            default_viewer = QColor(pal.mid().color())
        except Exception:
            default_viewer = QColor(default_flow)

        sock_outline = QColor(pal.windowText().color())
        sock_outline.setAlpha(220)

        # Socket-side labels use ParamSpec labels when they line up with socket names.
        param_labels: dict[str, str] = {}
        try:
            if spec is not None and getattr(spec, "params", None):
                for ps in spec.params or ():  # type: ignore[union-attr]
                    k = str(getattr(ps, "key", "") or "").strip()
                    if not k:
                        continue
                    param_labels[k] = str(getattr(ps, "label", "") or k).strip() or k
        except Exception:
            param_labels = {}

        spec = get_node_spec(self.type_name)
        for sock in sockets:
            is_hl = sock in self._highlight_sockets

            kind = "flow"
            direction = "in"
            if spec is not None and spec.sockets:
                for s in spec.sockets:
                    if s.name == sock:
                        kind = str(getattr(s, "kind", "flow") or "flow")
                        direction = str(getattr(s, "direction", "in") or "in")
                        break

            # Implicit viewer socket present on all nodes.
            if sock == "view":
                kind = "viewer"
                direction = "out"

            base_col = default_flow
            if kind == "data":
                hint = self._data_socket_type_hint(sock)
                if hint:
                    base_col = self._palette_color_for_var_type(pal, hint)
                else:
                    base_col = default_data
            elif kind == "ui":
                base_col = default_ui
            elif kind == "viewer":
                base_col = default_viewer

            fill = QColor(base_col)
            fill.setAlpha(int(fill_alpha))
            outline2 = QColor(sock_outline)
            if is_hl:
                fill.setAlpha(255)
                outline2.setAlpha(255)
            pen = QPen(outline2)
            pen.setWidthF(2.0 if is_hl else 1.0)
            painter.setPen(pen)
            painter.setBrush(QBrush(fill))
            c = self.socket_local_pos(sock)
            painter.drawEllipse(c, socket_r, socket_r)

            # Input labels: always show for visible input sockets (even when unconnected).
            if direction == "in" and sock != "ui":
                label_txt = param_labels.get(sock, sock)
                if label_txt:
                    painter.save()
                    try:
                        font = painter.font()
                        if font.pointSizeF() > 0:
                            font.setPointSizeF(max(6.0, font.pointSizeF() * 0.85))
                        else:
                            font.setPointSize(max(6, int(font.pointSize() * 0.85)))
                        painter.setFont(font)

                        col = QColor(text)
                        col.setAlpha(210)
                        painter.setPen(col)

                        # Place label adjacent to the socket based on where the socket sits.
                        w = 86.0
                        h = 16.0

                        if c.x() < r.left():
                            # Left side: right-aligned.
                            rect = QRectF(
                                c.x() - socket_r - 6.0 - w, c.y() - h * 0.5, w, h
                            )
                            painter.drawText(
                                rect, Qt.AlignVCenter | Qt.AlignRight, label_txt
                            )
                        elif c.x() > r.right():
                            # Right side: left-aligned.
                            rect = QRectF(c.x() + socket_r + 6.0, c.y() - h * 0.5, w, h)
                            painter.drawText(
                                rect, Qt.AlignVCenter | Qt.AlignLeft, label_txt
                            )
                        elif c.y() < r.top():
                            # Top: centered above.
                            rect = QRectF(
                                c.x() - w * 0.5, c.y() - socket_r - 6.0 - h, w, h
                            )
                            painter.drawText(
                                rect, Qt.AlignVCenter | Qt.AlignHCenter, label_txt
                            )
                        else:
                            # Fallback: left-ish.
                            rect = QRectF(
                                c.x() - socket_r - 6.0 - w, c.y() - h * 0.5, w, h
                            )
                            painter.drawText(
                                rect, Qt.AlignVCenter | Qt.AlignRight, label_txt
                            )
                    finally:
                        painter.restore()

    def set_name(self, name: str) -> None:
        self.name = name
        self.update()

    def set_payload(self, payload: dict[str, Any]) -> None:
        self.payload = dict(payload or {})
        self.update()

    def socket_names(self) -> tuple[str, ...]:
        # Boundary sockets are mode-dependent.
        if self.type_name == TYPE_BOUNDARY:
            mode = str(self.payload.get("mode", "start") or "start").strip().lower()
            if mode == "start":
                return ("out",)
            if mode == "end":
                return ("in",)
            return ("in", "out")

        # Property nodes: show only relevant sockets for the selected property,
        # but keep any already-connected sockets visible for back-compat.
        if self.type_name in ("vn.set_property", "util.set_property"):
            spec = get_node_spec(self.type_name)
            if spec is not None and spec.sockets:
                prop = str(self.payload.get("property", "") or "").strip().lower()
                relevant: set[str] = set()
                if self.type_name == "util.set_property":
                    if prop == "ui_scale":
                        relevant = {"scale"}
                    elif prop == "audio":
                        relevant = {"mute", "master", "music"}
                    else:
                        relevant = {"width", "height"}
                else:
                    if prop == "sound":
                        relevant = {"path", "loop", "volume"}
                    else:
                        relevant = {"path", "transition", "transition_ticks"}

                desired: list[str] = []
                for s in spec.sockets:
                    if s.name in ("in", "out") or s.name in relevant:
                        desired.append(s.name)
                for s in sorted(self._connected_socket_names):
                    if s not in desired:
                        desired.append(s)
                return tuple(desired)

        # Prefer schema when available; fall back to a conservative default.
        spec = get_node_spec(self.type_name)
        base: tuple[str, ...]
        if spec is not None and spec.sockets:
            base = tuple(s.name for s in spec.sockets)
        else:
            # Backward-compat fallback.
            if self.type_name == TYPE_START:
                base = ("out",)
            elif self.type_name == TYPE_END:
                base = ("in",)
            elif self.type_name == TYPE_BOUNDARY:
                mode = str(self.payload.get("mode", "start") or "start").strip().lower()
                if mode == "start":
                    base = ("out",)
                elif mode == "end":
                    base = ("in",)
                else:
                    base = ("in", "out")
            else:
                base = ("in", "out")

        # All nodes expose an implicit viewer output socket, except the Head Viewer itself.
        if self.type_name != TYPE_HEAD_VIEWER and "view" not in base:
            base = tuple(list(base) + ["view"])
        return base

    def socket_local_pos(self, socket_name: str) -> QPointF:
        r = self._main_rect()
        cx = r.left() + r.width() * 0.5
        cy = r.top() + r.height() * 0.5

        # Prefer schema-aware placement when available.
        spec = get_node_spec(self.type_name)
        sock_spec = None
        if spec is not None and spec.sockets:
            for s in spec.sockets:
                if s.name == socket_name:
                    sock_spec = s
                    break

        if sock_spec is not None:
            kind = str(getattr(sock_spec, "kind", "flow") or "flow")
            direction = str(getattr(sock_spec, "direction", "in") or "in")

            # Viewer sockets: side handle near the title band.
            if kind == "viewer":
                y = r.top() + self._style.title_height * 0.5
                if direction == "in":
                    return QPointF(r.left() - self._style.socket_offset, y)
                return QPointF(r.right() + self._style.socket_offset, y)

            # Special layout for ui.merge: swap the classic UI side-port with the flow input.
            if self.type_name == TYPE_UI_MERGE:
                if kind == "flow" and socket_name == "in":
                    return QPointF(r.left() - self._style.socket_offset, cy)

            # UI side-port (common for ui.merge): keep the classic left-middle.
            if kind == "ui" and socket_name == "ui" and self.type_name != TYPE_UI_MERGE:
                return QPointF(r.left() - self._style.socket_offset, cy)

            # Flow sockets: for nodes that also have data sockets, use left/right (UE-like).
            if (
                kind == "flow"
                and "data" in self._socket_kinds_present()
                and self.type_name not in ("flow.branch", "vars.branch")
            ):
                same = [
                    s.name
                    for s in (spec.sockets or [])
                    if str(getattr(s, "kind", "flow") or "flow") == "flow"
                    and str(getattr(s, "direction", "") or "") == direction
                ]
                try:
                    idx = same.index(socket_name)
                    count = len(same)
                except Exception:
                    idx = 0
                    count = 1

                # Spread vertically around the title band.
                y0 = r.top() + self._style.title_height * 0.5
                if count > 1:
                    y0 = y0 + (float(idx) - float(count - 1) * 0.5) * 14.0

                if direction == "out":
                    return QPointF(r.right() + self._style.socket_offset, y0)
                return QPointF(r.left() - self._style.socket_offset, y0)

            # Flow/UI sockets: top (in) / bottom (out). If multiple, spread across width.
            if kind in ("flow", "ui"):
                same = [
                    s.name
                    for s in (spec.sockets or [])
                    if str(getattr(s, "kind", "flow") or "flow") == kind
                    and str(getattr(s, "direction", "") or "") == direction
                ]
                try:
                    idx = same.index(socket_name)
                    count = len(same)
                except Exception:
                    idx = 0
                    count = 1

                fx = r.left() + r.width() * float(idx + 1) / float(count + 1)
                if direction == "in":
                    return QPointF(fx, r.top() - self._style.socket_offset)
                return QPointF(fx, r.bottom() + self._style.socket_offset)

            # Data sockets: side handles (inputs on left, outputs on right).
            if kind == "data":
                same = [
                    s.name
                    for s in (spec.sockets or [])
                    if str(getattr(s, "kind", "") or "") == "data"
                    and str(getattr(s, "direction", "") or "") == direction
                ]
                try:
                    idx = same.index(socket_name)
                    count = len(same)
                except Exception:
                    idx = 0
                    count = 1

                body_top = r.top() + self._style.title_height
                body_h = max(1.0, r.height() - self._style.title_height)
                y = body_top + body_h * float(idx + 1) / float(count + 1)
                if direction == "out":
                    return QPointF(r.right() + self._style.socket_offset, y)
                return QPointF(r.left() - self._style.socket_offset, y)

        # Backward-compat fallback for older nodes.
        if socket_name == "in":
            return QPointF(cx, r.top() - self._style.socket_offset)
        if socket_name == "out":
            return QPointF(cx, r.bottom() + self._style.socket_offset)
        if socket_name == "ui":
            return QPointF(r.left() - self._style.socket_offset, cy)
        if socket_name == "view":
            # Implicit viewer output for all nodes.
            # Place it on the right side just below the title band so it doesn't
            # clash with right-side flow outputs on mixed flow+data nodes.
            y = r.top() + self._style.title_height + 12.0
            return QPointF(r.right() + self._style.socket_offset, y)
        return QPointF(r.center())

    def socket_scene_pos(self, socket_name: str) -> QPointF:
        return self.mapToScene(self.socket_local_pos(socket_name))

    def hit_test_socket(
        self,
        scene_pos: QPointF,
        *,
        radius: float = 14.0,
        outside_only: bool = False,
    ) -> str | None:
        p = self.mapFromScene(scene_pos)
        main = self._main_rect()
        for name in self.socket_names():
            if outside_only:
                # Prevent accidental connect-start when the user is trying to drag the node:
                # require the click to be outside the node body (in the socket zone).
                try:
                    if main.contains(p):
                        continue
                except Exception:
                    pass
            d = p - self.socket_local_pos(name)
            if (d.x() * d.x() + d.y() * d.y()) <= radius * radius:
                return name
        return None

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):  # type: ignore[override]
        if change == QGraphicsItem.ItemPositionHasChanged:
            scene = self.scene()
            if scene is not None and hasattr(scene, "on_node_item_moved"):
                try:
                    scene.on_node_item_moved(self)  # type: ignore[attr-defined]
                except Exception:
                    pass
        return super().itemChange(change, value)


class ConnectionItem(QGraphicsItem):
    """Bezier connection between two points. Socket visuals are up to node implementations."""

    def __init__(
        self,
        p0: QPointF,
        p1: QPointF,
        *,
        src_node_id: str | None = None,
        src_socket: str | None = None,
        dst_node_id: str | None = None,
        dst_socket: str | None = None,
        kind: str = "flow",
    ) -> None:
        super().__init__()
        self._p0 = QPointF(p0)
        self._p1 = QPointF(p1)
        self.setZValue(-10)
        self._preview_invalid = False

        # Optional edge metadata (used for interactions like delete/reconnect).
        self.src_node_id: str | None = src_node_id
        self.src_socket: str | None = src_socket
        self.dst_node_id: str | None = dst_node_id
        self.dst_socket: str | None = dst_socket
        self.kind: str = str(kind or "flow")

    def set_preview_invalid(self, invalid: bool) -> None:
        if self._preview_invalid == invalid:
            return
        self._preview_invalid = invalid
        self.update()

    def set_points(self, p0: QPointF, p1: QPointF) -> None:
        self.prepareGeometryChange()
        self._p0 = QPointF(p0)
        self._p1 = QPointF(p1)

    def endpoints(self) -> tuple[QPointF, QPointF]:
        return (QPointF(self._p0), QPointF(self._p1))

    def _path(self) -> QPainterPath:
        # Vertical-ish curves to match top/bottom sockets.
        dy = max(80.0, abs(self._p1.y() - self._p0.y()) * 0.5)
        c0 = QPointF(self._p0.x(), self._p0.y() + dy)
        c1 = QPointF(self._p1.x(), self._p1.y() - dy)
        path = QPainterPath(self._p0)
        path.cubicTo(c0, c1, self._p1)
        return path

    def shape(self) -> QPainterPath:  # type: ignore[override]
        # Provide a wider hit target than the pen width.
        stroker = QPainterPathStroker()
        stroker.setWidth(12.0)
        try:
            stroker.setCapStyle(Qt.RoundCap)
            stroker.setJoinStyle(Qt.RoundJoin)
        except Exception:
            pass
        return stroker.createStroke(self._path())

    def boundingRect(self) -> QRectF:
        return QRectF(self._p0, self._p1).normalized().adjusted(-40, -40, 40, 40)

    def paint(self, painter: QPainter, option, widget=None) -> None:  # type: ignore[override]
        painter.setRenderHint(QPainter.Antialiasing, True)
        pal = QGuiApplication.palette()

        def _luma(c: QColor) -> float:
            r = float(c.red()) / 255.0
            g = float(c.green()) / 255.0
            b = float(c.blue()) / 255.0
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        try:
            is_light = _luma(QColor(pal.base().color())) >= 0.6
        except Exception:
            is_light = False

        # Use palette-derived colors.
        try:
            if self.kind == "data":
                base_color = QColor(pal.link().color())
            elif self.kind == "ui":
                base_color = QColor(pal.linkVisited().color())
            elif self.kind == "viewer":
                base_color = QColor(pal.mid().color())
            else:
                base_color = QColor(pal.windowText().color())
        except Exception:
            base_color = QColor(pal.windowText().color())

        # In light mode, low alpha makes connections too faint.
        base_color.setAlpha(220 if is_light else 170)

        pen = QPen(base_color)
        if self._preview_invalid:
            pen.setStyle(Qt.DashLine)
            pen.setWidthF(3.0)
        else:
            pen.setWidthF(2.0)
            if self.kind == "viewer":
                pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)

        painter.drawPath(self._path())
