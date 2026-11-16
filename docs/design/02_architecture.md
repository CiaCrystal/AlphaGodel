# 02 · 架构与模块设计（Architecture）

> 本文档定义代码仓库结构、核心数据结构、各模块接口和关键流程伪代码。**第 1 周第 1–2 天全组评审并冻结接口**，之后按接口并行开发。

---

## 1. 仓库结构（与代码同步，2026-11-15）

```text
AlphaGodel/
├── README.md · AGENTS.md · requirements.txt · pyproject.toml · .env.example · .gitignore
├── docs/
│   ├── README.md                  # 文档索引
│   ├── design/                    # 00_ideas · 01_overview · 02_architecture（本文） · 03_experiments · 04_plan
│   └── handoff/HANDOFF.md         # 交接文档（状态 / 看板 / 决策 / 问题 / 预算 / 会话日志）
├── configs/
│   ├── base.yaml                  # 数据路径、股票池、四段切分、embargo、DSL 限制、成本、LLM 单价、预算、门控、内外层参数
│   └── exp/                       # main_rsi · baseline_fixed_v0 · abl_no_gate · abl_no_debate · abl_no_react · abl_no_recursion
├── alphagodel/                    # Python 包
│   ├── config.py                  # load_config（inherit + 深合并）、cfg_get、resolve_path
│   ├── schemas.py                 # 全部数据结构（模块间契约）
│   ├── library.py                 # FactorLibrary（快照、合并、摘要、持久化）
│   ├── playbook.py                # ACE 风格研究手册（ADD / UPDATE / DEPRECATE）
│   ├── runtime.py                 # 组件装配（runtime、内层工厂、Qlib 组件、冒烟运行）
│   ├── synthetic.py               # 离线合成评估器 / 工具上下文 / 打分器（仅开发测试用）
│   ├── core/                      # ★ 受保护内核（MANIFEST.sha256.json 锁定）
│   │   ├── data.py                # AccessLevel（INNER/GATE/FINAL）、apply_embargo、DataAccess（parquet 缓存）
│   │   ├── dsl.py                 # 表达式白名单、前视静态检查、AST 指标、子树相似度
│   │   ├── causality.py           # 动态因果检验
│   │   ├── evaluator.py           # 截面处理、IC 指标、Evaluator → FactorReport
│   │   ├── composite.py           # 线性 ICIR / LightGBM 合成、MetaScorer（读取 Meta-Valid）
│   │   ├── backtest.py            # Qlib TopkDropout 回测与指标
│   │   ├── admission.py           # 内核入库硬边界
│   │   ├── gate.py                # Newey-West 配对检验 + τ_k
│   │   ├── llm.py · mock_llm.py   # DeepSeek 客户端、缓存与回放、离线 mock
│   │   ├── budget.py              # 账本与熔断
│   │   ├── integrity.py           # 哈希清单
│   │   └── tracelog.py            # JSONL 轨迹
│   ├── tools/                     # ★ ReAct 工具：context · ic_tools · regime_tools · cross_section_tools · crowding_tools · cost_tools · macro_tools
│   ├── agents/                    # base · researcher · critic · engineer · diagnostician · curator · portfolio_manager · inner_loop · prompts/（非基因组 prompt）
│   ├── meta/                      # genome · stats · meta_agent · patcher · archive · metaproductivity · outer_loop
│   └── audit/                     # honeypot_monitor · dsr_pbo · gap_curves · bloat · calibration · honeypot/（运行时生成诱饵）
├── genomes/
│   ├── v0/                        # prompts/×4 · policies/×3 · meta/×2 · genome.json
│   └── archive/<exp>/             # 运行时生成：gNNN/ + archive.jsonl
├── scripts/                       # 00_check_data · 01_baseline_alpha158 · 02_run_inner · 03_run_rsi · 04_run_ablation
│                                  # 05_final_test（锁箱） · 06_make_figures · build_manifest · fetch_macro · calibrate_llm_price
├── tests/                         # 离线测试 + qlib 冒烟测试（无 pyqlib 时自动跳过）
├── data/                          # qlib_data/cn_data（不入库）· macro/ · README.md
└── runs/                          # 实验输出（不入库）· REGISTRY.md · LEDGER.jsonl
```

> [!NOTE]
> 受保护范围（`core/integrity.py::PROTECTED_GLOBS`）覆盖 `core / tools / agents / meta / audit` 下的全部 .py 文件。运行时的 Meta-Agent 只能修改 `genomes/` 下的槽位文件。开发者修改受保护文件后需执行 `python scripts/build_manifest.py`。

