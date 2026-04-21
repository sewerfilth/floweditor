from __future__ import annotations

import json
import logging
import re


class VNRunner:
    """Visual Novel runtime runner (container class).

    The rest of this file implements the runner methods; the class header
    was restored because the file had been corrupted and the indented
    method definitions that follow must be inside this class.
    """
                                        "default": default,
                                        "effects": it.get("effects", []),
                                    }
                                )
                                continue

                            self.state.widget_title = title
                            self.state.widget_spec = widget
                            self.state.waiting_for_choice = True if ui_options else False
                            self.state.waiting_for_input = False
                            self.state.choice_options = ui_options
                            self.state.choice_targets = ui_targets
                            self.state.choice_actions = ui_actions
                            return [WidgetAction(title=title, widget=widget, buttons=ui_options)]

                    self._globals: dict[str, Any] = dict(variables or {})

        # Optional persistence wiring (used by util.save_game/util.load_game).
        self._save_path: Path | None = None
        self._save_dir: Path | None = None
        self._active_slot: int | None = None
        self._settings_path: Path | None = None

        # Locals are per-script, and persist across invokes/jumps.
        self._locals_by_script: dict[str, dict[str, Any]] = {
            sid: dict(defaults)
            for sid, defaults in (schema.locals_defaults_by_script or {}).items()
        }
        self._local_keys_by_script: dict[str, set[str]] = {
            sid: set(d.keys()) for sid, d in self._locals_by_script.items()
        }

        # Debug aid: avoid spamming logs for unknown/extension nodes.
        self._unknown_data_logged: set[str] = set()

    def _normalize_var_type(self, t: Any) -> str:
        s = str(t or "").strip().lower()
        if s in ("int", "integer"):
            return "int"
        if s in ("float", "double", "number"):
            return "float"
        if s in ("bool", "boolean"):
            return "bool"
        if s in ("text", "string", "str"):
            return "text"
        if s in ("json", "map", "dict", "object", "list", "array"):
            return "json"
        if s == "auto":
            return "auto"
        return "text"

    def _infer_var_type(self, v: Any) -> str:
        if isinstance(v, bool):
            return "bool"
        if isinstance(v, int):
            return "int"
        if isinstance(v, float):
            return "float"
        if isinstance(v, (dict, list)):
            return "json"
        return "text"

    def _coerce_value_to_type(self, v: Any, t: str) -> Any:
        tt = self._normalize_var_type(t)
        if tt == "auto":
            tt = self._infer_var_type(v)

        if tt == "json":
            if v is None:
                return {}
            if isinstance(v, (dict, list)):
                return v
            if isinstance(v, str):
                s = v.strip()
                if (s.startswith("{") and s.endswith("}")) or (
                    s.startswith("[") and s.endswith("]")
                ):
                    try:
                        return json.loads(s)
                    except Exception:
                        return {}
            return {}

        if tt == "text":
            if v is None:
                return ""
            return str(v)

        if tt == "bool":
            if isinstance(v, bool):
                return v
            if isinstance(v, (int, float)):
                return bool(v)
            s = str(v or "").strip().lower()
            if s in ("true", "1", "yes", "y", "on"):
                return True
            if s in ("false", "0", "no", "n", "off", ""):
                return False
            return False

        if tt == "int":
            if isinstance(v, bool):
                return 1 if v else 0
            if isinstance(v, int):
                return v
            try:
                return int(float(v))
            except Exception:
                return 0

        if tt == "float":
            if isinstance(v, bool):
                return 1.0 if v else 0.0
            if isinstance(v, (int, float)):
                return float(v)
            try:
                return float(v)
            except Exception:
                return 0.0

        return str(v)

    def _var_type_scoped(self, key: str) -> str | None:
        if not isinstance(key, str) or not key.strip():
            return None
        k = key.strip()
        sid = self.state.script_id or self._project.active_script
        if sid and self._is_local_key(sid, k):
            d = self._types_locals_by_script.get(sid)
            if isinstance(d, dict) and k in d:
                return str(d.get(k) or "")
        if k in self._types_global:
            return str(self._types_global.get(k) or "")
        return None

    def _coerce_layer(
        self, layer: dict[str, Any], *, include_settings: bool
    ) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in (layer or {}).items():
            if not isinstance(k, str) or not k.strip():
                continue
            kk = k.strip()
            if not include_settings and kk.startswith("settings."):
                out[kk] = v
                continue
            t = self._var_type_scoped(kk)
            out[kk] = (
                self._coerce_value_to_type(v, t)
                if t
                else self._coerce_value_to_type(v, self._infer_var_type(v))
            )
        return out

    def configure_persistence(
        self,
        *,
        save_path: Path | None,
        settings_path: Path | None,
        save_dir: Path | None = None,
        slot: int | None = None,
    ) -> None:
        self._save_path = save_path
        self._settings_path = settings_path
        self._save_dir = save_dir
        self._active_slot = int(slot) if slot is not None else None

    def _save_path_for_slot(self, slot: int | None) -> Path | None:
        s = slot
        if s is None or s <= 0:
            s = self._active_slot
        if self._save_dir is not None and s is not None and s > 0:
            return self._save_dir / f"slot{s}.json"
        return self._save_path

    def _apply_loaded_settings(self, variables: dict[str, Any]) -> list[Action]:
        # Only apply settings.* keys, and keep them global.
        for k, v in (variables or {}).items():
            if isinstance(k, str) and k.startswith("settings."):
                t = self._types_global.get(k)
                self._globals[k] = self._coerce_value_to_type(v, t) if t else v
        return self._settings_actions_from_vars()

    def apply_loaded_settings(self, variables: dict[str, Any]) -> list[Action]:
        """Apply persisted settings (settings.* vars) and return derived Actions."""
        return self._apply_loaded_settings(variables)

    def _locals_for_script(self, script_id: str | None) -> dict[str, Any]:
        if not script_id:
            return {}
        d = self._locals_by_script.get(script_id)
        if d is None:
            d = {}
            self._locals_by_script[script_id] = d
            self._local_keys_by_script.setdefault(script_id, set())
        return d

    def _is_local_key(self, script_id: str | None, key: str) -> bool:
        if not script_id or not key:
            return False
        if key.startswith("settings."):
            return False
        if key in self._locals_for_script(script_id):
            return True
        ks = self._local_keys_by_script.get(script_id)
        return bool(ks and key in ks)

    def _get_var_scoped(self, key: str, default: Any = None) -> Any:
        sid = self.state.script_id or self._project.active_script
        if self._is_local_key(sid, key):
            return self._locals_for_script(sid).get(key, default)
        return self._globals.get(key, default)

    def _set_var_scoped(self, key: str, value: Any) -> None:
        if not isinstance(key, str) or not key.strip():
            return
        k = key.strip()
        sid = self.state.script_id or self._project.active_script
        # Settings are always global (so an Options menu works from any script).
        if k.startswith("settings."):
            t = self._types_global.get(k)
            self._globals[k] = self._coerce_value_to_type(value, t) if t else value
            return
        if self._is_local_key(sid, k):
            t = None
            if sid:
                lt = self._types_locals_by_script.get(sid)
                if isinstance(lt, dict):
                    t = lt.get(k)
            self._locals_for_script(sid)[k] = (
                self._coerce_value_to_type(value, t)
                if t
                else self._coerce_value_to_type(value, self._infer_var_type(value))
            )
            return
        t = self._types_global.get(k)
        self._globals[k] = (
            self._coerce_value_to_type(value, t)
            if t
            else self._coerce_value_to_type(value, self._infer_var_type(value))
        )

    def _settings_actions_from_vars(self) -> list[Action]:
        """Derive runtime setting actions from `settings.*` variables."""

        out: list[Action] = []

        # Audio
        mute = bool(self._globals.get("settings.audio.mute", False))
        try:
            master = float(self._globals.get("settings.audio.master", 1.0))
        except Exception:
            master = 1.0
        try:
            music = float(self._globals.get("settings.audio.music", 1.0))
        except Exception:
            music = 1.0
        master = max(0.0, min(1.0, master))
        music = max(0.0, min(1.0, music))
        out.append(SetAudioAction(mute=mute, master=master, music=music))

        # UI scale
        try:
            scale = float(self._globals.get("settings.ui.scale", 1.0))
        except Exception:
            scale = 1.0
        scale = max(0.5, min(3.0, scale))
        out.append(SetUIScaleAction(scale=scale))

        # Window
        width: int | None = None
        height: int | None = None
        try:
            w = int(float(self._globals.get("settings.window.width", 0) or 0))
            if w > 0:
                width = w
        except Exception:
            width = None
        try:
            h = int(float(self._globals.get("settings.window.height", 0) or 0))
            if h > 0:
                height = h
        except Exception:
            height = None
        out.append(SetWindowAction(width=width, height=height))

        return out

    def export_settings_vars(self) -> dict[str, Any]:
        return {
            k: v
            for k, v in self._globals.items()
            if isinstance(k, str) and k.startswith("settings.")
        }

    def export_savegame(self, *, title: str = "") -> SaveGame:
        # Exclude settings.* from savegames (settings are persisted separately).
        globals_game = {
            k: v
            for k, v in self._globals.items()
            if isinstance(k, str) and not k.startswith("settings.")
        }
        locals_game = {
            sid: {
                k: v
                for k, v in d.items()
                if isinstance(k, str) and not k.startswith("settings.")
            }
            for sid, d in self._locals_by_script.items()
            if isinstance(sid, str) and isinstance(d, dict)
        }

        resume = SaveGameResume(
            script_id=self.state.script_id,
            node_id=self.state.node_id,
            call_stack=[
                list(fr)
                for fr in (self.state.call_stack or [])
                if isinstance(fr, tuple)
            ],
            waiting_for_input=bool(self.state.waiting_for_input),
            waiting_for_choice=bool(self.state.waiting_for_choice),
        )

        return SaveGame(
            version=2,
            saved_at="",
            title=title or "",
            globals=globals_game,
            locals_by_script=locals_game,
            resume=resume,
        )

    def import_savegame(self, save: SaveGame) -> list[Action]:
        # Preserve settings.* keys already loaded.
        keep_settings = self.export_settings_vars()

        self._globals = dict(self._defaults_global)
        self._globals.update(
            self._coerce_layer(dict(save.globals or {}), include_settings=False)
        )
        self._globals.update(keep_settings)

        # Reset locals to defaults, then overlay saved locals.
        self._locals_by_script = {
            sid: dict(d) for sid, d in self._defaults_locals_by_script.items()
        }
        self._local_keys_by_script = {
            sid: set(d.keys()) for sid, d in self._locals_by_script.items()
        }
        for sid, d in (save.locals_by_script or {}).items():
            if not isinstance(sid, str) or not isinstance(d, dict):
                continue
            loc = self._locals_for_script(sid)
            # Coerce locals using per-script typing when available.
            prev_sid = self.state.script_id
            self.state.script_id = sid
            try:
                loc.update(self._coerce_layer(dict(d), include_settings=False))
            finally:
                self.state.script_id = prev_sid
            self._local_keys_by_script.setdefault(sid, set()).update(d.keys())

        # Restore execution pointer.
        self.state.script_id = save.resume.script_id or self._project.active_script
        self.state.node_id = save.resume.node_id
        self.state.call_stack = []
        for fr in save.resume.call_stack or []:
            if isinstance(fr, list):
                self.state.call_stack.append(tuple(fr))

        # Clear derived UI/pause state; we will rebuild it below.
        self.state.choice_options = []
        self.state.choice_targets = []
        self.state.choice_actions = []
        self.state.widget_title = ""
        self.state.widget_spec = None
        self.state.waiting_for_sleep = False
        self.state.sleep_remaining = 0
        self.state.sleep_resume_node = None

        actions: list[Action] = []
        actions.extend(self._settings_actions_from_vars())

        # If we were paused on a node, recompute UI without applying effects.
        if save.resume.waiting_for_input or save.resume.waiting_for_choice:
            self.state.waiting_for_input = bool(save.resume.waiting_for_input)
            self.state.waiting_for_choice = bool(save.resume.waiting_for_choice)
            actions.extend(self.recompute_presentation())
            return actions

        # Otherwise, continue execution until a pause.
        self.state.waiting_for_input = False
        self.state.waiting_for_choice = False
        if self.state.node_id is None:
            actions.extend(self._seek_start())
        else:
            actions.extend(self.run_until_pause())
        return actions

    def new_game(self, *, script_id: str | None = None) -> list[Action]:
        # Preserve settings.* while resetting game state.
        settings_vars = self.export_settings_vars()
        self._globals = dict(self._defaults_global)
        self._globals.update(settings_vars)

        self._locals_by_script = {
            sid: dict(d) for sid, d in self._defaults_locals_by_script.items()
        }
        self._local_keys_by_script = {
            sid: set(d.keys()) for sid, d in self._locals_by_script.items()
        }

        sid = script_id or self._project.active_script
        self.state = VNState(script_id=sid, node_id=None)

        actions: list[Action] = []
        actions.extend(self._settings_actions_from_vars())
        actions.extend(self._seek_start())
        return actions

    def _mark_ui_built_for_active_precomp(self) -> None:
        if not self.state.call_stack:
            return
        frame = self.state.call_stack[-1]
        if not isinstance(frame, tuple) or len(frame) < 3:
            return
        mode = frame[2] if isinstance(frame[2], str) else "call"
        if mode != "precomp":
            return
        ui_required = bool(frame[3]) if len(frame) >= 4 else False
        ui_built = bool(frame[4]) if len(frame) >= 5 else False
        if ui_built:
            return

        # Rewrite last frame with ui_built=True.
        caller_sid = frame[0]
        ret = frame[1]
        self.state.call_stack[-1] = (caller_sid, ret, "precomp", ui_required, True)

    def _prune_widget_tree(self, widget: dict[str, Any]) -> dict[str, Any]:
        """Return a copy of widget tree with nodes removed when their `if` is false."""

        def _prune(node: Any) -> dict[str, Any] | None:
            if not isinstance(node, dict):
                return None

            cond = str(node.get("if", "") or "").strip()
            if cond and not self._eval_condition(cond):
                return None

            out = dict(node)
            children = out.get("children")
            if isinstance(children, list):
                pruned: list[dict[str, Any]] = []
                for ch in children:
                    pr = _prune(ch)
                    if pr is not None:
                        pruned.append(pr)
                out["children"] = pruned
            return out

        pr = _prune(widget)
        return pr if isinstance(pr, dict) else {"type": "vbox", "children": []}

    def _resolve_widget_asset_paths(self, widget: dict[str, Any]) -> dict[str, Any]:
        """Resolve widget node asset paths (e.g. image.path) to absolute paths when possible."""

        def _walk(node: Any) -> Any:
            if isinstance(node, list):
                return [_walk(x) for x in node]
            if not isinstance(node, dict):
                return node

            out = dict(node)
            t = str(out.get("type", "") or "")
            if t == "image":
                p = out.get("path")
                if isinstance(p, str) and p.strip():
                    payload = {"path": p}
                    ar = out.get("asset_root")
                    if isinstance(ar, str) and ar.strip():
                        payload["asset_root"] = ar
                    resolved = self._resolve_asset_path(payload)
                    if resolved is not None:
                        out["path"] = str(resolved)

            children = out.get("children")
            if isinstance(children, list):
                out["children"] = [_walk(x) for x in children]
            return out

        w = _walk(widget)
        return w if isinstance(w, dict) else {"type": "vbox", "children": []}

    @property
    def variables(self) -> dict[str, Any]:
        # Back-compat view: globals with locals-overrides for the active script.
        sid = self.state.script_id or self._project.active_script
        out: dict[str, Any] = dict(self._globals)
        if sid:
            out.update(self._locals_for_script(sid))
        return out

    def set_var(self, key: str, value: Any) -> None:
        self._set_var_scoped(key, value)

    def get_var(self, key: str, default: Any = None) -> Any:
        return self._get_var_scoped(key, default)

    @property
    def project(self) -> RuntimeProject:
        return self._project

    def update_project(self, project: RuntimeProject) -> None:
        """Swap the compiled project while preserving runtime state/vars.

        Used by the editor preview so parameter edits take effect without
        re-running the whole script from the start.
        """

        self._project = project

        # Refresh local-var definitions from updated project settings.
        try:
            schema = schema_from_project_settings(project.project_settings)
            locals_defaults = schema.locals_defaults_by_script or {}
            for sid, defaults in locals_defaults.items():
                if not isinstance(sid, str) or not isinstance(defaults, dict):
                    continue
                d = self._locals_for_script(sid)
                # Seed missing keys with new defaults; keep existing values.
                for k, v in defaults.items():
                    if k not in d:
                        d[k] = v
                self._local_keys_by_script.setdefault(sid, set()).update(
                    defaults.keys()
                )
        except Exception:
            pass

    def reset(self, *, script_id: str | None = None) -> list[Action]:
        sid = script_id or self._project.active_script
        self.state = VNState(script_id=sid, node_id=None)
        actions: list[Action] = []
        actions.extend(self._settings_actions_from_vars())
        actions.extend(self._seek_start())
        return actions

    def continue_dialog(self) -> list[Action]:
        """Continue after a DialogAction has been presented."""
        if not self.state.waiting_for_input:
            return []
        self.state.waiting_for_input = False
        return self._advance_once()

    def choose(self, index: int) -> list[Action]:
        if not self.state.waiting_for_choice:
            return []
        if index < 0 or index >= len(self.state.choice_targets):
            return [StatusAction("Invalid choice")]

        action = (
            self.state.choice_actions[index]
            if index < len(self.state.choice_actions)
            else None
        )
        target = (
            self.state.choice_targets[index]
            if index < len(self.state.choice_targets)
            else None
        )

        # Clear choice wait state.
        self.state.waiting_for_choice = False
        self.state.choice_options = []
        self.state.choice_targets = []
        self.state.choice_actions = []

        # Handle internal actions (checkbox toggles) without leaving the widget.
        if isinstance(action, dict) and action.get("kind") == "checkbox_toggle":
            key = str(action.get("key", "") or "").strip()
            default = bool(action.get("default", False))
            cur = bool(self._get_var_scoped(key, default)) if key else default
            new_val = not cur
            if key:
                self._set_var_scoped(key, new_val)
            self._apply_effects(
                action.get("effects_on") if new_val else action.get("effects_off")
            )

            # Re-run the current node to re-render updated widget state.
            self.state.waiting_for_choice = False
            return self._settings_actions_from_vars() + self._advance_once()

        # Handle built-in widget button actions.
        builtin = ""
        if isinstance(action, dict):
            builtin = str(action.get("builtin", "") or "").strip().lower()

        if builtin in ("save", "load", "exit", "quit", "new_game"):
            # Apply effects first (so Save captures current changes).
            if isinstance(action, dict):
                self._apply_effects(action.get("effects"))

            if builtin == "save":
                sp = self._save_path_for_slot(None)
                if sp is None:
                    return (
                        [StatusAction("Save skipped (no save path configured)")]
                        + self._settings_actions_from_vars()
                        + self._advance_once()
                    )
                try:
                    save_savegame(sp, self.export_savegame())
                    if self._settings_path is not None:
                        save_settings(
                            self._settings_path, variables=self.export_settings_vars()
                        )
                    return (
                        [StatusAction(f"Saved: {sp.name}")]
                        + self._settings_actions_from_vars()
                        + self._advance_once()
                    )
                except Exception as e:
                    return (
                        [StatusAction(f"Save failed: {e}")]
                        + self._settings_actions_from_vars()
                        + self._advance_once()
                    )

            if builtin == "load":
                sp = self._save_path_for_slot(None)
                if sp is None:
                    return (
                        [StatusAction("Load skipped (no save path configured)")]
                        + self._settings_actions_from_vars()
                        + self._advance_once()
                    )

                actions_out: list[Action] = []
                try:
                    if self._settings_path is not None:
                        st = load_settings(self._settings_path)
                        if st is not None:
                            actions_out.extend(self.apply_loaded_settings(st.variables))
                except Exception:
                    pass

                sg = load_savegame(sp)
                if sg is None:
                    actions_out.append(StatusAction(f"No save found: {sp.name}"))
                    return (
                        actions_out
                        + self._settings_actions_from_vars()
                        + self._advance_once()
                    )

                actions_out.extend(self.import_savegame(sg))
                actions_out.append(StatusAction(f"Loaded: {sp.name}"))
                return actions_out

            if builtin == "new_game":
                return [StatusAction("New game")] + self.new_game()

            # Exit/quit: end script execution; runtime host decides whether to close.
            self.state.waiting_for_input = False
            self.state.waiting_for_choice = False
            self.state.widget_title = ""
            self.state.widget_spec = None
            self.state.node_id = None
            return [StatusAction("Exit")]

        if isinstance(action, dict) and action.get("kind") == "slider_step":
            key = str(action.get("key", "") or "").strip()
            try:
                vmin = float(action.get("min", 0.0))
            except Exception:
                vmin = 0.0
            try:
                vmax = float(action.get("max", 1.0))
            except Exception:
                vmax = 1.0
            if vmax < vmin:
                vmin, vmax = vmax, vmin
            try:
                step = float(action.get("step", 0.1))
            except Exception:
                step = 0.1
            if step <= 0:
                step = 0.1
            try:
                default = float(action.get("default", vmin))
            except Exception:
                default = vmin

            try:
                cur = float(self._get_var_scoped(key, default)) if key else default
            except Exception:
                cur = default

            # Step forward; wrap to min when exceeding max.
            nv = cur + step
            if nv > vmax + 1e-9:
                nv = vmin
            # Clamp just in case.
            nv = max(vmin, min(vmax, nv))

            # Store as int if it is effectively integral.
            store: Any = nv
            if abs(nv - round(nv)) < 1e-9:
                store = int(round(nv))
            if key:
                self._set_var_scoped(key, store)
            self._apply_effects(action.get("effects"))

            # Re-run the current node to re-render updated widget state.
            self.state.waiting_for_choice = False
            return self._settings_actions_from_vars() + self._advance_once()

        if isinstance(action, dict) and action.get("kind") == "enum_cycle":
            key = str(action.get("key", "") or "").strip()
            options_raw = action.get("options", [])
            options = (
                [str(x) for x in options_raw] if isinstance(options_raw, list) else []
            )
            default = str(action.get("default", "") or "").strip()

            if not options:
                return [StatusAction("Enum has no options")]

            cur = self._get_var_scoped(key, None) if key else None
            cur_s = str(cur) if cur is not None else ""
            if cur_s in options:
                i0 = options.index(cur_s)
            elif default and default in options:
                i0 = options.index(default)
            else:
                i0 = 0

            i1 = (i0 + 1) % len(options)
            new_val = options[i1]
            if key:
                self._set_var_scoped(key, new_val)
            self._apply_effects(action.get("effects"))

            # Re-run the current node to re-render updated widget state.
            self.state.waiting_for_choice = False
            return self._settings_actions_from_vars() + self._advance_once()

        # Apply effects for navigational choices/buttons if present.
        if isinstance(action, dict):
            self._apply_effects(action.get("effects"))

        self.state.widget_title = ""
        self.state.widget_spec = None

        self.state.node_id = target
        return []

    def run_until_pause(self, *, max_steps: int = 512) -> list[Action]:
        """Run auto-advance nodes until a dialog/end pause."""
        actions: list[Action] = []
        steps = 0
        while steps < max_steps:
            steps += 1
            if self.state.waiting_for_sleep:
                break
            actions.extend(self._advance_once())
            if self.state.waiting_for_input:
                break
            if self.state.waiting_for_choice:
                break
            if self.state.node_id is None:
                break
        return actions

    def tick(self) -> list[Action]:
        """Advance one 'tick' of time.

        This is primarily used by preview/runtime render loops to progress
        util.sleep waits without user input.
        """

        if not self.state.waiting_for_sleep:
            return []

        actions: list[Action] = []

        # Multi-tick background transitions emit an action each tick.
        if self.state.bg_transition_active and self.state.bg_transition_to is not None:
            total = max(1, int(self.state.bg_transition_total or 1))
            step = min(total, int(self.state.bg_transition_step or 0) + 1)
            self.state.bg_transition_step = step
            t = float(step) / float(total)
            actions.append(
                SetBackgroundAction(
                    self.state.bg_transition_to,
                    crossfade_from=self.state.bg_transition_from,
                    crossfade_t=max(0.0, min(1.0, t)),
                )
            )
            if step >= total:
                self.state.bg_transition_active = False
                self.state.bg_transition_from = None
                self.state.bg_transition_to = None
                self.state.bg_transition_total = 0
                self.state.bg_transition_step = 0

        if self.state.sleep_remaining > 0:
            self.state.sleep_remaining -= 1

        if self.state.sleep_remaining > 0:
            return actions

        # Wake up: continue from the stored resume node.
        self.state.waiting_for_sleep = False
        self.state.node_id = self.state.sleep_resume_node
        self.state.sleep_resume_node = None
        self.state.sleep_remaining = 0
        actions.extend(self.run_until_pause())
        return actions

    def recompute_presentation(self) -> list[Action]:
        """Recompute the current dialog/widget presentation from node payload.

        This is intended for editor preview hot-reload of node parameters.
        It MUST NOT apply effects or mutate variables.
        """

        script = self.current_script()
        if script is None or not self.state.node_id:
            return []

        node = script.nodes.get(self.state.node_id)
        if node is None:
            return []

        t = node.type_name

        # Reset derived presentation state.
        self.state.choice_options = []
        self.state.choice_targets = []
        self.state.choice_actions = []
        self.state.widget_title = ""
        self.state.widget_spec = None

        if t == TYPE_DIALOG:
            speaker = self._dialog_text_input(
                script,
                self.state.node_id,
                "speaker",
                fallback=node.payload.get("speaker"),
            )
            text = self._dialog_text_input(
                script, self.state.node_id, "text", fallback=node.payload.get("text")
            )

            choices_raw = node.payload.get("choices", [])
            outs = self._outgoing(script, self.state.node_id)
            if isinstance(choices_raw, list) and choices_raw:
                options: list[str] = []
                targets: list[str | None] = []
                choice_actions_local: list[dict[str, Any] | None] = []
                for i, ch in enumerate(choices_raw):
                    if i >= len(outs):
                        break
                    if not isinstance(ch, dict):
                        continue
                    label = str(ch.get("text", "") or "").strip()
                    if not label:
                        continue
                    cond = str(ch.get("if", "") or "").strip()
                    if cond and not self._eval_condition(cond):
                        continue
                    options.append(label)
                    targets.append(outs[i])
                    choice_actions_local.append({"effects": ch.get("effects")})

                if options and targets:
                    self.state.waiting_for_choice = True
                    self.state.waiting_for_input = False
                    self.state.choice_options = options
                    self.state.choice_targets = targets
                    self.state.choice_actions = choice_actions_local
                    return [ChoiceAction(speaker=speaker, text=text, options=options)]

            self.state.waiting_for_input = True
            self.state.waiting_for_choice = False
            return [DialogAction(speaker=speaker, text=text)]

        if t == TYPE_UI_MERGE:
            title = str(node.payload.get("title", "") or "")
            mode = (
                str(node.payload.get("mode", "upstream") or "upstream").strip().lower()
            )

            widget: dict[str, Any]
            if mode == "schema":
                raw = node.payload.get("widget")
                widget = (
                    raw if isinstance(raw, dict) else {"type": "vbox", "children": []}
                )
            else:
                widget = self._build_widget_from_upstream(script, self.state.node_id)

            widget = self._prune_widget_tree(widget)
            widget = self._resolve_widget_asset_paths(widget)

            outs = self._outgoing(script, self.state.node_id)
            interactives = _collect_interactives(widget)

            options: list[str] = []
            targets: list[str | None] = []
            choice_actions_local: list[dict[str, Any] | None] = []
            button_i = 0
            for it in interactives:
                t2 = str(it.get("type", "") or "")
                if t2 == "button":
                    if not self._button_is_visible(it):
                        continue
                    label = str(it.get("text", "") or "").strip()
                    if not label:
                        continue
                    builtin = str(it.get("action", "") or "").strip().lower()
                    target = outs[button_i] if button_i < len(outs) else None
                    button_i += 1
                    options.append(label)
                    targets.append(target)
                    d: dict[str, Any] = {"effects": it.get("effects")}
                    if builtin:
                        options_dialog: list[str] = []
                        targets_dialog: list[str | None] = []
                        choice_actions_dialog_local: list[dict[str, Any] | None] = []

            self.state.widget_title = title
            self.state.widget_spec = widget
            self.state.waiting_for_choice = True
            self.state.waiting_for_input = False
            self.state.choice_options = options
            self.state.choice_targets = targets
            self.state.choice_actions = choice_actions_local
            return [WidgetAction(title=title, widget=widget, buttons=options)]
        if t == TYPE_UI_WIDGET:
            title = str(node.payload.get("title", "") or "")
                            options_dialog.append(label)
                            targets_dialog.append(outs[i])
                            choice_actions_dialog_local.append({"effects": ch.get("effects")})
                widget = self._build_widget_from_upstream(script, self.state.node_id)
                            if options_dialog and targets_dialog:
                raw = node.payload.get("widget")
                widget = (
                                self.state.choice_options = options_dialog
                                self.state.choice_targets = targets_dialog
                                self.state.choice_actions = choice_actions_dialog_local
                                return [ChoiceAction(speaker=speaker, text=text, options=options_dialog)]
            widget = self._resolve_widget_asset_paths(widget)

            outs = self._outgoing(script, self.state.node_id)
            interactives = _collect_interactives(widget)

            options: list[str] = []
            targets: list[str | None] = []
            choice_actions_local: list[dict[str, Any] | None] = []
            button_i = 0
            for it in interactives:
                t2 = str(it.get("type", "") or "")
                if t2 == "checkbox":
                    key = str(it.get("key", "") or "").strip()
                    default = bool(it.get("default", False))
                    checked = (
                        bool(self._get_var_scoped(key, default)) if key else default
                    )
                    text2 = str(it.get("text", "") or "").strip() or key or "Checkbox"
                    prefix = "[x]" if checked else "[ ]"
                    options.append(f"{prefix} {text2}")
                    targets.append(None)
                    choice_actions_local.append(
                        {
                            "kind": "checkbox_toggle",
                            "key": key,
                            "default": default,
                            "effects_on": it.get("effects_on", []),
                            "effects_off": it.get("effects_off", []),
                        }
                    )
                    continue

                if t2 == "slider":
                    key = str(it.get("key", "") or "").strip()
                    text2 = str(it.get("text", "") or "").strip() or key or "Slider"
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
                    try:
                        step = float(it.get("step", 0.1))
                    except Exception:
                        step = 0.1
                    if step <= 0:
                        step = 0.1
                    try:
                        default = float(it.get("default", vmin))
                    except Exception:
                        default = vmin
                    try:
                        cur = (
                            float(self._get_var_scoped(key, default))
                            if key
                            else default
                        )
                    except Exception:
                        cur = default
                    cur = max(vmin, min(vmax, cur))
                            options_merge: list[str] = []
                            targets_merge: list[str | None] = []
                            choice_actions_merge_local: list[dict[str, Any] | None] = []
                    options.append(f"{text2}: {cur_s}")
                    targets.append(None)
                    actions.append(
                        {
                            "kind": "slider_step",
                            "key": key,
                            "min": vmin,
                            "max": vmax,
                            "step": step,
                            "default": default,
                            "effects": it.get("effects", []),
                        }
                    )
                    continue

                if t2 in ("radio", "dropdown"):
                    key = str(it.get("key", "") or "").strip()
                    text2 = str(it.get("text", "") or "").strip() or key or "Enum"
                    opts_raw = it.get("options", [])
                    opts = (
                        [str(x) for x in opts_raw] if isinstance(opts_raw, list) else []
                    )
                    default = str(it.get("default", "") or "").strip()
                    cur_val = str(
                            self.state.choice_options = options_merge
                            self.state.choice_targets = targets_merge
                            self.state.choice_actions = choice_actions_merge_local
                        if default and default in opts:
                            cur_val = default
                        elif opts:
                            cur_val = opts[0]
                    marker = "(o)" if t2 == "radio" else "[v]"
                    options.append(f"{marker} {text2}: {cur_val}")
                    targets.append(None)
                    actions.append(
                        {
                            "kind": "enum_cycle",
                            "key": key,
                            "options": opts,
                            "default": default,
                            "effects": it.get("effects", []),
                        }
                    )
                    continue

                if t2 == "button":
                    if not self._button_is_visible(it):
                        continue
                    label = str(it.get("text", "") or "").strip()
                    if not label:
                        continue
                    builtin = str(it.get("action", "") or "").strip().lower()
                    target = outs[button_i] if button_i < len(outs) else None
                    button_i += 1
                    options.append(label)
                    targets.append(target)
                    d: dict[str, Any] = {"effects": it.get("effects")}
                    if builtin:
                        d["builtin"] = builtin
                    actions.append(d)
                    continue

            if options and targets:
                self.state.waiting_for_choice = True
                self.state.waiting_for_input = False
                self.state.choice_options = options
                self.state.choice_targets = targets
                self.state.choice_actions = actions
                self.state.widget_title = title
                self.state.widget_spec = widget
                return [WidgetAction(title=title, widget=widget, buttons=options)]
            self.state.waiting_for_choice = False
            self.state.waiting_for_input = False
            return [StatusAction("Widget: no visible buttons")]

        return []

    def current_script(self) -> RuntimeScript | None:
        sid = self.state.script_id
        if not sid:
            return None
        return self._project.scripts.get(sid)

    def current_node(self):
        script = self.current_script()
        if not script:
            return None
        if not self.state.node_id:
            return None
        return script.nodes.get(self.state.node_id)

    def _seek_start(self) -> list[Action]:
        script = self.current_script()
        if not script:
            self.state.node_id = None
            return [StatusAction("(no script)")]

        starts: list[str] = []
        for nid, n in script.nodes.items():
            if n.type_name == TYPE_START:
                starts.append(nid)
                continue
            if (
                n.type_name == TYPE_BOUNDARY
                and str(n.payload.get("mode", "start") or "start").strip().lower()
                == "start"
            ):
                starts.append(nid)
        starts.sort()
        self.state.node_id = starts[0] if starts else None
        if self.state.node_id is None:
            return [StatusAction(f"No Start node in script {script.name}")]

        # Auto-run through Start node.
        return self.run_until_pause()

    def _seek_start_tag(self, tag: str) -> list[Action]:
        tag = str(tag or "").strip()
        if not tag:
            return self._seek_start()

        script = self.current_script()
        if not script:
            self.state.node_id = None
            return [StatusAction("(no script)")]

        tagged: list[str] = []
        for nid, n in script.nodes.items():
            if n.type_name == TYPE_START:
                tags = n.payload.get("tags", [])
            elif (
                n.type_name == TYPE_BOUNDARY
                and str(n.payload.get("mode", "start") or "start").strip().lower()
                == "start"
            ):
                tags = n.payload.get("tags", [])
            else:
                continue
            if isinstance(tags, list) and tag in {str(t) for t in tags}:
                tagged.append(nid)

        starts = tagged
        if not starts:
            starts = []
            for nid, n in script.nodes.items():
                if n.type_name == TYPE_START:
                    starts.append(nid)
                elif (
                    n.type_name == TYPE_BOUNDARY
                    and str(n.payload.get("mode", "start") or "start").strip().lower()
                    == "start"
                ):
                    starts.append(nid)
        starts.sort()
        self.state.node_id = starts[0] if starts else None
        if self.state.node_id is None:
            return [StatusAction(f"No Start node in script {script.name}")]
        return self.run_until_pause()

    def _advance_once(self) -> list[Action]:
        script = self.current_script()
        if not script or not self.state.node_id:
            return []

        # Sleeping pauses execution until tick() advances time.
        if self.state.waiting_for_sleep:
            return []

        node = script.nodes.get(self.state.node_id)
        if node is None:
            self.state.node_id = None
            return []

        t = node.type_name
        if t == TYPE_NOOP:
            self.state.node_id = self._next_node(script, self.state.node_id)
            return []

        if t == TYPE_START:
            self.state.node_id = self._next_node(script, self.state.node_id)
            return []

        if t == TYPE_BOUNDARY:
            mode = str(node.payload.get("mode", "start") or "start").strip().lower()
            if mode == "start":
                self.state.node_id = self._next_node(script, self.state.node_id)
                return []
            if mode == "end":
                # Treat as End.
                t = TYPE_END

        if t == TYPE_VN_SET_PROPERTY:
            prop = (
                str(node.payload.get("property", "background") or "background")
                .strip()
                .lower()
            )
            if prop == "background":
                t = TYPE_SET_BACKGROUND
            elif prop == "sound":
                t = TYPE_SET_SOUND

        if t == TYPE_SET_BACKGROUND:
            self._apply_effects(node.payload.get("effects"))
            bg_payload = dict(node.payload or {})
            v_path = self._data_input_or_payload(
                script, self.state.node_id, "path", "path"
            )
            if v_path is not None:
                bg_payload["path"] = str(v_path)
            v_tr = self._data_input_or_payload(
                script, self.state.node_id, "transition", "transition"
            )
            if v_tr is not None:
                bg_payload["transition"] = str(v_tr)
            v_ticks = self._data_input_or_payload(
                script, self.state.node_id, "transition_ticks", "transition_ticks"
            )
            if v_ticks is not None:
                try:
                    bg_payload["transition_ticks"] = float(
                        self._coerce_value_to_type(v_ticks, "float")
                    )
                except Exception:
                    bg_payload["transition_ticks"] = v_ticks

            p = self._resolve_asset_path(bg_payload)

            # Optional multi-tick crossfade.
            mode = str(bg_payload.get("transition", "") or "").strip().lower()
            raw_ticks = bg_payload.get("transition_ticks", 0.0)
            try:
                ticks = int(float(raw_ticks))
            except Exception:
                ticks = 0

            # Back-compat: older graphs used transition_ticks without a mode.
            if not mode:
                mode = "crossfade" if ticks > 0 else "instant"

            if mode != "crossfade":
                ticks = 0

            from_p = self.state.current_bg_path
            # Track the "intended" background immediately (for subsequent nodes/preview state).
            self.state.current_bg_path = p

            if ticks > 0 and from_p is not None and p is not None and from_p != p:
                ticks = max(1, ticks)
                self.state.bg_transition_active = True
                self.state.bg_transition_from = from_p
                self.state.bg_transition_to = p
                self.state.bg_transition_total = ticks
                self.state.bg_transition_step = 0

                self.state.waiting_for_sleep = True
                self.state.sleep_remaining = ticks
                self.state.sleep_resume_node = self._next_node(
                    script, self.state.node_id
                )

                # Emit initial (t=0) frame so the renderer can set up.
                return [SetBackgroundAction(p, crossfade_from=from_p, crossfade_t=0.0)]

            # Instant background change.
            self.state.bg_transition_active = False
            self.state.bg_transition_from = None
            self.state.bg_transition_to = None
            self.state.bg_transition_total = 0
            self.state.bg_transition_step = 0
            self.state.node_id = self._next_node(script, self.state.node_id)
            return [SetBackgroundAction(p)]

        if t == TYPE_SET_SOUND:
            self._apply_effects(node.payload.get("effects"))
            snd_payload = dict(node.payload or {})
            v_path = self._data_input_or_payload(
                script, self.state.node_id, "path", "path"
            )
            if v_path is not None:
                snd_payload["path"] = str(v_path)
            v_loop = self._data_input_or_payload(
                script, self.state.node_id, "loop", "loop"
            )
            if v_loop is not None:
                try:
                    snd_payload["loop"] = bool(
                        self._coerce_value_to_type(v_loop, "bool")
                    )
                except Exception:
                    snd_payload["loop"] = v_loop
            v_vol = self._data_input_or_payload(
                script, self.state.node_id, "volume", "volume"
            )
            if v_vol is not None:
                try:
                    snd_payload["volume"] = float(
                        self._coerce_value_to_type(v_vol, "float")
                    )
                except Exception:
                    snd_payload["volume"] = v_vol

            p = self._resolve_asset_path(snd_payload)
            loop = bool(snd_payload.get("loop", False))
            try:
                volume = float(snd_payload.get("volume", 1.0))
            except Exception:
                volume = 1.0
            volume = max(0.0, min(1.0, volume))
            self.state.node_id = self._next_node(script, self.state.node_id)
            return [SetSoundAction(p, loop=loop, volume=volume)]

        if t == TYPE_UTIL_SET_PROPERTY:
            prop = (
                str(node.payload.get("property", "window") or "window").strip().lower()
            )
            if prop == "window":
                t = TYPE_SET_WINDOW
            elif prop == "ui_scale":
                t = TYPE_SET_UI_SCALE
            elif prop == "audio":
                t = TYPE_SET_AUDIO

        if t == TYPE_SET_WINDOW:
            self._apply_effects(node.payload.get("effects"))
            width: int | None = None
            height: int | None = None
            try:
                wv = self._data_input_or_payload(
                    script, self.state.node_id, "width", "width"
                )
                w = int(float(self._coerce_value_to_type(wv, "float") or 0))
                if w > 0:
                    width = w
            except Exception:
                width = None
            try:
                hv = self._data_input_or_payload(
                    script, self.state.node_id, "height", "height"
                )
                h = int(float(self._coerce_value_to_type(hv, "float") or 0))
                if h > 0:
                    height = h
            except Exception:
                height = None
            self.state.node_id = self._next_node(script, self.state.node_id)
            return [SetWindowAction(width=width, height=height)]

        if t == TYPE_SET_UI_SCALE:
            self._apply_effects(node.payload.get("effects"))
            try:
                sv = self._data_input_or_payload(
                    script, self.state.node_id, "scale", "scale"
                )
                if sv is not None:
                    scale = float(self._coerce_value_to_type(sv, "float") or 1.0)
                else:
                    scale = float(node.payload.get("scale", 1.0))
            except Exception:
                scale = 1.0
            scale = max(0.5, min(3.0, scale))
            self.state.node_id = self._next_node(script, self.state.node_id)
            return [SetUIScaleAction(scale=scale)]

        if t == TYPE_SET_AUDIO:
            self._apply_effects(node.payload.get("effects"))
            mv = self._data_input_or_payload(script, self.state.node_id, "mute", "mute")
            if mv is not None:
                try:
                    mute = bool(self._coerce_value_to_type(mv, "bool"))
                except Exception:
                    mute = bool(mv)
            else:
                mute = bool(node.payload.get("mute", False))
            try:
                master_v = self._data_input_or_payload(
                    script, self.state.node_id, "master", "master"
                )
                if master_v is not None:
                    master = float(self._coerce_value_to_type(master_v, "float") or 1.0)
                else:
                    master = float(node.payload.get("master", 1.0))
            except Exception:
                master = 1.0
            try:
                music_v = self._data_input_or_payload(
                    script, self.state.node_id, "music", "music"
                )
                if music_v is not None:
                    music = float(self._coerce_value_to_type(music_v, "float") or 1.0)
                else:
                    music = float(node.payload.get("music", 1.0))
            except Exception:
                music = 1.0
            master = max(0.0, min(1.0, master))
            music = max(0.0, min(1.0, music))
            self.state.node_id = self._next_node(script, self.state.node_id)
            return [SetAudioAction(mute=mute, master=master, music=music)]

        if t == TYPE_SLEEP:
            # Equivalent to "wait": pause execution for N ticks.
            raw = node.payload.get("ticks", 0.0)
            try:
                ticks = int(float(raw))
            except Exception:
                ticks = 0
            ticks = max(1, ticks)

            self.state.waiting_for_sleep = True
            self.state.sleep_remaining = ticks
            self.state.sleep_resume_node = self._next_node(script, self.state.node_id)
            return [StatusAction(f"Sleep: {ticks} tick(s)")]

        if t == TYPE_SAVE_GAME:
            raw_slot = node.payload.get("slot", 0.0)
            try:
                slot = int(float(raw_slot))
            except Exception:
                slot = 0
            title = str(node.payload.get("title", "") or "")
            sp = self._save_path_for_slot(slot)
            if sp is None:
                self.state.node_id = self._next_node(script, self.state.node_id)
                return [StatusAction("Save skipped (no save path configured)")]

            try:
                save_savegame(sp, self.export_savegame(title=title))
                if self._settings_path is not None:
                    save_settings(
                        self._settings_path, variables=self.export_settings_vars()
                    )
                self.state.node_id = self._next_node(script, self.state.node_id)
                return [StatusAction(f"Saved: {sp.name}")]
            except Exception as e:
                self.state.node_id = self._next_node(script, self.state.node_id)
                return [StatusAction(f"Save failed: {e}")]

        if t == TYPE_LOAD_GAME:
            raw_slot = node.payload.get("slot", 0.0)
            try:
                slot = int(float(raw_slot))
            except Exception:
                slot = 0
            sp = self._save_path_for_slot(slot)
            if sp is None:
                self.state.node_id = self._next_node(script, self.state.node_id)
                return [StatusAction("Load skipped (no save path configured)")]

            # Load settings first (they're independent of save slots).
            actions: list[Action] = []
            if self._settings_path is not None:
                st = load_settings(self._settings_path)
                if st is not None:
                    actions.extend(self._apply_loaded_settings(st.variables))

            sg = load_savegame(sp)
            if sg is None:
                self.state.node_id = self._next_node(script, self.state.node_id)
                return actions + [StatusAction(f"No save found: {sp.name}")]

            # Successful load: import_savegame handles pausing/recompute.
            return actions + self.import_savegame(sg)

        if t == TYPE_NEW_GAME:
            raw_script = str(node.payload.get("script_id", "") or "").strip()
            sid = raw_script if raw_script else None
            return [StatusAction("New game")] + self.new_game(script_id=sid)

        if t == TYPE_DIALOG:
            speaker = self._dialog_text_input(
                script,
                self.state.node_id,
                "speaker",
                fallback=node.payload.get("speaker"),
            )
            text = self._dialog_text_input(
                script, self.state.node_id, "text", fallback=node.payload.get("text")
            )
            self._apply_effects(node.payload.get("effects"))

            choices_raw = node.payload.get("choices", [])
            outs = self._outgoing(script, self.state.node_id)
            if isinstance(choices_raw, list) and choices_raw:
                options: list[str] = []
                targets: list[str | None] = []
                actions: list[dict[str, Any] | None] = []
                for i, ch in enumerate(choices_raw):
                    if i >= len(outs):
                        break
                    if not isinstance(ch, dict):
                        continue
                    label = str(ch.get("text", "") or "").strip()
                    if not label:
                        continue
                    cond = str(ch.get("if", "") or "").strip()
                    if cond and not self._eval_condition(cond):
                        continue
                    options.append(label)
                    targets.append(outs[i])
                    actions.append({"effects": ch.get("effects")})

                if options and targets:
                    self.state.waiting_for_choice = True
                    self.state.choice_options = options
                    self.state.choice_targets = targets
                    self.state.choice_actions = actions
                    return [ChoiceAction(speaker=speaker, text=text, options=options)]

            self.state.waiting_for_input = True
            return [DialogAction(speaker=speaker, text=text)]

        if t == TYPE_INVOKE:
            mode = str(node.payload.get("mode", "call") or "call").strip().lower()
            if mode in ("precomp", "open_precomp"):
                # Execute the same path as precomp/open.precomp but with optional UI requirement.
                self._apply_effects(node.payload.get("effects"))
                raw_target = str(node.payload.get("script_id", "") or "").strip()
                entry_tag = str(node.payload.get("entry_tag", "") or "").strip()

                outs = self._outgoing(script, self.state.node_id)
                cont = outs[0] if outs else None

                target = raw_target
                if mode == "open_precomp" and not target:
                    target = script.id

                if not target or target not in self._project.scripts:
                    self.state.node_id = cont
                    return [StatusAction(f"Missing script target: {target!r}")]

                ui_required = bool(node.payload.get("ui_required", False))
                self.state.call_stack.append(
                    (script.id, self.state.node_id, "precomp", ui_required, False)
                )

                self.state.script_id = target
                self.state.node_id = None
                self.state.waiting_for_input = False
                self.state.waiting_for_choice = False
                return [
                    StatusAction(f"Precomp: {self._project.scripts[target].name}")
                ] + self._seek_start_tag(entry_tag)

            # call/jump
            self._apply_effects(node.payload.get("effects"))
            target = str(node.payload.get("script_id", "") or "").strip()
            outs = self._outgoing(script, self.state.node_id)
            cont = outs[0] if outs else None

            if mode == "jump":
                self.state.call_stack = []
            else:
                self.state.call_stack.append((script.id, cont, "call"))

            if not target or target not in self._project.scripts:
                self.state.node_id = cont
                return [StatusAction(f"Missing script target: {target!r}")]

            self.state.script_id = target
            self.state.node_id = None
            self.state.waiting_for_input = False
            return [
                StatusAction(f"Jump to script: {self._project.scripts[target].name}")
            ] + self._seek_start()

        if t == TYPE_UI_MERGE:
            # Present UI for this merge node and pause.
            self._apply_effects(node.payload.get("effects"))

            # If we are executing inside a UI-required precomp frame, this counts as "UI built".
            self._mark_ui_built_for_active_precomp()

            stack_id = str(node.payload.get("stack", "a") or "a").strip() or "a"
            title = str(node.payload.get("title", "") or "")

            def _incoming_flow_node(nid: str) -> str | None:
                for e in script.edges:
                    if getattr(e, "kind", "flow") != "flow":
                        continue
                    if e.dst_node != nid:
                        continue
                    if str(e.dst_socket or "") != "in":
                        continue
                    return e.src_node
                return None

            # Walk upstream and collect merge nodes for this stack_id.
            merges_rev: list[str] = []
            cur = self.state.node_id
            hops = 0
            seen: set[str] = set()
            while cur and cur not in seen and hops < 2048:
                seen.add(cur)
                n2 = script.nodes.get(cur)
                if n2 is not None and n2.type_name == TYPE_UI_MERGE:
                    sid2 = str(n2.payload.get("stack", "a") or "a").strip() or "a"
                    if sid2 == stack_id:
                        merges_rev.append(cur)
                cur = _incoming_flow_node(cur)
                hops += 1

            merges = list(reversed(merges_rev))

            def _widget_for_merge(nid: str) -> dict[str, Any]:
                n3 = script.nodes.get(nid)
                if n3 is None:
                    return {"type": "vbox", "children": []}
                mode2 = (
                    str(n3.payload.get("mode", "upstream") or "upstream")
                    .strip()
                    .lower()
                )
                if mode2 == "schema":
                    raw = n3.payload.get("widget")
                    w2 = (
                        raw
                        if isinstance(raw, dict)
                        else {"type": "vbox", "children": []}
                    )
                else:
                    w2 = self._build_widget_from_upstream(script, nid)
                w2 = self._prune_widget_tree(w2)
                w2 = self._resolve_widget_asset_paths(w2)
                return w2

            stack_widgets = [_widget_for_merge(mid) for mid in merges]
            self.state.ui_stacks[stack_id] = stack_widgets

            widget = (
                stack_widgets[-1] if stack_widgets else {"type": "vbox", "children": []}
            )

            # Map button interactives to outgoing flow edges by order.
            outs = self._outgoing(script, self.state.node_id)
            interactives = _collect_interactives(widget)

            options: list[str] = []
            targets: list[str | None] = []
            actions: list[dict[str, Any] | None] = []
            button_i = 0
            for it in interactives:
                t2 = str(it.get("type", "") or "")
                if t2 != "button":
                    continue
                if not self._button_is_visible(it):
                    continue
                label = str(it.get("text", "") or "").strip()
                if not label:
                    continue
                builtin = str(it.get("action", "") or "").strip().lower()
                target = outs[button_i] if button_i < len(outs) else None
                button_i += 1
                options.append(label)
                targets.append(target)
                d: dict[str, Any] = {"effects": it.get("effects")}
                if builtin:
                    d["builtin"] = builtin
                actions.append(d)

            self.state.widget_title = title
            self.state.widget_spec = widget
            self.state.waiting_for_choice = True
            self.state.waiting_for_input = False
            self.state.choice_options = options
            self.state.choice_targets = targets
            self.state.choice_actions = actions
            return [WidgetAction(title=title, widget=widget, buttons=options)]

        if t == TYPE_UI_WIDGET:
            self._apply_effects(node.payload.get("effects"))
            title = str(node.payload.get("title", "") or "")
            mode = str(node.payload.get("mode", "schema") or "schema").strip().lower()

            # If we are executing inside a UI precomp, this counts as "UI built".
            self._mark_ui_built_for_active_precomp()

            widget: dict[str, Any]
            if mode == "upstream":
                widget = self._build_widget_from_upstream(script, self.state.node_id)
            else:
                raw = node.payload.get("widget")
                widget = (
                    raw if isinstance(raw, dict) else {"type": "vbox", "children": []}
                )

            # Apply generic visibility gating (`if`) for all widget nodes.
            widget = self._prune_widget_tree(widget)
            widget = self._resolve_widget_asset_paths(widget)

            outs = self._outgoing(script, self.state.node_id)
            interactives = _collect_interactives(widget)

            options: list[str] = []
            targets: list[str | None] = []
            actions: list[dict[str, Any] | None] = []
            button_i = 0
            for it in interactives:
                t2 = str(it.get("type", "") or "")
                if t2 == "checkbox":
                    key = str(it.get("key", "") or "").strip()
                    default = bool(it.get("default", False))
                    checked = (
                        bool(self._get_var_scoped(key, default)) if key else default
                    )
                    text2 = str(it.get("text", "") or "").strip() or key or "Checkbox"
                    prefix = "[x]" if checked else "[ ]"
                    options.append(f"{prefix} {text2}")
                    targets.append(None)
                    choice_actions_local.append(
                        {
                            "kind": "checkbox_toggle",
                            "key": key,
                            "default": default,
                            "effects_on": it.get("effects_on", []),
                            "effects_off": it.get("effects_off", []),
                        }
                    )
                    continue

                if t2 == "slider":
                    key = str(it.get("key", "") or "").strip()
                    text2 = str(it.get("text", "") or "").strip() or key or "Slider"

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
                    try:
                        step = float(it.get("step", 0.1))
                    except Exception:
                        step = 0.1
                    if step <= 0:
                        step = 0.1
                    try:
                        default = float(it.get("default", vmin))
                    except Exception:
                        default = vmin

                    try:
                        cur = (
                            float(self._get_var_scoped(key, default))
                            if key
                            else default
                        )
                    except Exception:
                        cur = default
                    cur = max(vmin, min(vmax, cur))

                    # Display int when near-integral.
                    disp: str
                    if abs(cur - round(cur)) < 1e-9:
                        disp = str(int(round(cur)))
                    else:
                        disp = f"{cur:.3f}".rstrip("0").rstrip(".")

                    options.append(f"{text2}: {disp}")
                    targets.append(None)
                    actions.append(
                        {
                            "kind": "slider_step",
                            "key": key,
                            "min": vmin,
                            "max": vmax,
                            "step": step,
                            "default": default,
                            "effects": it.get("effects", []),
                        }
                    )
                    continue

                if t2 in ("radio", "dropdown"):
                    key = str(it.get("key", "") or "").strip()
                    text2 = (
                        str(it.get("text", "") or "").strip()
                        or key
                        or ("Radio" if t2 == "radio" else "Dropdown")
                    )

                    opts_raw = it.get("options", [])
                    opts = (
                        [str(x) for x in opts_raw] if isinstance(opts_raw, list) else []
                    )
                    default = str(it.get("default", "") or "").strip()

                    cur_val = ""
                    if key:
                        v = self._get_var_scoped(key, None)
                        cur_val = str(v) if v is not None else ""
                    if cur_val not in opts:
                        if default and default in opts:
                            cur_val = default
                        elif opts:
                            cur_val = opts[0]

                    marker = "(o)" if t2 == "radio" else "[v]"
                    options.append(f"{marker} {text2}: {cur_val}")
                    targets.append(None)
                    actions.append(
                        {
                            "kind": "enum_cycle",
                            "key": key,
                            "options": opts,
                            "default": default,
                            "effects": it.get("effects", []),
                        }
                    )
                    continue

                if t2 == "button":
                    if not self._button_is_visible(it):
                        continue
                    label = str(it.get("text", "") or "").strip()
                    if not label:
                        continue
                    builtin = str(it.get("action", "") or "").strip().lower()
                    target = outs[button_i] if button_i < len(outs) else None
                    button_i += 1
                    options.append(label)
                    targets.append(target)
                    d: dict[str, Any] = {"effects": it.get("effects")}
                    if builtin:
                        d["builtin"] = builtin
                    actions.append(d)
                    continue

            if options and targets:
                self.state.waiting_for_choice = True
                self.state.choice_options = options
                self.state.choice_targets = targets
                self.state.choice_actions = actions
                self.state.widget_title = title
                self.state.widget_spec = widget
                return [WidgetAction(title=title, widget=widget, buttons=options)]

            # No visible buttons => just auto-advance.
            self.state.node_id = self._next_node(script, self.state.node_id)
            return [StatusAction("Widget: no visible buttons")]

        if t in (TYPE_UI_PRECOMP, TYPE_PRECOMP, TYPE_OPEN_PRECOMP):
            self._apply_effects(node.payload.get("effects"))
            raw_target = str(node.payload.get("script_id", "") or "").strip()
            entry_tag = str(node.payload.get("entry_tag", "") or "").strip()

            outs = self._outgoing(script, self.state.node_id)
            cont = outs[0] if outs else None

            # open.precomp allows blank script_id to mean "current".
            target = raw_target
            if t == TYPE_OPEN_PRECOMP and not target:
                target = script.id

            if not target or target not in self._project.scripts:
                self.state.node_id = cont
                label = "widget script" if t == TYPE_UI_PRECOMP else "script"
                return [StatusAction(f"Missing {label} target: {target!r}")]

            # Push a precomp frame. return_ref is the node id in caller.
            # ui.precomp historically hard-requires a WidgetAction before End.
            ui_required = t == TYPE_UI_PRECOMP
            self.state.call_stack.append(
                (script.id, self.state.node_id, "precomp", ui_required, False)
            )

            self.state.script_id = target
            self.state.node_id = None
            self.state.waiting_for_input = False
            self.state.waiting_for_choice = False
            return [
                StatusAction(f"Precomp: {self._project.scripts[target].name}")
            ] + self._seek_start_tag(entry_tag)

        if t == TYPE_UI_VALIDATE:
            # Validate that a ui.widget was shown since entering the current precomp.
            if self.state.call_stack:
                frame = self.state.call_stack[-1]
                if (
                    isinstance(frame, tuple)
                    and len(frame) >= 3
                    and str(frame[2]) == "precomp"
                ):
                    ui_built = bool(frame[4]) if len(frame) >= 5 else False
                    if not ui_built:
                        # Abort this precomp (unwind to caller) but do not continue execution.
                        caller_sid = str(frame[0]) if len(frame) >= 1 else ""
                        self.state.call_stack.pop()
                        self.state.script_id = caller_sid or self.state.script_id
                        self.state.node_id = None
                        self.state.waiting_for_input = False
                        self.state.waiting_for_choice = False
                        return [
                            StatusAction("UI validation failed: no ui.widget was shown")
                        ]

            self.state.node_id = self._next_node(script, self.state.node_id)
            return [StatusAction("UI validated")]

        if t == TYPE_BRANCH:
            self._apply_effects(node.payload.get("effects"))
            outs = self._outgoing(script, self.state.node_id)
            expr = str(node.payload.get("expr", "") or "").strip()
            cond_src = self._incoming_data_source(
                script, self.state.node_id, "condition"
            )
            if cond_src is not None:
                try:
                    v = self._eval_data(
                        script, cond_src[0], socket=cond_src[1], visited=set()
                    )
                    cond = bool(self._coerce_value_to_type(v, "bool"))
                except Exception:
                    cond = False
            else:
                cond = self._eval_condition(expr)
            chosen: str | None = None

            # Prefer explicit socket mapping (out=true, out2=false) when present.
            out_true = self._outgoing_socket(script, self.state.node_id, "out")
            out_false = self._outgoing_socket(script, self.state.node_id, "out2")
            if out_true is not None or out_false is not None:
                chosen = out_true if cond else out_false
                if chosen is None:
                    chosen = out_true or out_false
            elif outs:
                # Legacy: edge order determines true/false.
                chosen = outs[0] if cond else (outs[1] if len(outs) > 1 else outs[0])

            self.state.node_id = chosen
            return [
                StatusAction(
                    f"Branch: {expr or '(empty)'} -> {'true' if cond else 'false'}"
                )
            ]

        if t == TYPE_VARS_SET:
            key = str(node.payload.get("key", "") or "").strip()
            raw = str(node.payload.get("value", "") or "").strip()

            src = self._incoming_data_source(script, self.state.node_id, "value")
            if key and src is not None:
                v = self._eval_data(script, src[0], socket=src[1], visited=set())
                self._set_var_scoped(key, v)
                self.state.node_id = self._next_node(script, self.state.node_id)
                return [StatusAction(f"Set {key}")]

            if key:
                self._set_var_scoped(key, self._parse_literal_string(raw))
            self.state.node_id = self._next_node(script, self.state.node_id)
            return [StatusAction(f"Set {key}") if key else StatusAction("Set var")]

        if t == TYPE_VARS_GET:
            key = str(node.payload.get("key", "") or "").strip()
            val = self._get_var_scoped(key, None) if key else None
            self.state.node_id = self._next_node(script, self.state.node_id)
            return [StatusAction(f"Var {key} = {val}") if key else StatusAction("Var")]

        if t == TYPE_VARS_BRANCH:
            self._apply_effects(node.payload.get("effects"))
            outs = self._outgoing(script, self.state.node_id)
            key = str(node.payload.get("key", "") or "").strip()
            op = str(node.payload.get("op", "==") or "==").strip()
            raw = str(node.payload.get("value", "") or "").strip()

            lhs = self._get_var_scoped(key, None) if key else None
            rhs = self._parse_literal_string(raw)
            cond = False

            def _try_float(x: Any) -> float | None:
                if isinstance(x, bool):
                    return None
                if isinstance(x, (int, float)):
                    return float(x)
                s = str(x or "").strip()
                if not s:
                    return None
                try:
                    return float(s)
                except Exception:
                    return None

            if op in (">", ">=", "<", "<="):
                lf = _try_float(lhs)
                rf = _try_float(rhs)
                if lf is None or rf is None:
                    cond = False
                elif op == ">":
                    cond = lf > rf
                elif op == ">=":
                    cond = lf >= rf
                elif op == "<":
                    cond = lf < rf
                elif op == "<=":
                    cond = lf <= rf
            else:
                # Equality: if both are numeric-like, compare numerically; else compare raw.
                lf = _try_float(lhs)
                rf = _try_float(rhs)
                if lf is not None and rf is not None:
                    cond = (lf == rf) if op == "==" else (lf != rf)
                else:
                    cond = (lhs == rhs) if op == "==" else (lhs != rhs)

            chosen: str | None = None

            out_true = self._outgoing_socket(script, self.state.node_id, "out")
            out_false = self._outgoing_socket(script, self.state.node_id, "out2")
            if out_true is not None or out_false is not None:
                chosen = out_true if cond else out_false
                if chosen is None:
                    chosen = out_true or out_false
            elif outs:
                chosen = outs[0] if cond else (outs[1] if len(outs) > 1 else outs[0])

            self.state.node_id = chosen
            expr = " ".join([x for x in (key, op, raw) if x])
            return [
                StatusAction(
                    f"Var Branch: {expr or '(empty)'} -> {'true' if cond else 'false'}"
                )
            ]

        if t in (TYPE_CALL_SCRIPT, TYPE_JUMP_SCRIPT):
            self._apply_effects(node.payload.get("effects"))
            target = str(node.payload.get("script_id", "") or "").strip()
            outs = self._outgoing(script, self.state.node_id)
            cont = outs[0] if outs else None

            if t == TYPE_JUMP_SCRIPT:
                self.state.call_stack = []
            else:
                # Call script: push continuation in current script.
                self.state.call_stack.append((script.id, cont, "call"))

            if not target or target not in self._project.scripts:
                # Invalid target; just continue locally.
                self.state.node_id = cont
                return [StatusAction(f"Missing script target: {target!r}")]

            self.state.script_id = target
            self.state.node_id = None
            self.state.waiting_for_input = False
            return [
                StatusAction(f"Jump to script: {self._project.scripts[target].name}")
            ] + self._seek_start()

        if t == TYPE_END:
            # Return to caller if we have one.
            if self.state.call_stack:
                end_node_id = self.state.node_id
                frame = self.state.call_stack.pop()
                mode = "call"
                caller_sid: str | None = None
                ret: str | None = None
                ui_required = False
                ui_built = False
                if isinstance(frame, tuple) and len(frame) >= 2:
                    caller_sid = frame[0]
                    ret = frame[1]
                    if len(frame) >= 3 and isinstance(frame[2], str):
                        mode = frame[2]
                    if len(frame) >= 4:
                        ui_required = bool(frame[3])
                    if len(frame) >= 5:
                        ui_built = bool(frame[4])

                # Return label is managed internally; fall back to end node id if missing.
                return_label = str(node.payload.get("return", "") or "").strip() or str(
                    end_node_id or "default"
                )

                if caller_sid is None:
                    self.state.node_id = None
                    return [StatusAction("Return")]

                if mode == "precomp":
                    caller_script = self._project.scripts.get(caller_sid)
                    precomp_id = ret
                    target_node: str | None = None
                    if caller_script is not None and precomp_id:
                        outs = self._outgoing(caller_script, precomp_id)
                        idx: int | None = None
                        pre = caller_script.nodes.get(precomp_id)
                        if pre is not None:
                            # Prefer explicit End-node-id mapping (editor-selected).
                            raw_ids = pre.payload.get("return_end_ids", [])
                            if isinstance(raw_ids, list) and end_node_id:
                                ids = [str(x) for x in raw_ids if str(x).strip()]
                                if end_node_id in ids:
                                    idx = ids.index(end_node_id)

                            # Back-compat: map by End.return label.
                            raw = pre.payload.get("returns", [])
                            if isinstance(raw, list):
                                labels = [str(x) for x in raw if str(x).strip()]
                                if idx is None and return_label in labels:
                                    idx = labels.index(return_label)
                        if outs:
                            use = idx if isinstance(idx, int) else 0
                            target_node = outs[use] if use < len(outs) else outs[0]

                    # Hard validation for UI precomps: if UI wasn't built, stop execution.
                    if ui_required and not ui_built:
                        self.state.script_id = caller_sid
                        self.state.node_id = None
                        self.state.waiting_for_input = False
                        self.state.waiting_for_choice = False
                        return [
                            StatusAction(
                                "UI Precomp validation failed: no ui.widget was shown"
                            )
                        ]

                    self.state.script_id = caller_sid
                    self.state.node_id = target_node
                    self.state.waiting_for_input = False
                    self.state.waiting_for_choice = False
                    return [StatusAction(f"Return: {return_label}")]

                # Default call return.
                self.state.script_id = caller_sid
                self.state.node_id = ret
                self.state.waiting_for_input = False
                self.state.waiting_for_choice = False
                return [StatusAction("Return")]

            self.state.node_id = None
            return [StatusAction("End")]

        # Unknown node type: treat as passthrough.
        self.state.node_id = self._next_node(script, self.state.node_id)
        _LOG.debug("Unknown node type %r; treating as passthrough", t)
        if _LOG.isEnabledFor(logging.DEBUG):
            return [StatusAction(f"Unknown node: {t}")]
        return []

    def _build_widget_from_upstream(
        self, script: RuntimeScript, widget_node_id: str
    ) -> dict[str, Any]:
        """Build a minimal widget tree from upstream ui.* primitive nodes.

        Convention: a UI subgraph feeding into ui.widget.
        We walk all upstream ui.* nodes (bounded by non-ui nodes) and produce a
        deterministic topological order to form a linear children list.

        Notes:
        - This is intentionally a flattening scaffold (not a full layout engine).
        - Ordering is stable: ties are broken by node id.
        """

        def _is_ui_node(type_name: str) -> bool:
            return isinstance(type_name, str) and type_name.startswith("ui.")

        incoming: dict[str, list[str]] = {}
        for e in script.edges:
            incoming.setdefault(e.dst_node, []).append(e.src_node)

        # Collect all upstream ui.* nodes.
        nodes: set[str] = set()
        stack: list[str] = [widget_node_id]
        while stack:
            cur = stack.pop()
            for src in incoming.get(cur, []):
                if src in nodes:
                    continue
                n = script.nodes.get(src)
                if n is None:
                    continue
                if not _is_ui_node(n.type_name):
                    continue
                nodes.add(src)
                stack.append(src)

        # Topologically order the upstream UI subgraph.
        indeg: dict[str, int] = {nid: 0 for nid in nodes}
        adj: dict[str, list[str]] = {nid: [] for nid in nodes}
        for e in script.edges:
            if e.src_node in nodes and e.dst_node in nodes:
                adj[e.src_node].append(e.dst_node)
                indeg[e.dst_node] = indeg.get(e.dst_node, 0) + 1

        ready = sorted([nid for nid, d in indeg.items() if d == 0])
        order: list[str] = []
        while ready:
            nid = ready.pop(0)
            order.append(nid)
            for nxt in adj.get(nid, []):
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    ready.append(nxt)
                    ready.sort()

        # Cycles: append remaining nodes deterministically.
        if len(order) < len(nodes):
            rest = sorted([nid for nid in nodes if nid not in order])
            order.extend(rest)

        prims: list[dict[str, Any]] = []
        root_type = "vbox"
        root_props: dict[str, Any] = {}

        for nid in order:
            node = script.nodes.get(nid)
            if node is None:
                continue

            if node.type_name == TYPE_UI_DISPLAY:
                kind = str(node.payload.get("kind", "label") or "label").strip().lower()
                cond = str(node.payload.get("if", "") or "").strip()
                if kind == "image":
                    path = str(node.payload.get("path", "") or "").strip()
                    asset_root = str(node.payload.get("asset_root", "") or "").strip()
                    fit = (
                        str(node.payload.get("fit", "contain") or "contain")
                        .strip()
                        .lower()
                        or "contain"
                    )
                    img: dict[str, Any] = {"type": "image", "path": path, "fit": fit}
                    if asset_root:
                        img["asset_root"] = asset_root
                    if cond:
                        img["if"] = cond
                    prims.append(img)
                else:
                    text = self._format_text_template(
                        str(node.payload.get("text", "") or "")
                    )
                    item: dict[str, Any] = {"type": "label", "text": text}
                    if cond:
                        item["if"] = cond
                    prims.append(item)
                continue

            if node.type_name == TYPE_UI_INPUT:
                kind = (
                    str(node.payload.get("kind", "button") or "button").strip().lower()
                )
                cond = str(node.payload.get("if", "") or "").strip()

                if kind == "button":
                    text = self._format_text_template(
                        str(node.payload.get("text", "") or "")
                    )
                    action_name = str(node.payload.get("action", "") or "").strip()
                    effects = node.payload.get("effects")
                    btn: dict[str, Any] = {"type": "button", "text": text}
                    if cond:
                        btn["if"] = cond
                    if action_name:
                        btn["action"] = action_name
                    if effects is not None:
                        btn["effects"] = effects
                    prims.append(btn)
                    continue

                if kind == "checkbox":
                    text = self._format_text_template(
                        str(node.payload.get("text", "") or "")
                    )
                    key = str(node.payload.get("key", "") or "").strip()
                    default = bool(node.payload.get("default_bool", False))
                    eff_on = node.payload.get("effects_on", [])
                    eff_off = node.payload.get("effects_off", [])
                    cb: dict[str, Any] = {
                        "type": "checkbox",
                        "text": text,
                        "key": key,
                        "default": default,
                        "effects_on": eff_on,
                        "effects_off": eff_off,
                    }
                    if cond:
                        cb["if"] = cond
                    prims.append(cb)
                    continue

                if kind == "slider":
                    text = self._format_text_template(
                        str(node.payload.get("text", "") or "")
                    )
                    key = str(node.payload.get("key", "") or "").strip()
                    effects = node.payload.get("effects", [])

                    try:
                        vmin = float(node.payload.get("min", 0.0))
                    except Exception:
                        vmin = 0.0
                    try:
                        vmax = float(node.payload.get("max", 1.0))
                    except Exception:
                        vmax = 1.0
                    try:
                        step = float(node.payload.get("step", 0.1))
                    except Exception:
                        step = 0.1
                    try:
                        default = float(node.payload.get("default", vmin))
                    except Exception:
                        default = vmin

                    sl: dict[str, Any] = {
                        "type": "slider",
                        "text": text,
                        "key": key,
                        "min": vmin,
                        "max": vmax,
                        "step": step,
                        "default": default,
                        "effects": effects,
                    }
                    if cond:
                        sl["if"] = cond
                    prims.append(sl)
                    continue

                if kind in ("radio", "dropdown"):
                    text = self._format_text_template(
                        str(node.payload.get("text", "") or "")
                    )
                    key = str(node.payload.get("key", "") or "").strip()
                    effects = node.payload.get("effects", [])
                    opts_raw = node.payload.get("options", [])
                    opts = (
                        [str(x) for x in opts_raw] if isinstance(opts_raw, list) else []
                    )
                    default2 = str(node.payload.get("default", "") or "").strip()

                    it: dict[str, Any] = {
                        "type": "radio" if kind == "radio" else "dropdown",
                        "text": text,
                        "key": key,
                        "options": opts,
                        "default": default2,
                        "effects": effects,
                    }
                    if cond:
                        it["if"] = cond
                    prims.append(it)
                    continue

            if node.type_name == TYPE_UI_CONTAINER:
                kind = str(node.payload.get("kind", "vbox") or "vbox").strip().lower()
                cond = str(node.payload.get("if", "") or "").strip()
                if cond:
                    root_props["if"] = cond

                if kind == "vbox":
                    root_type = "vbox"
                    try:
                        spacing = float(node.payload.get("spacing", 0.0))
                    except Exception:
                        spacing = 0.0
                    root_props["spacing"] = max(0.0, spacing)
                    continue
                if kind == "hbox":
                    root_type = "hbox"
                    try:
                        spacing = float(node.payload.get("spacing", 0.0))
                    except Exception:
                        spacing = 0.0
                    root_props["spacing"] = max(0.0, spacing)
                    continue
                if kind == "panel":
                    root_type = "panel"
                    try:
                        padding = float(node.payload.get("padding", 0.0))
                    except Exception:
                        padding = 0.0
                    root_props["padding"] = max(0.0, padding)
                    continue
                if kind == "spacer":
                    try:
                        size = float(node.payload.get("size", 0.0))
                    except Exception:
                        size = 0.0
                    item = {"type": "spacer", "size": max(0.0, size)}
                    if cond:
                        item["if"] = cond
                    prims.append(item)
                    continue

            if node.type_name == TYPE_UI_LABEL:
                text = self._format_text_template(
                    str(node.payload.get("text", "") or "")
                )
                cond = str(node.payload.get("if", "") or "").strip()
                item: dict[str, Any] = {"type": "label", "text": text}
                if cond:
                    item["if"] = cond
                prims.append(item)
                continue

            if node.type_name == TYPE_UI_BUTTON:
                text = self._format_text_template(
                    str(node.payload.get("text", "") or "")
                )
                cond = str(node.payload.get("if", "") or "")
                effects = node.payload.get("effects")
                btn: dict[str, Any] = {"type": "button", "text": text}
                if cond.strip():
                    btn["if"] = cond
                if effects is not None:
                    btn["effects"] = effects
                prims.append(btn)
                continue

            if node.type_name == TYPE_UI_IMAGE:
                path = str(node.payload.get("path", "") or "").strip()
                asset_root = str(node.payload.get("asset_root", "") or "").strip()
                fit = (
                    str(node.payload.get("fit", "contain") or "contain").strip().lower()
                    or "contain"
                )
                cond = str(node.payload.get("if", "") or "").strip()
                img: dict[str, Any] = {"type": "image", "path": path, "fit": fit}
                if asset_root:
                    img["asset_root"] = asset_root
                if cond:
                    img["if"] = cond
                prims.append(img)
                continue

            if node.type_name == TYPE_UI_CHECKBOX:
                text = str(node.payload.get("text", "") or "")
                key = str(node.payload.get("key", "") or "").strip()
                default = bool(node.payload.get("default", False))
                cond = str(node.payload.get("if", "") or "").strip()
                eff_on = node.payload.get("effects_on", [])
                eff_off = node.payload.get("effects_off", [])
                cb: dict[str, Any] = {
                    "type": "checkbox",
                    "text": text,
                    "key": key,
                    "default": default,
                    "effects_on": eff_on,
                    "effects_off": eff_off,
                }
                if cond:
                    cb["if"] = cond
                prims.append(cb)
                continue

            if node.type_name == TYPE_UI_SLIDER:
                text = str(node.payload.get("text", "") or "")
                key = str(node.payload.get("key", "") or "").strip()
                cond = str(node.payload.get("if", "") or "").strip()
                effects = node.payload.get("effects", [])

                try:
                    vmin = float(node.payload.get("min", 0.0))
                except Exception:
                    vmin = 0.0
                try:
                    vmax = float(node.payload.get("max", 1.0))
                except Exception:
                    vmax = 1.0
                try:
                    step = float(node.payload.get("step", 0.1))
                except Exception:
                    step = 0.1
                try:
                    default = float(node.payload.get("default", vmin))
                except Exception:
                    default = vmin

                sl: dict[str, Any] = {
                    "type": "slider",
                    "text": text,
                    "key": key,
                    "min": vmin,
                    "max": vmax,
                    "step": step,
                    "default": default,
                    "effects": effects,
                }
                if cond:
                    sl["if"] = cond
                prims.append(sl)
                continue

            if node.type_name in (TYPE_UI_RADIO, TYPE_UI_DROPDOWN):
                text = str(node.payload.get("text", "") or "")
                key = str(node.payload.get("key", "") or "").strip()
                cond = str(node.payload.get("if", "") or "").strip()
                effects = node.payload.get("effects", [])

                opts_raw = node.payload.get("options", [])
                opts = [str(x) for x in opts_raw] if isinstance(opts_raw, list) else []
                default = str(node.payload.get("default", "") or "").strip()

                it: dict[str, Any] = {
                    "type": "radio" if node.type_name == TYPE_UI_RADIO else "dropdown",
                    "text": text,
                    "key": key,
                    "options": opts,
                    "default": default,
                    "effects": effects,
                }
                if cond:
                    it["if"] = cond
                prims.append(it)
                continue

            if node.type_name in (TYPE_UI_VBOX, TYPE_UI_HBOX, TYPE_UI_PANEL):
                # Set the root container type/properties (closest container wins).
                cond = str(node.payload.get("if", "") or "").strip()
                if cond:
                    root_props["if"] = cond
                if node.type_name == TYPE_UI_VBOX:
                    root_type = "vbox"
                    try:
                        spacing = float(node.payload.get("spacing", 0.0))
                    except Exception:
                        spacing = 0.0
                    root_props["spacing"] = max(0.0, spacing)
                elif node.type_name == TYPE_UI_HBOX:
                    root_type = "hbox"
                    try:
                        spacing = float(node.payload.get("spacing", 0.0))
                    except Exception:
                        spacing = 0.0
                    root_props["spacing"] = max(0.0, spacing)
                else:
                    root_type = "panel"
                    try:
                        padding = float(node.payload.get("padding", 0.0))
                    except Exception:
                        padding = 0.0
                    root_props["padding"] = max(0.0, padding)
                continue

            if node.type_name == TYPE_UI_SPACER:
                try:
                    size = float(node.payload.get("size", 0.0))
                except Exception:
                    size = 0.0
                cond = str(node.payload.get("if", "") or "").strip()
                item = {"type": "spacer", "size": max(0.0, size)}
                if cond:
                    item["if"] = cond
                prims.append(item)
                continue

        root = {"type": root_type, "children": prims}
        for k, v in root_props.items():
            root[k] = v
        return root

    def _next_node(self, script: RuntimeScript, node_id: str | None) -> str | None:
        if not node_id:
            return None
        outs = self._outgoing(script, node_id)
        return outs[0] if outs else None

    def _outgoing(self, script: RuntimeScript, node_id: str) -> list[str]:
        """Return outgoing node ids in deterministic order (edge list order)."""
        outs: list[str] = []
        for e in script.edges:
            if getattr(e, "kind", "flow") != "flow":
                continue
            if e.src_node != node_id:
                continue
            # Keep only output sockets.
            s = str(e.src_socket or "")
            if s and not s.startswith("out"):
                continue
            outs.append(e.dst_node)
        return outs

    def _outgoing_socket(
        self, script: RuntimeScript, node_id: str, src_socket: str
    ) -> str | None:
        ss = str(src_socket or "").strip()
        if not ss:
            return None
        for e in script.edges:
            if getattr(e, "kind", "flow") != "flow":
                continue
            if e.src_node != node_id:
                continue
            if str(e.src_socket or "") != ss:
                continue
            return e.dst_node
        return None

    def _incoming_data_source(
        self, script: RuntimeScript, node_id: str, dst_socket: str
    ) -> tuple[str, str] | None:
        for e in script.edges:
            if getattr(e, "kind", "flow") != "data":
                continue
            if e.dst_node != node_id:
                continue
            if str(e.dst_socket or "") != str(dst_socket or ""):
                continue
            return e.src_node, str(e.src_socket or "")
        return None

    def _parse_literal_string(self, s: str) -> Any:
        tt = (s or "").strip()
        if not tt:
            return ""
        if tt.lower() in ("true", "false"):
            return tt.lower() == "true"
        if tt.lower() in ("null", "none"):
            return None

        # JSON literals (arrays/objects). Useful for storing structured data in vars.
        if (tt.startswith("{") and tt.endswith("}")) or (
            tt.startswith("[") and tt.endswith("]")
        ):
            try:
                return json.loads(tt)
            except Exception:
                _LOG.debug(
                    "Failed to parse JSON literal; returning default", exc_info=True
                )
        if tt.isdigit() or (tt.startswith("-") and tt[1:].isdigit()):
            try:
                return int(tt)
            except Exception:
                pass
        try:
            if "." in tt:
                return float(tt)
        except Exception:
            pass
        if (tt.startswith('"') and tt.endswith('"')) or (
            tt.startswith("'") and tt.endswith("'")
        ):
            return tt[1:-1]
        return tt

    def _format_text_template(self, template: str) -> str:
        # Support escaping braces with double-braces, similar to Python format.
        s = str(template or "")
        s = s.replace("{{", "\x00{").replace("}}", "\x00}")

        # Allow json-ish path expressions:
        # - dots: foo.bar
        # - indices: foo.items[0]
        # - wildcard arrays: foo.items[*].name
        pat = re.compile(r"\{([A-Za-z_][A-Za-z0-9_\.\[\]\*]*)\}")

        _sentinel = object()

        def _has_var_scoped(k: str) -> bool:
            sid = self.state.script_id or self._project.active_script
            if self._is_local_key(sid, k):
                return k in self._locals_for_script(sid)
            return k in self._globals

        def _tokenize(expr: str) -> list[tuple[str, Any]]:
            out: list[tuple[str, Any]] = []
            cur = ""
            i = 0
            while i < len(expr):
                ch = expr[i]
                if ch == ".":
                    if cur:
                        out.append(("field", cur))
                        cur = ""
                    i += 1
                    continue
                if ch == "[":
                    if cur:
                        out.append(("field", cur))
                        cur = ""
                    j = expr.find("]", i + 1)
                    if j < 0:
                        return []
                    inside = (expr[i + 1:j] or "").strip()
                    if inside == "*":
                        out.append(("wild", None))
                    else:
                        try:
                            out.append(("index", int(inside)))
                        except Exception:
                            # Unknown bracket content -> treat as missing.
                            return []
                    i = j + 1
                    continue
                cur += ch
                i += 1
            if cur:
                out.append(("field", cur))
            return out

        def _walk(value: Any, tokens: list[tuple[str, Any]]) -> Any:
            v = value
            i = 0
            while i < len(tokens):
                kind, payload = tokens[i]
                if kind == "field":
                    if isinstance(v, dict):
                        v = v.get(str(payload))
                    else:
                        return None
                    i += 1
                    continue
                if kind == "index":
                    if isinstance(v, (list, tuple)):
                        idx = int(payload)
                        if idx < 0 or idx >= len(v):
                            return None
                        v = v[idx]
                    else:
                        return None
                    i += 1
                    continue
                if kind == "wild":
                    rest = tokens[i + 1:]
                    items: list[Any]
                    if isinstance(v, (list, tuple)):
                        items = list(v)
                    elif isinstance(v, dict):
                        items = list(v.values())
                    else:
                        return None

                    mapped: list[Any] = []
                    for it in items:
                        vv = _walk(it, rest)
                        if vv is None:
                            continue
                        if isinstance(vv, list):
                            mapped.extend(vv)
                        else:
                            mapped.append(vv)
                    return mapped

                return None
            return v

        def _render_value(v: Any) -> str:
            if v is None:
                return ""
            if isinstance(v, (dict, list)):
                try:
                    return json.dumps(v, ensure_ascii=False)
                except Exception:
                    return str(v)
            if isinstance(v, tuple):
                return _render_value(list(v))
            return str(v)

        def _resolve_expr(expr: str) -> Any:
            expr = str(expr or "").strip()
            if not expr:
                return ""

            tokens = _tokenize(expr)
            if not tokens:
                # Fallback: treat as flat var key.
                return self._get_var_scoped(expr, "")

            # Determine how many leading field tokens we have before any bracket.
            max_fields = 0
            for k, _p in tokens:
                if k != "field":
                    break
                max_fields += 1

            # Longest-prefix match against existing flat var keys.
            fields = [str(p) for (k, p) in tokens[:max_fields] if k == "field"]
            base_key = None
            base_len = 0
            for n in range(len(fields), 0, -1):
                cand = ".".join(fields[:n])
                if _has_var_scoped(cand):
                    base_key = cand
                    base_len = n
                    break
            if base_key is None:
                # Back-compat: treat full dotted expr as key.
                return self._get_var_scoped(expr, "")

            base_val = self._get_var_scoped(base_key, _sentinel)
            if base_val is _sentinel:
                return ""
            rest = tokens[base_len:]
            return _walk(base_val, rest)

        def repl(m: re.Match[str]) -> str:
            key = m.group(1)
            v = _resolve_expr(key)
            if isinstance(v, list):
                # Wildcard result: join primitives; JSON-dump complex.
                if all(not isinstance(x, (dict, list, tuple)) for x in v):
                    return ", ".join(str(x) for x in v if x is not None)
                return _render_value(v)
            return _render_value(v)

        s = pat.sub(repl, s)
        s = s.replace("\x00{", "{").replace("\x00}", "}")
        return s

    def _eval_data(
        self, script: RuntimeScript, node_id: str, *, socket: str, visited: set[str]
    ) -> Any:
        if node_id in visited:
            return None
        visited.add(node_id)

        node = script.nodes.get(node_id)
        if node is None:
            return None

        t = node.type_name
        if t == TYPE_VARS_VALUE:
            key = str(node.payload.get("key", "") or "").strip()
            as_type = str(node.payload.get("as", "auto") or "auto").strip().lower()
            val = self._get_var_scoped(key, "") if key else ""
            if as_type and as_type != "auto":
                val = self._coerce_value_to_type(val, as_type)
            return val

        if t == TYPE_TEXT_FORMAT:
            template = str(node.payload.get("template", "") or "")
            return self._format_text_template(template)

        if t in (
            TYPE_VARS_TO_INT,
            TYPE_VARS_TO_FLOAT,
            TYPE_VARS_TO_BOOL,
            TYPE_VARS_TO_TEXT,
        ):
            target_type = {
                TYPE_VARS_TO_INT: "int",
                TYPE_VARS_TO_FLOAT: "float",
                TYPE_VARS_TO_BOOL: "bool",
                TYPE_VARS_TO_TEXT: "text",
            }.get(t, "text")

            src = self._incoming_data_source(script, node_id, "in")
            if src is not None:
                v_in = self._eval_data(script, src[0], socket=src[1], visited=visited)
            else:
                v_in = self._parse_literal_string(
                    str(node.payload.get("value", "") or "")
                )

            try:
                return self._coerce_value_to_type(v_in, target_type)
            except Exception:
                fb = self._parse_literal_string(
                    str(node.payload.get("fallback", "") or "")
                )
                return self._coerce_value_to_type(fb, target_type)

        def _data_or_literal(
            dst_socket: str, payload_key: str, *, default: str = ""
        ) -> Any:
            src = self._incoming_data_source(script, node_id, dst_socket)
            if src is not None:
                return self._eval_data(script, src[0], socket=src[1], visited=visited)
            return self._parse_literal_string(
                str(node.payload.get(payload_key, default) or default)
            )

        if t in (TYPE_MATH_ADD, TYPE_MATH_SUB, TYPE_MATH_MUL, TYPE_MATH_DIV):
            a_raw = _data_or_literal("a", "a", default="0")
            b_raw = _data_or_literal("b", "b", default="0")
            fb_raw = self._parse_literal_string(
                str(node.payload.get("fallback", "") or "")
            )

            try:
                a = float(self._coerce_value_to_type(a_raw, "float") or 0.0)
                b = float(self._coerce_value_to_type(b_raw, "float") or 0.0)
            except Exception:
                try:
                    return float(self._coerce_value_to_type(fb_raw, "float") or 0.0)
                except Exception:
                    return 0.0

            try:
                if t == TYPE_MATH_ADD:
                    return a + b
                if t == TYPE_MATH_SUB:
                    return a - b
                if t == TYPE_MATH_MUL:
                    return a * b
                if t == TYPE_MATH_DIV:
                    if abs(b) <= 1e-12:
                        raise ZeroDivisionError("division by zero")
                    return a / b
            except Exception:
                try:
                    return float(self._coerce_value_to_type(fb_raw, "float") or 0.0)
                except Exception:
                    return 0.0

        if t == TYPE_TEXT_TRIM:
            txt = _data_or_literal("text", "text", default="")
            return str(txt or "").strip()

        if t == TYPE_TEXT_REPLACE:
            txt = str(_data_or_literal("text", "text", default="") or "")
            old = str(_data_or_literal("old", "old", default="") or "")
            new = str(_data_or_literal("new", "new", default="") or "")
            if not old:
                return txt
            return txt.replace(old, new)

        if t == TYPE_TEXT_SPLIT:
            txt = str(_data_or_literal("text", "text", default="") or "")
            sep = str(_data_or_literal("sep", "sep", default="") or "")
            idx_raw = _data_or_literal("index", "index", default="0")
            fb = str(node.payload.get("fallback", "") or "")
            try:
                idx = int(self._coerce_value_to_type(idx_raw, "int") or 0)
            except Exception:
                idx = 0

            try:
                if sep.strip() == "":
                    parts = txt.split()
                else:
                    parts = txt.split(sep)
                if idx < 0 or idx >= len(parts):
                    return fb
                return str(parts[idx])
            except Exception:
                return fb

        if t == TYPE_TEXT_CONCAT:
            a = _data_or_literal("a", "a", default="")
            b = _data_or_literal("b", "b", default="")
            return str(a or "") + str(b or "")

        if t == TYPE_TEXT_LEN:
            txt = _data_or_literal("text", "text", default="")
            try:
                return int(len(str(txt or "")))
            except Exception:
                return 0

        if t == TYPE_MATH_COMPARE:
            op = str(node.payload.get("op", "==") or "==").strip()
            a_raw = _data_or_literal("a", "a", default="")
            b_raw = _data_or_literal("b", "b", default="")

            def _try_float(x: Any) -> float | None:
                if isinstance(x, bool):
                    return None
                if isinstance(x, (int, float)):
                    return float(x)
                s = str(x or "").strip()
                if not s:
                    return None
                try:
                    return float(s)
                except Exception:
                    return None

            if op in (">", ">=", "<", "<="):
                af = _try_float(a_raw)
                bf = _try_float(b_raw)
                if af is None or bf is None:
                    return False
                if op == ">":
                    return af > bf
                if op == ">=":
                    return af >= bf
                if op == "<":
                    return af < bf
                if op == "<=":
                    return af <= bf
                return False

            if op == "!=" or op == "≠":
                af = _try_float(a_raw)
                bf = _try_float(b_raw)
                if af is not None and bf is not None:
                    return af != bf
                return a_raw != b_raw
            # Default: equality
            af = _try_float(a_raw)
            bf = _try_float(b_raw)
            if af is not None and bf is not None:
                return af == bf
            return a_raw == b_raw

        # Unknown data node.
        try:
            if node.id not in self._unknown_data_logged:
                self._unknown_data_logged.add(node.id)
                _LOG.debug(
                    "Unknown data node type %r at node %s; returning None", t, node.id
                )
        except Exception:
            _LOG.debug("Unknown data node encountered; returning None", exc_info=True)
        return None

    def _dialog_text_input(
        self, script: RuntimeScript, node_id: str, socket_name: str, *, fallback: Any
    ) -> str:
        src = self._incoming_data_source(script, node_id, socket_name)
        if src is None:
            return str(fallback or "")
        v = self._eval_data(script, src[0], socket=src[1], visited=set())
        if v is None:
            return str(fallback or "")
        return str(v)

    def _data_input_or_payload(
        self, script: RuntimeScript, node_id: str, socket_name: str, payload_key: str
    ) -> Any:
        src = self._incoming_data_source(script, node_id, socket_name)
        if src is not None:
            return self._eval_data(script, src[0], socket=src[1], visited=set())
        node = script.nodes.get(node_id)
        if node is None:
            return None
        return node.payload.get(payload_key)

    def _apply_effects(self, effects: Any) -> None:
        if not isinstance(effects, list):
            return

        for eff in effects:
            if not isinstance(eff, dict):
                continue
            set_map = eff.get("set")
            if isinstance(set_map, dict):
                for k, v in set_map.items():
                    if isinstance(k, str) and k.strip():
                        self._set_var_scoped(k, v)

            add_map = eff.get("add")
            if isinstance(add_map, dict):
                for k, dv in add_map.items():
                    if not isinstance(k, str) or not k.strip():
                        continue
                    try:
                        delta = float(dv)
                    except Exception:
                        continue
                    cur = self._get_var_scoped(k, 0)
                    try:
                        cur_f = float(cur)
                    except Exception:
                        cur_f = 0.0
                    nv = cur_f + delta
                    # Store int if clean.
                    if abs(nv - round(nv)) < 1e-9:
                        self._set_var_scoped(k, int(round(nv)))
                    else:
                        self._set_var_scoped(k, nv)

    def _eval_condition(self, expr: str) -> bool:
        e = (expr or "").strip()
        if not e:
            return False

        def _parse_literal(s: str) -> Any:
            t = (s or "").strip()
            if t.lower() in ("true", "false"):
                return t.lower() == "true"
            if t.lower() in ("null", "none"):
                return None
            if t.isdigit() or (t.startswith("-") and t[1:].isdigit()):
                try:
                    return int(t)
                except Exception:
                    pass
            try:
                if "." in t:
                    return float(t)
            except Exception:
                pass
            if (t.startswith('"') and t.endswith('"')) or (
                t.startswith("'") and t.endswith("'")
            ):
                return t[1:-1]
            return t

        # Support: var == literal, var != literal, numeric comparisons.
        for op in ("==", "!=", ">=", "<=", ">", "<"):
            if op in e:
                left, right = e.split(op, 1)
                key = left.strip()
                rhs = _parse_literal(right)
                lhs = self._get_var_scoped(key)
                if op in ("==", "!="):
                    ok = (lhs == rhs) if op == "==" else (lhs != rhs)
                    return bool(ok)

                # Numeric comparisons.
                try:
                    ln = float(lhs)  # type: ignore[arg-type]
                    rn = float(rhs)  # type: ignore[arg-type]
                except Exception:
                    _LOG.debug(
                        "Condition numeric comparison failed; returning False",
                        exc_info=True,
                    )
                    return False

                if op == ">":
                    return bool(ln > rn)
                if op == ">=":
                    return bool(ln >= rn)
                if op == "<":
                    return bool(ln < rn)
                if op == "<=":
                    return bool(ln <= rn)
                return False

        invert = False
        if e.startswith("!"):
            invert = True
            e = e[1:].strip()

        # Literal condition: true/false/0/1
        lit = _parse_literal(e)
        if lit is None:
            val = False
        elif (
            e.lower() in ("true", "false")
            or e.isdigit()
            or (e.startswith("-") and e[1:].isdigit())
        ):
            val = bool(lit)
        else:
            val = bool(self._get_var_scoped(str(lit), False))
        return (not val) if invert else val

    def _button_is_visible(self, button: dict[str, Any]) -> bool:
        cond = str(button.get("if", "") or "").strip()
        if not cond:
            return True
        return self._eval_condition(cond)

    def _resolve_asset_path(self, payload: dict[str, Any]) -> Path | None:
        root = payload.get("asset_root")
        rel = payload.get("path")
        if not isinstance(rel, str) or not rel.strip():
            return None

        rel_path = Path(rel)
        if rel_path.is_absolute():
            return rel_path

        if isinstance(root, str) and root.strip():
            root_path = Path(root)
            if not root_path.is_absolute() and self._project_dir is not None:
                root_path = (self._project_dir / root_path).resolve()
            combined = root_path / rel_path
            if combined.is_absolute():
                return combined
            if self._project_dir is not None:
                return (self._project_dir / combined).resolve()
            return combined

        if self._project_dir is not None:
            return (self._project_dir / rel_path).resolve()

        return rel_path
