"""W1 D1 data audit (owner P2). Prints facts that must go into README "Data disclosure".

    python scripts/00_check_data.py

Checks: calendar range; constituents per year (csi300/csi500); price adjustment ($close vs $adjclose vs
$factor); NaN rates per year; benchmark availability; last available date.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import load_config  # noqa: E402
from alphagodel.core.data import init_qlib  # noqa: E402


def main():
    cfg = load_config("configs/base.yaml")
    init_qlib(cfg)
    from qlib.data import D

    cal = D.calendar(freq="day")
    print(f"[calendar] {cal[0].date()} .. {cal[-1].date()}  ({len(cal)} days)")

    for mkt in (cfg["data"]["market"], cfg["data"]["robust_market"]):
        for year in (2012, 2016, 2020, 2022, 2024, 2025, 2026):
            inst = D.list_instruments(D.instruments(mkt), start_time=f"{year}-06-01", end_time=f"{year}-06-30", as_list=True)
            print(f"[{mkt}] {year}-06 constituents: {len(inst)}")

    sample = D.features(["SH600000", "SZ000001"], ["$close", "$adjclose", "$factor", "$volume", "$vwap"],
                        start_time="2015-06-01", end_time="2015-06-10")
    print("[adjustment] sample rows (is $close already adjusted? compare with $adjclose and $factor):")
    print(sample.head(6))

    df = D.features(D.instruments(cfg["data"]["market"]), ["$close", "$volume", "$vwap"],
                    start_time="2012-01-01", end_time=cfg["data"]["segments"]["final_test"][1])
    na = df.isna().groupby(df.index.get_level_values("datetime").year).mean().round(4)
    print("[nan rate by year]\n", na)

    b = D.features([cfg["data"]["benchmark"]], ["$close"], start_time="2024-01-01", end_time="2026-12-31")
    print(f"[benchmark] {cfg['data']['benchmark']} rows since 2024: {len(b)}; last: {b.index.get_level_values(1).max()}")
    print("TODO(P2): record conclusions in README.md -> Data disclosure, and in docs/handoff/HANDOFF.md")


if __name__ == "__main__":
    main()
