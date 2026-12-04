"""M1 堆场箱区指令解析单元测试（覆盖 TRAP-22 / TRAP-25 / TRAP-54）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cranecharge.db_store import YardPowerLedger
from cranecharge.seed_loader import load_crn_baseline_seed
from cranecharge.yard_query.service import ChargeBayLexiconService


class TestChargeBayLexicon(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = YardPowerLedger(Path(self._tmp.name) / "cranecharge.sqlite3")
        load_crn_baseline_seed(self.store.connection)
        self.svc = ChargeBayLexiconService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_unicode_nfkc_preserves_char_spans(self) -> None:
        """TRAP-25: 含全角与组合音标输入在规范化匹配后仍保留原文字符跨度。"""
        parsed = self.svc.parse_crn_request("轮胎吊快充位́ Ｂ２", "2026-12-02T10:00:00Z")
        self.assertGreaterEqual(len(parsed.crn_spans), 1)
        for sp in parsed.crn_spans:
            self.assertGreaterEqual(sp.crn_orig_start, 0)
            self.assertLessEqual(sp.crn_orig_end, len(parsed.charger_query))
            self.assertGreater(sp.crn_orig_end, sp.crn_orig_start)
        self.assertEqual(parsed.crn_lex_gen, self.svc.current_crn_lex_gen())

    def test_equivalence_and_overlap_detection(self) -> None:
        """TRAP-22: 对称等价组归并并检出重叠窗口映射冲突。"""
        before = self.svc.current_crn_lex_gen()
        res = self.svc.upsert_crn_rule(
            {
                "rule_id": "L-CONFLICT-99",
                "source": "轮胎吊快充位",
                "canonical": "电动RTG龙门吊直流快充桩修订版",
                "priority": 35,
                "equiv_group": "crane-rtg",
                "eff_start": "2026-06-01T00:00:00Z",
                "eff_end": "2026-12-31T00:00:00Z",
            },
            "2026-12-02T10:30:00Z",
        )
        self.assertEqual(res["lexicon_generation"], before + 1)
        self.assertGreaterEqual(res["overlap_count"], 1)
        parsed = self.svc.parse_crn_request("轮胎吊快充位 换班", "2026-12-02T10:35:00Z")
        self.assertTrue(len(parsed.crn_overlaps) >= 1)
        self.assertTrue(len(parsed.crn_equiv_map) >= 1)

    def test_dirty_query_graceful_degradation(self) -> None:
        """TRAP-54: 空白与符号噪音查询优雅退化而不抛未捕获异常。"""
        parsed = self.svc.parse_crn_request("   \t\n   ", "2026-12-02T10:00:00Z")
        data = parsed.serialize_crn_query()
        self.assertEqual(data["expanded_terms"], [])
        self.assertEqual(data["spans"], [])

    def test_upsert_rule_increments_lexicon_generation(self) -> None:
        g0 = self.svc.current_crn_lex_gen()
        out = self.svc.upsert_crn_rule(
            {
                "rule_id": "L-EXTRA-01",
                "source": "新增业务别名",
                "canonical": "标准替代词条",
                "priority": 18,
                "equiv_group": "grp-extra",
                "eff_start": "2026-01-01T00:00:00Z",
                "eff_end": "2027-01-01T00:00:00Z",
            },
            "2026-12-02T10:40:00Z",
        )
        self.assertEqual(out["lexicon_generation"], g0 + 1)
        self.assertEqual(self.svc.current_crn_lex_gen(), g0 + 1)

    def test_expired_rule_not_applied(self) -> None:
        self.svc.upsert_crn_rule(
            {
                "rule_id": "L-EXPIRED-01",
                "source": "旧季临时缩写",
                "canonical": "已作废标准名",
                "priority": 50,
                "equiv_group": "grp-old",
                "eff_start": "2025-01-01T00:00:00Z",
                "eff_end": "2025-12-31T00:00:00Z",
            },
            "2026-12-02T10:00:00Z",
        )
        parsed = self.svc.parse_crn_request("旧季临时缩写", "2026-12-02T10:00:00Z")
        self.assertNotIn("已作废标准名", parsed.crn_terms)

    def test_dialog_history_carryover(self) -> None:
        parsed = self.svc.parse_crn_request(
            "确认细则",
            "2026-12-02T10:00:00Z",
            ["轮胎吊快充位 换班"],
        )
        self.assertTrue(len(parsed.crn_terms) >= 1)
        with self.assertRaises(ValueError):
            self.svc.upsert_crn_rule(
                {"rule_id": "L-BAD", "source": "a", "canonical": "b", "eff_start": "2026-12-01T00:00:00Z", "eff_end": "2026-11-01T00:00:00Z"},
                "2026-12-02T10:00:00Z",
            )


if __name__ == "__main__":
    unittest.main()
