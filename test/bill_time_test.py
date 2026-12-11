"""账单查询与工单生成时间的端到端回归（HTTP 层，临时库，不触碰演示数据库）。

运行：python -m test.bill_time_test
覆盖两条验收要求：
  ① 两位住客分别登录，只能查询本人本次入住的账单；金额与明细合计一致；无可核实数据时可转人工。
  ② 工单列表与详情显示相同的首次生成时间；接单、退回、改派后同一单号的生成时间保持不变。
"""
import json
import sqlite3
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

import app
from backend.pack_source import resolve_default_pack
from backend.service.bills import HANDOFF_MESSAGE, money, seed_bill_items
from test.desk_http import DeskSession

PACK = resolve_default_pack(app.ROOT)
GUEST = "G241"      # 102 房，入住 S0315
GUEST_B = "G243"    # 103 房，入住 S0316
FRONT = "STAFF-front-1"
CLEAN = "STAFF-clean-1"
MANAGER = "MANAGER-1"


class Ctx:
    def __init__(self, base: str, db: sqlite3.Connection):
        self.base = base
        self.db = db
        self.sessions: dict[str, DeskSession] = {}

    def session(self, actor: str) -> DeskSession:
        if actor not in self.sessions:
            self.sessions[actor] = DeskSession(self.base).login(actor)
        return self.sessions[actor]

    def bill(self, actor: str) -> dict:
        code, body = self.session(actor).call("GET", "/api/v1/bills/current")
        assert code == 200, (actor, code, body)
        return json.loads(body)

    def new_ticket(self, message: str = "请打扫房间", guest: str = GUEST) -> str:
        key = f"b{time.time_ns()}"
        code, body = self.session(guest).post_request(key, message)
        assert code == 200, (code, body)
        tickets = json.loads(body)["desk"]["tickets"]
        assert tickets, "未生成工单"
        return tickets[0]["id"]

    def detail_time(self, tid: str, actor: str = GUEST) -> str:
        code, body = self.session(actor).get_ticket(tid)
        assert code == 200, (code, body)
        return json.loads(body)["ticket"]["created_at"]

    def list_time(self, tid: str, actor: str = GUEST) -> str:
        return next(t for t in self.session(actor).desk_json()["tickets"] if t["id"] == tid)["created_at"]

    def state(self, tid: str):
        return self.db.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()


def wait_ready(base: str) -> None:
    for _ in range(100):
        try:
            if DeskSession(base).call("GET", "/api/v1/actors")[0] == 200:
                return
        except Exception:
            pass
        time.sleep(0.1)
    raise RuntimeError("服务未启动")


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def c1_guest_sees_only_own_stay_bill(ctx):
    """两位住客各自登录，只拿到本人本次入住的账单。"""
    mine = ctx.bill(GUEST)
    other = ctx.bill(GUEST_B)
    assert mine["has_data"] and other["has_data"], (mine, other)
    assert mine["stay"] == "S0315" and other["stay"] == "S0316", (mine["stay"], other["stay"])
    assert mine["guest"] == GUEST and other["guest"] == GUEST_B

    mine_ids = {item["id"] for item in mine["items"]}
    other_ids = {item["id"] for item in other["items"]}
    assert mine_ids and other_ids
    assert not (mine_ids & other_ids), "两位住客的账单明细不应交叉"

    db_ids = {r[0] for r in ctx.db.execute("SELECT id FROM bill_items WHERE stay='S0315'")}
    assert mine_ids == db_ids, (mine_ids, db_ids)


@case
def c2_total_matches_items(ctx):
    """金额与消费明细合计一致：明细求和 = 接口合计 = 库内求和。"""
    bill = ctx.bill(GUEST)
    items_total = sum(item["amount_cents"] for item in bill["items"])
    assert items_total == bill["total_cents"], (items_total, bill["total_cents"])
    assert money(items_total) == bill["total"]
    db_total = ctx.db.execute(
        "SELECT COALESCE(SUM(amount_cents),0) FROM bill_items WHERE stay=?", (bill["stay"],)
    ).fetchone()[0]
    assert db_total == bill["total_cents"], (db_total, bill["total_cents"])
    assert len(bill["items"]) >= 2, "账单应包含房费与至少一项服务消费"
    for item in bill["items"]:
        assert item["amount_cents"] > 0
        assert item["amount"] == money(item["amount_cents"])


@case
def c3_no_data_offers_handoff(ctx):
    """无可核实数据时给出转人工提示，且住客确实能转到人工。"""
    stay = ctx.bill(GUEST_B)["stay"]
    ctx.db.execute("DELETE FROM bill_items WHERE stay=?", (stay,))
    ctx.db.commit()

    bill = ctx.bill(GUEST_B)
    assert bill["has_data"] is False, bill
    assert bill["message"] == HANDOFF_MESSAGE, bill
    assert bill["items"] == [] and bill["total_cents"] == 0

    key = f"h{time.time_ns()}"
    code, body = ctx.session(GUEST_B).post_request(key, "请转人工客服")
    assert code == 200, (code, body)
    tickets = json.loads(body)["desk"]["tickets"]
    handoff = [t for t in tickets if t["dept"] == "front"]
    assert handoff, "转人工应生成前台工单"
    assert handoff[0]["id"] in ctx.session(FRONT).desk_blob(), "前台工作台应看到该工单"


