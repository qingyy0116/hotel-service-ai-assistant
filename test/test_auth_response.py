"""登录响应模型回归测试。

历史 bug：LoginOut/MeOut 的 expires_at 曾声明为 str，但 auth.authenticate
返回的是 float 时间戳，Pydantic v2 严格校验导致 /auth/login 返回 500、
用户无法登录。此测试锁定两者类型一致，避免再次引入。
"""
import time

from backend.api import LoginOut, MeOut


def _session_payload():
    # 与 backend.auth.authenticate 的返回结构保持一致
    return {
        "token": "test-token",
        "account_id": "G301",
        "actor_id": "G301",
        "role": "guest",
        "portal": "guest",
        "created_at": time.time(),
        "expires_at": time.time() + 12 * 3600,  # float 时间戳
    }


def test_login_out_accepts_float_expiry():
    s = _session_payload()
    out = LoginOut(
        token=s["token"],
        actor={"id": s["actor_id"], "name": "住客", "role": s["role"]},
        portal=s["portal"],
        expires_at=s["expires_at"],
    )
    assert isinstance(out.expires_at, float)
    assert out.expires_at == s["expires_at"]


def test_me_out_accepts_float_expiry():
    s = _session_payload()
    out = MeOut(
        actor={"id": s["actor_id"], "name": "住客", "role": s["role"]},
        portal=s["portal"],
        expires_at=s["expires_at"],
    )
    assert isinstance(out.expires_at, float)


if __name__ == "__main__":
    test_login_out_accepts_float_expiry()
    test_me_out_accepts_float_expiry()
    print("auth response model OK")
