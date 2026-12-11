from datetime import timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent

STATUS = {
    "dispatched": "待接单",
    "accepted": "已接单",
    "in_progress": "处理中",
    "completed": "待住客确认",
}
DEPT = {
    "clean": "客房",
    "maintain": "工程",
    "front": "前台",
    "food": "餐饮",
    "security": "安保",
}
EVENT_NAMES = {
    "dispatched": "已派单",
    "accepted": "已接单",
    "in_progress": "开始处理",
    "completed": "已完成",
    "timeout": "已超时",
    "cancelled": "已取消",
    "rejected": "已拒绝",
}
PARAM_NAMES = {
    "item": "物品",
    "quantity": "数量",
    "unit": "单位",
    "time": "服务时间",
    "equipment": "设备",
    "fault": "故障",
    "issue": "事项",
}
BEIJING = timezone(timedelta(hours=8))