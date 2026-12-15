"""Dispatch an ablation / baseline config to the right runner (inner-only vs outer RSI).

    python scripts/04_run_ablation.py configs/exp/abl_no_debate.yaml [--mock --synthetic]
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alphagodel.config import load_config  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cfg_path, extra = sys.argv[1], sys.argv[2:]
    mode = load_config(cfg_path)["experiment"].get("mode", "outer")
    script = "02_run_inner.py" if mode == "inner_only" else "03_run_rsi.py"
    sys.exit(subprocess.call([sys.executable, str(ROOT / "scripts" / script), "--config", cfg_path, *extra]))
