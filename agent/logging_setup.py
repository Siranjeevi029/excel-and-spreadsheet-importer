from __future__ import annotations

import logging
import sys
from pathlib import Path

import structlog


def configure_logging(log_path: Path, level: str = "INFO") -> structlog.BoundLogger:
    """Structured (JSON) logging: every log line goes to <trace_dir>/<run_id>/run.log
    as a JSON object (timestamp, level, event, and whatever context was bound),
    independent of the rich console output and the span-based trace.jsonl."""
    log_path.parent.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        format="%(message)s",
        stream=open(log_path, "a", encoding="utf-8"),
        level=getattr(logging, level.upper(), logging.INFO),
    )

    # These libraries log plain-text request lines at INFO through the root
    # logger, which would otherwise interleave with our JSON lines and break
    # anyone parsing the file as JSONL.
    for noisy in ("httpx", "httpcore", "urllib3", "groq", "googleapiclient.discovery_cache"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    return structlog.get_logger("agent")
