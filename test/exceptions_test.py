"""补充包内流程未单列的异常与改派回归。"""
import sqlite3
import time
from contextlib import closing
from uuid import uuid4
import app
from test.acceptance import PACK


def verify():
    actors,cards=app.load_pack(PACK)
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory=sqlite3.Row
        app.initialize(db)

        def send(text, accounts=actors, key=None):
            key=key or uuid4().hex
            reply=app.submit(db,accounts,cards,"G241",key,text)
            return reply,db.execute("SELECT id FROM tickets WHERE request=?",(key,)).fetchall()

        noroom={**actors,"G241":{**actors["G241"],"room":""}}
        assert not send("送两瓶水",noroom)[1]
        offline={k:v for k,v in actors.items() if v.get("dept")!="clean"}
        _,rows=send("送两瓶水",offline)
        tid=rows[0][0]
        def state(ticket):
            return db.execute("SELECT * FROM tickets WHERE id=?",(ticket,)).fetchone()
        assert state(tid)["alert"]=="无人可派"
        app.dispatch_again(db,offline,"MANAGER-1",tid,"front","前台代送")
        assert state(tid)["dept"]=="front" and not state(tid)["alert"]
        app.expire(db,time.time()+601)
        app.expire(db,time.time()+601)
        assert state(tid)["status"]=="timeout"
        assert db.execute("SELECT count(*) FROM events WHERE action='超时'").fetchone()[0]==1
        app.dispatch_again(db,actors,"MANAGER-1",tid,"clean","客房恢复值班")
        app.transition(db,actors,"STAFF-clean-1",tid,"拒绝","备品不足")
        assert state(tid)["status"]=="rejected"
        app.dispatch_again(db,actors,"MANAGER-1",tid,"front","由前台补送")
        assert state(tid)["status"] == "dispatched" and state(tid)["dept"] == "front"
        original,rows=send("请送两瓶水",key="retry")
        send("请打扫房间")
        again,replayed=send("请送两瓶水",key="retry")
        assert again==original and rows==replayed
        assert send("再送两瓶水")[1]!=rows
        # 同一句既撤回又报修。使用独立住客，确保只有一张可撤回的送水单。
        app.submit(db,actors,cards,"G243","water","送两瓶水")
        mixed = "刚才说错了，水不用送了，但空调不制冷，还是要修"
        app.submit(db,actors,cards,"G243","mixed",mixed)
        assert db.execute("SELECT status FROM tickets WHERE request='water'").fetchone()[0]=="cancelled"
        assert db.execute("SELECT category FROM tickets WHERE request='mixed'").fetchone()[0]=="repair"

        from backend.request_parser import Action, ParseResult

        class StubParser:
            def parse_request(self,text,context):
                assert text=="给我安排一下" and context.room=="102"
                return ParseResult((Action("create_ticket",text,"amenity_supply",{"item":"浴巾","quantity":1}),))

        app.submit(db,actors,cards,"G241","stub","给我安排一下",parser=StubParser())
        assert db.execute("SELECT dept FROM tickets WHERE request='stub'").fetchone()[0]=="clean"

        class InvalidParser:
            def parse_request(self,text,context):
                return ParseResult((Action("create_ticket",text,"repair"), Action("unknown",text)))

        app.submit(db,actors,cards,"G241","fallback","请打扫房间",parser=InvalidParser())
        assert [r[0] for r in db.execute("SELECT category FROM tickets WHERE request='fallback'")]==["room_cleaning"]
        print("补充异常测试通过")


if __name__=="__main__":
    verify()
