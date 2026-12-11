"""运行 python smoke.py，在临时数据库验证三端交接。"""
import json
import sqlite3
import tempfile
import threading
from contextlib import closing
from pathlib import Path

import app
from test.desk_http import DeskSession


def run(server):
    base = f"http://127.0.0.1:{server.server_port}"
    g = DeskSession(base).login("G241")
    fields = dict(key="retry", message="请打扫房间，另外空调坏了")
    code, body = g.post_request(fields["key"], fields["message"])
    assert code == 200, body
    desk = json.loads(body)["desk"]["tickets"]
    assert len(desk) >= 2
    code, _ = g.post_request(fields["key"], fields["message"])
    assert code == 200
    cleaning = next(t for t in desk if t.get("dept") == "clean")
    ticket = cleaning["id"]
    staff = DeskSession(base).login("STAFF-clean-1")
    for action in ("接单", "开始", "交付"):
        code, _ = staff.post_action(ticket, action, "已清洁")
        assert code == 200, action
    guest = DeskSession(base).login("G241")
    code, _ = guest.post_action(ticket, "退回", "门口仍有垃圾")
    assert code == 200
    staff = DeskSession(base).login("STAFF-clean-1")
    code, _ = staff.post_action(ticket, "交付", "已清理门口")
    assert code == 200
    guest = DeskSession(base).login("G241")
    code, body = guest.post_action(ticket, "确认")
    assert code == 200 and any(t.get("status_label") == "已确认" for t in json.loads(body)["desk"]["tickets"] if t["id"] == ticket)
    code, body = guest.post_request("qa", "我这张订单含早餐吗？")
    assert code == 200 and "KB004" in json.dumps(json.loads(body), ensure_ascii=False)
    assert ticket not in DeskSession(base).login("G242").desk_ticket_ids()
    assert ticket in DeskSession(base).login("MANAGER-1").desk_ticket_ids()
    with closing(sqlite3.connect(server.db)) as db:
        assert db.execute("SELECT COUNT(*) FROM tickets").fetchone() == (2,)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, app.ThreadingHTTPServer(("127.0.0.1", 0), app.Desk) as server:
        server.db = Path(tmp) / "test.sqlite3"
        with closing(sqlite3.connect(server.db)) as connection:
            app.initialize(connection)
        server.sessions = {}
        from backend.pack_source import resolve_default_pack

        pack = resolve_default_pack(app.ROOT)
        server.pack = app.load_pack(pack)
        server.pack_path = pack
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            run(server)
            print("HTTP smoke test passed")
        finally:
            server.shutdown()