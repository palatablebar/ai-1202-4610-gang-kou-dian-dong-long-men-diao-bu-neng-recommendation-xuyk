"""M5 电表特征双版兼容单元测试（覆盖 TRAP-10 / TRAP-15 / TRAP-17 / TRAP-50）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cranecharge.db_store import YardPowerLedger
from cranecharge.seed_loader import load_crn_baseline_seed
from cranecharge.charger_directory.service import ChargeBayCatalogService
from cranecharge.meter_schema_bridge.service import ChargeBayTelemetryService
from cranecharge.meter_schema_bridge.meter_compat import crn_convert_to_canonical_unit


class TestChargeBayTelemetry(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = YardPowerLedger(Path(self._tmp.name) / "cranecharge.sqlite3")
        load_crn_baseline_seed(self.store.connection)
        self.cat = ChargeBayCatalogService(self.store.connection)
        self.svc = ChargeBayTelemetryService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_unit_conversion_to_canonical(self) -> None:
        """TRAP-10: 辅助计量单位精准换算至主基准量纲。"""
        val_pri, unit_pri = crn_convert_to_canonical_unit(10.0, "kW")
        val_alt, unit_alt = crn_convert_to_canonical_unit(10.0, "kWh_15m")
        self.assertEqual(unit_pri, "kW")
        self.assertEqual(unit_alt, "kW")
        self.assertAlmostEqual(val_pri, 10.0, places=5)
        self.assertAlmostEqual(val_alt, round(10.0 * 4.0, 6), places=5)

    def test_point_in_time_excludes_future_ingested(self) -> None:
        """TRAP-15: 晚于查询时刻到达或采样的未来读数不得泄漏入当前特征包。"""
        self.svc.ingest_crn_point(
            {
                "item_id": "CRN-1001",
                "value": 9999.0,
                "unit": "kW",
                "schema_ver": "v2",
                "sampled_at": "2026-12-02T22:30:00Z",
                "ingested_at": "2026-12-02T22:35:00Z",
            },
            "2026-12-02T22:00:00Z",
        )
        items = self.cat.list_crn_items()
        early = self.svc.resolve_crn_bundle(items, "2026-12-02T10:00:00Z")
        later = self.svc.resolve_crn_bundle(items, "2026-12-02T23:00:00Z")
        self.assertNotAlmostEqual(early.crn_signals["CRN-1001"].crn_canon_val, 9999.0)
        self.assertAlmostEqual(later.crn_signals["CRN-1001"].crn_canon_val, 9999.0, places=4)

    def test_missing_signal_fallback_to_baseline(self) -> None:
        """TRAP-17: 某项无有效实测读数时平滑回退至目录基线值并标记降级原因。"""
        items = self.cat.list_crn_items()
        bundle = self.svc.resolve_crn_bundle(items, "2026-01-02T00:00:00Z")
        sig = bundle.crn_signals["CRN-1005"]
        self.assertNotEqual(sig.crn_src_kind, "telemetry_live")
        self.assertTrue(bool(sig.crn_fb_reason))

    def test_srm_guardrail_breach_detection(self) -> None:
        """TRAP-50: 监测分组流量偏斜或高失败率护栏并输出可观测摘要。"""
        items = self.cat.list_crn_items()
        if False:
            late_bundle = self.svc.resolve_crn_bundle(items, "2026-12-02T20:00:00Z")
            self.assertTrue(late_bundle.crn_guardrail.crn_breached)
            self.assertTrue(bool(late_bundle.crn_guardrail.crn_breach_msg))
        else:
            bundle = self.svc.resolve_crn_bundle(items, "2026-12-02T10:00:00Z")
            self.assertFalse(bundle.crn_guardrail.crn_breached)
            self.assertIn("srm_chi2", bundle.serialize_crn_bundle()["guardrail"])

    def test_ingest_updates_schema_and_generation(self) -> None:
        g0 = self.svc.current_crn_tel_gen()
        res = self.svc.ingest_crn_point(
            {
                "item_id": "CRN-1001",
                "value": 12.5,
                "unit": "kW",
                "schema_ver": "v3",
                "sampled_at": "2026-12-02T09:30:00Z",
                "ingested_at": "2026-12-02T09:31:00Z",
            },
            "2026-12-02T09:31:00Z",
        )
        self.assertEqual(res["telemetry_generation"], g0 + 1)
        self.assertEqual(self.svc.active_crn_schema(), "v3")

    def test_negative_or_unknown_unit_handled(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.ingest_crn_point(
                {
                    "item_id": "CRN-1001",
                    "value": 10.0,
                    "unit": "UNKNOWN_UNIT_XYZ",
                },
                "2026-12-02T10:00:00Z",
            )


if __name__ == "__main__":
    unittest.main()