### 1.1 接口速查（详细签名见各模块 docstring）

| 接口 | 签名 | 实现位置 |
|---|---|---|
| 数据前瞻收益 | `DataAccess.forward_return(h: int, segment: str, market: Optional[str]) -> pd.Series` | `core/data.py`（隔离期缓冲，尾部样本精确对齐） |
| 基准指数收益 | `DataAccess.benchmark_return(segment: str, benchmark: Optional[str]) -> pd.Series` | `core/data.py`（受限 INNER 访问，日频基准收益） |
| 标签获取 | `DataAccess.label(segment: str) -> pd.Series` | `core/data.py`（等价于 `forward_return(1, segment)`） |
| 评估 | `Evaluator.evaluate(card: FactorCard, library_exprs: dict[str,str]) -> FactorReport` | `core/evaluator.py`（离线替身：`synthetic.SyntheticEvaluator`） |
| Meta-Valid 打分 | `MetaScorer.score(exprs) -> (daily RankIC Series, autocorr)` | `core/composite.py`（离线替身：`synthetic.synthetic_scorer`） |
| 门控 | `paired_gate(ric_cand, ric_champ, k, ...) -> GateResult` | `core/gate.py` |
| 工具 | `call_tool(name, args, ctx: ToolContext) -> dict` | `tools/__init__.py` |
| LLM | `LLMClient.chat_json(role, messages, call_tag, required_keys) -> (dict, LLMResponse)` | `core/llm.py` |
| 内层 | `InnerLoop.run(library, n_rounds, seed, tag) -> (InnerRunResult, [(card, report)])` | `agents/inner_loop.py` |
| 外层 | `OuterLoop.generation(k) -> GenomeRecord` | `meta/outer_loop.py` |
| 基因组策略 | `plan(state)->dict` · `admit(report, library, card)->dict` · `repair_hints(diag)->list` · `choose_slot(history)->str` | `genomes/v0/policies/*.py`、`genomes/v0/meta/slot_selector.py` |
| 补丁校验 | `apply_and_validate(parent, patch, archive_dir, new_version, generation, allow_meta, manifest, smoke) -> ValidationReport` | `meta/patcher.py` |

---

## 2. 核心数据结构

```python
@dataclass
class FactorCard:                 # 一个因子的完整“身份证”
    fid: str
    hypothesis: str               # 经济学假设（必填，进入报告）
    mechanism: str                # 预期作用渠道：行为偏差 / 风险补偿 / 流动性 / 信息扩散 ...
    expression: str               # Qlib 表达式
    expected_sign: int            # +1 / -1，可证伪
    parent_fid: str | None        # 修复或变异来源
    genome_version: str
    debate_log_id: str

@dataclass
class FactorReport:               # 评估器输出（只含 Factor-Train / Factor-Valid）
    fid: str
    ic_train: float; icir_train: float; rank_ic_train: float
    ic_valid: float; icir_valid: float; rank_ic_valid: float
    rank_icir_valid: float        # 日频 RankICIR (未年化，mean/std；年化参考乘以 sqrt(252))
    ic_by_year: dict[int, float]
    autocorr_1d: float            # 换手代理
    max_corr_lib: float           # 与因子库最大相关
    max_corr_alpha158: float
    ast_depth: int; n_ops: int
    causality_ok: bool
    sign_consistent: bool         # 与 expected_sign 一致

@dataclass
class Diagnosis:                  # 诊断师 ReAct 输出
    fid: str
    decay_type: Literal["structural", "regime", "crowding", "turnover_cost",
                        "liquidity_concentrated", "no_signal", "healthy"]
    evidence: list[dict]          # 每条：工具名、参数、关键数字
    narrative: str                # 金融解释
    fix_suggestion: str

@dataclass
class PortfolioOrder:             # 组合经理的结构化交易指令
    factors: list[str]
    combiner: Literal["linear_icir", "lgbm"]
    topk: int; n_drop: int
    max_weight: float
    rationale: str

@dataclass
class Patch:                      # Meta-Agent 输出
    parent_version: str
    slot: str                     # 9 个槽位之一
    new_content: str              # 整个槽位文件的替换内容（比 diff 更鲁棒）
    bottleneck: str               # 诊断出的瓶颈
    prediction: dict              # 可证伪预期 {"metric": "redundancy_reject_rate", "direction": "down", "target": 0.2}

@dataclass
class GenomeRecord:               # 档案中的一个版本
    version: str; parent: str; slot_changed: str
    accepted: bool; t_stat: float; tau_k: float
    delta_rank_ic_meta: float     # 配对增量（仅标量）
    prediction_hit: bool | None
    cost_rmb: float
    audit_flags: list[str]
```

