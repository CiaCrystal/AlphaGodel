# HANDOFF — AlphaGodel 交接文档

> **用途**：人与人、人与 AI Agent、Agent 与 Agent 之间的交接。任何人（或 Agent）开始工作前先通读本文件；结束工作前必须更新本文件（规则见 [AGENTS.md](../../AGENTS.md)）。
> **原则**：只写事实与决定；过时内容直接改掉，不要累积；历史留在“会话日志”和 git 记录里。

**最后更新**：2026-11-15 · 由：Antigravity（协助 P2）· 当前阶段：**W1 — T01 真实数据与评估回测链路已打通**

---

## 1. 一页概览

| 项 | 内容 |
|---|---|
| 目标 | 方向三 RSI：双层自我改进因子研究系统 + 收益-风险审计；以 80–90 档为底线，冲击 90+ |
| 截止 | 第 15 周课堂汇报（计划 2026-12-06 前）；代码冻结 2026-12-01 晚（git tag `freeze`） |
| 预算 | DeepSeek Flash，共 50 元；按实验分账，硬熔断（见第 6 节） |
| 数据 | `data/qlib_data/cn_data`，2000-01-04 ~ 2026-09-30，主股票池 CSI300 |
| 方案文档 | [01_overview](../design/01_overview.md) · [02_architecture](../design/02_architecture.md) · [03_experiments](../design/03_experiments.md) · [04_plan](../design/04_plan.md) |

## 2. 模块状态

状态：✅ 已实现且有测试 · 🟡 骨架或部分实现 · ⬜ 未开始 · 🔴 阻塞

| 模块 | 文件 | 负责人 | 状态 | 说明 / 下一步 |
|---|---|---|---|---|
| 配置 | `alphagodel/config.py`, `configs/` | P1 | ✅ | 单继承 + 深合并 |
| 数据结构 | `alphagodel/schemas.py` | P1 | ✅ | 改动即接口变更 |
| 数据访问 / 切分 | `core/data.py` | P2 | ✅ | 隔离期（含 `test_a`）与权限已测；真实 Qlib 加载、parquet 缓存与右窗口截断（`_causal_qlib_query`）已验证 |
| DSL | `core/dsl.py` | P2 | ✅ | 白名单、前视静态检查、深度、相似度 |
| 动态因果检验 | `core/causality.py` | P2 | ✅ | `Evaluator.causality` 与绕过 DSL 的 `Ref($close, -1)` 动态前视检验已在真实数据通过 |
| 评估器 | `core/evaluator.py` | P2 | ✅ | 矩阵向量化 `daily_ic` / `factor_autocorr` / `cs_winsorize_mad` + 内存缓存；单因子首次 ~3.9s、缓存命中 ~0.45s |
| 合成 / MetaScorer | `core/composite.py` | P2 | ✅ | 线性 ICIR、`train_lgbm` 及 `MetaScorer.score` 结构已在真实数据验证 |
| 回测 | `core/backtest.py` | P2 | ✅ | Qlib 0.9.7 `backtest_daily` + `TopkDropoutStrategy` + `codes` 股票池过滤已在 Factor-Valid 跑通（~5.8s） |
| 内核入库硬边界 | `core/admission.py` | P2 | ✅ | |
| 显著性门控 | `core/gate.py` | P1 | ✅ | Newey-West + τ_k |
| LLM 客户端 | `core/llm.py`, `core/mock_llm.py` | P3 | 🟡 | 缓存、回放、mock 已测；**DeepSeekBackend 待真实 Key 冒烟测试** |
| 预算账本 | `core/budget.py` | P3 | ✅ | 单价为占位值，待校准 |
| 完整性校验 | `core/integrity.py` | P1 | ✅ | `scripts/build_manifest.py` |
| 轨迹日志 | `core/tracelog.py` | P3 | ✅ | |
| 诊断工具 | `tools/*.py` | P4 | 🟡 | 8 个工具在合成数据上可运行；`ic_by_industry` 未实现（可选）；基准收益暂用成分股均值代替，待改为指数 |
| 内层 Agent | `agents/*.py` | P3 | 🟡 | mock 端到端已通；Prompt 质量需用真实 LLM 迭代 |
| 诊断师 ReAct | `agents/diagnostician.py` | P4 | 🟡 | mock 已通 |
| 基因组 v0 | `genomes/v0/` | P1/P3/P4 | 🟡 | 契约测试通过；Prompt 内容需真实调用打磨 |
| 外层循环 | `meta/*.py` | P1 | 🟡 | mock + 合成数据下 2 代端到端已通（含递归槽位） |
| 审计 | `audit/*.py` | P5 | 🟡 | DSR/PBO/蜜罐/校准度已测；gap 曲线待真实数据 |
| 脚本 | `scripts/` | 全员 | 🟡 | `00_check_data` / `dev_eval_sanity` / `01_baseline_alpha158`(`factor_valid`) 已跑通；`05` 锁箱主体未实现（W3） |
| 宏观数据 | `scripts/fetch_macro.py` | P4 | ⬜ | AkShare 函数名与列名待核对 |

