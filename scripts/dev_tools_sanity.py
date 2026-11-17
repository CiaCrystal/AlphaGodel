"""Sanity, boundary, speed & Mock-ReAct-Repair verification for all 8 diagnosis tools (INNER access only).

Owner: P4. Status: Implemented and verified on real Qlib cn_data + offline AkShare macro cache (0 RMB).

Usage:
    .venv/bin/python scripts/dev_tools_sanity.py --cold-bench
"""
from __future__ import annotations

import argparse
import copy
import json
import resource
import shutil
import socket
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.agents.diagnostician import Diagnostician  # noqa: E402
from alphagodel.agents.engineer import Engineer  # noqa: E402
from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.core.data import AccessLevel, DataAccess, SegmentPermissionError, init_qlib  # noqa: E402
from alphagodel.core.evaluator import Evaluator  # noqa: E402
from alphagodel.core.llm import LLMClient  # noqa: E402
from alphagodel.core.mock_llm import MockBackend  # noqa: E402
from alphagodel.core.tracelog import TraceLogger  # noqa: E402
from alphagodel.meta.genome import Genome  # noqa: E402
from alphagodel.schemas import FactorCard  # noqa: E402
from alphagodel.tools import call_tool  # noqa: E402
from alphagodel.tools.context import ToolContext, clear_shared_cache  # noqa: E402
from alphagodel.tools.macro_tools import SERIES as MACRO_SERIES  # noqa: E402

SANITY_FACTORS: List[FactorCard] = [
    FactorCard(
        fid="rev_5d",
        hypothesis="Short-term 5-day return reversal driven by retail overreaction and liquidity provision.",
        mechanism="behavioral_overreaction",
        expression="-1 * ($close / Ref($close, 5) - 1)",
        expected_sign=1,
    ),
    FactorCard(
        fid="low_vol_20d",
        hypothesis="Low 20-day return volatility outperforms lottery-like high-volatility stocks under T+1 and short-sale constraints.",
        mechanism="lottery_preference",
        expression="-1 * Std($close / Ref($close, 1) - 1, 20)",
        expected_sign=1,
    ),
    FactorCard(
        fid="abn_vol_5_60",
        hypothesis="Abnormal 5d/60d volume surge reflects attention-driven buying pressure that subsequently mean-reverts.",
        mechanism="attention_turnover",
        expression="-1 * Mean($volume, 5) / (Mean($volume, 60) + 1e-12)",
        expected_sign=1,
    ),
    FactorCard(
        fid="close_vs_vwap",
        hypothesis="Intraday close relative to VWAP captures late-session price pressure that reverses over subsequent days.",
        mechanism="microstructure_reversal",
        expression="($close - $vwap) / $vwap",
        expected_sign=-1,
    ),
]

REFERENCE_LIBRARY: Dict[str, str] = {
    "lib_mom20": "$close / Ref($close, 20) - 1",
    "lib_amt_ratio": "Mean($amount, 5) / (Mean($amount, 20) + 1e-12)",
    "lib_range20": "Mean(($high - $low) / ($close + 1e-12), 20)",
    "lib_pv_corr10": "-1 * Corr($close, $volume, 10)",
    "lib_vol10": "-1 * Std($close / Ref($close, 1) - 1, 10)",
}

REQUIRED_8_CALLS: List[Tuple[str, Dict[str, Any]]] = [
    ("ic_by_year", {}),
    ("rolling_ic_trend", {"window": 120}),
    ("ic_horizon_curve", {"horizons": [1, 5, 10, 20]}),
    ("ic_by_regime", {"kind": "bull_bear"}),
    ("ic_by_liquidity", {"n": 5}),
    ("crowding", {}),
    ("cost_adjusted_ls", {"cost_bps": 20}),
    ("macro_ic_link", {"series": "PMI"}),
]


class _NoNetworkGuard:
    """Context manager blocking all socket connections to prove runtime tools are 100% offline."""

    def __enter__(self):
        self._orig = socket.socket

        def _blocked(*args, **kwargs):
            raise RuntimeError("Network access is strictly forbidden during tool execution!")

        socket.socket = _blocked  # type: ignore[assignment]
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        socket.socket = self._orig  # type: ignore[assignment]


def _rss_mb() -> float:
    max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return max_rss / (1024 * 1024) if sys.platform == "darwin" else max_rss / 1024


