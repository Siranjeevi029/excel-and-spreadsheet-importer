from __future__ import annotations

import re
from pathlib import Path


def next_sequence_number(directory: Path, pattern: str) -> int:
    """Scans `directory` for entries matching `pattern` (a regex with one
    capturing group around the integer) and returns one past the highest
    number found, so runs/files sort in creation order (1, 2, 3, ...) instead
    of by opaque hex id or timestamp."""
    directory = Path(directory)
    if not directory.exists():
        return 1
    rx = re.compile(pattern)
    highest = 0
    for entry in directory.iterdir():
        m = rx.match(entry.name)
        if m:
            highest = max(highest, int(m.group(1)))
    return highest + 1
