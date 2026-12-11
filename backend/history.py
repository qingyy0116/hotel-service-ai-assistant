from backend.db import backfill_ticket_created_at
from backend.pack_source import read_rows


def visible_ticket(db,guest,stay,tid):
    return db.execute("""SELECT t.* FROM tickets t JOIN requests r ON r.id=t.request
        WHERE t.id=? AND r.guest=? AND r.stay=?""",(tid,guest,stay)).fetchone()


def import_history(db,path):
    db.execute("CREATE TABLE IF NOT EXISTS imports(name TEXT PRIMARY KEY)")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM imports WHERE name='history-v1'").fetchone():
            if not db.execute("SELECT 1 FROM imports WHERE name='analytics-source-v1'").fetchone():
                db.executemany("UPDATE requests SET source='archive' WHERE id=? AND guest=? AND stay=?",
                               ((r["request_id"], r.get("guest_id"), r["stay_id"])
                                for r in read_rows(path, "data/events.jsonl") if r["event_type"]=="service_request"))
                db.executemany("UPDATE tickets SET source='archive' WHERE id=? AND request=?",
                               ((t["ticket_id"], t["request_id"]) for t in read_rows(path, "data/work_orders.jsonl")))
                db.execute("UPDATE requests SET source='live' WHERE source IS NULL AND reply != ''")
                db.execute("""UPDATE tickets SET source='live' WHERE source IS NULL AND id IN
                    (SELECT ticket FROM events WHERE action LIKE '派至%' OR action LIKE '承接 %')""")
                db.execute("INSERT INTO imports VALUES('analytics-source-v1')")
            if not db.execute("SELECT 1 FROM imports WHERE name='request-times-v1'").fetchone():
                db.executemany("""UPDATE requests SET created_at=? WHERE id=? AND guest=? AND stay=?
                    AND created_at IS NULL""", ((r["occurred_at"], r["request_id"], r.get("guest_id"), r["stay_id"])
                    for r in read_rows(path,"data/events.jsonl") if r["event_type"]=="service_request"))
                db.execute("INSERT INTO imports VALUES('request-times-v1')")
            return
        rooms={s["stay_id"]:s["room_number"] for s in read_rows(path,"data/stays.jsonl")}
        events=read_rows(path,"data/events.jsonl")
        requests={r["request_id"]:r for r in events if r["event_type"]=="service_request"}
        for r in requests.values():
            db.execute("INSERT INTO requests(id,guest,stay,text,reply,outcome,created_at,source) VALUES(?,?,?,?,?,?,?,'archive')",
                       (r["request_id"],r.get("guest_id"),r["stay_id"],r["text"],"",r["outcome"],r["occurred_at"]))
        for t in read_rows(path,"data/work_orders.jsonl"):
            r=requests[t["request_id"]]
            db.execute("""INSERT INTO tickets(id,request,seq,room,category,dept,description,priority,status,assignee,alert,source)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,'archive')""",(t["ticket_id"],r["request_id"],t["action_seq"],rooms[r["stay_id"]],t["issue_category"],t["target"],r["text"],t["priority"],t["status"],t["assignee_id"],"历史归档"))
        for e in sorted((e for e in events if e["event_type"]=="work_order_status"),key=lambda e:(e["ticket_id"],e["event_seq"])):
            db.execute("INSERT INTO events(ticket,actor,action,note,at) VALUES(?,?,?,?,?)",(e["ticket_id"],e.get("actor_id","SYSTEM"),e["to_status"],e.get("reason") or str(e.get("delivered_item") or ""),e["occurred_at"]))
        backfill_ticket_created_at(db)
        db.execute("INSERT INTO imports VALUES('history-v1'),('request-times-v1'),('analytics-source-v1')")