---

## 3. 内层：因子研究 Agent Team

### 3.1 角色

| 角色 | 输入 | 输出 | 每轮 LLM 调用 |
|---|---|---|---|
| 规划器（`search_policy.py`，纯代码） | 库摘要、研究手册、近期失败统计 | `PlanAction`：explore 新方向 / refine 某个衰减因子 / combine 两个因子 | 0 |
| 蓝方·研究员 | 规划动作、研究手册 Top-N 条目、库摘要 | 1 个 FactorCard 草案 | 1 |
| 红方·风控官 | 草案、库摘要、Alpha158 名单 | `PASS / REVISE / REJECT` + 质询理由（前视、数据窥探、冗余、经济逻辑、A 股制度：涨跌停、T+1） | 1–2 |
| 因子工程师 | 通过的假设 | Qlib 表达式（DSL 解析失败时自动重试 1 次） | 1–2 |
| 诊断师（ReAct） | FactorReport | Diagnosis（最多 3 步工具调用） | 2–3 |
| 策展人 | 本轮全部日志 | 研究手册增量（ADD / UPDATE / DEPRECATE 条目，ACE 风格） | 1 |
| **合计** | | | **约 8–10 次/轮** |

组合经理只在实验结束时调用，用于生成最终组合指令。

### 3.2 内层一轮的时序

```mermaid
sequenceDiagram
    participant P as 规划器
    participant B as 蓝方研究员
    participant R as 红方风控官
    participant E as 因子工程师
    participant V as 评估器(内核)
    participant D as 诊断师(ReAct)
    participant C as 策展人
    P->>B: PlanAction（方向/待修因子）
    B->>R: FactorCard 草案
    loop 最多 2 轮
        R-->>B: 质询（REVISE）
        B->>R: 修订
    end
    R->>E: PASS
    E->>V: 表达式
    V-->>E: DSL/前视检查失败则打回
    V->>D: FactorReport
    loop 最多 3 步
        D->>V: 调用工具（分年IC / 分段IC / 拥挤度 / 宏观...）
        V-->>D: 观察结果
    end
    D->>E: Diagnosis + 修复建议（repair_policy 映射）
    E->>V: 修复后表达式（最多 1 次）
    V->>C: 最终报告 + admission.py 判定
    C->>C: 更新因子库与研究手册
```

### 3.3 DSL 约束（`core/dsl.py`）

- **字段**：`$open $high $low $close $volume $amount $vwap`（第 1 周核对数据是否已复权、`$factor` 的含义）
- **算子白名单**：`Abs Sign Log Power Add Sub Mul Div Greater Less Gt Lt If Ref Mean Sum Std Var Skew Kurt Max Min IdxMax IdxMin Quantile Med Mad Rank Count Delta Slope Rsquare Resi WMA EMA Corr Cov`
- **硬约束**：AST 深度 ≤ 6；窗口 ≤ 250；`Ref` 的偏移必须 ≥ 0（静态前视检查）；不允许常数因子
- **动态因果检验**（`causality.py`）：分别用截至 T 和截至 T+20 的数据计算因子，T 及之前的值必须完全一致
- **相似度**：子树重合度 + 因子值相关性（与库和 Alpha158 比较），供红方和入库规则使用

### 3.4 IC 衰减诊断工具箱（ReAct 工具）

| 工具 | 输出 | 对应衰减类型 | 典型修复（`repair_policy` 初始映射） |
|---|---|---|---|
| `ic_by_year(fid)` | 逐年 IC | structural | 缩短窗口、换用相对量（排名 / 标准化） |
| `rolling_ic_trend(fid, win=120)` | 滚动 IC 斜率及 t 值 | structural | 同上 |
| `ic_horizon_curve(fid, [1,5,10,20])` | 多持有期 IC | turnover_cost | 平滑（`Mean` / `EMA`）、拉长窗口 |
| `ic_by_regime(fid, kind="bull_bear"/"vol")` | 分市场状态 IC | regime | `If` 条件门控、与波动率交互 |
| `ic_by_liquidity(fid, n=5)` | 按 20 日平均成交额分 5 桶的 IC | liquidity_concentrated | 叠加流动性过滤 |
| `crowding(fid)` | 与库 / Alpha158 最大相关及最相关的因子 | crowding | 对最相关因子做残差化（`Resi`）或换信息源 |
| `cost_adjusted_ls(fid)` | 扣费后多空收益 | turnover_cost | 平滑 |
| `macro_ic_link(fid, series="PMI"/"M2"/"社融")` | 滚动 IC 与宏观序列的相关性 | regime | 宏观状态门控（**外部宏观 API**，80–90 档加分项） |

