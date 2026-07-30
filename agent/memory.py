from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class RunMemory:
    """Cross-run memory: appends a summary of each run to a JSON file so
    follow-up prompts ("redo the last run with 50 rows") can reference prior
    artifacts. Kept separate from LangGraph's in-run MemorySaver checkpointer,
    which handles within-run state."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("[]", encoding="utf-8")

    def load(self) -> list[dict]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, FileNotFoundError):
            return []

    def last(self) -> dict | None:
        history = self.load()
        return history[-1] if history else None

    def append(self, run_id: str, user_request: str, artifacts: dict[str, Any], status: str) -> None:
        history = self.load()
        history.append(
            {
                "run_id": run_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "user_request": user_request,
                "artifacts": artifacts,
                "status": status,
            }
        )
        self.path.write_text(json.dumps(history, indent=2, default=str), encoding="utf-8")

    def recent_context(self, n: int = 3) -> str:
        history = self.load()[-n:]
        if not history:
            return "No prior runs."
        lines = []
        for h in history:
            lines.append(
                f"- [{h['timestamp']}] \"{h['user_request']}\" -> status={h['status']}, "
                f"artifacts={json.dumps(h['artifacts'], default=str)}"
            )
        return "\n".join(lines)
