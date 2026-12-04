# 上传到 GitHub

这个目录已经是一个可直接推送的仓库根。没有 `node_modules`、没有 `.pylib`、
没有本机缓存，`output/` 和 `snapshots/` 里带了一份当天生成的产物，所以**推上去就能用**。

## 包里有什么

```
maccms-ranking/
├─ .github/workflows/update.yml   每天 09:00(北京) 自动跑并提交产物
├─ .gitignore  .gitattributes  LICENSE(MIT)
├─ README.md   NOTES.md           说明 + 实测记录
├─ run.cmd                         Windows 一键跑
├─ requirements.txt
├─ src/                           四阶段代码
├─ tools/                         vendor_deps / serve_outputs / check_outputs / check_workflow / verify_play / show_rank
├─ output/                        产物 + configs/ 多仓子配置
└─ snapshots/                     每日快照
```

**没有**打进去：`.pylib/`（依赖，11 个包）、`data/`（上游缓存，每次重拉）、
`reports/`（排查中间数据）、`__pycache__`。

## 方式一：网页上传（不需要装 git）

1. 新建仓库 → 名字随意（如 `maccms-ranking`），**不要**勾选 Add README/LICENSE/gitignore。
2. 在仓库页点 **Add file → Upload files**。
3. 把本目录里的**所有内容**（连同 `.github`、`output` 这些文件夹一起）拖进去。
   - Windows 资源管理器默认不显示以 `.` 开头的文件夹，先在「查看」里勾上「隐藏的项目」，
     否则 `.github/workflows/update.yml` 会漏传，定时任务就不会跑。
   - 网页上传**单个文件上限 25 MB**，本包最大的文件约 530 KB，没问题。
4. Commit changes。

## 方式二：git 命令行

```bash
cd maccms-ranking
git init -b main
git add -A
git commit -m "init: 四阶段影视源排名流水线"
git remote add origin https://github.com/<你的用户名>/maccms-ranking.git
git push -u origin main
```

## 方式三：gh CLI

```bash
cd maccms-ranking
gh repo create maccms-ranking --public --source=. --remote=origin --push
```

## 推上去之后必须做的一步

**给 Actions 写权限**，否则每天的自动提交会失败：

> Settings → Actions → General → Workflow permissions → 选 **Read and write permissions** → Save

然后到 **Actions → update-ranking → Run workflow** 手动跑一次验证。
跑完仓库里的 `output/` 会被 CI 的产物覆盖（这是设计如此）。

## 仓库信息建议

- 描述：`把公开的苹果CMS接口探测、评分、聚合成 TVBox/LibreTV 订阅，四阶段可重复执行`
- Topics：`tvbox` `libretv` `maccms` `python` `github-actions`
- 要不要 Public：**产物里是一堆采集站接口地址**，公开前请自己确认合规风险。
  Private 仓库的 raw 链接需要带 token，TVBox 反而拉不到，这点要权衡。

## 推上去之后怎么用

多仓订阅里的 `url` 必须是配置文件的公网地址。CI 里已经用
`PUBLISH_BASE_URL=https://raw.githubusercontent.com/${{ github.repository }}/${{ github.ref_name }}/output`
自动拼好了，所以直接取：

```
https://raw.githubusercontent.com/<user>/<repo>/main/output/多仓订阅.json
https://raw.githubusercontent.com/<user>/<repo>/main/output/单仓聚合.json
https://raw.githubusercontent.com/<user>/<repo>/main/output/libretv_sources.json
```

> 仓库里这份 `output/多仓订阅.json` 是本机生成的（`urls` 为空，带 `_note`），
> 因为打包时不知道你的用户名/仓库名。**CI 跑一次之后它就会被填成真实地址。**

本地想立刻验证多仓能不能用，不用等 CI：

```bash
python tools/serve_outputs.py --write    # 起本地服务并把 urls 写成本机 LAN 地址
```

## 体积会慢慢涨

每天一次提交，`snapshots/` 每次约 10 KB，`output/` 每次约 1.5 MB（内容变化不大但文件整体重写）。
一年下来 `output/` 的 git 历史会到几百 MB。两种处理：

- 定时清理旧快照（保留最近 90 天）；
- 或者把 `output/` 移出仓库，只发布到 GitHub Pages / Release 资产。

仓库单文件 100 MB、仓库建议 < 1 GB 的硬限制目前远远够用，但值得提前想清楚。
