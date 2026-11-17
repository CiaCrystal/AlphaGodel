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
| Snapshot Identity (`v4`) | Verified via `data/qlib_manifest.json` (`dataset_snapshot_id = d7c6470aa4d3eb9a77ad8435`): `calendars/day.txt` SHA-256 prefix `941cdb775ed173b1`, `instruments/csi300.txt` `6eb3e764815e5957`, and CSI300+benchmark feature binary digest `d273cffb738444d917d5f4d3` (verify offline via `python scripts/build_data_manifest.py --verify-only`). Filesystem mtime `2026-10-04` reflects archive extraction date, not vendor release proof. |

### 3-Tier Disclosure
1. **Empirically Verified**: Audited by `python scripts/00_check_data.py`. Confirms first valid close = 1.0, OHLC/VWAP bounds adherence 100%, amount identity deviation <= 2.24e-8, and dual benchmark 3,581 days with 0 NaNs.
2. **Inferred Format**: Backward-adjusted pricing and volume/amount scaling inferred from internal Qlib binary structure and algebraic relationships.
3. **Unknown Upstream**: Upstream exchange data collection pipeline and original raw trade logs are not verifiable from local binary files alone.

### How teammates / TA obtain it
1. Preferred: get the zipped `cn_data` (`2026-10-04` snapshot) from the team drive and unzip into `data/qlib_data/`.
2. Alternative (community data, may differ if newer snapshot):
   ```bash
   wget https://github.com/chenditc/investment_data/releases/latest/download/qlib_bin.tar.gz
   mkdir -p data/qlib_data/cn_data && tar -zxvf qlib_bin.tar.gz -C data/qlib_data/cn_data --strip-components=1
   ```
   If you use this route, re-run `python scripts/00_check_data.py` and note the release date in `README.md`.

## Macro cache

`data/macro/<SERIES>.csv` (columns `date,value,available_month,unit`) + `data/macro/macro_manifest.json`, produced once by `scripts/fetch_macro.py` (AkShare) and verified offline via `python scripts/fetch_macro.py --verify-only`.
Series: `PMI` (`+1M` lag), `M2_YOY` (`+2M` lag), `TSF_INC` (monthly social financing flow increment in 100M CNY, `+2M` lag — NOT stock YoY), `CPI_YOY` (`+2M` lag). CSVs are git-ignored; verify hashes against `data/macro/macro_manifest.json` or share exact CSV bundle via team drive.
