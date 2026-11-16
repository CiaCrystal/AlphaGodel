"""Real Qlib CSI300 (Factor-Train / Factor-Valid ONLY) acceptance tests for T03 diagnosis tools.

Verifies:
1. ToolContext INNER-only permissions, pre-read rejection of Meta-Valid / Final-Test, and look-ahead Ref rejection.
2. SH000300 index benchmark replacement (<= 1e-6 diff vs protected DataAccess & raw index; distinct from constituent eqw).
3. Multi-horizon forward-return embargo boundaries (h=1,5,10,20) + low-level LocalFeatureProvider probe (< meta_valid start).
4. All 8 required tools on real CSI300 data + naive pandas reference comparisons + self-crowding (~1.0) + memo reuse.
5. MockBackend-driven ReAct (>=2 distinct tools -> real observed numbers -> Diagnosis -> repair_policy -> real Qlib re-eval).

Owner: P4. Zero LLM API calls, zero Meta-Valid / Final-Test calculations, zero network calls.
"""
from __future__ import annotations

import copy
import json
import socket
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import pytest

from alphagodel.agents.diagnostician import Diagnostician
from alphagodel.agents.engineer import Engineer
from alphagodel.config import load_config, resolve_path
from alphagodel.core.data import AccessLevel, DataAccess, init_qlib
from alphagodel.core.evaluator import Evaluator, daily_ic, factor_autocorr
from alphagodel.core.llm import LLMClient
from alphagodel.core.mock_llm import MockBackend
from alphagodel.meta.genome import Genome
from alphagodel.schemas import FactorCard
from alphagodel.tools import call_tool
from alphagodel.tools.context import ToolContext, clear_shared_cache
from alphagodel.tools.macro_tools import SERIES as MACRO_SERIES

qlib = pytest.importorskip("qlib")
pytestmark = pytest.mark.qlib

REV_5D_EXPR = "-1 * ($close / Ref($close, 5) - 1)"
VWAP_EXPR = "($close - $vwap) / $vwap"
REF_LIB = {
    "lib_mom20": "$close / Ref($close, 20) - 1",
    "lib_amt_ratio": "Mean($amount, 5) / (Mean($amount, 20) + 1e-12)",
    "lib_vol10": "-1 * Std($close / Ref($close, 1) - 1, 10)",
}


@pytest.fixture(scope="module")
def real_cfg():
    c = load_config("configs/base.yaml")
    if not resolve_path(c["data"]["provider_uri"]).exists():
        pytest.skip("Qlib dataset not found at data/qlib_data/cn_data")
    if not (resolve_path("data/macro") / "PMI.csv").exists():
        pytest.skip("Macro cache not found at data/macro/PMI.csv")
    return c


def test_t03_permissions_and_negative_ref_guard(real_cfg):
    # 1. GATE / FINAL DataAccess rejected immediately by ToolContext.from_data
    for bad_lvl in (AccessLevel.GATE, AccessLevel.FINAL):
        with pytest.raises(PermissionError, match="AccessLevel.INNER"):
            ToolContext.from_data(real_cfg, DataAccess(real_cfg, bad_lvl), REV_5D_EXPR)

    # 2. Restricted segment names rejected BEFORE any provider read
    clear_shared_cache()
    da = DataAccess(real_cfg, AccessLevel.INNER)
    ctx = ToolContext.from_data(real_cfg, da, REV_5D_EXPR, REF_LIB, use_shared_cache=False)
    for bad_seg in ("meta_valid", "final_test", "test_a", "test_b"):
        with pytest.raises(PermissionError):
            ctx.factor(bad_seg)
        with pytest.raises(PermissionError):
            ctx.fwd_return(1, bad_seg)
        with pytest.raises(PermissionError):
            ctx.benchmark_return(bad_seg)
    assert ctx.stats["provider_calls"] == 0 and ctx.stats["fwd_calls"] == 0 and ctx.stats["bench_calls"] == 0

    # 3. Negative Ref forbidden in ordinary feature() loader
    with pytest.raises(PermissionError, match="look-ahead"):
        ctx.feature("Ref($close, -2) / Ref($close, -1) - 1", "factor_valid")


