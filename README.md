# MacCMS 影视源排名 · 四阶段流水线

把「种子 → 探测 → 聚合 → 快照」串成一条可重复执行的流水线，
产出 TVBox 多仓 / 单仓订阅、LibreTV 源列表和每日稳定性快照。

> **合规**：本工具只聚合**公开接口地址与元数据**，不存储、不转存任何影视文件，
> 也不内置任何采集站。上游清单里绝大多数是无授权转载的采集站，地址寿命短、
> 随时跑路，国内也有侵权判例。请自行判断合规性，DRM 内容请走官方渠道。

**本机实测（2026-12-02）**：200 个候选 → **51 个可用源**，全量耗时 483 秒，
top 4 抽验有 2 条 m3u8 真能拉到分片。详见 [NOTES.md](NOTES.md)。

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

## 运行

```bash
python src/build_outputs.py                 # 完整跑一遍（约 8 分钟）
python src/build_outputs.py --limit 60      # 阶段二只探前 60 个
python src/build_outputs.py --offline       # 阶段一只用 data/ 缓存
python src/build_outputs.py --resume        # 阶段二复用已探结果
python src/build_outputs.py --skip-stage2   # 直接用现成 ranking_v1.json
```

单跑某一阶段：

```bash
python src/stage1_seeds.py
python src/stage2_probe.py --limit 50
python src/stage3_aggregate.py
python src/stage4_snapshot.py
```

Windows 直接双击 `run.cmd`。

### 自检

跑完看产物对不对，不用联网：

```bash
python tools/check_outputs.py       # 869~900 项：格式、rank 连续性、分数区间、去重、type、上限
python tools/check_workflow.py      # workflow 的缩进 / tab / 内嵌 heredoc 能否编译
```

抽验某个源的首集直链是不是真能播（联网）：

```bash
python tools/verify_play.py         # 取 top4 源的首集，确认 m3u8 能拉到分片
```

## 上传到 GitHub

见 [UPLOAD.md](UPLOAD.md)。仓库已经是一个可直接推送的目录，
`output/` 和 `snapshots/` 带了当天产物，推上去就能用；定时任务每天自动更新。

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

## 怎么喂给播放器（这是最容易踩的坑）

**单仓**：直接把 `output/单仓聚合.json` 当本地配置文件导入，或贴它的 URL。
每个站点是 `{"type": 1, "api": ".../provide/vod/"}`。

**多仓**：`多仓订阅.json` 里每条 `url` 必须是**一份配置文件的地址**，
不是接口地址 —— 填接口地址会让播放器逐个仓「按配置解析」接口，全部报解析失败。

本机没有公网发布地址，所以提供了本地静态服务：

```bash
python tools/serve_outputs.py            # 起服务，打印 LAN 地址和可用的子配置 URL
python tools/serve_outputs.py --write    # 顺便把 多仓订阅.json 的 urls 改成这些地址
```

TVBox 的「配置地址」填 `http://<LAN-IP>:8899/多仓订阅.json`（或单仓文件）即可。
注意 `--write` 写进去的是**当前 LAN IP**，换网络或关掉服务后这些地址就失效，
重新跑一次就行。

**有 GitHub 仓库**：让 CI 自己拼（workflow 里已设 `PUBLISH_BASE_URL`），
或本机手动：

```bash
python src/build_outputs.py --skip-stage1 --skip-stage2 \
  --base-url https://raw.githubusercontent.com/<user>/<repo>/main/output
```

## 四个阶段

**阶段一** 只消费现成 JSON，不爬站：
`awesome-zhuiju-free`（按 `category == "online_video"` 过滤，五项 1~5 分求均值）、
`ziyuanzhan/online.json`（自带 `api` 字段，比自己拼路径准）、
`ziyuanzhan/fastest.json`（速度排名做 tie-breaker）、
`rtian001/tvbox` 多仓配置里的 `sites[].api`（只抽 `type==3`）。
输出 200 个候选，带来源标签和 `api_guess`。

**阶段二** 每个源只打 **2 个请求**：
`ac=detail` 拿全字段（质量 + 覆盖率 + 按 `vod_time` 算新鲜度），
失败才追加一个兜底请求判断是不是 TVBox 订阅 / M3U。
并发 8，连接超时 5s / 读超时 12s，末尾对「连状态码都没拿到」的源做一轮低并发补救。

**阶段三** 输出三种格式（互不通用）：TVBox 多仓、TVBox 单仓、LibreTV。
跨源合并键是 `(normalize_title(title), year)`。

**阶段四** 用**往日**快照算 30 天稳定性，只做 tie-breaker，然后落今天的快照。

## 评分口径

