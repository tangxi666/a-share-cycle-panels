# A股周期面板集 · 全免费云上版

多个 A 股面板（创业板指顶底、沪深300、中证1000、化工/有色周期、红利等）统一托管：
每个面板 **独立目录、独立计算、独立页面** → 云上定时取数计算 → 自包含静态页面 → 手机浏览器直接看。全链路 ¥0。

当前已接入（`panels/` 下）：

| 主题 | 面板 | 目录 | 代码 | 档位体系 |
|---|---|---|---|---|
| 大盘 | 市场宽度与资金温度 | `panels/market/` | 000985（中证全指）+ 申万三级/二级行业 | 徽章状态（量能 · 杠杆 · 风格 · 大小盘，由 `state_of()` 实时判定） |
| 宽基 | 创业板指 | `panels/cyb/` | 399006 | top / warn / watch / mid / heavy / buy / diverge / conflict … |
| 宽基 | 沪深300 | `panels/hs300/` | 000300 | warn / watch / deep / heavy / buy / low / mid / none |
| 周期 | 基础化工 | `panels/chem/` | 801030（申万一级） | bottom / reduce / top / mid / na（PB 分位 × 化工PPI 分位） |
| 周期 | 有色金属 | `panels/nonferrous/` | 801050（申万一级） | bottom / mid / top / na（PB 分位 × 铜金比 × 冶炼PPI 分位） |
| 周期 | 半导体 | `panels/semi/` | 801081（申万二级） | bottom / mid / pending / top / na（PB 分位 × 电子存货分位 × 电子设备PPI，带滞回） |
| 周期 | 造纸 | `panels/paper/` | 801143（申万二级） | bottom / mid / na（PB 分位 × 造纸PPI 分位；顶部区仅图上标注） |
| 周期 | 白酒 | `panels/baijiu/` | 399997（中证指数） | bottom / mid / reduce / top / na（PB 扩张分位 × 白酒PPI 同比；顶部需连续 2 月确认） |
| 周期 | 航运（中远海控） | `panels/shipping/` | 601919（个股） | bottom / mid / top / na（PB 分位 × 单季营收同比分位） |
| 周期 | 电解铝 | `panels/aluminum/` | 850551（申万三级「铝」） | bottom_c / bottom_w / mid / top_w / top_c / na（PB 扩张分位 + 连续 2 月确认） |
| 红利 | 515180（红利ETF） | `panels/dividend/` | 515180（ETF） | buy / sell / none（8 买点 + 3 卖点 + 2 提示，日频做T时机；卖点优先） |
| 宏观 | 国内宏观经济 | `panels/macro/` | 宏观指标 | double / policy / val / none / na（政策底 × 估值底是否共振） |
| 宏观 | 美元美债走势 | `panels/usdust/` | 美元指数/美债/中债 10Y | 走势展示（美元指数月线 + 美债/中债 10Y 日线 + 中美利差） |
| 策略 | ETF动量策略 | `panels/etf_momentum/` | 159915 / 159589 / 159934（ETF） | 回测跟踪（三选一 20 日动量轮动，每日收盘调仓，永不空仓；无档位徽章） |
| 策略 | 可转债双低 · V2 精简 | `panels/cb_double_low/` | 沪深上市可转债（.NQ 除外） | 回测跟踪（公告口径退出 + 估值温度降仓 + 30 只等权，每周最后交易日收盘调仓；无档位徽章） |

访问入口：`web/index.html` 是 **总览页**（大盘 / 宽基 / 周期 / 红利 / 宏观 / 策略 六个主题 → 按钮跳转各面板页面）。

## 项目结构

