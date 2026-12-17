"""HTTP 路由：JSON `/api/v1`，含账号登录与按端/按角色的鉴权。"""
from __future__ import annotations

import logging
import sqlite3
import time
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from fastapi import FastAPI, File, UploadFile, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AwareDatetime, BaseModel, Field
from starlette.exceptions import HTTPException

from backend import auth
from backend.service.analytics import SnapshotStore, build_snapshot, evidence
from backend.service.reports import generate_report
from backend.schema import (
    GuestRequestIn, LoginIn, PasswordIn, ProfilePatchIn,
    ReassignIn, SwitchIn, TicketActionIn,
)
from backend.service.profile import read_profile, record_preference_edit, search_guest_directory
from backend.service.bills import current_bill
from backend.asr_errors import AsrUnavailable
from backend.service.desk import (
    clear_session,
    load_desk,
    load_ticket,
    run_action,
    list_staff_availability,
    run_reassign,
    submit_request,
    transfer_request,
    switch_session,
)
from backend.service.runtime import SESSION_HEADER, Runtime, check_origin

MAX_ASR_BYTES = 15 * 1024 * 1024
GUEST_PORTAL = "guest"
ADMIN_PORTAL = "admin"


class AnalyticsReportIn(BaseModel):
    snapshot_id: str = Field(min_length=1, max_length=64)


class LoginOut(BaseModel):
    token: str
    actor: dict
    portal: str
    expires_at: str


class MeOut(BaseModel):
    actor: dict
    portal: str
    expires_at: str


def _mount_frontend(application: FastAPI, dist: Path) -> None:
    """可选：构建产物存在时由后端直接托管 SPA，便于单进程本地验收。

    生产建议仍用 nginx 托管静态文件（见 docs/deployment.md）。
    """
    index = dist / "index.html"
    if not index.is_file():
        return
    assets = dist / "assets"
    if assets.is_dir():
        application.mount("/assets", StaticFiles(directory=assets), name="assets")

    @application.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/") or full_path in ("healthz", "docs", "openapi.json"):
            raise HTTPException(404)
        candidate = (dist / full_path).resolve()
        if candidate.is_file() and dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index)


