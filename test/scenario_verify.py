"""按数据包原话复核四类服务、缺信息续办与一句多诉求。

运行：python scenario_verify.py
默认从仓库根目录读取数据包 ZIP 或同名解压目录。
"""
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import app
from backend.pack_source import read_rows, resolve_default_pack
from backend.service.constants import ROOT

PACK = resolve_default_pack(ROOT)


def index(suite):
    return {row["case_id"]: row for row in read_rows(PACK, f"cases/{suite}.jsonl")}


INTENT, QA, FLOWS = index("intent"), index("qa"), index("flows")


def spec(case_id):
    """取用例原话及预期，不另写测试文本。"""
    if case_id in INTENT:
        case = INTENT[case_id]
        return dict(guest=case["context"]["guest_id"], text=case["input"],
                    actions=case["expected_actions"], count=case["expected_ticket_count"],
                    outcome=case["expected_outcome"], cards=[])
    if case_id in QA:
        case = QA[case_id]
        return dict(guest=case["context"]["guest_id"], text=case["input"],
                    actions=case["expected_actions"], count=case["expected_ticket_count"],
                    outcome=case["expected_outcome"], cards=case["expected_card_ids"])
    case = FLOWS[case_id]
    step = case["steps"][0]
    return dict(guest=case["context"]["guest_id"], text=step["input"]["text"],
                actions=step["expected"]["actions"], count=step["expected"]["ticket_delta"],
                outcome=step["expected"].get("outcome", "ticket"), cards=[])


def send(db, actors, cards, guest, text, key=None):
    key = key or uuid4().hex
    reply = app.submit(db, actors, cards, guest, key, text)
    tickets = list(db.execute("SELECT * FROM tickets WHERE request=? ORDER BY seq", (key,)))
    return key, reply, tickets


def outcome(db, key):
    return db.execute("SELECT outcome FROM requests WHERE id=?", (key,)).fetchone()[0]


def assert_actions(tickets, expected):
    assert len(tickets) == len(expected), (len(tickets), len(expected))
    for ticket, want in zip(tickets, expected):
        assert ticket["category"] == want["issue_category"], (ticket["category"], want)
        assert ticket["dept"] == want["target"], (ticket["dept"], want)
        assert ticket["priority"] == want.get("priority", "normal"), (ticket["priority"], want)
        params = json.loads(ticket["params"] or "{}")
        for key, value in want.get("parameters", {}).items():
            assert params.get(key) == value, (key, params, want)


def describe(tickets):
    return "、".join(f"{t['category']}/{t['dept']} {t['id']}" for t in tickets)


def check_categories(actors, cards):
    table = [("保洁", "INT06"), ("保洁", "FLOW04"),
             ("维修", "INT11"), ("维修", "INT12"),
             ("物品补充", "INT07"), ("物品补充", "INT08"),
             ("服务咨询", "INT02"), ("服务咨询（问答）", "QA01")]
    lines = []
    for label, case_id in table:
        item = spec(case_id)
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            app.initialize(db)
            key, reply, tickets = send(db, actors, cards, item["guest"], item["text"])
            assert len(tickets) == item["count"], (case_id, tickets)
            assert_actions(tickets, item["actions"])
            assert outcome(db, key) == item["outcome"], (case_id, outcome(db, key))
            for card_id in item["cards"]:
                assert card_id in reply, (case_id, card_id, reply)
            shown = describe(tickets) if tickets else f"仅答复（{', '.join(item['cards']) or '无引用'}）"
            lines.append(f"{label} {case_id}「{item['text']}」→ {shown}")
    return lines


def check_missing_room(actors, cards):
    item = spec("INT11")  # 空调不制冷，请维修
    account = dict(actors)
    account["G241"] = {**actors["G241"], "room": ""}
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        first, reply1, tickets1 = send(db, account, cards, "G241", item["text"])
        assert not tickets1, tickets1
        assert outcome(db, first) == "clarify"
        assert "房间号" in reply1, reply1

        second, reply2, tickets2 = send(db, account, cards, "G241", "102房")
        assert len(tickets2) == 1, tickets2
        assert_actions(tickets2, item["actions"])
        assert tickets2[0]["room"] == "102", tickets2[0]["room"]
        assert "沿用" in reply2, reply2
        assert not db.execute("SELECT 1 FROM clarifications").fetchone()

        _, reply3, tickets3 = send(db, account, cards, "G241", "102房")
        assert not tickets3, tickets3
        assert "请补充" in reply3, reply3
    return (f"缺房号先追问（{reply1}）；补「102房」后按原话建单 {describe(tickets2)}；"
            f"再次只报房号不重复建单")


