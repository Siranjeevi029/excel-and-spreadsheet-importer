from __future__ import annotations

from typing import Any, TypedDict


class PlanStep(TypedDict):
    step: int
    tool: str
    rationale: str


class StepResult(TypedDict):
    tool: str
    arguments: dict
    result: dict
    ok: bool


class AgentState(TypedDict, total=False):
    run_id: str
    user_request: str
    messages: list[dict]
    plan: list[PlanStep]
    step_results: list[StepResult]
    artifacts: dict[str, Any]
    retry_counts: dict[str, int]
    iterations: int
    status: str
    final_report: str
