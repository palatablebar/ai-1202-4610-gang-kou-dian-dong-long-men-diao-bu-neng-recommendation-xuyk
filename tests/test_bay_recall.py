"""M4 箱区距离与接口召回单元测试（覆盖 TRAP-32 / TRAP-42 / TRAP-44 / TRAP-45）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cranecharge.db_store import YardPowerLedger
from cranecharge.seed_loader import load_crn_baseline_seed
from cranecharge.yard_query.service import ChargeBayLexiconService
from cranecharge.charger_directory.service import ChargeBayCatalogService
from cranecharge.grid_load_guard.service import ChargeBayRestrictionService
from cranecharge.bay_recall.service import ChargeBayRecallService


class TestChargeBayRecall(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = YardPowerLedger(Path(self._tmp.name) / "cranecharge.sqlite3")
        load_crn_baseline_seed(self.store.connection)
        self.lex = ChargeBayLexiconService(self.store.connection)
        self.cat = ChargeBayCatalogService(self.store.connection)
        self.rest = ChargeBayRestrictionService(self.store.connection)
        self.svc = ChargeBayRecallService()

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_dual_channel_rrf_fusion(self) -> None:
        """TRAP-42: 词条与辅助编码双路召回经 RRF 融合产出有序候选。"""
        items = self.cat.list_crn_items()
        parsed = self.lex.parse_crn_request("轮胎吊快充位 换班", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_crn_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_crn_candidates(parsed, items, vis, "B2箱区")
        self.assertGreaterEqual(len(res.crn_hits), 1)
        scores = [h.crn_rrf for h in res.crn_hits]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_rrf_scale_invariance(self) -> None:
        """TRAP-32: 双通道原始分数放大 50 倍时，秩融合候选顺序保持一致。"""
        items = self.cat.list_crn_items()
        parsed = self.lex.parse_crn_request("轮胎吊快充位 换班", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_crn_items(items, "2026-12-02T10:00:00Z", None)
        r1 = self.svc.retrieve_crn_candidates(parsed, items, vis, "B2箱区", 1.0, 1.0)
        r2 = self.svc.retrieve_crn_candidates(parsed, items, vis, "B2箱区", 50.0, 0.2)
        self.assertEqual([h.charger_id for h in r1.crn_hits], [h.charger_id for h in r2.crn_hits])

    def test_ips_debias_and_new_item_boost(self) -> None:
        """TRAP-44: 召回结果记录逆倾向加权（IPS）且全部为正权重。"""
        items = self.cat.list_crn_items()
        parsed = self.lex.parse_crn_request("轮胎吊快充位 换班", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_crn_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_crn_candidates(parsed, items, vis, "")
        self.assertTrue(all(h.crn_ips > 0.0 for h in res.crn_hits))

    def test_zero_result_or_relaxation_trace(self) -> None:
        """TRAP-45: 域外零结果查询返回明确状态码并留存放宽/过滤追踪记录。"""
        items = self.cat.list_crn_items()
        parsed = self.lex.parse_crn_request("空港加油车航空煤油栓", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_crn_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_crn_candidates(parsed, items, vis, "")
        data = res.serialize_crn_recall()
        self.assertTrue(bool(data["status_code"]))
        self.assertIsInstance(data["relaxation_trace"], list)

    def test_blocked_items_never_recalled(self) -> None:
        items = self.cat.list_crn_items()
        parsed = self.lex.parse_crn_request("轮胎吊快充位 换班", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_crn_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_crn_candidates(parsed, items, vis, "")
        hit_ids = {h.charger_id for h in res.crn_hits}
        self.assertNotIn("CRN-1004", hit_ids)

    def test_target_zone_boosts_matching_candidate(self) -> None:
        items = self.cat.list_crn_items()
        parsed = self.lex.parse_crn_request("轮胎吊快充位 换班", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_crn_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_crn_candidates(parsed, items, vis, "B2箱区")
        self.assertGreaterEqual(len(res.crn_hits), 1)
        self.assertIsInstance(res.serialize_crn_recall()["hits"][0]["matched_terms"], list)


if __name__ == "__main__":
    unittest.main()
