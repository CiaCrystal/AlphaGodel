"""ToolContext: everything a diagnosis tool may read, restricted to INNER segments.

Production: ``ToolContext.from_data(cfg, data, expr, library_exprs)`` loads lazily from DataAccess(INNER).
Tests: construct ``ToolContext`` directly with synthetic series via the ``provider`` callable.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, Optional

import pandas as pd

INNER_SEGMENTS = ("factor_train", "factor_valid")


class ToolContext:
    def __init__(
        self,
        provider: Callable[[str, str], pd.Series],
        factor_expr: str,
        library_exprs: Optional[Dict[str, str]] = None,
        benchmark_provider: Optional[Callable[[str], pd.Series]] = None,
        macro_dir: Optional[Path] = None,
    ):
        """``provider(expr, segment) -> Series(datetime, instrument)``; ``benchmark_provider(segment) -> Series(datetime)``."""
        self._provider = provider
        self.factor_expr = factor_expr
        self.library_exprs = library_exprs or {}
        self._bench = benchmark_provider
        self.macro_dir = macro_dir
        self._memo: Dict[tuple, pd.Series] = {}

    def _get(self, expr: str, seg: str) -> pd.Series:
        if seg not in INNER_SEGMENTS:
            raise PermissionError(f"tools may only read {INNER_SEGMENTS}, got '{seg}'")
        k = (expr, seg)
        if k not in self._memo:
            self._memo[k] = self._provider(expr, seg)
        return self._memo[k]

    def factor(self, seg: str = "factor_valid") -> pd.Series:
        return self._get(self.factor_expr, seg)

    def feature(self, expr: str, seg: str = "factor_valid") -> pd.Series:
        return self._get(expr, seg)

    def fwd_return(self, h: int, seg: str = "factor_valid") -> pd.Series:
        """h-day forward return entering at t+1 close (same convention as the label)."""
        return self._get(f"Ref($close, -{h + 1}) / Ref($close, -1) - 1", seg)

    def label(self, seg: str = "factor_valid") -> pd.Series:
        return self.fwd_return(1, seg)

    def benchmark_return(self, seg: str = "factor_valid") -> pd.Series:
        if self._bench is None:
            raise RuntimeError("benchmark provider not configured")
        return self._bench(seg)

    def library_values(self, seg: str = "factor_valid") -> Dict[str, pd.Series]:
        return {k: self._get(v, seg) for k, v in self.library_exprs.items()}

    @classmethod
    def from_data(cls, cfg: dict, data, factor_expr: str, library_exprs: Optional[Dict[str, str]] = None) -> "ToolContext":
        """Production constructor. ``data`` must be a DataAccess with INNER level.

        NOTE: label-like expressions with negative Ref are allowed HERE because they are built by the
        kernel (not by agents) and only on INNER segments.
        """
        from alphagodel.config import resolve_path
        from alphagodel.core.evaluator import preprocess

        def provider(expr: str, seg: str) -> pd.Series:
            s = data.load({"x": expr}, seg)["x"]
            return preprocess(s, cfg) if expr == factor_expr or expr in (library_exprs or {}).values() else s

        def bench(seg: str) -> pd.Series:
            s = data.load({"r": "$close / Ref($close, 1) - 1"}, seg, market=None)  # TODO(P4): load index SH000300 directly
            return s["r"].groupby(level="datetime").mean()

        return cls(provider, factor_expr, library_exprs, bench, resolve_path("data/macro"))
