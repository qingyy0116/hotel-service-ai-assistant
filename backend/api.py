"""HTTP 路由：JSON `/api/v1`。"""
from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from datetime import date, datetime

from fastapi import FastAPI, File, UploadFile, Query, Request, Response
from pydantic import AwareDatetime, BaseModel, Field
from starlette.exceptions import HTTPException

from backend.service.analytics import SnapshotStore, build_snapshot, evidence
from backend.service.reports import generate_report
from backend.schema import GuestRequestIn, ProfilePatchIn, ReassignIn, SwitchIn, TicketActionIn
from backend.service.profile import read_profile, record_preference_edit, search_guest_directory
from backend.service.bills import current_bill
from backend.asr_errors import AsrUnavailable
from backend.service.desk import (
    clear_session,
    list_actors,
    load_desk,# 1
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


class AnalyticsReportIn(BaseModel):
    snapshot_id: str = Field(min_length=1, max_length=64)


def create_app(runtime: Runtime) -> FastAPI:
    application = FastAPI(title="酒店服务工作台")
    application.state.runtime = runtime

    @application.middleware("http")
    async def tick_expire(request: Request, call_next):
        runtime.maybe_expire()
        return await call_next(request)

    def _cookie_set(response: Response, token: str) -> None:
        response.set_cookie("session", token, httponly=True, samesite="lax", path="/")

    def _cookie_clear(response: Response) -> None:
        response.set_cookie("session", "", httponly=True, samesite="lax", path="/", max_age=0)

    @application.get("/api/v1/actors")
    def api_actors() -> dict:
        return {"actors": list_actors(runtime)}

    @application.get("/api/v1/session")
    def api_get_session(request: Request) -> dict:
        actor = runtime.actor_id(request)
        if not actor:
            return {"actor": None}
        actors, _ = runtime.pack or ({}, {})
        meta = actors[actor]
        return {"actor": {"id": actor, "name": meta["name"], "role": meta["role"]}}

    @application.post("/api/v1/session")
    def api_post_session(request: Request, body: SwitchIn, response: Response) -> dict:
        check_origin(request, runtime)
        # 同一标签页刷新身份时，先废弃它原有的 token，避免会话越积越多。
        clear_session(runtime, request.headers.get(SESSION_HEADER))
        token = switch_session(runtime, body.actor)
        _cookie_set(response, token)
        actors, _ = runtime.pack or ({}, {})
        meta = actors[body.actor]
        return {
            "actor": {"id": body.actor, "name": meta["name"], "role": meta["role"]},
            "token": token,
        }

    @application.delete("/api/v1/session")
    def api_delete_session(request: Request, response: Response) -> dict:
        check_origin(request, runtime)
        clear_session(runtime, runtime.session_token(request))
        _cookie_clear(response)
        return {"ok": True}

    @application.get("/api/v1/desk")
    def api_desk(request: Request, receipt: str | None = Query(default=None)) -> dict:
        actor = runtime.require_actor(request)
        return load_desk(runtime, actor, receipt=receipt)

    @application.get("/api/v1/staff")
    def api_staff(request: Request, dept: str | None = Query(default=None)) -> dict:
        actor = runtime.require_actor(request)
        return {"staff": list_staff_availability(runtime, actor, dept)}

    @application.get("/api/v1/bills/current")
    def api_current_bill(request: Request) -> dict:
        actor = runtime.require_actor(request)
        try:
            return current_bill(runtime, actor)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    @application.get("/api/v1/tickets/{ticket_id}")
    def api_ticket(ticket_id: str, request: Request) -> dict:
        actor = runtime.require_actor(request)
        return load_ticket(runtime, actor, ticket_id)

    @application.post("/api/v1/asr")
    def api_asr(request: Request, file: UploadFile = File(...)) -> dict:
        check_origin(request, runtime)
        runtime.require_actor(request)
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
        actor = runtime.require_actor(request)
        try:
            submit_request(runtime, actor, body.key, body.message)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"key": body.key, "desk": load_desk(runtime, actor, receipt=body.key)}

    @application.post("/api/v1/requests/{key}/handoff")
    def api_handoff(key: str, request: Request) -> dict:
        check_origin(request, runtime)
        actor = runtime.require_actor(request)
        try:
            transfer_request(runtime, actor, key)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"desk": load_desk(runtime, actor)}

    @application.post("/api/v1/tickets/{ticket_id}/actions")
    def api_ticket_action(ticket_id: str, request: Request, body: TicketActionIn) -> dict:
        check_origin(request, runtime)
        actor = runtime.require_actor(request)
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
        actor = runtime.require_actor(request)
        actors, _ = runtime.pack or ({}, {})
        person = actors.get(actor)
        if not person or person.get("role") != "manager":
            raise HTTPException(403, "仅经理可检索住客")
        if not runtime.pack_path:
            raise HTTPException(503, "未加载数据包")
        return {"guests": search_guest_directory(runtime.pack_path, q, limit=limit)}

    @application.get("/api/v1/guests/{guest_id}/profile")
    def api_guest_profile(
        guest_id: str,
        request: Request,
        as_of: AwareDatetime = Query(..., description="画像截止时点 ISO8601"),
    ) -> dict:
        actor = runtime.require_actor(request)
        actors, _ = runtime.pack or ({}, {})
        person = actors.get(actor)
        if not person or person.get("role") != "manager":
            raise HTTPException(403, "仅经理可查看完整画像")
        if not runtime.pack_path:
            raise HTTPException(503, "未加载数据包")
        with closing(sqlite3.connect(runtime.db)) as db:
            db.row_factory = sqlite3.Row
            return read_profile(runtime.pack_path, guest_id, as_of.isoformat(), db=db)

    @application.patch("/api/v1/guests/{guest_id}/profile")
    def api_guest_profile_patch(
        guest_id: str, request: Request, body: ProfilePatchIn
    ) -> dict:
        check_origin(request, runtime)
        actor = runtime.require_actor(request)
        actors, _ = runtime.pack or ({}, {})
        person = actors.get(actor)
        if not person or person.get("role") not in ("manager", "staff"):
            raise HTTPException(403)
        if not runtime.pack_path:
            raise HTTPException(503, "未加载数据包")
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        with closing(sqlite3.connect(runtime.db)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            if person["role"] == "staff":
                assigned = db.execute("""SELECT 1 FROM tickets t JOIN requests r ON r.id=t.request
                    WHERE r.guest=? AND r.stay=? AND t.assignee=? AND t.dept=?
                    AND t.status IN ('accepted','in_progress') LIMIT 1""",
                    (guest_id, actors.get(guest_id, {}).get("stay"), actor, person.get("dept"))).fetchone()
                if not assigned:
                    raise HTTPException(403, "仅可更正本人正在服务的住客偏好")
            before = read_profile(runtime.pack_path, guest_id, now, db=db)
            old = next((p for p in before["preferences"] if p["type"] == body.pref_type), None)
            old_value = old.get("value") if old else None
            record_preference_edit(
                db,
                guest_id=guest_id,
                pref_type=body.pref_type,
                old_value=old_value,
                new_value=body.value,
                staff_id=actor,
                reason=body.reason,
                changed_at=now,
            )
            if person["role"] == "staff":
                return {"ok": True}
            return read_profile(runtime.pack_path, guest_id, now, db=db)

    @application.post("/api/v1/tickets/{ticket_id}/reassign")
    def api_ticket_reassign(ticket_id: str, request: Request, body: ReassignIn) -> dict:
        check_origin(request, runtime)
        actor = runtime.require_actor(request)
        try:
            run_reassign(runtime, actor, ticket_id, body.dept, body.note, body.assignee)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"desk": load_desk(runtime, actor)}

    snapshots = SnapshotStore()

    def require_manager(request: Request):
        actor = runtime.require_actor(request)
        actors, _ = runtime.pack or ({}, {})
        if actors.get(actor, {}).get("role") != "manager":
            raise HTTPException(403, "仅经理可查看运营分析")

    @application.get("/api/v1/analytics/overview")
    def analytics_overview(request: Request, start: date | None = None, end: date | None = None,
                           source: str = "all", dept: str | None = None, period: str | None = None,
                           profile_tag_id: str | None = Query(default=None, max_length=128)):
        require_manager(request)
        snap = build_snapshot(runtime,start,end,source,dept,period,profile_tag_id)
        snapshots.put(snap)
        return snap.overview

    @application.get("/api/v1/analytics/evidence")
    def analytics_evidence(request: Request, snapshot_id: str, metric: str = "tickets",
                           category: str | None = None, day: date | None = None, dept: str | None = None,
                           page: int = Query(1,ge=1), page_size: int = Query(20,ge=1,le=100)):
        require_manager(request)
        return evidence(snapshots.get(snapshot_id),metric,category,day,dept,page,page_size)

    @application.post("/api/v1/analytics/reports")
    def analytics_report(request: Request, body: AnalyticsReportIn):
        check_origin(request,runtime)
        require_manager(request)
        return generate_report(snapshots.get(body.snapshot_id).overview,
                               decide=getattr(runtime.request_parser, "decide_report", None))

    return application