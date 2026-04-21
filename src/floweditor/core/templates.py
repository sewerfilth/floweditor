from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from floweditor.core.nodes import (
    TYPE_BOUNDARY,
    TYPE_DIALOG,
    TYPE_JUMP_SCRIPT,
    TYPE_LOAD_GAME,
    TYPE_NEW_GAME,
    TYPE_SAVE_GAME,
    TYPE_SET_BACKGROUND,
    TYPE_UI_DISPLAY,
    TYPE_UI_WIDGET,
)


@dataclass(frozen=True)
class TemplateSpec:
    template_id: str
    name: str
    description: str
    category: str = "General"


def all_templates() -> list[TemplateSpec]:
    return [
        TemplateSpec(
            template_id="prefab.main_menu",
            name="Prefab: Main Menu",
            description="Scaffold a main menu with save/load/options (VN-focused).",
            category="Prefabs",
        ),
        TemplateSpec(
            template_id="prefab.ending",
            name="Prefab: Ending",
            description="A minimal ending: Start → Dialog → End.",
            category="Prefabs",
        ),
        TemplateSpec(
            template_id="prefab.sample_game_save_load",
            name="Prefab: Sample Game (Save/Load)",
            description="A tiny playable loop with a menu that can save/load Slot 1.",
            category="Prefabs",
        ),
        TemplateSpec(
            template_id="vn.bootstrap",
            name="Bootstrap (VN)",
            description="Start node that jumps into your Main Menu script (set Script).",
            category="Visual Novel",
        ),
        TemplateSpec(
            template_id="vn.main_menu_shell",
            name="VN: Main Menu Shell",
            description=(
                "A Main Menu ui.widget with New/Load/Save/Options/Quit buttons "
                "wired to End nodes (author wires destinations)."
            ),
            category="Visual Novel",
        ),
        TemplateSpec(
            template_id="vn.options_screen",
            name="VN: Options Screen",
            description="An Options ui.widget using settings.* controls and a Back button.",
            category="Visual Novel",
        ),
        TemplateSpec(
            template_id="vn.main_menu",
            name="VN: Main Menu (Save/Load/Options)",
            description="Scaffold a VN main menu with Settings/Load/Save screens and slot actions.",
            category="Visual Novel",
        ),
        TemplateSpec(
            template_id="vn.dialog_portrait",
            name="VN: Dialog + Portrait + BG",
            description="Dialog node with a background and a portrait image node scaffold.",
            category="Visual Novel",
        ),
        TemplateSpec(
            template_id="vn.save_slots_6",
            name="VN: Save Slots (6)",
            description="Scaffold a 6-slot save screen using ui.widget + util.save_game nodes.",
            category="Visual Novel",
        ),
        TemplateSpec(
            template_id="vn.load_slots_6",
            name="VN: Load Slots (6)",
            description="Scaffold a 6-slot load screen using ui.widget + util.load_game nodes.",
            category="Visual Novel",
        ),
    ]


def template_payload(template_id: str) -> dict[str, Any] | None:
    tid = str(template_id or "").strip()
    if tid == "prefab.main_menu":
        return _vn_main_menu_payload()
    if tid == "prefab.ending":
        return _prefab_ending_payload()
    if tid == "prefab.sample_game_save_load":
        return _prefab_sample_game_save_load_payload()
    if tid == "vn.bootstrap":
        return _vn_bootstrap_payload()
    if tid == "vn.main_menu_shell":
        return _vn_main_menu_shell_payload()
    if tid == "vn.options_screen":
        return _vn_options_screen_payload()
    if tid == "vn.main_menu":
        return _vn_main_menu_payload()
    if tid == "vn.dialog_portrait":
        return _vn_dialog_portrait_payload()
    if tid == "vn.save_slots_6":
        return _vn_save_slots_payload(slot_count=6)
    if tid == "vn.load_slots_6":
        return _vn_load_slots_payload(slot_count=6)
    return None


