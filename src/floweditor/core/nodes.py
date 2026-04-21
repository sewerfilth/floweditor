from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Iterable

from floweditor.core.graph import FlowGraph, NodeData, NodeId, SocketAddress
from floweditor.core.registry import NodeRegistry, NodeType

TYPE_START = "flow.start"
TYPE_END = "flow.end"

# Consolidated / migrated type names (hard-migration target set)
TYPE_BOUNDARY = "flow.boundary"  # start/end in one node
TYPE_INVOKE = "flow.invoke"  # call/jump/precomp/open_precomp in one node
TYPE_NOOP = "flow.noop"  # migration shim: passthrough

TYPE_VN_SET_PROPERTY = "vn.set_property"  # background/sound in one node
TYPE_UTIL_SET_PROPERTY = "util.set_property"  # window/ui_scale/audio in one node

TYPE_UI_DISPLAY = "ui.display"  # label/image
TYPE_UI_INPUT = "ui.input"  # button/checkbox/slider/radio/dropdown
TYPE_UI_CONTAINER = "ui.container"  # vbox/hbox/panel/spacer

# Visual novel/runtime-oriented scaffolding type names
TYPE_BRANCH = "flow.branch"  # conditional branching

# Variable helpers (Blueprint-like)
TYPE_VARS_SET = "vars.set"
TYPE_VARS_GET = "vars.get"
TYPE_VARS_BRANCH = "vars.branch"

# Data/value nodes (soft typing). These connect via kind="data" sockets.
TYPE_VARS_VALUE = "vars.value"
TYPE_TEXT_FORMAT = "text.format"
TYPE_VARS_TO_INT = "vars.to_int"
TYPE_VARS_TO_FLOAT = "vars.to_float"
TYPE_VARS_TO_BOOL = "vars.to_bool"
TYPE_VARS_TO_TEXT = "vars.to_text"

# Math/value nodes (soft typing). These connect via kind="data" sockets.
TYPE_MATH_ADD = "math.add"
TYPE_MATH_SUB = "math.sub"
TYPE_MATH_MUL = "math.mul"
TYPE_MATH_DIV = "math.div"
TYPE_MATH_COMPARE = "math.compare"

# Text utility nodes (soft typing). These connect via kind="data" sockets.
TYPE_TEXT_SPLIT = "text.split"
TYPE_TEXT_REPLACE = "text.replace"
TYPE_TEXT_TRIM = "text.trim"
TYPE_TEXT_CONCAT = "text.concat"
TYPE_TEXT_LEN = "text.len"
TYPE_CALL_SCRIPT = "flow.call_script"  # script within script (call)
TYPE_JUMP_SCRIPT = "flow.jump_script"  # forward pointer/jump
TYPE_PRECOMP = (
    "flow.precomp"  # reference another script as reusable flow (multi-return)
)
TYPE_OPEN_PRECOMP = "open.precomp"  # generalized precomp/open (multi-return)

TYPE_DIALOG = "vn.dialog"
TYPE_SET_BACKGROUND = "vn.set_background"
TYPE_SET_SOUND = "vn.set_sound"

# Utility nodes (runtime settings)
TYPE_SET_WINDOW = "util.set_window"  # preferred window size
TYPE_SET_UI_SCALE = "util.set_ui_scale"  # UI scale (DPI-ish)
TYPE_SET_AUDIO = "util.set_audio"  # audio settings
TYPE_SLEEP = "util.sleep"  # wait N ticks (0 => 1)

# Utility nodes (debug)
TYPE_HEAD_VIEWER = "util.head_viewer"  # connect to any node to preview its screen

# Utility nodes (save/load)
TYPE_SAVE_GAME = "util.save_game"
TYPE_LOAD_GAME = "util.load_game"
TYPE_NEW_GAME = "util.new_game"

# UI nodes (widget-schema driven)
TYPE_UI_WIDGET = "ui.widget"  # show an interactive widget tree
TYPE_UI_LABEL = "ui.label"  # widget primitive: label
TYPE_UI_BUTTON = "ui.button"  # widget primitive: button
TYPE_UI_IMAGE = "ui.image"  # widget primitive: image
TYPE_UI_CHECKBOX = "ui.checkbox"  # widget primitive: checkbox (interactive)
TYPE_UI_SLIDER = "ui.slider"  # widget primitive: slider/stepper (interactive)
TYPE_UI_RADIO = "ui.radio"  # widget primitive: radio/enum (interactive)
TYPE_UI_DROPDOWN = "ui.dropdown"  # widget primitive: dropdown/enum (interactive)
TYPE_UI_PANEL = "ui.panel"  # widget primitive: container
TYPE_UI_VBOX = "ui.vbox"  # widget primitive: container
TYPE_UI_HBOX = "ui.hbox"  # widget primitive: container
TYPE_UI_SPACER = "ui.spacer"  # widget primitive: layout

# UI stack composition (explicit layering / panels)
TYPE_UI_MERGE = "ui.merge"  # merge a ui.* widget subgraph onto a z-order stack

# UI composition
TYPE_UI_PRECOMP = (
    "ui.precomp"  # reference another script as a reusable widget (precomp)
)
TYPE_UI_VALIDATE = (
    "ui.validate"  # validate that ui.widget was shown within the current precomp
)


@dataclass(frozen=True)
class SocketSpec:
    name: str
    direction: str  # "in" | "out"
    kind: str = "flow"  # typed wiring kind ("flow" | "ui")
    max_in: int | None = 1  # only applies when direction == "in"; None => unlimited
    # Optional soft data type hint for kind="data" sockets (used for pin coloring/UI).
    # Kept intentionally loose: "int" | "float" | "bool" | "text" | "json" | "auto".
    data_type: str | None = None


@dataclass(frozen=True)
class ParamSpec:
    key: str
    label: str
    # kind: "str" | "text" | "bool" | "float" | "tags" | "path" | "script" | "json" | "effects" | "choices" | "str_list"
    kind: str
    placeholder: str = ""
    help: str = ""
    default: Any = ""


@dataclass(frozen=True)
class NodeSpec:
    type_name: str
    display_name: str
    sockets: tuple[SocketSpec, ...]
    description: str = ""
    params: tuple[ParamSpec, ...] = ()
    default_payload: dict[str, Any] | None = None


START_NODE = NodeSpec(
    type_name=TYPE_START,
    display_name="Start",
    sockets=(SocketSpec("out", "out"),),
    description=(
        "Script entry point. Connect to the first action; optional tags are used "
        "for precomp entry selection."
    ),
    params=(
        ParamSpec(
            "tags",
            "Entry Tags",
            "tags",
            placeholder="comma-separated tags",
            help="Optional. Used by Invoke/Precomp nodes to pick a tagged Start node in the target script.",
            default=[],
        ),
    ),
    default_payload={"tags": []},
)


BOUNDARY_NODE = NodeSpec(
    type_name=TYPE_BOUNDARY,
    display_name="Boundary",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Script boundary. Mode=start acts as entry; mode=end acts as return/stop.",
    params=(
        ParamSpec(
            "mode",
            "Mode",
            "str",
            placeholder="start | end",
            help=(
                "start: behaves like a Start node (script entry).\n"
                "end: behaves like an End node (returns/stops)."
            ),
            default="start",
        ),
        ParamSpec(
            "tags",
            "Entry Tags",
            "tags",
            placeholder="comma-separated tags",
            help="Only used when Mode=start. Lets other nodes select this boundary as an entry via tag.",
            default=[],
        ),
    ),
    default_payload={"mode": "start", "tags": [], "return": "default"},
)

END_NODE = NodeSpec(
    type_name=TYPE_END,
    display_name="Return / Stop",
    sockets=(SocketSpec("in", "in"),),
    description="Ends execution. In a called/precomp script, returns control to the caller using the Return Label.",
    params=(),
    default_payload={"return": "default"},
)


NOOP_NODE = NodeSpec(
    type_name=TYPE_NOOP,
    display_name="No-op",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="No-op node (passthrough). Used for migration shims.",
    params=(),
    default_payload={},
)


BRANCH_NODE = NodeSpec(
    type_name=TYPE_BRANCH,
    display_name="Branch",
    sockets=(
        SocketSpec("in", "in"),
        SocketSpec("out", "out"),
        SocketSpec("out2", "out"),
        # Optional Blueprint-style bool condition input. When wired, overrides expr.
        SocketSpec("condition", "in", kind="data", data_type="bool"),
    ),
    description="Conditional split. If true, follow Out; if false, follow Out2 (fallback to Out when missing).",
    params=(
        ParamSpec(
            "expr",
            "Condition",
            "str",
            placeholder="e.g. flags.seen_intro OR stats.affinity == 3",
            help=(
                "Expression evaluated at runtime.\n\n"
                "Notes:\n"
                "- You can reference vars by key (e.g. flags.seen_intro).\n"
                "- Comparisons: ==, !=, >, >=, <, <= (numeric comparisons require numeric values)."
            ),
            default="",
        ),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"flags.seen_intro": true}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs (before choosing the outgoing edge).\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={"expr": "", "effects": []},
)


VARS_SET_NODE = NodeSpec(
    type_name=TYPE_VARS_SET,
    display_name="Set Var",
    sockets=(
        SocketSpec("in", "in"),
        SocketSpec("out", "out"),
        # Optional data input; when connected overrides the Value literal.
        SocketSpec("value", "in", kind="data"),
    ),
    description="Set a variable (local if defined for this script, otherwise global).",
    params=(
        ParamSpec(
            "key",
            "Var Key",
            "str",
            placeholder="e.g. flags.seen_intro",
            help=(
                "Variable key. If this key exists in locals for the active script, "
                "it writes local; otherwise writes global."
            ),
            default="",
        ),
        ParamSpec(
            "value",
            "Value",
            "str",
            placeholder='e.g. true | 3 | 3.5 | null | "hello"',
            help=(
                "String is parsed into a value. Supported literals: true/false, "
                "null/none, ints, floats, quoted strings; otherwise treated as a raw string."
            ),
            default="",
        ),
    ),
    default_payload={"key": "", "value": ""},
)


VARS_GET_NODE = NodeSpec(
    type_name=TYPE_VARS_GET,
    display_name="Print Var",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Emit a status line with the current value of a variable (preview/debug).",
    params=(
        ParamSpec(
            "key",
            "Var Key",
            "str",
            placeholder="e.g. flags.seen_intro",
            help="Reads the scoped value (local if defined for this script, otherwise global).",
            default="",
        ),
    ),
    default_payload={"key": ""},
)


