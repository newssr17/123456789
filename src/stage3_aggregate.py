# src/stage3_aggregate.py
"""
阶段三：订阅聚合 + 跨源合并

三种产物，格式互不通用，别混：

  * TVBox 单仓配置   {"sites": [...]}                  所有站点合并成一份，喂给
                                                      TVBox / LibreTV 的「本地配置」
  * TVBox 多仓订阅   {"urls": [{"name","url"}]}        每个 url 必须是**配置文件**的地址，
                                                      不是接口地址！见下面 _build_multi
  * LibreTV 源列表   {"sources": [{"name","url","detail"}]}，上限 100

另外产出 cross_source_index.json 和 ranking_final.json。

    python src/stage3_aggregate.py --base-url https://raw.githubusercontent.com/<user>/<repo>/main/output
"""
from __future__ import annotations

import argparse

import paths  # noqa: F401
import config as C
from utils import dump_json, load_json, normalize_title, now_iso

# ---------------------------------------------------------------------------
# TVBox 的 site.type 取值。
# 这里必须写清楚，因为**写错不会报错，只会让播放器把每个源都当 Spider 然后静默失败**：
#     0 = XML 接口
#     1 = JSON 接口（苹果CMS provide/vod 就是这一类）
#     3 = Spider（需要 csp_xxx 的 jar/js 引擎，纯接口喂不进去）
#     4 = JSON 外链
# 依据：LibreTV 的 src/lib/tvbox-parser.ts 里 SITE_TYPE_* 的映射，
# 以及它 collectVodSources() 的判定 —— type===3 一律按 spider 跳过。
# ---------------------------------------------------------------------------
TVBOX_TYPE_XML = 0
TVBOX_TYPE_JSON = 1
TVBOX_TYPE_SPIDER = 3
TVBOX_TYPE_API = 4


def _site(it: dict) -> dict:
    return {
        "key": it["domain"].replace(".", "_").replace("-", "_"),
        "name": it.get("name") or it["domain"],
        "type": TVBOX_TYPE_JSON,
        "api": it["probe"]["api"],
        "searchable": 1,
        "quickSearch": 1,
        "filterable": 1,
    }


def build_tvbox_single(ranked: list[dict], spider: str | None = None) -> dict:
    """单仓：所有站点合并成一份配置，直接喂给播放器的「本地配置/单仓」。"""
    sites = []
    if spider:
        sites.append({
            "key": "csp_Spider",
            "name": "Spider",
            "type": TVBOX_TYPE_SPIDER,
            "api": spider,
        })
    sites.extend(_site(it) for it in ranked[: C.TOP_N])
    out = {"sites": sites}
    if spider:
        out["spider"] = spider
    return out


