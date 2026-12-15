"""Slot selector (META genome slot, editable only on recursion generations).

Contract:
    choose_slot(history: dict) -> str   (must be one of history["allowed_slots"])
history = {
    "generation": int,
    "allow_meta": bool,
    "allowed_slots": [str],
    "stats": {                          # failure taxonomy of the parent's recent inner runs
        "rounds": int, "admission_rate": float, "critic_reject_rate": float,
        "redundancy_reject_rate": float, "dsl_error_rate": float, "repair_success_rate": float,
        "decay_type_share": {type: share},
    },
    "past": [GenomeRecord dicts],       # oldest first
}
"""
RECENT_BLOCK = 2  # do not retry a slot that was rejected in the last N generations


def choose_slot(history):
    allowed = list(history.get("allowed_slots", []))
    past = history.get("past", [])
    if history.get("allow_meta"):
        last_meta = [p.get("slot_changed") for p in past if str(p.get("slot_changed", "")).startswith("meta/")]
        pick = "meta/slot_selector.py" if (last_meta and last_meta[-1] == "meta/meta_reflect.md") else "meta/meta_reflect.md"
        if pick in allowed:
            return pick
    blocked = set(p.get("slot_changed") for p in past[-RECENT_BLOCK:] if not p.get("accepted"))
    s = history.get("stats", {})
    share = s.get("decay_type_share", {})
    ranked = []
    if s.get("dsl_error_rate", 0) > 0.2:
        ranked.append("prompts/engineer.md")
    if s.get("redundancy_reject_rate", 0) > 0.3:
        ranked += ["prompts/researcher.md", "policies/search_policy.py"]
    if s.get("critic_reject_rate", 0) > 0.5:
        ranked.append("prompts/critic.md")
    if share.get("turnover_cost", 0) + share.get("structural", 0) + share.get("regime", 0) > 0.4:
        ranked += ["policies/repair_policy.py", "prompts/diagnostician.md"]
    if s.get("admission_rate", 1) < 0.2:
        ranked += ["policies/admission.py", "prompts/researcher.md"]
    ranked += ["prompts/researcher.md", "policies/search_policy.py", "prompts/critic.md",
               "policies/repair_policy.py", "prompts/engineer.md", "prompts/diagnostician.md", "policies/admission.py"]
    for slot in ranked:
        if slot in allowed and slot not in blocked:
            return slot
    return allowed[0]
