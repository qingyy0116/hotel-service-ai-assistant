import json
from os import environ
from unittest import TestCase, mock

from backend.service.reports import generate_report


def archive_snapshot():
    return {
        "snapshot_id": "abc", "as_of": "2026-12-02T11:00:00+08:00",
        "metrics": {
            "requests": {"value": 200}, "tickets": {"value": 150},
            "delivered_pct": {"value": 90, "previous": None, "numerator": 135},
            "response_minutes": {"value": 10},
        },
        "categories": [{"key": "repair", "label": "维修", "count": 36, "share": 24}],
        "departments": [{"timeouts": 5, "response_samples": 139}],
        "response_range": [10, 10],
    }


@mock.patch.dict(environ, {"HOTEL_REPORT_CHAT_BASE_URL": "", "HOTEL_REPORT_CHAT_MODEL": ""})
class ReportTests(TestCase):
    def test_statistics_and_evidence_are_from_same_snapshot(self):
        report = generate_report(archive_snapshot())
        self.assertEqual(report["mode"], "summary")
        self.assertEqual(report["snapshot_id"], "abc")
        demand, delivery, delay, response = report["findings"]
        self.assertEqual(demand["observation"], "维修有 36 张，占所选 150 张工单的 24%。")
        self.assertEqual(demand["evidence"][0]["category"], "repair")
        self.assertIn("90%", delivery["observation"])
        self.assertIn("5 张工单", delay["observation"])
        self.assertIn("139 张", response["observation"])
        self.assertIn("无法据此比较部门快慢", response["interpretation"])

    def test_empty_sample_does_not_call_model(self):
        overview = archive_snapshot()
        overview["metrics"]["tickets"]["value"] = 0
        model = mock.Mock()
        self.assertEqual(generate_report(overview, model)["mode"], "summary")
        model.assert_not_called()

    def test_valid_model_selects_focus_and_matching_actions(self):
        def decide(state, questions):
            self.assertIn("36 张", state)
            return {key: {"choice": "response" if key == "focus" else "compare"} for key in questions}

        report = generate_report(archive_snapshot(), decide)
        self.assertEqual(report["mode"], "ai")
        self.assertEqual(report["model"], "JEV-9B")
        primary = report["findings"][0]
        self.assertEqual(primary["recommendation"], "选择相同部门和来源复核响应样本。")
        self.assertEqual(primary["evidence"][0]["metric"], "response_minutes")

    def test_unknown_reference_and_busy_model_fall_back(self):
        for model in (lambda *_: {"focus": {"choice": "invented"}}, mock.Mock(side_effect=RuntimeError)):
            with self.subTest(model=model), self.assertLogs("backend.service.reports", level="WARNING"):
                report = generate_report(archive_snapshot(), model)
                self.assertEqual(report["mode"], "summary")
                self.assertEqual(report["model"], "统计模板")
                self.assertNotIn("invented", str(report))

    def test_local_chat_sends_only_aggregates(self):
        selected = dict(focus="delivery", delivery="compare", demand="detail",
                        timeouts="detail", response="detail")
        server = mock.MagicMock()
        response = server.open.return_value.__enter__.return_value
        response.read.return_value = json.dumps({"choices": [{"message": {
            "content": json.dumps(selected)
        }}]}).encode()
        overview = archive_snapshot()
        overview["private_evidence"] = {"room": "PRIVATE_SENTINEL"}
        with mock.patch.dict(environ, HOTEL_REPORT_CHAT_BASE_URL="http://127.0.0.1:11434/v1",
                             HOTEL_REPORT_CHAT_MODEL="local-generator"), mock.patch(
            "backend.service.reports.build_opener", return_value=server
        ):
            report = generate_report(overview)
        request = server.open.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:11434/v1/chat/completions")
        self.assertNotIn(b"PRIVATE_SENTINEL", request.data)
        self.assertEqual(report["mode"], "ai")
        self.assertEqual(report["model"], "local-generator")
        self.assertEqual(report["findings"][0]["evidence"][0]["metric"], "delivered_pct")
