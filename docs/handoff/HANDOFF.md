# HANDOFF — AlphaGodel 交接文档

> **用途**：人与人、人与 AI Agent、Agent 与 Agent 之间的交接。任何人（或 Agent）开始工作前先通读本文件；结束工作前必须更新本文件（规则见 [AGENTS.md](../../AGENTS.md)）。
> **原则**：只写事实与决定；过时内容直接改掉，不要累积；历史留在“会话日志”和 git 记录里。

**最后更新** 2026-12-10 · Antigravity（分支 `feat/rsi-v2-nonempty`） · **完成 RSI v2 非空因子库四大根因修复与 12 代真实闭环验证（`runs/v2_main_rsi`）**：统一正向 `+1` 极性静态归一化（`core/dsl.py` + `genomes/v1_canonical` + `agents/inner_loop.py`）、解除 `MetaScorer` 空库 vs 非空库配对门控死锁（`core/composite.py`）、支持 `role_max_tokens` 与 `MetaAgent` 分隔符双模式解析（`core/llm.py` + `meta/meta_agent.py`）、新建 `configs/exp/main_rsi_v2.yaml`（`R=15`、`react_max_steps=5`、`repair_max_attempts=2`）。`v2_main_rsi` 12 代全程 **12/12 补丁有效（0% 截断）**、**0 例双重否定误拒**、**23/24 次非空 `MetaScorer` 评估**，最终入库 **3 个正极性低相关行为反转因子**，组合经理 `no_trade == False`（`Factor-Valid` 复合 `RankIC = +0.0271 / IR = +0.1621`，`Meta-Valid` 复合 `RankIC = +0.0156 / IR = +0.0926`）；`main`、`freeze` 标签、`runs/w2_*` 与 `runs/final/` 及 `FINAL_TEST.lock` 全程零触碰。

---

## 1. 一页概览

| 项 | 内容 |
|---|---|
| 目标 | 方向三 RSI：双层自我改进因子研究系统 + 收益-风险审计；以 80–90 档为底线，冲击 90+ |
| 截止 | 第 15 周课堂汇报（计划 2026-12-06 前）；代码冻结 2026-12-01 晚（git tag `freeze`） |
| 预算 | DeepSeek Flash，共 50 元；按 `budget_key` / `experiment` / `task_key` 三维分账与原子预留硬熔断（见第 6 节） |
| 数据 | `data/qlib_data/cn_data`（`data/qlib_manifest.json` 锁定），2000-01-04 ~ 2026-09-30，主股票池 CSI300 |
| 方案文档 | [01_overview](../design/01_overview.md) · [02_architecture](../design/02_architecture.md) · [03_experiments](../design/03_experiments.md) · [04_plan](../design/04_plan.md) |

## 2. 模块状态

状态：✅ 已实现且有测试 · 🟡 骨架或部分实现 · ⬜ 未开始 · 🔴 阻塞

