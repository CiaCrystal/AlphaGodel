# T05R · P2 Lockbox & E5 Robustness Pipeline Result

- **Owner**: P2 (Lockbox & Robustness Engineer)
- **Date**: 2026-12-06
- **Phase**: Wave 1 — Pre-Freeze Engineering & Synthetic Offline Verification
- **API Spend**: `0.00` RMB (`0` LLM calls; `.env` untouched; zero real `meta_valid` / `test_a` / `test_b` / `final_test` Qlib reads)

---

## 1. Deliverables Written (Exclusive File Scope)

1. `scripts/05_final_test.py` — Complete one-shot lockbox evaluation, `B1` / `Ours+` controlled LightGBM baselines, E5 robustness matrix, selection-gap CSV generation, and dynamic DSR/PBO audit script.
2. `tests/test_final_test_offline.py` — Isolated `--synthetic` + `tmp_path` test suite verifying empty/single/multi-factor pipelines, `Ours+` degeneration, lock interception/disclosure, pre-freeze tag enforcement, and zero Qlib/LLM/ledger mutation.
3. `docs/handoff/results/T05R_p2_lockbox_pipeline.md` — This verification & schema report.

---

## 2. Implemented Safety & Contract Controls

### 2.1 Pre-Lock Safety Check Order (`R03-01`)
`scripts/05_final_test.py::main` executes all validation gates **before** creating `--out-dir` or writing `FINAL_TEST.lock`:
1. Rejects `--synthetic` if `--out-dir` resolves to `runs/final` or `runs/`, or if lock path resolves to `runs/FINAL_TEST.lock`.
2. Resolves all `--runs` directories and verifies `run_manifest.json`, `library.json`, and `portfolio/portfolio_order.json`, calling `validate_executable_order(order, lib.expressions())`.
3. Executes `preflight_integrity(cfg)` against `alphagodel/core/MANIFEST.sha256.json` (`verify == []`).
4. In non-`--synthetic` mode (unless `--skip-freeze-tag-check`), verifies `git tag -l freeze` returns `freeze`, exiting non-zero without writing any lock file if absent.
5. Checks lock existence (`out_dir/FINAL_TEST.lock` in `--synthetic`; deduplicated `[runs/FINAL_TEST.lock, out_dir/FINAL_TEST.lock]` in real mode) and aborts if locked without `--force-with-disclosure`.
6. Only after checks 1–5 succeed, creates `out_dir` / `out_dir/nav` and appends `<ISO-8601> runs=<list> out_dir=<path> reason=<disclosure or 'first run'>\n`.

### 2.2 Zero-Cost Frozen Order Reuse (`R03-06`) & Empty-Library Guards (`R03-02`)
- **Zero-cost portfolio execution**: Directly reads frozen `portfolio/portfolio_order.json` (and `library.json`) with `0` LLM calls and `0.00` RMB spend.
- **Empty-library contract**: When `len(library) == 0` (`w2_e1`, `w2_e3a`, `w2_e3d`), all three combiner modes (`frozen_order`, `linear_icir`, `lgbm`) route strictly through the `no_trade=True` 100% cash contract (`strategy_nav == 1.0`), never invoking `train_lgbm` on a 0-column DataFrame.
- **LightGBM feature-name sanitization**: Sanitizes factor IDs containing `:` / `/` (e.g., `v0:baseline_fixed_v0/inner/r26`) via `_lgbm_safe_df` before `train_lgbm` / `booster.predict` to prevent LightGBM JSON-character errors.
- **Controlled `B1` & `Ours+`**: Fits `Alpha158` + fixed `cfg["composite"]["lgbm_params"]` (`factor_train` fit, `factor_valid` early stop; writes strictly under `--out-dir`). When `len(e1_lib) == 0`, sets `ours_plus_degenerates_to_b1 = true` and reuses `B1` predictions & NAV without retraining noise.

### 2.3 E5 Robustness Matrix & Audit Outputs
- **`robustness_e5.csv` / `robustness_e5.json`**: Evaluates `B1`, `Ours+`, `E1`, `B2`, `B3`, `E3a`, `E3b`, `E3c`, `E3d` across `["csi300", "csi500", "double_cost", "topk_30", "topk_50"]` on `final_test`:
  - `csi500`: deep-copies `cfg` with `market="csi500"`, `benchmark="SH000905"` (verified `sh000905` exists in `data/qlib_data/cn_data/features/`, with fallback disclosure if absent), and calls `init_qlib(cfg_csi500)` in real mode before evaluating `Alpha158` / factors / backtests.
  - `double_cost`: `open_cost=0.0010, close_cost=0.0030`.
  - `topk_30` / `topk_50`: `max_weight = max(order.max_weight, 1.0 / topk)` kept unrounded (`1/30 = 0.03333333333333333`) to satisfy `validate_executable_order`.
