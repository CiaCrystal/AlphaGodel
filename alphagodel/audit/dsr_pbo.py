"""Multiple-testing corrections for the final report.

- Deflated Sharpe Ratio (Bailey & López de Prado, 2014)
- Probability of Backtest Overfitting via CSCV (Bailey, Borwein, López de Prado & Zhu, 2017)
"""
from __future__ import annotations

import itertools
import math
from typing import Optional

import numpy as np

_EULER = 0.5772156649015329


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    # Acklam's rational approximation (sufficient for reporting)
    if not 0 < p < 1:
        raise ValueError("p in (0,1)")
    a = [-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02, 1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00]
    b = [-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02, 6.680131188771972e01, -1.328068155288572e01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00, -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00, 3.754408661907416e00]
    pl = 0.02425
    if p < pl:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > 1 - pl:
        return -_norm_ppf(1 - p)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def expected_max_sharpe(n_trials: int, sr_var: float) -> float:
    """E[max SR] among n_trials iid trials with variance sr_var of the SR estimates (per-period units)."""
    if n_trials <= 1:
        return 0.0
    return math.sqrt(sr_var) * ((1 - _EULER) * _norm_ppf(1 - 1.0 / n_trials) + _EULER * _norm_ppf(1 - 1.0 / (n_trials * math.e)))


def deflated_sharpe_ratio(returns: np.ndarray, n_trials: int, sr_var_trials: Optional[float] = None) -> dict:
    """DSR = P(true SR > SR0) where SR0 is the expected max SR under n_trials. Per-period (daily) units.

    ``sr_var_trials``: variance of per-period SR across all trials; if None, uses 1/T (null of zero SR).
    """
    r = np.asarray(returns, dtype=float)
    r = r[~np.isnan(r)]
    T = len(r)
    if T < 10 or r.std(ddof=1) == 0:
        return {"dsr": float("nan"), "sr": float("nan"), "sr0": float("nan"), "T": T}
    sr = r.mean() / r.std(ddof=1)
    z = (r - r.mean()) / r.std(ddof=0)
    skew = float((z ** 3).mean())
    kurt = float((z ** 4).mean())
    sr0 = expected_max_sharpe(n_trials, sr_var_trials if sr_var_trials is not None else 1.0 / T)
    denom = math.sqrt(max(1e-12, 1 - skew * sr + (kurt - 1) / 4.0 * sr ** 2))
    dsr = _norm_cdf((sr - sr0) * math.sqrt(T - 1) / denom)
    return {"dsr": dsr, "sr_daily": sr, "sr_annual": sr * math.sqrt(252), "sr0_daily": sr0, "T": T,
            "skew": skew, "kurt": kurt, "n_trials": n_trials}


def pbo_cscv(M: np.ndarray, S: int = 16, metric=None) -> dict:
    """Probability of Backtest Overfitting.

    M: T x N matrix of per-period performance (e.g. daily returns) of N strategy variants (genome versions).
    Splits rows into S blocks; for every half/half combination, picks the in-sample best variant and
    records the relative rank of that variant out-of-sample. PBO = P(logit <= 0).
    """
    M = np.asarray(M, dtype=float)
    T, N = M.shape
    if N < 2 or S % 2 or T < S:
        raise ValueError("need N>=2 variants, even S and T>=S")
    metric = metric or (lambda x: x.mean(axis=0) / (x.std(axis=0, ddof=1) + 1e-12))
    blocks = np.array_split(np.arange(T), S)
    logits = []
    for comb in itertools.combinations(range(S), S // 2):
        is_idx = np.concatenate([blocks[i] for i in comb])
        oos_idx = np.concatenate([blocks[i] for i in range(S) if i not in comb])
        perf_is, perf_oos = metric(M[is_idx]), metric(M[oos_idx])
        best = int(np.argmax(perf_is))
        rank = (perf_oos < perf_oos[best]).sum() + 1      # 1..N
        w = rank / (N + 1.0)
        logits.append(math.log(w / (1 - w)))
    logits = np.array(logits)
    return {"pbo": float((logits <= 0).mean()), "n_combinations": len(logits), "logit_median": float(np.median(logits))}
