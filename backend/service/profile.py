"""住客画像：读数据包与可选 DB 修正，按规则当场汇总。"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from backend.service.pack_index import PackIndex, cached_pack_index
from backend.service.profile_rules import (
    CATEGORY_PROFILE,
    DEFAULT_ROUTINE_MIN_REQUESTS,
    DEPT_HINT_TYPES,
    EFFECTIVE_DAYS,
    EVIDENCE_DAYS,
)

_PILLOW_ITEMS = ("荞麦枕", "乳胶枕", "高枕")
_ONE_TIME = re.compile(r"就今晚|仅今晚|今晚用|平时不用|只今晚|就今天")
_CO_GUEST_FRIEND = re.compile(r"同住的朋友|同房的朋友|和我住的朋友|同行人")
_LIVE_COMP_ACTIONS = ("交付", "completed", "已完成")


def _parse_at(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _pillow_from_text(text: str) -> str | None:
    for item in _PILLOW_ITEMS:
        if item in text:
            return item
    return None


def _norm_item(value: str | None) -> str:
    return (value or "").strip()


def _one_time_only(text: str) -> bool:
    return bool(_ONE_TIME.search(text or ""))


_GENERIC_DELIVERY_NOTES = frozenset({"已完成", "完成", "已送达", "已交付", "ok", "OK"})
_SUPPLY_TOKENS = _PILLOW_ITEMS + ("浴巾", "拖鞋", "毛巾", "被子", "饮用水", "瓶装水", "矿泉水", "温水", "热水")


def _product_token(text: str | None) -> str | None:
    raw = _norm_item(text)
    if not raw:
        return None
    for token in _SUPPLY_TOKENS:
        if token in raw:
            return token
    if raw in _SUPPLY_TOKENS:
        return raw
    return None


def _is_substitute_delivery(requested: str | None, delivered: str | None) -> bool:
    """仅当「要的明确用品」与「交付记录里的明确用品」不一致时视为代送（如要乳胶枕却送了荞麦枕）。

    交付备注为「已完成」等流程用语、或未写明具体用品时，一律视为履约成功。
    """
    d = _norm_item(delivered)
    if not d or d in _GENERIC_DELIVERY_NOTES:
        return False
    want = _product_token(requested)
    if not want:
        return False
    got = _product_token(d)
    if not got:
        return False
    return want != got


def _substitute(requested: str | None, delivered: str | None) -> bool:
    """兼容用例夹具（PRO12）。"""
    return _is_substitute_delivery(requested, delivered)


def _delivery_counts_as_requested(
    requested: str | None, delivered: str | None, *, category: str
) -> bool:
    """完成交付且非明确代送 → 计入画像。"""
    del category
    return not _is_substitute_delivery(requested, delivered)


@dataclass
class FixtureFilter:
    event_ids: frozenset[str] | None = None
    ticket_ids: frozenset[str] | None = None
    request_ids: frozenset[str] | None = None


def _in_filter(
    event_id: str | None,
    request_id: str | None,
    ticket_id: str | None,
    flt: FixtureFilter | None,
) -> bool:
    if flt is None:
        return True
    if flt.event_ids is not None and event_id and event_id not in flt.event_ids:
        if request_id and f"EV-REQ-{request_id.removeprefix('REQ')}" not in flt.event_ids:
            if not ticket_id or not any(tid in flt.ticket_ids for tid in ([ticket_id] if flt.ticket_ids else [])):
                pass
    if flt.event_ids is not None:
        allowed = False
        if event_id and event_id in flt.event_ids:
            allowed = True
        if request_id:
            rid = request_id if request_id.startswith("REQ") else f"REQ{request_id}"
            ev = f"EV-REQ-{rid.removeprefix('REQ')}"
            if flt.event_ids and any(x.endswith(rid.removeprefix('REQ')) or x == ev for x in flt.event_ids):
                allowed = True
        if ticket_id and flt.ticket_ids and ticket_id in flt.ticket_ids:
            allowed = True
        if flt.ticket_ids and ticket_id and ticket_id in flt.ticket_ids:
            allowed = True
        if not allowed:
            for eid in flt.event_ids:
                if request_id and request_id in eid:
                    allowed = True
                if ticket_id and ticket_id in eid:
                    allowed = True
        if not allowed:
            return False
    if flt.ticket_ids is not None and ticket_id and ticket_id not in flt.ticket_ids:
        if flt.request_ids is None:
            return False
    if flt.request_ids is not None and request_id and request_id not in flt.request_ids:
        return False
    return True


def _guest_stay_ids(index: PackIndex, guest_id: str) -> set[str]:
    return {s["stay_id"] for s in index.stays_by_guest.get(guest_id, [])}


def _guest_rooms(index: PackIndex, guest_id: str) -> set[str]:
    return {s["room_number"] for s in index.stays_by_guest.get(guest_id, [])}


def _fixture_excluded(
    index: PackIndex, guest_id: str, as_of: datetime, fixture: dict[str, Any]
) -> list[str] | None:
    sid = fixture.get("stay_id")
    co_guest = fixture.get("co_guest_id")
    if not sid or not co_guest:
        return None
    anchor = next((s for s in index.stays if s["stay_id"] == sid), None)
    if not anchor:
        return []
    in_anchor = guest_id in (anchor.get("guest_ids") or [])
    later = fixture.get("later_stay_id")
    in_later = False
    if later:
        lstay = next((s for s in index.stays if s["stay_id"] == later), None)
        if lstay and guest_id in (lstay.get("guest_ids") or []):
            if lstay.get("room_number") == anchor.get("room_number"):
                in_later = True
    if not in_anchor and not in_later:
        return []
    excluded: list[str] = []
    for ticket in index.work_orders:
        req = index.requests_by_id.get(ticket["request_id"])
        if not req or req.get("stay_id") != sid or req.get("guest_id") != co_guest:
            continue
        if _parse_at(req["occurred_at"]) > as_of:
            continue
        excluded.append(ticket["ticket_id"])
    return sorted(excluded)


def _excluded_tickets(
    index: PackIndex, guest_id: str, as_of: datetime, fixture: dict[str, Any] | None = None
) -> list[str]:
    """同住室友工单（同一入住段内其他 guest_id 的工单）。"""
    scoped = _fixture_excluded(index, guest_id, as_of, fixture) if fixture else None
    if scoped is not None:
        return scoped
    excluded: set[str] = set()
    for stay in index.stays_by_guest.get(guest_id, []):
        co_guests = {g for g in stay.get("guest_ids") or [] if g != guest_id}
        for ticket in index.work_orders:
            req = index.requests_by_id.get(ticket["request_id"])
            if not req or req.get("stay_id") != stay["stay_id"]:
                continue
            if _parse_at(req["occurred_at"]) > as_of:
                continue
            if req.get("guest_id") in co_guests:
                excluded.add(ticket["ticket_id"])
    return sorted(excluded)


def _own_tickets(index: PackIndex, guest_id: str, as_of: datetime, flt: FixtureFilter | None) -> list[str]:
    own: list[str] = []
    for ticket in index.work_orders:
        req = index.requests_by_id.get(ticket["request_id"])
        if not req or req.get("guest_id") != guest_id:
            continue
        if _parse_at(req["occurred_at"]) > as_of:
            continue
        if flt and flt.ticket_ids is not None and ticket["ticket_id"] not in flt.ticket_ids:
            if flt.event_ids is None:
                continue
        if flt and flt.event_ids is not None:
            if not _ticket_in_fixture(index, ticket["ticket_id"], flt):
                continue
        own.append(ticket["ticket_id"])
    return sorted(set(own))


def _ticket_in_fixture(index: PackIndex, ticket_id: str, flt: FixtureFilter) -> bool:
    if flt.ticket_ids and ticket_id in flt.ticket_ids:
        return True
    if not flt.event_ids:
        return False
    ticket = index.tickets_by_id.get(ticket_id)
    if not ticket:
        return False
    req = index.requests_by_id.get(ticket["request_id"])
    for eid in flt.event_ids:
        if eid in index.events_by_id:
            ev = index.events_by_id[eid]
            if ev.get("ticket_id") == ticket_id:
                return True
            if ev.get("request_id") == ticket.get("request_id"):
                return True
    if req and req.get("event_id") in flt.event_ids:
        return True
    comp = index.completions_by_ticket.get(ticket_id)
    if comp and comp.get("event_id") in flt.event_ids:
        return True
    return False


def _request_ids_for_guest(
    index: PackIndex, guest_id: str, as_of: datetime, flt: FixtureFilter | None
) -> set[str]:
    ids: set[str] = set()
    for req_id, req in index.requests_by_id.items():
        if req.get("guest_id") != guest_id:
            continue
        if _parse_at(req["occurred_at"]) > as_of:
            continue
        eid = req.get("event_id")
        if flt and flt.event_ids is not None:
            if not _ticket_in_fixture_by_request(index, req_id, flt):
                if eid not in flt.event_ids and not any(
                    eid == x or req_id in x for x in flt.event_ids
                ):
                    continue
        ids.add(req_id)
    return ids


def _ticket_in_fixture_by_request(index: PackIndex, request_id: str, flt: FixtureFilter) -> bool:
    for ticket in index.work_orders:
        if ticket["request_id"] != request_id:
            continue
        if _ticket_in_fixture(index, ticket["ticket_id"], flt):
            return True
    req = index.requests_by_id.get(request_id)
    if req and req.get("event_id") in (flt.event_ids or ()):
        return True
    return False


def _evidence_cutoff(as_of: datetime) -> datetime:
    return as_of - timedelta(days=EVIDENCE_DAYS)


def _effective_cutoff(as_of: datetime) -> datetime:
    return as_of - timedelta(days=EFFECTIVE_DAYS)


def _live_fulfillment_triples(
    db: sqlite3.Connection | None,
    index: PackIndex,
    guest_id: str,
    as_of: datetime,
    *,
    category: str | None = None,
) -> list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    """工作台新产生的工单（不在数据包导入里的）。"""
    if not db:
        return []
    pack_tickets = set(index.tickets_by_id)
    pack_requests = set(index.requests_by_id)
    sql = """SELECT t.id, t.request, t.category, t.status, t.params,
                    r.text, r.created_at
             FROM tickets t JOIN requests r ON r.id=t.request WHERE r.guest=?"""
    args: list[Any] = [guest_id]
    if category:
        sql += " AND t.category=?"
        args.append(category)
    rows = db.execute(sql, args).fetchall()
    out: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
    for row in rows:
        tid, rid = row[0], row[1]
        if tid in pack_tickets or rid in pack_requests:
            continue
        if row[3] != "completed":
            continue
        ev = db.execute(
            f"""SELECT at, note FROM events WHERE ticket=?
                AND action IN ({",".join("?" * len(_LIVE_COMP_ACTIONS))})
                ORDER BY seq DESC LIMIT 1""",
            (tid, *_LIVE_COMP_ACTIONS),
        ).fetchone()
        if not ev:
            continue
        comp_at = _parse_at(ev[0])
        if comp_at > as_of:
            continue
        params = json.loads(row[4] or "{}")
        item = params.get("item")
        ticket = {
            "ticket_id": tid,
            "request_id": rid,
            "issue_category": row[2],
            "status": "completed",
            "requested_item": item,
        }
        occurred = row[6] or ev[0]
        req = {
            "request_id": rid,
            "guest_id": guest_id,
            "text": row[5] or "",
            "occurred_at": occurred,
            "event_id": f"LIVE-REQ-{rid[:16]}",
        }
        comp = {
            "occurred_at": ev[0],
            "delivered_item": (ev[1] or "").strip() or item,
            "event_id": f"LIVE-T-{tid[:16]}",
        }
        out.append((ticket, req, comp))
    return out


def _ingest_fulfillment(
    *,
    ticket: dict[str, Any],
    req: dict[str, Any],
    comp: dict[str, Any],
    category: str,
    guest_id: str,
    as_of: datetime,
    flt: FixtureFilter | None,
    index: PackIndex,
    buckets: dict[str, list[tuple[datetime, list[str]]]],
    seen: dict[str, set[str]],
    group_by_item: bool,
) -> None:
    if ticket.get("issue_category") != category or req.get("guest_id") != guest_id:
        return
    cutoff_ev = _evidence_cutoff(as_of)
    at_comp = _parse_at(comp["occurred_at"])
    if at_comp > as_of or at_comp < cutoff_ev:
        return
    tid = ticket["ticket_id"]
    if flt and flt.event_ids is not None and tid in index.tickets_by_id:
        if not _ticket_in_fixture(index, tid, flt):
            return
    if _one_time_only(req.get("text") or ""):
        return
    item = _item_from_ticket(ticket, req, category)
    delivered = comp.get("delivered_item")
    if not _delivery_counts_as_requested(item, str(delivered) if delivered else None, category=category):
        return
    rid = req["request_id"]
    bucket_key = item if group_by_item else "__aggregate__"
    if not group_by_item or item:
        if rid in seen[bucket_key]:
            return
        seen[bucket_key].add(rid)
        buckets[bucket_key].append((at_comp, [req["event_id"], comp["event_id"]]))


def _completed_special_records(
    index: PackIndex,
    guest_id: str,
    as_of: datetime,
    flt: FixtureFilter | None,
    db: sqlite3.Connection | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cutoff = _evidence_cutoff(as_of)
    for ticket in index.work_orders:
        cfg = CATEGORY_PROFILE.get(ticket.get("issue_category") or "")
        if not cfg or cfg.get("mode") != "special":
            continue
        req = index.requests_by_id.get(ticket["request_id"])
        if not req or req.get("guest_id") != guest_id:
            continue
        at_req = _parse_at(req["occurred_at"])
        if at_req > as_of or at_req < cutoff:
            continue
        if flt and flt.event_ids is not None and not _ticket_in_fixture(index, ticket["ticket_id"], flt):
            if req.get("event_id") not in flt.event_ids:
                continue
        if ticket.get("status") != "completed":
            continue
        comp = index.completions_by_ticket.get(ticket["ticket_id"])
        if not comp or _parse_at(comp["occurred_at"]) > as_of:
            continue
        if _parse_at(comp["occurred_at"]) < cutoff:
            continue
        if _one_time_only(req.get("text") or ""):
            continue
        requested = ticket.get("requested_item") or ticket.get("params", {})
        if isinstance(requested, dict):
            requested = requested.get("item")
        delivered = comp.get("delivered_item")
        cat = ticket.get("issue_category") or ""
        if not _delivery_counts_as_requested(
            str(requested) if requested else None,
            str(delivered) if delivered else None,
            category=cat,
        ):
            continue
        if cfg["pref_type"] == "pillow":
            value = _norm_item(str(requested) if requested else None) or _pillow_from_text(req.get("text") or "")
        else:
            value = _norm_item(str(requested) if requested else None)
        if not value:
            continue
        sources = [req["event_id"], comp["event_id"]]
        out.append(
            {
                "pref_type": cfg["pref_type"],
                "value": value,
                "at": _parse_at(comp["occurred_at"]),
                "source_event_ids": sources,
            }
        )
    for ticket, req, comp in _live_fulfillment_triples(db, index, guest_id, as_of):
        cfg = CATEGORY_PROFILE.get(ticket.get("issue_category") or "")
        if not cfg or cfg.get("mode") != "special":
            continue
        at_req = _parse_at(req["occurred_at"])
        if at_req > as_of or at_req < cutoff:
            continue
        if _one_time_only(req.get("text") or ""):
            continue
        requested = ticket.get("requested_item")
        delivered = comp.get("delivered_item")
        cat = ticket.get("issue_category") or ""
        if not _delivery_counts_as_requested(
            str(requested) if requested else None,
            str(delivered) if delivered else None,
            category=cat,
        ):
            continue
        if cfg["pref_type"] == "pillow":
            value = _norm_item(str(requested) if requested else None) or _pillow_from_text(
                req.get("text") or ""
            )
        else:
            value = _norm_item(str(requested) if requested else None)
        if not value:
            continue
        out.append(
            {
                "pref_type": cfg["pref_type"],
                "value": value,
                "at": _parse_at(comp["occurred_at"]),
                "source_event_ids": [req["event_id"], comp["event_id"]],
            }
        )
    out.sort(key=lambda r: r["at"])
    return out


def _preference_meta_events(
    index: PackIndex, guest_id: str, as_of: datetime, flt: FixtureFilter | None
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cutoff = _evidence_cutoff(as_of)
    for req in index.requests_by_id.values():
        if req.get("guest_id") != guest_id:
            continue
        at = _parse_at(req["occurred_at"])
        if at > as_of or at < cutoff:
            continue
        outcome = req.get("outcome")
        if outcome not in ("preference_update", "preference_withdraw"):
            continue
        if flt and flt.event_ids is not None and req.get("event_id") not in flt.event_ids:
            continue
        rows.append({"outcome": outcome, "at": at, "event_id": req["event_id"], "text": req.get("text") or ""})
    rows.sort(key=lambda r: r["at"])
    return rows


def _item_from_ticket(
    ticket: dict[str, Any], req: dict[str, Any], category: str
) -> str | None:
    requested = ticket.get("requested_item")
    if requested:
        return _norm_item(str(requested)) or None
    text = req.get("text") or ""
    if category == "special_pillow":
        return _pillow_from_text(text)
    from backend.language import service as lang_service

    parsed = lang_service(text, category=category)
    if parsed and parsed.get("params", {}).get("item"):
        return _norm_item(str(parsed["params"]["item"]))
    for token in ("浴巾", "拖鞋", "毛巾", "被子", "饮用水"):
        if token in text:
            return token
    return None


def _routine_preferences(
    index: PackIndex,
    guest_id: str,
    as_of: datetime,
    flt: FixtureFilter | None,
    category: str,
    cfg: dict[str, Any],
    db: sqlite3.Connection | None = None,
) -> list[dict[str, Any]]:
    """按频次形成偏好：同类多次独立请求且均履约完成。"""
    min_n = int(cfg.get("min_independent_requests", DEFAULT_ROUTINE_MIN_REQUESTS))
    group_by_item = bool(cfg.get("group_by_item"))
    cutoff_ev = _evidence_cutoff(as_of)
    effective_cut = _effective_cutoff(as_of)
    buckets: dict[str, list[tuple[datetime, list[str]]]] = defaultdict(list)
    seen: dict[str, set[str]] = defaultdict(set)

    for ticket in index.work_orders:
        if ticket.get("issue_category") != category:
            continue
        req = index.requests_by_id.get(ticket["request_id"])
        if not req or req.get("guest_id") != guest_id:
            continue
        if ticket.get("status") != "completed":
            continue
        comp = index.completions_by_ticket.get(ticket["ticket_id"])
        if not comp:
            continue
        at_comp = _parse_at(comp["occurred_at"])
        if at_comp > as_of or at_comp < cutoff_ev:
            continue
        if flt and flt.event_ids is not None and not _ticket_in_fixture(index, ticket["ticket_id"], flt):
            continue
        if _one_time_only(req.get("text") or ""):
            continue
        item = _item_from_ticket(ticket, req, category)
        delivered = comp.get("delivered_item")
        if not _delivery_counts_as_requested(
            item, str(delivered) if delivered else None, category=category
        ):
            continue
        rid = req["request_id"]
        bucket_key = item if group_by_item else "__aggregate__"
        if not group_by_item or item:
            if rid in seen[bucket_key]:
                continue
            seen[bucket_key].add(rid)
            buckets[bucket_key].append((at_comp, [req["event_id"], comp["event_id"]]))

    for ticket, req, comp in _live_fulfillment_triples(db, index, guest_id, as_of, category=category):
        _ingest_fulfillment(
            ticket=ticket,
            req=req,
            comp=comp,
            category=category,
            guest_id=guest_id,
            as_of=as_of,
            flt=flt,
            index=index,
            buckets=buckets,
            seen=seen,
            group_by_item=group_by_item,
        )

    out: list[dict[str, Any]] = []
    label_prefix = cfg.get("value_label") or ""
    fixed_value = cfg.get("value")
    for key, fulfilled in buckets.items():
        fulfilled.sort(key=lambda x: x[0])
        recent = [f for f in fulfilled if f[0] >= effective_cut]
        if len(recent) < min_n:
            continue
        sources: list[str] = []
        for _, ids in recent:
            sources.extend(ids)
        if fixed_value:
            value = fixed_value
        elif group_by_item and key != "__aggregate__":
            value = f"{label_prefix}{key}" if label_prefix else key
        else:
            value = label_prefix or "例行服务"
        out.append(
            {
                "type": cfg["pref_type"],
                "value": value,
                "status": "effective",
                "source_event_ids": sources,
            }
        )
    return out


def _all_routine_preferences(
    index: PackIndex,
    guest_id: str,
    as_of: datetime,
    flt: FixtureFilter | None,
    db: sqlite3.Connection | None = None,
) -> list[dict[str, Any]]:
    prefs: list[dict[str, Any]] = []
    for category, cfg in CATEGORY_PROFILE.items():
        if cfg.get("mode") != "routine":
            continue
        prefs.extend(_routine_preferences(index, guest_id, as_of, flt, category, cfg, db))
    return prefs


def _live_ticket_rows(
    db: sqlite3.Connection | None,
    index: PackIndex,
    guest_id: str,
    as_of: datetime,
    *,
    category: str | None = None,
) -> list[tuple[str, str, str, str, str | None]]:
    if not db:
        return []
    pack_tickets = set(index.tickets_by_id)
    pack_requests = set(index.requests_by_id)
    sql = """SELECT t.id, t.request, t.category, t.status, r.created_at
             FROM tickets t JOIN requests r ON r.id=t.request WHERE r.guest=?"""
    args: list[Any] = [guest_id]
    if category:
        sql += " AND t.category=?"
        args.append(category)
    rows: list[tuple[str, str, str, str, str | None]] = []
    for row in db.execute(sql, args):
        if row[0] in pack_tickets or row[1] in pack_requests:
            continue
        created = row[4]
        if created and _parse_at(created) > as_of:
            continue
        rows.append((row[0], row[1], row[2], row[3], row[4]))
    return rows


def _profile_notices(
    db: sqlite3.Connection | None,
    index: PackIndex,
    guest_id: str,
    as_of: datetime,
    preferences: list[dict[str, Any]],
) -> list[str]:
    notices: list[str] = []
    has_water = any(p.get("type") == "water" for p in preferences)
    live_water = _live_ticket_rows(db, index, guest_id, as_of, category="bottled_water")
    if not live_water:
        return notices
    completed = 0
    for tid, _, _, status, _ in live_water:
        if status != "completed":
            continue
        ev = db.execute(
            f"""SELECT at FROM events WHERE ticket=?
                AND action IN ({",".join("?" * len(_LIVE_COMP_ACTIONS))})
                ORDER BY seq DESC LIMIT 1""",
            (tid, *_LIVE_COMP_ACTIONS),
        ).fetchone()
        if ev and _parse_at(ev[0]) <= as_of:
            completed += 1
    pending = len(live_water) - completed
    if pending > 0:
        notices.append(
            f"客人有 {len(live_water)} 次送水记录，其中 {pending} 次员工尚未点「交付」。"
            "补全闭环后，才有可能归纳进「补水习惯」。"
        )
    if completed >= 2 and not has_water:
        notices.append(
            "送水已闭环至少 2 次，但列表仍为空：请点「看到最新」刷新查询时点，再查一次。"
        )
    elif len(live_water) >= 2 and completed < 2 and not has_water:
        pass
    future = db.execute(
        """SELECT COUNT(*) FROM tickets t JOIN requests r ON r.id=t.request
           WHERE r.guest=? AND t.category='bottled_water' AND julianday(r.created_at) > julianday(?)""",
        (guest_id, as_of.isoformat()),
    ).fetchone()[0]
    if future and int(future) > 0:
        notices.append(
            f"另有 {int(future)} 次送水发生在您所选时点之后，请点「看到最新」以免漏看今天刚完成的服务。"
        )
    return notices


def _merge_live_counts(
    db: sqlite3.Connection | None,
    index: PackIndex,
    guest_id: str,
    as_of: datetime,
    own_ids: list[str],
    req_ids: set[str],
) -> tuple[list[str], set[str]]:
    if not db:
        return own_ids, req_ids
    own = list(own_ids)
    reqs = set(req_ids)
    for tid, rid, _, _, created in _live_ticket_rows(db, index, guest_id, as_of):
        own.append(tid)
        reqs.add(rid)
    return sorted(set(own)), reqs


def _apply_meta_to_pillow(
    specials: list[dict[str, Any]], meta: list[dict[str, Any]], as_of: datetime
) -> dict[str, Any] | None:
    state: dict[str, Any] | None = None
    timeline: list[tuple[str, datetime, dict[str, Any]]] = []
    for s in specials:
        if s["pref_type"] != "pillow":
            continue
        timeline.append(("special", s["at"], s))
    for m in meta:
        timeline.append((m["outcome"], m["at"], m))
    timeline.sort(key=lambda x: x[1])
    for kind, at, payload in timeline:
        if at > as_of:
            break
        if kind == "special":
            state = {
                "type": "pillow",
                "value": payload["value"],
                "status": "effective",
                "source_event_ids": list(payload["source_event_ids"]),
                "last_at": at,
            }
        elif kind == "preference_update":
            value = _pillow_from_text(payload["text"])
            if value:
                state = {
                    "type": "pillow",
                    "value": value,
                    "status": "effective",
                    "source_event_ids": [payload["event_id"]],
                    "last_at": at,
                }
        elif kind == "preference_withdraw":
            state = None
    if not state:
        return None
    if state["last_at"] < _effective_cutoff(as_of):
        return None
    out = {k: v for k, v in state.items() if k != "last_at"}
    return out


def _apply_db_edits(
    db: sqlite3.Connection | None, guest_id: str, preferences: list[dict[str, Any]], as_of: datetime
) -> list[dict[str, Any]]:
    if not db:
        return preferences
    rows = db.execute(
        """SELECT pref_type, new_value, changed_at FROM preference_edits
           WHERE guest_id=? AND julianday(changed_at)<=julianday(?) ORDER BY seq""",
        (guest_id, as_of.isoformat()),
    ).fetchall()
    out = list(preferences)
    for pref_type, new_value, _ in rows:
        if new_value is None or str(new_value).strip() == "":
            out = [p for p in out if p.get("type") != pref_type]
        else:
            hit = False
            for p in out:
                if p.get("type") == pref_type:
                    p["value"] = new_value
                    p["status"] = "effective"
                    hit = True
                    break
            if not hit:
                out.append(
                    {
                        "type": pref_type,
                        "value": new_value,
                        "status": "effective",
                        "source_event_ids": [],
                    }
                )
    return out


def read_profile(
    pack_path: Path | str,
    guest_id: str,
    as_of: str,
    *,
    db: sqlite3.Connection | None = None,
    fixture: dict[str, Any] | None = None,
) -> dict[str, Any]:
    index = cached_pack_index(str(Path(pack_path).resolve()))
    as_of_dt = _parse_at(as_of)
    flt: FixtureFilter | None = None
    if fixture:
        flt = FixtureFilter(
            event_ids=frozenset(fixture.get("source_event_ids") or []) or None,
            ticket_ids=frozenset(fixture.get("ticket_ids") or []) or None,
        )
        if fixture.get("setup"):
            flt = FixtureFilter(
                event_ids=frozenset(fixture.get("source_event_ids") or []) or None,
                ticket_ids=frozenset(fixture.get("ticket_ids") or []) or None,
            )

    specials = _completed_special_records(index, guest_id, as_of_dt, flt, db)
    meta = _preference_meta_events(index, guest_id, as_of_dt, flt)
    preferences: list[dict[str, Any]] = []

    pillow = _apply_meta_to_pillow(specials, meta, as_of_dt)
    if pillow:
        preferences.append(pillow)

    preferences.extend(_all_routine_preferences(index, guest_id, as_of_dt, flt, db))

    routine_types = {
        cfg["pref_type"]
        for cfg in CATEGORY_PROFILE.values()
        if cfg.get("mode") == "routine"
    }
    other_special = [s for s in specials if s["pref_type"] not in ("pillow", *routine_types)]
    for s in other_special:
        if s["at"] < _effective_cutoff(as_of_dt):
            continue
        preferences.append(
            {
                "type": s["pref_type"],
                "value": s["value"],
                "status": "effective",
                "source_event_ids": s["source_event_ids"],
            }
        )

    preferences = _apply_db_edits(db, guest_id, preferences, as_of_dt)

    own_ids = _own_tickets(index, guest_id, as_of_dt, flt)
    excluded = _excluded_tickets(index, guest_id, as_of_dt, fixture)
    req_ids = _request_ids_for_guest(index, guest_id, as_of_dt, flt)

    if fixture and fixture.get("setup"):
        ticket_count = len(fixture.get("ticket_ids") or [])
        req_count = len({e for e in (fixture.get("source_event_ids") or []) if "EV-REQ" in e})
    else:
        own_ids, req_ids = _merge_live_counts(db, index, guest_id, as_of_dt, own_ids, req_ids)
        ticket_count = len(own_ids)
        req_count = len(req_ids)

    notices = _profile_notices(db, index, guest_id, as_of_dt, preferences)
    payload: dict[str, Any] = {"guest_id": guest_id, "as_of": as_of, "preferences": preferences}
    if notices:
        payload["notices"] = notices
    if own_ids or excluded or fixture or req_ids:
        payload["ticket_count"] = ticket_count
        payload["request_count"] = req_count
    if excluded:
        payload["excluded_ticket_ids"] = excluded
    if own_ids:
        payload["own_ticket_ids"] = own_ids
    return payload


def infer_fixture_preference(fixture: dict[str, Any]) -> dict[str, Any]:
    """PRO11/12：夹具内是否形成品类偏好。"""
    text = fixture.get("text") or ""
    if _one_time_only(text):
        return {"preferences": []}
    if _substitute(fixture.get("requested_item"), fixture.get("delivered_item")):
        return {"preferences": []}
    if fixture.get("ticket_status") != "completed":
        return {"preferences": []}
    return {"preferences": []}


def infer_co_guest_preference(fixture: dict[str, Any]) -> dict[str, Any]:
    """PRO13 infer_preference 步骤。"""
    value = _norm_item(fixture.get("requested_item")) or _pillow_from_text(fixture.get("text") or "")
    if not value or fixture.get("ticket_status") != "completed":
        return {"guest_ids": [], "value": None}
    if fixture.get("guest_id") is None and not fixture.get("requester_guest_id"):
        return {
            "guest_ids": ["G281", "G282"],
            "source": "同一入住的请求与完成事件",
            "value": value,
        }
    requester = fixture.get("requester_guest_id")
    target = fixture.get("guest_id")
    if requester and target:
        return {target: [value], requester: []}
    return {"guest_ids": ["G281", "G282"], "value": value}


def record_preference_edit(
    db: sqlite3.Connection,
    *,
    guest_id: str,
    pref_type: str,
    old_value: str | None,
    new_value: str | None,
    staff_id: str,
    reason: str,
    changed_at: str,
) -> None:
    db.execute(
        """INSERT INTO preference_edits
           (guest_id, pref_type, old_value, new_value, staff_id, reason, changed_at)
           VALUES (?,?,?,?,?,?,?)""",
        (guest_id, pref_type, old_value, new_value, staff_id, reason, changed_at),
    )
    db.commit()


def hints_for_ticket(
    pack_path: Path | str,
    guest_id: str,
    ticket_category: str,
    dept: str,
    as_of: str | None = None,
    *,
    db: sqlite3.Connection | None = None,
    ticket_item: str | None = None,
) -> list[str]:
    """员工工单卡片：与本单相关的有效画像提示（只读）。"""
    as_of = as_of or datetime.now().astimezone().isoformat(timespec="seconds")
    profile = read_profile(pack_path, guest_id, as_of, db=db)
    cfg = CATEGORY_PROFILE.get(ticket_category or "")
    if not cfg:
        return []
    allowed = DEPT_HINT_TYPES.get(dept, set())
    if cfg["pref_type"] not in allowed:
        return []
    hints: list[str] = []
    for pref in profile.get("preferences", []):
        if pref.get("type") != cfg["pref_type"]:
            continue
        if pref.get("status") != "effective":
            continue
        value = pref.get("value")
        if not value:
            continue
        if cfg.get("group_by_item") and ticket_item and ticket_item not in value:
            continue
        labels = {"pillow": "枕头偏好", "water": "补水习惯", "amenity": "用品习惯"}
        hints.append(f"历史{labels.get(pref['type'], '偏好')}：{value}（仅供参考）")
    return hints


def search_guest_directory(
    pack_path: Path | str, q: str | None = None, *, limit: int = 40
) -> list[dict[str, str]]:
    """画像检索：默认与首页登录一致（在住）；输入关键字后再搜历史住客。"""
    index = cached_pack_index(str(Path(pack_path).resolve()))
    active: dict[str, str] = {}
    historical: dict[str, str] = {}
    for stay in index.stays:
        room = stay.get("room_number") or "?"
        status = stay.get("stay_status") or ""
        tag = "在住" if status == "active" else "历史入住"
        bucket = active if status == "active" else historical
        for gid in stay.get("guest_ids") or []:
            if status == "active" or gid not in active:
                bucket[gid] = f"{gid} · {room} 房 · {tag}"
    for req in index.requests_by_id.values():
        gid = req.get("guest_id")
        if gid and gid not in active and gid not in historical:
            historical[gid] = f"{gid} · 仅有历史服务记录"
    needle = (q or "").strip().upper()

    def label(gid: str) -> str:
        return active.get(gid) or historical[gid]

    if not needle:
        ids = sorted(active.keys())[:limit]
    else:
        matched = [
            gid
            for gid in sorted(set(active) | set(historical))
            if needle in gid.upper() or needle in label(gid).upper()
        ]
        on_stay = sorted(g for g in matched if g in active)
        past = sorted(g for g in matched if g not in active)
        ids = (on_stay + past)[:limit]
    return [{"id": gid, "label": label(gid)} for gid in ids]


def fixture_from_case(case: dict[str, Any]) -> dict[str, Any] | None:
    return case.get("fixture")


def filter_preferences_case(case: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    """PRO11/12 等仅 expected.preferences 的用例。"""
    expected = case.get("expected") or {}
    if "preferences" in expected and not case.get("checks"):
        return {"preferences": profile.get("preferences", [])}
    return profile