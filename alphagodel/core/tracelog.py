"""Append-only JSONL trace log for every agent interaction (source for case studies, 80-90 tier)."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

_LOCK = threading.Lock()


class TraceLogger:
    def __init__(self, path: str | Path, context: Optional[Dict[str, Any]] = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.context = dict(context or {})

    def child(self, **ctx: Any) -> "TraceLogger":
        """Logger writing to the same file with extra context (e.g. gen=3, round=2, genome='g004')."""
        return TraceLogger(self.path, {**self.context, **ctx})

    def log(self, event: str, **fields: Any) -> str:
        rec = {"ts": time.time(), "event": event, **self.context, **fields}
        rid = f"{int(rec['ts'] * 1e6):x}"
        rec["id"] = rid
        line = json.dumps(rec, ensure_ascii=False, default=str)
        with _LOCK, open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        return rid


class NullTracer(TraceLogger):
    def __init__(self):  # noqa: D401 - no file
        self.context = {}

    def child(self, **ctx: Any) -> "NullTracer":
        return self

    def log(self, event: str, **fields: Any) -> str:
        return "null"