VARS_BRANCH_NODE = NodeSpec(
    type_name=TYPE_VARS_BRANCH,
    display_name="Var Branch",
    sockets=(
        SocketSpec("in", "in"),
        SocketSpec("out", "out"),
        SocketSpec("out2", "out"),
    ),
    description="Structured conditional branch without typing expressions.",
    params=(
        ParamSpec(
            "key",
            "Var Key",
            "str",
            placeholder="e.g. stats.affinity",
            help="Reads the scoped value (local if defined for this script, otherwise global).",
            default="",
        ),
        ParamSpec(
            "op",
            "Operator",
            "str",
            placeholder="== | != | > | >= | < | <=",
            help="For >,>=,<,<= both sides must be numeric (coerced via float) or the comparison is false.",
            default="==",
        ),
        ParamSpec(
            "value",
            "Compare To",
            "str",
            placeholder="e.g. 3",
            help="Parsed using the same rules as Set Var (numbers/bools/null/quoted strings).",
            default="",
        ),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"flags.seen_intro": true}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs (before choosing the outgoing edge).\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={"key": "", "op": "==", "value": "", "effects": []},
)


CALL_SCRIPT_NODE = NodeSpec(
    type_name=TYPE_CALL_SCRIPT,
    display_name="Run Script (Return)",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Calls another script and returns here when that script reaches an End node.",
    params=(
        ParamSpec("script_id", "Script", "script", placeholder="script id", default=""),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"add": {"stats.time": 1}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs (before the call).\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={"script_id": "", "effects": []},
)


JUMP_SCRIPT_NODE = NodeSpec(
    type_name=TYPE_JUMP_SCRIPT,
    display_name="Go To Script (No Return)",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Jumps to another script and clears the call stack (no return).",
    params=(
        ParamSpec("script_id", "Script", "script", placeholder="script id", default=""),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"flow.location": "city"}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs (before the jump).\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={"script_id": "", "effects": []},
)


INVOKE_NODE = NodeSpec(
    type_name=TYPE_INVOKE,
    display_name="Invoke",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description=(
        "Invokes another script in one of several modes: call (return), jump (no return), "
        "precomp (multi-return), open_precomp (blank script= current)."
    ),
    params=(
        ParamSpec(
            "mode",
            "Mode",
            "str",
            placeholder="call | jump | precomp | open_precomp",
            default="call",
        ),
        ParamSpec("script_id", "Script", "script", placeholder="script id", default=""),
        ParamSpec(
            "entry_tag",
            "Entry Tag",
            "str",
            placeholder="optional Start tag",
            help="If set, start the target script at a Start/Boundary node whose Entry Tags include this value.",
            default="",
        ),
        ParamSpec(
            "return_end_ids",
            "Return Ends",
            "precomp_returns",
            placeholder="Select End nodes in the target script (order maps to outgoing edges).",
            help=(
                "Precomp modes only: choose which End nodes count as valid returns.\n\n"
                "Mapping: the 1st selected End -> 1st outgoing edge, 2nd -> 2nd, etc."
            ),
            default=[],
        ),
        ParamSpec("ui_required", "UI Required", "bool", default=False),
        ParamSpec(
            "effects",
            "Effects",
            "effects",
            placeholder="(optional)",
            help=(
                "Optional effects to apply immediately when this node runs.\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}\n\n'
                "These are applied before continuing to the next flow node."
            ),
            default=[],
        ),
    ),
    default_payload={
        "mode": "call",
        "script_id": "",
        "entry_tag": "",
        "return_end_ids": [],
        "ui_required": False,
        "effects": [],
    },
)


DIALOG_NODE = NodeSpec(
    type_name=TYPE_DIALOG,
    display_name="Dialog",
    sockets=(
        SocketSpec("in", "in"),
        SocketSpec("out", "out"),
        # Optional data inputs; when connected, override payload speaker/text.
        SocketSpec("speaker", "in", kind="data", data_type="text"),
        SocketSpec("text", "in", kind="data", data_type="text"),
    ),
    description="Displays dialog text and waits for user input. Optional Choices map (by order) to outgoing edges.",
    params=(
        ParamSpec("speaker", "Speaker", "str", placeholder="e.g. Alice", default=""),
        ParamSpec("text", "Text", "text", placeholder="Dialog text", default=""),
        ParamSpec(
            "choices",
            "Choices",
            "choices",
            placeholder="(optional)",
            help=(
                "Optional choice list. Each choice maps (by order) to outgoing flow edges.\n\n"
                "Rules:\n"
                "- 1st choice -> 1st outgoing edge, 2nd -> 2nd, etc.\n"
                "- If a choice has an 'If' condition and it evaluates false, it is hidden.\n"
                "- If no visible choices remain, the dialog becomes a simple 'continue' prompt.\n\n"
                "Advanced: each choice can carry its own effects (not exposed in the basic editor yet)."
            ),
            default=[],
        ),
        ParamSpec(
            "effects",
            "Effects",
            "effects",
            placeholder="(optional)",
            help=(
                "Optional effects to apply when this dialog is shown (before waiting).\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={"speaker": "", "text": "", "choices": [], "effects": []},
)


VARS_VALUE_NODE = NodeSpec(
    type_name=TYPE_VARS_VALUE,
    display_name="Get Var",
    sockets=(SocketSpec("value", "out", kind="data", data_type="auto"),),
    description="Outputs the current value of a variable as a data connection.",
    params=(
        ParamSpec(
            "key",
            "Var Key",
            "str",
            placeholder="e.g. stats.affinity",
            help="Reads the scoped value (local if defined for this script, otherwise global).",
            default="",
        ),
        ParamSpec(
            "as",
            "As Type",
            "str",
            placeholder="auto | int | float | bool | text",
            help="Optional soft cast at read time; auto uses the stored value.",
            default="auto",
        ),
    ),
    default_payload={"key": "", "as": "auto"},
)


TEXT_FORMAT_NODE = NodeSpec(
    type_name=TYPE_TEXT_FORMAT,
    display_name="Format Text",
    sockets=(SocketSpec("text", "out", kind="data", data_type="text"),),
    description="Formats a string using {var.key} placeholders resolved from current variables.",
    params=(
        ParamSpec(
            "template",
            "Template",
            "text",
            placeholder="e.g. Affinity: {stats.affinity}",
            help="Use {var.key} placeholders to substitute variable values. Use {{ and }} to escape braces.",
            default="",
        ),
    ),
    default_payload={"template": ""},
)


def _math_binary_node(type_name: str, display_name: str, *, help_text: str) -> NodeSpec:
    return NodeSpec(
        type_name=type_name,
        display_name=display_name,
        sockets=(
            SocketSpec("a", "in", kind="data", data_type="float"),
            SocketSpec("b", "in", kind="data", data_type="float"),
            SocketSpec("out", "out", kind="data", data_type="float"),
        ),
        description=help_text,
        params=(
            ParamSpec(
                "a",
                "A",
                "str",
                placeholder="(optional if wired)",
                help="Optional literal input used when nothing is connected.",
                default="",
            ),
            ParamSpec(
                "b",
                "B",
                "str",
                placeholder="(optional if wired)",
                help="Optional literal input used when nothing is connected.",
                default="",
            ),
            ParamSpec(
                "fallback",
                "Fallback",
                "str",
                placeholder="(optional)",
                help="Used if the operation fails (e.g. non-numeric inputs, division by zero).",
                default="",
            ),
        ),
        default_payload={"a": "", "b": "", "fallback": ""},
    )


MATH_ADD_NODE = _math_binary_node(
    TYPE_MATH_ADD,
    "Add",
    help_text="Adds A + B as numbers (soft-cast to float).",
)
MATH_SUB_NODE = _math_binary_node(
    TYPE_MATH_SUB,
    "Subtract",
    help_text="Subtracts A - B as numbers (soft-cast to float).",
)
MATH_MUL_NODE = _math_binary_node(
    TYPE_MATH_MUL,
    "Multiply",
    help_text="Multiplies A * B as numbers (soft-cast to float).",
)
MATH_DIV_NODE = _math_binary_node(
    TYPE_MATH_DIV,
    "Divide",
    help_text="Divides A / B as numbers (soft-cast to float).",
)


TEXT_SPLIT_NODE = NodeSpec(
    type_name=TYPE_TEXT_SPLIT,
    display_name="Split Text",
    sockets=(
        SocketSpec("text", "in", kind="data", data_type="text"),
        SocketSpec("sep", "in", kind="data", data_type="text"),
        SocketSpec("index", "in", kind="data", data_type="int"),
        SocketSpec("text_out", "out", kind="data", data_type="text"),
    ),
    description="Splits Text by Separator and returns the part at Index.",
    params=(
        ParamSpec(
            "text",
            "Text",
            "text",
            placeholder="(optional if wired)",
            help="Optional literal input used when nothing is connected.",
            default="",
        ),
        ParamSpec(
            "sep",
            "Separator",
            "str",
            placeholder='e.g. "," (empty => whitespace split)',
            help="Separator to split on. Empty/blank uses whitespace splitting.",
            default="",
        ),
        ParamSpec(
            "index",
            "Index",
            "str",
            placeholder="0",
            help="0-based index of the part to return.",
            default="0",
        ),
        ParamSpec(
            "fallback",
            "Fallback",
            "text",
            placeholder="(optional)",
            help="Used if the split fails or index is out of range.",
            default="",
        ),
    ),
    default_payload={"text": "", "sep": "", "index": "0", "fallback": ""},
)


TEXT_REPLACE_NODE = NodeSpec(
    type_name=TYPE_TEXT_REPLACE,
    display_name="Replace Text",
    sockets=(
        SocketSpec("text", "in", kind="data", data_type="text"),
        SocketSpec("old", "in", kind="data", data_type="text"),
        SocketSpec("new", "in", kind="data", data_type="text"),
        SocketSpec("text_out", "out", kind="data", data_type="text"),
    ),
    description="Replaces all occurrences of Old with New in Text.",
    params=(
        ParamSpec(
            "text",
            "Text",
            "text",
            placeholder="(optional if wired)",
            help="Optional literal input used when nothing is connected.",
            default="",
        ),
        ParamSpec(
            "old",
            "Old",
            "str",
            placeholder="(optional if wired)",
            help="Substring to replace.",
            default="",
        ),
        ParamSpec(
            "new",
            "New",
            "str",
            placeholder="(optional if wired)",
            help="Replacement string.",
            default="",
        ),
    ),
    default_payload={"text": "", "old": "", "new": ""},
)


TEXT_TRIM_NODE = NodeSpec(
    type_name=TYPE_TEXT_TRIM,
    display_name="Trim Text",
    sockets=(
        SocketSpec("text", "in", kind="data", data_type="text"),
        SocketSpec("text_out", "out", kind="data", data_type="text"),
    ),
    description="Trims whitespace from the start and end of Text.",
    params=(
        ParamSpec(
            "text",
            "Text",
            "text",
            placeholder="(optional if wired)",
            help="Optional literal input used when nothing is connected.",
            default="",
        ),
    ),
    default_payload={"text": ""},
)


TEXT_CONCAT_NODE = NodeSpec(
    type_name=TYPE_TEXT_CONCAT,
    display_name="Concat Text",
    sockets=(
        SocketSpec("a", "in", kind="data", data_type="text"),
        SocketSpec("b", "in", kind="data", data_type="text"),
        SocketSpec("text_out", "out", kind="data", data_type="text"),
    ),
    description="Concatenates A and B as text.",
    params=(
        ParamSpec(
            "a",
            "A",
            "text",
            placeholder="(optional if wired)",
            help="Optional literal input used when nothing is connected.",
            default="",
        ),
        ParamSpec(
            "b",
            "B",
            "text",
            placeholder="(optional if wired)",
            help="Optional literal input used when nothing is connected.",
            default="",
        ),
    ),
    default_payload={"a": "", "b": ""},
)


TEXT_LEN_NODE = NodeSpec(
    type_name=TYPE_TEXT_LEN,
    display_name="Text Length",
    sockets=(
        SocketSpec("text", "in", kind="data", data_type="text"),
        SocketSpec("len", "out", kind="data", data_type="int"),
    ),
    description="Returns the length of Text.",
    params=(
        ParamSpec(
            "text",
            "Text",
            "text",
            placeholder="(optional if wired)",
            help="Optional literal input used when nothing is connected.",
            default="",
        ),
    ),
    default_payload={"text": ""},
)


MATH_COMPARE_NODE = NodeSpec(
    type_name=TYPE_MATH_COMPARE,
    display_name="Compare",
    sockets=(
        SocketSpec("a", "in", kind="data", data_type="auto"),
        SocketSpec("b", "in", kind="data", data_type="auto"),
        SocketSpec("out", "out", kind="data", data_type="bool"),
    ),
    description="Compares A and B and outputs a bool.",
    params=(
        ParamSpec(
            "op",
            "Operator",
            "str",
            placeholder="== | != | > | >= | < | <=",
            help="For >,>=,<,<= both sides are compared numerically (soft-cast to float).",
            default="==",
        ),
        ParamSpec(
            "a",
            "A",
            "str",
            placeholder="(optional if wired)",
            help="Optional literal input used when nothing is connected.",
            default="",
        ),
        ParamSpec(
            "b",
            "B",
            "str",
            placeholder="(optional if wired)",
            help="Optional literal input used when nothing is connected.",
            default="",
        ),
    ),
    default_payload={"op": "==", "a": "", "b": ""},
)


def _cast_node(type_name: str, display_name: str, *, out_type: str) -> NodeSpec:
    return NodeSpec(
        type_name=type_name,
        display_name=display_name,
        sockets=(
            SocketSpec("in", "in", kind="data", data_type="auto"),
            SocketSpec("out", "out", kind="data", data_type=out_type),
        ),
        description="Casts an input value (data) into the target type.",
        params=(
            ParamSpec(
                "value",
                "Value",
                "str",
                placeholder="(optional if wired)",
                help="Optional literal input used when nothing is connected.",
                default="",
            ),
            ParamSpec(
                "fallback",
                "Fallback",
                "str",
                placeholder="(optional)",
                help="Used if the cast fails.",
                default="",
            ),
        ),
        default_payload={"value": "", "fallback": ""},
    )


VARS_TO_INT_NODE = _cast_node(TYPE_VARS_TO_INT, "To Int", out_type="int")
VARS_TO_FLOAT_NODE = _cast_node(TYPE_VARS_TO_FLOAT, "To Float", out_type="float")
VARS_TO_BOOL_NODE = _cast_node(TYPE_VARS_TO_BOOL, "To Bool", out_type="bool")
VARS_TO_TEXT_NODE = _cast_node(TYPE_VARS_TO_TEXT, "To Text", out_type="text")


SET_BACKGROUND_NODE = NodeSpec(
    type_name=TYPE_SET_BACKGROUND,
    display_name="Set Background",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Sets the background image. Transition can be Instant or Crossfade; then auto-advances.",
    params=(
        ParamSpec(
            "asset_root",
            "Asset Root",
            "path",
            placeholder="(set by Assets panel)",
            help=(
                "Base folder for resolving Asset Path. Usually set automatically "
                "when you spawn this node from the Assets panel."
            ),
            default="",
        ),
        ParamSpec(
            "path",
            "Asset Path",
            "path",
            placeholder="relative path under Asset Root",
            help="Relative file path inside Asset Root.",
            default="",
        ),
        ParamSpec(
            "transition",
            "Transition",
            "text",
            placeholder="instant | crossfade",
            help="instant: swap immediately. crossfade: blend over Transition Ticks.",
            default="instant",
        ),
        ParamSpec(
            "transition_ticks",
            "Transition Ticks",
            "float",
            placeholder="crossfade duration in ticks (ignored for instant)",
            default=12.0,
        ),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"flow.bg": "street"}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs (before continuing).\n\n"
                "Supported effect shapes (advanced):\n"
                "- add: {\"add\": {\"some.number\": 1}}\n"
                "- set: {\"set\": {\"flags.done\": true}}"
            ),
            default=[],
        ),
    ),
    default_payload={
        "asset_root": "",
        "path": "",
        "transition": "instant",
        "transition_ticks": 12.0,
        "effects": [],
    },
)


SET_SOUND_NODE = NodeSpec(
    type_name=TYPE_SET_SOUND,
    display_name="Set Sound",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Plays/updates a sound or music asset (optionally looping) and auto-advances.",
    params=(
        ParamSpec(
            "asset_root",
            "Asset Root",
            "path",
            placeholder="(set by Assets panel)",
            help=(
                "Base folder for resolving Asset Path. Usually set automatically "
                "when you spawn this node from the Assets panel."
            ),
            default="",
        ),
        ParamSpec(
            "path",
            "Asset Path",
            "path",
            placeholder="relative path under Asset Root",
            help="Relative file path inside Asset Root.",
            default="",
        ),
        ParamSpec("loop", "Loop", "bool", default=False),
        ParamSpec("volume", "Volume", "float", placeholder="0.0 - 1.0", default=1.0),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"flow.music": "theme"}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs (before continuing).\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={
        "asset_root": "",
        "path": "",
        "loop": False,
        "volume": 1.0,
        "effects": [],
    },
)


VN_SET_PROPERTY_NODE = NodeSpec(
    type_name=TYPE_VN_SET_PROPERTY,
    display_name="Set VN Property",
    sockets=(
        SocketSpec("in", "in"),
        SocketSpec("out", "out"),
        # Optional data inputs; used when property selects matching fields.
        SocketSpec("path", "in", kind="data", data_type="text"),
        SocketSpec("transition", "in", kind="data", data_type="text"),
        SocketSpec("transition_ticks", "in", kind="data", data_type="float"),
        SocketSpec("loop", "in", kind="data", data_type="bool"),
        SocketSpec("volume", "in", kind="data", data_type="float"),
    ),
    description="Sets VN background or sound (property selects which fields apply).",
    params=(
        ParamSpec(
            "property",
            "Property",
            "str",
            placeholder="background | sound",
            default="background",
        ),
        ParamSpec(
            "asset_root",
            "Asset Root",
            "path",
            placeholder="(set by Assets panel)",
            default="",
        ),
        ParamSpec(
            "path", "Path", "path", placeholder="relative asset path", default=""
        ),
        ParamSpec(
            "transition",
            "Transition",
            "text",
            placeholder="instant | crossfade (background only)",
            default="instant",
        ),
        ParamSpec(
            "transition_ticks",
            "Transition Ticks",
            "float",
            placeholder="crossfade duration in ticks (background only)",
            default=12.0,
        ),
        ParamSpec("loop", "Loop", "bool", default=False),
        ParamSpec("volume", "Volume", "float", placeholder="0.0 - 1.0", default=1.0),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"flow.music": "theme"}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs (before continuing).\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={
        "property": "background",
        "asset_root": "",
        "path": "",
        "transition": "instant",
        "transition_ticks": 12.0,
        "loop": False,
        "volume": 1.0,
        "effects": [],
    },
)


SET_WINDOW_NODE = NodeSpec(
    type_name=TYPE_SET_WINDOW,
    display_name="Set Window",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Requests a preferred runtime window size (width×height).",
    params=(
        ParamSpec("width", "Width", "float", placeholder="e.g. 960", default=0.0),
        ParamSpec("height", "Height", "float", placeholder="e.g. 540", default=0.0),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"ui.window": "main"}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs.\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={"width": 0.0, "height": 0.0, "effects": []},
)


SET_UI_SCALE_NODE = NodeSpec(
    type_name=TYPE_SET_UI_SCALE,
    display_name="Set UI Scale",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Adjusts UI scaling for runtime rendering (DPI-ish).",
    params=(
        ParamSpec("scale", "Scale", "float", placeholder="1.0", default=1.0),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"ui.scale": 1.25}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs.\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={"scale": 1.0, "effects": []},
)


SET_AUDIO_NODE = NodeSpec(
    type_name=TYPE_SET_AUDIO,
    display_name="Set Audio",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Adjusts runtime audio settings (mute/master/music volumes).",
    params=(
        ParamSpec("mute", "Mute", "bool", default=False),
        ParamSpec(
            "master", "Master Volume", "float", placeholder="0.0 - 1.0", default=1.0
        ),
        ParamSpec(
            "music", "Music Volume", "float", placeholder="0.0 - 1.0", default=1.0
        ),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"audio.mute": false}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs.\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={"mute": False, "master": 1.0, "music": 1.0, "effects": []},
)


UTIL_SET_PROPERTY_NODE = NodeSpec(
    type_name=TYPE_UTIL_SET_PROPERTY,
    display_name="Set Utility Property",
    sockets=(
        SocketSpec("in", "in"),
        SocketSpec("out", "out"),
        # Optional data inputs; used when property selects matching fields.
        SocketSpec("width", "in", kind="data", data_type="float"),
        SocketSpec("height", "in", kind="data", data_type="float"),
        SocketSpec("scale", "in", kind="data", data_type="float"),
        SocketSpec("mute", "in", kind="data", data_type="bool"),
        SocketSpec("master", "in", kind="data", data_type="float"),
        SocketSpec("music", "in", kind="data", data_type="float"),
    ),
    description="Sets utility/runtime settings (property selects which fields apply).",
    params=(
        ParamSpec(
            "property",
            "Property",
            "str",
            placeholder="window | ui_scale | audio",
            default="window",
        ),
        ParamSpec("width", "Width", "float", placeholder="e.g. 960", default=0.0),
        ParamSpec("height", "Height", "float", placeholder="e.g. 540", default=0.0),
        ParamSpec("scale", "Scale", "float", placeholder="1.0", default=1.0),
        ParamSpec("mute", "Mute", "bool", default=False),
        ParamSpec(
            "master", "Master Volume", "float", placeholder="0.0 - 1.0", default=1.0
        ),
        ParamSpec(
            "music", "Music Volume", "float", placeholder="0.0 - 1.0", default=1.0
        ),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"audio.mute": false}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs.\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={
        "property": "window",
        "width": 0.0,
        "height": 0.0,
        "scale": 1.0,
        "mute": False,
        "master": 1.0,
        "music": 1.0,
        "effects": [],
    },
)


SLEEP_NODE = NodeSpec(
    type_name=TYPE_SLEEP,
    display_name="Sleep (Ticks)",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Waits N ticks (0 means wait 1 tick). Useful for timed transitions and step-based animation.",
    params=(
        ParamSpec(
            "ticks",
            "Ticks",
            "float",
            placeholder="0 = 1 tick",
            default=0.0,
        ),
    ),
    default_payload={"ticks": 0.0},
)


HEAD_VIEWER_NODE = NodeSpec(
    type_name=TYPE_HEAD_VIEWER,
    display_name="Head Viewer",
    sockets=(SocketSpec("in", "in", kind="viewer"),),
    description="Connect to any node's View port to preview that node's screen.",
    params=(),
    default_payload={},
)


SAVE_GAME_NODE = NodeSpec(
    type_name=TYPE_SAVE_GAME,
    display_name="Save Game",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description=(
        "Writes the current game state to a save slot. Slot 0 uses the runtime's current slot. "
        "Settings are persisted separately."
    ),
    params=(
        ParamSpec("slot", "Slot", "float", placeholder="0 = current", default=0.0),
        ParamSpec("title", "Title", "str", placeholder="optional", default=""),
    ),
    default_payload={"slot": 0.0, "title": ""},
)


LOAD_GAME_NODE = NodeSpec(
    type_name=TYPE_LOAD_GAME,
    display_name="Load Game",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description=(
        "Loads a save slot and resumes from its saved point. Slot 0 uses the runtime's current slot. "
        "If the slot doesn't exist, continues to the next node."
    ),
    params=(
        ParamSpec("slot", "Slot", "float", placeholder="0 = current", default=0.0),
    ),
    default_payload={"slot": 0.0},
)


NEW_GAME_NODE = NodeSpec(
    type_name=TYPE_NEW_GAME,
    display_name="New Game",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Resets game state to defaults (preserving settings.*) and restarts.",
    params=(
        ParamSpec(
            "script_id", "Start Script", "script", placeholder="optional", default=""
        ),
    ),
    default_payload={"script_id": ""},
)


UI_WIDGET_NODE = NodeSpec(
    type_name=TYPE_UI_WIDGET,
    display_name="Widget",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Builds and shows a UI widget tree. Buttons map (by order) to outgoing edges.",
    params=(
        ParamSpec("title", "Title", "str", placeholder="e.g. Inventory", default=""),
        ParamSpec(
            "mode",
            "Mode",
            "str",
            placeholder="schema | upstream",
            default="schema",
        ),
        ParamSpec(
            "widget",
            "Widget (JSON)",
            "json",
            placeholder=(
                "{\n"
                '  "type": "vbox",\n'
                '  "children": [\n'
                '    {"type": "label", "text": "Pick an option"},\n'
                '    {"type": "button", "text": "Open map"},\n'
                '    {"type": "button", "text": "Close"}\n'
                "  ]\n"
                "}\n\n"
                "Notes:\n"
                "- Buttons map to outgoing connections by order (1st button -> 1st outgoing edge).\n"
                '- Optional gating: {"if": "flags.has_key"}\n'
                '- Optional per-button effects: {"effects": [...]}'
            ),
            default={"type": "vbox", "children": []},
        ),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"add": {"stats.time": 1}}\n]',
            help=(
                "Optional effects to apply immediately when this UI is shown.\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={
        "title": "",
        "mode": "schema",
        "widget": {"type": "vbox", "children": []},
        "effects": [],
    },
)


