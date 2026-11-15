"""Repair policy (genome slot): decay type -> concrete repair instructions for the Factor Engineer.

Contract:
    repair_hints(diagnosis: dict) -> list[str]
diagnosis = Diagnosis dict {"decay_type", "evidence", "narrative", "fix_suggestion"}
Return [] to skip repair.
"""
HINTS = {
    "structural": [
        "Use relative rather than absolute quantities (e.g. Rank over a window, or divide by a rolling mean).",
        "Shorten the look-back window so the signal adapts faster.",
    ],
    "regime": [
        "Gate the signal by market state with If(...), e.g. only active when 20-day volatility is high.",
        "Interact the signal with a volatility measure such as Std($close/Ref($close,1)-1, 20).",
    ],
    "crowding": [
        "Residualise against the most correlated library factor idea or switch to a different information source.",
    ],
    "turnover_cost": [
        "Smooth the signal with Mean(..., 5) or EMA(..., 10) to slow it down.",
        "Lengthen the main window.",
    ],
    "liquidity_concentrated": [
        "Scale by liquidity, e.g. multiply by Log(Mean($amount, 20)) or restrict via If on liquidity.",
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
