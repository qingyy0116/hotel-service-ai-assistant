"""数据包索引：画像与统计从 JSONL 读取，不改动导入逻辑。"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.pack_source import read_rows


@dataclass(frozen=True)
class PackIndex:
    path: Path
    events: tuple[dict[str, Any], ...]
    work_orders: tuple[dict[str, Any], ...]
    stays: tuple[dict[str, Any], ...]
    requests_by_id: dict[str, dict[str, Any]]
    tickets_by_id: dict[str, dict[str, Any]]
    events_by_id: dict[str, dict[str, Any]]
    completions_by_ticket: dict[str, dict[str, Any]]
    stays_by_guest: dict[str, list[dict[str, Any]]]
    stays_by_room: dict[str, list[dict[str, Any]]]

    @classmethod
    def load(cls, path: Path | str) -> PackIndex:
        path = Path(path)
        events = tuple(read_rows(path, "data/events.jsonl"))
        work_orders = tuple(read_rows(path, "data/work_orders.jsonl"))
        stays = tuple(read_rows(path, "data/stays.jsonl"))
        requests_by_id = {
            e["request_id"]: e for e in events if e.get("event_type") == "service_request"
        }
        tickets_by_id = {w["ticket_id"]: w for w in work_orders}
        events_by_id = {e["event_id"]: e for e in events if e.get("event_id")}
        completions_by_ticket = {
            e["ticket_id"]: e
            for e in events
            if e.get("event_type") == "work_order_status" and e.get("to_status") == "completed"
        }
        stays_by_guest: dict[str, list[dict[str, Any]]] = {}
        for stay in stays:
            for gid in stay.get("guest_ids") or []:
                stays_by_guest.setdefault(gid, []).append(stay)
        stays_by_room: dict[str, list[dict[str, Any]]] = {}
        for stay in stays:
            stays_by_room.setdefault(stay["room_number"], []).append(stay)
        return cls(
            path=path,
            events=events,
            work_orders=work_orders,
            stays=stays,
            requests_by_id=requests_by_id,
            tickets_by_id=tickets_by_id,
            events_by_id=events_by_id,
            completions_by_ticket=completions_by_ticket,
            stays_by_guest=stays_by_guest,
            stays_by_room=stays_by_room,
        )


@functools.lru_cache(maxsize=4)
def cached_pack_index(path: str) -> PackIndex:
    return PackIndex.load(path)