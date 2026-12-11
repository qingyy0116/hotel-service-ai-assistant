#!/usr/bin/env python3
"""部署验收脚本：对运行中的服务做端到端冒烟测试，输出 PASS/FAIL 并以退出码判定成败。

设计目标：给部署在服务器上的 agent 一个「可判定成败」的验收工具，不依赖
第三方库（仅标准库），既能在服务器上直连后端跑，也能经 nginx 域名跑。

用法
----
# 1) 服务器上直连后端（推荐，部署脚本最后一步自动调用）
python scripts/smoke_test.py --credentials /var/lib/hotel/initial-credentials.txt

# 2) 经 nginx / 域名跑（把域名换成你的）
python scripts/smoke_test.py \
    --api https://your-domain.com/desk/api/v1 \
    --origin https://your-domain.com \
    --credentials /var/lib/hotel/initial-credentials.txt

# 3) 只做只读检查，不写任何数据（不发起请求、不改口令）
python scripts/smoke_test.py --read-only --credentials /var/lib/hotel/initial-credentials.txt

# 4) 完整测试（含改口令，会把口令改回原值；会写一条测试工单）
python scripts/smoke_test.py --full --credentials /var/lib/hotel/initial-credentials.txt

参数
----
--api         API 前缀，默认 http://127.0.0.1:8765/api/v1
--origin      严格模式下写操作需要的 Origin 头；直连后端可不填，经配置过
              allowed_origins 的域名访问时必填，且必须与 config.yaml 一致
--credentials 初始凭据文件路径（服务首次启动生成，含明文口令）
--account-*   手动指定账号/口令，覆盖凭据文件解析结果
--read-only   跳过所有写操作（默认行为，最安全）
--full        执行写操作测试
--timeout     单个请求超时秒数，默认 10

退出码：0 = 全部通过；1 = 有失败项；2 = 前置条件不满足（凭据缺失/服务不可达）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path


def parse_credentials(path: Path) -> dict[str, dict[str, str]]:
    """解析 initial-credentials.txt，返回 {role: {account, password}}。"""
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8")
    result: dict[str, dict[str, str]] = {}
    blocks = re.split(r"(?=^\[)", text, flags=re.M)
    for block in blocks:
        role_m = re.search(r"^\[(\w+)\]", block, re.M)
        account_m = re.search(r"^\s*account\s*=\s*(\S+)", block, re.M)
        password_m = re.search(r"^\s*password\s*=\s*(\S+)", block, re.M)
        if not (role_m and account_m and password_m):
            continue
        role = role_m.group(1)
        if role not in result:  # 同角色取第一个
            result[role] = {"account": account_m.group(1), "password": password_m.group(1)}
    return result


class Client:
    def __init__(self, api: str, origin: str | None, timeout: float):
        self.api = api.rstrip("/")
        self.origin = origin
        self.timeout = timeout

    def call(self, method: str, path: str, body=None, token: str | None = None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Session-Token"] = token
        if self.origin:
            headers["Origin"] = self.origin
        req = urllib.request.Request(self.api + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")
        except urllib.error.URLError as e:
            return 0, {"detail": str(e.reason)}


class Report:
    def __init__(self):
        self.passed = 0
        self.failed = 0
        self.failures: list[str] = []

    def check(self, name: str, ok: bool, detail: str = ""):
        if ok:
            self.passed += 1
            print(f"  PASS  {name}")
        else:
            self.failed += 1
            self.failures.append(name)
            print(f"  FAIL  {name}" + (f"  → {detail}" if detail else ""))

    def summary(self) -> int:
        print(f"\n{'=' * 56}")
        print(f"验收结果：{self.passed} 通过 / {self.failed} 失败")
        if self.failures:
            print("失败项：")
            for name in self.failures:
                print(f"  - {name}")
        print("=" * 56)
        return 1 if self.failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default="http://127.0.0.1:8765/api/v1")
    ap.add_argument("--origin", default=None)
    ap.add_argument("--credentials", type=Path, default=None)
    ap.add_argument("--admin-account", default=None)
    ap.add_argument("--admin-password", default=None)
    ap.add_argument("--staff-account", default=None)
    ap.add_argument("--staff-password", default=None)
    ap.add_argument("--guest-account", default=None)
    ap.add_argument("--guest-password", default=None)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--read-only", action="store_true", help="跳过写操作（默认）")
    mode.add_argument("--full", action="store_true", help="执行写操作测试")
    ap.add_argument("--timeout", type=float, default=10)
    args = ap.parse_args()

    client = Client(args.api, args.origin, args.timeout)

    # 0) 服务可达性
    health_req = urllib.request.Request(args.api.rsplit("/api/v1", 1)[0] + "/healthz")
    try:
        with urllib.request.urlopen(health_req, timeout=args.timeout) as r:
            health_ok = r.status == 200
    except Exception:
        health_ok = False
    if not health_ok:
        print(f"无法连接服务：{args.api}（healthz 不可达）。请确认服务已启动、端口/前缀正确。", file=sys.stderr)
        return 2
    print(f"服务可达：{args.api}\n")

    # 1) 账号凭据
    creds = parse_credentials(args.credentials) if args.credentials else {}
    def pick(role: str, acc: str | None, pw: str | None):
        base = creds.get(role, {})
        return (acc or base.get("account"), pw or base.get("password"))

    guest_acc, guest_pw = pick("guest", args.guest_account, args.guest_password)
    admin_acc, admin_pw = pick("manager", args.admin_account, args.admin_password)
    staff_acc, staff_pw = pick("staff", args.staff_account, args.staff_password)

    r = Report()
    print("[1] 未登录保护")
    for label, method, path, body in [
        ("未登录 GET /desk → 401", "GET", "/desk", None),
        ("未登录 GET /auth/me → 401", "GET", "/auth/me", None),
        ("未登录 GET /actors → 401（不再枚举账号）", "GET", "/actors", None),
        ("免密切换 POST /session → 403（生产禁用）", "POST", "/session", {"actor": "x"}),
    ]:
        s, _ = client.call(method, path, body)
        r.check(label, s in (401, 403), f"实际 {s}")

    if not (guest_acc and guest_pw and admin_acc and admin_pw):
        print("\n缺少账号凭据，跳过登录相关测试。", file=sys.stderr)
        print("请提供 --credentials 或 --*-account/--*-password。", file=sys.stderr)
        return r.summary() if r.failed else 2

    print("\n[2] 登录与端口隔离")
    s, _ = client.call("POST", "/auth/login", {"account": admin_acc, "password": "definitely-wrong", "portal": "admin"})
    r.check("错误口令 → 401", s == 401, f"实际 {s}")
    s, _ = client.call("POST", "/auth/login", {"account": admin_acc, "password": admin_pw, "portal": "guest"})
    r.check("经理走住客端 → 401", s == 401, f"实际 {s}")
    s, _ = client.call("POST", "/auth/login", {"account": guest_acc, "password": guest_pw, "portal": "admin"})
    r.check("住客走后台端 → 401", s == 401, f"实际 {s}")

    s, g = client.call("POST", "/auth/login", {"account": guest_acc, "password": guest_pw, "portal": "guest"})
    r.check("住客端登录成功", s == 200 and "token" in g, f"实际 {s}: {str(g)[:100]}")
    gt = g.get("token", "")
    s, m = client.call("POST", "/auth/login", {"account": admin_acc, "password": admin_pw, "portal": "admin"})
    r.check("后台端登录成功", s == 200 and "token" in m, f"实际 {s}: {str(m)[:100]}")
    mt = m.get("token", "")

    if not (gt and mt):
        print("\n登录失败，后续测试无法进行。", file=sys.stderr)
        return r.summary()

    print("\n[3] 住客端功能与越权保护")
    s, d = client.call("GET", "/auth/me", token=gt)
    r.check("GET /auth/me 返回本人身份", s == 200 and d.get("actor", {}).get("id") == guest_acc, f"实际 {s}")
    s, d = client.call("GET", "/desk", token=gt)
    r.check("住客工作台 /desk 可用", s == 200 and "tickets" in d, f"实际 {s}")
    s, d = client.call("GET", "/bills/current", token=gt)
    r.check("住客账单 /bills/current 可用", s == 200, f"实际 {s}: {str(d)[:100]}")
    s, d = client.call("GET", "/actors", token=gt)
    r.check("GET /actors 只返回本人", s == 200 and len(d.get("actors", [])) == 1, f"实际 {s}")
    for label, path in [
        ("住客访问 /staff → 403", "/staff"),
        ("住客访问分析看板 → 403", "/analytics/overview"),
        ("住客访问住客目录 → 403", "/guests"),
    ]:
        s, _ = client.call("GET", path, token=gt)
        r.check(label, s == 403, f"实际 {s}")

    print("\n[4] 后台端功能与角色限制")
    s, d = client.call("GET", "/staff", token=mt)
    r.check("经理访问 /staff 可用", s == 200 and "staff" in d, f"实际 {s}")
    s, d = client.call("GET", "/analytics/overview", token=mt)
    r.check("经理访问分析看板可用", s == 200, f"实际 {s}: {str(d)[:100]}")
    s, d = client.call("GET", "/guests", token=mt)
    r.check("经理访问住客目录可用", s == 200 and "guests" in d, f"实际 {s}")
    s, _ = client.call("GET", "/bills/current", token=mt)
    r.check("后台 token 调住客账单 → 403", s == 403, f"实际 {s}")
    s, _ = client.call("GET", "/analytics/overview", token=gt)
    r.check("住客 token 调后台看板 → 403", s == 403, f"实际 {s}")

    if staff_acc and staff_pw:
        s, st = client.call("POST", "/auth/login", {"account": staff_acc, "password": staff_pw, "portal": "admin"})
        r.check("员工后台端登录成功", s == 200 and "token" in st, f"实际 {s}")
        stt = st.get("token", "")
        if stt:
            s, _ = client.call("GET", "/analytics/overview", token=stt)
            r.check("员工访问分析看板 → 403（仅经理）", s == 403, f"实际 {s}")

    if args.full:
        print("\n[5] 写操作（--full）")
        key = "SMOKE-TEST-1"
        s, d = client.call("POST", "/requests", {"key": key, "message": "验收测试：请送两瓶水"}, token=gt)
        r.check("住客发起服务请求成功", s == 200 and "desk" in d, f"实际 {s}: {str(d)[:100]}")
        s, _ = client.call("POST", "/requests", {"key": key, "message": "重复提交"}, token=gt)
        r.check("同 key 重复提交 → 409 幂等保护", s == 409, f"实际 {s}")
        # 改口令后立即改回，避免破坏初始凭据
        s, _ = client.call("POST", "/auth/password", {"old_password": guest_pw, "new_password": "Smoke@2026tmp"}, token=gt)
        r.check("住客修改口令成功", s == 200, f"实际 {s}")
        s, g2 = client.call("POST", "/auth/login", {"account": guest_acc, "password": "Smoke@2026tmp", "portal": "guest"})
        r.check("新口令可登录", s == 200, f"实际 {s}")
        t2 = g2.get("token", "")
        if t2:
            client.call("POST", "/auth/password", {"old_password": "Smoke@2026tmp", "new_password": guest_pw}, token=t2)
        s, _ = client.call("POST", "/auth/logout", {}, token=mt)
        r.check("后台登出成功", s == 200, f"实际 {s}")
        s, _ = client.call("GET", "/auth/me", token=mt)
        r.check("登出后 token 失效 → 401", s == 401, f"实际 {s}")
    else:
        print("\n[5] 写操作已跳过（只读模式）。如需完整测试加 --full。")

    return r.summary()


if __name__ == "__main__":
    raise SystemExit(main())
