from types import SimpleNamespace

from pydantic import BaseModel

from agent.graph import build_graph
from agent.memory import RunMemory
from agent.registry import ToolRegistry
from agent.tracing import Tracer


class _EchoArgs(BaseModel):
    value: str


def _build_test_registry():
    reg = ToolRegistry()

    @reg.register("echo_tool", "Echoes a value.", _EchoArgs)
    def echo_tool(value: str) -> dict:
        return {"success": True, "value": value}

    return reg


class FakeLLM:
    """Scripted LLM: returns a fixed plan JSON, then one tool call, then a
    final no-tool-call response. Lets the graph be tested end-to-end without
    hitting the real Groq API."""

    def __init__(self):
        self.calls = []

    def chat(self, messages, tools=None, span_name="llm_call", response_format=None):
        self.calls.append(span_name)
        if span_name == "planner":
            return {
                "content": '{"steps": [{"step": 1, "tool": "echo_tool", "rationale": "test"}]}',
                "reasoning": None,
                "tool_calls": [],
                "finish_reason": "stop",
            }
        # executor
        already_called = any(m.get("role") == "tool" for m in messages)
        if not already_called:
            return {
                "content": None,
                "reasoning": None,
                "tool_calls": [{"id": "call_1", "name": "echo_tool", "arguments": {"value": "hi"}}],
                "finish_reason": "tool_calls",
            }
        return {
            "content": "Done.",
            "reasoning": None,
            "tool_calls": [],
            "finish_reason": "stop",
        }


def _settings():
    return SimpleNamespace(
        max_tool_retries=1,
        retry_backoff_seconds=0,
        max_agent_iterations=5,
        tools_enabled=[],
    )


def test_graph_runs_plan_execute_verify_report(tmp_path):
    registry = _build_test_registry()
    tracer = Tracer(tmp_path / "traces", run_id="test", write_html=False)
    memory = RunMemory(tmp_path / "memory.json")
    llm = FakeLLM()
    settings = _settings()

    app = build_graph(llm, registry, settings, tracer, memory)

    initial_state = {
        "run_id": "test",
        "user_request": "echo hi",
        "messages": [],
        "plan": [],
        "step_results": [],
        "artifacts": {},
        "retry_counts": {},
        "iterations": 0,
        "status": "running",
    }

    final_state = app.invoke(initial_state, config={"configurable": {"thread_id": "test"}})

    assert final_state["status"] == "ok"
    assert len(final_state["step_results"]) == 1
    assert final_state["step_results"][0]["tool"] == "echo_tool"
    assert final_state["step_results"][0]["ok"] is True
    assert "Run summary" in final_state["final_report"]
    assert "planner" in llm.calls
    assert memory.last()["run_id"] == "test"
