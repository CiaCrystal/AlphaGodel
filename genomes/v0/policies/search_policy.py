"""Search policy (genome slot, editable by the Meta-Agent).

Contract:
    plan(state: dict) -> dict
state = {
    "round": int,                      # global round index
    "seed": int,                       # shared seed for paired runs (champion & candidate see the same seed)
    "library": {"size": int, "top": [...], "mechanism_counts": {...}},
    "recent_rounds": [RoundLog dicts], # most recent first, at most 10
    "decaying": [{"fid": str, "decay_type": str, "rank_ic_valid": float}],
}
returns {"mode": "explore|refine|combine", "direction": str, "target_fids": [str], "note": str}
Only these imports are allowed: math, random, statistics, typing, collections, itertools, functools, re.
"""
import random

DIRECTIONS = [
    "short-term reversal conditioned on volume (retail overreaction)",
    "overnight vs intraday return decomposition ($open vs previous $close)",
    "lottery / MAX effect: extreme daily returns attract retail and predict low future returns",
    "illiquidity premium (Amihud-style |return| / $amount)",
    "price-volume divergence: price up on falling volume",
    "VWAP deviation: close relative to $vwap as intraday buying/selling pressure",
    "high-low range and intraday volatility asymmetry",
    "trend quality: slope and R-squared of price over a window",
    "abnormal volume shocks relative to long-run average",
    "proximity to recent high/low (anchoring)",
    "volatility of volume (attention instability)",
    "return skewness and downside risk",
]

P_REFINE = 0.35
P_COMBINE = 0.10


def plan(state):
    rng = random.Random(int(state.get("seed", 0)) * 1000 + int(state.get("round", 0)))
    lib = state.get("library", {})
    decaying = [d for d in state.get("decaying", []) if d.get("decay_type") not in ("healthy", "no_signal")]
    u = rng.random()
    if decaying and u < P_REFINE:
        target = decaying[rng.randrange(len(decaying))]
        return {"mode": "refine", "direction": "", "target_fids": [target["fid"]],
                "note": "repair a factor with diagnosed decay type " + str(target.get("decay_type"))}
    if lib.get("size", 0) >= 4 and u < P_REFINE + P_COMBINE:
        top = [t["fid"] for t in lib.get("top", [])[:6]]
        pair = rng.sample(top, 2) if len(top) >= 2 else top
        return {"mode": "combine", "direction": "", "target_fids": pair,
                "note": "combine two library ideas into one orthogonal signal"}
    # explore: prefer directions whose mechanism is under-represented
    recent = " ".join(str(r.get("plan", {}).get("direction", "")) for r in state.get("recent_rounds", []))
    fresh = [d for d in DIRECTIONS if d not in recent] or DIRECTIONS
    return {"mode": "explore", "direction": fresh[rng.randrange(len(fresh))], "target_fids": [], "note": ""}
