"""HTTP 测试客户端：仅使用 `/api/v1` JSON 接口。"""
from __future__ import annotations

import http.cookiejar
import json
from urllib import parse, request
from urllib.error import HTTPError

OK = (200,)
DENIED = (401, 403, 409)


class DeskSession:
    def __init__(self, base: str, *, cookie: str | None = None):
        self.base = base.rstrip("/")
        self._jar = http.cookiejar.CookieJar()
        self._opener = request.build_opener(
            request.ProxyHandler({}),
            request.HTTPCookieProcessor(self._jar),
        )
        if cookie:
            self._opener.addheaders = [("Cookie", cookie)]

    def call(
        self,
        method: str,
        path: str,
        *,
        form: dict | None = None,
        json_body: dict | None = None,
    ) -> tuple[int, str]:
        headers: dict[str, str] = {}
        data = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif form is not None:
            data = parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = request.Request(f"{self.base}{path}", data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=30) as resp:
                return resp.status, resp.read().decode()
        except HTTPError as exc:
            return exc.code, exc.read().decode()

    def login(self, actor: str) -> DeskSession:
        code, body = self.call("POST", "/api/v1/session", json_body={"actor": actor})
        assert code == 200, (actor, code, body)
        data = json.loads(body)
        assert data.get("actor", {}).get("id") == actor, body
        return self

    def desk_json(self) -> dict:
        code, body = self.call("GET", "/api/v1/desk")
        assert code == 200, (code, body)
        return json.loads(body)

    def desk_ticket_ids(self) -> list[str]:
        try:
            return [t["id"] for t in self.desk_json().get("tickets", [])]
        except AssertionError:
            return []

    def desk_blob(self) -> str:
        code, body = self.call("GET", "/api/v1/desk")
        return body if code == 200 else ""

    def post_request(self, key: str, message: str) -> tuple[int, str]:
        return self.call("POST", "/api/v1/requests", json_body={"key": key, "message": message})

    def post_action(self, ticket: str, action: str, note: str = "") -> tuple[int, str]:
        path = f"/api/v1/tickets/{parse.quote(ticket, safe='')}/actions"
        return self.call("POST", path, json_body={"action": action, "note": note})

    def post_reassign(self, ticket: str, dept: str, note: str) -> tuple[int, str]:
        path = f"/api/v1/tickets/{parse.quote(ticket, safe='')}/reassign"
        return self.call("POST", path, json_body={"dept": dept, "note": note})

    def get_ticket(self, ticket: str) -> tuple[int, str]:
        path = f"/api/v1/tickets/{parse.quote(ticket, safe='')}"
        return self.call("GET", path)