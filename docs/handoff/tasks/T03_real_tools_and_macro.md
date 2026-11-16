# T03 · 真实诊断工具、指数基准与宏观缓存

> 负责人 P4；预计 1–1.5 人日，11/18–19 完成；LLM API 费用0元。与 T01R/P2、T02/P3 并行准备，真实标签边界验收依赖 T01R。

## 背景

仓库 `/Users/htz/Desktop/Code/AlphaGodel`，5人 Qlib A 股 RSI 课程项目，总预算50元，11/22 M1，12/01晚冻结，约12/06汇报。80–90档的关键是高级机制和可解释的真实推理日志；90+还要诊断后修复复评。当前工具仅有合成验证，benchmark用成分股等权均值，macro缓存未核。T01审查还发现统一截断损坏前瞻标签尾部，不能在旧链路上宣布真实工具已正确。

## 必读

1. AGENTS、完整HANDOFF、R01报告B1/B5/C/D、T01R与T02的接口/写入范围。
2. overview §4/§6、architecture §3.3/3.4/6/7、experiments、plan。
3. `tools/*`、`agents/diagnostician.py`、其v0模板/repair policy、`scripts/fetch_macro.py`、工具测试与base数据配置。
4. 实际安装AkShare的函数/列名及官方文档；核实来源页面含义和发布时间，不能仅凭函数名字猜字段。

## 写入范围

- `alphagodel/tools/*.py`，`alphagodel/agents/diagnostician.py`。
- `genomes/v0/prompts/diagnostician.md`、`genomes/v0/policies/repair_policy.py`。
- `scripts/fetch_macro.py`、可新增 `scripts/dev_tools_sanity.py`。
- `tests/test_tools.py`、可新增 `tests/test_t03_real_tools.py`、`tests/test_macro_cache.py`。
- `data/macro/*.csv` 与自己的来源元数据（数据默认不入git，不强行跟踪大文件）。
- `docs/handoff/results/T03_result.md`、`docs/handoff/results/T03_macro_sources.md`、独立 `runs/t03_*` 输出。

不改core/配置/其他Agent/其它Prompt/README/architecture/REGISTRY/其它测试。core需要的可信标签或具名指数接口向P2明确提出，由T01R实现；不能从tools偷偷import Qlib直接绕过权限。HANDOFF/MANIFEST仅P1在所有任务暂停写入后串行更新并全测；你的文档/接口/预算交由结果文件汇总，此集成是完成条件。

## 任务

### 1. 宏观映射与缓存

- 逐项核实 PMI、M2_YOY、CPI_YOY、TSF_YOY 的真实函数、日期列、值列、单位、频率、原始来源。当前TSF_YOY映射“社会融资规模增量”存在语义风险：增量水平不是同比增长；必须取正确YoY或清楚更名并同步工具允许列表/测试，不能误标成YoY。
- 可联网拉免费宏观数据，不调用LLM。解析月份、数值、去重、排序、缺失、单位及覆盖2012–2021；缓存 `date,value` 或有明确可用日期字段的兼容格式。工具运行时只读缓存，不联网。数据拉取失败要明确失败，不把空CSV或随机数据当成功；fetch脚本部分必需系列失败时应返回非零或明确区分部分成功。
- 文档记实际AkShare版本、官方接口/原始来源链接、获取时间、样本行、单位、文件hash、离线复现方式。外部数据不收费，但不能假定接口永远稳定。
- 当前“月份+1”是发布时间近似，不是真正vintage PIT。优先按实际公布日期对齐；若只能整月滞后，明确近似并保证当月未公布数据不被用于同月状态。历史修订不可从最新序列倒推当时可得值；没有vintage则披露局限。诊断研究的事后分组与可交易的当时信息必须分清，不能把事后月IC与宏观相关性写成因果证明。

### 2. 用 SH000300 替代成分均值

- `ToolContext.from_data` 应明确验证INNER权限，基准读取 `cfg['data']['benchmark']` 的具名指数，区间同DataAccess的embargo，不硬编码本机路径或偷偷开放GATE。
- 与P2约定具名指数读取/收益接口，所有原始读取经受保护core，给tools只提供受限结果；不要把 `D.instruments('SH000300')` 当成股票池文件来用。
- 基准日收益需有区间开始前的合法历史价，索引为 datetime，和因子有效日对齐；不再用成分股平均。参考值只在Train/Valid验证；Meta/Final请求均拒绝。

