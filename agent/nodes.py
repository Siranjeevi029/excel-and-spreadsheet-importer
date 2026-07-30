from __future__ import annotations

import json

from agent.config import Settings
from agent.llm import GroqLLM
from agent.memory import RunMemory
from agent.registry import ToolRegistry
from agent.retry import ToolExecutionError, call_with_retry
from agent.state import AgentState
from agent.tracing import Tracer

SYSTEM_PROMPT = """You are an autonomous workflow agent. You have tools to generate \
employee CSV data, import it into a real Microsoft Excel workbook, and push it into a \
new Google Sheet. You decide which tools to call and in what order based on the user's \
request — do not assume every request needs every tool. For example, if the user only \
asks for Excel, do not call the Google Sheets tool.

Rules:
- Always generate the CSV first if no suitable CSV artifact already exists.
- Reuse a CSV path from earlier tool results instead of regenerating it.
- After importing into Excel and/or Google Sheets, you do not need to call the verify_* \
tools yourself — a separate verification step handles that automatically.
- When you have completed everything the user asked for, respond with a short plain-text \
summary and make no further tool calls.
"""

PLAN_PROMPT = """Before executing anything, produce a short ordered plan as JSON:
{{"steps": [{{"step": 1, "tool": "<tool_name>", "rationale": "<why>"}}, ...]}}
Only include tools that are actually needed for this request. Available tools: {tool_names}.
Recent run history (for context, may be empty):
{history}

User request: {request}

Respond with ONLY the JSON object, no other text.
"""


def build_plan_node(llm: GroqLLM, registry: ToolRegistry, memory: RunMemory):
    def plan(state: AgentState) -> AgentState:
        tool_names = ", ".join(t.name for t in registry.all())
        prompt = PLAN_PROMPT.format(
            tool_names=tool_names,
            history=memory.recent_context(),
            request=state["user_request"],
        )
        result = llm.chat(
            messages=[{"role": "user", "content": prompt}],
            span_name="planner",
        )
        plan_steps = _parse_plan(result.get("content") or "")
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": state["user_request"]},
        ]
        return {**state, "plan": plan_steps, "messages": messages, "iterations": 0}

    return plan


def _parse_plan(text: str) -> list[dict]:
    try:
        start = text.index("{")
        end = text.rindex("}") + 1
        data = json.loads(text[start:end])
        return data.get("steps", [])
    except (ValueError, json.JSONDecodeError):
        return []


def build_execute_node(
    llm: GroqLLM, registry: ToolRegistry, settings: Settings, tracer: Tracer
):
    def execute(state: AgentState) -> AgentState:
        messages = list(state["messages"])
        step_results = list(state.get("step_results", []))
        artifacts = dict(state.get("artifacts", {}))
        iterations = state.get("iterations", 0)

        with tracer.span("node", "execute"):
            tools_schema = registry.schemas(settings.tools_enabled or None)

            while iterations < settings.max_agent_iterations:
                iterations += 1
                result = llm.chat(messages=messages, tools=tools_schema, span_name="executor")

                if result["content"]:
                    messages.append({"role": "assistant", "content": result["content"]})

                if not result["tool_calls"]:
                    break

                messages.append(
                    {
                        "role": "assistant",
                        "content": result["content"] or "",
                        "tool_calls": [
                            {
                                "id": tc["id"],
                                "type": "function",
                                "function": {
                                    "name": tc["name"],
                                    "arguments": json.dumps(tc["arguments"]),
                                },
                            }
                            for tc in result["tool_calls"]
                        ],
                    }
                )

                for tc in result["tool_calls"]:
                    ok = True
                    try:
                        tool_result = call_with_retry(
                            tracer,
                            tc["name"],
                            lambda tc=tc: registry.invoke(tc["name"], tc["arguments"]),
                            settings.max_tool_retries,
                            settings.retry_backoff_seconds,
                        )
                    except ToolExecutionError as exc:
                        ok = False
                        tool_result = {"success": False, "error": str(exc)}

                    step_results.append(
                        {
                            "tool": tc["name"],
                            "arguments": tc["arguments"],
                            "result": tool_result,
                            "ok": ok,
                        }
                    )
                    _update_artifacts(artifacts, tc["name"], tool_result)

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps(tool_result, default=str),
                        }
                    )

        return {
            **state,
            "messages": messages,
            "step_results": step_results,
            "artifacts": artifacts,
            "iterations": iterations,
        }

    return execute


