# T03 · 真实诊断工具、指数基准与宏观缓存完成报告

- **任务编号**: T03 (`docs/handoff/tasks/T03_real_tools_and_macro.md`)
- **负责人**: P4（诊断师、ReAct 工具箱与外部宏观数据）
- **完成日期**: 2026-11-16
- **LLM API 费用**: **0.00 元**（0 次真实 LLM 调用；`runs/LEDGER.jsonl` 保持 T02 结束时的 93 笔 / `0.365744` 元未变）
- **配套宏观来源详单**: `docs/handoff/results/T03_macro_sources.md`、`data/macro/macro_manifest.json`
- **运行工件目录**: `runs/t03_tools_sanity/sanity_summary.json`、`runs/t03_mock_react_repair/{trace.jsonl,summary.json}`

---

## 1. 宏观映射核实、`TSF_INC` 更名与离线缓存（详见 `T03_macro_sources.md`）

基于本机 `akshare==1.20.63` 源码与官方发布规则逐项核查并完成一次性拉取（`2026-11-16T21:56:43+08:00`）：

| 序列名 | AkShare 函数 | 日期列 / 值列 | 含义与口径审计 | 单位 | 常规公布日 / 保守整月滞后 | 总行数 / 范围 | 2012–2021 覆盖 | CSV SHA-256（前16位） |
|---|---|---|---|---|---|---|---|---|
| `PMI` | `macro_china_pmi` | `月份` / `制造业-指数` | 国家统计局制造业采购经理指数（荣枯线 50） | `index` | 当月月底 09:30 $\rightarrow$ **`+1M`** | 226 (`2008-01..2026-10`) | **120 / 120 月** | `161e086841cb407f` |
| `M2_YOY` | `macro_china_money_supply_em` | `月份` / `货币和准货币(M2)-同比增长` | 央行 M2 月末余额同比增长率（AkShare `1.20.42` 起由 `macro_china_money_supply` 更名） | `%` | 次月 10–15 日 $\rightarrow$ **`+2M`** | 226 (`2008-01..2026-10`) | **120 / 120 月** | `6b0380d6a9033e1c` |
| `CPI_YOY` | `macro_china_cpi` | `月份` / `全国-同比增长` | 国家统计局全国 CPI 当月同比增长率 | `%` | 次月 9–15 日 $\rightarrow$ **`+2M`** | 226 (`2008-01..2026-10`) | **120 / 120 月** | `8b84a64b22e1a8ee` |
| `TSF_INC` | `macro_china_social_financing` | `月份` / `社会融资规模增量` | 央行/商务部**社会融资规模当月增量（流量水平值，含强 1 月开门红季节性，绝非存量同比！）** | `100m_CNY`（亿元） | 次月 10–15 日 $\rightarrow$ **`+2M`** | 136 (`2015-01..2026-04`) | **84 / 120 月**（`2015-01..2021-12` 连续；上游无 2012–2014） | `0dfa56afcb91b104` |

### 关键修复与保护点
1. **消除 `TSF_YOY` 误标**：原骨架把“社会融资规模增量”（单位：亿元，流量水平）命名为 `TSF_YOY`。现正式更名为 `TSF_INC`，同步更新 `alphagodel/tools/macro_tools.py`（`SERIES = ("PMI", "M2_YOY", "TSF_INC", "CPI_YOY")`）、描述文本、Prompt 及测试；若调用方误传 `"TSF_YOY"`，工具返回显式错误解释并提示改用 `"TSF_INC"`。
2. **紧凑月份 `"YYYYMM"` 解析与原子落盘**：修复了 `pandas 2.3` 下 `pd.to_datetime("202012")` 全变 `NaT` 写出 0 行空 CSV 的隐患；`fetch_macro.py` 对部分失败返回退出码 `2`、全失败返回 `1`，仅在完整通过非空/去重/递增/区间覆盖校验后原子写入 CSV。
3. **避免月中旬发布前视与断网运行**：`M2_YOY`/`CPI_YOY`/`TSF_INC` 在 `M+1` 月中旬才公布，若按 `M+1` 整月对齐会在 `M+1` 上半月偷看未公布数据，现统一采用 `+2M` 保守整月滞后（`PMI` 月底公布采用 `+1M`）。运行时工具仅读本地 CSV，经 `socket.socket` 拦截验证 **0 网络请求**。同时明确披露：公开源不含历史未修订初值（无 Vintage PIT），相关性与中位数分组仅作事后描述，不构成可交易因果证明。

