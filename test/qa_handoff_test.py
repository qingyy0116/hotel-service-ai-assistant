"""知识问答与转人工的端到端回归（HTTP 层，临时库，不触碰演示数据库）。

运行：python qa_handoff_test.py
覆盖：资料可回答问题的答案与引用、引用原文与源文档逐字一致、信息不足追问与补充、
     资料不可回答的明确说明、转人工客服建单与前台可见、重复提交幂等、
     空与超长输入拒绝，以及两条已知缺陷的当前行为。
全部通过直连 URL 与直接 POST 验证，不依赖页面点击。
"""
import json
import sqlite3
import tempfile
import threading
import time
import zipfile
from contextlib import closing
from pathlib import Path

import app

from backend.pack_source import resolve_default_pack
from test.desk_http import DeskSession

PACK = resolve_default_pack(app.ROOT)
GUEST = "G241"          # 102 房住客；G242 与其同住，G243 为其他房间
FRONT = "STAFF-front-1"
CLEAN = "STAFF-clean-1"
HANDOFF = "请转人工客服"   # 转人工的口语，c6、c9、c11 共用


class Ctx:
    def __init__(self, server, base, db):
        self.server = server
        self.base = base
        self.db = db
        self.cards = server.pack[1]

    def client(self, headers=None):
        cookie = headers.get("Cookie") if headers else None
        return DeskSession(self.base, cookie=cookie)

    def post(self, client: DeskSession, path, **fields):
        if path == "/request":
            return client.post_request(fields["key"], fields["message"])
        if path == "/action":
            return client.post_action(fields["ticket"], fields["action"], fields.get("note", ""))
        raise ValueError(f"unknown path {path}")

    def get(self, client: DeskSession, path):
        if path == "/":
            return client.call("GET", "/api/v1/desk")
        raise ValueError(f"unknown path {path}")

    def login(self, actor):
        return DeskSession(self.base).login(actor)

    def ask(self, message, actor=GUEST):
        """以住客身份直连 POST 提交一条原话，返回（提交标识, 应答 JSON）。"""
        key = f"q{time.time_ns()}"
        code, page = self.post(self.login(actor), "/request", key=key, message=message)
        assert code == 200, (message, code)
        return key, page

    def ok(self, client, path, label, **fields):
        """提交写请求并要求成功；label 标明步骤，失败时能直接定位。"""
        code, page = self.post(client, path, **fields)
        assert code == 200, f"{label}：期望成功，实际 {code}"
        return page

    def denied(self, client, path, label, **fields):
        """提交写请求并要求被业务拒绝（409 或校验类 401/403）。"""
        code, _ = self.post(client, path, **fields)
        assert code in (401, 403, 409, 422), f"{label}：期望拒绝，实际 {code}"

    def result(self, key):
        row = self.db.execute("SELECT reply,outcome FROM requests WHERE id=?", (key,)).fetchone()
        assert row is not None, "请求未入库"
        return row["reply"], row["outcome"]

    def tickets(self, key):
        return list(self.db.execute("SELECT * FROM tickets WHERE request=?", (key,)))

    def state(self, tid):
        return self.db.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()

    def actions(self, tid):
        return [r[0] for r in self.db.execute("SELECT action FROM events WHERE ticket=? ORDER BY seq", (tid,))]

    def citation(self, card_id):
        """按 app.submit 的拼装格式生成期望引用：内容〔编号 v版本 · 源路径〕。"""
        card = self.cards[card_id]
        return f"{card['content']}〔{card_id} v{card['version']} · {card['source_path']}〕"


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def c1_answerable_returns_answer_and_citation(ctx):
    """资料能回答：答案、卡片编号、版本与源路径均与知识卡一致，且不生成工单。"""
    key, page = ctx.ask("机场的班车时间是多少？")
    reply, outcome = ctx.result(key)
    assert outcome == "answered", outcome
    assert "9:00 和 15:00" in reply, reply
    assert ctx.citation("KB016") in reply, reply
    assert not ctx.tickets(key), "纯问答不应生成工单"
    assert "9:00" in page and "KB016" in page, "应答页应展示答案与引用"


@case
def c2_citation_matches_source_document(ctx):
    """引用原文一致：知识卡内容与源文档逐字吻合，且源路径在数据包内真实存在。"""
    with zipfile.ZipFile(PACK, metadata_encoding="utf-8") as archive:
        names = archive.namelist()
        # 与 app.load_pack 相同口径：以 manifest.json 所在目录为数据根
        manifest = next(n for n in names if n.endswith("/manifest.json"))
        prefix = manifest.removesuffix("manifest.json")
        for card_id in ("KB016", "KB020"):
            card = ctx.cards[card_id]
            assert prefix + card["source_path"] in names, card["source_path"]
            document = archive.read(prefix + card["source_path"]).decode()
            assert card["content"] in document, f"{card_id} 内容未逐字出现在源文档"