def build_tvbox_multi(ranked: list[dict], base_url: str | None = None) -> dict:
    """
    多仓：{"urls": [{"name","url"}]}，其中每个 url 必须是**一份配置文件**的地址。

    原稿（以及我第一次的实现）把 MacCMS 接口地址塞进了 urls，于是播放器会逐个去
    「按配置解析」这些接口，解析器看到的是 {"code":1,"list":[...]} 而不是
    {"sites":[...]}，结果就是每个仓都报解析失败 —— 这正是「全部解析失败」的原因。

    正确做法：把站点切块，每块落一个配置文件 output/configs/repo-NN.json，
    多仓索引只引用这些文件。TVBox 拉取的是文件地址，所以 base_url 必须是可以
    公网访问的前缀（GitHub raw / 你的静态托管）。没有 base_url 时不编造地址，
    urls 留空并显式提示。
    """
    top = ranked[: C.TOP_N]
    chunk_size = max(1, C.REPO_CHUNK_SIZE)
    # 均分而不是硬切 10 个：51 个源硬切会得到 5 个满仓 + 1 个只有 1 个源的残仓，
    # 均分后是 6 个仓各 8~9 个，看着正常也不会出现「只有一条的仓」。
    n_repos = max(1, -(-len(top) // chunk_size)) if top else 1
    chunks: list[list[dict]] = []
    if top:
        base, extra = divmod(len(top), n_repos)
        pos = 0
        for i in range(n_repos):
            take = base + (1 if i < extra else 0)
            chunks.append(top[pos: pos + take])
            pos += take

    urls: list[dict] = []
    repos: list[dict] = []
    for idx, chunk in enumerate(chunks, 1):
        if not chunk:
            continue
        fname = f"repo-{idx:02d}.json"
        cfg = {"sites": [_site(it) for it in chunk]}
        dump_json(cfg, C.CONFIGS_DIR / fname)

        first, last = chunk[0].get("rank", idx), chunk[-1].get("rank", idx)
        label = f"影视源 #{first}" if first == last else f"影视源 #{first}-{last}"
        repos.append({"file": f"configs/{fname}", "name": label, "sites": len(chunk)})
        if base_url:
            urls.append({
                "name": label,
                "url": f"{base_url.rstrip('/')}/configs/{fname}",
            })

    out = {"urls": urls, "repos": repos}
    if not base_url:
        out["_note"] = (
            "urls 为空：多仓订阅里的 url 必须指向**配置文件**地址，本机没有发布地址，"
            "所以只生成了 output/configs/*.json。要用多仓，请带 --base-url 指向这些文件"
            "的公网地址（例如 GitHub raw），或直接使用 单仓聚合.json。"
        )
    return out


def build_libretv_sources(ranked: list[dict]) -> dict:
    sources = []
    for it in ranked[: min(C.TOP_N, 100)]:
        detail = it.get("url") or f"https://{it['domain']}/"
        sources.append({
            "name": it.get("name") or it["domain"],
            "url": it["probe"]["api"],
            "detail": detail.rstrip("/"),
            "isAdult": False,
        })
    return {
        "name": "影视源 Top 100（工具生成）",
        "sources": sources,
        "liveSources": [],
    }


def _norm_year(value) -> str:
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits[:4]


def build_cross_source_index(ranked: list[dict]) -> list[dict]:
    """消费阶段二每条源的 _detail_rows 摘要，按 (归一化标题, 年份) 聚合。"""
    index: dict[tuple, dict] = {}
    for it in ranked:
        for row in it.get("_detail_rows") or []:
            raw_title = row.get("vod_name") or ""
            norm = normalize_title(raw_title)
            if not norm:
                continue
            year = _norm_year(row.get("vod_year"))
            key = (norm, year)
            entry = index.setdefault(key, {
                "norm_title": norm,
                "year": year,
                "titles": set(),
                "sources": [],
            })
            entry["titles"].add(raw_title)
            entry["sources"].append({
                "domain": it["domain"],
                "vod_id": row.get("vod_id"),
                "type_name": row.get("type_name"),
                "lines": row.get("lines"),
                "has_m3u8": row.get("has_m3u8"),
            })

    out = []
    for entry in index.values():
        entry["titles"] = sorted(entry["titles"])[:3]
        entry["source_count"] = len({s["domain"] for s in entry["sources"]})
        out.append(entry)
    out.sort(key=lambda x: -x["source_count"])
    return out


def _core(s: dict) -> float:
    return (s["freshness"] ** 0.4) * (s["coverage"] ** 0.3) * (s["quality"] ** 0.3)


def _usability(ranked: list[dict]) -> dict[str, float]:
    """
    可用性的证据必须来自**外部**，不能拿自己的产物回喂自己。

    原稿是这么写的：
        libretv_urls = {s["url"] for s in build_libretv_sources(ranked)["sources"]}
        if it["probe"]["api"] in libretv_urls: bonus += 0.5
    libretv_sources 就是 ranked[:TOP_N] 生成的，前 100 个源 100% 命中，
    等于给所有人加同一个常数，这一维没有信息量。

    改用阶段一收上来的外部信号：ziyuanzhan 收录 / awesome 收录 / 被几个 TVBox 订阅收录。
    """
    out: dict[str, float] = {}
    for it in ranked:
        tags = it.get("tags") or []
        in_ziyuanzhan = 1.0 if "ziyuanzhan" in tags else 0.0
        in_awesome = 1.0 if "awesome" in tags else 0.0
        tvbox_subs = len({t.split(":", 1)[1] for t in tags if t.startswith("tvbox:")})
        tvbox_score = min(1.0, tvbox_subs / 3.0)
        out[it["domain"]] = round(
            0.45 * in_ziyuanzhan + 0.35 * in_awesome + 0.20 * tvbox_score, 4
        )
    return out


def run(ranking_path=None, spider: str | None = None, base_url: str | None = None) -> dict:
    ranking_path = ranking_path or C.F_V1
    ranked = load_json(ranking_path)["items"]

    single = build_tvbox_single(ranked, spider)
    multi = build_tvbox_multi(ranked, base_url)
    libretv = build_libretv_sources(ranked)

    dump_json(single, C.F_TVBOX_SINGLE)
    dump_json(multi, C.F_TVBOX_MULTI)
    dump_json(libretv, C.F_LIBRETV)

    cross = build_cross_source_index(ranked)
    dump_json({
        "generated_at": now_iso(),
        "method": "cross_source_by_norm_title_year",
        "stats": {"keys": len(cross),
                  "multi_source": sum(1 for x in cross if x["source_count"] > 1)},
        "items": cross,
    }, C.F_CROSS)

    evidence = _usability(ranked)
    for it in ranked:
        it["scores"]["usability"] = evidence.get(it["domain"], 0.0)
        it["final_score"] = round(_core(it["scores"]) + 0.1 * it["scores"]["usability"], 4)

    ranked.sort(key=lambda x: (-x["final_score"], -x["scores"]["freshness"]))
    for i, it in enumerate(ranked, 1):
        it["rank"] = i
    dump_json({
        "generated_at": now_iso(),
        "method": "v2_aggregate",
        "stats": {"ranked": len(ranked)},
        "items": ranked,
    }, C.F_FINAL)

    print(f"[stage3] single={len(single['sites'])} 站点, "
          f"multi={len(multi['urls'])} 仓/{len(multi['repos'])} 个配置文件, "
          f"libretv={len(libretv['sources'])} 源, cross={len(cross)} 键, ranked={len(ranked)}")
    if not base_url:
        print("[stage3][warn] 未提供 --base-url，多仓订阅的 urls 为空；"
              "要用多仓请传发布地址，或直接用 单仓聚合.json")
    return {"ranked": ranked, "cross": cross}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="阶段三：订阅聚合 + 跨源合并")
    ap.add_argument("--in", dest="infile", default=str(C.F_V1))
    ap.add_argument("--spider", default=None, help="可选：给单仓配置插入 Spider 源地址")
    ap.add_argument("--base-url", default=C.PUBLISH_BASE_URL,
                    help="多仓订阅里配置文件的公网访问前缀，例如 "
                         "https://raw.githubusercontent.com/u/r/main/output")
    args = ap.parse_args(argv)
    run(args.infile, args.spider, args.base_url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
