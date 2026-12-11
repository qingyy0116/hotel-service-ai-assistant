from __future__ import annotations

import secrets
import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

from backend.history import visible_ticket
from starlette.exceptions import HTTPException

from backend.service.constants import BEIJING, DEPT, STATUS
from backend.service.requests import handoff, saved_reply, submit, validate_request
from backend.service.runtime import Runtime
from backend.service.profile import hints_for_ticket
from backend.service.tickets import dispatch_again, expire, transition


def list_actors(runtime: Runtime) -> list[dict[str, str]]:
    actors, _ = runtime.pack or ({}, {})
    return [{"id": aid, "name": meta["name"], "role": meta["role"]} for aid, meta in actors.items()]


def status_label(t: sqlite3.Row) -> str:
    if t["confirmed"]:
        return "已确认"
    state = t["status"]
    if t["alert"] == "历史归档":
        return "历史归档 · " + {
            "completed": "已完成",
            "timeout": "已超时",
            "cancelled": "已取消",
            "rejected": "已拒绝",
        }.get(state, state)
    return STATUS.get(
        state,
        {"timeout": "酒店正在协调 · 超时", "rejected": "酒店正在协调 · 拒绝", "cancelled": "已结束"}.get(state, state),
    )


def ticket_actions(role: str, t: sqlite3.Row, actor_id: str | None = None) -> tuple[list[str], bool, bool]:
    if t["confirmed"] or t["alert"] == "历史归档":
        return [], False, False
    state = t["status"]
    if role == "guest":
        actions = {"dispatched": ["撤回"], "completed": ["确认", "退回"]}.get(state, [])
    elif role == "staff":
        taken = (
            t["assignee"]
            and actor_id
            and t["assignee"] != actor_id
            and state in ("accepted", "in_progress")
        )
        if taken:
            actions = []
        else:
            actions = {
                "dispatched": ["接单", "拒绝"],
                "accepted": ["开始"],
                "in_progress": ["交付"],
            }.get(state, [])
    else:
        actions = []
    if role == "guest":
        needs_note = any(x in actions for x in ("退回",))
    elif role == "staff":
        needs_note = "交付" in actions and t["category"] in ("room_cleaning", "repair")
    else:
        needs_note = False
    can_reassign = role == "manager" and state in ("dispatched", "rejected", "timeout")
    return actions, needs_note, can_reassign


def ticket_query(actor: str, person: dict) -> tuple[str, tuple]:
    join = " FROM tickets t JOIN requests r ON r.id=t.request"
    if person["role"] == "guest":
        guest_fields = """SELECT t.*,r.guest, (SELECT action FROM events WHERE ticket=t.id
            AND action IN ('加急','撤销加急') ORDER BY seq DESC LIMIT 1) AS last_priority_action"""
        return guest_fields + join + " WHERE r.guest=? AND r.stay=?", (actor, person["stay"])
    query = "SELECT t.*,r.guest" + join
    if person["role"] == "staff":
        return query + " WHERE t.dept=? AND (t.assignee IS NULL OR t.assignee=?)", (person["dept"], actor)
    return query, ()


def _queued_iso(t: sqlite3.Row) -> str | None:
    raw = t["queued"]
    if raw is None:
        return None
    stamp = datetime.fromtimestamp(float(raw), tz=timezone.utc).astimezone(BEIJING)
    return stamp.isoformat(timespec="seconds")


def _created_iso(t: sqlite3.Row) -> str | None:
    """工单首次生成时间：优先 created_at，未回填的历史行回退 queued。

    queued 会在改派、加急时被重写，只作回退口径，不能作为展示来源。
    """
    keys = t.keys()
    if "created_at" in keys and t["created_at"]:
        return t["created_at"]
    return _queued_iso(t)


def ticket_to_json(
    t: sqlite3.Row,
    role: str,
    actors: dict | None = None,
    actor_id: str | None = None,
    *,
    profile_hints: list[str] | None = None,
) -> dict[str, Any]:
    actions, needs_note, can_reassign = ticket_actions(role, t, actor_id)
    params = json.loads(t["params"] or "{}")
    assignee = t["assignee"]
    assignee_name = None
    if assignee and actors:
        assignee_name = actors.get(assignee, {}).get("name")
    can_expedite = (
        role == "guest"
        and t["status"] == "dispatched"
        and t["priority"] != "urgent"
        and t["alert"] != "历史归档"
    )
    if role == "guest" and t["status"] == "dispatched" and t["priority"] == "urgent" and t["alert"] != "历史归档":
        if "last_priority_action" in t.keys() and t["last_priority_action"] == "加急":
            actions.append("撤销加急")
    return {
        "id": t["id"],
        "description": t["description"],
        "status": t["status"],
        "status_label": status_label(t),
        "room": t["room"],
        "dept": t["dept"],
        "dept_name": DEPT[t["dept"]],
        "priority": t["priority"],
        "alert": t["alert"] or None,
        "assignee_id": assignee,
        "assignee_name": assignee_name,
        "actions": actions,
        "needs_note": needs_note,
        "can_reassign": can_reassign,
        "can_expedite": can_expedite,
        "params": params,
        "created_at": _created_iso(t),
        "profile_hints": profile_hints or [],
    }


