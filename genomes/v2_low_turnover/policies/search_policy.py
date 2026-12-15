"""Search policy (genome slot): mechanism-balanced, low-turnover, long-only exploration.

Contract:
    plan(state: dict) -> dict
returns {"mode": "explore|refine|combine", "direction": str, "target_fids": [str], "note": str}
Only these imports are allowed: math, random, statistics, typing, collections, itertools, functools, re.
"""
import random

# (mechanism, low-turnover A-share CSI300 direction)
MECHANISM_DIRECTIONS = [
    ("risk_premium", "low-volatility / downside-stability premium: 20-60d smoothed return volatility or intraday range stability (high autocorr >= 0.70)"),
    ("risk_premium", "return skewness and tail-risk discount smoothed over 15-30d (penalize positive lottery skewness, reward steady low-tail names)"),
    ("liquidity", "medium-horizon abnormal volume contraction or volume-stability ratio (10d vs 60d volume/amount, high autocorr >= 0.75)"),
    ("liquidity", "smoothed Amihud-style illiquidity or dollar-volume trend (20d Mean of |return| / ($amount + 1e-12) or amount CV)"),
    ("microstructure", "smoothed intraday accumulation / close-vs-VWAP buying pressure (EMA or Mean over 10-20d, NOT raw 1-day CLV)"),
    ("microstructure", "smoothed overnight-vs-intraday return decomposition over 10-20d (A-share T+1 open-to-close vs close-to-open drift)"),
    ("information_diffusion", "trend quality and consistency: 20-60d price Slope normalized by $close modulated by Rsquare or low-noise drift"),
    ("information_diffusion", "smoothed price-volume correlation / divergence over 20-40d (low correlation between daily returns and volume predicts persistent gains)"),
    ("information_diffusion", "anchoring and 20-60d price-channel position (distance to rolling 60d high/low with volume confirmation)"),
    ("behavioral", "smoothed 5-20d short-term reversal conditioned on medium-term volume regime (MUST smooth with Mean/EMA so autocorr_1d >= 0.60)"),
    ("behavioral", "smoothed lottery / MAX return discount over 20d (EMA of rolling max return or upper quantile return)"),
    ("liquidity", "volume volatility / attention stability (20d Std($volume) / Mean($volume) interacting with smooth price trend)"),
]

P_REFINE = 0.20
P_COMBINE = 0.12


def plan(state):
    rng = random.Random(int(state.get("seed", 0)) * 1000 + int(state.get("round", 0)))
    lib = state.get("library", {})
    top_entries = lib.get("top", [])
    lib_fids = set(t.get("fid") for t in top_entries if t.get("fid"))
    decaying = [
        d for d in state.get("decaying", [])
        if d.get("decay_type") not in ("healthy", "no_signal")
        and (not lib_fids or d.get("fid") in lib_fids)
    ]
    u = rng.random()
    if decaying and u < P_REFINE:
        target = decaying[rng.randrange(len(decaying))]
        return {
            "mode": "refine",
            "direction": "",
            "target_fids": [target["fid"]],
            "note": "repair decaying factor while maintaining autocorr_1d >= 0.50: " + str(target.get("decay_type")),
        }
    if lib.get("size", 0) >= 3 and u < P_REFINE + P_COMBINE:
        top = [t["fid"] for t in top_entries[:6]]
        pair = rng.sample(top, 2) if len(top) >= 2 else top
        return {
            "mode": "combine",
            "direction": "",
            "target_fids": pair,
            "note": "combine two orthogonal library ideas into one low-turnover (autocorr_1d >= 0.50) long-only signal",
        }

    # Mechanism-balanced exploration: prioritize under-represented mechanisms in library
    mech_counts = lib.get("mechanism_counts", {}) or {}
    recent = " ".join(str(r.get("plan", {}).get("direction", "")) for r in state.get("recent_rounds", [])[:6])
    min_count = min(int(mech_counts.get(m, 0)) for m, _ in MECHANISM_DIRECTIONS)
    under = [(m, d) for m, d in MECHANISM_DIRECTIONS if int(mech_counts.get(m, 0)) <= min_count]
    fresh = [(m, d) for m, d in under if d not in recent]
    if not fresh:
        fresh = [(m, d) for m, d in MECHANISM_DIRECTIONS if d not in recent] or MECHANISM_DIRECTIONS
    mech, direction = fresh[rng.randrange(len(fresh))]
    return {
        "mode": "explore",
        "direction": direction,
        "target_fids": [],
        "note": "target under-represented mechanism=" + mech + " with low turnover (autocorr_1d >= 0.50) and Top-50 long-only focus",
    }
