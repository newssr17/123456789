# 实测记录（2026-12-01 晚 · 2026-12-02 上午 · 本机）

环境：Windows，Python 3.12.14（DSH 内置运行时），无 git，无系统 python。
上游抓取时间：2026-12-01 20:20 ~ 23:30（UTC+8）。

## 一、上游数据源

| 数据源 | 结果 | 备注 |
|---|---|---|
| `awesome-zhuiju-free/resources.json` | ✅ 200，165 KB，130 条 | `updated_at: 2026-11-30` |
| `ziyuanzhan/online.json` | ✅ 200，45 KB，62 条 | `timestamp: 2026-11-30 07:50:39` |
| `ziyuanzhan/fastest.json` | ✅ 200，14 KB，20 条 | `data` 是 **list**，不是 dict |
| `rtian001/tvbox/多仓订阅.json` | ✅ 200，1.5 KB，9 个子配置 | URL 含中文，必须 encode |
| `rtian001/tvbox/status.json` | ❌ **404** | 上游 README 写着，实际不存在 |

TVBox 9 个子配置里 7 个能拉到 `sites`，2 个（拾光多仓、挺好分享多仓）返回 0 个站点。
抽出 458 个 `type==3` 的 JSON 站点，去重后种子从 114 涨到 **338**。

最终：200 个候选 → **50 个可用源**。

## 二、MacCMS 接口实测

### 2.1 `pagesize` 有效，默认值各家不同

| 站点 | 默认 list 长度 |
|---|---|
| 暴风 / 新极品 / 无尽 | 20 |
| `apiyutu.com`、`apilsbzy1.com` | **10** |
| `aosikazy.com` | **50** |

### 2.2 `vod_time` 是判断新鲜度的钥匙

每条详情都带 `vod_time`（形如 `2026-12-01 21:30:00`），且 **list 按它倒序**。
所以「前 20 条里有几条在 24h 内」就是现成的新鲜度，不需要额外请求。

### 2.3 `vod_play_url` 的嵌套比想象中乱

`$$$` 分线路、`#` 分集，但**同一条目内部还会再出现 `$$$`**：

```
全集$https://1080p.huyall.com/play/e9r3MrBa$$$全集$https://1080p.huyall.com/play/e9r3MrBa/index.m3u8
```

前一个是落地页（HTML，1293 字节），后一个才是真清单。
按 `$$$` 先切再取第一个 http 会拿到**落地页**，必须优先挑含 `.m3u8` 的。

### 2.4 可播性抽验（top 4 源，取首集直链）

| 源 | m3u8 | 结果 |
|---|---|---|
| `huyazy.net` | `https://1080p.huyall.com/play/e9r3MrBa/index.m3u8` | 200，112 KB，43 个分片 |
| `ffzy5.tv` | `https://vod.ffzy-bofang.com/20261201/5366_2c79b73d/index.m3u8` | 200，97 字节（空清单，片子可能没源） |
| `jyzyapi.com` | `https://hd.kuktxu.com/play/bmZqgzAd/index.m3u8` | 200，96 KB，43 个分片 |
| `api.guangsuapi.com` | `https://v.gsuus.com/play/av2m4oXa/index.m3u8` | 连接被重置 |

结论：`api` 探通用 ≠ 每条片子都能播。索引只能保证接口活着、片子有条目，
真播还得逐条验（本次只抽了 4 条）。

## 三、导致「全部解析失败」的两个格式错误（2026-12-02 修）

用户反馈产物在播放器里全部解析失败。源本身是好的 —— 抽 top 6 用播放器实际会发的
`?wd=` 查询，全部 `200` 且 `n=8`：

```
huyazy.net        ?ac=detail&wd=庆余年 -> 200 n=8
ffzy5.tv          ...                  -> 200 n=8
jyzyapi.com       ...                  -> 200 n=8
```

所以问题在**产物格式**，两处都是我写错的：

### 3.1 `type: 3` 是 Spider，不是苹果CMS

原稿注释写的是 `"type": 3  # MacCMS JSON API 常见约定`，我照抄了。
查 LibreTV 的 `src/lib/tvbox-parser.ts` 才看到真正的映射：