def _vn_dialog_portrait_payload() -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def add_node(
        *,
        nid: str,
        type_name: str,
        name: str,
        x: float,
        y: float,
        payload: dict[str, Any],
    ) -> None:
        nodes.append(
            {
                "id": nid,
                "type": type_name,
                "name": name,
                "x": x,
                "y": y,
                "payload": dict(payload),
            }
        )

    def add_edge(
        src: str, dst: str, *, src_socket: str = "out", dst_socket: str = "in"
    ) -> None:
        edges.append(
            {
                "src": {"node": src, "socket": src_socket},
                "dst": {"node": dst, "socket": dst_socket},
            }
        )

    start = "t_start"
    set_bg = "t_set_bg"
    portrait = "t_portrait"
    dialog = "t_dialog"
    end = "t_end"

    add_node(
        nid=start,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=-220.0,
        payload={"mode": "start", "tags": []},
    )
    add_node(
        nid=set_bg,
        type_name=TYPE_SET_BACKGROUND,
        name="Set Background",
        x=0.0,
        y=-60.0,
        payload={"path": "", "crossfade_t": 0.0},
    )
    add_node(
        nid=portrait,
        type_name=TYPE_UI_DISPLAY,
        name="Portrait",
        x=-120.0,
        y=100.0,
        payload={"kind": "image", "asset_root": "", "path": "", "align": "left"},
    )
    add_node(
        nid=dialog,
        type_name=TYPE_DIALOG,
        name="Greeting",
        x=120.0,
        y=100.0,
        payload={
            "speaker": "Alice",
            "text": "Hello — this is a dialog with portrait and bg.",
            "choices": [],
        },
    )
    add_node(
        nid=end,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=260.0,
        payload={"mode": "end"},
    )

    add_edge(start, set_bg)
    add_edge(set_bg, portrait)
    add_edge(portrait, dialog)
    add_edge(dialog, end)

    xs = [float(n.get("x", 0.0)) for n in nodes]
    ys = [float(n.get("y", 0.0)) for n in nodes]
    bbox = {
        "min_x": min(xs) if xs else 0.0,
        "min_y": min(ys) if ys else 0.0,
        "max_x": max(xs) if xs else 0.0,
        "max_y": max(ys) if ys else 0.0,
    }
    return {"version": 1, "nodes": nodes, "edges": edges, "bbox": bbox}


def _prefab_ending_payload() -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def add_node(
        *,
        nid: str,
        type_name: str,
        name: str,
        x: float,
        y: float,
        payload: dict[str, Any],
    ) -> None:
        nodes.append(
            {
                "id": nid,
                "type": type_name,
                "name": name,
                "x": x,
                "y": y,
                "payload": dict(payload),
            }
        )

    def add_edge(
        src: str, dst: str, *, src_socket: str = "out", dst_socket: str = "in"
    ) -> None:
        edges.append(
            {
                "src": {"node": src, "socket": src_socket},
                "dst": {"node": dst, "socket": dst_socket},
            }
        )

    start = "t_start"
    dialog = "t_dialog"
    end = "t_end"

    add_node(
        nid=start,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=-220.0,
        payload={"mode": "start", "tags": []},
    )
    add_node(
        nid=dialog,
        type_name=TYPE_DIALOG,
        name="Ending",
        x=0.0,
        y=-20.0,
        payload={
            "who": "",
            "text": "The End",
        },
    )
    add_node(
        nid=end,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=200.0,
        payload={"mode": "end"},
    )

    add_edge(start, dialog)
    add_edge(dialog, end)

    xs = [float(n.get("x", 0.0)) for n in nodes]
    ys = [float(n.get("y", 0.0)) for n in nodes]
    bbox = {
        "min_x": min(xs) if xs else 0.0,
        "min_y": min(ys) if ys else 0.0,
        "max_x": max(xs) if xs else 0.0,
        "max_y": max(ys) if ys else 0.0,
    }
    return {"version": 1, "nodes": nodes, "edges": edges, "bbox": bbox}


