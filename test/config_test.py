"""配置加载与优先级测试：YAML + CLI 覆盖。

    python -m test.config_test
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace

import yaml
from starlette.exceptions import HTTPException
from starlette.requests import Request

from backend.config import apply_cli, load_settings
from backend.service.constants import ROOT
from backend.service.runtime import Runtime, check_origin


def cli_options(**overrides) -> SimpleNamespace:
    values = {
        "pack": None, "db": None, "host": None, "port": None, "quiet": None,
        "allowed_origin": None, "jev_model": None,
        "asr_model": None, "asr_engine": None, "asr_provider": None,
        "asr_threads": None, "asr_warmup": None, "asr_api_key_env": None,
        "asr_remote_url": None, "asr_remote_model": None, "asr_remote_timeout": None,
        "asr_max_upload_mb": None, "asr_max_total_len": None, "asr_max_new_tokens": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def write_config(tmp: str, data: dict) -> Path:
    path = Path(tmp) / "config.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def run() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        # 缺失配置文件 → 使用内置默认。
        settings = load_settings(Path(tmp) / "missing.yaml")
        assert settings["app"]["port"] == 8765
        assert settings["app"]["host"] == "127.0.0.1"
        assert settings["app"]["allowed_origins"] is None
        assert settings["asr"]["engine"] == "remote"
        assert settings["asr"]["max_upload_mb"] == 15
        assert settings["asr"]["remote"]["model"] == "Qwen/Qwen3-ASR-1.7B"

        # YAML 覆盖部分字段，其余默认保留。
        path = write_config(tmp, {
            "app": {"port": 9001},
            "asr": {"engine": "local", "threads": 8},
        })
        settings = load_settings(path)
        assert settings["app"]["port"] == 9001
        assert settings["asr"]["engine"] == "local"
        assert settings["asr"]["threads"] == 8
        assert settings["asr"]["remote"]["url"].startswith("https://api.siliconflow.cn")
        assert settings["asr"]["warmup"] is True

        # CLI 覆盖 YAML。
        settings = apply_cli(settings, cli_options(port=9002, asr_threads=2))
        assert settings["app"]["port"] == 9002
        assert settings["asr"]["threads"] == 2
        assert settings["asr"]["engine"] == "local"  # 未传的保持 YAML 值

        # 相对路径按仓库根解析。
        settings = apply_cli(
            load_settings(Path(tmp) / "missing.yaml"),
            cli_options(db="data/app.sqlite3", asr_model="../models/x"),
        )
        assert settings["app"]["db"] == (ROOT / "data/app.sqlite3").resolve()
        assert settings["asr"]["local_model"] == (ROOT / "../models/x").resolve()

        # 部署参数可被 CLI 覆盖。
        settings = apply_cli(
            load_settings(Path(tmp) / "missing.yaml"),
            cli_options(
                host="0.0.0.0",
                allowed_origin=["https://a.example", "https://b.example"],
                asr_max_upload_mb=5,
                asr_max_total_len=128,
                asr_max_new_tokens=64,
            ),
        )
        assert settings["app"]["host"] == "0.0.0.0"
        assert settings["app"]["allowed_origins"] == ["https://a.example", "https://b.example"]
        assert settings["asr"]["max_upload_mb"] == 5
        assert settings["asr"]["max_total_len"] == 128
        assert settings["asr"]["max_new_tokens"] == 64

        # 配置的 Origin 白名单生效，未列出的来源被拒。
        def make_request(origin):
            headers = [(b"origin", origin.encode())] if origin else []
            return Request({"type": "http", "method": "POST", "headers": headers,
                            "path": "/", "query_string": b""})

        runtime = Runtime(
            sessions={},
            allowed_origins={"https://a.example", None},
            listen_port=8765,
        )
        check_origin(make_request("https://a.example"), runtime)
        try:
            check_origin(make_request("https://evil.example"), runtime)
        except HTTPException as exc:
            assert exc.status_code == 403
        else:
            raise AssertionError("未配置的来源应被拒绝")

        # 远程参数可被 CLI 覆盖。
        settings = apply_cli(
            load_settings(Path(tmp) / "missing.yaml"),
            cli_options(
                asr_api_key_env="MY_KEY",
                asr_remote_url="http://127.0.0.1:9999/asr",
                asr_remote_model="custom/model",
                asr_remote_timeout=15,
            ),
        )
        remote = settings["asr"]["remote"]
        assert remote["api_key_env"] == "MY_KEY"
        assert remote["url"] == "http://127.0.0.1:9999/asr"
        assert remote["model"] == "custom/model"
        assert remote["timeout"] == 15

    print("config test passed")


if __name__ == "__main__":
    run()
