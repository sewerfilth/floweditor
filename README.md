# floweditor (PySide6)

Scaffold for a node-based flow editor (Nuke-inspired layout ideas):
- Tabbed canvases
- Split views (horizontal/vertical)
- Scrollable/pannable canvas (QGraphicsView)
- Foundation classes for nodes/sockets/connections
- JSON save/load skeleton

## Quick start

```bash
cd /Users/allbrancereal/source/floweditor
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e '.[runtime]'
python -m floweditor

## Runtime runner (CLI)

The editor is for authoring. The runtime entry point is a separate executable that loads a saved project, compiles it to runtime IR, and starts a minimal **windowed pygame** loop (scaffold).

```bash
flowruntime path/to/project.flow.json
flowruntime path/to/project.flow.json --dump-ir
flowruntime path/to/project.flow.json --dry-run
```

## Templates (VN scaffolding)

To make VN authoring faster, the editor ships with insertable templates.

- Menu: **Edit → Templates**
- Templates insert a pre-wired set of nodes into the current script.

## User Macros (Nuke-style)

User Macros are reusable node groups you create yourself (similar to Nuke user macros/gizmos).

- Menu: **Edit → Macros**
- **Save Selection as Macro…** stores the selected nodes/edges into per-user editor settings.
- **Insert** lets you drop that macro into any project/script.
- Macros are not part of the project file unless you insert them.
- **Export Macro…** writes a `.flowmacro.json` file you can share.
- **Import Macro…** loads a `.flowmacro.json` (or a raw clipboard payload JSON) into your macro library.

Tip: Use Templates for common VN prefab parts (e.g. Main Menu Shell / Options Screen), then customize and save your own macro variants.

Recommended starting point:

- **VN: Main Menu (Save/Load/Options)**: inserts a Main Menu screen plus dedicated Save/Load/Options screens.
	- Save/Load screens include 6 slot buttons (wired to `util.save_game` / `util.load_game`).
	- New Game is wired as: `util.new_game` → `flow.jump_script` (you set the story Script).

## Flow Control + VN Boilerplate (Plain Language)

The editor is now used for **visual novel authoring**: you create **scripts** (graphs) and run them from Entry to Return/Stop.

- **Connections** define what happens next.
- **Variables** hold game state (time, flags, stats, relationships).

### Recommended mental model

Think in two layers:

1) **Freeroam scripts**: “Where am I?” and “What can I do now?”
2) **Sequence scripts**: what happens when you pick an action (work / hang out / trip)

Typical loop:

`Freeroam -> (choose city) -> City Freeroam -> (choose activity) -> Sequence -> return`

You can build this using existing nodes:

- `vn.dialog` (dialog + optional choices)
- `flow.call_script` (run another script, then return)
- `flow.jump_script` (go to another script, no return)
- `flow.branch` (conditional routing)
- `vn.set_background` / `vn.set_sound` (presentation)
- `ui.widget` (interactive UI widget schema)

### Variables (“structures”)

Projects define variable defaults in Project Settings (stored in the project JSON):

- `structures`: grouped defaults
- `vars_defaults`: optional flat overrides

Example:

```json
{
	"structures": {
		"flags": {"unlocked_city": true, "seen_intro": false},
		"stats": {"time": 0, "money": 25, "affinity": 0}
	}
}
```

Internally these become dot-keys like `flags.seen_intro` and `stats.time`.

### Effects (mutating variables)

Several nodes support `effects` as JSON. This is how you “pass time”, “gain stats”, etc.

Supported effect forms:

- Set values:

```json
[{"set": {"flags.seen_intro": true}}]
```

- Add to numeric values:

```json
[{"add": {"stats.time": 1, "stats.money": -5}}]
```

### Choices (interactive menus)

`vn.dialog` can optionally expose `choices`:

```json
[
	{"text": "Go to city", "if": "flags.unlocked_city"},
	{"text": "Stay home"}
]
```

How choices route:

- **Choice #1 maps to the 1st outgoing connection**, choice #2 to the 2nd outgoing connection, etc.
- `if` is optional. If it’s present and false, that choice is hidden.
- A choice can include its own effects:

```json
{"text": "Work", "effects": [{"add": {"stats.money": 10, "stats.time": 1}}]}
```

### Branch conditions

`flow.branch` supports:

- `flags.unlocked_city`
- `!flags.seen_intro`
- `stats.time == 3`
- `stats.money != 0`

### Runtime state (savegame)

The runtime supports **slot-based saves** and separate **settings persistence**.

- Save/Load nodes:
	- `util.save_game` writes the current state to a slot.
	- `util.load_game` loads a slot and resumes exactly where it was saved.
	- `util.new_game` resets game state (but preserves `settings.*`) and starts from a script.
- `settings.*` variables are stored separately from save slots and are applied immediately (audio/UI/window).

By default, save data is written to an internal per-user app data directory (suitable for packaged apps), in a per-project folder.

CLI overrides are available if you want explicit paths:

- `--slot N`
- `--save-dir /path/to/dir`
- `--settings /path/to/settings.json`
- `--no-auto-load`

### Controls

- Runtime dialog advance: Space / Enter / Click
- Runtime choices: press `1`..`9`

### Widgets (vgui / UMG-style, schema-first)

`ui.widget` is a flow-control node that displays an interactive widget tree.

- It pauses like a choice menu.
- **Buttons map to outgoing connections by order** (1st button -> 1st outgoing edge).
- Buttons support `if` gating and optional per-button `effects`.

Minimal supported schema (scaffold):

- Containers: `{ "type": "vbox"|"hbox"|"panel", "children": [...] }`
- Label: `{ "type": "label", "text": "..." }`
- Button: `{ "type": "button", "text": "...", "if"?: "expr", "effects"?: [...] }`
- Checkbox: `{ "type": "checkbox", "text": "...", "key": "vars.path", "default"?: false, "effects_on"?: [...], "effects_off"?: [...], "if"?: "expr" }`
- Slider: `{ "type": "slider", "text": "...", "key": "vars.path", "min"?: 0, "max"?: 1, "step"?: 0.1, "default"?: 0.5, "effects"?: [...], "if"?: "expr" }`
- Radio: `{ "type": "radio", "text": "...", "key": "vars.path", "options": ["A", "B"], "default"?: "A", "effects"?: [...], "if"?: "expr" }`
- Dropdown: `{ "type": "dropdown", "text": "...", "key": "vars.path", "options": ["A", "B"], "default"?: "A", "effects"?: [...], "if"?: "expr" }`
- Image: `{ "type": "image", "path": "...", "fit"?: "contain"|"cover"|"stretch", "asset_root"?: "...", "if"?: "expr" }`
- Spacer: `{ "type": "spacer", "size": 16 }`

Notes:
- Any widget node may include an `if` condition; nodes with a false condition are removed before rendering.

### Widget primitives (node-authored)

If you prefer to author widgets as nodes (primitive components), use these UI nodes upstream of `ui.widget`:

- `ui.label` (Label)
- `ui.button` (Button)
- `ui.checkbox` (Checkbox)
- `ui.slider` (Slider)
- `ui.radio` (Radio)
- `ui.dropdown` (Dropdown)
- `ui.image` (Image)
- `ui.panel` (Panel container)
- `ui.vbox` (VBox container)
- `ui.hbox` (HBox container)
- `ui.spacer` (Spacer)

Then set `ui.widget.mode` to `upstream`.

In `upstream` mode the runner walks backwards through the single incoming chain into `ui.widget` and builds a `vbox` widget tree out of those primitives.
Buttons still map to `ui.widget` outgoing edges by order, and button `if` / `effects` still apply.

### Precomp widgets (reuse a script as a node)

`ui.precomp` lets you treat another script (a “file”) as a reusable widget node.

- It runs the referenced widget script.
- When that script reaches an `flow.end`, the `flow.end.return` label is used to pick which outgoing edge to take from `ui.precomp`.
- Configure the mapping in the Details panel via `ui.precomp` “Return Ends” (order maps to outgoing edges).

## Packaging scaffold (PyInstaller)

This repo includes build scaffolding for producing standalone artifacts for the **runtime runner**:

- Linux: unix executable (`dist/flowruntime`)
- Windows: `.exe` (`dist/flowruntime.exe`)
- macOS: PyInstaller build (plus a `.pkg` wrapper script)

Install build tooling:

```bash
pip install -e '.[build]'
pip install -e '.[runtime]'
```

Build (current platform):

```bash
python scripts/packaging/build_runtime.py --clean --onefile
```

To source icon/bundle identifier from a specific project file:

```bash
python scripts/packaging/build_runtime.py --clean --project path/to/project.flow.json
```

Platform wrappers:

- Linux: `scripts/packaging/linux_build_bin.sh`
- Windows: `scripts/packaging/windows_build_exe.ps1`
- macOS `.pkg` scaffold: `scripts/packaging/macos_build_pkg.sh`
```

## Notes

- This is an editor foundation only: no example node types are registered by default.
- Use the `floweditor.core.graph` and `floweditor.io.save_load` APIs to build out concrete node types.
