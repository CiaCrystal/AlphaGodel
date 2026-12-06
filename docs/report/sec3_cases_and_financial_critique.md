# 第三章：IC 衰减诊断工具箱、真实轨迹案例剖析与金融微观结构批判

> **本章数据与代码依据**：本章全部定量统计由只读解析脚本 `scripts/analyze_repair_funnel.py` 直接从 W2 六场独立真实运行轨迹（`runs/w2_{e1,b2,e3a,e3b,e3c,e3d}/trace.jsonl`，排除派生的 `w2_b3` 以防重复计数）与 `runs/w2_evidence/case_evidence.json` 导出；所有引用模型输出均来自真实 `deepseek-flash`（`DeepSeek-V4.1-Flash-1017`）记录，**零 `mock` 或预置四因子冒烟案例混入**；全部分析严格限于 `AccessLevel.INNER`（`Factor-Train` 2012–2019 与 `Factor-Valid` 2020–2021），零触碰 `Meta-Valid` 或 `Final-Test` 锁箱区间。

---

## 3.1 IC 衰减 ReAct 诊断工具箱与防前视数据契约

传统 LLM 因子挖掘往往停留在“报错重试—盲目变异”层面：当一个候选因子在 `Factor-Valid` 上表现不佳时，模型只知道总 RankIC 偏低，却无法分辨究竟是**结构性失效**、**市场状态切换**、**高换手被成本吞噬**，还是**小盘流动性幻觉**。为此，AlphaGodel 在受保护内核 `alphagodel/tools/` 中构建了由 8 个确定性金融计量工具组成的诊断工具箱，交由诊断师（`Diagnostician`）在单轮最多 3 步的 ReAct 循环中按需调用。

### 3.1.1 8 个核心 ReAct 工具的金融计量口径与 W2 实测调用分布

表 3-1 汇总了 8 个诊断工具的设计口径、W2 六场独立研究运行（共 `676` 次 `tool_call`）的真实调用频次、延迟特征与异常保护表现（另设可选存根 `ic_by_industry`，因本地未安装 CSMAR 申万行业映射而在工具描述中标注不可调用，W2 实测调用 `0` 次）。

| 工具名 | 金融计量口径与核心输出 | 对应衰减类型 | W2 调用 / 成功 / 报错 | 平均 / 中位耗时 (s) | 典型真实观察摘要 |
|---|---|---|---:|---:|---|
| `ic_by_year` | `Factor-Train + Factor-Valid` 逐日历年均值 RankIC 与有效交易日数（2012–2021） | `structural` | 198 / 197 / 1 | 2.729 / 2.855 | `g1/champ/r1`: 2012–2021 共 2,426 日 |
| `ic_horizon_curve` | `Factor-Valid` 上 `h ∈ [1, 5, 10, 20]` 持有期 RankIC（受 `DataAccess.forward_return` 5 日隔离期截断） | `turnover_cost` | 163 / 162 / 1 | 0.218 / 0.077 | `g1/champ/r1`: `1d=0.0152 → 20d=0.0001` |
| `ic_by_regime` | 基于 `SH000300` 真实日收益的市场状态分层 IC（`bull_bear` / `vol`） | `regime` | 160 / 160 / 0 | 0.213 / 0.003 | `g1/champ/r0`: `bear=-0.0182 (975d), bull=-0.0193 (1333d)` |
| `rolling_ic_trend` | 120 日滚动 RankIC 线性回归年化斜率与描述性 `t_indicative`（重叠窗口仅作趋势描述） | `structural` | 59 / 59 / 0 | 0.295 / 0.002 | `g1/champ/r0`: `slope=-0.0003/yr, t=-0.29` |
| `cost_adjusted_ls` | `Factor-Valid` 等权 `Q5-Q1` 多空年化毛收益、扣费净收益估算及 `rank_autocorr_1d` | `turnover_cost` | 47 / 47 / 0 | 0.199 / 0.192 | `g3/champ/r4`: `gross=-14.53%, net=-118.71%, autocorr=-0.033` |
| `ic_by_liquidity` | 按 `Mean($amount, 20)` 日均成交额分 `n=5` 组计算 `Factor-Valid` 组内 RankIC | `liquidity_concentrated` | 33 / 32 / 1 | 0.438 / 0.262 | `g1/champ/r0`: `Q1=-0.0072, Q3=-0.0228, Q5=-0.0153` |
| `crowding` | 与当前入库因子在 `Factor-Valid` 上的平均截面秩相关（Top-3 及 `max_abs_corr`） | `crowding` | 16 / 16 / 0 | 0.312 / 0.041 | `b2/r33`: `max_abs_corr=0.4745 (lib_size=1)` |
| `macro_ic_link` | 月度均值 RankIC 与离线宏观序列相关性及高低中位分组均值（`PMI`/`M2_YOY`/`TSF_INC`/`CPI_YOY`） | `regime` | 0 / 0 / 0 | N/A（离线 `t03r` 约 `0.288s` 盘暖） | 在 `t03r_tools_sanity` 离线验证通过；W2 自主轨迹中模型优先选用上述 7 个工具 |