@case
def c4_staff_and_manager_cannot_read_bill(ctx):
    """员工与经理不能查询账单。"""
    for actor in (FRONT, MANAGER):
        code, body = ctx.session(actor).call("GET", "/api/v1/bills/current")
        assert code == 403, (actor, code, body)


@case
def c5_ticket_time_stable_through_staff_flow(ctx):
    """列表与详情时间一致；接单、开始、交付、退回后生成时间不变。"""
    tid = ctx.new_ticket()
    baseline = ctx.detail_time(tid)
    assert ctx.list_time(tid) == baseline, "列表与详情应显示同一生成时间"

    for actor, action, note in ((CLEAN, "接单", ""), (CLEAN, "开始", ""),
                                (CLEAN, "交付", "已清洁"), (GUEST, "退回", "门口还有垃圾")):
        time.sleep(1.1)   # 展示只到秒，跨秒才能证明"时间没有跟着变"
        code, body = ctx.session(actor).post_action(tid, action, note)
        assert code == 200, (action, code, body)
        assert ctx.detail_time(tid) == baseline, f"{action} 后生成时间不应变化"
        assert ctx.list_time(tid) == baseline, f"{action} 后列表时间不应变化"


@case
def c6_ticket_time_stable_after_reassign(ctx):
    """经理改派后，同一单号的生成时间不变。"""
    tid = ctx.new_ticket("请送两瓶水")
    baseline = ctx.detail_time(tid)
    time.sleep(1.1)
    code, body = ctx.session(MANAGER).post_reassign(tid, "front", "前台代送")
    assert code == 200, (code, body)
    row = ctx.state(tid)
    assert row["dept"] == "front", dict(row)
    assert ctx.detail_time(tid) == baseline, "改派后生成时间不应变化"
    assert ctx.list_time(tid) == baseline


@case
def c7_ticket_time_stable_after_expedite(ctx):
    """住客加急后，同一单号的生成时间不变。"""
    tid = ctx.new_ticket("请打扫房间")
    baseline = ctx.detail_time(tid)
    time.sleep(1.1)
    code, body = ctx.session(GUEST).post_action(tid, "加急", "客人赶时间")
    assert code == 200, (code, body)
    assert ctx.state(tid)["priority"] == "urgent"
    assert ctx.detail_time(tid) == baseline, "加急后生成时间不应变化"


@case
def c8_history_tickets_backfilled(ctx):
    """历史归档工单也具备生成时间，且等于其最早一条事件时间。"""
    row = ctx.db.execute(
        "SELECT id FROM tickets WHERE alert='历史归档' ORDER BY id LIMIT 1"
    ).fetchone()
    assert row is not None, "应存在历史归档工单"
    tid = row[0]
    created = ctx.state(tid)["created_at"]
    assert created, "历史单应有 created_at"
    first_event = ctx.db.execute(
        "SELECT MIN(at) FROM events WHERE ticket=?", (tid,)
    ).fetchone()[0]
    assert created == first_event, (created, first_event)


def main() -> int:
    assert PACK.exists(), f"缺少数据包：{PACK}"
    with tempfile.TemporaryDirectory() as tmp:
        dbpath = Path(tmp) / "bill.sqlite3"
        with closing(sqlite3.connect(dbpath)) as connection:
            connection.row_factory = sqlite3.Row
            app.initialize(connection)
            app.import_history(connection, PACK)
            connection.commit()
            seed_bill_items(connection, PACK)
            connection.commit()

            actors, cards = app.load_pack(PACK)
            with app.HotelServer(("127.0.0.1", 0), app.Desk) as server:
                server.pack, server.sessions, server.db = (actors, cards), {}, dbpath
                server.access_log = False
                server.log_level = "warning"
                threading.Thread(target=server.serve_forever, daemon=True).start()
                base = f"http://127.0.0.1:{server.server_port}"
                wait_ready(base)
                ctx = Ctx(base, connection)
                results = []
                try:
                    for fn in CASES:
                        try:
                            fn(ctx)
                            results.append((fn.__name__, "PASS", ""))
                        except Exception as exc:
                            results.append((fn.__name__, "FAIL", repr(exc)))
                finally:
                    server.shutdown()

    for name, status, detail in results:
        print(f"{status:4} {name} {detail}")
    failed = [r for r in results if r[1] == "FAIL"]
    print(f"\n合计 {len(results) - len(failed)}/{len(results)} 通过")
    return bool(failed)


if __name__ == "__main__":
    raise SystemExit(main())
