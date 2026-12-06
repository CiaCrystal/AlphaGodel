# W3 · P3 无 Key 禁网复现包、文档升级与系统/预算章节验收报告

- **负责人**：P3（Keyless Reproducibility Pack & System/Budget Chapter Lead）
- **阶段**：Wave 1（冻结前并行工程与撰写；**0 次真实 LLM 调用、0.00 RMB 新增费用**）
- **基线提交**：`451f53a`

---

## 1. 交付清单（严格限定于 P3 独占文件边界）

1. **`scripts/verify_reproducibility_pack.py`**：助教一键零费用禁网复现与完整性核验脚本：
   - **防篡改三联检**：
     - 受保护内核清单 `alphagodel/core/MANIFEST.sha256.json`（45 项、`verify == []`、SHA-256 = `77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773`）；
     - Qlib 二进制快照清单 `scripts/build_data_manifest.py --verify-only`（CSI300 `d273cffb738444d917d5f4d3`、CSI500 `ca21987a17ad4119ab343701`；当 `cn_data` 缺失且未传 `--require-cn-data` 时优雅记录 `"status": "skipped_missing_cn_data"`）；
     - 宏观 CSV 缓存 `scripts/fetch_macro.py --verify-only`（`PMI` / `M2_YOY` / `CPI_YOY` / `TSF_INC` 4/4 通过）。
   - **`Decimal` 账本逐笔重算与 11 份缓存 1:1 交叉核验**：
     - 使用 `decimal.Decimal` 按 `0.04 / 2.00 / 8.00` RMB/1M tokens 重算 `runs/LEDGER.jsonl` 全部 **2,930 行**（前 93 行前缀 SHA-256 = `5172a317b333994e7d75e6c19e54c184ac01cbe4bc5e9aba443a17d5a430ea1c`，总支出 = **`11.52704708`** RMB，单笔最大偏差 `2e-18`，`0` 笔 `uncertain_retained`）；
     - 校验全部 **11 份**非空 W2 `llm_cache.jsonl` 与账本 `task_key` 的 `(prompt_tokens, cached_tokens, completion_tokens)` 1:1 精确一致；
     - 核验回放前后 `runs/LEDGER.jsonl` 整文件 SHA-256 恒为 `e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c`。
   - **无 Key 禁网回放（隔离至 `/tmp/alphagodel_repro_check_*`）**：
     - `--mode quick`（默认）：回放 `w2_e4`、`w2_e3c`、`w2_b2/portfolio`；
     - `--mode full`：回放全部 15 项 W2 工件（8 场研究/审计 + 7 份 Factor-Valid 组合）。
   - **锁箱只读结构验证（`--check-final <dir>`）**：按 `SPEC.md` §1.2 校验 `FINAL_TEST.lock`（及 `runs/FINAL_TEST.lock`）、`main_results_table.csv`、`ablation_table.csv`、`final_summary.json`、`robustness_e5.{csv,json}`、`audit_dsr_pbo.json`、`selection_gap_*.csv` 与 `nav/*.csv` 的表头、非空性与严格有限 JSON（`allow_nan=False`），**零 Qlib / 受限数据读取**。
   - **最小打包清单（`--print-bundle-manifest`）**：统计并列出助教复现所需的 **227 个**非 git 跟踪核心工件（总计 **`12,688,169` 字节 / `12.10` MB**，不含 824 MB `cn_data`）。
   - **单测隔离参数**：支持 `--ledger`、`--runs-dir`、`--macro-dir`、`--manifest`、`--report-out`（默认 `/tmp/alphagodel_repro_report.json`）及 `--skip-replay`。

2. **`tests/test_repro_pack.py`**：5 个纯离线单测（全部在 `tmp_path` 合成隔离固件中执行）：
   - `test_decimal_ledger_recomputation_and_tamper_detection`：校验 `Decimal` 重算、篡改 `cost_rmb` 拦截、篡改缓存 token 1:1 失配拦截；
   - `test_manifest_and_macro_tamper_detection`：校验内核清单篡改拦截与宏观 CSV 篡改拦截；
   - `test_missing_cn_data_graceful_vs_required`：校验缺失 `cn_data` 时默认 `skipped_missing_cn_data` 与 `--require-cn-data` 报错行为；
   - `test_check_final_schema_validation_and_tamper`：校验 `--check-final` 正常通过及缺少锁文件、非零花费、`NaN` JSON 的拦截；
   - `test_cli_bundle_manifest_and_isolated_overrides`：校验 CLI `--print-bundle-manifest` 与全套 `--ledger/--runs-dir/--macro-dir/--manifest/--check-final/--report-out` 覆盖。