需要特别说明三项机制细节：
1. **跨步骤内存共享与冷/热缓存加速**：`ToolContext.from_data` 强制校验 `data.level == AccessLevel.INNER`，仅对受保护内核验证的 `DataAccess` 实例启用容量 `128` 的 `_SHARED_MEMO`（绑定 `CACHE_SCHEMA_VERSION=v4` 的 `SegmentIdentity` 与 `PreprocessIdentity`），同时在加载任何表达前调用 `dsl.check_with_config` 拦截负偏移 `Ref`。因此步骤 0 常调用的 `ic_by_year`（均值 `2.729s`）完成数据预热后，后续 `ic_by_regime`、`rolling_ic_trend`、`ic_horizon_curve` 的中位执行耗时仅 `0.002s–0.077s`。
2. **退化因子稳健容错**：全量 `676` 次调用中仅出现 `3` 次工具错误（均集中于 `w2_e3d` `abl_no_recursion/g4/champ/r3/diag` 这一交叉截面全缺失/常数值因子），`call_tool` 均通过 `json.dumps(..., allow_nan=False)` 校验并优雅返回结构化错误字典，未造成任何进程崩溃或 `NaN` 污染。
3. **`macro_ic_link` 的自主零调用如实披露**：虽然 `macro_ic_link` 已在 `t03r_tools_sanity` 上对 4 条宏观序列与 4 个经典因子完成离线零网络验证，但在 W2 真实运行中，诊断师受限于每轮最多 3 步工具预算，自发形成了以 `ic_by_year`（检验跨年结构衰减）、`ic_horizon_curve`（检验持有期与换手速度）和 `ic_by_regime`（检验牛熊/波动率状态）为核心的诊断偏好，未主动触发 `macro_ic_link`。

### 3.1.2 `SH000300` 市场状态防前视与宏观发布时滞契约

金融研究中最隐蔽的过拟合常来自“诊断工具本身隐含前视或数据尺度误读”。本系统在工具层设置了四道硬性认识论护栏：
1. **真实指数基准与预热期剔除（`regime_tools.py`）**：`ic_by_regime` 直接通过 `DataAccess.benchmark_return` 读取 `SH000300` 指数真实日收益，而非成分股等权均值替代（两者在 `Factor-Valid` 上日收益均值绝对差达 `0.002622`）。其中 `kind="bull_bear"` 采用 60 日滚动累计收益 `> 0` 划分牛熊，前 59 日滚动预热 `NaN` 窗口直接剔除而不误归入 `bear`；`kind="vol"` 的 20 日滚动波动率阈值**严格锁定为 `Factor-Train` 期（2012–2019）的非空波动率中位数**，杜绝将 `Factor-Valid` 未来波动分布泄漏到阈值判定中。
2. **宏观发布时滞与流量/存量正交校验（`macro_tools.py`）**：针对国内宏观统计发布节奏，对月末最后一天公布的 `PMI` 施加保守的 **`+1` 个自然月整月滞后**（即 $M$ 月数据最早自 $M+1$ 月起可用），对次月中旬（9–15 日）公布的 `M2_YOY`、`CPI_YOY` 与社融增量施加 **`+2` 个自然月整月滞后**（确保月中未公布数据绝不用于同月状态判定）。同时针对社融数据的流量本质，强制将旧称 `TSF_YOY` 显式报错拒用并更名为 `TSF_INC`（社融当月增量，单位亿元）。所有 4 条宏观 CSV（`PMI`/`M2_YOY`/`CPI_YOY` 各 226 行，`TSF_INC` 136 行）由 `data/macro/macro_manifest.json` 哈希锁定，运行期零网络请求。
3. **相关性非因果与无历史 Vintage 披露**：`Diagnostician` 系统提示内置 `DATA_SCALE_GUARDRAILS`，且 `macro_ic_link` 输出明确标注 `ex-post descriptive split under whole-month lag (no vintage PIT); macro is not a Qlib DSL field`。这既向研究者诚实披露上游免费宏观序列缺乏修正历史（revision vintage）的局限，也禁止因子工程师在 Qlib 表达式中虚构宏观字段，迫使其将状态依赖转化为个股可观测的量价波动率代理。
4. **复权价归一化与流动性的尺度边界**：`cn_data` 中 `$open/$high/$low/$close/$vwap` 为首有效交易日归一的后复权累计涨幅倍数（非名义股价），`$volume` 为按 `$factor` 反向缩放的虚拟股数，且 `amount / (vwap * volume) ≈ 0.10` 恒定、库中无流通股本字段。因此系统严禁使用 `$close < 5` 或 `$volume / $close` 伪造换手率，`ic_by_liquidity` 明确使用 20 日平均成交额 `Mean($amount, 20)` 作为资金流动性度量。