def test_t03_sh000300_benchmark_alignment_and_reference(real_cfg):
    da = DataAccess(real_cfg, AccessLevel.INNER)
    ctx = ToolContext.from_data(real_cfg, da, REV_5D_EXPR, REF_LIB)
    init_qlib(real_cfg)
    from qlib.data import D

    raw_sh = (
        D.features(["SH000300"], ["$close"], start_time="2011-12-25", end_time="2021-12-31", freq="day")["$close"]
        .droplevel("instrument")
        .sort_index()
    )
    manual_ret = raw_sh / raw_sh.shift(1) - 1.0

    for seg, exp_days in (("factor_train", 1945), ("factor_valid", 481)):
        bm = ctx.benchmark_return(seg)
        bm_core = da.benchmark_return(seg)
        f_dates = ctx.factor(seg).index.get_level_values("datetime").unique()
        assert len(bm) == exp_days
        assert bm.isna().sum() == 0
        assert bm.index.equals(f_dates)
        assert float((bm.astype(float) - bm_core.astype(float)).abs().max()) <= 1e-6
        assert float((bm.astype(float) - manual_ret.reindex(bm.index).astype(float)).abs().max()) <= 1e-6

    # Verify SH000300 is genuinely distinct from legacy constituent equal-weight mean
    eqw_va = da.load({"r": "$close / Ref($close, 1) - 1"}, "factor_valid")["r"].groupby(level="datetime").mean()
    assert float((ctx.benchmark_return("factor_valid").astype(float) - eqw_va.astype(float)).abs().mean()) > 1e-3


def test_t03_horizon_embargo_masks_and_low_level_provider_probe(real_cfg, tmp_path, monkeypatch):
    c = copy.deepcopy(real_cfg)
    c["data"]["cache_dir"] = str(tmp_path / "probe_cache")
    clear_shared_cache()

    init_qlib(c)
    from qlib.data.data import Cal, LocalFeatureProvider

    cal_all = [str(d)[:10] for d in Cal.calendar(freq="day")]
    meta_start = DataAccess(c, AccessLevel.GATE).segment("meta_valid")[0]
    meta_start_idx = cal_all.index(meta_start)

    max_end_idx = -1
    orig_feature = LocalFeatureProvider.feature

    def _probed_feature(self, instrument, field, start_index, end_index, freq):
        nonlocal max_end_idx
        max_end_idx = max(max_end_idx, int(end_index))
        return orig_feature(self, instrument, field, start_index, end_index, freq)

    def _forbid_network(*args, **kwargs):
        raise AssertionError("Tools attempted network access at runtime!")

    monkeypatch.setattr(LocalFeatureProvider, "feature", _probed_feature)
    monkeypatch.setattr(socket, "socket", _forbid_network)

    da = DataAccess(c, AccessLevel.INNER)
    ctx = ToolContext.from_data(c, da, REV_5D_EXPR, REF_LIB, use_shared_cache=False)

    # Check h = 1, 5, 10, 20 masks & tail counts on both Factor-Train and Factor-Valid
    expected_zero_tail = {1: 0, 5: 1, 10: 6, 20: 16}
    for seg in ("factor_train", "factor_valid"):
        for h, exp_zero in expected_zero_tail.items():
            f_ctx = ctx.fwd_return(h, seg)
            f_ref = da.forward_return(h, seg)
            assert f_ctx.isna().equals(f_ref.isna())
            assert float((f_ctx.dropna().astype(float) - f_ref.dropna().astype(float)).abs().max()) <= 1e-6
            by_day = f_ctx.notna().groupby(level="datetime").sum()
            assert int((by_day == 0).sum()) == exp_zero
            if h == 1:
                assert int(by_day.iloc[-2]) >= 290 and int(by_day.iloc[-1]) >= 290

    # Run all 8 required tools (including all 4 macro series) under the active provider & network probes
    for name, args in [
        ("ic_by_year", {}),
        ("rolling_ic_trend", {"window": 120}),
        ("ic_horizon_curve", {"horizons": [1, 5, 10, 20]}),
        ("ic_by_regime", {"kind": "bull_bear"}),
        ("ic_by_regime", {"kind": "vol"}),
        ("ic_by_liquidity", {"n": 5}),
        ("crowding", {}),
        ("cost_adjusted_ls", {"cost_bps": 20}),
    ] + [("macro_ic_link", {"series": s}) for s in MACRO_SERIES]:
        res = call_tool(name, args, ctx)
        assert "error" not in res, (name, args, res)
        json.dumps(res, allow_nan=False)

    assert max_end_idx >= 0
    assert max_end_idx < meta_start_idx, f"Provider read {cal_all[max_end_idx]} >= meta_valid {meta_start}"
    assert cal_all[max_end_idx] == "2022-01-10"


