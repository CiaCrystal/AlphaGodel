# T02 · 校准单价与延迟，验证真实 LLM 内层和回放

> 负责人 P3；预计 .75–1 人日；11/18–19 完成。真实 LLM 总支出 **≤1.00 元**，计入 dev 的 8 元份额，非新增预算。与 T01R/P2、T03/P4 并行做离线工作；付费运行必须等 T01R 通过。

## 背景

仓库 `/Users/htz/Desktop/Code/AlphaGodel`，5 人课程项目 AlphaGodel，Qlib A 股 RSI。M1=2026-11-22，冻结=12-01 晚，汇报约12-06；总预算50元，目标80–90底线、90+。真实数据评估已通，但 T01 未通过审查，不能直接花钱跑旧链路。

R01 四因子日频 Valid RankICIR=.1183/.0672/.0822/-.0905；原政策要求 |RankIC|≥.02 且 |RankICIR|≥.15，四个全拒。推荐在正式实验前固定为 **.02/.10**，其余约束保留。价格字段是首有效日归一的复权倍数，裸价格与 volume 不等于名义股价/真实股数，amount/close 也不是换手率。你负责让真实模型收到正确的数据契约和可解析的提示。

## 必读

1. `AGENTS.md`、完整 HANDOFF、R01 报告 B3/B5/B6/D 及问题 R01-04/05。
2. overview §4/§6、architecture、experiments、plan；T01R/T03 提示词的边界和接口。
3. `core/llm.py/budget.py/mock_llm.py/tracelog.py`、非诊断 Agent、runtime、v0 researcher/critic/engineer 与 admission、02/calibrate 脚本、base 与实验配置。
4. 真正调用前，通过官方 DeepSeek 当前资料核实 endpoint/model 名、计价单位、缓存价格、是否实际有峰谷价和模型知识截止日；给出访问日期与官方链接，不沿用占位值或把推测当事实。

## 写入范围

- `alphagodel/core/llm.py`、`budget.py`（如确需校准记录可改 `tracelog.py`）。
- `alphagodel/agents/base.py`、`researcher.py`、`critic.py`、`engineer.py`、`curator.py`、`inner_loop.py`、`portfolio_manager.py`。
- `genomes/v0/prompts/researcher.md`、`critic.md`、`engineer.md`；`genomes/v0/policies/admission.py`、`search_policy.py`；`genomes/v0/genome.json` 仅在元数据确需同步时。
- `scripts/02_run_inner.py`、`scripts/calibrate_llm_price.py`；`configs/base.yaml` **仅 llm 单价/模型配置与本任务 dev 子预算能力相关项**，不改 data/backtest/gate。
- `tests/test_llm_budget.py`、`tests/test_inner_loop.py`、`tests/test_t02_real_inner_contract.py`（需要可新建），不改其它测试。
- `runs/REGISTRY.md`（本批次唯一编辑者）、自己的 `runs/t02_*` 输出、`docs/handoff/results/T02_result.md`。

不改 tools、diagnostician、其 Prompt/repair policy、core 数据评估、README/data README/architecture、共享 HANDOFF/MANIFEST。公共接口和文档变更写入自己结果文件，由 T01R/P1 集成到 architecture。所有并行任务静止后仅 P1 写 HANDOFF/重建清单并复测，此步骤必需。

## 任务

### 1. 先完成零费准备

- 等 T01R 修正真实 Meta 测试前，测试要显式排除该测试；修好后恢复全套。用 MockBackend 验证 JSON schema、非法 DSL、修复分支、预算熔断和回放失败行为，不能在 pytest 调真实模型。
- 给 `dsl_spec_text` 写稳定的实际数据口径：OHLC/VWAP 同一复权缩放、close 首有效日=1、volume 反向缩放、amount 口径与原始单位证据边界。提供正确比值例子、误用反例（低价股、amount/close=换手率），不要把未经证实的手/千元绝对单位作为前提。
- researcher/critic/engineer 同步，红方明确审查数据口径与不可实现的流通股换手率；保留专业对抗和修订，不能为了成功运行一律 PASS。
- 政策保留 |RankIC_valid|≥.02，将**日频 RankICIR** 门槛设 .10，建议常量名改成 `MIN_ABS_RANK_ICIR_VALID`。保留符号/冗余/深度，内核 hard bounds 不动。用固定报告样例断言 .118/.0216 可过政策、.09/.0216 被 IR 拒、.118/.015 被 RankIC 拒；违规因果或相关>内核上界仍被内核挡住。
- T01R 重算指标后校验量级；不得根据 Meta/Test 或三轮是否入库反复改门槛。记录 v0 哈希和政策选择，正式 E1/B2 共用同一冻结版本。

### 2. 单价、延迟与 ≤1 元硬上限

