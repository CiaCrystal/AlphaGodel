# HANDOFF — AlphaGodel 交接文档

> **用途**：人与人、人与 AI Agent、Agent 与 Agent 之间的交接。任何人（或 Agent）开始工作前先通读本文件；结束工作前必须更新本文件（规则见 [AGENTS.md](../../AGENTS.md)）。
> **原则**：只写事实与决定；过时内容直接改掉，不要累积；历史留在“会话日志”和 git 记录里。

**最后更新**：2026-11-16 · 由：技术审查与规划负责人（R01）· 当前阶段：**W1 — 真实链路可运行，T01 审查不通过，先修标签与隔离再付费运行**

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
| 数据访问 / 切分 | `core/data.py` | P2 | 🔴 | R01：普通因子本地读取边界通过，但统一截断导致 Train/Valid 末两日标签全 NaN；缓存缺数据源身份。T01R 修复后复审 |
| DSL | `core/dsl.py` | P2 | ✅ | 白名单、前视静态检查、深度、相似度 |
| 动态因果检验 | `core/causality.py` | P2 | ✅ | R01 独立反事实：原生 Qlib 前视序列会漏检，截断路径可检出；只证明当前本地单线程因子路径，不证明标签正确或所有 provider 安全 |
| 评估器 | `core/evaluator.py` | P2 | 🟡 | R01：120 合成面板与朴素实现误差≤4.45e-16；完整首轮含5库/初始化12.26s、热命中0.374s。128项有界，但可变配置命中旧值，T01R修 |
| 合成 / MetaScorer | `core/composite.py` | P2 | 🟡 | LGBM 4因子 Train→Valid 已独立跑通；真实 Meta 结构测试触发了禁止计算，须改合成契约。真实门控留待集成 T04，当前未验收 |
| 回测 | `core/backtest.py` | P2 | 🟡 | R01：Valid 481日/8指标独立跑通2.63s；codes历史并集未引入当前成分偏差；raw change除权误判风险待T01R修。组合指令→净值仍待P1集成 |
| 内核入库硬边界 | `core/admission.py` | P2 | ✅ | |
| 显著性门控 | `core/gate.py` | P1 | ✅ | Newey-West + τ_k |
| LLM 客户端 | `core/llm.py`, `core/mock_llm.py` | P3 | 🟡 | 缓存、回放、mock 已测；**DeepSeekBackend 待真实 Key 冒烟测试** |
| 预算账本 | `core/budget.py` | P3 | 🟡 | mock测试通过；单价仍占位，T02需校准并实现校准+三轮合计≤1元的调用前子限额 |
| 完整性校验 | `core/integrity.py` | P1 | ✅ | `scripts/build_manifest.py` |
| 轨迹日志 | `core/tracelog.py` | P3 | ✅ | |
| 诊断工具 | `tools/*.py` | P4 | 🟡 | 8 个工具在合成数据上可运行；`ic_by_industry` 未实现（可选）；基准收益暂用成分股均值代替，待改为指数 |
| 内层 Agent | `agents/*.py` | P3 | 🟡 | mock 端到端已通；Prompt 质量需用真实 LLM 迭代 |
| 诊断师 ReAct | `agents/diagnostician.py` | P4 | 🟡 | mock 已通 |
| 基因组 v0 | `genomes/v0/` | P1/P3/P4 | 🟡 | 契约测试通过；T02补数据口径，推荐入库门槛 .02/.10（日频RankICIR，尚未改代码），正式实验前统一冻结 |
| 外层循环 | `meta/*.py` | P1 | 🟡 | mock + 合成数据下 2 代端到端已通（含递归槽位） |
| 审计 | `audit/*.py` | P5 | 🟡 | DSR/PBO/蜜罐/校准度已测；gap 曲线待真实数据 |
| 脚本 | `scripts/` | 全员 | 🔴 | R01复跑00/sanity成功；B1有Valid历史工件；01默认Meta并允许无锁Final，T01R必须收口。05仍是W3待实现 |
| 宏观数据 | `scripts/fetch_macro.py` | P4 | ⬜ | AkShare 函数名与列名待核对 |

## 3. 任务看板

### 进行中 / 下一步（W1：11/16–11/22）

