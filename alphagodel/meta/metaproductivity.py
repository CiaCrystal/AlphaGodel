"""Metaproductivity review for recursive (meta/ slot) edits — HGM-inspired.

A meta-slot edit cannot be judged by its own delta RankIC because it changes *future* improvement
ability. After ``window`` generations we compare
    MP = acceptance_rate * mean(max(delta_rank_ic_meta, 0))
over the window after the edit vs the window before it. If not better -> roll back to the parent.
"""
from __future__ import annotations

from typing import Dict, List, Optional


def metaproductivity(records: List[Dict]) -> float:
    if not records:
        return 0.0
    acc = sum(1 for r in records if r.get("accepted")) / len(records)
    gains = [max(0.0, r.get("delta_rank_ic_meta") or 0.0) for r in records
             if (r.get("delta_rank_ic_meta") == r.get("delta_rank_ic_meta"))]
    return acc * (sum(gains) / len(gains) if gains else 0.0)


def review(history: List[Dict], meta_edit_version: str, window: int = 3) -> Optional[Dict]:
    """Return {"keep": bool, "mp_before", "mp_after"} once ``window`` generations followed the edit, else None."""
    versions = [r["version"] for r in history]
    if meta_edit_version not in versions:
        return None
    i = versions.index(meta_edit_version)
    after = [r for r in history[i + 1:] if not str(r.get("slot_changed", "")).startswith("meta/")][:window]
    if len(after) < window:
        return None
    before = [r for r in history[:i] if not str(r.get("slot_changed", "")).startswith("meta/")][-window:]
    mb, ma = metaproductivity(before), metaproductivity(after)
    return {"keep": ma > mb, "mp_before": mb, "mp_after": ma}
