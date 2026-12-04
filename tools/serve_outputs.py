"""就地起一个静态服务器把 output/ 发出来，让「多仓订阅」在本机/LAN 上真的能用。

TVBox 多仓里的 url 必须是**配置文件的可访问地址**，本机没有发布地址时最简单的办法
就是起这个服务，然后把打印出来的 base URL 传给 --base-url 重新生成一次。

    python tools/serve_outputs.py                # 默认 0.0.0.0:8899
    python tools/serve_outputs.py --port 9000

另开一个窗口：
    python src/build_outputs.py --skip-stage1 --skip-stage2 --base-url http://<打印的IP>:8899
"""
from __future__ import annotations

import argparse
import functools
import http.server
import pathlib
import socket
import socketserver
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "output"


def lan_ip() -> str:
    """拿本机连外网时用的地址；连不上就退化成 127.0.0.1。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("223.5.5.5", 80))
        return s.getsockname()[0]
    except Exception:  # noqa: BLE001
        return "127.0.0.1"
    finally:
        s.close()


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):  # 少点噪音
        sys.stderr.write("  %s\n" % (fmt % args))


def main() -> int:
    ap = argparse.ArgumentParser(description="把 output/ 起成静态服务")
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--write", action="store_true",
                    help="顺便把 多仓订阅.json 的 urls 改成本次服务地址（服务在跑期间有效）")
    args = ap.parse_args()

    if not OUT.exists():
        print(f"没有 {OUT}，先跑一次 build_outputs.py")
        return 1

    ip = lan_ip()
    base = f"http://{ip}:{args.port}"
    print(f"根目录: {OUT}")
    print(f"本机:   http://127.0.0.1:{args.port}/")
    print(f"LAN:    {base}/")
    print()
    print("TVBox 多仓要用的子配置地址：")
    cfgs = sorted((OUT / "configs").glob("*.json"))
    for c in cfgs:
        print(f"  {base}/configs/{c.name}")
    print()
    print("单仓（单文件）地址，直接贴进 TVBox 的「配置地址」也行：")
    print(f"  {base}/单仓聚合.json")
    print()

    if args.write:
        written = rewrite_multi(base)
        if written:
            print(f"已把 {written} 个仓的地址写进 多仓订阅.json（服务关掉后这些地址会失效）")
        print()

    print("Ctrl+C 退出")
    handler = functools.partial(Handler, directory=str(OUT))
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer((args.host, args.port), handler) as httpd:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n已停止")
    return 0


def rewrite_multi(base: str) -> int:
    """把 多仓订阅.json 里的 urls 按 repos 重写成本次服务地址。"""
    import json

    path = OUT / "多仓订阅.json"
    if not path.exists():
        print("没有 多仓订阅.json，先跑一次 build_outputs.py")
        return 0
    doc = json.loads(path.read_text(encoding="utf-8"))
    repos = doc.get("repos") or []
    doc["urls"] = [
        {"name": r["name"], "url": f"{base}/{r['file']}"} for r in repos
    ]
    doc.pop("_note", None)
    doc["_local"] = f"由 tools/serve_outputs.py 生成，服务地址 {base}；服务停止后这些地址会失效"
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(doc["urls"])


if __name__ == "__main__":
    raise SystemExit(main())