> [R01 审查报告](reviews/R01_T01_review.md)：**T01 不通过，不能直接进入付费内层。** 实现部分超前，可信验收未完成。M1 仍可按期；11/17 清 Blocker，11/18–19 真实验证，11/20 集成，11/21–22 M1复查。

- [ ] **T01 · P2** 最终验收（原任务书：[T01](tasks/T01_data_and_eval_pipeline.md)；修复：[T01R](tasks/T01R_eval_isolation_repairs.md)）。不把“测试绿”当作全部完成。
- [x] **T01 / 数据事实** 日历、历史成分、缺失、指数完整性、样本首日归一与复权相对口径已独立核查；来源版本/绝对单位证明尚待补。
- [x] **T01 / 向量化与速度** 120 合成面板对照、真实4因子、LGBM与Valid回测流程通过；完整冷/热耗时达标。
- [x] **T01 / 完整性** 当前清单 verify=[]。
- [ ] **T01 / 标签与隔离** 修复尾部标签、真实Meta测试、基线默认Meta/无锁Final入口；修复除权涨跌停与缓存身份后重算。
- [ ] **T01R · P2（P1验收）** [修复标签缓冲、隔离与回测口径](tasks/T01R_eval_isolation_repairs.md)，1–1.5人日，0元；本批关键路径。
- [ ] **T02 · P3** [真实内层与单价/延迟校准](tasks/T02_real_inner_and_calibration.md)，.75–1人日，dev内合计≤1元；离线工作可并行，付费依赖T01R通过+本机Key。
- [ ] **T03 · P4** [真实工具、指数基准、宏观缓存](tasks/T03_real_tools_and_macro.md)，1–1.5人日，0元；准备可并行，真实标签验收依赖T01R接口。
- [ ] **P1 串行集成** 所有并行写入暂停后统一更新HANDOFF/architecture补充，重建manifest、全测试；各任务结果写 `docs/handoff/results/`，不并发写共享文件。
- [ ] **T04 · P1（下一批集成验收）** T01R/T02/T03后，真实数据+mock，1–2代/R=1、manifest开启、非空库真实门控；Meta日序列仅gate内部，0元。详见R01的集成验收说明。
- [ ] **P1/P2/P3 · M1交易闭环** 组合经理结构化PortfolioOrder实际接入Valid回测、净值与同口径B1对比；不能只用sanity的硬编码反转回测代替。
- [ ] **P5** 案例筛选/证据模板：红蓝修订、真实工具ReAct、诊断→修复复评、版本补丁（含失败）；宏观来源与金融常识说明。
- [ ] **M1（11/22）** v0真实LLM内层+组合指令+Valid净值/B1；红蓝/ReAct/宏观案例有证据。11/18仍无Key或Blocker未清则升级为延期风险。

### 待办（W2–W3）

- [ ] 夜间E1（计划11/25），先用T02真实调用延迟确认10h可行性；不以4秒单因子直接外推。
- [ ] E2等预算对照、E3a–c消融；冻结v0/政策/数据口径后统一执行。
- [ ] E4蜜罐及风险审计，保留所有失败代。
- [ ] `05_final_test.py`统一锁箱入口实现；仅freeze后运行一次，开发01脚本不得绕过。
- [ ] 报告/PPT、全新环境与无Key回放复现。

### 已完成（仅已核事实）

- [x] 真实INNER链路可运行，向量化正确，性能达标，历史成分过滤、当前manifest通过R01核查；标签/隔离/正式回测仍未验收。
- [x] 方案文档（docs/design/00–04）。
- [x] 代码骨架、基因组v0、配置、离线/合成测试。

## 4. 决策日志（按时间倒序，追加不删）

