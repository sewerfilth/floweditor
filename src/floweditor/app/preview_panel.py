from __future__ import annotations

import copy
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from PySide6.QtCore import QCoreApplication, QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from floweditor.core.nodes import (
    TYPE_HEAD_VIEWER,
    TYPE_SET_AUDIO,
    TYPE_SET_BACKGROUND,
    TYPE_SET_SOUND,
    TYPE_SET_UI_SCALE,
    TYPE_SET_WINDOW,
    TYPE_UTIL_SET_PROPERTY,
    TYPE_VN_SET_PROPERTY,
    default_registry,
)
from floweditor.core.project import FlowProject
from floweditor.core.vars import schema_from_project_settings
from floweditor.runtime.compiler import compile_project
from floweditor.runtime.pygame_view import PygameVNView
from floweditor.runtime.runner import (
    ChoiceAction,
    DialogAction,
    SetAudioAction,
    SetBackgroundAction,
    SetSoundAction,
    SetUIScaleAction,
    SetWindowAction,
    StatusAction,
    VNRunner,
    WidgetAction,
    Action,
)

_LOG = logging.getLogger(__name__)


@dataclass
class _PreviewSnapshot:
    runner_state: object
    runner_vars: dict
    applied_action_count: int
    action_log_count: int


class _PygameOffscreenWorker(QObject):
    frameReady = Signal(object, object)  # QImage, hitboxes
    error = Signal(str)
    ready = Signal()
    stopped = Signal()

    def __init__(self, *, caption: str, enable_audio: bool) -> None:
        super().__init__()
        self._caption = caption
        self._enable_audio = bool(enable_audio)
        self._view: PygameVNView | None = None

    @Slot(object)
    def init(self, size: object) -> None:
        try:
            if not isinstance(size, tuple) or len(size) not in (2, 3):
                size = (640, 360)
            self._view = PygameVNView(
                caption=self._caption,
                enable_audio=self._enable_audio,
                allow_set_mode=False,
            )
            self._view.init_offscreen((max(1, int(size[0])), max(1, int(size[1]))))
            self.ready.emit()
        except Exception as e:
            self.error.emit(str(e))

    @Slot(bool)
    def set_enable_audio(self, enable_audio: bool) -> None:
        self._enable_audio = bool(enable_audio)
        if self._view is not None:
            self._view.set_enable_audio(self._enable_audio)

    @Slot(object)
    def apply_actions(self, actions: object) -> None:
        if self._view is None:
            return
        try:
            if not isinstance(actions, list):
                actions = []
            self._view.apply_actions(actions)
        except Exception:
            _LOG.debug("Offscreen worker failed to apply actions", exc_info=True)

    @Slot(object)
    def resize(self, size: object) -> None:
        if self._view is None:
            return
        try:
            if not isinstance(size, tuple) or len(size) not in (2, 3):
                return
            self._view.resize((max(1, int(size[0])), max(1, int(size[1]))))
        except Exception:
            _LOG.debug("Offscreen worker failed to resize", exc_info=True)

    @Slot(int)
    def scroll_choices(self, delta: int) -> None:
        if self._view is None:
            return
        try:
            self._view.scroll_choices(int(delta))
        except Exception:
            _LOG.debug("Offscreen worker failed to scroll choices", exc_info=True)

    @Slot(str, str, object, bool, bool)
    def render_frame(
        self,
        project_name: str,
        script_name: str,
        node_label: object,
        waiting_for_input: bool,
        waiting_for_choice: bool,
    ) -> None:
        if self._view is None:
            return
        try:
            self._view.render(
                project_name=project_name,
                script_name=script_name,
                node_label=str(node_label) if isinstance(node_label, str) else None,
                waiting_for_input=waiting_for_input,
                waiting_for_choice=waiting_for_choice,
            )

            surf = self._view.get_render_surface()
            if surf is None:
                return
            w, h = surf.get_size()

            # Convert pygame Surface -> QImage.
            pygame = getattr(self._view, "_pygame", None)
            if pygame is None:
                return
            try:
                raw = pygame.image.tostring(surf, "RGBA")
                img = QImage(raw, int(w), int(h), QImage.Format_RGBA8888).copy()
            except Exception:
                raw = pygame.image.tostring(surf, "RGB")
                img = QImage(raw, int(w), int(h), QImage.Format_RGB888).copy()

            hitboxes = self._view.get_choice_hitboxes()
            self.frameReady.emit(img, hitboxes)
        except Exception as e:
            self.error.emit(str(e))

    @Slot()
    def stop(self) -> None:
        try:
            if self._view is not None:
                try:
                    self._view.shutdown()
                except Exception:
                    pass
        finally:
            self._view = None
            self.stopped.emit()