```
a-share-cycle-panels/
├── panels/                        # 每个面板一个独立目录（逻辑完全隔离）
│   ├── market/                    #   大盘 · 市场宽度与资金温度（量能 / 杠杆 / 结构 / 行业榜 / 月K）
│   │   ├── market_temp_panel.py   #     计算脚本（取数 + 计算 + state_of 状态判定）
│   │   ├── adapter.py             #     build() → 快照 JSON + 展示文案
│   │   └── template.html          #     H5 模板（4 图 + 行业涨幅榜切换表）
│   ├── cyb/                       #   创业板指面板
│   │   ├── cyb_panel.py           #     原版计算脚本（未改动一行）
│   │   ├── adapter.py             #     build() → 快照 JSON 的格式转换（不含计算）
│   │   └── template.html          #     该面板的 H5 模板（含 <!--SNAPSHOT_DATA--> 占位符）
│   ├── hs300/                     #   沪深300面板（同上三件套）
│   │   ├── hs300_panel.py
│   │   ├── adapter.py
│   │   └── template.html
│   ├── chem/                      #   基础化工面板（同上三件套）
│   │   ├── chem_panel.py
│   │   ├── adapter.py
│   │   └── template.html
│   ├── nonferrous/                #   有色金属面板（同上三件套）
│   │   ├── nonferrous_panel.py
│   │   ├── adapter.py
│   │   └── template.html
│   ├── semi/                       #   半导体面板（同上三件套）
│   │   ├── semi_panel.py
│   │   ├── adapter.py
│   │   └── template.html
│   ├── paper/                      #   造纸面板（同上三件套）
│   │   ├── paper_panel.py
│   │   ├── adapter.py
│   │   └── template.html
│   ├── baijiu/                     #   白酒面板（同上三件套）
│   │   ├── baijiu_panel.py
│   │   ├── adapter.py
│   │   └── template.html
│   ├── shipping/                   #   航运（中远海控）面板（同上三件套）
│   │   ├── shipping_panel.py
│   │   ├── adapter.py
│   │   └── template.html
│   ├── aluminum/                   #   电解铝面板（同上三件套）
│   │   ├── aluminum_panel.py
│   │   ├── adapter.py
│   │   └── template.html
│   ├── dividend/                   #   红利ETF 515180 做T买点/卖点面板
│   │   ├── dividend_515180.py      #     原版计算脚本（未改动一行）
│   │   ├── adapter.py
│   │   ├── template.html
│   │   └── data/                   #     静态输入（入库）+ 行情 CSV 缓存（不入库，走 Actions cache）
│   │       ├── nav_515180.csv      #       分红明细（除息日/每份金额，减法式前复权用）
│   │       └── valuation_monthly.csv #     中证红利 PE / 10Y国债 / 成交额占全指（月度，2011-07 起）
│   ├── macro/                      #   国内宏观经济面板（四层：社融 / 利率曲线 / 指标表 / 结论）
│   │   ├── macro_panel.py          #     计算脚本（原版 + 5 处边界修复 + 10Y国债接口路径修复）
│   │   ├── adapter.py
│   │   └── template.html
│   ├── usdust/                     #   美元美债走势面板（美元指数 / 美债中债 10Y / 中美利差）
│   │   ├── usd_ust_chart.py        #     计算脚本（修复版：标注坐标/动态年份/缓存回退/分页完整性）
│   │   ├── adapter.py
│   │   └── template.html
│   ├── etf_momentum/               #   策略 · ETF动量策略（三只 ETF 20 日动量轮动回测）
│   │   ├── etf_momentum_panel.py   #     计算脚本（腾讯日K + 天天基金分红 → 自建前复权 → 逐日回测）
│   │   ├── excel_out.py            #     滚动 Excel 渲染（总览 / 各年份 / 交易记录 / 规则说明）
│   │   ├── adapter.py              #     build() → 快照 JSON
│   │   └── template.html           #     H5 模板（资金曲线 + 年度对比 + 年份页签 + 交易记录 + 规则）
│   └── cb_double_low/              #   策略 · 可转债双低 V2 精简（公告口径退出 + 温度降仓 + 30 只）
│       ├── cb_data.py              #     数据层（腾讯日K + 东财估值/列表 + 中证官网 000832 + 深交所日历 + 缓存）
│       ├── cb_double_low_panel.py  #     回测引擎（公告口径退出 / 最后交易日推算 / 周五调仓 / 汇总）
│       ├── panel_v2.py             #     V2 精简/严格/原版对比 + 11 项一致性自检 + 温度规则 + 快照组装
│       ├── adapter.py              #     make_snapshot() → 快照 JSON
│       └── template.html           #     H5 模板（温度图 + 资金曲线 + 持仓/推演/排名/对照 + 年份/交易/规则页签）
├── export_snapshot.py             # 导出器：遍历 panels/* → web/data/<id>.json + web/<id>.html
├── web/                           # 部署目录（EdgeOne 输出目录 = web）
│   ├── index.html                 #   总览页（手写静态：大盘/宽基/周期/红利/宏观/策略主题 + 按钮）
│   ├── market.html                #   ★ 生成：市场宽度与资金温度自包含面板页（内联快照）
│   ├── cyb.html                   #   ★ 生成：创业板指自包含面板页（内联快照）
│   ├── hs300.html                 #   ★ 生成：沪深300自包含面板页（内联快照）
│   ├── chem.html                  #   ★ 生成：基础化工自包含面板页（内联快照）
│   ├── nonferrous.html            #   ★ 生成：有色金属自包含面板页（内联快照）
│   ├── semi.html                  #   ★ 生成：半导体自包含面板页（内联快照）
│   ├── paper.html                 #   ★ 生成：造纸自包含面板页（内联快照）
│   ├── baijiu.html                #   ★ 生成：白酒自包含面板页（内联快照）
│   ├── shipping.html              #   ★ 生成：航运（中远海控）自包含面板页（内联快照）
│   ├── aluminum.html              #   ★ 生成：电解铝自包含面板页（内联快照）
│   ├── dividend.html              #   ★ 生成：红利ETF 515180 自包含面板页（内联快照）
│   ├── macro.html                 #   ★ 生成：国内宏观经济自包含面板页（内联快照）
│   ├── usdust.html                #   ★ 生成：美元美债走势自包含面板页（内联快照）
│   ├── etf_momentum.html          #   ★ 生成：ETF动量策略自包含面板页（内联快照）
│   ├── cb_double_low.html         #   ★ 生成：可转债双低 V2 精简自包含面板页（内联快照）
│   └── data/                      #   各面板每日快照 JSON（备用/接口化）
│       ├── market.json
│       ├── cyb.json
│       ├── hs300.json
│       ├── chem.json
│       ├── nonferrous.json
│       ├── semi.json
│       ├── paper.json
│       ├── baijiu.json
│       ├── shipping.json
│       ├── aluminum.json
│       ├── dividend.json
│       ├── macro.json
│       ├── usdust.json
│       ├── etf_momentum.json
│       └── cb_double_low.json
├── edge-functions/api/cron-dispatch.js  # EdgeOne 边缘函数：定时调 GitHub workflow_dispatch（token 读环境变量 GITHUB_PAT）
├── edgeone.json                   # 输出目录 web + schedules 定时任务（工作日 16:00 Asia/Shanghai 触发 /api/cron-dispatch）
├── tools/build_dividend_inputs.py # 重建红利面板两个静态输入（分红明细 / 估值月度表）
├── tools/pin-github-hosts.ps1     # github.com 不通应急：自动挑可用 IP 写 hosts
├── .githooks/pre-push             # push 前自动跑上面那个脚本
└── .github/workflows/daily.yml    # 每个交易日 16:00 自动跑全部面板（外部 cron 触发 + schedule 兜底）
```