### 3.1.3 消融证据：`E3c` 去 ReAct 工具后的修复率坍塌

表 3-2 展示了基于 `scripts/analyze_repair_funnel.py` 提取的 6 场独立 W2 实验的完整修复漏斗与 `E3c`（`enable_react=False, max_steps=0`）消融对照。

| 实验 | 完成轮数 | 初始评估 | 衰减分布（结构/状态/换手/拥挤/流动性/无信号/健康） | 请求修复 | 合法复评 | 提升 `\|RankIC\|` | 多工具双升 | 双过 `.02/.10` 门槛 | 修复后入库 |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|
| `E1` (`w2_e1`) | 90 | 64 | 24 / 10 / 7 / 0 / 1 / 21 / 1 | 42 | 37 | 14 | 12 | 1 | 0 |
| `B2` (`w2_b2`) | 96 | 65 | 21 / 6 / 8 / 1 / 0 / 29 / 0 | 35 | 32 | 14 | 11 | 1 | 0 |
| `E3a` (`w2_e3a`) | 60 | 45 | 16 / 6 / 2 / 0 / 2 / 18 / 1 | 26 | 18 | 6 | 6 | 0 | 0 |
| `E3b` (`w2_e3b`) | 40 | 34 | 15 / 3 / 6 / 2 / 0 / 8 / 0 | 25 | 21 | 5 | 5 | 3 | 0 |
| `E3c` (`w2_e3c`, 无 ReAct) | 40 | 21 | **2 / 3 / 0 / 0 / 0 / 16 / 0** | 5 | 2 | **0** | **0 (0.0%)** | 0 | 0 |
| `E3d` (`w2_e3d`) | 25 | 20 | 5 / 0 / 2 / 0 / 0 / 13 / 0 | 7 | 6 | 3 | 3 | 1 | 0 |
| **独立实验合计** | **351** | **249** | **83 / 28 / 25 / 3 / 3 / 105 / 2** | **140** | **116** | **42** | **37** | **6** | **0** |

> **口径对账说明**：上表 6 场独立研究运行 `round_complete` 精确总计 **`351` 轮**（含 `w2_e3d` 20 轮现任臂 + 5 轮第 4 代候选臂 = 25 轮；早期任务书表格笔误写为 `346` 系按 `w2_e3d=20` 估算所致），并已按预登记规则排除派生切片 `w2_b3`（截取 `w2_b2` 前 60 轮）以避免重复计数。

对比 `E3c` 与其余 5 组启用 ReAct 工具的实验可见：
- **诊断粒度坍塌**：在无工具调用的 `E3c` 中，诊断师无法检验分年走势、持有期衰减或牛熊状态，**`16 / 21 (76.2%)` 的已评估因子被直接归类为 `no_signal`**（而在工具启用组中，高达 `61.4%` 的已评估因子被精准识别为 `structural`、`regime`、`turnover_cost`、`crowding` 或 `liquidity_concentrated` 从而触发针对性修复）。
- **修复双升率归零**：由于 `repair_policy.py` 对 `no_signal` 返回空提示，`E3c` 仅触发 `5` 次修复请求、`2` 次合法复评，**`Factor-Valid` 指标双升率跌至 `0 / 5 (0.0%)`**；而启用 ReAct 工具的 5 组实验合计产生 `135` 次修复请求、`114` 次合法复评，取得 **`37 / 135 (27.4%)`（合法复评口径 `37 / 114 = 32.5%`）的多工具双指标（`|RankIC_valid|` 与 `|RankICIR_valid|` 同升）改善率**。这一消融对照直接证明：ReAct 动态工具观察是驱动有效表达修复的关键因果杠杆，而非“多给一次重试机会”的随机涨落。

---

## 3.2 三类真实轨迹案例精析与金融微观结构批判

以下三类案例全部选自 W2 真实 `deepseek-flash` 调用轨迹，逐一附带基于 A 股交易制度（T+1、涨跌停限制、散户流主导与交易摩擦）的金融常识检验。

### 3.2.1 案例一：红蓝军多轮对抗辩论（有效拦截 vs 有效修订放行）

