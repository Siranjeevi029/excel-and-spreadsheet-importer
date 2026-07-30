import json

from agent.tracing import Tracer


def test_span_writes_jsonl_with_required_keys(tmp_path):
    tracer = Tracer(tmp_path, run_id="test_run", write_html=False)

    with tracer.span("tool_call", "my_tool", input={"a": 1}) as span:
        span.output = {"ok": True}

    lines = tracer.jsonl_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    for key in ("ts", "run_id", "span_id", "type", "name", "duration_ms", "input", "output", "status"):
        assert key in record
    assert record["status"] == "ok"
    assert record["output"] == {"ok": True}


def test_span_captures_error_status(tmp_path):
    tracer = Tracer(tmp_path, run_id="test_run", write_html=False)

    try:
        with tracer.span("tool_call", "failing_tool"):
            raise ValueError("boom")
    except ValueError:
        pass

    lines = tracer.jsonl_path.read_text(encoding="utf-8").strip().splitlines()
    record = json.loads(lines[-1])
    assert record["status"] == "error"
    assert "ValueError" in record["error"]
    assert "boom" in record["error"]


def test_nested_spans_have_parent_chain(tmp_path):
    tracer = Tracer(tmp_path, run_id="test_run", write_html=False)

    with tracer.span("run", "outer") as outer:
        with tracer.span("node", "inner") as inner:
            pass

    lines = [json.loads(l) for l in tracer.jsonl_path.read_text(encoding="utf-8").strip().splitlines()]
    inner_record = next(r for r in lines if r["name"] == "inner")
    outer_record = next(r for r in lines if r["name"] == "outer")
    assert inner_record["parent_id"] == outer_record["span_id"]


def test_usage_summary_aggregates_across_calls(tmp_path):
    tracer = Tracer(tmp_path, run_id="test_run", write_html=False)

    tracer.add_usage(
        {"prompt_tokens": 100, "completion_tokens": 50, "reasoning_tokens": 20, "total_tokens": 150}
    )
    tracer.add_usage(
        {"prompt_tokens": 200, "completion_tokens": 80, "reasoning_tokens": 30, "total_tokens": 280}
    )
    summary = tracer.write_usage_summary()

    assert summary == {
        "prompt_tokens": 300,
        "completion_tokens": 130,
        "reasoning_tokens": 50,
        "total_tokens": 430,
        "llm_calls": 2,
    }

    lines = [json.loads(l) for l in tracer.jsonl_path.read_text(encoding="utf-8").strip().splitlines()]
    assert lines[-1]["type"] == "usage_summary"
    assert lines[-1]["total_tokens"] == 430


def test_event_writes_zero_duration_span(tmp_path):
    tracer = Tracer(tmp_path, run_id="test_run", write_html=False)
    tracer.event("retry", "some_tool", attempt=1)

    lines = [json.loads(l) for l in tracer.jsonl_path.read_text(encoding="utf-8").strip().splitlines()]
    assert lines[0]["type"] == "retry"
    assert lines[0]["duration_ms"] == 0.0
    assert lines[0]["attempt"] == 1