> **为什么面板页要内联数据**：EdgeOne Pages 默认域名（`*.edgeone.run` / `*.edgeone.site`）的
> 预览链接走 `eo_token`/`eo_time` cookie 校验；子资源请求（fetch `data/xxx.json`）会被拦成 401
> （页面报"快照加载失败"）。把快照直接嵌进 HTML 后，页面只发一次文档请求即可显示全部内容。

## 本地运行

```bash
python export_snapshot.py          # 遍历 panels/：生成 web/data/<id>.json + web/<id>.html
# 改页面：改 panels/<id>/template.html 后重跑上面的命令即可
# 单面板命令行调试（需要 matplotlib 才出图）：
python panels/market/market_temp_panel.py
python panels/cyb/cyb_panel.py
python panels/hs300/hs300_panel.py
python panels/chem/chem_panel.py
python panels/nonferrous/nonferrous_panel.py
python panels/semi/semi_panel.py
python panels/paper/paper_panel.py
python panels/baijiu/baijiu_panel.py
python panels/shipping/shipping_panel.py
python panels/aluminum/aluminum_panel.py
python panels/dividend/dividend_515180.py
python panels/macro/macro_panel.py
python panels/usdust/usd_ust_chart.py
python panels/etf_momentum/etf_momentum_panel.py   # 另生成 out/ 下滚动 Excel（需 openpyxl）；web 页走 export_snapshot.py
python panels/cb_double_low/panel_v2.py            # 可转债双低：刷新数据 + 回测 + 11 项自检 + 打印摘要（--offline 只用缓存）
# 更新红利面板静态输入（分红/估值）：python tools/build_dividend_inputs.py
```

然后浏览器打开 `web/index.html` 即可（本地 `python -m http.server` 更佳）。

## 新增一个面板

1. `panels/<新id>/` 放三样东西：
   - `<新id>_panel.py`：原版计算脚本（原样放，不修改）
   - `adapter.py`：`META` + `make_snapshot()`（调 `build()`，只做「dict → 按 months 对齐数组」的格式转换；
     需要画动态阈值线的在这里用面板原函数预算好，如 `q_roll`/`q_expand`）
   - `template.html`：H5 模板（套用现有模板样式，改标题/表格/图表；必须有 `<!--SNAPSHOT_DATA-->` 占位符）
2. `python export_snapshot.py` 会自动发现并导出（无需改导出器）
3. `web/index.html` 总览页里加一个 `<a class="pbtn" href="<新id>.html">` 按钮
4. `.github/workflows/daily.yml` 的缓存路径（`panels/<新id>/cache`）按需补一行

## 定时任务

- 目标：**周一至周五 北京时间 16:00** 自动更新（比 15:10 晚，给申万/统计局/东财等
  数据源留出当日数据落库时间；法定节假日照跑无害，数据没变化时 commit 自动跳过）
- **宏观主题两个面板（`macro` 国内宏观经济 / `usdust` 美元美债走势）仅每周五 16:00 更新一次**：
  实现方式是 `export_snapshot.py` 在 GitHub Actions（`GITHUB_ACTIONS=true`）中按北京时间判断，
  周一至周四自动跳过这两个面板并保留上周五快照；周五正常全量导出
  （周五班次若被 GitHub 兜底 schedule 延迟到周六凌晨执行，也照常更新）。
  本地手动运行 `python export_snapshot.py` 默认全部导出（不受限，也可 `FORCE_ALL_PANELS=1` 强制全量）。
- 每次运行：取数 → 计算 → 写快照与页面 → commit → EdgeOne 自动重新部署
  （commit 后约 6 秒即出新构建）

### 主触发：EdgeOne Makers 定时任务 → 边缘函数 → GitHub `workflow_dispatch`（免费、准点）

> 为什么不用 GitHub 自带 `schedule` 当主触发：GitHub 的 `schedule` 是尽力而为队列，实测本仓库
> 曾把 15:10 的班次延迟到 22:56 或次日 00:49 才跑（迟到 8~10 小时），当天甚至不出现。

仓库里已经放好两样东西（推送到 main 后 EdgeOne 自动部署即生效）：

- `edgeone.json`：`schedules` 配置 `cron: "0 16 * * 1-5"`、`timezone: "Asia/Shanghai"`、
  `path: "/api/cron-dispatch"`、`method: "POST"`
- `edge-functions/api/cron-dispatch.js`：收到触发后带 token 调
  `POST https://api.github.com/repos/tangxi666/a-share-cycle-panels/actions/workflows/daily.yml/dispatches`
  （body `{"ref":"main"}`），返回 GitHub 状态（204 = 成功）

**一次性配置（必须做）**：

1. 新建 GitHub **Fine-grained PAT**：只勾仓库 `tangxi666/a-share-cycle-panels`，
   权限只给 **Actions: Read and write**（旧 token 建议吊销）。
2. 腾讯云 EdgeOne Makers 控制台 → 项目 `a-share-cycle-panels` → **项目设置 → 环境管理** →
   **生产** 环境点编辑 → **环境变量** 添加：
   - 变量名 `GITHUB_PAT`，值 = 上一步的 Fine-grained PAT（保存）
