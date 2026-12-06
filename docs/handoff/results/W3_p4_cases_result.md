# W3 · P4 交付结果：自主修复漏斗解剖、三类真实案例分析与答辩手卡

- **角色**：P4（IC 衰减诊断工具箱、自主修复机制剖析与金融学案例批判负责人）
- **阶段**：W3 Wave 1（冻结前，只读分析 W2 真实实验轨迹）
- **花费**：**0.00 元**（0 次真实 LLM API 调用；未读取 `.env`；未触碰 `meta_valid` / `final_test` 数据）

---

## 1. 独占写入交付清单

1. **`scripts/analyze_repair_funnel.py`**：
   - 只读解析 `runs/w2_{e1,b2,e3a,e3b,e3c,e3d}/trace.jsonl`（通过 `run_manifest.json` 的 `mode == "derived_inner_prefix"` 自动排除派生的 `w2_b3`，避免重复计数）。
   - 支持 `--runs` 与 `--out-dir`（默认 `docs/report/tables`）。
2. **`docs/report/tables/repair_funnel_breakdown.csv` 与 `repair_funnel_breakdown.json`**：
   - 精确核对 W2 六场独立运行全漏斗：
     - `rounds_completed = 351`（`w2_e1=90`, `w2_b2=96`, `w2_e3a=60`, `w2_e3b=40`, `w2_e3c=40`, `w2_e3d=25`；并在 JSON `reconciliation_notes` 中显式对账说明 `351` 与早期任务书 `346` 估算的 `w2_e3d` 5 轮候选臂差额）
     - `initial_evaluated = 249`（衰减类型：`structural=83`, `regime=28`, `turnover_cost=25`, `crowding=3`, `liquidity_concentrated=3`, `no_signal=105`, `healthy=2`）
     - `repair_requests = 140`
     - `legal_re_evaluated = 116`
     - `improved_abs_rank_ic = 42`
     - `multi_tool_dual_improved = 37`
     - `dual_threshold_met = 6`（另有单升 `w2_e1` `main_rsi/g8/champ/r1` 亦越过 `.02/.10` 门槛并在 JSON 中单独披露）
     - `repair_admitted = 0`
   - JSON 完整统计 `alphagodel/tools/` 全部 8 个工具的真实调用频次、成功/报错次数、平均/中位延时（利用 `_SHARED_MEMO` 后次步中位耗时 `0.002s–0.262s`）、代表性观察输出，以及 `E3c`（`enable_react=False`, `tool_call=0`）消融下修复双升率跌至 `0/5 (0.0%)`（对比工具启用组 `37/135 = 27.4%`、合法复评口径 `37/114 = 32.5%`）。
3. **`docs/report/tables/top_dual_improved_repairs.csv`**：
   - 列出全部 `6` 例满足 `|RankIC_valid| >= 0.02` 且 `|RankICIR_valid| >= 0.10` 的多工具双升修复证据（最高达 `+0.023994 / +0.146294`），全数因 `-1 * ...` 双重否定与锁定 `expected_sign=-1` 碰撞被 `sign inconsistent with hypothesis or between train/valid` 拒绝。
4. **`docs/report/sec3_cases_and_financial_critique.md`**：
   - **第 3.1 节**：8 个 ReAct 诊断工具金融口径、`SH000300` 市场状态防前视、`PMI (+1M)` 与 `M2_YOY`/`CPI_YOY`/`TSF_INC (+2M)` 宏观发布时滞、相关性非因果与无历史 Vintage 局限、`E3c` 消融对比。
   - **第 3.2 节**：三类 100% 源自真实 `deepseek-flash` 轨迹的精析（零 T03 `mock` 案例）与 A 股 T+1/涨跌停/散户流/换手成本微观结构批判：
     1. 红蓝对抗：有效拦截 `main_rsi/g2/cand/r2` vs 有效修订放行 `main_rsi/g3/champ/r2`（含下游工程师 AST depth=7 诚实披露）。
     2. ReAct 多工具诊断与 Qlib 复评：`main_rsi/g2/champ/r2`、`main_rsi/g9/cand/r0`（`+0.019940` 距 `0.02` 差 `0.000060`），以及 `abl_no_recursion/g4/champ/r2`、`main_rsi/g9/champ/r1`、`baseline_fixed_v0/inner/r71`（含 `Delta($close, 5)` 尺度批判）。
     3. 外层 Meta-Agent 单槽位改写与校准：`main_rsi/g9/meta`（命中）、`main_rsi/g10/meta`（命中）、`main_rsi/g2/meta`（证伪），及 `E1` 整体 `2/6 = 33.3%` 校准度与 `1200-token` 截断归因。
   - **第 3.3 节**：深入剖析 `-1 *` 双重否定与 `InnerLoop._maybe_repair` 锁定 `expected_sign=-1` 的“最后一公里”契约失配，并与 W2 3 个已入库因子反向交叉印证，给出下一代修复设计建议。
5. **`docs/report/DEFENSE_QA.md`**：
   - 撰写 10 张带精确 W2/R03 实证数据的课堂答辩高频追问手卡。

---

## 2. 验证结果与不变量核对

| 检查项 | 命令 | 结果 |
|---|---|---|
| 修复漏斗统计脚本 | `.venv/bin/python scripts/analyze_repair_funnel.py` | 退出码 `0`；输出 `351 -> 249 -> 140 -> 116 -> 42 -> 37 -> 6 -> 0` |
| 离线测试套件（避开并发 Qlib） | `.venv/bin/python -m pytest -m "not qlib" -q` | **`152 passed`**, `27 deselected` in `45.41s`（Qlib 全套留待 Wave 2 由 P1 串行执行） |
| 受保护内核清单校验 | `verify(MANIFEST.sha256.json)` & `sha256_file` | **`[]`**；SHA-256 = `77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773`（未变） |
| 费用账本与锁箱状态 | `sha256_file(LEDGER.jsonl)` & `FINAL_TEST.lock` | SHA-256 = `e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c`（未变）；`runs/FINAL_TEST.lock` 不存在 |
