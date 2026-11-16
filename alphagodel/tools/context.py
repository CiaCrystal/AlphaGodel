"""ToolContext: everything a diagnosis tool may read, strictly restricted to INNER segments.

Production: ``ToolContext.from_data(cfg, data, expr, library_exprs)`` validates ``AccessLevel.INNER``,
uses ``DataAccess.forward_return`` for embargo-buffered holding horizons, and ``DataAccess.benchmark_return``
for the named index benchmark (``SH000300``).
Tests: construct ``ToolContext`` directly with synthetic series via the ``provider`` callable.

Owner: P4. Status: Implemented and verified on real Qlib INNER segments (Factor-Train / Factor-Valid).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

import pandas as pd

from alphagodel.core.evaluator import daily_ic

INNER_SEGMENTS = ("factor_train", "factor_valid")

# Bounded cross-instance memory cache for static / library / label / benchmark series in production runs.
# Keyed by (data_fingerprint, kind, item_key, seg) so config or snapshot changes never hit stale values.
_SHARED_MEMO: Dict[Tuple[Any, ...], pd.Series] = {}
_SHARED_MAX_ITEMS = 128


def clear_shared_cache() -> None:
    """Clear the process-level shared ToolContext cache (used for cold benchmarks and tests)."""
    _SHARED_MEMO.clear()


def _shared_put(key: Tuple[Any, ...], val: pd.Series) -> pd.Series:
    if key not in _SHARED_MEMO:
        if len(_SHARED_MEMO) >= _SHARED_MAX_ITEMS:
            _SHARED_MEMO.pop(next(iter(_SHARED_MEMO)))
        _SHARED_MEMO[key] = val
    return _SHARED_MEMO[key]


class ToolContext:
    def __init__(
        self,
        provider: Callable[[str, str], pd.Series],
        factor_expr: str,
        library_exprs: Optional[Dict[str, str]] = None,
        benchmark_provider: Optional[Callable[[str], pd.Series]] = None,
        macro_dir: Optional[Path] = None,
        fwd_provider: Optional[Callable[[int, str], pd.Series]] = None,
        prep_provider: Optional[Callable[[str, str], pd.Series]] = None,
        benchmark_name: str = "benchmark",
    ):
        """``provider(expr, segment) -> Series(datetime, instrument)``; ``benchmark_provider(segment) -> Series(datetime)``."""
        self._provider = provider
        self._prep_provider = prep_provider
        self.factor_expr = factor_expr
        self.library_exprs = dict(library_exprs or {})
        self._bench = benchmark_provider
        self.macro_dir = macro_dir
        self._fwd = fwd_provider
        self.benchmark_name = benchmark_name
        self._memo: Dict[Tuple[Any, ...], Any] = {}
        self.stats: Dict[str, int] = {
            "provider_calls": 0,
            "fwd_calls": 0,
            "bench_calls": 0,
            "memo_hits": 0,
        }

    @staticmethod
    def _check_seg(seg: str) -> None:
        if seg not in INNER_SEGMENTS:
            raise PermissionError(f"tools may only read {INNER_SEGMENTS}, got '{seg}'")

    def _get_raw(self, expr: str, seg: str) -> pd.Series:
        self._check_seg(seg)
        k = ("raw", expr, seg)
        if k in self._memo:
            self.stats["memo_hits"] += 1
            return self._memo[k]
        self.stats["provider_calls"] += 1
        self._memo[k] = self._provider(expr, seg)
        return self._memo[k]

    def _get_prep(self, expr: str, seg: str) -> pd.Series:
        self._check_seg(seg)
        if self._prep_provider is None:
            return self._get_raw(expr, seg)
        k = ("prep", expr, seg)
        if k in self._memo:
            self.stats["memo_hits"] += 1
            return self._memo[k]
        self.stats["provider_calls"] += 1
        self._memo[k] = self._prep_provider(expr, seg)
        return self._memo[k]

    def factor(self, seg: str = "factor_valid") -> pd.Series:
        return self._get_prep(self.factor_expr, seg)

    def feature(self, expr: str, seg: str = "factor_valid") -> pd.Series:
        return self._get_raw(expr, seg)

    def fwd_return(self, h: int, seg: str = "factor_valid") -> pd.Series:
        """h-day forward return entering at t+1 close and exiting at t+h+1 close."""
        self._check_seg(seg)
        h_int = int(h)
        if h_int < 1:
            raise ValueError(f"holding horizon h must be >= 1, got {h}")
        k = ("fwd", h_int, seg)
        if k in self._memo:
            self.stats["memo_hits"] += 1
            return self._memo[k]
        if self._fwd is not None:
            self.stats["fwd_calls"] += 1
            self._memo[k] = self._fwd(h_int, seg)
        else:
            # Synthetic stand-in fallback (unit tests with fake provider only)
            self._memo[k] = self._get_raw(f"Ref($close, -{h_int + 1}) / Ref($close, -1) - 1", seg)
        return self._memo[k]

    def label(self, seg: str = "factor_valid") -> pd.Series:
        return self.fwd_return(1, seg)

    def benchmark_return(self, seg: str = "factor_valid") -> pd.Series:
        self._check_seg(seg)
        if self._bench is None:
            raise RuntimeError("benchmark provider not configured")
        k = ("bench", seg)
        if k in self._memo:
            self.stats["memo_hits"] += 1
            return self._memo[k]
        self.stats["bench_calls"] += 1
        self._memo[k] = self._bench(seg)
        return self._memo[k]

    def daily_rank_ic(self, seg: str = "factor_valid", h: int = 1, min_stocks: int = 10) -> pd.Series:
        """Memoised daily Spearman RankIC series for reuse across ReAct steps."""
        self._check_seg(seg)
        k = ("dic", seg, int(h), int(min_stocks))
        if k in self._memo:
            self.stats["memo_hits"] += 1
            return self._memo[k]
        ic = daily_ic(self.factor(seg), self.fwd_return(int(h), seg), "spearman", int(min_stocks))
        self._memo[k] = ic
        return ic

    def library_values(self, seg: str = "factor_valid") -> Dict[str, pd.Series]:
        self._check_seg(seg)
        return {k: self._get_prep(v, seg) for k, v in self.library_exprs.items()}

    @classmethod
    def from_data(
        cls,
        cfg: dict,
        data: Any,
        factor_expr: str,
        library_exprs: Optional[Dict[str, str]] = None,
        macro_dir: Optional[Path] = None,
        use_shared_cache: bool = True,
    ) -> "ToolContext":
        """Production constructor. Strictly enforces ``data.level == AccessLevel.INNER``."""
        from alphagodel.config import resolve_path
        from alphagodel.core import dsl
        from alphagodel.core.data import AccessLevel
        from alphagodel.core.evaluator import preprocess

        if getattr(data, "level", None) != AccessLevel.INNER:
            raise PermissionError(
                f"ToolContext.from_data requires AccessLevel.INNER, got {getattr(data, 'level', None)!r}"
            )

        ev_cfg = cfg.get("evaluator", {})
        bm_name = str(cfg.get("data", {}).get("benchmark", "SH000300"))
        snap_id = data._snapshot_id() if hasattr(data, "_snapshot_id") else "default"
        data_fp = (
            str(getattr(data, "cache_dir", "")),
            str(getattr(data, "market", "")),
            str(snap_id),
            bm_name,
            str(ev_cfg.get("winsorize", "mad")),
            float(ev_cfg.get("mad_k", 5.0)),
            bool(ev_cfg.get("zscore", True)),
        )

        def _guard_no_lookahead(expr: str) -> None:
            chk = dsl.check_with_config(expr, cfg)
            if chk.lookahead:
                raise PermissionError(f"look-ahead expression forbidden in ToolContext feature loader: {expr}")

        def raw_provider(expr: str, seg: str) -> pd.Series:
            cls._check_seg(seg)
            _guard_no_lookahead(expr)
            sk = (data_fp, "raw", expr, seg)
            if use_shared_cache and sk in _SHARED_MEMO:
                return _SHARED_MEMO[sk]
            s = data.load({"x": expr}, seg)["x"]
            return _shared_put(sk, s) if use_shared_cache else s

        def prep_provider(expr: str, seg: str) -> pd.Series:
            cls._check_seg(seg)
            _guard_no_lookahead(expr)
            sk = (data_fp, "prep", expr, seg)
            if use_shared_cache and sk in _SHARED_MEMO:
                return _SHARED_MEMO[sk]
            s = preprocess(data.load({"x": expr}, seg)["x"], cfg)
            return _shared_put(sk, s) if use_shared_cache else s

        def fwd_provider(h: int, seg: str) -> pd.Series:
            cls._check_seg(seg)
            sk = (data_fp, "fwd", int(h), seg)
            if use_shared_cache and sk in _SHARED_MEMO:
                return _SHARED_MEMO[sk]
            s = data.forward_return(int(h), seg)
            return _shared_put(sk, s) if use_shared_cache else s

        def bench_provider(seg: str) -> pd.Series:
            cls._check_seg(seg)
            sk = (data_fp, "bench", bm_name, seg)
            if use_shared_cache and sk in _SHARED_MEMO:
                return _SHARED_MEMO[sk]
            s = data.benchmark_return(seg, benchmark=bm_name)
            return _shared_put(sk, s) if use_shared_cache else s

        resolved_macro = macro_dir if macro_dir is not None else resolve_path(
            cfg.get("data", {}).get("macro_dir", "data/macro")
        )
        return cls(
            provider=raw_provider,
            factor_expr=factor_expr,
            library_exprs=library_exprs,
            benchmark_provider=bench_provider,
            macro_dir=resolved_macro,
            fwd_provider=fwd_provider,
            prep_provider=prep_provider,
            benchmark_name=bm_name,
        )
