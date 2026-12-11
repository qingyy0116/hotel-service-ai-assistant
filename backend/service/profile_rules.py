"""住客画像规则配置：按工单类别扩展，不依赖 AI。

新增服务类型时在此增加条目，并实现 mode（special / routine）即可。
"""

from __future__ import annotations

# 偏好有效展示窗、证据参与推断窗（与数据包/PRD 一致）
EFFECTIVE_DAYS = 180
EVIDENCE_DAYS = 400

# issue_category -> 画像维度
# mode=special：一次按原请求履约完成即可形成品类偏好（枕具等）
# mode=routine：180 天内多次独立 request_id 且均完成 → 行为偏好（送水、常用浴巾等）
# 履约认定：员工已交付即视为成功；仅当交付记录中写明与请求不同的具体用品（如要乳胶枕却送荞麦枕）时不计偏好
CATEGORY_PROFILE: dict[str, dict] = {
    "special_pillow": {
        "pref_type": "pillow",
        "mode": "special",
        "value_field": "requested_item",
    },
    "bottled_water": {
        "pref_type": "water",
        "mode": "routine",
        "value": "补水服务",
        "min_independent_requests": 2,
        "group_by_item": False,
    },
    "amenity_supply": {
        "pref_type": "amenity",
        "mode": "routine",
        "min_independent_requests": 2,
        "group_by_item": True,
        "value_label": "常用",  # 展示为「常用浴巾」等
    },
}

DEFAULT_ROUTINE_MIN_REQUESTS = 2

# 工单类别 -> 员工提示用画像类型
DEPT_HINT_TYPES: dict[str, set[str]] = {
    "clean": {"pillow", "water", "amenity"},
    "maintain": set(),
    "front": set(),
    "food": set(),
    "security": set(),
}