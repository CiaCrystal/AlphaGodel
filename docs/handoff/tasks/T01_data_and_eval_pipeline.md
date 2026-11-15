# T01 · 打通真实数据与评估链路（环境 → 数据核对 → 评估器 → 回测）

> 交给 coding agent 的任务提示词。负责人：P2（数据与评估）。预计 1–1.5 天。API 花费：0 元。

---

你在仓库 `/Users/htz/Desktop/Code/AlphaGodel`（项目名 AlphaGodel）里工作。这是一个基于 Qlib 的 A 股 LLM 因子研究系统，带递归自我改进。代码骨架已经完成，离线测试全部通过（79 passed, 1 skipped），但**从未在真实 Qlib 数据上跑过**。你的任务是打通“真实数据 → 因子评估 → 回测”这条链路。后续所有工作（内层 Agent 真实运行、外层 RSI、实验）都依赖这一步。

## 开始前必读（按顺序）
1. `AGENTS.md`：工作守则，必须遵守
2. `docs/handoff/HANDOFF.md`：当前状态、已知问题 K1/K3/K6
3. `docs/design/02_architecture.md` 第 1、3.3、6 节，以及 `configs/base.yaml`
4. 源码：`alphagodel/core/data.py`、`evaluator.py`、`causality.py`、`composite.py`、`backtest.py`，`scripts/00_check_data.py`、`01_baseline_alpha158.py`，`tests/test_qlib_smoke.py`

## 任务

### 1. 环境
- 用 `/opt/homebrew/bin/python3.11` 重建 `.venv`（当前的 `.venv` 只装了测试依赖，可以删掉重建），然后 `pip install -r requirements.txt`
- `DataAccess` 的 parquet 缓存需要 `pyarrow`，但 `requirements.txt` 里没有：把它加进去
- 如果 `pyqlib==0.9.7` 在 3.11 上装不上，换一个可行的 Python 或 Qlib 版本，并在 HANDOFF 决策日志中记录
- 只有 `pip install` 需要联网，其余步骤都离线完成

### 2. 数据核对（对应 HANDOFF 中的 K1、K3）
运行 `python scripts/00_check_data.py`（脚本有 bug 就修），弄清楚以下问题：
- **复权口径**：`$close`、`$adjclose`、`$factor` 之间是什么关系？`$close` 是否已经复权？找一只有送转或拆股记录的股票，检查除权日前后 `$close` 有没有断崖。结论决定 `configs/base.yaml` 中的 `data.fields` 和 `data.label` 是否需要修改（例如改用复权价表达式）。**同时确认 `$vwap` 与 `$close` 的口径是否一致**
- 2012–2026 年各年 CSI300 / CSI500 的成分股数量是否合理（约 300 / 500），2024 年之后成分是否仍在更新
- 各年缺失率；2024-01 至 2026-09 是否有整段缺失
- 基准 `SH000300` 在 2024 年后是否完整
- 数据来源：判断是否为 `chenditc/investment_data` 的 Qlib bin 格式，能确定版本或日期就写明
- 把结论写入 `README.md` 的 “Data disclosure” 一节（替换 TODO）和 `data/README.md`

### 3. 让 Qlib 冒烟测试通过
- `pytest -m qlib -q` 全部通过。重点检查 `DataAccess.load_range`：`D.features` 返回的索引顺序、列名，`swaplevel` 之后是否为 `(datetime, instrument)`，以及缓存读写
- 检查 `DataAccess.segments()`：隔离期是否生效，四段区间是否互不重叠

### 4. 评估器的正确性与速度
新建 `scripts/dev_eval_sanity.py`，用 `Evaluator`（INNER 权限）在 Factor-Train / Factor-Valid 上评估以下 4 个已知因子，打印 `FactorReport` 和耗时：
- `-1 * ($close / Ref($close, 5) - 1)`：5 日反转，A 股中 RankIC 预期为正
- `-1 * Std($close / Ref($close, 1) - 1, 20)`：低波动
- `-1 * Mean($volume, 5) / (Mean($volume, 60) + 1e-12)`：异常放量
- `($close - $vwap) / $vwap`

