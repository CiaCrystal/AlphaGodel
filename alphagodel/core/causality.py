"""Dynamic causality check: a factor value at date t must not change when future data is appended.

Compute the factor with data ending at ``cut`` and with data ending at ``cut + horizon``; values on or
before ``cut`` must be identical. Catches look-ahead that static checks miss (e.g. a future-reading
operator added later, or a data-pipeline bug).

Owner: P2. Implemented (pandas); wire into the Evaluator via ``DataAccess.load_range``.
"""
from __future__ import annotations

from typing import Callable, Tuple

import numpy as np


def check_causality(
    compute: Callable[[str], "pd.Series"],  # noqa: F821  (end_date -> factor series indexed (datetime, instrument))
    cut_date: str,
    extended_end: str,
    atol: float = 1e-8,
) -> Tuple[bool, float]:
    """Return (ok, max_abs_diff) over the overlapping index up to ``cut_date``."""
    short = compute(cut_date)
    long = compute(extended_end)
    long = long[long.index.get_level_values(0) <= np.datetime64(cut_date)]
    idx = short.index.intersection(long.index)
    if len(idx) == 0:
        return False, float("nan")
    a = short.loc[idx].to_numpy(dtype=float)
    b = long.loc[idx].to_numpy(dtype=float)
    both_nan = np.isnan(a) & np.isnan(b)
    diff = np.where(both_nan, 0.0, np.abs(a - b))
    diff = np.nan_to_num(diff, nan=np.inf)  # NaN on one side only == changed
    m = float(diff.max()) if diff.size else 0.0
    return m <= atol, m