class _EmbeddedPygameWidget(QWidget):
    initRequested = Signal(object)
    applyActionsRequested = Signal(object)
    resizeRequested = Signal(object)
    renderRequested = Signal(str, str, object, bool, bool)
    scrollChoicesRequested = Signal(int)
    stopRequested = Signal()

    def __init__(self, owner: "PreviewPanel") -> None:
        super().__init__(owner)
        self._owner = owner
        self._error: str | None = None
        self._frame: QImage | None = None
        self._choice_hitboxes: list[tuple[int, int, int, int, int]] = []
        self._dpr: float = 1.0

        self._thread: QThread | None = None
        self._worker: _PygameOffscreenWorker | None = None
        self._pending_actions: list[object] = []

        # This widget renders offscreen into a QImage (no SDL window embedding),
        # so we avoid forcing native window handles which can trigger platform
        # warnings about top-level window ownership.

        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(240)

        self._hint = QLabel("(pygame preview)", self)
        self._hint.setAlignment(Qt.AlignCenter)

        # Do not run a continuous tick loop; render only on demand.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._tick)

        app = QCoreApplication.instance()
        if app is not None:
            # Ensure worker thread stops even if widgets are just torn down.
            try:
                app.aboutToQuit.connect(self.shutdown)
            except Exception:
                _LOG.debug(
                    "Failed to connect aboutToQuit -> PreviewPanel shutdown",
                    exc_info=True,
                )

    def request_tick(self, *, delay_ms: int = 0) -> None:
        # Coalesce multiple requests into a single tick.
        if self._timer.isActive():
            return
        self._timer.start(max(0, int(delay_ms)))

    def apply_actions(self, actions: Sequence[object]) -> None:
        if self._error:
            return
        if self._worker is None:
            self._pending_actions.extend(list(actions))
            return
        self.applyActionsRequested.emit(list(actions))

    def reset_view(self) -> None:
        self._frame = None
        self._choice_hitboxes = []
        if self._worker is not None:
            try:
                self._worker.apply_actions([])
            except Exception:
                _LOG.debug("Failed to reset offscreen worker actions", exc_info=True)
        self.update()

    def shutdown(self) -> None:
        self._timer.stop()
        thread = self._thread
        worker = self._worker
        self._thread = None
        self._worker = None

        if thread is None:
            return
        try:
            if worker is not None:
                try:
                    # Stop the view inside its owning thread.
                    self.stopRequested.emit()
                except Exception:
                    _LOG.debug("Failed to emit stopRequested", exc_info=True)
            thread.quit()
            if not thread.wait(2000):
                # Last resort to avoid abort on shutdown.
                thread.terminate()
                thread.wait(2000)
        except Exception:
            _LOG.debug("Failed to shutdown offscreen worker thread", exc_info=True)

    def set_enable_audio(self, enable_audio: bool) -> None:
        if self._worker is not None:
            try:
                self._worker.set_enable_audio(bool(enable_audio))
            except Exception:
                _LOG.debug(
                    "Failed to set enable_audio on offscreen worker", exc_info=True
                )

    def _pixel_size(self) -> tuple[int, int, float]:
        try:
            dpr = float(self.devicePixelRatioF())
        except Exception:
            _LOG.debug(
                "Failed to read devicePixelRatioF; defaulting to 1.0", exc_info=True
            )
            dpr = 1.0
        if dpr <= 0:
            dpr = 1.0
        self._dpr = dpr
        return (max(1, int(self.width() * dpr)), max(1, int(self.height() * dpr)), dpr)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._hint.setGeometry(self.rect())
        if self._worker is not None:
            self.resizeRequested.emit(self._pixel_size())

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._ensure_init()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        # Keep the surface alive; just stop ticking.

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.setFocus(Qt.MouseFocusReason)

        runner = self._owner._runner
        if runner is not None and runner.state.waiting_for_choice:
            try:
                pos = event.position().toPoint()
            except Exception:
                pos = event.pos()
            idx = None
            x, y = int(pos.x()), int(pos.y())
            for ci, bx, by, bw, bh in self._choice_hitboxes:
                if bx <= x <= bx + bw and by <= y <= by + bh:
                    idx = ci
                    break
            if idx is not None:
                self._owner.choose_from_preview(idx)
                event.accept()
                return

        self._owner.advance_from_preview()
        super().mousePressEvent(event)

    def wheelEvent(self, event) -> None:  # noqa: N802
        runner = self._owner._runner
        if (
            runner is not None
            and runner.state.waiting_for_choice
            and self._worker is not None
        ):
            try:
                dy = int(event.angleDelta().y())
            except Exception:
                dy = 0
            if dy:
                # Positive dy is wheel-up.
                delta = -1 if dy > 0 else 1
                self.scrollChoicesRequested.emit(delta)
                self.request_tick(delay_ms=0)
                event.accept()
                return
        super().wheelEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        super().keyPressEvent(event)
        key = event.key()

        runner = self._owner._runner
        if (
            runner is not None
            and runner.state.waiting_for_choice
            and self._worker is not None
        ):
            if key in (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown):
                delta = 0
                if key == Qt.Key_Up:
                    delta = -1
                elif key == Qt.Key_Down:
                    delta = 1
                elif key == Qt.Key_PageUp:
                    delta = -9
                elif key == Qt.Key_PageDown:
                    delta = 9
                if delta:
                    self.scrollChoicesRequested.emit(delta)
                    self.request_tick(delay_ms=0)
                    return

        if key in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self._owner.advance_from_preview()
            return
        if Qt.Key_1 <= key <= Qt.Key_9:
            idx0 = int(key - Qt.Key_1)
            if runner is not None and runner.state.waiting_for_choice:
                base = 0
                if self._choice_hitboxes:
                    try:
                        base = int(min(ci for ci, *_ in self._choice_hitboxes))
                    except Exception:
                        base = 0
                self._owner.choose_from_preview(base + idx0)
            else:
                self._owner.preview_node_hotkey(idx0)
            return

    def _ensure_init(self) -> None:
        if self._error or self._worker is not None:
            return

        # Offscreen rendering avoids SDL window embedding issues.
        self._thread = QThread(self)
        self._worker = _PygameOffscreenWorker(
            caption="Preview", enable_audio=bool(self._owner.preview_enable_audio)
        )
        self._worker.moveToThread(self._thread)

        # Route all worker interactions through queued signal delivery so we never
        # call into pygame from the UI thread.
        self.initRequested.connect(self._worker.init)
        self.applyActionsRequested.connect(self._worker.apply_actions)
        self.resizeRequested.connect(self._worker.resize)
        self.renderRequested.connect(self._worker.render_frame)
        self.scrollChoicesRequested.connect(self._worker.scroll_choices)
        self.stopRequested.connect(self._worker.stop)

        self._worker.frameReady.connect(self._on_frame_ready)
        self._worker.error.connect(self._on_worker_error)
        self._worker.ready.connect(self._on_worker_ready)

        self._thread.started.connect(
            lambda: self.initRequested.emit(self._pixel_size())
        )
        self._thread.start()

    def _tick(self) -> None:
        self._ensure_init()
        if self._error or self._worker is None:
            return

        # Advance any tick-based waits before rendering.
        self._owner.tick_from_preview()

        # If we're currently sleeping, keep ticking at ~60fps until it resolves.
        if (
            self._owner._runner is not None
            and self._owner._runner.state.waiting_for_sleep
        ):
            self.request_tick(delay_ms=16)

        runner = self._owner._runner
        if runner is None:
            self.renderRequested.emit("(no project)", "(no script)", None, False, False)
            return

        script = runner.current_script()
        node = runner.current_node()
        script_name = script.name if script else "(no script)"
        node_label = None
        if node is not None:
            node_label = f"Node: {node.name} ({node.type_name})"

        self.renderRequested.emit(
            self._owner._project.name or "(project)",
            script_name,
            node_label,
            runner.state.waiting_for_input,
            runner.state.waiting_for_choice,
        )

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._frame is None:
            return
        p = QPainter(self)
        try:
            try:
                p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            except Exception:
                pass
            p.drawImage(self.rect(), self._frame)
        finally:
            p.end()

    def _on_frame_ready(self, img: object, hitboxes: object) -> None:
        try:
            if isinstance(hitboxes, list):
                hb = list(hitboxes)
                dpr = float(self._dpr or 1.0)
                if dpr != 1.0:
                    scaled: list[tuple[int, int, int, int, int]] = []
                    for entry in hb:
                        try:
                            ci, bx, by, bw, bh = entry
                            scaled.append(
                                (
                                    int(ci),
                                    int(int(bx) / dpr),
                                    int(int(by) / dpr),
                                    int(int(bw) / dpr),
                                    int(int(bh) / dpr),
                                )
                            )
                        except Exception:
                            continue
                    self._choice_hitboxes = scaled
                else:
                    self._choice_hitboxes = list(hb)
        except Exception:
            self._choice_hitboxes = []
        if isinstance(img, QImage):
            try:
                img.setDevicePixelRatio(float(self._dpr or 1.0))
            except Exception:
                pass
            self._frame = img
            self._hint.hide()
            self.update()

    def _on_worker_ready(self) -> None:
        # Flush any actions enqueued before worker init.
        if self._worker is None:
            return
        if self._pending_actions:
            self._worker.apply_actions(list(self._pending_actions))
            self._pending_actions.clear()
        self.request_tick(delay_ms=0)

    def _on_worker_error(self, msg: str) -> None:
        self._error = str(msg or "unknown error")
        self._hint.setText(
            "Offscreen pygame preview unavailable.\n"
            "Install runtime deps: pip install -e '.[runtime]'\n\n"
            f"Details: {self._error}"
        )
        self._hint.show()
        # Stop the thread on error to avoid repeated callbacks.
        try:
            self.shutdown()
        except Exception:
            _LOG.debug("Failed to shutdown preview worker after error", exc_info=True)


