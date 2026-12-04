# src/stage1_seeds.py
"""
阶段一：种子获取 + 初版排名（只消费现成 JSON，自己不爬站）

    python src/stage1_seeds.py --offline    # 只用 data/ 缓存，不访问外网
    python src/stage1_seeds.py --no-tvbox   # 跳过 TVBox 多仓配置抽取
    python src/stage1_seeds.py --force      # 忽略缓存新鲜度，强制重拉
"""
from __future__ import annotations

import argparse
import sys

import paths  # noqa: F401  把 src/ 放进 sys.path，之后才能 import config
import config as C
from utils import dump_json, extract_domain, get_json_cached, now_iso


def _warn(msg: str) -> None:
    print(f"[stage1][warn] {msg}", file=sys.stderr)


def _is_online_video(res: dict) -> bool:
    """awesome 的字段叫 category，不是 type；老版本里可能叫 type 或 tags。"""
    cat = res.get("category") or res.get("type")
    if cat:
        return cat == "online_video"
    return "影视" in " ".join(res.get("tags") or [])


def _awesome_rating(scores: dict) -> float:
    """该仓库没有 overall；用五项 1~5 分求均值，再折算到 0~5。"""
    if not scores:
        return 0.0
    keys = ("more", "speed", "clean", "stable", "ease", "overall", "available")
    vals = []
    for k in keys:
        v = scores.get(k)
        if isinstance(v, (int, float)):
            vals.append(float(v))
    if not vals:
        return 0.0
    return sum(vals) / len(vals)


def _upsert(seeds: dict, domain: str, *, url: str, name: str, tag: str) -> dict:
    item = seeds.get(domain)
    if item is None:
        item = {
            "domain": domain,
            "url": url,
            "name": name,
            "tags": [],
            "awesome_scores": {},
            "api_from_source": None,
            "ziyuanzhan_online": None,
            "speed_rank": 9999,
            "source_meta": {},
        }
        seeds[domain] = item
    if tag not in item["tags"]:
        item["tags"].append(tag)
    # 名字/主页取最先出现的非空值；后来的只补空缺
    if url and not item.get("url"):
        item["url"] = url
    if name and (not item.get("name") or len(str(name)) > len(str(item["name"]))):
        item["name"] = name
    return item


def _seed_from_awesome(seeds: dict, aw: dict, offline: bool) -> int:
    n = 0
    for res in aw.get("resources") or []:
        if not _is_online_video(res):
            continue
        url = res.get("url") or res.get("link_url") or ""
        domain = extract_domain(url)
        if not domain:
            continue
        item = _upsert(seeds, domain, url=url, name=res.get("name") or domain, tag="awesome")
        item["awesome_scores"] = res.get("scores") or {}
        item["awesome_id"] = res.get("id")
        item["awesome_verification"] = (res.get("verification") or {}).get("status")
        item["source_meta"].setdefault("awesome", {
            "id": res.get("id"),
            "access": res.get("access"),
            "risks": res.get("risks"),
            "verification": res.get("verification"),
        })
        n += 1
    return n


def _seed_from_ziyuanzhan(seeds: dict, zy: dict) -> int:
    n = 0
    for row in zy.get("data") or []:
        link = row.get("link") or row.get("url") or ""
        domain = extract_domain(link)
        if not domain:
            continue
        item = _upsert(seeds, domain, url=link, name=row.get("name") or domain, tag="ziyuanzhan")
        # 这一份数据自带 api，比自己拼 /api.php/provide/vod/ 准得多
        if row.get("api"):
            item["api_from_source"] = row["api"]
        status = (row.get("status") or "").lower()
        health = row.get("health") or {}
        alive = health.get("is_alive")
        if status in ("ok", "online", "up", "alive") or alive is True:
            item["ziyuanzhan_online"] = True
        elif status or alive is False:
            item["ziyuanzhan_online"] = False
        item["zy_rating"] = row.get("rating")
        item["zy_resource_count"] = row.get("resource_count")
        item["zy_today_updates"] = row.get("todayUpdates")
        item["zy_response_ms"] = row.get("responseTime")
        item["zy_uptime"] = row.get("uptime")
        item["zy_tags"] = row.get("tags") or []
        item["source_meta"]["ziyuanzhan"] = {
            "status": row.get("status"),
            "health": health,
            "source_url": row.get("source_url"),
            "description": row.get("description"),
        }
        n += 1
    return n


