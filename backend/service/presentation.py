from datetime import datetime

from backend.service.constants import BEIJING


def record(db, ticket, actor, action, note=""):
    at = datetime.now(BEIJING).isoformat(timespec="seconds")
    db.execute(
        "INSERT INTO events(ticket,actor,action,note,at) VALUES(?,?,?,?,?)",
        (ticket, actor, action, note, at),
    )