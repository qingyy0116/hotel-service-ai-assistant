"""账号、口令与会话：替代原来的「免密身份切换」。

设计要点
--------
* 账号独立建表（``accounts``），不会被 ``import_users`` 每次启动时
  ``DELETE FROM users`` 全量刷新覆盖，用户改过的口令得以保留。
* 口令用标准库 PBKDF2-HMAC-SHA256 加盐哈希，不引入新依赖、不存明文。
* 会话落 SQLite（``sessions`` 表）并带过期时间，服务重启后仍有效；
  不再只放在进程内存里（原实现重启即失效、无上限、无过期）。
* 每条会话绑定 ``portal``（guest / admin）：住客端签发的 token 不能拿去
  调用后台管理接口，反之亦然。
* 初始口令优先读环境变量，未设置则随机生成，并写入仅属主可读的凭据文件。

环境变量
--------
HOTEL_ADMIN_PASSWORD    manager 账号的初始口令
HOTEL_STAFF_PASSWORD    staff 账号的初始口令
HOTEL_GUEST_PASSWORD    guest 账号的初始口令（不设则每个住客独立随机）
HOTEL_STATE_DIR         状态目录，默认仓库下 .local/；生产设为 /var/lib/hotel
HOTEL_CREDENTIALS_FILE  凭据文件路径，覆盖 HOTEL_STATE_DIR 推导结果
HOTEL_SESSION_TTL       会话有效期（秒），默认 43200（12 小时）
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from datetime import datetime
from pathlib import Path

PBKDF2_ROUNDS = 200_000
DEFAULT_TTL = 12 * 3600
MIN_PASSWORD_LENGTH = 8

PORTAL_ROLES: dict[str, frozenset[str]] = {
    "guest": frozenset({"guest"}),
    "admin": frozenset({"staff", "manager"}),
}

AUTH_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(
 id TEXT PRIMARY KEY,
 actor_id TEXT NOT NULL,
 role TEXT NOT NULL,
 display_name TEXT NOT NULL DEFAULT '',
 password_hash TEXT NOT NULL,
 active INTEGER NOT NULL DEFAULT 1,
 must_change INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL,
 last_login_at TEXT);
CREATE TABLE IF NOT EXISTS sessions(
 token TEXT PRIMARY KEY,
 account_id TEXT NOT NULL,
 actor_id TEXT NOT NULL,
 role TEXT NOT NULL,
 portal TEXT NOT NULL,
 created_at REAL NOT NULL,
 expires_at REAL NOT NULL,
 last_seen_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);
"""

_ENV_BY_ROLE = {
    "manager": "HOTEL_ADMIN_PASSWORD",
    "staff": "HOTEL_STAFF_PASSWORD",
    "guest": "HOTEL_GUEST_PASSWORD",
}


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def hash_password(password: str) -> str:
    """返回 ``pbkdf2_sha256$rounds$salt$digest``。"""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, rounds, salt_hex, digest_hex = stored.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(rounds)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def initialize_auth(db) -> None:
    """建认证相关的表；可重复调用。"""
    db.executescript(AUTH_SCHEMA)
    db.commit()


def default_credentials_file(repo_root: Path | str | None = None) -> Path:
    explicit = os.environ.get("HOTEL_CREDENTIALS_FILE")
    if explicit:
        return Path(explicit).expanduser()
    state_dir = os.environ.get("HOTEL_STATE_DIR")
    if state_dir:
        return Path(state_dir).expanduser() / "initial-credentials.txt"
    root = Path(repo_root) if repo_root else Path.cwd()
    return root / ".local" / "initial-credentials.txt"


