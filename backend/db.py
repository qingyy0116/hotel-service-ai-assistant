"""SQLite 建表与库结构迁移。"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests(
 id TEXT PRIMARY KEY, guest TEXT, stay TEXT, text TEXT, reply TEXT);
CREATE TABLE IF NOT EXISTS tickets(
 id TEXT PRIMARY KEY, request TEXT REFERENCES requests(id), seq INTEGER, room TEXT,
 category TEXT, dept TEXT, description TEXT, priority TEXT, status TEXT,
 assignee TEXT, confirmed INTEGER DEFAULT 0, created_at TEXT, UNIQUE(request,seq));
CREATE TABLE IF NOT EXISTS events(
 seq INTEGER PRIMARY KEY, ticket TEXT REFERENCES tickets(id), actor TEXT,
 action TEXT, note TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS clarifications(
 guest TEXT NOT NULL, stay TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
 room TEXT NOT NULL DEFAULT '', drafts TEXT NOT NULL DEFAULT '[]',
 missing TEXT NOT NULL DEFAULT '', at TEXT, PRIMARY KEY(guest,stay));
CREATE TABLE IF NOT EXISTS users(
 id TEXT PRIMARY KEY,
 role TEXT NOT NULL,
 display_name TEXT NOT NULL,
 department_code TEXT,
 stay_id TEXT,
 room_number TEXT,
 stay_status TEXT,
 active INTEGER NOT NULL DEFAULT 1,
 check_in_at TEXT,
 check_out_at TEXT);
CREATE TABLE IF NOT EXISTS imports(
 name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS preference_edits(
 seq INTEGER PRIMARY KEY AUTOINCREMENT,
 guest_id TEXT NOT NULL,
 pref_type TEXT NOT NULL,
 old_value TEXT,
 new_value TEXT,
 staff_id TEXT NOT NULL,
 reason TEXT,
 changed_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bill_items(
 id TEXT PRIMARY KEY, stay TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
 amount_cents INTEGER NOT NULL, occurred_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_bill_items_stay ON bill_items(stay, occurred_at);
"""

MIGRATIONS = {
    "requests": {"source": "TEXT", "outcome": "TEXT", "created_at": "TEXT", "replied_at": "TEXT"},
    "tickets": {
        "source": "TEXT",
        "params": "TEXT DEFAULT '{}'",
        "alert": "TEXT DEFAULT ''",
        "queued": "REAL",
        "created_at": "TEXT",
    },
}

# 时间函数说明：不使用 SQLite 3.38+ 才有的 `unixepoch`。
# Ubuntu 22.04 自带 SQLite 3.37，用 `unixepoch` modifier 会启动失败。
# 统一改用 3.37 即支持的 julianday 换算（2440587.5 = 1970-01-01 的儒略日）：
#   Unix 秒 -> 北京时间：queued/86400.0 + 2440587.5，再 '+8 hours'
#   ISO 时间 -> Unix 秒：(julianday(iso) - 2440587.5) * 86400
# 已在 SQLite 3.50 上验证与原写法输出完全一致。

# 工单首次生成时间：优先取该单最早一条事件时间，历史单回退到 queued（入队时间）。
# queued 会因改派、加急被重写，因此只能用作回退口径，不能作为展示来源。
BACKFILL_TICKET_CREATED_AT = """
UPDATE tickets SET created_at=coalesce(
    (SELECT MIN(at) FROM events WHERE ticket=tickets.id),
    CASE WHEN queued IS NOT NULL
         THEN strftime('%Y-%m-%dT%H:%M:%S', queued/86400.0 + 2440587.5, '+8 hours') || '+08:00'
    END)
WHERE created_at IS NULL
"""


def backfill_ticket_created_at(db):
    """为缺少 created_at 的工单补首次生成时间，可重复执行。"""
    db.execute(BACKFILL_TICKET_CREATED_AT)


def initialize(db):
    db.executescript(SCHEMA)
    for table, columns in MIGRATIONS.items():
        existing = {r[1] for r in db.execute("PRAGMA table_info(" + table + ")")}
        for column, decl in columns.items():
            if column not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
    db.execute(
        """UPDATE tickets SET queued=coalesce(
        (SELECT CAST((julianday(min(at))-2440587.5)*86400 AS INTEGER)
           FROM events WHERE ticket=tickets.id),
        CAST((julianday('now')-2440587.5)*86400 AS INTEGER))
        WHERE queued IS NULL"""
    )
    backfill_ticket_created_at(db)
    db.commit()