# T01R · 修复标签缓冲、评估隔离与回测口径完成报告

- **任务编号**: T01R (`docs/handoff/tasks/T01R_eval_isolation_repairs.md`)
- **负责人**: P2（数据与评估工程）
- **完成日期**: 2026-11-16
- **LLM API 费用**: 0.00 元（0 paid tokens / 0 paid calls）
- **交付目标**: 全面解决 R01 独立技术审查（`docs/handoff/reviews/R01_T01_review.md`）中的所有阻断项（Blocker）与重要缺陷（Major），提供可独立复现的闭环证据。

---

## 1. R01 审查问题逐项关闭证据

### 1.1 R01-01 (Blocker): 分离普通因子读取与内核标签隔离期缓冲
- **问题根因**: 原 `_causal_qlib_query` 全局将 Qlib `LocalExpressionProvider.expression` 的右窗口截断到 `end_index`（`rght_etd = 0`）。虽然成功阻断了普通因子前视泄漏，但当内核调用 `DataAccess.label` 加载 `Ref($close, -2) / Ref($close, -1) - 1` 时，导致 Train 末尾两日（`2019-12-30`, `2019-12-31`）和 Valid 末尾两日（`2021-12-30`, `2021-12-31`）由于缺少 $T+1$ 和 $T+2$ 的未来收盘价而全变为 NaN（有效标签数 0 个）。
- **修复方案**:
  1. 在 `alphagodel/core/data.py` 中新增 `DataAccess.forward_return(h: int, segment: str, market: Optional[str] = None) -> pd.Series`。
  2. 计算严格受界的隔离期缓冲上限 `buffer_end`：为下一活动区间开始前一个交易日（Train 缓冲上限为 `2020-01-08`，Valid 缓冲上限为 `2022-01-10`）。普通因子依然只能读取到 `min(end, max_visible_date)`，绝不扩展；仅内核受信任的 `forward_return` 允许读取至 `buffer_end`。
  3. 通过 `D.features(inst_list, ["$close"], ...)` 获取区间内出现过的全量股票收盘价并转为宽表，在 Python 端精确执行 `p_entry = wide.shift(-1)` 与 `p_exit = wide.shift(-(h + 1))`，计算 `(p_exit / p_entry - 1.0)`，最后对齐并重索引至原区间的精确 MultiIndex `(datetime, instrument)`。
  4. 任何持有期超出允许缓冲的样本（例如 $h=20$ 在 Train 尾部，所需未来价格超过 `2020-01-08`）自然产生 NaN，绝不跨入后续活动区间（`2020-01-09`）。
  5. `DataAccess.label(segment)` 改为直接委托调用 `self.forward_return(1, segment)`。
- **验证证据**:
  - `tests/test_review_regressions.py::test_r01_01_label_tail_non_nan_and_numerical_accuracy`：
    - `factor_train` 末两日有效标签数：`2019-12-30` 为 299 个，`2019-12-31` 为 300 个（修复前为 0 个）。
    - `factor_valid` 末两日有效标签数：`2021-12-30` 为 300 个，`2021-12-31` 为 300 个（修复前为 0 个）。
    - 数值精度验证：以 `SH600519` 在 `2019-12-31` 为例，标签值 `-0.04552239` 与隔离期价格 `p(2020-01-03) / p(2020-01-02) - 1` 完全相等（误差 $\le 10^{-6}$）。
  - `tests/test_review_regressions.py::test_r01_01_forward_return_bounded_at_embargo`：
    - $h=20$ 时，Train 尾部 `2019-12-10 .. 2019-12-31` 共 15 个交易日有效样本数均为 0（100% NaN），证实未来数据严格止步于 `2020-01-08`，绝不跨入 `factor_valid`（`2020-01-09`）。
  - 动态因果检验对照：`tests/test_qlib_smoke.py::test_dynamic_causality_clean_vs_lookahead` 证实干净反转因子通过，前视表达式被精准检出拒绝。