def _verify_permissions_and_boundaries(cfg: dict, data: DataAccess) -> Dict[str, Any]:
    out: Dict[str, Any] = {}

    # 1. Non-INNER DataAccess rejected at ToolContext construction
    for bad_lvl in (AccessLevel.GATE, AccessLevel.FINAL):
        bad_da = DataAccess(cfg, bad_lvl)
        try:
            ToolContext.from_data(cfg, bad_da, SANITY_FACTORS[0].expression)
            raise AssertionError(f"Expected PermissionError for {bad_lvl}")
        except PermissionError:
            out[f"reject_from_data_{bad_lvl.value}"] = True

    # 2. Restricted segment calls rejected BEFORE any provider call
    clear_shared_cache()
    ctx = ToolContext.from_data(cfg, data, SANITY_FACTORS[0].expression, REFERENCE_LIBRARY)
    rejected_segs = []
    for seg in ("meta_valid", "final_test", "test_a", "test_b"):
        for fn in (
            lambda s=seg: ctx.factor(s),
            lambda s=seg: ctx.feature("$close", s),
            lambda s=seg: ctx.label(s),
            lambda s=seg: ctx.fwd_return(1, s),
            lambda s=seg: ctx.benchmark_return(s),
            lambda s=seg: ctx.library_values(s),
        ):
            try:
                fn()
                raise AssertionError(f"Expected PermissionError on {seg}")
            except (PermissionError, SegmentPermissionError):
                pass
        rejected_segs.append(seg)
    assert ctx.stats["provider_calls"] == 0 and ctx.stats["fwd_calls"] == 0 and ctx.stats["bench_calls"] == 0
    out["rejected_segments_pre_read"] = rejected_segs

    # 3. Negative Ref forbidden in feature()
    try:
        ctx.feature("Ref($close, -1)", "factor_valid")
        raise AssertionError("Expected PermissionError for look-ahead expression in feature()")
    except PermissionError:
        out["reject_negative_ref_in_feature"] = True

    # 4. Benchmark SH000300 vs protected DataAccess & raw index reference, and vs constituent equal-weight mean
    bm_checks = {}
    init_qlib(cfg)
    from qlib.data import D

    raw_sh = (
        D.features(["SH000300"], ["$close"], start_time="2011-12-25", end_time="2021-12-31", freq="day")["$close"]
        .droplevel("instrument")
        .sort_index()
    )
    manual_sh_ret = raw_sh / raw_sh.shift(1) - 1.0
    for seg in ("factor_train", "factor_valid"):
        bm_ctx = ctx.benchmark_return(seg)
        bm_core = data.benchmark_return(seg)
        diff_core = float((bm_ctx.astype(float) - bm_core.astype(float)).abs().max())
        diff_manual = float((bm_ctx.astype(float) - manual_sh_ret.reindex(bm_ctx.index).astype(float)).abs().max())
        # Compare against legacy constituent equal-weight return to prove replacement
        const_ret = data.load({"r": "$close / Ref($close, 1) - 1"}, seg)["r"].groupby(level="datetime").mean()
        diff_vs_eqw = float((bm_ctx.astype(float) - const_ret.astype(float)).abs().mean())
        assert diff_core <= 1e-6 and diff_manual <= 1e-6
        bm_checks[seg] = {
            "days": int(len(bm_ctx)),
            "na_count": int(bm_ctx.isna().sum()),
            "start": str(bm_ctx.index.min())[:10],
            "end": str(bm_ctx.index.max())[:10],
            "max_abs_diff_vs_core": diff_core,
            "max_abs_diff_vs_manual_sh000300": diff_manual,
            "mean_abs_diff_vs_legacy_constituent_mean": round(diff_vs_eqw, 6),
        }
    out["benchmark_sh000300"] = bm_checks

    # 5. Forward return horizon boundaries (h = 1, 5, 10, 20)
    horizon_checks = {}
    for seg in ("factor_train", "factor_valid"):
        seg_h = {}
        for h in (1, 5, 10, 20):
            f_ctx = ctx.fwd_return(h, seg)
            f_ref = data.forward_return(h, seg)
            assert f_ctx.isna().equals(f_ref.isna()), f"NaN mask mismatch for h={h} on {seg}"
            max_diff = float((f_ctx.dropna().astype(float) - f_ref.dropna().astype(float)).abs().max())
            assert max_diff <= 1e-6
            by_day = f_ctx.notna().groupby(level="datetime").sum()
            valid_days = int((by_day >= 30).sum())
            zero_tail_days = int((by_day == 0).sum())
            tail_2 = {str(d)[:10]: int(by_day.loc[d]) for d in by_day.index[-2:]}
            seg_h[str(h)] = {
                "valid_days_ge30": valid_days,
                "embargo_truncated_zero_days": zero_tail_days,
                "last_2_days_non_nan": tail_2,
                "max_abs_diff_vs_t01r": max_diff,
            }
        horizon_checks[seg] = seg_h
    out["horizon_boundaries"] = horizon_checks
    return out