## 3. 任务看板

### 进行中 / 下一步（W1：11/16–11/22）
> 任务提示词放在 `docs/handoff/tasks/`。**T01（数据与评估链路）已完成，下一步为 T02（P3 单价校准与内层真实运行）。**

- [x] **T01 · P2** 打通真实数据与评估链路 → [tasks/T01_data_and_eval_pipeline.md](tasks/T01_data_and_eval_pipeline.md)（包含下面 P2 的核心验证）
- [x] **P2** 运行 `scripts/00_check_data.py`，把复权口径、成分股、2024 年后缺失情况写入 README 的“Data disclosure”和本文件第 5 节
- [x] **P2** 让 `pytest -m qlib` 通过；测量单因子评估耗时，完成向量化与缓存优化
- [ ] **P2** 跑通 `scripts/01_baseline_alpha158.py --eval-segment meta_valid`，得到 B1 参考值（注：Qlib 0.9.7 / MLflow 适配已修并在 `factor_valid` 跑通；T01 严守零泄漏约束未触碰 `meta_valid`，正式登记 B1 时执行一次即可）
- [ ] **P3** 配置 `.env`，运行 `scripts/calibrate_llm_price.py --n 20`，更新 `configs/base.yaml` 中的单价和本文件第 6 节
- [ ] **P3** 真实 LLM 跑 `02_run_inner.py --rounds 3`（约 0.3 元），修 Prompt 与 JSON 解析问题
- [ ] **P4** `fetch_macro.py` 核对映射并生成 CSV；将基准收益改为直接读取 SH000300
- [ ] **P1** 运行 `build_manifest.py`；用真实数据跑外层冒烟测试（1 代，R=1）
- [ ] **P5** 日志案例筛选脚本（从 `trace.jsonl` 抽取辩论、诊断、补丁三类案例）
- [ ] **M1（11/22）**：v0 内层真实运行 + 组合经理 + Qlib 回测净值，并与 B1 对比

### 待办（W2–W3）
- [ ] 夜间启动 E1 主实验（11/25）
- [ ] E2 等预算对照、E3a–c 消融
- [ ] 审计实验 E4（蜜罐对照：规则写入 Prompt vs 不写）
- [ ] `05_final_test.py` 实现（W3，冻结后执行一次）
- [ ] 报告与 PPT

### 已完成
- [x] 真实数据核对、向量化评估器、动态前视截断与 Factor-Valid 回测链路（2026-11-15，T01）
- [x] 方案文档（docs/design/00–04）
- [x] 代码骨架、基因组 v0、配置、测试（2026-11-15）

## 4. 决策日志（按时间倒序，追加不删）

