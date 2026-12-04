"""港口电动龙门吊补能推荐主业务编排管道：串联 7 个独立子包并维护四维版本同步。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from cranecharge.db_store import YardPowerLedger
from cranecharge.yard_query.bay_terms import crn_parse_directive
from cranecharge.yard_query.service import ChargeBayLexiconService
from cranecharge.charger_directory.service import ChargeBayCatalogConflictError, ChargeBayCatalogService
from cranecharge.grid_load_guard.service import ChargeBayRestrictionService
from cranecharge.bay_recall.service import ChargeBayRecallService
from cranecharge.meter_schema_bridge.service import ChargeBayTelemetryService
from cranecharge.charge_ranker.service import ChargeBayRankerService
from cranecharge.shift_receipt.service import ChargeBayAuditService, ChargeBayStaleReceiptError


class ChargerPlanPipeline:
    """负责港口电动龙门吊补能推荐的在线检索、暂存发布、回滚、禁售更新与回执核验。"""

    def __init__(self, store: YardPowerLedger) -> None:
        self.crn_store = store
        self.crn_lock = threading.RLock()
        conn = store.connection
        self.crn_lexicon = ChargeBayLexiconService(conn)
        self.crn_catalog = ChargeBayCatalogService(conn)
        self.crn_restriction = ChargeBayRestrictionService(conn)
        self.crn_recall = ChargeBayRecallService()
        self.crn_telemetry = ChargeBayTelemetryService(conn)
        self.crn_ranker = ChargeBayRankerService(conn)
        self.crn_audit = ChargeBayAuditService(conn)

    def read_crn_status(self) -> Dict[str, Any]:
        """汇总数据库模式、表记录数、四维世代与熔断状态。"""
        with self.crn_lock:
            editions = self.crn_audit.read_crn_editions()
            return {
                "service": "cranecharge",
                "title": "港口电动龙门吊补能推荐",
                "mode": "feature_bridge",
                "db_path": str(self.crn_store.crn_db_path),
                "journal_mode": self.crn_store.read_crn_journal_mode(),
                "editions": editions.serialize_crn_editions(),
                "active_schema": self.crn_telemetry.active_crn_schema(),
                "breaker_tripped": self.crn_ranker.is_crn_breaker_tripped(),
                "counts": self.crn_store.fetch_crn_counts(),
            }

    def execute_crn_query(
        self,
        query_text: str,
        at: str = "2026-12-02T10:00:00Z",
        zone: str = "",
        limit: int = 5,
        user_id: Optional[str] = None,
        subject_id: str = "",
        layer: str = "",
        history: Optional[Sequence[str]] = None,
        export_receipt_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """执行从词典解析、禁售过滤、双路召回、双时点遥测到重排与回执签发的完整链路。"""
        with self.crn_lock:
            parsed = self.crn_lexicon.parse_crn_request(
                query_text,
                at,
                history,
            )
            items = self.crn_catalog.list_crn_items()
            cat_gen = self.crn_catalog.current_crn_cat_gen()
            visibility = self.crn_restriction.evaluate_crn_items(
                items,
                at,
                user_id,
            )
            recall_res = self.crn_recall.retrieve_crn_candidates(
                parsed,
                items,
                visibility,
                zone,
            )
            bundle = self.crn_telemetry.resolve_crn_bundle(items, at)
            plan = self.crn_ranker.rank_crn_candidates(
                recall_res,
                items,
                bundle,
                limit,
                subject_id,
                layer,
                at,
            )
            conditions = {
                "zone": zone,
                "limit": int(limit),
                "user_id": user_id or "",
                "history": [
                    {"text": d.crn_text, "at": d.crn_at}
                    for d in (crn_parse_directive(h) for h in (history or ()))
                    if d.crn_text
                ],
            }
            slip = self.crn_audit.issue_crn_receipt(
                parsed,
                visibility,
                plan,
                cat_gen,
                bundle.crn_tel_gen,
                at,
                export_receipt_path,
                crn_conditions=conditions,
            )
            plan_data = plan.serialize_crn_plan()
            return {
                "service": "cranecharge",
                "evaluated_at": at,
                "outcome_code": plan_data["outcome_code"],
                "charger_options": plan_data["charger_options"],
                "quota_allocation": plan_data["quota_allocation"],
                "experiment_arm": plan_data["experiment_arm"],
                "breaker_tripped": plan_data["breaker_tripped"],
                "breaker_reason": plan_data["breaker_reason"],
                "grounded_answer": plan_data["grounded_answer"],
                "query_analysis": parsed.serialize_crn_query(),
                "visibility": visibility.serialize_crn_visibility(),
                "recall": recall_res.serialize_crn_recall(),
                "telemetry": bundle.serialize_crn_bundle(),
                "receipt": slip.serialize_crn_receipt(),
            }

    def upsert_crn_lexicon_rule(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.crn_lock:
            return self.crn_lexicon.upsert_crn_rule(payload, at)

    def list_crn_lexicon_rules(self) -> List[Dict[str, Any]]:
        with self.crn_lock:
            return [r.serialize_crn_rule() for r in self.crn_lexicon.list_crn_rules()]

    def stage_crn_catalog_batch(
        self,
        batch_id: str,
        rows: Sequence[Dict[str, Any]],
        at: str,
    ) -> Dict[str, Any]:
        with self.crn_lock:
            summary = self.crn_catalog.stage_crn_batch(batch_id, rows, at)
            return summary.serialize_crn_stage()

    def publish_crn_catalog_batch(
        self,
        batch_id: str,
        expected_generation: int,
        at: str,
    ) -> Dict[str, Any]:
        with self.crn_lock:
            edition = self.crn_catalog.publish_crn_batch(batch_id, expected_generation, at)
            return edition.serialize_crn_edition()

    def restore_crn_catalog_generation(
        self,
        target_generation: int,
        expected_generation: int,
        at: str,
    ) -> Dict[str, Any]:
        with self.crn_lock:
            edition = self.crn_catalog.restore_crn_generation(target_generation, expected_generation, at)
            return edition.serialize_crn_edition()

    def list_crn_catalog_items(self) -> List[Dict[str, Any]]:
        with self.crn_lock:
            return [it.serialize_crn_item() for it in self.crn_catalog.list_crn_items()]

    def set_crn_restriction(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.crn_lock:
            return self.crn_restriction.set_crn_restriction(payload, at)

    def upsert_crn_grant(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.crn_lock:
            return self.crn_restriction.upsert_crn_grant(payload, at)

    def ingest_crn_telemetry(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.crn_lock:
            return self.crn_telemetry.ingest_crn_point(payload, at)

    def trip_crn_breaker(self, reason: str, at: str) -> Dict[str, Any]:
        with self.crn_lock:
            return self.crn_ranker.trip_crn_breaker(reason, at)

    def reset_crn_breaker(self, at: str) -> Dict[str, Any]:
        with self.crn_lock:
            return self.crn_ranker.reset_crn_breaker(at)

    def verify_crn_receipt(self, receipt_id: str) -> Dict[str, Any]:
        with self.crn_lock:
            chk = self.crn_audit.verify_crn_receipt(receipt_id)
            return chk.serialize_crn_check()

    def submit_crn_feedback(self, receipt_id: str, note: str, at: str) -> Dict[str, Any]:
        with self.crn_lock:
            return self.crn_audit.submit_crn_feedback(receipt_id, note, at)


ChargeBayPipelineConflictError = ChargeBayCatalogConflictError
ChargeBayPipelineStaleReceiptError = ChargeBayStaleReceiptError