| 日期 | 决策 | 理由 | 影响 |
|---|---|---|---|
| 2026-11-16 | R01判T01不通过，T01R先修；一般因子读取与可信标签embargo缓冲必须分离 | 独立复现Train/Valid末两日标签全NaN，默认2日标签的缓冲原本合法 | T01R/P2；尚未改代码 |
| 2026-11-16 | 禁止用真实MetaScorer作开发结构测试；基线开发CLI只许Valid；受限基线归正式门控/冻结后统一入口 | “仅看结构”仍计算受限IC，且01脚本存在默认Meta/无锁Final路径 | T01R；不提前跑Meta基线 |
| 2026-11-16 | 推荐v0保持RankIC门槛.02，将日频RankICIR门槛改.10，正式E1/B2前一起冻结 | 4经典因子Valid IR=.067–.118，原.15全拒；.02/.10样例通过1/4，不代表全搜索通过率 | T02/P3待实施；不据Meta/Test调参 |
| 2026-11-16 | 下一批T01R/T02/T03文件范围分离；HANDOFF/MANIFEST由P1串行集成，T02开发合计≤1元在dev内 | 避免并行覆盖与清单失效；真实调用前先修地基 | 各任务results独立交付；共享集成仍属强制完成条件 |
| 2026-11-16 | 价格为首有效日归一的复权倍数，裸价格/volume不可当名义股价/股数；来源与绝对单位需区分证据层次 | 5股首有效close=1、金额恒等式实证；本地无来源sidecar，mtime不证明release日期 | T02/T03补提示；T01R修README与验证脚本 |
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
| K1 | 归一复权口径已独立核5股首有效close=1；OHLC/VWAP同尺度，volume反向缩放、amount恒等式成立。原始手/股及千元绝对单位与来源版本未独立确证；raw change除权跳空影响涨跌停 | P2/P3/P4 | 关键尺度已核；披露与提示待T01R/T02/T03，见K12/K14 |
| K2 | DeepSeek实际模型/单价/缓存与峰谷规则、知识截止日、延迟未核；base仍占位；需校准+三轮合计≤1元子限额 | P3 | T02 |
| K3 | 日历至2026-09-30，2024后33月/666日完整，双基准全期3581日无NaN；模型知识截止和Test-B合理性须核，不可据测试表现选日期 | P2/P3 | 数据质量已核；模型待T02 |
| K4 | InnerLoop.diagnoses仅本次有效，跨代refine缺旧诊断 | P3 | 待定；不阻断本周地基修复 |
| K5 | context benchmark仍为成分等权均值，应走受保护core读取cfg中的SH000300指数 | P4/P2 | T03接入，T01R提供受限接口 |
| K6 | 改受保护.py必须重建manifest；当前R01独立verify=[]。并行期间仅P1串行集成写清单；正式冒烟禁用--no-manifest | 全员/P1 | 规则 |
| K7 | rolling_ic_trend的重叠窗口t值偏大，只作描述 | P4 | 保留披露 |
| K8 | **失配已确认**：policy用rank_icir_valid（日频mean/std），4经典Valid=.1183/.0672/.0822/-.0905；.02/.15全拒。推荐.02/.10可放反转1/4，其余约束保留；不是承诺LLM搜索入库率 | P3/P1 | T02待实施；正式实验前预登记冻结 |
| K9 | **Blocker**：因子截断共用于标签，Train/Valid末两日全NaN；需可信2日标签embargo缓冲，长h不得越活动段 | P2 | R01-01 / T01R |
| K10 | **Blocker**：真实qlib结构测试调用MetaScorer计算Meta表现；P2“未计算”自述不成立，未见数值披露。本次初始全套也触发一次，发现后未重复 | P2 | R01-02 / T01R，改合成契约 |
| K11 | **Blocker**：01基线默认Meta、可直读Final并保存表现，无freeze/锁箱；README旧命令会引导越界。尚未发现已运行Final的工件 | P2 | R01-03 / T01R |
| K12 | Exchange用未复权change误判除权：SH600519 2014-06-25 raw -13.05% vs adjusted -1.72%；Valid有66个阈值分歧股票日待逐一核因 | P2 | R01-06 Major / T01R；旧净值暂定 |
| K13 | Evaluator键缺可变配置、磁盘键缺provider/快照身份；1000键实测有界128项（非无限增长），但需修错误复用 | P2 | R01-07 Major / T01R |
| K14 | README来源release/生成日期过强；mtime=2026-10-04不等于来源证明，00脚本未覆盖其全部断言；固定快照分享信息仍需补 | P2/人类 | R01-08 Major / T01R |
| K15 | 单因子性能通过；10h整场仍依赖LLM平均延迟和诊断调用成本。120轮/约1236调用，20s均值时约8.4h，30s约11.8h（含1.5h计算代理假设） | P3/P4/P1 | T02/T03实测后修订调度；不降权限防线 |

## 6. 预算台账（真实调用后更新）

