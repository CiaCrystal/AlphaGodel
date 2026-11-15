"""One-off: fetch macro series with AkShare into data/macro/<SERIES>.csv (columns: date,value). Owner P4.

    python scripts/fetch_macro.py

TODO(P4, W1): AkShare function names / column names change between versions — verify each mapping below
and record the AkShare version in README. Values must be the officially published monthly figure; the
macro tool shifts them by one month to approximate publication lag.
"""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "macro"

# series -> (akshare function name, date column, value column)  [VERIFY]
MAPPING = {
    "PMI": ("macro_china_pmi", "月份", "制造业-指数"),
    "M2_YOY": ("macro_china_money_supply", "月份", "货币和准货币(M2)-同比增长"),
    "CPI_YOY": ("macro_china_cpi", "月份", "全国-同比增长"),
    "TSF_YOY": ("macro_china_shrzgm", "月份", "社会融资规模增量"),
}


def parse_month(s: pd.Series) -> pd.Series:
    s = s.astype(str).str.replace("年", "-").str.replace("月份", "").str.replace("月", "")
    return pd.to_datetime(s, errors="coerce")


def main():
    import akshare as ak

    OUT.mkdir(parents=True, exist_ok=True)
    for name, (fn, dcol, vcol) in MAPPING.items():
        try:
            df = getattr(ak, fn)()
            out = pd.DataFrame({"date": parse_month(df[dcol]), "value": pd.to_numeric(df[vcol], errors="coerce")}).dropna()
            out.sort_values("date").to_csv(OUT / f"{name}.csv", index=False)
            print(f"{name}: {len(out)} rows {out.date.min().date()}..{out.date.max().date()}")
        except Exception as e:
            print(f"{name}: FAILED ({type(e).__name__}: {e}) -> check MAPPING", file=sys.stderr)


if __name__ == "__main__":
    main()