def _update_artifacts(artifacts: dict, tool_name: str, result: dict) -> None:
    if not result.get("success"):
        return
    if tool_name in ("generate_employee_csv", "convert_spreadsheet") and "path" in result:
        artifacts["csv_path"] = result["path"]
    if tool_name == "excel_import_csv" and "path" in result:
        artifacts["xlsx_path"] = result["path"]
        artifacts["excel_backend"] = result.get("backend")
    if tool_name == "gsheets_create_and_import":
        artifacts["spreadsheet_id"] = result.get("spreadsheet_id")
        artifacts["sheet_url"] = result.get("url")


def build_verify_node(registry: ToolRegistry, tracer: Tracer):
    def verify(state: AgentState) -> AgentState:
        artifacts = dict(state.get("artifacts", {}))
        verification: dict = {}

        with tracer.span("node", "verify"):
            if artifacts.get("xlsx_path"):
                with tracer.span("verification", "verify_excel_workbook") as span:
                    res = registry.invoke(
                        "verify_excel_workbook",
                        {
                            "xlsx_path": artifacts["xlsx_path"],
                            "expected_csv_path": artifacts.get("csv_path"),
                        },
                    )
                    span.output = res
                verification["excel"] = res

            if artifacts.get("spreadsheet_id"):
                with tracer.span("verification", "verify_google_sheet") as span:
                    res = registry.invoke(
                        "verify_google_sheet",
                        {
                            "spreadsheet_id": artifacts["spreadsheet_id"],
                            "expected_csv_path": artifacts.get("csv_path"),
                        },
                    )
                    span.output = res
                verification["sheets"] = res

        artifacts["verification"] = verification
        any_tool_failed = any(not r["ok"] for r in state.get("step_results", []))
        any_verify_failed = any(not v.get("success") for v in verification.values())
        status = "ok" if not (any_tool_failed or any_verify_failed) else "partial_failure"

        return {**state, "artifacts": artifacts, "status": status}

    return verify


REFLECT_PROMPT = """Some steps failed. Here is what went wrong:
{errors}

Adjust your approach (e.g. skip an unavailable service, retry with corrected arguments, \
or explain the limitation) and continue. Do not repeat the exact same failing call \
without changing something.
"""


def build_reflect_node(tracer: Tracer):
    def reflect(state: AgentState) -> AgentState:
        messages = list(state["messages"])
        retry_counts = dict(state.get("retry_counts", {}))

        failed = [r for r in state.get("step_results", []) if not r["ok"]]
        errors = "\n".join(
            f"- {r['tool']}({r['arguments']}): {r['result'].get('error', 'unknown error')}"
            for r in failed
        )
        for r in failed:
            retry_counts[r["tool"]] = retry_counts.get(r["tool"], 0) + 1

        with tracer.span("node", "reflect", input={"errors": errors}):
            messages.append({"role": "user", "content": REFLECT_PROMPT.format(errors=errors)})

        return {**state, "messages": messages, "retry_counts": retry_counts}

    return reflect


def build_report_node(memory: RunMemory):
    def report(state: AgentState) -> AgentState:
        lines = ["Run summary:"]
        for r in state.get("step_results", []):
            mark = "OK" if r["ok"] else "FAIL"
            lines.append(f"  [{mark}] {r['tool']}")
        verification = state.get("artifacts", {}).get("verification", {})
        for k, v in verification.items():
            mark = "OK" if v.get("success") else "FAIL"
            lines.append(f"  [verify:{mark}] {k} -> {v}")
        final_report = "\n".join(lines)

        memory.append(
            run_id=state["run_id"],
            user_request=state["user_request"],
            artifacts=state.get("artifacts", {}),
            status=state.get("status", "unknown"),
        )

        return {**state, "final_report": final_report}

    return report