#### A. 有效拦截案例：`main_rsi/g2/cand/r2`（两轮 `REVISE` 阻断伪正交与魔法常数）
1. **初始提案（`researcher`）**：蓝方提出“注意力不稳定性（attention-instability）”因子 `Std($close/Ref($close,1), 5) * Std($volume, 5) / Mean($volume, 5)`，声称短期价格波动率与成交量变异系数（CV）的乘积反映“缺乏机构锚定的散户混乱交易”，预期次日反转（`expected_sign = -1`）。
2. **第一轮红方质询（`critic0 -> REVISE`）**：红方精准指出三点漏洞：① 两个正值离散度指标相乘在数学上恒正，既非清晰定义的“分散度”，也缺乏与普通 5 日波动率 `Std(ret, 5)` 的实证增量区隔；② 经济逻辑循环论证，高波动股同样可能呈现动量延续而非必然反转。
3. **蓝方修订（`revise0`）**：蓝方试图迎合“可区分与正交化”要求，将公式改写为 `Std($close/Ref($close,1), 5) * (Std($volume, 5)/Mean($volume, 5) - 1)`，声称减去常数 `1.0` 实现了“以 1 为中性点的符号翻转，从而使交互项与普通 `Std(ret, 5)` 正交”。
4. **第二轮红方拦截（`critic1 -> REVISE`，达最大辩论轮次终止）**：红方立即拆穿该伪修复：① **魔法常数与伪中心化**：对于 CSI300 流动性较好的个股，5 日成交量变异系数通常位于 `0.3–0.8` 区间，硬减 `1.0` 并未实现中性去均值，反而使该乘子几乎恒负，`CV > 1` 体制样本极度稀疏；② **伪正交谬误**：乘积 `Std(ret, 5) * (CV - 1)` 仍机械携带 `Std(ret, 5)` 量纲幅度，并未与纯波动率正交；③ **小盘尾部分层混杂**：双 `Std` 乘积极易被低流动性股票的极端放量尖峰主导。本轮在进入工程师编译与 Qlib 回测前被零计算成本拦截。
5. **金融常识点评**：红方的数学与微观结构批评切中要害。在 A 股市场，量价交互因子若未对两腿先做时序或截面秩标准化，单纯在量比或变异系数上减常数 `1` 不仅无法剥离波动率因子主成分（VOLATILITY），还会在截面去极值（MAD）后将极端放量小盘股的尾部噪音放大为虚假反转信号。

#### B. 有效修订放行案例：`main_rsi/g3/champ/r2`（`REVISE -> PASS` 闭环及下游工程约束启示）
1. **初始提案（`researcher`）**：针对上一代因子在 `regime` 上的衰减，蓝方提出“日内参与度确认比率”，将日内实体振幅占比 `|close - open| / (high - low)` 与相对成交量 `$volume / EMA($volume, 10)` 相乘来门控 RSI 反转，主张“放量极值代表知情资金延续，缩量极值代表散户过度反应反转”。
2. **第一轮红方质询（`critic0 -> REVISE`）**：红方指出：① 将 `[0, 1]` 有界实体比例与无界相对量相乘属于不可通约量纲复合，且“LOW”门控阈值未定义存在数据窥探风险；② 在 A 股涨停板制度下，放量涨停延续常由涨跌停板流动性锁定驱动，且一字板或极端窄幅震荡日会使 `high - low` 分母退化；③ 若同时宣称低量反转、高量延续，则 `expected_sign = -1` 存在方向混杂。
3. **蓝方修订与红方放行（`revise0 -> critic1: PASS`）**：蓝方采纳建议删除了不可通约的日内实体比，将条件门控收敛为单一基于个股自身历史分布的相对量分位数门控（仅在 `$volume / EMA($volume, 10)` 处于自身历史后三分位时执行 RSI 反转淡化，其余时间中性化归零），`critic1` 核查单一条件切分无窥探、无前视且符合 T+1 隔日进场逻辑，正式给出 `PASS`。
4. **下游工程真实披露**：值得诚实记录的是，辩论放行后，因子工程师在将该“个股自身历史分位数 + `If` 门控 + RSI 反转”翻译为 Qlib DSL 时，连续两次尝试均触及 `AST depth 7 > max_depth 6` 限制而未能进入评估（`dsl failure`）。这揭示了一个重要的跨角色协同瓶颈：红方倾向于要求逻辑严密的“条件门控+自身分位标准化”，但该表述在现行深层算子嵌套计深规则下极易突破 AST depth=6 上限，需要工程师具备扁平化重构能力。

---

### 3.2.2 案例二：ReAct 多工具诊断 → 自主表达修复 → Qlib 真实复评

为全面展现 ReAct 诊断驱动修复的能力边界与最终拦截瓶颈，本节并列剖析三类代表性真实修复轨迹（全部在真实 Qlib `Factor-Train`/`Factor-Valid` 上完成评估）：