def _probe_cold_sweep_and_timings(cfg: dict, do_cold: bool) -> Dict[str, Any]:
    init_qlib(cfg)
    from qlib.data.data import Cal, LocalFeatureProvider

    cal_all = [str(d)[:10] for d in Cal.calendar(freq="day")]
    meta_valid_start = DataAccess(cfg, AccessLevel.GATE).segment("meta_valid")[0]
    meta_valid_idx = cal_all.index(meta_valid_start)

    probe_max_end_idx = -1
    orig_feature = LocalFeatureProvider.feature

    def _probed_feature(self, instrument, field, start_index, end_index, freq):
        nonlocal probe_max_end_idx
        if int(end_index) > probe_max_end_idx:
            probe_max_end_idx = int(end_index)
        return orig_feature(self, instrument, field, start_index, end_index, freq)

    card0 = SANITY_FACTORS[0]
    standalone_cold_s: Dict[str, float] = {}
    seq_cold_s: Dict[str, float] = {}

    if do_cold:
        # A) Sequential 8-tool cold sweep in a fresh cache dir under LocalFeatureProvider + NoNetwork probe
        cold_dir = resolve_path("runs/_cache/t03_cold_probe")
        shutil.rmtree(cold_dir, ignore_errors=True)
        cold_cfg = copy.deepcopy(cfg)
        cold_cfg["data"]["cache_dir"] = "runs/_cache/t03_cold_probe"
        clear_shared_cache()

        LocalFeatureProvider.feature = _probed_feature
        try:
            with _NoNetworkGuard():
                da_cold = DataAccess(cold_cfg, AccessLevel.INNER)
                ctx_seq_cold = ToolContext.from_data(cold_cfg, da_cold, card0.expression, REFERENCE_LIBRARY)
                for name, args in REQUIRED_8_CALLS:
                    t0 = time.perf_counter()
                    res = call_tool(name, args, ctx_seq_cold)
                    seq_cold_s[name] = time.perf_counter() - t0
                    assert "error" not in res, f"{name} failed in cold sweep: {res}"
        finally:
            LocalFeatureProvider.feature = orig_feature
        shutil.rmtree(cold_dir, ignore_errors=True)

        # B) Standalone cold per-tool timing (each tool starts from an empty feature cache dir + empty shared memo)
        for name, args in REQUIRED_8_CALLS:
            one_dir = resolve_path("runs/_cache/t03_cold_one")
            shutil.rmtree(one_dir, ignore_errors=True)
            one_cfg = copy.deepcopy(cfg)
            one_cfg["data"]["cache_dir"] = "runs/_cache/t03_cold_one"
            clear_shared_cache()
            with _NoNetworkGuard():
                da_one = DataAccess(one_cfg, AccessLevel.INNER)
                ctx_one = ToolContext.from_data(one_cfg, da_one, card0.expression, REFERENCE_LIBRARY, use_shared_cache=False)
                t0 = time.perf_counter()
                res = call_tool(name, args, ctx_one)
                standalone_cold_s[name] = time.perf_counter() - t0
                assert "error" not in res, res
            shutil.rmtree(one_dir, ignore_errors=True)

    # Ensure standard cache is populated, then measure Disk-Warm vs Memo-Warm
    da_std = DataAccess(cfg, AccessLevel.INNER)
    clear_shared_cache()
    ctx_warm_seed = ToolContext.from_data(cfg, da_std, card0.expression, REFERENCE_LIBRARY)
    for name, args in REQUIRED_8_CALLS:
        call_tool(name, args, ctx_warm_seed)

    # Disk-warm (fresh ToolContext, shared memory cleared, reading from parquet cache)
    disk_warm_s: Dict[str, float] = {}
    for name, args in REQUIRED_8_CALLS:
        clear_shared_cache()
        ctx_disk = ToolContext.from_data(cfg, DataAccess(cfg, AccessLevel.INNER), card0.expression, REFERENCE_LIBRARY, use_shared_cache=False)
        with _NoNetworkGuard():
            t0 = time.perf_counter()
            res = call_tool(name, args, ctx_disk)
            disk_warm_s[name] = time.perf_counter() - t0
            assert "error" not in res

    # Memo-warm (same ToolContext instance — simulates subsequent ReAct steps / repeated access)
    clear_shared_cache()
    ctx_memo = ToolContext.from_data(cfg, da_std, card0.expression, REFERENCE_LIBRARY)
    first_pass_outputs: Dict[str, Any] = {}
    for name, args in REQUIRED_8_CALLS:
        first_pass_outputs[name] = call_tool(name, args, ctx_memo)
    stats_after_pass1 = dict(ctx_memo.stats)

    memo_warm_s: Dict[str, float] = {}
    for name, args in REQUIRED_8_CALLS:
        with _NoNetworkGuard():
            t0 = time.perf_counter()
            res = call_tool(name, args, ctx_memo)
            memo_warm_s[name] = time.perf_counter() - t0
            assert res == first_pass_outputs[name]
    stats_after_pass2 = dict(ctx_memo.stats)

    # Also run all 4 classic factors + extra regime(vol), self-crowding, and all 4 macro series
    matrix_results: Dict[str, Dict[str, Any]] = {}
    with _NoNetworkGuard():
        for card in SANITY_FACTORS:
            ctx_f = ToolContext.from_data(cfg, da_std, card.expression, REFERENCE_LIBRARY)
            f_out: Dict[str, Any] = {}
            for name, args in REQUIRED_8_CALLS:
                r = call_tool(name, args, ctx_f)
                assert "error" not in r, f"{card.fid}:{name} -> {r}"
                f_out[name] = r
            f_out["ic_by_regime_vol"] = call_tool("ic_by_regime", {"kind": "vol"}, ctx_f)
            f_out["macro_all_series"] = {s: call_tool("macro_ic_link", {"series": s}, ctx_f) for s in MACRO_SERIES}
            for s, mr in f_out["macro_all_series"].items():
                assert "error" not in mr, f"{card.fid}:macro_ic_link({s}) -> {mr}"
            matrix_results[card.fid] = f_out

        # Self-crowding identity check: putting the factor itself in library_exprs must give corr ~ 1.0
        ctx_self = ToolContext.from_data(
            cfg, da_std, card0.expression, {"self_copy": card0.expression, **REFERENCE_LIBRARY}
        )
        self_crowd = call_tool("crowding", {}, ctx_self)
        assert abs(self_crowd["top_correlated"][0]["corr"] - 1.0) <= 1e-3

    probed_max_date = cal_all[probe_max_end_idx] if probe_max_end_idx >= 0 else None
    if probed_max_date is not None:
        assert probe_max_end_idx < meta_valid_idx, (
            f"Provider read leaked into meta_valid! max_date={probed_max_date} >= {meta_valid_start}"
        )

    return {
        "probed_max_provider_date": probed_max_date,
        "meta_valid_start": meta_valid_start,
        "standalone_cold_s": standalone_cold_s,
        "seq_cold_s": seq_cold_s,
        "seq_cold_total_s": sum(seq_cold_s.values()) if seq_cold_s else None,
        "disk_warm_s": disk_warm_s,
        "disk_warm_total_s": sum(disk_warm_s.values()),
        "memo_warm_s": memo_warm_s,
        "memo_warm_total_s": sum(memo_warm_s.values()),
        "ctx_stats_pass1": stats_after_pass1,
        "ctx_stats_pass2": stats_after_pass2,
        "rev_5d_outputs": first_pass_outputs,
        "matrix_results": matrix_results,
        "self_crowding_check": self_crowd,
    }


