import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alphagodel.config import load_config  # noqa: E402


@pytest.fixture
def cfg(tmp_path):
    c = load_config(ROOT / "configs" / "base.yaml")
    c["project"]["runs_dir"] = str(tmp_path / "runs")
    c["experiment"] = {"name": "test", "budget_key": "dev"}
    return c


@pytest.fixture
def v0_dir():
    return ROOT / "genomes" / "v0"


@pytest.fixture
def mock_llm(tmp_path, cfg):
    from alphagodel.core.llm import build_client

    return build_client(cfg, tmp_path / "cache.jsonl", None, None, mock=True)
