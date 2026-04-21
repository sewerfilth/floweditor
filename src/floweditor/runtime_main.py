from __future__ import annotations

import argparse
import json
import logging
import os
import time
from pathlib import Path

from floweditor.core.nodes import TYPE_BOUNDARY, TYPE_START, default_registry
from floweditor.core.project import FlowProject
from floweditor.core.settings import ProjectSettings
from floweditor.core.vars import merge_vars, schema_from_project_settings
from floweditor.io.save_load import load_project_from_path
from floweditor.runtime.compiler import compile_project, enumerate_paths
from floweditor.runtime.persistence_paths import default_save_dir, default_settings_path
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
)
from floweditor.runtime.savegame_io import (
    load_savegame,
    load_settings,
    save_savegame,
    save_settings,
)

from typing import Sequence


def _write_log_line(project_path: Path, message: str) -> None:
    try:
        log_path = project_path.with_suffix(project_path.suffix + ".log")
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(f"[{ts}] {message}\n")
    except Exception:
        # Best-effort logging only.
        pass


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="flowruntime")
    parser.add_argument(
        "project",
        type=Path,
        help="Path to a .flow.json project file exported by the editor.",
    )
    parser.add_argument(
        "--script",
        dest="script_id",
        default=None,
        help="Script id to run/compile (defaults to project active script).",
    )
    parser.add_argument(
        "--dump-ir",
        action="store_true",
        help="Dump compiled IR as JSON (debug/tooling).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compile and exit (no pygame window).",
    )
    parser.add_argument(
        "--state",
        dest="state_path",
        default=None,
        help="Path to save slot JSON (legacy: vars-only state JSON).",
    )
    parser.add_argument(
        "--slot",
        type=int,
        default=1,
        help="Save slot number (default: 1). Ignored when --state is provided.",
    )
    parser.add_argument(
        "--save-dir",
        dest="save_dir",
        default=None,
        help="Directory for save slots (default: per-user app data dir).",
    )
    parser.add_argument(
        "--settings",
        dest="settings_path",
        default=None,
        help="Path to settings JSON (default: per-user app data dir).",
    )
    parser.add_argument(
        "--no-auto-load",
        action="store_true",
        help="Do not auto-load the selected save slot at startup (start fresh).",
    )
    parser.add_argument(
        "--no-save-state",
        action="store_true",
        help="Do not write variable state on exit.",
    )
    parser.add_argument(
        "--max-paths",
        type=int,
        default=None,
        help="Maximum number of paths to enumerate per Start node (default: from project settings).",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=None,
        help="Maximum number of steps during path enumeration (default: from project settings).",
    )
    parser.add_argument(
        "--keep-open",
        action="store_true",
        help="Keep the pygame window open after the script finishes (default: exit on finish).",
    )
    return parser.parse_args(argv)


