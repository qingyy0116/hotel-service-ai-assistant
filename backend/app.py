"""FastAPI 启动入口。仓库根目录 `app.py` 转发本模块，验收脚本可 `import app`。"""
from __future__ import annotations

import argparse
import asyncio
import os
import socket
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

import uvicorn
from backend import auth
from backend.accounts import actors_from_db, import_users
from backend.api import create_app
from backend.config import (
    DEFAULT_CONFIG_PATH,
    apply_cli,
    asr_api_key,
    load_dotenv_file,
    load_settings,
)
from backend.db import initialize  # noqa: F401 — 验收脚本 app.initialize(...)
from backend.history import import_history, visible_ticket
from backend.pack_source import resolve_default_pack, validate_pack
from backend.request_parser import RULE_PARSER
from backend.service.bills import seed_bill_items
from backend.service.constants import DEPT, EVENT_NAMES, PARAM_NAMES, ROOT, STATUS
from backend.service.pack import load_cards, load_pack
from backend.service.presentation import record
from backend.service.requests import claimed_rooms, resolve_room, saved_reply, submit, validate_request
from backend.service.runtime import Runtime
from backend.service.tickets import dispatch_again, expire, transition

__all__ = [
    "ROOT",
    "STATUS",
    "DEPT",
    "PARAM_NAMES",
    "EVENT_NAMES",
    "load_pack",
    "load_cards",
    "submit",
    "transition",
    "dispatch_again",
    "expire",
    "validate_request",
    "saved_reply",
    "claimed_rooms",
    "resolve_room",
    "record",
    "initialize",
    "import_history",
    "visible_ticket",
    "Desk",
    "HotelServer",
    "ThreadingHTTPServer",
]


class Desk:
    """兼容旧 HTTP 测试。"""


class HotelServer:
    request_parser = RULE_PARSER

    def __init__(self, address: tuple[str, int], RequestHandlerClass: type | None = None):
        self._host, port = address
        self.sessions: dict[str, str] = {}
        self.pack = None
        self.db = None
        self.asr = None
        self.asr_max_bytes = None
        self.allowed_origins = None
        self.server_port = port
        if port == 0:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self._host, 0))
            self.server_port = sock.getsockname()[1]
            sock.close()
        self._port = self.server_port
        self._uvicorn: Any = None
        self.last_scan = 0
        self.session_ttl = 12 * 3600
        self.strict_origin = False
        self.demo_mode = False

    def _runtime_state(self) -> Runtime:
        return Runtime(
            sessions=self.sessions,
            pack=self.pack,
            pack_path=getattr(self, "pack_path", None),
            db=self.db,
            request_parser=getattr(self, "request_parser", RULE_PARSER),
            asr=getattr(self, "asr", None),
            asr_max_bytes=getattr(self, "asr_max_bytes", None),
            allowed_origins=getattr(self, "allowed_origins", None),
            last_scan=self.last_scan,
            listen_port=self.server_port,
            session_ttl=self.session_ttl,
            strict_origin=self.strict_origin,
            demo_mode=self.demo_mode,
        )

    def serve_forever(self) -> None:
        runtime = self._runtime_state()
        application = create_app(runtime)
        config = uvicorn.Config(
            application,
            host=self._host,
            port=self._port,
            log_level=getattr(self, "log_level", "info"),
            access_log=bool(getattr(self, "access_log", True)),
        )
        server = uvicorn.Server(config)
        self._uvicorn = server
        asyncio.run(server.serve())

    def shutdown(self) -> None:
        if self._uvicorn:
            self._uvicorn.should_exit = True

    def __enter__(self) -> HotelServer:
        return self

    def __exit__(self, *exc: object) -> None:
        self.shutdown()


ThreadingHTTPServer = HotelServer