### 1.2 R01-02 (Blocker): 消除测试与开发中的受限计算
- **问题根因**: `tests/test_qlib_smoke.py:89–107` 中的 `test_meta_scorer_structure_only` 使用真实配置和 `DataAccess(c, AccessLevel.GATE)` 调用 `scorer.score(exprs)`，直接在磁盘加载了真实 `meta_valid`（2022–2023）数据并计算了真实 Composite RankIC，违反了“严禁在开发与测试期读取或计算受限区间表现”的铁律。
- **修复方案**:
  - 重构 `tests/test_qlib_smoke.py::test_meta_scorer_structure_only`，使用合成测试双重桩（`SyntheticGateDataAccess`）。
  - 拦截 `load(exprs, segment)` 与 `label(segment)`，监视 `requested_segments == ["factor_train", "meta_valid"]` 路由契约，返回基于 `alphagodel.synthetic.synthetic_series` 的确定性伪随机面板。
  - 验证 `MetaScorer.score` 返回值类型（`Tuple[pd.Series, float]`）、索引名称（`datetime`）和长度，不读取任何真实 `meta_valid` 磁盘文件，不计算任何真实 Meta 表现指标。
- **验证证据**:
  - 运行 `.venv/bin/python -m pytest -q`：**98 passed in 13.27s**（0 deselected, 0 failures）。
  - 运行 `.venv/bin/python -m pytest -m qlib -q`：**16 passed, 82 deselected in 13.06s**。
  - 整个测试集运行期间，真实 `cn_data` 仅被用于 `INNER` 级别（Train/Valid）查询、日历检索和权限拒绝测试，无任何真实 `meta_valid` 或 `final_test` 数据被读入或计算。

### 1.3 R01-03 (Blocker): 收口 Alpha158 开发入口与文档命令
- **问题根因**: `scripts/01_baseline_alpha158.py` 默认 `--eval-segment meta_valid`，且参数允许传入 `final_test`，直接绕过门控锁箱训练 LightGBM 并生成受限评估文件；`README.md` 与历史日志中存在提示开发者提前运行 Meta 基线的命令。
- **修复方案**:
  1. 将 `01_baseline_alpha158.py` 的 `--eval-segment` 默认值修改为 `factor_valid`。
  2. 在脚本开头、任何 Qlib 初始化、Handler 构造或数据读取之前加入强行断言：若 `--eval-segment != "factor_valid"`，立即抛出 `PermissionError` 并退出。
  3. 更新脚本帮助文档及 `README.md:63`，撤下所有提前运行受限区间的命令，统一改为 `--eval-segment factor_valid`。
- **验证证据**:
  - `tests/test_review_regressions.py::test_r01_03_alpha158_cli_blocks_restricted_segments`：
    - 分别传入 `meta_valid`、`final_test`、`test_a`、`test_b`，全部在进程启动瞬间触发 `PermissionError: Development CLI strictly permits --eval-segment factor_valid`，进程以非零状态码退出，未初始化 Qlib 或读取数据。
  - 执行 `.venv/bin/python scripts/01_baseline_alpha158.py --eval-segment factor_valid`：成功训练 LightGBM 并完成回测，输出保存于 `runs/baseline_alpha158/pred_factor_valid.parquet` 与 `report_factor_valid.csv`，未生成任何受限区间文件。

### 1.4 R01-06 (Major): 修正涨跌停输入口径与回测除权断崖
- **问题根因**: 原 `alphagodel/core/backtest.py::exchange_kwargs` 直接向 Qlib `Exchange` 传递浮点数 `limit_threshold: 0.095`。Qlib 内部在浮点阈值模式下使用未复权原始价格变动 `$change = raw_close_t / raw_close_{t-1} - 1`。在除权除息日（如 `SH600519` 在 `2014-06-25`，每 10 股送 1 股红股加分红），未复权收盘价机械下跳导致 `$change = -0.130464`，被 Qlib 错误标记为跌停（`limit_sell = True`），导致正常交易日被锁仓无法卖出；Valid 区间存在 66 个类似的价格变动分歧股票日。
- **修复方案**:
  1. 在 `core/backtest.py::exchange_kwargs` 中，将数值型阈值 `th` 转换为 Qlib 原生支持的表达式元组：
     `("Gt(($close/Ref($close, 1)) - 1, th)", "Lt(($close/Ref($close, 1)) - 1, -th)")`。
  2. 基于后复权连续收盘价判定价格变动，使送转股除权日真实平滑收益（`-1.72%`）判定为正常交易（`limit_sell = False`）。
  3. 保留真实跌停（`SH600010` 在 2020-02-03 COVID 开盘暴跌，判断为 `limit_sell = True`）、真实涨停（`SH600015` 在 2020-07-06 暴涨，判断为 `limit_buy = True`）和停牌锁定（`$close.isna()` 时买卖双向锁定）。
  4. 保持回测股票池为回测区间内所有信号股票的并集（`codes`），防止用当前静态成分股过滤导致的幸存者偏差。
