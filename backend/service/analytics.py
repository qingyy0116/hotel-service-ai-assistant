"""Manager analytics. Each snapshot preserves statistics and drill-down rows from a single read transaction."""
from collections import Counter, defaultdict, OrderedDict
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import median
from threading import Lock
from uuid import uuid4
import sqlite3

from fastapi import HTTPException
from backend.service.analytics_profile import resolve_profile
from backend.service.constants import BEIJING, DEPT

CATEGORIES = {
    "repair": "维修", "front_assistance": "前台协助", "bottled_water": "饮用水",
    "special_pillow": "特色枕", "room_cleaning": "客房清洁", "room_service": "送餐服务",
    "human_support": "人工协助", "security_help": "安保协助", "amenity_supply": "用品补充",
}
DEFINITIONS = {
    "requests": "按请求首次创建日期计数，每个请求号计一次。此项展示全部部门的请求。",
    "tickets": "按首次派单或后续单首次承接日期计数，每个工单号计一次，按当前部门归属。",
    "delivered_pct": "当前已交付工单数 ÷ 所选期间创建的全部工单数，退回处理中不计已交付。",
    "response_minutes": "首次派单到首次主动接单的分钟数中位数；样本覆盖为有效工单数／所选工单数。",
    "timeouts": "出现过超时事件的不同工单数 ÷ 所选期间创建的工单数。",
}


def timestamp(value):
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.astimezone(BEIJING) if stamp.tzinfo else None
    except (ValueError, TypeError):
        return None


# Aggregate by ticket before joining requests; seq disambiguates actions recorded within the same second.
TICKET_FACTS = """
WITH marks AS (
  SELECT ticket,
    min(CASE WHEN action='dispatched' OR action LIKE '派至%' OR action LIKE '承接 %' THEN seq END) AS first_dispatch,
    min(CASE WHEN action IN ('accepted','接单','已接单') THEN seq END) AS first_accept,
    min(CASE WHEN action IN ('指派','改派并指派') THEN seq END) AS first_assignment,
    max(CASE WHEN action IN ('timeout','超时') THEN 1 ELSE 0 END) AS timed_out
  FROM events GROUP BY ticket
)
SELECT t.id,t.request AS request_id,r.guest,t.category,t.dept,t.status, t.source,
       d.at AS at,a.at AS accepted_at,m.first_accept,m.first_assignment,m.timed_out
FROM tickets t JOIN requests r ON r.id=t.request
LEFT JOIN marks m ON m.ticket=t.id LEFT JOIN events d ON d.seq=m.first_dispatch
LEFT JOIN events a ON a.seq=m.first_accept
"""


def facts(path):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        requests = [dict(r) for r in db.execute(
            "SELECT id,guest,stay,outcome AS status,created_at AS at,source FROM requests ORDER BY id")]
        tickets = [dict(t) for t in db.execute(TICKET_FACTS)]
    links = defaultdict(list)
    for t in tickets:
        links[t["request_id"]].append(t["id"])
        dispatch, accepted = timestamp(t["at"]), timestamp(t["accepted_at"])
        reason = None
        if not dispatch:
            reason = "缺派单时间"
        elif t["first_assignment"] is not None and (t["first_accept"] is None or t["first_assignment"] < t["first_accept"]):
            reason = "经理指派"
        elif not accepted:
            reason = "无有效主动接单记录"
        elif accepted < dispatch:
            reason = "接单早于派单"
        t["at"] = dispatch.isoformat() if dispatch else None
        t["day"] = dispatch.date() if dispatch else None
        t["source"] = t["source"] or "unknown"
        t["exclusion"] = reason
        t["response_minutes"] = None if reason else (accepted-dispatch).total_seconds()/60
    for r in requests:
        stamp = timestamp(r["at"])
        r.update(at=stamp.isoformat() if stamp else None, day=stamp.date() if stamp else None,
                 source=r["source"] or "unknown", ticket_ids=sorted(links[r["id"]]))
    return requests, tickets


def pct(n, total):
    return round(n * 100 / total, 2) if total else None


def samples(rows):
    return [t["response_minutes"] for t in rows if t["response_minutes"] is not None]


