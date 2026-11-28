"""P1/P3, W2: derive the equal-round B3 artifacts from the first 60 completed B2 rounds."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import resolve_path
from alphagodel.core.integrity import sha256_file
from alphagodel.core.tracelog import write_json_atomic, write_text_atomic
from alphagodel.library import FactorLibrary
from alphagodel.meta.stats import summarize_rounds
from alphagodel.runtime import prepare_run_dir
from alphagodel.schemas import InnerRunResult

B3_ROUNDS = 12 * 5


def export_b3(source: Path, out: Path) -> dict:
    source_manifest = source / "run_manifest.json"
    manifest = json.loads(source_manifest.read_text(encoding="utf-8"))
    exp = manifest["config_resolved"]["experiment"]["name"]
    if manifest["mode"] != "inner_only" or exp != "baseline_fixed_v0" or manifest["initial_state"]["library_size"]:
        raise ValueError("B3 requires the fixed-v0 inner baseline with an empty initial library")
    inner = json.loads((source / "inner_result.json").read_text(encoding="utf-8"))["result"]
    rounds = inner["rounds"][:B3_ROUNDS]
    if [r["round_idx"] for r in rounds] != list(range(B3_ROUNDS)):
        raise ValueError(f"B2 completed {len(rounds)} of the required {B3_ROUNDS} contiguous prefix rounds")
    b2 = FactorLibrary.load(source / "library.json")
    prefix_fids = [r["fid"] for r in rounds if r["admitted"]]
    if len(set(prefix_fids)) != len(prefix_fids) or any(fid not in b2.entries for fid in prefix_fids):
        raise ValueError("B2 admissions do not reconcile with its saved library")
    library = FactorLibrary({fid: b2.entries[fid] for fid in prefix_fids})
    entries = list(library.entries.values())
    stats = summarize_rounds(rounds, [entry.report.to_dict() for entry in entries])
    prepare_run_dir(out)
    library.save(out / "library.json")
    res = InnerRunResult(inner["genome_version"], [e.card.to_dict() for e in entries], rounds)
    write_json_atomic(out / "inner_result.json", {
        "result": res.to_dict(), "stats": stats, "stop": {"status": "equal_round_prefix", "reason": None},
    })
    tag_pattern = re.compile(rf"^{re.escape(exp)}/inner/r(\d+)(?:/|$)")
    hashes = {}
    for name in ("llm_cache.jsonl", "trace.jsonl"):
        input_path = source / name
        lines = []
        for line in input_path.read_text(encoding="utf-8").splitlines():
            match = tag_pattern.match(json.loads(line).get("tag", ""))
            if match and int(match[1]) < B3_ROUNDS:
                lines.append(line + "\n")
        write_text_atomic(out / name, "".join(lines))
        hashes[name] = sha256_file(input_path)
    manifest["mode"] = "derived_inner_prefix"
    manifest["derivation"] = {
        "rounds": B3_ROUNDS, "source_run": str(source), "source_manifest_sha256": sha256_file(source_manifest),
        "source_hashes": {name: sha256_file(source / name) for name in ("library.json", "inner_result.json")} | hashes,
        "export_paid_calls": 0, "export_spent_rmb": 0.0,
    }
    write_json_atomic(out / "run_manifest.json", manifest)
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", required=True, help="B2 run directory")
    ap.add_argument("--out", required=True, help="fresh B3 run directory")
    args = ap.parse_args()
    print(json.dumps(export_b3(resolve_path(args.source), resolve_path(args.out)), ensure_ascii=False))


if __name__ == "__main__":
    main()
