"""TypeSafe System One HTTP transport. Each call sends a single POST."""
import json
from http.client import HTTPException
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from backend.jev.parser import LocalJevParser
from threading import Lock


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class RemoteJevParser(LocalJevParser):
    def __init__(self, settings):
        url = urlsplit(settings.jev_base_url)
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or url.path.strip("/") or url.query or url.fragment):
            raise ValueError("JEV_API_BASE_URL 需填写 HTTPS 基础地址，不含 /v1")
        if not settings.jev_model or not settings.jev_api_key:
            raise ValueError("请在 .env 中填写 JEV_MODEL 和 JEV_API_KEY")
        self.settings = settings
        self.lock = Lock()
        self.opener = build_opener(NoRedirect())

    def _call(self, text, questions):
        payload = dict(model=self.settings.jev_model, state=text, questions=questions)
        request = Request(self.settings.jev_base_url.rstrip("/") + "/v1/systemone",
                          data=json.dumps(payload, ensure_ascii=False).encode(),
                          headers={"Authorization": "Bearer " + self.settings.jev_api_key,
                                   "Content-Type": "application/json", "Idempotency-Key": uuid4().hex})
        try:
            with self.opener.open(request, timeout=15) as response:
                result = json.load(response)
        except (HTTPException, OSError) as exc:
            raise RuntimeError("JEV API 请求失败") from exc
        if not isinstance(result, dict) or not isinstance(result.get("answers"), dict):
            raise ValueError("JEV API 未返回有效答案")
        return result

    def decide(self, text, questions):
        return self._call(text, questions)["answers"]

    def decide_report(self, text, questions):
        result = self._call(text, questions)
        return result.get("model") or self.settings.jev_model, result["answers"]
