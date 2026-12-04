# src/stage2_probe.py
"""
阶段二：MacCMS 探测 + 五维评分

三跳探测（每跳独立超时，任何一跳失败都不影响已拿到的结论）：
  1. ac=list          —— 只用来判定「是不是标准 MacCMS」。list 返回的精简字段
                         不含 vod_play_url，绝不拿它算质量分。
  2. ac=detail        —— 拿全字段（含 vod_play_from / vod_play_url），是质量分和
                         覆盖率的唯一数据来源。不带 ids 时返回的是详情列表。
  3. ac=detail&h=24   —— 最近 24 小时更新量，作为「新鲜度」维度。

兜底探测：接口根直接返回 {"sites": [...]} / {"urls": [...]} 视为 TVBox 订阅；
返回 #EXTM3U 视为 M3U 片单；否则记为 not_auto。

    python src/stage2_probe.py                # 探测 ranking_v0.json 里的全部候选
    python src/stage2_probe.py --limit 50     # 只探前 50 个（按 v0 排名）
    python src/stage2_probe.py --resume       # 复用 ranking_v1.json 里已探过的结果
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import math
import sys

import paths  # noqa: F401  把 src/ 放进 sys.path
import config as C
from utils import dump_json, load_json, now_iso

import httpx

# --------------------------------------------------------------------------- #
# 单条探测
# --------------------------------------------------------------------------- #


async def _fetch_json(client: httpx.AsyncClient, url: str, params: dict | None = None, retries: int = 0):
    """返回 (parsed_or_None, status, cross_origin_host)。全部异常收敛为 None。

    默认不重试：重试会把死域名的成本翻倍（200 个候选里 148 个是死的，
    每个多等一轮就是十几分钟）。瞬时失败交给 probe_all 末尾的补救轮处理。
    """
    for attempt in range(retries + 1):
        try:
            r = await client.get(url, params=params)
            break
        except Exception:  # noqa: BLE001
            if attempt >= retries:
                return None, None, None
            await asyncio.sleep(0.5 + attempt * 0.5)
    else:  # pragma: no cover
        return None, None, None

    host = r.url.host or ""
    try:
        want = httpx.URL(url).host or ""
    except Exception:
        want = ""
    cross = host if (want and host and host != want) else None

    if r.status_code != 200:
        return None, r.status_code, cross
    text = r.text or ""
    try:
        return r.json(), r.status_code, cross
    except Exception:
        # 非 JSON 但可能是 M3U
        if text.lstrip().startswith("#EXTM3U"):
            return {"__m3u__": True, "length": len(text)}, r.status_code, cross
        return None, r.status_code, cross


def _parse_vod_time(value) -> datetime | None:
    """MacCMS 的 vod_time 形如 '2026-12-01 21:30:00'。解析失败返回 None。"""
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _freshness_from_rows(rows: list) -> tuple[int, str]:
    """list 是按 vod_time 倒序的，数前 N 条里 24h 内的条数当新鲜度。"""
    now = datetime.datetime.now()
    window = datetime.timedelta(hours=C.FRESHNESS_WINDOW_HOURS)
    parsed = 0
    recent = 0
    for row in rows[: C.FRESHNESS_SAMPLE]:
        if not isinstance(row, dict):
            continue
        t = _parse_vod_time(row.get("vod_time"))
        if t is None:
            continue
        parsed += 1
        if now - t <= window:
            recent += 1
    if parsed == 0:
        return 0, "none"
    return recent, "vod_time"


def _quality_one(row: dict) -> float:
    play_url = (row.get("vod_play_url") or "").lower()
    play_from = row.get("vod_play_from") or ""
    name = f"{row.get('vod_name') or ''} {row.get('vod_remarks') or ''}".upper()

    has_m3u8 = 1.0 if ".m3u8" in play_url else 0.0
    # vod_play_from 用 $$$ 分隔线路；也有站点用逗号，两种都认
    lines = len([x for x in play_from.replace("$$$", ",").split(",") if x.strip()])
    line_score = min(1.0, lines / C.QUALITY_LINE_SATURATION)
    hd = 1.0 if any(k in name for k in ("4K", "1080P", "蓝光", "HDR", "60帧")) else 0.0

    return 0.5 * has_m3u8 + 0.3 * line_score + 0.2 * hd


def _summarize_rows(rows: list[dict]) -> list[dict]:
    """给阶段三做跨源合并用的轻量摘要，避免把整个 detail 塞进 ranking_v1.json。"""
    out = []
    for row in rows:
        from_name = row.get("vod_play_from") or ""
        out.append({
            "vod_id": row.get("vod_id"),
            "vod_name": row.get("vod_name"),
            "vod_year": row.get("vod_year"),
            "type_name": row.get("type_name"),
            "lines": len([x for x in from_name.replace("$$$", ",").split(",") if x.strip()]),
            "has_m3u8": ".m3u8" in (row.get("vod_play_url") or "").lower(),
        })
    return out


async def probe_one(client: httpx.AsyncClient, item: dict, sem: asyncio.Semaphore) -> dict:
    domain = item["domain"]
    api = item.get("api_guess") or C.MACCMS_API_TMPL.format(domain=domain)
    result = dict(item)
    result["probe"] = {"type": "unknown", "api": api}
    result["scores"] = {
        "freshness": 0.0,
        "coverage": 0.0,
        "quality": 0.0,
        "reachability": 0.0,
        "usability": 0.0,
    }

    # ---- 第一跳：ac=detail ----
    # 原稿先打一条 ac=list 再打 detail，多一次请求。实测采站按请求量限流，
    # 省掉这一跳能显著降低误判率；何况 detail 本身就能判定「是不是 MacCMS」。
    async with sem:
        detail, detail_status, detail_cross = await _fetch_json(
            client, api, {"ac": "detail", "pagesize": C.DETAIL_PAGESIZE}
        )
    await asyncio.sleep(C.PROBE_HOST_GAP)

    if not isinstance(detail, dict) or "list" not in detail:
        # 连接阶段就失败的（detail_status is None），连站点都没连上，
        # 再去打接口根纯属浪费一次 connect 超时，直接判 not_auto。
        if detail_status is None:
            result["probe"] = {
                "type": "not_auto",
                "api": api,
                "list_status": None,
                "root_status": None,
                "final_api_host": detail_cross or domain,
            }
            return result

        # ---- 兜底：拿到了状态码但不是 JSON，看看是不是 TVBox 订阅 / M3U ----
        async with sem:
            root, root_status, root_cross = await _fetch_json(client, api, None)
        if isinstance(root, dict) and ("sites" in root or "urls" in root):
            result["probe"] = {
                "type": "tvbox_sub",
                "api": api,
                "sites": len(root.get("sites") or []),
                "urls": len(root.get("urls") or []),
                "final_api_host": root_cross or domain,
            }
            result["scores"]["reachability"] = 1.0
        elif isinstance(root, dict) and root.get("__m3u__"):
            result["probe"] = {
                "type": "m3u_playlist",
                "api": api,
                "bytes": root.get("length"),
                "final_api_host": root_cross or domain,
            }
            result["scores"]["reachability"] = 1.0
        else:
            result["probe"] = {
                "type": "not_auto",
                "api": api,
                "root_status": root_status,
                "list_status": detail_status,
                "final_api_host": root_cross or detail_cross or domain,
            }
        return result

    # ---- 不再单独发 h=24 ----
    # 实测第 2 个请求紧跟第 1 个打过去，50 个源里 47 个被限流（fresh=None）。
    # 而 detail 返回的 list 本来就是按 vod_time 倒序的，直接数「前 20 条里有几条
    # 在 24 小时内」就是很好的新鲜度代理，还省一次请求。
    fresh_count, fresh_mode = _freshness_from_rows(detail.get("list") or [])
    fresh_status = detail_status

    if fresh_mode == "none" and C.USE_H24_FALLBACK:
        # 极少见：站点不返回 vod_time，退回原来的 h=24 查询
        async with sem:
            fresh, fresh_status, _ = await _fetch_json(client, api, {
                "ac": "detail", "h": C.FRESHNESS_WINDOW_HOURS, "pagesize": 1,
            })
        if isinstance(fresh, dict):
            reported = fresh.get("total")
            if isinstance(reported, int):
                fresh_count, fresh_mode = reported, "h24_total"
            else:
                fresh_count, fresh_mode = len(fresh.get("list") or []), "h24_list"

    result["probe"].update({
        "type": "maccms",
        "api": api,
        "final_api_host": detail_cross or domain,
        "detail_status": detail_status,
        "fresh_status": fresh_status,
    })
    result["scores"]["reachability"] = 1.0

    # ---------- 从 detail 提取指标 ----------
    total = detail.get("total") or len(detail.get("list") or [])
    rows = (detail.get("list") or [])[: C.DETAIL_SAMPLE]

    type_names: set[str] = set()
    recent_years = 0
    quality_raw: list[float] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        tn = row.get("type_name")
        if tn:
            type_names.add(tn)
        try:
            if int(row.get("vod_year") or 0) >= 2023:
                recent_years += 1
        except (ValueError, TypeError):
            pass
        quality_raw.append(_quality_one(row))

    avg_quality = sum(quality_raw) / len(quality_raw) if quality_raw else 0.0
    recent_ratio = (recent_years / len(rows)) if rows else 0.0

    # ---------- 五维 ----------
    freshness = min(1.0, fresh_count / C.FRESHNESS_SATURATION)
    # 总量用对数刻度：实测采集站动辄 12~34 万条，线性口径 20000 一到就满分，
    # 等于这一项对所有能用的源都是 1.0，毫无区分度。
    total_scale = min(1.0, math.log10(max(total, 1)) / math.log10(C.COVERAGE_TOTAL_SATURATION))
    coverage = (
        0.4 * total_scale
        + 0.3 * min(1.0, len(type_names) / 5)
        + 0.3 * recent_ratio
    )
    result["scores"].update({
        "freshness": round(freshness, 4),
        "coverage": round(coverage, 4),
        "quality": round(avg_quality, 4),
        "reachability": 1.0,
        "usability": 0.0,
    })
    result["probe"].update({
        "total": total,
        "fresh_24h": fresh_count,
        "fresh_mode": fresh_mode,
        "type_count": len(type_names),
        "sample_size": len(rows),
        "recent_ratio": round(recent_ratio, 4),
        "has_play_url": bool(rows) and any(
            isinstance(r, dict) and r.get("vod_play_url") for r in rows[:5]
        ),
    })
    # 跨源合并（阶段三）用，体积很小
    result["_detail_rows"] = _summarize_rows([r for r in rows if isinstance(r, dict)])
    return result


async def probe_all(items: list[dict], concurrency: int = C.PROBE_CONCURRENCY) -> list[dict]:
    sem = asyncio.Semaphore(concurrency)
    limits = httpx.Limits(max_connections=concurrency * 2, max_keepalive_connections=concurrency)
    timeout = httpx.Timeout(C.PROBE_READ_TIMEOUT, connect=C.PROBE_CONNECT_TIMEOUT)
    async with httpx.AsyncClient(
        verify=False,  # noqa: S501 - 目标站点证书质量参差，探测阶段放宽
        follow_redirects=True,
        timeout=timeout,
        limits=limits,
        headers={"User-Agent": C.UA, "Accept": "application/json,*/*"},
    ) as client:
        first = list(await asyncio.gather(*[probe_one(client, it, sem) for it in items]))

        # 补救一轮：连 HTTP 状态都没拿到的源，用低并发再打一次。
        retry = [it for it in first if _needs_retry(it)][: C.RETRY_MAX_ITEMS]
        if retry:
            print(f"[stage2] 连接失败的 {len(retry)} 个源进入低并发重试")
            by_domain = {it["domain"]: it for it in first}
            sem2 = asyncio.Semaphore(C.RETRY_CONCURRENCY)
            again = await asyncio.gather(*[probe_one(client, it, sem2) for it in retry])
            for fixed in again:
                if _better(fixed, by_domain[fixed["domain"]]):
                    by_domain[fixed["domain"]] = fixed
            first = [by_domain[it["domain"]] for it in first]
        return first


def _needs_retry(it: dict) -> bool:
    """连 HTTP 状态都没拿到的源值得再试一次——多半是瞬时连接失败。
    拿到状态码却返回非 JSON 的（403/404/200 但非 JSON）不重试，重试也不会变。"""
    probe = it.get("probe") or {}
    return probe.get("type") == "not_auto" and probe.get("list_status") is None


def _better(new: dict, old: dict) -> bool:
    """新结果比旧结果更完整才算数：maccms > 订阅/片单 > not_auto。"""
    rank = {"maccms": 3, "tvbox_sub": 2, "m3u_playlist": 2, "not_auto": 1}
    return rank.get((new.get("probe") or {}).get("type"), 0) > rank.get((old.get("probe") or {}).get("type"), 0)


# --------------------------------------------------------------------------- #
# 初版 v1 排名
# --------------------------------------------------------------------------- #


def _core_score(s: dict) -> float:
    return (s["freshness"] ** 0.4) * (s["coverage"] ** 0.3) * (s["quality"] ** 0.3)


def rank_v1(probed: list[dict]) -> list[dict]:
    viable = []
    for it in probed:
        if it.get("probe", {}).get("type") != "maccms":
            continue
        s = it.get("scores") or {}
        if s.get("reachability", 0) < C.HARD_FILTER["min_reachability"]:
            continue
        if s.get("quality", 0) < C.HARD_FILTER["min_quality"]:
            continue
        if (it["probe"].get("total") or 0) < C.HARD_FILTER["min_total"]:
            continue

        it["final_score"] = round(_core_score(s) + 0.1 * s.get("usability", 0.0), 4)
        viable.append(it)

    viable.sort(key=lambda x: (-x["final_score"], -x["scores"]["freshness"]))
    for i, it in enumerate(viable, 1):
        it["rank"] = i
    return viable


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="阶段二：MacCMS 探测 + 五维评分")
    ap.add_argument("--limit", type=int, default=0, help="只探前 N 个（0=全部）")
    ap.add_argument("--resume", action="store_true", help="复用 ranking_v1.json 里已探过的结果")
    ap.add_argument("--concurrency", type=int, default=C.PROBE_CONCURRENCY)
    ap.add_argument("--in", dest="infile", default=str(C.F_V0))
    args = ap.parse_args(argv)

    v0 = load_json(args.infile)["items"]
    if args.limit:
        v0 = v0[: args.limit]

    done: dict[str, dict] = {}
    if args.resume and C.F_V1.exists():
        try:
            for it in load_json(C.F_V1).get("items", []):
                done[it["domain"]] = it
            for it in load_json(C.F_V1).get("non_maccms", []):
                done.setdefault(it["domain"], it)
            print(f"[stage2] resume: 复用 {len(done)} 条已探结果")
        except Exception as e:  # noqa: BLE001
            print(f"[stage2][warn] resume 读取失败：{e}", file=sys.stderr)

    todo = [it for it in v0 if it["domain"] not in done]
    print(f"[stage2] 待探测 {len(todo)} 个（候选 {len(v0)}，复用 {len(v0) - len(todo)}）")

    probed = list(done.values())
    if todo:
        import time
        t0 = time.time()
        probed += asyncio.run(probe_all(todo, args.concurrency))
        print(f"[stage2] 探测完成，用时 {time.time() - t0:.1f}s")

    ranked = rank_v1(probed)

    # 护栏：整轮探测几乎全军覆没时（网络抖动、被安全软件拦、上游全挂），
    # 不要把上一份好的 ranking_v1.json 覆盖成垃圾。实测踩过：一次瞬时全断，
    # 50 个可用源被写成 2 个，后面几阶段全跟着废掉。
    previous = 0
    if C.F_V1.exists():
        try:
            previous = len(load_json(C.F_V1).get("items") or [])
        except Exception:  # noqa: BLE001
            previous = 0
    if len(ranked) < C.MIN_VIABLE_SOURCES and previous > len(ranked):
        bad = C.OUTPUT / "ranking_v1.rejected.json"
        dump_json({
            "generated_at": now_iso(),
            "reason": "viable_too_few",
            "viable": len(ranked),
            "previous_viable": previous,
            "items": ranked,
        }, bad)
        print(f"[stage2][abort] 只探出 {len(ranked)} 个可用源（上一份有 {previous} 个），"
              f"判定为环境异常，不覆盖 {C.F_V1.name}；本次结果留在 {bad.name}")
        return 2

    viable_domains = {it["domain"] for it in ranked}
    # 没进主榜的全部留档。原稿只留 non_maccms，被硬过滤掉的 MacCMS 会凭空消失。
    rejected = [it for it in probed if it["domain"] not in viable_domains]
    others = [it for it in rejected if it.get("probe", {}).get("type") != "maccms"]

    kinds: dict[str, int] = {}
    for it in probed:
        k = it.get("probe", {}).get("type", "?")
        kinds[k] = kinds.get(k, 0) + 1

    # 被过滤的具体原因，方便调阈值
    reasons: dict[str, int] = {}
    for it in rejected:
        pr = it.get("probe") or {}
        s = it.get("scores") or {}
        if (it.get("probe") or {}).get("type") != "maccms":
            why = f"not_maccms(status={pr.get('list_status') or pr.get('root_status')})"
        elif s.get("quality", 0) < C.HARD_FILTER["min_quality"]:
            why = "quality_below_min"
        elif (pr.get("total") or 0) < C.HARD_FILTER["min_total"]:
            why = "total_below_min"
        else:
            why = "other"
        reasons[why] = reasons.get(why, 0) + 1

    dump_json({
        "generated_at": now_iso(),
        "method": "v1_probe",
        "stats": {
            "probed": len(probed),
            "viable": len(ranked),
            "kinds": kinds,
            "reject_reasons": reasons,
        },
        "items": ranked,
        "non_maccms": others,
    }, C.F_V1)
    print(f"[stage2] probed={len(probed)} viable={len(ranked)} kinds={kinds}")
    print(f"[stage2] 过滤原因 {reasons} -> {C.F_V1}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