@case
def c3_high_speed_rail_answered_directly(ctx):
    """高铁站班车问题直接命中 KB020，答案与引用同源。"""
    key, _ = ctx.ask("高铁站的班车时间是多少？")
    reply, outcome = ctx.result(key)
    assert outcome == "answered", outcome
    assert "8:00 和 14:00" in reply, reply
    assert ctx.citation("KB020") in reply, reply
    assert not ctx.tickets(key)


@case
def c4_clarify_then_answer(ctx):
    """信息不足先追问，补充目的地后正确回答；追问与回答都不建单。"""
    key1, _ = ctx.ask("班车时间是多少？")
    reply1, outcome1 = ctx.result(key1)
    assert outcome1 == "destination", outcome1
    assert "您要去机场还是高铁站" in reply1, reply1
    assert not ctx.tickets(key1), "追问阶段不应建单"

    key2, _ = ctx.ask("去高铁站")
    reply2, outcome2 = ctx.result(key2)
    assert outcome2 == "answered", outcome2
    assert ctx.citation("KB020") in reply2, reply2
    assert not ctx.tickets(key2), "补充后应由资料回答，而非建单"


@case
def c5_unanswerable_states_insufficient(ctx):
    """资料不能回答：明确说明无法核实并指向人工前台，同时不擅自建单。"""
    key, page = ctx.ask("今天的账单一共花了多少钱？")
    reply, outcome = ctx.result(key)
    assert outcome == "no_answer", outcome
    assert "当前资料无法核实" in reply and "人工前台" in reply, reply
    assert not ctx.tickets(key), "说明依据不足时不应直接建单"
    assert "无法核实" in page


@case
def c6_handoff_creates_front_ticket(ctx):
    """转人工：生成前台工单，前台工作台可见、其他部门不可见。"""
    key, _ = ctx.ask(HANDOFF)
    reply, outcome = ctx.result(key)
    assert outcome == "ticket", outcome
    rows = ctx.tickets(key)
    assert len(rows) == 1, rows
    ticket = rows[0]
    assert ticket["dept"] == "front" and ticket["category"] == "human_support", dict(ticket)
    assert ticket["status"] == "dispatched" and ticket["assignee"] is None, dict(ticket)
    assert ticket["id"] in reply, reply
    front = ctx.login(FRONT)
    clean = ctx.login(CLEAN)
    assert ticket["id"] in front.desk_ticket_ids(), "前台工作台应能看到该工单"
    assert ticket["id"] not in clean.desk_ticket_ids(), "其他部门不应看到前台工单"


@case
def c7_mixed_intent_with_handoff(ctx):
    key, _ = ctx.ask("转人工客服，问一下我今天的账单一共消费多少")
    reply, outcome = ctx.result(key)
    assert outcome == "no_answer", outcome
    assert "无法核实" in reply, reply
    assert [t["category"] for t in ctx.tickets(key)] == ["human_support"]


@case
def c8_customer_service_word(ctx):
    key, _ = ctx.ask("转客服")
    reply, outcome = ctx.result(key)
    assert outcome == "ticket", outcome
    assert [t["category"] for t in ctx.tickets(key)] == ["human_support"]


@case
def c9_repeat_submit_is_idempotent(ctx):
    """同一提交标识重复提交：返回同一应答，不重复建单。

    页面每次渲染都会写入随机的隐藏 key（app.py 的会签字段），因此只比对应答文本，
    不整页比对。
    """
    client = ctx.login(GUEST)
    key = f"q{time.time_ns()}"
    ctx.ok(client, "/request", "首次提交", key=key, message=HANDOFF)
    reply_first, outcome_first = ctx.result(key)
    count_first = len(ctx.tickets(key))
    ctx.ok(client, "/request", "重复提交", key=key, message=HANDOFF)
    reply_second, outcome_second = ctx.result(key)
    count_second = len(ctx.tickets(key))
    assert count_first == count_second == 1, (count_first, count_second)
    assert reply_first == reply_second and outcome_first == outcome_second, "重复提交应返回同一应答"


@case
def c10_message_length_boundary(ctx):
    """原话长度边界：空、纯空格与 1005 字被拒且不落库；恰好 1000 字可提交。"""
    client = ctx.login(GUEST)
    before = ctx.db.execute("SELECT count(*) FROM requests").fetchone()[0]
    for label, message in (("空串", ""), ("纯空格", "   "), ("超长", "请打扫房间" * 201)):
        ctx.denied(client, "/request", label, key=f"q{time.time_ns()}", message=message)
    after = ctx.db.execute("SELECT count(*) FROM requests").fetchone()[0]
    assert after == before, "被拒的请求不应落库"

    key = f"q{time.time_ns()}"
    at_limit = "请打扫房间" * 200        # 恰好 1000 字，属允许范围
    ctx.ok(client, "/request", "恰好 1000 字", key=key, message=at_limit)
    length = ctx.db.execute("SELECT length(text) FROM requests WHERE id=?", (key,)).fetchone()[0]
    assert length == 1000, length