def _apply_fastest(seeds: dict, fast) -> int:
    """fastest.json 的 data 是 list，不是 dict；用它做速度 tie-breaker。"""
    rows = fast.get("data") if isinstance(fast, dict) else fast
    if not isinstance(rows, list):
        return 0
    hit = 0
    for idx, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            continue
        domain = extract_domain(row.get("link") or row.get("api") or "")
        if domain and domain in seeds:
            seeds[domain]["speed_rank"] = min(seeds[domain]["speed_rank"], idx)
            hit += 1
    return hit


def _seed_from_tvbox(seeds: dict, cache_dir, offline: bool) -> int:
    """
    TVBox 多仓配置里 sites[].api 大量是 MacCMS 的 /api.php/provide/vod/ 形态，
    是很好的补充种子。只抽 type==3（JSON 接口）的站点。
    """
    from utils import extract_domain as ed, get_json_cached as gjc

    try:
        if offline:
            from utils import load_json
            multi = load_json(cache_dir / "tvbox_multi.json")
        else:
            multi = gjc("tvbox_multi", C.TVBOX_MULTI)
    except Exception as e:  # noqa: BLE001
        _warn(f"TVBox 多仓订阅不可用：{e}")
        return 0

    n = 0
    for entry in multi.get("urls") or []:
        sub_url = entry.get("url") or ""
        if not sub_url:
            continue
        name = str(entry.get("name") or "sub")
        key = "tvbox_sub_" + "".join(ch if ch.isalnum() else "_" for ch in name)
        try:
            sub = gjc(key, sub_url)
        except Exception as e:  # noqa: BLE001
            _warn(f"子配置 {name} 拉取失败：{e}")
            continue
        for site in sub.get("sites") or []:
            if str(site.get("type")) != "3":
                continue
            api = site.get("api") or ""
            domain = ed(api)
            if not domain:
                continue
            item = _upsert(seeds, domain, url=f"https://{domain}/", name=site.get("name") or domain,
                           tag=f"tvbox:{name}")
            if "/api.php/provide/vod" in api:
                item["api_from_source"] = api
            n += 1
    return n


def build_seeds(*, offline: bool = False, use_tvbox: bool = True, use_fastest: bool = True,
                force: bool = False) -> dict[str, dict]:
    seeds: dict[str, dict] = {}

    def fetch(name: str, url: str):
        if offline:
            from utils import load_json
            return load_json(C.DATA / f"{name}.json")
        return get_json_cached(name, url, force=force)

    try:
        aw = fetch("awesome_resources", C.AWESOME_RESOURCES)
        print(f"[stage1] awesome resources={len(aw.get('resources') or [])} "
              f"updated_at={aw.get('updated_at')}")
        print(f"[stage1]   -> online_video 种子 {_seed_from_awesome(seeds, aw, offline)} 个")
    except Exception as e:  # noqa: BLE001
        _warn(f"awesome-zhuiju-free 不可用：{e}")

    try:
        zy = fetch("zy_online", C.ZIYUANZHAN_ONLINE)
        print(f"[stage1] ziyuanzhan online total={zy.get('total')} ts={zy.get('timestamp')}")
        print(f"[stage1]   -> 种子 {_seed_from_ziyuanzhan(seeds, zy)} 个")
    except Exception as e:  # noqa: BLE001
        _warn(f"ziyuanzhan online.json 不可用：{e}")

    if use_fastest:
        try:
            fast = fetch("zy_fastest", C.ZIYUANZHAN_FASTEST)
            hit = _apply_fastest(seeds, fast)
            print(f"[stage1] fastest.json 命中已有种子 {hit} 个")
        except Exception as e:  # noqa: BLE001
            _warn(f"fastest.json 不可用：{e}")

    if use_tvbox:
        tv = _seed_from_tvbox(seeds, C.DATA, offline)
        if tv:
            print(f"[stage1] TVBox 子配置新增/命中 JSON 站点 {tv} 个")

    return seeds