- **`selection_gap_<run>.csv`**: Emitted dynamically for every outer-loop run (`w2_e1`, `w2_e3a`, `w2_e3d`). Empty libraries emit `n_factors=0, rank_ic_*="", status="empty_library"` without calling `selection_gap_table`. In `--synthetic` mode, never calls `selection_gap_table` (uses deterministic synthetic panels).
- **`audit_dsr_pbo.json`**: Dynamically aggregates `n_trials`, `dsl_and_lookahead_interceptions`, `dsr` (excess + `dsr_net_return` with `zero_variance_cash` guard), and `pbo` (`degenerate_identical_variants` guard when `< 2` distinct non-zero-variance variants exist), verified with `json.dumps(..., allow_nan=False)`.

---

## 3. Output Artifact Schemas Under `<out_dir>`

| Artifact | Schema / Columns |
|---|---|
| `FINAL_TEST.lock` | Append-only lines: `<ISO-8601> runs=<list> out_dir=<path> reason=<reason>` |
| `nav/<slug>_<segment>.csv` (+ `_linear_icir_`, `_lgbm_`) | Index `datetime` (`YYYY-MM-DD`); columns `return,cost,turnover,bench,strategy_nav,bench_nav,excess_nav` (+ Qlib cols on traded backtests) |
| `main_results_table.csv` & `ablation_table.csv` | `method,run_name,combiner_mode,combiner,segment,library_size,effective_factors,ic,icir,rank_ic,rank_icir,mean_abs_corr,no_trade,n_days,strategy_nav,bench_nav,excess_nav,excess_annualized_return,information_ratio,excess_max_drawdown,annualized_return,sharpe,max_drawdown,annualized_turnover,win_rate_vs_bench,ours_plus_degenerates_to_b1,note` |
| `robustness_e5.csv` | `method,slice,segment,market,benchmark,open_cost,close_cost,topk,n_drop,max_weight,no_trade,n_days,strategy_nav,bench_nav,excess_nav,excess_annualized_return,information_ratio,excess_max_drawdown,annualized_return,sharpe,max_drawdown,annualized_turnover,win_rate_vs_bench,note` |
| `robustness_e5.json` | `schema_version="robustness_e5_v1"`, `slices`, `csi500_benchmark_used`, `csi500_benchmark_fallback`, `rows` |
| `selection_gap_<run>.csv` | `generation,n_factors,rank_ic_factor_valid,rank_ic_meta_valid,rank_ic_test_a,status` |
| `audit_dsr_pbo.json` | `schema_version="audit_dsr_pbo_v1"`, `n_trials`, `n_trials_breakdown`, `dsl_and_lookahead_interceptions`, `dsr`, `pbo` |
| `final_summary.json` | `schema_version="final_summary_v1"`, `synthetic`, `freeze_tag`, `git_commit`, `kernel_manifest_sha256`, `data_identity`, `ours_plus_degenerates_to_b1`, `paid_llm_calls_during_final`, `spent_rmb_during_final`, `methods`, `selection_gap_files`, `robustness_e5_path`, `audit_dsr_pbo_path` |

---

## 4. Verification Results (Wave 1)

1. **Offline synthetic unit tests**:
   - Command: `.venv/bin/python -m pytest tests/test_final_test_offline.py -q`
   - Result: **`4 passed in 16.30s`** (covers empty library + single/multi-factor + `Ours+` degeneration + forbidden Qlib/DataAccess/selection_gap_table monkeypatch guards + lock interception + `--force-with-disclosure` + missing `freeze` tag pre-lock rejection).
2. **Dry-run metadata check on W2 run manifests/traces (isolated `--synthetic --out-dir /tmp/p2_w2_syn_dryrun`, cleaned up)**:
   - `n_trials = 389` (`365` non-derived factor evaluations + `24` outer genome proposals; `w2_b3` excluded as `derived_inner_prefix`).
   - `dsl_and_lookahead_interceptions = {"dsl_error_rounds": 127, "static_lookahead_blocks": 0, "dynamic_causality_failures": 1}`.
   - `selection_gap_files = ["w2_e1", "w2_e3a", "w2_e3d"]` (`12`, `8`, `4` rows, `status="empty_library"`).
   - `ours_plus_degenerates_to_b1 = true`; `main_results_table.csv`: `44` rows; `robustness_e5.csv`: `45` rows.
3. **Invariants**:
   - `runs/FINAL_TEST.lock`: **absent** (`test ! -f runs/FINAL_TEST.lock`).
   - `alphagodel/core/MANIFEST.sha256.json`: `verify == []`, SHA-256 = `77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773`.
   - `runs/LEDGER.jsonl`: SHA-256 = `e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c` (unchanged).

---

## 5. Next Step

Standing by for P1's Wave 2 serial gate verification, clean commit, and `git tag freeze` notification before executing the one-shot post-freeze lockbox run (`scripts/05_final_test.py --out-dir runs/final`) in Wave 3.