```ts
/** TVBOX 站点类型：0=XML 接口，1=JSON 接口，3=Spider，4=JSON 外链 */
const SITE_TYPE_XML = 0;
const SITE_TYPE_JSON = 1;
const SITE_TYPE_SPIDER = 3;
const SITE_TYPE_API = 4;
```

而且 `collectVodSources()` 里 `type === SITE_TYPE_SPIDER` 一律按 spider 跳过
（理由是需要 `csp_xxx` 的 jar/js 引擎）。所以 50 个站点全被当成 Spider，
播放器去找根本不存在的引擎，表现就是**每个源都解析失败**。

修：苹果CMS 接口一律 `type: 1`；只有真 Spider（`api` 指向 `csp_` 引擎）才用 3。

### 3.2 多仓订阅的 `urls` 指向了接口，而不是配置文件

TVBox 多仓 `{"urls":[{"name","url"}]}` 里每个 `url` 必须是**一份配置文件**的地址。
我把 MacCMS 接口塞了进去，播放器逐个「按配置解析」这些接口，拿回的是
`{"code":1,"list":[...]}` 而不是 `{"sites":[...]}`，于是**每个仓都解析失败**。

修：把站点按 10 个一块切，落成 `output/configs/repo-NN.json`（每份是合法的
`{"sites":[...]}`），多仓索引只引用这些文件，且必须是公网可达前缀：

```bash
python src/build_outputs.py --base-url https://raw.githubusercontent.com/<user>/<repo>/main/output
```

没有 `--base-url` 时不再编造地址，`urls` 留空并写 `_note` 说明原因 ——
宁可什么都不给，也不给一份「看着有 50 个仓、点开全失败」的配置。

### 3.3 顺带加了护栏

修的过程中又踩到一次：某次全量探测**瞬时全断**（198/200 `ConnectError`，
几分钟后同样的域名又全部正常），把本来 50 个可用源的 `ranking_v1.json`
覆盖成了 2 个，后面三阶段全跟着废。

现在 `stage2` 里加了护栏：可用源 `< MIN_VIABLE_SOURCES(5)` 且上一份产物更多时，
不覆盖，改写到 `ranking_v1.rejected.json` 并以退出码 2 中止。

`tools/check_outputs.py` 也补了对应断言（之前只检查 `type in (0,1,3)`，
所以没拦住这个 bug）：

- 苹果CMS 站点的 `type` 必须是 `1`；`type==3` 时 `api` 必须指向 `csp_` 引擎
- 多仓 `urls` 必须 `.json` 结尾、且不能包含 `/api.php` 或 `provide/vod`
- 每个子配置文件必须真实存在、含非空 `sites`、条数与索引一致

## 四、四个真坑（按踩到的顺序）

### 坑 1：`h=24` 的新鲜度被页大小卡死

```
155api.com   h=24  total=72   list=20
apiyutu.com  h=24  total=188  list=10
```

原稿 `len(fresh["list"])` 只能拿到 20 或 10，除以饱和值 50 最多 0.4。
而且实测**第二个请求紧跟第一个打过去，50 个源里 47 个当场被限流**。
最后改成从 detail 的 `vod_time` 数，一次请求拿全。

### 坑 2：并发把 detail 打成假阴性（最耗时）

| 跑法 | 可用源 |
|---|---|
| 全量 200，并发 30 | 2 个 |
| 全量 200，并发 10 | 2 个 |
| 单跑 12 个 | 8 个 |
| 单跑 20 个 | 16 个 |

同样的域名，小批量全通、大批量全挂。串行复测 20 个：**20/20 全通**。
这些采集站按请求量做 IP 限流，`detail` 响应大最先超时，`list` 响应小反而能过，
所以症状是「list 200 但 detail 空」。

修复：每个源压到 **2 个请求**、并发 8、连接超时 5s/读 12s，
再加一轮只针对「连状态码都没拿到」的补救探测（并发 3，最多 60 个）。
最终 200 个候选 → 50 个可用，全量耗时 **489 秒**。

