"""挑排名最前面的几个源，取一条真实播放地址，验证 m3u8 是否真的能取到。"""
import json
import pathlib
import re
import sys

import httpx

root = pathlib.Path(__file__).resolve().parent.parent
d = json.load(open(root / "output" / "ranking_stable.json", encoding="utf-8"))
top = d["items"][:4]

lines = []
with httpx.Client(verify=False, follow_redirects=True, timeout=20,
                  headers={"User-Agent": "Mozilla/5.0"}) as c:
    for it in top:
        api = it["probe"]["api"]
        lines.append(f'== #{it["rank"]} {it["domain"]}  {api}')
        try:
            j = c.get(api, params={"ac": "detail", "pagesize": 5}).json()
        except Exception as e:
            lines.append(f'   detail ERR {type(e).__name__}')
            continue
        rows = j.get("list") or []
        if not rows:
            lines.append("   empty list")
            continue
        row = rows[0]
        lines.append(f'   片名: {row.get("vod_name")}  年份: {row.get("vod_year")}  类型: {row.get("type_name")}')
        lines.append(f'   线路: {row.get("vod_play_from")}')
        play = row.get("vod_play_url") or ""
        # MacCMS 的 vod_play_url 里 $$$ 分线路、# 分集，但同一个条目里也可能再出现
        # 一个 $$$（页面地址 + 直链），所以直接把所有 http 串抠出来，优先挑 m3u8。
        urls = re.findall(r"https?://[^\s#$]+", play)
        direct = [u for u in urls if ".m3u8" in u]
        first_url = (direct or urls or [None])[0]
        if not first_url:
            lines.append("   没有可用播放地址")
            continue
        lines.append(f'   首集: {first_url[:110]}')
        try:
            r = c.get(first_url, headers={"Referer": f"https://{it['domain']}/"})
            body = r.text[:4000] if r.status_code == 200 else ""
            segs = len(re.findall(r"\.ts|\.m4s|\.jpg", body))
            lines.append(f'   m3u8 -> HTTP {r.status_code} {len(r.content)} bytes, '
                         f'#EXTM3U={"yes" if "#EXTM3U" in body else "no"}, 分片行≈{segs}')
        except Exception as e:
            lines.append(f'   m3u8 ERR {type(e).__name__}')
        lines.append("")

(root / "output" / "_verify.txt").write_text("\n".join(lines), encoding="utf-8")
print("ok")
