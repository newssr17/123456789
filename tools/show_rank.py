"""把 ranking_stable.json 渲染成一张人能看的表（写进 output/_rank.txt）。

    python tools/show_rank.py
"""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "output"

d = json.load(open(OUT / "ranking_stable.json", encoding="utf-8"))
items = d["items"]
lines = [f"total={len(items)}  stability={json.dumps(d['stability'], ensure_ascii=False)}", ""]
lines.append(f'{"#":>3} {"domain":26s} {"score":>7} {"fresh":>6} {"qual":>5} {"cov":>5} {"use":>4} {"total":>8} {"24h":>4}')
for it in items[:25]:
    p, s = it["probe"], it["scores"]
    lines.append(
        f'{it["rank"]:>3} {it["domain"]:26s} {it["final_score"]:>7} '
        f'{s["freshness"]:>6} {s["quality"]:>5} {s["coverage"]:>5} {s["usability"]:>4} '
        f'{str(p.get("total")):>8} {str(p.get("fresh_24h")):>4}'
    )
lines.append("")
lines.append("freshness 分布: " + str(sorted({round(i["scores"]["freshness"], 2) for i in items})))
lines.append("quality 分布: " + str(sorted({round(i["scores"]["quality"], 2) for i in items})))

try:
    cross = json.load(open(OUT / "cross_source_index.json", encoding="utf-8"))
    lines.append("")
    lines.append(f'cross stats: {json.dumps(cross["stats"], ensure_ascii=False)}')
    lines.append("跨源命中 top10（同一部片被几个源收）:")
    for x in [c for c in cross["items"] if c["source_count"] > 1][:10]:
        lines.append(f'   {x["source_count"]:>2}源  {x["titles"][0]}  ({x["year"]})')
except FileNotFoundError:
    lines.append("")
    lines.append("（没有 cross_source_index.json，先跑 tools 之外的主流程）")

target = OUT / "_rank.txt"
target.write_text("\n".join(lines), encoding="utf-8")
print(f"已写入 {target}")
