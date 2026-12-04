# 港口电动龙门吊补能推荐架构与工程深度登记

- **所属领域**：AI/ML — 搜索与推荐（线上特征版本兼容与兜底）
- **服务角色**：面向集装箱堆场能源调度员，承接龙门吊换班错峰充电桩位请求并输出平滑兼容电表特征换版的补能桩位排序建议
- **运行依赖**：Python 3.11 纯标准库（零第三方依赖），持久化基于 SQLite WAL 与原子 JSON 导出
- **跨模块版本传播**：词典（lexicon）、目录（catalog）、限制/授权（restriction）、遥测（telemetry）四维世代号经 SQLite 台账单调推进，并在回执核验与反馈提交时严格校对

## 功能模块

| 编号 | 模块名称 | 职责摘要 | 核心文件 | 验证测试 |
| --- | --- | --- | --- | --- |
| M1 | 堆场箱区指令解析 | 规整龙门吊机型与箱区缩写并保留原文字符位置。 | `src/cranecharge/yard_query/contracts.py`, `src/cranecharge/yard_query/bay_terms.py`, `src/cranecharge/yard_query/service.py` | `tests/test_yard_query.py` |
| M2 | 桩位目录增量与回滚 | 暂存桩位变更、隔离坏行并按世代乐观锁发布回滚。 | `src/cranecharge/charger_directory/contracts.py`, `src/cranecharge/charger_directory/bay_editions.py`, `src/cranecharge/charger_directory/service.py` | `tests/test_charger_directory.py` |
| M3 | 变电负荷与故障锁桩 | 按半开峰谷时段与过载熔断状态拦截禁用桩位。 | `src/cranecharge/grid_load_guard/contracts.py`, `src/cranecharge/grid_load_guard/breaker_fence.py`, `src/cranecharge/grid_load_guard/service.py` | `tests/test_grid_load_guard.py` |
| M4 | 箱区距离与接口召回 | 融合接口规范倒排与箱区通道近邻两路秩次得分。 | `src/cranecharge/bay_recall/contracts.py`, `src/cranecharge/bay_recall/corridor_recall.py`, `src/cranecharge/bay_recall/service.py` | `tests/test_bay_recall.py` |
| M5 | 电表特征双版兼容 | 精确换算 v1(kWh/15m) 与 v2(kW) 功率读数、Welford 归约及断连兜底。 | `src/cranecharge/meter_schema_bridge/contracts.py`, `src/cranecharge/meter_schema_bridge/meter_compat.py`, `src/cranecharge/meter_schema_bridge/service.py` | `tests/test_meter_schema_bridge.py` |
| M6 | 错峰补能桩位排序 | 融合电价谷段收益、功率余量与换班行走距离排序。 | `src/cranecharge/charge_ranker/contracts.py`, `src/cranecharge/charge_ranker/valley_rank.py`, `src/cranecharge/charge_ranker/service.py` | `tests/test_charge_ranker.py` |
| M7 | 换班补能回执核验 | 签发绑定电表 schema 版本的回执并在换版后失效旧结果。 | `src/cranecharge/shift_receipt/contracts.py`, `src/cranecharge/shift_receipt/energy_audit.py`, `src/cranecharge/shift_receipt/service.py` | `tests/test_shift_receipt.py` |

## 深度陷阱登记表

| 陷阱编号 | 业务边界与故障场景 | 处理位置 | 验证测试 |
| --- | --- | --- | --- |
| TRAP-10 | 多源读数采用主/辅不同计量单位时，统一换算至标准基准量纲并保留原始来源 | `src/cranecharge/meter_schema_bridge/meter_compat.py` | `tests/test_meter_schema_bridge.py::TestChargeBayTelemetry::test_unit_conversion_to_canonical` |
| TRAP-15 | 按采样时间与到达时间双时点过滤遥测读数，阻断晚到或未来读数泄漏进当前查询 | `src/cranecharge/meter_schema_bridge/meter_compat.py` | `tests/test_meter_schema_bridge.py::TestChargeBayTelemetry::test_point_in_time_excludes_future_ingested` |
| TRAP-17 | 实测读数缺失或跨版本未覆盖时回落目录基线值，并记录可追溯降级理由 | `src/cranecharge/meter_schema_bridge/meter_compat.py` | `tests/test_meter_schema_bridge.py::TestChargeBayTelemetry::test_missing_signal_fallback_to_baseline` |
| TRAP-19 | 禁售与授权有效窗口严格按左闭右开 [start, end) 判定，起止边界不误放也不误杀 | `src/cranecharge/grid_load_guard/breaker_fence.py` | `tests/test_grid_load_guard.py::TestChargeBayRestriction::test_half_open_window_boundary` |
| TRAP-23 | 目录发布与回滚校验预期世代号（乐观锁），冲突返回冲突异常，回滚时世代继续单调递增 | `src/cranecharge/charger_directory/service.py` | `tests/test_charger_directory.py::TestChargeBayCatalog::test_optimistic_lock_and_monotonic_restore` |
| TRAP-26 | 回执与审计快照经临时文件刷盘后原子替换写入，服务重启后可完整回读状态 | `src/cranecharge/shift_receipt/energy_audit.py` | `tests/test_shift_receipt.py::TestChargeBayAudit::test_atomic_receipt_export_and_reload` |
| TRAP-32 | 双通道原始分数量纲差异放大数倍时，秩融合排序顺序保持稳定不失真 | `src/cranecharge/bay_recall/corridor_recall.py` | `tests/test_bay_recall.py::TestChargeBayRecall::test_rrf_scale_invariance` |
| TRAP-35 | 回执绑定词典/目录/限制/遥测四维世代摘要，任一上游变更后沿用旧回执立即拦截 | `src/cranecharge/shift_receipt/service.py` | `tests/test_shift_receipt.py::TestChargeBayAudit::test_stale_receipt_rejected_after_mutation` |
| TRAP-42 | 结合词条倒排与代码编码双路召回并采用倒数秩融合（RRF）生成稳定候选集 | `src/cranecharge/bay_recall/corridor_recall.py` | `tests/test_bay_recall.py::TestChargeBayRecall::test_dual_channel_rrf_fusion` |
| TRAP-43 | 禁售/停权规则独立于目录快照持久化，目录回滚至旧世代后不会复活已禁售项 | `src/cranecharge/grid_load_guard/service.py` | `tests/test_grid_load_guard.py::TestChargeBayRestriction::test_restriction_survives_catalog_restore` |
| TRAP-50 | 监测实验分组流量配比偏斜（SRM）及异常失败率，超阈值立即触发护栏告警与熔断 | `src/cranecharge/meter_schema_bridge/meter_compat.py` | `tests/test_meter_schema_bridge.py::TestChargeBayTelemetry::test_srm_guardrail_breach_detection` |
| TRAP-54 | 脏查询、空白字符或过期凭据进入请求链时优雅退化并返回清晰可观测状态，不崩溃 | `src/cranecharge/yard_query/service.py` | `tests/test_yard_query.py::TestChargeBayLexicon::test_dirty_query_graceful_degradation` |
