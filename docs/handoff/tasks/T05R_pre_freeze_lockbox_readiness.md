# T05R · 冻结前锁箱脚本闭环、空库退化保护与干净提交准备

负责人：P2 + P5（P1 串行合入与打标）；预计耗时：0.5 人日；**LLM 预算：0.00 元（严禁发起任何付费 API 调用）**。仓库路径：`/Users/htz/Desktop/Code/AlphaGodel`。

## 背景

独立复审 [R03](../reviews/R03_W2_experiments_review.md) 已确认 W2 全部正式实验（`R008`–`R016`，累计账面 `11.52704708` 元）真实合规、锁箱零污染，**所有 W2 实验结果直接采信，不重跑任何付费研究实验**。但当前仓库存在 3 项冻结前工程阻断（`R03-01`..`03`）：
1. `scripts/05_final_test.py` 先写 `runs/FINAL_TEST.lock` 随即抛 `NotImplementedError`，且缺少 `AccessLevel.FINAL` 下 `B1`（Alpha158+LightGBM）、`Ours+`（Alpha158+AlphaGodel）及 `E5` 稳健性评估实现；
2. `w2_e1`、`w2_e3a`、`w2_e3d` 最终库为空（`{}`），直接调用 `alphagodel/audit/gap_curves.py::selection_gap_table` 会触发 `KeyError: "None of ['generation'] are in the columns"`，全零现金序列传入 `pbo_cscv` 亦会报错，`scripts/06_make_figures.py` 尚无冻结后图表与汇总表入口；
3. W2 的 21 个修改文件与 8 个新增文件尚未提交至 Git。

**铁律**：本任务必须在**不触碰真实 `final_test` / `test_a` / `test_b` / `meta_valid` 数据**的前提下（仅用合成数据单测验证），完成全部锁箱评估代码并干净提交，随后才允许打 `git tag freeze` 并执行唯一一次真实锁箱测试。

## 必读

`AGENTS.md`、`docs/handoff/HANDOFF.md`、[R03 审查报告](../reviews/R03_W2_experiments_review.md)、`docs/design/03_experiments.md`（§5 风险审计、§7 结果表模板）、`scripts/{01_baseline_alpha158,05_final_test,06_make_figures,run_valid_portfolio,replay_w2}.py`、`alphagodel/core/{backtest,composite,data}.py`、`alphagodel/audit/{gap_curves,dsr_pbo}.py`。

## 任务

1. **保持受保护内核哈希与 W2 回放兼容（关键约束）**：
   - 当前 15 份 W2 `run_manifest.json` 均绑定 `kernel_manifest_sha256 = 77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773` 及 `alphagodel/*.py` 的 `source_sha256`。
   - **优先在不修改 `alphagodel/{core,tools,agents,meta,audit}/*.py` 与 `alphagodel/*.py` 的前提下**，在 `scripts/05_final_test.py` 与 `scripts/06_make_figures.py` 脚本层完成全部锁箱评估、空库 gap 表保护与退化 DSR/PBO 封装，使全部 15 项 W2 无 Key 禁网回放在 `freeze` 提交上继续原生 100% 通过！
   - 若确有不可避免的理由需改动 `alphagodel/audit/`，必须同步重建 `MANIFEST.sha256.json` 并为 `replay_w2.py` 提供版本清单兼容支持，绝不允许破坏 W2 回放验证。

