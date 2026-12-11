"""全链路测试：真实包、隔离数据库、经理会话和运行产生的新请求。"""
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import urlencode

from backend.app import Desk, HotelServer, ROOT
from backend.db import initialize
from backend.history import import_history
from backend.pack_source import resolve_default_pack
from backend.service.pack import load_pack
from test.desk_http import DeskSession


class AnalyticsFixture(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "analytics.sqlite3"
        pack = resolve_default_pack(ROOT)
        with closing(sqlite3.connect(path)) as db:
            initialize(db)
            import_history(db, pack)
        server = HotelServer(("127.0.0.1", 0), Desk)
        server.pack, server.db, server.access_log = load_pack(pack), path, False
        server.pack_path = pack
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}"
        for attempt in range(50):
            try:
                self.manager = DeskSession(self.base).login("MANAGER-1")
                break
            except URLError:
                if attempt == 49:
                    raise
                time.sleep(.05)

    def overview(self, **query):
        status, raw = self.manager.call("GET", "/api/v1/analytics/overview?" + urlencode(query))
        self.assertEqual(status, 200, raw)
        return json.loads(raw)

    def evidence(self, snapshot, **query):
        query["snapshot_id"] = snapshot
        status, raw = self.manager.call("GET", "/api/v1/analytics/evidence?" + urlencode(query))
        self.assertEqual(status, 200, raw)
        return json.loads(raw)


class AnalyticsHTTP(AnalyticsFixture):
    def test_archive_and_pagination(self):
        result = self.overview(source="archive", period="archive")
        metrics = result["metrics"]
        for key, value in {"requests": 200, "tickets": 150, "delivered_pct": 90, "response_minutes": 10}.items():
            self.assertEqual(metrics[key]["value"], value, key)
        category = next(c for c in result["categories"] if c["key"] == "repair")
        self.assertEqual(category["count"], 36)
        identifier = result["snapshot_id"]
        ids = set()
        for page in (1, 2):
            data = self.evidence(identifier, metric="tickets", category="repair", page=page, page_size=20)
            self.assertEqual(data["total"], 36)
            ids.update(i["id"] for i in data["items"])
        self.assertEqual(len(ids), 36)
        self.assertEqual(self.evidence(identifier, metric="response_minutes")["total"], 139)

    def test_local_profile_integration_and_history(self):
        snapshot = self.overview(period="archive", profile_tag_id="pillow")
        self.assertEqual(snapshot["profile"]["status"], "available")
        self.assertEqual(snapshot["filters"]["profile_tag_id"], "pillow")
        self.assertEqual(self.evidence(snapshot["snapshot_id"], metric="tickets")["total"],
                         snapshot["metrics"]["tickets"]["value"])
        path = "/api/v1/guests/G241/profile"
        edit = {"pref_type":"pillow","value":"联调测试枕","reason":"验证修改生效时点"}
        self.assertEqual(DeskSession(self.base).login("STAFF-front-1").call("PATCH",path,json_body=edit)[0],403)
        code, body = self.manager.call("PATCH",path,json_body=edit)
        self.assertEqual(code,200)
        self.assertIn("联调测试枕",str(json.loads(body)["preferences"]))
        code, body = self.manager.call("GET",path+"?as_of=2025-01-01T00:00:00Z")
        self.assertEqual(code,200)
        self.assertNotIn("联调测试枕",str(json.loads(body)["preferences"]))

    def test_live_retries_and_snapshot_isolation(self):
        before = self.overview(source="live")
        guest = DeskSession(self.base).login("G241")
        for _ in range(2):
            self.assertEqual(guest.post_request("analytics-demo", "请打扫房间，另外空调坏了")[0], 200)
        after = self.overview(source="live")
        self.assertEqual(after["metrics"]["requests"]["value"], 1)
        self.assertEqual(after["metrics"]["tickets"]["value"], 2)
        self.assertEqual(self.evidence(before["snapshot_id"], metric="tickets")["total"], 0)
        self.assertEqual(self.evidence(after["snapshot_id"], metric="tickets")["total"], 2)

    def test_only_managers_can_read_snapshot_or_generate_report(self):
        overview = self.overview(source="archive", period="archive")
        identifier = overview["snapshot_id"]
        for session in (DeskSession(self.base), DeskSession(self.base).login("G241"),
                        DeskSession(self.base).login("STAFF-front-1")):
            for method, path, payload in (
                ("GET", "overview", None), ("GET", "evidence?snapshot_id=" + identifier + "&metric=tickets", None),
                ("POST", "reports", {"snapshot_id": identifier})):
                code, _ = session.call(method, "/api/v1/analytics/" + path, json_body=payload)
                self.assertIn(code, (401, 403))


class SampleProfileEndpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/tags":
            return self.send_error(404)
        self.respond({"supports_as_of": True, "tags": [
            dict(id="demo", label="样例组", dimension="测试", scope="stay", definition="当前入住",
                 version="v1", behavior_derived=False)]})

    def do_POST(self):
        if self.path != "/matches":
            return self.send_error(404)
        if self.server.matches_unavailable:
            return self.send_error(503)
        queries = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["requests"]
        matches = []
        for q in queries:
            tags = []
            if q["guest_id"] in ("G241", "G242"):
                tags.append(dict(id="demo", version="v1", stay_id=q["stay_id"], effective_at=q["as_of"]))
            matches.append(dict(request_id=q["request_id"], status="matched" if tags else "no_profile", tags=tags))
        self.respond({"matches": matches})


class AnalyticsProfileHTTP(AnalyticsFixture):
    def setUp(self):
        partner = ThreadingHTTPServer(("127.0.0.1", 0), SampleProfileEndpoint)
        partner.matches_unavailable = False
        self.partner = partner
        thread = threading.Thread(target=partner.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(partner.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(partner.shutdown)
        # The app reads its provider configuration when the manager service starts.
        with patch.dict(os.environ, {"HOTEL_PROFILE_URL": f"http://127.0.0.1:{partner.server_port}"}):
            super().setUp()

    def test_partial_profile_cohort_metrics_and_evidence(self):
        guest_a = DeskSession(self.base).login("G241")
        guest_b = DeskSession(self.base).login("G242")
        guest_c = DeskSession(self.base).login("G243")
        for client, key, text in ((guest_a, "water-a1", "请送一瓶水"), (guest_a, "water-a2", "请送两瓶水"),
                                  (guest_b, "repair-b", "房间空调不制冷"), (guest_c, "water-c", "请送一瓶水")):
            self.assertEqual(client.post_request(key, text)[0], 200)

        all_guests = self.overview(source="live")
        selected = self.overview(source="live", profile_tag_id="demo")
        self.assertEqual(selected["profile"]["status"], "available")
        self.assertEqual((selected["profile"]["matched_guests"], selected["profile"]["total_guests"]), (2, 3))
        self.assertEqual(selected["profile"]["coverage"], 66.67)
        self.assertEqual(selected["metrics"]["tickets"]["value"], 3)
        self.assertEqual(all_guests["metrics"]["tickets"]["value"], 4)
        self.assertEqual(selected["baseline_categories"], all_guests["categories"])
        selected_water = next(c for c in selected["categories"] if c["key"] == "bottled_water")
        all_water = next(c for c in selected["baseline_categories"] if c["key"] == "bottled_water")
        self.assertEqual((selected_water["count"], selected_water["share"]), (2, 66.67))
        self.assertEqual((selected_water["guests"], selected_water["guest_share"]), (1, 50.0))
        self.assertEqual((all_water["count"], all_water["share"]), (3, 75.0))
        self.assertEqual((all_water["guests"], all_water["guest_share"]), (2, 66.67))
        evidence = self.evidence(selected["snapshot_id"], metric="tickets", category="bottled_water")
        self.assertEqual(evidence["total"], selected_water["count"])
        self.assertEqual({r["request_id"] for r in evidence["items"]}, {"water-a1", "water-a2"})
        self.assertEqual(len({r["id"] for r in evidence["items"]}), 2)

        self.partner.matches_unavailable = True
        fallback = self.overview(source="live", profile_tag_id="demo")
        self.assertIsNone(fallback["filters"]["profile_tag_id"])
        self.assertEqual(fallback["profile"]["status"], "unavailable")
        self.assertIn("全店", fallback["profile"]["reason"])
        self.assertEqual(fallback["metrics"], all_guests["metrics"])
        self.assertEqual(fallback["categories"], all_guests["categories"])
        fallback_water = self.evidence(fallback["snapshot_id"], metric="tickets", category="bottled_water")
        self.assertEqual(fallback_water["total"], 3)
        self.assertEqual({r["request_id"] for r in fallback_water["items"]}, {"water-a1", "water-a2", "water-c"})


if __name__ == "__main__":
    unittest.main()
