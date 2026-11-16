# T01R · 修复标签缓冲、评估隔离与回测口径

> 负责人 P2，P1 集成验收；预计 1–1.5 人日，目标 11/17 完成主要修复；LLM API 预算 0 元。与 T02/P3、T03/P4 并行开发，真实消费者验收在本任务通过后进行。

## 背景

你在 `/Users/htz/Desktop/Code/AlphaGodel` 工作。这是 5 人《量化金融与深度学习》课程项目，方向三 RSI，目标 80–90 为底线、冲击 90+，M1=2026-11-22，冻结=12-01 晚，汇报约 12-06，总 LLM 预算 50 元。本任务不调用任何 LLM。

HEAD aaac37e 的 T01 全套测试 83 passed，但 R01 独立审查判为不通过：`_causal_qlib_query` 同时截断标签，使 Train/Valid 最后两个交易日标签全 NaN；新增结构测试实际计算 Meta-Valid；基线脚本默认 meta_valid、可无锁读取 Final；未复权 `$change` 会把除权跳空误判涨跌停。先修可信实验地基，再让团队花钱运行。

## 必读（顺序）

1. `AGENTS.md`、完整 `docs/handoff/HANDOFF.md`。
2. `docs/handoff/reviews/R01_T01_review.md`，重点 B1/B3/B4/B5/B7、问题 R01-01/02/03/06/07/08/09/10。
3. `docs/design/01_overview.md` §4/§6、完整 `02_architecture.md`、`03_experiments.md`、`04_plan.md`。
4. `core/data.py/evaluator.py/causality.py/composite.py/backtest.py`、`scripts/00_check_data.py/01_baseline_alpha158.py/dev_eval_sanity.py`、`tests/test_qlib_smoke.py`、base 配置。
5. 本地 Qlib 0.9.7 的 `LocalExpressionProvider.expression`、`Ref` 和 Exchange `_update_limit` 实现；以实际源码为依据。

## 写入范围与并行约定

仅允许编辑：

- `alphagodel/core/data.py`、`evaluator.py`、`causality.py`、`backtest.py`、`composite.py`。
- `scripts/00_check_data.py`、`scripts/01_baseline_alpha158.py`、`scripts/dev_eval_sanity.py`。
- `tests/test_qlib_smoke.py`、`tests/test_evaluator.py`（若不存在可新建）、`tests/test_review_regressions.py`、`tests/test_data_split.py`、`tests/test_backtest.py`（若不存在可新建）。
- `README.md`、`data/README.md`、`docs/design/02_architecture.md`。
- `docs/handoff/results/T01R_result.md`；运行输出只到独立 `runs/t01r_*` 或 `/tmp`。

不要改配置、schemas、其他 Agent、tools、genomes、meta、其他任务的测试/文档/REGISTRY。需要额外范围先把具体差异写到结果文件供 P1 分配，不静默越界。先公布准备新增的可信 forward-return 接口给 P4，建议 `DataAccess.forward_return(h, segment)->Series`，与现有 label 的返回索引一致；若采用其它等价接口，先同步调用方式与边界，不能两人各猜一个版本。

HANDOFF 与 MANIFEST 是共享集成文件：并行期间只写自己的结果文件；P1 暂停所有写入后串行汇总 HANDOFF 与架构补充、重建清单和验证。这是完成条件，不能以并行例外省略 AGENTS 的交接。

## 任务

### 1. 先消除测试中的受限计算

在第一次全套测试前先静态检查 `test_meta_scorer_structure_only`。未修之前基线测试用：

```bash
.venv/bin/python -m pytest -q --deselect tests/test_qlib_smoke.py::test_meta_scorer_structure_only
```

预期现状 82 passed、1 deselected。把 MetaScorer 输出契约改为假 provider/合成数据测试，可监视 segment 参数、返回索引与类型，不能读取真实 Meta 原始值或计算其 IC。真实 qlib 测试只做 INNER、日历和权限拒绝。后续恢复无排除的 `pytest -q` 和 `pytest -m qlib -q`，且追踪确认没有真实受限读取。