def test_t03_naive_reference_crowding_identity_and_memo_reuse(real_cfg):
    da = DataAccess(real_cfg, AccessLevel.INNER)
    clear_shared_cache()
    ctx = ToolContext.from_data(real_cfg, da, REV_5D_EXPR, {"self_expr": REV_5D_EXPR, **REF_LIB})

    # 1. Self-crowding == 1.0
    cr = call_tool("crowding", {}, ctx)
    assert cr["top_correlated"][0]["fid"] == "self_expr"
    assert abs(cr["top_correlated"][0]["corr"] - 1.0) <= 1e-3

    # 2. Naive reference comparison for cost_adjusted_ls and ic_by_liquidity
    f_va = ctx.factor("factor_valid")
    y_va = ctx.label("factor_valid")
    q_naive = f_va.groupby(level="datetime").transform(lambda x: pd.qcut(x.rank(method="first"), 5, labels=False))
    df_q = pd.concat({"q": q_naive, "y": y_va}, axis=1).dropna()
    ls_naive = df_q[df_q["q"] == 4].groupby(level="datetime")["y"].mean() - df_q[df_q["q"] == 0].groupby(level="datetime")["y"].mean()
    ac_naive = factor_autocorr(f_va)
    gross_naive = float(ls_naive.mean() * 252.0)
    net_naive = gross_naive - 2.0 * max(0.0, 1.0 - ac_naive) * 20.0 / 1e4 * 252.0

    cost_out = call_tool("cost_adjusted_ls", {"cost_bps": 20}, ctx)
    assert abs(cost_out["ls_annual_gross"] - gross_naive) <= 1e-4
    assert abs(cost_out["ls_annual_net_est"] - net_naive) <= 1e-4
    assert cost_out["days"] == 481

    liq_va = ctx.feature("Mean($amount, 20)", "factor_valid")
    b_naive = liq_va.groupby(level="datetime").transform(lambda x: pd.qcut(x.rank(method="first"), 5, labels=False))
    q1_ic_naive = float(daily_ic(f_va[b_naive == 0], y_va[b_naive == 0], "spearman", 5).mean())
    liq_out = call_tool("ic_by_liquidity", {"n": 5}, ctx)
    assert abs(liq_out["rank_ic_by_liquidity_bucket"]["Q1(least liquid)"] - q1_ic_naive) <= 1e-4

    # 3. Memo reuse: running all 8 tools a second time triggers 0 new provider / fwd / bench loads
    for name, args in [
        ("ic_by_year", {}),
        ("rolling_ic_trend", {"window": 120}),
        ("ic_horizon_curve", {"horizons": [1, 5, 10, 20]}),
        ("ic_by_regime", {"kind": "bull_bear"}),
        ("ic_by_liquidity", {"n": 5}),
        ("crowding", {}),
        ("cost_adjusted_ls", {"cost_bps": 20}),
        ("macro_ic_link", {"series": "PMI"}),
    ]:
        call_tool(name, args, ctx)
    s1 = dict(ctx.stats)
    for name, args in [
        ("ic_by_year", {}),
        ("rolling_ic_trend", {"window": 120}),
        ("ic_horizon_curve", {"horizons": [1, 5, 10, 20]}),
        ("ic_by_regime", {"kind": "bull_bear"}),
        ("ic_by_liquidity", {"n": 5}),
        ("crowding", {}),
        ("cost_adjusted_ls", {"cost_bps": 20}),
        ("macro_ic_link", {"series": "PMI"}),
    ]:
        call_tool(name, args, ctx)
    s2 = dict(ctx.stats)
    assert s2["provider_calls"] == s1["provider_calls"]
    assert s2["fwd_calls"] == s1["fwd_calls"]
    assert s2["bench_calls"] == s1["bench_calls"]
    assert s2["memo_hits"] > s1["memo_hits"]


