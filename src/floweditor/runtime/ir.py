from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RuntimeNode:
    id: str
    type_name: str
    name: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RuntimeEdge:
    src_node: str
    src_socket: str
    dst_node: str
    dst_socket: str
    kind: str = "flow"  # "flow" | "ui" (execution vs UI wiring)


@dataclass
class RuntimeScript:
    id: str
    name: str
    group_path: list[str] = field(default_factory=list)

    nodes: dict[str, RuntimeNode] = field(default_factory=dict)
    edges: list[RuntimeEdge] = field(default_factory=list)


@dataclass
class RuntimeProject:
    project_settings: dict[str, Any] = field(default_factory=dict)
    scripts: dict[str, RuntimeScript] = field(default_factory=dict)
    active_script: str | None = None
