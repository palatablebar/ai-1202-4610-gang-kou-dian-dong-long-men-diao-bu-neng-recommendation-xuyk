import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

from cranecharge.yard_query.contracts import ChargeBayParsedQuery
from cranecharge.grid_load_guard.contracts import ChargeBayVisibilitySnapshot
from cranecharge.charge_ranker.contracts import ChargeBayRankingPlan
from cranecharge.shift_receipt.contracts import ChargeBayEditionVector, ChargeBayReceiptCheck, ShiftVoucher
from cranecharge.shift_receipt.energy_audit import (
    crn_atomic_write_json,
    crn_build_receipt_id,
    crn_compare_editions,
    crn_compute_edition_digest,
)


class ChargeBayStaleReceiptError(RuntimeError):
    def __init__(self, crn_chk: ChargeBayReceiptCheck) -> None:
        super().__init__(crn_chk.crn_block_reason)
        self.crn_check = crn_chk


class ChargeBayAuditService:
    def __init__(self, crn_conn: sqlite3.Connection) -> None:
        self._crn_conn = crn_conn

    def read_crn_editions(self) -> ChargeBayEditionVector:
        crn_rows = self._crn_conn.execute("SELECT crn_domain_slot, crn_generation FROM crn_edition_ledger").fetchall()
        crn_vals = {str(sl): int(gn) for sl, gn in crn_rows}
        return ChargeBayEditionVector(
            crn_lex_g=crn_vals.get("lexicon", 1),
            crn_cat_g=crn_vals.get("catalog", 1),
            crn_res_g=crn_vals.get("restriction", 1),
            crn_tel_g=crn_vals.get("telemetry", 1),
        )

    def issue_crn_receipt(
        self,
        crn_parsed: ChargeBayParsedQuery,
        crn_vis: ChargeBayVisibilitySnapshot,
        crn_plan: ChargeBayRankingPlan,
        crn_cat_gen: int,
        crn_tel_gen: int,
        crn_at: str,
        crn_export: Optional[Path] = None,
    ) -> ShiftVoucher:
        crn_editions = ChargeBayEditionVector(
            crn_lex_g=crn_parsed.crn_lex_gen,
            crn_cat_g=crn_cat_gen,
            crn_res_g=crn_vis.crn_rest_gen,
            crn_tel_g=crn_tel_gen,
        )
        crn_iids = tuple(e.charger_id for e in crn_plan.crn_entries)
        crn_dig = crn_compute_edition_digest(crn_editions, crn_iids, crn_plan.crn_outcome_code)
        crn_rid = crn_build_receipt_id(crn_at, crn_parsed.charger_query, crn_dig)
        with self._crn_conn:
            self._crn_conn.execute(
                "INSERT OR REPLACE INTO crn_issued_receipts "
                "(crn_receipt_id, crn_issued_at, crn_query_text, crn_outcome_code, crn_editions_json, crn_edition_digest, crn_result_ids_json, crn_feedback_cnt) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT crn_feedback_cnt FROM crn_issued_receipts WHERE crn_receipt_id = ?), 0))",
                (
                    crn_rid,
                    crn_at,
                    crn_parsed.charger_query,
                    crn_plan.crn_outcome_code,
                    json.dumps(crn_editions.serialize_crn_editions(), sort_keys=True),
                    crn_dig,
                    json.dumps(list(crn_iids), ensure_ascii=False),
                    crn_rid,
                ),
            )
        crn_slip = ShiftVoucher(
            crn_receipt_id=crn_rid,
            crn_issued_at=crn_at,
            crn_query_text=crn_parsed.charger_query,
            crn_outcome_code=crn_plan.crn_outcome_code,
            crn_editions=crn_editions,
            crn_edition_digest=crn_dig,
            crn_item_ids=crn_iids,
            crn_feedback_cnt=0,
        )
        if crn_export is not None:
            crn_atomic_write_json(crn_export, crn_slip.serialize_crn_receipt())
        return crn_slip

    def load_crn_receipt(self, crn_receipt_id: str) -> Optional[ShiftVoucher]:
        crn_row = self._crn_conn.execute(
            "SELECT crn_receipt_id, crn_issued_at, crn_query_text, crn_outcome_code, crn_editions_json, crn_edition_digest, crn_result_ids_json, crn_feedback_cnt "
            "FROM crn_issued_receipts WHERE crn_receipt_id = ?",
            (crn_receipt_id,),
        ).fetchone()
        if crn_row is None:
            return None
        crn_ed = json.loads(crn_row[4])
        return ShiftVoucher(
            crn_receipt_id=crn_row[0],
            crn_issued_at=crn_row[1],
            crn_query_text=crn_row[2],
            crn_outcome_code=crn_row[3],
            crn_editions=ChargeBayEditionVector(
                crn_lex_g=int(crn_ed["lexicon"]),
                crn_cat_g=int(crn_ed["catalog"]),
                crn_res_g=int(crn_ed["restriction"]),
                crn_tel_g=int(crn_ed["telemetry"]),
            ),
            crn_edition_digest=crn_row[5],
            crn_item_ids=tuple(json.loads(crn_row[6])),
            crn_feedback_cnt=int(crn_row[7]),
        )

    def verify_crn_receipt(self, crn_receipt_id: str) -> ChargeBayReceiptCheck:
        crn_slip = self.load_crn_receipt(crn_receipt_id)
        if crn_slip is None:
            return ChargeBayReceiptCheck(crn_receipt_id=crn_receipt_id, crn_valid=False, crn_block_reason="CRN_RECEIPT_NOT_FOUND")
        crn_live = self.read_crn_editions()
        return crn_compare_editions(crn_receipt_id, crn_slip.crn_editions, crn_live)

    def submit_crn_feedback(self, crn_receipt_id: str, crn_note: str, crn_at: str) -> Dict[str, Any]:
        crn_chk = self.verify_crn_receipt(crn_receipt_id)
        if not crn_chk.crn_valid:
            raise ChargeBayStaleReceiptError(crn_chk)
        with self._crn_conn:
            self._crn_conn.execute(
                "UPDATE crn_issued_receipts SET crn_feedback_cnt = crn_feedback_cnt + 1 WHERE crn_receipt_id = ?",
                (crn_receipt_id,),
            )
            self._crn_conn.execute(
                "INSERT INTO crn_runtime_state (crn_state_key, crn_state_json, crn_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(crn_state_key) DO UPDATE SET crn_state_json=excluded.crn_state_json, crn_updated_at=excluded.crn_updated_at",
                (f"crn_fb:{crn_receipt_id}", json.dumps({"note": crn_note, "at": crn_at}, ensure_ascii=False), crn_at),
            )
        crn_upd = self.load_crn_receipt(crn_receipt_id)
        return {
            "receipt_id": crn_receipt_id,
            "accepted": True,
            "feedback_count": crn_upd.crn_feedback_cnt if crn_upd else 1,
            "live_editions": crn_chk.crn_live_ed,
        }
