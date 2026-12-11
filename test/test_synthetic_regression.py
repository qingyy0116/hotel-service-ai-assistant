"""使用合成住客和内存数据库验证工单行为。"""
import sqlite3
import unittest

from backend.db import initialize
from backend.service.requests import handoff, submit


class WorkOrderRegression(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        initialize(self.db)
        self.actors = {
            "guest": {"role": "guest", "room": "301", "stay": "demo-a"},
            "other": {"role": "guest", "room": "302", "stay": "demo-b"},
            "front": {"role": "staff", "dept": "front"},
        }

    def seed_inquiry(self):
        self.db.execute(
            "INSERT INTO requests(id, guest, stay, text, outcome) VALUES (?, ?, ?, ?, ?)",
            ("demo", "guest", "demo-a", "请帮我核对消费明细", "no_answer"),
        )

    def test_repeated_handoff_preserves_text_and_creates_one_ticket(self):
        self.seed_inquiry()
        for _ in range(2):
            handoff(self.db, self.actors, "guest", "demo")
        rows = self.db.execute("SELECT room, dept, description, status FROM tickets").fetchall()
        self.assertEqual(rows, [("301", "front", "请帮我核对消费明细", "dispatched")])

    def test_other_guest_cannot_transfer_inquiry(self):
        self.seed_inquiry()
        with self.assertRaises(ValueError):
            handoff(self.db, self.actors, "other", "demo")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0], 0)

    def test_duplicate_repair_request_creates_one_ticket(self):
        def send():
            return submit(self.db, self.actors, {}, "guest", "repair-demo", "房间空调不制冷")
        first = send()
        self.assertEqual(send(), first)
        self.assertEqual(self.db.execute("SELECT dept, room FROM tickets").fetchall(),
                         [("maintain", "301")])
