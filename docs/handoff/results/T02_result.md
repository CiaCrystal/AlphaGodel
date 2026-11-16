# T02 · 校准单价与延迟，验证真实 LLM 内层和回放完成报告

- **任务编号**: T02 (`docs/handoff/tasks/T02_real_inner_and_calibration.md`)
- **负责人**: P3（内层 Agent、LLM 接入与预算工程）
- **完成日期**: 2026-11-16
- **真实 LLM API 累计总花费**: **0.365744 元**（全部计入 `dev` 预算键，严格受 `task_key=t02` 独立硬子上限 `1.00` 元约束，剩余子上限 `0.634256` 元，`dev` 剩余 `7.634256 / 8.00` 元）
- **Registry 登记**: `R001`–`R007`（完整记录于 `runs/REGISTRY.md`，逐笔流水留存于 `runs/LEDGER.jsonl` 共 93 笔）
- **预登记冻结标识**:
  - `genomes/v0` 目录树 SHA-256: `2cb56292ddb39f5fb466c368bfb5f9ad0d33fe9ae7e6e3b0948d8504890e82b2`
  - 预登记准入政策（`genomes/v0/policies/admission.py`）: `MIN_ABS_RANK_IC_VALID = 0.02`, `MIN_ABS_RANK_ICIR_VALID = 0.10`（日频 `mean/std`），`MAX_CORR_LIB = 0.70`, `MAX_DEPTH = 6`, `sign_consistent = True`；受保护内核硬上界（`alphagodel/core/admission.py`）保持不变（`max_corr_lib <= 0.90`, `require_causality = True`, `max_library_size = 60`）。

---

## 1. 官方模型、单价、缓存与知识截止核查（核查日期：2026-11-16）

### 1.1 官方资料依据
- 定价与峰谷规则: `https://api-docs.deepseek.com/zh-cn/quick_start/pricing`（访问日期：2026-11-16）
- 上下文硬盘前缀缓存: `https://api-docs.deepseek.com/guides/kv_cache`（访问日期：2026-11-16）
- 思考模式（Thinking Mode）控制: `https://api-docs.deepseek.com/guides/thinking_mode`（访问日期：2026-11-16）

### 1.2 核实结论（区分官方事实与未知项）
- **实际调用 Endpoint 与模型 ID**:
  - Endpoint: `https://api.deepseek.com`（OpenAI 兼容 `/v1/chat/completions`）
  - 模型 ID: **`deepseek-flash`**（官方当前底层服务模型为 **`DeepSeek-V4.1-Flash-1017`**，支持 1M 上下文）
- **官方计费标准（人民币 元 / 1M tokens）**:
  - **高峰时段（Peak：北京时间周一至周五 09:00–12:00、14:00–18:00，不含中国法定节假日）**:
    - 输入缓存命中（Cache Hit）: **0.04 元 / 1M tokens**
    - 输入缓存未命中（Cache Miss）: **2.00 元 / 1M tokens**
    - 输出（Output）: **8.00 元 / 1M tokens**
  - **空闲时段（Off-Peak：其余全部时段，含工作日夜间/午休、周末及法定节假日全天，半价）**:
    - 输入缓存命中（Cache Hit）: **0.02 元 / 1M tokens**
    - 输入缓存未命中（Cache Miss）: **1.00 元 / 1M tokens**
    - 输出（Output）: **4.00 元 / 1M tokens**
  - **账本保守计价策略**: `configs/base.yaml` 统一按**高峰标准全价（0.04 / 2.00 / 8.00）**记账与熔断，作为预算硬上界安全垫；控制台实际扣费在闲时约为账本记录的 50%（本机无后台财务账单 API，实账差额标为“待人类控制台核对”）。
- **KV 前缀缓存规则**:
  - 服务端自动启用前缀匹配（最小单元 64 tokens），无需额外写入费，响应 `usage.prompt_cache_hit_tokens` 返回精确命中 token 数。