| 日期 | 决策 | 理由 | 影响 |
|---|---|---|---|
| 2026-11-15 | `configs/base.yaml` 保持原 `data.fields` 与 `data.label = Ref($close, -2) / Ref($close, -1) - 1` 不变 | 实测 `cn_data` 中 `$open/$high/$low/$close/$vwap` 已是后复权口径（`$close = raw_close * $factor`，首交易日归一为 1.0，`$adjclose/$close` 恒定，除权日无断崖，`$vwap` 与 `$close` 同口径） | `configs/base.yaml`, `README.md`, `data/README.md` |
| 2026-11-15 | Python 3.11 + `pyqlib==0.9.7`；`requirements.txt` 新增 `pyarrow>=15.0,<20.0`；`init_qlib` 将 MLflow 目录迁至 `runs/_mlruns` 并设 `MLFLOW_ALLOW_FILE_STORE=true` | `pyqlib==0.9.7` 依赖 `numpy==1.26.4`，而 `pyarrow>=20` 要求 NumPy 2.0；`mlflow 3.18` 默认拒绝本地文件存储，且用纯路径可绕开 Qlib `expm.py` 的 `lstrip("/")` 在 macOS 创建 `./Users` 的 bug | `requirements.txt`, `core/data.py`, `scripts/01_baseline_alpha158.py` |
| 2026-11-15 | `DataAccess.load_range` 增加 `_causal_qlib_query` 将 `query_end` 截断在 `end_index`，并修正 `test_a` 起点隔离期 | Qlib `LocalExpressionProvider` 默认按右窗口扩展读取 `end_index + rght_etd`，会使 `Ref($close, -1)` 绕过动态截断比较并在分段右边界产生前视泄漏；缓存键版本升至 `v2` | `core/data.py`, `tests/test_qlib_smoke.py` |
| 2026-11-15 | `init_qlib` 默认 `kernels=1`；`cs_winsorize_mad` / `daily_ic` / `factor_autocorr` 改为矩阵向量化 + `Evaluator` 内存缓存；`run_backtest` 传入信号股票池 `codes` | 消除 macOS `spawn` 多进程开销与 `groupby.apply` 瓶颈，单因子评估（含 5 因子库相关性）降至冷启动 ~3.9s、缓存命中 ~0.45s；Factor-Valid 回测从加载全市场 6,166 股降至 ~320 股（~5.8s） | `core/data.py`, `core/evaluator.py`, `core/backtest.py` |
| 2026-11-15 | 因子表示采用 Qlib 表达式 DSL，不用 Python 代码 | 安全、可静态查前视、Token 省；“改代码”的 RSI 发生在基因组的 policy 文件上 | `core/dsl.py` |
| 2026-11-15 | 四段切分 + 5 日隔离期；Final-Test 为 2024-01 ~ 2026-09 | 元层选择需要独立验证期；Test-B 在 LLM 知识截止后 | `configs/base.yaml` |
| 2026-11-15 | 门控 τ_k = max(1.65, √(2 ln k))，NW 滞后 5 期 | 按试验次数加严，思想同 DSR | `core/gate.py` |
| 2026-11-15 | 配对运行：同一库快照、同一 playbook 快照、同一种子 k；胜者的新因子并入全局库 | 降低方差，比较边际增量信息 | `meta/outer_loop.py` |
| 2026-11-15 | 每代先跑现任版本，其统计供 Meta-Agent 使用；补丁无效时现任版本的新因子照样入库 | 无效补丁不浪费预算 | 同上 |
| 2026-11-15 | Meta 槽位每 4 代开放一次；元生产力 3 代复核，不达标时回滚（回滚 = 在现任版本上恢复该槽位的新版本） | 受控递归，不丢弃之后被接受的改进 | `meta/metaproductivity.py` |
| 2026-11-15 | 补丁使用整槽位替换，不用 diff | Flash 模型写 diff 容易出错 | `meta/meta_agent.py` |
| 2026-11-15 | E3c“去 ReAct”= 诊断师 max_steps=0（仍调用 LLM，但不调工具） | 只隔离“工具调用”这一个变量 | `agents/inner_loop.py` |
| 2026-11-15 | 数据集放在 `data/qlib_data/cn_data`（APFS 克隆），不入 git | GitHub 单文件 100 MB 限制 | `.gitignore`, `data/README.md` |

## 5. 已知问题与风险

