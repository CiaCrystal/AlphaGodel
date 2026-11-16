"""Fetch and validate Chinese macroeconomic series via AkShare into data/macro/<SERIES>.csv.

Owner: P4. Status: Implemented and verified against AkShare 1.20.63 (zero LLM cost).

Usage:
    .venv/bin/python scripts/fetch_macro.py                # online one-off fetch + validation
    .venv/bin/python scripts/fetch_macro.py --verify-only  # offline cache integrity check

Semantic & Point-in-Time (PIT) Notes:
- TSF_INC (formerly mislabelled TSF_YOY in the initial skeleton) stores monthly Total Social Financing
  *increment* (flow, unit: 100M CNY / 亿元) from MOFCOM/PBoC, NOT stock YoY growth (%).
- Upstream free AkShare endpoints return statistical reference months without vintage revision snapshots
  or exact historical release timestamps. Each CSV therefore records both ``date`` (reference month start
  YYYY-MM-01) and ``available_month`` (conservative whole-month publication alignment: M+1 for PMI, which
  is released on the last day of month M; M+2 for M2_YOY, CPI_YOY and TSF_INC, which are released mid-month
  around the 9th-15th of M+1 and thus are NOT yet available at the start of M+1).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import resolve_path  # noqa: E402


@dataclass(frozen=True)
class MacroSeriesSpec:
    name: str
    ak_functions: Tuple[str, ...]       # primary AkShare 1.20.63 name + legacy fallback
    date_col: str
    value_col: str
    unit: str
    lag_months: int                     # conservative whole-month publication lag
    expected_start: str                 # expected latest acceptable start month (YYYY-MM-01)
    expected_end_min: str               # must cover through Factor-Valid end (2021-12-01)
    meaning: str
    release_rule: str
    upstream_institution: str
    source_page: str
    api_endpoint: str


MACRO_SPECS: Dict[str, MacroSeriesSpec] = {
    "PMI": MacroSeriesSpec(
        name="PMI",
        ak_functions=("macro_china_pmi",),
        date_col="月份",
        value_col="制造业-指数",
        unit="index",
        lag_months=1,
        expected_start="2012-01-01",
        expected_end_min="2021-12-01",
        meaning="NBS Manufacturing Purchasing Managers' Index (diffusion index, 50.0 = expansion threshold)",
        release_rule="Published ~last calendar day of statistical month M (09:30 CST); available throughout M+1.",
        upstream_institution="National Bureau of Statistics (NBS) & CFLP (via Eastmoney Data Center)",
        source_page="https://data.eastmoney.com/cjsj/pmi.html",
        api_endpoint="https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_ECONOMY_PMI",
    ),
    "M2_YOY": MacroSeriesSpec(
        name="M2_YOY",
        ak_functions=("macro_china_money_supply_em", "macro_china_money_supply"),
        date_col="月份",
        value_col="货币和准货币(M2)-同比增长",
        unit="%",
        lag_months=2,
        expected_start="2012-01-01",
        expected_end_min="2021-12-01",
        meaning="Broad Money Supply (M2) month-end balance year-over-year growth rate (%)",
        release_rule="Published mid-month (~10th-15th of M+1); whole-month conservative availability starts at M+2.",
        upstream_institution="People's Bank of China (PBoC) (via Eastmoney Data Center)",
        source_page="https://data.eastmoney.com/cjsj/hbgyl.html",
        api_endpoint="https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_ECONOMY_CURRENCY_SUPPLY",
    ),
    "CPI_YOY": MacroSeriesSpec(
        name="CPI_YOY",
        ak_functions=("macro_china_cpi",),
        date_col="月份",
        value_col="全国-同比增长",
        unit="%",
        lag_months=2,
        expected_start="2012-01-01",
        expected_end_min="2021-12-01",
        meaning="National Consumer Price Index (CPI) monthly year-over-year change (%)",
        release_rule="Published mid-month (~9th-15th of M+1, 09:30 CST); whole-month conservative availability starts at M+2.",
        upstream_institution="National Bureau of Statistics (NBS) (via Eastmoney Data Center)",
        source_page="https://data.eastmoney.com/cjsj/cpi.html",
        api_endpoint="https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_ECONOMY_CPI",
    ),
    "TSF_INC": MacroSeriesSpec(
        name="TSF_INC",
        ak_functions=("macro_china_social_financing", "macro_china_shrzgm"),
        date_col="月份",
        value_col="社会融资规模增量",
        unit="100m_CNY",
        lag_months=2,
        expected_start="2015-01-01",
        expected_end_min="2021-12-01",
        meaning="Total Social Financing (Aggregate Financing to the Real Economy) monthly increment/flow (亿元, NOT YoY %)",
        release_rule="Published mid-month (~10th-15th of M+1); whole-month conservative availability starts at M+2.",
        upstream_institution="People's Bank of China (PBoC) (via MOFCOM Data Center)",
        source_page="https://data.mofcom.gov.cn/gnmy/shrzgm.shtml",
        api_endpoint="https://data.mofcom.gov.cn/datamofcom/front/gnmy/shrzgmQuery",
    ),
}

REQUIRED_SERIES: Tuple[str, ...] = ("PMI", "M2_YOY", "CPI_YOY", "TSF_INC")
_YYYYMM_RE = re.compile(r"^(\d{4})(\d{2})$")
_YYYY_MM_RE = re.compile(r"^(\d{4})[-/.](\d{1,2})(?:[-/.]\d{1,2})?$")


def parse_month(s: pd.Series) -> pd.Series:
    """Parse Chinese/compact/ISO month strings into normalized month-start Timestamps (YYYY-MM-01)."""
    def _one(val: Any) -> pd.Timestamp:
        if val is None or (isinstance(val, float) and np.isnan(val)):
            return pd.NaT
        txt = str(val).strip()
        if not txt or txt.lower() in ("nan", "nat", "none"):
            return pd.NaT
        txt = txt.replace("年", "-").replace("月份", "").replace("月", "").strip()
        m6 = _YYYYMM_RE.match(txt)
        if m6:
            yr, mo = int(m6.group(1)), int(m6.group(2))
            if 1900 <= yr <= 2100 and 1 <= mo <= 12:
                return pd.Timestamp(year=yr, month=mo, day=1)
            return pd.NaT
        m_iso = _YYYY_MM_RE.match(txt)
        if m_iso:
            yr, mo = int(m_iso.group(1)), int(m_iso.group(2))
            if 1900 <= yr <= 2100 and 1 <= mo <= 12:
                return pd.Timestamp(year=yr, month=mo, day=1)
            return pd.NaT
        ts = pd.to_datetime(txt, errors="coerce")
        if pd.isna(ts):
            return pd.NaT
        return pd.Timestamp(year=ts.year, month=ts.month, day=1)

    return pd.Series([_one(v) for v in s], index=s.index, dtype="datetime64[ns]")


def normalize_and_validate_series(
    raw_df: pd.DataFrame,
    spec: MacroSeriesSpec,
    min_rows: int = 60,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Clean, deduplicate, sort and validate a raw macro DataFrame against its MacroSeriesSpec."""
    if raw_df is None or raw_df.empty:
        raise ValueError(f"{spec.name}: upstream returned an empty DataFrame")
    for col in (spec.date_col, spec.value_col):
        if col not in raw_df.columns:
            raise KeyError(f"{spec.name}: missing expected column {col!r} in {list(raw_df.columns)}")

    dates = parse_month(raw_df[spec.date_col])
    vals = pd.to_numeric(raw_df[spec.value_col], errors="coerce")
    raw_total = int(len(raw_df))
    dropped_na = int((dates.isna() | ~np.isfinite(vals)).sum())

    clean = pd.DataFrame({"date": dates, "value": vals})
    clean = clean.loc[clean["date"].notna() & np.isfinite(clean["value"])].copy()
    if clean.empty:
        raise ValueError(f"{spec.name}: 0 valid numeric rows after parsing {spec.date_col!r}/{spec.value_col!r}")

    dup_count = int(clean.duplicated(subset=["date"]).sum())
    if dup_count > 0:
        clean = clean.drop_duplicates(subset=["date"], keep="first")

    clean = clean.sort_values("date", kind="mergesort").reset_index(drop=True)
    if len(clean) < min_rows:
        raise ValueError(f"{spec.name}: insufficient history ({len(clean)} rows < {min_rows})")

    min_dt = clean["date"].iloc[0]
    max_dt = clean["date"].iloc[-1]
    exp_start = pd.Timestamp(spec.expected_start)
    exp_end = pd.Timestamp(spec.expected_end_min)
    if min_dt > exp_start:
        raise ValueError(f"{spec.name}: history starts at {min_dt.date()}, later than required {exp_start.date()}")
    if max_dt < exp_end:
        raise ValueError(f"{spec.name}: history ends at {max_dt.date()}, earlier than required {exp_end.date()}")

    avail_period = clean["date"].dt.to_period("M") + int(spec.lag_months)
    clean["available_month"] = avail_period.astype(str)
    clean["unit"] = spec.unit

    # Audit 2012-01 .. 2021-12 reference-month coverage
    target_months = pd.period_range("2012-01", "2021-12", freq="M")
    present_months = pd.PeriodIndex(clean["date"].dt.to_period("M"))
    in_2012_2021 = target_months.isin(present_months)
    missing_2012_2021 = [str(p) for p in target_months[~in_2012_2021]]

    # Within [max(2012-01, min_dt), 2021-12], check internal gaps
    active_target = pd.period_range(max(pd.Period("2012-01", "M"), min_dt.to_period("M")), pd.Period("2021-12", "M"), freq="M")
    internal_gaps = [str(p) for p in active_target[~active_target.isin(present_months)]]
    if len(internal_gaps) > 3:
        raise ValueError(f"{spec.name}: too many internal monthly gaps ({len(internal_gaps)}): {internal_gaps[:10]}")

    out_df = clean.copy()
    out_df["date"] = out_df["date"].dt.strftime("%Y-%m-%d")

    stats: Dict[str, Any] = {
        "series": spec.name,
        "unit": spec.unit,
        "publication_lag_months": spec.lag_months,
        "raw_rows": raw_total,
        "dropped_invalid_rows": dropped_na,
        "deduplicated_rows": dup_count,
        "valid_rows": int(len(out_df)),
        "min_date": str(min_dt.date()),
        "max_date": str(max_dt.date()),
        "coverage_2012_2021_months": int(in_2012_2021.sum()),
        "missing_2012_2021_months": missing_2012_2021,
        "internal_gaps_after_start": internal_gaps,
        "sample_head": out_df.head(3).to_dict(orient="records"),
        "sample_2020_2021": out_df[out_df["date"].between("2020-10-01", "2021-03-01")].head(4).to_dict(orient="records"),
        "sample_tail": out_df.tail(3).to_dict(orient="records"),
    }
    return out_df, stats


