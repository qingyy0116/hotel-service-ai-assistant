from typing import Literal

from pydantic import BaseModel, Field

from backend.service.constants import DEPT

# 工单动作白名单：与 tickets.transition 支持的动作保持一致。
TicketAction = Literal[
    "接单", "开始", "交付", "确认", "退回", "拒绝", "撤回", "加急", "撤销加急",
]
# 部门 code 白名单：以服务端 DEPT 常量为唯一来源。
DeptCode = Literal["clean", "maintain", "front", "food", "security"]

# 供接口层做静态校验，确保 Literal 与后端常量不漂移。
assert set(DEPT) == set(DeptCode.__args__)  # type: ignore[attr-defined]


class SwitchIn(BaseModel):
    actor: str


class LoginIn(BaseModel):
    account: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)
    portal: Literal["guest", "admin"] = "guest"


class PasswordIn(BaseModel):
    old_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class GuestRequestIn(BaseModel):
    key: str
    message: str = Field(max_length=1000)


class TicketActionIn(BaseModel):
    action: TicketAction
    note: str = Field(default="", max_length=500)


class ReassignIn(BaseModel):
    dept: DeptCode
    note: str = Field(default="", max_length=500)
    assignee: str | None = None


class ActorOut(BaseModel):
    id: str
    name: str
    role: str


class OkOut(BaseModel):
    ok: bool = True


class ProfilePatchIn(BaseModel):
    pref_type: str = Field(default="pillow")
    value: str | None = None
    reason: str = Field(default="", max_length=500)