def load_desk(runtime: Runtime, actor: str, *, receipt: str | None = None) -> dict[str, Any]:
    actors, _ = runtime.pack or ({}, {})
    person = actors.get(actor)
    if not person:
        raise HTTPException(403, "未知身份")
    with closing(sqlite3.connect(runtime.db)) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute("BEGIN IMMEDIATE")
            expire(db, time.time())
        query, args = ticket_query(actor, person)
        if person["role"] == "manager":
            order = (
                " ORDER BY CASE WHEN COALESCE(t.alert,'')='历史归档' THEN 1 ELSE 0 END,"
                " t.rowid DESC"
            )
        elif person["role"] == "staff":
            order = """ ORDER BY CASE WHEN t.assignee=? AND t.status IN ('accepted','in_progress') THEN 0 ELSE 1 END,
                CASE WHEN t.status IN ('accepted','in_progress') THEN
                    (SELECT MAX(seq) FROM events WHERE ticket=t.id AND action IN ('接单','accepted','指派','改派'))
                END DESC, t.priority DESC,t.rowid DESC"""
            args = (*args, actor)
        else:
            order = """ ORDER BY CASE WHEN t.status IN ('dispatched','accepted','in_progress') THEN 0 ELSE 1 END,
                t.rowid DESC"""
        tickets = db.execute(query + order, args).fetchall()
        ticket_rows: list[dict[str, Any]] = []
        for t in tickets:
            hints: list[str] = []
            if (
                person["role"] == "staff"
                and runtime.pack_path
                and "guest" in t.keys()
            ):
                params = json.loads(t["params"] or "{}")
                hints = hints_for_ticket(
                    runtime.pack_path,
                    t["guest"],
                    t["category"],
                    t["dept"],
                    db=db,
                    ticket_item=(params.get("item") if isinstance(params.get("item"), str) else None),
                )
            ticket_rows.append(ticket_to_json(t, person["role"], actors, actor, profile_hints=hints))
        payload: dict[str, Any] = {
            "actor": {"id": actor, "name": person["name"], "role": person["role"]},
            "tickets": ticket_rows,
        }
        if person["role"] == "guest":
            gargs = (actor, person["stay"])
            payload["messages"] = [dict(row) for row in db.execute("""
                SELECT r.id,r.text,r.reply,r.outcome,r.created_at,r.replied_at,
                    (SELECT t.id FROM tickets t WHERE t.request=r.id AND t.category='human_support' LIMIT 1) AS front_ticket
                FROM requests r WHERE r.guest=? AND r.stay=?
                ORDER BY COALESCE(julianday(r.created_at),0),r.rowid""", gargs)]
            sql = "SELECT reply FROM requests WHERE guest=? AND stay=? ORDER BY rowid DESC LIMIT 1"
            if receipt:
                sql = "SELECT reply FROM requests WHERE guest=? AND stay=? AND id=?"
                gargs = (actor, person["stay"], receipt)
            latest = db.execute(sql, gargs).fetchone()
            if latest and latest[0]:
                payload["last_reply"] = latest[0]
    return payload


def switch_session(runtime: Runtime, actor: str) -> str:
    actors, _ = runtime.pack or ({}, {})
    if actor not in actors:
        raise HTTPException(403, "无效身份")
    token = secrets.token_urlsafe(24)
    runtime.sessions[token] = actor
    return token


def clear_session(runtime: Runtime, token: str | None) -> None:
    if token:
        runtime.sessions.pop(token, None)


def submit_request(runtime: Runtime, actor: str, key: str, message: str) -> None:
    actors, cards = runtime.pack
    # 秒级口径：请求与由它派生的工单共用同一时间串，展示时不出现微秒差异
    received_at = datetime.now().astimezone().isoformat(timespec="seconds")
    parser = runtime.request_parser
    with closing(sqlite3.connect(runtime.db)) as db, db:
        db.row_factory = sqlite3.Row
        if hasattr(parser, "prepare"):
            validate_request(actors[actor], key, message)
            if saved_reply(db, actors[actor], actor, key, message) is None:
                parser = parser.prepare(message)
        db.execute("BEGIN IMMEDIATE")
        expire(db, time.time())
        submit(db, actors, cards, actor, key, message, parser=parser, received_at=received_at)


