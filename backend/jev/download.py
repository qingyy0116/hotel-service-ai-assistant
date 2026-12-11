"""从固定 revision 下载 JEV 文本权重。按块续传，按官方 LFS SHA-256 校验。"""
import argparse
import hashlib
import json
import os
import re
import shutil
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = "autotrust/AutoTrust-Decider-Mini-9B"
BLOCK = 32 * 1024 * 1024


def fetch_model(dest):
    dest.mkdir(parents=True,exist_ok=True)
    manifest = dest / "download-manifest.json"
    if not manifest.exists():
        with urllib.request.urlopen(f"https://huggingface.co/api/models/{REPO}?blobs=true",timeout=45) as response:
            data=json.load(response)
        manifest.write_text(json.dumps(data),encoding="utf8")
    data=json.loads(manifest.read_text(encoding="utf8"))
    for f in data["siblings"]:
        name=f["rfilename"]
        if not re.fullmatch(r"model[^/]*\.safetensors|[^/]+\.(?:json|jinja)|head\.safetensors|adapter/adapter_(?:config\.json|model\.safetensors)",name):
            continue
        size=f["size"]
        path=dest/name
        path.parent.mkdir(parents=True,exist_ok=True)
        url=f"https://huggingface.co/{REPO}/resolve/{data['sha']}/{name}"
        def verified(candidate):
            if not candidate.is_file() or candidate.stat().st_size!=size:
                return False
            with candidate.open("rb") as stream:
                if f.get("lfs"):
                    return hashlib.file_digest(stream,"sha256").hexdigest()==f["lfs"]["sha256"]
                return hashlib.sha1(f"blob {size}\0".encode()+stream.read()).hexdigest()==f["blobId"]
        if verified(path):
            continue
        cache=dest/".chunks"/name
        cache.mkdir(parents=True,exist_ok=True)
        def fetch(start):
            end=min(start+BLOCK,size)-1
            chunk=cache/str(start)
            if chunk.exists() and chunk.stat().st_size==end-start+1:
                return chunk
            for attempt in range(4):
                try:
                    req=urllib.request.Request(url+f"?chunk={start}&attempt={attempt}",headers={"Range":f"bytes={start}-{end}"})
                    with urllib.request.urlopen(req,timeout=90) as response:
                        if size>BLOCK and response.headers.get("Content-Range")!=f"bytes {start}-{end}/{size}":
                            raise IOError("服务器未返回指定范围")
                        with chunk.open("wb") as out:
                            shutil.copyfileobj(response,out,1024*1024)
                    if chunk.stat().st_size!=end-start+1:
                        raise IOError("分块不完整")
                    return chunk
                except OSError:
                    if attempt==3:
                        raise
                    time.sleep(2**attempt)
        with ThreadPoolExecutor(max_workers=8) as pool:
            chunks=list(pool.map(fetch,range(0,size,BLOCK)))
        tmp=path.with_suffix(path.suffix+".assembling")
        with tmp.open("wb") as out:
            for chunk in chunks:
                with chunk.open("rb") as stream:
                    shutil.copyfileobj(stream,out,1024*1024)
        if not verified(tmp):
            raise IOError(f"{name} 哈希校验失败")
        os.replace(tmp,path)
        for chunk in chunks:
            chunk.unlink()
        print(name,"verified",flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination",type=Path)
    fetch_model(cli.parse_args().destination.resolve())
