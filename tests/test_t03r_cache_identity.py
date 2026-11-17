"""Regression tests for T03R (R02-04 & R02-05): unified DataIdentity, ToolContext shared cache isolation,
price/constituent binary tamper detection with unchanged calendar, Qlib provider conflict guards,
Evaluator factor+label invalidation, 1000-key FIFO eviction, and causal/embargo read boundaries.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd
import pytest

from alphagodel.config import load_config, resolve_path
from alphagodel.core.data import (
    AccessLevel,
    DataAccess,
    DataIdentityError,
    PreprocessIdentity,
    ProviderConflictError,
    SegmentPermissionError,
    build_qlib_manifest,
    init_qlib,
)
from alphagodel.core.evaluator import Evaluator
from alphagodel.tools.context import ToolContext, clear_shared_cache


def _make_mini_qlib_dataset(
    root: Path,
    price_a: float,
    price_b: float = 5.0,
    include_second_stock_in_csi300: bool = False,
) -> Path:
    """Create a self-contained minimal Qlib binary dataset over 40 business days."""
    (root / "calendars").mkdir(parents=True, exist_ok=True)
    (root / "instruments").mkdir(parents=True, exist_ok=True)
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2020-01-02", periods=40)]
    (root / "calendars" / "day.txt").write_text("\n".join(days) + "\n", encoding="utf-8")

    inst_lines = [f"SH600000\t{days[0]}\t{days[-1]}"]
    if include_second_stock_in_csi300:
        inst_lines.append(f"SH600001\t{days[0]}\t{days[-1]}")
    (root / "instruments" / "csi300.txt").write_text("\n".join(inst_lines) + "\n", encoding="utf-8")
    (root / "instruments" / "all.txt").write_text(
        f"SH600000\t{days[0]}\t{days[-1]}\nSH600001\t{days[0]}\t{days[-1]}\nSH000300\t{days[0]}\t{days[-1]}\n",
        encoding="utf-8",
    )

    for code, base_val in (("sh600000", price_a), ("sh600001", price_b), ("sh000300", 100.0)):
        fdir = root / "features" / code
        fdir.mkdir(parents=True, exist_ok=True)
        vals = np.array([base_val + 0.01 * i for i in range(len(days))], dtype="<f4")
        payload = np.concatenate([np.array([0.0], dtype="<f4"), vals]).tobytes()
        (fdir / "close.day.bin").write_bytes(payload)
    return root


def _mini_cfg(provider_dir: Path, cache_dir: Path, embargo_days: int = 2, train_start_idx: int = 0) -> dict:
    days = [ln.strip() for ln in (provider_dir / "calendars" / "day.txt").read_text(encoding="utf-8").splitlines() if ln.strip()]
    return {
        "project": {"name": "mini", "runs_dir": str(cache_dir.parent), "seed": 1},
        "data": {
            "provider_uri": str(provider_dir),
            "region": "cn",
            "market": "csi300",
            "benchmark": "SH000300",
            "label": "Ref($close, -2) / Ref($close, -1) - 1",
            "embargo_days": embargo_days,
            "segments": {
                "factor_train": [days[train_start_idx], days[14]],
                "factor_valid": [days[15], days[25]],
                "meta_valid": [days[26], days[32]],
                "final_test": [days[33], days[39]],
            },
            "test_subsegments": {},
            "cache_dir": str(cache_dir),
            "kernels": 1,
        },
        "dsl": {"max_depth": 6, "max_window": 250, "min_window": 2, "allow_constant_factor": False},
        "evaluator": {"ic_method": "spearman", "min_stocks_per_day": 1, "winsorize": "mad", "mad_k": 5.0, "zscore": False},
    }


# ------------------------------------------------------------------ R02-04: Duck-typed & real A/B cache isolation
def test_r02_04_duck_typed_fake_providers_never_cross_contaminate_shared_memo(tmp_path):
    """Exact R02-04 counterexample: fake A returns 1.0, fake B returns 9.0 with identical cache_dir/market/snap/preprocess."""
    clear_shared_cache()
    idx = pd.MultiIndex.from_product(
        [pd.bdate_range("2020-01-02", periods=5), ["SH600000", "SH600001"]],
        names=["datetime", "instrument"],
    )

    class FakeProvider:
        def __init__(self, val: float):
            self.level = AccessLevel.INNER
            self.market = "csi300"
            self.cache_dir = tmp_path / "same_cache"
            self.val = val
            self.load_calls = 0
            self.fwd_calls = 0

        def _snapshot_id(self) -> str:
            return "same_calendar_snap"

        def load(self, exprs, seg):
            self.load_calls += 1
            return pd.DataFrame({k: pd.Series(self.val, index=idx) for k in exprs})

        def forward_return(self, h, seg):
            self.fwd_calls += 1
            return pd.Series(self.val * 0.1, index=idx)

        def benchmark_return(self, seg, benchmark=None):
            return pd.Series(0.001 * self.val, index=idx.get_level_values("datetime").unique())

    cfg_a = {"data": {"provider_uri": "fake_A", "benchmark": "SH000300"}, "evaluator": {"winsorize": "none", "zscore": False}}
    cfg_b = {"data": {"provider_uri": "fake_B", "benchmark": "SH000300"}, "evaluator": {"winsorize": "none", "zscore": False}}

    fake_a = FakeProvider(1.0)
    fake_b = FakeProvider(9.0)

    ctx_a = ToolContext.from_data(cfg_a, fake_a, "$close")
    ctx_b = ToolContext.from_data(cfg_b, fake_b, "$close")

    va = float(ctx_a.feature("$close", "factor_valid").iloc[0])
    vb = float(ctx_b.feature("$close", "factor_valid").iloc[0])
    assert va == 1.0 and fake_a.load_calls == 1
    assert vb == 9.0 and fake_b.load_calls == 1, f"Cross-source contamination! vb={vb}, B.load_calls={fake_b.load_calls}"

    fa = float(ctx_a.fwd_return(1, "factor_valid").iloc[0])
    fb = float(ctx_b.fwd_return(1, "factor_valid").iloc[0])
    assert abs(fa - 0.1) < 1e-9 and fake_a.fwd_calls == 1
    assert abs(fb - 0.9) < 1e-9 and fake_b.fwd_calls == 1


@pytest.mark.qlib
def test_r02_04_real_qlib_ab_providers_and_segment_boundaries_isolated(tmp_path):
    """Real Qlib DataAccess A=1.0 vs B=9.0 sharing cache_dir & calendar: B must read 9.0 and count >=1 load."""
    pytest.importorskip("qlib")
    from qlib.data.data import LocalFeatureProvider

    real_base = load_config("configs/base.yaml")
    clear_shared_cache()
    shared_cache = tmp_path / "shared_parquet"
    p_a = _make_mini_qlib_dataset(tmp_path / "prov_a", price_a=1.0)
    p_b = _make_mini_qlib_dataset(tmp_path / "prov_b", price_a=9.0)

    # Identical calendar hash across A and B
    assert (p_a / "calendars" / "day.txt").read_bytes() == (p_b / "calendars" / "day.txt").read_bytes()

    cfg_a = _mini_cfg(p_a, shared_cache, embargo_days=2, train_start_idx=0)
    cfg_b = _mini_cfg(p_b, shared_cache, embargo_days=2, train_start_idx=2)

    da_a = DataAccess(cfg_a, AccessLevel.INNER)
    da_b = DataAccess(cfg_b, AccessLevel.INNER)

    provider_reads: Dict[str, int] = {"count": 0}
    orig_feat = LocalFeatureProvider.feature

    def _counted_feat(self, instrument, field, start_index, end_index, freq):
        provider_reads["count"] += 1
        return orig_feat(self, instrument, field, start_index, end_index, freq)

    LocalFeatureProvider.feature = _counted_feat
    try:
        ctx_a = ToolContext.from_data(cfg_a, da_a, "$close")
        s_a = ctx_a.feature("$close", "factor_train")
        reads_after_a = provider_reads["count"]
        assert reads_after_a >= 1
        assert abs(float(s_a.iloc[0]) - 1.0) < 1e-5

        # Same identity second ToolContext hits _SHARED_MEMO with 0 extra Qlib reads
        ctx_a2 = ToolContext.from_data(cfg_a, da_a, "$close")
        s_a2 = ctx_a2.feature("$close", "factor_train")
        assert provider_reads["count"] == reads_after_a
        pd.testing.assert_series_equal(s_a, s_a2)

        # Different provider B (base=9.0, train_start_idx=2 -> first day value 9.0 + 0.01*2 = 9.02)
        ctx_b = ToolContext.from_data(cfg_b, da_b, "$close")
        s_b = ctx_b.feature("$close", "factor_train")
        assert provider_reads["count"] > reads_after_a
        assert abs(float(s_b.iloc[0]) - 9.02) < 1e-4

        # Same provider A, different segment start / embargo_days MUST also miss _SHARED_MEMO
        cfg_a_shifted = _mini_cfg(p_a, shared_cache, embargo_days=4, train_start_idx=3)
        da_a_shifted = DataAccess(cfg_a_shifted, AccessLevel.INNER)
        ctx_a_shifted = ToolContext.from_data(cfg_a_shifted, da_a_shifted, "$close")
        s_tr_shifted = ctx_a_shifted.feature("$close", "factor_train")
        assert len(s_tr_shifted) < len(s_a)
    finally:
        LocalFeatureProvider.feature = orig_feat
        if resolve_path(real_base["data"]["provider_uri"]).is_dir():
            init_qlib(real_base)


# ------------------------------------------------------------------ R02-05: Price/Constituent edits with unchanged calendar
@pytest.mark.qlib
def test_r02_05_price_and_constituent_edits_with_unchanged_calendar_invalidate_and_manifest_rejects(tmp_path):
    """Modifying close.day.bin (even same size & mtime) or csi300.txt while day.txt is untouched must invalidate cache or reject pre-read."""
    pytest.importorskip("qlib")
    real_base = load_config("configs/base.yaml")
    clear_shared_cache()

    prov = _make_mini_qlib_dataset(tmp_path / "mini_qlib", price_a=10.0, price_b=50.0, include_second_stock_in_csi300=False)
    cal_file = prov / "calendars" / "day.txt"
    cal_sha_orig = hashlib.sha256(cal_file.read_bytes()).hexdigest()
    cache_dir = tmp_path / "cache"

    try:
        # 1) Initial load -> price_a == 10.0, 1 stock
        cfg1 = _mini_cfg(prov, cache_dir)
        da1 = DataAccess(cfg1, AccessLevel.INNER)
        snap1 = da1._snapshot_id()
        s1 = da1.load({"c": "$close"}, "factor_valid")["c"]
        assert sorted(s1.index.get_level_values("instrument").unique().tolist()) == ["SH600000"]
        assert abs(float(s1.iloc[0]) - (10.0 + 0.01 * 17)) < 1e-4

        # 2) Overwrite close.day.bin IN PLACE with same byte length AND restored mtime; calendar untouched!
        bin_file = prov / "features" / "sh600000" / "close.day.bin"
        orig_stat = bin_file.stat()
        _make_mini_qlib_dataset(prov, price_a=25.0, price_b=50.0, include_second_stock_in_csi300=False)
        os.utime(bin_file, ns=(orig_stat.st_atime_ns, orig_stat.st_mtime_ns))
        assert hashlib.sha256(cal_file.read_bytes()).hexdigest() == cal_sha_orig

        da2 = DataAccess(_mini_cfg(prov, cache_dir), AccessLevel.INNER)
        snap2 = da2._snapshot_id()
        assert snap2 != snap1, "Price binary modification did not change dataset snapshot!"
        s2 = da2.load({"c": "$close"}, "factor_valid")["c"]
        assert abs(float(s2.iloc[0]) - (25.0 + 0.01 * 17)) < 1e-4

        # 3) Modify instruments/csi300.txt ONLY (calendar & price binaries untouched!)
        _make_mini_qlib_dataset(prov, price_a=25.0, price_b=50.0, include_second_stock_in_csi300=True)
        assert hashlib.sha256(cal_file.read_bytes()).hexdigest() == cal_sha_orig

        da3 = DataAccess(_mini_cfg(prov, cache_dir), AccessLevel.INNER)
        snap3 = da3._snapshot_id()
        assert snap3 != snap2, "Constituent modification did not change dataset snapshot!"
        s3 = da3.load({"c": "$close"}, "factor_valid")["c"]
        assert sorted(s3.index.get_level_values("instrument").unique().tolist()) == ["SH600000", "SH600001"]

        # 4) Freeze qlib_manifest.json inside provider; tampering with price binary now fails closed BEFORE read!
        man = build_qlib_manifest(prov, markets=("csi300",), benchmarks=("SH000300",))
        (prov / "qlib_manifest.json").write_text(json.dumps(man), encoding="utf-8")
        da_ok = DataAccess(_mini_cfg(prov, cache_dir), AccessLevel.INNER)
        _ = da_ok.load({"c": "$close"}, "factor_valid")

        # Tamper price binary while manifest + calendar stay unchanged -> DataIdentityError pre-read!
        _make_mini_qlib_dataset(prov, price_a=99.0, price_b=50.0, include_second_stock_in_csi300=True)
        assert hashlib.sha256(cal_file.read_bytes()).hexdigest() == cal_sha_orig
        da_tampered = DataAccess(_mini_cfg(prov, cache_dir), AccessLevel.INNER)
        with pytest.raises(DataIdentityError):
            da_tampered.load({"c": "$close"}, "factor_valid")
    finally:
        if resolve_path(real_base["data"]["provider_uri"]).is_dir():
            init_qlib(real_base)


# ------------------------------------------------------------------ Qlib global provider conflict & missing data fail-closed
@pytest.mark.qlib
def test_t03r_provider_conflict_lock_and_missing_provider_fail_closed(tmp_path):
    pytest.importorskip("qlib")
    real_base = load_config("configs/base.yaml")
    p1 = _make_mini_qlib_dataset(tmp_path / "p1", price_a=2.0)
    p2 = _make_mini_qlib_dataset(tmp_path / "p2", price_a=8.0)

    try:
        c1 = _mini_cfg(p1, tmp_path / "c1")
        DataAccess(c1, AccessLevel.INNER).load({"c": "$close"}, "factor_valid")

        # When allow_provider_switch=False, reading p2 must raise ProviderConflictError BEFORE touching p2
        c2_locked = _mini_cfg(p2, tmp_path / "c2")
        c2_locked["data"]["allow_provider_switch"] = False
        da2_locked = DataAccess(c2_locked, AccessLevel.INNER)
        with pytest.raises(ProviderConflictError):
            da2_locked.load({"c": "$close"}, "factor_valid")

        # Missing provider directory fails closed with DataIdentityError (never defaults to "default")
        c_missing = copy.deepcopy(c1)
        c_missing["data"]["provider_uri"] = str(tmp_path / "nonexistent_qlib_dir")
        da_missing = DataAccess(c_missing, AccessLevel.INNER)
        with pytest.raises(DataIdentityError):
            da_missing._snapshot_id()
    finally:
        if resolve_path(real_base["data"]["provider_uri"]).is_dir():
            init_qlib(real_base)


# ------------------------------------------------------------------ Evaluator lifecycle (factor + label) & 1000-key FIFO
def test_t03r_evaluator_config_mutation_invalidates_both_factor_and_label_and_1000_fifo():
    cfg = {
        "evaluator": {"winsorize": "none", "zscore": False, "min_stocks_per_day": 2},
        "data": {"market": "csi300", "embargo_days": 5, "segments": {"factor_valid": ["2020-01-01", "2020-12-31"]}},
    }

    class StatefulMockData:
        def __init__(self, c):
            self.cfg = c
            self.level = AccessLevel.INNER
            self.market = "csi300"
            self.factor_loads = 0
            self.label_loads = 0

        def load(self, exprs, seg, market=None):
            self.factor_loads += 1
            emb = float(self.cfg["data"]["embargo_days"])
            idx = pd.MultiIndex.from_product([pd.bdate_range("2020-01-02", periods=4), ["S1", "S2"]], names=["datetime", "instrument"])
            return pd.DataFrame({k: pd.Series(emb + np.arange(len(idx), dtype=float), index=idx) for k in exprs})

        def label(self, seg):
            self.label_loads += 1
            emb = float(self.cfg["data"]["embargo_days"])
            idx = pd.MultiIndex.from_product([pd.bdate_range("2020-01-02", periods=4), ["S1", "S2"]], names=["datetime", "instrument"])
            return pd.Series(emb * 10.0 + np.arange(len(idx), dtype=float), index=idx)

    md = StatefulMockData(cfg)
    ev = Evaluator(cfg, md)

    f1 = ev.factor_values("$close", "factor_valid")
    y1 = ev.label("factor_valid")
    assert md.factor_loads == 1 and md.label_loads == 1

    # Repeat query -> hits both caches
    _ = ev.factor_values("$close", "factor_valid")
    _ = ev.label("factor_valid")
    assert md.factor_loads == 1 and md.label_loads == 1

    # Mutate embargo_days -> BOTH factor_values AND label caches must invalidate!
    cfg["data"]["embargo_days"] = 10
    f2 = ev.factor_values("$close", "factor_valid")
    y2 = ev.label("factor_valid")
    assert md.factor_loads == 2 and md.label_loads == 2
    assert not np.allclose(f1.to_numpy(), f2.to_numpy())
    assert not np.allclose(y1.to_numpy(), y2.to_numpy())

    # Bounded 128-item FIFO eviction across 1000 distinct keys (cheap synthetic series)
    ev_fifo = Evaluator(copy.deepcopy(cfg), StatefulMockData(copy.deepcopy(cfg)))
    for i in range(1000):
        ev_fifo.factor_values(f"expr_{i}", "factor_valid")
    assert len(ev_fifo._val_cache) == 128
    assert next(iter(ev_fifo._val_cache))[0] == "expr_872"


# ------------------------------------------------------------------ Real cn_data causal & horizon read boundaries
@pytest.mark.qlib
def test_t03r_real_cn_data_factor_and_embargo_horizon_read_probes(tmp_path):
    pytest.importorskip("qlib")
    real_cfg = load_config("configs/base.yaml")
    if not resolve_path(real_cfg["data"]["provider_uri"]).is_dir():
        pytest.skip("cn_data missing")

    init_qlib(real_cfg)
    from qlib.data.data import Cal, LocalFeatureProvider

    cal_all = [str(d)[:10] for d in Cal.calendar(freq="day")]
    c = copy.deepcopy(real_cfg)
    c["data"]["cache_dir"] = str(tmp_path / "probe_v4")
    da = DataAccess(c, AccessLevel.INNER)

    probed_max_idx = -1
    orig_feature = LocalFeatureProvider.feature

    def _probe(self, instrument, field, start_index, end_index, freq):
        nonlocal probed_max_idx
        if int(end_index) > probed_max_idx:
            probed_max_idx = int(end_index)
        return orig_feature(self, instrument, field, start_index, end_index, freq)

    LocalFeatureProvider.feature = _probe
    try:
        # 1) Normal factor load on INNER never reads past 2021-12-31
        probed_max_idx = -1
        _ = da.load({"rev": "-1 * ($close / Ref($close, 5) - 1)"}, "factor_valid")
        assert cal_all[probed_max_idx] <= "2021-12-31"

        # 2) Train forward_return(h=1,5,10,20) never reads past embargo end 2020-01-08
        probed_max_idx = -1
        for h in (1, 5, 10, 20):
            s = da.forward_return(h, "factor_train")
            if h == 1:
                dts = s.index.get_level_values("datetime").unique()
                assert s.xs(dts[-2], level="datetime").notna().sum() == 299
                assert s.xs(dts[-1], level="datetime").notna().sum() == 300
        assert cal_all[probed_max_idx] <= "2020-01-08"

        # 3) Valid forward_return(h=1,5,10,20) never reads past embargo end 2022-01-10 (< meta_valid 2022-01-11)
        probed_max_idx = -1
        for h in (1, 5, 10, 20):
            s = da.forward_return(h, "factor_valid")
            if h == 1:
                dts = s.index.get_level_values("datetime").unique()
                assert s.xs(dts[-2], level="datetime").notna().sum() == 300
                assert s.xs(dts[-1], level="datetime").notna().sum() == 300
        assert cal_all[probed_max_idx] <= "2022-01-10"
    finally:
        LocalFeatureProvider.feature = orig_feature
