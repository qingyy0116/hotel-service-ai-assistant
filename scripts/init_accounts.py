"""账号管理 CLI：同步账号、列出账号、重置口令。

用法：
    python scripts/init_accounts.py --db /var/lib/hotel/hotel.sqlite3 --list
    python scripts/init_accounts.py --db /var/lib/hotel/hotel.sqlite3 --pack /srv/hotel/packs/xxx.zip
    python scripts/init_accounts.py --db /var/lib/hotel/hotel.sqlite3 --reset MANAGER-1 '新口令'
    python scripts/init_accounts.py --db /var/lib/hotel/hotel.sqlite3 --reset G301 '新口令'

说明：服务启动时会自动同步账号（见 backend/app.py），通常不需要手动执行。
      只有需要重置口令、或想在不启动服务的情况下初始化数据库时才用本脚本。
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from backend import auth  # noqa: E402
from backend.accounts import actors_from_db, import_users  # noqa: E402
from backend.db import initialize  # noqa: E402
from backend.pack_source import resolve_default_pack  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=None, help="SQLite 路径（默认环境变量 HOTEL_DB 或 hotel.sqlite3）")
    parser.add_argument("--pack", type=Path, default=None, help="同步账号时使用的数据包")
    parser.add_argument("--list", action="store_true", help="列出现有账号（不显示口令）")
    parser.add_argument("--reset", nargs=2, metavar=("ACCOUNT", "PASSWORD"), help="重置指定账号口令")
    parser.add_argument("--credentials-file", type=Path, default=None, help="初始凭据输出路径")
    args = parser.parse_args()

    db_path = Path(
        args.db or __import__("os").environ.get("HOTEL_DB") or "hotel.sqlite3"
    ).expanduser()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    with closing(sqlite3.connect(db_path)) as db:
        db.row_factory = sqlite3.Row
        initialize(db)
        auth.initialize_auth(db)

        if args.reset:
            account_id, password = args.reset
            try:
                ok = auth.reset_password(db, account_id, password)
            except ValueError as exc:
                print(f"❌ {exc}")
                return 1
            if not ok:
                print(f"❌ 账号不存在：{account_id}（可先启动一次服务以创建账号）")
                return 1
            print(f"✅ 已重置 {account_id} 的口令，并吊销该账号全部会话。")
            return 0

        if args.list:
            rows = auth.list_accounts(db)
            if not rows:
                print("暂无账号，请先启动一次服务或加 --pack 同步。")
                return 0
            print(f"共 {len(rows)} 个账号（{db_path}）：\n")
            print(f"  {'登录名':<22} {'角色':<10} {'状态':<6} 显示名")
            for row in rows:
                state = "启用" if row["active"] else "停用"
                print(f"  {row['id']:<22} {row['role']:<10} {state:<6} {row['name']}")
            return 0

        pack = args.pack or resolve_default_pack(REPO_ROOT)
        if not Path(pack).exists():
            print(f"❌ 数据包不存在：{pack}")
            return 1
        import_users(db, pack)
        db.commit()
        actors = actors_from_db(db)
        result = auth.init_accounts(db, actors, credentials_file=args.credentials_file)
        print(f"✅ 已同步 {result['total']} 个账号（新建 {result['created']} 个）。")
        if result["file"]:
            print(f"   初始口令写入：{result['file']}（权限 600）")
        else:
            print("   没有新建账号，已有口令保持不变。")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
