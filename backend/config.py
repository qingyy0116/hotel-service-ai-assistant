"""应用配置：config.yaml（非密钥）+ .env（密钥）+ 内置默认，CLI 覆盖。

优先级：命令行参数 > config.yaml > 内置默认。
.env 只用来填充环境变量（密钥），不覆盖已存在的环境变量。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import copy
import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values

from backend.service.constants import ROOT

DEFAULT_CONFIG_PATH = ROOT / "config.yaml"
DEFAULT_ENV_PATH = ROOT / ".env"

DEFAULTS: dict[str, Any] = {
    "app": {
        "pack": None,
        "db": "hotel.sqlite3",
        "host": "127.0.0.1",
        "port": 8765,
        "quiet": False,
        "allowed_origins": None,
    },
    "jev": {"model": None},
    "asr": {
        "engine": "remote",
        "local_model": None,
        "provider": "cpu",
        "threads": 4,
        "warmup": True,
        "max_upload_mb": 15,
        "max_total_len": 512,
        "max_new_tokens": 256,
        "remote": {
            "url": "https://api.siliconflow.cn/v1/audio/transcriptions",
            "model": "Qwen/Qwen3-ASR-1.7B",
            "timeout": 60,
            "api_key_env": "SPEECH_API_KEY",
        },
    },
}


def resolve_path(value: Any) -> Any:
    """相对路径按仓库根目录解析；None 原样返回。"""
    if value in (None, ""):
        return None
    path = Path(value)
    return path if path.is_absolute() else (ROOT / path).resolve()


def merge(base: dict, override: dict | None) -> dict:
    """深合并；override 中的 None 不覆盖已有值。"""
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        elif value is not None:
            result[key] = value
    return result


def load_dotenv_file(path: Path | None = None) -> None:
    path = path or DEFAULT_ENV_PATH
    if not path.is_file():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(path, override=False)
    except ImportError:  # 未安装 python-dotenv 时的简单回退
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_settings(path: Path | None = None) -> dict:
    path = path or DEFAULT_CONFIG_PATH
    raw: dict = {}
    if path.is_file():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            raw = loaded
    settings = merge(DEFAULTS, raw)
    app = settings["app"]
    app["db"] = resolve_path(app.get("db") or DEFAULTS["app"]["db"])
    app["pack"] = resolve_path(app.get("pack"))
    settings["jev"]["model"] = resolve_path(settings["jev"].get("model"))
    settings["asr"]["local_model"] = resolve_path(settings["asr"].get("local_model"))
    return settings


def apply_cli(settings: dict, options: Any) -> dict:
    """命令行显式参数覆盖配置；None 表示未传。"""
    app = settings["app"]
    asr = settings["asr"]
    if getattr(options, "pack", None) is not None:
        app["pack"] = resolve_path(options.pack)
    if getattr(options, "db", None) is not None:
        app["db"] = resolve_path(options.db)
    if getattr(options, "host", None) is not None:
        app["host"] = options.host
    if getattr(options, "port", None) is not None:
        app["port"] = int(options.port)
    if getattr(options, "allowed_origin", None):
        app["allowed_origins"] = list(options.allowed_origin)
    if getattr(options, "quiet", None) is not None:
        app["quiet"] = bool(options.quiet)
    if getattr(options, "jev_model", None) is not None:
        settings["jev"]["model"] = resolve_path(options.jev_model)
    if getattr(options, "asr_model", None) is not None:
        asr["local_model"] = resolve_path(options.asr_model)
    if getattr(options, "asr_engine", None) is not None:
        asr["engine"] = options.asr_engine
    if getattr(options, "asr_provider", None) is not None:
        asr["provider"] = options.asr_provider
    if getattr(options, "asr_threads", None) is not None:
        asr["threads"] = int(options.asr_threads)
    if getattr(options, "asr_warmup", None) is not None:
        asr["warmup"] = bool(options.asr_warmup)
    if getattr(options, "asr_max_upload_mb", None) is not None:
        asr["max_upload_mb"] = int(options.asr_max_upload_mb)
    if getattr(options, "asr_max_total_len", None) is not None:
        asr["max_total_len"] = int(options.asr_max_total_len)
    if getattr(options, "asr_max_new_tokens", None) is not None:
        asr["max_new_tokens"] = int(options.asr_max_new_tokens)
    remote = asr["remote"]
    if getattr(options, "asr_api_key_env", None) is not None:
        remote["api_key_env"] = options.asr_api_key_env
    if getattr(options, "asr_remote_url", None) is not None:
        remote["url"] = options.asr_remote_url
    if getattr(options, "asr_remote_model", None) is not None:
        remote["model"] = options.asr_remote_model
    if getattr(options, "asr_remote_timeout", None) is not None:
        remote["timeout"] = int(options.asr_remote_timeout)
    return settings


def asr_api_key(settings: dict) -> str | None:
    name = settings["asr"]["remote"].get("api_key_env") or "SPEECH_API_KEY"
    value = os.environ.get(name, "").strip()
    if not value and name == "SPEECH_API_KEY":
        value = os.environ.get("SILICONFLOW_API_KEY", "").strip()
    return value or None

ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


@dataclass(frozen=True)
class Settings:
    jev_base_url: str
    jev_model: str
    jev_api_key: str = field(repr=False)
    speech_api_key: str = field(repr=False)


def load_jev_settings():
    values = {**dotenv_values(ENV_PATH, encoding="utf-8-sig", interpolate=False), **os.environ}
    return Settings(*(str(values.get(key) or "").strip() for key in
                      ("JEV_API_BASE_URL", "JEV_MODEL", "JEV_API_KEY", "SPEECH_API_KEY")))
