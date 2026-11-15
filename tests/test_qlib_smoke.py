"""Smoke tests against the real local Qlib dataset. Skipped automatically when pyqlib or data is missing."""
import pytest

from alphagodel.config import resolve_path

qlib = pytest.importorskip("qlib")
pytestmark = pytest.mark.qlib


@pytest.fixture(scope="module")
def real_cfg():
    from alphagodel.config import load_config

    c = load_config("configs/base.yaml")
    if not resolve_path(c["data"]["provider_uri"]).exists():
        pytest.skip("dataset not found at data/qlib_data/cn_data")
    return c


def test_segments_with_embargo(real_cfg):
    from alphagodel.core.data import AccessLevel, DataAccess

    d = DataAccess(real_cfg, AccessLevel.FINAL)
    segs = d.segments()
    assert segs["factor_valid"][0] > real_cfg["data"]["segments"]["factor_valid"][0]   # embargo applied


def test_load_small_panel(real_cfg):
    from alphagodel.core.data import AccessLevel, DataAccess

    real_cfg["data"]["cache_dir"] = "runs/_cache/test_features"
    d = DataAccess(real_cfg, AccessLevel.INNER)
    df = d.load_range({"c": "$close", "m": "Mean($close, 5) / $close - 1"}, "2019-11-01", "2019-12-31")
    assert list(df.index.names) == ["datetime", "instrument"]
    assert df["c"].notna().mean() > 0.9
