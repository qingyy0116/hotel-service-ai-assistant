"""语音识别的轻量异常类型，供 API 层映射状态码而不引入重型依赖。"""
from __future__ import annotations


class AsrUnavailable(RuntimeError):
    """远程语音识别服务不可用（网络、超时、鉴权或 5xx）。"""