- **Thinking 模式关键实证发现**:
  - `deepseek-flash`（V4.1-Flash）**默认开启高强度思考模式**，`reasoning_content` 计入 `completion_tokens`。
  - 在 `R003` 首次真实校准中，`max_tokens=1200` 下有 **7/10 次调用因思考耗尽 1200 输出上限导致 JSON `content` 截断甚至为空**。
  - 解决方案：在 `configs/base.yaml` 增加 `llm.thinking: disabled`，由 `DeepSeekBackend` 传入 `extra_body={"thinking": {"type": "disabled"}}`。实测 `R003b` 6/6 次全部完整返回合法 JSON，单次平均延迟由 **8.56s 降至 2.09s**，单次成本降低约 **78%**。
- **知识截止日与切分建议（严格诚信披露）**:
  - **官方静态知识截止日：未知（官方模型文档未公布确切静态预训练截止日）**。
  - 模型发布节点：`DeepSeek-V4.1-Flash` 发布于 **2026 年 9–10 月**（`1017` 版本为 2026-10）。
  - **切分建议**: 由于模型发布于 2026-09/10，晚于 `Final-Test`（`2024-01..2026-09`）与 `Test-B`（`2025-01..2026-09`），**报告中严禁宣称 `Test-B` 处于模型预训练知识截止日之后**；`Final-Test` / `Test-B` 的防过拟合效力应严格建立在“内核文件权限锁箱隔离 + 零测试表现回传 + 禁用联网搜索工具”之上，不读 Final 表现调整切分日期。

---

## 2. 真实单价与延迟校准结果（`R003` & `R003b`）

### 2.1 可复现校准命令
```bash
# 默认思考模式对照（R003，暴露 max_tokens=1200 思考截断）
.venv/bin/python scripts/calibrate_llm_price.py \
  --n 10 --budget-key dev --task-budget-rmb 1.00 --task-key t02 \
  --cache-path runs/t02_real_calib/calib_cache.jsonl

# 生产配置（thinking: disabled，R003b）
.venv/bin/python scripts/calibrate_llm_price.py \
  --no-probe --n 6 --budget-key dev --task-budget-rmb 1.00 --task-key t02 \
  --cache-path runs/t02_real_calib_nothink/calib_cache.jsonl
```

### 2.2 实测 Token、缓存命中、成本与延迟分布

| 指标 | `R003`（默认思考，1 探针 + 10 校准） | `R003b`（`thinking: disabled`，6 校准） | `R007`（真实三轮内层 + PM，21 次多角色调用） |
|---|---:|---:|---:|
| 调用次数 | 11 | 6 | 21 |
| Prompt Tokens 总计 | 6,121 | 3,480 | 27,314 |
| Cached Hit Tokens | 3,456（稳态 **63.6%**） | 1,920（稳态 **66.2%**） | 8,960（跨角色 **32.8%**） |
| Completion Tokens | 11,442（7/10 顶满 1200） | 1,338（均值 223/次，0 截断） | 4,418（均值 210/次，0 截断） |
| 账本高峰口径总花费 | 0.097004 元 | **0.013901 元** | **0.072410 元** |
| 单次平均成本（高峰口径） | 0.008819 元/次 | **0.002317 元/次** | **0.003448 元/次** |
| **平均延迟（Mean）** | 8.56 s | **2.09 s** | **1.94 s** |
| **中位延迟（p50）** | 8.87 s | **1.88 s** | **1.72 s** |
| **尾部延迟（p95）** | 9.35 s | **2.77 s** | **3.46 s** |

---

## 3. 契约加固、迭代排障案例与真实三轮结果（`R004`–`R007`）

