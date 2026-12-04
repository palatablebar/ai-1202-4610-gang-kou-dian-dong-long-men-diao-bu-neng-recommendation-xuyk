import json
import sqlite3
from typing import Any, Dict, List, Sequence

from cranecharge.charger_directory.contracts import ChargeBayCatalogItem, ChargeBayEditionRecord, ChargeBayStageSummary
from cranecharge.charger_directory.bay_editions import (
    crn_deserialize_catalog,
    crn_serialize_catalog,
    crn_validate_stage_rows,
)


class ChargeBayCatalogConflictError(RuntimeError):
    pass


class ChargeBayCatalogService:
    def __init__(self, crn_conn: sqlite3.Connection) -> None:
        self._crn_conn = crn_conn

    def current_crn_cat_gen(self) -> int:
        crn_row = self._crn_conn.execute(
            "SELECT crn_generation FROM crn_edition_ledger WHERE crn_domain_slot = ?",
            ("catalog",),
        ).fetchone()
        return int(crn_row[0]) if crn_row else 1

    def list_crn_items(self) -> List[ChargeBayCatalogItem]:
        crn_rows = self._crn_conn.execute(
            "SELECT charger_id, charger_title, yard_block, charger_code, charger_tags_json, power_kw, "
            "crn_base_score, charger_exp_pos, charger_is_new, crn_win_start, crn_win_end, charger_meta_json "
            "FROM crn_active_chargers ORDER BY charger_id ASC"
        ).fetchall()
        return [
            ChargeBayCatalogItem(
                charger_id=r[0],
                charger_title=r[1],
                yard_block=r[2],
                charger_code=r[3],
                crn_tags=tuple(json.loads(r[4])),
                power_kw=float(r[5]),
                crn_base_score=float(r[6]),
                charger_exp_pos=int(r[7]),
                charger_is_new=bool(r[8]),
                crn_win_start=r[9],
                crn_win_end=r[10],
                crn_meta=json.loads(r[11]),
            )
            for r in crn_rows
        ]

    def stage_crn_batch(self, crn_batch_id: str, crn_rows: Sequence[Dict[str, Any]], crn_at: str) -> ChargeBayStageSummary:
        crn_bid = crn_batch_id.strip()
        if not crn_bid:
            raise ValueError("CRN_EMPTY_BATCH_ID")
        crn_ok, crn_bad = crn_validate_stage_rows(crn_rows)
        with self._crn_conn:
            self._crn_conn.execute("DELETE FROM crn_staged_chargers WHERE crn_batch_id = ?", (crn_bid,))
            for charger_unit in crn_ok:
                self._crn_conn.execute(
                    "INSERT INTO crn_staged_chargers (crn_batch_id, charger_id, crn_snapshot_json, crn_updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (crn_bid, charger_unit.charger_id, json.dumps(charger_unit.serialize_crn_item(), ensure_ascii=False), crn_at),
                )
        return ChargeBayStageSummary(crn_batch_id=crn_bid, crn_accepted_n=len(crn_ok), crn_rejected_rows=tuple(crn_bad))

    def _save_crn_snapshot(self, crn_gen: int, crn_act: str, crn_at: str) -> ChargeBayEditionRecord:
        crn_cur = self.list_crn_items()
        crn_blob = crn_serialize_catalog(crn_cur)
        self._crn_conn.execute(
            "INSERT OR REPLACE INTO crn_catalog_snapshots (crn_generation, crn_source_action, crn_updated_at, crn_snapshot_json) "
            "VALUES (?, ?, ?, ?)",
            (crn_gen, crn_act, crn_at, crn_blob),
        )
        return ChargeBayEditionRecord(crn_generation=crn_gen, crn_item_n=len(crn_cur), crn_source_action=crn_act, crn_pub_at=crn_at)

    def _upsert_crn_row(self, charger_unit: ChargeBayCatalogItem) -> None:
        self._crn_conn.execute(
            "INSERT INTO crn_active_chargers "
            "(charger_id, charger_title, yard_block, charger_code, charger_tags_json, power_kw, "
            "crn_base_score, charger_exp_pos, charger_is_new, crn_win_start, crn_win_end, charger_meta_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(charger_id) DO UPDATE SET "
            "charger_title=excluded.charger_title, yard_block=excluded.yard_block, charger_code=excluded.charger_code, "
            "charger_tags_json=excluded.charger_tags_json, power_kw=excluded.power_kw, "
            "crn_base_score=excluded.crn_base_score, charger_exp_pos=excluded.charger_exp_pos, "
            "charger_is_new=excluded.charger_is_new, crn_win_start=excluded.crn_win_start, "
            "crn_win_end=excluded.crn_win_end, charger_meta_json=excluded.charger_meta_json",
            (
                charger_unit.charger_id,
                charger_unit.charger_title,
                charger_unit.yard_block,
                charger_unit.charger_code,
                json.dumps(list(charger_unit.crn_tags), ensure_ascii=False),
                charger_unit.power_kw,
                charger_unit.crn_base_score,
                charger_unit.charger_exp_pos,
                1 if charger_unit.charger_is_new else 0,
                charger_unit.crn_win_start,
                charger_unit.crn_win_end,
                json.dumps(charger_unit.crn_meta, ensure_ascii=False),
            ),
        )

    def publish_crn_batch(self, crn_batch_id: str, crn_exp_gen: int, crn_at: str) -> ChargeBayEditionRecord:
        crn_live = self.current_crn_cat_gen()
        if int(crn_exp_gen) != crn_live:
            raise ChargeBayCatalogConflictError(f"CRN_STALE_GENERATION: expected={crn_exp_gen} live={crn_live}")
        crn_staged = self._crn_conn.execute(
            "SELECT crn_snapshot_json FROM crn_staged_chargers WHERE crn_batch_id = ? ORDER BY charger_id ASC",
            (crn_batch_id,),
        ).fetchall()
        if not crn_staged:
            raise ValueError(f"CRN_EMPTY_STAGE_BATCH: {crn_batch_id}")
        with self._crn_conn:
            crn_has = self._crn_conn.execute("SELECT 1 FROM crn_catalog_snapshots WHERE crn_generation = ?", (crn_live,)).fetchone()
            if crn_has is None:
                self._save_crn_snapshot(crn_live, "baseline", crn_at)
            for (crn_pstr,) in crn_staged:
                charger_unit = crn_deserialize_catalog("[" + crn_pstr + "]")[0]
                self._upsert_crn_row(charger_unit)
            self._crn_conn.execute("DELETE FROM crn_staged_chargers WHERE crn_batch_id = ?", (crn_batch_id,))
            crn_next = crn_live + 1
            self._crn_conn.execute(
                "UPDATE crn_edition_ledger SET crn_generation = ?, crn_updated_at = ? WHERE crn_domain_slot = ?",
                (crn_next, crn_at, "catalog"),
            )
            return self._save_crn_snapshot(crn_next, f"publish:{crn_batch_id}", crn_at)

    def restore_crn_generation(self, crn_target_gen: int, crn_exp_gen: int, crn_at: str) -> ChargeBayEditionRecord:
        crn_live = self.current_crn_cat_gen()
        if int(crn_exp_gen) != crn_live:
            raise ChargeBayCatalogConflictError(f"CRN_STALE_GENERATION: expected={crn_exp_gen} live={crn_live}")
        crn_snap = self._crn_conn.execute(
            "SELECT crn_snapshot_json FROM crn_catalog_snapshots WHERE crn_generation = ?",
            (int(crn_target_gen),),
        ).fetchone()
        if crn_snap is None:
            raise ValueError(f"CRN_UNKNOWN_SNAPSHOT: {crn_target_gen}")
        charger_units = crn_deserialize_catalog(crn_snap[0])
        with self._crn_conn:
            self._crn_conn.execute("DELETE FROM crn_active_chargers")
            for charger_unit in charger_units:
                self._upsert_crn_row(charger_unit)
            crn_next = crn_live + 1
            self._crn_conn.execute(
                "UPDATE crn_edition_ledger SET crn_generation = ?, crn_updated_at = ? WHERE crn_domain_slot = ?",
                (crn_next, crn_at, "catalog"),
            )
            return self._save_crn_snapshot(crn_next, f"restore:{crn_target_gen}", crn_at)
