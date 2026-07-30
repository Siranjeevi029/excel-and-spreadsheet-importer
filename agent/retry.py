from __future__ import annotations

import time
from typing import Any, Callable

from agent.tracing import Tracer


class ToolExecutionError(RuntimeError):
    pass


def call_with_retry(
    tracer: Tracer,
    tool_name: str,
    func: Callable[[], dict],
    max_retries: int,
    backoff_seconds: float,
) -> dict[str, Any]:
    """Runs func(), retrying on exception up to max_retries times with linear
    backoff. Every attempt (success or failure) is written to the trace."""
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 2):
        try:
            with tracer.span("tool_call", tool_name, attempt=attempt) as span:
                result = func()
                span.output = result
            return result
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            tracer.event(
                "retry",
                tool_name,
                attempt=attempt,
                max_retries=max_retries,
                error=f"{type(exc).__name__}: {exc}",
            )
            if attempt <= max_retries:
                time.sleep(backoff_seconds * attempt)
    raise ToolExecutionError(
        f"Tool '{tool_name}' failed after {max_retries + 1} attempts: {last_error}"
    ) from last_error
