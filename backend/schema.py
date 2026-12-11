from typing import Literal

from pydantic import BaseModel, Field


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
    action: str
    note: str = ""


class ReassignIn(BaseModel):
    dept: str
    note: str = ""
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