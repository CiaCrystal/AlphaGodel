# T02R · 修正预算上界、分账聚合与历史回放契约

负责人P3；.5–1人日；LLM费用上限 **0元**。仓库 `/Users/htz/Desktop/Code/AlphaGodel`。M1=11/22、冻结=12/01晚、汇报约12/06，50元总预算。T02真实调用已发生，账面高峰口径.3657444元；本任务只复用缓存/假backend，不重新付费录制。

## 必读

AGENTS → 完整HANDOFF → `docs/handoff/reviews/R02_T01R_T02_T03_review.md` → T02原任务和结果 → architecture/experiments → core/llm、budget、runtime、02/calibrate及预算/回放测试。先跑全套pytest，任何测试不得联网或调用付费模型。

## 任务

1. 修复R02-03预算：`len(content)//3`不是真正token上界。使用可审计的保守输入上界（包含中文/特殊字符、消息协议开销）或准确官方token计数，并按最大输出与重试策略预留。不要把平均经验比率标为worst-case。
2. 将budget_key与experiment.name分离持久化：不同实验名共用dev时必须累计同一dev上限；保留按experiment和task统计。对93笔旧记录不得改写历史；结合REGISTRY给出明确的兼容映射，无法归属时应保守拒绝继续付费，不能默认为0花费。
3. 同进程多个client/并发进程有原子预留/结算保障；统一SDK与手动重试，说明未知计费失败如何保留保守预留。不要在未知费用时释放全部预留再无限重试。0元用例证明请求在上限前被拒，而不是超支后报错。
4. 修复R02-02回放交付契约：旧run必须绑定可恢复代码、genome、配置、数据/宏观快照与初始库/playbook。当前HEAD因T03变更在diag/s0 CacheMiss是合理失配，不能忽略hash或偷偷回退真实API。提供一条无Key/禁网的历史回放命令，在录制版本上重放原21响应；明确它不代表当前工具口径的新实验。
5. 录制版本可从git `3a1765e`恢复到独立临时目录/工件包，不动主工作区代码；若使用不同版本须证明与cache对应。run保存版本manifest，缺关键依赖时清楚拒绝。缓存请求身份应包括thinking/max_tokens/json_mode等影响请求的设置；老缓存按显式legacy版本协议读取，不能混成当前请求。
6. 不从已跑完library/playbook重开同tag当作初态；新回放目录不得覆盖录制工件或原回放证据。现存任务结果/REGISTRY留作历史，新增更正说明和可复制命令。

## 写入范围和并行纪律

允许：`alphagodel/core/{budget,llm}.py`，`scripts/{02_run_inner,calibrate_llm_price}.py`，`tests/{test_llm_budget,test_llm_cache,test_budget,test_t02_real_inner_contract}.py`，可新增`tests/test_t02r_regressions.py`，`docs/handoff/results/T02R_result.md`，独立`runs/t02r_*`/tmp回放包。旧LEDGER/缓存只读；不改其他Agent/tools/data/evaluator/runtime/meta/配置。若需要runtime参数装配，由P1在T04实现，你只给出明确接口。

数据身份由T03R负责；公共文档/manifest由P1暂停其它写入后串行集成。不得修改另一任务的文件。修改接口在自己的result写明供P1同步architecture/HANDOFF。不得commit/push；不执行真实MetaScorer/05，不计算Meta/Final表现，不读取或打印Key。

## 可验证完成标准

- `.venv/bin/python -m pytest -q`通过，新测完全零费。
- 固定复现“估计.001、cap.002、usage成本.003”一类低估案例：必须在fake backend实际调用前拒绝，且backend调用计数0。覆盖中文/特殊字符/多消息封装/JSON修复预留。
- dev cap=.01、run_A/run_B不同实验名同budget_key，各计划.009，第二次必须拒绝；两个并发/存活ledger实例同task同cap也不得总共获批超cap。保留93笔历史统计可追溯，总高峰口径.3657444元不丢账。
- 禁网、无Key、空初态历史回放完成3轮+PM；rounds/stats/PM与录制结果相同（费用与真实调用数等字段除外），ledger hash不变。当前版本/请求设置不匹配时仍明确CacheMiss，不联网补洞。
- result包含最终真实命令、版本/输入manifest、token上界与费用推导、分账迁移方案、并发/重试边界、测试及0元证明。P1集成后verify=[]并全测，才完成共同验收。

## 最终回复

逐条关闭R02-02/03的证据、文件清单、关键测试输出、历史回放命令和复现范围、账本/预算键统计、0元、待P1装配的接口。不要把旧版本回放成功称为当前genome真实运行成功。
