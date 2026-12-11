"""住客账单：按本次入住汇总房费与服务消费。

金额一律以整数「分」存储与计算，避免浮点误差导致合计与明细不一致。
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.pack_source import read_rows

BEIJING = timezone(timedelta(hours=8))

# 房型单价（分/晚）。模拟数据，仅用于生成本地账单。
ROOM_RATES = {"大床": 48000, "双床": 56000, "家庭": 88000, "套房": 128000}
DEFAULT_RATE = 48000

KIND_NAMES = {"room": "房费", "food": "餐饮", "laundry": "洗衣", "other": "杂费"}

# 服务消费模板：(相对入住日偏移天数, 时:分, 类别, 项目, 单价分, 数量)
CONSUMPTION = [
    (1, "12:30", "food", "客房送餐 · 简餐", 12800, 1),
    (2, "18:10", "food", "大堂吧 · 饮品", 5800, 2),
    (3, "09:20", "laundry", "洗衣服务 · 衬衣", 4800, 2),
    (4, "20:00", "other", "迷你吧 · 零食", 4500, 1),
]

HANDOFF_MESSAGE = "当前资料无法核实，可联系人工前台。"


def money(cents: int) -> str:
    """把整数分格式化为两位小数的元。"""
    return f"{cents // 100}.{cents % 100:02d}"


def _nights(stay: dict, today: datetime) -> int:
    start = datetime.fromisoformat(stay["check_in_at"])
    raw = stay.get("check_out_at")
    end = datetime.fromisoformat(raw) if raw else today
    return max((end.date() - start.date()).days, 1)


def seed_bill_items(db, pack_path) -> int:
    """为在住客房生成模拟账单。

    先删除该入住的旧明细再重建，因此可重复执行且结果一致；不同入住按序号
    略去不同消费项并调整数量，避免同房型同夜数的账单完全雷同。
    """
    rooms = {r["room_number"]: r["room_type"] for r in read_rows(pack_path, "data/rooms.jsonl")}
    stays = [s for s in read_rows(pack_path, "data/stays.jsonl") if s.get("stay_status") == "active"]
    now = datetime.now(BEIJING)
    written = 0
    for stay_index, stay in enumerate(stays):
        room_type = rooms.get(stay["room_number"], "")
        rate = ROOM_RATES.get(room_type, DEFAULT_RATE)
        nights = _nights(stay, now)
        start = datetime.fromisoformat(stay["check_in_at"])
        rows = [
            (
                f"BILL-{stay['stay_id']}-room",
                stay["stay_id"],
                "room",
                f"房费 · {room_type} {money(rate)}/晚 × {nights} 晚",
                rate * nights,
                start.isoformat(timespec="seconds"),
            )
        ]
        # 先清除该入住的旧明细，保证“略去某项”这类差异也能幂等重建
        db.execute("DELETE FROM bill_items WHERE stay=?", (stay["stay_id"],))
        for index, (offset, clock, kind, title, price, quantity) in enumerate(CONSUMPTION, start=1):
            # 按入住序号做确定性差异：不同入住略去不同的一项并调整数量，
            # 使同房型同夜数的两位住客也得到不同账单，且重复执行结果一致。
            if (stay_index + index) % 4 == 0:
                continue
            quantity += (stay_index + index) % 3
            at = (start + timedelta(days=offset)).replace(
                hour=int(clock[:2]), minute=int(clock[3:]), second=0, microsecond=0
            )
            rows.append(
                (
                    f"BILL-{stay['stay_id']}-{index}",
                    stay["stay_id"],
                    kind,
                    title if quantity == 1 else f"{title} × {quantity}",
                    price * quantity,
                    at.isoformat(timespec="seconds"),
                )
            )
        for row in rows:
            db.execute(
                "INSERT OR REPLACE INTO bill_items(id,stay,kind,title,amount_cents,occurred_at)"
                " VALUES(?,?,?,?,?,?)",
                row,
            )
            written += 1
    return written


def current_bill(runtime, actor: str) -> dict[str, Any]:
    """住客本人本次入住的账单；无数据时给出转人工提示。"""
    actors, _ = runtime.pack or ({}, {})
    person = actors.get(actor)
    if not person:
        raise ValueError("未知身份")
    if person.get("role") != "guest":
        raise PermissionError("仅住客可查询本人账单")
    stay = person.get("stay") or ""
    base = {"stay": stay, "room": person.get("room"), "guest": actor}
    if not stay:
        return {**base, "has_data": False, "message": HANDOFF_MESSAGE, "items": [], "total_cents": 0, "total": money(0)}
    with closing(sqlite3.connect(runtime.db)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            "SELECT id,kind,title,amount_cents,occurred_at FROM bill_items WHERE stay=? ORDER BY occurred_at",
            (stay,),
        ).fetchall()
    if not rows:
        return {**base, "has_data": False, "message": HANDOFF_MESSAGE, "items": [], "total_cents": 0, "total": money(0)}
    items = [
        {
            "id": row["id"],
            "kind": row["kind"],
            "kind_name": KIND_NAMES.get(row["kind"], row["kind"]),
            "title": row["title"],
            "amount_cents": row["amount_cents"],
            "amount": money(row["amount_cents"]),
            "occurred_at": row["occurred_at"],
        }
        for row in rows
    ]
    total = sum(row["amount_cents"] for row in rows)
    return {**base, "has_data": True, "items": items, "total_cents": total, "total": money(total)}
