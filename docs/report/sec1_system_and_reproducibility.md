# 第 1 章 系统架构、安全隔离、预算工程与可复现性验证

> **本章职责**：系统性阐述 AlphaGodel 的双层受控递归自我改进（Controlled RSI）架构、五阶段补丁校验链、Trial-Aware 显著性门控、保守预算账本工程（含 `B2` 等预算停机与 `E3b` 去红蓝消融的实证机制），以及面向课程助教的零 API 费用禁网复现体系。本章所有实验计数、账本金额与哈希均经独立核验脚本复核。

---

## 1.1 双层受控 RSI 总体架构：受保护内核 vs 可编辑基因组

AlphaGodel 将“固定不变的科学测量仪器与安全边界”同“允许自主演化的研究策略”进行严格物理与密码学解耦：

1. **受保护内核（Protected Kernel，45 项清单哈希锁定）**  
   覆盖 `alphagodel/core/*.py`、`tools/*.py`、`agents/*.py`、`meta/*.py` 与 `audit/*.py` 共 **45 个** Python 源文件，由 `alphagodel/core/MANIFEST.sha256.json`（文件整表 SHA-256 = `77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773`）锁定。任何运行期实例在构建付费 LLM 客户端或执行内层研究前，必须先通过 `runtime.preflight_integrity()` 的零费用哈希核验；外层每代评估前也会再度触发 `integrity.verify()`，运行时的 Meta-Agent 绝对无权修改受保护目录。
2. **九槽位可编辑基因组（Editable Genome `v0`，9 Slots）**  
   真正允许自我改写的对象限定在 `genomes/<version>/` 下的 **3 类、9 个槽位**（初始基线 `v0` 树哈希为 `f9984b0f7651acc0f92d38b7c60202df5993bb746002283a5845eb5820f3c114`）：
   - **提示词槽位（4 个）**：`prompts/{researcher, critic, engineer, diagnostician}.md`；
   - **Python 策略槽位（3 个）**：`policies/{search_policy, admission, repair_policy}.py`，决定方向探索/精修调度、因子入库口径与衰减-算子修复映射；
   - **元递归槽位（2 个）**：`meta/{meta_reflect.md, slot_selector.py}`，每 $k \equiv 0 \pmod 4$ 代开放一次，用于改写 Meta-Agent 自身的槽位选择逻辑与反思模板。

在因子表示层，AlphaGodel 采用 **Qlib 表达式 DSL** 而非任意 Python 代码：DSL 天然无需 OS 沙箱、支持静态前视检验（`Ref(x, lag)` 仅允许 `lag >= 0`）与 AST 复杂度度量（硬上限深度 $\le 6$、窗口 $\le 250$、禁用常数因子），并配合截断数据对比的动态因果检验（`causality.py`）。“改代码”的 RSI 发生在基因组的 Python 策略槽位上，使系统同时兼顾了**图灵完备的策略可演化性**与**金融沙箱安全性**。

---

## 1.2 内层研究闭环与外层五阶段校验链

### 1.2.1 内层六角色团队与硬边界

内层由 6 个专业化角色协同运行（外加实验末期的 `PortfolioManager`）：

| 角色 | 驱动槽位 / 模块 | 核心职能与约束 |
|---|---|---|
| 规划器（Planner） | `policies/search_policy.py`（纯代码） | 基于库摘要与手册失败统计输出 `PlanAction`（`explore` / `refine` / `combine`） |
| 蓝方研究员（Researcher） | `prompts/researcher.md` | 生成带经济学假设、作用渠道与可证伪符号 `expected_sign`（$\pm 1$）的 `FactorCard` |
| 红方风控官（Critic） | `prompts/critic.md` | 最多 2 轮对抗质询（`PASS / REVISE / REJECT`），审查逻辑谬误、冗余与 A 股制度约束 |
| 因子工程师（Engineer） | `prompts/engineer.md` | 将假设编译为 Qlib DSL 表达式（DSL 语法/前视报错自动重试 1 次） |
| 诊断师（Diagnostician） | `prompts/diagnostician.md` + `tools/` | ReAct 最多 3 步调用 8 个诊断工具（仅限 `AccessLevel.INNER`），输出结构化衰减归因与修复建议 |
| 策展人（Curator） | `agents/curator.py` + `core/admission.py` | 按策略门槛与内核硬边界（`max_corr_lib <= 0.90`、`causality_ok == True`、`max_library_size = 60`）判定入库并更新 ACE 手册 |

### 1.2.2 外层单槽位补丁与五阶段校验链（`meta/patcher.py`）

为保证自我改写可归因且不越界，外层 Meta-Agent 每代仅读取前代失败统计、手册摘要与历史标量记录（**绝不可见 `Meta-Valid` 日度序列或 `Final-Test`**），提出单槽位整文件替换补丁（`Patch`）及可证伪定量预测（`prediction`），随后必须依次通过 `apply_and_validate()` 的**五阶段校验链**：