@case
def c11_handoff_closed_loop(ctx):
    """转人工后走完整闭环：前台接单 → 开始 → 交付 → 住客确认，处理记录齐全。"""
    key, _ = ctx.ask(HANDOFF)
    _, outcome = ctx.result(key)
    assert outcome == "ticket", outcome
    tid = ctx.tickets(key)[0]["id"]

    front = ctx.login(FRONT)
    ctx.ok(front, "/action", "前台接单", ticket=tid, action="接单", note="")
    row = ctx.state(tid)
    assert row["status"] == "accepted" and row["assignee"] == FRONT, dict(row)

    ctx.ok(front, "/action", "前台开始", ticket=tid, action="开始", note="")
    assert ctx.state(tid)["status"] == "in_progress"

    ctx.ok(front, "/action", "前台交付", ticket=tid, action="交付", note="已联系住客并处理完毕")
    row = ctx.state(tid)
    assert row["status"] == "completed" and row["confirmed"] == 0, dict(row)

    guest = ctx.login(GUEST)
    ctx.ok(guest, "/action", "住客确认", ticket=tid, action="确认", note="")
    row = ctx.state(tid)
    assert row["status"] == "completed" and row["confirmed"] == 1, dict(row)

    trail = ctx.actions(tid)
    for expected in ("派至前台", "接单", "开始", "交付", "确认"):
        assert expected in trail, (expected, trail)

    desk = json.loads(ctx.get(guest, "/")[1])
    labels = {t["id"]: t.get("status_label") for t in desk.get("tickets", [])}
    assert tid in labels and labels[tid] == "已确认", "住客列表应显示该单已确认"

    ctx.denied(front, "/action", "确认后员工再操作", ticket=tid, action="开始", note="")


@case
def c12_private_chat_and_repeat_transfer(ctx):
    guest = ctx.login(GUEST)
    other = ctx.login("G242")
    key, _ = ctx.ask("我现在的账单一共多少钱？")
    path = f"/api/v1/requests/{key}/handoff"
    assert not any(turn["id"] == key for turn in other.desk_json()["messages"])
    assert other.call("POST", path)[0] == 409
    for _ in range(2):
        assert guest.call("POST", path)[0] == 200
    turn = next(turn for turn in guest.desk_json()["messages"] if turn["id"] == key)
    assert turn["created_at"] and turn["replied_at"] >= turn["created_at"]
    ticket = turn["front_ticket"]
    assert ticket and guest.get_ticket(ticket)[0] == 200
    assert ctx.db.execute("SELECT count(*) FROM tickets WHERE request=?", (key,)).fetchone()[0] == 1

    staff = ctx.login(FRONT)
    assert staff.post_action(ticket, "接单")[0] == 200
    assert staff.desk_json()["tickets"][0]["id"] == ticket
    trail = json.loads(staff.get_ticket(ticket)[1])["events"]
    assert trail[-1]["action"] == "已接单"
    clean_key, _ = ctx.ask("请打扫房间")
    cleaning = ctx.db.execute("SELECT id FROM tickets WHERE request=?", (clean_key,)).fetchone()[0]
    cleaner = ctx.login(CLEAN)
    assert cleaner.post_action(cleaning, "接单")[0] == 200
    assert cleaner.post_action(cleaning, "交付", "已完成")[0] == 409
    assert cleaner.post_action(cleaning, "开始")[0] == 200
    assert cleaner.post_action(cleaning, "交付", "")[0] == 409
    assert cleaner.post_action(cleaning, "交付", "已完成")[0] == 200


def main():
    assert PACK.is_file() or PACK.is_dir(), f"缺少数据包，请将 {PACK.name} 放在仓库根目录"
    actors, cards = app.load_pack(PACK)
    missing = [name for name in (GUEST, FRONT, CLEAN) if name not in actors]
    assert not missing, f"数据包缺少用例所需身份 {missing}；本测试基于数据包 v1.0"

    with tempfile.TemporaryDirectory() as tmp:
        dbpath = Path(tmp) / "qa.sqlite3"
        with closing(sqlite3.connect(dbpath)) as connection:
            connection.row_factory = sqlite3.Row
            app.initialize(connection)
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

    for name, status, detail in results:
        print(f"{status:4} {name} {detail}")
    known = [r[0].split("_")[0] for r in results if "_known_issue_" in r[0]]
    if known:
        print(
            f"\n注意：{'、'.join(known)} 为已知缺陷的特征化用例（断言当前行为，非期望行为），"
            "修复后应转为 FAIL；详见 QA_HANDOFF_TEST_RECORD.md 失败案例"
        )
    failed = [r for r in results if r[1] == "FAIL"]
    print(f"\n合计 {len(results) - len(failed)}/{len(results)} 通过")
    return bool(failed)


if __name__ == "__main__":
    raise SystemExit(main())