验收要求：
- 符号与金融常识一致，|RankIC| 量级大约在 0.01–0.08。如果明显异常（例如全部接近 0 或超过 0.2），排查标签、复权、截面处理或对齐问题
- **单因子评估（含库相关性计算，库里放 5 个因子）在缓存命中时 < 10 秒，首次 < 30 秒**。`daily_ic` 目前用 `groupby().apply`，大概率太慢：改成向量化实现（先 `unstack` 成 日期 × 股票 矩阵，再按行算秩相关）。`factor_autocorr` 同理。`tests/test_*` 中已有的行为必须保持不变
- `Evaluator.causality` 在真实数据上能跑通，干净因子返回 True
- 另外直接调用 `core.causality.check_causality`，传入一个绕过 DSL 的前视序列（例如用 `DataAccess.load_range` 读取 `Ref($close, -1)`），确认它返回 False。这证明动态检验有效。把它写成一个 `@pytest.mark.qlib` 测试

### 5. 合成与回测
- `run_backtest`：用上面 5 日反转因子的截面 z-score 作为信号，**只在 Factor-Valid（2020–2021）上**回测，检查是否与 Qlib 0.9.7 的 API 匹配（`backtest_daily`、`TopkDropoutStrategy`、`risk_analysis` 的签名与返回结构），输出 `compute_metrics` 的全部指标和年化换手。有问题直接修 `core/backtest.py`
- `train_lgbm`：在 4 个因子上训练（Factor-Train 训练、Factor-Valid 早停），确认能跑通
- `MetaScorer.score`：用 4 个因子跑一次，**只检查返回序列的长度、索引范围和类型**，不要打印、记录或分析 Meta-Valid 上的数值（避免信息泄漏，见下方约束）

### 6. Alpha158 基线（时间允许时做）
跑通 `python scripts/01_baseline_alpha158.py --eval-segment factor_valid`（注意：先用 factor_valid 验证流程，**不要**跑 meta_valid 或 final_test），并修复 handler / model 参数与 Qlib 0.9.7 不匹配的地方。

## 约束（必须遵守）
- **不调用任何 LLM API**，不需要 `.env`。本任务花费必须是 0 元
- **禁止计算或查看 Meta-Valid（2022–2023）和 Final-Test（2024-01 起）上的任何因子或策略表现**。数据质量检查（缺失率、成分股数量、基准是否完整）可以覆盖全时段，但不能涉及收益或 IC
- 不要修改 `genomes/`、`alphagodel/meta/`、`alphagodel/agents/`，不要运行 `scripts/05_final_test.py`
- 修改 `alphagodel/schemas.py` 中的数据结构或任何公开函数签名，都要同步更新 `docs/design/02_architecture.md`，并在 HANDOFF 决策日志中记录
- 修改了 `alphagodel/core|tools|agents|meta|audit` 下的 .py 文件，结束前必须执行 `python scripts/build_manifest.py`
- 不要提交大文件：`runs/` 与 `data/qlib_data/` 已被忽略，保持现状

## 完成标准
1. `pytest -q` 全部通过（离线测试数 ≥ 79，新增的 qlib 测试在完整环境下也通过）
2. `pytest -m qlib -q` 通过
3. `scripts/dev_eval_sanity.py` 能运行，4 个因子的报告合理，耗时达标
4. Factor-Valid 区间的回测能输出完整指标
5. README 的 “Data disclosure” 已填写；HANDOFF 已更新：第 2 节模块状态、第 3 节看板勾选、第 4 节决策日志（复权口径、版本调整、性能优化方案）、第 5 节 K1/K3 的结论、第 8 节追加一条会话日志
6. 内核清单已重建

## 最后回复给我的内容
- 一张结论表：复权口径 / 成分股 / 缺失 / 基准 / 数据来源
- 4 个因子的 RankIC（train / valid）、ICIR、耗时
- Factor-Valid 回测指标
- 改了哪些文件、为什么改
- 遗留问题，以及对下一步（T02：内层 Agent 真实 LLM 运行）的提醒
