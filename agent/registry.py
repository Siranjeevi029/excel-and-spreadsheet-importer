from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel


@dataclass
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    func: Callable[..., dict]

    def to_openai_schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.args_model.model_json_schema(),
            },
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, name: str, description: str, args_model: type[BaseModel]):
        def decorator(func: Callable[..., dict]) -> Callable[..., dict]:
            self._tools[name] = ToolSpec(name, description, args_model, func)
            return func

        return decorator

    def get(self, name: str) -> ToolSpec:
        if name not in self._tools:
            raise KeyError(f"Unknown tool: {name}")
        return self._tools[name]

    def all(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def schemas(self, enabled: list[str] | None = None) -> list[dict]:
        tools = self.all()
        if enabled:
            tools = [t for t in tools if t.name in enabled]
        return [t.to_openai_schema() for t in tools]

    def invoke(self, name: str, arguments: dict) -> dict:
        spec = self.get(name)
        args = spec.args_model.model_validate(arguments)
        return spec.func(**args.model_dump())


registry = ToolRegistry()
