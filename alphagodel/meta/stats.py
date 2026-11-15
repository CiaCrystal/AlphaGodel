"""Failure-taxonomy statistics of inner runs (what the Meta-Agent sees) + prediction checking."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

DECAY_KEYS = ("structural", "regime", "crowding", "turnover_cost", "liquidity_concentrated", "no_signal", "healthy")


def summarize_rounds(rounds: List[Dict[str, Any]], new_factor_reports: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    n = len(rounds)
    if n == 0:
        return {"rounds": 0}
    critic_rounds = [r for r in rounds if r.get("critic_verdicts")]
    rejected = [r for r in critic_rounds if r["critic_verdicts"][-1] != "PASS"]
    redundant = [r for r in critic_rounds if "redundant" in r.get("critic_issue_tags", [])]
    dsl_err = [r for r in rounds if r.get("dsl_errors")]
    diagnosed = [r for r in rounds if r.get("decay_type")]
    repair_tried = [r for r in rounds if r.get("decay_type") not in (None, "healthy", "no_signal")]
    share = {k: 0.0 for k in DECAY_KEYS}
    for r in diagnosed:
        share[r["decay_type"]] = share.get(r["decay_type"], 0.0) + 1.0 / len(diagnosed)
    admit_reasons: Dict[str, int] = {}
    for r in rounds:
        if not r.get("admitted") and r.get("admit_reason"):
            admit_reasons[r["admit_reason"]] = admit_reasons.get(r["admit_reason"], 0) + 1
    out = {
        "rounds": n,
        "admission_rate": round(sum(1 for r in rounds if r.get("admitted")) / n, 3),
        "critic_reject_rate": round(len(rejected) / max(1, len(critic_rounds)), 3),
        "redundancy_reject_rate": round(len(redundant) / max(1, len(critic_rounds)), 3),
        "dsl_error_rate": round(len(dsl_err) / n, 3),
        "repair_success_rate": round(sum(1 for r in repair_tried if r.get("repaired")) / max(1, len(repair_tried)), 3),
        "decay_type_share": {k: round(v, 3) for k, v in share.items() if v > 0},
        "top_rejection_reasons": dict(sorted(admit_reasons.items(), key=lambda kv: -kv[1])[:4]),
        "plan_modes": _count([r.get("plan", {}).get("mode") for r in rounds]),
    }
    if new_factor_reports:
        vals = [abs(x.get("rank_ic_valid", 0) or 0) for x in new_factor_reports]
        out["mean_rank_ic_valid_new"] = round(sum(vals) / len(vals), 4)
    return out


def check_prediction(prediction: Dict[str, Any], before: Dict[str, Any], after: Dict[str, Any]) -> Optional[bool]:
    """Did the Meta-Agent's falsifiable prediction come true? None if not checkable."""
    metric = str(prediction.get("metric", ""))
    direction = prediction.get("direction")
    if metric.startswith("decay_type_share:"):
        k = metric.split(":", 1)[1]
        b, a = before.get("decay_type_share", {}).get(k, 0.0), after.get("decay_type_share", {}).get(k, 0.0)
    else:
        b, a = before.get(metric), after.get(metric)
    if b is None or a is None or direction not in ("up", "down"):
        return None
    moved = a > b if direction == "up" else a < b
    target = prediction.get("target")
    if isinstance(target, (int, float)):
        moved = moved and (a >= target if direction == "up" else a <= target)
    return bool(moved)


def _count(xs):
    out: Dict[str, int] = {}
    for x in xs:
        out[str(x)] = out.get(str(x), 0) + 1
    return out