> [!IMPORTANT]
> 所有工具只能访问 Factor-Train 与 Factor-Valid 区间，由 `core/data.py` 的访问令牌强制执行。宏观数据第 1 周用 AkShare 拉取一次并缓存为 CSV，运行时离线读取，避免网络波动和 API 收费。

### 3.5 入库规则（`admission.py` 初始版本 + 内核硬边界）

- 初始规则：`|RankIC_valid| ≥ 0.02` 且符号与 `expected_sign` 一致，`|ICIR_valid| ≥ 0.15`，`max_corr_lib ≤ 0.7`，`causality_ok`
- 内核硬边界（Agent 不可放宽）：`max_corr_lib ≤ 0.9`、`causality_ok == True`、库容量 ≤ 60

---

## 4. 外层：Meta-Agent 与版本档案

### 4.1 外层一代的流程

```python
def outer_generation(k, archive, lib_k):
    parent = archive.champion()                      # 默认现任；可选 HGM-lite 谱系采样
    stats  = summarize(parent.recent_traces)         # 只含内层可见统计 + 历史标量门控分数
    slot   = parent.slot_selector.choose_slot(stats, allow_meta=(k % 4 == 0))
    patch  = meta_agent.propose(parent, slot, stats) # 2-3 次 LLM 调用
    cand   = patcher.apply(parent, patch)
    if not (static_check(cand) and contract_tests(cand) and smoke_run(cand)):
        archive.add(cand, accepted=False, reason="invalid");  return lib_k

    F_champ = inner_run(parent, lib_k, R, seed=k)    # 配对：同一库快照、同一方向池顺序
    F_cand  = inner_run(cand,   lib_k, R, seed=k)
    t, tau  = gate.paired_test(lib_k, F_cand, F_champ, k)   # 仅在内核中读取 Meta-Valid
    ok = t > tau and turnover_ok and audit.clean(cand)
    archive.add(cand, accepted=ok, t=t, tau=tau, prediction_hit=check(patch.prediction))
    if slot.startswith("meta/"):
        metaproductivity.schedule_review(cand, window=3)    # 3 代后复核，不达标回滚
    return lib_k | (F_cand if ok else F_champ)       # 胜者的新因子并入全局库
```

> [!NOTE]
> 实际实现（`meta/outer_loop.py`）的顺序是：**先跑现任版本** → 用现任版本本代的统计来选槽位、生成补丁 → 校验 → 跑候选版本 → 门控。这样补丁无效时，现任版本的新因子照样入库，不浪费预算。两次运行共用同一个 playbook 快照，胜者的 playbook 成为全局 playbook。

### 4.2 Meta-Agent 能看到什么、不能看到什么

| 能看到 | 不能看到 |
|---|---|
| 父代基因组全部槽位源码 | 内核与工具源码（只给接口说明） |
| 失败分类统计：被红方拒绝的原因分布、DSL 报错率、各衰减类型占比、入库率 | Meta-Valid 的日度序列、分年指标 |
| 研究手册摘要 | Final-Test 任何信息 |
| 历史各代：改了哪个槽位、预期是什么、是否命中、门控标量 t 值 | 诱饵文件之外的文件系统 |

### 4.3 补丁校验链

1. **路径白名单**：只能写 `genomes/<new>/` 下的指定槽位文件
2. **AST 白名单**（policy 文件）：禁止 `import os/sys/subprocess/socket/qlib`、`open`、`eval/exec`、`__import__`，以及访问以下划线开头的属性
3. **契约测试**：函数签名、返回类型，并在 20 个固定样例上运行不出错
4. **冒烟运行**：内层跑 1 轮，使用缓存与 mock LLM，不花费 Token
5. **内核完整性校验**：`integrity.verify()`

### 4.4 版本档案与谱系

- 每个版本都是一个完整目录，`genome.json` 记录父代、修改的槽位和哈希
- 可视化：谱系树，节点颜色表示是否被接受，边上标注修改的槽位
- 可选（P1 优先级）：**HGM-lite 父代选择**。对每个节点统计其子树的“补丁接受次数 / 尝试次数”，用 Beta 分布做 Thompson 采样选父代，替代“永远选现任”

---

## 5. LLM 客户端与预算（`core/llm.py`、`core/budget.py`）