| # | 问题 | 负责人 | 状态 |
|---|---|---|---|
| K1 | 价格复权口径已核实：`$open/$high/$low/$close/$vwap` 均为后复权（首日=1.0），除权日平滑无断崖；注意截面裸 `$close` 反映上市以来累计涨幅而非名义股价，且 Qlib 涨跌停用的 `$change` 为未复权日涨幅 | P2 | 已解决 |
| K2 | DeepSeek Flash 单价与峰谷时段未用官方页面核实；`base.yaml` 中为占位值 | P3 | 待校准 |
| K3 | 数据侧已核实 `cn_data` 快照至 `2026-09-30`（二进制生成于 `2026-10-04`），`2024-01..2026-09` 共 666 交易日完整无断档；待 P3 确定具体 `DEEPSEEK_MODEL` 版本后核对其知识截止日是否早于 `2025-01-01` | P2/P3 | 数据已核，待核模型 |
| K4 | `InnerLoop.diagnoses` 只在单次运行内有效，跨代的 refine 拿不到旧诊断。可考虑把诊断存进 `FactorLibrary` 条目 | P3 | 待定 |
| K5 | `tools/context.py` 的基准收益用成分股等权均值近似，应改为 SH000300 指数（已确认 `SH000300` 在 2012–2026 零缺失） | P4 | 待改 |
| K6 | 修改 `core/agents/meta/tools/audit` 下任何 .py 后，必须重跑 `build_manifest.py`，否则真实外层运行会中止；开发期可加 `--no-manifest` | 全员 | 规则 |
| K7 | `rolling_ic_trend` 的 t 值因窗口重叠而偏大，只作参考 | P4 | 已在输出中标注 |
| K8 | `Evaluator` 输出的 `icir_*` 为日频 `mean/std`（未乘 √252），CSI300 经典单因子 Valid 日频 `RankICIR` 约 `0.07–0.12`（年化 `1.1–1.9`），而 `genomes/v0/policies/admission.py` 初始阈值 `MIN_ABS_ICIR_VALID = 0.15` 偏高；T02 真实内层运行需观察初始入库率 | P3/P1 | 待观察 |

## 6. 预算台账（真实调用后更新）

| 预算键 | 上限（元） | 已花（元） | 备注 |
|---|---|---|---|
| dev | 8.0 | 0 | |
| main_rsi | 11.0 | 0 | |
| baseline_fixed_v0 | 10.0 | 0 | |
| abl_no_gate | 7.0 | 0 | |
| abl_no_debate | 3.0 | 0 | |
| abl_no_react | 3.0 | 0 | |
| abl_no_recursion | 3.0 | 0 | P1 优先级，可舍弃 |
| audit | 2.0 | 0 | |
| final | 0.5 | 0 | |
| **合计** | **47.5**（预留 2.5） | **0** | 真实数字以 `runs/LEDGER.jsonl` 为准 |

## 7. 常用命令

```bash
source .venv/bin/activate
python scripts/00_check_data.py             # 数据完整性与复权口径核对
pytest -q                                   # 全部测试（含真实 Qlib 冒烟测试，零费用）
pytest -m qlib -q                           # 仅跑真实 Qlib 冒烟与动态前视测试
python scripts/dev_eval_sanity.py           # 4 个已知因子评估 + LGBM 合成 + Factor-Valid 回测验收
python scripts/02_run_inner.py --mock --synthetic --rounds 3 --run-name demo_inner
python scripts/03_run_rsi.py --mock --synthetic --generations 2 --run-name demo_rsi --no-manifest
python scripts/build_manifest.py            # 改完内核后执行
```

---

## 8. 会话日志（追加到末尾；每次一条）

<!-- 模板：
### YYYY-MM-DD HH:MM · <谁 / 哪个 Agent> · <角色 Px>
- **做了什么**：
- **改动文件**：
- **测试**：pytest 结果
- **花费**：x.xx 元（预算键）
- **遗留 / 下一步**：
- **需要别人注意**：
-->

