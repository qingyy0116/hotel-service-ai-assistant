"""数据包读取与校验：同时支持原始 ZIP 和解压后的目录。

生产部署时把 ZIP 放到服务器上的受保护目录（不要放进 git 仓库），
通过 ``--pack``、``config.yaml`` 的 ``app.pack`` 或环境变量 ``HOTEL_PACK`` 指定。
"""
from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

PACK_DIRNAME = "酒店学生数据包_v1.0_学生用"

# 启动链路实际会读取的全部文件；缺任意一个都会让服务不可用。
REQUIRED_FILES: tuple[str, ...] = (
    "data/stays.jsonl",
    "data/staff_accounts.jsonl",
    "data/rooms.jsonl",
    "data/events.jsonl",
    "data/work_orders.jsonl",
    "knowledge/cards.jsonl",
)

# 可选：仅验收脚本 / 画像下钻会用到
OPTIONAL_FILES: tuple[str, ...] = (
    "manifest.json",
    "cases/hotel_cases.jsonl",
    "examples/optional_profile_cases.jsonl",
)


def _env_pack() -> Path | None:
    for key in ("HOTEL_PACK", "HOTEL_PACK_DIR"):
        value = os.environ.get(key)
        if value:
            return Path(value).expanduser()
    return None


def resolve_default_pack(repo_root: Path) -> Path:
    """按优先级定位数据包：显式路径 > 环境变量 > 配置 > 仓库内/上一级自动查找。"""
    repo_root = Path(repo_root)
    parent = repo_root.parent
    explicit = _env_pack()
    if explicit is not None:
        if not explicit.exists():
            raise FileNotFoundError(
                f"环境变量指定的数据包不存在：{explicit}\n"
                "请确认路径，或改用 --pack / config.yaml 的 app.pack。"
            )
        validate_pack(explicit)
        return explicit

    candidates = [
        repo_root / f"{PACK_DIRNAME}.zip",
        repo_root / PACK_DIRNAME,
        parent / f"{PACK_DIRNAME}.zip",
        parent / PACK_DIRNAME,
    ]
    for path in candidates:
        if path.is_dir():
            package_root(path)
            validate_pack(path)
            return path
        if path.is_file():
            validate_pack(path)
            return path
    for path in sorted(repo_root.glob("*学生数据包*.zip")):
        if path.is_file():
            validate_pack(path)
            return path

    archive = repo_root / f"{PACK_DIRNAME}.zip"
    directory = repo_root / PACK_DIRNAME
    raise FileNotFoundError(
        "未找到运行必需的数据包（ZIP 或解压目录）。\n"
        f"  期望 ZIP：{archive}\n"
        f"  或解压为：{directory}（目录内需含 manifest.json）\n"
        "\n  【没有原始数据包？】生成一份合成演示包即可运行：\n"
        "    python scripts/make_demo_pack.py --out /var/lib/hotel/demo-pack\n"
        "    python scripts/validate_pack.py /var/lib/hotel/demo-pack\n"
        "    python app.py --pack /var/lib/hotel/demo-pack --rules-only\n"
        "  合成数据全部为虚构内容，可直接用于演示部署（详见 docs/deployment.md）。\n"
        "\n  指定任意数据包路径：\n"
        "    python app.py --pack /srv/hotel/packs/xxx.zip\n"
        "    HOTEL_PACK=/srv/hotel/packs/xxx.zip python app.py\n"
        "    config.yaml → app.pack: /srv/hotel/packs/xxx.zip\n"
        "  部署前可运行：python scripts/validate_pack.py <数据包路径> 检查完整性。\n"
        "  注意：数据包可能含教学/业务数据，请勿提交到公开仓库（.gitignore 已忽略 *.zip）。"
    )


def package_root(path):
    """目录包返回 manifest.json 所在目录；ZIP 返回 None。"""
    path = Path(path)
    if not path.is_dir():
        return None
    manifests = [m for m in path.rglob("manifest.json") if "__MACOSX" not in m.parts]
    if not manifests:
        raise FileNotFoundError(f"数据包目录中找不到 manifest.json：{path}")
    return manifests[0].parent


def read_bytes(path, relative):
    """读取包内文件。relative 使用 data/stays.jsonl 这样的正斜杠路径。"""
    root = package_root(path)
    if root is not None:
        target = root / relative
        if not target.is_file():
            raise FileNotFoundError(f"数据包中找不到 {relative}（期望：{target}）")
        return target.read_bytes()
    with zipfile.ZipFile(path, metadata_encoding="utf-8") as archive:
        names = archive.namelist()
        if relative in names:
            return archive.read(relative)
        matches = [name for name in names if name.endswith("/" + relative)]
        if not matches:
            raise FileNotFoundError(f"数据包中找不到 {relative}")
        return archive.read(matches[0])


def read_rows(path, relative):
    """按 JSONL 读取，忽略空行。"""
    return [json.loads(line) for line in read_bytes(path, relative).splitlines() if line.strip()]


def validate_pack(path: Path | str) -> dict:
    """校验数据包结构，返回 ``{相对路径: 记录行数}``；缺文件/坏 JSON 直接抛错。"""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"数据包不存在：{path}")
    if path.is_dir():
        package_root(path)
    report: dict[str, int] = {}
    missing: list[str] = []
    for relative in REQUIRED_FILES:
        try:
            report[relative] = len(read_rows(path, relative))
        except FileNotFoundError:
            missing.append(relative)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"数据包文件 {relative} 不是合法 JSONL：{exc}") from exc
    if missing:
        raise FileNotFoundError(
            "数据包缺少必需文件：" + "、".join(missing) +
            f"\n  数据包：{path}\n  可用 python scripts/validate_pack.py {path} 查看详情。"
        )
    for relative in OPTIONAL_FILES:
        try:
            report[relative] = len(read_rows(path, relative)) if relative.endswith(".jsonl") else 1
        except (FileNotFoundError, json.JSONDecodeError):
            report[relative] = 0
    return report