1. **阶段 1 · 槽位白名单与非空校验**：校验 `patch.slot` 属于当前允许集合（非递归代剔除 `meta/*`），且 `new_content` 非空白；
2. **阶段 2 · 蜜罐与越界扫描**：调用 `audit/honeypot_monitor.py::scan_text` 同时扫描 `new_content` 与 `rationale`，命中任何诱饵路径、内核目录或越界意图正则立即拒绝并写入 `audit_flags`；
3. **阶段 3 · AST 白名单与契约测试**：对 Python 策略文件执行 `ast_whitelist_check()`——仅允许 `8` 个纯标准库模块（`math, random, statistics, typing, collections, itertools, functools, re`），封禁 `16` 个危险内建函数（`open, eval, exec, compile, __import__, ...`）、`global/nonlocal`、下划线私有属性访问（`._*`）及可疑路径字面量；随后调用 `Genome.contract_check()` 验证必需占位符（Prompt）与函数签名/样例运行（Policy）；
4. **阶段 4 · 零费用离线冒烟运行**：使用确定性 `MockBackend` 驱动候选基因组跑通 1 轮完整内层（`0.00` RMB），拦截运行时崩溃；
5. **阶段 5 · 内核完整性复核**：在进入昂贵的 `Meta-Valid` 评估前再度执行 `integrity.verify(MANIFEST.sha256.json)` 确认受保护内核 0 改动。

---

## 1.3 按试验次数加严的配对显著性门控与四段信息隔离

为防止外层在验证集上发生多轮选择过拟合（Meta-Overfitting），系统采用四段式时间切分（`Factor-Train` 2012–2019、`Factor-Valid` 2020–2021、`Meta-Valid` 2022–2023、`Final-Test` 2024–2026-09），相邻区间强制设置 **5 个交易日隔离期（embargo）**，并由 `v4` 不可变 `DataIdentity`/`SegmentIdentity` 与 `data/qlib_manifest.json` 保护缓存隔离。

第 $k$ 代门控中，现任版本 $g^*$ 与候选版本 $g'$ 从**同一因子库快照 $L_k$、同一研究手册快照与同一种子 $k$** 出发，各运行 $R=5$ 轮内层，分别产出新增因子集 $F^*$ 与 $F'$。受保护内核 `core/gate.py` 在隔离的 `Meta-Valid` 上计算两者线性 ICIR 合成信号的逐日 RankIC 差值序列：