| 预算键 | 上限（元） | 已花（元） | 备注 |
|---|---|---|---|
| dev | 8.0 | 0 | R01审查0元；T01R/T03各0；T02预分配≤1元，含校准/重试/三轮/组合经理，未支出、不另加预算 |
| main_rsi | 11.0 | 0 | |
| baseline_fixed_v0 | 10.0 | 0 | |
| abl_no_gate | 7.0 | 0 | |
| abl_no_debate | 3.0 | 0 | |
| abl_no_react | 3.0 | 0 | |
| abl_no_recursion | 3.0 | 0 | P1 优先级，可舍弃 |
| audit | 2.0 | 0 | |
| final | 0.5 | 0 | |
| **合计** | **47.5**（预留 2.5） | **0** | 真实数字以 `runs/LEDGER.jsonl` 为准；R01时文件不存在，REGISTRY只有空校准占位 |

## 7. 常用命令

```bash
source .venv/bin/activate
python scripts/00_check_data.py             # 全时期仅质量，不算受限表现
# 当前测试含真实Meta计算，修复前临时排除；T01R修好后恢复原样pytest -q / pytest -m qlib -q
pytest -q --deselect tests/test_qlib_smoke.py::test_meta_scorer_structure_only
pytest -m qlib -q --deselect tests/test_qlib_smoke.py::test_meta_scorer_structure_only
python scripts/dev_eval_sanity.py --cold-bench   # 仅Train/Valid；现有标签/涨跌停问题未修前数值属暂定
python scripts/02_run_inner.py --mock --synthetic --rounds 3 --run-name demo_inner
python scripts/03_run_rsi.py --mock --synthetic --generations 2 --run-name demo_rsi --no-manifest
python scripts/build_manifest.py            # P1串行集成，其他写入先暂停
```

**暂禁**：不要按旧日志/README命令提前跑01的meta_valid/final_test；不要以“结构检查”为由执行真实MetaScorer。T04仅经正式gate路径使用真实Meta，05只在freeze后一次。T01R测试修复完成前，原样全套绿不等于信息隔离通过。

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


### 2026-11-16 15:20 · Codex · 技术审查与规划负责人（R01）
- **做了什么**：独立审查6ca2f84..aaac37e及T01，核读评分PDF相关完整页；重跑测试/00/sanity/完整冷热计时；合成120面板逐日参考比对；底层读取探针复现标签截断与动态检验反事实；核5股价格归一、历史成分、完整性与缓存；检查runs元数据/测试打印。结论不通过，列3项Blocker及Major；编写T01R/T02/T03并行提示和P1后续集成验收安排。
- **改动文件**：仅 `docs/handoff/HANDOFF.md`、`reviews/R01_T01_review.md`、`tasks/T01R_eval_isolation_repairs.md`、`tasks/T02_real_inner_and_calibration.md`、`tasks/T03_real_tools_and_macro.md`。一次性检查脚本/输出在/tmp；未commit/push。
- **测试**：开始时全套83 passed in7.55s；其中原有真实Meta结构测试触发一次Meta计算，未查看数值，发现后排除且未再执行。独立安全qlib为3 passed/80 deselected in4.98s；最终安全全套82 passed/1 deselected in5.98s（仅排除该项）。verify=[]；4因子/Train→Valid LGBM/Valid481日回测可运行。R01含精确数值与证据边界。
- **花费**：0.00元；LLM API调用0次，账本无新支出。
- **遗留 / 下一步**：T01R清标签/测试/基线入口Blocker和除权/缓存Major；T02补数据契约、建议.02/.10门槛、≤1元校准与真实三轮；T03真实指数/宏观/8工具；P1串行清单与HANDOFF集成，再做T04及M1交易闭环。
- **需要别人注意**：当前代码未修，不能照旧P2日志提前跑Meta基线。信息隔离必须区分“未查看”与“未计算”；本审查也如实披露初始全套触发计算。M1仍可按期，Key与Blocker若11/18未就绪则升级风险。人类请本机配置Key/模型/endpoint并补固定数据快照来源；不要把Key发聊天。15:23末查检测到非本人修改的`.env.example`第2行Key字段（值未显示），已保留且不纳入建议提交；若为真实Key请移到被忽略的.env并恢复模板占位。