### 3. 使用可信前瞻标签接口并验证全部工具

- T01R将普通因子和内核标签分开，建议提供 `DataAccess.forward_return(h, segment)`，h日进入t+1、退出t+h+1。ToolContext的label/fwd_return调用该能力，不把任意负Ref表达式塞入普通feature路径来扩权限。
- 默认1日标签在2019/2021末日应有合法2日缓冲；h=5/10/20在边界的可用样本必须由隔离期上限决定，不能读下一个活动段。与P2共同用底层读取探针证明tools没有越界。
- 验证注册的8个必需工具：ic_by_year、rolling_ic_trend、ic_horizon_curve、ic_by_regime、ic_by_liquidity、crowding、cost_adjusted_ls、macro_ic_link；ic_by_industry是可选，不扩scope填坑。
- 用预先固定的四个经典表达式，全部只在Train/Valid；输出可JSON序列化、值有限或有明确缺失解释、无异常被catch后伪装成功。crowding放入同表达式应接近1；分组样本计数/标签方向/交易成本应可对照朴素参考。rolling窗口重叠t值的局限保留。
- liquidity按amount语义，不用归一volume冒充真实流通股换手；cost工具说明自身简化多空成本模型，不冒称完整Qlib可成交回测。
- 计时冷/热、所有工具总时长/最慢项、重复上下文的读取次数与内存；复用memo避免每个ReAct步骤全量重读。先测再优化，不放宽权限。

### 4. 验证 ReAct 与修复路径

- 使用MockBackend/固定响应序列，驱动真实Train/Valid ToolContext，至少走“调两个不同工具→观察真实数字→结构化Diagnosis”。原始工具观察与诊断证据一一对应，不能用写死假数。
- repair_policy生成具体可实现提示；拿一个固定修复表达式做真实复评，记录前后指标与机制解释，允许修复无效，不选择性删失败样本。这是工具/流程验收，不宣称LLM自主发现效果。
- 给P3明确ReAct输出JSON结构、错误格式和宏观可用列表；端到端inner_loop由P3写，不改对方文件。
- 诊断模板补数据口径：close是归一复权价、volume反向缩放、amount/close不是turnover；无数据不能给“低价股/真实换手率”的诊断。不得让宏观相关性直接升级为可交易条件因果叙事。

## 约束

LLM API 0次、0元；免费数据源联网仅为宏观获取与文档核验。禁Meta/Final表现、禁05、禁真实MetaScorer、禁commit/push。报告保留失败项。不虚构数据、不用新的公开数据覆盖既有Qlib快照，不动内核硬界/哈希保护。

## 完成标准

1. T01R改好受限测试后 `.venv/bin/python -m pytest -q` 全通过；`.venv/bin/python -m pytest tests/test_tools.py tests/test_t03_real_tools.py tests/test_macro_cache.py -q` 全通过，新测试无LLM费。P1串行重建manifest后verify=[]。
2. `.venv/bin/python scripts/fetch_macro.py` 成功或明确的部分失败；必需系列真实CSV满足schema/唯一日期/数值/覆盖，TSF名称与内容一致。断网重复工具调用不尝试联网。若外部不可用，离线逻辑继续验收但真实宏观交付不得标完成。
3. `.venv/bin/python scripts/dev_tools_sanity.py`（本任务新增）只用INNER，逐项打印8个必需工具状态、关键数字、样本计数、冷/热耗时；8项都有真实结果而非error字典。benchmark与受保护指数读取参考差≤1e-6；Meta/Final请求均在读前拒绝。
4. h=1/5/10/20的边界和可用掩码与T01R的可信标签参考一致；provider探针未读下一活动段。
5. Mock驱动真实工具的ReAct轨迹至少有2次不同工具调用、对应观察和最终Diagnosis；至少一个可复现repair→真实复评流程，指标只在Train/Valid，明确为mock流程验收。
6. 来源说明、版本/单位/发布时间/修订局限/离线复现、文件hash、案例轨迹与接口变更全部写入自己的result文档；0元，P1汇总HANDOFF/architecture并重建清单/全测后才总验收结束。

## 最后回复内容

宏观映射表（函数/列/含义/单位/发布时间/覆盖/来源）；8工具成功与耗时表；指数对照及前瞻边界证据；可复制真实工具/Mock ReAct/repair复评命令和轨迹路径；测试与manifest结果、文件清单、0元；仍需P2/P3/P1或人类处理的事项。
