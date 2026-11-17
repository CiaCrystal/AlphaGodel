# T04 · 串行集成、非空组合与真实门控冒烟验收

负责人P1；.5–1人日；LLM费用0元。仓库 `/Users/htz/Desktop/Code/AlphaGodel`。11/17三个功能任务已交付但共同验收未完，11/22须达M1，12/01晚冻结。T02R和T03R可并行修；你可先准备preflight/集成脚手架，最终验收等待两修复通过。

## 必读

AGENTS、完整HANDOFF、R02报告；T01R/T02/T03结果；T02R/T03R任务及结果；overview/architecture/experiments/plan；runtime、03脚本、outer_loop、patcher、integrity、composite、portfolio_manager和回测接口。

## 任务

1. **先处理完整性**：当前verify有15项modified。先暂停其它写入并核对变更归属，重建manifest、验证[]；P3/P2后续修复期间会再次变化，最后必须再串行重建。真实运行脚本在任何付费client调用或内层执行前应做完整性preflight，失败直接退出；每代现有校验保留，严禁用--no-manifest作为验收。
2. **文档与账本同步**：以R02及两修复结果为准完成HANDOFF和architecture。准入写清日频RankICIR .10/RankIC .02；T03接口/TSF_INC/宏观+1M/+2M、数据身份、预算键与回放版本依赖一致。overview/experiments删除“Test-B已确认在知识截止后”的无证断言，改为截止未知、模型记忆风险局限；不得依据Meta/Test调整切分。
3. **M1组合闭环**：真实LLM三轮0入库不能伪装成非空组合。用事先固定、仅Train/Valid选定的经典因子库做接口验收，明确标“人工预置/mock流程库”。通过Mock PortfolioManager生成真实可校验PortfolioOrder，按factors/combiner/topk/n_drop构建信号并接Valid Qlib回测，输出净值数据和8指标，与同切分/标签/成本B1比较。max_weight要真正执行或明确当前只支持等权Topk、拒绝不兼容指令，不能写入JSON后默默忽略。空factors明确表示不交易，不偷偷变成任意股票组合。
4. **真实门控路径**：用真实数据+Mock LLM，R=1、1–2代、manifest开启。预置非空固定库保证MetaScorer不是空库早退，spy记录score/gate调用次数；候选可以正常被拒，不强求通过或人为调阈值。Meta日序列仅在MetaScorer/gate边界内消费，终端、报告、LLM上下文只允许设计中的标量门控信息。该项是明确的正式gate集成实验，不是开发结构测试；不执行Final/05，不查看Meta分年/曲线/策略净值或以其反馈调设计。
5. **测量与实验计划**：分开记录内层LLM次数（这里mock0费）、真正Evaluator次数、修复复评次数、库相关/诊断/两侧score耗时及RSS。用非空库分项测量修订10h估算；不能用红方提前退出、0因子样本线性外推满负载。B2按与E1相同计费/token口径等预算，B3才截取60轮；事先固定停止规则/预算，不根据成绩调整。
6. **证据包装**：P5可整理真实红蓝案例、明确标mock的工具修复例。列出仍缺的90+真实自主合法修复→复评成功证据，不拿固定mock修复冒充。固定宏观CSV和数据来源清单的分享/包路径，不只给浮动fetch命令。

## 写入范围

`alphagodel/runtime.py`、`alphagodel/meta/{outer_loop,patcher}.py`、`alphagodel/core/integrity.py`（仅启动校验能力，不放宽保护）、`scripts/03_run_rsi.py`，可新增`scripts/dev_m1_integration.py`、`tests/test_m1_integration.py`、`tests/test_runtime_preflight.py`；`docs/design/{01_overview,02_architecture,03_experiments,04_plan}.md`、README、`docs/handoff/HANDOFF.md`、`docs/handoff/results/T04_result.md`。

最终暂停其它写入后独占`alphagodel/core/MANIFEST.sha256.json`。如果需核心合成/回测改动，先给出具体必要差异并与P2协调，不能擅自碰T03R的data/evaluator/context或T02R的budget/llm/02。配置仅允许新增`configs/exp/t04_smoke.yaml`用于R=1等验收参数，不修改公共base的数据/费用/门控规则。运行输出用独立runs/t04_*目录，保留全部失败；旧ledger只读，0真实LLM。不要commit/push。

## 完成标准

- `.venv/bin/python -m pytest -q`与`-m qlib -q`全通过；manifest独立verify=[]。故意篡改临时清单的preflight测试在inner/backend调用计数为0时拒绝。
- 一条可复制命令完成非空PortfolioOrder→信号→Valid回测，输出净值/8指标/与B1同口径说明，明确预置/mock身份；空库和不支持订单约束的行为有测试。
- 一条可复制命令完成1–2代真实数据+mock gate冒烟，manifest开启，score/gate真实进入非空路径，归档/谱系/检查点有效；日志未输出Meta日序列或Final表现。无需补丁通过。
- T02R历史禁网回放与T03R身份反例修复已通过；文档/费用台账完整同步（账面高峰估算约.3657444元，财务实扣待人类核），没有新付费记录。
- result给出分项计时/RSS/调用次数、12代时间和预算假设、B2公平停止规则、M1达标/缺口清单，HANDOFF如实更新，不直接宣布已达90+。

## 最终回复

完整性和preflight证据、真实非空订单与Valid净值位置、真实gate标量及调用次数、原始命令、测试/费用/版本包、M1结论和剩余真实自主修复证据。不要贴Meta日序列，不强求正收益或接受补丁。
