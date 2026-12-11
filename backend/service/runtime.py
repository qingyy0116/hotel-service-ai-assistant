from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import Request
from backend import auth
from backend.service.analytics_profile import LocalProfileProvider, ProfileProvider, configured_provider
from backend.request_parser import RULE_PARSER
from starlette.exceptions import HTTPException

from backend.service.tickets import expire


# 标签页级会话标识：前端按标签页保存在 sessionStorage，请求时通过该头发送。
SESSION_HEADER = "X-Session-Token"


def allowed_origins(port: int) -> set[str | None]:
    return {
        None,
        f"http://127.0.0.1:{port}",
        f"http://localhost:{port}",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:5174",
        "http://localhost:5174",
        "http://127.0.0.1:5175",
        "http://localhost:5175",
    }


@dataclass
class Runtime:
    # 仅用于 --demo-mode 兼容旧的验收脚本；生产会话一律存 SQLite。
    sessions: dict[str, str]
    pack: tuple[dict, dict] | None = None
    pack_path: Path | None = None
    db: Path | None = None
    request_parser: Any = field(default_factory=lambda: RULE_PARSER)
    asr: Any = None
    asr_max_bytes: int | None = None
    allowed_origins: set[str | None] | None = None
    last_scan: float = 0
    listen_port: int = 8765
    profile_provider: ProfileProvider | None = field(default_factory=configured_provider)
    # 认证相关
    session_ttl: float = 12 * 3600
    strict_origin: bool = False
    demo_mode: bool = False

    def __post_init__(self):
        if self.profile_provider is None and self.pack_path and self.db:
            self.profile_provider = LocalProfileProvider(self.pack_path, self.db)

    def maybe_expire(self) -> None:
        if time.monotonic() - self.last_scan < 5:
            return
        self.last_scan = time.monotonic()
        if not self.db:
            return
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            expire(db, time.time())
            auth.purge_expired(db)

    def session_token(self, request: Request) -> str | None:
        """标签页请求头存在即以它为准；缺失时才回退到共享 Cookie。"""
        header = request.headers.get(SESSION_HEADER)
        if header is not None:
            return header or None
        return request.cookies.get("session")

    def current_session(self, request: Request) -> dict | None:
        """从 SQLite 读取会话（含 portal / role）；无数据库时回退内存态以兼容测试。"""
        token = self.session_token(request)
        if not token:
            return None
        if self.db is not None:
            with closing(sqlite3.connect(self.db)) as db:
                db.row_factory = sqlite3.Row
                return auth.resolve_session(db, token, ttl=self.session_ttl)
        actor = self.sessions.get(token)
        if not actor:
            return None
        actors, _ = self.pack or ({}, {})
        role = actors.get(actor, {}).get("role", "guest")
        return {
            "token": token,
            "account_id": actor,
            "actor_id": actor,
            "role": role,
            "portal": "admin" if role in ("staff", "manager") else "guest",
            "expires_at": time.time() + self.session_ttl,
        }

    def actor_id(self, request: Request) -> str | None:
        session = self.current_session(request)
        return session["actor_id"] if session else None

    def require_session(self, request: Request) -> dict:
        session = self.current_session(request)
        if not session:
            raise HTTPException(401, "未登录或会话已过期")
        return session

    def require_actor(self, request: Request) -> str:
        return self.require_session(request)["actor_id"]


def check_origin(request: Request, runtime: Runtime) -> None:
    origins = runtime.allowed_origins
    if origins is None:
        origins = allowed_origins(runtime.listen_port)
    origin = request.headers.get("origin")
    # 生产（显式配置了 allowed_origins）不再放行「无 Origin」的脚本请求。
    if runtime.strict_origin and origin is None:
        raise HTTPException(403, "缺少 Origin 头")
    if origin not in origins:
        raise HTTPException(403, "请求来源不被允许")
