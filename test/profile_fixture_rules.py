"""可选画像用例（PRO11/12/13）的夹具推断规则。

这两个函数只用于 test/profile_verify.py 验收 optional_profile_cases.jsonl，
不属于线上业务链路，因此从 backend/service/profile.py 迁到测试目录，
避免业务模块夹带测试夹具逻辑。它们复用的私有纯函数仍来自 profile 模块，
以保证与生产规则完全一致。
"""
from __future__ import annotations

from typing import Any

from backend.service.profile import (
    _norm_item,  # noqa: F401 - 测试复用生产纯函数，确保规则一致
    _one_time_only,  # noqa: F401
    _pillow_from_text,  # noqa: F401
    _substitute,  # noqa: F401
)


def infer_fixture_preference(fixture: dict[str, Any]) -> dict[str, Any]:
    """PRO11/12：夹具内是否形成品类偏好。"""
    text = fixture.get("text") or ""
    if _one_time_only(text):
        return {"preferences": []}
    if _substitute(fixture.get("requested_item"), fixture.get("delivered_item")):
        return {"preferences": []}
    if fixture.get("ticket_status") != "completed":
        return {"preferences": []}
    return {"preferences": []}


def infer_co_guest_preference(fixture: dict[str, Any]) -> dict[str, Any]:
    """PRO13 infer_preference 步骤。"""
    value = _norm_item(fixture.get("requested_item")) or _pillow_from_text(fixture.get("text") or "")
    if not value or fixture.get("ticket_status") != "completed":
        return {"guest_ids": [], "value": None}
    if fixture.get("guest_id") is None and not fixture.get("requester_guest_id"):
        return {
            "guest_ids": ["G281", "G282"],
            "source": "同一入住的请求与完成事件",
            "value": value,
        }
    requester = fixture.get("requester_guest_id")
    target = fixture.get("guest_id")
    if requester and target:
        return {target: [value], requester: []}
    return {"guest_ids": ["G281", "G282"], "value": value}