- 人类仅需在本机 `.env` 填 `DEEPSEEK_API_KEY`、可用模型 ID、必要时 base URL；绝不在聊天、日志、报告打印 Key。Key 未到时继续离线修复，不发送空 Key/猜 endpoint 的请求。
- 官方资料确定计价后再运行校准；脚本按旧占位单价计算出的成本不是对实际账单的独立验证。记录 input/cache-hit/output token、币种、每百万单位、官方标准价、实账/控制台差额（拿不到账单就标待核）。核实知识截止后只提交切分建议，不读 Final 表现来定 Test-B。
- **整项任务（校准+解析失败/重试+真实三轮+组合经理）累计≤1.00 元**。通用 dev=8元熔断不够；实现本任务独立子上限/保守预留，对每次请求的最大输出、最长输入、最坏重试成本进行调用前检查。调用后超限才抛错不能保证上限。优先一小笔探针，确认稳定后最多20次校准；若20次+三轮的保守预算放不下，减少校准次数并披露，不超支硬做20次。
- 在第一笔调用前登记 REGISTRY 的任务、提交/dirty diff 标识、dev budget key、子上限、模型、目的，失败也写结果；ledger 逐次留存。
- 同时测每次平均/p50/p95耗时（含重试口径），每轮实际调用数、缓存命中、修复次数。用 R01 的120轮+门控/工具代理重新估计10h可行性，不仅报tokens。

### 3. 真实三轮、修复与回放

- T01R 全套/边界/manifest验收通过、Key可用、硬子预算有效后，运行 `02_run_inner.py --rounds 3`，使用独立运行目录与 dev 预算配置（可增加本脚本受限命令选项以免误记 baseline_fixed_v0）。不要默认用 B2 的预算键支付开发。
- 仅 Train/Valid。获取结构化 hypothesis、红蓝至少一次有来回的真实修订、合法 expression、报告、诊断/repair、admission、策展记录。三轮不强求入库；如0入库，给出固定政策下拒绝归因和后续计划，不降标准追结果。
- P4 未交付前不能把宏观工具的 missing-cache 错误写成真实诊断成功；先能跑的步骤，工具真实验收待 T03 集成。
- JSON/DSL 失败只作通用修复，不写特定回答硬编码，不把失败试次删掉。
- 真实调用组合经理输出可校验 PortfolioOrder，保留结构化指令；如果三轮空库则明确尚不能形成真实投资组合，P1用预先固定的经典因子库做接口验收，不宣称自主因子成果。净值与基线比较由P1集成。
- 用全新输出目录/隔离输入状态从同一初始库与playbook回放相同缓存；不能从已跑完library再开三轮，导致prompt变了。`--replay` 禁网络、无Key也成功，输出与原run的确定性结果相符，ledger无新增。必要时给脚本增加明确的回放输入/缓存路径，防止回放又读取自己的末态。

## 约束

不计算/查看 Meta-Valid 或 Final-Test 表现，不调用真实外层门控，不执行05，不改外层及数据权限；不commit/push。本任务预算为1元硬限，超出所需应停止依赖付费的部分，完成离线工作并报告不足，不挪其它预算。未经证实的官方模型/价格必须标未知。公开状态与报告不含Key。

## 完成标准

1. T01R 修好后 `.venv/bin/python -m pytest -q` 全通过，所有新增测试零费；MockBackend 的正常/解析失败/预算/缓存 miss 回放用例通过。P1串行重建manifest后verify=[]。
2. 模板与受保护 DSL 文本均有价格/volume/amount契约；固定admission样例通过 .02/.10 及拒绝测试，内核硬界未放宽。
3. 校准命令与真实三轮命令逐字记录。推荐最终脚本支持类似：`python scripts/02_run_inner.py --rounds 3 --run-name t02_inner --budget-key dev --task-budget-rmb 1`；**这些选项当前不存在，需在允许范围实现或用等价可复现入口，并在结果给出最终真实命令**。子预算需跨校准与inner累计，不能各给1元。
4. 至少一次真实调用，尽量完成三轮；若缺Key/模型不可用/预算不足，不声称付费验收通过。完整输出为结构化JSON/DSL/FactorReport/诊断/拒绝原因/PortfolioOrder证据，所有表现只在Train/Valid。
5. 官方价格/模型来源链接、实际usage、延迟分布、ledger总和、REGISTRY齐全，任务实花≤1.00元。提供12代时间测算和50元总盘不超额的修订建议。
6. 从相同初态 `--replay` 成功，无Key、无网络调用、无新ledger费用；明确最终回放命令、缓存路径与结果一致性范围。
7. `docs/handoff/results/T02_result.md` 含v0哈希/政策预登记/所有失败案例；P1集成HANDOFF预算/决策、T01R同步architecture并重建manifest、最终全测试完成后才结束总验收。

## 最后回复内容

官方模型/价格/截止日结论（未知须标）、真实平均/p95调用成本和耗时；三轮逐轮状态/拒绝原因/红蓝修订与修复案例；可复制回放命令与PortfolioOrder位置；代码/测试/manifest结果；实花与剩余，是否可在10h内跑完；未完成项及人类需补的信息。禁止回复任何Key。