def check_missing_detail(actors, cards):
    vague = spec("INT41")  # 请送那个东西
    detail = spec("INT07")  # 送两条浴巾
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        first, reply1, tickets1 = send(db, actors, cards, "G241", vague["text"])
        assert not tickets1, tickets1
        assert outcome(db, first) == "clarify"
        assert "补充" in reply1, reply1

        second, reply2, tickets2 = send(db, actors, cards, "G241", detail["text"])
        assert len(tickets2) == 1, tickets2
        assert_actions(tickets2, detail["actions"])
        assert "沿用" in reply2, reply2
        assert not db.execute("SELECT 1 FROM clarifications").fetchone()
        assert db.execute("SELECT count(*) FROM tickets").fetchone()[0] == 1
    return (f"「请送那个东西」先追问（{reply1}）；补「送两条浴巾」后只建一张 "
            f"{describe(tickets2)}，无重复")


def check_repair_detail(actors, cards):
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        _, _, tickets = send(db, actors, cards, "G241", "插座没电")
        assert len(tickets) == 1 and tickets[0]["dept"] == "maintain", tickets
        params = json.loads(tickets[0]["params"])
        assert (params["equipment"], params["fault"]) == ("插座", "没电")
        _, reply, tickets = send(db, actors, cards, "G241", "插座")
        assert not tickets and "故障" in reply
        _, _, tickets = send(db, actors, cards, "G241", "没电")
        assert len(tickets) == 1 and tickets[0]["dept"] == "maintain"

    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        first, reply1, tickets1 = send(db, actors, cards, "G241", "空调")
        assert not tickets1, tickets1
        assert outcome(db, first) == "clarify"
        assert "故障" in reply1, reply1

        second, reply2, tickets2 = send(db, actors, cards, "G241", "不制冷")
        assert len(tickets2) == 1, tickets2
        params = json.loads(tickets2[0]["params"])
        assert tickets2[0]["category"] == "repair"
        assert params.get("equipment") == "空调" and params.get("fault") == "不制冷", params
        assert "沿用" in reply2, reply2
        assert not db.execute("SELECT 1 FROM clarifications").fetchone()

    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        _, _, generic = send(db, actors, cards, "G241", "空调坏了")
        assert len(generic) == 1, generic
        assert json.loads(generic[0]["params"]).get("fault") == "故障"

    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        _, reply1, tickets1 = send(db, actors, cards, "G241", "请打扫房间，另外空调")
        assert len(tickets1) == 1 and tickets1[0]["category"] == "room_cleaning", tickets1
        assert "故障" in reply1, reply1
        _, reply2, tickets2 = send(db, actors, cards, "G241", "不制冷")
        assert len(tickets2) == 1 and tickets2[0]["category"] == "repair", tickets2
        assert "沿用" in reply2, reply2
        assert db.execute("SELECT count(*) FROM tickets").fetchone()[0] == 2
        assert Counter(t["category"] for t in db.execute("SELECT category FROM tickets")) == Counter(
            {"room_cleaning": 1, "repair": 1})
    return "「空调」先追问故障，补「不制冷」后建 1 张维修单并带设备；「空调坏了」仍直接建单；混合句先建保洁单、补故障后共 2 张"


def check_amenity_detail(actors, cards):
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        first, reply1, tickets1 = send(db, actors, cards, "G241", "浴巾")
        assert not tickets1, tickets1
        assert outcome(db, first) == "clarify"
        assert "几条浴巾" in reply1, reply1

        second, reply2, tickets2 = send(db, actors, cards, "G241", "两条")
        assert len(tickets2) == 1, tickets2
        params = json.loads(tickets2[0]["params"])
        assert tickets2[0]["category"] == "amenity_supply"
        assert params.get("item") == "浴巾" and params.get("quantity") == 2, params
        assert tickets2[0]["description"] == "两条浴巾", tickets2[0]["description"]
        assert "沿用" in reply2, reply2
        assert not db.execute("SELECT 1 FROM clarifications").fetchone()

    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        first, reply1, tickets1 = send(db, actors, cards, "G241", "送")
        assert not tickets1, tickets1
        assert outcome(db, first) == "clarify"
        assert "补充" in reply1, reply1

        second, reply2, tickets2 = send(db, actors, cards, "G241", "两条浴巾")
        assert len(tickets2) == 1, tickets2
        params = json.loads(tickets2[0]["params"])
        assert params.get("item") == "浴巾" and params.get("quantity") == 2, params
        assert tickets2[0]["description"] == "送两条浴巾", tickets2[0]["description"]
        assert "沿用" in reply2, reply2

    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        _, _, once = send(db, actors, cards, "G241", "送两条浴巾")
        assert len(once) == 1 and once[0]["description"] == "送两条浴巾", once

    account = dict(actors)
    account["G241"] = {**actors["G241"], "room": ""}
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        _, reply1, tickets1 = send(db, account, cards, "G241", "浴巾")
        assert not tickets1 and "房间号" in reply1 and "几条浴巾" in reply1, reply1
        _, reply2, tickets2 = send(db, account, cards, "G241", "102房")
        assert not tickets2, tickets2
        assert "几条浴巾" in reply2, reply2
        _, _, tickets3 = send(db, account, cards, "G241", "两条")
        assert len(tickets3) == 1 and tickets3[0]["room"] == "102", tickets3
        assert json.loads(tickets3[0]["params"]).get("quantity") == 2
    return ("「浴巾」先追问数量，补「两条」后建 1 张并写成「两条浴巾」；"
            "分两次「送」+「两条浴巾」合并为「送两条浴巾」，中间无符号；整句仍正常建单；"
            "同时缺房号和数量时，补房号后仍先问数量，不提前建单")


