# R02 · T01R / T02 / T03 交付复审

审查日期：2026-11-17（Asia/Shanghai）；基线 `aaac37e`，依次复审 `0e34063`（T01R）、`3a1765e`（T02）、`71a20c1`（T03），当前 HEAD=`71a20c1`。开始工作区干净。本轮只编辑 `docs/handoff/`，未修改代码/配置/测试/基因组，未commit/push，LLM调用0次、费用0元。

## 总体结论：有条件通过，不能宣布三任务已全部验收

三份结果报告对应的主要实现和真实运行证据属实；R01的标签尾部、真实Meta结构测试、基线默认受限入口三个主要阻断已修复。**合并后的交付仍缺串行集成，且预算硬上限、跨数据缓存身份、当前版本回放有可复现问题。** 下表中的“功能通过”不等于共同完成条件已通过：

| 任务 | 结论 | 已独立核实 | 待满足条件 |
|---|---|---|---|
| T01R / P2 | ⚠️ 有条件通过 | 合法标签缓冲、受限CLI拒绝、合成Meta契约、除权阈值、预处理参数缓存失效、四因子及Valid回测 | 数据快照身份仍只hash日历，不能关闭R01-07全部问题；P1集成未完成 |
| T02 / P3 | ⚠️ 有条件通过 | 93笔usage/账面费用、真实三轮/红蓝修订、一次真实评估与3次工具、政策.02/.10、空库PM输出 | 硬预算并非上界；当前HEAD回放失败；报告的整场预测过强 |
| T03 / P4 | ⚠️ 有条件通过 | 8工具、SH000300、4宏观缓存/hash/时滞、horizon边界、3条mock修复复评 | 新增共享缓存遗漏provider/区间，复现错误串用；需交接并版本化回放依赖 |

共同条件未满足：`integrity.verify` **15项不匹配**；HANDOFF仍停在R01、dev已花仍写0；architecture仍写`.15`且没有合入T03接口语义。任务书本来指定由P1串行完成这些共享步骤，因此这是未完成的集成阶段，不能简单归责为P2/P3/P4各自未并发修改清单。

## 独立验证记录

| 命令 / 检查 | 本轮结果 |
|---|---|
| `.venv/bin/python -m pytest -q` | **138 passed in 37.22s**；无排除 |
| `.venv/bin/python -m pytest -m qlib -q` | **21 passed, 117 deselected in 35.04s** |
| `.venv/bin/python scripts/dev_eval_sanity.py --cold-bench` | 成功；首因子含初始化/5库/标签13.82s，4因子总冷26.04s，最慢热命中.3296s，峰值763.64MB |
| `.venv/bin/python scripts/dev_tools_sanity.py` | **8/8 OK**；默认不测冷；磁盘热扫约1.78s，memo热扫约.58s；3条mock修复复评通过 |
| `.venv/bin/python scripts/fetch_macro.py --verify-only` | **4/4 OFFLINE OK**，文件hash与清单相符 |
| `verify(Path('alphagodel/core/MANIFEST.sha256.json'))` | **15项 modified**，非[] |
| 当前HEAD回放T02缓存到全新 `/tmp/alphagodel_R02_replay` | **失败：CacheMiss**，诊断师r0/s0；此前研究员/红方/工程师缓存命中 |
| 从git恢复录制版本`3a1765e`到/tmp，禁网/无Key回放同一21响应 | **成功**；3轮rounds、stats、PM与原始run完全一致，真实调用0，费用0 |
| `/tmp/alphagodel_R02_counterexamples.py` | 4个零费反例：共享缓存串源、价格改变日历hash不变、预算估算低估、相同budget_key跨实验不累计 |
| `/tmp/alphagodel_R02_boundary.py` | 原始provider探针，因子最多2021-12-31，Train标签最多2020-01-08，Valid标签最多2022-01-10；h=1/5/10/20均未跨下一活动段 |

原始复测日志：`/tmp/alphagodel_R02_{pytest,qlib,sanity,tools,macro,replay,boundary,historical_replay}.log`。一次性检查脚本在/tmp，不入库。工具sanity脚本硬编码输出目录，会刷新 `runs/t03_tools_sanity/sanity_summary.json`、mock修复summary及追加trace；本轮复跑已刷新这些生成工件，故它们现在含11/17复测，不能把mtime继续当11/16原始交付证据。历史T02缓存/ledger未改，建议后续增加独立run-name/output-dir防覆盖。

## R01问题关闭情况