### 3.1 零费用契约加固与单测（M1）
- **数据尺度契约**（`alphagodel/agents/engineer.py::dsl_spec_text` 与 `genomes/v0/prompts/{researcher,critic,engineer}.md`）：明确 `$open/$high/$low/$close/$vwap` 为首有效日 `= 1.0` 的同尺度后复权倍数、`$volume` 为反向复权缩放、`amount / (vwap * volume) == 0.10` 恒等式及原始手/千元单位未独立确证的证据边界；明令禁止名义低价股（`$close < 5`）与伪流通换手率（`$amount / $close`、`$volume / $close`），同步加入 `Critic` 的 `data_scale` 标签审查。
- **准入政策固定样例断言**（`tests/test_t02_real_inner_contract.py`）：验证 `(0.0216, 0.118)` 通过、`(0.0216, 0.09)` 被日频 ICIR 拒、`(0.015, 0.118)` 被 RankIC 拒、`max_corr=0.75` 被政策冗余拒、`causality_ok=False` 与 `max_corr=0.95` 被受保护内核硬边界拦截。
- **调用前最坏成本硬熔断**（`alphagodel/core/budget.py` & `llm.py`）：每次发包前按未命中全价 + `max_tokens`（`chat_json` 含 `#fix` 重试预留）同时检查实验上限与 `t02 <= 1.00` 元子上限。

### 3.2 真实运行暴露并修复的两类典型问题（保留全部失败记录）
1. **`R004`（`runs/t02_real_inner`，0.072185 元）—— 红方缺少内核上下文导致 100% 误拦 + 末轮无效 `revise`**：
   - 现象：3 轮全部 `critic_verdicts = ["REVISE", "REVISE"]`，红方反复要求因子公式自行实现 T+1 入场、涨跌停板分类与截面去极值，且 `inner_loop.py` 在最后一轮辩论仍为 `REVISE` 时多调了一次不会进入评估的 `revise1`。
   - 修复：在 `critic.md` 与 `researcher.md` 补充内核自动处理的 T+1 标签对齐、截面 MAD/Z-Score 与回测涨跌停说明；在 `inner_loop.py` 仅当 `d + 1 < max_debate` 时调用 `revise`。
2. **`R005` / `R006`（`runs/t02_real_inner_v2/v3`，0.053283 / 0.056895 元）—— Python AST 深度计算与算子语义偏差**：
   - 现象：辩论通过率升至 `2/3`，但 `Engineer` 将加减乘除与双层滚动嵌套组合（如 `Sum(Greater(..., Mean+2.5*Std), 20)`）触发 `AST depth 7..9 > max_depth 6`，以及误用滚动 `Min(x, 0)` 代替逐元素 `Less(x, 0)`。
   - 修复：在 `engineer.py`、`engineer.md`、`researcher.md` 中说明“二元算符 `+ - * /` 同样计入 AST 深度、单分支只用一层内置滚动算子（`Skew/Kurt/Max/Std/Corr`）、逐元素截断用 `Less/Greater`”。

### 3.3 最终真实三轮端到端结果（`R007`：`runs/t02_real_inner_v4`）
- **真实执行命令**:
  ```bash
  .venv/bin/python scripts/02_run_inner.py \
    --rounds 3 --run-name t02_real_inner_v4 \
    --budget-key dev --task-budget-rmb 1.00 --task-key t02 \
    --call-portfolio-manager
  ```
