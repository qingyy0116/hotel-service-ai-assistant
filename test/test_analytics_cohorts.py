"""Metric edge cases beyond the data-pack acceptance totals."""
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from backend.db import initialize
from backend.service.analytics import build_snapshot, evidence


class TestAnalyticsCohorts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runtime = SimpleNamespace(db=Path(temp.name)/"test.sqlite3")
        self.db = sqlite3.connect(self.runtime.db)
        self.addCleanup(self.db.close)
        initialize(self.db)
        self.db.execute("""INSERT INTO requests(id,guest,stay,created_at,source)
            VALUES('r','guest','stay','2026-11-01T23:55:00+08:00','live')""")

    def ticket(self, key, source="live"):
        self.db.execute("""INSERT INTO tickets(id,request,category,dept,status,queued,source)
            VALUES(?,'r','repair','maintain','accepted',0,?)""", (key,source))

    def event(self, key, action, at):
        self.db.execute("INSERT INTO events(ticket,action,at) VALUES(?,?,?)", (key,action,at))

    def test_original_dispatch_survives_reassignment_and_manual_assignment(self):
        self.ticket("a")
        self.event("a","派至工程","2026-11-01T23:58:00+08:00")
        self.event("a","超时","2026-11-02T00:15:00+08:00")
        self.event("a","改派并指派","2026-11-02T00:16:00+08:00")
        self.ticket("b")  # follow-up work order opened on the following business day
        self.event("b","承接 a","2026-11-01T16:20:00+00:00")
        self.event("b","接单","2026-11-02T00:22:00+08:00")
        self.db.commit()
        nov1,nov2 = date(2026,11,1),date(2026,11,2)
        first = build_snapshot(self.runtime,nov1,nov1)
        self.assertEqual(first.overview["metrics"]["timeouts"]["value"],100)
        self.assertIsNone(first.overview["metrics"]["response_minutes"]["value"])
        self.assertEqual(first.overview["data_quality"]["response_exclusions"],{"经理指派":1})
        second = build_snapshot(self.runtime,nov2,nov2)
        self.assertEqual(second.overview["metrics"]["requests"]["value"],0)
        self.assertEqual(second.overview["metrics"]["tickets"]["value"],1)
        self.assertEqual(second.overview["metrics"]["response_minutes"]["value"],2)
        self.assertEqual(evidence(second,"tickets",None,None,None,1,10)["items"][0]["id"],"b")

    def test_missing_and_reversed_times_are_not_zero_minute_samples(self):
        for key in ("missing","reverse"):
            self.ticket(key)
        self.event("reverse","dispatched","2026-11-01T10:00:00+08:00")
        self.event("reverse","accepted","2026-11-01T09:59:00+08:00")
        self.db.commit()
        day = date(2026,11,1)
        snap = build_snapshot(self.runtime,day,day)
        self.assertEqual(snap.overview["metrics"]["tickets"]["value"],1)
        self.assertIsNone(snap.overview["metrics"]["response_minutes"]["value"])
        self.assertEqual(snap.overview["data_quality"]["missing_ticket_time"],1)
        self.assertEqual(snap.overview["data_quality"]["response_exclusions"],{"接单早于派单":1})