def _v0_score(s: dict) -> dict:
    rating = round(_awesome_rating(s.get("awesome_scores") or {}), 3)
    # 可达性：ziyuanzhan 说活着=1；没数据=0.5（未知，不惩罚也不奖励）
    if s.get("ziyuanzhan_online") is True:
        reachable = 1.0
    elif s.get("ziyuanzhan_online") is False:
        reachable = 0.0
    else:
        reachable = 0.5
    return {
        "reachable": reachable,
        "awesome_rating": rating,
        "speed_rank": s.get("speed_rank", 9999),
        "zy_rating": s.get("zy_rating") or 0,
        "zy_resource_count": s.get("zy_resource_count") or 0,
        "zy_today_updates": s.get("zy_today_updates") or 0,
    }


def rank_v0(seeds: dict, limit: int | None = None) -> list[dict]:
    limit = limit or C.STAGE1_CANDIDATES
    items = []

    for s in seeds.values():
        # 硬过滤：ziyuanzhan 明确标记离线的暂不进入主榜（但留在 seeds 里备查）
        if s.get("ziyuanzhan_online") is False:
            continue

        v0 = _v0_score(s)
        api = s.get("api_from_source") or C.MACCMS_API_TMPL.format(domain=s["domain"])
        items.append({
            "domain": s["domain"],
            "name": s.get("name") or s["domain"],
            "url": s.get("url") or f"https://{s['domain']}/",
            "api_guess": api,
            "api_from_source": bool(s.get("api_from_source")),
            "v0_scores": v0,
            "tags": sorted(set(s.get("tags") or [])),
            "source_meta": s.get("source_meta") or {},
            "last_checked": None,
        })

    # 排序：可达优先 → 有现成 api 的优先 → 推荐指数降序 → 资源数量降序 → 速度排名升序
    items.sort(key=lambda x: (
        -x["v0_scores"]["reachable"],
        -int(x["api_from_source"]),
        -x["v0_scores"]["awesome_rating"],
        -x["v0_scores"]["zy_resource_count"],
        x["v0_scores"]["speed_rank"],
    ))
    for i, it in enumerate(items, 1):
        it["rank"] = i
    return items[:limit]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="阶段一：种子获取 + 初版排名")
    ap.add_argument("--offline", action="store_true", help="只用 data/ 缓存")
    ap.add_argument("--no-tvbox", action="store_true", help="跳过 TVBox 抽取")
    ap.add_argument("--no-fastest", action="store_true", help="跳过 fastest.json")
    ap.add_argument("--force", action="store_true", help="忽略缓存新鲜度")
    ap.add_argument("--limit", type=int, default=C.STAGE1_CANDIDATES)
    args = ap.parse_args(argv)

    seeds = build_seeds(
        offline=args.offline,
        use_tvbox=not args.no_tvbox,
        use_fastest=not args.no_fastest,
        force=args.force,
    )
    ranked = rank_v0(seeds, args.limit)

    skipped = sum(1 for s in seeds.values() if s.get("ziyuanzhan_online") is False)
    dump_json({
        "generated_at": now_iso(),
        "method": "v0_seed_only",
        "stats": {
            "seeds": len(seeds),
            "ranked": len(ranked),
            "skipped_offline": skipped,
            "offline_mode": args.offline,
        },
        "items": ranked,
    }, C.F_V0)
    print(f"[stage1] seeds={len(seeds)} ranked={len(ranked)} skipped_offline={skipped} -> {C.F_V0}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
