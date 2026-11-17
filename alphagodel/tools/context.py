"""ToolContext: everything a diagnosis tool may read, strictly restricted to INNER segments.

Production: ``ToolContext.from_data(cfg, data, expr, library_exprs)`` validates ``AccessLevel.INNER``,
consumes ``DataAccess.segment_identity`` + ``PreprocessIdentity`` (v4) for cross-instance memoization,
and disables cross-instance cache sharing whenever ``data`` is not a kernel-verified ``DataAccess``
instance. Uses ``DataAccess.forward_return`` for embargo-buffered holding horizons and
``DataAccess.benchmark_return`` for the named index benchmark (``SH000300``).
Tests: construct ``ToolContext`` directly with synthetic series via the ``provider`` callable.

Owner: P4 (repaired with P2 in T03R).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

import pandas as pd

from alphagodel.core.evaluator import daily_ic

INNER_SEGMENTS = ("factor_train", "factor_valid")

# Bounded cross-instance memory cache for verified DataAccess production runs (v4 identity contract).
# Keyed by (CACHE_SCHEMA_VERSION, SegmentIdentity, [PreprocessIdentity,] kind, item_key).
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
        state_token_fn: Optional[Callable[[str], Any]] = None,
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
        self._state_token_fn = state_token_fn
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

    def _state_tok(self, seg: str) -> Any:
        return self._state_token_fn(seg) if self._state_token_fn is not None else seg

    def _get_raw(self, expr: str, seg: str) -> pd.Series:
        self._check_seg(seg)
        k = ("raw", expr, seg, self._state_tok(seg))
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
        k = ("prep", expr, seg, self._state_tok(seg))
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
        k = ("fwd", h_int, seg, self._state_tok(seg))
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
        k = ("bench", seg, self._state_tok(seg))
        if k in self._memo:
            self.stats["memo_hits"] += 1
            return self._memo[k]
        self.stats["bench_calls"] += 1
        self._memo[k] = self._bench(seg)
        return self._memo[k]

    def daily_rank_ic(self, seg: str = "factor_valid", h: int = 1, min_stocks: int = 10) -> pd.Series:
        """Memoised daily Spearman RankIC series for reuse across ReAct steps."""
        self._check_seg(seg)
        k = ("dic", seg, int(h), int(min_stocks), self._state_tok(seg))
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
        import json as _json
        from alphagodel.config import resolve_path
        from alphagodel.core import dsl
        from alphagodel.core.data import CACHE_SCHEMA_VERSION, AccessLevel, DataAccess, PreprocessIdentity
        from alphagodel.core.evaluator import preprocess

        if getattr(data, "level", None) != AccessLevel.INNER:
            raise PermissionError(
                f"ToolContext.from_data requires AccessLevel.INNER, got {getattr(data, 'level', None)!r}"
            )

        # Cross-instance _SHARED_MEMO is strictly restricted to kernel-verified DataAccess instances.
        # Unverified fake/duck-typed data objects never share cross-instance memo entries (fail closed).
        verified_data = isinstance(data, DataAccess)
        can_share = bool(use_shared_cache and verified_data)

        def _state_token(seg: str) -> Any:
            prep_id = PreprocessIdentity.from_config(cfg)
            if verified_data:
                return (data.segment_identity(seg), prep_id)
            return ("unverified", id(data), _json.dumps(cfg.get("data", {}), sort_keys=True, default=str), prep_id, seg)

        def _guard_no_lookahead(expr: str) -> None:
            chk = dsl.check_with_config(expr, cfg)
            if chk.lookahead:
                raise PermissionError(f"look-ahead expression forbidden in ToolContext feature loader: {expr}")

        def raw_provider(expr: str, seg: str) -> pd.Series:
            cls._check_seg(seg)
            _guard_no_lookahead(expr)
            if can_share:
                seg_id = data.segment_identity(seg)
                sk = (CACHE_SCHEMA_VERSION, seg_id, "raw", expr)
                if sk in _SHARED_MEMO:
                    return _SHARED_MEMO[sk]
                s = data.load({"x": expr}, seg)["x"]
                return _shared_put(sk, s)
            return data.load({"x": expr}, seg)["x"]

        def prep_provider(expr: str, seg: str) -> pd.Series:
            cls._check_seg(seg)
            _guard_no_lookahead(expr)
            prep_id = PreprocessIdentity.from_config(cfg)
            if can_share:
                seg_id = data.segment_identity(seg)
                sk = (CACHE_SCHEMA_VERSION, seg_id, prep_id, "prep", expr)
                if sk in _SHARED_MEMO:
                    return _SHARED_MEMO[sk]
                s = preprocess(data.load({"x": expr}, seg)["x"], cfg)
                return _shared_put(sk, s)
            return preprocess(data.load({"x": expr}, seg)["x"], cfg)

        def fwd_provider(h: int, seg: str) -> pd.Series:
            cls._check_seg(seg)
            if can_share:
                seg_id = data.segment_identity(seg)
                sk = (CACHE_SCHEMA_VERSION, seg_id, "fwd", int(h))
                if sk in _SHARED_MEMO:
                    return _SHARED_MEMO[sk]
                s = data.forward_return(int(h), seg)
                return _shared_put(sk, s)
            return data.forward_return(int(h), seg)

        def bench_provider(seg: str) -> pd.Series:
            cls._check_seg(seg)
            bm_cur = str(cfg.get("data", {}).get("benchmark", "SH000300"))
            if can_share:
                seg_id = data.segment_identity(seg)
                sk = (CACHE_SCHEMA_VERSION, seg_id, "bench", bm_cur)
                if sk in _SHARED_MEMO:
                    return _SHARED_MEMO[sk]
                s = data.benchmark_return(seg, benchmark=bm_cur)
                return _shared_put(sk, s)
            return data.benchmark_return(seg, benchmark=bm_cur)

        bm_name = str(cfg.get("data", {}).get("benchmark", "SH000300"))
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
            state_token_fn=_state_token,
        )
