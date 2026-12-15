"""Write the SHA-256 manifest of protected kernel files (run after any intentional kernel change).

    python scripts/build_manifest.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.core.integrity import write_manifest  # noqa: E402

if __name__ == "__main__":
    cfg = load_config("configs/base.yaml")
    path = resolve_path(cfg["audit"]["manifest_path"])
    m = write_manifest(path)
    print(f"wrote {len(m)} entries -> {path}")
