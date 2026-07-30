from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _short_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class Span:
    span_id: str
    parent_id: str | None
    run_id: str
    type: str
    name: str
    started_at: str
    input: Any = None
    output: Any = None
    usage: dict | None = None
    status: str = "ok"
    error: str | None = None
    duration_ms: float | None = None
    extra: dict = field(default_factory=dict)

    def to_json(self) -> dict:
        return {
            "ts": self.started_at,
            "run_id": self.run_id,
            "span_id": self.span_id,
            "parent_id": self.parent_id,
            "type": self.type,
            "name": self.name,
            "duration_ms": self.duration_ms,
            "input": self.input,
            "output": self.output,
            "usage": self.usage,
            "status": self.status,
            "error": self.error,
            **self.extra,
        }


SpanListener = Callable[[Span, str], None]  # (span, phase) where phase is "start" | "end" | "event"


class Tracer:
    """Append-only JSONL trace of every LLM call, tool call, retry, and node
    transition in a run, plus an optional self-contained HTML timeline viewer."""

    def __init__(self, trace_dir: Path, run_id: str | None = None, write_html: bool = True):
        self.run_id = run_id or f"run_{int(time.time())}_{_short_id()}"
        self.dir = Path(trace_dir) / self.run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.jsonl_path = self.dir / "trace.jsonl"
        self.html_path = self.dir / "trace.html"
        self.write_html = write_html
        self._spans: list[Span] = []
        self._stack: list[str] = []
        self._listeners: list[SpanListener] = []
        self._usage_totals = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "reasoning_tokens": 0,
            "total_tokens": 0,
            "llm_calls": 0,
        }

    @property
    def current_parent(self) -> str | None:
        return self._stack[-1] if self._stack else None

    def add_listener(self, listener: SpanListener) -> None:
        """Registers a callback fired on span start/end/event, for live
        progress output (e.g. the CLI printing "-> tool starting" as it
        happens) without coupling the tracer itself to any UI."""
        self._listeners.append(listener)

    def _notify(self, span: Span, phase: str) -> None:
        for listener in self._listeners:
            listener(span, phase)

    def _write_span(self, span: Span) -> None:
        self._spans.append(span)
        with self.jsonl_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(span.to_json(), default=str) + "\n")
        if self.write_html:
            self._render_html()

    @contextmanager
    def span(self, span_type: str, name: str, input: Any = None, **extra) -> Iterator[Span]:
        span_id = _short_id()
        parent_id = self.current_parent
        s = Span(
            span_id=span_id,
            parent_id=parent_id,
            run_id=self.run_id,
            type=span_type,
            name=name,
            started_at=_now_iso(),
            input=input,
            extra=extra,
        )
        t0 = time.perf_counter()
        self._stack.append(span_id)
        self._notify(s, "start")
        try:
            yield s
        except Exception as exc:  # noqa: BLE001
            s.status = "error"
            s.error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            self._stack.pop()
            s.duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            self._write_span(s)
            self._notify(s, "end")

    def event(self, span_type: str, name: str, **fields) -> None:
        """One-shot span with no duration, for point-in-time events like retries."""
        s = Span(
            span_id=_short_id(),
            parent_id=self.current_parent,
            run_id=self.run_id,
            type=span_type,
            name=name,
            started_at=_now_iso(),
            duration_ms=0.0,
            extra=fields,
        )
        self._write_span(s)
        self._notify(s, "event")

    def add_usage(self, usage: dict) -> None:
        """Accumulates token usage pulled straight from a Groq response's
        `.usage` field. Called once per LLM call — nothing here is estimated
        or re-derived, it's a running sum of what the API actually reported."""
        self._usage_totals["prompt_tokens"] += usage.get("prompt_tokens", 0) or 0
        self._usage_totals["completion_tokens"] += usage.get("completion_tokens", 0) or 0
        self._usage_totals["reasoning_tokens"] += usage.get("reasoning_tokens", 0) or 0
        self._usage_totals["total_tokens"] += usage.get("total_tokens", 0) or 0
        self._usage_totals["llm_calls"] += 1

    @property
    def usage_totals(self) -> dict:
        return dict(self._usage_totals)

    def write_usage_summary(self) -> dict:
        """Appends the run's aggregate token cost as the final line of the
        trace. reasoning_tokens is a subset of completion_tokens (per Groq's
        completion_tokens_details), not additive — total_tokens already
        reflects thinking tokens."""
        summary = self.usage_totals
        self.event("usage_summary", "run_total", **summary)
        return summary

    def _render_html(self) -> None:
        rows = []
        for s in self._spans:
            badge = {"ok": "#2e7d32", "error": "#c62828"}.get(s.status, "#616161")
            indent = 16 * (len(_ancestors(self._spans, s.span_id)))
            payload = json.dumps(s.to_json(), indent=2, default=str)
            rows.append(
                f'<div class="row" style="margin-left:{indent}px">'
                f'<details><summary>'
                f'<span class="badge" style="background:{badge}">{s.type}</span> '
                f'<b>{_esc(s.name)}</b> '
                f'<span class="dur">{s.duration_ms or 0} ms</span></summary>'
                f'<pre>{_esc(payload)}</pre></details></div>'
            )
        html = f"""<!doctype html><meta charset="utf-8">
<title>Trace {self.run_id}</title>
<style>
body{{font-family:ui-monospace,Consolas,monospace;background:#0b0e14;color:#e6e6e6;padding:16px}}
.badge{{color:#fff;border-radius:4px;padding:1px 6px;font-size:11px;margin-right:6px}}
.dur{{color:#888;font-size:11px}}
.row{{margin:2px 0}}
details>summary{{cursor:pointer;padding:4px;border-radius:4px}}
details>summary:hover{{background:#161b22}}
pre{{background:#161b22;padding:8px;border-radius:6px;overflow-x:auto;font-size:12px}}
h1{{font-size:16px}}
</style>
<h1>Trace: {self.run_id} ({len(self._spans)} spans)</h1>
{''.join(rows)}
"""
        self.html_path.write_text(html, encoding="utf-8")


def _ancestors(spans: list[Span], span_id: str) -> list[str]:
    by_id = {s.span_id: s for s in spans}
    chain = []
    cur = by_id.get(span_id)
    while cur and cur.parent_id:
        chain.append(cur.parent_id)
        cur = by_id.get(cur.parent_id)
    return chain


def _esc(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