@dataclass
class _PreviewState:
    script_id: str | None = None
    actions: list[str] = field(default_factory=list)


class PreviewPanel(QWidget):
    """Preview panel for stepping through a flow.

    This uses the same runner as the pygame runtime so that semantics match.
    """

    focusNodeRequested = Signal(str)

    def __init__(
        self,
        project: FlowProject,
        *,
        enable_audio: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._project = project
        self._state = _PreviewState()
        self._runner: VNRunner | None = None
        self._project_dir: Path | None = None

        # Node preview hotkeys (1-9): driven by the editor selection.
        self._hotkey_node_ids: list[str] = []
        self._preview_enable_audio = bool(enable_audio)

        self._applied_actions: list[object] = []
        self._history: list[_PreviewSnapshot] = []
        self._history_index: int = -1
        self._max_history = 200

        # Head Viewer state: when active, the panel previews a connected node's
        # presentation without altering runner execution state.
        self._head_viewer_node_id: str | None = None
        self._head_view_target_node_id: str | None = None

        self._play_timer = QTimer(self)
        self._play_timer.setInterval(120)
        self._play_timer.timeout.connect(self._on_play_tick)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        self.title = QLabel("Preview", self)
        layout.addWidget(self.title, 0)

        self._pygame = _EmbeddedPygameWidget(self)
        layout.addWidget(self._pygame, 0)

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)

        self.btn_back = QPushButton("Back", self)
        self.btn_play = QPushButton("Play", self)
        self.btn_play.setCheckable(True)
        self.btn_reset = QPushButton("Reset", self)
        self.btn_step = QPushButton("Next", self)

        controls.addWidget(self.btn_back, 0)
        controls.addWidget(self.btn_play, 0)
        controls.addStretch(1)
        controls.addWidget(self.btn_reset, 0)
        controls.addWidget(self.btn_step, 0)
        layout.addLayout(controls, 0)

        self.choice_combo = QComboBox(self)
        self.btn_choose = QPushButton("Choose", self)
        layout.addWidget(self.choice_combo, 0)
        layout.addWidget(self.btn_choose, 0)
        self.choice_combo.hide()
        self.btn_choose.hide()

        self.status = QLabel("(no script)", self)
        self.status.setWordWrap(True)
        layout.addWidget(self.status, 0)

        self.payload = QTextEdit(self)
        self.payload.setReadOnly(True)
        self.payload.setMinimumHeight(160)
        layout.addWidget(self.payload, 1)

        self.btn_reset.clicked.connect(self.reset)
        self.btn_step.clicked.connect(self.step)
        self.btn_choose.clicked.connect(self.choose_selected)
        self.btn_back.clicked.connect(self.back)
        self.btn_play.toggled.connect(self._on_play_toggled)

        self.refresh()

    @property
    def preview_enable_audio(self) -> bool:
        return bool(self._preview_enable_audio)

    def set_preview_enable_audio(self, enable_audio: bool) -> None:
        enable = bool(enable_audio)
        if enable == self._preview_enable_audio:
            return
        self._preview_enable_audio = enable
        self._pygame.set_enable_audio(enable)

    def set_project_dir(self, project_dir: Path | None) -> None:
        if project_dir == self._project_dir:
            return

        had_activity = self._runner is not None or bool(self._state.actions)
        self._project_dir = project_dir

        # Rebuild runner with the new path context.
        self._runner = None
        self._pygame.reset_view()
        self._applied_actions.clear()
        self._history.clear()
        self._history_index = -1

        # If the user was already previewing and we now know the project dir
        # (e.g. first Save As), restart automatically for parity.
        if had_activity and self._project_dir is not None:
            self.reset()
            return

        self._state.actions.clear()
        self._render()

    def refresh(self) -> None:
        # Recompile on graph edits so parameter changes take effect, but preserve
        # runner state/vars when possible.
        sid = self._project.active_script_id
        if sid != self._state.script_id:
            self._state = _PreviewState(script_id=sid)
            self._runner = None

        if not sid:
            self._render()
            return

        try:
            rt = compile_project(self._project, default_registry())
        except Exception as e:
            # Keep the editor usable even if compilation fails.
            self._runner = None
            self._pygame.reset_view()
            self.status.setText("(preview compile error)")
            self.payload.setPlainText(str(e))
            self._update_controls()
            return
        if self._runner is not None:
            # Hot-swap compiled project so further steps use updated payloads.
            self._runner.update_project(rt)

            # Refresh the currently displayed dialog/widget without replaying effects.
            actions = self._runner.recompute_presentation()
            if actions:
                # Presentation refresh: do not accumulate actions (keep last per channel).
                self._apply_transient_actions(actions)

        # If a Head Viewer is active, refresh its target "screen" too.
        try:
            if self._head_viewer_node_id:
                self._refresh_head_viewer()
        except Exception:
            _LOG.debug("Failed to refresh Head Viewer", exc_info=True)

        self._render()
        self._pygame.request_tick()

        # Refresh may change the shown payload; keep back/controls state up to date.
        self._update_controls()

    def set_preview_hotkey_nodes(self, node_ids: list[str]) -> None:
        # Store as plain strings; focus_to_node validates existence in active script.
        try:
            self._hotkey_node_ids = [str(nid) for nid in (node_ids or [])]
        except Exception:
            self._hotkey_node_ids = []

    def preview_node_hotkey(self, index: int) -> None:
        idx = int(index)
        if idx < 0:
            return
        if idx >= len(self._hotkey_node_ids):
            return
        node_id = self._hotkey_node_ids[idx]
        if not node_id:
            return
        self.focus_to_node(node_id)

    def reset(self) -> None:
        self._stop_playback()
        sid = self._project.active_script_id
        if not sid:
            self._state = _PreviewState(script_id=None)
            self._runner = None
            self._pygame.reset_view()
            self._render()
            return

        try:
            rt = compile_project(self._project, default_registry())
        except Exception as e:
            self._state = _PreviewState(script_id=sid)
            self._runner = None
            self._pygame.reset_view()
            self.status.setText("(preview compile error)")
            self.payload.setPlainText(str(e))
            self._update_controls()
            return
        if sid not in rt.scripts:
            self._state = _PreviewState(script_id=sid)
            self._runner = None
            self._pygame.reset_view()
            self._render()
            return

        schema = schema_from_project_settings(rt.project_settings)
        self._runner = VNRunner(
            rt, project_dir=self._project_dir, variables=schema.defaults
        )
        self._state = _PreviewState(script_id=sid)
        self._pygame.reset_view()
        self._applied_actions.clear()
        self._history.clear()
        self._history_index = -1
        self._append_actions(self._runner.reset(script_id=sid))
        self._append_actions(self._runner.run_until_pause())
        self._render(focus=True)
        self._maybe_push_snapshot()

    def advance_from_preview(self) -> None:
        """Runtime-like input: advance dialog on click/space/enter."""
        sid = self._project.active_script_id
        if not sid:
            return
        if self._runner is None or self._runner.project.active_script != sid:
            self.reset()
            return
        if self._runner.state.waiting_for_sleep:
            self._append_actions(self._runner.tick())
            self._render(focus=True)
            return
        if self._runner.state.waiting_for_input:
            self._append_actions(self._runner.continue_dialog())
            self._append_actions(self._runner.run_until_pause())
            self._render(focus=True)
            self._maybe_push_snapshot()

    def choose_from_preview(self, index: int) -> None:
        sid = self._project.active_script_id
        if not sid:
            return
        if self._runner is None or self._runner.project.active_script != sid:
            self.reset()
            return
        if self._runner.state.waiting_for_sleep:
            self._append_actions(self._runner.tick())
            self._render(focus=True)
            return
        if self._runner.state.waiting_for_choice:
            self._append_actions(self._runner.choose(index))
            self._append_actions(self._runner.run_until_pause())
            self._render(focus=True)
            self._maybe_push_snapshot()

    def focus_to_node(self, node_id: str) -> None:
        """Jump preview execution to a specific node id in the active script."""
        sid = self._project.active_script_id
        if not sid:
            return

        if self._runner is None or self._runner.project.active_script != sid:
            self.reset()
            if self._runner is None:
                return

        script = self._runner.current_script()
        if script is None or node_id not in script.nodes:
            return

        # Head Viewer: do not jump execution; instead preview the connected node's screen.
        if script.nodes[node_id].type_name == TYPE_HEAD_VIEWER:
            self._head_viewer_node_id = node_id
            self._head_view_target_node_id = self._resolve_head_view_target(
                script, node_id
            )
            self._refresh_head_viewer()
            self._render(focus=True)
            return

        # Focusing any other node exits Head Viewer mode.
        self._head_viewer_node_id = None
        self._head_view_target_node_id = None

        self._append_actions([StatusAction(f"Focus: {script.nodes[node_id].name}")])
        self._runner.state.node_id = node_id
        self._runner.state.waiting_for_input = False
        self._append_actions(self._runner.run_until_pause())
        self._render(focus=True)
        self._maybe_push_snapshot()

    def _resolve_head_view_target(
        self, script: object, head_viewer_node_id: str
    ) -> str | None:
        """Return the node id whose implicit `view` port is connected to the Head Viewer."""
        try:
            edges = getattr(script, "edges", [])
        except Exception:
            edges = []

        for e in edges or []:
            try:
                if getattr(e, "kind", "flow") != "viewer":
                    continue
                if str(getattr(e, "dst_node", "") or "") != str(head_viewer_node_id):
                    continue
                if str(getattr(e, "dst_socket", "in") or "in") != "in":
                    continue
                src = str(getattr(e, "src_node", "") or "").strip()
                return src or None
            except Exception:
                continue
        return None

    def _refresh_head_viewer(self) -> None:
        """Recompute and apply the Head Viewer target screen to the embedded preview."""
        if self._runner is None:
            return

        script = self._runner.current_script()
        if script is None:
            return

        head_id = self._head_viewer_node_id
        if not head_id or head_id not in getattr(script, "nodes", {}):
            self._head_viewer_node_id = None
            self._head_view_target_node_id = None
            return

        target = self._head_view_target_node_id
        # Target may have changed with graph edits; resolve fresh if needed.
        if not target or target not in getattr(script, "nodes", {}):
            target = self._resolve_head_view_target(script, head_id)
            self._head_view_target_node_id = target

        if not target or target not in getattr(script, "nodes", {}):
            # Clear the embedded view so it's obvious nothing is connected.
            self._pygame.reset_view()
            self._append_actions([StatusAction("Head Viewer: connect a node to View")])
            return

        # Compute the presentation actions for the target node without mutating execution.
        try:
            prev_state = copy.deepcopy(self._runner.state)
        except Exception:
            prev_state = None

        try:
            self._runner.state.node_id = target
            self._runner.state.waiting_for_input = False
            self._runner.state.waiting_for_choice = False

            # Head mode (dev-only): do NOT run from Start. Instead, seek upstream
            # setters that influence the screen (bg/sound/settings), then apply the
            # target node's current presentation.
            actions: list[object] = []
            try:
                sought = self._seek_head_presentation_nodes(script, target)
                if sought.get("window"):
                    a = self._preview_action_from_node_payload(
                        script, sought["window"], channel="window"
                    )
                    if a is not None:
                        actions.append(a)
                if sought.get("ui_scale"):
                    a = self._preview_action_from_node_payload(
                        script, sought["ui_scale"], channel="ui_scale"
                    )
                    if a is not None:
                        actions.append(a)
                if sought.get("audio"):
                    a = self._preview_action_from_node_payload(
                        script, sought["audio"], channel="audio"
                    )
                    if a is not None:
                        actions.append(a)
                if sought.get("bg"):
                    a = self._preview_action_from_node_payload(
                        script, sought["bg"], channel="bg"
                    )
                    if a is not None:
                        actions.append(a)
                if sought.get("sound"):
                    a = self._preview_action_from_node_payload(
                        script, sought["sound"], channel="sound"
                    )
                    if a is not None:
                        actions.append(a)
            except Exception:
                _LOG.debug(
                    "Head Viewer failed to seek upstream presentation nodes",
                    exc_info=True,
                )

            actions.extend(self._runner.recompute_presentation())

            self._pygame.reset_view()
            if actions:
                # Avoid concatenation: only last dialog/bg/sound/settings apply.
                reduced = self._reduce_presentation_actions(list(actions))
                if reduced:
                    self._pygame.apply_actions(reduced)

            # Keep a short breadcrumb in the action log, but avoid spam by
            # appending only if it differs from the last line.
            try:
                name = getattr(getattr(script, "nodes", {}).get(target), "name", "")
            except Exception:
                name = ""
            msg = f"Head Viewer → {name or target}"
            if not self._state.actions or self._state.actions[-1] != msg:
                self._append_actions([StatusAction(msg)], store_actions=False)
        finally:
            if prev_state is not None:
                try:
                    self._runner.state = prev_state
                except Exception:
                    _LOG.debug(
                        "Failed to restore runner state after Head Viewer recompute",
                        exc_info=True,
                    )

    def show_node_head_preview(self, node_id: str) -> None:
        """Public: render the compiled UI presentation for an arbitrary node id

        This computes the same presentation as Head Viewer but does not require
        a `flow.head_viewer` node to exist; useful for ad-hoc previews of
        `ui.widget`/`ui.merge` nodes.
        """
        if self._runner is None:
            return

        script = self._runner.current_script()
        if script is None:
            return

        target = str(node_id or "").strip()
        if not target or target not in getattr(script, "nodes", {}):
            return

        try:
            prev_state = copy.deepcopy(self._runner.state)
        except Exception:
            prev_state = None

        try:
            self._runner.state.node_id = target
            self._runner.state.waiting_for_input = False
            self._runner.state.waiting_for_choice = False

            actions: list[object] = []
            try:
                sought = self._seek_head_presentation_nodes(script, target)
                if sought.get("window"):
                    a = self._preview_action_from_node_payload(
                        script, sought["window"], channel="window"
                    )
                    if a is not None:
                        actions.append(a)
                if sought.get("ui_scale"):
                    a = self._preview_action_from_node_payload(
                        script, sought["ui_scale"], channel="ui_scale"
                    )
                    if a is not None:
                        actions.append(a)
                if sought.get("audio"):
                    a = self._preview_action_from_node_payload(
                        script, sought["audio"], channel="audio"
                    )
                    if a is not None:
                        actions.append(a)
                if sought.get("bg"):
                    a = self._preview_action_from_node_payload(
                        script, sought["bg"], channel="bg"
                    )
                    if a is not None:
                        actions.append(a)
                if sought.get("sound"):
                    a = self._preview_action_from_node_payload(
                        script, sought["sound"], channel="sound"
                    )
                    if a is not None:
                        actions.append(a)
            except Exception:
                _LOG.debug(
                    "Head Viewer failed to seek upstream presentation nodes",
                    exc_info=True,
                )

            actions.extend(self._runner.recompute_presentation())

            self._pygame.reset_view()
            if actions:
                reduced = self._reduce_presentation_actions(list(actions))
                if reduced:
                    self._pygame.apply_actions(reduced)

            try:
                name = getattr(getattr(script, "nodes", {}).get(target), "name", "")
            except Exception:
                name = ""
            msg = f"Head Viewer → {name or target}"
            self._append_actions([StatusAction(msg)], store_actions=False)
        finally:
            if prev_state is not None:
                try:
                    self._runner.state = prev_state
                except Exception:
                    _LOG.debug(
                        "Failed to restore runner state after Head Viewer recompute",
                        exc_info=True,
                    )

    def _seek_head_presentation_nodes(
        self, script: object, target_node_id: str
    ) -> dict[str, str]:
        """Seek upstream presentation setters for head-mode rendering.

        This is intentionally NOT a full execution; it's a closest-predecessor
        search on flow edges.
        """

        nodes = getattr(script, "nodes", {}) or {}
        edges = getattr(script, "edges", []) or []

        incoming: dict[str, list[str]] = {}
        for e in edges:
            try:
                if str(getattr(e, "kind", "flow") or "flow") != "flow":
                    continue
                dst = str(getattr(e, "dst_node", "") or "").strip()
                src = str(getattr(e, "src_node", "") or "").strip()
                if not dst or not src:
                    continue
                incoming.setdefault(dst, []).append(src)
            except Exception:
                continue

        # Channel -> node id. First hit wins (BFS => closest upstream).
        found: dict[str, str] = {}

        def _classify_channel(type_name: str, payload: dict) -> str | None:
            tn = str(type_name or "").strip().lower()
            if tn == str(TYPE_SET_BACKGROUND):
                return "bg"
            if tn == str(TYPE_SET_SOUND):
                return "sound"
            if tn == str(TYPE_SET_WINDOW):
                return "window"
            if tn == str(TYPE_SET_UI_SCALE):
                return "ui_scale"
            if tn == str(TYPE_SET_AUDIO):
                return "audio"

            # Back-compat indirection nodes.
            if tn == str(TYPE_VN_SET_PROPERTY):
                prop = (
                    str((payload or {}).get("property", "background") or "background")
                    .strip()
                    .lower()
                )
                if prop == "background":
                    return "bg"
                if prop == "sound":
                    return "sound"
            if tn == str(TYPE_UTIL_SET_PROPERTY):
                prop = (
                    str((payload or {}).get("property", "window") or "window")
                    .strip()
                    .lower()
                )
                if prop == "window":
                    return "window"
                if prop == "ui_scale":
                    return "ui_scale"
                if prop == "audio":
                    return "audio"

            return None

        want = {"bg", "sound", "window", "ui_scale", "audio"}
        q: list[str] = [str(target_node_id)]
        visited: set[str] = set()

        while q and (want - set(found.keys())):
            nid = q.pop(0)
            if nid in visited:
                continue
            visited.add(nid)
            node = nodes.get(nid)
            if node is not None:
                try:
                    ch = _classify_channel(
                        getattr(node, "type_name", ""),
                        getattr(node, "payload", {}) or {},
                    )
                    if ch and ch not in found:
                        found[ch] = nid
                except Exception:
                    pass

            for prev in incoming.get(nid, []):
                if prev not in visited:
                    q.append(prev)

            # Hard cap to avoid pathological graphs.
            if len(visited) > 4000:
                break

        return found

    def _preview_action_from_node_payload(
        self, script: object, node_id: str, *, channel: str
    ) -> object | None:
        """Build a presentation action from a known setter node without running it."""

        if self._runner is None:
            return None

        nodes = getattr(script, "nodes", {}) or {}
        node = nodes.get(str(node_id))
        if node is None:
            return None

        payload = dict(getattr(node, "payload", {}) or {})
        tn = str(getattr(node, "type_name", "") or "").strip().lower()
        ch = str(channel or "").strip().lower()

        # Resolve indirection types.
        if tn == str(TYPE_VN_SET_PROPERTY):
            prop = (
                str(payload.get("property", "background") or "background")
                .strip()
                .lower()
            )
            if prop == "background":
                tn = str(TYPE_SET_BACKGROUND)
            elif prop == "sound":
                tn = str(TYPE_SET_SOUND)
        if tn == str(TYPE_UTIL_SET_PROPERTY):
            prop = str(payload.get("property", "window") or "window").strip().lower()
            if prop == "window":
                tn = str(TYPE_SET_WINDOW)
            elif prop == "ui_scale":
                tn = str(TYPE_SET_UI_SCALE)
            elif prop == "audio":
                tn = str(TYPE_SET_AUDIO)

        if ch == "bg" and tn == str(TYPE_SET_BACKGROUND):
            try:
                p = self._runner._resolve_asset_path(payload)  # type: ignore[attr-defined]
            except Exception:
                p = None
            return SetBackgroundAction(p)

        if ch == "sound" and tn == str(TYPE_SET_SOUND):
            try:
                p = self._runner._resolve_asset_path(payload)  # type: ignore[attr-defined]
            except Exception:
                p = None
            loop = bool(payload.get("loop", False))
            try:
                volume = float(payload.get("volume", 1.0))
            except Exception:
                volume = 1.0
            volume = max(0.0, min(1.0, volume))
            return SetSoundAction(p, loop=loop, volume=volume)

        if ch == "window" and tn == str(TYPE_SET_WINDOW):
            width: int | None = None
            height: int | None = None
            try:
                w = int(float(payload.get("width", 0) or 0))
                if w > 0:
                    width = w
            except Exception:
                width = None
            try:
                h = int(float(payload.get("height", 0) or 0))
                if h > 0:
                    height = h
            except Exception:
                height = None
            return SetWindowAction(width=width, height=height)

        if ch == "ui_scale" and tn == str(TYPE_SET_UI_SCALE):
            try:
                scale = float(payload.get("scale", 1.0))
            except Exception:
                scale = 1.0
            scale = max(0.5, min(3.0, scale))
            return SetUIScaleAction(scale=scale)

        if ch == "audio" and tn == str(TYPE_SET_AUDIO):
            mute = bool(payload.get("mute", False))
            try:
                master = float(payload.get("master", 1.0))
            except Exception:
                master = 1.0
            try:
                music = float(payload.get("music", 1.0))
            except Exception:
                music = 1.0
            master = max(0.0, min(1.0, master))
            music = max(0.0, min(1.0, music))
            return SetAudioAction(mute=mute, master=master, music=music)

        return None

    def step(self) -> None:
        self._stop_playback()
        sid = self._project.active_script_id
        if not sid:
            return

        if self._runner is None or self._runner.project.active_script != sid:
            # Recompile/reset if runner isn't ready or script changed.
            self.reset()
            return

        if self._runner.state.waiting_for_sleep:
            self._append_actions(self._runner.tick())
            self._render(focus=True)
            return

        if self._runner.state.waiting_for_choice:
            # Deterministic default if user hits Step: pick the first available option.
            self._append_actions(self._runner.choose(0))
        if self._runner.state.waiting_for_input:
            self._append_actions(self._runner.continue_dialog())
        self._append_actions(self._runner.run_until_pause())
        self._render(focus=True)
        self._maybe_push_snapshot()

    def choose_selected(self) -> None:
        self._stop_playback()
        if self._runner is None:
            return
        if not self._runner.state.waiting_for_choice:
            return
        idx = int(self.choice_combo.currentIndex())
        if idx < 0:
            return
        self._append_actions(self._runner.choose(idx))
        self._append_actions(self._runner.run_until_pause())
        self._render(focus=True)
        self._maybe_push_snapshot()

    def tick_from_preview(self) -> None:
        """Called by the embedded pygame widget on each preview tick."""
        if self._runner is None:
            return
        if self._runner.state.waiting_for_sleep:
            was_sleep = True
            self._append_actions(self._runner.tick())
            # Keep UI labels/payload in sync as time advances.
            self._render(schedule_tick=False)
            # If sleep ended on this tick, capture a snapshot at the new pause point.
            if was_sleep and not self._runner.state.waiting_for_sleep:
                self._maybe_push_snapshot()
        self._update_controls()

    def back(self) -> None:
        self._stop_playback()
        if self._history_index <= 0:
            return
        self._history_index -= 1
        snap = self._history[self._history_index]
        self._restore_snapshot(snap)

    def _restore_snapshot(self, snap: _PreviewSnapshot) -> None:
        if self._runner is None:
            return
        # Restore runner state/vars.
        try:
            self._runner.state = copy.deepcopy(snap.runner_state)  # type: ignore[assignment]
            rv = dict(snap.runner_vars)
            if "__globals__" in rv or "__locals_by_script__" in rv:
                g = rv.get("__globals__")
                locals_map = rv.get("__locals_by_script__")
                if isinstance(g, dict):
                    setattr(self._runner, "_globals", dict(g))
                if isinstance(locals_map, dict):
                    setattr(
                        self._runner,
                        "_locals_by_script",
                        {
                            str(k): dict(v)
                            for k, v in (locals_map or {}).items()
                            if isinstance(k, str) and isinstance(v, dict)
                        },
                    )
                # Keep helper cache in sync if present.
                try:
                    lbs = getattr(self._runner, "_locals_by_script", {})
                    if isinstance(lbs, dict):
                        setattr(
                            self._runner,
                            "_local_keys_by_script",
                            {
                                sid: set(d.keys())
                                for sid, d in lbs.items()
                                if isinstance(sid, str) and isinstance(d, dict)
                            },
                        )
                except Exception:
                    _LOG.debug(
                        "Failed to rebuild runner local_keys_by_script cache",
                        exc_info=True,
                    )
            else:
                # Legacy snapshots.
                self._runner._vars = dict(rv)  # type: ignore[attr-defined]
        except Exception:
            _LOG.debug("Failed to restore preview snapshot", exc_info=True)
            return

        action_count = max(0, int(snap.applied_action_count))
        log_count = max(0, int(snap.action_log_count))
        self._applied_actions = list(self._applied_actions[:action_count])
        self._state.actions = list(self._state.actions[:log_count])

        # Rebuild view state by replaying actions.
        self._pygame.reset_view()
        if self._applied_actions:
            self._pygame.apply_actions(list(self._applied_actions))

        # Recompute current presentation after restore (non-mutating, do not accumulate).
        try:
            actions = self._runner.recompute_presentation()
            if actions:
                self._apply_transient_actions(actions)
        except Exception:
            _LOG.debug(
                "Failed to recompute presentation after snapshot restore", exc_info=True
            )

        self._render(focus=True)
        self._update_controls()

    def _maybe_push_snapshot(self) -> None:
        if self._runner is None:
            return
        # Only snapshot at stable "pause" points.
        if not (
            self._runner.state.waiting_for_input
            or self._runner.state.waiting_for_choice
            or self._runner.state.node_id is None
        ):
            return

        try:
            rv: dict[str, Any]
            g = getattr(self._runner, "_globals", None)
            locals_map = getattr(self._runner, "_locals_by_script", None)
            if isinstance(g, dict) or isinstance(locals_map, dict):
                rv = {
                    "__globals__": dict(g) if isinstance(g, dict) else {},
                    "__locals_by_script__": (
                        {
                            str(k): dict(v)
                            for k, v in (locals_map or {}).items()
                            if isinstance(k, str) and isinstance(v, dict)
                        }
                        if isinstance(locals_map, dict)
                        else {}
                    ),
                }
            else:
                rv = dict(getattr(self._runner, "_vars", {}))
            snap = _PreviewSnapshot(
                runner_state=copy.deepcopy(self._runner.state),
                runner_vars=rv,
                applied_action_count=len(self._applied_actions),
                action_log_count=len(self._state.actions),
            )
        except Exception:
            return

        # If we went back then moved forward, truncate redo branch.
        if 0 <= self._history_index < len(self._history) - 1:
            self._history = self._history[: self._history_index + 1]

        self._history.append(snap)
        if len(self._history) > int(self._max_history):
            # Keep history bounded. We don't attempt to trim action lists because
            # we reconstruct the view by replaying from the beginning.
            drop = len(self._history) - int(self._max_history)
            if drop > 0:
                self._history = self._history[drop:]
                self._history_index = max(-1, self._history_index - drop)
        self._history_index = len(self._history) - 1
        self._update_controls()

    def _on_play_toggled(self, checked: bool) -> None:
        if checked:
            self._play_timer.start()
        else:
            self._play_timer.stop()
        self._update_controls()

    def _stop_playback(self) -> None:
        if self.btn_play.isChecked():
            self.btn_play.blockSignals(True)
            try:
                self.btn_play.setChecked(False)
            finally:
                self.btn_play.blockSignals(False)
        self._play_timer.stop()
        self._update_controls()

    def _on_play_tick(self) -> None:
        # Play advances dialogs automatically, but stops on choices.
        sid = self._project.active_script_id
        if not sid:
            self._stop_playback()
            return

        if self._runner is None or self._runner.project.active_script != sid:
            self.reset()
            return

        if self._runner.state.waiting_for_sleep:
            # The embedded widget will keep ticking during sleep; just request redraw.
            self._pygame.request_tick(delay_ms=0)
            return

        if self._runner.state.waiting_for_choice:
            self._stop_playback()
            return

        if self._runner.state.waiting_for_input:
            self._append_actions(self._runner.continue_dialog())
            self._append_actions(self._runner.run_until_pause())
            self._render(focus=False)
            self._maybe_push_snapshot()
            return

        self._append_actions(self._runner.run_until_pause())
        self._render(focus=False)
        self._maybe_push_snapshot()

    def _update_controls(self) -> None:
        can_back = self._history_index > 0
        self.btn_back.setEnabled(bool(can_back))
        # Disable play when preview not started.
        self.btn_play.setEnabled(self._runner is not None)
        self.btn_play.setText("Pause" if self.btn_play.isChecked() else "Play")

    def _render(self, *, focus: bool = False, schedule_tick: bool = True) -> None:
        sid = self._state.script_id
        if not sid:
            self.status.setText("(no active script)")
            self.payload.setPlainText("")
            return

        if self._runner is None:
            self.status.setText("(preview not started)")
            self.payload.setPlainText("")
            return

        script = self._runner.current_script()
        node = self._runner.current_node()

        # If Head Viewer is active, display its target node instead of execution node.
        if (
            script is not None
            and self._head_viewer_node_id
            and self._head_view_target_node_id
        ):
            try:
                tgt = self._head_view_target_node_id
                node2 = getattr(script, "nodes", {}).get(tgt)
                if node2 is not None:
                    node = node2
            except Exception:
                _LOG.debug(
                    "Failed to resolve Head Viewer target node for UI display",
                    exc_info=True,
                )

        if script is None:
            self.status.setText("(no script)")
            self.payload.setPlainText("\n".join(self._state.actions[-200:]))
            return

        if node is None:
            self.status.setText(f"Script: {script.name} — (finished)")
            self.payload.setPlainText("\n".join(self._state.actions[-200:]))
            self.choice_combo.hide()
            self.btn_choose.hide()
            return

        # Head Viewer mode: hide choice controls (we're not actually running).
        if self._head_viewer_node_id:
            self.choice_combo.hide()
            self.btn_choose.hide()
            self.status.setText(
                f"Script: {script.name}\nHead Viewer: {node.name} ({node.type_name})"
            )
        else:
            if self._runner.state.waiting_for_choice:
                wait = " (choose)"
            elif self._runner.state.waiting_for_input:
                wait = " (waiting)"
            else:
                wait = ""
            self.status.setText(
                f"Script: {script.name}\nNode: {node.name} ({node.type_name}){wait}"
            )

        if (
            (not self._head_viewer_node_id)
            and self._runner.state.waiting_for_choice
            and self._runner.state.choice_options
        ):
            self.choice_combo.blockSignals(True)
            try:
                self.choice_combo.clear()
                for opt in self._runner.state.choice_options:
                    self.choice_combo.addItem(opt)
            finally:
                self.choice_combo.blockSignals(False)
            self.choice_combo.show()
            self.btn_choose.show()
        elif not self._head_viewer_node_id:
            self.choice_combo.hide()
            self.btn_choose.hide()

        node_payload = ""
        try:
            node_payload = json.dumps(node.payload, indent=2, sort_keys=True)
        except Exception:
            node_payload = str(node.payload)

        action_log = "\n".join(self._state.actions[-200:])
        self.payload.setPlainText(
            "\n".join(
                [
                    "Actions:",
                    action_log or "(none)",
                    "",
                    "Payload:",
                    node_payload,
                ]
            )
        )

        if focus:
            self.focusNodeRequested.emit(node.id)
        # Redraw the embedded preview on updates.
        if schedule_tick:
            self._pygame.request_tick()

    def _append_actions(
        self,
        actions: Sequence[object],
        *,
        log_actions: bool = True,
        store_actions: bool = True,
    ) -> None:
        if not actions:
            return

        # Only "real" execution actions should fork history.
        # Transient presentation updates (recompute_presentation/head viewer) must not.
        if store_actions:
            # If we went Back and then take a new action, fork history.
            if 0 <= self._history_index < len(self._history) - 1:
                base = self._history[self._history_index]
                self._history = self._history[: self._history_index + 1]
                self._applied_actions = list(
                    self._applied_actions[: base.applied_action_count]
                )
                self._state.actions = list(self._state.actions[: base.action_log_count])

        self._pygame.apply_actions(list(actions))
        if store_actions:
            # type: ignore[assignment]
            self._applied_actions.extend(list(actions))
        if not log_actions:
            return
        for a in actions:
            if isinstance(a, DialogAction):
                s = (
                    f"Dialog: {a.speaker}: {a.text}"
                    if a.speaker
                    else f"Dialog: {a.text}"
                )
            elif isinstance(a, ChoiceAction):
                opts = " | ".join([f"{i+1}:{t}" for i, t in enumerate(a.options)])
                base = (
                    f"Choice: {a.speaker}: {a.text}"
                    if a.speaker
                    else f"Choice: {a.text}"
                )
                s = f"{base}\n  {opts}" if opts else base
            elif isinstance(a, SetBackgroundAction):
                if getattr(a, "crossfade_t", None) is not None:
                    try:
                        t = float(getattr(a, "crossfade_t"))
                    except Exception:
                        t = 0.0
                    p = a.path.as_posix() if a.path else "(none)"
                    s = f"Background: {p} (crossfade {t:.2f})"
                else:
                    s = (
                        f"Background: {a.path.as_posix()}"
                        if a.path
                        else "Background: (none)"
                    )
            elif isinstance(a, SetSoundAction):
                p = a.path.as_posix() if a.path else "(none)"
                s = f"Sound: {p} loop={a.loop} volume={a.volume:.2f}"
            elif isinstance(a, StatusAction):
                s = a.message
            else:
                s = str(a)
            self._state.actions.append(s)

    def _reduce_presentation_actions(self, actions: list[object]) -> list[object]:
        """Canonicalize a screen update for head-mode / hot-reload.

        Default behavior is "last wins" per presentation channel, so we don't
        concatenate dialog/choice/widget, background, sound, or settings when the
        preview refreshes repeatedly.

        Unknown actions pass through unchanged.
        """

        if not actions:
            return []

        def _channel(a: object) -> str | None:
            if isinstance(a, SetBackgroundAction):
                return "bg"
            if isinstance(a, SetSoundAction):
                return "sound"
            if isinstance(a, (DialogAction, ChoiceAction, WidgetAction)):
                return "dialog"
            if isinstance(a, SetWindowAction):
                return "window"
            if isinstance(a, SetUIScaleAction):
                return "ui_scale"
            if isinstance(a, SetAudioAction):
                return "audio"
            return None

        # Channel -> allow concatenation
        allow_concat: dict[str, bool] = {
            "bg": False,
            "sound": False,
            "dialog": False,
            "window": False,
            "ui_scale": False,
            "audio": False,
        }

        last_idx: dict[str, int] = {}
        for i, a in enumerate(actions):
            ch = _channel(a)
            if ch is None:
                continue
            if not allow_concat.get(ch, True):
                last_idx[ch] = i

        out: list[object] = []
        for i, a in enumerate(actions):
            ch = _channel(a)
            if ch is None:
                out.append(a)
                continue
            if allow_concat.get(ch, True):
                out.append(a)
                continue
            if last_idx.get(ch) == i:
                out.append(a)
        return out

    def _apply_transient_actions(self, actions: Sequence[object]) -> None:
        """Apply presentation actions without storing them into history."""
        reduced = self._reduce_presentation_actions(list(actions or []))
        if not reduced:
            return
        # Apply to embedded view but do not store/replay; these are derived.
        self._append_actions(reduced, log_actions=False, store_actions=False)

    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self._pygame.shutdown()
        finally:
            super().closeEvent(event)
