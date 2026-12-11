"""住客端基础功能回归（HTTP 层，临时库，不触碰演示数据库）。

运行：python -m test.guest_basic_test
覆盖：发送需求与对话回复、实时查看工单状态、接单前撤回、接单前加急、
     完成后确认与退回。全部通过 `/api/v1` JSON 接口验证，不依赖页面点击。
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
from test.desk_http import DENIED, DeskSession

PACK = resolve_default_pack(app.ROOT)


def expect_ok(code, message=""):
    assert code == 200, f"{message} 期望成功，实际 {code}"


def expect_denied(code, message=""):
    assert code in DENIED, f"{message} 期望拒绝，实际 {code}"


class Ctx:
    def __init__(self, server, base, db):
        self.server = server
        self.base = base
        self.db = db

    def login(self, actor):
        return DeskSession(self.base).login(actor)

    def post(self, client, path, **fields):
        if path == "/request":
            return client.post_request(fields["key"], fields["message"])
        if path == "/action":
            return client.post_action(fields["ticket"], fields["action"], fields.get("note", ""))
        raise ValueError(f"unknown path {path}")

    def get(self, client, path):
        if path == "/":
            return client.call("GET", "/api/v1/desk")
        if path.startswith("/ticket/"):
            return client.get_ticket(path.rsplit("/", 1)[-1])
        raise ValueError(f"unknown path {path}")

    def state(self, tid):
        self.db.row_factory = sqlite3.Row
        return self.db.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()

    def actions(self, tid):
        return [r[0] for r in self.db.execute("SELECT action FROM events WHERE ticket=? ORDER BY seq", (tid,))]

    def new_guest_order(self, guest="G241", text="请打扫房间"):
        client = self.login(guest)
        key = f"k{time.time_ns()}"
        code, body = self.post(client, "/request", key=key, message=text)
        expect_ok(code, "建单")
        rows = [r[0] for r in self.db.execute("SELECT id FROM tickets WHERE request=?", (key,))]
        assert rows, "未生成工单"
        return key, rows[-1]


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def f1_submit_and_receive_reply(ctx):
    """发送需求：返回回复，对话记录含原话与回复，并按 key 生成工单。"""
    guest = ctx.login("G241")
    key = f"k{time.time_ns()}"
    code, body = ctx.post(guest, "/request", key=key, message="请打扫房间")
    expect_ok(code, "提交需求")
    data = json.loads(body)
    assert data.get("desk", {}).get("last_reply"), "提交后应返回回复"

    code, body = ctx.get(guest, "/")
    expect_ok(code, "读取工作台")
    desk = json.loads(body)
    messages = desk.get("messages", [])
    assert messages, "应有对话记录"
    last = messages[-1]
    assert last["text"] == "请打扫房间", last
    assert last["reply"], "回复不应为空"
    assert last["created_at"] and last["replied_at"], "时间戳不应缺失"

    rows = ctx.db.execute(
        "SELECT t.description FROM tickets t JOIN requests r ON r.id=t.request WHERE r.id=?", (key,)
    ).fetchall()
    assert len(rows) == 1 and rows[0][0] == "请打扫房间", rows


@case
def f2_realtime_ticket_status(ctx):
    """工单状态可实时查看：员工推进后，住客重新拉取能看到最新状态与时间线。"""
    guest = ctx.login("G241")
    staff = ctx.login("STAFF-clean-1")
    _, tid = ctx.new_guest_order(text="请打扫房间")
    assert ctx.state(tid)["status"] == "dispatched"

    expect_ok(ctx.post(staff, "/action", ticket=tid, action="接单", note="")[0], "接单")
    code, body = ctx.get(guest, f"/ticket/{tid}")
    expect_ok(code, "住客查看详情")
    ticket = json.loads(body)["ticket"]
    assert ticket["status"] == "accepted", ticket
    assert ticket["assignee_name"], "应显示接单人"

    expect_ok(ctx.post(staff, "/action", ticket=tid, action="开始", note="")[0], "开始")
    expect_ok(ctx.post(staff, "/action", ticket=tid, action="交付", note="已清洁")[0], "交付")
    code, body = ctx.get(guest, f"/ticket/{tid}")
    detail = json.loads(body)
    assert detail["ticket"]["status"] == "completed"
    event_actions = [e["action"] for e in detail["events"]]
    assert "已接单" in event_actions, event_actions
    assert "交付" in event_actions, event_actions


@case
def f3_withdraw_before_accept(ctx):
    """接单前可撤回：撤回后状态取消，员工不可再接单，不可重复撤回。"""
    guest = ctx.login("G241")
    staff = ctx.login("STAFF-clean-1")
    _, tid = ctx.new_guest_order(text="请打扫房间")
    expect_ok(ctx.post(guest, "/action", ticket=tid, action="撤回", note="")[0], "撤回")
    assert ctx.state(tid)["status"] == "cancelled"
    expect_denied(ctx.post(staff, "/action", ticket=tid, action="接单", note="")[0], "撤回后接单")
    expect_denied(ctx.post(guest, "/action", ticket=tid, action="撤回", note="")[0], "重复撤回")


@case
def f4_expedite_before_accept(ctx):
    """接单前可加急：普通单升为紧急并留痕；已紧急或已接单时不可再加急。"""
    guest = ctx.login("G241")
    staff = ctx.login("STAFF-clean-1")
    _, tid = ctx.new_guest_order(text="请送两瓶水")
    assert ctx.state(tid)["priority"] == "normal"
    expect_ok(ctx.post(guest, "/action", ticket=tid, action="加急", note="")[0], "加急")
    assert ctx.state(tid)["priority"] == "urgent"
    assert "加急" in ctx.actions(tid)
    expect_denied(ctx.post(guest, "/action", ticket=tid, action="加急", note="")[0], "重复加急")
    expect_denied(ctx.post(staff, "/action", ticket=tid, action="撤销加急", note="")[0], "员工不可撤销")
    expect_ok(ctx.post(guest, "/action", ticket=tid, action="撤销加急", note="")[0], "本人撤销加急")
    assert ctx.state(tid)["priority"] == "normal"
    expect_denied(ctx.post(guest, "/action", ticket=tid, action="撤销加急", note="")[0], "重复撤销")
    expect_ok(ctx.post(guest, "/action", ticket=tid, action="加急", note="")[0], "再次加急")
    expect_ok(ctx.post(staff, "/action", ticket=tid, action="接单", note="")[0], "加急后接单")
    expect_denied(ctx.post(guest, "/action", ticket=tid, action="加急", note="")[0], "接单后加急")
    expect_denied(ctx.post(guest, "/action", ticket=tid, action="撤销加急", note="")[0], "接单后撤销加急")


@case
def f5_confirm_and_return_after_complete(ctx):
    """完成后可确认或退回：确认后不可重复确认；退回须填原因并回到处理中。"""
    guest = ctx.login("G241")
    staff = ctx.login("STAFF-clean-1")

    _, tid1 = ctx.new_guest_order(text="请打扫房间")
    for action, note in (("接单", ""), ("开始", ""), ("交付", "已清洁")):
        expect_ok(ctx.post(staff, "/action", ticket=tid1, action=action, note=note)[0], action)
    assert ctx.state(tid1)["status"] == "completed"
    expect_ok(ctx.post(guest, "/action", ticket=tid1, action="确认", note="")[0], "确认")
    assert ctx.state(tid1)["confirmed"] == 1
    expect_denied(ctx.post(guest, "/action", ticket=tid1, action="确认", note="")[0], "重复确认")

    _, tid2 = ctx.new_guest_order(text="请打扫房间")
    for action, note in (("接单", ""), ("开始", ""), ("交付", "已清洁")):
        expect_ok(ctx.post(staff, "/action", ticket=tid2, action=action, note=note)[0], action)
    expect_denied(ctx.post(guest, "/action", ticket=tid2, action="退回", note="")[0], "退回未填原因")
    expect_ok(ctx.post(guest, "/action", ticket=tid2, action="退回", note="门口仍有垃圾")[0], "退回")
    row = ctx.state(tid2)
    assert row["status"] == "in_progress" and row["confirmed"] == 0, dict(row)
    notes = [r[0] for r in ctx.db.execute("SELECT note FROM events WHERE ticket=? AND action='退回'", (tid2,))]
    assert "门口仍有垃圾" in notes, notes


def main():
    with tempfile.TemporaryDirectory() as tmp:
        dbpath = Path(tmp) / "guest.sqlite3"
        with closing(sqlite3.connect(dbpath)) as connection:
            connection.row_factory = sqlite3.Row
            app.initialize(connection)
            actors, cards = app.load_pack(PACK)
            with app.HotelServer(("127.0.0.1", 0), app.Desk) as server:
                server.pack, server.sessions, server.db = (actors, cards), {}, dbpath
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                base = f"http://127.0.0.1:{server.server_port}"
                ctx = Ctx(server, base, connection)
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
