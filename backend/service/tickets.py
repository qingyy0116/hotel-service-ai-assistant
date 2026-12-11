import time
from datetime import datetime

from backend.service.constants import DEPT
from backend.service.presentation import record


def _now_iso():
    """首次生成时间统一写北京时间 ISO（秒级），与 requests.created_at 口径一致。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def expire(db, now):
    rows = db.execute(
        """SELECT id FROM tickets WHERE status='dispatched' AND alert='' AND
        queued + CASE priority WHEN 'urgent' THEN 180 ELSE 600 END <= ?""",
        (now,),
    ).fetchall()
    for row in rows:
        db.execute("UPDATE tickets SET status='timeout',alert='超时未接' WHERE id=?", (row[0],))
        record(db, row[0], "SYSTEM", "超时", "超过接单时限")


def dispatch_again(db, actors, actor, tid, dept, reason, assignee=None):
    from uuid import uuid4

    reason = (reason or "").strip()
    if actors[actor]["role"] != "manager" or dept not in DEPT:
        raise ValueError("改派需要经理与目标部门")
    if not reason:
        raise ValueError("改派需要填写原因")
    if assignee:
        staff = actors.get(assignee)
        if not staff or staff.get("role") != "staff" or staff.get("dept") != dept:
            raise ValueError("请选择目标部门内的员工")
    t = db.execute(
        "SELECT status,dept,assignee FROM tickets WHERE id=? AND alert!='历史归档'", (tid,)
    ).fetchone()
    if not t or t[0] not in ("timeout", "rejected", "dispatched"):
        raise ValueError("仅待接、超时或拒绝的任务可改派")
    if dept == t[1] and not assignee:
        raise ValueError("目标部门与原部门相同，请选择其他部门或指定执行人")
    if not any(a.get("role") == "staff" and a.get("dept") == dept for a in actors.values()):
        raise ValueError("目标部门无人可接，请选择可承接的部门")
    staff_note = f" · {actors[assignee]['name']}" if assignee else ""
    if t[2]:
        new = "T-" + uuid4().hex[:12]
        stamp = _now_iso()
        if assignee:
            db.execute(
                """INSERT INTO tickets(id,request,seq,room,category,description,priority,params,status,dept,assignee,queued,created_at,source)
                SELECT ?,request,(SELECT max(seq)+1 FROM tickets WHERE request=x.request),room,category,description,priority,params,'accepted',?,?,?,?,'live'
                FROM tickets x WHERE id=?""",
                (new, dept, assignee, time.time(), stamp, tid),
            )
        else:
            db.execute(
                """INSERT INTO tickets(id,request,seq,room,category,description,priority,params,status,dept,queued,created_at,source)
                SELECT ?,request,(SELECT max(seq)+1 FROM tickets WHERE request=x.request),room,category,description,priority,params,'dispatched',?,?,?,'live'
                FROM tickets x WHERE id=?""",
                (new, dept, time.time(), stamp, tid),
            )
        db.execute("UPDATE tickets SET alert='已转后续单',status='cancelled' WHERE id=?", (tid,))
        record(db, tid, actor, "改派至 " + new, reason + staff_note)
        record(db, new, actor, "承接 " + tid, reason + staff_note)
        if assignee:
            record(db, new, actor, "指派", actors[assignee]["name"])
    elif assignee:
        db.execute(
            "UPDATE tickets SET dept=?,status='accepted',assignee=?,queued=?,alert='' WHERE id=?",
            (dept, assignee, time.time(), tid),
        )
        record(
            db,
            tid,
            actor,
            "改派并指派",
            f"{DEPT[t[1]]} → {DEPT[dept]} · {actors[assignee]['name']}：{reason}",
        )
    else:
        db.execute(
            "UPDATE tickets SET dept=?,status='dispatched',assignee=NULL,queued=?,alert='' WHERE id=?",
            (dept, time.time(), tid),
        )
        record(db, tid, actor, "改派", f"{DEPT[t[1]]} → {DEPT[dept]}：{reason}")


def transition(db, actors, actor, tid, action, note):
    t = db.execute(
        "SELECT t.*,r.guest,r.stay FROM tickets t JOIN requests r ON r.id=t.request WHERE t.id=?", (tid,)
    ).fetchone()
    a = actors.get(actor, {})
    if not t or t["alert"] == "历史归档":
        raise ValueError("此工单不可操作")
    owner = actor == t["guest"] and a.get("stay") == t["stay"]
    staff = a.get("role") == "staff" and a["dept"] == t["dept"]
    assigned = staff and t["assignee"] == actor
    state = t["status"]
    if action == "拒绝":
        if staff and a["dept"] == t["dept"] and state == "dispatched" and not t["assignee"]:
            db.execute("UPDATE tickets SET status='rejected' WHERE id=?", (tid,))
            record(db, tid, actor, "拒绝", (note or "").strip() or "暂无法承接")
            return
        raise ValueError("仅待接单时可拒绝")

    choices = {
        "接单": (staff and state == "dispatched", "accepted"),
        "开始": (assigned and state == "accepted", "in_progress"),
        "交付": (
            assigned
            and state == "in_progress"
            and (
                note
                or t["category"] not in ("room_cleaning", "repair")
            ),
            "completed",
        ),
        "确认": (owner and state == "completed" and not t["confirmed"], "completed"),
        "退回": (owner and state == "completed" and not t["confirmed"] and note, "in_progress"),
        "撤回": (owner and state == "dispatched", "cancelled"),
    }
    if action == "交付":
        if staff and state == "accepted":
            raise ValueError("请先点击「开始」后再交付")
        if staff and state == "in_progress" and t["assignee"] and t["assignee"] != actor:
            who = actors.get(t["assignee"], {}).get("name") or t["assignee"]
            raise ValueError(f"该工单由 {who} 接单，请使用其账号交付，或刷新后处理本人接单的单")
        if staff and state == "in_progress" and not t["assignee"]:
            raise ValueError("请先接单后再交付")

    if action == "撤销加急":
        last = db.execute("SELECT action FROM events WHERE ticket=? AND action IN ('加急','撤销加急') ORDER BY seq DESC LIMIT 1", (tid,)).fetchone()
        if not (owner and state == "dispatched" and t["priority"] == "urgent" and last and last[0] == "加急"):
            raise ValueError("仅本人待接工单可撤销手动加急")
        db.execute("UPDATE tickets SET priority='normal' WHERE id=?", (tid,))
        record(db, tid, actor, action, "已恢复普通优先级")
        return

    if action == "加急":
        if not (owner and state == "dispatched"):
            raise ValueError("仅待接单工单可申请加急")
        if t["priority"] == "urgent":
            raise ValueError("该工单已是紧急优先级")
        db.execute("UPDATE tickets SET priority='urgent' WHERE id=?", (tid,))
        record(db, tid, actor, "加急", (note or "").strip() or "住客申请加急")
        return

    allowed, target = choices.get(action, (False, None))
    if not allowed:
        if action == "交付" and assigned and state == "in_progress":
            if t["category"] in ("room_cleaning", "repair") and not (note or "").strip():
                raise ValueError("保洁/维修交付请填写说明")
            raise ValueError("当前无法交付，请确认由您接单且工单状态正确")
        raise ValueError("身份或当前状态不允许此操作；交付和退回须填写说明")
    db.execute(
        "UPDATE tickets SET status=?,assignee=?,confirmed=? WHERE id=?",
        (target, actor if action == "接单" else t["assignee"], int(action == "确认"), tid),
    )
    record(db, tid, actor, action, note)