---

## 2. `SH000300` 指数基准替换、多持有期隔离边界与底层探针证据

### 2.1 `SH000300` 替代成分股等权均值
- `ToolContext.from_data` 显式断言 `data.level == AccessLevel.INNER`（传入 `GATE` 或 `FINAL` 立即抛出 `PermissionError`），并通过受保护内核接口 `DataAccess.benchmark_return(seg, benchmark=cfg['data']['benchmark'])` 读取 `SH000300` 日收益，彻底移除旧版成分股等权收益代理。
- 实测核对（`scripts/dev_tools_sanity.py` 与 `tests/test_t03_real_tools.py`）：
  - `factor_train`（`2012-01-04 .. 2019-12-31`）：**1,945 个交易日**，`NaN = 0`，首日 `2012-01-04` 合法利用 `2011-12-30` 历史收盘价计算收益；与 `DataAccess.benchmark_return` 及手工 `SH000300` 收盘价比值最大绝对误差均为 **`0.00e+00`**（$\le 10^{-6}$）；与旧成分股等权均值的日均绝对差为 `0.003246`。
  - `factor_valid`（`2020-01-09 .. 2021-12-31`）：**481 个交易日**，`NaN = 0`，索引与因子有效日期 100% 对齐；参考误差 **`0.00e+00`**（$\le 10^{-6}$）；与旧成分股等权均值的日均绝对差为 `0.002622`。

### 2.2 权限拦截、负 `Ref` 防护与前瞻持有期（$h=1, 5, 10, 20$）边界
- **读前拦截**：对 `meta_valid`、`final_test`、`test_a`、`test_b` 调用 `factor` / `feature` / `fwd_return` / `label` / `benchmark_return` / `library_values` 均在任何底层读取发生前抛出 `PermissionError`（`provider_calls == 0`）。
- **禁止普通路径夹带负 `Ref`**：`ToolContext.fwd_return(h, seg)` 统一走受保护 `DataAccess.forward_return(h, seg)`；若向普通 `ctx.feature(...)` 传入 `Ref($close, -1)` 等前视表达式，静态检查立即拦截抛出 `PermissionError`。
- **多持有期有效掩码与尾部样本计数**（与 T01R `DataAccess.forward_return` 掩码 100% 一致，数值最大差 `0.0`）：

| 区间 | 持有期 $h$ | 有效交易日数（$\ge 30$ 股） | 隔离期截断全空尾日数 | 倒数第 2 日有效股数 | 最末日有效股数 | 边界说明 |
|---|---:|---:|---:|---:|---:|---|
| `factor_train` (`2012-01-04..2019-12-31`, 缓冲上限 `2020-01-08`) | `1` | **1,945** | 0 | `2019-12-30`: **299** | `2019-12-31`: **300** | 完整保留 2 日隔离缓冲，消除旧版末尾全 NaN |
| `factor_train` | `5` | **1,944** | 1 | `2019-12-30`: **299** | `2019-12-31`: **0** | `12-31` 需 $t+6$（即 `2020-01-09` Valid 首日），被严格截断为 NaN |
| `factor_train` | `10` | **1,939** | 6 | `2019-12-30`: **0** | `2019-12-31`: **0** | 末尾 6 日所需退出价越过 `2020-01-08`，保持 NaN |
| `factor_train` | `20` | **1,929** | 16 | `2019-12-30`: **0** | `2019-12-31`: **0** | 末尾 16 日保持 NaN，零跨段读取 |
| `factor_valid` (`2020-01-09..2021-12-31`, 缓冲上限 `2022-01-10`) | `1` | **481** | 0 | `2021-12-30`: **300** | `2021-12-31`: **300** | 完整保留 2 日隔离缓冲 |
| `factor_valid` | `5` | **480** | 1 | `2021-12-30`: **300** | `2021-12-31`: **0** | `12-31` 需 `2022-01-11`（`meta_valid` 首日），严格截断为 NaN |
| `factor_valid` | `10` | **475** | 6 | `2021-12-30`: **0** | `2021-12-31`: **0** | 末尾 6 日保持 NaN |
| `factor_valid` | `20` | **465** | 16 | `2021-12-30`: **0** | `2021-12-31`: **0** | 末尾 16 日保持 NaN |