- **验证证据**:
  - `tests/test_backtest.py::test_dividend_jump_not_locked_limit_down` 与 `tests/test_review_regressions.py::test_r01_06_dividend_jump_not_locked`：
    - `SH600519` 在 `2014-06-25`：`limit_sell == False`, `limit_buy == False`（断言通过）。
  - `tests/test_backtest.py::test_true_limit_up_down_and_suspension` 与 `tests/test_review_regressions.py::test_r01_06_true_limit_moves`：
    - `SH600010` 在 `2020-02-03`：`limit_sell == True`（断言通过）。
    - `SH600015` 在 `2020-07-06`：`limit_buy == True`（断言通过）。

### 1.5 R01-07 (Major): 缓存身份、配置快照与数据源指纹
- **问题根因**: 原 `Evaluator` 内存缓存仅使用 `(expr, seg)` 作为键，修改预处理参数（如 `zscore: False` 或 `winsorize: none`）后同一实例命中旧缓存；`DataAccess.load_range` 磁盘缓存使用版本 `"v2"` 且未包含 `provider_uri` 与数据快照哈希，易命中旧版损坏数据。
- **修复方案**:
  1. `core/evaluator.py::factor_values`：将预处理指纹纳入缓存键：
     `key = (expr, seg, (self.data.market, winsorize, mad_k, zscore))`。
  2. `core/data.py`：升级磁盘缓存版本至 `"v3"`，缓存键包含 `["v3", sorted(exprs), start, end, mkt, provider_uri, snapshot_id]`；前瞻收益键包含 `["v3_fwd", h, segment, start, end, buffer_end, mkt, provider_uri, snapshot_id]`。
  3. 引入基于 `calendars/day.txt` 的 SHA-256 数据快照指纹（`941cdb775ed173b1`），数据源变动立即导致旧缓存失效。
- **验证证据**:
  - `tests/test_evaluator.py::test_evaluator_memory_cache_invalidation` 与 `tests/test_review_regressions.py::test_r01_07_evaluator_cache_invalidated_on_preprocess_change`：
    - 修改 `zscore = False`，立即触发重新计算，新旧 Series 不相等（断言通过）。
  - `tests/test_evaluator.py::test_evaluator_fifo_cache_bounded`：
    - 压测 200 个不同表达式，缓存容量严格维持在 128 条上限，FIFO 淘汰早于 `expr_72` 的旧缓存项。
  - `tests/test_review_regressions.py::test_r01_07_disk_cache_key_includes_provider_and_snapshot`：
    - 数据快照或 `provider_uri` 变动生成完全不同的缓存键。

### 1.6 R01-08 (Major): 数据审计与三层披露
- **问题根因**: 原 `README.md` 与 `00_check_data.py` 缺乏对首日复权归一、多股 OHLC/VWAP 同尺度、金额恒等式与双基准全期完整性的自动化验证，且直接把 APFS 文件系统的解压时间戳（2026-10-04）断言为上游官方发布日期。
- **修复方案**:
  1. 在 `scripts/00_check_data.py` 中建立 4 个专用审计模块，全面覆盖历史代表股与基准。
  2. 在 `README.md` 与 `data/README.md` 中建立规范的三层数据披露（实测验证 / 格式推断 / 未知上游）。
