"""生成一份**完全合成**的数据包，用于开发、验收与演示部署。

数据是程序生成的假数据（虚构房号、姓名、账单、工单），不含任何真实个人信息，
因此可以直接用于公网演示部署。若要承载真实住客信息，请改用你自己的数据包，
通过 --pack / HOTEL_PACK / config.yaml 的 app.pack 指定，不要提交到 git。

用法：
    python scripts/make_demo_pack.py                                  # 生成到 .local/demo-pack/
    python scripts/make_demo_pack.py --out /var/lib/hotel/demo-pack  # 生产部署推荐路径
    python scripts/make_demo_pack.py --zip                            # 额外打包成 .zip
    python scripts/validate_pack.py /var/lib/hotel/demo-pack           # 校验结构
    python app.py --pack /var/lib/hotel/demo-pack --rules-only         # 启动服务

见 docs/deployment.md 的部署流程。
"""
from __future__ import annotations

import argparse
import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

BEIJING = timezone(timedelta(hours=8))
REPO_ROOT = Path(__file__).resolve().parent.parent

ROOM_TYPES = {
    "301": "大床", "302": "双床", "305": "家庭",
    "308": "大床", "401": "套房", "402": "双床",
    "505": "大床", "506": "大床",
}

STAFF = [
    {"staff_id": "MANAGER-1", "role": "manager", "display_name": "值班经理 · 周", "department_code": None, "active": True},
    {"staff_id": "STAFF-clean-1", "role": "staff", "display_name": "客房服务员 · 李", "department_code": "clean", "active": True},
    {"staff_id": "STAFF-clean-2", "role": "staff", "display_name": "客房服务员 · 陈", "department_code": "clean", "active": True},
    {"staff_id": "STAFF-front-1", "role": "staff", "display_name": "前台接待 · 王", "department_code": "front", "active": True},
    {"staff_id": "STAFF-maintain-1", "role": "staff", "display_name": "工程维修 · 赵", "department_code": "maintain", "active": True},
    {"staff_id": "STAFF-food-1", "role": "staff", "display_name": "餐饮服务员 · 孙", "department_code": "food", "active": True},
]

CARDS = [
    ("KB001", "早餐时间", "酒店早餐供应时间为每日 7:00 至 10:00。"),
    ("KB002", "早餐内容", "早餐包含中式热食、西式面包、沙拉、水果及饮品。"),
    ("KB003", "早餐地点", "早餐在一楼西餐厅，凭房卡入场。"),
    ("KB004", "含早", "是否含早以您的订单为准，请联系前台核实。"),
    ("KB005", "儿童早餐", "1.2 米以下儿童免费用餐，1.2 米以上按成人半价收取。"),
    ("KB010", "WiFi名称", "酒店无线网络名称为 XINGZHAN-Guest。"),
    ("KB011", "WiFi密码", "连接后请在弹出的认证页输入房号与入住人手机号后四位。"),
    ("KB012", "WiFi连接", "选择 XINGZHAN-Guest 后会自动跳转认证页面。"),
    ("KB013", "WiFi故障", "若无法连接，请重启设备或联系前台重置。"),
    ("KB015", "机场班车", "机场班车每日 6:30 至 21:30 每小时一班，整点发车。"),
    ("KB016", "机场班车上车点", "机场班车在酒店大堂正门外侧上车。"),
    ("KB017", "机场班车费用", "住客可免费乘坐机场班车，需提前一天预约。"),
    ("KB018", "机场班车余位", "班车余位请致电前台查询。"),
    ("KB019", "高铁站班车", "高铁站班车每日 7:00 至 22:00 每半小时一班。"),
    ("KB020", "高铁班车上车点", "高铁站班车在酒店侧门停车场上车。"),
    ("KB021", "高铁班车费用", "高铁站班车免费乘坐。"),
    ("KB022", "高铁班车余位", "高铁班车余位请致电前台查询。"),
]