def _extract_observations(messages: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    obs_list = []
    for m in messages:
        c = m.get("content", "")
        if c.startswith("Observation: "):
            obs_list.append(json.loads(c[len("Observation: "):]))
    return obs_list


def _run_mock_react_and_repair(cfg: dict, repair_dir_rel: str = "runs/t03_mock_react_repair") -> Dict[str, Any]:
    """Drive real ToolContext + Diagnostician + repair_policy + Engineer + real Qlib Evaluator via MockBackend."""
    run_dir = resolve_path(repair_dir_rel)
    shutil.rmtree(run_dir, ignore_errors=True)
    run_dir.mkdir(parents=True, exist_ok=True)

    genome = Genome.load(resolve_path("genomes/v0"))
    repair_fn = genome.func("policies/repair_policy.py", "repair_hints")
    admit_fn = genome.func("policies/admission.py", "admit")
    da = DataAccess(cfg, AccessLevel.INNER)
    ev = Evaluator(cfg, da)
    tracer = TraceLogger(run_dir / "trace.jsonl", {"exp": "t03_mock_react_repair", "mode": "mock_verification"})

    cases = [
        {
            "case_id": "case1_vwap_turnover_smoothing",
            "card": SANITY_FACTORS[3],  # close_vs_vwap: ($close - $vwap) / $vwap, expected_sign=-1
            "fixed_repair_expr": "Mean(($close - $vwap) / $vwap, 5)",
            "mechanism_note": (
                "close_vs_vwap exhibits negative 1d rank autocorrelation (-0.049) and fast horizon decay -> "
                "5-day Mean smoothing raises persistence/autocorrelation and strengthens Factor-Valid RankIC & RankICIR."
            ),
        },
        {
            "case_id": "case2_abn_vol_regime_interaction",
            "card": SANITY_FACTORS[2],  # abn_vol_5_60: -1 * Mean($volume, 5) / (Mean($volume, 60) + 1e-12)
            "fixed_repair_expr": "-1 * (Mean($amount, 5) / (Mean($amount, 60) + 1e-12)) * Std($close / Ref($close, 1), 20)",
            "mechanism_note": (
                "abn_vol_5_60 has weak Factor-Valid RankIC (+0.0119 < 0.02) and high library correlation (0.731). "
                "Replacing inverse-scaled $volume with $amount ratio interacted with 20d return volatility tests "
                "whether volatility-regime weighting improves Valid RankIC (retained honestly even if still rejected)."
            ),
        },
        {
            "case_id": "case3_low_vol_crowding_unsuccessful_control",
            "card": SANITY_FACTORS[1],  # low_vol_20d: -1 * Std($close / Ref($close, 1) - 1, 20)
            "fixed_repair_expr": "-1 * Std(($high - $low) / ($close + 1e-12), 20)",
            "mechanism_note": (
                "low_vol_20d is heavily crowded with lib_vol10 (corr=0.915). Switching to 20d intraday amplitude dispersion "
                "reduces correlation with lib_vol10, recorded without cherry-picking whether Valid |RankIC| improves or drops."
            ),
        },
    ]

    trajectories = []
    for idx, spec in enumerate(cases):
        card: FactorCard = spec["card"]
        rep_before = ev.evaluate(card, REFERENCE_LIBRARY)
        ctx = ToolContext.from_data(cfg, da, card.expression, REFERENCE_LIBRARY)

        if idx == 0:
            def diag_resp_1(messages: List[Dict[str, str]]) -> str:
                obs = _extract_observations(messages)
                if len(obs) == 0:
                    return json.dumps({
                        "thought": "Check yearly RankIC stability across 2012-2021 first.",
                        "action": "ic_by_year",
                        "action_input": {},
                    })
                if len(obs) == 1:
                    return json.dumps({
                        "thought": "Yearly IC retains negative sign; check multi-horizon decay speed on Factor-Valid.",
                        "action": "ic_horizon_curve",
                        "action_input": {"horizons": [1, 5, 10, 20]},
                    })
                if len(obs) == 2:
                    return json.dumps({
                        "thought": "Quantify turnover proxy and simplified transaction cost drag.",
                        "action": "cost_adjusted_ls",
                        "action_input": {"cost_bps": 20},
                    })
                y_obs, h_obs, c_obs = obs[0], obs[1], obs[2]
                return json.dumps({
                    "final": {
                        "decay_type": "turnover_cost",
                        "evidence": [
                            {"tool": "ic_by_year", "key_numbers": f"total_days={y_obs['total_days']}, 2020={y_obs['rank_ic_by_year']['2020']}, 2021={y_obs['rank_ic_by_year']['2021']}"},
                            {"tool": "ic_horizon_curve", "key_numbers": f"1d={h_obs['rank_ic_by_horizon']['1']}, 5d={h_obs['rank_ic_by_horizon']['5']}, 20d={h_obs['rank_ic_by_horizon']['20']}"},
                            {"tool": "cost_adjusted_ls", "key_numbers": f"gross={c_obs['ls_annual_gross']}, net_est={c_obs['ls_annual_net_est']}, rank_autocorr_1d={c_obs['rank_autocorr_1d']}, turnover_proxy={c_obs['turnover_proxy']}"},
                        ],
                        "narrative": (
                            "Intraday ($close - $vwap)/$vwap captures transient closing-auction pressure (scale-invariant price ratio), "
                            "but its 1-day rank autocorrelation is slightly negative, causing extreme daily portfolio turnover that erodes "
                            "simplified long-short spread after 20 bps costs."
                        ),
                        "fix_suggestion": "Smooth the intraday VWAP deviation with a 5-day rolling average Mean(($close - $vwap) / $vwap, 5) to slow turnover.",
                    }
                })

            diag_fn = diag_resp_1
        elif idx == 1:
            def diag_resp_2(messages: List[Dict[str, str]]) -> str:
                obs = _extract_observations(messages)
                if len(obs) == 0:
                    return json.dumps({
                        "thought": "Compare RankIC across SH000300 high-vol vs low-vol regimes.",
                        "action": "ic_by_regime",
                        "action_input": {"kind": "vol"},
                    })
                if len(obs) == 1:
                    return json.dumps({
                        "thought": "Check descriptive monthly association with offline PMI series.",
                        "action": "macro_ic_link",
                        "action_input": {"series": "PMI"},
                    })
                if len(obs) == 2:
                    return json.dumps({
                        "thought": "Inspect Mean($amount, 20) trading-value liquidity buckets and library crowding.",
                        "action": "ic_by_liquidity",
                        "action_input": {"n": 5},
                    })
                r_obs, m_obs, l_obs = obs[0], obs[1], obs[2]
                return json.dumps({
                    "final": {
                        "decay_type": "regime",
                        "evidence": [
                            {"tool": "ic_by_regime", "key_numbers": f"benchmark={r_obs['benchmark']}, high_vol={r_obs['by_state']['high_vol']}, low_vol={r_obs['by_state']['low_vol']}"},
                            {"tool": "macro_ic_link", "key_numbers": f"series={m_obs['series']}, corr={m_obs['corr_monthly_ic_vs_macro']}, months={m_obs['months']}, ic_high={m_obs['ic_when_macro_high']}, ic_low={m_obs['ic_when_macro_low']}"},
                            {"tool": "ic_by_liquidity", "key_numbers": f"Q1={l_obs['rank_ic_by_liquidity_bucket']['Q1(least liquid)']}, Q5={l_obs['rank_ic_by_liquidity_bucket']['Q5(most liquid)']}"},
                        ],
                        "narrative": (
                            "Abnormal 5d/60d volume surge shows state-dependent variation across SH000300 volatility regimes "
                            "and descriptive co-movement with monthly PMI (ex-post association, not causal proof). Switching "
                            "to trading-value $amount ratio modulated by 20-day return volatility provides an observable DSL state proxy."
                        ),
                        "fix_suggestion": "Use Mean($amount, 5) / (Mean($amount, 60) + 1e-12) multiplied by Std($close / Ref($close, 1), 20) within AST depth <= 6.",
                    }
                })

            diag_fn = diag_resp_2
        else:
            def diag_resp_3(messages: List[Dict[str, str]]) -> str:
                obs = _extract_observations(messages)
                if len(obs) == 0:
                    return json.dumps({
                        "thought": "Check library redundancy since report shows max_corr_lib > 0.90.",
                        "action": "crowding",
                        "action_input": {},
                    })
                if len(obs) == 1:
                    return json.dumps({
                        "thought": "Check long-run rolling IC trend across 2012-2021.",
                        "action": "rolling_ic_trend",
                        "action_input": {"window": 120},
                    })
                cr_obs, tr_obs = obs[0], obs[1]
                top0 = cr_obs["top_correlated"][0]
                return json.dumps({
                    "final": {
                        "decay_type": "crowding",
                        "evidence": [
                            {"tool": "crowding", "key_numbers": f"top_fid={top0['fid']}, corr={top0['corr']}, max_abs_corr={cr_obs['max_abs_corr']}"},
                            {"tool": "rolling_ic_trend", "key_numbers": f"slope_per_year={tr_obs['slope_per_year']}, t_indicative={tr_obs['t_indicative']}"},
                        ],
                        "narrative": (
                            "20-day close-to-close volatility is nearly collinear with existing library factor lib_vol10 "
                            "(violating both policy 0.70 and kernel 0.90 redundancy bounds). Shifting to intraday high-low "
                            "range dispersion explores a less redundant microstructure volatility channel."
                        ),
                        "fix_suggestion": "Switch from close-return volatility to intraday amplitude volatility -1 * Std(($high - $low) / ($close + 1e-12), 20).",
                    }
                })

            diag_fn = diag_resp_3

        fixed_expr = spec["fixed_repair_expr"]
        backend = MockBackend(
            responders={
                "diagnostician": diag_fn,
                "engineer": lambda _msgs, e=fixed_expr: json.dumps({"expression": e, "explanation": "mock_fixed_repair"}),
            }
        )
        llm = LLMClient(
            backend=backend,
            model="mock-t03",
            cache_path=run_dir / f"llm_cache_{spec['case_id']}.jsonl",
            ledger=None,
            tracer=tracer,
            temperature=0.0,
            max_tokens=800,
        )
        diag_agent = Diagnostician(llm, tracer)
        eng_agent = Engineer(llm, tracer)

        with _NoNetworkGuard():
            diag = diag_agent.diagnose(genome, rep_before, ctx, f"t03/{spec['case_id']}/diag", max_steps=3)
            hints = repair_fn(diag.to_dict())
            expr_after, dsl_errs = eng_agent.implement(
                genome,
                cfg,
                {"hypothesis": card.hypothesis, "expected_sign": card.expected_sign},
                f"t03/{spec['case_id']}/repair",
                repair={"expression": card.expression, "diagnosis": diag.to_dict(), "hints": hints},
            )
            assert expr_after == fixed_expr and not dsl_errs, f"Repair DSL failed: {dsl_errs}"
            card_after = FactorCard(
                fid=card.fid + "+fix",
                hypothesis=card.hypothesis,
                mechanism=card.mechanism,
                expression=expr_after,
                expected_sign=card.expected_sign,
                parent_fid=card.fid,
            )
            rep_after = ev.evaluate(card_after, REFERENCE_LIBRARY)

        adm_before = admit_fn(rep_before.to_dict(), {}, card.to_dict())
        adm_after = admit_fn(rep_after.to_dict(), {}, card_after.to_dict())
        improved_valid_ic = abs(rep_after.rank_ic_valid) > abs(rep_before.rank_ic_valid)

        trajectories.append({
            "verification_mode": "mock_backend_workflow_only (0 LLM API calls, not autonomous LLM discovery)",
            "case_id": spec["case_id"],
            "before_expression": card.expression,
            "after_expression": card_after.expression,
            "before_metrics": {
                "rank_ic_train": round(rep_before.rank_ic_train, 4),
                "rank_ic_valid": round(rep_before.rank_ic_valid, 4),
                "rank_icir_valid": round(rep_before.rank_icir_valid, 4),
                "autocorr_1d": round(rep_before.autocorr_1d, 4),
                "max_corr_lib": round(rep_before.max_corr_lib, 4),
                "ast_depth": rep_before.ast_depth,
                "sign_consistent": rep_before.sign_consistent,
                "causality_ok": rep_before.causality_ok,
                "policy_admit": adm_before,
            },
            "diagnosis": diag.to_dict(),
            "repair_hints": hints,
            "after_metrics": {
                "rank_ic_train": round(rep_after.rank_ic_train, 4),
                "rank_ic_valid": round(rep_after.rank_ic_valid, 4),
                "rank_icir_valid": round(rep_after.rank_icir_valid, 4),
                "autocorr_1d": round(rep_after.autocorr_1d, 4),
                "max_corr_lib": round(rep_after.max_corr_lib, 4),
                "ast_depth": rep_after.ast_depth,
                "sign_consistent": rep_after.sign_consistent,
                "causality_ok": rep_after.causality_ok,
                "policy_admit": adm_after,
            },
            "valid_abs_rank_ic_improved": improved_valid_ic,
            "mechanism_note": spec["mechanism_note"],
        })

    summary_path = run_dir / "summary.json"
    summary_path.write_text(json.dumps(trajectories, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"run_dir": str(run_dir), "summary_path": str(summary_path), "trajectories": trajectories}


def main() -> None:
    ap = argparse.ArgumentParser(description="Verify 8 diagnosis tools, SH000300 benchmark, embargo & Mock ReAct/Repair.")
    ap.add_argument("--config", default="configs/base.yaml")
    ap.add_argument("--cold-bench", action="store_true", help="Include isolated cold-cache & provider-boundary probe")
    ap.add_argument("--out-dir", default="runs/t03_tools_sanity", help="Isolated output directory for sanity_summary.json")
    ap.add_argument(
        "--repair-out-dir",
        default=None,
        help="Isolated output directory for mock ReAct repair trace/summary (defaults to <out-dir>/mock_react_repair when --out-dir is non-default)",
    )
    args = ap.parse_args()

    cfg = load_config(args.config)
    data = DataAccess(cfg, AccessLevel.INNER)

    print("=== 1. Permission, SH000300 Benchmark & Embargo Horizon Verification (INNER only) ===")
    perm = _verify_permissions_and_boundaries(cfg, data)
    print(f"  Pre-read rejected segments : {perm['rejected_segments_pre_read']}")
    print(f"  Reject GATE/FINAL from_data: GATE={perm['reject_from_data_gate']} FINAL={perm['reject_from_data_final']}")
    print(f"  Reject negative Ref feature: {perm['reject_negative_ref_in_feature']}")
    for seg, b in perm["benchmark_sh000300"].items():
        print(
            f"  SH000300 [{seg:12s}]: days={b['days']:4d} ({b['start']}..{b['end']}), na={b['na_count']}, "
            f"max_diff_core={b['max_abs_diff_vs_core']:.2e}, max_diff_manual={b['max_abs_diff_vs_manual_sh000300']:.2e}, "
            f"mean_diff_vs_legacy_eqw={b['mean_abs_diff_vs_legacy_constituent_mean']:.6f}"
        )
    for seg, hs in perm["horizon_boundaries"].items():
        summary_h = ", ".join(
            f"h={h}: valid_days={v['valid_days_ge30']}(zero_tail={v['embargo_truncated_zero_days']}, tail2={v['last_2_days_non_nan']})"
            for h, v in hs.items()
        )
        print(f"  Horizons [{seg:12s}]: {summary_h}")

    print("\n=== 2. All 8 Required Tools Verification & Cold / Disk-Warm / Memo-Warm Timings (Factor: rev_5d) ===")
    bench = _probe_cold_sweep_and_timings(cfg, do_cold=args.cold_bench)
    if bench["probed_max_provider_date"] is not None:
        print(
            f"  Low-level Qlib provider probe max date read: {bench['probed_max_provider_date']} "
            f"(< meta_valid start {bench['meta_valid_start']} -> ZERO leakage)"
        )
    for name, _ in REQUIRED_8_CALLS:
        out_d = bench["rev_5d_outputs"][name]
        c_solo = f"{bench['standalone_cold_s'][name]:.3f}s" if name in bench["standalone_cold_s"] else "n/a"
        c_seq = f"{bench['seq_cold_s'][name]:.3f}s" if name in bench["seq_cold_s"] else "n/a"
        dw = bench["disk_warm_s"][name]
        mw = bench["memo_warm_s"][name]
        print(
            f"  [{name:18s}] OK | standalone_cold={c_solo:>7s} | seq_cold={c_seq:>7s} "
            f"| disk_warm={dw:.4f}s | memo_warm={mw:.4f}s | output={json.dumps(out_d, ensure_ascii=False)}"
        )
    slowest_disk = max(bench["disk_warm_s"].items(), key=lambda kv: kv[1])
    print(
        f"  Totals: seq_cold_total={bench['seq_cold_total_s']:.3f}s" if bench["seq_cold_total_s"] is not None else "  Totals: (run with --cold-bench for cold sweep)"
    )
    print(
        f"          disk_warm_total={bench['disk_warm_total_s']:.4f}s (slowest={slowest_disk[0]} {slowest_disk[1]:.4f}s) "
        f"| memo_warm_total={bench['memo_warm_total_s']:.4f}s"
    )
    print(f"  ToolContext pass1 stats: {bench['ctx_stats_pass1']} -> pass2 stats (zero new loads): {bench['ctx_stats_pass2']}")
    print(f"  Self-expression crowding top1: {bench['self_crowding_check']['top_correlated'][0]}")

    print("\n=== 3. MockBackend ReAct -> repair_policy -> Real Qlib Re-Evaluation (0 RMB Workflow Check) ===")
    rep_dir = args.repair_out_dir or (
        "runs/t03_mock_react_repair" if args.out_dir == "runs/t03_tools_sanity" else f"{args.out_dir}/mock_react_repair"
    )
    react_res = _run_mock_react_and_repair(cfg, repair_dir_rel=rep_dir)
    for tr in react_res["trajectories"]:
        b_m, a_m = tr["before_metrics"], tr["after_metrics"]
        tools_used = tr["diagnosis"]["evidence"][-1]["_tool_trace"]
        print(
            f"  [{tr['case_id']}] tools={tools_used} -> decay_type={tr['diagnosis']['decay_type']}\n"
            f"    Before ({tr['before_expression']}): Train_RankIC={b_m['rank_ic_train']:+.4f}, "
            f"Valid_RankIC={b_m['rank_ic_valid']:+.4f}, Valid_RankICIR={b_m['rank_icir_valid']:+.4f}, "
            f"autocorr={b_m['autocorr_1d']:+.4f}, admit={b_m['policy_admit']['admit']} ({b_m['policy_admit']['reason']})\n"
            f"    After  ({tr['after_expression']}): Train_RankIC={a_m['rank_ic_train']:+.4f}, "
            f"Valid_RankIC={a_m['rank_ic_valid']:+.4f}, Valid_RankICIR={a_m['rank_icir_valid']:+.4f}, "
            f"autocorr={a_m['autocorr_1d']:+.4f}, admit={a_m['policy_admit']['admit']} ({a_m['policy_admit']['reason']})\n"
            f"    Valid |RankIC| improved: {tr['valid_abs_rank_ic_improved']}"
        )
    print(f"  Saved trace & summary: {react_res['run_dir']}")

    rss = _rss_mb()
    print(f"\n=== 4. Memory & Cost Summary ===\n  Peak RSS: {rss:.2f} MB | LLM API Calls: 0 | Cost: 0.00 RMB")

    out_dir = resolve_path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    full_artifact = {
        "permissions_and_boundaries": perm,
        "benchmarks": {k: v for k, v in bench.items() if k != "matrix_results"},
        "four_factor_matrix": bench["matrix_results"],
        "mock_react_repair": react_res,
        "peak_rss_mb": round(rss, 2),
        "llm_api_calls": 0,
        "cost_rmb": 0.0,
    }
    (out_dir / "sanity_summary.json").write_text(json.dumps(full_artifact, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
