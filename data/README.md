# Data

## Qlib dataset (not tracked by git)

Expected location: `data/qlib_data/cn_data/` (≈ 824 MB)

| Item | Value |
|---|---|
| Calendar | 2000-01-04 .. 2026-09-30 (daily) |
| Instruments files | all, csi300, csi500, csi800, csi1000, csiall (historical constituents with entry/exit dates) |
| Fields | open, high, low, close, volume, amount, vwap, change, factor, adjclose |
| Benchmarks | sh000300, sh000905 |
| Origin | copied from the course folder `Qlib/qlib_data/cn_data` (format matches the community `chenditc/investment_data` Qlib bin release — **TODO(P2): confirm source + version and whether `$close` is adjusted**) |

### How teammates / TA obtain it
1. Preferred: get the zipped `cn_data` from the team drive (link TODO) and unzip into `data/qlib_data/`.
2. Alternative (community data, may differ slightly):
   ```bash
   wget https://github.com/chenditc/investment_data/releases/latest/download/qlib_bin.tar.gz
   mkdir -p data/qlib_data/cn_data && tar -zxvf qlib_bin.tar.gz -C data/qlib_data/cn_data --strip-components=1
   ```
   If you use this route, re-run `scripts/00_check_data.py` and note the release date in README.

## Macro cache

`data/macro/<SERIES>.csv` (columns `date,value`), produced once by `scripts/fetch_macro.py` (AkShare).
Series: PMI, M2_YOY, TSF_YOY, CPI_YOY. CSVs are git-ignored; regenerate or share via the team drive.
