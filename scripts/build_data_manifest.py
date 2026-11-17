"""Build or verify the cryptographic Qlib dataset snapshot manifest (data/qlib_manifest.json).

Usage:
    python scripts/build_data_manifest.py                # generate/update data/qlib_manifest.json
    python scripts/build_data_manifest.py --verify-only  # offline tamper check against existing manifest
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.core.data import build_qlib_manifest, compute_dataset_snapshot  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="Build or verify cryptographic Qlib dataset manifest.")
    ap.add_argument("--config", default="configs/base.yaml")
    ap.add_argument("--manifest", default="data/qlib_manifest.json")
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()

    cfg = load_config(args.config)
    provider = resolve_path(cfg["data"]["provider_uri"]).resolve()
    manifest_path = resolve_path(args.manifest)

    if args.verify_only:
        if not manifest_path.is_file():
            sys.exit(f"MISSING manifest: {manifest_path}")
        for mkt in ("csi300", "csi500"):
            cdig, cal_dig, const_dig = compute_dataset_snapshot(
                provider, mkt, cfg["data"].get("benchmark", "SH000300"), manifest_path=manifest_path
            )
            print(f"[OK] market={mkt:6s} content_digest={cdig} calendar={cal_dig} constituents={const_dig}")
        return

    man = build_qlib_manifest(provider, markets=("csi300", "csi500"), benchmarks=("SH000300", "SH000905"))
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(man, indent=2, sort_keys=True), encoding="utf-8")
    print(f"Wrote {manifest_path} (dataset_snapshot_id={man['dataset_snapshot_id']})")


if __name__ == "__main__":
    main()
