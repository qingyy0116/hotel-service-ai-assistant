"""运营看板与画像组的内部契约。批量匹配只传入住标识和请求时点。"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)


class ProfileProvider(Protocol):
    def catalog(self) -> dict:
        """返回 tags 和支持历史时点匹配的标志 supports_as_of。"""
        ...

    def match(self, requests: list[dict]) -> list[dict]:
        """返回每条请求在 as_of 的画像匹配结果。"""
        ...


class LocalProfileProvider:
    """按每条请求发生的时点读取同库画像，只返回已有的有效偏好。"""

    def __init__(self, pack_path, db_path):
        self.pack_path = pack_path
        self.db_path = db_path

    def catalog(self):
        names = {"pillow": "枕具偏好", "water": "补水习惯", "amenity": "客用品偏好"}
        return {"supports_as_of": True, "tags": [
            dict(id=key, label=name, scope="guest", version="v1", dimension="服务偏好",
                 definition=f"请求发生时，画像中有有效的{name}记录。", behavior_derived=True)
            for key, name in names.items()
        ]}

    def match(self, requests):
        from contextlib import closing
        import sqlite3
        from backend.service.profile import read_profile

        known = {t["id"] for t in self.catalog()["tags"]}
        matches = []
        with closing(sqlite3.connect(self.db_path)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            for q in requests:
                profile = read_profile(self.pack_path, q["guest_id"], q["as_of"], db=db)
                ids = {p["type"] for p in profile["preferences"] if p["status"] == "effective"}
                tags = [dict(id=k, version="v1", effective_at=q["as_of"]) for k in sorted(ids & known)]
                matches.append(dict(request_id=q["request_id"], status="matched" if tags else "no_profile", tags=tags))
        return matches


class HttpProfileProvider:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def _request(self, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        request = Request(self.base_url + path, data=data, headers={"Content-Type": "application/json"})
        try:
            response = urlopen(request, timeout=2)
        except HTTPError as exc:
            exc.close()
            raise
        with response:
            return json.load(response)

    def catalog(self):
        return self._request("/tags")

    def match(self, requests):
        return self._request("/matches", {"requests": requests})["matches"]


def configured_provider():
    url = os.environ.get("HOTEL_PROFILE_URL")
    return HttpProfileProvider(url) if url else None


def resolve_profile(provider, requests, tag_id, selected_request_ids):
    """返回可公开的聚合信息，以及用于当前和环比统计的匹配请求集合。"""
    guests = {r["guest"] for r in requests if r["id"] in selected_request_ids and r["guest"]}
    result = dict(status="unavailable", reason="画像数据暂不可用", tags=[], coverage=None,
                  matched_guests=0, total_guests=len(guests), group_guests=None)
    if provider is None:
        return result, None

    try:
        catalog = provider.catalog()
        tags = [{key: tag[key] for key in ("id", "label", "dimension", "scope", "definition",
                                           "version", "behavior_derived")} for tag in catalog["tags"]]
        tag_by_id = {tag["id"]: tag for tag in tags}
        if len(tag_by_id) != len(tags) or any(t["scope"] not in ("guest", "stay") for t in tags):
            raise ValueError("invalid tag catalog")
        result["tags"] = tags
        if catalog.get("supports_as_of") is not True:
            result.update(status="no_history", reason="画像服务仅提供当前快照，暂不能用于历史对比")
            return result, None
        if tag_id and tag_id not in tag_by_id:
            result["reason"] = "所选画像标签不在当前目录中"
            return result, None

        matched_requests, profiled_guests, group_guests = set(), set(), set()
        missing_history = False
        queries = [dict(request_id=r["id"], guest_id=r["guest"], stay_id=r["stay"], as_of=r["at"])
                   for r in requests if r["at"] and r["guest"]]
        for offset in range(0, len(queries), 200):
            batch = queries[offset:offset + 200]
            pending = {q["request_id"]: q for q in batch}
            for match in provider.match(batch):
                q = pending.pop(match["request_id"])
                current = q["request_id"] in selected_request_ids
                if match["status"] == "no_history":
                    missing_history |= current
                    continue
                if match["status"] == "no_profile":
                    continue
                if match["status"] != "matched":
                    raise ValueError("invalid or incomplete match")
                if current:
                    profiled_guests.add(q["guest_id"])
                for label in match["tags"]:
                    tag = tag_by_id[label["id"]]
                    if tag["scope"] == "stay" and label.get("stay_id") != q["stay_id"]:
                        continue
                    if not label.get("version") or datetime.fromisoformat(label["effective_at"]) > datetime.fromisoformat(q["as_of"]):
                        continue
                    if tag_id == label["id"]:
                        matched_requests.add(q["request_id"])
                        if current:
                            group_guests.add(q["guest_id"])
            if pending:
                raise ValueError("partial profile batch")

        if missing_history and not profiled_guests:
            result.update(status="no_history", reason="当前周期缺少可匹配的历史画像")
            return result, None
        result.update(status="available", reason="", matched_guests=len(profiled_guests),
                      coverage=round(100 * len(profiled_guests) / len(guests), 2) if guests else None,
                      group_guests=len(group_guests) if tag_id else None)
        return result, matched_requests if tag_id else None
    except (URLError, OSError, KeyError, TypeError, ValueError):
        logger.warning("画像服务未返回可用的时点匹配，已保留全店统计")
        return result, None
