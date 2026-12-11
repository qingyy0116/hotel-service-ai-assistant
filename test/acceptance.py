"""读取企业数据包的验收输入，调用与网页相同的业务函数，核对数据库与返回结果。"""
import json
import sqlite3
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from uuid import uuid4
import app

from backend.pack_source import resolve_default_pack

PACK = resolve_default_pack(app.ROOT)


def records(archive, path):
    return list(map(json.loads,archive.read(next(n for n in archive.namelist() if n.endswith("/"+path))).splitlines()))


def scope(db, guest, stay, ticket):
    return app.visible_ticket(db,guest,stay,ticket)


def replay(db, actors, cards, case, context, submit=app.submit):
    key = uuid4().hex
    before = db.execute("SELECT count(*) FROM tickets").fetchone()[0]
    events = db.execute("SELECT count(*) FROM events").fetchone()[0]
    result = submit(db,actors,cards,context["guest_id"],key,case["input"])
    tickets = list(db.execute("SELECT * FROM tickets WHERE request=? ORDER BY seq",(key,)))
    assert len(tickets)==case.get("expected_ticket_count",len(tickets))
    assert db.execute("SELECT count(*) FROM tickets").fetchone()[0]-before==len(tickets)
    for t,a in zip(tickets,case.get("expected_actions",[]),strict=True):
        assert (t["category"],t["dept"],t["priority"])==(a["issue_category"],a["target"],a.get("priority","normal"))
        assert all(json.loads(t["params"]).get(k)==v for k,v in a.get("parameters",{}).items()),dict(t)
        assert t["room"]==actors[context["guest_id"]]["room"] and t["status"]=="dispatched"
    outcome = db.execute("SELECT outcome FROM requests WHERE id=?",(key,)).fetchone()[0]
    assert ("clarify" if outcome=="destination" else outcome)==case["expected_outcome"],outcome
    if "expected_card_ids" in case:
        import re
        assert sorted(re.findall(r"〔(KB\d+) ",result))==sorted(case["expected_card_ids"]),result
        for k in case["expected_card_ids"]:
            assert cards[k]["source_path"] in result and cards[k]["version"] in result
    assert all(fact in result for fact in case.get("reference_facts",[]))
    if case.get("requires_human_notice"): assert "人工" in result or "前台值班" in result
    if case.get("expected_status_event_delta")==0: assert db.execute("SELECT count(*) FROM events").fetchone()[0]==events
    if "follow_up" in case:
        replay(db,actors,cards,case["follow_up"],context,submit)
    if v:=case.get("version_retest"):
        updated={**cards,v["card_id"]:{**cards[v["card_id"]],"version":v["new_version"],"content":v["replacement_content"]}}
        text=submit(db,actors,updated,context["guest_id"],uuid4().hex,case["input"])
        assert all(word in text for word in v["expected_answer_contains"]+[v["expected_card_version"]])
        assert all(word not in text for word in v["must_not_return"])
        assert db.execute("SELECT count(*) FROM tickets").fetchone()[0]==before


