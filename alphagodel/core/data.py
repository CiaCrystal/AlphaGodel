"""Data access with segment-level permissions (the four-way split is enforced HERE).

Access levels
-------------
INNER : factor_train, factor_valid                 (inner agents, tools, evaluator)
GATE  : + meta_valid                               (significance gate / MetaScorer only)
FINAL : + final_test (+ test_a / test_b)           (scripts/05_final_test.py only, once)

Owner: P2. Implemented and verified on real Qlib cn_data (2000-01-04 .. 2026-09-30).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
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
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    import qlib
    from qlib.constant import REG_CN

    kernels = int(cfg.get("data", {}).get("kernels", 1))
    mlruns = resolve_path(cfg.get("project", {}).get("runs_dir", "runs")) / "_mlruns"
    mlruns.mkdir(parents=True, exist_ok=True)
    exp_manager = {
        "class": "MLflowExpManager",
        "module_path": "qlib.workflow.expm",
        "kwargs": {"uri": str(mlruns), "default_exp_name": "AlphaGodel"},
    }
    qlib.init(
        provider_uri=str(resolve_path(cfg["data"]["provider_uri"])),
        region=REG_CN,
        kernels=kernels,
        exp_manager=exp_manager,
    )
    _QLIB_READY = True


@contextlib.contextmanager
def _causal_qlib_query():
    """Clamp Qlib's right-window extension so raw features past ``end_time`` are never read."""
    from qlib.data.data import Cal, LocalExpressionProvider
    from qlib.utils import time_to_slc_point

    orig = LocalExpressionProvider.expression

    def _clamped_expression(self, instrument, field, start_time=None, end_time=None, freq="day"):
        if not self.time2idx:
            return orig(self, instrument, field, start_time=start_time, end_time=end_time, freq=freq)
        expression = self.get_expression_instance(field)
        st = time_to_slc_point(start_time)
        et = time_to_slc_point(end_time)
        _, _, start_index, end_index = Cal.locate_index(st, et, freq=freq, future=False)
        lft_etd, _ = expression.get_extended_window_size()
        query_start, query_end = max(0, start_index - lft_etd), end_index
        series = expression.load(instrument, query_start, query_end, freq)
        try:
            series = series.astype("float32")
        except (ValueError, TypeError):
            pass
        if not series.empty:
            series = series.loc[start_index:end_index]
        return series

    LocalExpressionProvider.expression = _clamped_expression
    try:
        yield
    finally:
        LocalExpressionProvider.expression = orig