def _prefab_sample_game_save_load_payload() -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def add_node(
        *,
        nid: str,
        type_name: str,
        name: str,
        x: float,
        y: float,
        payload: dict[str, Any],
    ) -> None:
        nodes.append(
            {
                "id": nid,
                "type": type_name,
                "name": name,
                "x": x,
                "y": y,
                "payload": dict(payload),
            }
        )

    def add_edge(
        src: str, dst: str, *, src_socket: str = "out", dst_socket: str = "in"
    ) -> None:
        edges.append(
            {
                "src": {"node": src, "socket": src_socket},
                "dst": {"node": dst, "socket": dst_socket},
            }
        )

    start = "t_start"
    menu = "t_menu"
    new_game = "t_new_game"
    load = "t_load"
    scene_a = "t_scene_a"
    save = "t_save"
    after_save = "t_after_save"
    ending = "t_ending"
    end = "t_end"

    add_node(
        nid=start,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=-260.0,
        payload={"mode": "start", "tags": []},
    )
    add_node(
        nid=menu,
        type_name=TYPE_UI_WIDGET,
        name="Sample Menu",
        x=0.0,
        y=-60.0,
        payload={
            "title": "Sample Game",
            "mode": "schema",
            "widget": {
                "type": "vbox",
                "children": [
                    {"type": "label", "text": "Sample Game"},
                    {"type": "button", "text": "New"},
                    {"type": "button", "text": "Load Slot 1"},
                ],
            },
            "effects": [],
        },
    )
    add_node(
        nid=new_game,
        type_name=TYPE_NEW_GAME,
        name="New Game",
        x=-180.0,
        y=180.0,
        payload={"script_id": ""},
    )
    add_node(
        nid=load,
        type_name=TYPE_LOAD_GAME,
        name="Load Slot 1",
        x=180.0,
        y=180.0,
        payload={"slot": 1.0},
    )

    add_node(
        nid=scene_a,
        type_name=TYPE_DIALOG,
        name="Scene",
        x=0.0,
        y=360.0,
        payload={"who": "", "text": "This is a sample scene. Click next to save."},
    )
    add_node(
        nid=save,
        type_name=TYPE_SAVE_GAME,
        name="Save Slot 1",
        x=0.0,
        y=520.0,
        payload={"slot": 1.0, "title": ""},
    )
    add_node(
        nid=after_save,
        type_name=TYPE_DIALOG,
        name="Saved",
        x=0.0,
        y=680.0,
        payload={"who": "", "text": "Saved to Slot 1."},
    )
    add_node(
        nid=ending,
        type_name=TYPE_DIALOG,
        name="Ending",
        x=0.0,
        y=840.0,
        payload={"who": "", "text": "The End"},
    )
    add_node(
        nid=end,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=1020.0,
        payload={"mode": "end"},
    )

    add_edge(start, menu)
    # Button order maps to outgoing edges in order.
    add_edge(menu, new_game)
    add_edge(menu, load)

    # New: reset state then go to the content.
    add_edge(new_game, scene_a)

    # Load: if slot is empty, runner advances to next node; route back to menu.
    add_edge(load, scene_a)

    add_edge(scene_a, save)
    add_edge(save, after_save)
    add_edge(after_save, ending)
    add_edge(ending, end)

    xs = [float(n.get("x", 0.0)) for n in nodes]
    ys = [float(n.get("y", 0.0)) for n in nodes]
    bbox = {
        "min_x": min(xs) if xs else 0.0,
        "min_y": min(ys) if ys else 0.0,
        "max_x": max(xs) if xs else 0.0,
        "max_y": max(ys) if ys else 0.0,
    }
    return {"version": 1, "nodes": nodes, "edges": edges, "bbox": bbox}


def _vn_bootstrap_payload() -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def add_node(
        *,
        nid: str,
        type_name: str,
        name: str,
        x: float,
        y: float,
        payload: dict[str, Any],
    ) -> None:
        nodes.append(
            {
                "id": nid,
                "type": type_name,
                "name": name,
                "x": x,
                "y": y,
                "payload": dict(payload),
            }
        )

    def add_edge(
        src: str, dst: str, *, src_socket: str = "out", dst_socket: str = "in"
    ) -> None:
        edges.append(
            {
                "src": {"node": src, "socket": src_socket},
                "dst": {"node": dst, "socket": dst_socket},
            }
        )

    start = "t_start"
    jump_menu = "t_jump_menu"

    add_node(
        nid=start,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=-220.0,
        payload={"mode": "start", "tags": []},
    )
    add_node(
        nid=jump_menu,
        type_name=TYPE_JUMP_SCRIPT,
        name="Go To Main Menu (set Script)",
        x=0.0,
        y=-20.0,
        payload={"script_id": ""},
    )
    add_edge(start, jump_menu)

    xs = [float(n.get("x", 0.0)) for n in nodes]
    ys = [float(n.get("y", 0.0)) for n in nodes]
    bbox = {
        "min_x": min(xs) if xs else 0.0,
        "min_y": min(ys) if ys else 0.0,
        "max_x": max(xs) if xs else 0.0,
        "max_y": max(ys) if ys else 0.0,
    }
    return {"version": 1, "nodes": nodes, "edges": edges, "bbox": bbox}


