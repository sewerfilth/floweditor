# Visual Novel Readiness Audit

Date: 2026-01-13

Summary
- The repository contains a working VN execution scaffold, editor scaffolding, preview renderer, persistence, and templates — a strong foundation for authoring visual novels via the Flow Editor.

What exists (high level)
- Runtime engine: `VNRunner` implements core VN semantics: dialog, choices, background, audio, branching, call/jump/precomp, save/load, variables, UI widgets.
  - File: src/floweditor/runtime/runner.py
- IR / compiler: `compile_project` produces a minimal RuntimeProject/RuntimeScript IR; editor preview and runtime consume this IR.
  - Files: src/floweditor/runtime/compiler.py, src/floweditor/runtime/ir.py
- Preview / renderer: an offscreen `PygameVNView` integrated into `PreviewPanel` supports bg, dialog, choices, widgets and audio (offscreen or windowed rendering available).
  - Files: src/floweditor/runtime/pygame_view.py, src/floweditor/app/preview_panel.py
- Persistence: atomic save/load with resume metadata and per-project storage paths and default save locations.
  - Files: src/floweditor/runtime/savegame_io.py, src/floweditor/runtime/persistence_paths.py
- Editor scaffolding: Scripts panel, Assets panel, templates and prefab VN templates exist (dialog+portrait, main menu, save/load examples).
  - Files: src/floweditor/app/*.py, src/floweditor/core/templates.py

Observations (detailed)
- Execution model
  - `VNRunner` interprets compiled IR at runtime; node payloads are mostly opaque to the compiler and handled by the runner.
  - This design eases extensibility (node types + payload) but means new node semantics require runner updates.
- Save / resume
  - Savegame format supports globals, per-script locals, and resume (script/node/call-stack) so interrupted sessions can be restored.
  - Atomic write with bak files reduces corruption risk.
- UI / Widgets
  - Widget schema (ui.* nodes) supports building interactive screens (buttons, sliders, checkboxes, radio, dropdown) and mapping interactives to outgoing edges.
  - UI precomps and ui.merge support composing stacked UI layers.
- Asset handling
  - Assets are soft-referenced via `asset_root` entries (AssetsPanel allows applying files from configured folders). The runner resolves asset paths when presenting widgets/backgrounds.
  - No import/thumbnail/validation pipeline — missing assets are handled gracefully at runtime but UX could be improved.
- Preview
  - Editor preview uses an offscreen pygame worker thread to render into a QImage, minimizing embedding issues on platforms like macOS.
- Templates and examples
  - There are templates (prefabs) for common VN parts (main menu, dialog + portrait, save slots) in `core/templates.py`, suitable as authoring starting points.

Gaps & Recommended Improvements
- Authoring UX
  - Add a dedicated dialog editor (multiline text editing with choice list UI), choice reordering, and node templates accessible from the editor palette.
  - Provide a simple portrait/character editor for anchoring portraits per-dialog.
- Presentation features
  - Add typewriter text, markup/rich text support, text speed and per-character timing.
  - Add layering controls (portrait over background, z-order) and simple transitions beyond crossfade.
- Asset workflow
  - Add asset import (copy into project), thumbnail generation, drag & drop onto node, and missing-asset validation tooling.
- Testing & Examples
  - Add a small sample VN project under `examples/` (exported .flow.json) and unit smoke tests for `VNRunner` (headless) to verify stepping, branching, and save/resume.
- Packaging & Setup
  - Ensure `pygame` and `PySide6` are listed/pinned in `requirements.txt` or `pyproject.toml` to ease onboarding.

Risk notes
- Extending runtime behavior requires changes in `VNRunner` (node semantics centralized there).
- Preview and runtime depend on `pygame` availability; CI or developer machines lacking it will not run graphical preview without installing the dependency.

Actionable next steps (prioritized)
1. Add an `examples/sample_vn.flow.json` exported from `core/templates.py` (e.g., dialog_portrait template) so authors can "Open Example" and iterate.
2. Add headless unit tests for `VNRunner` exercising: dialog -> continue, choice -> choose, branch conditions, save -> load resume.
3. Add a minimal `DialogEditor` widget in the editor (scaffold UI that edits `vn.dialog` node payload: speaker, text, choices).
4. Add dependency pins for `pygame` and `PySide6` in `requirements.txt` and example run snippet in README.

How to run the runtime (quick)
- To run a compiled project using the packaged runtime (requires `pygame`):

```bash
python -m floweditor.runtime_main path/to/project.flow.json
```

- For a headless check (compile-only):

```bash
python -m floweditor.runtime_main --dry-run --dump-ir path/to/project.flow.json
```

Notes about files referenced
- The core runtime is at `src/floweditor/runtime/runner.py` (execution semantics).
- Editor preview integration is at `src/floweditor/app/preview_panel.py`.
- Project save/load canonicalization is at `src/floweditor/io/save_load.py`.

Prepared by: audit script

