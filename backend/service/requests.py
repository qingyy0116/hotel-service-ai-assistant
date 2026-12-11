from datetime import datetime
import json
import time
from uuid import uuid4

from backend import followup
from backend.request_parser import Action, CLAIMED_ROOM, DEPARTMENTS, RULE_PARSER, ParseContext, parse
from backend.service.constants import DEPT
from backend.service.presentation import record
from backend.service.tickets import transition


def claimed_rooms(text):
    return [first or second for first, second in CLAIMED_ROOM.findall(text)]


def resolve_room(guest, pending, message):
    room = guest.get("room") or ""
    if not room and pending and pending.room:
        room = pending.room
    claims = list(dict.fromkeys(claimed_rooms(message)))
    stay_room = guest.get("stay_room") or ""
    wrong = False
    if claims:
        if len(claims) > 1 or (room and claims[0] != room) or (stay_room and claims[0] != stay_room):
            wrong = True
        elif not room:
            room = claims[0]
    return room, not room, wrong


def saved_reply(db, guest, actor, key, message):
    previous = db.execute("SELECT guest,text,reply,stay FROM requests WHERE id=?", (key,)).fetchone()
    if previous:
        if tuple(previous)[:2] != (actor, message) or previous[3] != (guest.get("stay") or ""):
            raise ValueError("提交标识冲突")
        return previous[2]


def validate_request(guest, key, message):
    text = (message or "").strip()
    if guest["role"] != "guest" or not text or len(text) > 1000 or not key:
        raise ValueError("请选择住客并输入 1 至 1000 字的需求")


def create_ticket(db, actors, actor, key, seq, room, action, created_at=None):
    tid = "T-" + uuid4().hex[:12]
    dept = DEPARTMENTS[action.category]
    available = any(a.get("role") == "staff" and a.get("dept") == dept for a in actors.values())
    alert = "" if available else "无人可派"
    stamp = created_at or datetime.now().astimezone().isoformat(timespec="seconds")
    db.execute("""INSERT INTO tickets(id,request,seq,room,category,dept,description,priority,status,params,alert,queued,created_at,source)
        VALUES(?,?,?,?,?,?,?,?,'dispatched',?,?,?,?,'live')""",
        (tid,key,seq,room,action.category,dept,action.text,action.priority,json.dumps(action.params,ensure_ascii=False),alert,time.time(),stamp))
    record(db,tid,actor,"派至"+DEPT[dept])
    if alert:
        record(db,tid,"SYSTEM",alert,"等待经理协调")
    return tid, dept, alert


def handoff(db, actors, actor, key):
    person = actors[actor]
    row = db.execute("SELECT guest,stay,text,outcome FROM requests WHERE id=?", (key,)).fetchone()
    if (not row or person["role"] != "guest" or not person.get("room") or not person.get("stay")
            or (row[0], row[1]) != (actor, person["stay"]) or row[3] not in ("handoff","no_answer")):
        raise ValueError("无法转接该请求")
    if db.execute("SELECT 1 FROM tickets WHERE request=? AND category='human_support'", (key,)).fetchone():
        return
    seq = db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM tickets WHERE request=?", (key,)).fetchone()[0]
    create_ticket(db, actors, actor, key, seq, person["room"], Action("create_ticket", row[2], "human_support"))