def _vn_main_menu_shell_payload() -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def add_node(
        *,
        nid: str,
        type_name: str,
        name: str,
        x: float,
        y: float,
        payload: dict[str, Any],
    ) -> None:
        nodes.append(
            {
                "id": nid,
                "type": type_name,
                "name": name,
                "x": x,
                "y": y,
                "payload": dict(payload),
            }
        )

    def add_edge(
        src: str, dst: str, *, src_socket: str = "out", dst_socket: str = "in"
    ) -> None:
        edges.append(
            {
                "src": {"node": src, "socket": src_socket},
                "dst": {"node": dst, "socket": dst_socket},
            }
        )

    start = "t_start"
    menu = "t_menu"
    ends = [f"t_end_{i}" for i in range(5)]

    add_node(
        nid=start,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=-220.0,
        payload={"mode": "start", "tags": []},
    )
    add_node(
        nid=menu,
        type_name=TYPE_UI_WIDGET,
        name="Main Menu",
        x=0.0,
        y=-20.0,
        payload={
            "title": "Main Menu",
            "mode": "schema",
            "widget": {
                "type": "vbox",
                "children": [
                    {"type": "label", "text": "Main Menu"},
                    {"type": "button", "text": "New Game"},
                    {"type": "button", "text": "Load"},
                    {"type": "button", "text": "Save"},
                    {"type": "button", "text": "Options"},
                    {"type": "button", "text": "Quit"},
                ],
            },
            "effects": [],
        },
    )
    for i, eid in enumerate(ends):
        add_node(
            nid=eid,
            type_name=TYPE_BOUNDARY,
            name="",
            x=float(i - 2) * 240.0,
            y=260.0,
            payload={"mode": "end"},
        )

    add_edge(start, menu)
    # Button order maps to outgoing edges in order.
    for eid in ends:
        add_edge(menu, eid)

    xs = [float(n.get("x", 0.0)) for n in nodes]
    ys = [float(n.get("y", 0.0)) for n in nodes]
    bbox = {
        "min_x": min(xs) if xs else 0.0,
        "min_y": min(ys) if ys else 0.0,
        "max_x": max(xs) if xs else 0.0,
        "max_y": max(ys) if ys else 0.0,
    }
    return {"version": 1, "nodes": nodes, "edges": edges, "bbox": bbox}


def _vn_options_screen_payload() -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def add_node(
        *,
        nid: str,
        type_name: str,
        name: str,
        x: float,
        y: float,
        payload: dict[str, Any],
    ) -> None:
        nodes.append(
            {
                "id": nid,
                "type": type_name,
                "name": name,
                "x": x,
                "y": y,
                "payload": dict(payload),
            }
        )

    def add_edge(
        src: str, dst: str, *, src_socket: str = "out", dst_socket: str = "in"
    ) -> None:
        edges.append(
            {
                "src": {"node": src, "socket": src_socket},
                "dst": {"node": dst, "socket": dst_socket},
            }
        )

    start = "t_start"
    options = "t_options"
    end_back = "t_end_back"

    add_node(
        nid=start,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=-220.0,
        payload={"mode": "start", "tags": []},
    )
    add_node(
        nid=options,
        type_name=TYPE_UI_WIDGET,
        name="Options",
        x=0.0,
        y=-20.0,
        payload={
            "title": "Options",
            "mode": "schema",
            "widget": {
                "type": "vbox",
                "children": [
                    {"type": "label", "text": "Options"},
                    {
                        "type": "checkbox",
                        "text": "Mute",
                        "key": "settings.audio.mute",
                        "default": False,
                    },
                    {
                        "type": "slider",
                        "text": "Master Volume",
                        "key": "settings.audio.master",
                        "min": 0.0,
                        "max": 1.0,
                        "step": 0.1,
                        "default": 1.0,
                    },
                    {
                        "type": "slider",
                        "text": "Music Volume",
                        "key": "settings.audio.music",
                        "min": 0.0,
                        "max": 1.0,
                        "step": 0.1,
                        "default": 1.0,
                    },
                    {
                        "type": "slider",
                        "text": "UI Scale",
                        "key": "settings.ui.scale",
                        "min": 0.5,
                        "max": 2.0,
                        "step": 0.1,
                        "default": 1.0,
                    },
                    {"type": "button", "text": "Back"},
                ],
            },
            "effects": [],
        },
    )
    add_node(
        nid=end_back,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=240.0,
        payload={"mode": "end"},
    )

    add_edge(start, options)
    add_edge(options, end_back)

    xs = [float(n.get("x", 0.0)) for n in nodes]
    ys = [float(n.get("y", 0.0)) for n in nodes]
    bbox = {
        "min_x": min(xs) if xs else 0.0,
        "min_y": min(ys) if ys else 0.0,
        "max_x": max(xs) if xs else 0.0,
        "max_y": max(ys) if ys else 0.0,
    }
    return {"version": 1, "nodes": nodes, "edges": edges, "bbox": bbox}