3. **`README.md`**：升级顶层文档，新增“助教零 API 费用一键复现指南（Zero-Cost Keyless Reproduction）”、完整目录索引与 `R003`–`R016` 实验登记对照表。

4. **`data/README.md`**：补全锁定 Qlib 快照各分项 SHA-256（含 CSI300 `d273cffb738444d917d5f4d3`、CSI500 `ca21987a17ad4119ab343701`）、4 条宏观 CSV 精确 SHA-256 与行数、以及网盘离线压缩包解压与核验占位说明。

5. **`docs/report/sec1_system_and_reproducibility.md`**：完成课程最终报告第 1 章（双层受控 RSI 架构、五阶段补丁校验链、$\tau_k = \max(1.65, \sqrt{2\ln k})$ 配对门控、UTF-8 字节上界与 `flock` 三维账本工程、2,930 行 `Decimal` 重算 `11.52704708` RMB、`B2` 等预算公平停机 96 轮、`E3b` 去红蓝对抗导致 DSL 错率从 `25.0%` 飙升至 `60.0%` 机制分析、外层 `max_tokens=1200` 截断披露与零费用禁网复现体系）。

---

## 2. 实测验证结果

| 验证命令 | 结果 | 关键输出 |
|---|---|---|
| `.venv/bin/python -m pytest tests/test_repro_pack.py -q` | **5 passed in 4.43s** | 全部隔离单测通过，0 付费调用 |
| `.venv/bin/python scripts/verify_reproducibility_pack.py --mode quick` | **exit 0 (`overall_ok=True`)** | `kernel=verified data=verified macro=verified ledger_rows=2930 total_rmb=11.52704708 replays=3 final_check=skipped report=/tmp/alphagodel_repro_report.json` |
| `.venv/bin/python scripts/verify_reproducibility_pack.py --print-bundle-manifest` | **exit 0** | `227 files, 12,688,169 bytes / 12.10 MB` |
| 内核清单 & 账本 & 锁箱不变量核对 | **ALL INVARIANTS OK** | `verify(MANIFEST) == []`；`MANIFEST` SHA-256 = `77fdf00410e7...`；`LEDGER.jsonl` SHA-256 = `e098c0accd85...`；`runs/FINAL_TEST.lock` 不存在 |

> 注：按 Wave 1 并发约定，未并行运行全套 `pytest -q`（留待 P1 在 Wave 2 串行合入时统一运行全套与 `pytest -m qlib -q`）；也未运行 `05_final_test.py` 或读取任何 `meta_valid`/`final_test` 数据。

---

## 3. Wave 3（冻结开箱后）P3 终检实测结果（2026-12-06）

在 `git tag freeze`（commit `ea574a25df3a89f372fbf59c6bd0c7c8406200e1`）打标、P2 完成唯一一次真实锁箱评估 `runs/final/` 及 P5 完成 `runs/final/figures/`、`FINAL_REPORT.md` 与 `SLIDES_OUTLINE.md` 后，执行了 Wave 3 Step 3 终检（**0 次新增 LLM 调用、0.00 RMB 新增费用**）：

| 验证命令 | 结果 | 关键输出 / 说明 |
|---|---|---|
| `.venv/bin/python scripts/verify_reproducibility_pack.py --mode quick --check-final runs/final` | **exit 0 (`overall_ok=True`)** | `kernel=verified data=verified macro=verified ledger_rows=2930 total_rmb=11.52704708 replays=3 final_check=True report=/tmp/alphagodel_repro_report.json` |
| `.venv/bin/python -m pytest -q` | **177 passed, 2 failed** (108.55s) | `tests/test_repro_pack.py`（5/5）、`tests/test_figures_postfreeze.py`、27 个 Qlib 测试等 **177 项全部通过**；仅 `tests/test_final_test_offline.py` 中 `test_synthetic_end_to_end_empty_single_and_ours_plus_degeneration` 与 `test_safety_guards_block_before_writing_lock` 2 条**冻结前预设断言** `assert not resolve_path("runs/FINAL_TEST.lock").exists()` 因真实锁箱已合法落盘 `runs/FINAL_TEST.lock`（1 行）而触发预期失败，按 `freeze` 冻结纪律保留冻结代码不改动并在 `HANDOFF.md` 说明 |
| 冻结与账本不变量核对 | **INVARIANTS OK** | `verify(MANIFEST) == []`；`MANIFEST` SHA-256 = `77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773`；`LEDGER.jsonl` SHA-256 = `e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c`（`11.52704708` RMB）；`runs/FINAL_TEST.lock` 与 `runs/final/FINAL_TEST.lock` 均严格为 `1` 行（`reason=first run`） |

