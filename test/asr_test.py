"""ASR HTTP 测试：不加载真实模型，用假引擎验证接口链路。

    python -m test.asr_test
"""
from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import threading
import uuid
import wave
from contextlib import closing
from pathlib import Path
from urllib import request
from urllib.error import HTTPError

import requests

import app
from backend.asr import FallbackAsr, RemoteQwen3Asr, decode_wav
from backend.asr_errors import AsrUnavailable
from backend.pack_source import resolve_default_pack

ACTOR = "G241"


class FakeAsr:
    """校验 WAV 后返回固定文本，避免测试依赖 sherpa-onnx 与模型权重。"""

    def transcribe(self, data: bytes) -> str:
        decode_wav(data)
        return "测试语音"


def make_wav(seconds: float = 0.2, rate: int = 16000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * int(rate * seconds))
    return buffer.getvalue()


def open_server(asr, max_bytes=None):
    tmp = tempfile.TemporaryDirectory()
    server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Desk)
    server.db = Path(tmp.name) / "asr.sqlite3"
    with closing(sqlite3.connect(server.db)) as connection:
        app.initialize(connection)
    server.sessions = {}
    server.pack = app.load_pack(resolve_default_pack(app.ROOT))
    server.asr = asr
    if max_bytes is not None:
        server.asr_max_bytes = max_bytes
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return tmp, server


def login(opener: request.OpenerDirector, base: str) -> str:
    data = json.dumps({"actor": ACTOR}).encode()
    req = request.Request(
        f"{base}/api/v1/session",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(req, timeout=30) as resp:
        return json.loads(resp.read().decode())["token"]


def post_multipart(
    opener: request.OpenerDirector,
    url: str,
    data: bytes,
    *,
    token: str | None = None,
    filename: str = "speech.wav",
) -> tuple[int, str]:
    boundary = "----asr" + uuid.uuid4().hex
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: audio/wav\r\n\r\n"
    ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    if token:
        headers["X-Session-Token"] = token
    req = request.Request(url, data=body, headers=headers, method="POST")
    try:
        with opener.open(req, timeout=30) as resp:
            return resp.status, resp.read().decode()
    except HTTPError as exc:
        return exc.code, exc.read().decode()


class FakeResponse:
    def __init__(self, status_code: int = 200, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def with_fake_post(behaviour, action):
    original = requests.post
    requests.post = behaviour
    try:
        return action()
    finally:
        requests.post = original


def check_remote_contract() -> None:
    captured: dict = {}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return FakeResponse(200, {"text": "远程文本"})

    engine = RemoteQwen3Asr(
        "sk-test", "https://example.test/asr", model="custom/model", timeout=12
    )
    text = with_fake_post(fake_post, lambda: engine.transcribe(make_wav()))
    assert text == "远程文本", text
    assert captured["url"] == "https://example.test/asr"
    assert captured["headers"] == {"Authorization": "Bearer sk-test"}
    assert captured["data"] == {"model": "custom/model"}
    assert captured["files"]["file"][0] == "speech.wav"
    assert captured["timeout"] == 12

    # 兼容 result 字段。
    text = with_fake_post(
        lambda url, **kwargs: FakeResponse(200, {"result": "另一种"}),
        lambda: engine.transcribe(make_wav()),
    )
    assert text == "另一种", text


def expect_unavailable(engine, behaviour) -> None:
    try:
        with_fake_post(behaviour, lambda: engine.transcribe(make_wav()))
    except AsrUnavailable:
        return
    raise AssertionError("应抛出 AsrUnavailable")


def check_remote_errors() -> None:
    engine = RemoteQwen3Asr("sk-test", "https://example.test/asr")
    expect_unavailable(engine, lambda url, **kwargs: FakeResponse(401, {}))
    expect_unavailable(engine, lambda url, **kwargs: FakeResponse(503, {}))

    def boom(url, **kwargs):
        raise requests.ConnectionError("boom")

    expect_unavailable(engine, boom)

    # 坏音频在本地拒绝，不发起请求。
    def should_not_call(url, **kwargs):
        raise AssertionError("坏音频不应发起远程请求")

    try:
        with_fake_post(should_not_call, lambda: engine.transcribe(b"not a wav"))
    except ValueError:
        pass
    else:
        raise AssertionError("坏音频应抛出 ValueError")


def check_fallback() -> None:
    class BoomAsr:
        def transcribe(self, data):
            raise AsrUnavailable("down")

        def warmup(self):
            return "remote"

    class LocalAsr:
        def __init__(self):
            self.calls = 0

        def transcribe(self, data):
            self.calls += 1
            return "本地结果"

        def warmup(self):
            return "cpu"

    local = LocalAsr()
    fallback = FallbackAsr(BoomAsr(), local)
    assert fallback.transcribe(make_wav()) == "本地结果"
    assert local.calls == 1
    assert fallback.warmup() == "remote+local(cpu)"

    class BadAudio:
        def transcribe(self, data):
            raise ValueError("没有识别到语音内容")

    local2 = LocalAsr()
    try:
        FallbackAsr(BadAudio(), local2).transcribe(make_wav())
    except ValueError:
        pass
    else:
        raise AssertionError("ValueError 应原样抛出")
    assert local2.calls == 0, "音频错误不应回退本地"


def run() -> None:
    opener = request.build_opener(request.ProxyHandler({}))

    # 未配置 ASR：登录后仍返回 503（前端提示“语音识别暂未启用”）。
    tmp, server = open_server(None)
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        code, _ = post_multipart(opener, f"{base}/api/v1/asr", make_wav())
        assert code == 401, code
        token = login(opener, base)
        code, _ = post_multipart(opener, f"{base}/api/v1/asr", make_wav(), token=token)
        assert code == 503, code
    finally:
        server.shutdown()
        tmp.cleanup()

    # 配置假引擎：合法 WAV 返回文本；非法 WAV 返回 400。
    tmp, server = open_server(FakeAsr())
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        token = login(opener, base)
        code, body = post_multipart(opener, f"{base}/api/v1/asr", make_wav(), token=token)
        assert code == 200, (code, body)
        assert json.loads(body)["text"] == "测试语音", body

        code, _ = post_multipart(opener, f"{base}/api/v1/asr", b"not a wav", token=token)
        assert code == 400, code
    finally:
        server.shutdown()
        tmp.cleanup()

    # 上传上限可配置：超过上限返回 413。
    tmp, server = open_server(FakeAsr(), max_bytes=16)
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        token = login(opener, base)
        code, _ = post_multipart(opener, f"{base}/api/v1/asr", make_wav(), token=token)
        assert code == 413, code
    finally:
        server.shutdown()
        tmp.cleanup()

    # 远程服务不可用：接口返回 502。
    class UnavailableAsr:
        def transcribe(self, data):
            raise AsrUnavailable("down")

    tmp, server = open_server(UnavailableAsr())
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        token = login(opener, base)
        code, _ = post_multipart(opener, f"{base}/api/v1/asr", make_wav(), token=token)
        assert code == 502, code
    finally:
        server.shutdown()
        tmp.cleanup()

    check_remote_contract()
    check_remote_errors()
    check_fallback()

    # decode_wav 单元校验。
    rate, samples = decode_wav(make_wav())
    assert rate == 16000 and samples.shape == (3200,), (rate, samples.shape)
    try:
        decode_wav(b"not a wav")
        raise AssertionError("非法 WAV 应抛出 ValueError")
    except ValueError:
        pass

    print("ASR HTTP test passed")


if __name__ == "__main__":
    run()