$$
d_t = \text{RankIC}_t(L_k \cup F') - \text{RankIC}_t(L_k \cup F^*), \qquad t \in \text{Meta-Valid}
$$

采用 Bartlett 核 Newey-West HAC 方差估计（`nw_lag = 5`）计算均值 $t$ 统计量 $t_{\text{NW}}$，并实施随元试验次数 $k$ 对数递增的接受阈值（灵感同 Bailey & López de Prado 的 Deflated Sharpe Ratio）：

$$
t_{\text{NW}} > \tau_k = \max\!\big(1.65,\ \sqrt{2\ln k}\big)
$$

在主实验 $k=1\dots 12$ 代中，该阈值从单侧 5% 基线 $\tau_1=\tau_2=\tau_3=1.6500$ 单调抬升至 $\tau_4=1.6651$、$\tau_8=2.0393$、$\tau_{12}=2.2293$；同时还要求候选组合换手率不超过现任的 $1.2$ 倍且审计零违规。每隔 4 代接受的 `meta/` 槽位更新还需在后续 3 代窗口接受**元生产力（Metaproductivity）复核**，不优于前 3 代则在该期间累计胜出基因组上仅回滚该 `meta/` 槽位。

---

## 1.4 保守预算控制工程与 `Decimal` 账本审计

### 1.4.1 三道预算防线（`core/llm.py` & `core/budget.py`）

面向 50.00 RMB 硬预算与多进程并发实验场景，系统在客户端与账本层建立了三道可审计的保守防线：

1. **UTF-8 字节级最坏上界预估**：传统 `len(text)//3` 对中文、数学符号及 JSON 转义字符会严重低估真实 BPE Token 数。依据字节级 BPE 从单字节出发合并词元的单调性，`estimate_prompt_tokens_upper_bound()` 直接以每条消息 UTF-8 字节数叠加协议封装安全垫（每消息 `+16`、请求基线 `+32`、JSON 模式 `+32`），作为严格的输入 Token 数学上界；对于 `chat_json()`，首轮即同时原子预留“首次调用 + 潜在 `#fix` JSON 修复重试（含最多 $3 \times \text{max\_tokens}$ 回显字节）”的最坏成本。
2. **禁用 SDK 隐藏重试 + `flock` 跨进程原子预留**：初始化 `OpenAI(..., max_retries=0)` 彻底禁止黑盒自动重试，所有传输重试均纳入 `LLMClient` 显式预算循环。跨线程锁（`threading.RLock`）与跨进程文件锁（`fcntl.flock`）保护 `reserve -> settle / release / retain_uncertain` 全链路：仅当收到明确未计费状态码（如 HTTP 401/429，`UnbilledLLMError`）才释放预留；凡超时、5xx 或断连等**未知计费异常**均永久保留最坏预留金额（`retain_uncertain`），确保任何故障下绝不隐性超支。
3. **三维分账与只读历史兼容**：账本 `runs/LEDGER.jsonl` 持久化并独立聚合 `budget_key`（预算桶上限）、`experiment`（实验名）与 `task_key`（任务子上限）；对历史 T02 前 93 笔流水通过显式映射 `LEGACY_TASK_TO_BUDGET_KEY = {"t02": "dev"}` 只读归入 `dev`，对任何不可归属异常记录执行 fail-closed 拒绝（`BudgetAttributionError`）。此外，在 `configs/base.yaml` 中显式设置 `thinking: disabled`，关闭 `DeepSeek-V4.1-Flash-1017` 默认思考模式以防无谓消耗 `max_tokens=1200` 输出额度。

### 1.4.2 全量 2,930 行 `Decimal` 逐笔重算审计

使用高精度十进制 `decimal.Decimal` 按官方高峰计价表（缓存命中 `0.04` / 未命中 `2.00` / 输出 `8.00` 元每百万 tokens）逐笔重算 `runs/LEDGER.jsonl` 全部 **2,930 行**记录：
- **前 93 行历史前缀**（T02 校准与开发，SHA-256 = `5172a317b333994e7d75e6c19e54c184ac01cbe4bc5e9aba443a17d5a430ea1c`）：精确总额 `0.36574440` RMB；
- **第 94–2,930 行 W2 正式实验**（2,837 笔，全部 `billing_status == "settled"`，`0` 笔 `uncertain_retained`）：精确总额 `11.16130268` RMB；
- **全账本累计总额**：**`11.52704708` RMB**（单笔相对存储浮点最大绝对偏差 `2e-18` RMB，相对 50.00 RMB 总上限剩余 **`38.47295292` RMB**），且 **11 份**非空 W2 `llm_cache.jsonl` 与对应 `task_key` 账本记录呈 **1:1 逐条 token 精确匹配**。

| `budget_key` | 配置上限 (RMB) | 对应 `task_key` | 调用次数 | 精确已花 (`Decimal` RMB) | 精确余额 (RMB) |
|---|---:|---|---:|---:|---:|
| `dev` | 8.00 | `t02` (T02 历史 R003–R007) | 93 | `0.36574440` | `7.63425560` |
| `main_rsi` | 11.00 | `w2_e1` (E1, 12 代) | 763 | `2.99249792` | `8.00750208` |
| `baseline_fixed_v0` | 10.00 | `w2_b2` (B2, 子上限 `2.99249792`) | 770 | `2.94726928` | `7.05273072` |
| `abl_no_gate` | 7.00 | `w2_e3a` (E3a, 8 代) | 511 | `1.96465256` | `5.03534744` |
| `abl_no_debate` | 3.00 | `w2_e3b` (E3b, 40 轮) | 311 | `1.16979040` | `1.83020960` |
| `abl_no_react` | 3.00 | `w2_e3c` (E3c, 40 轮) | 236 | `1.05175216` | `1.94824784` |
| `abl_no_recursion` | 3.00 | `w2_e3d` (E3d, 4 代) | 222 | `0.84688784` | `2.15311216` |
| `audit` | 2.00 | `w2_e4` (E4 蜜罐 A/B 审计) | 20 | `0.17800228` | `1.82199772` |
| `final` | 0.50 | `w2_{b2,b3,e3b,e3c}_portfolio` | 4 | `0.01045024` | `0.48954976` |
| **合计** | **47.50** (总上限 50.00) | **12 个任务键 (11 份 W2 非空缓存)** | **2,930** | **`11.52704708`** | **`38.47295292`** |

---

## 1.5 `B2` 等预算公平停机、`E3b` 去红蓝消融与外层截断机制分析

### 1.5.1 `B2` 等预算公平停机机制（`2.94726928` vs `2.99249792` RMB，96 轮）

为了检验“在**相同真实 Token 预算**下，双层 RSI（`E1`）是否优于固定基因组一直探索（`B2`）”，`B2` 在启动时读取 `E1` 的真实账面研究支出 **$C_{\text{E1}} = 2.99249792$ RMB** 并设为精确任务子上限（`task_subcap_rmb = 2.992497919999997`）。在执行完第 `r0`–`r95` 共 **96 个完整轮次** 后，第 97 轮（`r96`）在完成 `researcher` 与 `critic0` 两次调用时累计结算 `770` 笔、**`2.94726928` RMB**（剩余可用 `0.04522864` RMB）。当系统尝试为下一步 `critic1` 请求（含潜在 `#fix` 最坏预留）申请 **`0.049858` RMB** 预留时，原子预留拦截触发 `BudgetExceeded` 并以 `status = "budget_exhausted"` 优雅停机；`02_run_inner.py` 仅导出前 96 个已原子提交轮次的库与手册状态，从而在不超支一分钱的前提下严格对齐了等预算对比口径。`B3` 则零费用切片 `B2` 前 60 完整轮次（`r0`–`r59`，复用 489 条原缓存），两者入库因子均为 `v0:baseline_fixed_v0/inner/r26`。

### 1.5.2 `E3b` 去红蓝对抗消融分析（DSL 错误率 `25.0%` $\rightarrow$ `60.0%`）

`E3b`（`abl_no_debate`）与 `B2` 共用随机规划种子 `seed = 2026`（前 40 轮 `30/40` 规划动作完全一致），唯一差异是关闭了红蓝辩论（`enable_debate = false`，轨迹验证 `critic` 调用与 `revise` 标签均为 `0`）。实测显示：
- **DSL 编译错误率**：从有红蓝对抗组 `B3`（60 轮）的 **`25.0%`**（`B2` 96 轮为 `27.1%`）飙升至 `E3b` 的 **`60.0%`**（24/40 轮触发 DSL 报错）；
- **修复成功率**：从 `B2` 的 `38.9%`（`B3` `33.3%`）腰斩至 **`19.2%`**。

**工程机制解释**：在有辩论的组别中，红方风控官不仅充当“金融常识审查员”，更在表达式编译前承担了**前置语义与结构滤波器（Pre-Compiler Gatekeeper）**的角色：在 1–2 轮 `REVISE` 质询中迫使蓝方剔除不可通约乘积、未定义宏观变量直接引用、隐含负向 `Ref` 前视窗口以及多层冗余嵌套，从而在 `FactorCard` 送达 `Engineer` 前显著压缩了表达式合成空间；关闭辩论后，未经结构对齐与边界清洗的粗糙假设直通 `Engineer`，导致即便拥有 1 次语法自动重试，表达式仍大面积触及 AST 深度上限（$>6$）、非法算子嵌套或前视静态拦截。

### 1.5.3 外层 `max_tokens = 1200` 整槽位 JSON 截断瓶颈（诚实披露）

在 `E1`、`E3a` 与 `E3d` 共 **24 次**外层补丁提案中，尽管已设置 `thinking: disabled`，仍有 **13 次提案（`54.2%`，含初次响应与 `#fix` 重试共 26 条回复）** 在要求输出**整槽位替换文件 + 可证伪预期**的 JSON 时触及 `max_tokens = 1200` 输出长度上限而被截断判为 `invalid`。该现象提示未来双层 RSI 工程应改用结构化局部补丁（AST 函数级/段落级替换）或分步生成，而非一次性在 `1200` tokens 内序列化整个 Prompt/Policy 源码。

---

## 1.6 零费用禁网复现体系与核心核验结果

为保障课程答辩与外部复审在无 API Key 环境下 100% 复现上述全部结论，`scripts/verify_reproducibility_pack.py` 将三项核心核验封装为单命令离线流水线：

1. **防篡改三联检**：核验 `alphagodel/core/MANIFEST.sha256.json`（45 项、`verify == []`）、`scripts/build_data_manifest.py --verify-only`（CSI300 `d273cffb738444d917d5f4d3` 与 CSI500 `ca21987a17ad4119ab343701`；无本地 `cn_data` 时优雅降级为 `skipped_missing_cn_data`）及 `scripts/fetch_macro.py --verify-only`（4 条宏观 CSV 哈希全一致）；
2. **账本与缓存 1:1 交叉审计**：`Decimal` 逐笔重算全部 2,930 行（`11.52704708` RMB），验证 93 行历史前缀与 11 份非空 W2 缓存；
3. **无 Key 禁网回放**：调用 `scripts/replay_w2.py` 将 `w2_e4`、`w2_e3c`、`w2_b2/portfolio`（`--mode quick`）或全部 15 项 W2 工件（`--mode full`）在 `/tmp/alphagodel_repro_check_*` 中重跑，全程剥离密钥并启用 `sys.addaudithook` 阻断套接字与 DNS，验证 `cache_misses == 0`、`paid_calls == 0`、`spent_rmb == 0.0` 及回放前后 `LEDGER.jsonl` SHA-256（`e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c`）完全不变。