def test_t03_mock_react_and_real_repair_reevaluation(real_cfg, tmp_path):
    genome = Genome.load(resolve_path("genomes/v0"))
    repair_fn = genome.func("policies/repair_policy.py", "repair_hints")
    da = DataAccess(real_cfg, AccessLevel.INNER)
    ev = Evaluator(real_cfg, da)

    card0 = FactorCard(
        fid="close_vs_vwap",
        hypothesis="Intraday close relative to VWAP reverses over subsequent days.",
        mechanism="microstructure_reversal",
        expression=VWAP_EXPR,
        expected_sign=-1,
    )
    rep0 = ev.evaluate(card0, REF_LIB)
    ctx = ToolContext.from_data(real_cfg, da, card0.expression, REF_LIB)

    observed_snapshots: List[Dict[str, Any]] = []

    def mock_diag(messages: List[Dict[str, str]]) -> str:
        obs = [json.loads(m["content"][len("Observation: "):]) for m in messages if m["content"].startswith("Observation: ")]
        if len(obs) == 0:
            return json.dumps({"thought": "check horizon decay", "action": "ic_horizon_curve", "action_input": {"horizons": [1, 5, 10, 20]}})
        if len(obs) == 1:
            return json.dumps({"thought": "check turnover cost drag", "action": "cost_adjusted_ls", "action_input": {"cost_bps": 20}})
        observed_snapshots.extend(obs)
        return json.dumps({
            "final": {
                "decay_type": "turnover_cost",
                "evidence": [
                    {"tool": "ic_horizon_curve", "key_numbers": f"1d={obs[0]['rank_ic_by_horizon']['1']}, 5d={obs[0]['rank_ic_by_horizon']['5']}"},
                    {"tool": "cost_adjusted_ls", "key_numbers": f"autocorr={obs[1]['rank_autocorr_1d']}, net={obs[1]['ls_annual_net_est']}"},
                ],
                "narrative": "Scale-invariant intraday VWAP deviation decays quickly with negative 1d rank autocorrelation.",
                "fix_suggestion": "Smooth with Mean(($close - $vwap) / $vwap, 5).",
            }
        })

    fixed_expr = "Mean(($close - $vwap) / $vwap, 5)"
    backend = MockBackend({
        "diagnostician": mock_diag,
        "engineer": lambda _m: json.dumps({"expression": fixed_expr, "explanation": "5d smoothing"}),
    })
    llm = LLMClient(backend, "mock-t03", tmp_path / "cache.jsonl", temperature=0.0, max_tokens=800)

    diag = Diagnostician(llm).diagnose(genome, rep0, ctx, "t03/diag", max_steps=3)
    assert diag.decay_type == "turnover_cost"
    assert diag.evidence[-1]["_tool_trace"] == ["ic_horizon_curve", "cost_adjusted_ls"]
    assert str(observed_snapshots[0]["rank_ic_by_horizon"]["1"]) in diag.evidence[0]["key_numbers"]
    assert str(observed_snapshots[1]["rank_autocorr_1d"]) in diag.evidence[1]["key_numbers"]

    hints = repair_fn(diag.to_dict())
    assert len(hints) >= 2
    expr2, errs = Engineer(llm).implement(
        genome,
        real_cfg,
        {"hypothesis": card0.hypothesis, "expected_sign": card0.expected_sign},
        "t03/repair",
        repair={"expression": card0.expression, "diagnosis": diag.to_dict(), "hints": hints},
    )
    assert expr2 == fixed_expr and not errs

    card1 = FactorCard(
        fid="close_vs_vwap+fix",
        hypothesis=card0.hypothesis,
        mechanism=card0.mechanism,
        expression=expr2,
        expected_sign=card0.expected_sign,
        parent_fid=card0.fid,
    )
    rep1 = ev.evaluate(card1, REF_LIB)
    assert not rep1.error and rep1.causality_ok
    assert rep1.autocorr_1d > rep0.autocorr_1d