def _vn_main_menu_payload() -> dict[str, Any]:
    # Clipboard-compatible payload shape; FlowView can insert this without touching the clipboard.
    # Note: VN menus typically loop; cycles are allowed in the graph.

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def add_node(
        *,
        nid: str,
        type_name: str,
        name: str,
        x: float,
        y: float,
        payload: dict[str, Any],
    ) -> None:
        nodes.append(
            {
                "id": nid,
                "type": type_name,
                "name": name,
                "x": x,
                "y": y,
                "payload": dict(payload),
            }
        )

    def add_edge(
        src: str, dst: str, *, src_socket: str = "out", dst_socket: str = "in"
    ) -> None:
        edges.append(
            {
                "src": {"node": src, "socket": src_socket},
                "dst": {"node": dst, "socket": dst_socket},
            }
        )

    # Stable template-local ids; FlowView remaps them on insertion.
    start = "t_start"
    menu = "t_menu"

    # Main menu destinations.
    new_game = "t_new_game"
    start_story = "t_start_story"
    load_menu = "t_load_menu"
    save_menu = "t_save_menu"
    options = "t_options"
    end_quit = "t_end_quit"

    # Slot action nodes (6).
    load_slots = [f"t_load_{i+1}" for i in range(6)]
    save_slots = [f"t_save_{i+1}" for i in range(6)]

    add_node(
        nid=start,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=-220.0,
        payload={"mode": "start", "tags": []},
    )

    add_node(
        nid=menu,
        type_name=TYPE_UI_WIDGET,
        name="Main Menu",
        x=0.0,
        y=-20.0,
        payload={
            "title": "Main Menu",
            "mode": "schema",
            "widget": {
                "type": "vbox",
                "children": [
                    {"type": "label", "text": "Main Menu"},
                    {"type": "button", "text": "New Game"},
                    {"type": "button", "text": "Load"},
                    {"type": "button", "text": "Save"},
                    {"type": "button", "text": "Options"},
                    {"type": "button", "text": "Quit"},
                ],
            },
            "effects": [],
        },
    )

    add_node(
        nid=new_game,
        type_name=TYPE_NEW_GAME,
        name="New Game (set Start Script if needed)",
        x=-520.0,
        y=240.0,
        payload={"script_id": ""},
    )

    add_node(
        nid=start_story,
        type_name=TYPE_JUMP_SCRIPT,
        name="Start Story (set Script)",
        x=-520.0,
        y=410.0,
        payload={"script_id": ""},
    )

    add_node(
        nid=load_menu,
        type_name=TYPE_UI_WIDGET,
        name="Load",
        x=-260.0,
        y=240.0,
        payload={
            "title": "Load",
            "mode": "schema",
            "widget": {
                "type": "vbox",
                "children": (
                    [{"type": "label", "text": "Load"}]
                    + [{"type": "button", "text": f"Slot {i+1}"} for i in range(6)]
                    + [{"type": "button", "text": "Back"}]
                ),
            },
            "effects": [],
        },
    )

    add_node(
        nid=save_menu,
        type_name=TYPE_UI_WIDGET,
        name="Save",
        x=0.0,
        y=240.0,
        payload={
            "title": "Save",
            "mode": "schema",
            "widget": {
                "type": "vbox",
                "children": (
                    [{"type": "label", "text": "Save"}]
                    + [{"type": "button", "text": f"Slot {i+1}"} for i in range(6)]
                    + [{"type": "button", "text": "Back"}]
                ),
            },
            "effects": [],
        },
    )

    add_node(
        nid=options,
        type_name=TYPE_UI_WIDGET,
        name="Options",
        x=260.0,
        y=240.0,
        payload={
            "title": "Options",
            "mode": "schema",
            "widget": {
                "type": "vbox",
                "children": [
                    {"type": "label", "text": "Options"},
                    {
                        "type": "checkbox",
                        "text": "Mute",
                        "key": "settings.audio.mute",
                        "default": False,
                    },
                    {
                        "type": "slider",
                        "text": "Master Volume",
                        "key": "settings.audio.master",
                        "min": 0.0,
                        "max": 1.0,
                        "step": 0.1,
                        "default": 1.0,
                    },
                    {
                        "type": "slider",
                        "text": "Music Volume",
                        "key": "settings.audio.music",
                        "min": 0.0,
                        "max": 1.0,
                        "step": 0.1,
                        "default": 1.0,
                    },
                    {
                        "type": "slider",
                        "text": "UI Scale",
                        "key": "settings.ui.scale",
                        "min": 0.5,
                        "max": 2.0,
                        "step": 0.1,
                        "default": 1.0,
                    },
                    {"type": "button", "text": "Back"},
                ],
            },
            "effects": [],
        },
    )

    add_node(
        nid=end_quit,
        type_name=TYPE_BOUNDARY,
        name="",
        x=520.0,
        y=240.0,
        payload={"mode": "end"},
    )

    # Slot action nodes.
    for i, nid in enumerate(load_slots):
        add_node(
            nid=nid,
            type_name=TYPE_LOAD_GAME,
            name=f"Load Slot {i+1}",
            x=-260.0 + float(i - 2.5) * 120.0,
            y=520.0,
            payload={"slot": float(i + 1)},
        )

    for i, nid in enumerate(save_slots):
        add_node(
            nid=nid,
            type_name=TYPE_SAVE_GAME,
            name=f"Save Slot {i+1}",
            x=0.0 + float(i - 2.5) * 120.0,
            y=520.0,
            payload={"slot": float(i + 1), "title": ""},
        )

    add_edge(start, menu)

    # Button order maps to outgoing edges in order.
    add_edge(menu, new_game)
    add_edge(menu, load_menu)
    add_edge(menu, save_menu)
    add_edge(menu, options)
    add_edge(menu, end_quit)

    # New Game: reset state then jump to story script (user fills Script).
    add_edge(new_game, start_story)

    # Load menu: 6 slots + Back.
    for nid in load_slots:
        add_edge(load_menu, nid)
    add_edge(load_menu, menu)

    # Save menu: 6 slots + Back.
    for nid in save_slots:
        add_edge(save_menu, nid)
    add_edge(save_menu, menu)

    # After saving, go back to the Save screen (easy multi-save).
    for nid in save_slots:
        add_edge(nid, save_menu)

    # Settings: Back returns to main menu.
    add_edge(options, menu)

    xs = [float(n.get("x", 0.0)) for n in nodes]
    ys = [float(n.get("y", 0.0)) for n in nodes]
    bbox = {
        "min_x": min(xs) if xs else 0.0,
        "min_y": min(ys) if ys else 0.0,
        "max_x": max(xs) if xs else 0.0,
        "max_y": max(ys) if ys else 0.0,
    }

    return {"version": 1, "nodes": nodes, "edges": edges, "bbox": bbox}


