"""Smoke & integration tests against the real local Qlib dataset.

Skipped automatically when pyqlib or data/qlib_data/cn_data is missing.
"""
import copy

import numpy as np
import pandas as pd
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
    from alphagodel.core.data import SEGMENT_ORDER, AccessLevel, DataAccess, check_no_overlap

    d = DataAccess(copy.deepcopy(real_cfg), AccessLevel.FINAL)
    segs = d.segments()
    raw = real_cfg["data"]["segments"]
    assert segs["factor_train"][0] == raw["factor_train"][0]
    for name in ("factor_valid", "meta_valid", "final_test"):
        assert segs[name][0] > raw[name][0], f"embargo not applied to {name}"
    assert segs["test_a"][0] == segs["final_test"][0]
    check_no_overlap({k: segs[k] for k in SEGMENT_ORDER})


def test_load_small_panel_and_cache(real_cfg, tmp_path):
    from alphagodel.core.data import AccessLevel, DataAccess

    c = copy.deepcopy(real_cfg)
    c["data"]["cache_dir"] = str(tmp_path / "features")
    d = DataAccess(c, AccessLevel.INNER)
    exprs = {"c": "$close", "m": "Mean($close, 5) / $close - 1"}
    df1 = d.load_range(exprs, "2019-11-01", "2019-12-31")
    assert list(df1.index.names) == ["datetime", "instrument"]
    assert df1.index.is_monotonic_increasing
    assert list(df1.columns) == ["c", "m"]
    assert df1["c"].notna().mean() > 0.9

    # Verify parquet cache hit produces identical DataFrame
    parquets = list((tmp_path / "features").glob("*.parquet"))
    assert len(parquets) == 1
    df2 = d.load_range(exprs, "2019-11-01", "2019-12-31")
    pd.testing.assert_frame_equal(df1, df2)

    # Verify INNER max_visible_date clips queries beyond factor_valid
    df_clipped = d.load_range({"c": "$close"}, "2021-12-20", "2022-02-01")
    assert str(df_clipped.index.get_level_values("datetime").max())[:10] <= "2021-12-31"


def test_dynamic_causality_clean_vs_lookahead(real_cfg, tmp_path):
    from alphagodel.core.causality import check_causality
    from alphagodel.core.data import AccessLevel, DataAccess
    from alphagodel.core.evaluator import Evaluator

    c = copy.deepcopy(real_cfg)
    c["data"]["cache_dir"] = str(tmp_path / "causality_cache")
    data = DataAccess(c, AccessLevel.INNER)
    ev = Evaluator(c, data)

    # 1. Clean backward-looking expression passes Evaluator.causality
    assert ev.causality("-1 * ($close / Ref($close, 5) - 1)") is True

    # 2. Look-ahead expression bypassing DSL static check fails dynamic check_causality
    cal = data.calendar("2019-01-01", "2019-12-31")
    cut, ext, warm = cal[-60], cal[-40], cal[-120]
    ok, max_diff = check_causality(
        lambda end_date: data.load_range({"f": "Ref($close, -1)"}, warm, end_date)["f"],
        cut,
        ext,
    )
    assert ok is False
    assert not np.isfinite(max_diff) or max_diff > 1e-8


def test_meta_scorer_structure_only(real_cfg):
    """Verify MetaScorer output shape/index/types using synthetic double (zero real meta_valid reads)."""
    from alphagodel.core.composite import MetaScorer
    from alphagodel.core.data import AccessLevel
    from alphagodel.synthetic import synthetic_series, _SEG_DATES

    class SyntheticGateDataAccess:
        def __init__(self, cfg):
            self.cfg = cfg
            self.level = AccessLevel.GATE
            self.requested_segments = []

        def load(self, exprs, segment, market=None):
            self.requested_segments.append(segment)
            return pd.DataFrame({k: synthetic_series(v, segment) for k, v in exprs.items()})

        def label(self, segment, market=None):
            return synthetic_series("Ref($close, -2) / Ref($close, -1) - 1", segment)

    c = copy.deepcopy(real_cfg)
    fake_data = SyntheticGateDataAccess(c)
    scorer = MetaScorer(c, fake_data)
    exprs = {
        "f1": "-1 * ($close / Ref($close, 5) - 1)",
        "f2": "-1 * Std($close / Ref($close, 1) - 1, 20)",
        "f3": "-1 * Mean($volume, 5) / (Mean($volume, 60) + 1e-12)",
        "f4": "($close - $vwap) / $vwap",
    }
    ric, ac = scorer.score(exprs)
    assert fake_data.requested_segments == ["factor_train", "meta_valid"]
    assert isinstance(ric, pd.Series)
    assert len(ric) == len(_SEG_DATES["meta_valid"])
    assert ric.index.name == "datetime"
    assert isinstance(ac, float) and np.isfinite(ac)