def submit(db, actors, cards, actor, key, message, *, parser=RULE_PARSER, received_at=None):
    guest = actors[actor]
    validate_request(guest, key, message)
    reply = saved_reply(db, guest, actor, key, message)
    if reply is not None:
        return reply
    stay = guest.get("stay") or ""
    last = db.execute(
        "SELECT outcome FROM requests WHERE guest=? AND stay=? ORDER BY rowid DESC LIMIT 1", (actor, stay)
    ).fetchone()
    stamp = received_at or datetime.now().astimezone().isoformat(timespec="seconds")
    db.execute("INSERT INTO requests(id,guest,stay,text,reply,created_at,source) VALUES(?,?,?,?,?,?,'live')", (key, actor, stay, message, "", stamp))
    replies, outcomes = [], []
    seq = 0
    open_tickets = db.execute(
        """SELECT t.id,t.category FROM tickets t JOIN requests r ON r.id=t.request
        WHERE r.guest=? AND r.stay=? AND t.status='dispatched'""",
        (actor, stay),
    )
    pending = followup.load(db, actor, stay)
    room, room_missing, wrong_room = resolve_room(guest, pending, message)
    context = ParseContext(room, last[0] if last else "", tuple(map(tuple, open_tickets)), cards)
    actions, continued = followup.merge(
        pending, parse(message, context, parser).actions, room=room, text=message
    )
    blocked = []
    for action in actions:
        part = action.text
        detail = followup.missing_detail(action)
        if action.kind == "cancel_ticket":
            current = db.execute("SELECT status FROM tickets WHERE id=?", (action.ticket_id,)).fetchone()
            if current and current[0] == "dispatched" and not wrong_room:
                transition(db, actors, actor, action.ticket_id, "撤回", part)
                replies.append("已撤回 " + action.ticket_id)
            else:
                ambiguous = any(not action.category or kind == action.category for _, kind in context.pending)
                replies.append("请从下方选择要撤回的工单。" if ambiguous else "已收到，本次不安排服务。")
            outcomes.append("no_action")
        elif action.kind == "answer_question":
            answer, ids = action.outcome, action.card_ids
            outcomes.append(answer)
            replies.extend(
                f"{cards[k]['content']}〔{k} v{cards[k]['version']} · {cards[k]['source_path']}〕" for k in ids
            )
            if answer in ("destination", "no_answer"):
                replies.append(
                    "您要去机场还是高铁站？" if answer == "destination" else "当前资料无法核实，可联系人工前台。"
                )
        elif action.kind == "clarify" or not stay or not room or wrong_room or detail:
            outcomes.append("clarify")
            if action.kind == "create_ticket":
                blocked.append(action)
            if not stay or room_missing:
                replies.append("请提供房间号，以便继续办理；也可联系人工前台。")
            elif wrong_room:
                replies.append("您提供的房号与本次入住不一致，请核实后再提交。")
            elif detail:
                replies.append(detail)
            else:
                replies.append("请补充服务对象或具体事项；也可联系人工前台。")
        else:
            seq += 1
            tid, dept, alert = create_ticket(db, actors, actor, key, seq, room, action, created_at=stamp)
            replies.append(f"{part}：已登记 {tid}，{DEPT[dept]}。" + ("酒店正在协调。" if alert else ""))
            if action.priority == "urgent":
                replies.append("紧急情况请立即联系前台值班人员。")
            outcomes.append("ticket")
    ticket_created = "ticket" in outcomes
    if continued and ticket_created:
        replies.append("已沿用您上一条需求继续办理。")
    outcome = next((o for o in outcomes if o != "ticket"), "ticket") if outcomes else "clarify"
    if stay:
        if outcome == "clarify":
            drafts = followup.drafts_from(blocked)
            if room_missing or wrong_room:
                saved = followup.merge_drafts(pending.drafts if pending else (), drafts)
            else:
                saved = drafts
                if not saved and pending and pending.drafts and pending.missing in ("details", "room"):
                    saved = pending.drafts
            has_intent = bool(saved) or any(a.kind == "clarify" and not claimed_rooms(a.text) for a in actions)
            if has_intent or room_missing or wrong_room:
                text = pending.text + "；" + message if pending and message not in pending.text else message
                followup.save(
                    db,
                    actor,
                    stay,
                    text=text,
                    room="" if (room_missing or wrong_room) else room,
                    drafts=saved,
                    missing="room" if (room_missing or wrong_room) else "details",
                )
                for prompt in followup.detail_prompt(saved):
                    if prompt not in replies:
                        replies.append(prompt)
        elif ticket_created or outcome == "no_action":
            followup.clear(db, actor, stay)
    reply = " ".join(replies) or "请补充具体需求。"
    db.execute("UPDATE requests SET reply=?,outcome=?,replied_at=? WHERE id=?", (reply, outcome, datetime.now().astimezone().isoformat(), key))
    return reply