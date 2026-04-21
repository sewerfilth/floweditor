from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class NodeType:
    type_name: str
    display_name: str
    category: str = "Nodes"


class NodeRegistry:
    """Registry of available node types.

    This is intentionally small: it’s an extension point for adding new node types
    without changing UI code. UI should query this to populate creation menus.
    """

    def __init__(self) -> None:
        self._types: dict[str, NodeType] = {}

    def register(self, node_type: NodeType) -> None:
        self._types[node_type.type_name] = node_type

    def get(self, type_name: str) -> NodeType | None:
        return self._types.get(type_name)

    def all(self) -> list[NodeType]:
        return sorted(
            self._types.values(),
            key=lambda t: (t.category.lower(), t.display_name.lower()),
        )

    def __iter__(self) -> Iterable[NodeType]:
        return iter(self.all())
