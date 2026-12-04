# src/config.py
"""共享配置：数据源 URL、阈值、路径。

实测依据（2026-12-01）：
  * awesome-zhuiju-free 的 resources[] 没有 type/status 字段，分类字段叫 category，
    取值即 "online_video"；评分是 scores.more / speed / clean / stable / ease（1~5），
    没有 overall；可访问性在 verification.status（verified / pending / ...）。
  * ziyuanzhan 的 online.json / fastest.json 每条都直接带 api / status / rating /
    resource_count / responseTime / todayUpdates / health，不需要再拼 api 路径。
  * rtian001/tvbox 只有 多仓订阅.json 可访问，status.json 是 404。
"""
import os
from pathlib import Path

SRC = Path(__file__).resolve().parent
ROOT = SRC.parent
DATA = ROOT / "data"
OUTPUT = ROOT / "output"
SNAPSHOTS = ROOT / "snapshots"

for p in (DATA, OUTPUT, SNAPSHOTS):
    p.mkdir(parents=True, exist_ok=True)

# ---------- 外部数据源 ----------
AWESOME_RESOURCES = (
    "https://raw.githubusercontent.com/laoma528/awesome-zhuiju-free/"
    "main/resources/resources.json"
)
ZIYUANZHAN_ONLINE = "https://mylazily.github.io/ziyuanzhan/data/online.json"
ZIYUANZHAN_FASTEST = "https://mylazily.github.io/ziyuanzhan/data/fastest.json"
TVBOX_MULTI = (
    "https://raw.githubusercontent.com/rtian001/tvbox/main/output/多仓订阅.json"
)
# 上游 README 里写的 status.json 实测是 404，保留常量但默认不拉
TVBOX_STATUS = (
    "https://raw.githubusercontent.com/rtian001/tvbox/main/status.json"
)
ENABLE_TVBOX_STATUS = False

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) tvhub-rank/1.0"
HTTP_TIMEOUT = 30.0

# ---------- MacCMS 探测 ----------
MACCMS_API_TMPL = "https://{domain}/api.php/provide/vod/"
# 连接和读取分开设：死域名在 connect 阶段就该放弃，别把 15 秒全用来等。
# 实测响应正常的站 detail 在 1.5~5s 内返回，12s 读超时够用。
PROBE_CONNECT_TIMEOUT = 5.0
PROBE_READ_TIMEOUT = 12.0
# 这些采集站按请求量做 IP 限流：同样 20 个源单独探 16/20 成功，
# 混在 200 个里探就几乎全失败。所以每个源只发 2 个请求，并发压到 8。
PROBE_CONCURRENCY = 8
# 补救轮的并发：只跑连接失败的少量源，慢一点没关系
RETRY_CONCURRENCY = 3
RETRY_MAX_ITEMS = 60
# 同一 host 连续请求之间的最小间隔（秒），避免瞬时打满
PROBE_HOST_GAP = 0.3
FRESHNESS_WINDOW_HOURS = 24
# 新鲜度改成从 detail 的前 20 条 vod_time 里数，省掉一次请求（见 stage2 注释）
FRESHNESS_SAMPLE = 20
USE_H24_FALLBACK = True

# detail 抽样：第一页默认 20 条，显式 pagesize 可以提高（实测支持，但更慢）
DETAIL_PAGESIZE = 20
DETAIL_SAMPLE = 100          # 质量评估最多看多少条（不足则全用）

# 阶段一最多放多少个候选进探测
STAGE1_CANDIDATES = 200
# 阶段三最多输出多少条
TOP_N = 100

# ---------- 评分阈值 ----------
HARD_FILTER = {
    "min_reachability": 0.3,
    "min_quality": 0.01,
    "min_total": 500,
}
# 新鲜度饱和点：现在统计的是「前 20 条里有几条在 24h 内」，上限就是样本数 20。
# 原稿写 50 是配 h=24 的 total 用的，口径变了这里必须跟着改。
FRESHNESS_SATURATION = 20
# 覆盖率里的总条目数用对数刻度对比这个量级（再大就算满分）
COVERAGE_TOTAL_SATURATION = 300000
QUALITY_LINE_SATURATION = 3    # 3 条及以上播放线路视为满分

STABILITY_DAYS = 30

# 护栏：一轮探测若可用源少于这个数，且上一份产物更多，就判定为环境异常、拒绝覆盖
MIN_VIABLE_SOURCES = 5

# ---------- 发布 / 多仓 ----------
# 多仓订阅里的 url 必须指向**配置文件**的公网地址，所以需要知道产物会被发布到哪。
# GitHub Actions 里会用 github.repository 自动拼出来（见 workflow），本机跑需要显式传
#   python src/build_outputs.py --base-url https://raw.githubusercontent.com/<user>/<repo>/main/output
PUBLISH_BASE_URL = os.environ.get("PUBLISH_BASE_URL", "").strip() or None
REPO_CHUNK_SIZE = 10          # 每个子配置文件放几个站点
CONFIGS_DIR = OUTPUT / "configs"

# ---------- 落盘文件名 ----------
F_V0 = OUTPUT / "ranking_v0.json"
F_V1 = OUTPUT / "ranking_v1.json"
F_FINAL = OUTPUT / "ranking_final.json"
F_STABLE = OUTPUT / "ranking_stable.json"
F_TVBOX_MULTI = OUTPUT / "多仓订阅.json"
F_TVBOX_SINGLE = OUTPUT / "单仓聚合.json"
F_LIBRETV = OUTPUT / "libretv_sources.json"
F_CROSS = OUTPUT / "cross_source_index.json"