2. **实现 `scripts/05_final_test.py`（P2 主责，P5 配合）**：
   - **锁文件安全顺序**：先校验全部输入目录、配置与 `git tag -l freeze` 检查（非 `--synthetic` 模式下若不存在 `freeze` tag 应默认拒绝执行并提示先打 `freeze` tag！），确认无误后再写入 `runs/FINAL_TEST.lock`（`--synthetic` 测试模式必须要求显式 `--out-dir` 且写锁在临时目录内，绝不触碰 `runs/FINAL_TEST.lock` 或真实 Qlib 数据）。
   - **零费用复用盲态组合指令**：默认直接读取各实验冻结前已生成的 `runs/<run>/portfolio/portfolio_order.json`（及 `library.json`），无需在锁箱阶段重复付费调用 `PortfolioManager`（仅当显式指定且缺订单时才允许 `--replay` 缓存或调用 PM）。
   - **主结果评估（`AccessLevel.FINAL`，`csi300`）**：
     - 对 `w2_e1`（Ours）、`w2_b2`（B2）、`w2_b3`（B3）、`w2_e3a`、`w2_e3b`、`w2_e3c`、`w2_e3d`：分别输出（a）原冻结 `PortfolioOrder` 指定合成器，以及（b）预登记双合成器对照（`linear_icir` 与固定超参 `lgbm`，空库统一走显式 100% 现金零交易契约）在 `meta_valid`、`test_a`（2024）、`test_b`（2025-01～2026-09）与完整 `final_test` 上的因子级指标（IC、ICIR、RankIC、RankICIR）与组合级 8 项扣费回测指标 + 净值 CSV。
     - **受控 `B1` 与 `Ours+`**：在 `05_final_test.py` 内部（`--synthetic` 下用合成特征替身，真实锁箱下用 Qlib `Alpha158`）使用固定 `lgbm_params`（`factor_train` 训练、`factor_valid` 早停，绝不重调超参）评估 `B1`（Alpha158 + LightGBM）与 `Ours+`（Alpha158 拼接 `w2_e1` 入库因子；当 `w2_e1` 库为空时，显式标注 `Ours+ == B1 (0 incremental AlphaGodel factors)` 并复用同一预测，避免重复训练噪声）。
   - **E5 稳健性矩阵（0 元 LLM）**：对 `B1`、`B2`、`B3`、`E1`（及非空消融）输出：（a）`csi500` 稳健性股票池（配 `SH000905` 基准，若本地无 `SH000905` 特征则显式检查并在脚本中回退披露）；（b）双倍交易成本（`open_cost=0.0010, close_cost=0.0030`）；（c）`topk` $\in \{30, 50\}$（注意兼容 `max_weight` 调整为 `max(order.max_weight, 1/topk)` 的稳健性切片说明）。
   - **审计指标（选择 gap、DSR、PBO）**：
     - 选择 gap：对非空库调用 `selection_gap_table`；对空库（如 `w2_e1`、`w2_e3a`、`w2_e3d`）不调崩溃路径，显式输出结构化空库记录（`n_factors=0, rank_ic_*=None, status="empty_library"`）。
     - DSR：明确统计全项目试验总次数 $N$（去重或总评估因子尝试数 + 外层候选基因组数，公式写清并存入 JSON），对各方法 `final_test` 日超额或净收益计算 `deflated_sharpe_ratio`（现金零方差序列显式返回 `dsr=None, note="zero_variance_cash"`）。
     - PBO：当某外层实验存在 $\ge 2$ 个产生不同非零收益序列的基因组版本时调用 `pbo_cscv(M, S=16)`；当所有版本均为空库/零方差时显式记录 `pbo=None, status="degenerate_identical_variants"`，严禁报错崩溃或伪造数值。

3. **完善 `scripts/06_make_figures.py` 冻结后模式（P5）**：
   - 增加可选参数（如 `--final-dir runs/final`），在不破坏现有冻结前 Factor-Valid 出图命令的前提下，支持读取 `05_final_test.py` 产出的 CSV/JSON 绘制 `Test-A`/`Test-B` 净值对比图与 `E1` vs `E3a` 选择 gap 图（空库时清晰标注 `"Empty factor library across all generations (0 finite composite RankIC)"`）。
   - 同步修正 `docs/design/03_experiments.md` 中关于 `E3d` 独立运行 4 代的一句说明。

4. **纯合成离线锁箱测试（P2/P5）**：
   - 新增 `tests/test_final_test_offline.py`，仅使用 `--synthetic`（及 `tmp_path` 隔离目录），完整覆盖：
     1. 非空库（1 因子与多因子）+ 空库（`{}`）+ `Ours+` 退化分支的一站式 `05_final_test.py --synthetic` 执行与 `06_make_figures.py` 出图；
     2. 锁文件二次执行阻断与 `--force-with-disclosure` 追加披露；
     3. 非 `--synthetic` 且无 `freeze` git tag 时的前置拒绝保护；
     4. 确保测试全程 **0 次真实 Qlib `meta_valid`/`final_test` 读取**、**0 次真实 LLM 调用**。

## 允许写入范围

- `scripts/05_final_test.py`、`scripts/06_make_figures.py`
- `tests/test_final_test_offline.py`
- `docs/design/03_experiments.md`、`docs/handoff/HANDOFF.md`、`docs/handoff/results/T05R_lockbox_readiness_result.md`
- **禁止修改**：`runs/LEDGER.jsonl`、`runs/w2_*` 下任何已有实验工件、`genomes/v0/`、`configs/base.yaml`。原则上不修改 `alphagodel/` 受保护内核文件以保持 `MANIFEST.sha256.json` 不变。

## 完成标准（冻结放行门禁）

1. `.venv/bin/python -m pytest -q` 与 `.venv/bin/python -m pytest -m qlib -q` 全部通过（含新增离线锁箱单测）。
2. `verify(Path('alphagodel/core/MANIFEST.sha256.json')) == []`，且清单 SHA-256 保持 `77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773`。
3. 抽检 `.venv/bin/python scripts/replay_w2.py --source runs/w2_e1 --out /tmp/t05r_check_e1` 与 `--source runs/w2_b2/portfolio --out /tmp/t05r_check_b2p` 均通过。
4. `runs/FINAL_TEST.lock` **依然不存在**；`runs/LEDGER.jsonl` SHA-256 保持 `e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c`（0.00 元新增费用）；`runs/w2_evidence/SHA256SUMS` 622 项零失配。
5. 完成后由人类/P1 检查 `git status`，将 W2 + T05R 跟踪文件干净 `git commit` 并打 `git tag -a freeze`，随后方可正式执行唯一一次 `05_final_test.py`。