def values(reqs, tickets):
    n = len(tickets)
    times = samples(tickets)
    delivered = sum(t["status"] == "completed" for t in tickets)
    timeout = sum(bool(t["timed_out"]) for t in tickets)
    return {
        "requests": (len(reqs), "次", len(reqs), None),
        "tickets": (n, "单", n, None),
        "delivered_pct": (pct(delivered, n), "%", delivered, n),
        "response_minutes": (round(median(times), 2) if times else None, "分钟", len(times), n),
        "timeouts": (pct(timeout, n), "%", timeout, n),
    }


def by_category(rows, reqs):
    counts = Counter(t["category"] for t in rows)
    request_ids = {r["id"] for r in reqs}
    guests = {r["guest"] for r in reqs if r["guest"]}
    users = defaultdict(set)
    for t in rows:
        if t["request_id"] in request_ids and t["guest"]:
            users[t["category"]].add(t["guest"])
    return [dict(key=k, label=CATEGORIES.get(k,k), count=n, share=pct(n,len(rows)),
                 guests=len(users[k]), guest_share=pct(len(users[k]),len(guests)))
            for k,n in sorted(counts.items(), key=lambda pair:(-pair[1], pair[0]))]


def by_department(tickets):
    groups = defaultdict(list)
    for t in tickets:
        groups[t["dept"]].append(t)
    result = []
    for key, rows in sorted(groups.items()):
        times = samples(rows)
        result.append(dict(key=key,label=DEPT.get(key,key),count=len(rows),
                           statuses=dict(Counter(t["status"] for t in rows)),
                           timeouts=sum(bool(t["timed_out"]) for t in rows),
                           response_minutes=round(median(times),2) if times else None,response_samples=len(times)))
    return result


def in_period(rows, start, end):
    return [r for r in rows if r["day"] and start <= r["day"] <= end]


@dataclass
class Snapshot:
    overview: dict
    requests: list
    tickets: list


class SnapshotStore:
    """One bounded cache per application instance. Expired links request a fresh overview."""
    def __init__(self):
        self.items = OrderedDict()
        self.lock = Lock()

    def put(self, snapshot):
        key = snapshot.overview["snapshot_id"]
        with self.lock:
            self.items[key] = snapshot
            if len(self.items) > 32:
                self.items.popitem(last=False)

    def get(self, key):
        with self.lock:
            if key not in self.items:
                raise HTTPException(410, "统计快照已失效，请刷新运营分析。")
            return self.items[key]