| 轨迹 Tag（实验） | 调用工具链路 | 诊断衰减类型 | 修复前 → 修复后表达式（简化核心） | Valid RankIC 前 → 后 | Valid RankICIR 前 → 后 | 1 日自相关 前 → 后 | 最终去向 |
|---|---|---|---|---:|---:|---:|---|
| `main_rsi/g2/champ/r2` (`E1`) | `ic_by_year` → `ic_by_regime` → `ic_horizon_curve` | `turnover_cost` | `EMA($volume, 10)` → `EMA($volume, 20)` | `+0.014905 → +0.015703` | `+0.101068 → +0.106565` | `-0.0033 → -0.0065` | 保留候选；`< 0.02` 拒入 |
| `main_rsi/g9/cand/r0` (`E1`) | `ic_by_year` → `ic_by_liquidity` → `ic_horizon_curve` | `structural` | 20d 区间位置 → `-1 * ($close/Mean($close,10)-1) * VolRatio` | `+0.007393 → +0.019940` | `+0.039023 → +0.104370` | `+0.8629 → +0.8087` | 距 `.02` 仅差 `0.00006` 且符号冲突拒入 |
| `abl_no_recursion/g4/champ/r2` (`E3d`) | `ic_by_year` → `ic_by_regime` → `ic_horizon_curve` | `structural` | `-1 * (1d_ret * Std(VolRatio,20))` → `-1 * Std(1d_ret,20) * Std(VolRatio,20)` | `+0.017149 → +0.023994` | `+0.104252 → +0.146294` | `-0.0309 → +0.9844` | **幅度双过线，因符号契约冲突被拒** |
| `main_rsi/g9/champ/r1` (`E1`) | `ic_by_year` → `ic_horizon_curve` → `cost_adjusted_ls` | `turnover_cost` | `-1 * Rank(1d_ret,9) * Greater(EMA20/60,1)` → `-1 * Mean(Rank(1d_ret,9),10) * ...` | `+0.018073 → +0.022081` | `+0.118118 → +0.143648` | `-0.0027 → +0.8475` | **幅度双过线，因符号契约冲突被拒** |
| `baseline_fixed_v0/inner/r71` (`B2`) | `ic_by_year` → `ic_horizon_curve` → `ic_by_regime` | `structural` | `-1 * Skew*DownStd` → `-1 * Rank(Delta($close,5),20) * (1+Rank(Mean($amount,20),20))` | `+0.001270 → +0.021575` | `+0.010815 → +0.138602` | `+0.9076 → +0.7041` | **幅度双过线，因符号契约冲突被拒** |

1. **温和修复案例 `main_rsi/g2/champ/r2`**：
   - **诊断与修复**：诊断师通过 `ic_horizon_curve` 发现该因子 1 日 RankIC 为 `+0.0149`，到 10 日与 20 日即塌缩至 `+0.0020` 与 `+0.0022`，同时 `ic_by_regime` 显示其在牛熊市均保持正值（牛 `+0.0246` vs 熊 `+0.0156`），排除纯牛熊依赖，判定为 `turnover_cost`。工程师将成交量基准从 `EMA($volume, 10)` 拉长至 `EMA($volume, 20)`，使 Valid RankIC 提升至 `+0.015703`、RankICIR 提升至 `+0.106565`。
   - **金融常识检验**：平滑成交量分母有助于稳定“异常放量权重”，但因子价格端仍为 1 日收益符号 `Sign($close / Ref($close, 1) - 1)`，导致修复后 1 日秩自相关仍为 `-0.0065`（几乎每日全仓位反转）。在 A 股 T+1 制度与千二双边冲击+印花税成本下，此类高换手微弱信号无法覆盖真实交易摩擦，因此未能越过 `0.02` 门槛实属合理。

2. **接近门槛的结构性重构 `main_rsi/g9/cand/r0`**：
   - **诊断与修复**：原因子为 20 日最高最低价区间相对位置（类威廉/随机震荡指标），`ic_by_year` 显示其在 2013–2016 年曾达 `+0.0316 ~ +0.0453`，但 2017 年后骤降至 `-0.0057 ~ +0.0157`；`ic_horizon_curve` 呈现典型 1 日反转转 5–20 日动量翻转（`1d=+0.0074 → 10d=-0.0180`）。工程师将其重构为 10 日均价相对偏离乘以 5/20 日放量比 `-1 * (($close / Mean($close, 10)) - 1) * (Mean($volume, 5) / (Mean($volume, 20) + 1e-12))`，Valid RankIC 由 `+0.007393` 跃升至 **`+0.019940`**（距 `0.02` 仅差 `0.000060`），RankICIR 升至 `+0.104370`，且 1 日自相关保持 `+0.8087`。
   - **金融常识检验**：相比以极端高低点 `Max($high, 20) - Min($low, 20)` 作为分母锚定（易受单一长上影线/异常涨停日拉宽通道的影响），相对 10 日均价偏离结合放量脉冲更稳健地刻画了散户短期追高后的均值回归压力，且 `0.81` 的高自相关显著降低换手摩擦；同时需看到该表达式依旧受 `-1 *` 符号锁定冲突影响，且严格遵守预登记 `0.02` 门槛未做任何事后放宽。