def _vn_save_slots_payload(*, slot_count: int) -> dict[str, Any]:
    nslots = max(1, int(slot_count))

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def add_node(
        *,
        nid: str,
        type_name: str,
        name: str,
        x: float,
        y: float,
        payload: dict[str, Any],
    ) -> None:
        nodes.append(
            {
                "id": nid,
                "type": type_name,
                "name": name,
                "x": x,
                "y": y,
                "payload": dict(payload),
            }
        )

    def add_edge(
        src: str, dst: str, *, src_socket: str = "out", dst_socket: str = "in"
    ) -> None:
        edges.append(
            {
                "src": {"node": src, "socket": src_socket},
                "dst": {"node": dst, "socket": dst_socket},
            }
        )

    start = "t_start"
    menu = "t_menu"
    end_back = "t_end_back"

    add_node(
        nid=start,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=-220.0,
        payload={"mode": "start", "tags": []},
    )
    add_node(
        nid=menu,
        type_name=TYPE_UI_WIDGET,
        name="Save",
        x=0.0,
        y=-20.0,
        payload={
            "title": "Save",
            "mode": "schema",
            "widget": {
                "type": "vbox",
                "children": (
                    [{"type": "label", "text": "Save"}]
                    + [{"type": "button", "text": f"Slot {i+1}"} for i in range(nslots)]
                    + [{"type": "button", "text": "Back"}]
                ),
            },
            "effects": [],
        },
    )
    add_node(
        nid=end_back,
        type_name=TYPE_BOUNDARY,
        name="",
        x=520.0,
        y=240.0,
        payload={"mode": "end"},
    )

    add_edge(start, menu)

    # Slot buttons: save then return to the menu (allows multiple saves).
    for i in range(nslots):
        sid = f"t_save_{i+1}"
        add_node(
            nid=sid,
            type_name=TYPE_SAVE_GAME,
            name=f"Save Slot {i+1}",
            x=float(i - (nslots - 1) / 2) * 260.0,
            y=240.0,
            payload={"slot": float(i + 1), "title": ""},
        )
        add_edge(menu, sid)
        add_edge(sid, menu)

    # Back button is last.
    add_edge(menu, end_back)

    xs = [float(n.get("x", 0.0)) for n in nodes]
    ys = [float(n.get("y", 0.0)) for n in nodes]
    bbox = {
        "min_x": min(xs) if xs else 0.0,
        "min_y": min(ys) if ys else 0.0,
        "max_x": max(xs) if xs else 0.0,
        "max_y": max(ys) if ys else 0.0,
    }
    return {"version": 1, "nodes": nodes, "edges": edges, "bbox": bbox}


