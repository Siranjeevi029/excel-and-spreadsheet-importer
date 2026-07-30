import pytest

from agent.retry import ToolExecutionError, call_with_retry
from agent.tracing import Tracer


def test_call_with_retry_succeeds_first_try(tmp_path):
    tracer = Tracer(tmp_path, run_id="r", write_html=False)
    result = call_with_retry(tracer, "my_tool", lambda: {"success": True}, max_retries=2, backoff_seconds=0)
    assert result == {"success": True}


def test_call_with_retry_exhausts_and_raises(tmp_path):
    tracer = Tracer(tmp_path, run_id="r", write_html=False)
    calls = {"count": 0}

    def always_fails():
        calls["count"] += 1
        raise RuntimeError("nope")

    with pytest.raises(ToolExecutionError):
        call_with_retry(tracer, "my_tool", always_fails, max_retries=2, backoff_seconds=0)

    assert calls["count"] == 3  # initial attempt + 2 retries


def test_call_with_retry_succeeds_after_transient_failure(tmp_path):
    tracer = Tracer(tmp_path, run_id="r", write_html=False)
    calls = {"count": 0}

    def flaky():
        calls["count"] += 1
        if calls["count"] < 2:
            raise RuntimeError("transient")
        return {"success": True}

    result = call_with_retry(tracer, "my_tool", flaky, max_retries=3, backoff_seconds=0)
    assert result == {"success": True}
    assert calls["count"] == 2