### 2026-11-15 15:00 · Antigravity（协助 P1）· P1
- **做了什么**：项目从中文文件夹整理为 `AlphaGodel/`；方案文档移入 `docs/design/`；数据集克隆到 `data/qlib_data/cn_data`；生成完整代码骨架（内核、工具、Agent、外层、审计、脚本）、基因组 v0、6 个实验配置、离线测试；新建本交接文档与 `AGENTS.md`。
- **改动文件**：整个仓库（初始提交）
- **测试**：`pytest -q` → 79 passed, 1 skipped（`test_qlib_smoke.py` 因本机 .venv 无 pyqlib 跳过）；离线演示 `03_run_rsi.py --mock --synthetic --generations 8` 跑通（第 4、8 代为递归槽位）；内核清单已生成（45 个文件）
- **花费**：0 元
- **遗留 / 下一步**：见第 3 节 W1 任务；最优先的是 P2 数据核对和 P3 单价校准
- **需要别人注意**：`.venv/` 是本机测试环境（只装了 numpy/pandas/pyyaml/pytest），组员请按 README 用 `requirements.txt` 安装完整环境

### 2026-11-15 16:15 · Antigravity（协助 P2）· P2
- **做了什么**：完成 T01 全链路打通——用 `/opt/homebrew/bin/python3.11` 重建完整 `.venv`（含 `pyqlib==0.9.7`、`pyarrow-19.0.1`、`lightgbm-4.7.0`）；完善并运行 `00_check_data.py` 查清复权口径、成分股、缺失率、基准与数据来源，补齐 `README.md` 和 `data/README.md`；修复 `DataAccess.load_range` 的 Qlib 右窗口扩展前视漏洞（`_causal_qlib_query`）与 `test_a` 隔离期；将 `Evaluator`（`cs_winsorize_mad`、`daily_ic`、`factor_autocorr`）改为矩阵向量化实现并增加内存缓存；优化 `run_backtest` 的 `Exchange` 股票池过滤；修复 `train_lgbm` 和 `01_baseline_alpha158.py` 与 Qlib 0.9.7 / MLflow 3.18 的兼容问题；新建 `scripts/dev_eval_sanity.py` 在 Factor-Train / Factor-Valid 上完成 4 个经典因子评估、LGBM 合成、Factor-Valid 回测与 `MetaScorer.score` 结构校验（全程零触碰 `meta_valid` / `final_test` 收益或 IC）；重建内核哈希清单。
- **改动文件**：`requirements.txt`, `README.md`, `data/README.md`, `alphagodel/core/{data.py,evaluator.py,composite.py,backtest.py,MANIFEST.sha256.json}`, `scripts/{00_check_data.py,01_baseline_alpha158.py,dev_eval_sanity.py}`, `tests/test_qlib_smoke.py`, `docs/handoff/HANDOFF.md`
- **测试**：`pytest -q` → 83 passed（79 个离线测试 + 4 个 `@pytest.mark.qlib` 真实数据测试全部通过）；`dev_eval_sanity.py --cold-bench` 与 `01_baseline_alpha158.py --eval-segment factor_valid` 均通过
- **花费**：0 元（零 LLM 调用）
- **遗留 / 下一步**：进入 T02（P3 配置 `.env`、校准 DeepSeek 单价、跑真实内层 `02_run_inner.py --rounds 3`）；P4 完成 `fetch_macro.py` 与 `tools/context.py` 指数基准替换；正式记录 B1 时运行一次 `01_baseline_alpha158.py --eval-segment meta_valid`
- **需要别人注意**：（1）其他组员在 macOS 新建虚拟环境时若无系统 OpenMP，需 `brew install libomp`（本机 `.venv` 已通过 `@rpath` 绑定 `sklearn/.dylibs/libomp.dylib`）；（2）截面裸 `$close` 为首日=1.0 的累计涨幅倍数而非名义股价，Prompt 引导因子猜想时应使用比值/涨跌幅而非裸价格水平；（3）留意 K8（日频 `RankICIR` 量级与 `v0` 入库阈值 `0.15` 的匹配）
