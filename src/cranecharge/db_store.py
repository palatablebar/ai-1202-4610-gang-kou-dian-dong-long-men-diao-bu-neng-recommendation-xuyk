"""港口电动龙门吊补能推荐 SQLite WAL 持久化存储层。"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Dict, Optional, Tuple

DEFAULT_CRN_DB_REL = Path("data/cranecharge_ledger.sqlite3")
CRN_EDITION_SLOTS: Tuple[str, ...] = ("lexicon", "catalog", "restriction", "telemetry")


def resolve_crn_db_path(explicit_path: Optional[str] = None) -> Path:
    """按参数与环境变量 CRANECHARGE_DB_PATH 解析 SQLite 数据库文件路径。"""
    raw_path = explicit_path or os.environ.get("CRANECHARGE_DB_PATH", "").strip()
    if raw_path:
        return Path(raw_path).expanduser()
    return DEFAULT_CRN_DB_REL


def _build_crn_schema_statements() -> Tuple[str, ...]:
    """构造港口电动龙门吊补能推荐所需的 9 张业务与版本台账表 DDL。"""
    return (
        """
        CREATE TABLE IF NOT EXISTS crn_edition_ledger (
            crn_domain_slot TEXT PRIMARY KEY,
            crn_generation INTEGER NOT NULL,
            crn_updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS crn_lexicon_rules (
            crn_rule_id TEXT PRIMARY KEY,
            crn_alias_src TEXT NOT NULL,
            crn_canon_dst TEXT NOT NULL,
            crn_rule_prio INTEGER NOT NULL,
            crn_equiv_grp TEXT NOT NULL,
            crn_eff_start TEXT NOT NULL,
            crn_eff_end TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS crn_active_chargers (
            charger_id TEXT PRIMARY KEY,
            charger_title TEXT NOT NULL,
            yard_block TEXT NOT NULL,
            charger_code TEXT NOT NULL,
            charger_tags_json TEXT NOT NULL,
            power_kw REAL NOT NULL,
            crn_base_score REAL NOT NULL,
            charger_exp_pos INTEGER NOT NULL,
            charger_is_new INTEGER NOT NULL,
            crn_win_start TEXT NOT NULL,
            crn_win_end TEXT NOT NULL,
            charger_meta_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS crn_staged_chargers (
            crn_batch_id TEXT NOT NULL,
            charger_id TEXT NOT NULL,
            crn_snapshot_json TEXT NOT NULL,
            crn_updated_at TEXT NOT NULL,
            PRIMARY KEY (crn_batch_id, charger_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS crn_catalog_snapshots (
            crn_generation INTEGER PRIMARY KEY,
            crn_source_action TEXT NOT NULL,
            crn_updated_at TEXT NOT NULL,
            crn_snapshot_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS crn_restriction_rules (
            charger_id TEXT NOT NULL,
            crn_block_reason TEXT NOT NULL,
            crn_win_start TEXT NOT NULL,
            crn_win_end TEXT NOT NULL,
            crn_is_blocked INTEGER NOT NULL,
            PRIMARY KEY (charger_id, crn_win_start)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS crn_telemetry_feed (
            charger_id TEXT NOT NULL,
            crn_obs_val REAL NOT NULL,
            crn_obs_unit TEXT NOT NULL,
            crn_schema_ver TEXT NOT NULL,
            crn_sampled_at TEXT NOT NULL,
            crn_arrived_at TEXT NOT NULL,
            crn_exp_arm TEXT NOT NULL,
            crn_arm_impr INTEGER NOT NULL,
            crn_arm_fail INTEGER NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS crn_issued_receipts (
            crn_receipt_id TEXT PRIMARY KEY,
            crn_issued_at TEXT NOT NULL,
            crn_query_text TEXT NOT NULL,
            crn_outcome_code TEXT NOT NULL,
            crn_editions_json TEXT NOT NULL,
            crn_edition_digest TEXT NOT NULL,
            crn_result_ids_json TEXT NOT NULL,
            crn_feedback_cnt INTEGER NOT NULL DEFAULT 0,
            crn_conditions_json TEXT NOT NULL DEFAULT '{}'
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS crn_runtime_state (
            crn_state_key TEXT PRIMARY KEY,
            crn_state_json TEXT NOT NULL,
            crn_updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_crn_tel_item ON crn_telemetry_feed (charger_id, crn_sampled_at)",
        "CREATE INDEX IF NOT EXISTS idx_crn_rest_item ON crn_restriction_rules (charger_id, crn_is_blocked)",
    )


class YardPowerLedger:
    """管理港口电动龙门吊补能推荐的 SQLite WAL 连接、表结构初始化与状态统计。"""

    def __init__(self, db_path: Path) -> None:
        self.crn_db_path = Path(db_path)
        self.crn_db_path.parent.mkdir(parents=True, exist_ok=True)
        self._crn_conn: sqlite3.Connection = sqlite3.connect(
            str(self.crn_db_path),
            check_same_thread=False,
            timeout=15.0,
        )
        self._crn_conn.execute("PRAGMA journal_mode=WAL")
        self._crn_conn.execute("PRAGMA synchronous=NORMAL")
        self._crn_conn.execute("PRAGMA foreign_keys=ON")
        self._crn_conn.execute("PRAGMA busy_timeout=5000")
        self.initialize_crn_schema()

    @property
    def connection(self) -> sqlite3.Connection:
        return self._crn_conn

    def initialize_crn_schema(self, init_at: str = "2026-12-01T00:00:00Z") -> None:
        with self._crn_conn:
            for ddl_sql in _build_crn_schema_statements():
                self._crn_conn.execute(ddl_sql)
            self._crn_migrate_receipt_conditions()
            for slot_name in CRN_EDITION_SLOTS:
                self._crn_conn.execute(
                    "INSERT OR IGNORE INTO crn_edition_ledger (crn_domain_slot, crn_generation, crn_updated_at) VALUES (?, ?, ?)",
                    (slot_name, 1, init_at),
                )

    def _crn_migrate_receipt_conditions(self) -> None:
        """旧库补列：回执签发时的查询条件（分区/条数/历史指令），用于词典漂移后的重估核验。"""
        crn_cols = {
            str(row[1])
            for row in self._crn_conn.execute("PRAGMA table_info(crn_issued_receipts)").fetchall()
        }
        if "crn_conditions_json" not in crn_cols:
            self._crn_conn.execute(
                "ALTER TABLE crn_issued_receipts ADD COLUMN crn_conditions_json TEXT NOT NULL DEFAULT '{}'"
            )

    def fetch_crn_counts(self) -> Dict[str, int]:
        """返回关键表当前记录数，用于健康检查与运维巡检。"""
        table_map = {
            "lexicon_rules": "crn_lexicon_rules",
            "chargers": "crn_active_chargers",
            "staged_rows": "crn_staged_chargers",
            "snapshots": "crn_catalog_snapshots",
            "restrictions": "crn_restriction_rules",
            "telemetry_points": "crn_telemetry_feed",
            "receipts": "crn_issued_receipts",
        }
        counts: Dict[str, int] = {}
        for label, tbl_name in table_map.items():
            row = self._crn_conn.execute(f"SELECT COUNT(1) FROM {tbl_name}").fetchone()
            counts[label] = int(row[0]) if row else 0
        return counts

    def read_crn_journal_mode(self) -> str:
        row = self._crn_conn.execute("PRAGMA journal_mode").fetchone()
        return str(row[0]).lower() if row else "unknown"

    def close(self) -> None:
        if self._crn_conn is not None:
            self._crn_conn.close()