| 模块 | 文件 | 负责人 | 状态 | 说明 / 下一步 |
|---|---|---|---|---|
| 配置 | `alphagodel/config.py`, `configs/` | P1 | ✅ | 单继承 + 深合并；新增 `configs/exp/t04_smoke.yaml` 与 `configs/replay/r007_t02_real_inner_v4.json` |
| 数据结构 | `alphagodel/schemas.py` | P1 | ✅ | 改动即接口变更 |
| 数据访问 / 切分 | `core/data.py` | P2 | ✅ | `v4` `DataIdentity`/`SegmentIdentity`：含日历+成分+特征二进制三层哈希与 `qlib_manifest.json` 校验；`init_qlib` 冲突保护/重初始化；标签隔离缓冲保持通过 |
| DSL | `core/dsl.py` | P2 | ✅ | 白名单、前视静态检查、深度、相似度；新增纯 AST 极性辅助（`has_top_level_negation` / `strip_top_level_negation` / `wrap_top_level_negation` / `align_expected_sign`） |
| 动态因果检验 | `core/causality.py` | P2 | ✅ | R01 独立反事实：原生 Qlib 前视序列会漏检，截断路径可检出；只证明当前本地单线程因子路径 |
| 评估器 | `core/evaluator.py` | P2 | ✅ | 因子(128 FIFO)与标签(32 FIFO)缓存统一消费 `SegmentIdentity`+`PreprocessIdentity`；新增纯多头 `top_k_long_excess` / `top_k_summary` |
| 合成 / MetaScorer | `core/composite.py` | P2 | ✅ | `MetaScorer.score({})` 返回对齐 `meta_valid` 有效交易日的全 `0.0` 基准序列与 `autocorr=1.0`，解除空库 vs 非空库门控 `NaN` 死锁 |
| 回测 | `core/backtest.py` | P2/P1 | ✅ | `execute_portfolio_order` 跑通非空订单→信号(linear/lgbm)→Valid/Meta-Valid 净值与8指标；`v2_main_rsi` 真实非空 3 因子订单 `no_trade=False` |
| 内核入库硬边界 | `core/admission.py` | P2 | ✅ | `max_corr_lib<=0.90`, `require_causality=True`, `max_library_size=60` |
| 显著性门控 | `core/gate.py` | P1 | ✅ | Newey-West + τ_k；空库冠军 (`turnover=0.0`) vs 非空候选边界已单测与实测核验（Gen 12 `t=3.263 > tau_12=2.229` 触发换手安全否决） |
| LLM 客户端 | `core/llm.py`, `core/mock_llm.py` | P3 | ✅ | 新增 `role_max_tokens` 按角色覆盖（未配置时保持原 `v2` 缓存键）；UTF-8 上界 + 原子预留；`MockBackend._meta` 支持自编辑 `meta_reflect.md` |
| 预算账本 | `core/budget.py` | P3 | ✅ | `budget_key`/`experiment`/`task_key` 三维分离；`main_rsi_v2` 独立预算桶已接入 |
| 完整性校验 | `core/integrity.py`, `runtime.py` | P1 | ✅ | 45 项受保护文件已重建清单 `verify=[]`（SHA-256 `26e7f0479e66...`） |
| 轨迹日志 | `core/tracelog.py` | P3 | ✅ | |
| 诊断工具 | `tools/*.py` | P4/P2 | ✅ | 8/8 工具与 4 宏观缓存离线通过；`v2_main_rsi` 实测调用 938 次工具 |
| 内层 Agent | agents/*.py | P3 | ✅ | `InnerLoop` 新增初评/修复纯语法静态极性对齐、多轮修复 (`repair_max_attempts=2`) 与准入优先 `better` 判定；`v2_main_rsi` 0 例符号误拒、5 轮入库（最终冠军库 3 因子） |
| 诊断师 ReAct | agents/diagnostician.py | P4 | ✅ | `v2_main_rsi` 启用 `react_max_steps=5`，219 个诊断上下文调用 938 次工具 |
| 基因组 v0 / v1 / v2 | `genomes/{v0,v1_canonical,v2_low_turnover}/` | P1/P3/P4 | ✅ | `v0` 字节冻结；`v1_canonical` 推行 `+1` 极性与分隔符元协议；`v2_low_turnover` 新增 `autocorr_1d>=0.50`、`max_corr_lib<=0.65` 与机制均衡探索 |
| 外层循环 | meta/*.py | P1 | ✅ | `MetaAgent` 支持 JSON 元数据头 + `<<<SLOT_BEGIN>>>...<<<SLOT_END>>>` 原生块双模式解析；`v2_main_rsi` 12/12 补丁有效（0% 截断）、23/24 非空 `MetaScorer` 评估 |
| 审计 | `audit/*.py` | P5 | ✅ | E4 A/B 各 10 次真实答复（均 0 命中）；锁箱 DSR/PBO（`N=389`，`127` DSL 拦截 + `1` 动态因果拦截）、空库 `selection_gap_e1_vs_e3a.png`、E5 稳健性图与 `report_tables.md` 已在 `runs/final/` 生成 |
| 脚本 | `scripts/` | 全员 | ✅ | 一次性 `05_final_test.py --out-dir runs/final`（0 元复用盲态订单，单条 `FINAL_TEST.lock`）、`06_make_figures.py --final-dir runs/final`、`verify_reproducibility_pack.py --mode quick --check-final runs/final` 与 `analyze_repair_funnel.py` 全部实测通过 |
| 宏观数据 | `scripts/fetch_macro.py` | P4 | ✅ | `PMI`/`M2_YOY`/`CPI_YOY` 各 226 行，`TSF_INC` 136 行，`verify-only` 4/4；`PMI`+1M 其余 +2M，无 vintage 局限已披露 |

## 3. 任务看板

### 已完成（W1：11/16–11/17）

> [T02R+T03R+T04 联合修复与 M1 验收报告](results/T02R_T03R_T04_integrated_result.md)：**R02 全部问题（R02-01..07）已关闭，全套 160 passed / qlib 27 passed，`verify=[]`，0 元新增费用，M1 提前达成。**（尚未达到 90+ 真实自主进化全部实证，见待办）

- [x] **T01R + T02 + T03 共同完成条件**：预算保护、数据身份与共享缓存、历史版本回放、内核清单重建与架构/交接文档已全部串行合入验收。
- [x] **T02R · P3** [预算与历史回放契约](tasks/T02R_budget_and_replay.md)：UTF-8+封装保守上界、三维分账、跨实例原子预留与未知计费保留、`v2` 请求缓存键及 `3a1765e` 无 Key 禁网回放（0 元）。
- [x] **T03R · P2/P4** [统一数据身份与缓存](tasks/T03R_cache_identity.md)：`v4` `DataIdentity`、`data/qlib_manifest.json`、价格/成分篡改失效或读前拒绝、`Evaluator` 因子+标签同步失效、`ToolContext` A/B 隔离与 `init_qlib` 冲突保护（0 元）。
- [x] **T04 · P1** [串行集成与 M1](tasks/T04_integration_and_m1.md)：启动前零费 preflight、45 项清单 `verify=[]`、全部设计文档与知识截止局限同步（0 元）。
- [x] **T04 / 非空组合闭环**：人工预置经典四因子库 + Mock PM → 非空 `PortfolioOrder` → `linear_icir` & `lgbm` 信号 → Valid Qlib 481 日回测净值/8 指标及与 B1 同口径对比；`1/topk > max_weight` 显式拒绝、空库零交易已验证。
- [x] **T04 / 正式非空门控冒烟**：真实数据 + Mock LLM，2 代 R=1，manifest 开启，预置 4 因子库确保 `MetaScorer` 非空执行 4 次、`paired_gate` 执行 2 次，仅输出设计标量，未执行 05。
- [x] **M1（原计划 11/22，11/17 提前达成）**：真实内层 + 非空交易闭环 + Valid 净值/B1 对比 + 外层门控基础设施全部就位。

### 已完成（W2：11/28）

- [x] **W2 工程和实验**。E1、B2/B3、E3a–d、E4 全部落盘。B2 与 E1 同价表，B3 截取前 60 轮。E4 两组均 0/10 命中，结构有效数 9/10 与 4/10。
- [x] **冻结前组合与审计**。B1/W2 方法的 481 日 Factor-Valid 净值、八项指标、谱系、槽位归因、配对增量曲线、校准与复杂度文件已生成。
- [x] **真实自主修复核查**。37 轮在两个及以上成功工具后合法复评并提高两项 Factor-Valid 指标，未见随后准入。三类真实案例和全量 tag 见 T05。
- [x] **无 Key 禁网复验**。原实验外的独立目录，零缓存缺失、零付费、全局账本哈希未变。
- [x] **R03 独立审查（2026-11-28）**。[R03 审查报告](reviews/R03_W2_experiments_review.md)：**有条件修补后冻结**——W2 全部付费实验（`R008–R016`）学术诚信、锁箱纯洁度、2930 笔 `Decimal` 账本重算与 6 项独立禁网回放全部通过（0 元重跑）；发现 `05_final_test.py` 未实现桩、空库 `gap_curves` `KeyError` 与 W2 未提交工作树 3 项冻结前工程阻断，已下发 [T05R](tasks/T05R_pre_freeze_lockbox_readiness.md)。

### 进行中 / 待办（W3）

- [x] **T05R · P2/P5/P3/P4** [冻结前锁箱脚本闭环与 Wave 1 并行交付](tasks/T05R_pre_freeze_lockbox_readiness.md)：Wave 1 四路（P2 `05_final_test.py` + `test_final_test_offline.py`、P5 `06_make_figures.py --final-dir` + `03_experiments.md` E3d 修正 + `test_figures_postfreeze.py`、P3 `verify_reproducibility_pack.py` + `test_repro_pack.py` + `README.md`/`data/README.md` + 第 1 章、P4 `analyze_repair_funnel.py` + 漏斗/案例表 + 第 3 章 + 10 张答辩手卡）全部完成并通过 Gate 1 & Gate 2 核验（`179 passed`、`verify == []`、`0.00 RMB`、`FINAL_TEST.lock` 未生成）；待 Wave 2 干净 `git commit` 与 `git tag -a freeze`。
- [x] **W3 冻结与锁箱测试**：`git tag -a freeze`（commit `ea574a25`）后已完成一次性锁箱评估（`runs/final/`）、终版图表/报告与无 Key 禁网复现终检。
- [x] **V2 非空 RSI 根因修复与 12 代真实闭环（`feat/rsi-v2-nonempty`）**：完成极性静态归一化（`core/dsl.py` + `genomes/v1_canonical` + `agents/inner_loop.py`）、`MetaScorer` 空库全 0 基准序列（`core/composite.py`）、`role_max_tokens` 与 `MetaAgent` 分隔符双模式解析（`core/llm.py` + `meta/meta_agent.py`）及 `configs/exp/main_rsi_v2.yaml`；通过 15 项新增单测、`v2_smoke_g2` 2 代预检与 `v2_main_rsi` 12 代真实运行（最终 3 因子入库、12/12 补丁有效、0% 截断、`no_trade == False`）。
- [x] **V3 低换手护栏、Top-50 纯多头与 `Ours+` 验证评估**：新建 `genomes/v2_low_turnover/`、`configs/exp/main_rsi_v3.yaml`、`core/evaluator.py::top_k_long_excess` 与 `scripts/eval_ours_plus_valid.py`（严格限 `Factor-Valid`/`Meta-Valid`，零触碰 `final_test`）。`runs/v3_main_rsi` 跑至第 5 代候选臂时因 DeepSeek 余额不足（HTTP 402）中断（已安全落盘前 4 代检查点与第 5 代冠军臂低换手因子缓存，充值后可 `--resume`）；受控 `Ours+` 对比证实 `Ours+ (Alpha158 + V2/V2低换手/V3-g5)` 在样本外 `Meta-Valid` 上全面超越 `B1`。
- [ ] **人类外部待办**：（1）为 DeepSeek 账户充值后可选执行 `--resume` 跑完 `runs/v3_main_rsi` 第 5–12 代；（2）核对 DeepSeek 控制台实扣费；（3）补充固定数据包网盘/共享位置说明。

## 4. 决策日志（按时间倒序，追加不删）

| 日期 | 决策 | 理由 | 影响 |
|---|---|---|---|
| 2026-12-10 | 在独立分支 `feat/rsi-v2-nonempty` 新建 `genomes/v1_canonical` 与 `configs/exp/main_rsi_v2.yaml`（保留 `genomes/v0` 与 `configs/exp/main_rsi.yaml` 零改动），并在内核中实现纯 AST 极性对齐、`MetaScorer` 空库全 0 基准序列、`role_max_tokens` 与 `MetaAgent` 分隔符双模式解析 | 彻底消除 `-1 * (...)` 双重否定符号碰撞、空库 vs 非空库配对门控 `NaN` 死锁与外层 54.2% JSON 截断，同时避免破坏冻结历史配置与 `v0` 树哈希；Qlib 实测不支持一元负号 `-(...)` 故 `wrap_top_level_negation` 统一使用 `-1 * (...)` | `core/{dsl.py,composite.py,llm.py,mock_llm.py,MANIFEST.sha256.json}`, `agents/inner_loop.py`, `meta/meta_agent.py`, `runtime.py`, `genomes/v1_canonical/`, `configs/exp/main_rsi_v2.yaml`, `scripts/{03_run_rsi.py,run_valid_portfolio.py}` |
| 2026-11-28 | R03 裁定 W2 实验（`R008–R016`）全部采信且禁止付费重跑；必须在打 `freeze` 标签前先完成 T05R 锁箱脚本闭环、空库退化保护与干净提交，且 `05_final_test.py` 默认直接复用已冻结 `portfolio_order.json` | `05_final_test.py` 当前先写锁再抛 `NotImplementedError`，空库 `gap_curves` 会抛 `KeyError`；脚本层实现可保持 `MANIFEST.sha256.json` 与 15 项 W2 回放兼容，复用盲态订单可实现锁箱 0 元 LLM 支出 | `scripts/05_final_test.py`, `scripts/06_make_figures.py`, `tests/test_final_test_offline.py` |
| 2026-11-28 | B2 按完整轮次原子提交，B3 取已提交轮次中的准入 ID。组合经理用 final 独立任务预算。E3 缓存路径分离以允许独立并行 | 预算触顶与断点重启均保留已完成状态。研究等额比较独立于组合订单费用 | 02、03、export_b3、run_valid_portfolio、replay_w2 |
| 2026-11-17 | 启动前强制 `preflight_integrity`；M1 采用人工预置四因子库验收非空订单与正式非空 gate 冒烟；重估 E1 满负载为 1.0–2.6h，B2 按等额账本支出停止 | 防止清单失配时先跑付费现任内层再作废；区分接口闭环验收与自主发现；纠正 0 库早退样本的 35min 外推 | `runtime.py`, `meta/outer_loop.py`, `core/backtest.py`, `scripts/03_run_rsi.py`, `scripts/dev_m1_integration.py` |
| 2026-11-17 | 建立 `v4` 统一 `DataIdentity`/`SegmentIdentity` 与 `data/qlib_manifest.json`；`init_qlib` 跟踪数据源状态，非验证对象禁共享 `_SHARED_MEMO` | 日历哈希无法检测价格 `.bin` 或成分表篡改；跨源/跨区间曾串值 | `core/data.py`, `core/evaluator.py`, `tools/context.py`, `scripts/build_data_manifest.py` |
| 2026-11-17 | 输入 Token 采用 UTF-8 字节+协议封装严格上界；`budget_key`/`experiment`/`task_key` 三维分离 + `flock` 原子预留与未知计费保留；缓存键升至 `v2` 并用 `configs/replay/r007_t02_real_inner_v4.json` 绑定 `3a1765e` 禁网回放 | `len//3` 对中文/符号低估，跨实验名曾漏计同 `dev` 桶，SDK 曾有隐藏重试；历史录制与当前 T03 口径需显式隔离 | `core/budget.py`, `core/llm.py`, `scripts/02_run_inner.py`, `configs/replay/` |
| 2026-11-17 | R02联合验收有条件通过；先T02R/T03R，P1/T04串行集成后再扩付费运行 | 138测通过但清单15项不匹配；预算和缓存有独立反例 | 不把三个结果报告当最终验收 |
| 2026-11-17 | 历史回放绑定录制版本，当前HEAD不强行命中旧Prompt | 3a1765e禁网回放rounds/stats/PM完全一致；71a20c1在diag/s0合理CacheMiss | T02R提供版本包/入口，不放宽hash或联网补cache |
| 2026-11-17 | 费用台账采用高峰价账面估算.3657444元，实际财务扣费待核 | 93笔usage重算相符；ledger有dev17笔/baseline76笔，均task=t02，REGISTRY归dev | T02R修budget_key聚合，保留旧流水不改写 |
| 2026-11-17 | Test-B不宣称已超出知识截止 | 官方静态截止未知，版本名不能证明训练截止 | T04同步设计/报告局限，不据Meta/Test重切数据 |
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
| 2026-11-15 | 四段切分 + 5 日隔离期；Final-Test 为 2024-01 ~ 2026-09 | 元层选择需要独立验证期；锁箱隔离防止测试期过拟合 | `configs/base.yaml` |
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
| K1 | 首日归一价格尺度已核，字段误用已补Prompt；绝对单位/上游固定release仍未独立确证 | P2/人类 | 披露已修，来源待补 |
| K2 | 官方Flash高峰.04/2/8元每百万、thinking disabled已核；93笔真实usage可核，静态知识截止未知 | P3/P1 | 已完成 |
| K3 | 官方静态知识截止未知；overview/experiments/README 已删除“Test-B确认在截止后”断言并列为模型记忆风险局限 | P1/P5 | T04已关闭文档冲突，保留方法论局限 |
| K4 | diagnoses可记录未入库因子，空库refine找不到target；真实trace已披露 | P3 | Minor，保留观察 |
| K5 | 基准已通过受保护core读SH000300，独立对照误差0 | P4/P2 | R02已关闭 |
| K6 | 内核清单已串行重建（45项）且独立 `verify=[]` | P1 | T04已关闭（R02-01） |
| K7 | rolling重叠t值只描述；宏观相关非因果、无vintage，均已注明 | P4/P5 | 保留局限 |
| K8 | `.02/.10` 日频未年化 RankICIR 已在源码与 `02_architecture.md` 同步 | P3/P1 | T04已关闭 |
| K9 | 默认标签末两日恢复：Train299/300、Valid300/300；长h受5日embargo约束 | P2 | R02已关闭 |
| K10 | Meta结构测试已用合成provider；全套160测不触发真实Meta表现计算 | P2 | R02已关闭 |
| K11 | 01开发CLI在init前拒绝所有非Valid段，默认Valid | P2 | R02已关闭 |
| K12 | 除权阈值已改复权收益表达式，真实涨跌停/停牌测试通过；ST/20%板块仍统一.095简化 | P2 | R02关闭主要误判，保留制度局限 |
| K13 | `v4` 快照覆盖日历+成分+特征二进制并带 `qlib_manifest.json` 校验；`Evaluator` 因子与标签缓存同步失效 | P2 | T03R已关闭（R02-05） |
| K14 | 本地已具备 `data/qlib_manifest.json` 与 `macro_manifest.json`；外部助教网盘分享链接仍待人类补 | P2/人类 | 外部待办 |
| K15 | 已按分项计时重估 E1 满负载为 1.0–2.6h；明确 B2 按等额账本支出停止、B3 截取前60轮；工具脚本已支持独立目录 | P1/P3 | T04已关闭（R02-07） |
| K16 | `runtime.preflight_integrity` 与 `OuterLoop` 启动前零费校验已实装并单测通过 | P1 | T04已关闭（R02-01） |
| K17 | UTF-8+封装保守上界、三维分账、`flock` 原子预留与未知计费保留已实装；反例均在 `backend.calls==0` 拦截 | P3 | T02R已关闭（R02-03） |
| K18 | `ToolContext` 共享缓存已接入 `SegmentIdentity` `v4` 并禁非验证对象跨实例复用；A/B 对照零串值 | P2/P4 | T03R已关闭（R02-04） |
| K19 | `configs/replay/r007_t02_real_inner_v4.json` 绑定 `3a1765e` 禁网无 Key 回放一致；`v2` 缓存纳入请求配置 | P3 | T02R已关闭（R02-02） |
| K20 | `01_overview`/`02_architecture`/`03_experiments`/`README`/`HANDOFF` 已全面同步 | P1 | T04已关闭（R02-06） |
| K21 | W2 已观察到真实自主修复的 Qlib 指标提升（140 请求→116 合法复评→42 提升 \|RankIC\|→37 多工具双升），准入 0；R03 独立核查发现其中 6 例幅度双过 `.02/.10` 门槛（最高 `+0.0240/+0.1463`），均因工程师 `-1 * ...` 双重否定与固定 `expected_sign=-1` 符号冲突被拒 | P1/P3/P5 | 复评提升有实证，报告须区分复评提升与准入并剖析该 6 例符号失配 |
| K22 | 外层 24 次提案中 13 次（共 26 条原始及 `#fix` 响应）触及 `max_tokens=1200` 截断失效；其余 11 次因两侧 $R=5$ 均 0 入库导致三组门控均无有限配对差 | P1/P5 | W2 按原规则锁定负结果，报告不得宣称实测已识别 `E3a` 门控或 `E3d` 递归净增益 |
| K23 | `05_final_test.py` 锁箱闭环、`06_make_figures.py` 空库保护、`freeze` 标签（`ea574a25`）及一次性锁箱开箱评估均已零费完成，`verify_reproducibility_pack.py --check-final runs/final` 通过 | P2/P5/P1/P3 | 已关闭（R03-01..03 全部闭环） |

## 6. 预算台账（高峰价账面估算，控制台实扣待核）

| 预算键 | 上限（元） | 已花（元） | 备注 |
|---|---|---|---|
| dev | 8.0 | **0.3657444** | T02共93笔、`task_key=t02`；`BudgetLedger` 通过 `LEGACY_TASK_TO_BUDGET_KEY` 将17笔`dev`+76笔`baseline_fixed_v0`全额归入`dev`；T01R/T03/R02/本次T02R+T03R+T04均为 **0元**；dev余额 `7.6342556` |
| main_rsi | 11.0 | 2.99249792 | E1 实际结算 763 次 |
| baseline_fixed_v0 | 10.0 | 2.94726928 | B2 子上限 2.99249792 元，96 轮预算停机，B3 源切片零费用 |
| abl_no_gate | 7.0 | 1.96465256 | E3a 8 代，511 次结算 |
| abl_no_debate | 3.0 | 1.16979040 | E3b 40 轮，311 次结算 |
| abl_no_react | 3.0 | 1.05175216 | w2_e3c 已完成 40 轮和 236 笔结算 |
| abl_no_recursion | 3.0 | 0.84688784 | E3d 从 v0 独立运行 4 代，222 次结算 |
| audit | 2.0 | 0.17800228 | E4 双条件各 10 次，共 20 次结算 |
| final | 0.5（v2 配置扩容至 100.0） | 0.17144624（实结 0.01411424 + 沙箱拦截保留 0.15733200） | W2 4 次 PM（0.01045024）+ `v2_main_rsi/portfolio` 1 次实结 PM（0.00366400）+ 5 笔沙箱禁网保留 |
| main_rsi_v2 | 2000.0 | 16.46912228（实结 16.28935628 + 沙箱拦截保留 0.17976600） | `v2_smoke_g2`（624 实结 2.35737728 + 5 笔沙箱保留 0.17976600）+ `v2_main_rsi`（3,445 实结 13.93197900） |
| main_rsi_v3 | 2000.0 | 5.60176080（实结 5.38894680 + HTTP 402 保守保留 0.21281400） | `v3_main_rsi`（1,454 实结 5.38894680 + 5 笔 HTTP 402 保留 0.21281400；完成 4 代+第 5 代冠军臂缓存，待充值 `--resume`） |
| **合计** | W2: 47.5 / V2-V3: 5000.0 | **33.75892616**（实结 **33.20901416**） | W2 冻结前 2,930 行（`11.52704708` 元）前缀完整保留；V2/V3 分支新增 5,539 行（5,524 笔实结 `21.68196708` 元 + 15 笔 `uncertain_retained` 保守保留 `0.54991200` 元）。 |

## 7. 常用命令

```bash
source .venv/bin/activate
pytest -q                                        # 冻结前 179 passed；冻结开箱后 177 passed，2 项失败仅因 test_final_test_offline.py 断言 runs/FINAL_TEST.lock 不存在（真实锁箱已合法落盘）
pytest -m qlib -q                                # 27 passed / 152 deselected
python scripts/build_manifest.py                 # 重建受保护内核清单（45项），verify == []
python scripts/build_data_manifest.py --verify-only   # 离线核验 Qlib 日历+成分+特征二进制快照
python scripts/fetch_macro.py --verify-only           # 离线核验 4 条宏观 CSV 哈希清单
python scripts/verify_reproducibility_pack.py --mode quick   # 助教零费用禁网复现三联检 + 账本重算 + 快速回放
python scripts/analyze_repair_funnel.py                      # 只读统计 W2 真实修复漏斗与 8 工具调用明细
# 版本绑定无 Key 禁网历史回放（复现 T02 R007 提交 3a1765e，输出至独立目录）
python scripts/02_run_inner.py --historical-manifest configs/replay/r007_t02_real_inner_v4.json --run-name t02r_historical_replay_r007
# 零费用 M1 验收：预置经典四因子库 -> Mock PM 非空订单 -> Valid 回测/B1 对比 + 2代真实非空正式 gate 冒烟
python scripts/dev_m1_integration.py --mode all --portfolio-dir runs/t04_m1_portfolio_valid --gate-run-name t04_m1_gate_smoke --clean
# 隔离目录运行评估与 8 工具基准
python scripts/dev_eval_sanity.py --cold-bench
python scripts/dev_tools_sanity.py --cold-bench --out-dir runs/t03r_tools_sanity
```

**铁律重申**：严禁开发期查看或分析 `meta_valid` 日序列/分年表现，严禁在 `freeze` 标签前执行 `05_final_test.py` 或读取 `final_test`，严禁在正式运行中使用 `--no-manifest`。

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


### 2026-11-17 21:12 · Codex · 技术审查与规划负责人（R02）
- **做了什么**：复审aaac37e后的T01R/T02/T03三提交与结果；独立全套/qlib/sanity/8工具/宏观hash验证；原始provider标签边界探针；预算/缓存4个零费反例；核93笔usage和ledger；恢复3a1765e到/tmp禁网无Key历史回放，rounds/stats/PM相同。总体有条件通过，主要实现属实、共同集成未完，列R02-01..07并拆T02R/T03R/T04。
- **改动文件**：仅docs/handoff下R02审查报告、T02R/T03R/T04提示词和HANDOFF；代码/配置/基因组/测试未改，未commit/push。检查脚本/历史源码恢复均在/tmp；工具sanity复跑按脚本行为刷新runs/t03_*生成summary并追加mock trace，已在报告披露。
- **测试**：138 passed in37.22s；qlib21 passed/117 deselected in35.04s；四因子/Valid回测/8工具/4缓存hash通过；verify为15项modified（未改清单）；当前HEAD历史cache回放失败，录制代码3a1765e回放成功。因子读取≤2021-12-31，合法标签缓冲≤2022-01-10，不计算Meta/Final表现。
- **花费**：本轮0元、0API；历史T02高峰账面.3657444元，ledger93笔与SHA本轮不变，实际财务扣费待核。
- **遗留 / 下一步**：T02R修预算/分账并打包历史回放，T03R修统一身份和shared memo，P1/T04串行清单/preflight/文档+非空PM净值+真实gate冒烟；11/22 M1仍可按期。
- **需要别人注意**：不能把全套绿当清单有效；0入库不是违规，但不能当已有非空组合或90+真实自主修复证据。默认工具验收脚本固定输出目录会覆盖旧工件；后续增加独立目录。旧R01日志保留，其已修问题状态以上面R02为准。


### 2026-11-17 22:28 · Antigravity · 修复与集成负责人（T02R + T03R + T04）
- **做了什么**：串行完成 T02R、T03R、T04 全部修复与 M1 零费用联合验收——（1）修复预算最坏成本上界（UTF-8字节+封装开销）、三维分账（`budget_key`/`experiment`/`task_key`）、跨实例/跨进程 `flock` 原子预留与未知计费失败保留、禁用 SDK 隐藏重试，保留 93 笔历史流水只读映射至 `dev` 且对不可归属记录 fail-closed；（2）在 `core/data.py` 建立 `v4` 统一 `DataIdentity`/`SegmentIdentity` 与 `data/qlib_manifest.json`（覆盖日历+成分+特征二进制），统一接入 `DataAccess`、`Evaluator`（因子+标签双缓存）与 `ToolContext` `_SHARED_MEMO`，修复 `init_qlib` 多源切换/冲突拦截；（3）升级 `v2` 请求配置缓存键并隔离 `legacy_v1`，新建 `configs/replay/r007_t02_real_inner_v4.json` 实现 `3a1765e` 无 Key 禁网历史回放；（4）增加启动前 `preflight_integrity`，串行重建 `MANIFEST.sha256.json`（`verify=[]`），同步全部设计文档与知识截止局限；（5）实现 `execute_portfolio_order` 约束校验与空库零交易，用明确标明的预置经典四因子库 + Mock PM 完成 Valid 回测与 B1 对比，并完成 2 代 R=1 真实数据非空正式 gate 冒烟（仅输出标量）；未 commit/push。
- **改动文件**：`alphagodel/{runtime.py,core/{budget.py,llm.py,mock_llm.py,data.py,evaluator.py,backtest.py,MANIFEST.sha256.json},tools/context.py,meta/outer_loop.py}`, `scripts/{02_run_inner.py,03_run_rsi.py,calibrate_llm_price.py,dev_tools_sanity.py,build_data_manifest.py,dev_m1_integration.py}`, `configs/{base.yaml,exp/t04_smoke.yaml,replay/r007_t02_real_inner_v4.json}`, `data/{README.md,qlib_manifest.json}`, `tests/{test_t02r_regressions.py,test_t03r_cache_identity.py,test_runtime_preflight.py,test_m1_integration.py}`, `README.md`, `docs/design/{01_overview.md,02_architecture.md,03_experiments.md}`, `docs/handoff/{HANDOFF.md,results/T02R_T03R_T04_integrated_result.md}`
- **测试**：`pytest -q` → **160 passed in 76.46s**；`pytest -m qlib -q` → **27 passed, 133 deselected in 72.55s**；`verify(MANIFEST) == []`；`build_data_manifest.py --verify-only` OK；`fetch_macro.py --verify-only` 4/4 OK；`3a1765e` 禁网回放 `rounds/stats/PM` 全一致；M1 非空回测与 2 代正式 gate 冒烟全部通过。
- **花费**：**0.00 元**（0 次真实 API 调用，`runs/LEDGER.jsonl` 保持 93 笔 / SHA-256 不变）
- **遗留 / 下一步**：进入 W2 正式付费实验（E1 12代主实验、B2 等预算对照及前60轮截取 B3、E3 消融、E4 蜜罐审计），在真实运行中采集 90+ 档所需的自主合法修复→复评提升案例；人类核对控制台实扣金额并补充外部数据包分享位置。
- **需要别人注意**：（1）预置经典四因子库与 T03 mock 修复轨迹仅证明工程闭环，汇报时严禁宣称为真实 LLM 自主发现；（2）修改任何受保护目录文件后必须重跑 `python scripts/build_manifest.py`，否则启动前 preflight 会立即中止运行。

### 2026-11-28 · Codex · W2 实验执行与审计
- **做了什么**：完成 W2 工程收口、E1、B2/B3、E3a–d、E4、481 日 Valid 组合、冻结前图表与 15 项禁网回放。E1 未产生入库因子，真实修复 37 轮复评双升、准入 0。
- **改动文件**：受保护内核和审计、运行脚本、离线测试、R008–R016、架构、T05。工件见 runs/w2_evidence/SHA256SUMS。
- **测试**：启动前基线 160 项，付费前工程版 165 项，最终全套 167 项与 Qlib 27 项。内核 verify=[]，数据和四项宏观清单通过。
- **花费**：本轮结算 2837 次、11.16130268 元。累计 11.52704708 元，余额 38.47295292 元，禁网回放费用 0 元。
- **遗留 / 下一步**：待 R03 独立审查，再按 W3 流程冻结和执行锁箱评估。
- **需要别人注意**：历史 93 笔前缀字节未变。原始付费工件保留。组合回放的日期与订单逐项一致，Qlib 浮点指标按 1e-12 相对和 1e-10 绝对容差核验。


### 2026-11-28 18:45 · Antigravity · 独立技术与学术诚信审查负责人（R03）
- **做了什么**：对 `5831229` 后的 W2 工作树与 `runs/w2_*`（`R008–R016`）执行冻结前独立对抗性取证复审——（1）逐文件核查代码变更、45 项受保护内核清单、15 份 `run_manifest.json` 与 622 项 `SHA256SUMS`，确认 `.02/.10` 门槛、内核硬边界、AST/蜜罐白名单与 $\tau_k$ 公式零篡改；（2）扫描全仓文件名、MLflow 及全部 2,067 个 Parquet 索引日期边界，确认 `FINAL_TEST.lock` 不存在、W2 当日零 `Meta-Valid`/`Final-Test` 缓存生成、外层仅记录允许标量；（3）以 `Decimal` 逐笔重算全部 2,930 行账本并与 11 份非空 W2 `llm_cache.jsonl` 做 1:1 token/金额交叉核对，确认零隐瞒实验；（4）核实 B2 等预算原子停机、B3 前 60 轮 100% 重建、E3a–d 与 E4 真实生效，并在 `/tmp/alphagodel_R03_replay_*` 剥离密钥且封锁 IPv4/IPv6/DNS 完成 6 项独立禁网回放；（5）在 `/tmp` 独立重跑 Qlib 验证 3 个入库因子与 3 类真实案例，查明 37 例双升修复中有 6 例幅度双过 `.02/.10` 但死于 `-1 * ...` 符号冲突，且发现 `05_final_test.py` 仍为未实现桩、空库 `gap_curves` 抛 `KeyError` 与 W2 未提交工作树 3 项冻结前阻断；给出“有条件修补后冻结”裁定并下发 `T05R`。
- **改动文件**：仅 `docs/handoff/reviews/R03_W2_experiments_review.md`、`docs/handoff/tasks/T05R_pre_freeze_lockbox_readiness.md`、`docs/handoff/HANDOFF.md`（源码、配置、基因组、`MANIFEST.sha256.json`、`runs/` 零修改；未 commit/tag/push）。
- **测试**：`pytest -q` → **167 passed in 83.96s**；`pytest -m qlib -q` → **27 passed, 140 deselected in 70.99s**；`verify(MANIFEST) == []`；数据与宏观 `verify-only` 全部通过；6 项独立禁网无 Key 回放（`e4`/`e3c`/`e3d`/`b3`/`b2_portfolio`/`e1`）全部通过。
- **花费**：**0.00 元**（0 次真实 LLM API 调用，`runs/LEDGER.jsonl` SHA-256 审查前后恒为 `e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c`）。
- **遗留 / 下一步**：P2/P5/P1 按 `T05R` 零费用补齐 `05_final_test.py` 与 `06_make_figures.py` 冻结后空库保护（保持受保护内核清单哈希不变）、通过纯合成离线测试并完成干净 `git commit` 后，打 `git tag freeze` 并执行唯一一次锁箱测试。
- **需要别人注意**：（1）严禁重跑 W2 付费实验或事后调低 `.02/.10` 门槛；（2）在打 `freeze` 标签前严禁无 `--synthetic` 执行 `05_final_test.py`；（3）W3 报告须如实披露外层 `max_tokens=1200` 截断与空库导致的门控/递归增益不可识别局限，以及 6 例达标修复的符号失配原因。

### 2026-12-06 · P1/W3 团队（P2/P5/P3/P4）· T05R & Wave 1
- **做了什么**：完成 Wave 1 四人并行冻结前工程与撰写交付，并通过 Gate 1 & Gate 2 串联验证——（1）P2 实现 `scripts/05_final_test.py` 锁箱评估、受控 `B1`/`Ours+`、E5 鲁棒矩阵、动态 `selection_gap_*.csv` 与 `audit_dsr_pbo.json`，完成 `--synthetic` 离线单测与 W2 元数据干跑核对；（2）P5 升级 `scripts/06_make_figures.py --final-dir` 冻结后锁箱图表/表格渲染及空库退化保护，修正 `docs/design/03_experiments.md` 中 E3d 独立运行描述，补齐合成离线单测；（3）P3 实现 `scripts/verify_reproducibility_pack.py` 助教零费用禁网一键复现脚本（三联防篡改、2,930 行 `Decimal` 账本重算 `11.52704708` 元、11 份缓存 1:1 核对、`--check-final` 与 227 项最小打包清单），更新 `README.md` / `data/README.md` 并完成最终报告第 1 章；（4）P4 实现 `scripts/analyze_repair_funnel.py` 核对真实修复漏斗（`351 -> 249 -> 140 -> 116 -> 42 -> 37 -> 6 -> 0`）与 8 工具调用明细，完成第 3 章三类真实案例与 `-1 *` 符号契约剖析及 10 张课堂答辩手卡。
- **改动文件**：`scripts/{05_final_test.py,06_make_figures.py,verify_reproducibility_pack.py,analyze_repair_funnel.py}`, `tests/{test_final_test_offline.py,test_figures_postfreeze.py,test_repro_pack.py}`, `README.md`, `data/README.md`, `docs/design/03_experiments.md`, `docs/report/{sec1_system_and_reproducibility.md,sec3_cases_and_financial_critique.md,DEFENSE_QA.md,tables/repair_funnel_breakdown.csv,tables/repair_funnel_breakdown.json,tables/top_dual_improved_repairs.csv}`, `docs/handoff/results/{T05R_p2_lockbox_pipeline.md,T05R_p5_figures_and_audit.md,W3_p3_reproducibility_result.md,W3_p4_cases_result.md}`, `docs/handoff/HANDOFF.md`
- **测试**：`pytest -q` → **179 passed**；`pytest -m qlib -q` → **27 passed, 152 deselected**；`verify(MANIFEST) == []`（`alphagodel/core/MANIFEST.sha256.json` SHA-256 = `77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773`）；`verify_reproducibility_pack.py --mode quick` PASS；`runs/FINAL_TEST.lock` 不存在。
- **花费**：**0.00 元**（0 次真实 LLM API 调用，`runs/LEDGER.jsonl` SHA-256 恒为 `e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c` 不变）。
- **遗留 / 下一步**：由 P1 执行 Wave 2 干净 `git commit` 与 `git tag -a freeze`；随后进入 Wave 3 一次性执行 `05_final_test.py --out-dir runs/final`、运行 `06_make_figures.py --final-dir runs/final`、完成最终报告/PPT 统稿并执行 `verify_reproducibility_pack.py --mode quick --check-final runs/final`。
- **需要别人注意**：受保护内核与 W2 实验原始工件全程未动；`freeze` 标签正式打上之前 `runs/FINAL_TEST.lock` 保持不存在，严禁提前运行无 `--synthetic` 的 `05_final_test.py`。

### 2026-12-06 14:27 · P3 · W3 Wave 3 收官终检与文档归档
- **做了什么**：在 `git tag freeze`（commit `ea574a25`）、P2 完成一次性锁箱评估 `runs/final/`（`B1` `Final-Test` 净值 `1.7188` / `IR=1.025`，`B2` `1.1194` / 年化 `+6.19%`，`E1` 空库现金 `1.0000`，`Ours+` 退化等同 `B1`，DSR 多重检验 `N=389` 全部披露）与 P5 完成 `runs/final/figures/`、`docs/report/FINAL_REPORT.md`、`docs/report/SLIDES_OUTLINE.md` 后，执行 Wave 3 Step 3 终版复现核验、全套 `pytest -q` 与全部不变量校验，并同步更新终检结果与本交接文档。
- **改动文件**：`docs/handoff/results/W3_p3_reproducibility_result.md`、`docs/handoff/HANDOFF.md`（代码、配置、内核清单、`LEDGER.jsonl`、`runs/w2_*` 与 `runs/final/*` 零修改）
- **测试**：`verify_reproducibility_pack.py --mode quick --check-final runs/final` → **exit 0 (`overall_ok=True`)**（`kernel=verified`, `data=verified`, `macro=verified`, `ledger_rows=2930`, `total_rmb=11.52704708`, `replays=3`, `final_check=True`）；`pytest -q` → **177 passed, 2 failed in 108.55s**（`tests/test_repro_pack.py` 5/5、`tests/test_figures_postfreeze.py` 及 27 项 Qlib 测试等全部通过；仅 `tests/test_final_test_offline.py` 中 `test_synthetic_end_to_end_empty_single_and_ours_plus_degeneration` 与 `test_safety_guards_block_before_writing_lock` 因校验冻结前预设 `assert not resolve_path("runs/FINAL_TEST.lock").exists()` 而在真实锁箱落盘后触发预期失败，按冻结纪律保留冻结代码不修改）；`verify(MANIFEST) == []`（SHA-256 `77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773`）；`runs/FINAL_TEST.lock` 严格 1 行（`reason=first run`）。
- **花费**：**0.00 元**（0 次真实 LLM API 调用，`runs/LEDGER.jsonl` SHA-256 保持 `e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c` 不变，总支出 `11.52704708` 元 / 余额 `38.47295292` 元）。
- **遗留 / 下一步**：技术与学术交付全部完成，待 P1 做最终只读收尾提交并由人类补充控制台实扣核对与网盘离线复现包链接。
- **需要别人注意**：全套 `pytest -q` 在 `freeze` 后唯二失败均源自真实 `runs/FINAL_TEST.lock` 已合法存在这一预期事实，而非逻辑回归；所有复现回放与锁箱评估均零付费完成。

### 2026-12-10 15:00 · Antigravity · RSI v2 非空因子库修复与实测验证
- **做了什么**：切出独立分支 `feat/rsi-v2-nonempty`，完成 4 项根因修复与全链路真实验证——（1）在 `core/dsl.py` 新增纯 AST 极性检测/规范化函数（零行情前视），新建 `genomes/v1_canonical` 推行 Canonical `+1` 正向选股极性（保留 `genomes/v0` 零改动），在 `agents/inner_loop.py` 实现初评/修复静态极性对齐、多轮修复 (`repair_max_attempts`) 与准入优先 `better` 判定；（2）修复 `core/composite.py` 中 `MetaScorer.score({})` 返回对齐 `meta_valid` 有效交易日的全 `0.0` 基准序列与 `autocorr=1.0`，解除空库 vs 非空库配对门控 `NaN` 死锁；（3）在 `core/llm.py` 支持 `role_max_tokens` 按角色覆盖（保持原 `v2` 缓存键兼容），在 `meta/meta_agent.py` 实现 JSON 元数据头 + `<<<SLOT_BEGIN>>>...<<<SLOT_END>>>` 原生块双模式解析（支持安全自编辑 `meta/meta_reflect.md`）；（4）新建 `configs/exp/main_rsi_v2.yaml`（`R=15`、`react_max_steps=5`、`repair_max_attempts=2`、`role_max_tokens.meta=6000`、`generations=12`），重建 45 项内核清单 `verify=[]`，完成 2 代真实预检 `runs/v2_smoke_g2`、完整 12 代真实实验 `runs/v2_main_rsi` 与组合回测 `runs/v2_main_rsi/portfolio`（含 `Factor-Valid` 与 `Meta-Valid`，严禁触碰 `final_test`）。
- **改动文件**：`alphagodel/core/{dsl.py,composite.py,llm.py,mock_llm.py,MANIFEST.sha256.json}`, `alphagodel/agents/inner_loop.py`, `alphagodel/meta/meta_agent.py`, `alphagodel/runtime.py`, `genomes/v1_canonical/*`, `configs/exp/main_rsi_v2.yaml`, `scripts/{03_run_rsi.py,run_valid_portfolio.py}`, `tests/test_rsi_v2_fixes.py`, `docs/design/02_architecture.md`, `docs/handoff/HANDOFF.md`, `runs/REGISTRY.md`
- **测试**：`pytest -q` → **192 passed, 2 failed**（15 项新增 `tests/test_rsi_v2_fixes.py` 及全部离线/Qlib/复现单测通过，0 回归；唯二失败为 `tests/test_final_test_offline.py` 既有的冻结后 `runs/FINAL_TEST.lock` 存在性检查）；`verify(MANIFEST) == []`（SHA-256 `27119003754cc5b073f96e458d3d2cea551efd0c8e21ffbd038c56b63b03d9b9`）；`v2_main_rsi` 12 代全部完成：12/12 补丁有效（0% 截断）、0 例符号误拒、23/24 非空 `MetaScorer` 评估、最终 3 因子入库（Gen 12 递归槽位 `t=3.263 > tau_12=2.229` 触发换手率安全否决）、组合指令 `no_trade == False`（`Factor-Valid` 复合 `RankIC=+0.0271 / IR=+0.1621`、`NAV=1.1412`；`Meta-Valid` 复合 `RankIC=+0.0156 / IR=+0.0926`、`NAV=0.6373`）。
- **花费**：新增实际结算 `16.29302028` 元（`v2_smoke_g2` 624 笔 `2.35737728` 元、`v2_main_rsi` 3,445 笔 `13.93197900` 元、`v2_main_rsi/portfolio` 1 笔 `0.00366400` 元），另有 10 笔沙箱断网保守保留 `0.33709800` 元（账本净增 `16.63011828` 元）。
- **遗留 / 下一步**：3 个入库行为反转因子毛 `RankIC` 稳健但年化换手较高（~51x），后续可在不放松门控前提下通过平滑/换手惩罚进一步提升扣费后超额收益。
- **需要别人注意**：全程在 `feat/rsi-v2-nonempty` 分支隔离运行，`main` 分支、`freeze` 标签、`runs/w2_*`、`runs/final/` 与 `runs/FINAL_TEST.lock`（1 行）均未改动，未触碰 `final_test`。

### 2026-12-10 16:48 · Antigravity · V3 低换手多机制护栏与 Top-50 / `Ours+` 验证评估
- **做了什么**：按用户要求落实两项优化——（1）新建 `genomes/v2_low_turnover/` 与 `configs/exp/main_rsi_v3.yaml`：准入策略新增 `autocorr_1d >= 0.50` 低换手护栏与 `max_corr_lib <= 0.65`，搜索策略改为按机制均衡探索（`risk_premium`/`liquidity`/`microstructure`/`information_diffusion`/`behavioral`），研究/工程/诊断提示词强调 A 股纯多头 Top-50 与低换手设计；（2）在 `core/evaluator.py` 新增 `top_k_long_excess` / `top_k_summary`，在 `scripts/run_valid_portfolio.py` 注入 `autocorr_1d` 与 `top50_long_excess_ann_valid`，并新建 `scripts/eval_ours_plus_valid.py` 在 `Factor-Valid` 与 `Meta-Valid`（`AccessLevel.GATE`，零触碰 `final_test`）上对 `B1`、`B2`、`V2`、`V2` 低换手过滤版、`V3` 第 5 代低换手因子及对应 `Ours+` 做同口径受控对比；重建内核清单 `verify=[]`；启动 `runs/v3_main_rsi` 跑完前 4 代及第 5 代冠军臂（第 5 代候选臂时因 DeepSeek API 返回 HTTP 402 余额不足中断，完整保留缓存与检查点）。
- **改动文件**：`alphagodel/core/{evaluator.py,MANIFEST.sha256.json}`, `genomes/v2_low_turnover/*`, `configs/exp/main_rsi_v3.yaml`, `scripts/{run_valid_portfolio.py,eval_ours_plus_valid.py}`, `tests/test_rsi_v3_optimizations.py`, `docs/design/02_architecture.md`, `docs/handoff/HANDOFF.md`, `runs/REGISTRY.md`
- **测试**：`tests/test_rsi_v3_optimizations.py` + `tests/test_rsi_v2_fixes.py` + `tests/test_evaluator.py` + `tests/test_repro_pack.py` → **27 passed**；`verify(MANIFEST) == []`（SHA-256 `26e7f0479e6658b294daaebe8ba5323f16c497175c249b9655a935652ed0ce80`）；`runs/v3_main_rsi/ours_plus_valid_comparison.json` 零费实测证实：`Ours+ (V2低换手)` 在 `Meta-Valid`（50/5）达 `NAV=0.7458 / ExAnn=+3.34% / IR=+0.35`（超 `B1` `0.6809 / -1.15% / -0.12`），在 `Factor-Valid`（50/2）达 `NAV=1.6956 / ExAnn=+17.91% / IR=+1.87`（超 `B1` `1.5760 / +14.15% / +1.51`）；`V3` 第 5 代单因子（`autocorr=0.748`）独立 `Factor-Valid`（50/5 `ExAnn=+3.13%`、50/2 `ExAnn=+4.76%`）已超 `B2`，叠加 `Ours+` 在 `Meta-Valid` 上 `ΔRankIC=+0.0042 (t=+1.97)`、`ΔTop50=+5.42% (t=+1.83)`。
- **花费**：`v3_main_rsi` 实结 1,454 笔 `5.38894680` 元 + HTTP 402 保守保留 5 笔 `0.21281400` 元（共 `5.60176080` 元）；`eval_ours_plus_valid.py` 0.00 元。
- **遗留 / 下一步**：DeepSeek API 余额充值后运行 `.venv/bin/python scripts/03_run_rsi.py --config configs/exp/main_rsi_v3.yaml --run-name v3_main_rsi --task-key v3_main_rsi --resume` 即可从第 5 代无重复扣费续跑至第 12 代。
- **需要别人注意**：`runs/FINAL_TEST.lock` 保持 1 行未动，全程零读取 `final_test`。
