"""Data access with segment-level permissions (the four-way split is enforced HERE).

Access levels
-------------
INNER : factor_train, factor_valid                 (inner agents, tools, evaluator)
GATE  : + meta_valid                               (significance gate / MetaScorer only)
FINAL : + final_test (+ test_a / test_b)           (scripts/05_final_test.py only, once)

Owner: P2. ``apply_embargo`` and permission logic implemented & tested; Qlib loading needs a W1 check
(adjusted prices, NaN handling, constituent history after 2024).
"""
from __future__ import annotations

import hashlib
import json
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from alphagodel.config import resolve_path

SEGMENT_ORDER = ("factor_train", "factor_valid", "meta_valid", "final_test")


class AccessLevel(str, Enum):
    INNER = "inner"
    GATE = "gate"
    FINAL = "final"


ALLOWED: Dict[AccessLevel, Tuple[str, ...]] = {
    AccessLevel.INNER: ("factor_train", "factor_valid"),
    AccessLevel.GATE: ("factor_train", "factor_valid", "meta_valid"),
    AccessLevel.FINAL: ("factor_train", "factor_valid", "meta_valid", "final_test", "test_a", "test_b"),
}


class SegmentPermissionError(PermissionError):
    pass


def apply_embargo(segments: Dict[str, Sequence[str]], calendar: Sequence[str], n: int) -> Dict[str, Tuple[str, str]]:
    """Shift the start of every segment except the first by ``n`` trading days.

    ``calendar`` is a sorted list of ISO dates (str). Returns {name: (start, end)} as ISO strings.
    """
    cal = [str(d)[:10] for d in calendar]
    out: Dict[str, Tuple[str, str]] = {}
    for i, name in enumerate(SEGMENT_ORDER):
        if name not in segments:
            continue
        start, end = str(segments[name][0]), str(segments[name][1])
        if i > 0 and n > 0:
            idx = next((j for j, d in enumerate(cal) if d >= start), None)
            if idx is not None and idx + n < len(cal):
                start = cal[idx + n]
        out[name] = (start, end)
    return out


def check_no_overlap(segs: Dict[str, Tuple[str, str]]) -> None:
    ordered = [segs[n] for n in SEGMENT_ORDER if n in segs]
    for (s1, e1), (s2, e2) in zip(ordered, ordered[1:]):
        if not e1 < s2:
            raise ValueError(f"segments overlap or touch: {e1} >= {s2}")


_QLIB_READY = False


def init_qlib(cfg: dict) -> None:
    """Initialise Qlib once per process."""
    global _QLIB_READY
    if _QLIB_READY:
        return
    import qlib
    from qlib.constant import REG_CN

    qlib.init(provider_uri=str(resolve_path(cfg["data"]["provider_uri"])), region=REG_CN)
    _QLIB_READY = True


class DataAccess:
    """Permission-checked feature loader with an on-disk parquet cache."""

    def __init__(self, cfg: dict, level: AccessLevel, market: Optional[str] = None):
        self.cfg = cfg
        self.level = level
        self.market = market or cfg["data"]["market"]
        self.cache_dir = resolve_path(cfg["data"]["cache_dir"])
        self._segments: Optional[Dict[str, Tuple[str, str]]] = None

    # ---------------- segments ----------------
    def segments(self) -> Dict[str, Tuple[str, str]]:
        if self._segments is None:
            raw = dict(self.cfg["data"]["segments"])
            cal = self.calendar(raw["factor_train"][0], raw["final_test"][1])
            segs = apply_embargo(raw, cal, int(self.cfg["data"].get("embargo_days", 0)))
            check_no_overlap(segs)
            for k, v in self.cfg["data"].get("test_subsegments", {}).items():
                segs[k] = (v[0], v[1])
            self._segments = segs
        return self._segments

    def segment(self, name: str) -> Tuple[str, str]:
        if name not in ALLOWED[self.level]:
            raise SegmentPermissionError(f"access level '{self.level.value}' may not read segment '{name}'")
        return self.segments()[name]

    def max_visible_date(self) -> str:
        return max(self.segment(s)[1] for s in ALLOWED[self.level] if s in self.segments())

    # ---------------- qlib ----------------
    def calendar(self, start: str, end: str) -> List[str]:
        init_qlib(self.cfg)
        from qlib.data import D

        return [str(d)[:10] for d in D.calendar(start_time=start, end_time=end, freq="day")]

    def load(self, exprs: Dict[str, str], segment: str, market: Optional[str] = None):
        """Load expressions for one segment. Returns DataFrame indexed (datetime, instrument), columns = keys."""
        start, end = self.segment(segment)
        return self.load_range(exprs, start, end, market)

    def load_range(self, exprs: Dict[str, str], start: str, end: str, market: Optional[str] = None):
        """Range load; ``end`` is clipped to the latest date visible at this access level."""
        import pandas as pd

        end = min(end, self.max_visible_date())
        mkt = market or self.market
        key = hashlib.sha256(json.dumps([sorted(exprs.items()), start, end, mkt]).encode()).hexdigest()[:24]
        fp = self.cache_dir / f"{key}.parquet"
        if fp.exists():
            return pd.read_parquet(fp)
        init_qlib(self.cfg)
        from qlib.data import D

        inst = D.instruments(mkt)
        names, fields = list(exprs.keys()), list(exprs.values())
        df = D.features(inst, fields, start_time=start, end_time=end, freq="day")
        df.columns = names
        df = df.swaplevel().sort_index()  # -> (datetime, instrument)
        df.index.names = ["datetime", "instrument"]
        fp.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(fp)
        return df

    def label(self, segment: str):
        return self.load({"label": self.cfg["data"]["label"]}, segment)["label"]
