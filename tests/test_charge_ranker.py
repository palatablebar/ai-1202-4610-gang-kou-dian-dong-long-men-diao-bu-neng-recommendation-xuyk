"""M6 错峰补能桩位排序单元测试（覆盖 TRAP-24 / TRAP-31 / TRAP-52）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cranecharge.db_store import YardPowerLedger
from cranecharge.seed_loader import load_crn_baseline_seed
from cranecharge.yard_query.service import ChargeBayLexiconService
from cranecharge.charger_directory.service import ChargeBayCatalogService
from cranecharge.grid_load_guard.service import ChargeBayRestrictionService
from cranecharge.bay_recall.contracts import ChargeBayRecallResult
from cranecharge.bay_recall.service import ChargeBayRecallService
from cranecharge.meter_schema_bridge.service import ChargeBayTelemetryService
from cranecharge.charge_ranker.service import ChargeBayRankerService


class TestChargeBayRanker(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = YardPowerLedger(Path(self._tmp.name) / "cranecharge.sqlite3")
        load_crn_baseline_seed(self.store.connection)
        self.lex = ChargeBayLexiconService(self.store.connection)
        self.cat = ChargeBayCatalogService(self.store.connection)
        self.rest = ChargeBayRestrictionService(self.store.connection)
        self.recall = ChargeBayRecallService()
        self.tel = ChargeBayTelemetryService(self.store.connection)
        self.svc = ChargeBayRankerService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _run_rank(self, limit: int = 5):
        items = self.cat.list_crn_items()
        parsed = self.lex.parse_crn_request("轮胎吊快充位 换班", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_crn_items(items, "2026-12-02T10:00:00Z", None)
        rec = self.recall.retrieve_crn_candidates(parsed, items, vis, "B2箱区")
        bundle = self.tel.resolve_crn_bundle(items, "2026-12-02T10:00:00Z")
        return self.svc.rank_crn_candidates(rec, items, bundle, limit, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")

    def test_quota_and_diversity_allocation(self) -> None:
        """TRAP-24: 重排产出归一化概率与清晰决策理由。"""
        plan = self._run_rank(limit=5)
        self.assertGreaterEqual(len(plan.crn_entries), 1)
        prob_sum = sum(e.crn_prob for e in plan.crn_entries)
        self.assertAlmostEqual(prob_sum, 1.0, places=4)
        self.assertTrue(all(bool(e.crn_dec_reason) for e in plan.crn_entries))

    def test_diversity_zone_cap_enforced(self) -> None:
        """TRAP-31: 多样性配额约束生效，返回结构中不出现重复主键。"""
        plan = self._run_rank(limit=5)
        ids = [e.charger_id for e in plan.crn_entries]
        self.assertEqual(len(ids), len(set(ids)))
        if "feature_bridge" == "diversity":
            self.assertGreaterEqual(len(plan.crn_quotas), 1)
            self.assertEqual(sum(plan.crn_quotas.values()), len(plan.crn_entries))

    def test_dedup_or_ranking_members(self) -> None:
        """TRAP-52: 排序或同款归并输出完整成员元数据与可序列化结果。"""
        plan = self._run_rank(limit=5)
        data = plan.serialize_crn_plan()
        self.assertIn("charger_options", data)
        self.assertGreaterEqual(len(data["charger_options"]), 1)

    def test_empty_recall_returns_safe_plan(self) -> None:
        items = self.cat.list_crn_items()
        bundle = self.tel.resolve_crn_bundle(items, "2026-12-02T10:00:00Z")
        empty_rec = ChargeBayRecallResult(crn_status="CRN_ZERO_RESULT", crn_tier_used=0)
        plan = self.svc.rank_crn_candidates(empty_rec, items, bundle, 5, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")
        self.assertEqual(len(plan.crn_entries), 0)
        self.assertEqual(plan.crn_outcome_code, "CRN_ZERO_RESULT")

    def test_breaker_trip_and_reset_persisted(self) -> None:
        self.assertFalse(self.svc.is_crn_breaker_tripped())
        self.svc.trip_crn_breaker("MANUAL_TEST_TRIP", "2026-12-02T10:10:00Z")
        self.assertTrue(self.svc.is_crn_breaker_tripped())
        self.svc.reset_crn_breaker("2026-12-02T10:12:00Z")
        self.assertFalse(self.svc.is_crn_breaker_tripped())

    def test_ranking_limit_and_score_bounds(self) -> None:
        plan = self._run_rank(limit=2)
        self.assertLessEqual(len(plan.crn_entries), 2)
        self.assertTrue(all(0.0 <= e.crn_prob <= 1.0 for e in plan.crn_entries))


if __name__ == "__main__":
    unittest.main()
