# T05R · P5 冻结后图表升级与设计文档同步结果报告

- **负责人**：P5（风险审计、可视化图表与最终报告/PPT 主笔）
- **阶段**：Wave 1（冻结前工程闭环与文档同步）
- **花费**：**0.00 元**（0 次真实 LLM API 调用；未读取 `.env`；未读取或计算任何真实 Qlib `meta_valid` / `test_a` / `test_b` / `final_test` 数据）

---

## 1. 完成项与修改文件

1. **`scripts/06_make_figures.py`（冻结后锁箱图表与表格渲染升级）**：
   - **100% 保留原有冻结前 CLI 兼容**：未传 `--final-dir` 时完全保持原有 `--run` / `--compare` / `--b1` 逻辑与函数接口（`gate_tables`, `bloat_rows`, `write_rows`, `plot_audit`, `portfolio_comparison`）。
   - **新增参数与锁箱隔离**：
     - `--final-dir <path>`：指定 `05_final_test.py` 输出目录。提供该参数时在 `main()` 入口立即短路口，跳过 `--run`（`runs/<run>/run_manifest.json` / `archive.jsonl`）加载，且全程仅读取 `--final-dir` 下 CSV/JSON（绝不调用 `DataAccess(..., AccessLevel.FINAL)` 或 `init_qlib`）。
     - `--final-out <path>`：输出目录，默认 `<final-dir>/figures`。
     - `--pre-freeze-audit-dir <path>`：可选指定冻结前预置审计基目录（读取 `w2_e1/figures/{slot_attribution.json,calibration.json,complexity_bloat.csv}` 与 `w2_e4/honeypot_result.json`）。仅当 `--final-dir` 解析路径位于仓内 `runs/` 下且未显式禁用（`none` / `""`）时自动发现 `runs/`；处于隔离目录（如 `tmp_path`）时自动保持隔离并回退为 `"N/A"`。
   - **新增产出（位于 `<final-out>`）**：
     1. `nav_final_test.png`：读取 `<final-dir>/nav/<slug>_final_test.csv`（覆盖 `b1`, `ours_plus`, `b2`, `b3`, `e1`, `e3a`, `e3b`, `e3c`, `e3d`，忽略 `*_linear_icir_final_test.csv` / `*_lgbm_final_test.csv` 辅助轨迹），绘制 `strategy_nav` 与 `excess_nav` 双面板图 + `CSI300` 虚线基准；容差 `1e-10` 内自动合并重合现金/等价曲线图例；仅当日期跨过 `2025-01-01` 时绘制 `Test-A` / `Test-B` 分界虚线。
     2. `selection_gap_e1_vs_e3a.png`：优先读取 `selection_gap_w2_e1.csv` 与 `selection_gap_w2_e3a.csv`，若缺失则回退至 `sorted(final_dir.glob("selection_gap_*.csv"))`。存在有限 `RankIC` 时绘制 `Factor-Valid` / `Meta-Valid` / `Test-A` 三条曲线；**全代空库（`n_factors == 0` 或 `rank_ic_*` 全 `NaN`）时不报错**，绘制规范坐标轴并居中渲染学术注释 `"Empty factor library across all generations (R=5, 0 finite composite RankIC; selection gap unidentifiable)"`。
     3. `robustness_e5.png`：读取 `robustness_e5.csv`（过滤 `segment == "final_test"`），绘制 `B1`, `B2`, `B3`, `E1`, `E3b`, `E3c` 在三组对照（`csi300` vs `csi500`、`1x` vs `double_cost`、`topk_30` vs `topk_50`）下 `excess_annualized_return` 与 `information_ratio` 分组柱状图。
     4. `report_tables.md`：汇总导出 **Table 1**（Main Results: `Test-A`, `Test-B`, `Final-Test`, `CSI300`）、**Table 2**（Ablation Comparison: `Meta-Valid` vs `Test-A`）、**Table 2b**（E5 Robustness Summary）、**Table 3**（Meta-Agent Slot Attribution，不可用时回退 `"N/A"`）与 **Table 4**（Risk Audit Summary：E4 蜜罐、DSL/前视拦截、复杂度膨胀、Meta 校准度、DSR 与 PBO）。

2. **`docs/design/03_experiments.md`（修复 R03-07）**：
   - 将第 4 节实验清单中 `E3d` 备注由“复用 E1 前 4 代结果”同步更新为：`从 v0 独立运行 4 代且全程禁用 meta/ 槽位递归修改（预算上限 3 元）`。

3. **`tests/test_figures_postfreeze.py`（纯离线合成单元测试）**：
   - 在 `tmp_path` 构造全套合成锁箱产物，覆盖：① 全空库选择 gap 与孤立 `tmp_path` 自动回退 `"N/A"`；② 非空多代选择 gap 及自定义文件名 `glob` 回退、不跨 `2025-01-01` 日历、`monkeypatch` 断言零 `init_qlib`/`DataAccess` 调用；③ 显式 `--pre-freeze-audit-dir` 填充 Table 3/4 与 `runs/final` 自动发现边界校验。

---

## 2. 验证结果

| 校验项 | 执行命令 / 检查内容 | 结果 |
|---|---|---|
| 新增离线单测 | `.venv/bin/python -m pytest tests/test_figures_postfreeze.py -q` | **3 passed in 17.47s** |
| CLI 参数与帮助 | `.venv/bin/python scripts/06_make_figures.py --help` | 退出码 `0`，新增 3 项可选参数就绪 |
| 受保护内核清单 | `verify(Path('alphagodel/core/MANIFEST.sha256.json'))` | `[]`（SHA-256 = `77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773`） |
| 锁箱隔离 | `Path('runs/FINAL_TEST.lock').exists()` | `False`（锁文件不存在） |
| 账本哈希不变 | `sha256_file(Path('runs/LEDGER.jsonl'))` | `e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c`（不变，0 元新增） |

---

## 3. 下一步交接

- **Wave 1 完成**：已停止等待 P1 执行 Wave 2 串行门禁（全套 `pytest -q`、`pytest -m qlib -q`、`git commit` 与 `git tag freeze`）及 P2 在 Wave 3 产出真实 `runs/final/`。
- **Wave 3 待执行**（收到 `runs/final/` 完成通知后）：
  1. `.venv/bin/python scripts/06_make_figures.py --final-dir runs/final`
  2. 统稿撰写 `docs/report/FINAL_REPORT.md` 与 `docs/report/SLIDES_OUTLINE.md`。
