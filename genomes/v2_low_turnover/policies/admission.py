"""Admission policy (genome slot) with low-turnover guardrail.

The kernel applies hard bounds AFTER this (max_corr_lib<=0.9, causality required, library size cap),
so this policy can only be stricter, never looser.

Contract:
    admit(report: dict, library: dict, card: dict) -> {"admit": bool, "reason": str}
report = FactorReport dict (Factor-Train / Factor-Valid metrics only)
"""
MIN_ABS_RANK_IC_VALID = 0.02
MIN_ABS_RANK_ICIR_VALID = 0.10
MIN_ABS_ICIR_VALID = MIN_ABS_RANK_ICIR_VALID  # backward-compatible alias
MIN_AUTOCORR_1D = 0.50
MAX_CORR_LIB = 0.65
MAX_DEPTH = 6


def _bad(x):
    return x is None or x != x


def admit(report, library, card):
    if report.get("error"):
        return {"admit": False, "reason": "evaluation error: " + str(report["error"])[:120]}
    ric = report.get("rank_ic_valid")
    ir = report.get("rank_icir_valid")
    ac = report.get("autocorr_1d")
    if _bad(ric) or abs(ric) < MIN_ABS_RANK_IC_VALID:
        return {"admit": False, "reason": "weak RankIC on Factor-Valid"}
    if _bad(ir) or abs(ir) < MIN_ABS_RANK_ICIR_VALID:
        return {"admit": False, "reason": "unstable IC (low ICIR) on Factor-Valid"}
    if not report.get("sign_consistent", False):
        return {"admit": False, "reason": "sign inconsistent with hypothesis or between train/valid"}
    if _bad(ac) or ac < MIN_AUTOCORR_1D:
        return {"admit": False, "reason": "too high turnover (autocorr_1d < 0.50 on Factor-Valid)"}
    if report.get("max_corr_lib", 0.0) > MAX_CORR_LIB:
        return {"admit": False, "reason": "redundant with library"}
    if report.get("ast_depth", 0) > MAX_DEPTH:
        return {"admit": False, "reason": "too complex"}
    return {"admit": True, "reason": "passed"}
