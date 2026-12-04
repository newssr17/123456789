# MacCMS 影视源排名 

## 目录

```
maccms-ranking/
├─ src/
│  ├─ paths.py            # 把 src/ 加进 sys.path（包内/脚本内都能 import config）
│  ├─ config.py           # 数据源 URL、阈值、路径
│  ├─ utils.py            # 域名提取、标题归一化、带重试+缓存的 JSON 拉取
│  ├─ stage1_seeds.py     # 阶段一：种子 + v0 排名
│  ├─ stage2_probe.py     # 阶段二：MacCMS 探测 + 五维评分
│  ├─ stage3_aggregate.py # 阶段三：订阅聚合 + 跨源合并
│  ├─ stage4_snapshot.py  # 阶段四：快照 + 稳定性
│  └─ build_outputs.py    # 编排入口
├─ tools/                 # vendor_deps / serve_outputs / check_outputs / check_workflow / verify_play / show_rank
├─ data/                  # 上游 JSON 缓存（不进仓库）
├─ output/                # 产物（configs/ 是多仓的子配置）
├─ snapshots/             # 每日快照 YYYY-MM-DD.json
├─ reports/               # 排查中间数据（不进仓库）
├─ requirements.txt
├─ run.cmd                # Windows 一键跑
├─ UPLOAD.md              # 怎么传到 GitHub
└─ LICENSE                # MIT
├─ reports/               # 本次排查的中间数据
├─ requirements.txt
└─ run.cmd                # Windows 一键跑
```

### 装依赖

```bash
python -m pip install -r requirements.txt
```

本机 `pip install` 会因为临时目录权限失败（见 NOTES 第六节），改用：

```bash
python tools/vendor_deps.py        # 下载纯 python wheel 解压到 .pylib/
set PYTHONPATH=.pylib              # bash: export PYTHONPATH=.pylib
```

## 产物

| 文件 | 说明 |
|---|---|
| `output/ranking_v0.json` | 阶段一排名（纯现成字段，未探测） |
| `output/ranking_v1.json` | 阶段二排名（五维评分）+ 被淘汰清单 |
| `output/ranking_final.json` | 回填 usability 后重排 |
| `output/ranking_stable.json` | 加稳定性后的最终产物（**对外用这个**） |
| `output/单仓聚合.json` | TVBox 单仓：`{"sites":[...]}`，type 全是 1 —— **本地直接导入就用它** |
| `output/多仓订阅.json` | TVBox 多仓：`{"urls":[{"name","url"}]}`，url 指向 `configs/` 里的配置文件 |
| `output/configs/repo-NN.json` | 多仓的子配置文件，每个 8~10 个站点 |
| `output/libretv_sources.json` | LibreTV 源列表，上限 100 |
| `output/cross_source_index.json` | 跨源同片合并索引 |
| `output/summary.json` | Top20 速览 |
| `snapshots/YYYY-MM-DD.json` | 每日快照 + digest |