def _write_credentials(path: Path, created: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = _now_iso()
    lines = [
        f"# 初始登录凭据 · 生成于 {stamp}",
        "# 本文件含明文口令，仅属主可读；请勿提交到版本库，登录后尽快修改口令。",
        "# 账号来自数据包内的 users 表（住客为 guest_ids，员工/经理为 staff_id）。",
        "",
    ]
    for item in created:
        lines.append(f"[{item['role']}] {item['portal']} portal")
        lines.append(f"  account  = {item['id']}")
        lines.append(f"  password = {item['password']}")
        lines.append(f"  name     = {item['name']}")
        lines.append("")
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def init_accounts(db, actors: dict, *, credentials_file: Path | str | None = None) -> dict:
    """把 ``actors``（来自 users 表）同步为可登录账号，仅为新账号生成口令。

    幂等：已存在账号只同步 role / display_name / active，不重置口令。
    返回 ``{"created": n, "total": n, "file": path | None}``。
    """
    initialize_auth(db)
    if hasattr(db, "row_factory") and db.row_factory is None:
        db.row_factory = sqlite3.Row
    existing = {row["id"] for row in db.execute("SELECT id FROM accounts")}
    known = set(actors)
    created: list[dict] = []

    for actor_id, meta in actors.items():
        role = meta.get("role", "guest")
        name = meta.get("name", actor_id)
        portal = "admin" if role in ("staff", "manager") else "guest"
        if actor_id not in existing:
            password = os.environ.get(_ENV_BY_ROLE.get(role, ""), "") or secrets.token_urlsafe(12)
            db.execute(
                """INSERT INTO accounts(id,actor_id,role,display_name,password_hash,active,
                       must_change,created_at) VALUES(?,?,?,?,?,1,0,?)""",
                (actor_id, actor_id, role, name, hash_password(password), _now_iso()),
            )
            created.append({"id": actor_id, "name": name, "role": role,
                            "portal": portal, "password": password})
        else:
            db.execute(
                "UPDATE accounts SET actor_id=?,role=?,display_name=?,active=1 WHERE id=?",
                (actor_id, role, name, actor_id),
            )

    # 数据包里已退房 / 已离职的账号停用，但保留口令与历史，便于复住时恢复。
    stale = existing - known
    if stale:
        db.executemany("UPDATE accounts SET active=0 WHERE id=?", ((i,) for i in stale))
        db.executemany("DELETE FROM sessions WHERE account_id=?", ((i,) for i in stale))
    db.commit()

    result = {"created": len(created), "total": len(actors), "file": None}
    if created:
        path = Path(credentials_file) if credentials_file else default_credentials_file()
        _write_credentials(path, created)
        result["file"] = str(path)
    return result


def authenticate(db, account: str, password: str, portal: str, *,
                 ttl: float = DEFAULT_TTL) -> dict | None:
    """校验账号口令并签发会话；失败一律返回 None（不泄露账号是否存在）。"""
    if portal not in PORTAL_ROLES:
        return None
    initialize_auth(db)
    row = db.execute(
        "SELECT * FROM accounts WHERE id=? AND active=1", (account.strip(),)
    ).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        return None
    if row["role"] not in PORTAL_ROLES[portal]:
        return None
    now = time.time()
    token = secrets.token_urlsafe(32)
    expires_at = now + ttl
    db.execute(
        """INSERT INTO sessions(token,account_id,actor_id,role,portal,created_at,
               expires_at,last_seen_at) VALUES(?,?,?,?,?,?,?,?)""",
        (token, row["id"], row["actor_id"], row["role"], portal, now, expires_at, now),
    )
    db.execute("UPDATE accounts SET last_login_at=? WHERE id=?", (_now_iso(), row["id"]))
    purge_expired(db)
    db.commit()
    return {
        "token": token,
        "account_id": row["id"],
        "actor_id": row["actor_id"],
        "role": row["role"],
        "portal": portal,
        "created_at": now,
        "expires_at": expires_at,
    }


def resolve_session(db, token: str, *, ttl: float = DEFAULT_TTL) -> dict | None:
    """解析会话：过期则删除并返回 None；活跃会话按滑动 TTL 续期（60 秒节流）。"""
    if not token:
        return None
    initialize_auth(db)
    row = db.execute("SELECT * FROM sessions WHERE token=?", (token,)).fetchone()
    if not row:
        return None
    now = time.time()
    if row["expires_at"] <= now:
        db.execute("DELETE FROM sessions WHERE token=?", (token,))
        db.commit()
        return None
    if now - row["last_seen_at"] > 60:
        db.execute(
            "UPDATE sessions SET last_seen_at=?,expires_at=? WHERE token=?",
            (now, now + ttl, token),
        )
        db.commit()
    return dict(row)


def delete_session(db, token: str | None) -> None:
    if not token:
        return
    initialize_auth(db)
    db.execute("DELETE FROM sessions WHERE token=?", (token,))
    db.commit()


def purge_expired(db) -> int:
    initialize_auth(db)
    cursor = db.execute("DELETE FROM sessions WHERE expires_at<=?", (time.time(),))
    db.commit()
    return cursor.rowcount or 0


def change_password(db, account_id: str, old_password: str, new_password: str) -> bool:
    if len(new_password or "") < MIN_PASSWORD_LENGTH:
        raise ValueError(f"新口令至少 {MIN_PASSWORD_LENGTH} 位")
    initialize_auth(db)
    row = db.execute(
        "SELECT password_hash FROM accounts WHERE id=? AND active=1", (account_id,)
    ).fetchone()
    if not row or not verify_password(old_password, row["password_hash"]):
        return False
    db.execute(
        "UPDATE accounts SET password_hash=?,must_change=0 WHERE id=?",
        (hash_password(new_password), account_id),
    )
    db.execute("DELETE FROM sessions WHERE account_id=?", (account_id,))
    db.commit()
    return True


def reset_password(db, account_id: str, new_password: str) -> bool:
    """管理员/CLI 重置口令（不需要旧口令），并吊销该账号全部会话。"""
    if len(new_password or "") < MIN_PASSWORD_LENGTH:
        raise ValueError(f"新口令至少 {MIN_PASSWORD_LENGTH} 位")
    initialize_auth(db)
    cursor = db.execute(
        "UPDATE accounts SET password_hash=?,must_change=1,active=1 WHERE id=?",
        (hash_password(new_password), account_id),
    )
    db.execute("DELETE FROM sessions WHERE account_id=?", (account_id,))
    db.commit()
    return bool(cursor.rowcount)


def list_accounts(db) -> list[dict]:
    initialize_auth(db)
    return [
        {
            "id": row["id"],
            "role": row["role"],
            "name": row["display_name"],
            "active": bool(row["active"]),
            "created_at": row["created_at"],
            "last_login_at": row["last_login_at"],
        }
        for row in db.execute("SELECT * FROM accounts ORDER BY role,id")
    ]