def _resolve_ak_callable(ak_mod: Any, fn_names: Sequence[str]) -> Tuple[str, Callable[[], pd.DataFrame]]:
    for fn_name in fn_names:
        fn = getattr(ak_mod, fn_name, None)
        if callable(fn):
            return fn_name, fn
    raise AttributeError(f"none of {list(fn_names)} found in akshare {getattr(ak_mod, '__version__', 'unknown')}")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch_all(out_dir: Path, ak_module: Any = None) -> Tuple[int, Dict[str, Any]]:
    """Fetch all required macro series, atomically write validated CSVs, and return (exit_code, report)."""
    if ak_module is None:
        import akshare as ak_module  # type: ignore[no-redef]

    out_dir.mkdir(parents=True, exist_ok=True)
    # Remove any legacy mislabelled TSF_YOY.csv if present so stale names cannot linger
    stale_tsf = out_dir / "TSF_YOY.csv"
    if stale_tsf.exists():
        stale_tsf.unlink()

    fetched_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    ak_ver = str(getattr(ak_module, "__version__", "unknown"))
    succeeded: Dict[str, Any] = {}
    failed: Dict[str, str] = {}

    for name in REQUIRED_SERIES:
        spec = MACRO_SPECS[name]
        try:
            used_fn, fn = _resolve_ak_callable(ak_module, spec.ak_functions)
            raw_df = fn()
            raw_cols = [str(c) for c in raw_df.columns]
            out_df, stats = normalize_and_validate_series(raw_df, spec)
            csv_path = out_dir / f"{name}.csv"
            tmp_path = out_dir / f".{name}.csv.tmp"
            out_df.to_csv(tmp_path, index=False)
            tmp_path.replace(csv_path)
            sha = _sha256_file(csv_path)
            stats.update({
                "akshare_function": used_fn,
                "date_col": spec.date_col,
                "value_col": spec.value_col,
                "raw_columns": raw_cols,
                "meaning": spec.meaning,
                "release_rule": spec.release_rule,
                "upstream_institution": spec.upstream_institution,
                "source_page": spec.source_page,
                "api_endpoint": spec.api_endpoint,
                "csv_file": f"{name}.csv",
                "sha256": sha,
                "bytes": csv_path.stat().st_size,
            })
            succeeded[name] = stats
            print(
                f"[OK] {name:8s} ({used_fn}) -> {stats['valid_rows']:3d} rows "
                f"{stats['min_date']}..{stats['max_date']} | 2012-2021={stats['coverage_2012_2021_months']}/120 "
                f"| unit={spec.unit} | lag=+{spec.lag_months}M | sha256={sha[:16]}"
            )
        except Exception as e:
            failed[name] = f"{type(e).__name__}: {e}"
            print(f"[FAIL] {name:8s}: {type(e).__name__}: {e}", file=sys.stderr)

    manifest = {
        "fetched_at": fetched_at,
        "akshare_version": ak_ver,
        "required_series": list(REQUIRED_SERIES),
        "status": "complete" if not failed else ("partial_failure" if succeeded else "failed"),
        "succeeded": succeeded,
        "failed": failed,
    }
    meta_path = out_dir / "macro_manifest.json"
    tmp_meta = out_dir / ".macro_manifest.json.tmp"
    tmp_meta.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_meta.replace(meta_path)

    if not failed:
        return 0, manifest
    if succeeded:
        print(
            f"[PARTIAL FAILURE] {len(succeeded)}/{len(REQUIRED_SERIES)} series succeeded; "
            f"failed={list(failed.keys())}",
            file=sys.stderr,
        )
        return 2, manifest
    return 1, manifest