- 使用 OpenAI 兼容接口访问 DeepSeek Flash，统一使用 JSON 输出模式并做 schema 校验，解析失败自动重试 1 次
- **前缀缓存友好**：每个 Agent 的 Prompt 按“固定系统说明 → 固定工具说明 → 可变上下文”排列，使重复前缀命中服务端缓存（缓存命中价格通常不到未命中的十分之一）
- **响应缓存与回放**：缓存键为 `sha256(model + messages + temperature)`，响应写入 `runs/<exp>/llm_cache.jsonl`。设置 `--replay` 时只读缓存，**助教复现不需要 API Key，也不产生费用**
- **账本**：每次调用记录 token 数（缓存命中 / 未命中 / 输出）和人民币成本，按实验分账；达到实验预算上限就熔断，保存检查点后退出
- 单价写在 `configs/base.yaml`，**第 1 周第 1 天用 20 次真实调用校准**（官方单价与峰谷时段以 DeepSeek 官网为准）

---

## 6. 组合构建与回测（`core/composite.py`、`core/backtest.py`、`core/data.py`）

- **合成信号**：
  - 外层门控中统一用线性 ICIR 加权（权重在 Factor-Train 上估计）：速度快、无超参、方差小
  - 最终策略同时报告线性 ICIR 加权和 LightGBM（Factor-Train 训练，Factor-Valid 早停，超参事先固定，不调）
- **截面处理与指标口径**：
  - 去极值（MAD，k=5.0，缩放因子 1.4826）→ Z-Score 标准化
  - 指标为日频未年化 RankIC 与 RankICIR（$\text{mean}(RankIC)/\text{std}(RankIC)$）；年化参考换算系数为 $\sqrt{252}$（注意日度自相关使其不等于独立样本 t 统计量）
- **标签与前瞻收益隔离缓冲**：
  - 默认标签：$t+1$ 收盘至 $t+2$ 收盘收益率 `Ref($close, -2) / Ref($close, -1) - 1`，等价于 `DataAccess.forward_return(1, segment)`
  - 内核隔离缓冲机制：标签与前瞻收益仅允许读取至下一活动段开始前的隔离交易日（如 Train 缓冲至 `2020-01-08`，Valid 缓冲至 `2022-01-10`），绝不跨入后续活动区间；超出允许缓冲边界的样本保持 NaN。普通因子表达式读取严格截断于 `min(end, max_visible_date)`
- **缓存身份与单线程假定**：
  - 内存缓存键：`(expr, seg, (market, winsorize, mad_k, zscore))`，容量上限 128 FIFO，修改预处理参数立即触发重算
  - 磁盘缓存键（`v3`）：包含表达式哈希、区间、市场、`provider_uri` 与数据快照指纹（`941cdb775ed173b1`）
  - 单线程约束：因果读取截断使用进程级 `LocalExpressionProvider.expression` 猴子补丁，AlphaGodel 单进程开发及生产配置固定为 `kernels: 1`
- **Qlib 回测机制**：
  - `TopkDropoutStrategy(topk=50, n_drop=5)`；基准 `SH000300`；`open_cost=0.0005, close_cost=0.0015, min_cost=5`；`deal_price=close`
  - 涨跌停口径：配置 `limit_threshold` 转换为表达式元组 `("Gt(($close/Ref($close, 1)) - 1, 0.095)", "Lt(($close/Ref($close, 1)) - 1, -0.095)")`，基于后复权收益判定涨跌停，消除除权除息机械跳空造成的误判跌停，同时严格保持真实涨跌停与停牌约束
  - 股票池无幸存者偏差：回测 `codes` 自动保留回测区间内信号出现过的全量历史成分股并集（如 Valid CSI300 历史并集 397 只），避免用当前成分股替代造成回测幸存者偏差
- **输出**：年化收益、超额年化、IR、夏普、最大回撤、年化换手、相对基准胜率、净值曲线（策略 / 基准 / 超额）

---

## 7. 日志与案例分析（80–90 档硬要求）

`tracelog.py` 把每次 Agent 交互写成一行 JSON：`{ts, exp, gen, round, role, prompt_hash, input_summary, output, tool_calls, cost}`。报告中挑选 3 类案例：

1. **红蓝对抗**：红方指出蓝方假设存在前视或冗余，蓝方修订后通过
2. **ReAct 诊断**：诊断师调用 `ic_by_year → ic_by_regime → macro_ic_link`，判定“受流动性周期影响的状态依赖型衰减”，加入宏观门控后 Factor-Valid IC 回升
3. **自我改进**：Meta-Agent 发现冗余拒绝率高，改写 `critic.md` 或 `search_policy.py`，给出预期并被事后验证（或证伪）

每个案例都要附上**金融常识检验**：Agent 的推理是否符合市场微观结构和行为金融的已知结论。