def build_asr_engine(settings: dict, report=print):
    """按配置构建语音识别引擎：默认远程，失败自动回退本地。"""
    asr = settings["asr"]
    remote_cfg = asr.get("remote") or {}
    engine = (asr.get("engine") or "remote").lower()
    provider = asr.get("provider") or "cpu"
    threads = int(asr.get("threads") or 4)
    local = asr.get("local_model")
    local_ok = bool(local) and Path(local).is_dir()
    decode_kwargs = {
        "provider": provider,
        "num_threads": threads,
        "max_total_len": int(asr.get("max_total_len") or 512),
        "max_new_tokens": int(asr.get("max_new_tokens") or 256),
    }

    if engine == "local":
        if not local_ok:
            raise RuntimeError(
                "本地语音识别需要有效的模型目录（--asr-model 或 config.yaml 的 asr.local_model）"
            )
        from backend.asr import Qwen3Asr

        report(f"已启用本地语音识别（Qwen3-ASR，provider={provider}，线程={threads}）")
        return Qwen3Asr(Path(local), **decode_kwargs)

    key = asr_api_key(settings)
    if key:
        from backend.asr import FallbackAsr, Qwen3Asr, RemoteQwen3Asr

        remote = RemoteQwen3Asr(
            key,
            url=remote_cfg.get("url") or "https://api.siliconflow.cn/v1/audio/transcriptions",
            model=remote_cfg.get("model") or "Qwen/Qwen3-ASR-1.7B",
            timeout=float(remote_cfg.get("timeout") or 60),
        )
        if local_ok:
            report(f"已启用远程语音识别（{remote.model}），本地模型作为回退")
            local_engine = Qwen3Asr(Path(local), **decode_kwargs)
            return FallbackAsr(remote, local_engine)
        report(f"已启用远程语音识别（{remote.model}，无本地回退）")
        return remote

    if local_ok:
        from backend.asr import Qwen3Asr

        key_env = remote_cfg.get("api_key_env") or "SILICONFLOW_API_KEY"
        report(f"未配置 {key_env}，改用本地语音识别（provider={provider}）")
        return Qwen3Asr(Path(local), **decode_kwargs)

    report("未配置语音识别 API Key 与本地模型，语音识别未启用")
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH, help="YAML 配置文件（默认 config.yaml）")
    parser.add_argument("--pack", type=Path, default=None, help="数据包 ZIP 或解压目录，默认在仓库上一级查找")
    parser.add_argument("--db", type=Path, default=None, help="SQLite 数据库路径（默认 config.yaml）")
    parser.add_argument("--host", default=None, help="监听地址（默认 config.yaml 的 app.host）")
    parser.add_argument("--port", type=int, default=None, help="监听端口（默认 config.yaml）")
    parser.add_argument(
        "--allowed-origin",
        action="append",
        default=None,
        dest="allowed_origin",
        help="允许的 Origin，可重复传入；不传则按端口自动生成",
    )
    jev = parser.add_mutually_exclusive_group()
    jev.add_argument("--jev-model", type=Path, help="启用本地 JEV，指定权重目录")
    jev.add_argument("--jev-api", action="store_true", help="使用 .env 配置的远程 JEV")
    jev.add_argument("--rules-only", action="store_true", help="仅使用规则，不消耗远程额度")
    parser.add_argument("--asr-model", type=Path, default=None, help="本地 ASR 模型目录；远程模式下作为回退")
    parser.add_argument(
        "--asr-engine",
        choices=("remote", "local"),
        default=None,
        help="语音识别引擎；remote 失败自动回退本地（默认 config.yaml）",
    )
    parser.add_argument(
        "--asr-provider",
        choices=("cpu", "cuda"),
        default=None,
        help="本地推理后端；cuda 需 CUDA 版 sherpa-onnx，失败自动回退 CPU",
    )
    parser.add_argument("--asr-threads", type=int, default=None, help="本地识别线程数")
    parser.add_argument(
        "--asr-warmup",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="启动后后台预热本地模型（默认开启）",
    )
    parser.add_argument("--asr-api-key-env", default=None, help="读取密钥的环境变量名")
    parser.add_argument("--asr-remote-url", default=None, help="远程识别接口地址")
    parser.add_argument("--asr-remote-model", default=None, help="远程识别模型名")
    parser.add_argument("--asr-remote-timeout", type=int, default=None, help="远程识别超时（秒）")
    parser.add_argument("--asr-max-upload-mb", type=int, default=None, help="ASR 上传大小上限（MB）")
    parser.add_argument("--asr-max-total-len", type=int, default=None, help="本地识别最大序列长度")
    parser.add_argument("--asr-max-new-tokens", type=int, default=None, help="本地识别最大生成 token 数")
    parser.add_argument(
        "--quiet",
        action="store_true",
        default=None,
        help="关闭 HTTP 访问日志（验收脚本等自动化场景）",
    )
    parser.add_argument(
        "--demo-mode",
        action="store_true",
        default=False,
        help="仅本地验收：重新开放免密身份切换（生产严禁开启）",
    )
    options = parser.parse_args()

    load_dotenv_file()
    settings = apply_cli(load_settings(options.config), options)
    app_cfg = settings["app"]
    asr_cfg = settings["asr"]
    quiet = bool(app_cfg.get("quiet"))

    pack_value = (
        app_cfg.get("pack")
        or os.environ.get("HOTEL_PACK")
        or os.environ.get("HOTEL_PACK_DIR")
    )
    pack = Path(pack_value).expanduser() if pack_value else resolve_default_pack(ROOT)
    if not pack.exists():
        raise FileNotFoundError(f"数据包不存在：{pack}")
    validate_pack(pack)

    db = Path(os.environ.get("HOTEL_DB") or app_cfg["db"]).expanduser()
    db.parent.mkdir(parents=True, exist_ok=True)
    host = app_cfg.get("host") or "127.0.0.1"
    port = int(app_cfg["port"])
    with closing(sqlite3.connect(db)) as connection:
        connection.row_factory = sqlite3.Row
        initialize(connection)
        auth.initialize_auth(connection)
        import_users(connection, pack)
        import_history(connection, pack)
        seed_bill_items(connection, pack)
        connection.commit()
        actors = actors_from_db(connection)
        credentials = auth.init_accounts(connection, actors)
    cards = load_cards(pack)
    server = HotelServer((host, port), Desk)
    server.pack, server.sessions, server.db = (actors, cards), {}, db
    server.pack_path = pack
    server.access_log = not quiet
    server.log_level = "warning" if quiet else "info"
    origins = app_cfg.get("allowed_origins")
    if origins:
        server.allowed_origins = set(origins) | {None}
        server.strict_origin = True
    server.session_ttl = float(os.environ.get("HOTEL_SESSION_TTL", 12 * 3600))
    server.demo_mode = bool(options.demo_mode or os.environ.get("HOTEL_DEMO_MODE") == "1")
    if credentials["file"]:
        print(f"初始登录凭据已写入：{credentials['file']}（新账号 {credentials['created']} 个，权限 600）", flush=True)
    if server.demo_mode:
        print("警告：--demo-mode 已开启，免密身份切换可用，切勿在生产使用！", flush=True)
    server.asr_max_bytes = int(asr_cfg.get("max_upload_mb") or 15) * 1024 * 1024
    if options.rules_only or options.jev_api:
        settings["jev"]["model"] = None
    if settings["jev"]["model"]:
        from backend.jev.parser import LocalJevParser

        print("正在加载本地 JEV 模型…", flush=True)
        server.request_parser = LocalJevParser(Path(settings["jev"]["model"]))
    try:
        server.asr = build_asr_engine(settings)
    except RuntimeError as exc:
        parser.error(str(exc))
    if server.asr is not None and asr_cfg.get("warmup", True):

        def _warm_asr() -> None:
            try:
                used = server.asr.warmup()
                print(f"ASR 预热完成（{used}）", flush=True)
            except Exception as exc:  # noqa: BLE001 - 预热失败不应影响服务启动
                print(f"ASR 预热失败：{exc}", flush=True)

        threading.Thread(target=_warm_asr, daemon=True).start()
    parser_name = "本地 JEV" if settings["jev"]["model"] else "规则"
    if not settings["jev"]["model"] and not options.rules_only:
        from backend.config import load_jev_settings
        from backend.jev.remote import RemoteJevParser
        credentials = load_jev_settings()
        if options.jev_api or credentials.jev_api_key:
            try:
                server.request_parser = RemoteJevParser(credentials)
            except ValueError as exc:
                parser.error(str(exc))
            parser_name = "远程 JEV"
    print(f"酒店服务工作台 http://{host}:{server.server_port}（{parser_name}解析）", flush=True)
    thread = threading.Thread(target=server.serve_forever, daemon=False)
    thread.start()
    try:
        thread.join()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