def check_cleaning_detail(actors, cards):
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        first, reply1, tickets1 = send(db, actors, cards, "G241", "麻烦把门边那袋垃圾")
        assert not tickets1, tickets1
        assert outcome(db, first) == "clarify"
        assert "怎么处理" in reply1, reply1

        second, reply2, tickets2 = send(db, actors, cards, "G241", "收一下")
        assert len(tickets2) == 1, tickets2
        assert tickets2[0]["category"] == "room_cleaning"
        assert tickets2[0]["description"] == "麻烦把门边那袋垃圾收一下", tickets2[0]["description"]
        assert "沿用" in reply2, reply2
        assert not db.execute("SELECT 1 FROM clarifications").fetchone()

    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        _, _, once = send(db, actors, cards, "G241", "麻烦把门边那袋垃圾收一下")
        assert len(once) == 1 and once[0]["category"] == "room_cleaning", once
    return ("「麻烦把门边那袋垃圾」没有动作词，先追问怎么处理；补「收一下」后建 1 张保洁单，"
            "文本合并为「麻烦把门边那袋垃圾收一下」；带动作词整句仍正常建单")


def check_two_services(actors, cards):
    item = spec("FLOW06")  # 请打扫房间，另外空调坏了
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        key, reply, tickets = send(db, actors, cards, item["guest"], item["text"])
        assert len(tickets) == 2, tickets
        assert_actions(tickets, item["actions"])
        assert [t["seq"] for t in tickets] == [1, 2], [t["seq"] for t in tickets]
        assert len({t["request"] for t in tickets}) == 1
        assert all(t["room"] == actors[item["guest"]]["room"] for t in tickets)
        assert Counter(t["category"] for t in tickets) == Counter(
            {"room_cleaning": 1, "repair": 1})
        assert db.execute("SELECT count(*) FROM tickets").fetchone()[0] == 2

        again = app.submit(db, actors, cards, item["guest"], key, item["text"])
        assert again == reply
        assert db.execute("SELECT count(*) FROM tickets").fetchone()[0] == 2

    account = dict(actors)
    account["G241"] = {**actors["G241"], "room": ""}
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        app.initialize(db)
        _, first_reply, none_yet = send(db, account, cards, "G241", item["text"])
        assert not none_yet, none_yet
        assert "房间号" in first_reply, first_reply
        _, second_reply, pending_room = send(db, account, cards, "G241", "102房")
        assert len(pending_room) == 2, pending_room
        assert_actions(pending_room, item["actions"])
        assert [t["seq"] for t in pending_room] == [1, 2]
        assert all(t["room"] == "102" for t in pending_room)
        assert "沿用" in second_reply, second_reply
    return (f"「{item['text']}」→ 两张单 {describe(tickets)}，序号 1/2，无漏项、无多建；"
            f"缺房号时先追问，补「102房」后两张草稿一并补建")


CHECKS = [("四类服务原话", check_categories),
          ("缺房号续办", check_missing_room),
          ("缺必要信息服务续办", check_missing_detail),
          ("维修缺故障描述续办", check_repair_detail),
          ("用品缺数量与分段续办", check_amenity_detail),
          ("保洁缺动作续办", check_cleaning_detail),
          ("一句两服务", check_two_services)]


def main():
    actors, cards = app.load_pack(PACK)
    failures = []
    print(f"数据包：{PACK}")
    for label, check in CHECKS:
        try:
            detail = check(actors, cards)
        except Exception as exc:  # 单场景失败不影响其余场景
            failures.append((label, exc))
            print(f"[失败] {label}：{exc!r}")
            continue
        if isinstance(detail, list):
            print(f"[通过] {label}：")
            for line in detail:
                print("  - " + line)
        else:
            print(f"[通过] {label}：{detail}")
    print(f"合计 {len(CHECKS) - len(failures)}/{len(CHECKS)} 组通过")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
