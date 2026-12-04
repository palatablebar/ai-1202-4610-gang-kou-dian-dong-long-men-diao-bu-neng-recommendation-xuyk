# 港口电动龙门吊补能推荐接口与数据契约规范

## 1. 服务定位

- **包名**：`cranecharge`
- **使用角色**：集装箱堆场能源调度员
- **主业务对象**：龙门吊换班错峰充电桩位请求
- **主业务结果**：平滑兼容电表特征换版的补能桩位排序建议
- **核心指标字段**：`power_kw`（标准单位 `kW`，兼容辅助单位 `kWh_15m`，换算倍率 `4.0`）
- **业务分区字段**：`yard_block`

## 2. SQLite WAL 数据表清单

| 表名 | 角色 | 主键 / 唯一约束 |
| --- | --- | --- |
| `crn_edition_ledger` | 四维世代台账（lexicon/catalog/restriction/telemetry） | `PRIMARY KEY (crn_domain_slot)` |
| `crn_lexicon_rules` | 词典映射与生效时间窗规则 | `PRIMARY KEY (crn_rule_id)` |
| `crn_active_chargers` | 在线主目录记录 | `PRIMARY KEY (charger_id)` |
| `crn_staged_chargers` | 暂存待发布批次（坏行已隔离） | `PRIMARY KEY (crn_batch_id, charger_id)` |
| `crn_catalog_snapshots` | 历史目录世代全量快照 | `PRIMARY KEY (crn_generation)` |
| `crn_restriction_rules` | 禁售/停权独立约束表（不随目录回滚覆盖） | `PRIMARY KEY (charger_id, crn_win_start)` |
| `crn_telemetry_feed` | 双时点（采样/到达）遥测与实验观测流水 | 索引 `(charger_id, crn_sampled_at)` |
| `crn_issued_receipts` | 已签发回执、四维世代摘要与签发时查询条件（`crn_conditions_json`：分区/条数/历史指令）台账 | `PRIMARY KEY (crn_receipt_id)` |
| `crn_runtime_state` | 授权凭据、Schema 版本与熔断开关状态 | `PRIMARY KEY (crn_state_key)` |

## 3. HTTP API 端点与状态码

- `GET /healthz` → `200 OK`：返回 WAL 模式、各表计数、四维世代与熔断状态。
- `GET /routes` → `200 OK`：返回全部已注册路由清单。
- `GET /api/v1/editions` → `200 OK`：返回当前四维世代号与有效 Schema。
- `GET|POST /api/v1/chargers` → `200 OK`：执行主查询，返回 `charger_options`、词典解析（含 `ambiguities` 多解简称、`device_keys` 设备键与 `context_trace` 继承轨迹）、可见性决策、召回轨迹、遥测摘要及绑定世代的 `receipt`（含签发时 `query_conditions`）。
  - 历史指令 `history` 支持纯文本、`"2026-12-02T09:00:00Z|指令文本"` 前缀或 `{"text","at"}` 对象；**晚于查询时刻 `at` 的指令不参与简称消歧**，当前查询与历史指令设备不相交时旧指令充电条件不再继承。
  - 简称在查询时刻仍有多种解释时，候选桩必须在**每一种解释**下都可召回才可签进回执；交集为空返回 `CRN_NEED_CHARGE_CONDITIONS` 并在 `grounded_answer` 提示补充充电条件。
- `POST /api/v1/lexicon` → `200 OK` / `400 Bad Request`：写入或更新词典规则并递增 `lexicon` 世代。
- `POST /api/v1/catalog/stage` → `200 OK`：校验待发布批次，合法行写入暂存表，非法行原样返回至 `rejected`。
- `POST /api/v1/catalog/publish` → `200 OK` / `409 Conflict`：校验 `expected_generation` 乐观锁后签发新世代。
- `POST /api/v1/catalog/restore` → `200 OK` / `409 Conflict`：按历史快照恢复主目录并继续递增目录世代号，保留独立禁售约束。
- `POST /api/v1/restrictions` / `POST /api/v1/grants` / `POST /api/v1/telemetry` → `200 OK`：分别推进 `restriction` / `telemetry` 世代。
- `GET /api/v1/receipts/<receipt_id>` → `200 OK`（有效） / `409 Conflict`（世代已漂移） / `404 Not Found`。目录/限制/遥测世代漂移即判失配；**仅词典世代漂移时，以签发时留存的查询条件重估可派桩位集合，集合不变则回执仍有效**（`lexicon_revalidated=true`），集合有变返回 `CRN_STALE_LEXICON_DRIFT`。
- `POST /api/v1/receipts/<receipt_id>/feedback` → `200 OK` / `409 Conflict`（陈旧回执拦截）。

## 4. CLI 子命令约定

- `python3 -m cranecharge init-db [--force]`：建表并幂等装载 `sample_data/baseline_seed.json`。
- `python3 -m cranecharge status`：打印当前数据库状态与四维世代。
- `python3 -m cranecharge recommend-chargers --query "..." [--at ...] [--zone ...] [--history "2026-12-02T09:00:00Z|轮胎吊快充位 换班"]`：执行单次查询并输出结构化 JSON；`--history` 可多次传入，时间戳前缀可选。
- `python3 -m cranecharge demo-dirty`：一键演示脏查询退化、零结果轨迹与坏行隔离。
- `python3 -m cranecharge stage / publish / restore / verify-receipt / feedback`：直接从终端验证目录发布、回滚与回执防漂移。
