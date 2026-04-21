from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from floweditor.runtime.runner import (
    ChoiceAction,
    DialogAction,
    SetAudioAction,
    SetBackgroundAction,
    SetSoundAction,
    SetUIScaleAction,
    SetWindowAction,
    StatusAction,
    WidgetAction,
)

_LOG = logging.getLogger(__name__)


_IMG_FAIL = object()


@dataclass
class PygameVNViewState:
    bg_path: Path | None = None
    dialog_speaker: str = ""
    dialog_text: str = ""
    choice_options: list[str] = None  # type: ignore[assignment]
    choice_scroll: int = 0
    # Each item: (index, x, y, w, h) in view/screen coordinates.
    choice_hitboxes: list[tuple[int, int, int, int, int]] = field(default_factory=list)
    widget_title: str = ""
    widget_spec: dict | None = None

    def __post_init__(self) -> None:
        if self.choice_options is None:
            self.choice_options = []


class PygameVNView:
    """Small pygame renderer for VN preview/runtime.

    This is intentionally minimal: it renders a background, a status overlay,
    and a dialog/choice box.

    It is stateful (keeps currently shown background/dialog/choices) and is
    updated via applying runner Actions.
    """

    def __init__(
        self,
        *,
        caption: str = "flowruntime",
        enable_audio: bool = True,
        allow_set_mode: bool = True,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self._caption = caption
        self._enable_audio = enable_audio
        self._allow_set_mode = allow_set_mode
        self._log = log

        self._pygame = None
        self._screen = None
        self._surface = None
        self._font = None
        self._font_title = None
        self._bg_surface = None
        self._bg_surface_from = None
        self._bg_surface_to = None
        self._bg_crossfade_from_path: Path | None = None
        self._bg_crossfade_to_path: Path | None = None
        self._bg_crossfade_t: float | None = None
        self._img_cache: dict[str, object] = {}
        self._state = PygameVNViewState()
        self._ui_scale = 1.0
        self._master_volume = 1.0
        self._music_volume = 1.0
        self._mute = False

    def hit_test_choice(self, x: int, y: int) -> Optional[int]:
        """Return 0-based choice index for a click position, if any."""
        for idx, bx, by, bw, bh in self._state.choice_hitboxes:
            if bx <= x <= bx + bw and by <= y <= by + bh:
                return idx
        return None

    def scroll_choices(self, delta: int) -> None:
        if not delta:
            return
        try:
            nopt = len(self._state.choice_options or [])
        except Exception:
            nopt = 0
        max_vis = 9
        max_scroll = max(0, nopt - max_vis)
        cur = int(getattr(self._state, "choice_scroll", 0) or 0)
        nxt = max(0, min(max_scroll, cur + int(delta)))
        self._state.choice_scroll = nxt

    @property
    def is_initialized(self) -> bool:
        return self._screen is not None or self._surface is not None

    def get_render_surface(self):
        """Return the underlying pygame Surface used for rendering."""
        return self._screen if self._screen is not None else self._surface

    def get_choice_hitboxes(self) -> list[tuple[int, int, int, int, int]]:
        return list(self._state.choice_hitboxes)

    def init_offscreen(self, size: tuple[int, int]) -> None:
        """Initialize an offscreen renderer (no SDL window).

        This is used for embedding inside Qt widgets without creating a pygame
        window, which can be unreliable on some platforms.
        """
        if self._screen is not None or self._surface is not None:
            return

        try:
            import pygame  # type: ignore
        except Exception as e:
            raise RuntimeError(f"pygame import failed: {e}")

        self._pygame = pygame
        try:
            # Avoid initializing display/windowing for offscreen rendering.
            pygame.font.init()
        except Exception:
            _LOG.debug("pygame.font.init failed (offscreen)", exc_info=True)

        if self._enable_audio:
            try:
                pygame.mixer.init()
            except Exception:
                _LOG.debug("pygame.mixer.init failed (offscreen)", exc_info=True)

        w, h = max(1, int(size[0])), max(1, int(size[1]))
        try:
            self._surface = pygame.Surface(
                (w, h), flags=getattr(pygame, "SRCALPHA", 0), depth=32
            )
        except Exception:
            _LOG.debug(
                "pygame.Surface creation failed; retrying without alpha/depth",
                exc_info=True,
            )
            self._surface = pygame.Surface((w, h))

        self._rebuild_fonts()
        self._reload_background()

    def init_display(
        self, size: tuple[int, int], *, window_id: int | None = None
    ) -> None:
        if self._screen is not None or self._surface is not None:
            return

        prev_sdl_windowid = os.environ.get("SDL_WINDOWID")
        if window_id is not None:
            # SDL2 embedding uses SDL_CreateWindowFrom under the hood.
            # Many environments expect SDL_WINDOWID set before display init.
            os.environ["SDL_WINDOWID"] = str(int(window_id))

        try:
            import pygame  # type: ignore
        except Exception as e:
            raise RuntimeError(f"pygame import failed: {e}")

        self._pygame = pygame
        pygame.init()

        if self._enable_audio:
            try:
                pygame.mixer.init()
            except Exception:
                # Best-effort audio.
                _LOG.debug("pygame.mixer.init failed (display)", exc_info=True)

        pygame.display.set_caption(self._caption)

        # Use explicit non-fullscreen flags. When embedding fails (notably on macOS),
        # pygame/SDL can create a top-level fullscreen(-desktop) window; detect and
        # fall back to a normal windowed display mode.
        flags = 0
        if window_id is None and self._allow_set_mode:
            flags |= getattr(pygame, "RESIZABLE", 0)
        if window_id is not None:
            flags |= getattr(pygame, "NOFRAME", 0)

        try:
            self._screen = pygame.display.set_mode(size, flags)
        except Exception:
            # Last resort: try without flags.
            self._screen = pygame.display.set_mode(size)

        if window_id is not None:
            try:
                win_w, win_h = (0, 0)
                if hasattr(pygame.display, "get_window_size"):
                    win_w, win_h = pygame.display.get_window_size()
                else:
                    win_w, win_h = self._screen.get_size()

                req_w, req_h = int(size[0]), int(size[1])
                info = pygame.display.Info()
                disp_w = int(getattr(info, "current_w", 0) or 0)
                disp_h = int(getattr(info, "current_h", 0) or 0)

                looks_fullscreen = False
                if disp_w and disp_h and req_w and req_h:
                    if (
                        win_w >= disp_w
                        and win_h >= disp_h
                        and (req_w < disp_w or req_h < disp_h)
                    ):
                        looks_fullscreen = True
                if (
                    req_w
                    and req_h
                    and (win_w > int(req_w * 1.25) or win_h > int(req_h * 1.25))
                ):
                    looks_fullscreen = True

                if looks_fullscreen:
                    self._log_line(
                        "embedded pygame display appears fullscreen; falling back to a normal window"  # noqa: E501
                    )
                    try:
                        os.environ.pop("SDL_WINDOWID", None)
                    except Exception:
                        pass
                    # Recreate in a normal windowed mode.
                    flags2 = (
                        getattr(pygame, "RESIZABLE", 0) if self._allow_set_mode else 0
                    )
                    self._screen = pygame.display.set_mode(
                        (max(1, req_w), max(1, req_h)), flags2
                    )
            except Exception:
                # Best-effort; keep whatever display we got.
                pass

        # Restore SDL_WINDOWID so embedding doesn't leak into future display inits.
        if prev_sdl_windowid is None:
            try:
                os.environ.pop("SDL_WINDOWID", None)
            except Exception:
                pass
        else:
            os.environ["SDL_WINDOWID"] = prev_sdl_windowid

        self._rebuild_fonts()

        self._reload_background()

    def set_enable_audio(self, enable_audio: bool) -> None:
        enable = bool(enable_audio)
        if enable == self._enable_audio:
            return

        self._enable_audio = enable
        if self._pygame is None:
            return

        if self._enable_audio:
            try:
                self._pygame.mixer.init()
            except Exception:
                # Best-effort audio.
                _LOG.debug("pygame.mixer.init failed (toggle enable)", exc_info=True)
            self._apply_music_volume()
        else:
            try:
                self._pygame.mixer.music.stop()
            except Exception:
                _LOG.debug("pygame.mixer.music.stop failed", exc_info=True)
            try:
                self._pygame.mixer.quit()
            except Exception:
                pass

    def shutdown(self) -> None:
        if self._pygame is None:
            return
        try:
            self._pygame.display.quit()
        except Exception:
            _LOG.debug("pygame.display.quit failed", exc_info=True)
        try:
            self._pygame.mixer.quit()
        except Exception:
            _LOG.debug("pygame.mixer.quit failed", exc_info=True)
        self._screen = None
        self._surface = None
        self._font = None
        self._font_title = None
        self._bg_surface = None

    def resize(self, size: tuple[int, int]) -> None:
        if self._pygame is None:
            return
        w, h = max(1, int(size[0])), max(1, int(size[1]))

        if self._surface is not None:
            try:
                self._surface = self._pygame.Surface(
                    (w, h), flags=getattr(self._pygame, "SRCALPHA", 0), depth=32
                )
            except Exception:
                self._surface = self._pygame.Surface((w, h))
            self._reload_background()
            return

        if not self._allow_set_mode:
            return
        if self._screen is None:
            return
        try:
            self._screen = self._pygame.display.set_mode((w, h))
        except Exception:
            _LOG.debug("pygame.display.set_mode failed during resize", exc_info=True)
            return
        self._reload_background()

    def set_mode(self, size: tuple[int, int]) -> None:
        if not self._allow_set_mode:
            return
        self.resize(size)

    def pump(self) -> None:
        if self._pygame is None:
            return
        try:
            self._pygame.event.pump()
        except Exception:
            pass

    def clear_state(self) -> None:
        self._state = PygameVNViewState()
        self._bg_surface = None
        self._bg_surface_from = None
        self._bg_surface_to = None
        self._bg_crossfade_from_path = None
        self._bg_crossfade_to_path = None
        self._bg_crossfade_t = None
        self._img_cache = {}

    def apply_actions(self, actions: list[object]) -> None:
        def _feq(a: float, b: float, eps: float = 1e-6) -> bool:
            try:
                return abs(float(a) - float(b)) <= eps
            except Exception:
                return False

        for a in actions:
            if isinstance(a, SetBackgroundAction):
                # Coalesce redundant background updates.
                try:
                    cur = self._state.bg_path
                    # Instant set to same background => no-op.
                    if a.crossfade_from is None and a.crossfade_t is None:
                        if (a.path is None and cur is None) or (
                            a.path is not None and cur is not None and a.path == cur
                        ):
                            continue
                    else:
                        # Crossfade: skip only if (from,to,t) is identical to current.
                        if (
                            a.crossfade_from is not None
                            and a.path is not None
                            and self._bg_crossfade_from_path is not None
                            and self._bg_crossfade_to_path is not None
                            and a.crossfade_from == self._bg_crossfade_from_path
                            and a.path == self._bg_crossfade_to_path
                            and a.crossfade_t is not None
                            and self._bg_crossfade_t is not None
                            and _feq(
                                float(a.crossfade_t),
                                float(self._bg_crossfade_t),
                                eps=1e-4,
                            )
                        ):
                            continue
                except Exception:
                    pass

                if a.crossfade_from is not None and a.crossfade_t is not None:
                    # Crossfade between two backgrounds.
                    from_p = a.crossfade_from if a.crossfade_from.exists() else None
                    to_p = a.path if (a.path and a.path.exists()) else None
                    self._state.bg_path = to_p
                    self._bg_crossfade_from_path = from_p
                    self._bg_crossfade_to_path = to_p
                    self._bg_surface_from = self._load_background(from_p)
                    self._bg_surface_to = self._load_background(to_p)
                    self._bg_crossfade_t = max(0.0, min(1.0, float(a.crossfade_t)))

                    # If fully faded in, collapse to a single background.
                    if self._bg_crossfade_t >= 1.0:
                        self._bg_surface = self._bg_surface_to
                        self._bg_surface_from = None
                        self._bg_surface_to = None
                        self._bg_crossfade_from_path = None
                        self._bg_crossfade_to_path = None
                        self._bg_crossfade_t = None
                    continue

                # Instant set.
                self._bg_surface_from = None
                self._bg_surface_to = None
                self._bg_crossfade_from_path = None
                self._bg_crossfade_to_path = None
                self._bg_crossfade_t = None
                self._state.bg_path = a.path if (a.path and a.path.exists()) else None
                self._reload_background()
            elif isinstance(a, SetSoundAction):
                # Coalesce redundant music changes.
                try:
                    cur_path = getattr(self._state, "sound_path", None)
                    cur_loop = getattr(self._state, "sound_loop", None)
                    cur_vol = getattr(self._state, "sound_volume", None)
                    if (
                        (
                            (cur_path is None and a.path is None)
                            or (
                                cur_path is not None
                                and a.path is not None
                                and Path(cur_path) == a.path
                            )
                        )
                        and (cur_loop is not None and bool(cur_loop) == bool(a.loop))
                        and (
                            cur_vol is not None
                            and _feq(float(cur_vol), float(a.volume))
                        )
                    ):
                        continue
                except Exception:
                    pass

                if not self._enable_audio or self._pygame is None:
                    continue
                if not a.path or not a.path.exists():
                    try:
                        self._pygame.mixer.music.stop()
                    except Exception:
                        pass
                    try:
                        setattr(self._state, "sound_path", None)
                        setattr(self._state, "sound_loop", False)
                        setattr(self._state, "sound_volume", 0.0)
                    except Exception:
                        pass
                    continue
                try:
                    self._pygame.mixer.music.load(str(a.path))
                    self._pygame.mixer.music.set_volume(a.volume)
                    self._pygame.mixer.music.play(-1 if a.loop else 0)
                    try:
                        setattr(self._state, "sound_path", str(a.path))
                        setattr(self._state, "sound_loop", bool(a.loop))
                        setattr(self._state, "sound_volume", float(a.volume))
                    except Exception:
                        pass
                except Exception as e:
                    self._log_line(f"sound load/play failed: {a.path}: {e}")
            elif isinstance(a, DialogAction):
                self._state.dialog_speaker = a.speaker
                self._state.dialog_text = a.text
                self._state.choice_options = []
                self._state.choice_scroll = 0
            elif isinstance(a, ChoiceAction):
                self._state.dialog_speaker = a.speaker
                self._state.dialog_text = a.text
                self._state.choice_options = list(a.options)
                self._state.choice_scroll = 0
                self._state.widget_title = ""
                self._state.widget_spec = None
            elif isinstance(a, WidgetAction):
                # Widget replaces dialog/choice presentation.
                self._state.dialog_speaker = ""
                self._state.dialog_text = ""
                self._state.choice_options = list(a.buttons)
                self._state.choice_scroll = 0
                self._state.widget_title = str(a.title or "")
                self._state.widget_spec = a.widget
            elif isinstance(a, SetUIScaleAction):
                try:
                    if _feq(float(self._ui_scale), float(a.scale), eps=1e-4):
                        continue
                except Exception:
                    pass
                self._ui_scale = max(0.5, min(3.0, float(a.scale)))
                self._rebuild_fonts()
            elif isinstance(a, SetWindowAction):
                if a.width and a.height:
                    try:
                        if self._screen is not None:
                            w0, h0 = self._screen.get_size()
                            if int(w0) == int(a.width) and int(h0) == int(a.height):
                                continue
                        if self._surface is not None:
                            w0, h0 = self._surface.get_size()
                            if int(w0) == int(a.width) and int(h0) == int(a.height):
                                continue
                    except Exception:
                        pass
                    self.set_mode((int(a.width), int(a.height)))
            elif isinstance(a, SetAudioAction):
                try:
                    if (
                        bool(self._mute) == bool(a.mute)
                        and _feq(float(self._master_volume), float(a.master), eps=1e-4)
                        and _feq(float(self._music_volume), float(a.music), eps=1e-4)
                    ):
                        continue
                except Exception:
                    pass
                self._mute = bool(a.mute)
                self._master_volume = max(0.0, min(1.0, float(a.master)))
                self._music_volume = max(0.0, min(1.0, float(a.music)))
                self._apply_music_volume()
            elif isinstance(a, StatusAction):
                self._log_line(a.message)

    def render(
        self,
        *,
        project_name: str,
        script_name: str,
        node_label: str | None,
        waiting_for_input: bool,
        waiting_for_choice: bool,
    ) -> None:
        screen = self._screen if self._screen is not None else self._surface
        if (
            self._pygame is None
            or screen is None
            or self._font is None
            or self._font_title is None
        ):
            return

        pygame = self._pygame
        screen = screen

        if (
            self._bg_surface_from is not None
            and self._bg_surface_to is not None
            and self._bg_crossfade_t is not None
        ):
            # Crossfade: draw from -> to with global alpha.
            t = max(0.0, min(1.0, float(self._bg_crossfade_t)))
            try:
                self._bg_surface_from.set_alpha(int(255 * (1.0 - t)))
                screen.blit(self._bg_surface_from, (0, 0))
            except Exception:
                pass
            try:
                self._bg_surface_to.set_alpha(int(255 * t))
                screen.blit(self._bg_surface_to, (0, 0))
            except Exception:
                pass
        elif self._bg_surface is not None:
            screen.blit(self._bg_surface, (0, 0))
        else:
            screen.fill((0, 0, 0))

        status_lines = [
            f"Project: {project_name}",
            f"Script: {script_name}",
        ]
        if node_label:
            status_lines.append(node_label)
        else:
            status_lines.append("(finished)")

        y = 16
        for line in status_lines:
            surf = self._font.render(line, True, (230, 230, 230))
            screen.blit(surf, (16, y))
            y += 26

        # Recomputed each frame when rendering choices.
        self._state.choice_hitboxes = []

        if waiting_for_input or waiting_for_choice:
            w, h = screen.get_size()
            box_h = int(h * 0.30)
            box_rect = pygame.Rect(0, h - box_h, w, box_h)
            overlay = pygame.Surface((box_rect.width, box_rect.height), pygame.SRCALPHA)
            overlay.fill((0, 0, 0, 180))
            screen.blit(overlay, box_rect.topleft)

            pad = 18
            x0 = box_rect.left + pad
            y0 = box_rect.top + pad
            max_width = box_rect.width - pad * 2

            title_text = self._state.dialog_speaker or self._state.widget_title
            if title_text:
                s_surf = self._font_title.render(title_text, True, (240, 240, 240))
                screen.blit(s_surf, (x0, y0))
                y0 += 34

            # Render widget labels (if present) above buttons.
            if self._state.widget_spec is not None:
                # Render the first image (if any) above labels.
                img = _first_image(self._state.widget_spec)
                if img is not None:
                    y0 = self._render_widget_image(
                        img,
                        x0=x0,
                        y0=y0,
                        max_width=max_width,
                        max_height=int(box_rect.height * 0.35),
                    )
                for label in _collect_labels(self._state.widget_spec):
                    for line in _wrap_text(self._font, label, max_width):
                        t_surf = self._font.render(line, True, (240, 240, 240))
                        screen.blit(t_surf, (x0, y0))
                        y0 += 26
            else:
                for line in _wrap_text(self._font, self._state.dialog_text, max_width):
                    t_surf = self._font.render(line, True, (240, 240, 240))
                    screen.blit(t_surf, (x0, y0))
                    y0 += 26

            if waiting_for_choice and self._state.choice_options:
                y0 += 8
                interactives: list[dict] = []
                if self._state.widget_spec is not None:
                    interactives = _collect_interactives(self._state.widget_spec)

                col = (240, 240, 240)
                hint_col = (200, 200, 200)
                fh = int(self._font.get_height())
                x_end = box_rect.right - pad
                row_h = 26

                scroll = int(self._state.choice_scroll or 0)
                nopt = len(self._state.choice_options)
                max_vis = 9
                max_scroll = max(0, nopt - max_vis)
                if scroll > max_scroll:
                    scroll = max_scroll
                    self._state.choice_scroll = scroll

                visible = self._state.choice_options[scroll: scroll + max_vis]
                for i, opt in enumerate(visible):
                    row_y = y0
                    # Clickable hitbox for this row.
                    self._state.choice_hitboxes.append(
                        (scroll + i, x0, row_y, max_width, row_h)
                    )

                    it = (
                        interactives[scroll + i]
                        if (scroll + i) < len(interactives)
                        else None
                    )
                    t2 = str(it.get("type", "") or "") if isinstance(it, dict) else ""

                    num = f"{i+1}."
                    num_surf = self._font.render(num, True, col)
                    screen.blit(num_surf, (x0, y0))
                    x = x0 + num_surf.get_width() + 8

                    if t2 == "checkbox":
                        checked = opt.strip().startswith("[x]")
                        text2 = opt
                        if text2.startswith("[x] ") or text2.startswith("[ ] "):
                            text2 = text2[4:]

                        box_size = max(12, min(fh, int(18 * self._ui_scale)))
                        yb = y0 + max(0, (fh - box_size) // 2)
                        try:
                            pygame.draw.rect(
                                screen,
                                col,
                                pygame.Rect(x, yb, box_size, box_size),
                                width=2,
                            )
                            if checked:
                                pad2 = max(2, int(3 * self._ui_scale))
                                pygame.draw.line(
                                    screen,
                                    col,
                                    (x + pad2, yb + pad2),
                                    (x + box_size - pad2, yb + box_size - pad2),
                                    width=2,
                                )
                                pygame.draw.line(
                                    screen,
                                    col,
                                    (x + box_size - pad2, yb + pad2),
                                    (x + pad2, yb + box_size - pad2),
                                    width=2,
                                )
                        except Exception:
                            pass

                        x += box_size + 10
                        t_surf = self._font.render(text2, True, col)
                        screen.blit(t_surf, (x, y0))

                        y0 += 26
                        continue

                    if t2 == "slider":
                        label = opt
                        val_s = ""
                        if ":" in opt:
                            left, right = opt.split(":", 1)
                            label = left.strip()
                            val_s = right.strip()

                            # Try to compute knob position from value + spec.
                            cur_v: float | None = None
                            if val_s:
                                try:
                                    cur_v = float(val_s)
                                except Exception:
                                    cur_v = None

                            try:
                                vmin = float(it.get("min", 0.0))
                            except Exception:
                                vmin = 0.0
                            try:
                                vmax = float(it.get("max", 1.0))
                            except Exception:
                                vmax = 1.0
                            if vmax < vmin:
                                vmin, vmax = vmax, vmin

                            label_surf = self._font.render(label, True, col)
                            screen.blit(label_surf, (x, y0))
                            x2 = x + label_surf.get_width() + 10

                            val_surf = (
                                self._font.render(val_s, True, col) if val_s else None
                            )
                            val_w = (
                                int(val_surf.get_width()) if val_surf is not None else 0
                            )
                            avail = x_end - x2 - (val_w + 10 if val_w else 0)
                            bar_w = max(0, min(int(200 * self._ui_scale), avail))

                            if bar_w >= int(60 * self._ui_scale):
                                bar_h = max(4, int(6 * self._ui_scale))
                                yb = y0 + max(0, (fh - bar_h) // 2)
                                try:
                                    pygame.draw.rect(
                                        screen,
                                        (160, 160, 160),
                                        pygame.Rect(x2, yb, bar_w, bar_h),
                                    )
                                except Exception:
                                    pass

                                t = 0.0
                                if cur_v is not None and vmax != vmin:
                                    t = (cur_v - vmin) / float(vmax - vmin)
                                t = max(0.0, min(1.0, t))
                                kx = x2 + int(t * bar_w)
                                ky = y0 + fh // 2
                                kr = max(4, int(7 * self._ui_scale))
                                try:
                                    pygame.draw.circle(screen, col, (kx, ky), kr)
                                except Exception:
                                    pass

                                if val_surf is not None:
                                    screen.blit(val_surf, (x2 + bar_w + 10, y0))
                            else:
                                # Fall back to text-only if there isn't room.
                                full = f"{label}: {val_s}" if val_s else label
                                t_surf = self._font.render(full, True, col)
                                screen.blit(t_surf, (x, y0))

                            y0 += 26
                            continue

                    if t2 in ("radio", "dropdown"):
                        label = opt
                        val_s = ""
                        # opt is formatted like "(o) Label: Value" or "[v] Label: Value"
                        if opt.startswith("(o) ") or opt.startswith("[v] "):
                            label = opt[4:]
                        if ":" in label:
                            left, right = label.split(":", 1)
                            label = left.strip()
                            val_s = right.strip()

                            if t2 == "radio":
                                r = max(5, int(7 * self._ui_scale))
                                cy = y0 + fh // 2
                                cx = x + r
                                try:
                                    pygame.draw.circle(
                                        screen, col, (cx, cy), r, width=2
                                    )
                                except Exception:
                                    pass
                                x += r * 2 + 10
                            else:
                                box_h = max(14, int(20 * self._ui_scale))
                                box_w = max(42, int(70 * self._ui_scale))
                                yb = y0 + max(0, (fh - box_h) // 2)
                                try:
                                    pygame.draw.rect(
                                        screen,
                                        col,
                                        pygame.Rect(x, yb, box_w, box_h),
                                        width=2,
                                    )
                                except Exception:
                                    pass
                                x += box_w + 10

                            txt = f"{label}: {val_s}" if val_s else label
                            t_surf = self._font.render(txt, True, col)
                            screen.blit(t_surf, (x, y0))
                            y0 += 26
                            continue

                    # Default: text option.
                    line = f"{i+1}. {opt}"
                    t_surf = self._font.render(line, True, col)
                    screen.blit(t_surf, (x0, y0))
                    y0 += 26

                hint_text = "(Press 1-9 or click)"
                if len(self._state.choice_options) > 9:
                    hint_text = "(Press 1-9 or click; Up/Down scroll)"
                hint = self._font.render(hint_text, True, hint_col)
            else:
                hint = self._font.render("(Space/Enter/Click)", True, (200, 200, 200))

            screen.blit(
                hint,
                (
                    box_rect.right - hint.get_width() - pad,
                    box_rect.bottom - hint.get_height() - pad,
                ),
            )

        if self._screen is not None:
            try:
                pygame.display.flip()
            except Exception:
                pass

    def _rebuild_fonts(self) -> None:
        if self._pygame is None:
            return
        try:
            base = 28
            base_title = 32
            self._font = self._pygame.font.Font(
                None, max(10, int(base * self._ui_scale))
            )
            self._font_title = self._pygame.font.Font(
                None, max(12, int(base_title * self._ui_scale))
            )
        except Exception:
            # Best-effort.
            pass

    def _apply_music_volume(self) -> None:
        if not self._enable_audio or self._pygame is None:
            return
        vol = 0.0 if self._mute else (self._master_volume * self._music_volume)
        try:
            self._pygame.mixer.music.set_volume(float(vol))
        except Exception:
            pass

    def _reload_background(self) -> None:
        if self._pygame is None:
            return
        target = self._screen if self._screen is not None else self._surface
        if target is None:
            return
        if not self._state.bg_path:
            self._bg_surface = None
            return

        self._bg_surface = self._load_background(self._state.bg_path)

    def _load_background(self, path: Path | None):
        if self._pygame is None:
            return None
        target = self._screen if self._screen is not None else self._surface
        if target is None:
            return None
        if path is None:
            return None

        try:
            size = target.get_size()
        except Exception:
            size = (0, 0)
        if not isinstance(size, tuple) or len(size) != 2:
            size = (0, 0)
        if int(size[0] or 0) < 1 or int(size[1] or 0) < 1:
            return None
        key = f"bg|{path.as_posix()}|{int(size[0])}x{int(size[1])}"
        cached = self._img_cache.get(key)
        if cached is _IMG_FAIL:
            return None
        if cached is not None:
            return cached

        try:
            img = self._pygame.image.load(str(path))
            if self._screen is not None:
                try:
                    img = img.convert()
                except Exception:
                    pass
            surf = self._pygame.transform.smoothscale(img, size)
        except Exception as e:
            self._log_line(f"image load failed: {path}: {e}")
            self._img_cache[key] = _IMG_FAIL
            return None

        self._img_cache[key] = surf
        if len(self._img_cache) > 256:
            # Avoid unbounded growth (resizes + many assets).
            try:
                self._img_cache.clear()
            except Exception:
                pass
        return surf

    def _render_widget_image(
        self, img: dict, *, x0: int, y0: int, max_width: int, max_height: int
    ) -> int:
        if self._pygame is None:
            return y0
        target = self._screen if self._screen is not None else self._surface
        if target is None:
            return y0

        path_s = img.get("path")
        if not isinstance(path_s, str) or not path_s.strip():
            return y0

        try:
            p = Path(path_s).expanduser()
        except Exception:
            return y0
        if not p.exists():
            # Avoid repeated load attempts.
            key = f"{p.as_posix()}|{max_width}|{max_height}|missing"
            if self._img_cache.get(key) is None:
                self._img_cache[key] = _IMG_FAIL
                self._log_line(f"image missing: {p}")
            return y0

        fit = str(img.get("fit", "contain") or "contain").strip().lower() or "contain"
        key = f"{p.as_posix()}|{max_width}|{max_height}|{fit}"
        surf = self._img_cache.get(key)
        if surf is _IMG_FAIL:
            return y0
        if surf is None:
            try:
                raw = self._pygame.image.load(str(p))
                if self._screen is not None:
                    try:
                        raw = raw.convert_alpha()
                    except Exception:
                        pass
            except Exception:
                self._img_cache[key] = _IMG_FAIL
                return y0

            iw, ih = raw.get_size()
            if iw <= 0 or ih <= 0:
                return y0

            if fit == "stretch":
                tw, th = max_width, max_height
            else:
                # contain/cover preserve aspect.
                sx = max_width / float(iw)
                sy = max_height / float(ih)
                s = min(sx, sy) if fit == "contain" else max(sx, sy)
                tw, th = max(1, int(iw * s)), max(1, int(ih * s))

            try:
                surf = self._pygame.transform.smoothscale(raw, (tw, th))
            except Exception:
                self._img_cache[key] = _IMG_FAIL
                return y0

            self._img_cache[key] = surf
            if len(self._img_cache) > 256:
                try:
                    self._img_cache.clear()
                except Exception:
                    pass

        try:
            target.blit(surf, (x0, y0))
            return y0 + int(surf.get_height()) + 10
        except Exception:
            return y0

    def _log_line(self, message: str) -> None:
        try:
            _LOG.debug("%s", str(message))
        except Exception:
            pass
        if self._log is not None:
            try:
                self._log(message)
            except Exception:
                pass


def _wrap_text(font, text: str, max_width: int) -> list[str]:
    words = (text or "").split()
    if not words:
        return [""]
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        test = f"{cur} {w}"
        if font.size(test)[0] <= max_width:
            cur = test
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _collect_labels(widget: dict) -> list[str]:
    labels: list[str] = []
    stack: list[dict] = [widget]
    while stack:
        node = stack.pop()
        t = str(node.get("type", "") or "")
        if t == "label":
            txt = str(node.get("text", "") or "").strip()
            if txt:
                labels.append(txt)
            continue
        children = node.get("children", [])
        if isinstance(children, list) and children:
            for ch in reversed(children):
                if isinstance(ch, dict):
                    stack.append(ch)
    return labels


def _collect_interactives(widget: dict) -> list[dict]:
    if not isinstance(widget, dict):
        return []
    out: list[dict] = []
    stack: list[dict] = [widget]
    while stack:
        node = stack.pop()
        t = str(node.get("type", "") or "")
        if t in ("button", "checkbox", "slider", "radio", "dropdown"):
            out.append(node)
            continue
        children = node.get("children", [])
        if isinstance(children, list) and children:
            for ch in reversed(children):
                if isinstance(ch, dict):
                    stack.append(ch)
    return out


def _first_image(widget: dict) -> dict | None:
    stack: list[dict] = [widget]
    while stack:
        node = stack.pop()
        t = str(node.get("type", "") or "")
        if t == "image":
            return node
        children = node.get("children", [])
        if isinstance(children, list) and children:
            for ch in reversed(children):
                if isinstance(ch, dict):
                    stack.append(ch)
    return None
