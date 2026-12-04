# src/stage4_snapshot.py
"""
阶段四：快照与稳定性

与原稿的两处差别：
  1. 原稿先 write_snapshot 再 attach_stability，导致快照里的 rank 是「加稳定性之前」
     的排名，第二天拿去算稳定性时看到的名次和最终产物对不上。这里改成：
     先用**往日**快照算稳定性 → 重排 → 再落今天的快照。
  2. 原稿 stability_score 在没有历史快照时返回 1.0，等于第一天所有源都满血。
     这里改成返回 None（未知），排序时把 None 当 0 处理，并在产物里标出来。

    python src/stage4_snapshot.py
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import sys

import paths  # noqa: F401
import config as C
from utils import dump_json, load_json, now_iso


def _today() -> datetime.date:
    # 用本地日期（北京时间），和「每日 09:00 跑一次」的节奏对齐
    return datetime.date.today()


def load_recent_snapshots(days: int = C.STABILITY_DAYS, exclude_today: bool = True) -> list[dict]:
    today = _today()
    out = []
    for i in range(days):
        d = today - datetime.timedelta(days=i)
        if exclude_today and d == today:
            continue
        p = C.SNAPSHOTS / f"{d.isoformat()}.json"
        if p.exists():
            try:
                out.append(load_json(p))
            except Exception as e:  # noqa: BLE001
                print(f"[stage4][warn] 快照 {p.name} 读取失败：{e}", file=sys.stderr)
    return out


def stability_score(domain: str, snapshots: list[dict]) -> float | None:
    if not snapshots:
        return None
    hits = sum(1 for s in snapshots if domain in set(s.get("viable_domains") or []))
    return round(hits / len(snapshots), 4)


def attach_stability(ranking: list[dict], snapshots: list[dict] | None = None) -> dict:
    snaps = snapshots if snapshots is not None else load_recent_snapshots()
    for it in ranking:
        it["stability_30d"] = stability_score(it["domain"], snaps)
        it["stability_samples"] = len(snaps)

    # 稳定性只做 tie-breaker，不覆盖主分
    ranking.sort(key=lambda x: (
        -x.get("final_score", 0),
        -(x.get("stability_30d") or 0.0),
        -(x["scores"]["freshness"] if x.get("scores") else 0),
    ))
    for i, it in enumerate(ranking, 1):
        it["rank"] = i

    return {
        "snapshots_used": len(snaps),
        "window_days": C.STABILITY_DAYS,
        "days_present": sorted(s.get("date") for s in snaps),
    }


def write_snapshot(ranking: list[dict], day: datetime.date | None = None) -> str:
    day = day or _today()
    top = ranking[:100]
    snap = {
        "date": day.isoformat(),
        "generated_at": now_iso(),
        "counts": {
            "viable": len(ranking),
            "top100": len(top),
        },
        "viable_domains": [it["domain"] for it in ranking],
        "top100": [
            {
                "rank": it["rank"],
                "domain": it["domain"],
                "name": it.get("name"),
                "score": it.get("final_score"),
                "api": (it.get("probe") or {}).get("api"),
            }
            for it in top
        ],
        "digest": hashlib.sha256(
            ",".join(it["domain"] for it in top).encode("utf-8")
        ).hexdigest()[:16],
    }
    dump_json(snap, C.SNAPSHOTS / f"{day.isoformat()}.json")
    return day.isoformat()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="阶段四：快照与稳定性")
    ap.add_argument("--in", dest="infile", default=str(C.F_FINAL))
    args = ap.parse_args(argv)

    ranking = load_json(args.infile)["items"]
    info = attach_stability(ranking)
    day = write_snapshot(ranking)

    dump_json({
        "generated_at": now_iso(),
        "method": "final_with_stability",
        "stability": info,
        "items": ranking,
        "disclaimer": (
            "本工具只聚合公开接口地址与元数据，不存储、不转存任何影视文件。"
            "采集站版权状态参差不齐，请自行判断合规性；DRM 内容请走官方渠道。"
        ),
    }, C.F_STABLE)

    known = sum(1 for it in ranking if it.get("stability_30d") is not None)
    print(f"[stage4] snapshot={day} n={len(ranking)} stability_known={known}/{len(ranking)} "
          f"(历史快照 {info['snapshots_used']} 天) -> {C.F_STABLE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())