| R01项 | 复审结论 | 源码与独立证据 |
|---|---|---|
| 01 标签尾部 | ✅ 主要问题关闭 | `core/data.py:216–283`；Train末两日299/300个、Valid300/300个非空标签；原始请求止于5日embargo末端。长h尾部缺失合理：h5/10/20分别有1/6/16日全缺，不打开下一活动段 |
| 02 真实Meta测试 | ✅ 关闭 | `tests/test_qlib_smoke.py:89–131`使用SyntheticGateDataAccess，真实Meta路由名只是合成契约；本轮没有重犯R01的真实Meta计算 |
| 03 基线入口 | ✅ 关闭 | `scripts/01_baseline_alpha158.py:29–34`在init之前拒绝非Valid；全套测试覆盖四个被禁参数 |
| 04 K8阈值 | ✅ 已实施 | `admission.py:8–9`为.02/.10（日频RankICIR），符号、相关和内核硬界保留；本轮反转Valid=.0212/.1163可过初始政策 |
| 05 Prompt数据口径 | ✅ 主要关闭 | engineer/critic/researcher及受保护DSL说明含实际尺度/误用反例；T03诊断师明确macro非DSL、相关非因果 |
| 06 除权涨跌停 | ✅ 简化阈值内关闭 | `core/backtest.py:24–29`用复权收益表达式；真实除权/涨跌停/停牌测试通过，统一.095对ST/20%板块仍为披露局限 |
| 07 缓存身份 | ⚠️ 部分关闭 | Evaluator含MAD/zscore，磁盘含provider，但快照仅hash日历；T03新增跨实例缓存又遗漏provider/区间。见R02-04/05 |
| 08 数据披露 | ⚠️ 诚实披露通过，可复现仍有外部待办 | README区分实测/推断/未知，00补检查；上游固定release、可分享快照位置依然未知，不杜撰“已确认来源” |
| 09 接口文档 | ⚠️ 未完成合并同步 | 新forward_return/benchmark已有说明，architecture§3.5仍.15；T03新参数、TSF_INC/+2M和T02预算/回放能力尚待P1合入 |
| 10 性能/内存 | ✅ 通过当前规模 | 独立首因子13.82s、热.33s；总冷26.04s指4因子，不是单因子要求；128项上界保留 |

四因子与修后Valid回测都能复现P2数值：

| 因子 | Train RankIC / RankICIR | Valid RankIC / RankICIR |
|---|---:|---:|
| rev_5d | .0429 / .2257 | .0212 / .1163 |
| low_vol_20d | .0154 / .0690 | .0165 / .0729 |
| abn_vol_5_60 | .0157 / .1001 | .0119 / .0808 |
| close_vs_vwap | -.0325 / -.1988 | -.0142 / -.0895 |

LGBM best_iteration=15，Valid RankIC=.0179/RankICIR=.1414。反转Valid净年化=.160645、超额年化=.049262、Sharpe=.685029、年化换手=49.758992（仍为Qlib算术年化口径）。本轮未重新训练Alpha158，仅检查CLI和现有Valid工件，不把P2基线指标冒称本轮新训练结果。

## 需要修复的具体发现（严重度按运行影响排序）

### R02-01 · Blocker：合并清单未重建，外层候选会因完整性失败作废

`alphagodel/core/MANIFEST.sha256.json`仍是P2阶段清单。独立verify返回：5个Agent、2个core和8个tools文件，共15个modified（tools含__init__/context等）。

`meta/patcher.py:65–66`将verify问题写入ValidationReport；`meta/outer_loop.py:91–111`先跑现任内层再验补丁，因此直接带当前清单跑付费外层可能先花钱，再让整代候选记invalid，而不是保证启动前零费退出。修复：P1在所有写入静止后重建并verify=[]；启动时加零费用preflight，在付费工作前检查完整性。**不能用--no-manifest验收。**

### R02-02 · Major：当前版本无法按T02交付命令回放

独立执行（全新初态，不覆盖原run）：

```bash
.venv/bin/python scripts/02_run_inner.py --rounds 3 \
  --run-name /tmp/alphagodel_R02_replay --replay \
  --cache-source runs/t02_real_inner_v4/llm_cache.jsonl --call-portfolio-manager
```

结果：`CacheMiss: role=diagnostician tag=baseline_fixed_v0/inner/r0/diag/s0`，exit非零。`core/llm.py:152–178`按完整messages哈希命中是正确行为；T03改了诊断Prompt、工具描述和真实观察，旧21条缓存自然失效。P4结果§5.1已提示这个风险，不能归责为LLM缓存算法错误；但“当前交付可无Key回放”的共同验收未满足。

进一步独立验证：本审查用`git archive 3a1765e`把当时代码/config/genome恢复到/tmp，只把data/cache/output路径改成绝对隔离路径，移除Key环境变量并拦截socket连接，再回放同一21响应，**成功**：`rounds==True, stats==True, PM==True, paid calls=0`。所以P3关于当时回放成功的自述得到独立支持，问题是合并后缺少显式版本入口/包，不应为了当前HEAD命中而撤销T03正确修复。复现脚本为`/tmp/alphagodel_R02_historical_replay.py`，输出同名log。

