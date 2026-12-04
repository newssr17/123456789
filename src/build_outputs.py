# src/build_outputs.py
"""
编排入口：按顺序跑完四个阶段。

    python src/build_outputs.py                 # 完整跑一遍
    python src/build_outputs.py --offline        # 阶段一只用 data/ 缓存
    python src/build_outputs.py --limit 60       # 阶段二只探前 60 个
    python src/build_outputs.py --resume         # 阶段二复用已探结果
    python src/build_outputs.py --skip-stage1    # 直接用现成 ranking_v0.json
    python src/build_outputs.py --skip-stage2    # 直接用现成 ranking_v1.json
"""
from __future__ import annotations

import argparse
import sys
import time

import paths  # noqa: F401
import config as C
from utils import dump_json, load_json, now_iso

import stage1_seeds
import stage2_probe
import stage3_aggregate
import stage4_snapshot


def _banner(text: str) -> None:
    print(f"\n=== {text} ===")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="影视源排名：四阶段编排")
    ap.add_argument("--offline", action="store_true", help="阶段一只用本地缓存")
    ap.add_argument("--no-tvbox", action="store_true", help="阶段一跳过 TVBox 抽取")
    ap.add_argument("--force", action="store_true", help="阶段一忽略缓存新鲜度")
    ap.add_argument("--limit", type=int, default=0, help="阶段二只探前 N 个")
    ap.add_argument("--resume", action="store_true", help="阶段二复用已探结果")
    ap.add_argument("--concurrency", type=int, default=C.PROBE_CONCURRENCY)
    ap.add_argument("--spider", default=None, help="单仓配置里可选的 Spider 地址")
    ap.add_argument("--base-url", default=C.PUBLISH_BASE_URL,
                    help="多仓订阅里子配置文件的公网访问前缀（GitHub raw / 静态托管）")
    ap.add_argument("--skip-stage1", action="store_true")
    ap.add_argument("--skip-stage2", action="store_true")
    args = ap.parse_args(argv)

    t_all = time.time()

    if not args.skip_stage1:
        _banner("阶段一：种子 + v0 排名")
        s1 = ["--limit", str(C.STAGE1_CANDIDATES)]
        if args.offline:
            s1.append("--offline")
        if args.no_tvbox:
            s1.append("--no-tvbox")
        if args.force:
            s1.append("--force")
        stage1_seeds.main(s1)

    if not args.skip_stage2:
        _banner("阶段二：探测 + 五维评分")
        s2 = ["--concurrency", str(args.concurrency)]
        if args.limit:
            s2 += ["--limit", str(args.limit)]
        if args.resume:
            s2.append("--resume")
        stage2_probe.main(s2)

    _banner("阶段三：聚合 + 跨源合并")
    stage3_aggregate.run(C.F_V1, args.spider, args.base_url)

    _banner("阶段四：快照 + 稳定性")
    s4 = ["--in", str(C.F_FINAL)]
    stage4_snapshot.main(s4)

    # 汇总一份给人看的索引
    try:
        stable = load_json(C.F_STABLE)
        items = stable.get("items") or []
        dump_json({
            "generated_at": now_iso(),
            "total": len(items),
            "top20": [
                {
                    "rank": it["rank"],
                    "name": it.get("name"),
                    "domain": it["domain"],
                    "api": (it.get("probe") or {}).get("api"),
                    "final_score": it.get("final_score"),
                    "fresh_24h": (it.get("probe") or {}).get("fresh_24h"),
                    "total_titles": (it.get("probe") or {}).get("total"),
                    "stability_30d": it.get("stability_30d"),
                }
                for it in items[:20]
            ],
        }, C.OUTPUT / "summary.json")
    except Exception as e:  # noqa: BLE001
        print(f"[build][warn] summary 生成失败：{e}", file=sys.stderr)

    print(f"\n[build] 全部完成，用时 {time.time() - t_all:.1f}s；产物在 {C.OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())