"""Zero-cost keyless offline reproducibility & integrity verifier for AlphaGodel (Owner: P3).

Verifies:
1. Triple manifest integrity:
   - 45-item protected kernel manifest (alphagodel/core/MANIFEST.sha256.json)
   - Qlib binary snapshot manifest (data/qlib_manifest.json via build_data_manifest.py --verify-only;
     gracefully records "skipped_missing_cn_data" when cn_data is absent unless --require-cn-data is passed)
   - Offline macro CSV cache (data/macro/*.csv via fetch_macro.py --verify-only)
2. Decimal ledger recomputation & 11 non-empty W2 cache 1:1 matching:
   - Exact Decimal arithmetic at 0.04 / 2.00 / 8.00 RMB per 1M tokens
   - Historical 93-row prefix SHA-256 preservation & full-file SHA-256 invariance across replays
3. Keyless offline replay (via scripts/replay_w2.py) into /tmp/alphagodel_repro_check_*:
   - --mode quick: w2_e4, w2_e3c, w2_b2/portfolio
   - --mode full: all 15 W2 artifacts (8 runs + 7 portfolio dirs)
4. Optional --check-final <dir> read-only schema validation of lockbox outputs (zero Qlib calls).
5. Optional --print-bundle-manifest listing minimal TA reproduction bundle files & byte sizes.

NEVER reads .env, NEVER makes paid LLM API calls, NEVER runs 05_final_test.py or reads meta_valid/final_test.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import PROJECT_ROOT, load_config, resolve_path  # noqa: E402
from alphagodel.core.integrity import sha256_file, verify  # noqa: E402

# Canonical W2 / T05R invariants (from SPEC.md & R03 forensic audit)
CANONICAL_MANIFEST_SHA256 = "77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773"
CANONICAL_MANIFEST_ITEMS = 45
CANONICAL_LEDGER_ROWS = 2930
CANONICAL_PREFIX_93_SHA256 = "5172a317b333994e7d75e6c19e54c184ac01cbe4bc5e9aba443a17d5a430ea1c"
CANONICAL_LEDGER_SHA256 = "e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c"
CANONICAL_TOTAL_RMB = Decimal("11.52704708")

PRICE_CACHE_HIT = Decimal("0.04")
PRICE_CACHE_MISS = Decimal("2.00")
PRICE_OUTPUT = Decimal("8.00")
ONE_MILLION = Decimal("1000000")

# 11 non-empty W2 LLM caches mapped 1:1 to ledger task_key
W2_TASK_TO_CACHE_REL: Dict[str, str] = {
    "w2_e1": "w2_e1/llm_cache.jsonl",
    "w2_b2": "w2_b2/llm_cache.jsonl",
    "w2_e3a": "w2_e3a/llm_cache.jsonl",
    "w2_e3b": "w2_e3b/llm_cache.jsonl",
    "w2_e3c": "w2_e3c/llm_cache.jsonl",
    "w2_e3d": "w2_e3d/llm_cache.jsonl",
    "w2_e4": "w2_e4/llm_cache.jsonl",
    "w2_b2_portfolio": "w2_b2/portfolio/llm_cache.jsonl",
    "w2_b3_portfolio": "w2_b3/portfolio/llm_cache.jsonl",
    "w2_e3b_portfolio": "w2_e3b/portfolio/llm_cache.jsonl",
    "w2_e3c_portfolio": "w2_e3c/portfolio/llm_cache.jsonl",
}

QUICK_REPLAY_TARGETS: Tuple[str, ...] = ("w2_e4", "w2_e3c", "w2_b2/portfolio")
FULL_REPLAY_TARGETS: Tuple[str, ...] = (
    "w2_e1",
    "w2_b2",
    "w2_b3",
    "w2_e3a",
    "w2_e3b",
    "w2_e3c",
    "w2_e3d",
    "w2_e4",
    "w2_e1/portfolio",
    "w2_b2/portfolio",
    "w2_b3/portfolio",
    "w2_e3a/portfolio",
    "w2_e3b/portfolio",
    "w2_e3c/portfolio",
    "w2_e3d/portfolio",
)

# Exact schemas for --check-final (SPEC.md §1.2)
MAIN_AND_ABLATION_COLUMNS = [
    "method",
    "run_name",
    "combiner_mode",
    "combiner",
    "segment",
    "library_size",
    "effective_factors",
    "ic",
    "icir",
    "rank_ic",
    "rank_icir",
    "mean_abs_corr",
    "no_trade",
    "n_days",
    "strategy_nav",
    "bench_nav",
    "excess_nav",
    "excess_annualized_return",
    "information_ratio",
    "excess_max_drawdown",
    "annualized_return",
    "sharpe",
    "max_drawdown",
    "annualized_turnover",
    "win_rate_vs_bench",
    "ours_plus_degenerates_to_b1",
    "note",
]

ROBUSTNESS_E5_COLUMNS = [
    "method",
    "slice",
    "segment",
    "market",
    "benchmark",
    "open_cost",
    "close_cost",
    "topk",
    "n_drop",
    "max_weight",
    "no_trade",
    "n_days",
    "strategy_nav",
    "bench_nav",
    "excess_nav",
    "excess_annualized_return",
    "information_ratio",
    "excess_max_drawdown",
    "annualized_return",
    "sharpe",
    "max_drawdown",
    "annualized_turnover",
    "win_rate_vs_bench",
    "note",
]

ROBUSTNESS_REQUIRED_SLICES = ("csi300", "csi500", "double_cost", "topk_30", "topk_50")
SELECTION_GAP_COLUMNS = [
    "generation",
    "n_factors",
    "rank_ic_factor_valid",
    "rank_ic_meta_valid",
    "rank_ic_test_a",
    "status",
]
NAV_REQUIRED_COLUMNS = [
    "return",
    "cost",
    "turnover",
    "bench",
    "strategy_nav",
    "bench_nav",
    "excess_nav",
]
FINAL_SUMMARY_REQUIRED_KEYS = (
    "schema_version",
    "synthetic",
    "freeze_tag",
    "git_commit",
    "kernel_manifest_sha256",
    "data_identity",
    "ours_plus_degenerates_to_b1",
    "paid_llm_calls_during_final",
    "spent_rmb_during_final",
    "methods",
    "selection_gap_files",
    "robustness_e5_path",
    "audit_dsr_pbo_path",
)


def _sanitized_offline_env() -> Dict[str, str]:
    """Return process environment stripped of all API keys/secrets."""
    env: Dict[str, str] = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if any(tok in ku for tok in ("API_KEY", "SECRET", "TOKEN", "DEEPSEEK", "OPENAI")):
            continue
        env[k] = v
    env["PYTHONNOUSERSITE"] = "1"
    return env


def _reject_non_finite(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant disallowed: {token!r}")


def _load_strict_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_non_finite)


def _write_strict_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    tmp = Path(f"{path}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


# ------------------------------------------------------------------ 1. Triple Manifest Check
def check_kernel_manifest(manifest_path: Path, root: Path = PROJECT_ROOT) -> Dict[str, Any]:
    manifest_path = manifest_path.resolve()
    if not manifest_path.is_file():
        return {"ok": False, "status": "missing", "path": str(manifest_path), "problems": [f"missing: {manifest_path}"]}
    try:
        data = _load_strict_json(manifest_path)
    except Exception as e:
        return {"ok": False, "status": "invalid_json", "path": str(manifest_path), "problems": [str(e)]}

    problems = verify(manifest_path, root=root)
    digest = sha256_file(manifest_path)
    is_canonical = manifest_path == resolve_path("alphagodel/core/MANIFEST.sha256.json").resolve()
    if is_canonical:
        if len(data) != CANONICAL_MANIFEST_ITEMS:
            problems.append(f"expected {CANONICAL_MANIFEST_ITEMS} protected items, got {len(data)}")
        if digest != CANONICAL_MANIFEST_SHA256:
            problems.append(f"manifest sha256 mismatch: {digest} != {CANONICAL_MANIFEST_SHA256}")

    return {
        "ok": len(problems) == 0,
        "status": "verified" if not problems else "failed",
        "path": str(manifest_path),
        "item_count": len(data) if isinstance(data, dict) else 0,
        "sha256": digest,
        "canonical_sha256_match": (digest == CANONICAL_MANIFEST_SHA256) if is_canonical else None,
        "problems": problems,
    }


def check_data_manifest(
    require_cn_data: bool = False,
    qlib_data_dir: Optional[Path] = None,
    qlib_manifest_path: Optional[Path] = None,
) -> Dict[str, Any]:
    cfg = load_config("configs/base.yaml")
    provider = (qlib_data_dir or resolve_path(cfg["data"]["provider_uri"])).resolve()
    qman = (qlib_manifest_path or resolve_path("data/qlib_manifest.json")).resolve()

    if not provider.is_dir():
        if require_cn_data:
            return {
                "ok": False,
                "status": "missing_cn_data",
                "provider_uri": str(provider),
                "qlib_manifest": str(qman),
                "error": f"Qlib cn_data directory missing at {provider} (--require-cn-data set)",
            }
        return {
            "ok": True,
            "status": "skipped_missing_cn_data",
            "provider_uri": str(provider),
            "qlib_manifest": str(qman),
            "qlib_manifest_exists": qman.is_file(),
        }

    if not qman.is_file():
        return {
            "ok": False,
            "status": "missing_qlib_manifest",
            "provider_uri": str(provider),
            "qlib_manifest": str(qman),
            "error": f"Missing {qman}",
        }

    cmd = [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "build_data_manifest.py"),
        "--manifest",
        str(qman),
        "--verify-only",
    ]
    # Note: build_data_manifest.py uses cfg["data"]["provider_uri"] unless config overridden;
    # for standard repo cn_data, run the exact CLI command.
    if qlib_data_dir is None:
        proc = subprocess.run(
            cmd,
            cwd=PROJECT_ROOT,
            env=_sanitized_offline_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        ok = proc.returncode == 0 and "[OK] market=csi300" in proc.stdout and "[OK] market=csi500" in proc.stdout
        return {
            "ok": ok,
            "status": "verified" if ok else "failed",
            "provider_uri": str(provider),
            "qlib_manifest": str(qman),
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        }

    # Custom qlib_data_dir override (unit testing)
    from alphagodel.core.data import compute_dataset_snapshot

    results = {}
    try:
        for mkt in ("csi300", "csi500"):
            cdig, cal_dig, const_dig = compute_dataset_snapshot(
                provider, mkt, cfg["data"].get("benchmark", "SH000300"), manifest_path=qman
            )
            results[mkt] = {"content_digest": cdig, "calendar_digest": cal_dig, "constituents_digest": const_dig}
        return {"ok": True, "status": "verified", "provider_uri": str(provider), "markets": results}
    except Exception as e:
        return {"ok": False, "status": "failed", "provider_uri": str(provider), "error": f"{type(e).__name__}: {e}"}


def check_macro_manifest(macro_dir: Path) -> Dict[str, Any]:
    macro_dir = macro_dir.resolve()
    manifest_file = macro_dir / "macro_manifest.json"
    if not macro_dir.is_dir():
        return {"ok": False, "status": "missing_dir", "macro_dir": str(macro_dir), "error": f"missing {macro_dir}"}
    if not manifest_file.is_file():
        return {
            "ok": False,
            "status": "missing_macro_manifest",
            "macro_dir": str(macro_dir),
            "error": f"missing {manifest_file}",
        }

    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "fetch_macro.py"),
            "--out-dir",
            str(macro_dir),
            "--verify-only",
        ],
        cwd=PROJECT_ROOT,
        env=_sanitized_offline_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    ok = proc.returncode == 0
    return {
        "ok": ok,
        "status": "verified" if ok else "failed",
        "macro_dir": str(macro_dir),
        "macro_manifest_sha256": sha256_file(manifest_file),
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


# ------------------------------------------------------------------ 2. Decimal Ledger & 11 Cache Verification
def verify_ledger_and_caches(
    ledger_path: Path,
    runs_dir: Path,
    expected_rows: Optional[int] = None,
    expected_total_rmb: Optional[Decimal] = None,
    expected_prefix93_sha256: Optional[str] = None,
    require_all_11_w2_caches: Optional[bool] = None,
) -> Dict[str, Any]:
    ledger_path = ledger_path.resolve()
    runs_dir = runs_dir.resolve()
    problems: List[str] = []

    if not ledger_path.is_file():
        return {"ok": False, "status": "missing_ledger", "path": str(ledger_path), "problems": [f"missing {ledger_path}"]}

    res_path = Path(f"{ledger_path}.reservations.json")
    if res_path.exists():
        try:
            res_obj = _load_strict_json(res_path)
            if res_obj.get("reservations"):
                problems.append(f"non-empty active reservations file found: {res_path}")
        except Exception as e:
            problems.append(f"corrupt reservations file {res_path}: {e}")

    raw_bytes = ledger_path.read_bytes()
    sha_before = hashlib.sha256(raw_bytes).hexdigest()
    raw_lines = raw_bytes.splitlines(keepends=True)
    nonempty_raw = [ln for ln in raw_lines if ln.strip()]

    is_canonical_ledger = ledger_path == resolve_path("runs/LEDGER.jsonl").resolve()
    is_canonical_runs = runs_dir == resolve_path("runs").resolve()
    if expected_rows is None and is_canonical_ledger:
        expected_rows = CANONICAL_LEDGER_ROWS
    if expected_total_rmb is None and is_canonical_ledger:
        expected_total_rmb = CANONICAL_TOTAL_RMB
    if expected_prefix93_sha256 is None and is_canonical_ledger:
        expected_prefix93_sha256 = CANONICAL_PREFIX_93_SHA256
    if require_all_11_w2_caches is None:
        require_all_11_w2_caches = is_canonical_runs

    prefix93_sha: Optional[str] = None
    if len(nonempty_raw) >= 93:
        prefix93_sha = hashlib.sha256(b"".join(nonempty_raw[:93])).hexdigest()
        if expected_prefix93_sha256 and prefix93_sha != expected_prefix93_sha256:
            problems.append(
                f"first-93-row prefix SHA-256 mismatch: {prefix93_sha} != {expected_prefix93_sha256}"
            )
    elif expected_prefix93_sha256:
        problems.append(f"expected >= 93 rows for prefix check, got {len(nonempty_raw)}")

    total_dec = Decimal("0")
    by_budget_dec: Dict[str, Decimal] = {}
    by_task_dec: Dict[str, Decimal] = {}
    task_tokens: Dict[str, List[Tuple[int, int, int]]] = {}
    max_row_diff = Decimal("0")
    uncertain_count = 0

    for idx, raw_ln in enumerate(nonempty_raw, start=1):
        try:
            rec = json.loads(raw_ln.decode("utf-8"), parse_constant=_reject_non_finite)
        except Exception as e:
            problems.append(f"corrupt JSON at ledger row {idx}: {e}")
            continue
        for req_field in ("prompt_tokens", "cached_tokens", "completion_tokens", "cost_rmb"):
            if req_field not in rec:
                problems.append(f"row {idx}: missing field {req_field!r}")
                continue
        if problems and len(problems) > 20:
            break

        try:
            pt = int(rec["prompt_tokens"])
            ct = int(rec["cached_tokens"])
            ot = int(rec["completion_tokens"])
            recorded_cost = Decimal(str(rec["cost_rmb"]))
        except (ValueError, TypeError, InvalidOperation) as e:
            problems.append(f"row {idx}: invalid numeric fields: {e}")
            continue

        if pt < 0 or ct < 0 or ot < 0 or ct > pt:
            problems.append(f"row {idx}: invalid token counts prompt={pt}, cached={ct}, completion={ot}")
            continue

        billing_status = rec.get("billing_status", "settled")
        if billing_status == "uncertain_retained":
            uncertain_count += 1
        elif billing_status != "settled":
            problems.append(f"row {idx}: unexpected billing_status={billing_status!r}")

        miss = pt - ct
        exact_cost = (
            Decimal(ct) * PRICE_CACHE_HIT + Decimal(miss) * PRICE_CACHE_MISS + Decimal(ot) * PRICE_OUTPUT
        ) / ONE_MILLION
        row_diff = abs(exact_cost - recorded_cost)
        if row_diff > max_row_diff:
            max_row_diff = row_diff
        if billing_status == "settled" and row_diff > Decimal("1e-12"):
            problems.append(
                f"row {idx}: cost_rmb mismatch recorded={recorded_cost} vs Decimal={exact_cost} (diff={row_diff})"
            )

        total_dec += exact_cost
        meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
        tkey = str(rec.get("task_key") or meta.get("task_key") or "").strip()
        bkey = str(rec.get("budget_key") or ("dev" if tkey == "t02" else rec.get("experiment") or "")).strip()
        if bkey:
            by_budget_dec[bkey] = by_budget_dec.get(bkey, Decimal("0")) + exact_cost
        if tkey:
            by_task_dec[tkey] = by_task_dec.get(tkey, Decimal("0")) + exact_cost
            task_tokens.setdefault(tkey, []).append((pt, ct, ot))

    if uncertain_count > 0:
        problems.append(f"found {uncertain_count} uncertain_retained rows in ledger")
    if expected_rows is not None and len(nonempty_raw) != expected_rows:
        problems.append(f"row count mismatch: {len(nonempty_raw)} != {expected_rows}")
    if expected_total_rmb is not None and total_dec != expected_total_rmb:
        problems.append(f"Decimal total mismatch: {total_dec} != {expected_total_rmb}")
    if is_canonical_ledger and sha_before != CANONICAL_LEDGER_SHA256:
        problems.append(f"canonical ledger sha256 mismatch: {sha_before} != {CANONICAL_LEDGER_SHA256}")

    # 1:1 W2 cache cross-check
    cache_matches: Dict[str, Any] = {}
    matched_count = 0
    for tkey, rel in W2_TASK_TO_CACHE_REL.items():
        cpath = runs_dir / rel
        in_ledger = tkey in task_tokens
        on_disk = cpath.is_file()
        if not require_all_11_w2_caches and not in_ledger and not on_disk:
            continue
        if not on_disk:
            problems.append(f"missing W2 cache for task {tkey}: {cpath}")
            cache_matches[tkey] = {"ok": False, "error": "missing_cache_file"}
            continue
        if not in_ledger:
            problems.append(f"cache present for task {tkey} ({cpath}) but 0 matching rows in ledger")
            cache_matches[tkey] = {"ok": False, "error": "missing_ledger_rows"}
            continue

        c_tokens: List[Tuple[int, int, int]] = []
        try:
            for c_idx, cline in enumerate(cpath.read_text(encoding="utf-8").splitlines(), start=1):
                if not cline.strip():
                    continue
                crec = json.loads(cline)
                u = crec.get("usage", {})
                c_tokens.append(
                    (int(u["prompt_tokens"]), int(u.get("cached_tokens", 0)), int(u["completion_tokens"]))
                )
        except Exception as e:
            problems.append(f"corrupt cache {cpath} at line {c_idx}: {e}")
            cache_matches[tkey] = {"ok": False, "error": str(e)}
            continue

        l_tokens = sorted(task_tokens[tkey])
        c_tokens_sorted = sorted(c_tokens)
        exact_1_to_1 = len(c_tokens) > 0 and l_tokens == c_tokens_sorted
        if not exact_1_to_1:
            problems.append(
                f"1:1 cache/ledger mismatch for {tkey}: ledger_rows={len(l_tokens)}, cache_rows={len(c_tokens)}"
            )
        else:
            matched_count += 1
        cache_matches[tkey] = {
            "ok": exact_1_to_1,
            "cache_path": str(cpath),
            "ledger_rows": len(l_tokens),
            "cache_rows": len(c_tokens),
        }

    return {
        "ok": len(problems) == 0,
        "status": "verified" if not problems else "failed",
        "ledger_path": str(ledger_path),
        "sha256_before": sha_before,
        "row_count": len(nonempty_raw),
        "prefix_93_sha256": prefix93_sha,
        "total_rmb_decimal": str(total_dec),
        "max_row_diff_rmb": str(max_row_diff),
        "uncertain_retained_rows": uncertain_count,
        "by_budget_key_rmb": {k: str(v) for k, v in sorted(by_budget_dec.items())},
        "by_task_key_rmb": {k: str(v) for k, v in sorted(by_task_dec.items())},
        "w2_cache_matched_count": matched_count,
        "w2_cache_matches": cache_matches,
        "problems": problems,
    }


# ------------------------------------------------------------------ 3. Keyless Offline Replay
def run_keyless_replays(
    runs_dir: Path,
    targets: Iterable[str],
    macos_network_sandbox: bool = False,
    keep_replay_dirs: bool = False,
) -> Dict[str, Any]:
    runs_dir = runs_dir.resolve()
    env = _sanitized_offline_env()
    results: Dict[str, Any] = {}
    problems: List[str] = []

    for rel in targets:
        src = (runs_dir / rel).resolve()
        slug = rel.replace("/", "_")
        out = Path(f"/tmp/alphagodel_repro_check_{os.getpid()}_{slug}_{uuid.uuid4().hex[:6]}")
        if not src.is_dir():
            problems.append(f"replay source missing: {src}")
            results[rel] = {"ok": False, "status": "missing_source", "source": str(src)}
            continue

        cmd = [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "replay_w2.py"),
            "--source",
            str(src),
            "--out",
            str(out),
        ]
        if macos_network_sandbox:
            cmd.append("--macos-network-sandbox")

        try:
            proc = subprocess.run(
                cmd,
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                problems.append(f"replay failed for {rel} (rc={proc.returncode}): {proc.stderr.strip()}")
                results[rel] = {
                    "ok": False,
                    "status": "replay_failed",
                    "returncode": proc.returncode,
                    "out": str(out),
                    "stderr": proc.stderr.strip()[-1000:],
                }
                continue

            ver_path = out / "replay_verification.json"
            if not ver_path.is_file():
                problems.append(f"missing replay_verification.json for {rel}")
                results[rel] = {"ok": False, "status": "missing_verification_json", "out": str(out)}
                continue

            ver = _load_strict_json(ver_path)
            parity_ok = bool(ver.get("artifact_parity")) and all(ver["artifact_parity"].values())
            ok = (
                ver.get("status") == "verified"
                and ver.get("cache_misses") == 0
                and ver.get("paid_calls") == 0
                and float(ver.get("spent_rmb", -1)) == 0.0
                and ver.get("keyless") is True
                and ver.get("python_inet_blocked") is True
                and ver.get("ledger_unchanged") is True
                and parity_ok
            )
            if not ok:
                problems.append(f"replay verification contract failed for {rel}: {ver}")
            results[rel] = {
                "ok": ok,
                "status": ver.get("status"),
                "scope": ver.get("scope"),
                "out": str(out),
                "cache_misses": ver.get("cache_misses"),
                "paid_calls": ver.get("paid_calls"),
                "spent_rmb": ver.get("spent_rmb"),
                "keyless": ver.get("keyless"),
                "python_inet_blocked": ver.get("python_inet_blocked"),
                "ledger_unchanged": ver.get("ledger_unchanged"),
                "artifact_parity": ver.get("artifact_parity"),
            }
        finally:
            if not keep_replay_dirs and out.exists():
                shutil.rmtree(out, ignore_errors=True)

    return {
        "ok": len(problems) == 0,
        "targets_checked": len(results),
        "results": results,
        "problems": problems,
    }


# ------------------------------------------------------------------ 4. Read-only Lockbox Schema Validator
def _check_csv_schema(path: Path, expected_cols: List[str], min_rows: int = 1) -> Tuple[bool, Dict[str, Any]]:
    if not path.is_file():
        return False, {"ok": False, "error": f"missing file: {path}"}
    if path.stat().st_size == 0:
        return False, {"ok": False, "error": f"empty file: {path}"}
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        rows = list(reader)
    if not rows:
        return False, {"ok": False, "error": f"no header in {path}"}
    header = rows[0]
    data_rows = rows[1:]
    if header != expected_cols:
        return False, {
            "ok": False,
            "error": f"header mismatch in {path.name}: got {header}, expected {expected_cols}",
        }
    if len(data_rows) < min_rows:
        return False, {"ok": False, "error": f"expected >= {min_rows} data rows in {path.name}, got {len(data_rows)}"}
    return True, {"ok": True, "rows": len(data_rows), "bytes": path.stat().st_size}


def check_final_dir(final_dir: Path) -> Dict[str, Any]:
    """Strictly read-only presence and schema validator for lockbox output dir (zero Qlib calls)."""
    final_dir = final_dir.resolve()
    problems: List[str] = []
    checks: Dict[str, Any] = {}

    if not final_dir.is_dir():
        return {"ok": False, "final_dir": str(final_dir), "problems": [f"missing final_dir: {final_dir}"]}

    # Lock files
    lock_file = final_dir / "FINAL_TEST.lock"
    if not lock_file.is_file() or lock_file.stat().st_size == 0:
        problems.append(f"missing or empty lock file: {lock_file}")
        checks["local_lock"] = {"ok": False, "path": str(lock_file)}
    else:
        lines = [ln for ln in lock_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        valid_lines = all(("runs=" in ln and "out_dir=" in ln and "reason=" in ln) for ln in lines)
        if not lines or not valid_lines:
            problems.append(f"malformed FINAL_TEST.lock entries in {lock_file}")
        checks["local_lock"] = {"ok": bool(lines and valid_lines), "path": str(lock_file), "entries": len(lines)}

    canonical_final = resolve_path("runs/final").resolve()
    if final_dir == canonical_final:
        root_lock = resolve_path("runs/FINAL_TEST.lock")
        if not root_lock.is_file() or root_lock.stat().st_size == 0:
            problems.append(f"missing or empty canonical root lock: {root_lock}")
            checks["root_lock"] = {"ok": False, "path": str(root_lock)}
        else:
            root_lines = [ln for ln in root_lock.read_text(encoding="utf-8").splitlines() if ln.strip()]
            checks["root_lock"] = {"ok": len(root_lines) >= 1, "path": str(root_lock), "entries": len(root_lines)}

    # Core CSV tables
    for fname in ("main_results_table.csv", "ablation_table.csv"):
        ok_csv, info = _check_csv_schema(final_dir / fname, MAIN_AND_ABLATION_COLUMNS)
        if not ok_csv:
            problems.append(info["error"])
        checks[fname] = info

    ok_e5_csv, info_e5_csv = _check_csv_schema(final_dir / "robustness_e5.csv", ROBUSTNESS_E5_COLUMNS)
    if not ok_e5_csv:
        problems.append(info_e5_csv["error"])
    checks["robustness_e5.csv"] = info_e5_csv

    # final_summary.json
    sum_path = final_dir / "final_summary.json"
    if not sum_path.is_file():
        problems.append(f"missing {sum_path}")
        checks["final_summary.json"] = {"ok": False, "error": "missing"}
    else:
        try:
            sdoc = _load_strict_json(sum_path)
            missing_keys = [k for k in FINAL_SUMMARY_REQUIRED_KEYS if k not in sdoc]
            sum_errs: List[str] = []
            if missing_keys:
                sum_errs.append(f"missing keys: {missing_keys}")
            if sdoc.get("schema_version") != "final_summary_v1":
                sum_errs.append(f"unexpected schema_version={sdoc.get('schema_version')!r}")
            if sdoc.get("paid_llm_calls_during_final") != 0:
                sum_errs.append(f"paid_llm_calls_during_final={sdoc.get('paid_llm_calls_during_final')!r} != 0")
            if float(sdoc.get("spent_rmb_during_final", -1)) != 0.0:
                sum_errs.append(f"spent_rmb_during_final={sdoc.get('spent_rmb_during_final')!r} != 0.0")
            ok_sum = len(sum_errs) == 0
            if not ok_sum:
                problems.extend(sum_errs)
            checks["final_summary.json"] = {"ok": ok_sum, "errors": sum_errs}
        except Exception as e:
            problems.append(f"invalid final_summary.json: {e}")
            checks["final_summary.json"] = {"ok": False, "error": str(e)}

    # robustness_e5.json
    e5j_path = final_dir / "robustness_e5.json"
    if not e5j_path.is_file():
        problems.append(f"missing {e5j_path}")
        checks["robustness_e5.json"] = {"ok": False, "error": "missing"}
    else:
        try:
            e5doc = _load_strict_json(e5j_path)
            e5_errs: List[str] = []
            if e5doc.get("schema_version") != "robustness_e5_v1":
                e5_errs.append(f"unexpected schema_version={e5doc.get('schema_version')!r}")
            slices = e5doc.get("slices", [])
            missing_slices = [s for s in ROBUSTNESS_REQUIRED_SLICES if s not in slices]
            if missing_slices:
                e5_errs.append(f"missing slices: {missing_slices}")
            if not isinstance(e5doc.get("rows"), list) or len(e5doc["rows"]) == 0:
                e5_errs.append("empty or non-list 'rows'")
            ok_e5j = len(e5_errs) == 0
            if not ok_e5j:
                problems.extend(e5_errs)
            checks["robustness_e5.json"] = {"ok": ok_e5j, "rows": len(e5doc.get("rows", [])), "errors": e5_errs}
        except Exception as e:
            problems.append(f"invalid robustness_e5.json: {e}")
            checks["robustness_e5.json"] = {"ok": False, "error": str(e)}

    # audit_dsr_pbo.json
    audit_path = final_dir / "audit_dsr_pbo.json"
    if not audit_path.is_file():
        problems.append(f"missing {audit_path}")
        checks["audit_dsr_pbo.json"] = {"ok": False, "error": "missing"}
    else:
        try:
            adoc = _load_strict_json(audit_path)
            a_errs: List[str] = []
            if adoc.get("schema_version") != "audit_dsr_pbo_v1":
                a_errs.append(f"unexpected schema_version={adoc.get('schema_version')!r}")
            if not isinstance(adoc.get("n_trials"), int) or adoc["n_trials"] < 1:
                a_errs.append(f"invalid n_trials={adoc.get('n_trials')!r}")
            if not isinstance(adoc.get("dsr"), dict) or not adoc["dsr"]:
                a_errs.append("missing or empty 'dsr' dict")
            if not isinstance(adoc.get("pbo"), dict):
                a_errs.append("missing 'pbo' dict")
            ok_a = len(a_errs) == 0
            if not ok_a:
                problems.extend(a_errs)
            checks["audit_dsr_pbo.json"] = {"ok": ok_a, "n_trials": adoc.get("n_trials"), "errors": a_errs}
        except Exception as e:
            problems.append(f"invalid audit_dsr_pbo.json: {e}")
            checks["audit_dsr_pbo.json"] = {"ok": False, "error": str(e)}

    # selection_gap_*.csv
    gap_files = sorted(final_dir.glob("selection_gap_*.csv"))
    gap_checks: Dict[str, Any] = {}
    if not gap_files:
        problems.append(f"no selection_gap_*.csv files found in {final_dir}")
    else:
        for gf in gap_files:
            ok_g, info_g = _check_csv_schema(gf, SELECTION_GAP_COLUMNS)
            if not ok_g:
                problems.append(info_g["error"])
            gap_checks[gf.name] = info_g
    if final_dir == canonical_final:
        for req_gap in ("selection_gap_w2_e1.csv", "selection_gap_w2_e3a.csv", "selection_gap_w2_e3d.csv"):
            if req_gap not in gap_checks:
                problems.append(f"missing expected canonical gap file: {final_dir / req_gap}")
    checks["selection_gap"] = gap_checks

    # nav/*.csv
    nav_dir = final_dir / "nav"
    nav_checks: Dict[str, Any] = {}
    if not nav_dir.is_dir():
        problems.append(f"missing nav directory: {nav_dir}")
    else:
        nav_files = sorted(nav_dir.glob("*.csv"))
        if not nav_files:
            problems.append(f"no CSV files found in {nav_dir}")
        for nf in nav_files:
            with nf.open("r", encoding="utf-8", newline="") as f:
                rows = list(csv.reader(f))
            if len(rows) < 2:
                err = f"nav CSV {nf.name} has < 1 data row"
                problems.append(err)
                nav_checks[nf.name] = {"ok": False, "error": err}
                continue
            header = rows[0]
            missing_cols = [c for c in NAV_REQUIRED_COLUMNS if c not in header]
            if missing_cols:
                err = f"nav CSV {nf.name} missing required columns {missing_cols}"
                problems.append(err)
                nav_checks[nf.name] = {"ok": False, "error": err}
            else:
                nav_checks[nf.name] = {"ok": True, "rows": len(rows) - 1}
    checks["nav"] = {"count": len(nav_checks), "all_ok": all(v.get("ok") for v in nav_checks.values()) if nav_checks else False}

    return {"ok": len(problems) == 0, "final_dir": str(final_dir), "checks": checks, "problems": problems}


# ------------------------------------------------------------------ 5. TA Minimal Bundle Manifest
def collect_bundle_manifest(
    runs_dir: Optional[Path] = None,
    ledger_path: Optional[Path] = None,
    macro_dir: Optional[Path] = None,
    root: Path = PROJECT_ROOT,
) -> Dict[str, Any]:
    """List minimal untracked artifact paths & byte sizes needed for TA keyless reproduction."""
    runs_base = (runs_dir or resolve_path("runs")).resolve()
    ledger = (ledger_path or (runs_base / "LEDGER.jsonl")).resolve()
    macro_base = (macro_dir or resolve_path("data/macro")).resolve()

    candidates: List[Path] = []
    if ledger.is_file():
        candidates.append(ledger)
    for w2_dir in sorted(runs_base.glob("w2_*")):
        if w2_dir.name in ("w2_evidence", "w2_replays", "w2_replay_initial_portfolios"):
            continue
        if w2_dir.is_dir():
            for fname in (
                "run_manifest.json",
                "llm_cache.jsonl",
                "library.json",
                "playbook.json",
                "inner_result.json",
                "checkpoint.json",
                "lineage.mmd",
                "honeypot_result.json",
                "run_metrics.json",
                "trace.jsonl",
            ):
                p = w2_dir / fname
                if p.is_file():
                    candidates.append(p)
            pdir = w2_dir / "portfolio"
            if pdir.is_dir():
                for pf in sorted(pdir.iterdir()):
                    if pf.is_file():
                        candidates.append(pf)

    # Genomes archive (for outer runs)
    archive_root = root / "genomes" / "archive"
    if archive_root.is_dir():
        for w2_arch in sorted(archive_root.glob("w2_*")):
            for fp in sorted(w2_arch.rglob("*")):
                if fp.is_file():
                    candidates.append(fp)

    # Macro CSVs + manifests
    if macro_base.is_dir():
        for mp in sorted(macro_base.glob("*.csv")):
            if mp.is_file():
                candidates.append(mp)
        mman = macro_base / "macro_manifest.json"
        if mman.is_file():
            candidates.append(mman)

    qman = root / "data" / "qlib_manifest.json"
    if qman.is_file():
        candidates.append(qman)

    # Deduplicate preserving order
    seen: set[Path] = set()
    entries: List[Dict[str, Any]] = []
    total_bytes = 0
    for p in candidates:
        rp = p.resolve()
        if rp in seen or not rp.is_file():
            continue
        seen.add(rp)
        sz = rp.stat().st_size
        total_bytes += sz
        try:
            disp = str(rp.relative_to(root.resolve()))
        except ValueError:
            disp = str(rp)
        entries.append({"path": disp, "bytes": sz})

    return {
        "file_count": len(entries),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 3),
        "qlib_cn_data_note": "data/qlib_data/cn_data (~824 MB) required only for Qlib/portfolio replays; w2_e4 & ledger/macro checks run without it.",
        "files": entries,
    }


def _print_bundle_manifest(bundle: Dict[str, Any]) -> None:
    print(f"=== AlphaGodel TA Minimal Offline Reproduction Bundle ({bundle['file_count']} files, {bundle['total_bytes']:,} bytes / {bundle['total_mb']:.2f} MB) ===")
    for item in bundle["files"]:
        print(f"  {item['bytes']:10d}  {item['path']}")
    print(f"Note: {bundle['qlib_cn_data_note']}")


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--mode",
        choices=["quick", "full"],
        default=None,
        help="Verification depth: 'quick' (default: triple manifest + Decimal ledger + w2_e4/w2_e3c/w2_b2 portfolio) or 'full' (all 15 W2 replays).",
    )
    ap.add_argument("--check-final", default=None, help="Optional read-only schema check on lockbox output dir (e.g. runs/final)")
    ap.add_argument("--report-out", default="/tmp/alphagodel_repro_report.json", help="Structured JSON report output path")
    ap.add_argument("--print-bundle-manifest", action="store_true", help="Print TA minimal offline reproduction bundle file list + byte sizes")
    ap.add_argument("--require-cn-data", action="store_true", default=False, help="Fail if data/qlib_data/cn_data is absent")
    ap.add_argument("--ledger", default=None, help="Override path to LEDGER.jsonl")
    ap.add_argument("--runs-dir", default=None, help="Override path to runs directory")
    ap.add_argument("--macro-dir", default=None, help="Override path to data/macro directory")
    ap.add_argument("--manifest", default=None, help="Override path to alphagodel/core/MANIFEST.sha256.json")
    ap.add_argument("--skip-replay", action="store_true", default=False, help="Skip replay_w2 subprocesses (for isolated unit testing)")
    ap.add_argument("--macos-network-sandbox", action="store_true", default=False, help="Also pass --macos-network-sandbox to replay_w2.py")
    ap.add_argument("--keep-replay-dirs", action="store_true", default=False, help="Keep /tmp/alphagodel_repro_check_* directories after replay")
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_arg_parser()
    args = ap.parse_args(argv)

    ledger_path = resolve_path(args.ledger) if args.ledger else resolve_path("runs/LEDGER.jsonl")
    runs_dir = resolve_path(args.runs_dir) if args.runs_dir else resolve_path("runs")
    macro_dir = resolve_path(args.macro_dir) if args.macro_dir else resolve_path("data/macro")
    manifest_path = resolve_path(args.manifest) if args.manifest else resolve_path("alphagodel/core/MANIFEST.sha256.json")

    bundle = collect_bundle_manifest(runs_dir=runs_dir, ledger_path=ledger_path, macro_dir=macro_dir)
    if args.print_bundle_manifest:
        _print_bundle_manifest(bundle)
        if args.mode is None and args.check_final is None:
            return 0

    mode = args.mode or "quick"
    kernel_res = check_kernel_manifest(manifest_path)
    data_res = check_data_manifest(require_cn_data=args.require_cn_data)
    macro_res = check_macro_manifest(macro_dir)
    ledger_res = verify_ledger_and_caches(ledger_path=ledger_path, runs_dir=runs_dir)

    if args.skip_replay:
        replay_res: Dict[str, Any] = {"ok": True, "status": "skipped", "targets_checked": 0, "results": {}, "problems": []}
    else:
        targets = QUICK_REPLAY_TARGETS if mode == "quick" else FULL_REPLAY_TARGETS
        replay_res = run_keyless_replays(
            runs_dir=runs_dir,
            targets=targets,
            macos_network_sandbox=args.macos_network_sandbox,
            keep_replay_dirs=args.keep_replay_dirs,
        )

    sha_after = hashlib.sha256(ledger_path.read_bytes()).hexdigest() if ledger_path.is_file() else None
    ledger_invariant = ledger_res.get("ok") and (sha_after == ledger_res.get("sha256_before"))
    ledger_res["sha256_after"] = sha_after
    ledger_res["ledger_unchanged_across_replay"] = bool(ledger_invariant)

    final_res: Optional[Dict[str, Any]] = None
    if args.check_final:
        final_res = check_final_dir(resolve_path(args.check_final))

    overall_ok = (
        bool(kernel_res["ok"])
        and bool(data_res["ok"])
        and bool(macro_res["ok"])
        and bool(ledger_res["ok"])
        and bool(ledger_invariant)
        and bool(replay_res["ok"])
        and (final_res["ok"] if final_res is not None else True)
    )

    report: Dict[str, Any] = {
        "schema_version": "reproducibility_report_v1",
        "mode": mode,
        "overall_ok": overall_ok,
        "paid_llm_calls": 0,
        "spent_rmb": 0.0,
        "triple_manifest": {
            "kernel": kernel_res,
            "qlib_data": data_res,
            "macro": macro_res,
        },
        "ledger_and_caches": ledger_res,
        "replay": replay_res,
        "final_lockbox_check": final_res,
        "bundle_summary": {
            "file_count": bundle["file_count"],
            "total_bytes": bundle["total_bytes"],
            "total_mb": bundle["total_mb"],
        },
    }

    report_out = Path(args.report_out)
    _write_strict_json(report_out, report)

    print(
        f"[REPRO VERIFY] mode={mode} overall_ok={overall_ok} "
        f"kernel={kernel_res['status']} data={data_res['status']} macro={macro_res['status']} "
        f"ledger_rows={ledger_res.get('row_count')} total_rmb={ledger_res.get('total_rmb_decimal')} "
        f"replays={replay_res.get('targets_checked')} final_check={final_res['ok'] if final_res else 'skipped'} "
        f"report={report_out}"
    )
    return 0 if overall_ok else 1


if __name__ == "__main__":
    sys.exit(main())
