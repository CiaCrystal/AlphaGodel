import pandas as pd
import pytest

from alphagodel.core.data import AccessLevel, DataAccess, SegmentPermissionError, apply_embargo, check_no_overlap


def test_embargo_shifts_all_but_first():
    cal = [f"2020-01-{d:02d}" for d in range(1, 32)]
    segs = {"factor_train": ["2020-01-01", "2020-01-10"], "factor_valid": ["2020-01-11", "2020-01-20"],
            "meta_valid": ["2020-01-21", "2020-01-31"]}
    out = apply_embargo(segs, cal, 3)
    assert out["factor_train"] == ("2020-01-01", "2020-01-10")
    assert out["factor_valid"][0] == "2020-01-14"
    assert out["meta_valid"][0] == "2020-01-24"
    check_no_overlap(out)


def test_overlap_detected():
    with pytest.raises(ValueError):
        check_no_overlap({"factor_train": ("2020-01-01", "2020-02-01"), "factor_valid": ("2020-01-15", "2020-03-01")})


def test_config_segments_are_ordered(cfg):
    s = cfg["data"]["segments"]
    check_no_overlap({k: tuple(v) for k, v in s.items()})


def test_permissions(cfg, monkeypatch):
    """Exercise real embargo and permission checks with an in-memory calendar."""
    def business_days(self, start: str, end: str) -> list[str]:
        return pd.bdate_range(start, end).strftime("%Y-%m-%d").tolist()

    monkeypatch.setattr(DataAccess, "calendar", business_days)
    inner = DataAccess(cfg, AccessLevel.INNER)
    assert inner.segment("factor_valid")[0] > cfg["data"]["segments"]["factor_valid"][0]
    for forbidden in ("meta_valid", "final_test"):
        with pytest.raises(SegmentPermissionError):
            inner.segment(forbidden)
    gate = DataAccess(cfg, AccessLevel.GATE)
    assert gate.segment("meta_valid")
    with pytest.raises(SegmentPermissionError):
        gate.segment("final_test")
    assert inner.max_visible_date() == cfg["data"]["segments"]["factor_valid"][1]