3. **三大双过 `.02/.10` 门槛但死于符号契约的高质量修复**：
   - **`main_rsi/g9/champ/r1`（真实换手降噪典范）**：`cost_adjusted_ls` 量化显示原因子虽有 `+8.66%` 年化多空毛收益，但 `rank_autocorr_1d = -0.003` 导致 20 bps 成本下净收益骤降至 `-92.42%`。工程师遵循建议对 9 日收益时序秩套用 10 日均值平滑 `Mean(Rank($close / Ref($close, 1), 9), 10)`，一举将 `autocorr_1d` 从 `-0.0027` 拉升至 **`+0.8475`**，同时 Valid RankIC 升至 **`+0.022081`**、RankICIR 升至 **`+0.143648`**（Train RankIC 同步升至 `+0.034819`）。从金融微观结构看，对短期反转信号做窗口均值平滑有效过滤了单日盘口噪音与 T+1 隔夜跳空毛刺，既提升了信噪比又大幅压缩换手率，是极具实盘意义的修复。
   - **`abl_no_recursion/g4/champ/r2`（从高换手冲击到低波动质量交互）**：诊断师指出原表达式（1 日收益乘 20 日量比波动率）在 2018 年后结构衰落且仅具 1 日短寿命（`autocorr_1d = -0.0309`）。工程师将价格腿由瞬时 1 日收益 `($close / Ref($close, 1) - 1)` 替换为 20 日收益波动率 `Std($close / Ref($close, 1), 20)`，使因子转化为“低价格波动 × 低成交量扰动”的双重稳健低波异象（`-1 * Std(ret, 20) * Std(VolRatio, 20)`）。修复后 Valid RankIC 飙升至 **`+0.023994`**、RankICIR 达 **`+0.146294`**（W2 全部修复中最高），且 `autocorr_1d` 达到 **`+0.9844`** 的极低换手水平。在行为金融学中，A 股存在显著的“特质波动率异象 / 博彩偏好溢价”，做空高波动高换手扰动股并持有稳态低波股正是该机制在 CSI300 中的持久体现。
   - **`baseline_fixed_v0/inner/r71`（强改进背后的度量尺度批判）**：原偏度×下行半方差因子几乎无信号（Valid RankIC `+0.001270`），工程师依诊断重塑为 `-1 * Rank(Delta($close, 5), 20) * (1 + Rank(Mean($amount, 20), 20))`，Valid RankIC 跃升至 **`+0.021575`**、RankICIR 达 **`+0.138602`**（Train `+0.032987`）。从正反两面做金融批判：① 正面在于，乘以 `1 + Rank(Mean($amount, 20), 20)` 显式向高成交额大盘股倾斜，证明修复后的 5 日反转并非藏身于微盘极度非流动性尾部；② **反面局限**在于，内层算子 `Delta($close, 5)` 计算的是后复权累积净值绝对差值而非百分比收益率 `($close / Ref($close, 5) - 1)`，由于上市早晚不同导致不同股票的后复权基准累积倍数差异巨大，虽然外层套用了 20 日个股自身时序 `Rank(..., 20)` 消除了大部分截面绝对尺度偏差，但在跨期剧烈波动下仍不如直接对百分比收益做时序排序严谨。

---

### 3.2.3 案例三：外层 Meta-Agent 单槽位改写与可证伪预期校准

`E1`（`w2_e1`）在 12 代外层演化中尝试了 12 次单槽位改写，其中 **6 次因 `max_tokens=1200` 截断导致整槽位 JSON 缺失必要字段被判 `invalid`**，其余 **6 次合法通过五阶段静态/AST/契约/冒烟校验**并产生可检验预测。6 次有效补丁的预期命中率为 **`2 / 6 = 33.3%`**：

1. **预期命中代表：`main_rsi/g9/meta`（`prompts/engineer.md`）**：
   - **Meta 诊断与改写**：针对第 9 代前 `dsl_error_rate = 0.40` 与 `redundancy_reject_rate = 0.60` 的瓶颈，Meta-Agent 重写了 `prompts/engineer.md`，在首屏前置 AST 深度计数清单（提示“每层嵌套与 `+ - * /` 均加 1 级，改用平铺双分支结构将总深度控制在 4–5”），并按算子家族（波动率尾部/协动/截面排序/偏离）强制要求多样性说明，同时给出可证伪预期：`dsl_error_rate` 下降至 `<= 0.20`。
   - **配对结果**：现任 `v0` 5 轮实测 `dsl_error_rate = 0.40`，候选 `g009` 实测降至 **`0.20`**（同时 `redundancy_reject_rate` 从 `0.60` 降至 `0.20`，`repair_success_rate` 从 `0.50` 升至 `1.00`），**预期准确命中（`prediction_hit = True`）**。同理，`main_rsi/g10/meta` 将 `policies/repair_policy.py` 的文字建议改写为带已知 AST 深度的即插即用 DSL 模板，预测 `dsl_error_rate <= 0.50`，实测从 `0.80` 降至 **`0.00`**，同样命中。