- **耗时与花费**: 全程 **48 秒**，共 **21 次真实付费调用**（内层 20 次 + 组合经理 1 次），本轮花费 **`0.072410` 元**，仅读取 `Factor-Train` / `Factor-Valid`（零 `Meta-Valid` / `Final-Test` 计算）。
- **逐轮详情**:
  - **Round 0（`explore`：彩票效应与高位回撤交互）—— 完整走通“猜想 → 辩论 → 合法 DSL → 真实 Qlib 评估 → ReAct 工具诊断 → 修复尝试 → 政策拒绝 → 策展”**：
    - 假设与方向：`lottery-with-capitulation`（`expected_sign = -1`），Critic 核验 7 项清单（含数据尺度无名义价格/换手率违规）给出 `PASS`。
    - 合法 DSL 表达式（AST depth = 5）：`-1 * Max($close / Ref($close, 1), 20) * ($close / (Max($close, 20) + 1e-12))`
    - 真实 CSI300 评估（`FactorReport`）：`rank_ic_train = +0.0318`（2013–2016 年达 `+0.038~+0.063`），`rank_ic_valid = +0.0114`，`rank_icir_valid = +0.0592`，`autocorr_1d = 0.9055`，`causality_ok = True`。
    - ReAct 诊断师真实调用 3 个工具：
      1. `rolling_ic_trend`: `slope_per_year = -0.00429 (t = -3.02)`；
      2. `ic_by_regime`: 熊市 `0.0277` vs 牛市 `0.0279`（排除牛熊状态依赖）；
      3. `ic_horizon_curve`: `1d = +0.0121, 5d = +0.0036, 10d = -0.0065, 20d = -0.0083`（7 日后反转）；
      综合判定 `decay_type = "structural"`，建议改用 1–3 日短窗口去均值形式。
    - 修复与准入：`Engineer` 尝试 3 日去均值修复（触发 `AST depth 7 > 6` 后安全回退原表达式）；准入政策按 `|RankIC_valid| = 0.0114 < 0.02` 如实拒绝（`weak RankIC on Factor-Valid`）；`Curator` 向 `playbook.json` 写入 `b0001–b0003` 三条经验。
  - **Round 1（`refine`：短周期秩差分彩票显著性）**：
    - Critic `PASS`；`Engineer` 误将截面 `Rank` 写成单参数 `Rank(x)` / `window=0` 被 DSL 静态检查拦截（`Rank: expects 2 args` / `window 0 outside [2, 250]`），`Curator` 自动总结规则 `b0004`（本 DSL 中 `Rank(x, N)` 为双参数时序秩，`N in [2, 250]`）并更新 `b0002` `helpful+1`。
  - **Round 2（红蓝真实对抗案例：隔夜跳空与日内回吐交互）**：
    - 蓝方初稿提出 `Rank(G, 5) * Rank(-C, 5)`；`critic0`（`REVISE`）精准指出时序 `Rank()` 非负会抹除跳空方向符号，且叙事提到了成交量却未写入公式；
    - 蓝方 `revise0` 改为带符号的 `G * C * ($volume / Mean($volume, 20))` 并设 `expected_sign = -1`；
    - `critic1`（`REVISE`）抓出**数学符号矛盾**：跳空高开 `G > 0` 且日内回落 `C < 0` 时乘积 `G * C < 0`，若预测次日负收益则信号与未来收益应同号（`expected_sign = +1` 或对乘积取负），因此合理拦截未放行，`Curator` 记录 `b0005–b0006`。
- **组合经理输出（`PortfolioOrder`）**:
  - 文件位置：`runs/t02_real_inner_v4/portfolio_order.json`
  - 因 3 轮 0 入库（未降低门槛凑数），真实 `PortfolioManager` 输出合法空库指令：`{"factors": [], "combiner": "linear_icir", "topk": 50, "n_drop": 5, "max_weight": 0.05, ...}`。尚不能由本 3 轮空库形成实盘多因子组合；M1 组合回测接口联调将按计划由 P1 用预先固定的经典因子库验证，不宣称为自主搜索入库成果。

---

## 4. 确定性无 Key、无网络、零新增费用回放验证

- **可复制回放命令**（从全新目录 `runs/t02_real_replay_v4` 与空初始库/空 Playbook 启动，在禁网沙箱内执行）：
  ```bash
  .venv/bin/python scripts/02_run_inner.py \
    --rounds 3 --run-name t02_real_replay_v4 \
    --replay --cache-source runs/t02_real_inner_v4/llm_cache.jsonl \
    --call-portfolio-manager
  ```
- **缓存源路径**: `runs/t02_real_inner_v4/llm_cache.jsonl`（21 条真实 `deepseek-flash` 响应记录）
- **回放输出位置**: `runs/t02_real_replay_v4/inner_result.json`、`runs/t02_real_replay_v4/portfolio_order.json`
- **验证证据**:
  - 全程在禁网环境中 **4 秒**跑完，`paid calls = 0`，`runs/LEDGER.jsonl` 新增费用 **`0.000000` 元**（无需网络、无需读取 API Key）；
  - `diff -u runs/t02_real_inner_v4/portfolio_order.json runs/t02_real_replay_v4/portfolio_order.json`：**0 差异**；
  - `diff -u runs/t02_real_inner_v4/inner_result.json runs/t02_real_replay_v4/inner_result.json`：除付费统计字段 `cost_rmb`（`0.0705 -> 0.0`）与 `n_llm_calls`（`20 -> 0`）外，3 轮 `rounds` 与 `stats` **100% 逐字一致**。