修复：把真实run绑定到**可恢复的代码提交、完整genome、配置、数据/宏观快照和初始library/playbook**，提供一条无Key历史回放命令；在录制版本上回放旧run，不伪造/放宽hash。`0e34063(dirty)`与一个不可恢复的目录hash不是足够的执行版本包。新的合并版本若要录制，必须新登记，不能让replay偷偷请求真实API。缓存键还未纳入thinking/max_tokens等请求配置（llm:152–154），变更这些参数时也应有明确版本契约。

### R02-03 · Major：所谓调用前“最坏成本”不是上界，预算键聚合也不完整

1. `core/llm.py:156–164`用 **len(content)//3**估计prompt tokens，遗漏消息封装开销，对中文/特殊字符不具上界性质。零费假backend合法返回usage的反例：估计.001元、上限.002元，调用被放行，record后已花**.003元**，没有阻止超限。`chat_json`预留两次同样依赖该错误估计。
2. `core/budget.py:99–113`用budget_key选择cap，却把**experiment.name**传入账本；74–87只按该名字累计实验支出。两个实验name不同、同budget_key=dev，各花.009元，在dev cap=.01元时第二次仍放行，合计**.018元**。真实ledger也出现`dev:17笔`、`baseline_fixed_v0:76笔`，而REGISTRY把两者都归dev；t02任务键93笔累计正确，不等于dev通用分账正确。
3. Ledger只在构造时扫描，没有原子预留/跨进程锁；backend及OpenAI SDK都有重试层，现有预留只覆盖成功返回的一次调用和JSON修复，不能承诺任何并发/未知计费重试下绝不超额。当前单进程串行93笔**没有发现实际超限**，不能把潜在保护缺口说成已经多花钱。

修复：按保守token上界/官方token计数并加协议开销；预算键单独持久化聚合；统一重试策略；调用前原子预留，成功结算，未知计费失败保留保守预留。固定假backend与两个账本实例/不同实验同键测试必须在真正发请求前拒绝。

### R02-04 · Major：T03共享缓存会把不同数据源/切分的值串用

`tools/context.py:173–182`的data_fp只包含cache_dir、market、日历snap、benchmark与预处理；遗漏provider_uri、segment实际日期、embargo边界/标签语义等。189–220在load前直接命中共享memo。

零费假数据对照：A/B同cache_dir、market、snap、预处理，provider和Train起点不同；A返回1，B应返回9。B实际返回**1，且B.load调用0次**。这独立证明跨源错误复用，并非测试只检查了键字符串。labels共享fwd也用同fingerprint，故切分或embargo变更有同类风险。修复：由core公开统一的不可变数据身份/区间边界token，Evaluator与ToolContext共用，不各自拼一半字段。`init_qlib`只初始化一次的provider固定假设也需明示/拒绝切换，不能仅改键却仍读旧全局provider。

### R02-05 · Major：日历hash不能代表数据快照，R01-07未真正关闭

`core/data.py:143–153`默认只hash`calendars/day.txt`，且实例内memo永久保留。价格、成分历史被修订而日历不变，快照token与磁盘键完全不变。独立/tmp最小数据树只改价格文件，两个新DataAccess的snapshot均为`cdc3f3783de306a0`，**未检测到价格变化**。

`tests/test_review_regressions.py:160–173`名为“disk key includes provider and snapshot”，实际上只断言新建对象可读配置中的显式snapshot_id，既没有更换价格，也没有比较真实缓存命中；结果报告“数据源变动立即使旧缓存失效”超出了测试证据。

修复：采用包含数据/成分身份的固定快照manifest或强制可信显式snapshot_id，缺失时fail closed或禁跨实例缓存；不把calendar hash标为完整快照。修改数据源/区间后Evaluator `_label` 与factor缓存也要失效或明确禁止实例内修改配置。

### R02-06 · Major（实验前）：接口与知识截止叙述没有完成同步

`docs/design/02_architecture.md`§3.5还写ICIR .15，源码是日频RankICIR .10；ToolContext新增参数、TSF_INC/+2M、任务预算与历史回放版本绑定未合入。overview/experiments仍预设Test-B在LLM截止后，而T02结果明确“官方截止日未知”。这会直接影响报告诚实性与复现，不应留到冻结后。