### 2. 分离因子读取与内核标签未来缓冲

- 一般 factor/load_range 截至 min(请求终点, max_visible_date)，原始 provider 请求也不能超出；干净因子通过动态检验，绕开 DSL 的前视表达式失败。
- 默认标签 `Ref($close,-2)/Ref($close,-1)-1` 必须保留区间末尾最后两日的合法值。Train 末日可读到 2020-01-03；Valid 末日可读到 2022-01-05，仅用于前一区间标签，不能作为内层未来因子数据。
- 标签能力只接受内核构造的标签/有限持有期参数，不接受任意“宣称自己是标签”的表达式。不通过关闭截断或开放 GATE 给工具来修。
- 未来缓冲上限是下一活动段起点之前的 embargo 交易日，不是无限延长 max_visible_date。h 日收益需要 t+1 和 t+h+1，超出允许缓冲的样本保持 NaN；20 日工具不能跨到下一活动区间。最终数据末尾没有未来价格时也必须缺失。
- 返回索引和成分池仍限制在原区间；使用原股票的缓冲价格，不能因股票在下一段退出成分池而丢掉已有样本标签。
- 向 P4 提供可信 forward-return 调用，以及由配置选择的具名基准指数受限读取接口（例如 benchmark_return(segment)，统一由 core 执行 INNER 校验和区间裁剪）；由 P4 修改 tools 接入，你不要写 tools。不要让 P4 为读取 SH000300 在 tools 直接绕过 DataAccess。
- 缓存键区分普通因子/标签、horizon、实际原始读取边界；升级版本或安全失效旧 v2，防止旧错误标签命中。测试 instrument 内存缓存/查询先后顺序不改变结果。
- 尽量避免无锁全局 monkeypatch；若短期保留，明确单线程/本地 provider 假设并拒绝不受保护的 fallback，不能宣称支持所有 provider。

### 3. 收口 Alpha158 的开发入口

- 直接开发 CLI 默认且仅允许 factor_valid；传 `meta_valid/final_test/test_a/test_b` 必须在构建 Handler、读取数据、训练或写输出前失败。帮助文字和 README 撤下提前跑受限区间命令。
- 不在本任务设计另一套锁箱机制；受限基线的未来评估由正式门控/冻结后统一入口管理。不要执行 `05_final_test.py`。
- 运行 `01_baseline_alpha158.py --eval-segment factor_valid`，保存完整指标与净值数据。核对 Alpha158 与 Evaluator 标签/有效掩码/切分口径一致；参数来自 base，不调模型追分。该运行 0 LLM 费用。

### 4. 修正涨跌停输入口径，保留成本配置

- R01 在 SH600519 2014-06-25 发现 `$change=-.130464`、复权实际变化约 -.017204；Valid 有 66 个 raw/adjusted 阈值判定分歧股票日，不把它们未经核实全部叫作误判。
- 保留 base 的 .095 简化阈值、open/close/min_cost 与 close 成交口径；使用与除权参考价一致的价格变化判定，不能去掉涨跌停约束。
- 至少覆盖已知除权案例、真实涨/跌停与停牌案例，验证应可交易/应拒绝的方向。解释当前统一阈值对 20% 板块/ST 的局限，暂不扩张成完整交易所制度工程。
- 保持历史成分信号和区间 codes 并集；不要用当前成分列表替换。
- 修后重跑 Valid 反转回测；旧指标标注失效，不择优保留新旧结果。

### 5. 缓存身份、向量化回归与数据披露

