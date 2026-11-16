"""Repair policy (genome slot): decay type -> concrete, AST-depth-safe repair hints for the Factor Engineer.

Contract:
    repair_hints(diagnosis: dict) -> list[str]
diagnosis = Diagnosis dict {"decay_type", "evidence", "narrative", "fix_suggestion"}
Return [] to skip repair.

Owner: P4. Status: Implemented and verified against Genome AST whitelist & depth<=6 DSL limits.
"""

HINTS = {
    "structural": [
        "Replace raw price/volume levels with scale-invariant ratios (e.g. $close / Mean($close, 20) or Mean($amount, 5) / (Mean($amount, 60) + 1e-12)) and keep AST depth <= 6.",
        "Adjust the look-back window (e.g. 20 -> 10 or 5) without nesting rolling operators inside rolling operators.",
    ],
    "regime": [
        "Modulate or divide the core signal by a compact observable market/stock volatility proxy such as Std($close / Ref($close, 1), 20) + 1e-12 (depth 4; do NOT reference external macro names in DSL).",
        "Gate with a shallow If(...) on return/amount state while keeping total AST depth <= 6 (remember every + - * / adds 1 AST level).",
    ],
    "crowding": [
        "Switch to an orthogonal information channel (e.g. intraday ($close - $vwap) / $vwap, range ($high - $low) / $close, or $amount dynamics) or apply single-layer Resi(..., 20) within AST depth <= 6.",
    ],
    "turnover_cost": [
        "Lengthen the main rolling window (e.g. 5 -> 15 or 10 -> 20) instead of wrapping an already deep expression in extra nested Mean/EMA calls (stay <= AST depth 6).",
        "If AST depth <= 5, smooth with EMA(..., 10) or Mean(..., 5) to raise rank autocorrelation and reduce turnover.",
    ],
    "liquidity_concentrated": [
        "Weight or filter using scale-invariant trading value ratios such as Mean($amount, 5) / (Mean($amount, 20) + 1e-12); NEVER use $amount / $close or raw $volume as float turnover.",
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