def _vn_load_slots_payload(*, slot_count: int) -> dict[str, Any]:
    nslots = max(1, int(slot_count))

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def add_node(
        *,
        nid: str,
        type_name: str,
        name: str,
        x: float,
        y: float,
        payload: dict[str, Any],
    ) -> None:
        nodes.append(
            {
                "id": nid,
                "type": type_name,
                "name": name,
                "x": x,
                "y": y,
                "payload": dict(payload),
            }
        )

    def add_edge(
        src: str, dst: str, *, src_socket: str = "out", dst_socket: str = "in"
    ) -> None:
        edges.append(
            {
                "src": {"node": src, "socket": src_socket},
                "dst": {"node": dst, "socket": dst_socket},
            }
        )

    start = "t_start"
    menu = "t_menu"
    end_back = "t_end_back"

    add_node(
        nid=start,
        type_name=TYPE_BOUNDARY,
        name="",
        x=0.0,
        y=-220.0,
        payload={"mode": "start", "tags": []},
    )
    add_node(
        nid=menu,
        type_name=TYPE_UI_WIDGET,
        name="Load",
        x=0.0,
        y=-20.0,
        payload={
            "title": "Load",
            "mode": "schema",
            "widget": {
                "type": "vbox",
                "children": (
                    [{"type": "label", "text": "Load"}]
                    + [{"type": "button", "text": f"Slot {i+1}"} for i in range(nslots)]
                    + [{"type": "button", "text": "Back"}]
                ),
            },
            "effects": [],
        },
    )
    add_node(
        nid=end_back,
        type_name=TYPE_BOUNDARY,
        name="",
        x=520.0,
        y=240.0,
        payload={"mode": "end"},
    )

    add_edge(start, menu)

    for i in range(nslots):
        sid = f"t_load_{i+1}"
        add_node(
            nid=sid,
            type_name=TYPE_LOAD_GAME,
            name=f"Load Slot {i+1}",
            x=float(i - (nslots - 1) / 2) * 260.0,
            y=240.0,
            payload={"slot": float(i + 1)},
        )
        add_edge(menu, sid)
        # If the slot is empty (load fails), the runner advances to the next node.
        # Loop back so the player can pick another slot.
        add_edge(sid, menu)

    add_edge(menu, end_back)

    xs = [float(n.get("x", 0.0)) for n in nodes]
    ys = [float(n.get("y", 0.0)) for n in nodes]
    bbox = {
        "min_x": min(xs) if xs else 0.0,
        "min_y": min(ys) if ys else 0.0,
        "max_x": max(xs) if xs else 0.0,
        "max_y": max(ys) if ys else 0.0,
    }
    return {"version": 1, "nodes": nodes, "edges": edges, "bbox": bbox}