# (住客, 房号, 需求文本, 类别, 部门, 优先级, 状态, 处理人)
CASES = [
    ("G301", "301", "请送两瓶水到房间", "送水", "clean", "normal", "completed", "STAFF-clean-1"),
    ("G302", "302", "空调不制冷，麻烦看一下", "维修", "maintain", "urgent", "in_progress", "STAFF-maintain-1"),
    ("G305", "305", "明早需要一份热牛奶", "送餐", "food", "normal", "dispatched", "STAFF-food-1"),
    ("G308", "308", "房间需要打扫并更换毛巾", "清洁", "clean", "normal", "accepted", "STAFF-clean-2"),
    ("G401", "401", "想问一下早餐几点开始", "咨询", "front", "normal", "completed", "STAFF-front-1"),
    ("G402", "402", "请帮忙寄存行李", "前台", "front", "normal", "completed", "STAFF-front-1"),
    ("G505", "505", "需要加一床被子", "客用品", "clean", "normal", "completed", "STAFF-clean-1"),
    ("G506", "506", "WiFi 连不上", "咨询", "front", "normal", "completed", "STAFF-front-1"),
    ("G301", "301", "请再送一条浴巾", "客用品", "clean", "normal", "completed", "STAFF-clean-2"),
    ("G305", "305", "晚餐想点一份面条", "送餐", "food", "normal", "completed", "STAFF-food-1"),
    ("G302", "302", "水龙头有点漏水", "维修", "maintain", "normal", "completed", "STAFF-maintain-1"),
    ("G401", "401", "预约明天的机场班车", "前台", "front", "normal", "in_progress", "STAFF-front-1"),
]


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def build(out: Path) -> dict:
    today = datetime.now(BEIJING).replace(hour=0, minute=0, second=0, microsecond=0)
    check_in = today - timedelta(days=3)
    out.mkdir(parents=True, exist_ok=True)

    (out / "manifest.json").write_text(
        json.dumps({
            "name": "合成演示数据包（仅本地验收）",
            "version": "demo-1.0",
            "synthetic": True,
            "purpose": "local development / end-to-end validation only",
            "generated_by": "scripts/make_demo_pack.py",
            "generated_at": _iso(datetime.now(BEIJING)),
            "notice": "全部内容为合成数据，不含任何真实个人信息；请勿用于生产或提交到公开仓库。",
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    active_rooms = ["301", "302", "305", "308", "401", "402"]
    stays = []
    for index, room in enumerate(active_rooms, start=1):
        stays.append({
            "stay_id": f"S{2000 + index}",
            "room_number": room,
            "guest_ids": [f"G{room}"],
            "stay_status": "active",
            "check_in_at": _iso(check_in + timedelta(hours=14)),
            "check_out_at": None,
        })
    # 两条历史入住，供管理端检索历史住客
    for index, room in enumerate(["505", "506"], start=1):
        past = check_in - timedelta(days=30)
        stays.append({
            "stay_id": f"H{1000 + index}",
            "room_number": room,
            "guest_ids": [f"G{room}"],
            "stay_status": "completed",
            "check_in_at": _iso(past + timedelta(hours=14)),
            "check_out_at": _iso(past + timedelta(days=2, hours=12)),
        })
    write_jsonl(out / "data" / "stays.jsonl", stays)
    write_jsonl(out / "data" / "rooms.jsonl",
                [{"room_number": r, "room_type": t} for r, t in ROOM_TYPES.items()])
    write_jsonl(out / "data" / "staff_accounts.jsonl", STAFF)
    write_jsonl(out / "knowledge" / "cards.jsonl", [
        {"card_id": cid, "title": title, "content": content,
         "version": "1.0", "source_path": f"knowledge/{cid.lower()}.md"}
        for cid, title, content in CARDS
    ])

    room_to_stay = {s["room_number"]: s["stay_id"] for s in stays}
    events: list[dict] = []
    work_orders: list[dict] = []
    for index, (guest, room, text, category, dept, priority, status, assignee) in enumerate(CASES, start=1):
        rid = f"R{index:04d}"
        tid = f"T{index:04d}"
        stay_id = room_to_stay[room]
        at = check_in + timedelta(days=1, hours=8 + (index % 10), minutes=index * 3)
        events.append({
            "event_id": f"E{index:04d}",
            "event_type": "service_request",
            "request_id": rid,
            "guest_id": guest,
            "stay_id": stay_id,
            "text": text,
            "outcome": "answered" if status == "completed" else "pending",
            "occurred_at": _iso(at),
        })
        work_orders.append({
            "ticket_id": tid,
            "request_id": rid,
            "action_seq": 1,
            "issue_category": category,
            "target": dept,
            "priority": priority,
            "status": status,
            "assignee_id": assignee,
        })
        events.append({
            "event_id": f"ES{index:04d}",
            "event_type": "work_order_status",
            "ticket_id": tid,
            "event_seq": 1,
            "to_status": "dispatched",
            "actor_id": "SYSTEM",
            "reason": "系统派单",
            "occurred_at": _iso(at + timedelta(minutes=2)),
        })
        if status in ("accepted", "in_progress", "completed"):
            events.append({
                "event_id": f"EA{index:04d}",
                "event_type": "work_order_status",
                "ticket_id": tid,
                "event_seq": 2,
                "to_status": "accepted",
                "actor_id": assignee,
                "reason": "",
                "occurred_at": _iso(at + timedelta(minutes=8)),
            })
        if status == "completed":
            events.append({
                "event_id": f"EC{index:04d}",
                "event_type": "work_order_status",
                "ticket_id": tid,
                "event_seq": 3,
                "to_status": "completed",
                "actor_id": assignee,
                "delivered_item": "已按需求完成",
                "reason": "",
                "occurred_at": _iso(at + timedelta(minutes=35)),
            })
    write_jsonl(out / "data" / "events.jsonl", events)
    write_jsonl(out / "data" / "work_orders.jsonl", work_orders)

    return {
        "stays": len(stays),
        "active_stays": len(active_rooms),
        "staff": len(STAFF),
        "cards": len(CARDS),
        "events": len(events),
        "work_orders": len(work_orders),
    }


def make_zip(out: Path) -> Path:
    archive = out.with_suffix(".zip") if out.suffix != ".zip" else out
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(out.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(out).as_posix())
    return archive


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=REPO_ROOT / ".local" / "demo-pack")
    parser.add_argument("--zip", action="store_true", help="额外打包为 ZIP")
    args = parser.parse_args()
    out = args.out.expanduser().resolve()
    stats = build(out)
    print(f"已生成合成演示数据包：{out}")
    for key, value in stats.items():
        print(f"  {key:14s} = {value}")
    if args.zip:
        archive = make_zip(out)
        print(f"已打包：{archive}")
    print("\n提示：全部为合成数据，可直接用于演示部署；请勿提交到 git。")
    print(f"   启动示例：python app.py --pack {args.out} --rules-only")
    print("   校验：python scripts/validate_pack.py " + str(args.out))


if __name__ == "__main__":
    main()