- **验证证据**:
  - 运行 `.venv/bin/python scripts/00_check_data.py`：
    - 模块 1：`SH600000`, `SH600519`, `SZ000001`, `SZ000002`, `SZ300750` 首日收盘价均为 `1.000000`（验证通过）。
    - 模块 2：`low <= vwap <= high` 达标率 `100.00%`，`low <= min(O,C) & high >= max(O,C)` 达标率 `100.00%`；`adjclose / close` 在各股票上标准差为 `1.19e-06` 至 `2.07e-05`（验证通过）。
    - 模块 3：10,392 个有效交易行中，`amount / (vwap * volume)` 中位数为 `0.1000000015`，偏离 0.1 的最大误差为 `2.24e-08`（验证通过）。
    - 模块 4：`SH000300` 与 `SH000905` 在 2012–2026 年（3,581 个交易日）内均具备 100% 完整覆盖，无任何 NaN（验证通过）。

---

## 2. 修复后基准与回测指标

### 2.1 Sanity 四因子指标（标签缓冲修复后）
运行 `.venv/bin/python scripts/dev_eval_sanity.py --cold-bench`：

| 因子 ID | 经济学假说 | Train RankIC | Train RankICIR | Valid RankIC | Valid RankICIR | 1日自相关 | 与5库最大相关 | 因果检验 | 符号一致 |
|---|---|---:|---:|---:|---:|---:|---:|:---:|:---:|
| `rev_5d` | 5日收益反转 | +0.0429 | +0.2257 | +0.0212 | +0.1163 | 0.7528 | 0.4388 | PASS | PASS |
| `low_vol_20d` | 20日低波动率 | +0.0154 | +0.0690 | +0.0165 | +0.0729 | 0.9836 | 0.9154 | PASS | PASS |
| `abn_vol_5_60` | 5d/60d 异常放量 | +0.0157 | +0.1001 | +0.0119 | +0.0808 | 0.9464 | 0.7313 | PASS | PASS |
| `close_vs_vwap` | 收盘价相对VWAP | -0.0325 | -0.1988 | -0.0142 | -0.0895 | -0.0487 | 0.0954 | PASS | PASS |

> **注**: 指标为日频未年化数值；年化参考系数约为 $\sqrt{252} \approx 15.87$。

### 2.2 LightGBM 4-Factor 合成模型（Factor-Valid）
- `best_iteration`: 15
- `train_time`: 0.66s
- `Valid_RankIC`: +0.0179
- `Valid_RankICIR`: +0.1414

### 2.3 Factor-Valid 回测结果（2020-01-09 .. 2021-12-31, 481 交易日）

| 回测指标 | `rev_5d` 单因子策略 (修复除权跌停后) | Alpha158 + LightGBM 基线策略 |
|---|---:|---:|
| **超额年化收益率 (Excess Ann Return)** | **+4.93%** (`+0.049262`) | **+15.76%** (`+0.157604`) |
| **信息比率 (Information Ratio)** | **0.4308** | **1.5238** |
| **超额最大回撤 (Excess Max DD)** | **-14.95%** (`-0.149508`) | **-4.65%** (`-0.046525`) |
| **策略年化收益率 (Ann Return)** | **+16.06%** (`+0.160645`) | **+26.90%** (`+0.268988`) |
| **夏普比率 (Sharpe Ratio)** | **0.6850** | **1.1094** |
| **策略最大回撤 (Max DD)** | **-20.95%** (`-0.209549`) | **-18.43%** (`-0.184310`) |
| **年化换手率 (Ann Turnover)** | **49.76 倍/年** | **50.63 倍/年** |
| **相对基准胜率 (Win Rate vs Bench)** | **50.52%** | **53.22%** |

---

## 3. 运行耗时与内存开销

运行环境: Apple Silicon (Darwin), Python 3.11, pyqlib 0.9.7:

| 测试 / 任务项目 | 目标要求 | 实测数据 | 结论 |
|---|---|---|:---:|
| `dev_eval_sanity.py` 冷端到端启动耗时 | $< 30$ 秒 | **24.99 秒** | ✅ PASS |
| `dev_eval_sanity.py` 内存热命中耗时 | $< 10$ 秒 | **0.3376 秒** | ✅ PASS |
| 进程峰值物理内存占用 (Peak RSS) | 记录披露 | **897.70 MB** | ✅ 内存受控 |
| 全套自动化单元测试（`.venv/bin/python -m pytest -q`） | 全部通过，0 排除 | **98 passed in 13.27s** | ✅ PASS |
| Qlib 真实数据冒烟（`.venv/bin/python -m pytest -m qlib -q`） | 全部通过，无受限计算 | **16 passed in 13.06s** | ✅ PASS |

