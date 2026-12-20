#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
创业板指 · 顶部与底部判断面板（自包含单文件）

一个面板对应一个文件：取数、计算、画图全在里面，直接运行即可出图。

面板目的（顶部 + 底部双向判断）
  顶部：识别「结构性牛市 / 抱团牛」的顶部，例如 2021-02、2026-06。
        2015 那种杠杆普涨牛不在顶部目标内（它确实不会被触发，见下方验证）。
  底部：识别深度回撤后的底部区域，例如 2012-12、2018-10、2024-09。
        核心过滤器是「创业板红利比」，绝对跌幅只是必要条件。

四个核心指标（都经过 2021 / 2026 两次抱团顶验证）

  ① 创业板 PB 分位          估值。三次抱团顶都 ≥85%
     2021-02: 91%   2026-06: 85%

  ② 抱团度 = 沪深300 ÷ 沪深300等权
     这是补上「市场宽度」缺口的指标。加权指数跑赢等权指数，
     说明只有少数大票在涨——这正是抱团牛的核心特征。
     2021-02: 128.4（历史最高）   2026-06: 126.5（历史第二）
     2015-06: 91.0（很低 → 所以不会误报 2015 那种普涨牛）

  ③ 量价分位差 = 价格 253 周分位 − 日均量 253 周分位（win=252，窗口含当期）
     顶部是「价格满分、量能不及格」：2021-02 +0.35、2026-06 +0.18
     不在新高的月份不计算（None），面板显示「不适用」

  ④ 距年线偏离（顶部确认项 + 底部打分项）
     2021-02 只有 +15%，2026-06 +27%，单独看并不可靠，
     所以只作顶部确认（≥35%）与底部打分（≤-25%），不单独触发

  ⑤ 创业板红利比 = 创业板指 ÷ 中证红利 000922（**只用于判断底部**）
     曾用固定比值阈值 0.40 定投 / 0.30 重仓，已废弃：
     中证红利每年除息约 4.5%，比值长期上行 +1.5%/年，固定线会逐年失效。
     改为 10 年滚动分位（窗口不满用全部数据，至少 12 个月）：
       分位 ≤ 15% → 重仓区（历史 3/3 底部区间全覆盖，频率 8%，MAE −8.7%）
       分位 ≤ 30% → 定投区（3/3 覆盖，频率 19%，区间外买入后 12 月 +32.4%）
     顶部方向不设档位：按段首后 12 个月统计，平均仅 +1%~+5%，
     跌占比 50%~56%，无预测力（60~75% 那一档两次顶部 0/2 命中）。

  科创50 PB（辅，2020-07 起 78 个月）
     2026-06 科创50 PB 10.30 创它自己的历史新高（100% 分位），
     而同期创业板只有 85% 分位（因 2015 的 13.40 拉高了基准）。
     科创50 对科技牛更敏感，用作交叉验证。
     限制：历史只有 78 个月，2021 顶部时不足 12 个月，算不出分位。

判定规则（实测结果，非「零假信号」）
  创业板 PB ≥ 85%  且  抱团度 ≥ 120
  → 触发 12 个月，归并为 3 个独立段落：
      2020-10 ~ 2021-07（10 个月）  段末后 12 月 −22.4%
      2021-10            （1 个月）  段末后 12 月 −32.4%
      2026-06            （1 个月）  数据不足，尚未验证
    口径说明：
      按月算 12 个月里 8 个月后 12 月下跌（67%），4 个月上涨
      按段算 3 段里 2 段已验证下跌，1 段数据不足
    抱团度单独用是反的（后 12 月 +18.6%、跌占比 47%），
    只有叠加在 PB≥85% 的前提下才有过滤价值；且阈值敏感——
    PB≥85% 的月份里抱团度最低也有 117，120 这条线只在 117~120 的窄区间起作用。
    注意：抱团度每年约 +1.73 上行漂移，2027~2028 年均值会越过 120，
    届时 120 会变成低门槛，需定期复核阈值。

哪些指标进引擎、哪些不进（重要）

  进引擎（6 个）：
    pb_pct   创业板 PB 分位    顶部触发条件
    conc     抱团度            顶部触发条件
    gap      量价分位差        顶部确认项（warn 分支）
    ma_dev   距年线偏离        顶部确认项 + 底部打分
    dd       250 日回撤        底部打分
    ratio    创业板红利比      底部触发条件

  进引擎但只作「确认维度」（1 个）：
    macd     月K MACD 金叉/死叉
      不作为触发条件——三次抱团顶（2015-06/2021-02/2026-06）当时 MACD
      全部仍是金叉，死叉要滞后 4~11 个月才出现（2021-02→2022-01、
      2026-06→2026-10）。若要求「必须已死叉」才报顶，三次全部漏报。
      正确用法：顶部预警成立后，用它区分「预警」与「确认」——
        PB+抱团命中 且 MACD 仍金叉 → 顶部预警（可能还有反复）
        PB+抱团命中 且 MACD 已死叉 → 顶部确认（下跌已展开）
      底部同理：金叉只作「止跌确认」，不能作买入触发
      （6 次底部里 3 次金叉滞后 29~42 个月，等于失效）

  不进引擎（2 个，故意排除）：
    科创50 PB   2021-02 时历史不足 12 个月，算不出分位，无法作通用条件；
                只有 2026-06 可用（10.30，100% 分位）。用途：交叉验证。

  为什么不加波动率/恐慌指数：
    验证过 PB≥85% 且（抱团≥120 或 波动率比值≥1.20），假信号从 0 增到 3 个
    （2014-12 +94%、2020-02 +32%、2020-07 +12%）。没有增量价值，故删除。

数据源
  创业板指 399006 日线（点位 + 成交量）   新浪财经 K 线接口（2010-06 起）
  创业板指 PB / 科创50 PB                 乐咕 index-basic-pb（399006.SZ / 000688.SH）
  沪深300 000300 / 沪深300等权 000984     中证指数官网 index-perf（算抱团度）

分位口径（两种，按指标分别使用）
  PB / 科创50 PB：逐步扩张窗口分位
      只用截至当时的数据，模拟当时真正能看到的信息。
  抱团度 / 回撤 / 距年线：**原始数值，不计算分位**
      （抱团度用绝对水平 120 线，回撤用 -30%，距年线用 -25%/+35%）
  **创业板红利比：10 年滚动窗口**
      因为它有系统性上行漂移（红利每年除息约 4.5%），扩张窗口会被
      2010-2012 的历史低值长期压制，导致同一个比值越来越难触发。
      滚动窗口把过老的低值移出，分位线会随着比值一起上移，自然消化漂移。
  两种口径的最少历史长度统一为 12 个月（与 pct_expand 的 minn 一致），
  保证回测与实际运行用的是同一套规则。

用法
  python cyb_panel.py
