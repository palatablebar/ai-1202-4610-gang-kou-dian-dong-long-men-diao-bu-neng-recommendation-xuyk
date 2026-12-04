import sqlite3
from typing import Any, Dict, List, Sequence

from cranecharge.charger_directory.contracts import ChargeBayCatalogItem
from cranecharge.meter_schema_bridge.contracts import ChargeBaySignalBundle, ChargeBayTelemetryPoint
from cranecharge.meter_schema_bridge.meter_compat import (
    crn_compute_srm_guardrail,
    crn_convert_to_canonical_unit,
    crn_resolve_point_in_time_signals,
)


class ChargeBayTelemetryService:
    def __init__(self, crn_conn: sqlite3.Connection) -> None:
        self._crn_conn = crn_conn

    def current_crn_tel_gen(self) -> int:
        crn_row = self._crn_conn.execute(
            "SELECT crn_generation FROM crn_edition_ledger WHERE crn_domain_slot = ?",
            ("telemetry",),
        ).fetchone()
        return int(crn_row[0]) if crn_row else 1

    def active_crn_schema(self) -> str:
        crn_row = self._crn_conn.execute(
            "SELECT crn_state_json FROM crn_runtime_state WHERE crn_state_key = ?",
            ("crn_telemetry_schema",),
        ).fetchone()
        return str(crn_row[0]) if crn_row else "v2"

    def list_crn_points(self) -> List[ChargeBayTelemetryPoint]:
        crn_rows = self._crn_conn.execute(
            "SELECT charger_id, crn_obs_val, crn_obs_unit, crn_schema_ver, crn_sampled_at, crn_arrived_at, crn_exp_arm, crn_arm_impr, crn_arm_fail "
            "FROM crn_telemetry_feed ORDER BY crn_sampled_at ASC, crn_arrived_at ASC"
        ).fetchall()
        return [
            ChargeBayTelemetryPoint(
                charger_id=r[0],
                crn_obs_val=float(r[1]),
                crn_obs_unit=r[2],
                crn_schema_ver=r[3],
                crn_sampled_at=r[4],
                crn_arrived_at=r[5],
                crn_exp_arm=r[6],
                crn_arm_impr=int(r[7]),
                crn_arm_fail=int(r[8]),
            )
            for r in crn_rows
        ]

    def ingest_crn_point(self, crn_payload: Dict[str, Any], crn_at: str) -> Dict[str, Any]:
        crn_tid = str(crn_payload.get("charger_id", crn_payload.get("item_id", ""))).strip()
        crn_u = str(crn_payload.get("unit", "kW")).strip()
        crn_sv = str(crn_payload.get("schema_ver", "v2")).strip()
        crn_sa = str(crn_payload.get("sampled_at", crn_at)).strip()
        crn_ia = str(crn_payload.get("ingested_at", crn_at)).strip()
        crn_rv = float(crn_payload.get("value", crn_payload.get("raw_value", 0.0)))
        crn_cv, crn_cu = crn_convert_to_canonical_unit(crn_rv, crn_u)
        crn_arm = str(crn_payload.get("arm", "")).strip()
        crn_exp = int(crn_payload.get("exposures", 0))
        crn_fl = int(crn_payload.get("failures", 0))
        if not crn_tid:
            raise ValueError("CRN_MISSING_TELEMETRY_ID")
        with self._crn_conn:
            self._crn_conn.execute(
                "INSERT INTO crn_telemetry_feed "
                "(charger_id, crn_obs_val, crn_obs_unit, crn_schema_ver, crn_sampled_at, crn_arrived_at, crn_exp_arm, crn_arm_impr, crn_arm_fail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (crn_tid, crn_rv, crn_u, crn_sv, crn_sa, crn_ia, crn_arm, crn_exp, crn_fl),
            )
            self._crn_conn.execute(
                "INSERT INTO crn_runtime_state (crn_state_key, crn_state_json, crn_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(crn_state_key) DO UPDATE SET crn_state_json=excluded.crn_state_json, crn_updated_at=excluded.crn_updated_at",
                ("crn_telemetry_schema", crn_sv, crn_at),
            )
            self._crn_conn.execute(
                "UPDATE crn_edition_ledger SET crn_generation = crn_generation + 1, crn_updated_at = ? WHERE crn_domain_slot = ?",
                (crn_at, "telemetry"),
            )
        return {
            "charger_id": crn_tid,
            "canonical_value": crn_cv,
            "canonical_unit": crn_cu,
            "schema_ver": crn_sv,
            "telemetry_generation": self.current_crn_tel_gen(),
        }

    def resolve_crn_bundle(self, charger_units: Sequence[ChargeBayCatalogItem], crn_at: str) -> ChargeBaySignalBundle:
        crn_readings = self.list_crn_points()
        crn_res = crn_resolve_point_in_time_signals(charger_units, crn_readings, crn_at)
        crn_grd = crn_compute_srm_guardrail(crn_readings, crn_at)
        return ChargeBaySignalBundle(
            crn_tel_gen=self.current_crn_tel_gen(),
            crn_active_schema=self.active_crn_schema(),
            crn_signals=crn_res,
            crn_guardrail=crn_grd,
        )
