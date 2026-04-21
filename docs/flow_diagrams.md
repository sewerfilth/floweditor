# Flow Diagrams

This file contains high-level flow diagrams for the Flow Editor and runtime. Use a Mermaid-capable viewer to render the diagrams.

## 1) Editor -> Compile -> Runtime (High level)

```mermaid
flowchart LR
  Editor[Editor UI (Flow Editor)] -->|save/export| ProjectFile[.flow.json Project]
  Editor -->|preview| PreviewPanel[Preview Panel]
  PreviewPanel -->|compile_project| Compiler[compile_project]
  Compiler -->|Runtime IR| Runtime[VNRunner / Pygame View]
  Runtime -->|Actions| Renderer[PygameVNView]
  Renderer -->|render| User
  Runtime -->|save/load| Persistence[savegame_io / persistence_paths]
```

Notes: the PreviewPanel compiles the in-memory project and passes a `RuntimeProject` to `VNRunner`, which produces "Actions" (DialogAction, ChoiceAction, SetBackgroundAction, etc.) consumed by `PygameVNView`.

## 2) VNRunner Node Execution (per-node decision flow)

```mermaid
flowchart TD
  Start[Current Node]
  Start -->|type==Start/Boundary| NextNode[advance -> next]
  Start -->|type==Dialog| DialogHandler[Produce DialogAction or ChoiceAction]
  Start -->|type==SetBackground| BGHandler[resolve asset -> SetBackgroundAction]
  Start -->|type==SetSound| SoundHandler[resolve asset -> SetSoundAction]
  Start -->|type==Branch| BranchHandler[evaluate expr or data input]
  Start -->|type==Call/Jump/Precomp| ScriptCall[push frame / change script]
  Start -->|type==Save/Load| PersistenceHandler[call savegame_io]
  DialogHandler --> PauseForInput[waiting_for_input = True]
  ChoiceAction --> PauseForChoice[waiting_for_choice = True]
  NextNode --> Start
```

## 3) Save / Load (persistence)

```mermaid
sequenceDiagram
  participant Runner
  participant SaveIO
  participant FS as Filesystem
  Runner->>SaveIO: export_savegame()
  SaveIO->>FS: atomic_write_json(slot.json)
  FS-->>SaveIO: ok
  SaveIO-->>Runner: success/status

  Runner->>SaveIO: load_savegame(slot.json)
  SaveIO->>FS: read JSON (with .bak fallback)
  SaveIO-->>Runner: SaveGame object
```

## 4) Asset resolution (widget/image/background)

```mermaid
flowchart LR
  NodePayload[Node payload (asset_root, path)] -->|resolve_asset_path| RunnerAssetResolver
  RunnerAssetResolver -->|relative to project_dir| ProjectFile[project dir]
  RunnerAssetResolver -->|absolute| FSPath[filesystem path]
  RunnerAssetResolver -->|missing| None[None -> runtime shows fallback/none]
```

Notes: `AssetsPanel` stores `asset_root` entries; `Runner` resolves widget image paths at presentation time and attempts to load them in `PygameVNView` (failures are logged and skipped).