class DataAccess:
    """Permission-checked feature loader with an on-disk parquet cache."""

    def __init__(self, cfg: dict, level: AccessLevel, market: Optional[str] = None):
        self.cfg = cfg
        self.level = level
        self.market = market or cfg["data"]["market"]
        self.cache_dir = resolve_path(cfg["data"]["cache_dir"])
        self._segments: Optional[Dict[str, Tuple[str, str]]] = None
        self._snap_id: Optional[str] = None

    def _snapshot_id(self) -> str:
        if self._snap_id is None:
            if "snapshot_id" in self.cfg.get("data", {}):
                self._snap_id = str(self.cfg["data"]["snapshot_id"])
            else:
                cal_file = resolve_path(self.cfg["data"]["provider_uri"]) / "calendars" / "day.txt"
                if cal_file.exists():
                    self._snap_id = hashlib.sha256(cal_file.read_bytes()).hexdigest()[:16]
                else:
                    self._snap_id = "default"
        return self._snap_id

    # ---------------- segments ----------------
    def segments(self) -> Dict[str, Tuple[str, str]]:
        if self._segments is None:
            raw = dict(self.cfg["data"]["segments"])
            cal = self.calendar(raw["factor_train"][0], raw["final_test"][1])
            segs = apply_embargo(raw, cal, int(self.cfg["data"].get("embargo_days", 0)))
            check_no_overlap(segs)
            ft_start = segs.get("final_test", ("", ""))[0]
            for k, v in self.cfg["data"].get("test_subsegments", {}).items():
                s0 = max(str(v[0]), ft_start) if ft_start else str(v[0])
                segs[k] = (s0, str(v[1]))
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
        provider_uri = str(resolve_path(self.cfg["data"]["provider_uri"]))
        key = hashlib.sha256(
            json.dumps(["v3", sorted(exprs.items()), start, end, mkt, provider_uri, self._snapshot_id()]).encode()
        ).hexdigest()[:24]
        fp = self.cache_dir / f"{key}.parquet"
        if fp.exists():
            return pd.read_parquet(fp)
        init_qlib(self.cfg)
        from qlib.data import D

        inst = D.instruments(mkt)
        names, fields = list(exprs.keys()), list(exprs.values())
        with _causal_qlib_query():
            df = D.features(inst, fields, start_time=start, end_time=end, freq="day")
        df.columns = names
        df = df.swaplevel().sort_index()  # -> (datetime, instrument)
        df.index.names = ["datetime", "instrument"]
        fp.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(fp)
        return df

    def forward_return(self, h: int, segment: str, market: Optional[str] = None) -> pd.Series:
        """Trusted multi-day forward return with embargo buffer.

        Evaluates (close_{t+h+1} / close_{t+1}) - 1 using prices up to the embargo buffer boundary
        (the trading day immediately preceding the next active segment). Samples exceeding the buffer
        evaluate to NaN.
        """
        import pandas as pd

        if h < 1:
            raise ValueError(f"h must be >= 1, got {h}")
        start, end = self.segment(segment)
        mkt = market or self.market

        # Determine bounded embargo buffer end
        buffer_end = end
        if segment in SEGMENT_ORDER:
            idx = SEGMENT_ORDER.index(segment)
            if idx + 1 < len(SEGMENT_ORDER):
                next_seg = SEGMENT_ORDER[idx + 1]
                all_segs = self.segments()
                if next_seg in all_segs:
                    next_start = all_segs[next_seg][0]
                    cal = self.calendar(start, next_start)
                    if next_start in cal:
                        next_idx = cal.index(next_start)
                        if next_idx > 0:
                            buffer_end = cal[next_idx - 1]

        provider_uri = str(resolve_path(self.cfg["data"]["provider_uri"]))
        key = hashlib.sha256(
            json.dumps(["v3_fwd", h, segment, start, end, buffer_end, mkt, provider_uri, self._snapshot_id()]).encode()
        ).hexdigest()[:24]
        fp = self.cache_dir / f"{key}.parquet"
        if fp.exists():
            return pd.read_parquet(fp)["label"]

        init_qlib(self.cfg)
        from qlib.data import D

        inst = D.instruments(mkt)
        with _causal_qlib_query():
            base_df = D.features(inst, ["$close"], start_time=start, end_time=end, freq="day")
        seg_idx = base_df.swaplevel().sort_index().index
        inst_list = sorted(seg_idx.get_level_values("instrument").unique().tolist())

        if buffer_end > end:
            with _causal_qlib_query():
                buf_df = D.features(inst_list, ["$close"], start_time=start, end_time=buffer_end, freq="day")
        else:
            buf_df = base_df

        wide = buf_df["$close"].unstack(level="instrument").sort_index()
        p_entry = wide.shift(-1)
        p_exit = wide.shift(-(h + 1))
        fwd = (p_exit / p_entry - 1.0).astype("float32")
        try:
            s = fwd.stack(future_stack=True).reindex(seg_idx).astype("float32")
        except TypeError:
            s = fwd.stack(dropna=False).reindex(seg_idx).astype("float32")
        s.index.names = ["datetime", "instrument"]
        s.name = "label"
        fp.parent.mkdir(parents=True, exist_ok=True)
        s.to_frame("label").to_parquet(fp)
        return s

    def label(self, segment: str, market: Optional[str] = None) -> pd.Series:
        return self.forward_return(1, segment, market)

    def benchmark_return(self, segment: str, benchmark: Optional[str] = None) -> pd.Series:
        """Trusted daily benchmark returns on segment, enforced under current access level."""
        import pandas as pd

        start, end = self.segment(segment)
        bm = benchmark or self.cfg["data"].get("benchmark", "SH000300")
        provider_uri = str(resolve_path(self.cfg["data"]["provider_uri"]))
        key = hashlib.sha256(
            json.dumps(["v3_bench", bm, start, end, provider_uri, self._snapshot_id()]).encode()
        ).hexdigest()[:24]
        fp = self.cache_dir / f"{key}.parquet"
        if fp.exists():
            return pd.read_parquet(fp)["bench"]

        init_qlib(self.cfg)
        from qlib.data import D

        with _causal_qlib_query():
            df = D.features([bm], ["$close / Ref($close, 1) - 1"], start_time=start, end_time=end, freq="day")
        s = df.iloc[:, 0].droplevel("instrument").sort_index().astype("float32")
        s.index.name = "datetime"
        s.name = "bench"
        fp.parent.mkdir(parents=True, exist_ok=True)
        s.to_frame("bench").to_parquet(fp)
        return s
