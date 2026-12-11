"""数据库迁移入口：只调用 backend.db.initialize，不在此处复制任何 DDL。

用法：
    python scripts/migrate.py                     # 默认 hotel.sqlite3
    python scripts/migrate.py --db 其它库.sqlite3

约定：任何结构变更都必须写进 backend/db.py 的 SCHEMA / MIGRATIONS；
本脚本只解决“不启动服务、只想升级已有数据库”的场景，重复执行安全。
"""
import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.db import initialize  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="执行数据库结构迁移")
    parser.add_argument("--db", type=Path, default=ROOT / "hotel.sqlite3", help="目标 SQLite 文件")
    options = parser.parse_args()

    if not options.db.exists():
        print(f"目标库不存在，将按最新结构新建：{options.db}")

    with closing(sqlite3.connect(options.db)) as db:
        initialize(db)
        tables = [r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        ticket_columns = {r[1] for r in db.execute("PRAGMA table_info(tickets)")}

    print(f"迁移完成：{options.db}")
    print(f"  表（{len(tables)}）：{', '.join(tables)}")
    print(f"  tickets.created_at：{'已就绪' if 'created_at' in ticket_columns else '缺失'}")
    print(f"  bill_items 表：{'已就绪' if 'bill_items' in tables else '缺失'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