def create_app(runtime: Runtime) -> FastAPI:
    application = FastAPI(title="酒店服务工作台")
    application.state.runtime = runtime

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        """把 422 的数组型 detail 统一成前端可读的字符串（前端只解析 string detail）。"""
        parts: list[str] = []
        for err in exc.errors():
            loc = [str(x) for x in err.get("loc", ()) if x != "body"]
            field = ".".join(loc) or "请求体"
            msg = err.get("msg") or "参数无效"
            parts.append(f"{field}: {msg}")
        detail = "；".join(parts) if parts else "请求参数无效"
        return JSONResponse(status_code=422, content={"detail": detail})

    @application.middleware("http")
    async def normalize_api_prefix(request: Request, call_next):
        # 生产 nginx 会去掉 /desk 前缀；本地直连时后端自己也兼容一份。
        path = request.scope.get("path", "")
        if path.startswith("/desk/api/"):
            new_path = path[len("/desk"):]
            request.scope["path"] = new_path
            request.scope["raw_path"] = new_path.encode("utf-8")
        return await call_next(request)

    @application.middleware("http")
    async def tick_expire(request: Request, call_next):
        runtime.maybe_expire()
        return await call_next(request)

    def _cookie_set(response: Response, token: str) -> None:
        response.set_cookie(
            "session", token,
            httponly=True, samesite="lax", path="/",
            secure=runtime.strict_origin,
            max_age=int(runtime.session_ttl),
        )

    def _cookie_clear(response: Response) -> None:
        response.set_cookie(
            "session", "", httponly=True, samesite="lax", path="/",
            secure=runtime.strict_origin, max_age=0,
        )

    def _db():
        return closing(sqlite3.connect(runtime.db))

    def guard(request: Request, *, portals: tuple[str, ...] | None = None,
              roles: tuple[str, ...] | None = None) -> dict:
        """统一鉴权：必须登录 + 端口匹配 + 角色匹配。返回会话字典。"""
        session = runtime.require_session(request)
        if portals and session["portal"] not in portals:
            raise HTTPException(403, "当前登录端与接口不匹配")
        if roles and session["role"] not in roles:
            raise HTTPException(403, "当前账号无权访问该接口")
        return session

    def _actor_meta(actor: str) -> dict:
        actors, _ = runtime.pack or ({}, {})
        return actors.get(actor, {})

    def _actor_out(actor: str) -> dict:
        meta = _actor_meta(actor)
        return {
            "id": actor,
            "name": meta.get("name", actor),
            "role": meta.get("role", "guest"),
        }

    def _ticket_belongs_to(actor: str, ticket_id: str) -> bool:
        if runtime.db is None:
            return True
        with _db() as db:
            row = db.execute(
                """SELECT 1 FROM tickets t JOIN requests r ON r.id=t.request
                   WHERE t.id=? AND r.guest=? LIMIT 1""",
                (ticket_id, actor),
            ).fetchone()
        return row is not None

    # ------------------------------------------------------------------
    # 认证
    # ------------------------------------------------------------------
    @application.post("/api/v1/auth/login", response_model=LoginOut)
    def api_login(body: LoginIn, request: Request, response: Response) -> dict:
        check_origin(request, runtime)
        if runtime.db is None:
            raise HTTPException(503, "未配置数据库")
        with _db() as db:
            db.row_factory = sqlite3.Row
            session = auth.authenticate(
                db, body.account, body.password, body.portal, ttl=runtime.session_ttl
            )
        if not session:
            raise HTTPException(401, "账号或密码错误，或该账号无权登录此入口")
        _cookie_set(response, session["token"])
        return {
            "token": session["token"],
            "actor": _actor_out(session["actor_id"]),
            "portal": session["portal"],
            "expires_at": session["expires_at"],
        }

    @application.post("/api/v1/auth/logout")
    def api_logout(request: Request, response: Response) -> dict:
        check_origin(request, runtime)
        _revoke(request)
        _cookie_clear(response)
        return {"ok": True}

    def _revoke(request: Request) -> None:
        token = runtime.session_token(request)
        if token and runtime.db is not None:
            with _db() as db:
                auth.delete_session(db, token)
        clear_session(runtime, token)

    @application.get("/api/v1/auth/me", response_model=MeOut)
    def api_me(request: Request) -> dict:
        session = runtime.require_session(request)
        return {
            "actor": _actor_out(session["actor_id"]),
            "portal": session["portal"],
            "expires_at": session["expires_at"],
        }

    @application.post("/api/v1/auth/password")
    def api_password(request: Request, body: PasswordIn) -> dict:
        check_origin(request, runtime)
        session = runtime.require_session(request)
        if runtime.db is None:
            raise HTTPException(503, "未配置数据库")
        with _db() as db:
            db.row_factory = sqlite3.Row
            try:
                ok = auth.change_password(
                    db, session["account_id"], body.old_password, body.new_password
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        if not ok:
            raise HTTPException(400, "原口令不正确")
        return {"ok": True, "message": "口令已更新，请重新登录"}

    @application.get("/healthz")
    def healthz() -> dict:
        return {"ok": True, "time": time.time()}

    # ------------------------------------------------------------------
    # 兼容旧前端的会话读取（改为只返回当前身份，不再枚举全部账号）
    # ------------------------------------------------------------------
    @application.get("/api/v1/actors")
    def api_actors(request: Request) -> dict:
        session = runtime.require_session(request)
        return {"actors": [_actor_out(session["actor_id"])]}

    @application.get("/api/v1/session")
    def api_get_session(request: Request) -> dict:
        session = runtime.current_session(request)
        if not session:
            return {"actor": None}
        return {"actor": _actor_out(session["actor_id"])}

    @application.post("/api/v1/session")
    def api_post_session(request: Request, body: SwitchIn, response: Response) -> dict:
        # 默认彻底关闭；仅在显式 --demo-mode 下保留，供旧验收脚本使用。
        if not runtime.demo_mode:
            raise HTTPException(403, "免密身份切换已禁用，请使用 /api/v1/auth/login 登录")
        check_origin(request, runtime)
        clear_session(runtime, request.headers.get(SESSION_HEADER))
        token = switch_session(runtime, body.actor)
        _cookie_set(response, token)
        return {"actor": _actor_out(body.actor), "token": token}

    @application.delete("/api/v1/session")
    def api_delete_session(request: Request, response: Response) -> dict:
        check_origin(request, runtime)
        _revoke(request)
        _cookie_clear(response)
        return {"ok": True}

    # ------------------------------------------------------------------
    # 业务端点
    # ------------------------------------------------------------------
    @application.get("/api/v1/desk")
    def api_desk(request: Request, receipt: str | None = Query(default=None)) -> dict:
        session = guard(request)
        return load_desk(runtime, session["actor_id"], receipt=receipt)

    @application.get("/api/v1/staff")
    def api_staff(request: Request, dept: str | None = Query(default=None)) -> dict:
        # 员工负载仅经理可看；入口显式声明，业务层 list_staff_availability 二次校验。
        session = guard(request, portals=(ADMIN_PORTAL,), roles=("manager",))
        return {"staff": list_staff_availability(runtime, session["actor_id"], dept)}

    @application.get("/api/v1/bills/current")
    def api_current_bill(request: Request) -> dict:
        session = guard(request, portals=(GUEST_PORTAL,), roles=("guest",))
        try:
            return current_bill(runtime, session["actor_id"])
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    @application.get("/api/v1/tickets/{ticket_id}")
    def api_ticket(ticket_id: str, request: Request) -> dict:
        session = guard(request)
        actor = session["actor_id"]
        if session["role"] == "guest" and not _ticket_belongs_to(actor, ticket_id):
            raise HTTPException(403, "仅可查看本人本次入住的工单")
        return load_ticket(runtime, actor, ticket_id)

    @application.post("/api/v1/asr")
    def api_asr(request: Request, file: UploadFile = File(...)) -> dict:
        check_origin(request, runtime)
        guard(request, portals=(GUEST_PORTAL,))
        if runtime.asr is None:
            raise HTTPException(503, "语音识别暂未启用")
        limit = runtime.asr_max_bytes or MAX_ASR_BYTES
        data = file.file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, "音频文件过大")
        try:
            text = runtime.asr.transcribe(data)
        except AsrUnavailable as exc:
            raise HTTPException(502, "语音识别服务暂不可用") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            logging.getLogger(__name__).exception("语音识别失败")
            raise HTTPException(500, "语音识别失败") from exc
        return {"text": text}

    @application.post("/api/v1/requests")
    def api_post_request(request: Request, body: GuestRequestIn) -> dict:
        check_origin(request, runtime)
        session = guard(request, portals=(GUEST_PORTAL,), roles=("guest",))
        actor = session["actor_id"]
        try:
            submit_request(runtime, actor, body.key, body.message)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"key": body.key, "desk": load_desk(runtime, actor, receipt=body.key)}

    @application.post("/api/v1/requests/{key}/handoff")
    def api_handoff(key: str, request: Request) -> dict:
        check_origin(request, runtime)
        session = guard(request, portals=(GUEST_PORTAL,), roles=("guest",))
        actor = session["actor_id"]
        try:
            transfer_request(runtime, actor, key)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"desk": load_desk(runtime, actor)}

    @application.post("/api/v1/tickets/{ticket_id}/actions")
    def api_ticket_action(ticket_id: str, request: Request, body: TicketActionIn) -> dict:
        check_origin(request, runtime)
        session = guard(request)
        actor = session["actor_id"]
        if session["role"] == "guest" and not _ticket_belongs_to(actor, ticket_id):
            raise HTTPException(403, "仅可操作本人本次入住的工单")
        try:
            run_action(runtime, actor, ticket_id, body.action, body.note)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"desk": load_desk(runtime, actor)}

    @application.get("/api/v1/guests")
    def api_guest_directory(
        request: Request,
        q: str | None = Query(default=None, description="按住客 ID 或房号筛选"),
        limit: int = Query(default=40, ge=1, le=200),
    ) -> dict:
        guard(request, portals=(ADMIN_PORTAL,), roles=("manager",))
        if not runtime.pack_path:
            raise HTTPException(503, "未加载数据包")
        return {"guests": search_guest_directory(runtime.pack_path, q, limit=limit)}

    @application.get("/api/v1/guests/{guest_id}/profile")
    def api_guest_profile(
        guest_id: str,
        request: Request,
        as_of: AwareDatetime = Query(..., description="画像截止时点 ISO8601"),
    ) -> dict:
        guard(request, portals=(ADMIN_PORTAL,), roles=("manager",))
        if not runtime.pack_path:
            raise HTTPException(503, "未加载数据包")
        with _db() as db:
            db.row_factory = sqlite3.Row
            return read_profile(runtime.pack_path, guest_id, as_of.isoformat(), db=db)

    @application.patch("/api/v1/guests/{guest_id}/profile")
    def api_guest_profile_patch(
        guest_id: str, request: Request, body: ProfilePatchIn
    ) -> dict:
        check_origin(request, runtime)
        session = guard(request, portals=(ADMIN_PORTAL,), roles=("manager", "staff"))
        actor = session["actor_id"]
        person = _actor_meta(actor)
        if not runtime.pack_path:
            raise HTTPException(503, "未加载数据包")
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        with _db() as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            if session["role"] == "staff":
                assigned = db.execute("""SELECT 1 FROM tickets t JOIN requests r ON r.id=t.request
                    WHERE r.guest=? AND r.stay=? AND t.assignee=? AND t.dept=?
                    AND t.status IN ('accepted','in_progress') LIMIT 1""",
                    (guest_id, _actor_meta(guest_id).get("stay"), actor, person.get("dept"))).fetchone()
                if not assigned:
                    raise HTTPException(403, "仅可更正本人正在服务的住客偏好")
            before = read_profile(runtime.pack_path, guest_id, now, db=db)
            old = next((p for p in before["preferences"] if p["type"] == body.pref_type), None)
            old_value = old.get("value") if old else None
            record_preference_edit(
                db, guest_id=guest_id, pref_type=body.pref_type,
                old_value=old_value, new_value=body.value,
                staff_id=actor, reason=body.reason, changed_at=now,
            )
            if session["role"] == "staff":
                return {"ok": True}
            return read_profile(runtime.pack_path, guest_id, now, db=db)

    @application.post("/api/v1/tickets/{ticket_id}/reassign")
    def api_ticket_reassign(ticket_id: str, request: Request, body: ReassignIn) -> dict:
        check_origin(request, runtime)
        session = guard(request, portals=(ADMIN_PORTAL,), roles=("manager", "staff"))
        try:
            run_reassign(runtime, session["actor_id"], ticket_id, body.dept, body.note, body.assignee)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"desk": load_desk(runtime, session["actor_id"])}

    snapshots = SnapshotStore()

    def require_manager(request: Request):
        return guard(request, portals=(ADMIN_PORTAL,), roles=("manager",))

    @application.get("/api/v1/analytics/overview")
    def analytics_overview(request: Request, start: date | None = None, end: date | None = None,
                           source: str = "all", dept: str | None = None, period: str | None = None,
                           profile_tag_id: str | None = Query(default=None, max_length=128)):
        require_manager(request)
        snap = build_snapshot(runtime, start, end, source, dept, period, profile_tag_id)
        snapshots.put(snap)
        return snap.overview

    @application.get("/api/v1/analytics/evidence")
    def analytics_evidence(request: Request, snapshot_id: str, metric: str = "tickets",
                           category: str | None = None, day: date | None = None, dept: str | None = None,
                           page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
        require_manager(request)
        return evidence(snapshots.get(snapshot_id), metric, category, day, dept, page, page_size)

    @application.post("/api/v1/analytics/reports")
    def analytics_report(request: Request, body: AnalyticsReportIn):
        check_origin(request, runtime)
        require_manager(request)
        return generate_report(snapshots.get(body.snapshot_id).overview,
                               decide=getattr(runtime.request_parser, "decide_report", None))

    # 可选静态托管放在最后，避免拦截上面的 API 路由。
    _mount_frontend(application, Path(__file__).resolve().parent.parent / "web" / "dist")
    return application
