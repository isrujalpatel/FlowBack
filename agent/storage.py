"""Phase 1 local JSONL storage sink for captured activity records."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import List

from agent.monitors.base import ActivitySample


class JsonlActivityStore:
    """Append-only local JSONL store for Phase 1 verification.

    Replaced by SQLite as the primary store in Phase 2.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def append(self, sample: ActivitySample) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = asdict(sample)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def read_all(self) -> List[dict]:
        if not self.path.exists():
            return []
        rows: List[dict] = []
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows

    def delete_history(self) -> bool:
        """Delete the local Phase 1 history file if it exists."""
        if self.path.exists():
            self.path.unlink()
            return True
        return False