- **底层 `LocalFeatureProvider.feature` 探针实测**：在清空磁盘与内存缓存后，连续执行全部 8 个工具（含 $h=1,5,10,20$ 及全部 4 条宏观序列），Qlib 底层读取过的最大日历索引对应日期为 **`2022-01-10`**，严格早于 `meta_valid` 起点 **`2022-01-11`**，证明 `Meta-Valid` 与 `Final-Test` 活动段读取次数为 **0**。

---

## 3. 全部 8 个必需工具真实验证、修复点与冷/热耗时表

### 3.1 工具实现加固摘要
- **严格有限 JSON 校验**：`call_tool` 改为 `json.dumps(out, allow_nan=False)`，彻底阻断 Python 默认放行 `NaN`/`Infinity` 伪装成功的漏洞；任何全空或零方差异常输入均返回结构化 `{"error": "..."}`。
- **修复 `ic_by_regime` 预热期 NaN 误归类 Bug**：原实现 `(r.rolling(60).sum() > 0).map({True: "bull", False: "bear"})` 将每段开头 59 个滚动预热 `NaN` 日（`NaN > 0` 为 `False`）静默归入 `"bear"`（两段共误归 118 天！），且 `vol` 模式在 Train/Valid 各自取中位数存在 Valid 阈值前视。现已显式掩码剔除预热 `NaN` 日，且 `vol` 统一使用 `Factor-Train` 历史波动率中位数作为阈值。
- **流动性与成本模型边界**：`ic_by_liquidity` 明确基于 `Mean($amount, 20)` 成交额分桶（不冒称流通换手率）；`cost_adjusted_ls` 明确标注为等权 `Q5-Q1` 线性换手代理（不冒称完整 A 股 Qlib 可成交回测）；`rolling_ic_trend` 保留重叠窗口放大 $|t|$ 的提示；可选 `ic_by_industry` 保留注册并在描述中注明未安装 CSMAR 映射、提示勿调用。
- **跨步 Memo 复用**：`ToolContext` 缓存因子、特征、前瞻收益、基准收益及逐日 `daily_rank_ic`，并提供有界（128 项 FIFO、含数据源与预处理指纹）跨实例共享缓存。

### 3.2 8 工具真实数值、样本量与四级耗时表（基准因子 `rev_5d`：`-1 * ($close / Ref($close, 5) - 1)`，5 因子参考库）

运行命令：`.venv/bin/python scripts/dev_tools_sanity.py --cold-bench`（Apple Silicon, Python 3.11, `kernels=1`, 峰值内存 **Peak RSS = 847.69 MB**）：