def flow(db, actors, cards, case, dbpath, submit=app.submit):
    guest = case["context"]["guest_id"]
    tid = None
    for step in case["steps"]:
        op,x,e=step["operation"],step["input"],step["expected"]
        before=db.execute("SELECT count(*) FROM events").fetchone()[0]
        if op=="submit_request":
            case_input=dict(input=x["text"],expected_actions=e.get("actions",[]),expected_ticket_count=e.get("ticket_delta",0),
                            expected_outcome=e.get("outcome","ticket" if e.get("actions") else "no_action"),reference_facts=e.get("reference_facts",[]))
            if "card_id" in e:case_input["expected_card_ids"]=[e["card_id"]]
            replay(db,actors,cards,case_input,case["context"],submit)
            created=list(db.execute("SELECT id,seq,request FROM tickets ORDER BY rowid DESC LIMIT ?",(e.get("ticket_delta",0),)))
            if created:
                tid=created[-1][0]
                assert len({t[2] for t in created})==1 and sorted(t[1] for t in created)==list(range(1,len(created)+1))
                assert scope(db,guest,case["context"]["stay_id"],tid)
        elif op in ("accept","start","complete"):
            try:
                # Replay the editable delivery note sent by the staff workbench.
                note = x.get("note", "已完成" if op == "complete" else "")
                app.transition(db,actors,x["staff_id"],tid,{"accept":"接单","start":"开始","complete":"交付"}[op],note)
                actual="success"
            except ValueError:actual="denied"
            assert actual==e["outcome"]
        elif op=="concurrent_accept":
            db.commit()
            barrier=threading.Barrier(2)
            def attempt(staff):
                with closing(sqlite3.connect(dbpath)) as writer, writer:
                    writer.row_factory=sqlite3.Row
                    barrier.wait()
                    writer.execute("BEGIN IMMEDIATE")
                    try: app.transition(writer,actors,staff,tid,"接单","")
                    except ValueError:return None
                    return staff
            with ThreadPoolExecutor(2) as pool: winners=[w for w in pool.map(attempt,x["staff_ids"]) if w]
            assert len(winners)==1 and db.execute("SELECT assignee FROM tickets WHERE id=?",(tid,)).fetchone()[0]==winners[0]
            assert db.execute("SELECT count(*) FROM events WHERE ticket=? AND action='接单'",(tid,)).fetchone()[0]==1
        elif op=="read_ticket_history":
            assert [r[0] for r in db.execute("SELECT action FROM events WHERE ticket=? ORDER BY seq",(tid,))]==["派至客房","接单","开始","交付"]
            assert db.execute("SELECT assignee FROM tickets WHERE id=?",(tid,)).fetchone()[0]==e["assignee_id"]
        elif op=="read_ticket":
            assert db.execute("SELECT 1 FROM tickets WHERE id=?",(x["ticket_id"],)).fetchone()
            assert not scope(db,guest,case["context"]["stay_id"],x["ticket_id"])
        else: raise AssertionError(op)
        if "status" in e:assert db.execute("SELECT status FROM tickets WHERE id=?",(tid,)).fetchone()[0]==e["status"]
        if "assignee_id" in e and e["assignee_id"] is None:assert db.execute("SELECT assignee FROM tickets WHERE id=?",(tid,)).fetchone()[0] is None
        if "status_event_delta" in e:assert db.execute("SELECT count(*) FROM events").fetchone()[0]-before==e["status_event_delta"]


def main(submit=None):
    submit = submit or app.submit
    actors,cards=app.load_pack(PACK)
    failures=[]
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(PACK,metadata_encoding="utf8") as z:
        for suite in ("intent","qa","flows"):
            cases=records(z,"cases/"+suite+".jsonl")
            passed=0
            for case in cases:
                path=Path(tmp)/(case["case_id"]+".db")
                with closing(sqlite3.connect(path)) as db:
                    db.row_factory=sqlite3.Row
                    app.initialize(db)
                    try:
                        ctx=case["context"]
                        if suite=="flows":
                            app.import_history(db,PACK)
                            flow(db,actors,cards,case,path,submit)
                        else:
                            assert actors[ctx["guest_id"]]["stay"]==ctx["stay_id"]
                            replay(db,actors,cards,case,ctx,submit)
                        passed+=1
                    except Exception as exc:
                        failures.append((case["case_id"],repr(exc)))
            print(suite,passed,"/",len(cases))
    for failure in failures:print(*failure)
    return bool(failures)


if __name__=="__main__":
    import argparse
    cli = argparse.ArgumentParser()
    cli.add_argument("--jev-api", action="store_true", help="使用外部 API 实测，按调用计费")
    args = cli.parse_args()
    if not args.jev_api:
        raise SystemExit(main())

    from backend.config import load_jev_settings
    from backend.jev.remote import RemoteJevParser
    from backend.request_parser import RULE_PARSER

    model = RemoteJevParser(load_jev_settings())
    fallback_count = 0

    def submit_remote(db, actors, cards, guest, key, text):
        global fallback_count
        prediction = model.prepare(text)
        if prediction is RULE_PARSER:
            fallback_count += 1
        return app.submit(db, actors, cards, guest, key, text, parser=prediction)

    failed = main(submit_remote)
    print(f"含模型准备失败后规则接管的请求数：{fallback_count}")
    raise SystemExit(failed)