"""

import json
import os
import time
import urllib.request
from datetime import date, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
OUT = os.path.join(HERE, "out")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36")

IDX_CYB = "sz399006"
IDX_HS300 = "000300"
IDX_HS300_EW = "000984"


# ---------------------------------------------------------------- 缓存

def cached(key, fn, days=1.0):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, key + ".json")
    old = None
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as fh:
                old = json.load(fh)
        except Exception:
            old = None
        # 有效期按「自然日」算：跨过零点就算过期，不是隔 24 小时。
        # days=1 → 只认当天写入的缓存；days=2 → 昨天或今天写入的都算有效。
        _age = (datetime.now().date()
                - datetime.fromtimestamp(os.path.getmtime(p)).date()).days
        if days > 0 and _age <= int(days) - 1:
            if old:
                return old
    try:
        obj = fn()
    except Exception:
        obj = None
    # 局部失败保护：fetch_all() 永远返回非空字典（某些源失败时值是 {}），
    # 若直接写盘会把好缓存覆盖掉，且之后几天都读不到数据。
    # 这里逐个子键判断：新值为空就保留旧值。
    if isinstance(obj, dict) and isinstance(old, dict):
        merged = dict(old)
        fallback = []
        for k, v in obj.items():
            if v:
                merged[k] = v
            elif k in old:
                fallback.append(k)
        if fallback:
            print(f"  ! {key} 中 {', '.join(fallback)} 抓取失败，沿用旧缓存")
        obj = merged
    if obj:
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False)
        return obj
    if old:
        print(f"  ! {key} 抓取失败，沿用旧缓存")
        return old
    return {}


# ---------------------------------------------------------------- 抓取

def fetch_cyb_daily():
    # 新浪单次最多约 4200~4600 根。创业板指 2010-06 起约 4000 个交易日，
    # 目前刚好够；再往后会开始丢掉最早的数据，导致分位基准漂移。
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           f"CN_MarketData.getKLineData?symbol={IDX_CYB}&scale=240&ma=no&datalen=4500")
    for _ in range(4):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Referer": "https://finance.sina.com.cn/",
                "Connection": "close"})
            with urllib.request.urlopen(req, timeout=60) as r:
                arr = json.loads(r.read())
            out = {x["day"]: {"close": float(x["close"]),
                              "vol": float(x["volume"])} for x in arr}
            if out:
                return out
        except Exception:
            time.sleep(5)
    return {}


def fetch_tencent_kline(sym, target_start="2010-06-01", max_pages=14):
    """腾讯 fqkline 日K，自动向前翻页。单次上限 800 根。"""
    from datetime import timedelta
    seen = {}
    end = None
    for _ in range(max_pages):
        if end is None:
            url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
                   f"?param={sym},day,,,800,qfq")
        else:
            url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
                   f"?param={sym},day,1990-01-01,{end},800,qfq")
        rows = []
        for _try in range(3):
            try:
                req = urllib.request.Request(url, headers={
                    "User-Agent": UA, "Referer": "https://gu.qq.com/"})
                with urllib.request.urlopen(req, timeout=30) as r:
                    j = json.loads(r.read())
                node = (j.get("data") or {}).get(sym) or {}
                for k in ("qfqday", "day"):
                    if node.get(k):
                        rows = [(str(x[0])[:10], float(x[2])) for x in node[k]]
                        break
                break
            except Exception:
                time.sleep(2)
        if not rows:
            break
        for d, c in rows:
            seen[d] = c
        first = rows[0][0]
        if first <= target_start:
            break
        d0 = datetime.strptime(first, "%Y-%m-%d") - timedelta(days=1)
        end = d0.strftime("%Y-%m-%d")
        time.sleep(0.7)
    return seen


def _legulegu_pb(code):
    """乐咕 指数 PB（整体法 addPb）"""
    import hashlib
    import http.cookiejar
    tok = hashlib.md5(datetime.now().date().isoformat().encode()).hexdigest()
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    for pg in ("hs300-pb", "cybPB"):
        try:
            op.open(urllib.request.Request(
                f"https://legulegu.com/stockdata/{pg}",
                headers={"User-Agent": UA}), timeout=25).read()
        except Exception:
            pass
        time.sleep(1.0)
    url = (f"https://legulegu.com/api/stockdata/index-basic-pb"
           f"?token={tok}&indexCode={code}")
    for _ in range(4):
        try:
            r = op.open(urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Referer": "https://legulegu.com/stockdata/cybPB"}), timeout=30)
            j = json.loads(r.read())
            d = j.get("data") if isinstance(j, dict) else j
            if d:
                return {x["date"][:7]: x["addPb"] for x in d
                        if x.get("date") and x.get("addPb")}
        except Exception:
            pass
        time.sleep(5)
    return {}


def fetch_csindex(code):
    url = ("https://www.csindex.com.cn/csindex-home/perf/index-perf"
           f"?indexCode={code}&startDate=20120101&endDate=20501231")
    for _ in range(4):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Referer": "https://www.csindex.com.cn/"})
            with urllib.request.urlopen(req, timeout=90) as r:
                data = json.loads(r.read())["data"]
            out = {str(x["tradeDate"])[:8]: float(x["close"]) for x in data}
            if out:
                return out
        except Exception:
            time.sleep(6)
    return {}


def fetch_all():
    return {
        "cyb_daily": fetch_cyb_daily(),
        "cyb_pb": _legulegu_pb("399006.SZ"),
        "star50_pb": _legulegu_pb("000688.SH"),
        "hs300": fetch_csindex(IDX_HS300),
        "hs300_ew": fetch_csindex(IDX_HS300_EW),
        "div922": fetch_tencent_kline("sh000922"),
    }


# ---------------------------------------------------------------- 计算

def make_macd(month_close, fast=12, slow=26, sig=9):
    """月K MACD。返回 {月份: (DIF, DEA, 柱)}，用全历史算 EMA 保证预热。"""
    ks = sorted(month_close)
    v = [month_close[k] for k in ks]
    if len(v) < slow + sig:
        return {}

    def ema(arr, n):
        a = 2.0 / (n + 1)
        out = [arr[0]]
        for x in arr[1:]:
            out.append(a * x + (1 - a) * out[-1])
        return out

    e1, e2 = ema(v, fast), ema(v, slow)
    dif = [a - b for a, b in zip(e1, e2)]
    dea = ema(dif, sig)
    bar = [2 * (a - b) for a, b in zip(dif, dea)]
    return {ks[i]: (dif[i], dea[i], bar[i]) for i in range(len(ks))}


def cross_dates(macd):
    """返回 (金叉月份列表, 死叉月份列表)"""
    ks = sorted(macd)
    gold, dead = [], []
    for i in range(1, len(ks)):
        p, c = macd[ks[i - 1]], macd[ks[i]]
        if p[0] <= p[1] and c[0] > c[1]:
            gold.append(ks[i])
        if p[0] >= p[1] and c[0] < c[1]:
            dead.append(ks[i])
    return gold, dead


def pct_expand(series, m, minn=12):
    """逐步扩张窗口分位：只用截至 m 的数据（模拟当时可知的信息）"""
    if not series or m not in series or series.get(m) is None:
        return None
    ks = [k for k in sorted(series) if k <= m]
    w = [series[k] for k in ks if series.get(k) is not None]
    if len(w) < minn:
        return None
    return sum(1 for v in w if v <= series[m]) / len(w)


def pct_roll(series, m, win=120, minn=12):
    """滚动窗口分位（默认 10 年 = 120 个月）。
    窗口未填满时用全部已有数据，至少 minn 个月（与 pct_expand 一致）。
    用途：剔除早期极值对分位的长期压制，避免固定阈值逐年失效。"""
    if not series or m not in series or series.get(m) is None:
        return None
    ks = [k for k in sorted(series) if k <= m][-win:]
    w = [series[k] for k in ks if series.get(k) is not None]
    if len(w) < minn:
        return None
    return sum(1 for v in w if v <= series[m]) / len(w)


def q_roll(series, m, q, win=120, minn=12):
    """滚动窗口内分位 q 对应的比值，用于画随时间变化的阈值线。"""
    if not series or m not in series:
        return None
    ks = [k for k in sorted(series) if k <= m][-win:]
    w = sorted(series[k] for k in ks if series.get(k) is not None)
    if len(w) < minn:
        return None
    return w[int(q * (len(w) - 1))]


def month_end_sample(daily_map):
    """日频映射（键 YYYYMMDD 或 YYYY-MM-DD）→ 月末值，键统一为 YYYY-MM"""
    out = {}
    for k in sorted(daily_map):
        kk = k.replace("-", "")
        if len(kk) != 8:
            continue
        out[f"{kk[:4]}-{kk[4:6]}"] = daily_map[k]   # 后写覆盖 → 留下当月末值
    return out


def last_valid_month(daily_map):
    """日频映射 → 每月最后一个「有值」的点（跳过 None），键 YYYY-MM"""
    out = {}
    for k in sorted(daily_map):
        kk = k.replace("-", "")
        if len(kk) != 8 or daily_map[k] is None:
            continue
        out[f"{kk[:4]}-{kk[4:6]}"] = daily_map[k]
    return out


def week_key(s):
    y, m, d_ = [int(t) for t in s.split("-")]
    iso = date(y, m, d_).isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def make_gap(daily, win=252):
    """量价分位差 = 周价格 (win+1) 周滚动分位 − 周日均量 (win+1) 周滚动分位

    正值 = 价格比量能更强 = 背离（顶部特征）
    负值 = 成交量支撑价格 = 健康
    仅在价格处 252 周新高时才有值，其余为 None。
    实测：2021-02 +0.35、2026-06 +0.18；不在新高的月份一律 None。
    """
    w = {}
    for x in sorted(daily):
        k = week_key(x)
        if k not in w:
            w[k] = {"d": x, "c": daily[x]["close"], "v": daily[x]["vol"], "n": 1}
        else:
            w[k]["c"] = daily[x]["close"]
            w[k]["v"] += daily[x]["vol"]
            w[k]["n"] += 1
    ks = sorted(w)
    for k in ks:
        w[k]["av"] = w[k]["v"] / w[k]["n"]
    gap = {}
    for i, k in enumerate(ks):
        if i < win:
            continue
        rng = ks[i - win:i + 1]          # win+1 根（含当期），下面按 len(rng) 求分位
        pc = sum(1 for j in rng if w[j]["c"] <= w[k]["c"]) / len(rng)
        vc = sum(1 for j in rng if w[j]["av"] <= w[k]["av"]) / len(rng)
        # 只有价格处于窗口内高位（分位≥95%）时才算背离。
        # 不加这个条件的话，暴跌后价格分位仍高、量能分位已崩，差值反而更大，
        # 山尖会出现在崩盘之后（2026-09 +0.47），严重误导。
        gap[k] = (pc - vc) if pc >= 0.95 else None
    return {w[k]["d"]: gap[k] for k in gap}, w


# ---------------------------------------------------------------- 规则引擎

def judge(cur):
    """二维规则引擎：顶部判定 × 底部判定 → 单一结论

    顶部（PB≥85% 且 抱团≥120：触发 12 个月/3 个独立段落，其中 8/12 个月后 12 月
          下跌；段落级 2/3 已验证下跌、1 段数据不足）
      ① PB 分位 ≥85%   ② 抱团度 ≥120
      确认项：量价背离 ≥0.15、距年线 ≥35%

    底部
      ① 红利比 10 年滚动分位 ≤30%（≤15% 重仓）—— 顶部方向不设档位
      辅助打分：回撤 ≤-30%、距年线 ≤-25%、PB 分位 ≤30%（满足 ≥2 项）
      三项全中的样本很少：历史上仅 4 个月（2012-01、2024-01、2026-10、2026-12），
      其中只有前 2 个能算出后续表现（后 12 月 +19.6%、+31.2%）。
      结论里已标注「样本过少，仅供参考」，不要当成统计结论。
      注：固定比值阈值（0.30/0.40）已废弃——红利每年除息约 4.5%，比值长期
          上行 +1.5%/年，固定线会逐年失效；10 年滚动分位可自然消化漂移。

    冲突处理：顶部与底部同时触发属于数学上可能的矛盾组合，单独标出强制复核。
    """
    pbp = cur.get("pb_pct")
    conc = cur.get("conc")

    def d(x):
        return f"{x:.0%}" if x is not None else "—"

    # ---------------- 顶部 ----------------
    if pbp is None or conc is None:
        top_tier, top_txt = "na", "PB 分位或抱团度缺失，无法判断顶部"
        c_pb = c_cc = False
    else:
        c_pb = pbp >= 0.85
        c_cc = conc >= 120.0
        c_gp = cur.get("gap") is not None and cur["gap"] >= 0.15
        c_dev = (cur.get("ma_dev") or -1) >= 35
        if c_pb and c_cc:
            top_tier = "top"
            top_txt = "顶部预警：估值高位 + 资金抱团 → 结构牛顶部区间"
        elif c_pb and (c_gp or c_dev):
            top_tier = "warn"
            top_txt = "估值高位 + 量价/偏离确认 → 顶部风险偏高"
        elif c_pb:
            top_tier = "watch"
            top_txt = "估值偏高，但无抱团/背离 → 尚不构成顶部信号"
        elif c_cc:
            top_tier = "mid"
            top_txt = "资金抱团但估值不高 → 结构分化，非顶部"
        else:
            top_tier = "none"
            top_txt = "估值与抱团度均未达阈值 → 无顶部信号"

    # ---------------- 底部 ----------------
    rt = cur.get("ratio")
    dd = cur.get("dd")
    dev = cur.get("ma_dev")
    b1 = dd is not None and dd <= -30.0
    b2 = dev is not None and dev <= -25.0
    b3 = pbp is not None and pbp <= 0.30
    bscore = sum([b1, b2, b3])
    # 三项里若有因数据缺失而必然为 False 的，打分会被低估，需要标注
    _b_missing = []
    if dd is None: _b_missing.append("回撤")
    if dev is None: _b_missing.append("距年线")
    if pbp is None: _b_missing.append("PB")

    # 红利比改为「10 年滚动分位」口径（固定比值阈值已被证明会逐年失效：
    # 红利每年除息约 4.5%，比值长期上行 +1.5%/年）。
    # 顶部方向不设档位：段首后 12 月平均 +1%~+5%、跌占比仅 50%~56%，无预测力。
    rp = cur.get("ratio_pct")
    if rt is None or rp is None:
        bot_tier, bot_txt = "na", "红利比数据缺失，无法判断底部"
    elif rp <= 0.15:
        bot_tier = "heavy"
        bot_txt = (f"红利比 {rt:.3f}（10年分位 {rp:.0%} ≤15%）→ 重仓区"
                   f"（历史 3/3 底部区间全覆盖，触发频率 8%，平均 MAE -8.7%）")
    elif rp <= 0.30:
        bot_tier = "buy"
        bot_txt = (f"红利比 {rt:.3f}（10年分位 {rp:.0%} ≤30%）→ 定投区"
                   f"（历史 3/3 覆盖，频率 19%，区间外买入后 12 月 +32.4%）")
    else:
        bot_tier = "mid"
        q30 = cur.get("ratio_q30")
        gap30 = (f"（30% 线对应比值 {q30:.4f}，还需跌 {(1 - q30 / rt) * 100:.1f}%）"
                 if q30 else "")
        bot_txt = (f"红利比 {rt:.3f}（10年分位 {rp:.0%} >30%）→ 未进入定投区{gap30}")
    if bot_tier in ("heavy", "buy"):
        bot_txt += (f"；底部三项打分 {bscore}/3"
                    f"（回撤{'✓' if b1 else '✗'} 年线{'✓' if b2 else '✗'} PB{'✓' if b3 else '✗'}）")
    elif bot_tier == "mid" and bscore >= 2:
        if bscore == 3:
            bot_txt = (f"底部三项全达标（3/3），但红利比 10 年分位 {rp:.0%} 未破 30% → "
                       f"绝对跌幅已很深、相对红利仍不便宜，可小仓位分批，不宜重仓"
                       f"（历史上三项全中仅 4 段，样本过少，仅供参考）")
        else:
            bot_txt = (f"底部三项打分 {bscore}/3，但红利比 10 年分位 {rp:.0%} 未破 30% → "
                       f"谨慎分批，不宜重仓（对照 2022-04：打分 2/3 → 后 12 月 +0%）")
        bot_tier = "diverge"
        if _b_missing:
            bot_txt += f"（注意：{'、'.join(_b_missing)} 数据缺失，打分被低估）"

    # ---------------- MACD 状态（确认维度，不作触发） ----------------
    mstate = cur.get("macd_state") or "na"
    if mstate == "dead":
        macd_txt = "MACD 已死叉 → 下跌已展开（事后确认）"
    elif mstate == "gold":
        macd_txt = "MACD 仍金叉 → 下跌尚未确认，可能还有反复"
    else:
        macd_txt = "MACD 数据不足"

    # ---------------- 综合裁决 ----------------
    BOT_STRONG = ("heavy", "buy")
    TOP_STRONG = ("top", "warn")
    if top_tier in TOP_STRONG and bot_tier in BOT_STRONG:
        final_tier = "conflict"
        final = "信号冲突：顶部与底部指标同时触发（罕见）→ 请人工复核"
        short = "信号冲突 → 人工复核"
    elif top_tier == "top":
        final_tier = "top"
        if mstate == "dead":
            final = "顶部确认：估值高位 + 资金抱团，且 " + macd_txt
            short = "顶部确认：抱团 + 已死叉"
        else:
            final = "顶部预警：估值高位 + 资金抱团，但 " + macd_txt
            short = "顶部预警：抱团（MACD 未死叉）"
    elif top_tier == "warn":
        final_tier = "warn"
        final = top_txt + "；" + macd_txt
        short = ("顶部风险偏高（已死叉，下跌展开）" if mstate == "dead"
                 else "顶部风险偏高（MACD 未死叉）")
    elif bot_tier == "heavy":
        final_tier = "heavy"
        final = "底部重仓区：" + bot_txt + f"；{macd_txt}"
        short = ("底部重仓区（红利比10年分位 ≤15%，止跌确认）" if mstate == "gold"
                 else "底部重仓区（红利比10年分位 ≤15%，MACD 未金叉）")
    elif bot_tier == "buy":
        final_tier = "buy"
        final = "底部定投区：" + bot_txt + f"；{macd_txt}"
        short = ("底部定投区（红利比10年分位 ≤30%，止跌确认）" if mstate == "gold"
                 else "底部定投区（红利比10年分位 ≤30%，MACD 未金叉）")
    elif bot_tier == "diverge":
        final_tier = "diverge"
        final = "底部条件分歧：" + bot_txt + f"；{macd_txt}"
        short = (f"底部分歧（{bscore}/3）：跌幅够深，红利比未到定投区 → 小仓位分批"
                 if bscore == 3 else
                 f"底部分歧（{bscore}/3）：跌幅够深，但红利比不低 → 谨慎分批")
    elif top_tier == "watch":
        final_tier, final = "watch", top_txt
        short = "估值偏高，非顶部"
    elif top_tier == "mid":
        final_tier, final = "mid", top_txt
        short = "结构分化，非顶部"
    elif top_tier == "na" or bot_tier == "na":
        final_tier = "na"
        missing = []
        if pbp is None: missing.append("PB 分位")
        if conc is None: missing.append("抱团度")
        if rt is None or cur.get("ratio_pct") is None: missing.append("红利比/其分位")
        if dd is None: missing.append("回撤")
        if dev is None: missing.append("距年线")
        final = ("数据不足，无法判断：" + "、".join(missing) + " 缺失") if missing \
            else "数据不足，无法判断"
        short = "数据缺失，无法判断"
    else:
        final_tier, final = "none", "顶部无信号，底部未到位 → 中性观望"
        short = "顶部无信号，底部未到位"

    # ---------------- 明细行 ----------------
    lines = [
        f"估值：创业板 PB {cur.get('pb') or 0:.2f}（{d(pbp)} 分位"
        + (f"，截至 {cur['pb_ref']}" if cur.get("pb_stale") else "") + "）"
        + (f"，科创50 PB {cur.get('star_pb') or 0:.2f}（{d(cur.get('star_pct'))} 分位）"
           if cur.get("star_pb") else ""),
        f"宽度：抱团度 {conc:.1f}（沪深300÷300等权，≥120 为抱团）"
        if conc is not None else "宽度：抱团度缺失",
        (f"量价：分位差 {cur['gap']:+.2f}（≥0.15 为背离）" if cur.get("gap") is not None
         else "量价：当前不在 252 周新高，背离指标不适用")
        + f"；距年线 {(dev or 0):+.1f}%"
        + (f"；回撤 {(dd or 0):+.1f}%" if dd is not None else ""),
    ]
    if rt is not None:
        _q30 = cur.get("ratio_q30")
        lines.append(f"位置：创业板红利比 {rt:.3f}（10年分位 {d(cur.get('ratio_pct'))}"
                     + (f"，截至 {cur['ratio_ref']}" if cur.get("ratio_stale") else "")
                     + "）"
                     + (f"，30% 线对应 {_q30:.4f}" if _q30 else ""))
    if mstate != "na":
        mv_ = cur.get("macd") or (0, 0, 0)
        lines.append(f"动量：月K MACD DIF {mv_[0]:.1f} / DEA {mv_[1]:.1f} / 柱 {mv_[2]:.1f}"
                     f" → {macd_txt}")

    # ---------------- 触发/解除 ----------------
    trig = []
    if top_tier in ("top", "warn"):
        # 触发要求「PB≥85% 且 抱团≥120」同时成立，所以任一失效即解除
        trig.append("抱团度回落到 120 以下、或 PB 分位跌破 85% → 顶部信号解除")
    else:
        if pbp is not None and not c_pb:
            trig.append(f"创业板 PB 分位升到 85% 以上（当前 {d(pbp)}）")
        if conc is not None and not c_cc:
            trig.append(f"抱团度升到 120 以上（当前 {conc:.1f}）")
    if rt is not None and rp is not None:
        q30 = cur.get("ratio_q30")
        q15 = cur.get("ratio_q15")
        if bot_tier in ("mid", "diverge"):
            trig.append(f"红利比 10年分位跌破 30% → 进入定投区"
                        + (f"（当前 {rp:.0%}，对应比值 {q30:.4f}）" if q30 else f"（当前 {rp:.0%}）"))
        elif bot_tier == "buy":
            trig.append("红利比 10年分位跌破 15% → 升级为重仓区"
                        + (f"（当前 {rp:.0%}，对应比值 {q15:.4f}）" if q15 else f"（当前 {rp:.0%}）"))
        elif bot_tier == "heavy":
            trig.append(f"红利比 10年分位回升破 30% → 退出重仓区（当前 {rp:.0%}）")
    if final_tier == "conflict":
        trig.insert(0, "核对数据：顶部与底部指标不应同时成立")
    # 一侧指标缺失、另一侧却给出了结论 → 必须注明，避免被误读成「该侧已确认无信号」
    if final_tier != "na":
        if top_tier == "na":
            _tm = []
            if pbp is None: _tm.append("PB 分位")
            if conc is None: _tm.append("抱团度")
            if _tm:
                final += f"（注意：{'、'.join(_tm)} 缺失，顶部侧未判断）"
        if bot_tier == "na":
            _bm = []
            if rt is None: _bm.append("红利比")
            elif rp is None: _bm.append("红利比分位")
            if _bm:
                final += f"（注意：{'、'.join(_bm)} 缺失，底部侧未判断）"

    return {"ok": True, "verdict": final, "short": short, "tier": final_tier,
            "top_tier": top_tier, "top_txt": top_txt,
            "bot_tier": bot_tier, "bot_txt": bot_txt,
            "bscore": bscore,
            "lines": lines, "triggers": trig,
            "c_pb": c_pb, "c_cc": c_cc}


# ---------------------------------------------------------------- 组装

def build():
    print("取数中…")
    raw = cached("cybtop_raw", fetch_all, days=1)
    if not raw or not raw.get("cyb_daily"):
        return None

    daily = raw["cyb_daily"]
    pb = raw.get("cyb_pb") or {}
    star = raw.get("star50_pb") or {}
    hs = raw.get("hs300") or {}
    ew = raw.get("hs300_ew") or {}

    ds = sorted(daily)
    m_close = {}
    for x in ds:
        m_close[x[:7]] = daily[x]["close"]
    month_end = {}
    for x in ds:
        month_end[x[:7]] = x

    # 抱团度
    common = sorted(set(hs) & set(ew))
    conc_all = {}
    if common:
        base = hs[common[0]] / ew[common[0]]
        conc_all = {k: (hs[k] / ew[k]) / base * 100 for k in common}

    # 量价分位差
    gap_daily, _wk = make_gap(daily)

    # 创业板红利比 = 创业板指 ÷ 中证红利 000922（日频算，月末采样）
    # 中证红利更新晚于创业板指是常态（交易时段尤其），当月缺失时回退到
    # 最近一个有数据的月份，否则整个结论会被降级成「数据缺失」。
    div = raw.get("div922") or {}
    ratio_daily = {}
    if div:
        for x in ds:
            if x in div and div[x] > 0:
                ratio_daily[x] = daily[x]["close"] / div[x]
    ratio_m = month_end_sample(ratio_daily) if ratio_daily else {}

    cur_m = max(m_close)
    # 当月是否已收盘：日线最后一天若仍在本月，说明还没走完，
    # 月末采样类指标（PB / 红利比 / 抱团度）与 MACD 在月内会变。
    _today = datetime.now().strftime("%Y-%m")
    partial = (cur_m == _today)

    # 月K MACD 只用「已收盘」的月份：当月未走完时剔除，
    # 否则金叉/死叉会在月内来回翻（实测 DIF 月内可差 75 点）。
    _macd_months = [m for m in sorted(m_close)
                    if not (partial and m == cur_m)]
    all_month_close = {m: daily[month_end[m]]["close"] for m in _macd_months}
    macd_all = make_macd(all_month_close)
    macd_gold, macd_dead = cross_dates(macd_all)
    macd_ref_m = max(all_month_close) if all_month_close else cur_m
    # 乐咕 PB 每月初常常还没更新当月 → 回退到最近一个「有 PB 数据」的月份，
    # 否则顶部会直接判成 na、底部打分里的 PB 项也会被无故算成不达标。
    pb_keys = [k for k in sorted(pb) if k <= cur_m and pb.get(k) is not None]
    pb_ref_m = pb_keys[-1] if pb_keys else cur_m
    star_keys = [k for k in sorted(star) if k <= cur_m and star.get(k) is not None]
    star_ref_m = star_keys[-1] if star_keys else cur_m
    pb_pct = pct_expand(pb, pb_ref_m)
    star_pct = pct_expand(star, star_ref_m)
    # PB 回退时（pb_ref_m 早于当月）要标记，面板上注明「PB 截至 YYYY-MM」
    pb_stale = (pb_ref_m != cur_m)

    # 抱团度取当月最后交易日
    cc = [k for k in conc_all if k <= month_end[cur_m].replace("-", "")]
    # 量价差取当月最后有值的日
    gp = [k for k in gap_daily if k <= month_end[cur_m]]
    # 距年线
    i = ds.index(month_end[cur_m])
    ma250 = (sum(daily[ds[k]]["close"] for k in range(max(0, i - 249), i + 1))
             / min(250, i + 1))

    # 月度距年线偏离序列（画图用）
    ma_dev_series = {}
    cl = [daily[x]["close"] for x in ds]
    for m, d_ in month_end.items():
        j = ds.index(d_)
        if j < 250:
            continue
        ma = sum(cl[j - 249:j + 1]) / 250
        if ma > 0:
            ma_dev_series[m] = (cl[j] / ma - 1) * 100

    # 红利比回退月份（中证红利更新晚于创业板指是常态）
    _rk = [k for k in sorted(ratio_m) if k <= cur_m and ratio_m.get(k) is not None]
    ratio_ref_m = _rk[-1] if _rk else cur_m
    ratio_stale = (ratio_ref_m != cur_m)

    cur = {
        "m": cur_m,
        "close": m_close.get(cur_m),
        "pb": pb.get(pb_ref_m),
        "pb_ref": pb_ref_m,
        "pb_stale": pb_stale,
        "pb_pct": pb_pct,
        "pb_peak": max(pb.values()) if pb else None,
        "star_pb": star.get(star_ref_m),
        "star_ref": star_ref_m,
        "star_pct": star_pct,
        "conc": conc_all[cc[-1]] if cc else None,
        "gap": gap_daily[gp[-1]] if gp else None,
        "ma_dev": (m_close[cur_m] / ma250 - 1) * 100,
        "dd": (m_close[cur_m] / max(daily[ds[k]]["close"] for k in
                                    range(max(0, i - 249), i + 1)) - 1) * 100,
        "partial": partial,
        "macd_ref": macd_ref_m,
        "macd_state": ("gold" if (macd_all.get(macd_ref_m) and
                                  macd_all[macd_ref_m][0] > macd_all[macd_ref_m][1])
                       else ("dead" if macd_all.get(macd_ref_m) else "na")),
        "macd": macd_all.get(macd_ref_m),
        "ratio": ratio_m.get(ratio_ref_m),
        "ratio_ref": ratio_ref_m,
        "ratio_stale": ratio_stale,
        # 红利比用 10 年滚动分位（不是扩张）：扩张分位会被 2010-2012 的历史低值
        # 长期压制；红利每年除息约 4.5%，比值长期上行 +1.5%/年，固定阈值会逐年失效。
        "ratio_pct": pct_roll(ratio_m, ratio_ref_m, 120) if ratio_m else None,
        # 滚动窗口里 15% / 30% 分位对应的比值，用于展示「还差多少」
        "ratio_q15": q_roll(ratio_m, ratio_ref_m, 0.15, 120) if ratio_m else None,
        "ratio_q30": q_roll(ratio_m, ratio_ref_m, 0.30, 120) if ratio_m else None,
    }

    def win(d):
        lo = f"{int(cur_m[:4]) - 10}-{cur_m[5:]}"
        return {k: v for k, v in d.items() if k >= lo}


    # 统一 X 轴基准：所有子图都用这一份月份列表定位，避免某个数据源
    # 少一个月就整体错位（例如月初乐咕 PB 未更新时 PB 只有 120 个月）
    _ms = sorted(win(m_close))

    return {
        "ms": _ms,
        "close": win(m_close),
        "pb": win(pb), "star": win(star),
        "conc": win(month_end_sample(conc_all)),
        "gap": win(last_valid_month(gap_daily)),
        "ratio_full": ratio_m,
        "ma_dev_series": win(ma_dev_series),
        "ratio": win(ratio_m) if ratio_m else {},
        "macd": win(macd_all) if macd_all else {},
        "macd_gold": macd_gold, "macd_dead": macd_dead,
        "cur": cur, "verdict": judge(cur),
    }


# ---------------------------------------------------------------- 画图

def draw(D, path):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("!! 未安装 matplotlib")
        return

    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC",
                                       "Arial Unicode MS", "STHeiti", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False

    cur, vd = D["cur"], D["verdict"]
    fig = plt.figure(figsize=(15, 25.2))
    outer = fig.add_gridspec(7, 1,
                             height_ratios=[0.84, 0.76, 0.76, 0.76, 0.76, 0.84, 2.35],
                             hspace=0.38)
    axs = [fig.add_subplot(outer[i]) for i in range(7)]
    fig.subplots_adjust(left=0.070, right=0.862, top=0.872, bottom=0.046)

    BASE = D.get("ms") or []
    if not BASE:
        # 纯防御：build() 在无日线时已返回 None，正常路径到不了这里
        print("!! 无月度数据（日线为空），无法出图")
        return

    def mk(ax, vals, color, title, ylab, idx_):
        # 空数据保护：某个源第一次就失败时不要让整张图崩
        if not vals or not BASE:
            ax.set_title(f"{idx_} {title}（数据缺失）", fontsize=12.3,
                         loc="left", pad=8, fontweight="bold")
            ax.text(0.5, 0.5, "数据缺失", transform=ax.transAxes,
                    ha="center", va="center", fontsize=12, color="#999999")
            ax.set_xticks([]); ax.set_yticks([])
            return [], []
        # 统一用 BASE（= 日线月份）定位，保证所有子图 X 轴严格对齐
        ks = [k for k in sorted(vals) if k in BASE]
        if not ks:
            ax.set_title(f"{idx_} {title}（数据缺失）", fontsize=12.3,
                         loc="left", pad=8, fontweight="bold")
            ax.text(0.5, 0.5, "无交集月份", transform=ax.transAxes,
                    ha="center", va="center", fontsize=12, color="#999999")
            ax.set_xticks([]); ax.set_yticks([])
            return [], []
        xs = [BASE.index(k) for k in ks]
        vs = [vals[k] for k in ks]
        ax.plot(xs, vs, color=color, lw=1.9, zorder=6)
        ax.grid(alpha=0.13, ls=":")
        ax.tick_params(labelsize=9)
        ax.set_ylabel(ylab, fontsize=10.5)
        ax.set_title(f"{idx_} {title}", fontsize=12.3, loc="left", pad=8,
                     fontweight="bold")
        ticks, labs, seen = [], [], set()
        for i, k in enumerate(BASE):
            y = k[:4]
            if y not in seen and int(y) % 2 == 0:
                seen.add(y); ticks.append(i); labs.append(y)
        ax.set_xticks(ticks); ax.set_xticklabels(labs, fontsize=9)
        ax.set_xlim(-1, len(BASE) + 5)
        ax.set_xlabel(f"年份（{BASE[0]} ~ {BASE[-1]}）", fontsize=9.2)
        return ks, vs

    def fp(v):
        return f"{v:.0%}" if v is not None else "—"

    # ① 估值：创业板 PB（左）+ 科创50 PB（右）
    ks, vs = mk(axs[0], D["pb"], "#B22222",
                "估值：创业板 PB（左轴）与科创50 PB（右轴）", "创业板 PB", "①")
    axs[0].yaxis.label.set_color("#B22222")
    axs[0].tick_params(axis="y", colors="#B22222")
    if D.get("star"):
        ax2 = axs[0].twinx()
        # 用 BASE 统一定位（不能用 ks）：PB 缺早期月份时 ks ⊂ BASE，
        # 用 ks.index 会让科创50 整条线左移，与 PB 主线错位
        k2 = [k for k in sorted(D["star"]) if k in BASE]
        ax2.plot([BASE.index(k) for k in k2], [D["star"][k] for k in k2],
                 color="#1F4FBF", lw=1.7, ls="--", zorder=5)
        ax2.set_ylabel("科创50 PB（右轴）", fontsize=9.5, color="#1F4FBF")
        ax2.tick_params(axis="y", labelsize=8.5, colors="#1F4FBF")
        ax2.set_xlim(axs[0].get_xlim())
        axs[0].text(0.012, 0.94, "实线=创业板 PB（左）　虚线=科创50 PB（右）",
                    transform=axs[0].transAxes, fontsize=8.5, color="#666666",
                    va="top")
    axs[0].text(0.985, 0.94,
                f"创业板 {cur.get('pb') or 0:.2f}（{fp(cur.get('pb_pct'))} 分位）"
                + (f"　科创50 {cur.get('star_pb') or 0:.2f}"
                   f"（{fp(cur.get('star_pct'))} 分位）" if cur.get("star_pb") else ""),
                transform=axs[0].transAxes, fontsize=9.2, ha="right", va="top",
                fontweight="bold", color="#555555",
                bbox=dict(boxstyle="round,pad=0.3", fc="white",
                          ec="#DDDDDD", alpha=0.92))

    # ② 抱团度
    ks2, vs2 = mk(axs[1], D["conc"], "#6A3D9A",
                  "市场宽度：抱团度 = 沪深300 ÷ 沪深300等权", "抱团度（起点=100）", "②")
    axs[1].axhline(120, color="#C0392B", lw=1.5, ls="--", alpha=0.9, zorder=4)
    axs[1].text(0.012, 120.6, "120：抱团线（加权显著跑赢等权）", fontsize=8.8,
                color="#C0392B", va="bottom", ha="left", fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none",
                          alpha=0.88))
    axs[1].fill_between([0, max(len(BASE) - 1, 0)], 120,
                        (max(vs2) if vs2 else 130) * 1.05,
                        color="#C0392B", alpha=0.08, zorder=1)
    if vs2 and ks2:
        _xl = BASE.index(ks2[-1])
        axs[1].annotate(f"{vs2[-1]:.1f}", xy=(_xl, vs2[-1]),
                        xytext=(_xl + 2, vs2[-1]), textcoords="data",
                        fontsize=9.2, color="#6A3D9A", fontweight="bold",
                        ha="left", va="center", annotation_clip=False,
                        clip_on=False)
    axs[1].text(0.985, 0.94,
                f"当前 {cur.get('conc') or 0:.1f}　"
                + ("已达抱团线" if (cur.get("conc") or 0) >= 120 else "未达抱团线"),
                transform=axs[1].transAxes, fontsize=9.4, ha="right", va="top",
                fontweight="bold",
                color="#C0392B" if (cur.get("conc") or 0) >= 120 else "#555555",
                bbox=dict(boxstyle="round,pad=0.3", fc="white",
                          ec="#DDDDDD", alpha=0.92))

    # ③ 量价背离（只在创业板创新高时才有值）
    ks3 = sorted(D["gap"])
    base = BASE                     # 统一 X 轴基准（日线月份）
    xs3 = [base.index(k) for k in ks3 if k in base]
    vs3 = [D["gap"][k] for k in ks3 if k in base]
    axs[2].scatter(xs3, vs3, s=34, color="#1F4BFB", zorder=7,
                   edgecolors="white", linewidths=0.7)
    # 相邻点连线（中间有断档时不连）
    for a in range(1, len(xs3)):
        if xs3[a] - xs3[a - 1] == 1:
            axs[2].plot([xs3[a - 1], xs3[a]], [vs3[a - 1], vs3[a]],
                        color="#1F4BFB", lw=1.4, alpha=0.75, zorder=6)
    axs[2].axhline(0.15, color="#C0392B", lw=1.4, ls="--", alpha=0.9, zorder=4)
    axs[2].axhline(0, color="#999999", lw=1.0, ls=":", alpha=0.8, zorder=3)
    axs[2].text(0.012, 0.17, "0.15：背离线（价格强于量能）", fontsize=8.8,
                color="#C0392B", va="bottom", ha="left", fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none",
                          alpha=0.88))
    lo = min(vs3) if vs3 else -0.1
    hi = max(vs3) if vs3 else 0.4
    axs[2].set_ylim(min(lo, 0) * 1.25, max(hi, 0.2) * 1.25)
    axs[2].set_xlim(-1, len(base) + 5)
    axs[2].grid(alpha=0.13, ls=":")
    axs[2].tick_params(labelsize=9)
    axs[2].set_ylabel("分位差", fontsize=10.5, color="#1F4BFB")
    axs[2].tick_params(axis="y", colors="#1F4BFB")
    axs[2].set_title("③ 顶背离：价格 252 周分位 − 日均量 252 周分位"
                     "（仅在创业板指处 252 周新高时计算）",
                     fontsize=12.0, loc="left", pad=8, fontweight="bold")
    ticks, labs, seen = [], [], set()
    for i, k in enumerate(base):
        y = k[:4]
        if y not in seen and int(y) % 2 == 0:
            seen.add(y); ticks.append(i); labs.append(y)
    axs[2].set_xticks(ticks); axs[2].set_xticklabels(labs, fontsize=9)
    axs[2].set_xlabel(f"年份（{base[0]} ~ {base[-1]}）　共 {len(ks3)} 个有效月"
                      f"（其余月份不在新高，不予计算）", fontsize=9.0)
    gp_now = cur.get("gap")
    axs[2].text(0.985, 0.94,
                (f"当前 {(gp_now or 0):+.2f}　"
                 + ("已背离" if (gp_now or 0) >= 0.15 else "未背离"))
                if gp_now is not None else "当前不在 252 周新高，背离不适用",
                transform=axs[2].transAxes, fontsize=9.2, ha="right", va="top",
                fontweight="bold",
                color="#C0392B" if (gp_now or 0) >= 0.15 else "#555555",
                bbox=dict(boxstyle="round,pad=0.3", fc="white",
                          ec="#DDDDDD", alpha=0.92))

    # ④ 距年线偏离（底部打分项之一，已不再叠加融资余额——验证对择时无效）
    md4 = D.get("ma_dev_series") or {}
    if md4:
        ks4, vs4 = mk(axs[3], md4, "#B22222",
                      "位置：创业板距年线偏离（%）（≤-25% 计入底部打分）",
                      "距年线偏离（%）", "④")
        axs[3].axhline(-25, color="#1B7A3F", lw=1.5, ls="--", alpha=0.9, zorder=4)
        axs[3].axhline(35, color="#C0392B", lw=1.4, ls="--", alpha=0.8, zorder=4)
        axs[3].axhline(0, color="#999999", lw=1.0, ls=":", alpha=0.7, zorder=3)
        axs[3].fill_between([0, max(len(BASE) - 1, 0)],
                            min(vs4 + [-25]) * 1.15, -25,
                            color="#1B7A3F", alpha=0.07, zorder=1)
        axs[3].text(0.012, -26.5, "-25%：底部达标线", fontsize=8.6,
                    color="#1B7A3F", va="top", ha="left", fontweight="bold",
                    transform=axs[3].get_yaxis_transform(),
                    bbox=dict(boxstyle="round,pad=0.25", fc="white",
                              ec="none", alpha=0.92))
        axs[3].text(0.012, 35, " +35%：顶部警示线", fontsize=8.6,
                    color="#C0392B", va="bottom", ha="left", fontweight="bold",
                    transform=axs[3].get_yaxis_transform(),
                    bbox=dict(boxstyle="round,pad=0.2", fc="white",
                              ec="none", alpha=0.85))
        _dv = cur.get("ma_dev") or 0
        axs[3].text(0.985, 0.94,
                    f"当前 {_dv:+.1f}%"
                    + ("（✓ 已达标）" if _dv <= -25 else f"（距 -25% 还差 {-_dv - 25:.1f}pct）"),
                    transform=axs[3].transAxes, fontsize=9.2, ha="right", va="top",
                    color="#1B7A3F" if _dv <= -25 else "#555555",
                    fontweight="bold",
                    bbox=dict(boxstyle="round,pad=0.3", fc="white",
                              ec="#DDDDDD", alpha=0.92))

    # ⑤ 创业板红利比（仅用于判断底部）
    base5 = BASE
    if D.get("ratio") and base5:
        ks5 = [k for k in sorted(D["ratio"]) if k in base5]
        xs5 = [base5.index(k) for k in ks5]
        vs5 = [D["ratio"][k] for k in ks5]
        if not vs5:
            ks5 = []
        axs[4].plot(xs5, vs5, color="#37474F", lw=1.7, zorder=6,
                    label="红利比（左轴）")
        # 动态阈值：每月 10 年滚动窗口里 15% / 30% 分位对应的比值。
        # 固定水平线已废弃 —— 红利每年除息约 4.5%，比值长期上行，固定线会失效。
        rfull = D.get("ratio_full") or {}
        _qline = {}                      # q → 该曲线的全部数值（供纵轴下限使用）
        for q, lab, col in ((0.15, "15% 重仓线", "#6A3D9A"),
                            (0.30, "30% 定投线", "#1B7A3F")):
            qx, qv = [], []
            for k in ks5:
                v = q_roll(rfull, k, q, 120)
                if v is not None:
                    qx.append(base5.index(k))
                    qv.append(v)
            _qline[q] = qv
            if qv:
                axs[4].plot(qx, qv, color=col, lw=1.6, ls="--", alpha=0.95,
                            zorder=5, label=lab)
                axs[4].text(0.985, qv[-1], f" {lab} {qv[-1]:.3f}",
                            color=col, fontsize=8.4, ha="right", va="bottom",
                            fontweight="bold",
                            transform=axs[4].get_yaxis_transform(),
                            bbox=dict(boxstyle="round,pad=0.2", fc="white",
                                      ec="none", alpha=0.85))
        # 比值跌到虚线下方 = 进入重仓区 / 定投区，直接着色提示
        q30x, q30v = [], []
        for k in ks5:
            if k in base5:
                v = q_roll(rfull, k, 0.30, 120)
                if v is not None:
                    q30x.append(base5.index(k)); q30v.append(v)
        if q30v:
            # 着色「比值低于 30% 定投线」的区域（便宜区），而不是上方
            axs[4].fill_between(q30x,
                                [min(vs5 + q30v) * 0.92] * len(q30v),
                                q30v, color="#1B7A3F", alpha=0.10, zorder=1)
        # 纵轴下限必须把所有阈值曲线的数值都算进去，否则 15% 线可能被裁到图外
        _all = list(vs5) + list(q30v) + [x for v in _qline.values() for x in v]
        if not _all:
            _all = [0.3, 0.6]
        lo5 = min(_all) * 0.94
        hi5 = max(_all) * 1.06
        axs[4].set_ylim(lo5, hi5)
        axs[4].set_xlim(-1, len(base5) + 5)
        axs[4].grid(alpha=0.13, ls=":")
        axs[4].tick_params(labelsize=9)
        axs[4].set_ylabel("红利比", fontsize=10.5)
        axs[4].set_title("⑤ 位置感：创业板红利比 = 创业板指 ÷ 中证红利 000922"
                         "（虚线=10年滚动分位阈值，跌破即进入重仓/定投区）",
                         fontsize=12.0, loc="left", pad=8, fontweight="bold")
        # 图例放左上（该区域数据为空），避免挡住右上角的「当前值」文字框
        axs[4].legend(loc="upper left", fontsize=8.2, framealpha=0.9,
                      ncol=3, handlelength=1.5, columnspacing=1.0)
        ticks, labs, seen = [], [], set()
        for i, k in enumerate(base5):
            y = k[:4]
            if y not in seen and int(y) % 2 == 0:
                seen.add(y); ticks.append(i); labs.append(y)
        axs[4].set_xticks(ticks); axs[4].set_xticklabels(labs, fontsize=9)
        axs[4].set_xlabel(f"年份（{base5[0]} ~ {base5[-1]}）", fontsize=9.2)
        rt_now = cur.get("ratio")
        _rq = cur.get("ratio_pct")
        _q30 = cur.get("ratio_q30")
        axs[4].text(0.985, 0.94,
                    (f"当前 {rt_now:.3f}　10年分位 {_rq:.0%}"
                     + (f"　距30%线 {(_q30 / rt_now - 1) * 100:+.1f}%" if _q30 else ""))
                    if rt_now is not None and _rq is not None else "当前数据缺失",
                    transform=axs[4].transAxes, fontsize=9.4, ha="right",
                    va="top", fontweight="bold", color="#37474F",
                    bbox=dict(boxstyle="round,pad=0.3", fc="white",
                              ec="#DDDDDD", alpha=0.92))

    # ⑥ 月K MACD（滞后指标，仅参考）
    base6 = BASE
    macd = D.get("macd") or {}
    if macd:
        m6 = [k for k in base6 if k in macd]
        xs6 = [base6.index(k) for k in m6]
        difv = [macd[k][0] for k in m6]
        deav = [macd[k][1] for k in m6]
        barv = [macd[k][2] for k in m6]
        axs[5].bar(xs6, barv, width=0.55,
                   color=["#C0392B" if b >= 0 else "#1B7A3F" for b in barv],
                   alpha=0.45, zorder=2)
        axs[5].plot(xs6, difv, color="#1F4FBF", lw=1.5, label="DIF", zorder=6)
        axs[5].plot(xs6, deav, color="#D68910", lw=1.5, label="DEA", zorder=5)
        axs[5].axhline(0, color="#888888", lw=1.0, ls=":", zorder=3)
        # 金叉/死叉打点
        gold_in = [k for k in D.get("macd_gold", []) if k in base6]
        dead_in = [k for k in D.get("macd_dead", []) if k in base6]
        if gold_in:
            axs[5].scatter([base6.index(k) for k in gold_in],
                           [macd[k][0] for k in gold_in],
                           marker="^", s=130, color="#1B7A3F",
                           edgecolors="white", linewidths=1.2, zorder=9)
        if dead_in:
            axs[5].scatter([base6.index(k) for k in dead_in],
                           [macd[k][0] for k in dead_in],
                           marker="v", s=130, color="#C0392B",
                           edgecolors="white", linewidths=1.2, zorder=9)
        axs[5].set_xlim(-1, len(base6) + 5)
        axs[5].grid(alpha=0.13, ls=":")
        axs[5].tick_params(labelsize=9)
        axs[5].set_ylabel("MACD", fontsize=10.5)
        axs[5].set_title("⑥ 月K MACD(12,26,9)：▲金叉 ▼死叉"
                         "（滞后指标，不参与顶部/底部触发，"
                         "只用于区分「预警」与「确认」）",
                         fontsize=12.0, loc="left", pad=8, fontweight="bold")
        ticks, labs, seen = [], [], set()
        for i, k in enumerate(base6):
            y = k[:4]
            if y not in seen and int(y) % 2 == 0:
                seen.add(y); ticks.append(i); labs.append(y)
        axs[5].set_xticks(ticks); axs[5].set_xticklabels(labs, fontsize=9)
        axs[5].set_xlabel(f"年份（{base6[0]} ~ {base6[-1]}）", fontsize=9.2)
        lg = axs[5].legend(loc="upper left", fontsize=8.2, framealpha=0.9,
                           ncol=2)
        lg.get_frame().set_edgecolor("#DDDDDD")
        klast = max(m6) if m6 else None
    if macd and m6 and klast:
        d_if, d_ea, d_bar = macd[klast]
        axs[5].text(0.985, 0.94,
                    f"当前 DIF {d_if:.1f}　DEA {d_ea:.1f}　柱 {d_bar:.1f}　"
                    + ("金叉区间" if d_if > d_ea else "死叉区间"),
                    transform=axs[5].transAxes, fontsize=9.0, ha="right",
                    va="top", fontweight="bold",
                    color="#1B7A3F" if d_if > d_ea else "#C0392B",
                    bbox=dict(boxstyle="round,pad=0.3", fc="white",
                              ec="#DDDDDD", alpha=0.92))
        # 交叉点标注
        for k in gold_in[-3:]:
            axs[5].annotate(k, xy=(base6.index(k), macd[k][0]),
                            xytext=(0, 12), textcoords="offset points",
                            fontsize=7.6, color="#1B7A3F", ha="center")
        for k in dead_in[-3:]:
            axs[5].annotate(k, xy=(base6.index(k), macd[k][0]),
                            xytext=(0, -16), textcoords="offset points",
                            fontsize=7.6, color="#C0392B", ha="center")

    # ⑦ 表 + 结论
    ax = axs[6]
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    ax.set_title("⑦ 指标解读与二维判定（顶部 × 底部 × MACD 确认）", fontsize=12, loc="left", pad=8,
                 fontweight="bold")

    rows = []

    def add(nm, val, thr, txt, col):
        rows.append((nm, val, thr, txt, col))

    # 1 创业板 PB 分位（顶部要 ≥85%，底部要 ≤30%）
    _pbsuf = (f"　截至 {cur['pb_ref']}" if cur.get("pb_stale") else "")
    _rtsuf = (f"　截至 {cur['ratio_ref']}" if cur.get("ratio_stale") else "")
    pv = cur.get("pb_pct")
    pvv = 1.0 if pv is None else pv
    if pv is None:
        add("创业板 PB 分位", f"{cur.get('pb') or 0:.2f}（— ）", "≥85% / ≤30%",
            "数据缺失", "#888888")
    elif pvv >= 0.85:
        add("创业板 PB 分位", f"{cur.get('pb') or 0:.2f}（{fp(pv)}）" + _pbsuf,
            "≥85% / ≤30%", f"顶部达标（{fp(pv)} ≥ 85%）", "#C0392B")
    elif pvv <= 0.30:
        add("创业板 PB 分位", f"{cur.get('pb') or 0:.2f}（{fp(pv)}）" + _pbsuf,
            "≥85% / ≤30%", f"底部达标（{fp(pv)} ≤ 30%）", "#1B7A3F")
    else:
        add("创业板 PB 分位", f"{cur.get('pb') or 0:.2f}（{fp(pv)}）" + _pbsuf,
            "≥85% / ≤30%",
            f"两端都没到（{fp(pv)} 在 30%~85% 之间）", "#888888")

    # 2 抱团度
    cc = cur.get("conc") or 0
    if cc >= 120:
        add("抱团度（宽度）", f"{cc:.1f}", "≥120", f"已抱团（{cc:.1f} ≥ 120）",
            "#C0392B")
    else:
        add("抱团度（宽度）", f"{cc:.1f}", "≥120",
            f"未抱团（{cc:.1f} < 120，差 {120 - cc:.1f}）", "#888888")

    # 3 量价分位差
    gp = cur.get("gap")
    if gp is None:
        add("量价分位差", "不适用", "≥0.15", "不适用（当前不在 252 周新高）",
            "#888888")
    elif gp >= 0.15:
        add("量价分位差", f"{gp:+.2f}", "≥0.15", f"顶背离（{gp:+.2f} ≥ 0.15）",
            "#C0392B")
    else:
        add("量价分位差", f"{gp:+.2f}", "≥0.15",
            f"无背离（{gp:+.2f} < 0.15）", "#888888")

    # 4 距年线偏离
    dev = cur.get("ma_dev") or 0
    if dev >= 35:
        add("距年线偏离", f"{dev:+.1f}%", "≥35% / ≤-25%",
            f"顶部警示（{dev:+.1f}% ≥ 35%）", "#C0392B")
    elif dev <= -25:
        add("距年线偏离", f"{dev:+.1f}%", "≥35% / ≤-25%",
            f"底部达标（{dev:+.1f}% ≤ -25%）", "#1B7A3F")
    else:
        add("距年线偏离", f"{dev:+.1f}%", "≥35% / ≤-25%",
            f"居中（{dev:+.1f}% 在 -25%~35% 之间）", "#888888")

    # 5 250 日回撤
    dd = cur.get("dd")
    if dd is None:
        add("250 日回撤", "数据缺失", "≤-30%", "数据缺失", "#888888")
    elif dd <= -30:
        add("250 日回撤", f"{dd:+.1f}%", "≤-30%",
            f"底部达标（{dd:+.1f}% ≤ -30%）", "#1B7A3F")
    else:
        add("250 日回撤", f"{dd:+.1f}%", "≤-30%",
            f"跌幅不够（{dd:+.1f}% > -30%）", "#888888")

    # 6 创业板红利比（核心过滤器，10 年滚动分位口径）
    rt_ = cur.get("ratio")
    rp_ = cur.get("ratio_pct")
    q30_ = cur.get("ratio_q30")
    if rt_ is None or rp_ is None:
        add("创业板红利比", "数据缺失", "分位 ≤15% / ≤30%", "数据缺失", "#888888")
    elif rp_ <= 0.15:
        add("创业板红利比", f"{rt_:.3f}（10年分位 {rp_:.0%}）" + _rtsuf,
            "分位 ≤15% / ≤30%",
            f"重仓区（分位 {rp_:.0%} ≤ 15%）", "#6A3D9A")
    elif rp_ <= 0.30:
        add("创业板红利比", f"{rt_:.3f}（10年分位 {rp_:.0%}）" + _rtsuf,
            "分位 ≤15% / ≤30%",
            f"定投区（分位 {rp_:.0%} ≤ 30%）", "#1B7A3F")
    else:
        add("创业板红利比", f"{rt_:.3f}（10年分位 {rp_:.0%}）" + _rtsuf,
            "分位 ≤15% / ≤30%",
            (f"未达定投线（分位 {rp_:.0%} > 30%，比值需跌到 {q30_:.3f}）"
             if q30_ else f"未达定投线（分位 {rp_:.0%} > 30%）"), "#888888")

    # 7 月K MACD
    mvv = cur.get("macd")
    if not mvv:
        add("月K MACD", "数据缺失", "确认维度", "数据缺失", "#888888")
    elif mvv[0] > mvv[1]:
        add("月K MACD", f"DIF {mvv[0]:.0f} / DEA {mvv[1]:.0f}", "确认维度",
            f"金叉（DIF 高于 DEA {mvv[0]-mvv[1]:.0f}）", "#1B7A3F")
    else:
        add("月K MACD", f"DIF {mvv[0]:.0f} / DEA {mvv[1]:.0f}", "确认维度",
            f"死叉（DIF 低于 DEA {mvv[1]-mvv[0]:.0f}）", "#C0392B")

    # 8 科创50 PB
    sp = cur.get("star_pct")
    if sp is None:
        add("科创50 PB", f"{cur.get('star_pb') or 0:.2f}", "≥90%",
            "历史不足，算不出分位", "#888888")
    elif sp >= 0.90:
        add("科创50 PB", f"{cur.get('star_pb') or 0:.2f}（{fp(sp)}）", "≥90%",
            f"偏高（{fp(sp)} ≥ 90%，交叉验证）", "#C0392B")
    else:
        add("科创50 PB", f"{cur.get('star_pb') or 0:.2f}（{fp(sp)}）", "≥90%",
            f"未到极端（{fp(sp)} < 90%）", "#888888")


    y = 0.905
    ax.text(0.005, 0.955, "指标", fontsize=9.2, color="#888888", va="top")
    ax.text(0.205, 0.955, "当前值", fontsize=9.2, color="#888888", va="top")
    ax.text(0.430, 0.955, "阈值", fontsize=9.2, color="#888888", va="top")
    ax.text(0.575, 0.955, "状态（是否达标 / 差多少）", fontsize=9.2,
            color="#888888", va="top")
    for nm, v, thr, txt, col in rows:
        ax.text(0.005, y, nm, fontsize=9.4, color="#555555", va="top")
        ax.text(0.205, y, v, fontsize=9.3, color="#111111",
                fontweight="bold", va="top")
        ax.text(0.430, y, thr, fontsize=8.9, color="#888888", va="top")
        ax.text(0.575, y, txt, fontsize=9.2, color=col, va="top",
                fontweight="bold")
        y -= 0.042

    # 结论颜色按判定档位映射（原来误用了表格循环残留的 col）
    _cmap = {"top": "#C0392B", "warn": "#D68910", "watch": "#D68910",
             "mid": "#1F4FBF", "none": "#555555",
             "heavy": "#6A3D9A", "buy": "#1B7A3F", "diverge": "#2E86C1",
             "conflict": "#8E44AD", "na": "#999999"}
    vcol = _cmap.get(vd.get("tier"), "#555555")

    # 结论标题（短）
    ax.text(0.005, 0.512, vd.get("short", "—"), fontsize=13.2, color=vcol,
            fontweight="bold", va="top")
    # 二维明细
    tt = {"top": "顶部", "warn": "顶部风险", "watch": "估值偏高",
          "mid": "结构分化", "none": "无顶部信号", "na": "缺数据"}
    bt = {"heavy": "重仓区", "buy": "定投区", "mid": "中性", "na": "缺数据",
          "diverge": "分歧（跌幅深 / 红利比未到定投区）"}
    ax.text(0.005, 0.470,
            f"顶部判定：{tt.get(vd.get('top_tier'), '—')}　｜　"
            f"底部判定：{bt.get(vd.get('bot_tier'), '—')}　｜　"
            f"底部三项打分 {vd.get('bscore', 0)}/3",
            fontsize=9.8, color="#444444", va="top", fontweight="bold")

    # 指标明细
    yy = 0.428
    for ln in (vd.get("lines") or []):
        ax.text(0.015, yy, "· " + ln, fontsize=9.0, color="#555555", va="top")
        yy -= 0.036

    # 分歧/冲突说明
    if vd.get("tier") in ("diverge", "conflict"):
        import textwrap
        yy -= 0.004
        for seg in textwrap.wrap(vd.get("verdict", ""), 92)[:2]:
            ax.text(0.015, yy, seg, fontsize=8.3, color=vcol, va="top")
            yy -= 0.032

    # 触发/解除：全部显示（原来只画 tg[:2]，会把最关键的那条裁掉）
    tg = vd.get("triggers") or []
    if tg:
        yy -= 0.004
        ax.text(0.005, yy, "触发/解除条件：", fontsize=9.6, color="#333333",
                va="top", fontweight="bold")
        yy -= 0.042
        for t in tg:
            ax.text(0.015, yy, "→ " + t, fontsize=8.7, color="#1B7A3F",
                    va="top")
            yy -= 0.032

    # 标题
    fig.text(0.5, 0.976, "创业板 · 顶部与底部判断", ha="center", fontsize=20,
             fontweight="bold")
    # 标题行：用列表单独拼每一段，避免 f-string 与条件表达式混用被吞
    _parts = [
        (f"PB {cur.get('pb') or 0:.2f}（{fp(cur.get('pb_pct'))} 分位"
         + (f"·截{cur['pb_ref'][2:]}" if cur.get("pb_stale") else "") + "）"),
        f"抱团度 {cur.get('conc') or 0:.1f}",
        (f"量价差 {cur['gap']:+.2f}" if cur.get("gap") is not None
         else "量价差 不适用"),
        f"距年线 {(cur.get('ma_dev') or 0):+.1f}%",
        (f"红利比 {cur['ratio']:.3f}（{cur.get('ratio_pct'):.0%} 分位"
         + (f"·截{cur['ratio_ref'][2:]}" if cur.get("ratio_stale") else "") + "）"
         if cur.get("ratio") is not None and cur.get("ratio_pct") is not None
         else f"红利比 {cur.get('ratio') or 0:.3f}"),
    ]
    if D.get("macd"):
        _mk = max(D["macd"])
        _parts.append("MACD " + ("金叉" if D["macd"][_mk][0] > D["macd"][_mk][1]
                                 else "死叉"))
    if cur.get("partial"):
        _parts.append(f"{cur['m']} 未走完")
    # 指标行与结论行分开，避免任何一端被裁
    fig.text(0.5, 0.9515, "　×　".join(_parts),
             ha="center", fontsize=10.2, color="#B22222", fontweight="bold")
    fig.text(0.5, 0.9295, f"→　{vd.get('short', '—')}",
             ha="center", fontsize=11.6, color="#B22222", fontweight="bold")
    fig.text(0.5, 0.906,
             "判定规则：PB≥85% 且 抱团度≥120 → 顶部预警（12 个月/3 段，2 段已验证下跌）｜"
             "2015 杠杆普涨牛不触发（抱团度仅 91）",
             ha="center", fontsize=9.4, color="#666666")
    fig.text(0.070, 0.023,
             "口径：PB/科创50 用逐步扩张分位；红利比用 10 年滚动分位（有上行漂移）；"
             "抱团度/回撤/距年线用原始数值｜融资余额已验证无效，已移除",
             fontsize=7.6, color="#999999", va="bottom")
    fig.text(0.070, 0.010,
             f"数据：新浪 399006 日线｜乐咕 PB（399006.SZ / 000688.SH）｜"
             f"中证官网 000300 / 000984｜腾讯 000922 中证红利　"
             f"生成 {datetime.now():%Y-%m-%d %H:%M}",
             fontsize=7.6, color="#999999", va="bottom")

    os.makedirs(OUT, exist_ok=True)
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)
    print(f"\n图已生成 {path}")


def main():
    D = build()
    if not D:
        print("!! 数据不足，无法出图")
        return
    cur, vd = D["cur"], D["verdict"]
    md_ = D.get("macd") or {}

    def fp(v):
        return f"{v:.0%}" if v is not None else "—"

    print("=" * 68)
    print(f"最新月份 {cur['m']}" + ("（当月未走完，指标会随月内波动）"
                                    if cur.get("partial") else "（已收盘）"))
    print("=" * 68)
    def num(v, fmt=">10.0f", alt="—"):
        return format(v, fmt) if v is not None else alt

    print(f"  创业板指点位      {num(cur.get('close'))}")
    print(f"  创业板 PB         {num(cur.get('pb'), '>10.2f')}   分位 {fp(cur.get('pb_pct'))}"
          f"   历史峰值 {num(cur.get('pb_peak'), '.2f')}")
    if cur.get("star_pb"):
        print(f"  科创50 PB         {num(cur.get('star_pb'), '>10.2f')}"
              f"   分位 {fp(cur.get('star_pct'))}")
    print(f"  抱团度            {num(cur.get('conc'), '>10.1f')}   （≥120 为抱团）")
    print(f"  量价分位差        "
          + (f"{cur['gap']:>+10.2f}   （≥0.15 为背离）"
             if cur.get("gap") is not None
             else "    不适用   （当前不在 252 周新高）"))
    print(f"  距年线偏离        {num(cur.get('ma_dev'), '>+10.1f')}%")
    print(f"  距250日高回撤     {num(cur.get('dd'), '>+10.1f')}%")
    if cur.get("ratio") is not None:
        print(f"  创业板红利比      {cur['ratio']:>10.3f}      分位 {fp(cur['ratio_pct'])}"
              f"（10年分位）   ≤15% 重仓 / ≤30% 定投")
    if md_:
        kk = max(md_)
        print(f"  月K MACD          DIF {md_[kk][0]:>8.1f}  DEA {md_[kk][1]:>8.1f}  "
              f"柱 {md_[kk][2]:>9.1f}  "
              f"{'金叉区间' if md_[kk][0] > md_[kk][1] else '死叉区间'}"
              f"（滞后指标，仅参考）")
    print("\n" + "=" * 68)
    print(f"判定：{vd.get('verdict')}")
    print("=" * 68)
    for ln in vd.get("lines") or []:
        print(f"  {ln}")
    print(f"\n顶部判定：{vd.get('top_txt')}")
    print(f"底部判定：{vd.get('bot_txt')}")
    print(f"底部三项打分：{vd.get('bscore', 0)}/3（回撤≤-30% / 距年线≤-25% / PB分位≤30%）")
    print("\n触发/解除条件：")
    for t in vd.get("triggers") or []:
        print(f"  → {t}")

    fn = f"cyb_cycle_{datetime.now():%Y%m%d_%H%M}.png"
    draw(D, os.path.join(OUT, fn))


if __name__ == "__main__":
    main()