def _configure_logging_from_env() -> None:
    """Best-effort logging setup.

    Default behavior remains quiet. Set `FLOWEDITOR_LOG=DEBUG` (or INFO/WARNING)
    to enable logs.
    """

    raw = str(os.environ.get("FLOWEDITOR_LOG", "") or "").strip()
    if not raw:
        return

    level_name = raw.upper()
    level = getattr(logging, level_name, None)
    if not isinstance(level, int):
        level = (
            logging.DEBUG if raw.strip() in ("1", "true", "yes", "on") else logging.INFO
        )

    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(level=level)
    else:
        root.setLevel(level)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    _configure_logging_from_env()

    project = FlowProject()
    load_project_from_path(project, args.project)

    registry = default_registry()
    rt = compile_project(project, registry)

    script_id = args.script_id or rt.active_script
    if not script_id or script_id not in rt.scripts:
        raise SystemExit(f"No such script: {script_id!r}")

    script = rt.scripts[script_id]

    schema = schema_from_project_settings(rt.project_settings)
    defaults = schema.defaults

    proj_settings = ProjectSettings.from_dict(rt.project_settings)
    max_paths = (
        int(args.max_paths)
        if args.max_paths is not None
        else int(proj_settings.compile_max_paths)
    )
    max_steps = (
        int(args.max_steps)
        if args.max_steps is not None
        else int(proj_settings.compile_max_steps)
    )
    max_paths = max(1, max_paths)
    max_steps = max(1, max_steps)

    # CLI flag can enable; project settings can enable by default.
    keep_open = bool(args.keep_open or proj_settings.runtime_keep_open)

    # Settings are persisted separately from savegames.
    # Default is an internal per-user, per-project path (safe for packaged apps).
    settings_path = (
        Path(args.settings_path)
        if args.settings_path
        else default_settings_path(app_name="floweditor", project_path=args.project)
    )
    settings = load_settings(settings_path)
    settings_vars = settings.variables if settings else {}

    # Save slot path.
    # Default is an internal per-user, per-project directory (safe for packaged apps).
    save_dir: Path | None = None
    slot: int | None = None
    if args.state_path:
        save_path = Path(args.state_path)
        save_dir = save_path.parent
    else:
        slot = max(1, int(args.slot or 1))
        save_dir = (
            Path(args.save_dir)
            if args.save_dir
            else default_save_dir(app_name="floweditor", project_path=args.project)
        )
        save_path = save_dir / f"slot{slot}.json"

    saved = None if args.no_auto_load else load_savegame(save_path)
    vars_boot = merge_vars(defaults, settings_vars)
    if saved is not None:
        vars_boot = merge_vars(vars_boot, saved.globals)

    if args.dump_ir:
        # Keep this simple and stable for tooling.
        payload = {
            "project_settings": rt.project_settings,
            "active_script": rt.active_script,
            "scripts": {
                sid: {
                    "id": s.id,
                    "name": s.name,
                    "group_path": s.group_path,
                    "nodes": {
                        nid: {
                            "id": n.id,
                            "type": n.type_name,
                            "name": n.name,
                            "payload": n.payload,
                        }
                        for nid, n in s.nodes.items()
                    },
                    "edges": [
                        {
                            "src": {"node": e.src_node, "socket": e.src_socket},
                            "dst": {"node": e.dst_node, "socket": e.dst_socket},
                            "kind": getattr(e, "kind", "flow"),
                        }
                        for e in s.edges
                    ],
                }
                for sid, s in rt.scripts.items()
            },
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0

    # Runtime bootstrap: find Start nodes and enumerate paths (bounded).
    start_nodes: list[str] = []
    for nid, n in script.nodes.items():
        if n.type_name == TYPE_START:
            start_nodes.append(nid)
            continue
        if (
            n.type_name == TYPE_BOUNDARY
            and str(n.payload.get("mode", "start") or "start").strip().lower()
            == "start"
        ):
            start_nodes.append(nid)
    if not start_nodes:
        _write_log_line(
            args.project, f"No Start nodes in script {script_id} ({script.name})."
        )
        return 2

    for start in start_nodes:
        paths = enumerate_paths(
            script, start_node=start, max_paths=max_paths, max_steps=max_steps
        )
        _write_log_line(args.project, f"Start {start}: {len(paths)} path(s) (bounded)")

    if args.dry_run:
        return 0

    # Windowed pygame runtime scaffold.
    # This is intentionally small but functional: it executes the VN runner and
    # renders dialog/background/sound.
    try:
        import pygame  # type: ignore
    except Exception as e:
        _write_log_line(args.project, f"pygame import failed: {e}")
        return 3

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

    def _collect_widget_labels(widget) -> list[str]:
        if not isinstance(widget, dict):
            return []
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

    def _collect_widget_interactives(widget) -> list[dict]:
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

    def _first_widget_image(widget) -> dict | None:
        if not isinstance(widget, dict):
            return None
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

    def _load_image_any(path_s: str):
        try:
            return pygame.image.load(path_s).convert_alpha()
        except Exception as e:
            _write_log_line(args.project, f"image load failed: {path_s}: {e}")
            return None

    def _load_image(path: Path, size: tuple[int, int]):
        try:
            img = pygame.image.load(str(path)).convert()
            return pygame.transform.smoothscale(img, size)
        except Exception as e:
            _write_log_line(args.project, f"image load failed: {path}: {e}")
            return None

    status_message = ""
    status_until = 0.0
    choice_scroll = 0

    def _apply_actions(actions: Sequence[object]) -> None:
        nonlocal bg_surface, bg_path, dialog_speaker, dialog_text, choice_options
        nonlocal widget_title, widget_labels, widget_image, widget_spec
        nonlocal screen, font, font_title, ui_scale
        nonlocal audio_mute, audio_master, audio_music
        nonlocal status_message, status_until, choice_scroll
        for a in actions:
            if isinstance(a, SetBackgroundAction):
                if a.path and a.path.exists():
                    bg_path = a.path
                    bg_surface = _load_image(a.path, screen.get_size())
                else:
                    bg_path = None
                    bg_surface = None
            elif isinstance(a, SetSoundAction):
                if not a.path or not a.path.exists():
                    try:
                        pygame.mixer.music.stop()
                    except Exception:
                        pass
                    continue
                try:
                    pygame.mixer.music.load(str(a.path))
                    vol = 0.0 if audio_mute else (audio_master * audio_music * a.volume)
                    pygame.mixer.music.set_volume(float(vol))
                    pygame.mixer.music.play(-1 if a.loop else 0)
                except Exception as e:
                    _write_log_line(
                        args.project, f"sound load/play failed: {a.path}: {e}"
                    )
            elif isinstance(a, DialogAction):
                dialog_speaker = a.speaker
                dialog_text = a.text
                choice_options = []
                widget_title = ""
                widget_labels = []
                widget_image = None
                widget_spec = None
                choice_scroll = 0
            elif isinstance(a, ChoiceAction):
                dialog_speaker = a.speaker
                dialog_text = a.text
                choice_options = list(a.options)
                widget_title = ""
                widget_labels = []
                widget_image = None
                widget_spec = None
                choice_scroll = 0
            elif isinstance(a, WidgetAction):
                dialog_speaker = ""
                dialog_text = ""
                choice_options = list(a.buttons)
                widget_title = str(a.title or "")
                widget_labels = _collect_widget_labels(a.widget)
                widget_image = _first_widget_image(a.widget)
                widget_spec = a.widget if isinstance(a.widget, dict) else None
                choice_scroll = 0
            elif isinstance(a, StatusAction):
                _write_log_line(args.project, f"status: {a.message}")
                status_message = str(a.message or "")
                status_until = time.time() + 2.5
            elif isinstance(a, SetUIScaleAction):
                ui_scale = max(0.5, min(3.0, float(a.scale)))
                try:
                    font = pygame.font.Font(None, max(10, int(28 * ui_scale)))
                    font_title = pygame.font.Font(None, max(12, int(32 * ui_scale)))
                except Exception:
                    pass
            elif isinstance(a, SetWindowAction):
                if a.width and a.height:
                    try:
                        screen = pygame.display.set_mode((int(a.width), int(a.height)))
                        if bg_path and bg_path.exists():
                            bg_surface = _load_image(bg_path, screen.get_size())
                    except Exception as e:
                        _write_log_line(args.project, f"set window failed: {e}")
            elif isinstance(a, SetAudioAction):
                audio_mute = bool(a.mute)
                audio_master = max(0.0, min(1.0, float(a.master)))
                audio_music = max(0.0, min(1.0, float(a.music)))
                try:
                    pygame.mixer.music.set_volume(
                        0.0 if audio_mute else (audio_master * audio_music)
                    )
                except Exception:
                    pass

    def _slot_label() -> str:
        if args.state_path:
            try:
                return str(Path(args.state_path).name)
            except Exception:
                return "state"
        return f"slot {slot}" if slot else "slot"

    def _do_save() -> None:
        if args.no_save_state:
            _apply_actions([StatusAction("Save disabled (--no-save-state)")])
            return
        try:
            save_savegame(save_path, runner.export_savegame())
            save_settings(settings_path, variables=runner.export_settings_vars())
            _apply_actions([StatusAction(f"Saved {_slot_label()}")])
        except Exception as e:
            _apply_actions([StatusAction(f"Save failed: {e}")])

    def _do_load() -> None:
        try:
            st = load_settings(settings_path)
            if st is not None:
                _apply_actions(runner.apply_loaded_settings(st.variables))
        except Exception:
            # Best-effort; proceed with load even if settings fail.
            pass

        try:
            sg = load_savegame(save_path)
        except Exception:
            sg = None
        if sg is None:
            _apply_actions([StatusAction(f"No save found ({_slot_label()})")])
            return
        try:
            _apply_actions(runner.import_savegame(sg))
            _apply_actions([StatusAction(f"Loaded {_slot_label()}")])
        except Exception as e:
            _apply_actions([StatusAction(f"Load failed: {e}")])

    pygame.init()
    try:
        pygame.display.set_caption("flowruntime")
        screen = pygame.display.set_mode((960, 540))
        ui_scale = 1.0
        font = pygame.font.Font(None, 28)
        font_title = pygame.font.Font(None, 32)
        clock = pygame.time.Clock()

        audio_mute = False
        audio_master = 1.0
        audio_music = 1.0

        runner = VNRunner(rt, project_dir=args.project.parent, variables=vars_boot)
        runner.configure_persistence(
            save_path=save_path,
            settings_path=settings_path,
            save_dir=save_dir,
            slot=slot,
        )
        if saved is not None:
            _apply_actions(runner.import_savegame(saved))
        else:
            runner.reset(script_id=script_id)

        bg_surface = None
        bg_path: Path | None = None
        dialog_speaker = ""
        dialog_text = ""
        choice_options: list[str] = []
        widget_title = ""
        widget_labels: list[str] = []
        widget_image: dict | None = None
        widget_spec: dict | None = None

        if saved is None:
            _apply_actions(runner.run_until_pause())

        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False

                if event.type == pygame.KEYDOWN:
                    # In-game persistence hotkeys.
                    if event.key == pygame.K_F5:
                        _do_save()
                    elif event.key == pygame.K_F9:
                        _do_load()

                    # Choice scrolling.
                    if runner.state.waiting_for_choice and choice_options:
                        max_vis = 9
                        max_scroll = max(0, len(choice_options) - max_vis)
                        if event.key == pygame.K_UP:
                            choice_scroll = max(
                                0, min(max_scroll, int(choice_scroll) - 1)
                            )
                        elif event.key == pygame.K_DOWN:
                            choice_scroll = max(
                                0, min(max_scroll, int(choice_scroll) + 1)
                            )
                        elif event.key == pygame.K_PAGEUP:
                            choice_scroll = max(
                                0, min(max_scroll, int(choice_scroll) - max_vis)
                            )
                        elif event.key == pygame.K_PAGEDOWN:
                            choice_scroll = max(
                                0, min(max_scroll, int(choice_scroll) + max_vis)
                            )

                if runner.state.waiting_for_choice:
                    if event.type == pygame.KEYDOWN:
                        # 1-9 selects a choice.
                        if pygame.K_1 <= event.key <= pygame.K_9:
                            idx = int(event.key - pygame.K_1) + int(choice_scroll or 0)
                            _apply_actions(runner.choose(idx))
                            _apply_actions(runner.run_until_pause())
                elif runner.state.waiting_for_input:
                    if event.type == pygame.KEYDOWN and event.key in (
                        pygame.K_SPACE,
                        pygame.K_RETURN,
                    ):
                        _apply_actions(runner.continue_dialog())
                        _apply_actions(runner.run_until_pause())
                    if event.type == pygame.MOUSEBUTTONDOWN:
                        _apply_actions(runner.continue_dialog())
                        _apply_actions(runner.run_until_pause())

            if (
                runner.state.node_id is None
                and not runner.state.waiting_for_input
                and not runner.state.waiting_for_choice
            ):
                # Script ended.
                if not keep_open:
                    running = False

            if bg_surface is not None:
                screen.blit(bg_surface, (0, 0))
            else:
                screen.fill((0, 0, 0))

            # Status bar top-left.
            status_lines = [
                f"Project: {args.project.name}",
                f"Script: {(runner.current_script().name if runner.current_script() is not None else script.name)}",
            ]
            status_lines.append(f"F5 Save / F9 Load ({_slot_label()})")
            if runner.state.node_id is None:
                status_lines.append("(finished)")
            else:
                node = runner.current_node()
                if node is not None:
                    status_lines.append(f"Node: {node.name} ({node.type_name})")

            y = 16
            for line in status_lines:
                surf = font.render(line, True, (230, 230, 230))
                screen.blit(surf, (16, y))
                y += 26

            if status_message and time.time() < status_until:
                try:
                    surf = font.render(status_message, True, (240, 220, 120))
                    screen.blit(surf, (16, y))
                    y += 26
                except Exception:
                    pass

            # Dialog/Choice box.
            if runner.state.waiting_for_input or runner.state.waiting_for_choice:
                w, h = screen.get_size()
                box_h = int(h * 0.30)
                box_rect = pygame.Rect(0, h - box_h, w, box_h)
                overlay = pygame.Surface(
                    (box_rect.width, box_rect.height), pygame.SRCALPHA
                )
                overlay.fill((0, 0, 0, 180))
                screen.blit(overlay, box_rect.topleft)

                pad = 18
                x0 = box_rect.left + pad
                y0 = box_rect.top + pad
                max_width = box_rect.width - pad * 2

                title_text = dialog_speaker or widget_title
                if title_text:
                    s_surf = font_title.render(title_text, True, (240, 240, 240))
                    screen.blit(s_surf, (x0, y0))
                    y0 += 34

                if widget_labels:
                    if widget_image is not None:
                        p = widget_image.get("path")
                        if isinstance(p, str) and p.strip():
                            raw = _load_image_any(p)
                            if raw is not None:
                                fit = (
                                    str(widget_image.get("fit", "contain") or "contain")
                                    .strip()
                                    .lower()
                                    or "contain"
                                )
                                iw, ih = raw.get_size()
                                max_h = int(box_h * 0.35)
                                if iw > 0 and ih > 0 and max_h > 0:
                                    if fit == "stretch":
                                        tw, th = max_width, max_h
                                    else:
                                        sx = max_width / float(iw)
                                        sy = max_h / float(ih)
                                        s = (
                                            min(sx, sy)
                                            if fit == "contain"
                                            else max(sx, sy)
                                        )
                                        tw, th = max(1, int(iw * s)), max(
                                            1, int(ih * s)
                                        )
                                    try:
                                        surf = pygame.transform.smoothscale(
                                            raw, (tw, th)
                                        )
                                        screen.blit(surf, (x0, y0))
                                        y0 += th + 10
                                    except Exception:
                                        pass
                    for lbl in widget_labels:
                        for line in _wrap_text(font, lbl, max_width):
                            t_surf = font.render(line, True, (240, 240, 240))
                            screen.blit(t_surf, (x0, y0))
                            y0 += 26
                else:
                    for line in _wrap_text(font, dialog_text, max_width):
                        t_surf = font.render(line, True, (240, 240, 240))
                        screen.blit(t_surf, (x0, y0))
                        y0 += 26

                if runner.state.waiting_for_choice and choice_options:
                    y0 += 8

                    interactives: list[dict] = (
                        _collect_widget_interactives(widget_spec)
                        if widget_spec is not None
                        else []
                    )
                    col = (240, 240, 240)
                    hint_col = (200, 200, 200)
                    fh = int(font.get_height())
                    x_end = box_rect.right - pad

                    max_vis = 9
                    max_scroll = max(0, len(choice_options) - max_vis)
                    if choice_scroll > max_scroll:
                        choice_scroll = max_scroll
                    if choice_scroll < 0:
                        choice_scroll = 0

                    visible = choice_options[
                        int(choice_scroll): int(choice_scroll) + max_vis
                    ]

                    for i, opt in enumerate(visible):
                        gi = int(choice_scroll) + i
                        it = interactives[gi] if gi < len(interactives) else None
                        t2 = (
                            str(it.get("type", "") or "")
                            if isinstance(it, dict)
                            else ""
                        )

                        num = f"{i+1}."
                        num_surf = font.render(num, True, col)
                        screen.blit(num_surf, (x0, y0))
                        x = x0 + num_surf.get_width() + 8

                        if t2 == "checkbox":
                            checked = opt.strip().startswith("[x]")
                            text2 = opt
                            if text2.startswith("[x] ") or text2.startswith("[ ] "):
                                text2 = text2[4:]

                            box_size = max(12, min(fh, int(18 * ui_scale)))
                            yb = y0 + max(0, (fh - box_size) // 2)
                            try:
                                pygame.draw.rect(
                                    screen,
                                    col,
                                    pygame.Rect(x, yb, box_size, box_size),
                                    width=2,
                                )
                                if checked:
                                    pad2 = max(2, int(3 * ui_scale))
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
                            t_surf = font.render(text2, True, col)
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

                            label_surf = font.render(label, True, col)
                            screen.blit(label_surf, (x, y0))
                            x2 = x + label_surf.get_width() + 10

                            val_surf = font.render(val_s, True, col) if val_s else None
                            val_w = (
                                int(val_surf.get_width()) if val_surf is not None else 0
                            )
                            avail = x_end - x2 - (val_w + 10 if val_w else 0)
                            bar_w = max(0, min(int(200 * ui_scale), avail))

                            if bar_w >= int(60 * ui_scale):
                                bar_h = max(4, int(6 * ui_scale))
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
                                kr = max(4, int(7 * ui_scale))
                                try:
                                    pygame.draw.circle(screen, col, (kx, ky), kr)
                                except Exception:
                                    pass

                                if val_surf is not None:
                                    screen.blit(val_surf, (x2 + bar_w + 10, y0))
                            else:
                                full = f"{label}: {val_s}" if val_s else label
                                t_surf = font.render(full, True, col)
                                screen.blit(t_surf, (x, y0))

                            y0 += 26
                            continue

                        if t2 in ("radio", "dropdown"):
                            label = opt
                            val_s = ""
                            if opt.startswith("(o) ") or opt.startswith("[v] "):
                                label = opt[4:]
                            if ":" in label:
                                left, right = label.split(":", 1)
                                label = left.strip()
                                val_s = right.strip()

                            if t2 == "radio":
                                r = max(5, int(7 * ui_scale))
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
                                box_h = max(14, int(20 * ui_scale))
                                box_w = max(42, int(70 * ui_scale))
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
                            t_surf = font.render(txt, True, col)
                            screen.blit(t_surf, (x, y0))
                            y0 += 26
                            continue

                        line = f"{i+1}. {opt}"
                        t_surf = font.render(line, True, col)
                        screen.blit(t_surf, (x0, y0))
                        y0 += 26

                    hint_text = "(Press 1-9)"
                    if len(choice_options) > max_vis:
                        hint_text = "(Press 1-9; Up/Down scroll)"
                    hint = font.render(hint_text, True, hint_col)
                else:
                    hint = font.render("(Space/Enter/Click)", True, (200, 200, 200))

                screen.blit(
                    hint,
                    (
                        box_rect.right - hint.get_width() - pad,
                        box_rect.bottom - hint.get_height() - pad,
                    ),
                )

            pygame.display.flip()
            clock.tick(60)

        # Persist settings even when --no-save-state is set.
        try:
            save_settings(settings_path, variables=runner.export_settings_vars())
        except Exception:
            pass

        if not args.no_save_state:
            try:
                save_savegame(save_path, runner.export_savegame())
            except Exception:
                pass
    finally:
        pygame.quit()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
