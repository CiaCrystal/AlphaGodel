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