2. **预期证伪代表：`main_rsi/g2/meta`（`policies/repair_policy.py`）**：
   - **Meta 诊断与改写**：针对前 5 轮 `repair_success_rate = 0.333` 与结构性衰减占 `0.50`，Meta-Agent 改写 `policies/repair_policy.py`，删减稀释型波动率除法建议、将返回提示条数由 3 条收紧至 2 条，并预测 `repair_success_rate >= 0.55`。
   - **配对结果与归因**：现任 `v0` 5 轮 `repair_success_rate = 0.333`、`dsl_error_rate = 0.0`；而候选 `g002` 5 轮内 `dsl_error_rate` 骤升至 `0.80`、`repair_success_rate` 跌至 **`0.00`**，**预期被严格证伪（`prediction_hit = False`）**。事后审计显示，在仅 5 轮的配对窗口下，一旦工程师在某代中集中尝试新算子组合，提示词条数微调对 DSL 合法率的随机波动极敏感，无法稳定提升修复成功率。
3. **外层门控负结果客观定性**：尽管 `g009` 与 `g010` 在工程中间指标（`dsl_error_rate`）上验证了可证伪预期，但受限于外层 **`13 / 24` 次提案（共计 `26` 条原始及 `#fix` 回复）触及 `max_tokens=1200` 整槽位 JSON 截断**，以及内层在 `R=5` 小样本预算和 `.02/.10` 门槛下**双侧研究臂入库因子数均为 `0`**，导致全部 `11` 次进入门控的配对在 `Meta-Valid` 上均呈空库对空库（`t_stat = NaN`、`delta_rank_ic_meta = NaN`），`E1`/`E3a`/`E3d` 最终均合法保留 `v0` 为现任冠军。本实证因此无法在统计学意义上识别 `E3a` 显著性门控或 `E3d` 递归修改对组合表现的净增量增益（门控机制本身的统计正确性已另由 T04 预置四因子冒烟测试验证）。

---

## 3.3 “最后一公里”机制剖析：修复符号契约失配与下一代工程修复方案

从表 3-2 的漏斗数据可以看出，系统内层研究闭环实际上跨越了从无到有的最难关卡：

$$\text{351 轮完成} \xrightarrow{\text{过辩论与DSL}} \text{249 初始评估} \xrightarrow{\text{触发修复}} \text{140 请求} \xrightarrow{\text{合法}} \text{116 复评} \xrightarrow{\text{单升}} \text{42} \xrightarrow{\text{多工具双升}} \text{37} \xrightarrow{\ge .02/.10} \text{6} \xrightarrow{\text{入库}} \text{0}$$

令人震动的是，那 **`6` 例在调用 3 个诊断工具后实现 `Factor-Valid` RankIC 与 RankICIR 双提升、且绝对值同时突破 `|RankIC_valid| >= 0.02` 与 `|RankICIR_valid| >= 0.10` 准入线的修复成果**（详见 `docs/report/tables/top_dual_improved_repairs.csv`），无一例外在最后一步被 `admission.py` 以完全相同的理由拒绝：`sign inconsistent with hypothesis or between train/valid`。此外，在 `42 - 37 = 5` 例单指标提升中，`w2_e1` 的 `main_rsi/g8/champ/r1`（Valid RankIC `+0.017932 → +0.022791`、RankICIR `+0.138918 → +0.138779`）亦跨越了 `.02/.10` 门槛，同样死于该原因。

### 3.3.1 根因定位：双重否定（`-1 * ...`）与锁定符号契约（`expected_sign = -1`）的碰撞

对照 `alphagodel/agents/inner_loop.py`、`alphagodel/core/evaluator.py` 与 `genomes/v0/prompts/engineer.md` 的源码，可精确还原该系统级 Bug 的触发链路：

