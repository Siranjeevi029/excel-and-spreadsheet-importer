from __future__ import annotations

import sys

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from agent.config import load_settings
from agent.graph import build_graph
from agent.llm import GroqLLM
from agent.logging_setup import configure_logging
from agent.memory import RunMemory
from agent.registry import registry
from agent.sequence import next_sequence_number
from agent.tracing import Span, Tracer

# Importing these registers every tool with the global registry.
from agent.tools import csv_tools, excel_tools, sheets_tools, verify_tools  # noqa: F401

console = Console()

# Span types worth narrating live; llm_call/verification stay in the trace
# and final tables but don't get their own progress line (too chatty).
_PROGRESS_SPAN_TYPES = {"node", "tool_call"}


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        console.print("[red]Usage:[/red] python -m agent \"<natural language instruction>\"")
        return 0 if argv and argv[0] in ("-h", "--help") else 1
    request = " ".join(argv)

    settings = load_settings()
    run_number = next_sequence_number(settings.trace_dir, r"run_(\d+)$")
    run_id = f"run_{run_number:04d}"
    tracer = Tracer(settings.trace_dir, run_id=run_id, write_html=settings.trace_html)
    logger = configure_logging(tracer.dir / "run.log", settings.log_level)
    logger = logger.bind(run_id=run_id)

    tracer.add_listener(_make_progress_listener())
    tracer.add_listener(_make_structlog_listener(logger))

    memory = RunMemory(settings.memory_path)
    llm = GroqLLM(settings, tracer)
    app = build_graph(llm, registry, settings, tracer, memory)

    console.print(Panel.fit(f"[bold]{request}[/bold]", title="Agent request", border_style="cyan"))
    logger.info("run_started", request=request)

    initial_state = {
        "run_id": run_id,
        "user_request": request,
        "messages": [],
        "plan": [],
        "step_results": [],
        "artifacts": {},
        "retry_counts": {},
        "iterations": 0,
        "status": "running",
    }

    with tracer.span("run", run_id, input={"request": request}):
        final_state = app.invoke(
            initial_state, config={"configurable": {"thread_id": run_id}}
        )

    usage_totals = tracer.write_usage_summary()
    logger.info("run_finished", status=final_state.get("status"), **usage_totals)

    _print_plan(final_state.get("plan", []))
    _print_steps(final_state.get("step_results", []))
    _print_verification(final_state.get("artifacts", {}).get("verification", {}))
    _print_token_usage(usage_totals)
    console.print(f"\n[dim]Trace:[/dim] {tracer.jsonl_path}")
    if settings.trace_html:
        console.print(f"[dim]Trace viewer:[/dim] {tracer.html_path}")

    return 0 if final_state.get("status") == "ok" else 2


def _make_progress_listener():
    """Live one-line-per-event progress, printed as the graph actually runs —
    not just a spinner followed by a wall of tables at the end."""

    def listener(span: Span, phase: str) -> None:
        if span.type == "retry":
            console.print(
                f"  [yellow]retry[/yellow] {span.name} "
                f"(attempt {span.extra.get('attempt')}/{span.extra.get('max_retries')}) "
                f"- {span.extra.get('error')}"
            )
            return

        if span.type not in _PROGRESS_SPAN_TYPES:
            return

        if phase == "start":
            console.print(f"[cyan]->[/cyan] {span.name} starting...")
        elif phase == "end":
            if span.status == "ok":
                console.print(f"[green]OK[/green] {span.name} ({span.duration_ms:.0f} ms)")
            else:
                console.print(f"[red]FAIL[/red] {span.name} - {span.error}")

    return listener


def _make_structlog_listener(logger):
    """Mirrors every span into structured (JSON) logs on top of trace.jsonl —
    independent output stream, useful for log aggregation / grepping by field
    rather than reading the trace file directly."""

    def listener(span: Span, phase: str) -> None:
        if phase == "start":
            return  # avoid duplicate/half-formed entries; log the completed span
        logger.info(
            "span",
            phase=phase,
            span_type=span.type,
            name=span.name,
            status=span.status,
            duration_ms=span.duration_ms,
            error=span.error,
            **{k: v for k, v in span.extra.items() if k != "run_id"},
        )

    return listener


def _print_plan(plan: list[dict]) -> None:
    if not plan:
        return
    console.print("\n[bold]Plan[/bold]")
    for step in plan:
        console.print(f"  {step.get('step')}. [cyan]{step.get('tool')}[/cyan] — {step.get('rationale')}")


def _print_steps(step_results: list[dict]) -> None:
    table = Table(title="Execution")
    table.add_column("Tool")
    table.add_column("Status")
    table.add_column("Result")
    for r in step_results:
        status = "[green]OK[/green]" if r["ok"] else "[red]FAIL[/red]"
        summary = r["result"].get("path") or r["result"].get("url") or r["result"].get("error", "")
        table.add_row(r["tool"], status, str(summary))
    console.print(table)


def _print_verification(verification: dict) -> None:
    if not verification:
        return
    table = Table(title="Verification")
    table.add_column("Target")
    table.add_column("Status")
    table.add_column("Details")
    for name, v in verification.items():
        status = "[green]OK[/green]" if v.get("success") else "[red]FAIL[/red]"
        details = f"rows={v.get('rows')} cols={v.get('columns')} matches_source={v.get('matches_source')}"
        table.add_row(name, status, details)
    console.print(table)


def _print_token_usage(usage: dict) -> None:
    table = Table(title="Token usage (from API response.usage, all LLM calls)")
    table.add_column("Metric")
    table.add_column("Tokens", justify="right")
    table.add_row("LLM calls", str(usage["llm_calls"]))
    table.add_row("Prompt tokens", str(usage["prompt_tokens"]))
    table.add_row("Completion tokens", str(usage["completion_tokens"]))
    table.add_row("  of which reasoning tokens", str(usage["reasoning_tokens"]))
    table.add_row("Total tokens", f"[bold]{usage['total_tokens']}[/bold]")
    console.print(table)


if __name__ == "__main__":
    raise SystemExit(main())