### 坑 3：`usability` 自己喂自己

原稿：

```python
libretv_urls = {s["url"] for s in build_libretv_sources(ranked)["sources"]}
if it["probe"]["api"] in libretv_urls: bonus += 0.5
```

`libretv_sources` 就是 `ranked[:TOP_N]` 生成的，前 100 个源 100% 命中，
等于给所有人加同一个常数。现在的 `usability` 只用阶段一收来的**外部**信号：
ziyuanzhan 收录（0.45）+ awesome 收录（0.35）+ 被几个 TVBox 订阅收录（0.20，3 个封顶）。

### 坑 4：`coverage` 的线性口径没有区分度

采集站总条目 3.5 万 ~ 34 万，原稿 `total/20000` 一到就满分，几乎所有源都是 1.0。
改成对数刻度（`log10(total)/log10(300000)`），现在分布是 0.91 ~ 0.99，能拉开一点。

## 五、评分口径最终版

```
freshness  = min(1, 前20条中24h内的条数 / 20)
coverage   = 0.4*log10(total)/log10(300000) + 0.3*min(1, 分类数/5) + 0.3*(2023年后占比)
quality    = 0.5*是否含m3u8 + 0.3*min(1, 线路数/3) + 0.2*是否标清/4K
reachability = 1.0（接口返回了合法JSON）
usability  = 0.45*ziyuanzhan收录 + 0.35*awesome收录 + 0.20*min(1, TVBox收录数/3)

final = fresh^0.4 * cov^0.3 * qual^0.3 + 0.1 * usability
```

实测分布：freshness 只有 0 / 1（活跃站前 20 条全在 24h 内），quality 只有 0.6 / 0.7，
coverage 0.91~0.99。也就是说**真正在拉开差距的是 coverage**，freshness 和 quality
在「已经能用的源」之间几乎没有分辨力 —— 这是数据本身的形状，不是权重问题。

## 六、网络侧两个外部干扰

1. **ESET 拦截**：`360zy.com` 报 `403 Blocked by ESET Security`（Tunnel 层拦的，
   不是站点返回的）。这类失败会污染排名，值得在 result 里单独标出来。
2. **证书**：部分采集站证书链有问题，`verify=True` 直接失败。探测用 `verify=False`。

## 七、pip 在本机不可用

```
PermissionError: [Errno 13] Permission denied:
  ...\.tmp\pip-unpack-xxxx\httpx-0.29.0-py3-none-any.whl.metadata
```

同样路径下 `os.makedirs` + 直接写文件 OK，只有 `tempfile.mkdtemp()` 出来的目录写不进去
（受限 token 拿不到该目录的 ACL）。

绕开：`tools/vendor_deps.py` 直接从 PyPI 下纯 python wheel 解压到 `.pylib/`，
运行时 `PYTHONPATH=.pylib`。11 个包全部成功。

## 八、产物

```
output/
├─ ranking_v0.json         200 个候选
├─ ranking_v1.json         51 个可用（+149 个 not_maccms 留档）
├─ ranking_final.json      回填 usability 后
├─ ranking_stable.json     最终产物
├─ 单仓聚合.json            51 个站点，type 全为 1  ← 本地导入直接用这个
├─ 多仓订阅.json            6 个仓，url 指向 configs/repo-NN.json
├─ configs/repo-01..06.json 多仓的子配置（每个 8~9 个站点）
├─ libretv_sources.json    51 条 {"sources": [...]}
├─ cross_source_index.json 720 个聚合键
└─ summary.json            Top20 速览
snapshots/2026-12-01.json  stable=50
snapshots/2026-12-02.json  stable=51
reports/                   排查中间数据（_rank / _verify / _probeall200 等）
```

多仓的 url 只能指向**配置文件**，且必须公网/LAN 可达。本机用：

```bash
python tools/serve_outputs.py --write     # 起静态服务并把 urls 写成本机 LAN 地址
```

有 GitHub 仓库时由 workflow 用 `PUBLISH_BASE_URL` 自动拼 raw 地址。
