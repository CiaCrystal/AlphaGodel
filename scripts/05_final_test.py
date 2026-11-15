"""LOCKBOX: final test on 2024-01 .. 2026-09 (Test-A / Test-B), run ONCE after the `freeze` git tag.

    python scripts/05_final_test.py --runs main_rsi baseline_fixed_v0 ...

Writes runs/FINAL_TEST.lock; a second execution aborts unless --force-with-disclosure "<reason>" is given
(the reason is appended to the lock file and MUST be disclosed in the report).

Steps (owner P2, with P5):
  1. Portfolio Manager agent -> PortfolioOrder for each run's final library (Factor-Train/Valid stats only).
  2. Fit combiner on factor_train (+ early stop on factor_valid), predict on final_test.
  3. Qlib backtest on test_a, test_b, full final_test; CSI500 robustness; cost x2; topk in {30, 50}.
  4. Save tables to runs/final/ (consumed by scripts/06_make_figures.py).
"""
import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import load_config, resolve_path  # noqa: E402

LOCK = resolve_path("runs/FINAL_TEST.lock")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/base.yaml")
    ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--force-with-disclosure", default=None)
    args = ap.parse_args()
    if LOCK.exists() and not args.force_with_disclosure:
        sys.exit(f"Final test already executed (see {LOCK}). Re-running requires --force-with-disclosure.")
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now().isoformat()} runs={args.runs} reason={args.force_with_disclosure or 'first run'}\n")
    cfg = load_config(args.config)
    raise NotImplementedError("TODO(P2/P5, W3): implement steps 1-4 described in the module docstring")


if __name__ == "__main__":
    main()
