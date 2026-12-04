"""产物自检：不需要网络，只校验 output/ 里的文件是否符合各自格式约定。

    python tools/check_outputs.py
退出码 0 = 全过，1 = 有失败项。
"""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "output"
SNAP = ROOT / "snapshots"

fails: list[str] = []
checks = 0


def check(cond: bool, msg: str) -> None:
    global checks
    checks += 1
    if not cond:
        fails.append(msg)


def load(name: str):
    p = OUT / name
    check(p.exists(), f"{name} 不存在")
    if not p.exists():
        return None
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        fails.append(f"{name} 不是合法 JSON: {e}")
        return None


def main() -> int:
    v0 = load("ranking_v0.json")
    v1 = load("ranking_v1.json")
    final = load("ranking_final.json")
    stable = load("ranking_stable.json")
    multi = load("多仓订阅.json")
    single = load("单仓聚合.json")
    libretv = load("libretv_sources.json")
    cross = load("cross_source_index.json")

    if not all([v0, v1, final, stable, multi, single, libretv, cross]):
        return report()

    # ---- 排名文件 ----
    for name, doc in (("ranking_v0", v0), ("ranking_v1", v1),
                      ("ranking_final", final), ("ranking_stable", stable)):
        items = doc.get("items") or []
        check(len(items) > 0, f"{name}.items 为空")
        ranks = [it.get("rank") for it in items]
        check(ranks == sorted(ranks), f"{name} 的 rank 不是升序")
        check(ranks == list(range(1, len(items) + 1)), f"{name} 的 rank 不连续")
        domains = [it["domain"] for it in items]
        check(len(domains) == len(set(domains)), f"{name} 有重复 domain")

    # 分数递减（stage4 用 final_score 排，允许并列）
    scores = [it.get("final_score") or 0 for it in stable["items"]]
    check(scores == sorted(scores, reverse=True), "ranking_stable 的 final_score 不是降序")

    # 五维都落在 [0,1]
    keys = ("freshness", "coverage", "quality", "reachability", "usability")
    for it in stable["items"]:
        s = it.get("scores") or {}
        for k in keys:
            v = s.get(k)
            check(isinstance(v, (int, float)) and 0.0 <= v <= 1.0,
                  f'{it["domain"]} 的 {k}={v} 不在 [0,1]')

    # 稳定性字段存在（第一天为 null 是正常的）
    check(all("stability_30d" in it for it in stable["items"]), "缺少 stability_30d")

    # ---- TVBox 多仓 ----
    # 关键：urls 里每一条都必须是**配置文件**地址。如果指向的是 MacCMS 接口，
    # 播放器逐个仓去解析会全部失败（这就是当初「全部解析失败」的根因）。
    check("urls" in multi, "多仓订阅缺 urls 字段")
    urls = multi.get("urls") or []
    for u in urls:
        check(isinstance(u.get("name"), str) and u["name"], "多仓 url 条目缺 name")
        got = str(u.get("url", ""))
        check(got.startswith("http"), f"多仓 url 非法: {got}")
        check("provide/vod" not in got and "/api.php" not in got,
              f"多仓 url 指向了接口而不是配置文件: {got}")
        check(got.endswith(".json"), f"多仓 url 不是配置文件: {got}")
    # 每个仓对应的配置文件必须真的落盘，且里面是 sites
    for repo in multi.get("repos") or []:
        p = OUT / repo["file"]
        check(p.exists(), f'子配置文件不存在: {repo["file"]}')
        if p.exists():
            cfg = json.load(open(p, encoding="utf-8"))
            check(isinstance(cfg.get("sites"), list) and cfg["sites"],
                  f'{repo["file"]} 没有 sites')
            check(len(cfg["sites"]) == repo["sites"],
                  f'{repo["file"]} 站点数与索引不符')
    if not urls:
        check("_note" in multi, "多仓 urls 为空时应当写明原因（_note）")

    # ---- TVBox 单仓 ----
    check(set(single.keys()) >= {"sites"}, f"单仓顶层字段应为 sites，实际 {list(single)}")
    sites = single.get("sites") or []
    check(len(sites) > 0, "单仓配置为空")
    keys_seen = set()
    for s in sites:
        st = s.get("type")
        check(st in (0, 1, 3, 4), f'site type 非法: {st}')
        check(bool(s.get("key")), "site 缺 key")
        check(bool(s.get("name")), "site 缺 name")
        # 苹果CMS 接口必须是 type=1（JSON）。写成 3 会被当成 Spider 引擎，
        # 播放器找不到 csp_ 引擎，表现为「全部解析失败」。
        if st == 3:
            check(str(s.get("api", "")).startswith("csp_"),
                  f'type=3 是 Spider，api 必须指向 csp_ 引擎，实际: {s.get("api")}')
        else:
            check(str(s.get("api", "")).startswith("http"), f'site api 非法: {s.get("api")}')
            check(st == 1, f'苹果CMS 接口的 type 必须是 1，实际 {st}（{s.get("name")}）')
        check(s["key"] not in keys_seen, f'site key 重复: {s["key"]}')
        keys_seen.add(s["key"])

    # ---- LibreTV ----
    sources = libretv.get("sources") or []
    check(len(sources) <= 100, f"LibreTV sources 超过 100: {len(sources)}")
    check(len(sources) > 0, "LibreTV sources 为空")
    check(isinstance(libretv.get("liveSources", []), list), "liveSources 应为数组")
    for s in sources:
        check(set(s.keys()) >= {"name", "url", "detail"}, f"LibreTV 源缺字段: {s.keys()}")
        # 接口形态有两种：/api.php/provide/vod/ 和 /api/json.php，都算合法
        check("/api" in s["url"] or "/provide/vod" in s["url"],
              f'LibreTV url 不像 MacCMS 接口: {s["url"]}')
        # detail 应该是站点主页，不是 api 路径
        check("/api.php" not in s["detail"], f'LibreTV detail 填成了 api: {s["detail"]}')

    # ---- 跨源索引 ----
    items = cross.get("items") or []
    check(cross.get("stats", {}).get("keys") == len(items), "跨源索引 stats.keys 与实际条数不符")
    for it in items[:50]:
        check(isinstance(it.get("sources"), list) and it["sources"], "跨源条目缺 sources")
        check(it.get("source_count") == len({s["domain"] for s in it["sources"]}),
              "跨源 source_count 与实际域名数不符")

    # ---- 快照 ----
    snaps = sorted(SNAP.glob("*.json"))
    check(bool(snaps), "没有生成快照")
    if snaps:
        snap = json.load(open(snaps[-1], encoding="utf-8"))
        check("date" in snap and "viable_domains" in snap and "digest" in snap,
              "快照缺字段")
        check(len(snap["digest"]) == 16, "快照 digest 长度不对")

    return report()


def report() -> int:
    if fails:
        print(f"FAIL  {len(fails)} 项（共 {checks} 项检查）")
        for f in fails[:40]:
            print("  -", f)
        if len(fails) > 40:
            print(f"  ... 还有 {len(fails) - 40} 项")
        return 1
    print(f"PASS  {checks} 项检查全过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