---

## 4. 向 P4 提供的可信数据接口说明

为支持 P4（诊断工具箱与外部宏观接入），P2 在 `alphagodel/core/data.py::DataAccess` 中实现了以下三个标准接口，P4 的 `ToolContext` 可直接调用，**严禁在工具内绕过 DataAccess 或自行拼装负 Ref 表达式**：

### 4.1 `DataAccess.forward_return(h: int, segment: str, market: Optional[str] = None) -> pd.Series`
- **功能**: 计算 $t+1$ 收盘至 $t+h+1$ 收盘的前瞻持有收益率（对应表达式 $\frac{\text{close}_{t+h+1}}{\text{close}_{t+1}} - 1$）。
- **参数**:
  - `h`: 正整数持有期（$h \ge 1$，如 1, 5, 10, 20）。若 $h < 1$，抛出 `ValueError`。
  - `segment`: 目标区间（`"factor_train"`, `"factor_valid"`）。受到当前 `AccessLevel` 校验，未授权区间抛出 `SegmentPermissionError`。
  - `market`: 股票池代码（默认 `csi300`）。
- **行为特性**:
  - 自动加载区间边界至隔离期缓冲上限的价格，确保区间尾部合法标签完整。
  - 对于超出隔离期缓冲边界的未来样本（例如 $h=20$ 在末尾），计算结果自动置为 `np.nan`，绝不跨入下一活动区间。
  - 返回索引严格对齐至该区间成分股 MultiIndex `(datetime, instrument)`，数据类型为 `float32`。

### 4.2 `DataAccess.label(segment: str, market: Optional[str] = None) -> pd.Series`
- **功能**: 获取基准训练/验证标签，完全等价于 `forward_return(1, segment, market)`。
- **返回**: 索引为 `(datetime, instrument)` 的 `pd.Series`，末端交易日具备完整真实价格收益，无整日全 NaN 截断。

### 4.3 `DataAccess.benchmark_return(segment: str, benchmark: Optional[str] = None) -> pd.Series`
- **功能**: 获取指定基准指数（默认为 `configs/base.yaml` 中的 `SH000300`）的日度连续真实收益率 $\frac{\text{close}_t}{\text{close}_{t-1}} - 1$。
- **参数**:
  - `segment`: 目标区间（`"factor_train"`, `"factor_valid"`）。未授权区间抛出 `SegmentPermissionError`。
  - `benchmark`: 具名指数代码（如 `"SH000300"`, `"SH000905"`）。
- **返回**: 1D `pd.Series`，索引为 `datetime`，数据类型为 `float32`，完全取代此前使用截面股票收益均值作为指数代理的临时方案。

---

## 5. 遗留事项与工程说明

1. **单线程约束**: `alphagodel/core/data.py` 中的 `_causal_qlib_query` 采用进程内临时替换 `LocalExpressionProvider.expression` 的机制。在 `configs/base.yaml` 的 `kernels: 1`（单进程单线程）下完全安全。若后续外层引入多进程并行，各进程内存独立亦无并发冲突；但在多线程模型下需注意线程安全。
2. **简化涨跌停制度**: 当前根据 `base.yaml` 的配置，保留了统一的 $\pm 9.5\%$ 主板涨跌停经验阈值。虽然已完全消除除权跳空对涨跌停判定的误报，但未对创业板/科创板（$\pm 20\%$）及 ST 股票（$\pm 5\%$）进行细分市场微观结构制度建模。该简化符合当前阶段工程边界。
3. **P1 串行集成交接**:
   - 本任务（T01R）严格遵循只写自己文件的约定，未触碰 `configs/*.yaml`, `schemas.py`, `HANDOFF.md`, `MANIFEST.sha256.json`, `REGISTRY.md`。
   - 所有单元测试通过，离线覆盖完整。
   - 请 P1 在串行集成窗口合并本报告事实，更新 `HANDOFF.md` 并运行 `python scripts/build_manifest.py` 重建内核清单哈希。
