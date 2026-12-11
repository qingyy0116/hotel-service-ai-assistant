"""核对第二阶段接口的时间、入住范围、覆盖率和不可用行为。"""
import unittest

from backend.service.analytics_profile import resolve_profile


TAG = {"id": "A", "label": "示例组 A", "dimension": "测试", "scope": "stay",
       "definition": "在本次入住生效", "version": "v1", "behavior_derived": False}


class SampleProfiles:
    def catalog(self):
        return {"supports_as_of": True, "tags": [TAG]}

    def match(self, requests):
        results = []
        for q in requests:
            assert set(q) == {"guest_id", "request_id", "stay_id", "as_of"}
            labels = []
            if q["guest_id"] != "C":
                labels.append(dict(id="A", version="v1", effective_at="2026-09-02T00:00:00+08:00",
                                   stay_id="first"))
            results.append(dict(request_id=q["request_id"], status="matched" if labels else "no_profile",
                                tags=labels))
        return results


class ProfileContract(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(id=str(i), guest=guest, stay="first", at="2026-09-03T10:00:00+08:00")
                     for i, guest in enumerate(("A", "A", "B", "C"))]
        self.ids = {r["id"] for r in self.rows}

    def test_distinct_guests_and_matching_requests(self):
        stats, ids = resolve_profile(SampleProfiles(), self.rows, "A", self.ids)
        self.assertEqual(ids, {"0", "1", "2"})
        self.assertEqual(stats["group_guests"], 2)
        self.assertEqual(stats["total_guests"], 3)
        self.assertAlmostEqual(stats["coverage"], 66.67)
        _, ids = resolve_profile(SampleProfiles(), self.rows, None, self.ids)
        self.assertIsNone(ids)

    def test_no_future_or_cross_stay_matches(self):
        self.rows[0]["at"] = "2026-08-01T00:00:00+08:00"
        self.rows[1]["stay"] = "second"
        _, ids = resolve_profile(SampleProfiles(), self.rows, "A", self.ids)
        self.assertEqual(ids, {"2"})

    def test_unavailable_and_partial_responses(self):
        provider = SampleProfiles()
        provider.match = lambda batch: []
        for missing in (None, provider):
            stats, ids = resolve_profile(missing, self.rows, "A", self.ids)
            self.assertEqual(stats["status"], "unavailable")
            self.assertIsNone(stats["coverage"])
            self.assertIsNone(ids)
        _, all_ids = resolve_profile(None, self.rows, None, self.ids)
        self.assertIsNone(all_ids)

    def test_snapshot_only_is_labeled(self):
        provider = SampleProfiles()
        provider.catalog = lambda: {"supports_as_of": False, "tags": [TAG]}
        stats, ids = resolve_profile(provider, self.rows, "A", self.ids)
        self.assertEqual(stats["status"], "no_history")
        self.assertIsNone(ids)

    def test_missing_historical_versions_fall_back(self):
        provider = SampleProfiles()
        provider.match = lambda batch: [dict(request_id=q["request_id"], status="no_history", tags=[])
                                        for q in batch]
        stats, ids = resolve_profile(provider, self.rows, "A", self.ids)
        self.assertEqual(stats["status"], "no_history")
        self.assertIsNone(ids)


if __name__ == "__main__":
    unittest.main()