UI_PRECOMP_NODE = NodeSpec(
    type_name=TYPE_UI_PRECOMP,
    display_name="Precomp Widget",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Runs another script as a reusable UI precomp. Selected End nodes define possible returns.",
    params=(
        ParamSpec(
            "script_id", "Widget Script", "script", placeholder="script id", default=""
        ),
        ParamSpec(
            "entry_tag",
            "Entry Tag",
            "str",
            placeholder="optional Start tag",
            help="If set, start the target script at a Start/Boundary node whose Entry Tags include this value.",
            default="",
        ),
        ParamSpec(
            "return_end_ids",
            "Return Ends",
            "precomp_returns",
            placeholder="Select End nodes in the target script (order maps to outgoing edges).",
            help=(
                "Choose which End nodes count as valid returns.\n\n"
                "Mapping: the 1st selected End -> 1st outgoing edge, 2nd -> 2nd, etc."
            ),
            default=[],
        ),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"add": {"stats.time": 1}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs (before entering the precomp).\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={
        "script_id": "",
        "entry_tag": "",
        "return_end_ids": [],
        "returns": ["default"],
        "effects": [],
    },
)


PRECOMP_NODE = NodeSpec(
    type_name=TYPE_PRECOMP,
    display_name="Precomp (Multi-Return)",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Runs another script as a reusable flow chunk. Selected End nodes define possible returns.",
    params=(
        ParamSpec("script_id", "Script", "script", placeholder="script id", default=""),
        ParamSpec(
            "entry_tag",
            "Entry Tag",
            "str",
            placeholder="optional Start tag",
            help="If set, start the target script at a Start/Boundary node whose Entry Tags include this value.",
            default="",
        ),
        ParamSpec(
            "return_end_ids",
            "Return Ends",
            "precomp_returns",
            placeholder="Select End nodes in the target script (order maps to outgoing edges).",
            help=(
                "Choose which End nodes count as valid returns.\n\n"
                "Mapping: the 1st selected End -> 1st outgoing edge, 2nd -> 2nd, etc."
            ),
            default=[],
        ),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"add": {"stats.time": 1}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs (before entering the precomp).\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={
        "script_id": "",
        "entry_tag": "",
        "return_end_ids": [],
        "effects": [],
    },
)


OPEN_PRECOMP_NODE = NodeSpec(
    type_name=TYPE_OPEN_PRECOMP,
    display_name="Open Precomp",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Runs a precomp-like script with multi-return. If Script is blank, uses the current script.",
    params=(
        ParamSpec(
            "script_id",
            "Script",
            "script",
            placeholder="script id (blank = current)",
            default="",
        ),
        ParamSpec(
            "entry_tag",
            "Entry Tag",
            "str",
            placeholder="optional Start tag",
            help="If set, start the target script at a Start/Boundary node whose Entry Tags include this value.",
            default="",
        ),
        ParamSpec(
            "return_end_ids",
            "Return Ends",
            "precomp_returns",
            placeholder="Select End nodes in the target script (order maps to outgoing edges).",
            help=(
                "Choose which End nodes count as valid returns.\n\n"
                "Mapping: the 1st selected End -> 1st outgoing edge, 2nd -> 2nd, etc."
            ),
            default=[],
        ),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"add": {"stats.time": 1}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs (before entering the precomp).\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={
        "script_id": "",
        "entry_tag": "",
        "return_end_ids": [],
        "effects": [],
    },
)


UI_VALIDATE_NODE = NodeSpec(
    type_name=TYPE_UI_VALIDATE,
    display_name="Validate UI",
    sockets=(SocketSpec("in", "in"), SocketSpec("out", "out")),
    description="Guard node: validates that a UI was built within the current precomp frame.",
    params=(),
    default_payload={},
)


UI_LABEL_NODE = NodeSpec(
    type_name=TYPE_UI_LABEL,
    display_name="Label",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI primitive: renders static text.",
    params=(
        ParamSpec("text", "Text", "text", placeholder="Label text", default=""),
        ParamSpec("if", "If", "str", placeholder="optional condition", default=""),
    ),
    default_payload={"text": "", "if": ""},
)


UI_DISPLAY_NODE = NodeSpec(
    type_name=TYPE_UI_DISPLAY,
    display_name="Display",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI display node: label or image (kind selects which fields apply).",
    params=(
        ParamSpec("kind", "Kind", "str", placeholder="label | image", default="label"),
        ParamSpec("text", "Text", "text", placeholder="Label text", default=""),
        ParamSpec(
            "asset_root",
            "Asset Root",
            "path",
            placeholder="(set by Assets panel)",
            default="",
        ),
        ParamSpec(
            "path", "Path", "path", placeholder="relative asset path", default=""
        ),
        ParamSpec(
            "fit",
            "Fit",
            "str",
            placeholder="contain | cover | stretch",
            default="contain",
        ),
        ParamSpec("if", "If", "str", placeholder="optional condition", default=""),
    ),
    default_payload={
        "kind": "label",
        "text": "",
        "asset_root": "",
        "path": "",
        "fit": "contain",
        "if": "",
    },
)


UI_BUTTON_NODE = NodeSpec(
    type_name=TYPE_UI_BUTTON,
    display_name="Button",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI primitive: clickable button (can drive flow via outgoing edges).",
    params=(
        ParamSpec("text", "Text", "str", placeholder="Button text", default=""),
        ParamSpec(
            "action",
            "Action",
            "str",
            placeholder="(optional) save | load | exit | new_game",
            help=(
                "Optional built-in runtime action for this button. When set, the runtime will handle it directly "
                "(e.g. Save/Load/Exit/New Game) and the outgoing edge is ignored."
            ),
            default="",
        ),
        ParamSpec("if", "If", "str", placeholder="optional condition", default=""),
        ParamSpec(
            "effects",
            "Effects",
            "effects",
            placeholder="(optional)",
            help=(
                "Effects to apply when this button is clicked.\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={"text": "", "action": "", "if": "", "effects": []},
)


UI_INPUT_NODE = NodeSpec(
    type_name=TYPE_UI_INPUT,
    display_name="Input",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI input node: button/checkbox/slider/radio/dropdown (kind selects which fields apply).",
    params=(
        ParamSpec(
            "kind",
            "Kind",
            "str",
            placeholder="button | checkbox | slider | radio | dropdown",
            default="button",
        ),
        ParamSpec("text", "Text", "str", placeholder="Label", default=""),
        ParamSpec(
            "action",
            "Action",
            "str",
            placeholder="(button only) save | load | exit | new_game",
            help="Button only: optional built-in runtime action (Save/Load/Exit/New Game).",
            default="",
        ),
        ParamSpec(
            "key", "Var Key", "str", placeholder="e.g. flags.accepted", default=""
        ),
        ParamSpec(
            "default",
            "Default",
            "float",
            placeholder="(slider) default value",
            default=0.0,
        ),
        ParamSpec("default_bool", "Default (Bool)", "bool", default=False),
        ParamSpec("min", "Min", "float", placeholder="e.g. 0", default=0.0),
        ParamSpec("max", "Max", "float", placeholder="e.g. 1", default=1.0),
        ParamSpec("step", "Step", "float", placeholder="e.g. 0.1", default=0.1),
        ParamSpec(
            "options",
            "Options",
            "str_list",
            placeholder="(radio/dropdown options)",
            help="Only used for radio/dropdown. Each string becomes an option in order.",
            default=[],
        ),
        ParamSpec(
            "effects",
            "Effects",
            "effects",
            placeholder="(optional)",
            help=(
                "Effects to apply when this input is activated (button) or used (slider/radio/dropdown).\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
        ParamSpec(
            "effects_on",
            "Effects (On)",
            "effects",
            placeholder="(checkbox only)",
            help="Checkbox only: effects to apply when the checkbox is checked.",
            default=[],
        ),
        ParamSpec(
            "effects_off",
            "Effects (Off)",
            "effects",
            placeholder="(checkbox only)",
            help="Checkbox only: effects to apply when the checkbox is unchecked.",
            default=[],
        ),
        ParamSpec("if", "If", "str", placeholder="optional condition", default=""),
    ),
    default_payload={
        "kind": "button",
        "text": "",
        "action": "",
        "key": "",
        "default": 0.0,
        "default_bool": False,
        "min": 0.0,
        "max": 1.0,
        "step": 0.1,
        "options": [],
        "effects": [],
        "effects_on": [],
        "effects_off": [],
        "if": "",
    },
)


UI_IMAGE_NODE = NodeSpec(
    type_name=TYPE_UI_IMAGE,
    display_name="Image",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI primitive: displays an image asset.",
    params=(
        ParamSpec(
            "asset_root",
            "Asset Root",
            "path",
            placeholder="(set by Assets panel)",
            default="",
        ),
        ParamSpec(
            "path", "Path", "path", placeholder="relative asset path", default=""
        ),
        ParamSpec(
            "fit",
            "Fit",
            "str",
            placeholder="contain | cover | stretch",
            default="contain",
        ),
        ParamSpec("if", "If", "str", placeholder="optional condition", default=""),
    ),
    default_payload={"asset_root": "", "path": "", "fit": "contain", "if": ""},
)


UI_CHECKBOX_NODE = NodeSpec(
    type_name=TYPE_UI_CHECKBOX,
    display_name="Checkbox",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI primitive: checkbox toggle that can write to a variable and apply effects.",
    params=(
        ParamSpec("text", "Text", "str", placeholder="Checkbox label", default=""),
        ParamSpec(
            "key", "Var Key", "str", placeholder="e.g. flags.accepted", default=""
        ),
        ParamSpec("default", "Default", "bool", placeholder="", default=False),
        ParamSpec(
            "effects_on",
            "Effects (On)",
            "json",
            placeholder='[\n  {"set": {"flags.accepted": true}}\n]',
            help=(
                "Checkbox only: effects to apply when the checkbox is checked.\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
        ParamSpec(
            "effects_off",
            "Effects (Off)",
            "json",
            placeholder='[\n  {"set": {"flags.accepted": false}}\n]',
            help=(
                "Checkbox only: effects to apply when the checkbox is unchecked.\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
        ParamSpec(
            "if",
            "If",
            "str",
            placeholder="optional condition",
            help=(
                "Optional visibility condition. Examples: flags.has_key, !flags.has_key, stats.score >= 3. "
                "Empty means always visible."
            ),
            default="",
        ),
    ),
    default_payload={
        "text": "",
        "key": "",
        "default": False,
        "effects_on": [],
        "effects_off": [],
        "if": "",
    },
)


UI_SLIDER_NODE = NodeSpec(
    type_name=TYPE_UI_SLIDER,
    display_name="Slider",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI primitive: numeric slider/stepper.",
    params=(
        ParamSpec("text", "Text", "str", placeholder="Slider label", default=""),
        ParamSpec(
            "key", "Var Key", "str", placeholder="e.g. settings.volume", default=""
        ),
        ParamSpec("min", "Min", "float", placeholder="e.g. 0", default=0.0),
        ParamSpec("max", "Max", "float", placeholder="e.g. 1", default=1.0),
        ParamSpec("step", "Step", "float", placeholder="e.g. 0.1", default=0.1),
        ParamSpec("default", "Default", "float", placeholder="e.g. 0.5", default=0.5),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"settings.volume": 0.8}}\n]',
            help=(
                "Optional effects to apply when the slider value is committed.\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
        ParamSpec(
            "if",
            "If",
            "str",
            placeholder="optional condition",
            help=(
                "Optional visibility condition. Examples: flags.has_key, !flags.has_key, stats.score >= 3. "
                "Empty means always visible."
            ),
            default="",
        ),
    ),
    default_payload={
        "text": "",
        "key": "",
        "min": 0.0,
        "max": 1.0,
        "step": 0.1,
        "default": 0.5,
        "effects": [],
        "if": "",
    },
)


UI_RADIO_NODE = NodeSpec(
    type_name=TYPE_UI_RADIO,
    display_name="Radio",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI primitive: radio/enum selection.",
    params=(
        ParamSpec("text", "Text", "str", placeholder="Radio label", default=""),
        ParamSpec(
            "key", "Var Key", "str", placeholder="e.g. settings.quality", default=""
        ),
        ParamSpec(
            "options",
            "Options",
            "json",
            placeholder='["Low", "Medium", "High"]',
            help="List of option labels. Each string becomes an option in order.",
            default=["Option A", "Option B"],
        ),
        ParamSpec(
            "default",
            "Default",
            "str",
            placeholder="(must match an option)",
            default="",
        ),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"settings.quality": "High"}}\n]',
            help=(
                "Optional effects to apply when a selection is made.\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
        ParamSpec(
            "if",
            "If",
            "str",
            placeholder="optional condition",
            help=(
                "Optional visibility condition. Examples: flags.has_key, !flags.has_key, stats.score >= 3. "
                "Empty means always visible."
            ),
            default="",
        ),
    ),
    default_payload={
        "text": "",
        "key": "",
        "options": ["Option A", "Option B"],
        "default": "",
        "effects": [],
        "if": "",
    },
)


UI_DROPDOWN_NODE = NodeSpec(
    type_name=TYPE_UI_DROPDOWN,
    display_name="Dropdown",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI primitive: dropdown/enum selection.",
    params=(
        ParamSpec("text", "Text", "str", placeholder="Dropdown label", default=""),
        ParamSpec(
            "key", "Var Key", "str", placeholder="e.g. settings.language", default=""
        ),
        ParamSpec(
            "options",
            "Options",
            "json",
            placeholder='["English", "Japanese"]',
            help="List of option labels. Each string becomes an option in order.",
            default=["Option A", "Option B"],
        ),
        ParamSpec(
            "default",
            "Default",
            "str",
            placeholder="(must match an option)",
            default="",
        ),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"set": {"settings.language": "English"}}\n]',
            help=(
                "Optional effects to apply when a selection is made.\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
        ParamSpec(
            "if",
            "If",
            "str",
            placeholder="optional condition",
            help=(
                "Optional visibility condition. Examples: flags.has_key, !flags.has_key, stats.score >= 3. "
                "Empty means always visible."
            ),
            default="",
        ),
    ),
    default_payload={
        "text": "",
        "key": "",
        "options": ["Option A", "Option B"],
        "default": "",
        "effects": [],
        "if": "",
    },
)


UI_PANEL_NODE = NodeSpec(
    type_name=TYPE_UI_PANEL,
    display_name="Panel",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI container: groups child widgets.",
    params=(
        ParamSpec("padding", "Padding", "float", placeholder="e.g. 12", default=0.0),
        ParamSpec("if", "If", "str", placeholder="optional condition", default=""),
    ),
    default_payload={"padding": 0.0, "if": ""},
)


UI_VBOX_NODE = NodeSpec(
    type_name=TYPE_UI_VBOX,
    display_name="VBox",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI container: vertical layout of children.",
    params=(
        ParamSpec("spacing", "Spacing", "float", placeholder="e.g. 8", default=0.0),
        ParamSpec("if", "If", "str", placeholder="optional condition", default=""),
    ),
    default_payload={"spacing": 0.0, "if": ""},
)


UI_HBOX_NODE = NodeSpec(
    type_name=TYPE_UI_HBOX,
    display_name="HBox",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI container: horizontal layout of children.",
    params=(
        ParamSpec("spacing", "Spacing", "float", placeholder="e.g. 8", default=0.0),
        ParamSpec("if", "If", "str", placeholder="optional condition", default=""),
    ),
    default_payload={"spacing": 0.0, "if": ""},
)


UI_SPACER_NODE = NodeSpec(
    type_name=TYPE_UI_SPACER,
    display_name="Spacer",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI layout: inserts empty space between widgets.",
    params=(
        ParamSpec("size", "Size", "float", placeholder="e.g. 16", default=0.0),
        ParamSpec("if", "If", "str", placeholder="optional condition", default=""),
    ),
    default_payload={"size": 0.0, "if": ""},
)


UI_CONTAINER_NODE = NodeSpec(
    type_name=TYPE_UI_CONTAINER,
    display_name="Container",
    sockets=(SocketSpec("in", "in", kind="ui"), SocketSpec("out", "out", kind="ui")),
    description="UI container node: vbox/hbox/panel/spacer (kind selects which fields apply).",
    params=(
        ParamSpec(
            "kind",
            "Kind",
            "str",
            placeholder="vbox | hbox | panel | spacer",
            default="vbox",
        ),
        ParamSpec("spacing", "Spacing", "float", placeholder="e.g. 8", default=0.0),
        ParamSpec("padding", "Padding", "float", placeholder="e.g. 12", default=0.0),
        ParamSpec("size", "Size", "float", placeholder="(spacer) e.g. 16", default=0.0),
        ParamSpec("if", "If", "str", placeholder="optional condition", default=""),
    ),
    default_payload={
        "kind": "vbox",
        "spacing": 0.0,
        "padding": 0.0,
        "size": 0.0,
        "if": "",
    },
)


UI_MERGE_NODE = NodeSpec(
    type_name=TYPE_UI_MERGE,
    display_name="Merge UI (Stack)",
    sockets=(
        SocketSpec("in", "in", kind="flow"),
        SocketSpec("out", "out", kind="flow"),
        SocketSpec("ui", "in", kind="ui", max_in=None),
    ),
    description="Merges a UI widget onto a named z-order stack; top of stack can be interactive.",
    params=(
        ParamSpec("stack", "Stack", "str", placeholder="e.g. a", default="a"),
        ParamSpec("title", "Title", "str", placeholder="optional", default=""),
        ParamSpec(
            "mode", "Mode", "str", placeholder="upstream | schema", default="upstream"
        ),
        ParamSpec(
            "widget",
            "Widget (JSON)",
            "json",
            placeholder='{"type": "vbox", "children": []}',
            default={"type": "vbox", "children": []},
        ),
        ParamSpec(
            "effects",
            "Effects",
            "json",
            placeholder='[\n  {"add": {"stats.time": 1}}\n]',
            help=(
                "Optional effects to apply immediately when this node runs (after merging UI, before continuing).\n\n"
                "Supported effect shapes (advanced):\n"
                '- add: {"add": {"some.number": 1}}\n'
                '- set: {"set": {"flags.done": true}}'
            ),
            default=[],
        ),
    ),
    default_payload={
        "stack": "a",
        "title": "",
        "mode": "upstream",
        "widget": {"type": "vbox", "children": []},
        "effects": [],
    },
)


_NODE_SPECS: dict[str, NodeSpec] = {
    # Hard-migration target set
    TYPE_BOUNDARY: BOUNDARY_NODE,
    TYPE_NOOP: NOOP_NODE,
    TYPE_INVOKE: INVOKE_NODE,
    TYPE_VN_SET_PROPERTY: VN_SET_PROPERTY_NODE,
    TYPE_UTIL_SET_PROPERTY: UTIL_SET_PROPERTY_NODE,
    TYPE_UI_DISPLAY: UI_DISPLAY_NODE,
    TYPE_UI_INPUT: UI_INPUT_NODE,
    TYPE_UI_CONTAINER: UI_CONTAINER_NODE,
    # Vars
    TYPE_VARS_SET: VARS_SET_NODE,
    TYPE_VARS_GET: VARS_GET_NODE,
    TYPE_VARS_BRANCH: VARS_BRANCH_NODE,
    TYPE_VARS_VALUE: VARS_VALUE_NODE,
    TYPE_VARS_TO_INT: VARS_TO_INT_NODE,
    TYPE_VARS_TO_FLOAT: VARS_TO_FLOAT_NODE,
    TYPE_VARS_TO_BOOL: VARS_TO_BOOL_NODE,
    TYPE_VARS_TO_TEXT: VARS_TO_TEXT_NODE,
    TYPE_TEXT_FORMAT: TEXT_FORMAT_NODE,
    # Math/Text data nodes
    TYPE_MATH_ADD: MATH_ADD_NODE,
    TYPE_MATH_SUB: MATH_SUB_NODE,
    TYPE_MATH_MUL: MATH_MUL_NODE,
    TYPE_MATH_DIV: MATH_DIV_NODE,
    TYPE_TEXT_SPLIT: TEXT_SPLIT_NODE,
    TYPE_TEXT_REPLACE: TEXT_REPLACE_NODE,
    TYPE_TEXT_TRIM: TEXT_TRIM_NODE,
    TYPE_TEXT_CONCAT: TEXT_CONCAT_NODE,
    TYPE_TEXT_LEN: TEXT_LEN_NODE,
    TYPE_MATH_COMPARE: MATH_COMPARE_NODE,
    # Legacy / back-compat types
    TYPE_START: START_NODE,
    TYPE_END: END_NODE,
    TYPE_BRANCH: BRANCH_NODE,
    TYPE_CALL_SCRIPT: CALL_SCRIPT_NODE,
    TYPE_JUMP_SCRIPT: JUMP_SCRIPT_NODE,
    TYPE_PRECOMP: PRECOMP_NODE,
    TYPE_OPEN_PRECOMP: OPEN_PRECOMP_NODE,
    TYPE_DIALOG: DIALOG_NODE,
    TYPE_SET_BACKGROUND: SET_BACKGROUND_NODE,
    TYPE_SET_SOUND: SET_SOUND_NODE,
    TYPE_SET_WINDOW: SET_WINDOW_NODE,
    TYPE_SET_UI_SCALE: SET_UI_SCALE_NODE,
    TYPE_SET_AUDIO: SET_AUDIO_NODE,
    TYPE_SLEEP: SLEEP_NODE,
    TYPE_HEAD_VIEWER: HEAD_VIEWER_NODE,
    TYPE_SAVE_GAME: SAVE_GAME_NODE,
    TYPE_LOAD_GAME: LOAD_GAME_NODE,
    TYPE_NEW_GAME: NEW_GAME_NODE,
    TYPE_UI_WIDGET: UI_WIDGET_NODE,
    TYPE_UI_PRECOMP: UI_PRECOMP_NODE,
    TYPE_UI_VALIDATE: UI_VALIDATE_NODE,
    TYPE_UI_LABEL: UI_LABEL_NODE,
    TYPE_UI_BUTTON: UI_BUTTON_NODE,
    TYPE_UI_IMAGE: UI_IMAGE_NODE,
    TYPE_UI_CHECKBOX: UI_CHECKBOX_NODE,
    TYPE_UI_SLIDER: UI_SLIDER_NODE,
    TYPE_UI_RADIO: UI_RADIO_NODE,
    TYPE_UI_DROPDOWN: UI_DROPDOWN_NODE,
    TYPE_UI_PANEL: UI_PANEL_NODE,
    TYPE_UI_VBOX: UI_VBOX_NODE,
    TYPE_UI_HBOX: UI_HBOX_NODE,
    TYPE_UI_SPACER: UI_SPACER_NODE,
    TYPE_UI_MERGE: UI_MERGE_NODE,
}


def migrate_node_type_and_payload(
    type_name: str, payload: Any
) -> tuple[str, dict[str, Any]]:
    """Hard-migrate legacy node types into the consolidated node set.

    This is applied at load time. It should be:
    - conservative (only migrate known shapes)
    - resilient (never throw)
    - non-destructive where possible (preserve unknown keys)
    """

    payload_dict: dict[str, Any] = dict(payload) if isinstance(payload, dict) else {}

    # Back-compat: the old util.viewer was a value-inspector. It is now a connect-to-node Head Viewer.
    if type_name == "util.viewer":
        return TYPE_HEAD_VIEWER, {}

    if type_name == TYPE_START:
        out = {"mode": "start", "tags": payload_dict.get("tags", [])}
        # Preserve unknown keys.
        for k, v in payload_dict.items():
            if k not in out:
                out[k] = v
        return TYPE_BOUNDARY, out

    if type_name == TYPE_END:
        out = {"mode": "end", "return": payload_dict.get("return", "default")}
        for k, v in payload_dict.items():
            if k not in out:
                out[k] = v
        return TYPE_BOUNDARY, out

    if type_name in (
        TYPE_CALL_SCRIPT,
        TYPE_JUMP_SCRIPT,
        TYPE_PRECOMP,
        TYPE_OPEN_PRECOMP,
        TYPE_UI_PRECOMP,
    ):
        mode = {
            TYPE_CALL_SCRIPT: "call",
            TYPE_JUMP_SCRIPT: "jump",
            TYPE_PRECOMP: "precomp",
            TYPE_OPEN_PRECOMP: "open_precomp",
            TYPE_UI_PRECOMP: "precomp",
        }.get(type_name, "call")

        out: dict[str, Any] = {
            "mode": mode,
            "script_id": payload_dict.get("script_id", ""),
            "entry_tag": payload_dict.get("entry_tag", ""),
            "return_end_ids": payload_dict.get("return_end_ids", []),
            "effects": payload_dict.get("effects", []),
            "ui_required": bool(type_name == TYPE_UI_PRECOMP),
        }
        for k, v in payload_dict.items():
            if k not in out:
                out[k] = v
        return TYPE_INVOKE, out

    if type_name == TYPE_UI_VALIDATE:
        return TYPE_NOOP, payload_dict

    if type_name in (TYPE_SET_BACKGROUND, TYPE_SET_SOUND):
        prop = "background" if type_name == TYPE_SET_BACKGROUND else "sound"
        out = {
            "property": prop,
            "asset_root": payload_dict.get("asset_root", ""),
            "path": payload_dict.get("path", ""),
            "transition": payload_dict.get("transition", "instant"),
            "transition_ticks": payload_dict.get("transition_ticks", 12.0),
            "loop": payload_dict.get("loop", False),
            "volume": payload_dict.get("volume", 1.0),
            "effects": payload_dict.get("effects", []),
        }
        for k, v in payload_dict.items():
            if k not in out:
                out[k] = v
        return TYPE_VN_SET_PROPERTY, out

    if type_name in (TYPE_SET_WINDOW, TYPE_SET_UI_SCALE, TYPE_SET_AUDIO):
        prop = {
            TYPE_SET_WINDOW: "window",
            TYPE_SET_UI_SCALE: "ui_scale",
            TYPE_SET_AUDIO: "audio",
        }.get(type_name, "window")
        out = {
            "property": prop,
            "width": payload_dict.get("width", 0.0),
            "height": payload_dict.get("height", 0.0),
            "scale": payload_dict.get("scale", 1.0),
            "mute": payload_dict.get("mute", False),
            "master": payload_dict.get("master", 1.0),
            "music": payload_dict.get("music", 1.0),
            "effects": payload_dict.get("effects", []),
        }
        for k, v in payload_dict.items():
            if k not in out:
                out[k] = v
        return TYPE_UTIL_SET_PROPERTY, out

    if type_name == TYPE_UI_WIDGET:
        out = {
            "stack": payload_dict.get("stack", "a"),
            "title": payload_dict.get("title", ""),
            "mode": payload_dict.get("mode", "schema"),
            "widget": payload_dict.get("widget", {"type": "vbox", "children": []}),
            "effects": payload_dict.get("effects", []),
        }
        for k, v in payload_dict.items():
            if k not in out:
                out[k] = v
        return TYPE_UI_MERGE, out

    if type_name == TYPE_UI_LABEL:
        out = {
            "kind": "label",
            "text": payload_dict.get("text", ""),
            "if": payload_dict.get("if", ""),
        }
        for k, v in payload_dict.items():
            if k not in out:
                out[k] = v
        return TYPE_UI_DISPLAY, out

    if type_name == TYPE_UI_IMAGE:
        out = {
            "kind": "image",
            "asset_root": payload_dict.get("asset_root", ""),
            "path": payload_dict.get("path", ""),
            "fit": payload_dict.get("fit", "contain"),
            "if": payload_dict.get("if", ""),
        }
        for k, v in payload_dict.items():
            if k not in out:
                out[k] = v
        return TYPE_UI_DISPLAY, out

    if type_name in (
        TYPE_UI_BUTTON,
        TYPE_UI_CHECKBOX,
        TYPE_UI_SLIDER,
        TYPE_UI_RADIO,
        TYPE_UI_DROPDOWN,
    ):
        kind = {
            TYPE_UI_BUTTON: "button",
            TYPE_UI_CHECKBOX: "checkbox",
            TYPE_UI_SLIDER: "slider",
            TYPE_UI_RADIO: "radio",
            TYPE_UI_DROPDOWN: "dropdown",
        }.get(type_name, "button")
        out: dict[str, Any] = {
            "kind": kind,
            "text": payload_dict.get("text", ""),
            "key": payload_dict.get("key", ""),
            "default": payload_dict.get("default", 0.0),
            "default_bool": (
                payload_dict.get("default", False)
                if kind == "checkbox"
                else payload_dict.get("default_bool", False)
            ),
            "min": payload_dict.get("min", 0.0),
            "max": payload_dict.get("max", 1.0),
            "step": payload_dict.get("step", 0.1),
            "options": payload_dict.get("options", []),
            "effects": payload_dict.get("effects", []),
            "effects_on": payload_dict.get("effects_on", []),
            "effects_off": payload_dict.get("effects_off", []),
            "if": payload_dict.get("if", ""),
        }
        for k, v in payload_dict.items():
            if k not in out:
                out[k] = v
        return TYPE_UI_INPUT, out

    if type_name in (TYPE_UI_VBOX, TYPE_UI_HBOX, TYPE_UI_PANEL, TYPE_UI_SPACER):
        kind = {
            TYPE_UI_VBOX: "vbox",
            TYPE_UI_HBOX: "hbox",
            TYPE_UI_PANEL: "panel",
            TYPE_UI_SPACER: "spacer",
        }.get(type_name, "vbox")
        out = {
            "kind": kind,
            "spacing": payload_dict.get("spacing", 0.0),
            "padding": payload_dict.get("padding", 0.0),
            "size": payload_dict.get("size", 0.0),
            "if": payload_dict.get("if", ""),
        }
        for k, v in payload_dict.items():
            if k not in out:
                out[k] = v
        return TYPE_UI_CONTAINER, out

    return type_name, payload_dict


def resolve_socket_spec(type_name: str, socket_name: str) -> SocketSpec | None:
    # Implicit viewer output present on all nodes (connect Head Viewer here).
    if socket_name == "view":
        return SocketSpec(name="view", direction="out", kind="viewer", max_in=None)

    spec = get_node_spec(type_name)
    if spec is None:
        # Legacy fallback: treat in/out as flow sockets.
        if socket_name in ("in", "out"):
            return SocketSpec(
                name=socket_name,
                direction="in" if socket_name == "in" else "out",
                kind="flow",
            )
        return None
    for s in spec.sockets:
        if s.name == socket_name:
            return s
    # Back-compat for older saved edges where socket names were omitted or defaulted.
    if socket_name in ("in", "out"):
        return SocketSpec(
            name=socket_name,
            direction="in" if socket_name == "in" else "out",
            kind="flow",
        )
    return None


def get_node_spec(type_name: str) -> NodeSpec | None:
    return _NODE_SPECS.get(type_name)


def all_node_specs() -> dict[str, NodeSpec]:
    """Return all known node specs.

    Intended for tooling (audits, documentation generation).
    The returned dict is a shallow copy; callers must not mutate NodeSpec objects.
    """

    return dict(_NODE_SPECS)


def default_payload_for_type(type_name: str) -> dict[str, Any]:
    spec = get_node_spec(type_name)
    if spec is None or spec.default_payload is None:
        return {}
    return dict(spec.default_payload)


def normalize_payload_for_type(type_name: str, payload: Any) -> dict[str, Any]:
    """Normalize a node payload using schema defaults.

    Rules:
    - Unknown node types: preserve dict payload as-is.
    - Known node types: merge `default_payload` with payload (payload wins).
    - Never delete unknown keys.
    - Tolerate malformed payloads by returning a dict.

    This is intended for load-time robustness so older/newer project files
    don't crash the editor or produce missing fields.
    """

    if not isinstance(payload, dict):
        payload_dict: dict[str, Any] = {}
    else:
        payload_dict = dict(payload)

    defaults = default_payload_for_type(type_name)
    if not defaults:
        return payload_dict

    # Deepcopy defaults so list/dict defaults aren't shared.
    out: dict[str, Any] = copy.deepcopy(defaults)
    out.update(payload_dict)
    return out


def default_registry() -> NodeRegistry:
    reg = NodeRegistry()
    # Keep canonical, generic categories in the registry; the editor UI groups them
    # Blueprint-style (Script Logic / Execution / Latent / Framework) at menu-time.

    reg.register(
        NodeType(
            type_name=TYPE_BOUNDARY,
            display_name=BOUNDARY_NODE.display_name,
            category="Flow",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_BRANCH,
            display_name=BRANCH_NODE.display_name,
            category="Flow",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_INVOKE,
            display_name=INVOKE_NODE.display_name,
            category="Flow",
        )
    )

    reg.register(
        NodeType(
            type_name=TYPE_VARS_SET,
            display_name=VARS_SET_NODE.display_name,
            category="Vars",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_VARS_GET,
            display_name=VARS_GET_NODE.display_name,
            category="Vars",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_VARS_BRANCH,
            display_name=VARS_BRANCH_NODE.display_name,
            category="Vars",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_VARS_VALUE,
            display_name=VARS_VALUE_NODE.display_name,
            category="Vars",
        )
    )

    reg.register(
        NodeType(
            type_name=TYPE_VARS_TO_INT,
            display_name=VARS_TO_INT_NODE.display_name,
            category="Type",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_VARS_TO_FLOAT,
            display_name=VARS_TO_FLOAT_NODE.display_name,
            category="Type",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_VARS_TO_BOOL,
            display_name=VARS_TO_BOOL_NODE.display_name,
            category="Type",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_VARS_TO_TEXT,
            display_name=VARS_TO_TEXT_NODE.display_name,
            category="Type",
        )
    )

    reg.register(
        NodeType(
            type_name=TYPE_TEXT_FORMAT,
            display_name=TEXT_FORMAT_NODE.display_name,
            category="Text",
        )
    )

    reg.register(
        NodeType(
            type_name=TYPE_TEXT_SPLIT,
            display_name=TEXT_SPLIT_NODE.display_name,
            category="Text",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_TEXT_REPLACE,
            display_name=TEXT_REPLACE_NODE.display_name,
            category="Text",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_TEXT_TRIM,
            display_name=TEXT_TRIM_NODE.display_name,
            category="Text",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_TEXT_CONCAT,
            display_name=TEXT_CONCAT_NODE.display_name,
            category="Text",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_TEXT_LEN,
            display_name=TEXT_LEN_NODE.display_name,
            category="Text",
        )
    )

    reg.register(
        NodeType(
            type_name=TYPE_MATH_ADD,
            display_name=MATH_ADD_NODE.display_name,
            category="Math",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_MATH_SUB,
            display_name=MATH_SUB_NODE.display_name,
            category="Math",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_MATH_MUL,
            display_name=MATH_MUL_NODE.display_name,
            category="Math",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_MATH_DIV,
            display_name=MATH_DIV_NODE.display_name,
            category="Math",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_MATH_COMPARE,
            display_name=MATH_COMPARE_NODE.display_name,
            category="Math",
        )
    )

    reg.register(
        NodeType(
            type_name=TYPE_DIALOG, display_name=DIALOG_NODE.display_name, category="VN"
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_VN_SET_PROPERTY,
            display_name=VN_SET_PROPERTY_NODE.display_name,
            category="VN",
        )
    )

    reg.register(
        NodeType(
            type_name=TYPE_UTIL_SET_PROPERTY,
            display_name=UTIL_SET_PROPERTY_NODE.display_name,
            category="Utility",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_SLEEP,
            display_name=SLEEP_NODE.display_name,
            category="Utility",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_HEAD_VIEWER,
            display_name=HEAD_VIEWER_NODE.display_name,
            category="Utility",
        )
    )

    reg.register(
        NodeType(
            type_name=TYPE_UI_DISPLAY,
            display_name=UI_DISPLAY_NODE.display_name,
            category="UI",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_UI_INPUT,
            display_name=UI_INPUT_NODE.display_name,
            category="UI",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_UI_CONTAINER,
            display_name=UI_CONTAINER_NODE.display_name,
            category="UI",
        )
    )
    reg.register(
        NodeType(
            type_name=TYPE_UI_MERGE,
            display_name=UI_MERGE_NODE.display_name,
            category="UI",
        )
    )
    return reg


def create_start_payload(*, tags: Iterable[str] | None = None) -> dict[str, Any]:
    return {"mode": "start", "tags": list(tags or [])}


def get_start_tags(node: NodeData) -> set[str]:
    if node.type_name not in (TYPE_START, TYPE_BOUNDARY):
        return set()
    if (
        node.type_name == TYPE_BOUNDARY
        and str(node.payload.get("mode", "start") or "start").strip().lower() != "start"
    ):
        return set()
    tags = node.payload.get("tags", [])
    if not isinstance(tags, list):
        return set()
    return {str(t) for t in tags}


def resolve_upstream_start_tags(
    graph: FlowGraph,
    end_node_id: NodeId,
    *,
    max_hops: int = 2048,
) -> set[str]:
    """Resolve tags for an End node by walking upstream.

    This is intentionally conservative:
    - Unknown node types are allowed and simply traversed through.
    - Cycles are handled via a visited set.
    """

    visited_nodes: set[str] = set()
    tags: set[str] = set()

    # Build reverse adjacency by node id (dst -> src)
    rev: dict[str, set[str]] = {}
    for edge in graph.edges:
        rev.setdefault(edge.dst.node_id.value, set()).add(edge.src.node_id.value)

    frontier: list[str] = [end_node_id.value]
    hops = 0

    while frontier and hops < max_hops:
        current = frontier.pop(0)
        if current in visited_nodes:
            continue
        visited_nodes.add(current)

        node = graph.nodes.get(current)
        if node and node.type_name in (TYPE_START, TYPE_BOUNDARY):
            tags |= get_start_tags(node)

        for prev in rev.get(current, set()):
            if prev not in visited_nodes:
                frontier.append(prev)

        hops += 1

    return tags


def _shorten_text(text: str, max_len: int) -> str:
    t = " ".join(str(text or "").strip().split())
    if len(t) <= max_len:
        return t
    return t[: max(0, max_len - 1)].rstrip() + "…"


def node_summary_text(type_name: str, payload: dict[str, Any] | None) -> str:
    """Best-effort short description for rendering in the node body.

    This must be resilient to:
    - unknown node types
    - missing keys
    - unexpected payload shapes
    """
    p = payload if isinstance(payload, dict) else {}

    if type_name == TYPE_DIALOG:
        speaker = str(p.get("speaker", "") or "").strip()
        text = str(p.get("text", "") or "").strip()
        choices = p.get("choices", [])
        n_choices = len(choices) if isinstance(choices, list) else 0
        l1 = speaker
        l2 = _shorten_text(text, 80)
        if n_choices:
            if l1:
                l1 = f"{l1} ({n_choices} choices)"
            else:
                l1 = f"{n_choices} choices"
        return "\n".join([x for x in (l1, l2) if x]).strip()

    if type_name in (TYPE_SET_BACKGROUND, TYPE_SET_SOUND):
        path = str(p.get("path", "") or "").strip()
        transition = (
            str(p.get("transition", "") or "").strip()
            if type_name == TYPE_SET_BACKGROUND
            else ""
        )
        loop = p.get("loop") if type_name == TYPE_SET_SOUND else None
        volume = p.get("volume") if type_name == TYPE_SET_SOUND else None

        short_path = path.replace("\\", "/")
        if "/" in short_path:
            short_path = "/".join(short_path.split("/")[-2:])
        l1 = short_path
        meta: list[str] = []
        if transition:
            meta.append(transition)
        if isinstance(loop, bool) and loop:
            meta.append("loop")
        if isinstance(volume, (int, float)) and volume != 1.0:
            try:
                meta.append(f"vol={float(volume):.2g}")
            except Exception:
                pass
        l2 = ", ".join(meta)
        return "\n".join([x for x in (l1, l2) if x]).strip()

    if type_name == TYPE_VN_SET_PROPERTY:
        prop = str(p.get("property", "") or "").strip().lower()
        path = str(p.get("path", "") or "").strip()
        short_path = path.replace("\\", "/")
        if "/" in short_path:
            short_path = "/".join(short_path.split("/")[-2:])
        meta: list[str] = []
        if prop:
            meta.append(prop)
        if prop == "background":
            transition = str(p.get("transition", "") or "").strip()
            if transition:
                meta.append(transition)
        if prop == "sound":
            loop = p.get("loop")
            volume = p.get("volume")
            if isinstance(loop, bool) and loop:
                meta.append("loop")
            if isinstance(volume, (int, float)) and volume != 1.0:
                try:
                    meta.append(f"vol={float(volume):.2g}")
                except Exception:
                    pass
        l1 = short_path
        l2 = ", ".join(meta)
        return "\n".join([x for x in (l1, l2) if x]).strip()

    if type_name == TYPE_BRANCH:
        expr = str(p.get("expr", "") or "").strip()
        return _shorten_text(expr, 96)

    if type_name == TYPE_VARS_SET:
        k = str(p.get("key", "") or "").strip()
        v = str(p.get("value", "") or "").strip()
        if k and v:
            return f"{k}\n= {v}"
        return k or v

    if type_name == TYPE_VARS_GET:
        k = str(p.get("key", "") or "").strip()
        return k

    if type_name == TYPE_VARS_BRANCH:
        k = str(p.get("key", "") or "").strip()
        op = str(p.get("op", "==") or "==").strip()
        v = str(p.get("value", "") or "").strip()
        expr = " ".join([x for x in (k, op, v) if x])
        return _shorten_text(expr, 96)

    if type_name in (
        TYPE_CALL_SCRIPT,
        TYPE_JUMP_SCRIPT,
        TYPE_PRECOMP,
        TYPE_OPEN_PRECOMP,
        TYPE_UI_PRECOMP,
    ):
        script_id = str(p.get("script_id", "") or "").strip()
        entry_tag = str(p.get("entry_tag", "") or "").strip()
        if script_id and entry_tag:
            return f"{script_id}\n(tag: {entry_tag})"
        return script_id

    if type_name == TYPE_INVOKE:
        mode = str(p.get("mode", "call") or "call").strip().lower()
        script_id = str(p.get("script_id", "") or "").strip()
        entry_tag = str(p.get("entry_tag", "") or "").strip()
        l1 = f"{mode}: {script_id}" if script_id else mode
        l2 = f"tag: {entry_tag}" if entry_tag else ""
        return "\n".join([x for x in (l1, l2) if x]).strip()

    if type_name == TYPE_SLEEP:
        ticks = p.get("ticks")
        if isinstance(ticks, (int, float)):
            try:
                t = int(ticks)
            except Exception:
                t = None
            return f"ticks: {t if t is not None else ticks}"
        return ""

    if type_name == TYPE_SET_WINDOW:
        w = p.get("width")
        h = p.get("height")
        if isinstance(w, (int, float)) and isinstance(h, (int, float)) and (w or h):
            try:
                return f"{int(w)}×{int(h)}"
            except Exception:
                return f"{w}×{h}"
        return ""

    if type_name == TYPE_SET_UI_SCALE:
        s = p.get("scale")
        if isinstance(s, (int, float)) and s:
            return f"scale: {s}"
        return ""

    if type_name == TYPE_UTIL_SET_PROPERTY:
        prop = str(p.get("property", "") or "").strip().lower()
        if prop == "window":
            w = p.get("width")
            h = p.get("height")
            if isinstance(w, (int, float)) and isinstance(h, (int, float)) and (w or h):
                try:
                    return f"{int(w)}×{int(h)}"
                except Exception:
                    return f"{w}×{h}"
            return ""
        if prop == "ui_scale":
            s = p.get("scale")
            if isinstance(s, (int, float)) and s:
                return f"scale: {s}"
            return ""
        if prop == "audio":
            mute = bool(p.get("mute", False))
            master = p.get("master")
            music = p.get("music")
            parts2: list[str] = []
            if mute:
                parts2.append("mute")
            if isinstance(master, (int, float)) and master != 1.0:
                parts2.append(f"master={master}")
            if isinstance(music, (int, float)) and music != 1.0:
                parts2.append(f"music={music}")
            return ", ".join(parts2)

    if type_name == TYPE_BOUNDARY:
        mode = str(p.get("mode", "start") or "start").strip().lower()
        if mode == "start":
            tags = p.get("tags", [])
            if isinstance(tags, list) and tags:
                return "start\n" + ", ".join(
                    [str(t) for t in tags if str(t).strip()][:4]
                )
            return "start"
        if mode == "end":
            return "end"
        return mode

    if type_name == TYPE_UI_DISPLAY:
        kind = str(p.get("kind", "label") or "label").strip().lower() or "label"
        cond = str(p.get("if", "") or "").strip()
        if kind == "image":
            path = str(p.get("path", "") or "").strip()
            fit = str(p.get("fit", "contain") or "contain").strip().lower() or "contain"
            short_path = path.replace("\\", "/")
            if "/" in short_path:
                short_path = "/".join(short_path.split("/")[-2:])
            l1 = f"image ({fit})"
            l2 = short_path
        else:
            text = str(p.get("text", "") or "").strip()
            l1 = "label"
            l2 = _shorten_text(text, 90)
        if cond:
            return "\n".join([x for x in (l1, l2, f"if: {cond}") if x]).strip()
        return "\n".join([x for x in (l1, l2) if x]).strip()

    if type_name == TYPE_UI_INPUT:
        kind = str(p.get("kind", "button") or "button").strip().lower() or "button"
        text = str(p.get("text", "") or "").strip()
        key = str(p.get("key", "") or "").strip()
        cond = str(p.get("if", "") or "").strip()
        l1 = f"{kind}: {text}" if text else kind
        l2 = f"key: {key}" if key else ""
        l3 = f"if: {cond}" if cond else ""
        return "\n".join([x for x in (l1, l2, l3) if x]).strip()

    if type_name == TYPE_UI_CONTAINER:
        kind = str(p.get("kind", "vbox") or "vbox").strip().lower() or "vbox"
        cond = str(p.get("if", "") or "").strip()
        meta: list[str] = []
        if kind in ("vbox", "hbox"):
            try:
                spacing = float(p.get("spacing", 0.0))
            except Exception:
                spacing = 0.0
            if spacing:
                meta.append(f"spacing={spacing:g}")
        if kind == "panel":
            try:
                padding = float(p.get("padding", 0.0))
            except Exception:
                padding = 0.0
            if padding:
                meta.append(f"padding={padding:g}")
        if kind == "spacer":
            try:
                size = float(p.get("size", 0.0))
            except Exception:
                size = 0.0
            if size:
                meta.append(f"size={size:g}")
        l1 = kind
        l2 = ", ".join(meta)
        l3 = f"if: {cond}" if cond else ""
        return "\n".join([x for x in (l1, l2, l3) if x]).strip()

    if type_name == TYPE_UI_MERGE:
        title = str(p.get("title", "") or "").strip()
        mode = (
            str(p.get("mode", "upstream") or "upstream").strip().lower() or "upstream"
        )
        l1 = f"merge ({mode})"
        l2 = title
        return "\n".join([x for x in (l1, l2) if x]).strip()

    # Generic fallback: show the first couple of interesting keys.
    ignore = {"asset_root"}
    parts: list[str] = []
    for k in sorted(p.keys()):
        if k in ignore:
            continue
        v = p.get(k)
        if v in (None, "", [], {}):
            continue
        if isinstance(v, str):
            parts.append(f"{k}: {_shorten_text(v, 40)}")
        elif isinstance(v, (int, float, bool)):
            parts.append(f"{k}: {v}")
        elif isinstance(v, list):
            parts.append(f"{k}: [{len(v)}]")
        elif isinstance(v, dict):
            parts.append(f"{k}: {{{len(v)}}}")
        else:
            parts.append(f"{k}: …")
        if len(parts) >= 2:
            break

    return "\n".join(parts).strip()


def make_socket_address(node_id: NodeId, socket_name: str) -> SocketAddress:
    return SocketAddress(node_id=node_id, socket_name=socket_name)