3. 环境变量只对新部署生效 → 在控制台点一次 **重新部署**（或等下一次提交触发部署）。
4. 测试：部署完成后访问 `https://<生产域名>/api/cron-dispatch`（浏览器打开即可），
   成功返回 `{"ok":true,"upstream_status":204,...}`；同时 GitHub Actions 立刻多一条
   `workflow_dispatch` 运行，几分钟后 EdgeOne 出现新构建。
   - 若返回 `missing env GITHUB_PAT`：环境变量没配或没重新部署
   - `upstream_status` 401：token 错；403：token 权限不对

### 备用触发：GitHub Actions `schedule`（可能延迟数小时）

- `.github/workflows/daily.yml` 仍保留 `cron: "0 8 * * 1-5"`（UTC 08:00 = 北京 16:00）作兜底；
  它可能迟到数小时造成重复构建；确认主触发稳定后可删掉 `schedule:` 段，只留 `workflow_dispatch`。
- 手动触发：Actions 页面 → `daily-update` → **Run workflow**
- 备选外部 cron：cron-job.org（免费）建任务在 16:00 POST 同一个 GitHub dispatch 接口
  （Headers：`Accept: application/vnd.github+json`、`Authorization: Bearer <PAT>`、
  `X-GitHub-Api-Version: 2022-11-28`；Body `{"ref":"main"}`；返回 204 即成功）。

## 通道 / 部署

- 主出口：**EdgeOne Pages**（免费）→ 连接 GitHub 仓库 → 输出目录 `web` → 手机浏览器打开预览链接、
  添加到主屏幕。默认域名预览链接 3 小时有效（每次在控制台「预览」可刷新）；长期入口需已备案自定义域名。
- 备用出口：GitHub Pages（Settings → Pages → Source: GitHub Actions）。大陆多数网络不可直连，仅备用。
- 仓库根 `edgeone.json`：`{"outputDirectory":"web"}`，钉死输出目录（防止控制台配置偏差）。

## 本机访问 github.com 抖动时的应急（已装好）

本机所在的移动宽带到 GitHub 部分 IP 的可达性会分钟级抖动，表现是"响应时间太长"。
已装好一套自动兜底：

- `tools/pin-github-hosts.ps1`：探测 10 个官方候选 IP（HEAD 请求 + 真实证书校验），
  把最快可用的写入 hosts 的标记块（`# >>> cyb-monitor github pin >>>`），并刷新 DNS 缓存。
  - 手动跑：`powershell -NoProfile -ExecutionPolicy Bypass -File tools\pin-github-hosts.ps1`
    （写 hosts 需要管理员，会弹 UAC）；加 `-Show` 只探测不写入。
  - 若 hosts 里固定的 IP 还通，直接退出，不改任何东西。
- `.githooks/pre-push`：**每次 `git push` 前自动跑一次**上面的脚本（`core.hooksPath` 已指到 `.githooks`）。

清掉固定：删掉 hosts 里 `# >>> cyb-monitor github pin >>>` 到 `# <<< cyb-monitor github pin <<<` 三行即可。

## 已知事项

- **乐咕 PB/PE**：接口需要先访问页面拿 cookie 才给 token 通过（面板代码已内置）。
  若 Actions 日志出现"抓取失败，沿用旧缓存"，说明乐咕对海外 IP 抽风——
  `cached()` 会自动用前一天缓存补位，不影响出结论；也可本地跑完 `export_snapshot.py` 再 push。
- **Windows 本地跑提示 SSL 证书错误**（`CERTIFICATE_VERIFY_FAILED`）：个别网络/CA 环境对
  legulegu 的证书链校验不过。修复：`pip install pip-system-certs`（或给 urllib 配 certifi）。
- **国家统计局（data.stats.gov.cn）**：化工 PPI 与辅助指标走统计局 V2.0 接口。本机 Python 若报
  `CERTIFICATE_VERIFY_FAILED`，同属本机证书链问题（curl / Actions 正常），不影响云端定时任务。
  面板 `cached()` 在抓取失败时沿用旧缓存（各面板 `panels/<id>/cache/`，Actions 跨次缓存）。
- 化工面板 `chem_panel.py` 里的 `fetch()` 在分页抓取失败时会直接放弃本次更新（防月份断层）；
  `chem_aux` 辅助指标仅展示，缺失不影响档位。
- **有色金属面板**：PB 来自申万 801050，铜金比 = 新浪期货沪铜 CU0 ÷ 沪金 AU0，冶炼PPI 来自统计局
  （推后 1 月），美元指数东财 100.UDI 仅展示。分位在「完整原始序列」上算 as-of（铜金比 2008 起、
  PPI 2007 起，滚 36/60 月）。辅助指标含申万二级行业 PB（工业金属/贵金属/能源金属，仅展示）。
  `tier_of` 分三档：底部区 PB<30% 且 铜金比<25%；顶部确认 PB≥70% 且 冶炼PPI≥50%；其余中间区。
  铜金比近 24 个月有 ≥22 个月分位 <25% 时会把「过滤失效」提示写进 verdict.notes（照 `cg_warning`）。
- **半导体面板**：申万二级 801081 PB；电子产成品存货（统计局 V2.0）与电子设备 PPI 均按发布滞后 1 个月对齐；
  PPI 用绝对水平（>100 转正）而非分位；四档带滞回：底部区 PB<33%（存货≥67% 否决）｜高位待确认 PB≥67% 且 PPI≤100｜
  顶部确认 PB≥67% 且 PPI>100（进入顶部后 PB 跌破 50% 或 PPI≤100 才退出）。verdict 里带 `tier_seq` 滞回序列、
  `tier_margin` 边界余量、`tier_stat`/`cell_stat` 历史样本统计（含 MIN_N 门槛）与 `analogs` 最相似历史月份。
  辅助指标：产能利用率 / 产成品存货 / 集成电路产量（仅展示）。
