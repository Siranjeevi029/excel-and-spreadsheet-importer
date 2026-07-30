from pydantic import BaseModel

from agent.registry import ToolRegistry


class _Args(BaseModel):
    x: int
    y: str = "default"


def test_register_and_schema():
    reg = ToolRegistry()

    @reg.register("add_thing", "Adds a thing.", _Args)
    def add_thing(x: int, y: str = "default") -> dict:
        return {"success": True, "x": x, "y": y}

    schema = reg.schemas()
    assert len(schema) == 1
    assert schema[0]["type"] == "function"
    assert schema[0]["function"]["name"] == "add_thing"
    assert "properties" in schema[0]["function"]["parameters"]


def test_invoke_validates_and_calls():
    reg = ToolRegistry()

    @reg.register("add_thing", "Adds a thing.", _Args)
    def add_thing(x: int, y: str = "default") -> dict:
        return {"success": True, "x": x, "y": y}

    result = reg.invoke("add_thing", {"x": 5})
    assert result == {"success": True, "x": 5, "y": "default"}


def test_invoke_unknown_tool_raises():
    reg = ToolRegistry()
    try:
        reg.invoke("nope", {})
        assert False, "expected KeyError"
    except KeyError:
        pass


def test_schemas_filtered_by_enabled_list():
    reg = ToolRegistry()

    @reg.register("tool_a", "A", _Args)
    def tool_a(x: int, y: str = "d") -> dict:
        return {}

    @reg.register("tool_b", "B", _Args)
    def tool_b(x: int, y: str = "d") -> dict:
        return {}

    schema = reg.schemas(enabled=["tool_a"])
    assert len(schema) == 1
    assert schema[0]["function"]["name"] == "tool_a"
