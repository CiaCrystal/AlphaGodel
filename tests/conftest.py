import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alphagodel.config import load_config, resolve_path  # noqa: E402


@pytest.fixture
def cfg(tmp_path):
    c = load_config(ROOT / "configs" / "base.yaml")
    c["project"]["runs_dir"] = str(tmp_path / "runs")
    c["data"]["provider_uri"] = str(tmp_path / "provider")
    c["data"]["cache_dir"] = str(tmp_path / "features")
    c["experiment"] = {"name": "test", "budget_key": "dev"}
    return c


@pytest.fixture(scope="module")
def real_cfg():
    """Load the local dataset configuration only for explicit Qlib integration tests."""
    pytest.importorskip("qlib")
    c = load_config(ROOT / "configs" / "base.yaml")
    if not resolve_path(c["data"]["provider_uri"]).is_dir():
        pytest.skip("Qlib provider directory is missing")
    return c


@pytest.fixture
def v0_dir():
    return ROOT / "genomes" / "v0"


@pytest.fixture
def mock_llm(tmp_path, cfg):
    from alphagodel.core.llm import build_client

    return build_client(cfg, tmp_path / "cache.jsonl", None, None, mock=True)
