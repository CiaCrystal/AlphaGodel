"""Contract and admission policy tests for T02 Milestone 1.

Verifies:
- Data scale contracts & boundary values
- Admission policy threshold (|RankIC_valid| >= 0.02, |RankICIR_valid| >= 0.10)
- Fixed sample assertions for policy and kernel hard bounds
"""
import math
import pytest

from alphagodel.core.admission import hard_bounds
from alphagodel.schemas import FactorReport
from genomes.v0.policies.admission import (
    MIN_ABS_RANK_IC_VALID,
    MIN_ABS_RANK_ICIR_VALID,
    admit,
)


def _base_report_dict(**kwargs):
    rep = {
        "rank_ic_valid": 0.0216,
        "rank_icir_valid": 0.118,
        "sign_consistent": True,
        "max_corr_lib": 0.1,
        "ast_depth": 3,
        "error": None,
    }
    rep.update(kwargs)
    return rep


def _base_factor_report(**kwargs):
    rep = FactorReport(
        fid="f_test",
        rank_ic_valid=0.0216,
        rank_icir_valid=0.118,
        sign_consistent=True,
        max_corr_lib=0.1,
        ast_depth=3,
        causality_ok=True,
    )
    for k, v in kwargs.items():
        setattr(rep, k, v)
    return rep


def _evaluate_admission_pipeline(report_obj: FactorReport, library_size: int, cfg: dict):
    """Simulates the 2-step admission in inner_loop.py."""
    dec = admit(report_obj.to_dict(), {}, {})
    ok, reason = bool(dec.get("admit")), str(dec.get("reason", ""))
    if ok:
        ok, reason = hard_bounds(report_obj, library_size, cfg)
    return ok, reason


def test_admission_policy_constants():
    assert MIN_ABS_RANK_IC_VALID == 0.02
    assert MIN_ABS_RANK_ICIR_VALID == 0.10


def test_fixed_sample_pass():
    # (RankIC=0.0216, RankICIR=0.118) -> PASS
    rep = _base_report_dict(rank_ic_valid=0.0216, rank_icir_valid=0.118)
    res = admit(rep, {}, {})
    assert res["admit"] is True
    assert res["reason"] == "passed"


def test_fixed_sample_reject_by_ir():
    # (RankIC=0.0216, RankICIR=0.09) -> REJECT by IR
    rep = _base_report_dict(rank_ic_valid=0.0216, rank_icir_valid=0.09)
    res = admit(rep, {}, {})
    assert res["admit"] is False
    assert res["reason"] == "unstable IC (low ICIR) on Factor-Valid"


def test_fixed_sample_reject_by_rank_ic():
    # (RankIC=0.015, RankICIR=0.118) -> REJECT by RankIC
    rep = _base_report_dict(rank_ic_valid=0.015, rank_icir_valid=0.118)
    res = admit(rep, {}, {})
    assert res["admit"] is False
    assert res["reason"] == "weak RankIC on Factor-Valid"


def test_fixed_sample_reject_by_policy_redundancy():
    # (max_corr_lib=0.75) -> REJECT by policy redundancy (threshold is 0.70)
    rep = _base_report_dict(max_corr_lib=0.75)
    res = admit(rep, {}, {})
    assert res["admit"] is False
    assert res["reason"] == "redundant with library"


def test_fixed_sample_blocked_by_kernel_causality():
    # (causality_ok=False) -> BLOCKED by kernel hard_bounds
    cfg = {"admission_hard_bounds": {"require_causality": True}}
    rep_obj = _base_factor_report(causality_ok=False)
    # Policy passes on report dict
    res = admit(rep_obj.to_dict(), {}, {})
    assert res["admit"] is True
    # But kernel hard_bounds blocks
    ok, reason = hard_bounds(rep_obj, 10, cfg)
    assert ok is False
    assert reason == "kernel: failed causality / look-ahead check"

    # End-to-end pipeline check
    pipe_ok, pipe_reason = _evaluate_admission_pipeline(rep_obj, 10, cfg)
    assert pipe_ok is False
    assert pipe_reason == "kernel: failed causality / look-ahead check"


def test_fixed_sample_blocked_by_kernel_hard_corr():
    # (max_corr_lib=0.95) -> BLOCKED by kernel hard_bounds (> 0.90)
    cfg = {"admission_hard_bounds": {"max_corr_lib": 0.90}}
    rep_obj = _base_factor_report(max_corr_lib=0.95)
    # Kernel hard_bounds directly blocks
    ok, reason = hard_bounds(rep_obj, 10, cfg)
    assert ok is False
    assert reason == "kernel: max_corr_lib above hard bound"

    # In end-to-end pipeline, policy rejects first at 0.70
    pipe_ok, pipe_reason = _evaluate_admission_pipeline(rep_obj, 10, cfg)
    assert pipe_ok is False
    assert pipe_reason == "redundant with library"


def test_kernel_hard_bounds_library_size_and_nan():
    cfg = {"admission_hard_bounds": {"max_library_size": 60}}
    # Full library
    rep_obj = _base_factor_report()
    ok, reason = hard_bounds(rep_obj, 60, cfg)
    assert ok is False
    assert reason == "kernel: library full"

    # NaN RankIC
    rep_nan = _base_factor_report(rank_ic_valid=float("nan"))
    ok, reason = hard_bounds(rep_nan, 10, cfg)
    assert ok is False
    assert reason == "kernel: NaN RankIC"


def test_portfolio_manager_validate_order():
    from alphagodel.agents.portfolio_manager import validate_order

    # 1. Empty available factors -> factors=[]
    order_empty = validate_order({"factors": ["f1", "f2"], "rationale": "some rationale"}, [])
    assert order_empty.factors == []
    assert order_empty.rationale == "some rationale"
    assert order_empty.combiner == "linear_icir"
    assert order_empty.topk == 50
    assert order_empty.n_drop == 5
    assert order_empty.max_weight == 0.05

    # 2. Empty obj and empty available -> graceful defaults
    order_none = validate_order({}, [])
    assert order_none.factors == []
    assert "Empty factor library" in order_none.rationale

    # 3. Available factors filtered properly
    order_filtered = validate_order({"factors": ["f1", "f3"], "topk": 80, "n_drop": 8}, ["f1", "f2"])
    assert order_filtered.factors == ["f1"]
    assert order_filtered.topk == 80
    assert order_filtered.n_drop == 8

    # 4. Unknown factors fallback to available
    order_fallback = validate_order({"factors": ["unknown_fid"]}, ["f1", "f2"])
    assert order_fallback.factors == ["f1", "f2"]


def test_portfolio_manager_empty_library_decide(tmp_path):
    from alphagodel.agents.portfolio_manager import PortfolioManager
    from alphagodel.core.llm import LLMClient
    from alphagodel.core.mock_llm import MockBackend

    client = LLMClient(MockBackend(), "mock", tmp_path / "cache.jsonl")
    pm = PortfolioManager(client)

    # Empty library stats
    order = pm.decide([], call_tag="test/pm")
    assert order.factors == []
    assert order.combiner == "linear_icir"
    assert order.topk == 50
    assert order.n_drop == 5

    # Failing client on empty library should also be caught gracefully
    failing_client = LLMClient(None, "mock", tmp_path / "failing_cache.jsonl")
    pm_fail = PortfolioManager(failing_client)
    order_fail = pm_fail.decide([], call_tag="test/pm_fail")
    assert order_fail.factors == []
    assert "Empty factor library" in order_fail.rationale
