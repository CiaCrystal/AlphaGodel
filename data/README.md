# Data

## Qlib dataset (not tracked by git)

Expected location: `data/qlib_data/cn_data/` (≈ 824 MB)

| Item | Value |
|---|---|
| Calendar | `2000-01-04` .. `2026-09-30` (`6,482` daily trading days) |
| Instruments files | `all`, `csi300`, `csi500`, `csi800`, `csi1000`, `csiall` (point-in-time constituents with entry/exit dates; semi-annual rebalances updated through `2026-06-30`, `max_end = 2026-09-30`) |
| Fields | `open`, `high`, `low`, `close`, `volume`, `amount`, `vwap`, `change`, `factor`, `adjclose` |
| Adjustment convention | `$open/$high/$low/$close/$vwap` are backward-adjusted (`$close = raw_close * $factor`, normalized to `1.0` on each stock's first trading day; `$adjclose / $close = const`). `$volume = raw_lots / $factor`; `$amount` in thousand RMB (`$amount = 0.1 * $vwap * $volume`). No ex-rights cliff on `$close` or `$vwap`. |
| Missing rates (CSI300) | `1.58%–3.47%` (2012–2014), `3.57%–6.77%` (2015–2018 suspensions), `0.01%–0.26%` (2019–2026; `0.12%/0.17%/0.11%` in 2024/2025/2026, zero contiguous gaps) |
| Benchmarks | `SH000300`, `SH000905` (`0` NaNs across `2012-01-01` .. `2026-09-30`; `666/666` days since `2024-01-01`) |
| Origin & version | `chenditc/investment_data` Qlib binary format (copied from course `Qlib/qlib_data/cn_data`, binary snapshot timestamped `2026-10-04`) |

### How teammates / TA obtain it
1. Preferred: get the zipped `cn_data` (`2026-10-04` snapshot) from the team drive and unzip into `data/qlib_data/`.
2. Alternative (community data, may differ if newer snapshot):
   ```bash
   wget https://github.com/chenditc/investment_data/releases/latest/download/qlib_bin.tar.gz
   mkdir -p data/qlib_data/cn_data && tar -zxvf qlib_bin.tar.gz -C data/qlib_data/cn_data --strip-components=1
   ```
   If you use this route, re-run `python scripts/00_check_data.py` and note the release date in `README.md`.

## Macro cache

`data/macro/<SERIES>.csv` (columns `date,value`), produced once by `scripts/fetch_macro.py` (AkShare).
Series: PMI, M2_YOY, TSF_YOY, CPI_YOY. CSVs are git-ignored; regenerate or share via the team drive.
