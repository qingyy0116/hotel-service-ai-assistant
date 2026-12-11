"""只读影子评测。默认仅规则；可显式选择本地 JEV 权重或 TypeSafe API。"""
import argparse
from collections import Counter, defaultdict
from math import ceil
import json
import os
from pathlib import Path
import re
from statistics import mean
from time import perf_counter
from urllib.request import Request, urlopen
from zipfile import ZipFile

from app import ROOT, load_pack
from backend.jev.parser import QUESTIONS, TUNED_QUESTIONS, TUNED_SEPARATOR, load_local_decider, predict_jev
from backend.request_parser import ParseContext, RULE_PARSER, SEPARATOR

CHALLENGE = [
    ("撤回用品", "多加的那条毛巾先别送了，床单还是帮我换一下", [("cancel_ticket", "normal"), ("room_cleaning", "normal")]),
    ("取消预约", "明早预约的送站车帮我取消，我改坐高铁了", [("front_assistance", "normal")]),
    ("普通维修", "马桶水箱一直在补水，地上是干的，麻烦来检查一下", [("repair", "normal")]),
    ("紧急维修", "卫生间的水已经漫到走廊了，水还在往外涌", [("repair", "urgent")]),
    ("紧急与转人", "床头的充电口冒烟了，麻烦马上派人过来", [("repair", "urgent")]),
    ("紧急安保", "有人正在踹门想冲进来，快派保安来", [("security_help", "urgent")]),
    ("常规安保", "刚才门口有人乱敲门，现在已经走了，能请保安来看一下吗", [("security_help", "normal")]),
    ("房卡", "把房卡锁屋里了，麻烦派人帮我开门", [("front_assistance", "normal")]),
    ("订餐位", "晚上七点能给我们留三个餐位吗", [("room_service", "normal")]),
    ("明确转人工", "麻烦帮我转接人工客服", [("human_support", "normal")]),
    ("一般咨询", "健身房几点关门？", []),
    ("故障否定", "浴室没有漏水，不需要维修", []),
]


def samples(pack):
    with ZipFile(pack,metadata_encoding="utf8") as z:
        def rows(name):
            path=next(n for n in z.namelist() if n.endswith("/"+name+".jsonl"))
            return list(map(json.loads,z.read(path).splitlines()))
        groups=defaultdict(list)
        for ticket in rows("data/work_orders"):
            groups[ticket["request_id"]].append(ticket)
        for event in rows("data/events"):
            orders=groups.get(event.get("request_id"))
            if event["event_type"]=="service_request" and orders:
                yield event["request_id"],event["text"],[(o["issue_category"],o["priority"]) for o in sorted(orders,key=lambda o:o["action_seq"])]
    yield "补充-否定","插座没有发烫，只是面板松了",[("repair","normal")]
    yield "补充-复合","水不用送了，但空调还是要修",[("cancel_ticket","normal"),("repair","normal")]


def make_decider(args):
    if args.local:
        return load_local_decider(args.local)
    key=os.environ.get("TYPESAFE_API_KEY")
    if not key:
        raise SystemExit("请先在运行环境配置 TYPESAFE_API_KEY，或使用 --local 指定模型目录。")
    def hosted(text, question_set):
        data=json.dumps(dict(model=args.model,state=text,questions=question_set)).encode()
        req=Request("https://api.typesafe.ai/v1/systemone",data=data,headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
        with urlopen(req,timeout=30) as response:
            return json.load(response)["answers"]
    return hosted


def measure(name,predict,cases):
    correct=urgent=missed=extra=miss_actions=0
    missed_by_category = extra_by_category = 0
    times=[]
    for case,text,expected in cases:
        start=perf_counter()
        actual=predict(text)
        times.append((perf_counter()-start)*1000)
        correct+=actual==expected
        needed=sum(p=="urgent" for _,p in expected)
        found=sum(p=="urgent" for _,p in actual)
        urgent+=needed
        missed+=max(0,needed-found)
        extra+=max(0,found-needed)
        expected_urgent = Counter(c for c, p in expected if p == "urgent")
        actual_urgent = Counter(c for c, p in actual if p == "urgent")
        missed_by_category += (expected_urgent - actual_urgent).total()
        extra_by_category += (actual_urgent - expected_urgent).total()
        miss_actions+=max(0,len(expected)-len(actual))
        if expected!=actual:
            print(case,"预期",expected,"实际",actual)
    ordered = sorted(times)
    p95 = ordered[ceil(len(times) * 0.95) - 1]
    print(f"{name} 分类和优先级全对 {correct}/{len(cases)}，紧急数量漏判 {missed}/{urgent}，多报 {extra}，少识别动作 {miss_actions}，平均解析 {mean(times):.2f} ms，P95 {p95:.2f} ms")
    print(f"{name} 按服务类别核对紧急动作，漏判 {missed_by_category}/{urgent}，多报 {extra_by_category}")


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    from backend.pack_source import resolve_default_pack

    cli.add_argument("--pack", type=Path, default=resolve_default_pack(ROOT))
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument("--local",type=Path,help="本地 Transformers JEV decision checkpoint 目录")
    mode.add_argument("--hosted",action="store_true",help="将样本原话发送到 TypeSafe API，会消耗账户额度")
    cli.add_argument("--model",default="jev-latest")
    cli.add_argument("--text", help="仅对这一句运行识别，并显示结果和耗时")
    cli.add_argument("--compare", action="store_true", help="在本地对比原版与优化版，并运行专项用例")
    args=cli.parse_args()
    if args.compare and not args.local:
        cli.error("--compare 需要与 --local 一起使用")
    _,cards=load_pack(args.pack)
    ctx=ParseContext("101","",(),cards)
    def rules(text):
        return [(a.category if a.kind=="create_ticket" else a.kind,a.priority) for a in RULE_PARSER.parse_request(text,ctx).actions if a.kind in ("create_ticket","cancel_ticket")]
    def run(name, predict):
        if args.text is None:
            measure(name, predict, list(samples(args.pack)))
        else:
            start = perf_counter()
            result = predict(args.text)
            print(f"{name} {result}，耗时 {(perf_counter()-start)*1000:.2f} ms")

    run("RuleParser",rules)
    if args.local or args.hosted:
        start = perf_counter()
        decide=make_decider(args)
        if args.local:
            print(f"本地模型加载完成，耗时 {perf_counter()-start:.1f} s", flush=True)
        if args.compare:
            predict_jev(decide, "请送两瓶水", QUESTIONS)
        variants = [("JEV 原版", QUESTIONS, SEPARATOR)]
        if args.compare:
            variants.append(("JEV 优化版", TUNED_QUESTIONS, TUNED_SEPARATOR))
        for name, question_set, separator in variants:
            def predict(text):
                return predict_jev(decide, text, question_set, separator)

            run(name, predict)
            if args.compare and args.text is None:
                measure(f"{name}专项", predict, CHALLENGE)


if __name__=="__main__":
    main()