---

## 5. 12 代（E1）10 小时可行性与 50 元总盘重算（基于真实测量值）

基于 `R007` 实测均值（每轮约 6.7 次调用、单次均值延迟 `1.94s` / `p95 = 3.46s`、3 轮含真实 Qlib 评估与 ReAct 工具总墙钟 `48s` ≈ **`16s / 轮`**、高峰口径成本 **`0.0241` 元 / 轮**）：

1. **E1 主实验（12 代配对运行 = 12 × 2 × 5 = 120 轮 + 12 次 Meta-Agent + 门控）**:
   - **预计耗时**: 正常工况 `120 × 16s + 12 × 15s ≈ 35 分钟`（**约 0.6 小时**）；即使遇到晚高峰网络抖动（按 `p95 = 3.46s` 放大 2 倍并留工具冗余）也仅需 **1.2–1.8 小时**，**远低于 10 小时夜间窗口上限（安全裕度 > 5 倍）**。
   - **预计成本**: 高峰口径约 `120 × 0.0241 + 0.15 ≈ 3.05 元`（夜间闲时实扣约 **1.53 元**），远低于 `main_rsi = 11.00 元` 限额。
2. **全套实验总盘（E1 120 轮 + B2 60 轮 + 消融 E3a–d 约 160 轮 ≈ 340 轮）**:
   - **预计总成本**: 高峰口径约 **8.6 元**，夜间闲时实扣约 **4.3 元**（极端 0% 缓存命中上限约 **16 元**），占 **50.00 元总预算不到 20%**，无需削减代数或轮数。

---

## 6. 测试结果、文件范围与待集成事项

- **测试套件**: `.venv/bin/python -m pytest -q` → **123 passed**（全部零费用离线通过，含 JSON 容错、最坏成本前置熔断、跨进程 `t02` 子限额、`thinking: disabled` 请求体、固定准入样例与组合经理空库校验）。
- **预算决算**:
  - `t02` 任务累计实花：**0.365744 元**（`R003: 0.097004` + `R003b: 0.013901` + `R004: 0.072185` + `R005: 0.053283` + `R006: 0.056895` + `R007: 0.072410`，`LEDGER.jsonl` 合计 93 笔 = `0.365744` 元）；
  - `t02` 子上限剩余：**0.634256 元**（上限 `1.00` 元）；`dev` 预算剩余：**7.634256 元**（上限 `8.00` 元）。
- **观察到的非阻断改进点（供 P1/P3 评估）**:
  - 在 `R007` 中，Round 0 评估但未入库的因子写入了 `InnerLoop.diagnoses[card.fid]`，使 `v0` 的 `search_policy.py` 在空库时也会看到 `decaying` 非空而发出 `mode="refine"`（`target_fids` 不在 `library` 中，Researcher 依靠 Playbook 继续提出了改进方向）；后续可在外层演化或冻结前视需要决定 `diagnoses` 是否仅记录已入库因子。
  - P4 的宏观工具 CSV 尚未接入（`R007` 中诊断师自主选择了无需宏观缓存的 `rolling_ic_trend`、`ic_by_regime`、`ic_horizon_curve` 三个工具并真实返回数值，未触发 missing-cache 错误；宏观工具真实验收待 `T03` 完成后合流）。
- **P1 串行集成待办**:
  1. 将本次 `deepseek-flash`（`DeepSeek-V4.1-Flash-1017`）官方价格、`thinking: disabled` 决策、静态知识截止未知说明及 `0.365744` 元 `dev` 支出同步至 `docs/handoff/HANDOFF.md`；
  2. 运行 `.venv/bin/python scripts/build_manifest.py` 更新 `alphagodel/core/MANIFEST.sha256.json`（覆盖 `core/llm.py` 与 `core/budget.py` 的变更）并复跑全量测试。
