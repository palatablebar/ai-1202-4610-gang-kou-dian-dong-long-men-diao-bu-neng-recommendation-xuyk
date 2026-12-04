"""M3 变电负荷与故障锁桩单元测试（覆盖 TRAP-19 / TRAP-43）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cranecharge.db_store import YardPowerLedger
from cranecharge.seed_loader import load_crn_baseline_seed
from cranecharge.charger_directory.service import ChargeBayCatalogService
from cranecharge.grid_load_guard.service import ChargeBayRestrictionService


class TestChargeBayRestriction(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = YardPowerLedger(Path(self._tmp.name) / "cranecharge.sqlite3")
        load_crn_baseline_seed(self.store.connection)
        self.cat = ChargeBayCatalogService(self.store.connection)
        self.svc = ChargeBayRestrictionService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_half_open_window_boundary(self) -> None:
        """TRAP-19: 左闭右开有效窗 [start, end) 在起点生效、终点精确释放。"""
        self.svc.set_crn_restriction(
            {
                "item_id": "CRN-1001",
                "reason": "CRN_WINDOW_TEST",
                "win_start": "2026-12-02T11:00:00Z",
                "win_end": "2026-12-02T12:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:50:00Z",
        )
        items = self.cat.list_crn_items()
        vis_start = self.svc.evaluate_crn_items(items, "2026-12-02T11:00:00Z", None)
        vis_end = self.svc.evaluate_crn_items(items, "2026-12-02T12:00:00Z", None)
        self.assertNotIn("CRN-1001", vis_start.crn_visible_ids)
        self.assertIn("CRN-1001", vis_end.crn_visible_ids)

    def test_restriction_survives_catalog_restore(self) -> None:
        """TRAP-43: 独立禁售约束不随目录回滚至旧世代而复活已禁售项。"""
        valid_rows = [{'item_id': 'CRN-1006', 'title': 'B2箱区 电动RTG龙门吊直流快充桩 3号液冷位', 'zone': 'B2箱区', 'code': 'RTG-B2-03L', 'tags': ['电动RTG龙门吊直流快充桩', '液冷', '换班', '谷段'], 'base_metric': 310.0, 'base_score': 0.91, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self.cat.stage_crn_batch("b-r1", valid_rows, "2026-12-02T11:00:00Z")
        self.cat.publish_crn_batch("b-r1", 1, "2026-12-02T11:05:00Z")
        self.svc.set_crn_restriction(
            {
                "item_id": "CRN-1001",
                "reason": "CRN_PERSISTENT_HOLD",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:06:00Z",
        )
        self.cat.restore_crn_generation(1, 2, "2026-12-02T11:07:00Z")
        vis = self.svc.evaluate_crn_items(self.cat.list_crn_items(), "2026-12-02T11:08:00Z", None)
        self.assertNotIn("CRN-1001", vis.crn_visible_ids)
        self.assertNotIn("CRN-1004", vis.crn_visible_ids)

    def test_set_restriction_increments_generation(self) -> None:
        g0 = self.svc.current_crn_rest_gen()
        res = self.svc.set_crn_restriction(
            {
                "item_id": "CRN-1001",
                "reason": "CRN_TEMP_BLOCK",
                "win_start": "2026-02-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:00:00Z",
        )
        self.assertEqual(res["restriction_generation"], g0 + 1)

    def test_release_restriction_restores_visibility(self) -> None:
        self.svc.set_crn_restriction(
            {
                "item_id": "CRN-1004",
                "reason": "CRN_RELEASED",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": False,
            },
            "2026-12-02T10:00:00Z",
        )
        vis = self.svc.evaluate_crn_items(self.cat.list_crn_items(), "2026-12-02T10:10:00Z", None)
        self.assertIn("CRN-1004", vis.crn_visible_ids)

    def test_grant_expiry_and_revocation(self) -> None:
        self.svc.upsert_crn_grant(
            {
                "user_id": "auditor-temp",
                "tenant": "default",
                "role": "reviewer",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "revoked": True,
            },
            "2026-12-02T10:00:00Z",
        )
        grant = self.svc.get_crn_grant("auditor-temp")
        self.assertIsNotNone(grant)
        vis = self.svc.evaluate_crn_items(self.cat.list_crn_items(), "2026-12-02T10:05:00Z", "auditor-temp")
        self.assertTrue(vis.crn_all_masked)
        self.assertEqual(len(vis.crn_visible_ids), 0)

    def test_invalid_restriction_window_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.set_crn_restriction(
                {
                    "item_id": "CRN-1001",
                    "win_start": "2026-12-10T00:00:00Z",
                    "win_end": "2026-12-01T00:00:00Z",
                },
                "2026-12-02T10:00:00Z",
            )


if __name__ == "__main__":
    unittest.main()
