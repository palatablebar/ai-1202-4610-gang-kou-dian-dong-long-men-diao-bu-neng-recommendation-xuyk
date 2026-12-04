"""端到端集成测试：覆盖 HTTP API、CLI 子命令、乐观锁、回滚、陈旧回执 409 与重启持久化。"""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, Tuple

from cranecharge.cli import run_crn_cli
from cranecharge.db_store import YardPowerLedger
from cranecharge.http_app import create_crn_http_server
from cranecharge.pipeline import ChargerPlanPipeline
from cranecharge.seed_loader import load_crn_baseline_seed


class TestChargeBayEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "cranecharge_e2e.sqlite3"
        self.store = YardPowerLedger(self.db_path)
        load_crn_baseline_seed(self.store.connection)
        self.pipe = ChargerPlanPipeline(self.store)
        self.server = create_crn_http_server("127.0.0.1", 0, self.pipe)
        self.port = int(self.server.server_address[1])
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=2.0)
        self.store.close()
        self._tmp.cleanup()

    def _http(self, method: str, path: str, body: Dict[str, Any] | None = None) -> Tuple[int, Dict[str, Any]]:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return int(resp.status), json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return int(err.code), json.loads(err.read().decode("utf-8"))

    def test_http_healthz_routes_and_query(self) -> None:
        st, hz = self._http("GET", "/healthz")
        self.assertEqual(st, 200)
        self.assertEqual(hz["status"], "ok")
        self.assertEqual(hz["journal_mode"], "wal")

        st, rt = self._http("GET", "/routes")
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(rt["routes"]), 10)

        st, qr = self._http(
            "POST",
            "/api/v1/chargers",
            {'text': '轮胎吊快充位 换班', 'at': '2026-12-02T10:00:00Z', 'zone': 'B2箱区'},
        )
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(qr["charger_options"]), 1)
        self.assertTrue(bool(qr["receipt"]["receipt_id"]))

    def test_http_stage_publish_restore_and_conflict(self) -> None:
        rows = [{'item_id': 'CRN-1006', 'title': 'B2箱区 电动RTG龙门吊直流快充桩 3号液冷位', 'zone': 'B2箱区', 'code': 'RTG-B2-03L', 'tags': ['电动RTG龙门吊直流快充桩', '液冷', '换班', '谷段'], 'base_metric': 310.0, 'base_score': 0.91, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}, {'item_id': '', 'title': '负功率坏桩位', 'zone': 'B2箱区', 'code': '', 'tags': [], 'base_metric': -30.0, 'base_score': 0.3}]
        st, stg = self._http("POST", "/api/v1/catalog/stage", {"batch_id": "e2e-b1", "rows": rows, "at": "2026-12-02T11:00:00Z"})
        self.assertEqual(st, 200)
        self.assertEqual(stg["accepted_count"], 1)
        self.assertEqual(len(stg["rejected"]), 1)

        st_bad, _ = self._http("POST", "/api/v1/catalog/publish", {"batch_id": "e2e-b1", "expected_generation": 9, "at": "2026-12-02T11:01:00Z"})
        self.assertEqual(st_bad, 409)

        st_ok, pub = self._http("POST", "/api/v1/catalog/publish", {"batch_id": "e2e-b1", "expected_generation": 1, "at": "2026-12-02T11:02:00Z"})
        self.assertEqual(st_ok, 200)
        self.assertEqual(pub["generation"], 2)

        st_res, rest = self._http("POST", "/api/v1/catalog/restore", {"target_generation": 1, "expected_generation": 2, "at": "2026-12-02T11:03:00Z"})
        self.assertEqual(st_res, 200)
        self.assertEqual(rest["generation"], 3)

    def test_http_lexicon_drift_revalidation_and_stale_409(self) -> None:
        st, qr = self._http("POST", "/api/v1/chargers", {'text': '轮胎吊快充位 换班', 'at': '2026-12-02T10:00:00Z', 'zone': 'B2箱区'})
        self.assertEqual(st, 200)
        rid = qr["receipt"]["receipt_id"]

        st_v1, v1 = self._http("GET", f"/api/v1/receipts/{rid}")
        self.assertEqual(st_v1, 200)
        self.assertTrue(v1["valid"])

        # 无关词典词条：可派桩位集合不变，旧回执经重估后仍然有效。
        self._http(
            "POST",
            "/api/v1/lexicon",
            {
                "rule_id": "L-E2E-01",
                "source": "联调别名",
                "canonical": "联调规范词",
                "priority": 15,
                "equiv_group": "e2e-grp",
                "at": "2026-12-02T11:10:00Z",
            },
        )
        st_v2, v2 = self._http("GET", f"/api/v1/receipts/{rid}")
        self.assertEqual(st_v2, 200)
        self.assertTrue(v2["valid"])
        self.assertTrue(v2["lexicon_revalidated"])
        st_fb_ok, fb_ok = self._http("POST", f"/api/v1/receipts/{rid}/feedback", {"note": "still-valid", "at": "2026-12-02T11:11:00Z"})
        self.assertEqual(st_fb_ok, 200)
        self.assertTrue(fb_ok["accepted"])

        # 让“换班”变成多解简称且某解释下无桩可用：可派集合改变，旧回执失效并拦截反馈。
        self._http(
            "POST",
            "/api/v1/lexicon",
            {
                "rule_id": "L-E2E-02",
                "source": "换班",
                "canonical": "空港加油车航空煤油栓",
                "priority": 30,
                "equiv_group": "e2e-grp",
                "at": "2026-12-02T11:12:00Z",
            },
        )
        self._http(
            "POST",
            "/api/v1/lexicon",
            {
                "rule_id": "L-E2E-03",
                "source": "换班",
                "canonical": "岸电辅助低功率插座",
                "priority": 20,
                "equiv_group": "e2e-grp",
                "at": "2026-12-02T11:13:00Z",
            },
        )
        st_v3, v3 = self._http("GET", f"/api/v1/receipts/{rid}")
        self.assertEqual(st_v3, 409)
        self.assertEqual(v3["reason_code"], "CRN_STALE_LEXICON_DRIFT")
        st_fb, fb = self._http("POST", f"/api/v1/receipts/{rid}/feedback", {"note": "stale", "at": "2026-12-02T11:14:00Z"})
        self.assertEqual(st_fb, 409)
        self.assertFalse(fb["check"]["valid"])

    def test_http_restriction_survives_restore(self) -> None:
        rows = [{'item_id': 'CRN-1006', 'title': 'B2箱区 电动RTG龙门吊直流快充桩 3号液冷位', 'zone': 'B2箱区', 'code': 'RTG-B2-03L', 'tags': ['电动RTG龙门吊直流快充桩', '液冷', '换班', '谷段'], 'base_metric': 310.0, 'base_score': 0.91, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self._http("POST", "/api/v1/catalog/stage", {"batch_id": "e2e-b2", "rows": rows, "at": "2026-12-02T11:00:00Z"})
        self._http("POST", "/api/v1/catalog/publish", {"batch_id": "e2e-b2", "expected_generation": 1, "at": "2026-12-02T11:01:00Z"})
        self._http(
            "POST",
            "/api/v1/restrictions",
            {
                "item_id": "CRN-1001",
                "reason": "CRN_E2E_HOLD",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
                "at": "2026-12-02T11:02:00Z",
            },
        )
        self._http("POST", "/api/v1/catalog/restore", {"target_generation": 1, "expected_generation": 2, "at": "2026-12-02T11:03:00Z"})
        st, qr = self._http("POST", "/api/v1/chargers", {'text': '轮胎吊快充位 换班', 'at': '2026-12-02T10:00:00Z', 'zone': 'B2箱区'})
        self.assertEqual(st, 200)
        returned_ids = {item["charger_id"] for item in qr["charger_options"]}
        self.assertNotIn("CRN-1001", returned_ids)

    def test_cli_status_query_and_dirty_demo(self) -> None:
        cli_db = str(Path(self._tmp.name) / "cli_demo.sqlite3")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_crn_cli(["--db", cli_db, "status"])
        self.assertEqual(rc, 0)
        st_data = json.loads(buf.getvalue())
        self.assertEqual(st_data["editions"]["catalog"], 1)

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = run_crn_cli(["--db", cli_db, "demo-dirty"])
        self.assertEqual(rc2, 0)
        dirty_out = json.loads(buf2.getvalue())
        self.assertGreaterEqual(len(dirty_out["stage_isolation"]["rejected"]), 1)

    def test_archetype_specific_flow(self) -> None:
        if "feature_bridge" == "experiment":
            late_q = dict({'text': '轮胎吊快充位 换班', 'at': '2026-12-02T10:00:00Z', 'zone': 'B2箱区'})
            late_q["at"] = "2026-12-02T20:00:00Z"
            st, qr = self._http("POST", "/api/v1/chargers", late_q)
            self.assertEqual(st, 200)
            self.assertTrue(qr["breaker_tripped"])
            self.assertEqual(qr["experiment_arm"], "control")
        elif "feature_bridge" == "dialog_rag":
            revoked_q = dict({'text': '轮胎吊快充位 换班', 'at': '2026-12-02T10:00:00Z', 'zone': 'B2箱区'})
            revoked_q["user_id"] = "guest-expired"
            st, qr = self._http("POST", "/api/v1/chargers", revoked_q)
            self.assertEqual(st, 200)
            self.assertEqual(len(qr["charger_options"]), 0)
            self.assertTrue(bool(qr["grounded_answer"]))
        else:
            st, ed = self._http("GET", "/api/v1/editions")
            self.assertEqual(st, 200)
            self.assertEqual(ed["editions"]["lexicon"], 1)

    def test_reopen_store_persists_editions_and_receipts(self) -> None:
        st, qr = self._http("POST", "/api/v1/chargers", {'text': '轮胎吊快充位 换班', 'at': '2026-12-02T10:00:00Z', 'zone': 'B2箱区'})
        self.assertEqual(st, 200)
        rid = qr["receipt"]["receipt_id"]
        reopened = YardPowerLedger(self.db_path)
        try:
            pipe2 = ChargerPlanPipeline(reopened)
            chk = pipe2.verify_crn_receipt(rid)
            self.assertTrue(chk["valid"])
        finally:
            reopened.close()

    def test_http_bad_request_and_not_found_handled(self) -> None:
        st404, _ = self._http("GET", "/api/v1/does-not-exist")
        self.assertEqual(st404, 404)
        st400, _ = self._http("POST", "/api/v1/catalog/stage", {"batch_id": "bad", "rows": "not-a-list"})
        self.assertEqual(st400, 400)


if __name__ == "__main__":
    unittest.main()
