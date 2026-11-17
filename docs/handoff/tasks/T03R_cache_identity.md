# T03R · 统一数据身份并修复跨实例缓存串用

负责人P2，P4评审工具接口；.5–1人日；LLM费用0元。仓库 `/Users/htz/Desktop/Code/AlphaGodel`。本任务修R02-04/05，保留T01R已修好的标签缓冲和T03工具功能；M1仍计划11/22。

## 必读

AGENTS → 完整HANDOFF → R02复审报告 → T01R/T03原任务和结果 → architecture数据/缓存接口 → core/data、evaluator、tools/context及相关测试。先跑完整pytest确认基线。

## 任务

1. 由受保护core提供统一、可审计的数据身份接口，包含canonical provider URI、实际快照身份、市场/历史成分、segment实际日期、embargo/可信标签边界以及影响计算的语义版本；预处理身份另含winsorize/MAD/zscore。Evaluator、DataAccess磁盘键、ToolContext共享memo均消费该接口，不能继续分别遗漏字段。
2. `calendar/day.txt`的hash只能称日历身份，不能表示价格/成分快照。采用可信数据manifest（含特征/成分身份）或强制显式snapshot_id并有完整性核验/不可变约定。缺失可靠身份时禁跨源复用或fail closed；不要默默用default。不要每个查询全量hash全数据，也不计算任何受限表现来做指纹。
3. 明确配置生命周期：建议实例持有不可变快照，配置变更需新实例，或实现完整失效。不能只让factor缓存失效，label缓存仍沿用旧区间。区间与embargo变更必须同时更新segment、label、普通factor和shared缓存。
4. 修复ToolContext共享缓存：A/B同cache_dir、market、日历、预处理，但provider/区间不同，B必须读自己的provider，不能返回A的1而跳过B.load。标签horizon/embargo差异也必须隔离。
5. Qlib全局初始化只执行一次：若新DataAccess要求不同provider，明确在读取前拒绝或实现受控重新初始化/独立进程；不能生成“新数据源键”，底层实际仍用旧provider。
6. 缓存升级不能重用旧v3错误身份结果；明确迁移/失效版本。保留有限容量，检查1000键淘汰即可，不真实评估1000个因子。

## 写入范围

`alphagodel/core/{data,evaluator}.py`、`alphagodel/tools/context.py`；`tests/{test_evaluator,test_review_regressions,test_data_split,test_qlib_smoke,test_t03_real_tools}.py`，可新增`tests/test_t03r_cache_identity.py`；`docs/handoff/results/T03R_result.md`；独立runs/t03r_*与tmp输出。不要改预算/llm/Agent/其他tools/配置/旧ledger/旧报告。

P3负责预算与回放；P1负责runtime/meta/preflight、共享HANDOFF/architecture/manifest的串行集成。先给P1/P3清晰的数据身份契约和兼容方式。所有实现暂停后仅P1重建清单并全测。不得commit/push。0API、无Key、不执行05，不计算或查看Meta/Final表现；只允许前一区间标签的embargo原始价格。

## 可验证完成标准

1. `.venv/bin/python -m pytest -q`与`-m qlib -q`全通过。
2. 假A/B不同provider，预期1/9：B返回9且B.load至少调用一次；同provider不同segment实际日期/embargo/label语义也不能错误命中。相同身份才能命中，并用底层调用计数证明。
3. 临时最小数据树只改价格文件、或只改成分文件、保持日历不变：旧身份失效/读取前拒绝，不能仍把同calendar hash当有效。测试真实缓存命中行为，不只断言配置字符串可被读取。
4. 不同provider与当前Qlib全局provider冲突在读前明确处理。配置变更后label/factor/segment不混用，或变更被显式拒绝。
5. 保留因果与标签读边界探针：factor最多INNER可见末日，Train标签最多2020-01-08、Valid最多2022-01-10，默认标签尾两日仍有效，h20尾部仍缺失。独立`dev_eval_sanity.py`与`dev_tools_sanity.py`通过（用隔离输出，避免覆盖旧工件）。
6. result写明身份组成、manifest来源、失效策略、配置/多provider限制、测试/耗时/内存及0元。P1串行更新文档/清单并verify=[]后完成共同验收。

## 最终回复

R02-04/05反例修前/修后值和provider调用计数；统一接口及消费者接入；旧缓存失效证据；标签边界/指标保持证据；文件与测试清单、0元、需P1处理的事项。
