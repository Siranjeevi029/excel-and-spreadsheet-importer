from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from agent.config import Settings
from agent.llm import GroqLLM
from agent.memory import RunMemory
from agent.nodes import (
    build_execute_node,
    build_plan_node,
    build_reflect_node,
    build_report_node,
    build_verify_node,
)
from agent.registry import ToolRegistry
from agent.state import AgentState
from agent.tracing import Tracer


def _should_reflect(settings: Settings):
    def route(state: AgentState) -> str:
        if state.get("status") != "partial_failure":
            return "report"
        retry_counts = state.get("retry_counts", {})
        if any(count >= settings.max_tool_retries for count in retry_counts.values()):
            return "report"
        # cap total reflect cycles via iterations budget already enforced in execute
        if sum(retry_counts.values()) >= settings.max_tool_retries:
            return "report"
        return "reflect"

    return route


def build_graph(
    llm: GroqLLM,
    registry: ToolRegistry,
    settings: Settings,
    tracer: Tracer,
    memory: RunMemory,
):
    graph = StateGraph(AgentState)

    graph.add_node("planner", build_plan_node(llm, registry, memory))
    graph.add_node("execute", build_execute_node(llm, registry, settings, tracer))
    graph.add_node("verify", build_verify_node(registry, tracer))
    graph.add_node("reflect", build_reflect_node(tracer))
    graph.add_node("report", build_report_node(memory))

    graph.set_entry_point("planner")
    graph.add_edge("planner", "execute")
    graph.add_edge("execute", "verify")
    graph.add_conditional_edges(
        "verify", _should_reflect(settings), {"reflect": "reflect", "report": "report"}
    )
    graph.add_edge("reflect", "execute")
    graph.add_edge("report", END)

    checkpointer = MemorySaver()
    return graph.compile(checkpointer=checkpointer)