- **造纸面板**：申万二级 801143 PB 分位 × 造纸PPI 分位（统计局 V2.0，注意 2013 年前用「造纸及纸制品业」、
  2014 起「造纸和纸制品业」两个 cid；PPI/存货/固投统一按发布滞后 1 个月对齐）。正式区间只有「底部区
  (PB<33% 且 PPI<50%) / 中间区」；顶部区（PB≥50% 且 PPI≥67%）只在图上紫色标注、不进结论。
  面板带数据新鲜度守卫（STALE_LIMITS 分源设置：指数/PPI 2 月，存货/固投 3 月），超限关闭对应结论位。
  ④ 的三个底部必要条件（库存见底/供给收缩/浆价止跌，`compute_conditions`）与历史区间统计（`zone_stats`）、
  24 月 Spearman ρ（`rho`）都原样进 verdict；页面只展示不算。
- **白酒面板**：中证白酒 399997 的 PB / PE 扩张分位（乐咕；全历史、最少 60 个月）+ 酒饮料制造业 PPI 同比
  （统计局，2014-01 起，滞后 1 个月）。档位：底部区 PB 扩张分位<30% 且 PPI<101；顶部确认 PB≥80% 且 PPI≥101
  且**连续 2 个月**（`top_conf`，单月归中间区）；减仓区 PB≥80% 且 PPI<101 或缺失；其余中间区。
  引擎结论走 `verdict()`（档位优先），拐点四条规则（批价止跌 / 回款改善 / 出厂价企稳 / 报表收窄，
  `inflection_flags`）只影响底部区能否升级为「底部确认」。辅助指标另含：飞天茅台批价（bebuffett JSON，
  2021-08 起）、产成品存货、合同负债同比（18 家财表，东财 F10）、规上酒饮茶营收/利润、基金持股占流通市值、
  股息率(申万 801125)−10Y 国债、白酒产量（统计局）。PE 只做参照，不进分档。
- **航运面板（中远海控 601919）**：跟踪中远海控（不跟申万航运/油轮）；后复权 = 新浪等比复权因子 × 不复权收盘
  （含分红；报价仅显示）。两个维度：东财 PB_MRQ 月末、单季营收同比（东财累计营收做差；按**法定披露截止月**
  才使用：一季报 4 月、半年报 8 月、三季报 10 月、年报次年 4 月；4 月同有年报+一季报取报告期更晚）。
  滚动分位 60 月/最少 36 月，同值用中位秩（小于+半个等于）。档位：底部区 PB 分位<30% 且 营收分位<50%；
  顶部确认 两者都 ≥66.7%；其余中间区（缺一个不定档）。verdict 里带贴线（`flip`：当前 PB/营收走到窗口内
  哪个价位换档）、窗口敏感性（36/48/60/72/84 月）、Spearman 相关（12/24 月）、按档位统计（段首 24 月收益、
  期间低点）以及 CCFI 综合指数（航交所公开页只有本期/上期，仅展示）。样本仅 48 个满 24 月月份（覆盖 2021 一轮）。
- **电解铝面板（申万三级 850551）**：档位只用 PB 扩张分位（**2017-04 起**扩张分位、最少 24 个月；2019-03 起可判定）：
  底部区 <30% / 顶部确认 ≥80% / 其余中间区；结论状态机 `verdict_of()` 带持续性（连续 2 个月同侧才「确认」，
  首月只报「待确认」：`bottom_c / bottom_w / top_c / top_w / mid / na`）。拐点确认 5+5（`inflection_flags` /
  `inflection_flags_top`，需求 flag 用汽车产量同比）+ 底部拐点（`turn_flags_bottom`，翻转≥1 项且 PB<50%）只做验证。
  成本验证 = 铝价 vs 模型完全成本（1.93×氧化铝 + 13500kWh×0.45 + 0.45t×4500 + 其他1000，电价/阳极/其他是假设值）
  + 价差；库存 = SHFE 仓单（2014-12 至今，2025-11-18 起网页版）+ 滚动 60 月分位；需求 = 新能源车/光伏/汽车产量同比；
  供给 = 原铝产量同比 + 有色冶炼产能利用率（季度）。辅助现货 = 生意社现期表。已知缺口：社会库存、运行产能、
  分省电价、LME 库存（付费/JS 渲染）。
  > 运维注：**电解铝首轮缓存已随仓库内置**（`panels/aluminum/cache/*.json`，`git add -f` 强行入库）。
  > SHFE 仓单 145 个月在 GitHub runner 冷抓约 28 分钟（每次请求 ~2s 且月末遇周末/假期要回退重试）；
  > Actions 首次成功后会写入自己的 cache（panel-cache-*），之后每天只补当月/上月，几秒到几十秒。
