import math

import numpy as np
import pandas as pd

from alphagodel.core.gate import newey_west_tstat, paired_gate, tau_k


def test_tau_k_schedule():
    assert tau_k(1) == 1.65
    assert abs(tau_k(8) - math.sqrt(2 * math.log(8))) < 1e-12
    assert tau_k(12) > tau_k(8) > tau_k(4) >= 1.65


def test_nw_tstat_zero_mean_vs_positive_mean():
    rng = np.random.default_rng(0)
    noise = rng.normal(0, 1, 2000)
    assert abs(newey_west_tstat(noise, 5)) < 3
    assert newey_west_tstat(noise + 0.2, 5) > 5


def test_nw_penalises_autocorrelation():
    rng = np.random.default_rng(1)
    e = rng.normal(0, 1, 3000)
    ar = np.zeros_like(e)
    for i in range(1, len(e)):
        ar[i] = 0.8 * ar[i - 1] + e[i]
    x = ar + 0.15
    naive = x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))
    assert newey_west_tstat(x, 10) < naive


def test_paired_gate_accepts_clear_improvement_and_aligns_index():
    idx = pd.bdate_range("2022-01-01", periods=480)
    rng = np.random.default_rng(2)
    champ = pd.Series(rng.normal(0.03, 0.08, len(idx)), index=idx)
    cand = champ + 0.02 + pd.Series(rng.normal(0, 0.01, len(idx)), index=idx)
    r = paired_gate(cand.iloc[5:], champ, k=3)
    assert r.accepted and r.n_days == len(idx) - 5


def test_paired_gate_rejects_noise_and_greedy_ablation_may_accept():
    idx = pd.bdate_range("2022-01-01", periods=480)
    rng = np.random.default_rng(3)
    champ = pd.Series(rng.normal(0.03, 0.08, len(idx)), index=idx)
    cand = champ + pd.Series(rng.normal(0.001, 0.02, len(idx)), index=idx)
    strict = paired_gate(cand, champ, k=10)
    greedy = paired_gate(cand, champ, k=10, enabled=False)
    assert not strict.accepted
    assert greedy.accepted == (strict.mean_diff > 0)


def test_turnover_and_audit_vetoes():
    a = np.full(100, 0.05) + np.random.default_rng(4).normal(0, 0.001, 100)
    b = np.zeros(100)
    assert not paired_gate(a, b, 1, turnover_cand=0.9, turnover_champ=0.3).accepted
    assert not paired_gate(a, b, 1, audit_clean=False).accepted
    assert paired_gate(a, b, 1, turnover_cand=0.3, turnover_champ=0.3).accepted
