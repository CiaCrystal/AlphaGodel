# Data & Offline Reproduction Bundle

## 1. Qlib Dataset Snapshot (`data/qlib_data/cn_data/`, untracked)

Expected location: `data/qlib_data/cn_data/` (≈ 824 MB).

| Item | Value |
|---|---|
| Calendar | `2000-01-04` .. `2026-09-30` (`6,482` daily trading days) |
| Instruments files | `all`, `csi300`, `csi500`, `csi800`, `csi1000`, `csiall` (point-in-time constituents with entry/exit dates; semi-annual rebalances updated through `2026-06-30`, `max_end = 2026-09-30`) |
| Fields | `open`, `high`, `low`, `close`, `volume`, `amount`, `vwap`, `change`, `factor`, `adjclose` |
| Adjustment convention | `$open/$high/$low/$close/$vwap` are backward-adjusted (`$close = raw_close * $factor`, normalized to `1.0` on each stock's first trading day; `$adjclose / $close = const`). `$volume = raw_lots / $factor`; `$amount` in thousand RMB (`$amount = 0.1 * $vwap * $volume`). No ex-rights cliff on `$close` or `$vwap`. |
| Missing rates (CSI300) | `1.58%–3.47%` (2012–2014), `3.57%–6.77%` (2015–2018 suspensions), `0.01%–0.26%` (2019–2026; `0.12%/0.17%/0.11%` in 2024/2025/2026, zero contiguous gaps) |
| Benchmarks | `SH000300`, `SH000905` (`0` NaNs across `2012-01-01` .. `2026-09-30`; `666/666` days since `2024-01-01`) |
| Snapshot Identity (`v4`) | Verified via [qlib_manifest.json](qlib_manifest.json) (`dataset_snapshot_id = d7c6470aa4d3eb9a77ad8435`, full `dataset_snapshot_sha256 = d7c6470aa4d3eb9a77ad843572d8fd2eb2ea6e0b5c828963c05858e4cf17fd2a`). Filesystem mtime `2026-10-04` reflects archive extraction date, not vendor release proof. |

### Locked Qlib Snapshot Digests (`data/qlib_manifest.json`)

| Scope | Artifact / Digest Key | Locked Digest / Value |
|---|---|---|
| Calendar | `calendars/day.txt` SHA-256 | `941cdb775ed173b1add3f5d402e14e3d199ce99b036a9555ce8b77a352461396` (prefix `941cdb775ed173b1`) |
| CSI300 Universe | `content_digest` (`v4`) | **`d273cffb738444d917d5f4d3`** |
| CSI300 Constituents | `instruments/csi300.txt` SHA-256 | `6eb3e764815e5957a84d833e0de3f34d5f816e823c7fd05617340c8eca17737a` (`951` instruments w/ benchmarks) |
| CSI300 Features | `features_sha256` (`9,500` `.bin`, `181,126,200` B) | `d893758250f42043934f95a42e3ee38bae59402ca2b182b13cf5613082708fa9` |
| CSI500 Universe | `content_digest` (`v4`) | **`ca21987a17ad4119ab343701`** |
| CSI500 Constituents | `instruments/csi500.txt` SHA-256 | `fd74d8ab971cc0f65e0d3aa320885c999c713b0110da65fae27d288f4b311618` (`1,804` instruments w/ benchmarks) |
| CSI500 Features | `features_sha256` (`18,040` `.bin`, `338,022,960` B) | `6efe63a376ada14bf7529a26d9c8a04911bbcb0776c9a79b293444fa33b3db74` |

Verify offline via:
```bash
.venv/bin/python scripts/build_data_manifest.py --verify-only
```

### 3-Tier Disclosure
1. **Empirically Verified**: Audited by `python scripts/00_check_data.py`. Confirms first valid close = `1.0`, OHLC/VWAP bounds adherence `100%`, amount identity deviation `<= 2.24e-8`, and dual benchmark `3,581` days with `0` NaNs.
2. **Inferred Format**: Backward-adjusted pricing and volume/amount scaling inferred from internal Qlib binary structure and algebraic relationships.
3. **Unknown Upstream**: Upstream exchange data collection pipeline and original raw trade logs are not verifiable from local binary files alone.

---

## 2. Offline Macroeconomic CSV Cache (`data/macro/`, untracked CSVs)

`data/macro/<SERIES>.csv` (columns `date,value,available_month,unit`) + `data/macro/macro_manifest.json` (`sha256 = f31528ab4ea17b4d3a5916de1ca3210f4b705320855e8b9070bbb84367312b42`), fetched once via `scripts/fetch_macro.py` (AkShare `1.20.63`) and verified offline with **0 network calls**.

| Series | Unit | Conservative PIT Lag | Rows | Date Span | Exact File SHA-256 (`data/macro/<SERIES>.csv`) | Bytes |
|---|---|---:|---:|---|---|---:|
| `PMI` | `index` | `+1M` | 226 | `2008-01-01` .. `2026-10-01` | `161e086841cb407f3827e571fe4267693dd002d8e9da90bca741ba1b75dcbfb0` | 6,812 |
| `M2_YOY` | `%` | `+2M` | 226 | `2008-01-01` .. `2026-10-01` | `6b0380d6a9033e1c2133074c14a87a5bcc7e8b724af7a00e0a3285200148a07f` | 5,881 |
| `CPI_YOY` | `%` | `+2M` | 226 | `2008-01-01` .. `2026-10-01` | `8b84a64b22e1a8eee217e49ef68adc9054b37eec2f8d5e52e7d5e4863be42263` | 5,881 |
| `TSF_INC` | `100m_CNY` (flow, NOT YoY) | `+2M` | 136 | `2015-01-01` .. `2026-04-01` | `0dfa56afcb91b1040eb7884f00c2e73fce420d29c0ab09d23e320765e8b8ec2a` | 4,636 |

Verify offline via:
```bash
.venv/bin/python scripts/fetch_macro.py --verify-only
```

---

## 3. Cloud-Drive Offline Reproduction Archive (TA Unpack Placeholder)

> **[TODO (Human Maintainer before final submission)]**: Upload the minimal offline reproduction archive (`alphagodel_w3_repro_bundle.tar.gz`) to the course / team cloud drive and replace the placeholder link below:
> - **Cloud Drive URL**: `<INSERT_CLOUD_DRIVE_SHARE_URL_HERE>` (Extraction code: `<INSERT_PASSCODE_HERE>`)
> - **Archive SHA-256**: `<INSERT_TARBALL_SHA256_HERE>`

### What is inside the archive & how to generate/unpack it

List every untracked file required for keyless TA reproduction (LEDGER, W2 caches/manifests/libraries/portfolios, genome archives, macro CSVs):
```bash
.venv/bin/python scripts/verify_reproducibility_pack.py --print-bundle-manifest
```

Unpack the downloaded bundle at the repository root (`AlphaGodel/`):
```bash
# 1) Unpack Qlib snapshot + macro CSVs + W2 caches/ledger/archives into the repo root
tar -zxvf alphagodel_w3_repro_bundle.tar.gz -C .

# 2) Verify all manifests, 2,930-row Decimal ledger, and keyless offline replays (0.00 RMB, 0 API keys)
.venv/bin/python scripts/verify_reproducibility_pack.py --mode quick --require-cn-data
```

### Alternative Community Qlib Mirror (Fallback Only — Hashes May Differ)
If you download a newer upstream community snapshot instead of the locked `2026-10-04` snapshot (`d273cffb738444d917d5f4d3`), `build_data_manifest.py --verify-only` will detect the digest difference:
```bash
wget https://github.com/chenditc/investment_data/releases/latest/download/qlib_bin.tar.gz
mkdir -p data/qlib_data/cn_data && tar -zxvf qlib_bin.tar.gz -C data/qlib_data/cn_data --strip-components=1
```
If using a different snapshot, re-run `python scripts/00_check_data.py` and note the release date.
