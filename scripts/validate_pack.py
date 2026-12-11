"""部署前 / 换包后校验数据包完整性。

用法：
    python scripts/validate_pack.py <ZIP 或目录>
    python scripts/validate_pack.py            # 自动按 app 的查找规则定位
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from backend.pack_source import (  # noqa: E402
    OPTIONAL_FILES, REQUIRED_FILES, read_rows, resolve_default_pack, validate_pack,
)

FIELD_CHECKS: dict[str, tuple[str, ...]] = {
    "data/stays.jsonl": ("stay_id", "room_number", "guest_ids", "stay_status", "check_in_at"),
    "data/staff_accounts.jsonl": ("staff_id", "role", "display_name", "active"),
    "data/rooms.jsonl": ("room_number", "room_type"),
    "data/events.jsonl": ("event_type", "occurred_at"),
    "data/work_orders.jsonl": ("ticket_id", "request_id", "action_seq", "target", "status"),
    "knowledge/cards.jsonl": ("card_id", "content", "version", "source_path"),
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, help="数据包 ZIP 或解压目录")
    args = parser.parse_args()

    try:
        path = args.path.expanduser().resolve() if args.path else resolve_default_pack(REPO_ROOT)
        report = validate_pack(path)
    except Exception as exc:  # noqa: BLE001 — 命令行工具需要把所有错误展示给用户
        print(f"❌ 数据包校验失败：{exc}")
        return 1

    print(f"✅ 数据包结构完整：{path}\n")
    print("必需文件：")
    for relative in REQUIRED_FILES:
        print(f"  {relative:34s} {report.get(relative, 0):>6} 行")
    print("\n可选文件：")
    for relative in OPTIONAL_FILES:
        count = report.get(relative, 0)
        mark = "有" if count else "无（不影响启动）"
        print(f"  {relative:34s} {mark}")

    problems: list[str] = []
    for relative, fields in FIELD_CHECKS.items():
        rows = read_rows(path, relative)
        if not rows:
            problems.append(f"{relative} 为空文件，系统将没有可用数据")
            continue
        missing_fields = [f for f in fields if f not in rows[0]]
        if missing_fields:
            problems.append(f"{relative} 首行缺少字段：{', '.join(missing_fields)}")

    try:
        staff = read_rows(path, "data/staff_accounts.jsonl")
        active_managers = [p for p in staff if p.get("active") and p.get("role") == "manager"]
        active_staff = [p for p in staff if p.get("active") and p.get("role") == "staff"]
        if not active_managers:
            problems.append("没有 active 的 manager 账号：后台管理端将无人可登录（运营分析/住客画像需要经理角色）")
        if not active_staff:
            problems.append("没有 active 的 staff 账号：工单将无人可承接")
        print(f"\n账号：经理 {len(active_managers)} 个，员工 {len(active_staff)} 个")
        for person in active_managers[:5]:
            print(f"  manager 登录名 = {person.get('staff_id')}（{person.get('display_name')}）")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"读取 staff_accounts.jsonl 失败：{exc}")

    try:
        stays = read_rows(path, "data/stays.jsonl")
        active = [s for s in stays if s.get("stay_status") == "active"]
        guests = [g for s in active for g in s.get("guest_ids") or []]
        print(f"在住：{len(active)} 间房 / {len(guests)} 位住客")
        for guest in guests[:5]:
            print(f"  guest 登录名  = {guest}")
        if not guests:
            problems.append("没有 active 入住记录：住客端将无人可登录")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"读取 stays.jsonl 失败：{exc}")

    if problems:
        print("\n⚠️  需要注意：")
        for item in problems:
            print(f"  - {item}")
        return 2

    print("\n全部检查通过。登录账号即 users 表里的 id（住客 guest_ids / 员工 staff_id）。")
    print("初始口令见服务器上的 initial-credentials.txt，或用环境变量指定后启动服务。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
