"""数据包读取：同时支持原始 ZIP 和解压后的目录。"""
import json
import zipfile
from pathlib import Path

PACK_DIRNAME = "酒店学生数据包_v1.0_学生用"


def resolve_default_pack(repo_root: Path) -> Path:
    """默认在仓库根目录查找同名 ZIP 或解压目录，其次仓库上一级（兼容旧布局）。"""
    repo_root = Path(repo_root)
    parent = repo_root.parent
    candidates = [
        repo_root / f"{PACK_DIRNAME}.zip",
        repo_root / PACK_DIRNAME,
        parent / f"{PACK_DIRNAME}.zip",
        parent / PACK_DIRNAME,
    ]
    for path in candidates:
        if path.is_dir():
            package_root(path)
            return path
        if path.is_file():
            return path
    for path in sorted(repo_root.glob("*学生数据包*.zip")):
        if path.is_file():
            return path
    archive = repo_root / f"{PACK_DIRNAME}.zip"
    directory = repo_root / PACK_DIRNAME
    raise FileNotFoundError(
        "未找到企业学生数据包。请将「" + PACK_DIRNAME + ".zip」放在仓库根目录\n"
        f"  期望 ZIP：{archive}\n"
        f"  或解压为：{directory}\n"
        "也可运行：py -3 app.py --pack <你的 ZIP 或目录路径>"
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
        return (root / relative).read_bytes()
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