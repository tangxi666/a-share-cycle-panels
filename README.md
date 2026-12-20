# A股周期面板集 · 全免费云上版

多个 A 股面板（创业板指顶底、沪深300、中证1000、化工/有色周期、红利等）统一托管：
Python 面板 → 云上定时取数计算 → 静态快照 JSON → 手机浏览器直接看。全链路 ¥0。

当前已接入：**创业板指顶部与底部判断面板**（`cyb_panel.py`）。
新增面板 = 复制一份面板脚本 + 一份导出器，前端按统一 schema 展示。

## 项目结构

```
a-share-cycle-panels/
├── cyb_panel.py            # 你的原版面板（未改动一行，可随时用本机最新版覆盖）
├── export_snapshot.py      # 快照导出器：build() → web/data/cyb.json + web/index.html（零依赖）
├── web/
│   ├── template.html       # H5 源码模板（改页面改这里；含 <!--SNAPSHOT_DATA--> 占位符）
│   ├── index.html          # ★ 生成的部署页面：内联当次快照，自包含、不依赖子资源请求
│   └── data/cyb.json       # 每日快照 JSON（与内联数据同一份，备用/接口化）
├── cache/                  # 数据缓存（Actions 会跨次保留，抓取失败时自动兜底）
├── tools/
│   └── pin-github-hosts.ps1  # github.com 不通应急：自动挑可用 IP 写 hosts
├── .githooks/pre-push      # push 前自动跑上面那个脚本
└── .github/workflows/daily.yml
```

> **为什么 index.html 要内联数据**：EdgeOne Pages 默认域名（`*.edgeone.run`/`*.edgeone.site`）
> 的预览链接带 `eo_tok` 校验参数，仅 3 小时有效，且对子资源请求（fetch data/cyb.json）
> 同样要求校验 —— 直接 fetch 会被 401 拦截、页面显示"快照加载失败"。
> 把快照直接嵌进 HTML 后，页面只发一次文档请求（本身就是带校验的入口），彻底绕开该限制。
> 绑定已备案自定义域名后 fetch 模式同样可用（页面里保留为兜底），双保险。

## 本地运行

```bash
python export_snapshot.py          # 生成 web/data/cyb.json + web/index.html（含内联快照）
# 改页面：改 web/template.html 后重跑上面的命令即可重新生成 index.html
# 想看 matplotlib 大图：python cyb_panel.py（需要安装 matplotlib）
```

然后直接用浏览器打开 `web/index.html` 即可。

## 部署到 GitHub（5 分钟）

1. 在 GitHub 新建一个 **public** 仓库（private 也能跑，但 Actions 免费分钟数有限额）
2. 把本目录全部推上去（`git init` 和 `core.hooksPath=.githooks` 已经做好）：

   ```bash
   git add -A
   git commit -m "init"
   git remote add origin https://github.com/tangxi666/a-share-cycle-panels.git
   git push -u origin main
   ```

3. 推送后 Actions 会自动跑一次；之后 **每个交易日北京时间 15:10**（UTC 07:10）自动跑：
   取数 → 计算 → 生成快照 → commit → 部署静态页
4. 仓库 Settings → Pages → Source 选 **GitHub Actions**，即可得到备用地址
   `https://tangxi666.github.io/a-share-cycle-panels/`（大陆多数网络打不开，仅备用/海外可用）

## 本机访问 github.com 抖动时的应急（已装好）

本机所在的移动宽带到 GitHub 部分 IP 的可达性会分钟级抖动，表现是"响应时间太长"。
已装好一套自动兜底：

- `tools/pin-github-hosts.ps1`：探测 10 个官方候选 IP（HEAD 请求 + 真实证书校验），
  把最快可用的写入 hosts 的标记块（`# >>> cyb-monitor github pin >>>`），并刷新 DNS 缓存。
  - 手动跑：`powershell -NoProfile -ExecutionPolicy Bypass -File tools\pin-github-hosts.ps1`
    （写 hosts 需要管理员，会弹 UAC）；加 `-Show` 只探测不写入。
  - 若 hosts 里固定的 IP 还通，直接退出，不改任何东西。
- `.githooks/pre-push`：**每次 `git push` 前自动跑一次**上面的脚本（`core.hooksPath` 已指到 `.githooks`）。
  hosts 里的 IP 当前可用时零打扰；失效时会弹一次 UAC 换新 IP，超时/取消也不会阻断 push。

清掉固定：删掉 hosts 里 `# >>> cyb-monitor github pin >>>` 到 `# <<< cyb-monitor github pin <<<` 三行即可。

### 定时修改

`.github/workflows/daily.yml` 里这行：`cron: "10 7 * * 1-5"` = UTC 07:10 = 北京 15:10，周一至五。
改成其它时间记得用 UTC 换算。法定节假日照跑无害（数据没变化时自动跳过 commit）。

## 手机访问（主出口，国内可达）

推荐 **EdgeOne Pages**（腾讯，免费，默认域名大陆可达性最好）：

1. EdgeOne 控制台 → Pages → 创建项目 → **导入 GitHub 仓库**
2. 输出目录填 `web`，无构建命令
3. 部署后得到 `https://<项目名>.edgeone.app/`，手机浏览器打开
4. **添加到主屏幕** → 以后点图标直达，等效 App

备选 Cloudflare Pages：同样连 GitHub 仓库、输出目录 `web`，免费，大陆可达性时好时坏。

## 已知事项

- **乐咕 PB**：接口需要先访问两个页面拿 cookie 才给 token 通过（面板代码已内置）。
  若 Actions 日志出现"抓取失败，沿用旧缓存"，说明乐咕对海外 IP 抽风——
  `cached()` 会自动用前一天缓存补位，不影响出结论；也可本地跑完 `export_snapshot.py`
  再 push（双轨，同一份 `web/data/cyb.json`，两者不冲突）。
- **Windows 本地跑提示 SSL 证书错误**（`CERTIFICATE_VERIFY_FAILED`）：个别网络/CA 环境对
  legulegu 的证书链校验不过。修复：`pip install pip-system-certs`（或给 urllib 配 certifi）。
- **Actions 定时延迟**：schedule 触发常延迟 5~30 分钟，对日更监控无影响。
- 快照很小（~25 KB），手机流量可忽略；页面带 localStorage 离线兜底，断网也能看上一次结果。

## 指标口径（与回测完全一致）

判定逻辑全部在 `cyb_panel.py` 的 `judge()` 内完成，`verdict` 原样下发。
H5 / 小程序端零计算逻辑，改阈值只改这一处。口径详见 `cyb_panel.py` 文件头注释。

> 本工具为量化研究用途，所有输出不构成投资建议。
