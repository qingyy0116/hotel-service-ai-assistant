"""验证本地 JEV 经过 HTTP、SQLite 和多轮追问的实际结果。"""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import threading

import app
from backend.jev.parser import LocalJevParser
from test.desk_http import DeskSession


def verify(server):
    base = f"http://127.0.0.1:{server.server_port}"
    session = DeskSession(base).login("G241")

    def submit(key, message):
        return session.post_request(key, message)

    with closing(sqlite3.connect(server.db)) as db:
        def tickets(key):
            return db.execute(
                "SELECT category,dept,priority FROM tickets WHERE request=? ORDER BY seq",
                (key,),
            ).fetchall()

        message = "水从卫生间地漏倒灌出来了，越积越多"
        submit("urgent", message)
        submit("urgent", message)
        assert tickets("urgent") == [("repair", "maintain", "urgent")]
        code, body = submit("knowledge", "请问早餐时间？")
        assert code == 200 and "KB001" in body
        assert tickets("knowledge") == []
        submit("incomplete", "空调")
        assert tickets("incomplete") == []
        submit("continued", "不制冷")
        assert tickets("continued") == [("repair", "maintain", "normal")]
        submit("water", "请送两瓶水")
        assert tickets("water") == [("bottled_water", "clean", "normal")]
        submit("cancel-and-repair", "水不用送了，但空调还是要修")
        state = db.execute("SELECT status FROM tickets WHERE request='water'").fetchone()
        assert state == ("cancelled",), state
        assert db.execute(
            "SELECT COUNT(*) FROM tickets WHERE request='cancel-and-repair' AND category='bottled_water'"
        ).fetchone() == (0,)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jev-model", type=Path, required=True)
    options = cli.parse_args()
    with tempfile.TemporaryDirectory() as tmp, app.ThreadingHTTPServer(("127.0.0.1", 0), app.Desk) as server:
        server.db = Path(tmp) / "test.sqlite3"
        server.sessions = {}
        from backend.pack_source import resolve_default_pack

        server.pack = app.load_pack(resolve_default_pack(app.ROOT))
        server.request_parser = LocalJevParser(options.jev_model)
        with closing(sqlite3.connect(server.db)) as db:
            app.initialize(db)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            verify(server)
            print("JEV HTTP integration passed")
        finally:
            server.shutdown()