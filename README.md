> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 港口电动龙门吊补能推荐（`cranecharge`）

面向**集装箱堆场能源调度员**的纯 Python 3.11 标准库后端服务，围绕**龙门吊换班错峰充电桩位请求**提供在线检索、目录暂存发布与回滚、禁售与窗口校验、双时点遥测兼容及回执审计能力，最终输出**平滑兼容电表特征换版的补能桩位排序建议**。

## 核心特性

- **零第三方依赖**：全程仅使用 Python 3.11 标准库（`sqlite3`、`http.server.ThreadingHTTPServer`、`dataclasses`、`argparse`、`unittest`），无需联网装包。
- **持久化状态与版本传播**：内置 SQLite WAL 账本与原子 JSON 回执导出，维护 `lexicon`、`catalog`、`restriction`、`telemetry` 四维世代号。
- **双形态交互**：提供结构化 CLI 子命令与 JSON HTTP API，内置 `sample_data/baseline_seed.json` 与 `sample_data/dirty_scenario.json`。

## 模块结构

- **M1 `yard_query`（堆场箱区指令解析）**：规整龙门吊机型与箱区缩写并保留原文字符位置；历史指令按时刻过滤、按设备键继承充电条件，并记录多解简称。
- **M2 `charger_directory`（桩位目录增量与回滚）**：暂存桩位变更、隔离坏行并按世代乐观锁发布回滚。
- **M3 `grid_load_guard`（变电负荷与故障锁桩）**：按半开峰谷时段与过载熔断状态拦截禁用桩位。
- **M4 `bay_recall`（箱区距离与接口召回）**：融合接口规范倒排与箱区通道近邻两路秩次得分；多解简称按各解释召回交集签发。
- **M5 `meter_schema_bridge`（电表特征双版兼容）**：精确换算 v1(kWh/15m) 与 v2(kW) 功率读数、Welford 归约及断连兜底。
- **M6 `charge_ranker`（错峰补能桩位排序）**：融合电价谷段收益、功率余量与换班行走距离排序。
- **M7 `shift_receipt`（换班补能回执核验）**：签发绑定电表 schema 版本与签发时查询条件的回执，词典更新仅令可派桩位有变的旧回执失效。

## 快速开始

```bash
# 1. 初始化数据并检查状态
PYTHONPATH=src python3 -m cranecharge init-db
PYTHONPATH=src python3 -m cranecharge status

# 2. 执行常规查询与脏数据退化演示
PYTHONPATH=src python3 -m cranecharge recommend-chargers --query "轮胎吊快充位 换班" --at "2026-12-02T10:00:00Z"
PYTHONPATH=src python3 -m cranecharge demo-dirty

# 3. 启动 HTTP 服务（默认端口 18249）
PYTHONPATH=src python3 -m cranecharge serve --host 0.0.0.0 --port 18249
```

## 运行测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
pytest -q
```

## Docker Compose 部署

```bash
docker compose up -d --build
curl -s http://127.0.0.1:18249/healthz
```

更多契约与运维细节请参阅 `docs/SPEC.md`、`docs/DEPTH.md` 与 `docs/RUNBOOK.md`。