1. **研究员的“未取反物理量”符号语义**：在 `top_dual_improved_repairs.csv` 的全部 `6` 个案例中，蓝方研究员在提出反转/波动率/锚定等负向预测假说时，均在 `FactorCard` 中设定 `expected_sign = -1`——即假定“因子指标本身越大（如短期涨幅越高、波动越大），次日收益越低”。
2. **工程师的“自动前置 `-1 *` 习惯”导致双重否定**：然而 `genomes/v0/prompts/engineer.md` 中的参考样例（如 `-1 * Max(...)`、`-1 * Corr(...)`）频繁使用 `-1 *` 将负向特征预先反转为“高值做多、正 IC”的 alpha。于是工程师在实现和修复这 6 个 `expected_sign = -1` 的因子时，**全部在表达最外层前置了 `-1 *`**（例如 `-1 * Rank(Delta($close, 5), 20) * ...`）。
3. **Train/Valid 同号强正 IC 反被判违约**：由于前置了 `-1 *`，这 6 个修复后因子在 `Factor-Train` 上全部呈现显著**正 RankIC**（`+0.0190 ~ +0.0378`），在 `Factor-Valid` 上也全部呈现显著**正 RankIC**（`+0.02054 ~ +0.02399`）与稳健正 RankICIR（`+0.1284 ~ +0.1463`）——**样本内外方向高度一致**！但 `Evaluator.evaluate` 检查的是 `sign(rank_ic_train) == sign(expected_sign)` 与 `sign(rank_ic_valid) == sign(expected_sign)`，且 `InnerLoop._maybe_repair` 在构造 `card2` 时强制沿用了原 `card.expected_sign = -1`（未允许修复步骤同步声明输出符号或校验是否已前置 `-1 *`），最终使 `sign_consistent_after` 全部判为 `False`。
4. **与 3 个已入库因子的反向交叉印证**：核查 W2 全部 3 个成功入库因子，完美印证了上述机制：① `baseline_fixed_v0/inner/r26` 与 `abl_no_react/inner/r2` 的 `expected_sign = -1`，工程师**均未前置 `-1 *`**（直接写 `Mean(Sign(...) * ..., 5)`），结果 Train/Valid 均为负 IC（`-0.0317/-0.0215` 与 `-0.0305/-0.0202`），`sign_consistent = True` 并成功入库；② `abl_no_debate/inner/r18` 虽前置了 `-1 *`，但恰逢该轮 `expected_sign = +1`，与 Train/Valid 正 IC（`+0.0416/+0.0214`）一致而入库！可见只要消除“符号语义双重否定”，W2 已有真实表达能力可直接将至少 `6–7` 个高质量修复因子送入因子库（使 `E1`、`E3d` 不再为空库，外层门控也将随之获得有限配对差样本）。

### 3.3.2 下一代工程改进设计建议（Freeze 后下一迭代路线）

在不破坏当前学术审计公正性（严禁事后重跑或修改 W2 结论）的前提下，针对 W2 暴露出的两处系统瓶颈提出如下下一代架构改进方案：
1. **统一因子符号契约（消除双重否定）**：
   - 方案 A（推荐）：在 DSL 编译与 `Engineer` Prompt 中强制推行**“正方向 Alpha 规范（canonical +1 convention）”**——`Engineer` 一律输出使预期次日收益为正的表达式（若原假设 `expected_sign = -1` 则只加一次 `-1 *` 并将传入 `Evaluator` 的契约统一设为 `+1`），或者禁止 `Engineer` 私自添加 `-1 *`，完全由原始非负/带符号观测值直接交由 `Evaluator` 对齐 `expected_sign`。
   - 方案 B（静态符号剥离检查）：在 `core/dsl.py` 中检查当 `expected_sign == -1` 且表达式顶层为 `-1 * <expr>` 时发出 `sign_convention_warning` 打回工程师自动重试去除冗余负号，并在 `_maybe_repair` 中将 `sign_consistent` 纳入候选保留条件（而非仅比较 `|RankIC_valid|`）。
2. **外层槽位序列化从“整文件 JSON 包裹”改为“原始文本协议或按函数块局部补丁”**：针对 `13/24` 次外层提案触及 `max_tokens=1200` 截断的根因，将外层 `max_tokens` 提升至 `2500–3000`（按 Flash 定价单次额外增量不足 `0.008` 元），或把输出协议改为“先输出紧凑 JSON 元数据（`bottleneck/rationale/prediction`），再用独立分隔符输出完整槽位源码”，从而避免长 Python/Markdown 文本经 JSON 字符串转义后成倍膨胀并触顶截断。
3. **适当扩大外层每代内层采样预算与暖启动（$R \ge 15$）**：在单臂仅有 $R=5$ 轮且入库率约 `1%–2.5%` 时，两臂同时入库 $\ge 1$ 个因子的概率仅约 $1 - (1 - 0.02)^5 \approx 9.6\%$（双侧非空概率不足 $1\%$）。下一代可通过消除符号双重否定（预计将有效入库率提升 2–3 倍）并将每代采样扩展至 $R = 12\text{–}15$（或从轻量级种子库出发），显著缓解外层配对稀疏问题。
