from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from floweditor.core.graph import FlowGraph


@dataclass(frozen=True)
class ScriptId:
    value: str

    @staticmethod
    def new() -> "ScriptId":
        return ScriptId(str(uuid4()))


@dataclass
class Script:
    id: ScriptId
    name: str
    group_path: list[str] = field(default_factory=list)
    graph: FlowGraph = field(default_factory=FlowGraph)


class FlowProject:
    """A Nuke-style single project file containing multiple scripts (graphs)."""

    def __init__(self) -> None:
        self.project_settings: dict[str, Any] = {}
        self.scripts: dict[str, Script] = {}
        self.active_script_id: str | None = None

    def ensure_default_script(self) -> str:
        if self.active_script_id and self.active_script_id in self.scripts:
            return self.active_script_id
        if self.scripts:
            self.active_script_id = next(iter(self.scripts.keys()))
            return self.active_script_id
        return self.add_script(name="Main", group_path=[])

    def add_script(
        self, *, name: str = "Script", group_path: list[str] | None = None
    ) -> str:
        sid = ScriptId.new().value
        script = Script(
            id=ScriptId(sid),
            name=name,
            group_path=list(group_path or []),
            graph=FlowGraph(),
        )
        self.scripts[sid] = script
        if self.active_script_id is None:
            self.active_script_id = sid
        return sid

    def set_active(self, script_id: str) -> None:
        if script_id in self.scripts:
            self.active_script_id = script_id

    def active_graph(self) -> FlowGraph:
        sid = self.ensure_default_script()
        return self.scripts[sid].graph

    def active_script(self) -> Script:
        sid = self.ensure_default_script()
        return self.scripts[sid]
