"""P5, W2: extract real-run debate, diagnosis/repair and Meta proposal evidence."""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import resolve_path
from alphagodel.core.tracelog import write_json_atomic

ROUND_TAG = re.compile(r"^(.*?/r\d+)(?:/|$)")


def finite(report: dict, key: str) -> float | None:
    value = report.get(key)
    return value if isinstance(value, (int, float)) and math.isfinite(value) else None


def difference(before: dict, after: dict, key: str) -> float | None:
    b, a = finite(before, key), finite(after, key)
    return abs(a) - abs(b) if a is not None and b is not None else None


def extract(trace: list[dict], archive: list[dict]) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    patches: dict[str, dict] = {}
    for record in trace:
        match = ROUND_TAG.match(record.get("tag", ""))
        if match:
            groups[match[1]].append(record)
        if record["event"] == "patch":
            patches[record["version"]] = record
    debates, repairs = [], []
    for tag, events in groups.items():
        by_call = {e["tag"]: e for e in events if e["event"] == "agent_reply"}
        critic = sorted((k, e["output"]) for k, e in by_call.items() if e.get("role") == "critic")
        if critic and (len(critic) > 1 or critic[0][1].get("verdict") != "PASS"):
            debates.append({"tag": tag, "researcher": by_call.get(f"{tag}/researcher", {}).get("output"),
                            "critic": critic, "revisions": [(k, e["output"]) for k, e in by_call.items() if "/revise" in k]})

        prefix = f"{tag}/repair/"
        calls = sorted(k for k in by_call if k.startswith(prefix))
        requests = sorted({e["tag"] for e in events
                           if e["event"] in {"llm_call", "agent_reply"} and e["tag"].startswith(prefix)})
        if not requests:
            continue
        evaluations = [e for e in events if e["event"] == "repair"]
        rep = evaluations[-1] if evaluations else {}
        before, after = rep.get("before", {}), rep.get("after", {})
        decision = next((e["log"] for e in reversed(events) if e["event"] == "round_complete"), {})
        tools = {e["step"]: e for e in events if e["event"] == "tool_call"}
        successful_tools = [e for e in tools.values() if "error" not in e["observation"]]
        d_ic = difference(before, after, "rank_ic_valid")
        d_ir = difference(before, after, "rank_icir_valid")
        legal = bool(after.get("causality_ok") and not after.get("error"))
        diagnoses = [e["output"]["final"] for e in by_call.values()
                     if e.get("role") == "diagnostician" and isinstance(e["output"].get("final"), dict)]
        repairs.append({"tag": tag, "engineer_tags": requests, "usable_engineer_reply_tags": calls,
                        "tools": list(tools.values()),
                        "successful_distinct_tools": len({e["tool"] for e in successful_tools}),
                        "diagnosis": diagnoses[-1] if diagnoses else None,
                        "re_evaluated": bool(rep), "legal": legal, "kept": rep.get("kept", False),
                        "before_expression": rep.get("before_expression"), "after_expression": rep.get("after_expression"),
                        "before": {k: finite(before, k) for k in ("rank_ic_valid", "rank_icir_valid")},
                        "after": {k: finite(after, k) for k in ("rank_ic_valid", "rank_icir_valid")},
                        "delta_abs_rank_ic_valid": d_ic, "delta_abs_rank_icir_valid": d_ir,
                        "repair_admitted": bool(decision.get("admitted") and decision.get("fid") == after.get("fid")),
                        "admission_reason": decision.get("admit_reason")})
    repairs.sort(key=lambda r: (r["repair_admitted"], r["successful_distinct_tools"],
                               r["delta_abs_rank_ic_valid"] or 0.0), reverse=True)
    counts = {"rounds_with_repair_request": len(repairs),
              "rounds_with_repair_reply": sum(bool(r["usable_engineer_reply_tags"]) for r in repairs)}
    for k in ("re_evaluated", "legal", "kept", "repair_admitted"):
        counts[k] = sum(r[k] for r in repairs)
    counts["legal_improved_abs_rank_ic"] = sum(r["legal"] and (r["delta_abs_rank_ic_valid"] or 0) > 0 for r in repairs)
    counts["legal_improved_both"] = sum(
        r["legal"] and (r["delta_abs_rank_ic_valid"] or 0) > 0 and (r["delta_abs_rank_icir_valid"] or 0) > 0
        for r in repairs
    )
    counts["multi_tool_legal_improved_both"] = sum(
        r["successful_distinct_tools"] >= 2 and r["legal"] and (r["delta_abs_rank_ic_valid"] or 0) > 0
        and (r["delta_abs_rank_icir_valid"] or 0) > 0 for r in repairs
    )
    meta = []
    for r in archive:
        if r["version"] in patches and r["status"] in {"invalid", "evaluated"}:
            e = patches[r["version"]]
            meta.append({"tag": f"{e['exp']}/g{r['generation']}/meta", "patch": e["patch"],
                         "gate": {k: (finite(r, k) if k in {"delta_rank_ic_meta", "t_stat", "tau_k"} else r[k])
                                  for k in ("accepted", "status", "t_stat", "tau_k", "delta_rank_ic_meta", "note", "prediction_hit")},
                         "validation_errors": e["problems"]})
    return {"debates": debates, "repairs": repairs, "repair_counts": counts, "meta": meta}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", action="append", required=True, help="real W2 research run directory")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    results = {}
    for directory in args.run:
        run = resolve_path(directory)
        manifest = json.loads((run / "run_manifest.json").read_text(encoding="utf-8"))
        req = manifest["llm_request_contract"]
        if req["mock"] or req["replay"] or manifest["data_identity"].get("mode") == "synthetic":
            raise ValueError(f"Real W2 research traces required: {run}")
        trace = [json.loads(line) for line in (run / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        checkpoint = json.loads((run / "checkpoint.json").read_text(encoding="utf-8"))
        results[run.name] = extract(trace, checkpoint.get("archive", []))
    write_json_atomic(resolve_path(args.out), results)


if __name__ == "__main__":
    main()
