"""
在受限环境里安装依赖：不经过 pip 的临时目录，直接下载 pure-python wheel 解压到 .pylib/。

用途：本机沙箱下 `python -m pip install` 会因为临时目录权限失败
（tempfile.mkdtemp 建的目录在受限 token 下写不进去），这个脚本绕开那一步。

    python tools/vendor_deps.py            # 装到 .pylib/
    python tools/vendor_deps.py --check     # 只检查已装了什么

运行时用：
    set PYTHONPATH=.pylib      (Windows)
    export PYTHONPATH=.pylib   (bash)
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / ".pylib"

# 只列纯 python 包（-none-any.whl），避免编译；版本由 PyPI 上最新的满足约束的版本决定
PACKAGES = [
    "httpx",
    "httpcore",
    "h11",
    "certifi",
    "idna",
    "anyio",
    "sniffio",
    "requests",
    "urllib3",
    "charset_normalizer",
    "opencc-python-reimplemented",
]


def _meta(pkg: str) -> dict:
    req = urllib.request.Request(
        f"https://pypi.org/pypi/{pkg}/json", headers={"User-Agent": "tvhub-rank/1.0"}
    )
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode())


def install(pkg: str) -> bool:
    try:
        d = _meta(pkg)
        cand = [u for u in d["urls"] if u["filename"].endswith("-none-any.whl")]
        if not cand:
            print(f"SKIP {pkg}: 没有纯 python wheel")
            return False
        u = cand[0]
        req = urllib.request.Request(u["url"], headers={"User-Agent": "tvhub-rank/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            blob = r.read()
        zipfile.ZipFile(io.BytesIO(blob)).extractall(TARGET)
        print(f"OK   {pkg:32s} {d['info']['version']:12s} {len(blob)//1024}KB")
        return True
    except Exception as e:  # noqa: BLE001
        print(f"FAIL {pkg}: {type(e).__name__}: {e}")
        return False


def check() -> int:
    sys.path.insert(0, str(TARGET))
    ok = True
    for mod in ("httpx", "requests", "opencc"):
        try:
            __import__(mod)
            print(f"OK   import {mod}")
        except Exception as e:  # noqa: BLE001
            print(f"FAIL import {mod}: {e}")
            ok = False
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="把依赖 vendored 到 .pylib/")
    ap.add_argument("--check", action="store_true", help="只检查，不安装")
    args = ap.parse_args()

    if args.check:
        return check()

    TARGET.mkdir(parents=True, exist_ok=True)
    failed = [p for p in PACKAGES if not install(p)]
    print()
    if failed:
        print(f"失败: {failed}")
        return 1
    print(f"全部安装到 {TARGET}")
    print("运行时请设置 PYTHONPATH=.pylib")
    return check()


if __name__ == "__main__":
    raise SystemExit(main())
