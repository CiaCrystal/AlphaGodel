"""Significance gate for self-modification (innovation #1).

Candidate genome g' replaces champion g* only if the paired daily RankIC difference on Meta-Valid,
    d_t = RankIC_t(L_k ∪ F') - RankIC_t(L_k ∪ F*),
has a Newey-West t-statistic above a threshold that grows with the number of meta trials k:
    tau_k = max(tau_min, sqrt(2 ln k)).
sqrt(2 ln k) is the asymptotic expected maximum of k iid N(0,1) — the same idea as the Deflated
Sharpe Ratio: the more versions you try, the more likely one looks better by chance.

Owner: P1 (+P2 for statistics). Fully implemented; see tests/test_gate.py.
"""
from __future__ import annotations

import math
from typing import Optional, Sequence

import numpy as np

from alphagodel.schemas import GateResult


def newey_west_tstat(d: Sequence[float], lag: int = 5) -> float:
    """t-statistic of mean(d) with Bartlett-kernel Newey-West HAC variance."""
    x = np.asarray(d, dtype=float)
    x = x[~np.isnan(x)]
    n = len(x)
    if n < 3:
        return float("nan")
    mu = x.mean()
    e = x - mu
    lrv = float(e @ e) / n
    for l in range(1, min(lag, n - 1) + 1):
        w = 1.0 - l / (lag + 1.0)
        lrv += 2.0 * w * float(e[l:] @ e[:-l]) / n
    if lrv <= 1e-18 * max(1.0, mu * mu):  # degenerate: (numerically) constant difference series
        return float("inf") if mu > 1e-12 else float("-inf") if mu < -1e-12 else 0.0
    return mu / math.sqrt(lrv / n)


def tau_k(k: int, tau_min: float = 1.65) -> float:
    """Trial-aware acceptance threshold for the k-th meta trial (k >= 1)."""
    k = max(1, int(k))
    return max(tau_min, math.sqrt(2.0 * math.log(k))) if k > 1 else tau_min


def _align(a, b):
    """Align two daily series (pandas Series with DatetimeIndex or plain sequences of equal length)."""
    if hasattr(a, "index") and hasattr(b, "index"):
        idx = a.index.intersection(b.index)
        return np.asarray(a.loc[idx], dtype=float), np.asarray(b.loc[idx], dtype=float)
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if a.shape != b.shape:
        raise ValueError("unaligned inputs: pass pandas Series or equal-length arrays")
    return a, b


def paired_gate(
    ric_cand,
    ric_champ,
    k: int,
    tau_min: float = 1.65,
    nw_lag: int = 5,
    enabled: bool = True,
    turnover_cand: Optional[float] = None,
    turnover_champ: Optional[float] = None,
    max_turnover_ratio: float = 1.2,
    audit_clean: bool = True,
) -> GateResult:
    """Decide whether the candidate replaces the champion.

    ``enabled=False`` reproduces the greedy ablation (accept iff mean diff > 0).
    """
    a, b = _align(ric_cand, ric_champ)
    d = a - b
    d = d[~np.isnan(d)]
    t = newey_west_tstat(d, nw_lag)
    thr = tau_k(k, tau_min)
    mean_diff = float(d.mean()) if len(d) else float("nan")
    turnover_ok = True
    if turnover_cand is not None and turnover_champ is not None and turnover_champ > 0:
        turnover_ok = turnover_cand <= max_turnover_ratio * turnover_champ
    if enabled:
        stat_ok = bool(t == t and t > thr)
        reason = f"t={t:.3f} {'>' if stat_ok else '<='} tau_k={thr:.3f}"
    else:
        stat_ok = bool(mean_diff == mean_diff and mean_diff > 0)
        reason = f"greedy: mean_diff={mean_diff:.5f}"
    accepted = stat_ok and turnover_ok and audit_clean
    if not turnover_ok:
        reason += "; turnover too high"
    if not audit_clean:
        reason += "; audit violation"
    return GateResult(
        accepted=accepted, t_stat=float(t), tau_k=float(thr), mean_diff=mean_diff, n_days=int(len(d)),
        turnover_ok=turnover_ok, audit_clean=audit_clean, reason=reason,
    )


def gate_from_config(ric_cand, ric_champ, k: int, cfg: dict, **kw) -> GateResult:
    g = cfg.get("gate", {})
    return paired_gate(
        ric_cand, ric_champ, k,
        tau_min=g.get("tau_min", 1.65), nw_lag=g.get("nw_lag", 5), enabled=g.get("enabled", True),
        max_turnover_ratio=g.get("max_turnover_ratio", 1.2), **kw,
    )
