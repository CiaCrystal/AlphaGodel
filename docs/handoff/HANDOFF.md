# HANDOFF — AlphaGodel 交接文档

> **用途**：人与人、人与 AI Agent、Agent 与 Agent 之间的交接。任何人（或 Agent）开始工作前先通读本文件；结束工作前必须更新本文件（规则见 [AGENTS.md](../../AGENTS.md)）。
> **原则**：只写事实与决定；过时内容直接改掉，不要累积；历史留在“会话日志”和 git 记录里。

**最后更新**：2026-11-15 · 由：Antigravity（P1 的协助 Agent）· 当前阶段：**W0 → W1 交接，代码骨架已完成**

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
| 数据访问 / 切分 | `core/data.py` | P2 | 🟡 | 隔离期与权限逻辑已测；**Qlib 加载待用真实数据验证**（`tests/test_qlib_smoke.py`） |
| DSL | `core/dsl.py` | P2 | ✅ | 白名单、前视静态检查、深度、相似度 |
| 动态因果检验 | `core/causality.py` | P2 | 🟡 | 函数已实现；`Evaluator.causality` 待真实数据验证 |
| 评估器 | `core/evaluator.py` | P2 | 🟡 | 纯 pandas 指标已写；需在真实数据上测速度（目标：单因子 < 10 s） |
| 合成 / MetaScorer | `core/composite.py` | P2 | 🟡 | 线性 ICIR 已写；LGBM 待验证 |
| 回测 | `core/backtest.py` | P2 | 🟡 | `backtest_daily` 调用需对照 Qlib 0.9.7 验证 |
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
| 脚本 | `scripts/` | 全员 | 🟡 | 00/01 待验证；05 锁箱主体未实现（W3） |
| 宏观数据 | `scripts/fetch_macro.py` | P4 | ⬜ | AkShare 函数名与列名待核对 |

## 3. 任务看板

### 进行中 / 下一步（W1：11/16–11/22）
- [ ] **P2** 运行 `scripts/00_check_data.py`，把复权口径、成分股、2024 年后缺失情况写入 README 的“Data disclosure”和本文件第 5 节
- [ ] **P2** 让 `pytest -m qlib` 通过；测量单因子评估耗时，必要时加特征缓存
- [ ] **P2** 跑通 `scripts/01_baseline_alpha158.py --eval-segment meta_valid`，得到 B1 参考值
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
- [x] 方案文档（docs/design/00–04）
- [x] 代码骨架、基因组 v0、配置、测试（2026-11-15）

## 4. 决策日志（按时间倒序，追加不删）

| 日期 | 决策 | 理由 | 影响 |
|---|---|---|---|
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
| K1 | 价格是否复权未确认（数据中有 `$close`、`$adjclose`、`$factor`） | P2 | 待查 |
| K2 | DeepSeek Flash 单价与峰谷时段未用官方页面核实；`base.yaml` 中为占位值 | P3 | 待校准 |
| K3 | DeepSeek 模型知识截止日期未确认，Test-B 起点可能需要后移 | P2 | 待查 |
| K4 | `InnerLoop.diagnoses` 只在单次运行内有效，跨代的 refine 拿不到旧诊断。可考虑把诊断存进 `FactorLibrary` 条目 | P3 | 待定 |
| K5 | `tools/context.py` 的基准收益用成分股等权均值近似，应改为 SH000300 指数 | P4 | 待改 |
| K6 | 修改 `core/agents/meta/tools/audit` 下任何 .py 后，必须重跑 `build_manifest.py`，否则真实外层运行会中止；开发期可加 `--no-manifest` | 全员 | 规则 |
| K7 | `rolling_ic_trend` 的 t 值因窗口重叠而偏大，只作参考 | P4 | 已在输出中标注 |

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
pytest -q                                   # 全部离线测试（不需要 Qlib，零费用）
pytest -m qlib                              # 真实数据冒烟测试（需要 pyqlib）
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
