"""Repair policy (genome slot): decay type -> concrete, AST-depth-safe, low-turnover repair hints.

Contract:
    repair_hints(diagnosis: dict) -> list[str]
diagnosis = Diagnosis dict {"decay_type", "evidence", "narrative", "fix_suggestion"}
Return [] to skip repair.
"""

HINTS = {
    "structural": [
        "Replace raw price/volume levels with scale-invariant ratios (e.g. $close / Mean($close, 20) or Mean($amount, 10) / (Mean($amount, 60) + 1e-12)) and keep AST depth <= 6.",
        "Use medium-horizon windows (10, 20, or 40 days) so 1-day rank autocorrelation stays >= 0.50 without nesting rolling operators.",
    ],
    "regime": [
        "Modulate or divide the core signal by a smooth observable volatility proxy such as Std($close / Ref($close, 1), 20) + 1e-12 (depth 4; do NOT reference external macro names in DSL).",
        "Gate with a shallow If(...) on medium-horizon return/amount state while keeping total AST depth <= 6 and autocorr_1d >= 0.50.",
    ],
    "crowding": [
        "Switch to an orthogonal low-turnover mechanism (e.g. smoothed intraday EMA(($close - $vwap)/($high - $low + 1e-12), 10), 20d price-volume Corr, 20d range volatility, or 10d/60d $amount dynamics) within AST depth <= 6.",
    ],
    "turnover_cost": [
        "MANDATORY LOW-TURNOVER FIX (target autocorr_1d >= 0.50): lengthen the rolling window (e.g. 1d -> 10d, 5d -> 15d or 20d) or replace unsmoothed single-bar ratios with Mean(..., 10) / EMA(..., 10) while staying <= AST depth 6.",
        "If AST depth <= 5, wrap the noisy component in EMA(..., 10) or Mean(..., 10) to eliminate daily churn and cut A-share 20bp round-trip costs.",
    ],
    "liquidity_concentrated": [
        "Weight or filter using smooth scale-invariant trading value ratios such as Mean($amount, 10) / (Mean($amount, 60) + 1e-12); NEVER use $amount / $close or raw $volume as float turnover.",
    ],
}


def repair_hints(diagnosis):
    kind = diagnosis.get("decay_type", "healthy")
    if kind in ("healthy", "no_signal"):
        return []
    hints = list(HINTS.get(kind, []))
    fix = diagnosis.get("fix_suggestion")
    if fix:
        hints.insert(0, "Diagnostician suggestion: " + str(fix))
    return hints[:3]
