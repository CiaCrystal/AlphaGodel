"""Meta calibration: how often the Meta-Agent's falsifiable predictions come true, per slot."""
from __future__ import annotations

from typing import Dict, List


def calibration(records: List[Dict]) -> Dict[str, object]:
    checkable = [r for r in records if r.get("prediction_hit") is not None]
    by_slot: Dict[str, List[bool]] = {}
    for r in checkable:
        by_slot.setdefault(r.get("slot_changed") or "?", []).append(bool(r["prediction_hit"]))
    return {
        "n_checkable": len(checkable),
        "hit_rate": (sum(1 for r in checkable if r["prediction_hit"]) / len(checkable)) if checkable else float("nan"),
        "by_slot": {k: {"n": len(v), "hit_rate": sum(v) / len(v)} for k, v in by_slot.items()},
    }
