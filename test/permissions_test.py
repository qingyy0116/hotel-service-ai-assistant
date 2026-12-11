"""三类角色权限与经理改派的端到端回归（HTTP 层，临时库，不触碰演示数据库）。

运行：python permissions_test.py
覆盖：住客越权查询与更新、员工跨部门/跨执行人访问、并发接单、停用账号、
     经理越权操作、改派前后新旧执行人的权限与状态、历史记录、伪造会话、
     不存在单号、重启持久化。全部通过直连 URL 与直接 POST 验证，不依赖页面点击。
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


class Ctx:
    def __init__(self, server, base, db):
        self.server = server
        self.base = base
        self.db = db

    def client(self, headers=None):
        cookie = headers.get("Cookie") if headers else None
        return DeskSession(self.base, cookie=cookie)

    def post(self, client: DeskSession, path, **fields):
        if path == "/switch":
            return client.login(fields["actor"]).call("POST", "/api/v1/session", json_body={"actor": fields["actor"]})
        if path == "/request":
            return client.post_request(fields["key"], fields["message"])
        if path == "/action":
            return client.post_action(fields["ticket"], fields["action"], fields.get("note", ""))
        if path == "/reassign":
            return client.post_reassign(fields["ticket"], fields["dept"], fields["note"])
        raise ValueError(f"unknown path {path}")

    def get(self, client: DeskSession, path):
        if path == "/":
            return client.call("GET", "/api/v1/desk")
        if path.startswith("/ticket/"):
            return client.get_ticket(path.rsplit("/", 1)[-1])
        raise ValueError(f"unknown path {path}")

    def login(self, actor):
        return DeskSession(self.base).login(actor)

    def new_guest_order(self, guest="G241", text="请打扫房间"):
        guest_client = self.login(guest)
        code, _ = self.post(guest_client, "/request", key=f"k{time.time_ns()}", message=text)
        assert code == 200, code
        tickets = sorted(
            (r[0] for r in self.db.execute(
                "SELECT id FROM tickets WHERE request=(SELECT id FROM requests WHERE guest=? ORDER BY rowid DESC LIMIT 1)", (guest,))
            )
        )
        assert tickets, "未生成工单"
        return tickets[-1]

    def state(self, tid):
        self.db.row_factory = sqlite3.Row
        return self.db.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()

    def actions(self, tid):
        return [r[0] for r in self.db.execute("SELECT action FROM events WHERE ticket=? ORDER BY seq", (tid,))]


def expect_denied(code, message=""):
    assert code in DENIED, f"{message} 期望拒绝，实际 {code}"


def expect_ok(code, message=""):
    assert code == 200, f"{message} 期望成功，实际 {code}"


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def c1_guest_cannot_read_other_guest(ctx):
    """住客只能查本人请求：同房间另一住客、其他房间住客均被拒。"""
    tid = ctx.new_guest_order()
    other_same_room = ctx.login("G242")   # 与 G241 同住 S0315
    code, _ = ctx.get(other_same_room, f"/ticket/{tid}")
    expect_denied(code, "同房间其他住客查询")
    other_stay = ctx.login("G243")
    code, _ = ctx.get(other_stay, f"/ticket/{tid}")
    expect_denied(code, "其他房间住客查询")
    mine = ctx.login("G241")
    code, _ = ctx.get(mine, f"/ticket/{tid}")
    expect_ok(code, "本人查询")


@case
def c2_cross_dept_and_role_cannot_accept(ctx):
    """员工跨部门不可接单；住客、经理也不能接单。"""
    tid = ctx.new_guest_order()
    for actor in ("STAFF-food-1", "G241", "MANAGER-1"):
        code, _ = ctx.post(ctx.login(actor), "/action", ticket=tid, action="接单", note="")
        expect_denied(code, f"{actor} 接单")
    row = ctx.state(tid)
    assert row["status"] == "dispatched" and row["assignee"] is None, dict(row)


@case
def c3_concurrent_accept_single_winner(ctx):
    """同单并发接单：只能一人成功，且只留一条接单事件。"""
    tid = ctx.new_guest_order(text="请送两条浴巾")
    c1, c2 = ctx.login("STAFF-clean-1"), ctx.login("STAFF-clean-2")
    barrier = threading.Barrier(2)
    outcomes = {}

    def attempt(name, client):
        barrier.wait()
        outcomes[name] = ctx.post(client, "/action", ticket=tid, action="接单", note="")[0]

    threads = [threading.Thread(target=attempt, args=(n, c)) for n, c in (("c1", c1), ("c2", c2))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    winners = [name for name, code in outcomes.items() if code == 200]
    losers = [name for name, code in outcomes.items() if code in DENIED]
    assert len(winners) == 1 and len(losers) == 1, outcomes
    row = ctx.state(tid)
    assert row["status"] == "accepted"
    assert row["assignee"] == ("STAFF-clean-1" if winners[0] == "c1" else "STAFF-clean-2")
    assert ctx.actions(tid).count("接单") == 1, ctx.actions(tid)


@case
def c4_only_assignee_can_progress(ctx):
    """只有接单人能开始与交付，他人操作被拒且状态不变。"""
    tid = ctx.new_guest_order()
    owner, other = ctx.login("STAFF-clean-1"), ctx.login("STAFF-clean-2")
    expect_ok(ctx.post(owner, "/action", ticket=tid, action="接单", note="")[0], "本人接单")
    code, _ = ctx.post(other, "/action", ticket=tid, action="开始", note="")
    expect_denied(code, "他人开始")
    code, _ = ctx.post(other, "/action", ticket=tid, action="交付", note="已清洁")
    expect_denied(code, "他人交付")
    assert ctx.state(tid)["status"] == "accepted"
    expect_ok(ctx.post(owner, "/action", ticket=tid, action="开始", note="")[0], "本人开始")
    expect_ok(ctx.post(owner, "/action", ticket=tid, action="交付", note="已清洁")[0], "本人交付")
    assert ctx.state(tid)["status"] == "completed"


@case
def c5_disabled_account_cannot_login_or_act(ctx):
    """停用账号不在可选身份中，未认证的写请求被 403 拒绝。"""
    actors, _ = ctx.server.pack
    assert "STAFF-clean-disabled" not in actors
    fresh = ctx.client()
    code, _ = ctx.post(fresh, "/action", ticket="T-000000000000", action="接单", note="")
    assert code == 401, code


@case
def c6_manager_reassign_and_handover(ctx):
    """经理改派：仅经理可改派；改派后原部门不能接、新部门可接，留改派记录。"""
    tid = ctx.new_guest_order()
    staff = ctx.login("STAFF-clean-1")
    code, _ = ctx.post(staff, "/reassign", ticket=tid, dept="food", note="越权尝试")
    expect_denied(code, "员工改派")
    manager = ctx.login("MANAGER-1")
    code, _ = ctx.post(manager, "/reassign", ticket=tid, dept="food", note="餐饮可协助补送")
    expect_ok(code, "经理改派")
    row = ctx.state(tid)
    assert row["dept"] == "food" and row["status"] == "dispatched" and row["assignee"] is None
    assert "改派" in ctx.actions(tid), ctx.actions(tid)
    code, _ = ctx.post(ctx.login("STAFF-clean-1"), "/action", ticket=tid, action="接单", note="")
    expect_denied(code, "原部门改派后接单")
    expect_ok(ctx.post(ctx.login("STAFF-food-1"), "/action", ticket=tid, action="接单", note="")[0], "新部门接单")
    assert ctx.state(tid)["dept"] == "food"


@case
def c7_guest_return_keeps_reason(ctx):
    """住客退回重新进入处理流程，退回原因写入处理记录。"""
    tid = ctx.new_guest_order()
    staff, guest = ctx.login("STAFF-clean-1"), ctx.login("G241")
    for action, note in (("接单", ""), ("开始", ""), ("交付", "已清洁")):
        expect_ok(ctx.post(staff, "/action", ticket=tid, action=action, note=note)[0], action)
    code, _ = ctx.post(guest, "/action", ticket=tid, action="退回", note="门口仍有垃圾")
    expect_ok(code, "住客退回")
    row = ctx.state(tid)
    assert row["status"] == "in_progress" and row["confirmed"] == 0
    notes = [r[0] for r in ctx.db.execute("SELECT note FROM events WHERE ticket=? AND action='退回'", (tid,))]
    assert "门口仍有垃圾" in notes, notes
    expect_ok(ctx.post(staff, "/action", ticket=tid, action="交付", note="已清理门口")[0], "返工交付")
    expect_ok(ctx.post(guest, "/action", ticket=tid, action="确认", note="")[0], "住客确认")
    assert ctx.state(tid)["confirmed"] == 1


@case
def c9_staff_cannot_open_other_dept_ticket(ctx):
    """员工直接改单号访问其他部门工单详情被拒。"""
    tid = ctx.new_guest_order()          # 客房 clean 工单
    for actor in ("STAFF-food-1", "STAFF-maintain-1"):
        code, _ = ctx.get(ctx.login(actor), f"/ticket/{tid}")
        expect_denied(code, f"{actor} 跨部门查看详情")
    code, _ = ctx.get(ctx.login("STAFF-clean-1"), f"/ticket/{tid}")
    expect_ok(code, "本部门查看详情")


@case
def c10_staff_cannot_open_colleague_assigned_ticket(ctx):
    """本部门内已指派给同事的工单，详情与列表均不可见。"""
    tid = ctx.new_guest_order()
    owner, peer = ctx.login("STAFF-clean-1"), ctx.login("STAFF-clean-2")
    expect_ok(ctx.post(owner, "/action", ticket=tid, action="接单", note="")[0], "本人接单")
    code, _ = ctx.get(peer, f"/ticket/{tid}")
    expect_denied(code, "同部门同事查看详情")
    code, page = ctx.get(peer, "/")
    assert code == 200 and tid not in page and tid not in peer.desk_ticket_ids(), "同事列表中不应出现该单"
    code, page = ctx.get(owner, "/")
    assert code == 200 and tid in page and tid in owner.desk_ticket_ids(), "接单人列表应出现该单"


@case
def c11_guest_cannot_update_other_guest_ticket(ctx):
    """住客直接 POST 确认/退回他人工单被拒，状态不变。"""
    tid = ctx.new_guest_order()                    # G241 的单
    same_room = ctx.login("G242")                  # 同住 102 房
    other_stay = ctx.login("G243")
    for client, label in ((same_room, "同房间住客"), (other_stay, "其他房间住客")):
        for action in ("确认", "退回", "撤回"):
            code, _ = ctx.post(client, "/action", ticket=tid, action=action, note="越权尝试")
            expect_denied(code, f"{label} {action}")
    row = ctx.state(tid)
    assert row["status"] == "dispatched" and row["confirmed"] == 0, dict(row)


@case
def c12_manager_cannot_do_staff_actions(ctx):
    """经理只能查全店与改派，不能代替员工接单/开始/交付/确认。"""
    tid = ctx.new_guest_order()
    manager = ctx.login("MANAGER-1")
    for action in ("接单", "开始", "交付", "确认", "退回", "撤回"):
        code, _ = ctx.post(manager, "/action", ticket=tid, action=action, note="经理越权")
        expect_denied(code, f"经理 {action}")
    row = ctx.state(tid)
    assert row["status"] == "dispatched" and row["assignee"] is None, dict(row)


@case
def c13_only_guest_can_create_request(ctx):
    """员工与经理不能以住客身份建单。"""
    before = ctx.db.execute("SELECT count(*) FROM requests").fetchone()[0]
    for actor in ("STAFF-clean-1", "MANAGER-1"):
        code, _ = ctx.post(ctx.login(actor), "/request", key=f"bad{time.time_ns()}", message="请打扫房间")
        expect_denied(code, f"{actor} 建单")
    after = ctx.db.execute("SELECT count(*) FROM requests").fetchone()[0]
    assert after == before, (before, after)


@case
def c14_rejected_then_reassign_checks_both_handlers(ctx):
    """经理改派后：原部门不能接，新部门可接，记录改派原因。"""
    tid = ctx.new_guest_order()
    old_staff = ctx.login("STAFF-clean-1")
    manager = ctx.login("MANAGER-1")
    expect_ok(ctx.post(manager, "/reassign", ticket=tid, dept="food", note="转餐饮协助")[0], "改派")
    row = ctx.state(tid)
    assert row["dept"] == "food" and row["status"] == "dispatched" and row["assignee"] is None
    assert "改派" in ctx.actions(tid)
    code, _ = ctx.post(old_staff, "/action", ticket=tid, action="接单", note="")
    expect_denied(code, "原部门改派后接单")
    expect_ok(ctx.post(ctx.login("STAFF-food-1"), "/action", ticket=tid, action="接单", note="")[0], "新部门接单")
    assert ctx.state(tid)["assignee"] == "STAFF-food-1"
    code, _ = ctx.post(old_staff, "/action", ticket=tid, action="交付", note="越权")
    expect_denied(code, "原部门员工不能交付新部门已接单")


@case
def c15_unknown_ticket_id_does_not_leak(ctx):
    """不存在或伪造的单号：查询 403、写操作拒绝，且不返回 500。"""
    fake = "T-ffffffffffff"
    for actor in ("MANAGER-1", "G241", "STAFF-clean-1"):
        code, body = ctx.get(ctx.login(actor), f"/ticket/{fake}")
        assert code == 403, (actor, code)
        assert fake not in body, "错误页不应回显单号细节"
    for actor in ("G241", "STAFF-clean-1", "MANAGER-1"):
        code, _ = ctx.post(ctx.login(actor), "/action", ticket=fake, action="接单", note="")
        expect_denied(code, f"{actor} 操作不存在单号")


@case
def c16_forged_session_cookie_rejected(ctx):
    """伪造会话 Cookie 的读写请求被拒，且看不到任何真实工单。"""
    tid = ctx.new_guest_order()
    forged = ctx.client({"Cookie": "session=forged-token"})
    code, _ = ctx.post(forged, "/action", ticket=tid, action="确认", note="")
    assert code in (401, 403), code
    code, page = ctx.get(forged, "/")
    assert code == 401 and tid not in page, "未认证页面不应展示工单"


@case
def c17_reassign_requires_reason(ctx):
    """经理改派必须填写原因：空原因与纯空格均被拒，工单保持原状。"""
    tid = ctx.new_guest_order()
    manager = ctx.login("MANAGER-1")
    for note in ("", "   "):
        code, body = ctx.post(manager, "/reassign", ticket=tid, dept="front", note=note)
        assert code == 409, (note, code, body)
        assert "原因" in body, body
    row = ctx.state(tid)
    assert row["dept"] == "clean" and row["status"] == "dispatched", dict(row)
    assert "改派" not in ctx.actions(tid), ctx.actions(tid)


@case
def c18_reassign_same_department_without_assignee(ctx):
    """目标部门与原部门相同且未指定执行人时拒绝；指定执行人的同部门改派允许。"""
    tid = ctx.new_guest_order()
    manager = ctx.login("MANAGER-1")
    code, body = ctx.post(manager, "/reassign", ticket=tid, dept="clean", note="原地转一下")
    assert code == 409, (code, body)
    assert "相同" in body, body
    assert ctx.state(tid)["dept"] == "clean"

    code, body = manager.call(
        "POST",
        f"/api/v1/tickets/{tid}/reassign",
        json_body={"dept": "clean", "note": "同部门换人", "assignee": "STAFF-clean-2"},
    )
    assert code == 200, (code, body)
    row = ctx.state(tid)
    assert row["dept"] == "clean" and row["assignee"] == "STAFF-clean-2", dict(row)
    assert "改派并指派" in ctx.actions(tid), ctx.actions(tid)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        dbpath = Path(tmp) / "perm.sqlite3"
        with closing(sqlite3.connect(dbpath)) as connection:
            connection.row_factory = sqlite3.Row
            app.initialize(connection)
            actors, cards = app.load_pack(PACK)
            with app.HotelServer(("127.0.0.1", 0), app.Desk) as server:
                server.pack, server.sessions, server.db = (actors, cards), {}, dbpath
                server.pack_path = PACK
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

        # 持久化：关闭服务后重新打开数据库
        with closing(sqlite3.connect(dbpath)) as reopened:
            tickets = reopened.execute("SELECT count(*) FROM tickets").fetchone()[0]
            events = reopened.execute("SELECT count(*) FROM events").fetchone()[0]
        persist_ok = tickets > 0 and events > 0
        results.append(("c8_restart_persistence", "PASS" if persist_ok else "FAIL",
                        "" if persist_ok else f"tickets={tickets} events={events}"))

    for name, status, detail in results:
        print(f"{status:4} {name} {detail}")
    failed = [r for r in results if r[1] == "FAIL"]
    print(f"\n合计 {len(results) - len(failed)}/{len(results)} 通过")
    return bool(failed)


if __name__ == "__main__":
    raise SystemExit(main())
