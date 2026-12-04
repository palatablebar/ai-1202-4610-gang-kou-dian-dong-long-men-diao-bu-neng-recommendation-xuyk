"""M7 换班补能回执核验单元测试（覆盖 TRAP-26 / TRAP-35 / TRAP-53）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from cranecharge.db_store import YardPowerLedger
from cranecharge.seed_loader import load_crn_baseline_seed
from cranecharge.yard_query.service import ChargeBayLexiconService
from cranecharge.charger_directory.service import ChargeBayCatalogService
from cranecharge.grid_load_guard.service import ChargeBayRestrictionService
from cranecharge.bay_recall.service import ChargeBayRecallService
from cranecharge.meter_schema_bridge.service import ChargeBayTelemetryService
from cranecharge.charge_ranker.service import ChargeBayRankerService
from cranecharge.shift_receipt.service import ChargeBayAuditService, ChargeBayStaleReceiptError


class TestChargeBayAudit(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "cranecharge.sqlite3"
        self.store = YardPowerLedger(self.db_path)
        load_crn_baseline_seed(self.store.connection)
        self.lex = ChargeBayLexiconService(self.store.connection)
        self.cat = ChargeBayCatalogService(self.store.connection)
        self.rest = ChargeBayRestrictionService(self.store.connection)
        self.recall = ChargeBayRecallService()
        self.tel = ChargeBayTelemetryService(self.store.connection)
        self.ranker = ChargeBayRankerService(self.store.connection)
        self.svc = ChargeBayAuditService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _issue_sample(self, export_path: Path | None = None):
        items = self.cat.list_crn_items()
        parsed = self.lex.parse_crn_request("轮胎吊快充位 换班", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_crn_items(items, "2026-12-02T10:00:00Z", None)
        rec = self.recall.retrieve_crn_candidates(parsed, items, vis, "B2箱区")
        bundle = self.tel.resolve_crn_bundle(items, "2026-12-02T10:00:00Z")
        plan = self.ranker.rank_crn_candidates(rec, items, bundle, 5, "subj-audit", "layer_a", "2026-12-02T10:00:00Z")
        return self.svc.issue_crn_receipt(
            parsed, vis, plan, self.cat.current_crn_cat_gen(), bundle.crn_tel_gen, "2026-12-02T10:00:00Z", export_path
        )

    def test_atomic_receipt_export_and_reload(self) -> None:
        """TRAP-26: 原子 JSON 导出回执且重建数据库连接后可完整回读。"""
        out_file = Path(self._tmp.name) / "receipt_export.json"
        slip = self._issue_sample(export_path=out_file)
        self.assertTrue(out_file.is_file())
        exported = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(exported["receipt_id"], slip.crn_receipt_id)
        reopened = YardPowerLedger(self.db_path)
        try:
            reloaded = ChargeBayAuditService(reopened.connection).load_crn_receipt(slip.crn_receipt_id)
            self.assertIsNotNone(reloaded)
            self.assertEqual(reloaded.crn_edition_digest, slip.crn_edition_digest)
        finally:
            reopened.close()

    def test_stale_receipt_rejected_after_mutation(self) -> None:
        """TRAP-35: 上游词典变更推进世代后，沿用旧回执提交反馈立即触发陈旧异常。"""
        slip = self._issue_sample()
        self.lex.upsert_crn_rule(
            {
                "rule_id": "L-MUT-01",
                "source": "变更验证词",
                "canonical": "新版标准词",
                "priority": 12,
                "equiv_group": "grp-mut",
                "eff_start": "2026-01-01T00:00:00Z",
                "eff_end": "2027-01-01T00:00:00Z",
            },
            "2026-12-02T10:30:00Z",
        )
        chk = self.svc.verify_crn_receipt(slip.crn_receipt_id)
        self.assertFalse(chk.crn_valid)
        self.assertIn("lexicon", chk.crn_mismatched)
        with self.assertRaises(ChargeBayStaleReceiptError):
            self.svc.submit_crn_feedback(slip.crn_receipt_id, "stale-note", "2026-12-02T10:35:00Z")

    def test_edition_vector_propagation(self) -> None:
        """TRAP-53: 限制项更新推进 restriction 世代并反映在四维版本向量中。"""
        ed0 = self.svc.read_crn_editions()
        self.rest.set_crn_restriction(
            {
                "item_id": "CRN-1001",
                "reason": "CRN_PROP_TEST",
                "win_start": "2026-05-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:20:00Z",
        )
        ed1 = self.svc.read_crn_editions()
        self.assertEqual(ed1.crn_res_g, ed0.crn_res_g + 1)

    def test_feedback_accepted_on_live_receipt(self) -> None:
        slip = self._issue_sample()
        res = self.svc.submit_crn_feedback(slip.crn_receipt_id, "confirm_ok", "2026-12-02T10:05:00Z")
        self.assertTrue(res["accepted"])
        self.assertEqual(res["feedback_count"], 1)

    def test_missing_receipt_returns_not_found(self) -> None:
        chk = self.svc.verify_crn_receipt("SHF-MISSING-000")
        self.assertFalse(chk.crn_valid)
        self.assertEqual(chk.crn_block_reason, "CRN_RECEIPT_NOT_FOUND")

    def test_receipt_digest_deterministic(self) -> None:
        s1 = self._issue_sample()
        s2 = self._issue_sample()
        self.assertEqual(s1.crn_edition_digest, s2.crn_edition_digest)
        self.assertEqual(s1.crn_receipt_id, s2.crn_receipt_id)


if __name__ == "__main__":
    unittest.main()
