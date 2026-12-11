"""为数据库生成模拟账单数据（在住客房：房费 + 服务消费）。

用法：
    python scripts/seed_bills.py                     # 默认 hotel.sqlite3
    python scripts/seed_bills.py --db 其它库.sqlite3
    python scripts/seed_bills.py --pack <数据包目录或 ZIP>

脚本可重复执行：账单主键固定，重复运行只会覆盖同一批模拟数据。
"""
import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.db import initialize  # noqa: E402
from backend.pack_source import resolve_default_pack  # noqa: E402
from backend.service.bills import seed_bill_items  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="生成模拟账单数据")
    parser.add_argument("--db", type=Path, default=ROOT / "hotel.sqlite3", help="目标 SQLite 文件")
    parser.add_argument("--pack", type=Path, default=None, help="数据包目录或 ZIP，默认自动查找")
    options = parser.parse_args()

    pack = options.pack or resolve_default_pack(ROOT)
    with closing(sqlite3.connect(options.db)) as db:
        initialize(db)
        written = seed_bill_items(db, pack)
        db.commit()
    print(f"已写入 {written} 条账单明细 -> {options.db}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