| 工具名 | 状态 | 关键真实结果摘要（`rev_5d`） | 有效样本计数 | 单工具独立冷启动 | 8工具顺序冷扫 | 磁盘热命中 | Memo 内存热命中 |
|---|:---:|---|---|---:|---:|---:|---:|
| `ic_by_year` | ✅ OK | `2012:+0.0455 .. 2016:+0.0558 .. 2020:+0.0185, 2021:+0.0238` | `2,426` 交易日（10 年） | 5.052 s | 5.007 s | 0.2051 s | **0.0003 s** |
| `rolling_ic_trend` | ✅ OK | `slope_per_year=-0.00585`, `t_indicative=-5.29`（重叠窗口仅描述） | `2,426` 日 / `2,307` 滚动窗 | 5.002 s | **0.0004 s** | 0.2061 s | **0.0002 s** |
| `ic_horizon_curve` | ✅ OK | `1d:+0.0212, 5d:+0.0145, 10d:+0.0024, 20d:-0.0023` | `481 / 480 / 475 / 465` 日 | 4.338 s | 2.660 s | 0.1150 s | **0.0002 s** |
| `ic_by_regime` | ✅ OK | `SH000300` `bull:+0.0377` vs `bear:+0.0429`（`vol`: 高波 `+0.0445` / 低波 `+0.0329`） | `2,308` 日（`bull:1333, bear:975`） | 5.001 s | **0.0040 s** | 0.2056 s | **0.0007 s** |
| `ic_by_liquidity` | ✅ OK | `Mean($amount,20)` `Q1:+0.0250, Q2:+0.0155, Q3:+0.0252, Q4:+0.0291, Q5:+0.0178` | 每桶各 `481` 日 | 2.767 s | 1.130 s | **0.2542 s**（最慢项） | 0.2313 s |
| `crowding` | ✅ OK | Top1 `lib_mom20` (`-0.439`), `lib_amt_ratio` (`-0.337`), `max_abs_corr=0.4388`；**同表达式自检 `corr=1.000`** | `5` 库因子 / `481` 日 | 6.060 s | 5.019 s | 0.1749 s | 0.1044 s |
| `cost_adjusted_ls` | ✅ OK | `gross=+0.0854`, `net_est=-0.1638` (20bps), `autocorr_1d=0.753`, `turnover=0.247` | `481` 日 | 1.781 s | 0.167 s | 0.1844 s | 0.1922 s |
| `macro_ic_link` | ✅ OK | `PMI(+1M)`: `r=+0.012` (120月)；`M2_YOY(+2M)`: `r=+0.370` (120月)；`TSF_INC(+2M)`: `r=-0.088` (82月)；`CPI_YOY(+2M)`: `r=-0.034` (120月) | `120` 月（`TSF_INC` 为 `82` 月） | 4.966 s | **0.0030 s** | 0.2063 s | **0.0023 s** |
| **8 工具合计** | **8/8 OK** | 无异常捕获伪装、全部有限 JSON、朴素参考误差 $\le 10^{-4}$ | — | — | **13.991 s** | **1.5516 s** | **0.5316 s** |

- **Memo 复用计数实证**：首轮跑完 8 个工具 `ctx.stats = {'provider_calls': 8, 'fwd_calls': 5, 'bench_calls': 2, 'memo_hits': 15}`；在同一 `ToolContext` 上再跑全部 8 个工具，`ctx.stats = {'provider_calls': 8, 'fwd_calls': 5, 'bench_calls': 2, 'memo_hits': 40}`——**底层重复读取为 0 次**，单次 3 步 ReAct 的工具端总开销在磁盘缓存命中后仅约 **0.2–0.5 秒**，完全消除 R01 对“诊断每步全量重读拖慢 10h 整场运行”的担忧。
- 其余三个经典因子（`low_vol_20d`、`abn_vol_5_60`、`close_vs_vwap`）的完整 8 工具 + 4 宏观序列真实输出矩阵已完整保存在 `runs/t03_tools_sanity/sanity_summary.json`。

---

## 4. Mock 驱动真实工具 ReAct $\rightarrow$ `repair_policy` $\rightarrow$ 真实复评轨迹

> **学术诚实声明**：以下 3 条闭环由确定性 `MockBackend` 驱动（**0 LLM API 调用、0.00 元**），旨在严格验收“多工具真实调用 $\rightarrow$ 真实观测数值写入证据 $\rightarrow$ `repair_policy` 生成 AST 安全修复提示 $\rightarrow$ `Engineer` 校验 $\rightarrow$ 真实 Qlib CSI300 `Factor-Train/Valid` 复评”的数据流与工程正确性，**不冒称为真实 LLM 的自主科学发现**。全部原始轨迹与缓存位于 `runs/t03_mock_react_repair/{trace.jsonl,summary.json}`。

