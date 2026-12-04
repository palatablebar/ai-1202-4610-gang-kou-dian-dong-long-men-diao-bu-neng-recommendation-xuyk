import json
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from cranecharge.charger_directory.contracts import ChargeBayCatalogItem
from cranecharge.grid_load_guard.contracts import (
    ChargeBayAccessGrant,
    ChargeBayRestrictionRule,
    ChargeBayVisibilitySnapshot,
)
from cranecharge.grid_load_guard.breaker_fence import crn_evaluate_visibility


class ChargeBayRestrictionService:
    def __init__(self, crn_conn: sqlite3.Connection) -> None:
        self._crn_conn = crn_conn

    def current_crn_rest_gen(self) -> int:
        crn_row = self._crn_conn.execute(
            "SELECT crn_generation FROM crn_edition_ledger WHERE crn_domain_slot = ?",
            ("restriction",),
        ).fetchone()
        return int(crn_row[0]) if crn_row else 1

    def list_crn_restrictions(self) -> List[ChargeBayRestrictionRule]:
        crn_rows = self._crn_conn.execute(
            "SELECT charger_id, crn_block_reason, crn_win_start, crn_win_end, crn_is_blocked "
            "FROM crn_restriction_rules ORDER BY charger_id ASC, crn_win_start ASC"
        ).fetchall()
        return [
            ChargeBayRestrictionRule(
                charger_id=r[0],
                crn_block_reason=r[1],
                crn_win_start=r[2],
                crn_win_end=r[3],
                crn_is_blocked=bool(r[4]),
            )
            for r in crn_rows
        ]

    def set_crn_restriction(self, crn_payload: Dict[str, Any], crn_at: str) -> Dict[str, Any]:
        crn_tid = str(crn_payload.get("charger_id", crn_payload.get("item_id", ""))).strip()
        crn_rc = str(crn_payload.get("reason", crn_payload.get("reason_code", "CRN_MANUAL_HOLD"))).strip()
        crn_ws = str(crn_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        crn_we = str(crn_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        crn_sp = bool(crn_payload.get("suspended", True))
        if not crn_tid or crn_we <= crn_ws:
            raise ValueError("CRN_INVALID_RESTRICTION")
        with self._crn_conn:
            self._crn_conn.execute(
                "INSERT INTO crn_restriction_rules (charger_id, crn_block_reason, crn_win_start, crn_win_end, crn_is_blocked) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(charger_id, crn_win_start) DO UPDATE SET "
                "crn_block_reason=excluded.crn_block_reason, crn_win_end=excluded.crn_win_end, crn_is_blocked=excluded.crn_is_blocked",
                (crn_tid, crn_rc, crn_ws, crn_we, 1 if crn_sp else 0),
            )
            self._crn_conn.execute(
                "UPDATE crn_edition_ledger SET crn_generation = crn_generation + 1, crn_updated_at = ? WHERE crn_domain_slot = ?",
                (crn_at, "restriction"),
            )
        return {"charger_id": crn_tid, "suspended": crn_sp, "restriction_generation": self.current_crn_rest_gen()}

    def upsert_crn_grant(self, crn_payload: Dict[str, Any], crn_at: str) -> Dict[str, Any]:
        crn_uid = str(crn_payload.get("user_id", "")).strip()
        crn_ten = str(crn_payload.get("tenant", "")).strip()
        crn_rol = str(crn_payload.get("role", "")).strip()
        crn_ws = str(crn_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        crn_we = str(crn_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        crn_rev = bool(crn_payload.get("revoked", False))
        if not crn_uid or crn_we <= crn_ws:
            raise ValueError("CRN_INVALID_GRANT")
        crn_k = f"crn_grant:{crn_uid}"
        crn_doc = json.dumps(
            {"user_id": crn_uid, "tenant": crn_ten, "role": crn_rol, "win_start": crn_ws, "win_end": crn_we, "revoked": crn_rev},
            ensure_ascii=False,
        )
        with self._crn_conn:
            self._crn_conn.execute(
                "INSERT INTO crn_runtime_state (crn_state_key, crn_state_json, crn_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(crn_state_key) DO UPDATE SET crn_state_json=excluded.crn_state_json, crn_updated_at=excluded.crn_updated_at",
                (crn_k, crn_doc, crn_at),
            )
            self._crn_conn.execute(
                "UPDATE crn_edition_ledger SET crn_generation = crn_generation + 1, crn_updated_at = ? WHERE crn_domain_slot = ?",
                (crn_at, "restriction"),
            )
        return {"user_id": crn_uid, "revoked": crn_rev, "restriction_generation": self.current_crn_rest_gen()}

    def get_crn_grant(self, crn_uid: Optional[str]) -> Optional[ChargeBayAccessGrant]:
        if not crn_uid:
            return None
        crn_row = self._crn_conn.execute(
            "SELECT crn_state_json FROM crn_runtime_state WHERE crn_state_key = ?",
            (f"crn_grant:{crn_uid}",),
        ).fetchone()
        if crn_row is None:
            return None
        crn_d = json.loads(crn_row[0])
        return ChargeBayAccessGrant(
            crn_user_id=str(crn_d["user_id"]),
            crn_tenant=str(crn_d["tenant"]),
            crn_role=str(crn_d["role"]),
            crn_win_start=str(crn_d["win_start"]),
            crn_win_end=str(crn_d["win_end"]),
            crn_revoked=bool(crn_d["revoked"]),
        )

    def evaluate_crn_items(
        self,
        charger_units: Sequence[ChargeBayCatalogItem],
        crn_at: str,
        crn_uid: Optional[str] = None,
    ) -> ChargeBayVisibilitySnapshot:
        crn_gr = self.get_crn_grant(crn_uid)
        crn_vids, crn_blk, crn_am, crn_mr = crn_evaluate_visibility(
            charger_units, self.list_crn_restrictions(), crn_at, crn_grant=crn_gr
        )
        return ChargeBayVisibilitySnapshot(
            crn_rest_gen=self.current_crn_rest_gen(),
            crn_visible_ids=tuple(crn_vids),
            crn_blocked=tuple(crn_blk),
            crn_all_masked=crn_am,
            crn_mask_reason=crn_mr,
        )