- **红利面板（红利ETF 515180 · 做T买点/卖点）**：不是周期档位判断，而是日频「今天有没有买点/卖点」；
  逻辑全在 `panels/dividend/dividend_515180.py`（原样放入）。
  - 买点 8 条（均要求短期在跌＝同时低于 5/10 日均价）：周线跌破周MA60/90/120、盘中探破周MA60/90/120、
    RSI6≤20 且 RSI24≤40、ETF 自身 20 日跌幅≥5%（四舍五入）；
    卖点 3 条：年线偏离首次≥10%（四舍五入，仅上穿首日）、20 日涨幅≥10% 或 30 日涨幅≥12%（四舍五入）、
    RSI6≥80 且 RSI24≥65 且年线偏离≥8%；提示 2 条（不计入买卖）：煤炭+银行 20 日双涨>3%、
    震荡压力带（ER120<0.10 且进入分形高点聚类区间首日）。
  - 卖点优先：有卖点当天不显示买点，被压制的买点在页面注明；仍在偏离区/仍在压力带内仅显示灰色状态。
    统计按「独立事件」（连续触发算 1 次），样本 <10 次标注样本少。
  - 两个静态输入（已入库，可用 `python tools/build_dividend_inputs.py` 重建）：
    `nav_515180.csv`（天天基金 F10 分红 7 次，除息日 + 每份金额，减法式前复权）；
    `valuation_monthly.csv`（中证指数官网 000922 滚动市盈率/收盘/成交额 ÷ 000985 成交额（成交额占全指）
    + 乐咕 10Y 国债月度，2011-07 起；估值只做背景展示，不参与买卖判定，建议每月重建一次）。
  - 行情缓存 CSV（515180/000922/… 由面板运行时写入 `panels/dividend/data/`）**不入库**（避免 git 检出把
    mtime 刷新成"刚抓的新数据"）；改走 Actions cache（`panels/dividend/data`），运行前 workflow 会
    `git checkout --` 恢复两个静态输入，防止旧缓存覆盖仓库新版本。本地调试后缓存文件也不会被 git 提交。
- **大盘面板 · 市场宽度与资金温度（`panels/market/`）**：五层 —— ① 量能（全市场成交额 = 沪市 + 深市 +
  北交所全部股票日成交额，与同花顺 App 大盘页「总成交额」同口径 + 20日均 + 250日分位；
  换手率 = 全市场成交额 ÷ 流通市值，对齐两融日）② 杠杆（两融余额 / 占流通市值历史分位 / 20日·60日变化 /
  融资买入占成交）③ 结构强弱（中证2000÷沪深300、300成长÷300价值、中证红利÷300成长，60日变化 ±10% 为对称阈值，
  取五指数共同最新交易日）④ 申万三级（336 个）/ 二级（131 个）行业 5/10/20 日涨幅前五切换表
  ⑤ 中证全指月K（2005-01 起，MA12/MA60）替代同花顺「平均股价 830000」。
  徽章 = 量能（成交额 250日分位 ≤20 地量 / ≥80 放量 / 其余常态）· 杠杆（占比分位 ≥70 高位 / ≤30 低位 / 其余中位，
  叠加 20日 ±1.5% 回升/回落）· 风格（`_style_of`：红利/成长 与 成长/价值 60日变化 ±10% → 红利强 / 成长强 /
  价值强 / 红利价值双强 / 偏成长 / 偏价值 / 风格均衡）· 大小盘（小盘/大盘 60日 ±10%）。
  数据源：腾讯行情 newfqkline（上证综指 sh000001 / 深证综指 sz399106 / 北证50 bj899050 日成交额，
  三者相加 = 全市场成交额；已与同花顺全A(沪深京) 883957 逐日核对：近 722 个交易日平均差 3 亿、
  近月差 1~2 亿，相对误差 ≤0.02%；合成序列自 2022-04-29 北证50 有数据起，约 1130 个交易日）、
  中证官网 index-perf（000985 / 000300 / 932000 / 000918 / 000919 / 000922）、
  申万宏源 index_analysis_report（三级 / 二级行业全量分页）、东财 RPTA_RZRQ_LSHJ（两融，T+1）。
  口径修正：原先量能用的「中证全指 000985 官方成交额」只含 000985 样本股（不含北交所、ST 等），
  比全市场总成交额低约 4%（2026-12-24：11,659 亿 vs 同花顺 12,058 亿 / 合成 12,060 亿），
  已弃用；000985 仅保留用于月K 与结构比值。换手率、融资买入占成交同步改用全市场成交额，
  换手率长周期分位改标「2022 年以来」（合成序列起点）。
  口径提醒：行业涨幅榜是**申万分类行业指数**（申万三级 336 个 / 二级 131 个，自由流通市值加权），与同花顺（881xxx 自编行业，90 个）、大智慧（991xxx 行业板块，约 90 个）等行情软件的行业板块分类、成分与权重都不同，同名行业数值不能直接对照（例如 2026-12-24 医疗服务：申万二级 801156 5日 +4.13% / 当日 +1.43%，大智慧 991028 约 +3.16% / +2.40%；银行在申万拆为国有大行/股份行/城商行/农商行，大智慧只有一个「银行类」）。申万数值已用申万官网接口实时复核一致。
  清洗：剔除中证序列节假日重复填充的伪交易日行；两融按日期去重 + 完整性校验；中证全量行数 ≥2000 且校验历史起点
  （000985 自 2005-01、其余自 2014-01）与末行新鲜度；腾讯成交额取 2000 根上限并校验起点 ≤2022-04-30
  （防止未来窗口滚动截断后「2022 年以来」分位失真）；申万分页超 10 页、末行过旧或当日覆盖不足直接抛错。
  注明各指标实际截至日（中证/两融 T+1、结构取共同末日、申万三级当日）。
  复核修复（12-24）：① 月K「未完结 *」改为仅当数据月=当前自然月且今天<月末；旧逻辑月末最后交易日/周末会误标 *，
  且 M_NOTE 曾无条件写「本月未完结」；完整月不再输出该提示。② 行业榜改以行业代码为列（避免同名覆盖）、逐行业
  排序去重、要求近 21 个交易日完整、基准日取多数行业共同最新日（个别行业多一行/缺一天不再带偏全表）；
  三级/二级分别标注截至日。③ 融资买入占比单独标注实际共同末日 mg_buy_date；量能/杠杆结论文案把状态箭头放在
  判定依据之后（换手率明确标「仅供对照」，避免被误读为地量区判定依据）。④ 分位统一显示 1 位小数
  （如红利/成长 250 日分位 99.6% 不再四舍五入成 100%）。⑤ 增加上述取数起点/新鲜度/覆盖率校验。
  更新节奏：与其他日频面板一致，每个交易日 16:00 更新。
