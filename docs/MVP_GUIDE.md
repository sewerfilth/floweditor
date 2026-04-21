# MVP Guide — Flow Editor (Visual Novel focus)

Date: 2026-01-14

Goal: provide a minimal, well-scoped set of features and documentation so authors can create simple visual novels with the Flow Editor.

Principles
- Keep the runtime and editor stable and minimal.
- Prioritize authoring workflows (dialog authoring, choices, save/load, assets).
- Provide clear examples and headless tests to validate behavior.

MVP Scope (must-haves)
- Core runtime (already present): dialog, choices, background, sound, branching, variables, save/load, precomps.
- Editor features:
  - Scripts panel (present)
  - Assets panel (present)
  - Preview panel (present)
  - Dialog editor: multiline text editing, speaker field, simple choice list (create/edit/reorder/delete)
- Examples:
  - `examples/sample_vn.flow.json` — a single script using `vn.dialog`, `vn.set_background`, and a choice leading to two branches.
- Tests:
  - Headless unit tests for `VNRunner`: step through a small script, assert DialogAction -> continue -> Branch -> choose -> End.
- Docs:
  - `docs/` (this directory): flow diagrams, VN_Audit.md, MVP guide, README snippet for running preview/runtime.

Nice-to-haves (post-MVP)
- Dialog formatting (markup), typewriter effect, per-character portraits.
- Asset import pipeline (copy into project + thumbnails).
- Drag/drop assets onto nodes and a node property inspector UX improvement.
- More templates and a Project "New from Template" feature.

Implementation checklist (short tasks)
- [ ] Add `examples/sample_vn.flow.json` (use `core/templates.py` `vn.dialog_portrait` or similar).
- [ ] Add headless tests under `tests/test_runner.py` exercising `VNRunner`.
- [ ] Add `DialogEditor` widget in `src/floweditor/app/` (scaffold: UI form saving to selected node payload).
- [ ] Pin dependencies in `requirements.txt` (`pygame`, `PySide6`) and add short run guide in top-level `README.md`.
- [ ] Add a GitHub Actions job to run the headless tests.

Documentation notes
- Use `docs/flow_diagrams.md` for Mermaid diagrams. If CI or the repo needs image assets, add generated SVG exports of diagrams under `docs/diagrams/`.
- Keep `docs/VN_Audit.md` as a living document; update when major runtime or editor changes occur.

Next immediate step I can take
- Create `examples/sample_vn.flow.json` from the existing template and add headless unit tests for `VNRunner`.

If you want I can implement the next step now — which would you like: generate the example project, add headless tests, or scaffold the `DialogEditor` UI?  