本次重新查看[DeepSeek官方模型定价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)：当前Flash版本与高峰价.04/2/8、闲时半价、默认思考模式与P3记录一致；[官方思考模式](https://api-docs.deepseek.com/guides/thinking_mode/)支持extra_body禁用。**版本名1017本身不是可验证的预训练截止日**，不据此宣称2025年后的数据超出知识范围。锁箱隔离仍有效，但“模型记忆排除”须列为未解决局限。

### R02-07 · Minor：性能/预算外推与工件管理过强

T02结果:146–152用R007三轮48秒外推整场35分钟/1.2–1.8小时，并把B2按60轮计入等预算总盘。独立trace统计：R004/R005/R006/R007共12轮，**只有R007的一轮进入真实Evaluator**；R007剩余两轮在DSL/红方提前退出。R007的平均轮耗时可作轻负载样本，不能代表每轮1–2因子、60因子库和24次门控的满负载；60轮应是B3等轮数截取，B2须按实际同token/费用口径停止。

T03工具warm收益确实显著，计算时长可行性提升；但“完全消除10h担忧”应改为“当前工具复用有效、整场待T04测量”。建议保留1–3小时的开发调度估计作为待验证范围，**非已证明上界**；在T04根据真实分项计时更新。固定run输出目录会刷新旧summary，也应增加run-name/不可覆盖选项。

## 预算、证据纪律与范围

- 逐条重算93笔usage，高峰标准合计 **0.3657444元**（报告四舍五入.365744），最大逐条浮点误差1e-18；六份真实缓存条数11+6+19+18+18+21=93，token总数与P3表一致。task_key全部t02。
- 这是**已发生调用的高峰价账面估算**，不是经财务发票核对的实际扣费；控制台实扣仍待人类核。按REGISTRY归dev，dev计划余额7.6342556元，总50元余额49.6342556元（同一保守口径）。
- ledger SHA256本轮前后均为 `5172a317b333994e7d75e6c19e54c184ac01cbe4bc5e9aba443a17d5a430ea1c`，审查未增加付费流水。
- R007缓存有21条回复，trace含21 llm_call、1 evaluated、3 tool_call、3 round_end；三轮0入库，PM factors=[]。这些是任务书允许的负结果，**不据此判定P3未跑真实模型**；但还不能证明非空PortfolioOrder→回测净值，也没有一次真实LLM生成的合法修复后复评成功。T03的三条成功修复流程明确为mock驱动，披露正确。
- 本轮只计算Train/Valid表现；Valid标签允许的2022-01-10以前embargo原始价格仅用于2021样本标签。测试中的GATE/FINAL真实对象只用于日历/拒绝，MetaScorer契约用合成数据。没发现本批可见工件披露真实Meta/Test表现的证据；不把缺少日志当作所有历史行为的绝对证明。
- 源码改动主要落在任务范围内，git出现三个实现提交。原执行提示写了不要commit，但仅凭提交存在不能判定是执行agent还是人类提交；本审查未回滚/改写提交。T01R提交还包含上轮未提交的审查文档和清单，不能凭文件列表推断作者。
- 当前跟踪文件均<1MB；数据CSV/LLM缓存仍忽略未入git，正式复现前必须把固定工件打包，不只提供会随时间变的fetch命令。不读取或打印.env中的Key。

## 进度判断与下一批任务

**11/17：主要功能进度超前，但集成验收落后于“全部已完成”的说法；M1仍可按11/22完成。** 今天先修清单/preflight，同时并行处理预算/回放与数据身份；11/19–20完成非空组合与门控，留11/21复查与案例整理。现在无须追加预算或扩大模型调用。

| 任务 | 负责人 | 目标 / 独占代码范围 | 依赖 | 预计 | LLM预算 |
|---|---|---|---|---|---:|
| [T02R](../tasks/T02R_budget_and_replay.md) | P3 | 预算上界/分账/请求版本缓存、可恢复历史回放；core/budget,llm，02/calibrate及指定测试 | 可立即；manifest最后P1统一 | .5–1人日 | 0元，复用缓存 |
| [T03R](../tasks/T03R_cache_identity.md) | P2，P4评审接口 | 统一不可变数据身份、磁盘/内存/共享缓存；core/data,evaluator与tools/context及指定测试 | 可立即；给P1接口说明 | .5–1人日 | 0元 |
| [T04](../tasks/T04_integration_and_m1.md) | P1 | 串行清单/preflight、文档；非空PortfolioOrder→Valid回测及真实gate mock外层 | 先可做preflight/脚手架；最终依赖两修复 | .5–1人日 | 0元 |

人类当前只需确保这三任务停止相互覆盖后安排P1集成；可提供控制台费用汇总和固定数据快照分享位置，均不需要交出Key。P5现在可用真实红蓝日志与明确标mock的工具修复案例编排证据；90+自主修复成功案例还需后续真实验证，不凭mock替代。

建议本轮文档commit（本审查没有执行；不要git add .）：

```bash
git add docs/handoff/reviews/R02_T01R_T02_T03_review.md docs/handoff/tasks/T02R_budget_and_replay.md docs/handoff/tasks/T03R_cache_identity.md docs/handoff/tasks/T04_integration_and_m1.md docs/handoff/HANDOFF.md
git commit -m "docs: review W1 deliveries and plan budget cache replay repairs and M1 integration"
```
