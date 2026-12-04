"""堆场简称消歧与回执签发集成测试（覆盖 TRAP-61 / TRAP-63 / TRAP-67 / TRAP-71）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cranecharge.db_store import YardPowerLedger
from cranecharge.pipeline import ChargerPlanPipeline
from cranecharge.seed_loader import load_crn_baseline_seed


class TestChargeBayAliasDisambiguation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = YardPowerLedger(Path(self._tmp.name) / "cranecharge.sqlite3")
        load_crn_baseline_seed(self.store.connection)
        self.pipe = ChargerPlanPipeline(self.store)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_intersection_signed_into_receipt(self) -> None:
        """TRAP-67: 多解简称下，回执只签发在每种解释下都可用的候选桩。"""
        out = self.pipe.execute_crn_query(
            query_text="轮胎吊快充位 换班",
            at="2026-12-02T10:00:00Z",
            zone="",
            limit=5,
        )
        self.assertEqual(out["outcome_code"], "CRN_OK")
        option_ids = {opt["charger_id"] for opt in out["charger_options"]}
        # 两种解释（RTG 快充桩 / 岸电辅助插座）下都可用的可见桩位交集。
        self.assertEqual(option_ids, {"CRN-1001", "CRN-1002", "CRN-1003", "CRN-1005"})
        self.assertNotIn("CRN-1004", option_ids)
        self.assertEqual(set(out["receipt"]["item_ids"]), option_ids)
        self.assertEqual(out["receipt"]["query_conditions"]["zone"], "")
        self.assertTrue(any(t.startswith("crn:ambiguity_intersection") for t in out["recall"]["relaxation_trace"]))

    def test_no_common_charger_prompts_conditions(self) -> None:
        """TRAP-67: 各解释下无共同可用桩时提示补充充电条件，回执不签任何桩位。"""
        out = self.pipe.execute_crn_query(
            query_text="轮胎吊快充位",
            at="2026-12-02T10:00:00Z",
            zone="",
            limit=5,
        )
        self.assertEqual(out["outcome_code"], "CRN_NEED_CHARGE_CONDITIONS")
        self.assertEqual(out["charger_options"], [])
        self.assertIn("补充充电条件", out["grounded_answer"])
        self.assertEqual(out["receipt"]["item_ids"], [])

    def test_device_switch_history_not_carried_into_plan(self) -> None:
        """TRAP-61: 换设备后沿用旧指令，旧指令的充电条件不得进入新查询。"""
        out = self.pipe.execute_crn_query(
            query_text="岸桥补能位",
            at="2026-12-02T10:00:00Z",
            history=[{"text": "轮胎吊快充位 换班", "at": "2026-12-02T09:00:00Z"}],
        )
        self.assertEqual(out["query_analysis"]["context_carryover"], [])
        self.assertIn("crn:ctx_skip_device_mismatch", out["query_analysis"]["context_trace"])

    def test_future_directive_not_stored_as_carryover(self) -> None:
        """TRAP-63: 晚于查询时刻的指令不参与消歧，但签发时查询条件仍完整留档。"""
        out = self.pipe.execute_crn_query(
            query_text="确认细则",
            at="2026-12-02T10:00:00Z",
            history=["2026-12-02T11:00:00Z|谷电换班桩"],
        )
        self.assertEqual(out["query_analysis"]["context_carryover"], [])
        hist = out["receipt"]["query_conditions"]["history"]
        self.assertEqual(hist, [{"text": "谷电换班桩", "at": "2026-12-02T11:00:00Z"}])

    def test_lexicon_update_revalidates_receipt_via_pipeline(self) -> None:
        """TRAP-71: 词典更新后，仅可派桩位集合有变的旧回执失效；核验以签发时查询条件为准。"""
        out = self.pipe.execute_crn_query(
            query_text="轮胎吊快充位 换班",
            at="2026-12-02T10:00:00Z",
            zone="B2箱区",
            limit=5,
        )
        rid = out["receipt"]["receipt_id"]
        self.assertEqual(out["receipt"]["query_conditions"]["zone"], "B2箱区")

        # 无关词条：集合不变 → 回执仍有效。
        self.pipe.upsert_crn_lexicon_rule(
            {
                "rule_id": "L-AMB-01",
                "source": "无关新别名",
                "canonical": "无关规范词",
                "priority": 9,
                "equiv_group": "grp-amb",
            },
            "2026-12-02T10:30:00Z",
        )
        chk_ok = self.pipe.verify_crn_receipt(rid)
        self.assertTrue(chk_ok["valid"])
        self.assertTrue(chk_ok["lexicon_revalidated"])

        # 让“换班”多解且某解释无桩可用：集合改变 → 回执失效。
        self.pipe.upsert_crn_lexicon_rule(
            {
                "rule_id": "L-AMB-02",
                "source": "换班",
                "canonical": "空港加油车航空煤油栓",
                "priority": 30,
                "equiv_group": "grp-amb",
            },
            "2026-12-02T10:31:00Z",
        )
        self.pipe.upsert_crn_lexicon_rule(
            {
                "rule_id": "L-AMB-03",
                "source": "换班",
                "canonical": "岸电辅助低功率插座",
                "priority": 20,
                "equiv_group": "grp-amb",
            },
            "2026-12-02T10:32:00Z",
        )
        chk_bad = self.pipe.verify_crn_receipt(rid)
        self.assertFalse(chk_bad["valid"])
        self.assertEqual(chk_bad["reason_code"], "CRN_STALE_LEXICON_DRIFT")

    def test_other_slot_drift_still_invalidates_immediately(self) -> None:
        """TRAP-71: 目录/限制/遥测世代漂移不享受词典重估宽限，仍按世代失配拦截。"""
        out = self.pipe.execute_crn_query(
            query_text="轮胎吊快充位 换班",
            at="2026-12-02T10:00:00Z",
            zone="B2箱区",
            limit=5,
        )
        rid = out["receipt"]["receipt_id"]
        self.pipe.set_crn_restriction(
            {
                "item_id": "CRN-1002",
                "reason": "CRN_AMB_HOLD",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:20:00Z",
        )
        chk = self.pipe.verify_crn_receipt(rid)
        self.assertFalse(chk["valid"])
        self.assertEqual(chk["reason_code"], "CRN_STALE_EDITION_MISMATCH")
        self.assertIn("restriction", chk["mismatched_slots"])


if __name__ == "__main__":
    unittest.main()
