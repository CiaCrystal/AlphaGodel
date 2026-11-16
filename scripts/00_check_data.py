"""W1 D1 data audit (owner P2). Prints facts documented in README "Data disclosure" and data/README.md.

    python scripts/00_check_data.py

Checks: calendar range; single-day & June-union constituents per year (csi300/csi500) + rebalance dates;
price adjustment ($close vs $adjclose vs $factor, $vwap/$close scale, ex-rights continuity);
NaN rates per year and post-2024 monthly continuity; benchmark SH000300 completeness.
Never computes return/IC performance on Meta-Valid or Final-Test.
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.core.data import init_qlib  # noqa: E402


def main():
    cfg = load_config("configs/base.yaml")
    init_qlib(cfg)
    from qlib.data import D

    cal = D.calendar(freq="day")
    print(f"[calendar] {cal[0].date()} .. {cal[-1].date()}  ({len(cal)} trading days)")

    for mkt in (cfg["data"]["market"], cfg["data"]["robust_market"]):
        counts = []
        for year in (2012, 2016, 2020, 2022, 2024, 2025, 2026):
            c_june = D.calendar(start_time=f"{year}-06-01", end_time=f"{year}-06-30", freq="day")
            day = str(c_june[-1].date())
            inst_day = D.list_instruments(D.instruments(mkt), start_time=day, end_time=day, as_list=True)
            inst_mo = D.list_instruments(D.instruments(mkt), start_time=f"{year}-06-01", end_time=f"{year}-06-30", as_list=True)
            counts.append(f"{year}:{len(inst_day)}(JunUnion={len(inst_mo)})")
        txt = resolve_path(cfg["data"]["provider_uri"]) / "instruments" / f"{mkt}.txt"
        raw_inst = pd.read_csv(txt, sep="\t", names=["inst", "start", "end"])
        latest_starts = sorted(raw_inst[raw_inst["start"] >= "2024-01-01"]["start"].unique().tolist())
        print(f"[{mkt}] end-of-June single-day constituents: {', '.join(counts)}")
        print(f"[{mkt}] post-2024 rebalance dates: {latest_starts}; max_end={raw_inst['end'].max()}")

    # Module 1: First-day close == 1.0 normalization across stocks from diverse listing eras
    check_stocks = ["SH600000", "SH600519", "SZ000001", "SZ000002", "SZ300750"]
    df_first = D.features(check_stocks, ["$close"], start_time="2000-01-01", end_time="2026-09-30", freq="day")
    first_vals = {}
    for s in check_stocks:
        s_close = df_first.loc[s]["$close"].dropna()
        first_dt = s_close.index[0]
        first_val = float(s_close.iloc[0])
        first_vals[s] = (str(first_dt.date()), first_val)
        assert abs(first_val - 1.0) < 1e-6, f"{s} first close is {first_val}, expected 1.0"
    print("\n[audit module 1: first-day close == 1.0 normalization]")
    for s, (dt, val) in first_vals.items():
        print(f"  {s:8s} listing date {dt}: first close = {val:.6f} (PASS)")

    # Module 2: Multi-stock OHLC/VWAP scale consistency
    df_ohlc = D.features(
        check_stocks,
        ["$open", "$high", "$low", "$close", "$vwap", "$adjclose"],
        start_time="2012-01-01",
        end_time="2021-12-31",
        freq="day",
    )
    valid_ohlc = (
        (df_ohlc["$open"] > 0)
        & (df_ohlc["$high"] > 0)
        & (df_ohlc["$low"] > 0)
        & (df_ohlc["$close"] > 0)
        & (df_ohlc["$vwap"] > 0)
    )
    df_v = df_ohlc[valid_ohlc]
    vwap_in_bounds = (
        (df_v["$vwap"] >= df_v["$low"] - 1e-4) & (df_v["$vwap"] <= df_v["$high"] + 1e-4)
    ).mean()
    ohlc_in_bounds = (
        (df_v["$high"] >= df_v[["$open", "$close"]].max(axis=1) - 1e-4)
        & (df_v["$low"] <= df_v[["$open", "$close"]].min(axis=1) + 1e-4)
    ).mean()
    assert vwap_in_bounds > 0.9999, f"vwap bounds violation: {vwap_in_bounds}"
    assert ohlc_in_bounds > 0.9999, f"ohlc bounds violation: {ohlc_in_bounds}"
    print("\n[audit module 2: OHLC/VWAP scale consistency]")
    print(f"  low <= vwap <= high adherence: {vwap_in_bounds * 100:.2f}% (PASS)")
    print(f"  low <= min(O,C) & high >= max(O,C) adherence: {ohlc_in_bounds * 100:.2f}% (PASS)")
    for s in check_stocks:
        sub = df_v.loc[s]
        ratio = sub["$adjclose"] / sub["$close"]
        assert ratio.std() < 1e-4, f"{s} adjclose/close std is {ratio.std()}"
        print(f"  {s:8s} adjclose/close ratio mean = {ratio.mean():.4f}, std = {ratio.std():.2e} (constant scale, PASS)")

    # Module 3: Amount algebraic identity amount / (vwap * volume) == 0.1
    df_amt = D.features(
        check_stocks,
        ["$amount", "$vwap", "$volume"],
        start_time="2012-01-01",
        end_time="2021-12-31",
        freq="day",
    )
    valid_amt = (df_amt["$volume"] > 0) & (df_amt["$vwap"] > 0) & (df_amt["$amount"] > 0)
    amt_ratio = (df_amt["$amount"] / (df_amt["$vwap"] * df_amt["$volume"]))[valid_amt]
    med_ratio = float(amt_ratio.median())
    max_dev = float((amt_ratio - 0.1).abs().max())
    assert abs(med_ratio - 0.1) < 1e-6, f"amount ratio median is {med_ratio}"
    assert max_dev < 1e-5, f"amount ratio max deviation from 0.1 is {max_dev}"
    print("\n[audit module 3: amount identity amount / (vwap * volume) == 0.1]")
    print(f"  evaluated valid trading rows: {len(amt_ratio)}")
    print(f"  median ratio: {med_ratio:.10f}")
    print(f"  max deviation from 0.1: {max_dev:.2e} (PASS)")

    # Module 4: Dual benchmark (SH000300 & SH000905) completeness across full history (2012-2026)
    cal_full = D.calendar(start_time="2012-01-01", end_time="2026-09-30", freq="day")
    benchmarks = ["SH000300", "SH000905"]
    df_bm = D.features(benchmarks, ["$close"], start_time="2012-01-01", end_time="2026-09-30", freq="day")
    print(f"\n[audit module 4: dual benchmark completeness (2012-01-01 .. 2026-09-30, {len(cal_full)} days)]")
    for b in benchmarks:
        series = df_bm.loc[b]["$close"]
        nan_cnt = int(series.isna().sum())
        assert len(series) == len(cal_full), f"{b} row count mismatch: {len(series)} vs {len(cal_full)}"
        assert nan_cnt == 0, f"{b} contains {nan_cnt} NaNs"
        print(f"  {b:8s}: total rows = {len(series)}/{len(cal_full)}, NaNs = {nan_cnt} (100% complete, PASS)")

    # Adjustment & ex-rights cliff check on SH600519 around 2014-06-25 (10-for-1 bonus + dividend)
    ex = D.features(
        ["SH600519"],
        ["$close", "$vwap", "$adjclose", "$factor", "$volume", "$amount"],
        start_time="2014-06-23",
        end_time="2014-06-27",
    ).loc["SH600519"].copy()
    ex["raw_close_est"] = (ex["$close"] / ex["$factor"]).round(2)
    ex["adj_over_close"] = (ex["$adjclose"] / ex["$close"]).round(4)
    ex["amt_over_vwap_vol"] = (ex["$amount"] / (ex["$vwap"] * ex["$volume"])).round(4)
    print("\n[adjustment] SH600519 ex-rights check around 2014-06-25 ($close & $vwap are backward-adjusted, no cliff):")
    print(ex.to_string())

    df = D.features(
        D.instruments(cfg["data"]["market"]),
        cfg["data"]["fields"],
        start_time="2012-01-01",
        end_time=cfg["data"]["segments"]["final_test"][1],
    )
    na = df.isna().groupby(df.index.get_level_values("datetime").year).mean().round(4)
    print("\n[csi300 nan rate by year]\n", na[["$close", "$volume", "$vwap", "$amount"]].to_string())

    df_24 = df[df.index.get_level_values("datetime") >= "2024-01-01"]
    mo_na = df_24["$close"].isna().groupby(df_24.index.get_level_values("datetime").to_period("M")).mean()
    print(f"\n[post-2024 continuity] months={len(mo_na)} (2024-01..2026-09), max monthly NaN rate={mo_na.max():.4f}")

    cal_24 = D.calendar(start_time="2024-01-01", end_time="2026-09-30", freq="day")
    b = D.features([cfg["data"]["benchmark"]], ["$close"], start_time="2024-01-01", end_time="2026-12-31")
    print(
        f"[benchmark] {cfg['data']['benchmark']} rows since 2024: {len(b)}/{len(cal_24)} trading days, "
        f"NaNs={int(b['$close'].isna().sum())}, last={b.index.get_level_values('datetime').max().date()}"
    )


if __name__ == "__main__":
    main()
