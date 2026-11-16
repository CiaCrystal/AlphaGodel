"""Offline unit tests for ReAct diagnosis tools, ToolContext permissions, and Diagnostician contracts.

Owner: P4. Zero network and zero LLM cost.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from alphagodel.agents.diagnostician import Diagnostician
from alphagodel.core.llm import LLMClient
from alphagodel.core.mock_llm import MockBackend
from alphagodel.meta.genome import Genome
from alphagodel.schemas import FactorReport
from alphagodel.synthetic import _INSTR, _SEG_DATES, synthetic_series, synthetic_tool_ctx_factory
from alphagodel.tools import TOOL_REGISTRY, call_tool, describe_tools
from alphagodel.tools.context import ToolContext

EXPECTED = {
    "ic_by_year",
    "rolling_ic_trend",
    "ic_horizon_curve",
    "ic_by_regime",
    "ic_by_liquidity",
    "ic_by_industry",
    "crowding",
    "cost_adjusted_ls",
    "macro_ic_link",
}


def _write_synthetic_macro(macro_dir) -> None:
    macro_dir.mkdir(parents=True, exist_ok=True)
    dates = pd.date_range("2017-01-01", periods=60, freq="MS")
    for i, name in enumerate(("PMI", "M2_YOY", "TSF_INC", "CPI_YOY")):
        vals = 50.0 + np.sin(np.arange(len(dates)) * 0.4 + i) * 2.0
        pd.DataFrame({"date": dates.strftime("%Y-%m-%d"), "value": vals}).to_csv(macro_dir / f"{name}.csv", index=False)


def test_registry_and_description():
    txt = describe_tools()
    assert EXPECTED <= set(TOOL_REGISTRY)
    for name in EXPECTED:
        assert name in txt
    assert "TSF_INC" in txt and "TSF_YOY" not in txt


@pytest.mark.parametrize(
    "name,args",
    [
        ("ic_by_year", {}),
        ("rolling_ic_trend", {"window": 60}),
        ("ic_horizon_curve", {"horizons": [1, 5, 10, 20]}),
        ("ic_by_regime", {"kind": "bull_bear"}),
        ("ic_by_regime", {"kind": "vol"}),
        ("ic_by_liquidity", {"n": 5}),
        ("crowding", {}),
        ("cost_adjusted_ls", {"cost_bps": 20}),
        ("macro_ic_link", {"series": "PMI"}),
        ("macro_ic_link", {"series": "TSF_INC"}),
    ],
)
def test_tools_return_strict_finite_small_json(name, args, tmp_path):
    ctx = synthetic_tool_ctx_factory("Mean($close, 5) / $close", {"f1": "Std($close, 20)", "f2": "Mean($volume, 5)"})
    _write_synthetic_macro(tmp_path / "macro")
    # Provide synthetic monthly span >= 24 months for macro_ic_link
    if name == "macro_ic_link":
        tr_dates = pd.bdate_range("2018-01-01", periods=520)
        va_dates = pd.bdate_range("2020-01-01", periods=260)

        def long_prov(expr: str, seg: str) -> pd.Series:
            dts = tr_dates if seg == "factor_train" else va_dates
            rng = np.random.default_rng(abs(hash((expr, seg))) % (2**31))
            idx = pd.MultiIndex.from_product([dts, _INSTR[:20]], names=["datetime", "instrument"])
            return pd.Series(rng.standard_normal(len(idx)), index=idx)

        ctx = ToolContext(long_prov, "Mean($close, 5)", {}, None, tmp_path / "macro")

    out = call_tool(name, args, ctx)
    assert "error" not in out, out
    dumped = json.dumps(out, allow_nan=False)
    assert len(dumped) < 2000


def test_tool_errors_and_nan_inputs_are_contained():
    ctx = synthetic_tool_ctx_factory("Mean($close, 5)", {})
    assert "error" in call_tool("nope", {}, ctx)
    assert "error" in call_tool("ic_by_year", {"bogus": 1}, ctx)
    assert "error" in call_tool("ic_by_year", "not_a_dict", ctx)  # type: ignore[arg-type]
    assert "error" in call_tool("rolling_ic_trend", {"window": 3}, ctx)
    assert "error" in call_tool("ic_horizon_curve", {"horizons": []}, ctx)
    assert "error" in call_tool("ic_horizon_curve", {"horizons": [0, -5]}, ctx)
    assert "error" in call_tool("ic_by_regime", {"kind": "sideways"}, ctx)
    assert "error" in call_tool("ic_by_liquidity", {"n": 1}, ctx)
    assert "error" in call_tool("cost_adjusted_ls", {"cost_bps": -10}, ctx)
    assert "error" in call_tool("macro_ic_link", {"series": "PMI"}, ctx)  # cache missing
    tsf_err = call_tool("macro_ic_link", {"series": "TSF_YOY"}, ctx)
    assert "error" in tsf_err and "TSF_INC" in tsf_err["error"]

    # Constant / all-NaN factor never leaks NaN into JSON
    def nan_prov(expr: str, seg: str) -> pd.Series:
        s = synthetic_series(expr, seg)
        return pd.Series(np.nan, index=s.index)

    nan_ctx = ToolContext(nan_prov, "Mean($close, 5)", {"f1": "Std($close, 20)"}, lambda seg: pd.Series(0.01, index=_SEG_DATES[seg]))
    for name, args in [
        ("ic_by_year", {}),
        ("rolling_ic_trend", {"window": 60}),
        ("ic_horizon_curve", {}),
        ("ic_by_regime", {"kind": "bull_bear"}),
        ("ic_by_liquidity", {"n": 5}),
        ("crowding", {}),
        ("cost_adjusted_ls", {}),
    ]:
        res = call_tool(name, args, nan_ctx)
        json.dumps(res, allow_nan=False)


def test_ic_by_regime_excludes_warmup_nan_days():
    ctx = synthetic_tool_ctx_factory("Mean($close, 5)", {})
    res_bb = call_tool("ic_by_regime", {"kind": "bull_bear"}, ctx)
    # 240 train + 160 valid = 400 total; 59 warmup days dropped per segment => 400 - 118 = 282 days
    assert res_bb["total_days"] == 282
    assert sum(v["days"] for v in res_bb["by_state"].values()) == 282

    res_vol = call_tool("ic_by_regime", {"kind": "vol"}, ctx)
    # 19 warmup days dropped per segment => 400 - 38 = 362 days
    assert res_vol["total_days"] == 362
    assert sum(v["days"] for v in res_vol["by_state"].values()) == 362


def test_tools_cannot_read_restricted_segments_and_memo_reuses():
    ctx = synthetic_tool_ctx_factory("Mean($close, 5)", {"f1": "Std($close, 20)"})
    for bad_seg in ("meta_valid", "final_test", "test_a", "test_b"):
        with pytest.raises(PermissionError):
            ctx.factor(bad_seg)
        with pytest.raises(PermissionError):
            ctx.feature("$close", bad_seg)
        with pytest.raises(PermissionError):
            ctx.fwd_return(1, bad_seg)
        with pytest.raises(PermissionError):
            ctx.benchmark_return(bad_seg)
        with pytest.raises(PermissionError):
            ctx.library_values(bad_seg)
    assert ctx.stats["provider_calls"] == 0 and ctx.stats["bench_calls"] == 0

    _ = call_tool("ic_by_year", {}, ctx)
    c1 = dict(ctx.stats)
    _ = call_tool("rolling_ic_trend", {"window": 60}, ctx)
    c2 = dict(ctx.stats)
    assert c2["provider_calls"] == c1["provider_calls"]
    assert c2["memo_hits"] > c1["memo_hits"]


def test_diagnostician_v0_contract_and_react_modes(v0_dir, tmp_path):
    g = Genome.load(v0_dir)
    assert g.contract_check() == []
    prompt_txt = g.prompt("prompts/diagnostician.md")
    assert "day-0 = 1.0" in prompt_txt
    assert "$amount / $close" in prompt_txt
    assert "TSF_INC" in prompt_txt

    ctx = synthetic_tool_ctx_factory("Mean($close, 5)", {"f1": "Std($close, 20)"})
    rep = FactorReport(fid="f_test", rank_ic_train=0.03, rank_ic_valid=0.01, rank_icir_valid=0.06, autocorr_1d=0.2)

    def multi_step_diag(msgs):
        last_txt = msgs[-1]["content"]
        obs_cnt = sum(1 for m in msgs if m["content"].startswith("Observation: "))
        if "max_steps=0" in last_txt or "No tool calls left" in last_txt or "not a valid JSON" in last_txt:
            obs_cnt = 99
        if obs_cnt == 0:
            return json.dumps({"thought": "step1", "action": "ic_by_year", "action_input": "{}"})
        if obs_cnt == 1:
            return json.dumps({"thought": "step2", "action": "cost_adjusted_ls", "action_input": {"cost_bps": 20}})
        return json.dumps({
            "final": {
                "decay_type": "turnover_cost",
                "evidence": [{"tool": "ic_by_year", "key_numbers": "ok"}, {"tool": "cost_adjusted_ls", "key_numbers": "ok"}],
                "narrative": "Turnover erodes spread.",
                "fix_suggestion": "Smooth with Mean(..., 5).",
            }
        })

    llm = LLMClient(MockBackend({"diagnostician": multi_step_diag}), "mock", tmp_path / "c1.jsonl", temperature=0.0, max_tokens=600)
    agent = Diagnostician(llm)
    d3 = agent.diagnose(g, rep, ctx, "test/d3", max_steps=3)
    assert d3.decay_type == "turnover_cost"
    assert d3.evidence[-1]["_tool_trace"] == ["ic_by_year", "cost_adjusted_ls"]

    # max_steps=0 (ablation E3c): zero tool calls executed even if responder asks for one first
    llm0 = LLMClient(MockBackend({"diagnostician": multi_step_diag}), "mock", tmp_path / "c0.jsonl", temperature=0.0, max_tokens=600)
    d0 = Diagnostician(llm0).diagnose(g, rep, ctx, "test/d0", max_steps=0)
    assert d0.evidence[-1]["_tool_trace"] == []