```
freshness    = min(1, 前20条中24h内的条数 / 20)
coverage     = 0.4*log10(total)/log10(300000) + 0.3*min(1, 分类数/5) + 0.3*(2023年后占比)
quality      = 0.5*含m3u8 + 0.3*min(1, 线路数/3) + 0.2*标清/4K
reachability = 1.0（接口返回合法 JSON）
usability    = 0.45*ziyuanzhan收录 + 0.35*awesome收录 + 0.20*min(1, TVBox收录数/3)

final = fresh^0.4 × cov^0.3 × qual^0.3 + 0.1 × usability
```

硬过滤：`reachability ≥ 0.3`、`quality ≥ 0.01`、`total ≥ 500`。

实测这三项（freshness / quality）在「已能用的源」之间几乎没有分辨力，
真正拉开差距的是 coverage —— 这是数据本身的形状，不是权重问题。

## 相对原稿改了什么

原稿整体思路对，直接照抄跑不起来。以下是实测踩到的坑，按严重程度排：

0. **`type: 3` 是 Spider，不是苹果CMS**——这条会让产物**全部解析失败**。
   原稿注释写「`"type": 3  # MacCMS JSON API 常见约定`」，实际 TVBox 的类型是
   `0=XML / 1=JSON / 3=Spider / 4=JSON外链`，苹果CMS 必须是 **1**。写成 3 后
   播放器把每个源都当 Spider 找引擎，全部失败。
0. **多仓 `urls` 不能放接口地址**——必须指向配置文件（`{"sites":[...]}`）。
   原稿把接口塞进 `urls`，播放器逐个仓解析接口，也是全部失败。
1. **`h=24` 的新鲜度被页大小卡死**：`total` 才是 24h 更新条数，`list` 长度受页大小
   限制（20 或 10）。原稿数 `len(list)`，所有源的新鲜度都被系统性压低。
   更糟的是第二个请求紧跟第一个打过去，50 个源里 47 个当场被限流。
   **改成从 detail 的 `vod_time` 数，一次请求拿全。**
2. **并发把 `ac=detail` 打成假阴性**：全量 200 个跑 2 个可用，单跑 20 个跑 16 个。
   采集站按请求量限 IP，`detail` 响应大最先超时。修法见上（2 请求 + 低并发 + 补救轮）。
3. **`usability` 自己喂自己**：`libretv_urls` 是从 `ranked[:100]` 生成的，
   前 100 个源 100% 命中，等于给所有人加同一个常数。改用阶段一的外部信号。
4. **`coverage` 线性口径没区分度**：`total/20000` 对所有采集站都满分，改成对数。
5. **`{domain}` 拼 api 路径**：ziyuanzhan 每条自带 `api`（有的形如
   `https://jyzyapi.com/provide/vod/`，没有 `/api.php/`），拼错会把好源全判死。
6. **`import config` 在包内失败**：`from config import ...` 只在 `src/` 进了
   `sys.path` 时才成立，加了 `paths.py`。
7. **`from utils import dump_json, OUTPUT`**：`OUTPUT` 定义在 `config.py`。
8. **awesome 字段名不对**：没有 `type`/`status`，分类叫 `category`；评分是
   `scores.{more,speed,clean,stable,ease}`，没有 `overall` —— 原稿 v0 排序实际只按速度。
9. **`fastest.json` 的 `data` 是 list**，原稿按 dict 用。
10. **`_detail_rows` 从没被赋值**：阶段三读它做跨源合并，阶段二从没写过，恒为空。
11. **`build_cross_source_index` 里有个裸表达式 `sources`**（KeyError）。
12. **LibreTV 的 `detail` 填了 api 地址**，应该是站点主页。
13. **稳定性口径自相矛盾**：先落快照再算稳定性；且无历史时返回 1.0（第一天全员满血）。
14. **URL 里的中文没编码**：`多仓订阅.json` 塞进 `urllib` 抛 `'ascii' codec`。
15. **`status.json` 上游是 404**，保留常量但默认不拉。

## 已知限制

- 探测阶段 `verify=False`（部分站证书链不完整）。要严格校验请改 `probe_all`。
- 稳定性需要连续跑够天数才有意义，第一次跑 `stability_30d` 全是 `null`。
- `cross_source_index` 只基于每个源抽样 20 条，不是全库合并。
- **接口活着 ≠ 每部片能播**：抽验 4 条首集直链，2 条拿到真分片、1 条空清单、1 条连接重置。
- `vod_play_url` 里同一集可能同时给落地页和 m3u8（`$$$` 嵌套），取地址要优先挑 `.m3u8`。
- 国内网络下部分域名被安全软件拦（实测 ESET 拦 `360zy.com`），表现为 `not_auto`。