- **宏观面板（国内宏观经济）**：四层结构 —— ① 社融存量同比（商务部增量 + Pipeworx 存量锚点按重叠月均残差
  反推，只到 2019-12 可比段，同比自 2020-12 起）② 当日期限结构（Pipeworx yield_curve，1Y/10Y，仅展示）
  ③ 指标解读表 13 项（社融 / M1 / M2 / 剪刀差 / 期限利差 / FDR007 / PMI / 工增 / CPI / PPI / 社零 / 出口 /
  沪深300 PB）④ 综合结论。判定：政策底 = 信用紧（社融分位 <33%）+ 流动性松（10Y 分位 <50%）+ 景气弱
  （PMI <50）；估值底 = 沪深300 PB 分位 <33%；两底各自成立与否 → tier `double / policy / val / none / na`。
  只做状态判断，不含任何前瞻收益；缺失按未知处理（显示「待数据」）。分位：滚动 60 个观测（含当月）、
  最少 36 个。数据源：东财 datacenter（M1/M2/PMI/CPI/PPI/社零/出口/工增）、乐咕（沪深300 PB / 10Y 国债）、
  Pipeworx MCP（社融存量 / 收益率曲线 / repo_fixing，匿名配额 50 次/天，结果落盘 `panels/macro/cache`）。
  修复 5 处边界：阈值改字面 0.33/0.67 且分位显示一位小数以与「<33% / ≥33% / ≥67%」文案一致；
  降级分支 `only_yoy` 不再丢 `yoy == 0.0`；反推缺 2019-12 也能报缺月；M1==M2 文案三分支；
  FDR007 缺失时分位列显示「—」。另为保证云端每天真更新补 2 处：`fetch_bond10` 乐咕接口路径
  （原 `/api/stockdata/...` 实测 404，改为 `/stockdata/china-10-year-bond-yield-data?token=...`）；
  `cached()` 新鲜度改按自然日（原按 mtime 差 24h，每天 16:00 跑会差几分钟而沿用昨日缓存）。
  更新节奏：与其他面板不同，宏观两面板（`macro` / `usdust`）**只在每周五 16:00 更新**，其余交易日保留上次快照。
- **美元美债走势面板（`panels/usdust/`，宏观主题）**：展示美元指数（东方财富 100.UDI，2010 起，日线按
  月末收盘聚合成月线）、美债 10Y / 中债 10Y（东方财富数据中心 `RPTA_WEB_TREASURYYIELD`，字段
  `EMG00001310` 美债 1990 起 / `EMM00166466` 中债 2002 起，图内展示 2010 年后）以及中美利差
  （美债 10Y − 中债 10Y，正值＝美债更贵）。页面含 3 图 + 最新值/年内最高/月度变动相关（美元指数月度涨跌幅
  与美债 10Y 月度变动 pp 的 Pearson 相关，只对相邻月份差分）。
  修复版脚本修复了：当前值标注坐标（`textcoords="offset points"` 误传数据长度/数据值 → 改小偏移）、
  年份硬编码（`2026` 峰值标签 / `2027-06` xlim → 动态取最新年份与最新数据+60 天）、`cached()` 自然日与
  失败回退旧缓存、`fetch_ust()` 分页失败不写残缺缓存（每页重试 3 次、任一页失败返回空）。
- **策略面板 · ETF动量策略（`panels/etf_momentum/`，策略主题）**：三只 ETF —— 创业板ETF易方达 159915、
  红利ETF广发 159589、黄金ETF易方达 159934；每个交易日收盘计算近 20 日涨幅（复权收盘 ÷ 20 个交易日前
  复权收盘 − 1），最高者即目标持仓，三选一、永不空仓；T 日收盘出信号并按 T 日收盘价成交（无滑点），
  换仓日先卖出旧持仓再全仓买入新标的（换仓日盈亏仍由旧持仓决定并扣双边手续费，新持仓自下一交易日起计入）；
  初始 100,000 元，买入按 100 份（1 手）整数倍（`LOT_SIZE` 可改 1），不足一手的零钱留存现金逐日统计；
  双边佣金万三（`FEE_RATE` 可改 0；无印花税/过户费/最低佣金）。数据源：腾讯行情 newfqkline（不复权日K）+
  天天基金分红送配页 fhsp（现金分红 / 份额折算）→ 自建前复权，复权价保留 4 位小数参与全部计算：
  159589 共 30 次月度现金分红（2024-07-15 ~ 2026-12-14，按除息日调整）、159934 于 2025-09-22 份额合并
  0.948126035（按 1/ratio 复权）、159915 无分红。分红/份额合并只调整复权价格（视同再投资，不单列现金分红），
  表内份额为复权份额口径；回测期间 2025-09-22 持有的是创业板ETF，未持黄金ETF。
  口径：逐日回撤 = 总资产 ÷ 历史最高总资产 − 1（先更新峰值再算）；年度最大回撤以年初资金为初始峰值、
  按年内总资产最高点逐日计算；年度完结判定兼容 12-29/30 为周末；年化按 250 交易日 / 年折算；
  基准为各年起点（首年首个回测日、其后上年末）收盘买入持有，等权 = 三只收益算术平均；
  年度总结文字与快照数字同源；每年一个页签，当年未走完标「年内（截至 asof）」。
  页面 = 最新信号 + 资金曲线（策略 vs 三只买入持有）+ 年度收益对比 + 年份页签（逐日 27 列 + 年度总结）+
  交易记录（每笔买卖份额/价格/费用/实现盈亏/浮动盈亏）+ 规则说明；另可运行
  `python panels/etf_momentum/etf_momentum_panel.py` 在同目录 `out/` 生成滚动 Excel（总览 / 各年份 / 交易记录 / 规则说明）。
  取数自检：原始行情行数/日期递增/末行新鲜度/单日异常波动；分红页抓取失败且无缓存直接报错，
  分红条数低于下限报错（159589 ≥ 20 条）；复权后单日涨跌幅超限报错（159915 20% / 其余 12%）。
  复核：换新浪行情源逐日比对一致；由原始行情 + 分红明细独立重建复权、独立逐日重放 480 天 × 21 字段与
  64 笔交易一致；4 位复权与全精度价格的 20 日信号 480 天无一翻转。
  更新节奏：与其他日频面板一致，每个交易日 16:00 更新（非周末）；行情/分红页缓存落在 `panels/etf_momentum/cache/`
  （本地可 `--offline` 离线复算），Actions 每次直接联网抓取，抓取失败会报错并由 workflow 30 秒后整体重试一次。