| 轨迹编号 | 初始因子表达式 | ReAct 真实调用工具序列 | 判定 `decay_type` 与真实观测证据摘要 | 固定修复后表达式（AST depth $\le 6$） | 修复前 Train / Valid RankIC (Valid IR, autocorr, max_corr) | 修复后 Train / Valid RankIC (Valid IR, autocorr, max_corr) | 准入结果（`.02/.10` 政策） |
|---|---|---|---|---|---|---|---|
| `case1_vwap_turnover_smoothing` | `($close - $vwap) / $vwap` (`sign=-1`) | `ic_by_year` $\rightarrow$ `ic_horizon_curve` $\rightarrow$ `cost_adjusted_ls` | `turnover_cost`：`2020=-0.0083, 2021=-0.0200`；`1d=-0.0142, 5d=-0.0095`；`autocorr_1d=-0.049, turnover=1.049, net_est=-1.214` | `Mean(($close - $vwap) / $vwap, 5)` (`depth=3`) | `-0.0325` / **`-0.0142`** (`-0.0895`, `-0.0487`, `0.0954`) | `-0.0397` / **`-0.0176`** (`-0.1198`, **`+0.7446`**, `0.2121`) | Valid $|RankIC|$ 提升 +23.9%，IR 跨过 `0.10`，但 `0.0176 < 0.02` 如实拒收（`admit=False`） |
| `case2_abn_vol_regime_interaction` | `-1 * Mean($volume, 5) / (Mean($volume, 60) + 1e-12)` (`sign=+1`) | `ic_by_regime(vol)` $\rightarrow$ `macro_ic_link(PMI)` $\rightarrow$ `ic_by_liquidity` | `regime`：`SH000300` `high_vol=+0.0181 (1180d)` vs `low_vol=+0.0121 (1208d)`；`PMI corr=-0.009 (120m)`（明确事后描述非因果）；`Q1=+0.0156, Q5=+0.0153` | `-1 * (Mean($amount, 5) / (Mean($amount, 60) + 1e-12)) * Std($close / Ref($close, 1), 20)` (`depth=5`) | `+0.0157` / **`+0.0119`** (`+0.0808`, `0.9464`, `0.7313`) | `+0.0223` / **`+0.0186`** (`+0.0908`, `0.9725`, `0.8265`) | Valid $|RankIC|$ 提升 +56.3%，仍 `< 0.02` 如实拒收（`admit=False`） |
| `case3_low_vol_crowding_unsuccessful_control` | `-1 * Std($close / Ref($close, 1) - 1, 20)` (`sign=+1`) | `crowding` $\rightarrow$ `rolling_ic_trend` | `crowding`：`lib_range20 corr=-0.915`, `max_abs_corr=0.9154`（超内核硬上界 `0.90`）；`slope=-0.00021 (t=-0.13)` | `-1 * Std(($high - $low) / ($close + 1e-12), 20)` (`depth=4`) | `+0.0154` / **`+0.0165`** (`+0.0729`, `0.9836`, **`0.9154`**) | `+0.0231` / **`+0.0179`** (`+0.0897`, `0.9744`, **`0.8306`**) | 最大相关由 `0.9154` 降至 `0.8306`，但仍 `> 0.70` 且 $|RankIC| < 0.02`，保留未通过样本（`admit=False`） |

---

## 5. 向 P3 与 P1 同步的接口契约及集成事项

### 5.1 给 P3（`inner_loop.py` / 诊断消费方）的明确契约
1. **ReAct 单步与最终输出 JSON 结构**（`Diagnostician.diagnose` 返回 `schemas.Diagnosis`，公共签名未变）：
   - 工具调用步：`{"thought": str, "action": str, "action_input": dict}`（若模型将 `action_input` 编码为 JSON 字符串，`Diagnostician` 自动反序列化；`max_steps=0` 时单步直接强制输出 `{"final": ...}`，节省 1 次无效调用并保证 `user/assistant` 严格交替）。
   - 最终诊断步：`{"final": {"decay_type": Literal[...], "evidence": list[dict], "narrative": str, "fix_suggestion": str}}`，转换后 `Diagnosis.evidence` 末尾固定追加 `{"_tool_trace": [<实际调用的工具名列表>]}`。
2. **工具统一错误格式**：
   - 所有异常、参数错误、缺失缓存或不可用可选工具均不抛未捕获异常，统一返回严格可 JSON 序列化的 `{"error": "<原因说明>"}`（未知工具额外附带 `"available": [...]`）。
3. **宏观工具可用序列列表**：
   - `alphagodel.tools.macro_tools.SERIES = ("PMI", "M2_YOY", "TSF_INC", "CPI_YOY")`（原 `"TSF_YOY"` 已更名为 `"TSF_INC"`）。
4. **回放缓存提示（重要）**：
   - P3 在 T02 中录制的 `runs/t02_real_inner_v4/llm_cache.jsonl` 生成于 T03 合入之前；由于 T03 按任务书更新了 `genomes/v0/prompts/diagnostician.md`、`describe_tools()`（`TSF_INC`）及 `ToolContext`（`SH000300` 指数基准与 2 日隔离缓冲标签），Round 0 诊断师的 prompt 哈希与工具观测数值已升级为修正后口径。正式冻结 `v0` 哈希时应以 P1 合入 T01R + T02 + T03 后的完整目录树为准。

### 5.2 给 P1（串行集成、`HANDOFF.md`、`02_architecture.md`、`MANIFEST.sha256.json`）的清单
1. **架构文档补充建议（`docs/design/02_architecture.md` §3.4）**：
   - 将 `macro_ic_link` 的序列说明同步为 `series in ["PMI", "M2_YOY", "TSF_INC", "CPI_YOY"]`（注明 `TSF_INC` 为社融当月增量（亿元），`PMI` 滞后 `+1` 月，其余三项保守滞后 `+2` 月）。
2. **内核哈希清单重建**：
   - 本任务在允许范围内修改了受保护目录下的 `alphagodel/agents/diagnostician.py` 与 `alphagodel/tools/{__init__,context,ic_tools,regime_tools,cross_section_tools,crowding_tools,cost_tools,macro_tools}.py`。请在所有并行任务静止后执行 `.venv/bin/python scripts/build_manifest.py`，使 `verify(Path("alphagodel/core/MANIFEST.sha256.json")) == []`。
3. **测试结果**：
   - `.venv/bin/python -m pytest tests/test_tools.py tests/test_t03_real_tools.py tests/test_macro_cache.py -q` $\rightarrow$ **`26 passed in 22.78s`**
   - `.venv/bin/python -m pytest -q` $\rightarrow$ **`138 passed in 34.20s`**（0 失败、0 跳过、0 排除、0 LLM 费用、0 受限区间计算）

---

## 6. 本任务修改与新增文件清单（严格遵守 T03 写入边界）

- 修改：`alphagodel/tools/{__init__.py,context.py,ic_tools.py,regime_tools.py,cross_section_tools.py,crowding_tools.py,cost_tools.py,macro_tools.py}`
- 修改：`alphagodel/agents/diagnostician.py`
- 修改：`genomes/v0/prompts/diagnostician.md`、`genomes/v0/policies/repair_policy.py`
- 修改：`scripts/fetch_macro.py`、`tests/test_tools.py`
- 新增：`scripts/dev_tools_sanity.py`、`tests/test_macro_cache.py`、`tests/test_t03_real_tools.py`
- 新增缓存与元数据：`data/macro/{PMI,M2_YOY,CPI_YOY,TSF_INC}.csv`（`.gitignore` 忽略）、`data/macro/macro_manifest.json`
- 新增交付文档与运行工件：`docs/handoff/results/T03_result.md`、`docs/handoff/results/T03_macro_sources.md`、`runs/t03_tools_sanity/`、`runs/t03_mock_react_repair/`