def verify_offline_cache(out_dir: Path) -> Tuple[int, Dict[str, Any]]:
    """Offline check of existing CSVs in out_dir without importing or calling AkShare."""
    results: Dict[str, Any] = {}
    errors: Dict[str, str] = {}
    meta_path = out_dir / "macro_manifest.json"
    manifest_sha: Dict[str, str] = {}
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        for k, v in meta.get("succeeded", {}).items():
            if isinstance(v, dict) and "sha256" in v:
                manifest_sha[k] = str(v["sha256"])

    for name in REQUIRED_SERIES:
        spec = MACRO_SPECS[name]
        fp = out_dir / f"{name}.csv"
        if not fp.exists():
            errors[name] = f"missing cache file {fp}"
            continue
        try:
            df = pd.read_csv(fp)
            for col in ("date", "value"):
                if col not in df.columns:
                    raise ValueError(f"missing column {col!r}")
            if df.empty:
                raise ValueError("CSV is empty")
            dates = pd.to_datetime(df["date"], format="%Y-%m-%d", errors="raise")
            vals = pd.to_numeric(df["value"], errors="raise")
            if not np.isfinite(vals).all():
                raise ValueError("non-finite values found")
            if dates.duplicated().any():
                raise ValueError("duplicate dates found")
            if not dates.is_monotonic_increasing:
                raise ValueError("dates are not sorted ascending")
            if dates.iloc[0] > pd.Timestamp(spec.expected_start):
                raise ValueError(f"start {dates.iloc[0].date()} > {spec.expected_start}")
            if dates.iloc[-1] < pd.Timestamp(spec.expected_end_min):
                raise ValueError(f"end {dates.iloc[-1].date()} < {spec.expected_end_min}")
            sha = _sha256_file(fp)
            if name in manifest_sha and manifest_sha[name] != sha:
                raise ValueError(f"sha256 mismatch vs macro_manifest.json ({sha[:16]} != {manifest_sha[name][:16]})")
            results[name] = {
                "rows": int(len(df)),
                "min_date": str(dates.iloc[0].date()),
                "max_date": str(dates.iloc[-1].date()),
                "sha256": sha,
            }
            print(f"[OFFLINE OK] {name:8s}: {len(df):3d} rows {dates.iloc[0].date()}..{dates.iloc[-1].date()} sha256={sha[:16]}")
        except Exception as e:
            errors[name] = f"{type(e).__name__}: {e}"
            print(f"[OFFLINE FAIL] {name:8s}: {e}", file=sys.stderr)

    return (0 if not errors else 1), {"verified": results, "errors": errors}


def main() -> None:
    ap = argparse.ArgumentParser(description="Fetch or offline-verify macro CSV cache (zero LLM cost).")
    ap.add_argument("--out-dir", default="data/macro", help="Macro cache directory relative to project root")
    ap.add_argument("--verify-only", action="store_true", help="Verify offline CSV cache without network calls")
    args = ap.parse_args()

    out_dir = resolve_path(args.out_dir)
    if args.verify_only:
        code, _ = verify_offline_cache(out_dir)
    else:
        code, _ = fetch_all(out_dir)
    sys.exit(code)


if __name__ == "__main__":
    main()