- **策略面板 · 可转债双低 · V2 精简（`panels/cb_double_low/`，策略主题）**：沪深交易所上市可转债（剔除北交所
  `.NQ`、2019 前退市、未上市），调仓日筛选：当日有真实成交、上市满 10 个交易日、收盘价 < 130 元、
  发行规模 ≥ 2 亿元、剔除公告口径退出窗口内的券；打分 = 双低值（收盘价 + 转股溢价率百分点），取最低
  30 只等权。**估值温度降仓**：全市场有价转债每日中位价 ≥130 且 <110 元占比 <5% → 25% 仓；仅一项 → 50%；
  否则 100% 仓（调仓日按目标仓位分配每只目标市值，整手 10 张、双边万 1 佣金、利息税后入账）。
  **公告口径退出（无未来函数）**：到期(原因5)按最后交易日前 10 个交易日剔除；强赎(原因4)自公告日起按
  10 日窗口剔除；其他/未知沿用 10 日窗口；最后交易日当天不买、持仓收盘强退（停牌按上一价）。
  **每周最后一个交易日收盘调仓**（2019-01-02 建仓；周中/年末是否走完按交易所日历判定，不按 weekday 猜）。
  数据源：腾讯不复权日K（只取真实成交日，替代新浪日线——新浪停牌占位行 volume=0 会混淆成交日）+
  东方财富可转债历史估值 RPTA_WEB_KZZ_LS（转股价值/溢价率）/ 列表 RPT_BOND_CB_LIST（规模/利率/付息/退出原因/
  公告日/执行日）+ 中证指数官网 000832（腾讯指数缺 2023-11-02，用官网补齐；逐日 0 差异）+ 深交所交易日历
  （缺月以 2026/2027 休市安排表兜底）。缓存：`panels/cb_double_low/cache/`（列表/估值/日K/指数/日历/panel.json）。
  复核与修复：① 腾讯收盘 vs 东财 FCLOSE 逐日交叉核对 0 差异（733,590 条券日）；② 缺转股价值/溢价率 22 条
  （当日不可买）；③ 僵尸持仓/退出日程改为按公告与执行日推算最后交易日，原因 7（停牌承继，如 113681）不误判结束；
  ④ 16:00 数据就绪保护：当日有成交转债中东财估值缺失 >1% 时先等待重试（`CB_WAIT_SECONDS`，Actions 设 900 秒），
  仍不齐回退上一交易日生成快照；⑤ 生成前 11 项一致性自检（现金非负、无僵尸持仓、盈亏恒等、仓位档位、
  公告口径无违规买入、月度复利 == 年度收益、权重 + 现金 = 100%、数据质量、估值覆盖 ≥98% 等），任一失败报错不出快照。
  验证：截至 2026-12-25，V2 精简期末 428,444.26 元（累计 +328.44%、年化 20.66%、最大回撤 −14.09%、
  2026 年内 −4.61%、现金 17,697.94 元）；原版同期 388,022.60 元（年化 19.12%、最大回撤 −21.70%、2026 −17.98%）。
  页面 = 当前温度/目标仓位 + 估值温度图 + 资金曲线与回撤（精简/原版/中证转债/等权转债）+ 最新持仓与调仓明细 +
  下期调仓推演 + 双低排名 Top 40 + 效果对照 + 年度对比 + 年份页签（逐日明细）+ 交易记录 + 规则/自检/局限说明。
  更新节奏：每个交易日 16:00 更新（非周末，与其他日频面板同一次 Actions）；Actions cache 新增
  `panels/cb_double_low/cache`，首次空缓存全量抓取约 2,000 请求 / ~70 秒，之后每日增量秒级。
- 快照很小（~25 KB/面板），手机流量可忽略；页面自带 localStorage 离线兜底（仅 cyb 页保留 fetch 兜底）。
- 每个面板的判定逻辑全部在各自 `<id>_panel.py` 的 `judge()` 内，快照里的 `verdict` 原样透传，
  页面端**不做任何指标计算**（仅按阈值展示文案，与面板表格口径逐条一致）。

> 本工具为量化研究用途，所有输出不构成投资建议。