- 冻结 Evaluator 的配置快照或把影响 preprocess/数据身份的配置纳入键；磁盘键含 provider 与稳定数据快照身份。证明改 zscore/MAD/provider 不会返回旧值；不能只测相同键第二次“相等”。
- 保留有界缓存。1000 不同表达式用廉价假 provider 压测淘汰；记录完整 Train/Valid 单条大小和进程 RSS。不要为了测试真正评估 1000 个真实因子。
- 用逐日朴素参考验证 daily_ic、autocorr、MAD，覆盖 ties、异步 NaN、常量/空截面、少于 min_stocks、不齐索引、lag 超长；误差≤1e-12、缺失掩码和有效日期一致，解释 autocorr 的定义。
- 扩展 00 检查首日归一、多股 OHLC/VWAP 同尺度、amount 恒等式、双基准完整性。后期数据只做质量，不算收益/IC。
- README 区分“实测、由格式推断、未知”：首有效日=1 的归一复权倍数；不是名义低价。未经原始数据证明不要断言手/千元单位。mtime 2026-10-04 不能等于 release/生成日期；来源未知则诚实注明，与人类补来的来源信息分开。补可固定分享快照的标识/校验和；拿不到分享位置可留明确负责人待办，不杜撰链接。
- 同步 architecture：因子与标签能力/返回值、日频 RankICIR、缓存身份、单线程限制、回测口径；P3/P4 提供的接口说明在此任务/P1 串行合入。

## 约束

- 0 LLM API 调用；真实数据实验不需要 Key。
- 不读取/计算 Meta-Valid 或 Final-Test 因子/策略表现。唯一许可的跨边界价格是用于前一区间标签、位于 embargo 内的有限缓冲；不输出这些日子的独立表现。
- 不执行真实 MetaScorer；契约测试用合成数据。不要运行外层真实门控冒烟，此项由 P1 集成后的 T04 做。
- 不运行 final_test；不 commit/push，不修改运行时 Meta-Agent 的 genome-only 权限或哈希防线。
- 保持 type hints、owner/status docstring、resolve_path 与 TODO 负责人。

## 完成标准（全部有证据）

1. 无排除的 `.venv/bin/python -m pytest -q` 全通过，离线覆盖不减少；`.venv/bin/python -m pytest -m qlib -q` 全通过且无受限表现计算。真实读权限探针确认 Meta/Test 的活动段无调用。
2. 新回归测试精确断言 Train/Valid 尾部默认标签与缓冲价格参考相等（float32 允许≤1e-6），不再出现整日 0 标签；因子原始请求不超可见终点，标签不超 embargo，20 日工具的越界尾样本缺失。保留干净/前视动态对照与原生 Qlib 反事实控制。
3. 三种被禁基线 segment 参数各在无数据读取的测试中报错；factor_valid 基线成功，输出预报/回测数据、8 项指标和有效日期，不产生受限表现文件。
4. `.venv/bin/python scripts/dev_eval_sanity.py --cold-bench` 成功；4 因子无 error，符号合理。含5库完整首轮<30s、内存命中<10s；与原脚本预热计时区分，记录真实秒数/RSS。
5. 修后 Valid 回测通过明确的涨跌停/除权/停牌断言，仍使用配置成本。00 检查可复现 README 的可证结论；不知的来源/单位明确披露。
6. 缓存配置/源变更反例测试、1000 键淘汰测试、向量化朴素对照通过。
7. `docs/handoff/results/T01R_result.md` 写清实现、命令/数值、问题关闭证据和接口给 P4。P1 串行集成更新 HANDOFF/决策后运行 `.venv/bin/python scripts/build_manifest.py`，`verify(Path(...))==[]`，全套再通过。以上集成未完成不能宣布 T01 复审通过。

## 最后回复内容

- R01-01/02/03/06/07/08 的逐条关闭证据；无法关闭的明确理由。
- 因子边界和标签缓冲的 API、原始读边界、尾部有效数，给 P4 的接入方式。
- 修后4因子 Train/Valid RankIC/日频 RankICIR、完整冷/热耗时、B1与反转 Valid 回测指标。
- 文件清单、测试/manifest 结果、0 元；需要 P1 集成或人类补来源的事项。