def build_snapshot(runtime, start=None, end=None, source="all", dept=None, period=None, profile_tag_id=None):
    if source not in ("all","live","archive") or (dept and dept not in DEPT) or period not in (None, "archive"):
        raise HTTPException(422, "来源、部门或周期无效")
    all_requests, all_tickets = facts(runtime.db)
    now = datetime.now(BEIJING)
    if period == "archive":
        if start or end:
            raise HTTPException(422, "全周期与自选日期不可同时指定")
        dates = [r["day"] for rows in (all_requests, all_tickets) for r in rows if r["source"] == "archive" and r["day"]]
        start, end = (min(dates),max(dates)) if dates else (now.date(),now.date())
        source = "archive"
    else:
        end = end or now.date()
        if start is None and end.toordinal() <= 6:
            raise HTTPException(422, "日期过早，不能生成默认周期")
        start = start or end - timedelta(days=6)
    days = (end-start).days+1
    if not (1 <= days <= 3660) or start.toordinal() <= days:
        raise HTTPException(422, "请选择有效日期区间（最多十年）")
    reqs = [r for r in all_requests if source == "all" or r["source"] == source]
    tickets = [t for t in all_tickets if (source == "all" or t["source"] == source) and (not dept or t["dept"] == dept)]
    selected_reqs = in_period(reqs,start,end)
    selected_tickets = in_period(tickets,start,end)
    baseline = by_category(selected_tickets,selected_reqs)
    prev_start, prev_end = start-timedelta(days=days), start-timedelta(days=1)
    # The profile group needs only requests in either comparison cohort, plus the originating
    # requests of tickets in these cohorts (a delayed handoff can cross the date boundary).
    relevant_ids = {r["id"] for r in in_period(reqs,prev_start,end)}
    relevant_ids.update(t["request_id"] for t in in_period(tickets,prev_start,end))
    profile, eligible = resolve_profile(
        getattr(runtime,"profile_provider",None),
        [r for r in all_requests if r["id"] in relevant_ids],
        profile_tag_id,
        {r["id"] for r in selected_reqs},
    )
    if profile_tag_id and profile["status"] != "available":
        profile_tag_id = None
        profile["reason"] += "，已按全店统计"
    if eligible is not None:
        reqs = [r for r in reqs if r["id"] in eligible]
        tickets = [t for t in tickets if t["request_id"] in eligible]
    current_reqs = in_period(reqs,start,end)
    current_tickets = in_period(tickets,start,end)
    prev_reqs,prev_tickets = in_period(reqs,prev_start,prev_end),in_period(tickets,prev_start,prev_end)
    previous = values(prev_reqs,prev_tickets)
    metrics = {}
    for k,(v,u,num,den) in values(current_reqs,current_tickets).items():
        metrics[k] = dict(value=v,unit=u,numerator=num,denominator=den,
                          previous=previous[k][0] if prev_reqs or prev_tickets else None,
                          definition=DEFINITIONS[k], evidence_key=k)
    r_days = Counter(r["day"] for r in current_reqs)
    t_days = Counter(t["day"] for t in current_tickets)
    cohort_times = samples(current_tickets)
    snapshot_id = uuid4().hex
    overview = dict(snapshot_id=snapshot_id, as_of=now.isoformat(), metric_version="1",
        filters=dict(start=start.isoformat(),end=end.isoformat(),source=source,dept=dept,profile_tag_id=profile_tag_id),
        metrics=metrics, categories=by_category(current_tickets,current_reqs),baseline_categories=baseline,
        departments=by_department(current_tickets),profile=profile,
        trend=[dict(date=d.isoformat(),requests=r_days[d],tickets=t_days[d])
               for d in (start+timedelta(days=i) for i in range(days))],
        unfulfilled=[dict(key=k,count=n) for k,n in sorted(Counter(
            r["status"] or "unknown" for r in current_reqs if not r["ticket_ids"]).items())],
        response_range=[min(cohort_times),max(cohort_times)] if cohort_times else None,
        data_quality=dict(missing_request_time=sum(not r["day"] for r in reqs),
                          missing_ticket_time=sum(not t["day"] for t in tickets),
                          response_exclusions=dict(Counter(t["exclusion"] for t in current_tickets if t["exclusion"]))))
    return Snapshot(overview,current_reqs,current_tickets)


def evidence(snapshot, metric, category, day, dept, page, page_size):
    if metric not in DEFINITIONS or (dept and dept not in DEPT):
        raise HTTPException(422, "无效的下钻指标或部门")
    is_request = metric == "requests"
    if is_request and (category or dept):
        raise HTTPException(422,"全店请求按日期查看，不能按工单类别或部门筛选")
    rows = snapshot.requests if is_request else snapshot.tickets
    if metric == "delivered_pct":
        rows = [t for t in rows if t["status"] == "completed"]
    elif metric == "response_minutes":
        rows = [t for t in rows if t["response_minutes"] is not None]
    elif metric == "timeouts":
        rows = [t for t in rows if t["timed_out"]]
    if category:
        rows = [t for t in rows if t["category"] == category]
    if day:
        rows = [r for r in rows if r["day"] == day]
    if dept:
        rows = [t for t in rows if t["dept"] == dept]
    rows = sorted(rows, key=lambda r:(r["at"],r["id"]),reverse=True)
    offset = (page-1)*page_size
    items = [dict(id=r["id"],kind="request" if is_request else "ticket", at=r["at"], source=r["source"],
                  request_id=r["id"] if is_request else r["request_id"],
                  ticket_ids=r["ticket_ids"] if is_request else [r["id"]], category=r.get("category"),
                  dept=r.get("dept"), status=r["status"],response_minutes=r.get("response_minutes"))
             for r in rows[offset:offset+page_size]]
    return dict(items=items,total=len(rows),page=page,page_size=page_size)