def transfer_request(runtime: Runtime, actor: str, key: str):
    with closing(sqlite3.connect(runtime.db)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        handoff(db, runtime.pack[0], actor, key)


def run_action(runtime: Runtime, actor: str, ticket_id: str, action: str, note: str) -> None:
    actors, _ = runtime.pack
    with closing(sqlite3.connect(runtime.db)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        expire(db, time.time())
        transition(db, actors, actor, ticket_id, action, note)


def run_reassign(
    runtime: Runtime,
    actor: str,
    ticket_id: str,
    dept: str,
    note: str,
    assignee: str | None = None,
) -> None:
    actors, _ = runtime.pack
    with closing(sqlite3.connect(runtime.db)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        expire(db, time.time())
        dispatch_again(db, actors, actor, ticket_id, dept, note, assignee)


def list_staff_availability(runtime: Runtime, actor: str, dept: str | None = None) -> list[dict[str, Any]]:
    actors, _ = runtime.pack or ({}, {})
    person = actors.get(actor)
    if not person or person.get("role") != "manager":
        raise HTTPException(403, "仅经理可查看员工负载")
    with closing(sqlite3.connect(runtime.db)) as db:
        busy = {
            row[0]
            for row in db.execute(
                """SELECT assignee FROM tickets
                WHERE assignee IS NOT NULL AND status IN ('accepted','in_progress')
                AND COALESCE(alert,'') != '历史归档'"""
            ).fetchall()
        }
    staff: list[dict[str, Any]] = []
    for aid, meta in actors.items():
        if meta.get("role") != "staff":
            continue
        if dept and meta.get("dept") != dept:
            continue
        code = meta["dept"]
        staff.append(
            {
                "id": aid,
                "name": meta["name"],
                "dept": code,
                "dept_name": DEPT[code],
                "busy": aid in busy,
            }
        )
    staff.sort(key=lambda row: (row["busy"], row["name"]))
    return staff


def load_ticket(runtime: Runtime, actor: str, ticket_id: str) -> dict[str, Any]:
    actors, _ = runtime.pack or ({}, {})
    person = actors.get(actor, {})
    with closing(sqlite3.connect(runtime.db)) as db:
        db.row_factory = sqlite3.Row
        if person.get("role") == "guest":
            row = visible_ticket(db, actor, person["stay"], ticket_id)
        elif person.get("role") == "manager":
            row = db.execute(
                """SELECT t.*, r.guest FROM tickets t JOIN requests r ON r.id=t.request
                   WHERE t.id=?""",
                (ticket_id,),
            ).fetchone()
        elif person.get("role") == "staff":
            row = db.execute(
                """SELECT t.*, r.guest FROM tickets t JOIN requests r ON r.id=t.request
                   WHERE t.id=? AND t.dept=? AND (t.assignee IS NULL OR t.assignee=?)""",
                (ticket_id, person["dept"], actor),
            ).fetchone()
        else:
            row = None
        if not row:
            raise HTTPException(403)
        events = []
        for event in db.execute(
            "SELECT at, actor, action, note FROM events WHERE ticket=? ORDER BY seq", (ticket_id,)
        ):
            name = actors.get(event["actor"], {}).get("name")
            if not name:
                name = (
                    "系统"
                    if event["actor"] == "SYSTEM"
                    else "住客"
                    if event["actor"] and event["actor"].startswith("G")
                    else "酒店员工"
                )
            events.append(
                {
                    "at": event["at"],
                    "actor": event["actor"],
                    "actor_name": name,
                    "action": "已接单" if event["action"] in ("accepted","接单") else event["action"],
                    "note": event["note"] or "",
                }
            )
        hints: list[str] = []
        if (
            person.get("role") == "staff"
            and runtime.pack_path
            and row
            and "guest" in row.keys()
        ):
            params = json.loads(row["params"] or "{}")
            hints = hints_for_ticket(
                runtime.pack_path,
                row["guest"],
                row["category"],
                row["dept"],
                db=db,
                ticket_item=(params.get("item") if isinstance(params.get("item"), str) else None),
            )
        return {
            "ticket": ticket_to_json(row, person.get("role", ""), actors, profile_hints=hints),
            "events": events,
        }