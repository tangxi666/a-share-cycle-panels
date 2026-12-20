#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
沪深300 · 顶部与底部判断面板（自包含单文件）

核心指标（只判断区间，不给买卖建议）

  ① 股债相对比率分位 —— **顶部与底部都用它**
     ⚠ 分位需要「最少 24 个月」历史。2015 年泡沫期（2014-12~2015-06）
       股债比率只有 12~18 个月数据，分位会假性冲到 100%，
       因此那一段判为「数据不足」不参与判定；
       距年线 ≥25% 会以「极度过热」红字标出，仅作泡沫标记不作触发
       （它在 2014-12 首次触发后，指数又涨了 37%）。
     口径：沪深300全收益 H00300 ÷ 中证非纯债债券型基金 930897（日频算，月末取）
     含义：比率越高，股票相对债券越贵；越低越便宜。
       分位 ≥90% → 顶部区间（近十年覆盖 2018/2021/2026 三次结构顶）
       分位 ≤30% → 加仓区
       分位 ≤25% → 深仓区

  ② 沪深300 PB 分位（整体法）—— 底部估值
     分位 ≤10% → 定投区
     用 PB 而不是 PE：周期与盈利波动会让 PE 失真，PB 更稳定。

  ③ 距年线偏离 —— 只作「极度过热」展示标记，**不作触发条件**
     ≥18% 标红，≥25% 标为历史极端。
     理由：2018-01 顶部只到 +14.2%、2026-06 只到 +9.3%，
     用 ≥18% 做触发会漏掉这两次；而且它是价格派生指标，
     与 PB、股债比率高度相关，没有独立信息。

  250 日回撤 —— 底部辅助（衡量跌幅够不够）
  MACD —— 确认维度，不作触发（滞后 4~11 个月）

为什么去掉的指标

  抱团度（沪深300 ÷ 沪深300等权）：对沪深300 自身无效。
    2018-01 顶部 113.9，而 2018-12 底部 116.0，底部反而更高；
    ≥115 触发 25 次，后续 12 个月 +36% 与 −21.6% 都出现过。

  股债性价比 ERP（盈利收益率 − 10Y国债）：10Y 已降到 1.551% 且会长期低位，
    导致 ERP 被系统性抬高、分位失去区分度。实测改用 PB 分位替代后
    结论几乎不变（+20.5% → +18.8%），故去掉。
    注意：本面板的「股债相对比率」用的是债券基金指数而非 10Y 收益率，
    衡量的是已经实现的相对表现，不受未来利率水平假设影响。

  沪市融资余额：已验证对择时无效（趋势变量，牛市里长期贴顶），
    且不提供增量信息，故不画图。

判定规则

  顶部档（由股债比率分位决定）
    warn    ≥90%   顶部区间
    watch   距年线≥18% 但股债分位<90%  → 股价偏热，但相对债券不算贵
    na      股债比率数据不足 24 个月
    none    其余

  底部档（由 PB 分位与股债比率分位决定，按严格程度分三档）
    deep    股债比率分位 ≤25%                 深仓区
    heavy   PB≤10% 且 股债比率分位 ≤30%       加仓区
    buy     PB≤10%（股债分位 >30%）           定投区
    low     PB 分位 ≤20%                      偏低，未进定投区
    mid     其余

  冲突：顶部与底部同时成立 → 人工复核

  注：所有阈值都是在历史顶部/底部区间上校准出来的，样本很少
     （2014 年以来沪深300 只经历过 3~4 次可识别的顶和底）。
     每年用新数据复核一次触发频率和区间覆盖情况。

数据源
  沪深300 000300 日线                     新浪财经 K 线接口（2008-01 起）
  沪深300 PB / PE(TTM) 整体法             乐咕 index-basic-pb / index-basic-pe
                                          （000300.SH，261 月，2005-04 起）
  沪深300全收益 H00300                    中证指数官网 index-perf
  中证非纯债债券型基金 930897              中证指数官网 index-perf

分位口径
  一律用「逐步扩张窗口」——只用截至当时的数据，模拟当时真正能看到的信息。
  图表只画近 10 年，但分位数按该序列的全历史算。

用法
  python hs300_panel.py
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
    # 直接写盘会把好缓存覆盖掉，之后几天都读不到数据。
    # 逐子键判断：新值为空就保留旧值。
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

def fetch_hs300_daily():
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           "CN_MarketData.getKLineData?symbol=sh000300&scale=240&ma=no&datalen=4600")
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


def _legulegu_index(kind):
    """kind: 'pb' / 'pe'。返回 {YYYY-MM: 值}"""
    import hashlib
    import http.cookiejar
    tok = hashlib.md5(datetime.now().date().isoformat().encode()).hexdigest()
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    for pg in ("hs300-pb", "hs300-pe"):
        try:
            op.open(urllib.request.Request(
                f"https://legulegu.com/stockdata/{pg}",
                headers={"User-Agent": UA}), timeout=25).read()
        except Exception:
            pass
        time.sleep(0.8)
    url = (f"https://legulegu.com/api/stockdata/index-basic-{kind}"
           f"?token={tok}&indexCode=000300.SH")
    for _ in range(4):
        try:
            r = op.open(urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Referer": "https://legulegu.com/stockdata/hs300-pb"}),
                timeout=30)
            j = json.loads(r.read())
            d = j.get("data") if isinstance(j, dict) else j
            if d:
                if kind == "pb":
                    return {x["date"][:7]: x["addPb"] for x in d if x.get("addPb")}
                return {x["date"][:7]: x["addTtmPe"] for x in d
                        if x.get("addTtmPe")}
        except Exception:
            pass
        time.sleep(4)
    return {}


def fetch_csindex_pair():
    """沪深300全收益 H00300 + 中证非纯债债券型基金 930897"""
    out = {}
    for code, key in (("H00300", "h300tr"), ("930897", "bondfund")):
        url = ("https://www.csindex.com.cn/csindex-home/perf/index-perf"
               f"?indexCode={code}&startDate=20140101&endDate=20501231")
        for _ in range(4):
            try:
                req = urllib.request.Request(url, headers={
                    "User-Agent": UA,
                    "Referer": "https://www.csindex.com.cn/"})
                with urllib.request.urlopen(req, timeout=90) as r:
                    data = json.loads(r.read()).get("data") or []
                if data:
                    out[key] = {str(x["tradeDate"])[:8]: x.get("close")
                                for x in data if x.get("close")}
                    break
            except Exception:
                time.sleep(5)
        time.sleep(2)
    return out


def fetch_all():
    return {
        "hs300_daily": fetch_hs300_daily(),
        "hs300_pb": _legulegu_index("pb"),
        "hs300_pe": _legulegu_index("pe"),
    } | fetch_csindex_pair()


# ---------------------------------------------------------------- 计算

def q_expand(series, m, q, minn=24):
    """扩张窗口内分位 q 对应的原始值，用于画随时间变化的参考线。
    与 pct_expand 同口径（只用截至 m 的数据），不用未来数据。"""
    if not series or m not in series:
        return None
    ks = [k for k in sorted(series) if k <= m]
    w = sorted(series[k] for k in ks if series.get(k) is not None)
    if len(w) < minn:
        return None
    return w[int(q * (len(w) - 1))]


def pct_expand(series, m, minn=12):
    """逐步扩张窗口分位：只用截至 m 的数据"""
    if not series or m not in series or series.get(m) is None:
        return None
    ks = [k for k in sorted(series) if k <= m]
    w = [series[k] for k in ks if series.get(k) is not None]
    if len(w) < minn:
        return None
    return sum(1 for v in w if v <= series[m]) / len(w)


def make_macd(month_close, fast=12, slow=26, sig=9):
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
    return {ks[i]: (dif[i], dea[i], 2 * (dif[i] - dea[i]))
            for i in range(len(ks))}


def cross_dates(macd):
    ks = sorted(macd)
    gold, dead = [], []
    for i in range(1, len(ks)):
        p, c = macd[ks[i - 1]], macd[ks[i]]
        if p[0] <= p[1] and c[0] > c[1]:
            gold.append(ks[i])
        if p[0] >= p[1] and c[0] < c[1]:
            dead.append(ks[i])
    return gold, dead


# ---------------------------------------------------------------- 规则引擎

def judge(cur):
    """股债比率分位（顶部区间）× PB 分位 + 股债比率（底部分档）× MACD（确认）"""

    def d(x):
        return f"{x:.0%}" if x is not None else "—"

    dev = cur.get("ma_dev")
    pbp = cur.get("pb_pct")
    rp = cur.get("ratio_pct")
    dd = cur.get("dd")

    # ---------------- 顶部：股债比率分位 ----------------
    # 距年线≥18% 在 2018/2021/2026 三次结构顶里只碰到 2021 那一次（1/3）：
    # 2018-01 只到 +14.2%、2026-06 只到 +9.3%，都够不上 18%。
    # 而且段首后 12 月平均还是正的（卖完继续涨），不适合做触发条件。
    # 改用股债比率分位（最少 24 个月历史）：覆盖 2018/2021/2026 三次结构顶。
    # 注意：进入区间后仍可能继续上涨（2020-07 之后最大再涨 +14%），
    #      所以它是「区间提示」，不是精确卖点。
    # 2015 年那次因数据不足 24 个月不参与判定，仅由距年线标红提示。
    if rp is None:
        top_tier, top_txt = "na", "股债比率分位缺失（需最少 24 个月数据）"
    elif rp >= 0.90:
        top_tier = "warn"
        top_txt = (f"顶部区间：股债比率分位 {rp:.0%} ≥ 90%"
                   f"（股票相对债券处于历史高位区；进入后仍可能继续上涨）")
    elif dev is not None and dev >= 18:
        top_tier = "watch"
        top_txt = (f"股价偏离偏高：距年线 {dev:+.1f}% ≥ 18%（极度过热标记，"
                   f"不再作为触发条件），股债比率分位 {rp:.0%} 尚未到 90%")
    else:
        top_tier = "none"
        top_txt = (f"无顶部信号：股债比率分位 {rp:.0%}（< 90%）"
                   + (f"，距年线 {dev:+.1f}%" if dev is not None else ""))

    # ---------------- 底部：PB 分位 × 股债比率 ----------------
    # 档位判定只用 PB 与股债比率；回撤(dd)只展示，不参与分档
    b1 = pbp is not None and pbp <= 0.10
    b2 = rp is not None and rp <= 0.30

    if pbp is None and rp is None:
        bot_tier, bot_txt = "na", "PB 与股债比率数据均缺失"
    elif rp is not None and rp <= 0.25:
        bot_tier = "deep"
        bot_txt = f"深仓区：股债比率分位 {d(rp)} ≤ 25%（相对债券最便宜的一档）"
    elif b1 and b2:
        bot_tier = "heavy"
        bot_txt = (f"加仓区：PB 分位 {d(pbp)} ≤10% 且 股债比率分位 {d(rp)} ≤30%"
                   f"（估值与相对价值同时达标）")
    elif b1:
        bot_tier = "buy"
        bot_txt = (f"定投区：PB 分位 {d(pbp)} ≤10%"
                   f"（股债比率分位 {d(rp)} > 30%，相对债券还不够便宜）")
    elif pbp is not None and pbp <= 0.20:
        bot_tier = "low"
        bot_txt = f"偏低：PB 分位 {d(pbp)}，尚未进入定投区（≤10%）"
    else:
        bot_tier = "mid"
        bot_txt = f"中性：PB 分位 {d(pbp)}，股债比率分位 {d(rp)}"

    # ---------------- MACD ----------------
    ms = cur.get("macd_state") or "na"
    macd_txt = ("MACD 已死叉 → 下跌已展开" if ms == "dead"
                else ("MACD 仍金叉 → 转向未确认" if ms == "gold"
                      else "MACD 数据不足"))

    # ---------------- 综合 ----------------
    BOT = ("deep", "heavy")
    TOP = ("warn",)              # 顶部区间（股债分位≥90%）；≥95% 档因缺少独立样本已删除
    if top_tier == "na" and bot_tier == "na":
        tier = "na"
        short = "数据不足，无法判断"
        full = "顶部与底部的关键指标均缺失，请检查数据源"
    # 注：以下三类分支在数学上不可达，已删除
    #   「顶部区间（底部指标缺失）」：bot=na 需 rp=None，top=warn 需 rp≥90%，矛盾
    #   「深仓/加仓（顶部指标缺失）」：top=na 需 rp=None，bot=deep/heavy 需 rp≤30%，矛盾
    #   conflict：top=warn 需 rp≥90%，bot=deep/heavy 需 rp≤30%，矛盾
    elif top_tier == "warn":
        tier, short = "warn", "顶部区间：股债比率分位 ≥90%"
        full = top_txt + "；" + macd_txt
    elif top_tier == "watch":
        tier, short = "watch", "股价偏离偏高，但股债比率未到 90%"
        full = top_txt + "；" + macd_txt
    elif bot_tier == "deep":
        tier, short = "deep", "深仓区：股债比率分位 ≤25%"
        full = bot_txt + f"；{macd_txt}"
    elif bot_tier == "heavy":
        tier, short = "heavy", "加仓区：PB≤10% 且 股债比率≤30%"
        full = bot_txt + f"；{macd_txt}"
    elif bot_tier == "buy":
        tier, short = "buy", "定投区：PB≤10%（相对债券不便宜，只定投不加仓）"
        full = bot_txt
    elif bot_tier == "low":
        tier, short = ("low", "偏低但未到定投区"
                       + ("（顶部指标缺失）" if top_tier == "na" else ""))
        full = bot_txt
    elif bot_tier == "na" or top_tier == "na":
        tier, short = "na", "部分指标缺失，判断不完整"
        full = f"顶部：{top_txt}；底部：{bot_txt}"
    else:
        tier, short = "none", "顶部无信号，底部未到位"
        full = top_txt

    lines = [
        f"估值：PB {'—' if cur.get('pb') is None else format(cur['pb'], '.2f')}（{d(pbp)} 分位"
        + (f"，截至 {cur['pb_ref']}" if cur.get("pb_stale") else "") + "）　"
        f"PE(TTM) {'—' if cur.get('pe') is None else format(cur['pe'], '.2f')}（{d(cur.get('pe_pct'))} 分位）",
        f"股债：沪深300全收益 ÷ 非纯债债基 = "
        f"{'—' if cur.get('ratio') is None else format(cur['ratio'], '.4f')}（{d(rp)} 分位"
        + (f"，截至 {cur['ratio_ref']}" if cur.get("ratio_stale") else "") + "）",
        (f"位置：距年线 {dev:+.1f}%" if dev is not None
         else "位置：距年线 数据缺失")
        + (f"　距 250 日高回撤 {dd:+.1f}%" if dd is not None
           else "　回撤 数据缺失"),
        f"点位：{'—' if cur.get('close') is None else format(cur['close'], '.0f')}",
    ]
    mv = cur.get("macd")
    if mv:
        lines.append(f"动量：月K MACD DIF {mv[0]:.0f} / DEA {mv[1]:.0f} / "
                     f"柱 {mv[2]:.0f} → {macd_txt}")

    trig = []
    if top_tier not in TOP:
        if rp is not None:
            trig.append(f"股债比率分位升到 90% 以上 → 进入顶部区间（当前 {rp:.0%}）")
        if dev is not None and dev >= 18:
            trig.append(f"距年线 {dev:+.1f}% 已属极度过热（仅提示，不触发）")
    else:
        if rp is not None:
            trig.append(f"股债比率分位回落到 90% 以下 → 顶部区间解除（当前 {rp:.0%}）")
    in_top = top_tier in TOP
    if bot_tier not in BOT and not in_top:
        if pbp is None:
            if rp is not None and rp > 0.30:
                trig.append(f"股债比率分位跌到 30% 以下 → 加仓区条件之一达标"
                            f"（当前 {d(rp)}；PB 数据缺失）")
        elif pbp > 0.10:
            trig.append(f"PB 分位跌到 10% 以下 → 进入定投区（当前 {d(pbp)}）")
        elif rp is not None and rp > 0.30:
            trig.append(f"股债比率分位跌到 30% 以下 → 从定投区升级为加仓区"
                        f"（当前 {d(rp)}）")
        if rp is not None and rp > 0.25:
            trig.append(f"股债比率分位跌到 25% 以下 → 深仓区（当前 {d(rp)}）")
    elif bot_tier in BOT:
        if bot_tier == "deep":
            trig.append(f"股债比率分位回升破 25% → 退出深仓区（当前 {d(rp)}）")
        elif bot_tier == "heavy":
            trig.append(f"股债比率分位回升破 30% → 退回定投区（当前 {d(rp)}）")
        else:
            trig.append(f"PB 分位回升破 10% → 退出定投区（当前 {d(pbp)}）")
    return {"ok": True, "short": short, "full": full, "tier": tier,
            "top_tier": top_tier, "top_txt": top_txt,
            "bot_tier": bot_tier, "bot_txt": bot_txt,
            "lines": lines, "triggers": trig}


# ---------------------------------------------------------------- 组装

def build():
    print("取数中…")
    raw = cached("hs300top_raw", fetch_all, days=1)
    if not raw or not raw.get("hs300_daily"):
        return None

    daily = raw["hs300_daily"]
    pb = raw.get("hs300_pb") or {}
    pe = raw.get("hs300_pe") or {}

    ds = sorted(daily)
    cl = [daily[x]["close"] for x in ds]
    month_end = {}
    for x in ds:
        month_end[x[:7]] = x
    all_month_close = {m: daily[d]["close"] for m, d in month_end.items()}

    ma_dev_s, dd_s = {}, {}
    for m, d_ in month_end.items():
        j = ds.index(d_)
        if j < 250:
            continue
        ma = sum(cl[j - 249:j + 1]) / 250
        pk = max(cl[j - 249:j + 1])
        if ma > 0:
            ma_dev_s[m] = (cl[j] / ma - 1) * 100
        if pk > 0:
            dd_s[m] = (cl[j] / pk - 1) * 100

    # 股债相对：H00300 ÷ 930897，月末采样
    h3 = raw.get("h300tr") or {}
    bf = raw.get("bondfund") or {}
    ratio_m = {}
    if h3 and bf:
        for k in sorted(set(h3) & set(bf)):
            if bf[k]:
                ratio_m[f"{k[:4]}-{k[4:6]}"] = h3[k] / bf[k]

    cur_m = max(month_end)
    # 当月是否已收盘
    _today = datetime.now().strftime("%Y-%m")
    partial = (cur_m == _today)

    # 月K MACD 只用「已收盘」的月份：当月未走完时剔除，
    # 否则金叉/死叉会在月内来回翻（实测 DIF 月内可差 41 点）。
    _macd_months = [m for m in sorted(all_month_close)
                    if not (partial and m == cur_m)]
    macd_all = make_macd({m: all_month_close[m] for m in _macd_months})
    gold, dead = cross_dates(macd_all)
    macd_ref = max(_macd_months) if _macd_months else cur_m
    # 乐咕 PB/PE 每月初常常还没更新当月 → 回退到最近一个有数据的月份，
    # 否则顶部会直接判 na，底部分档里的 PB 项也会被无故算成不达标。
    def _ref(series):
        ks = [k for k in sorted(series) if k <= cur_m and series.get(k) is not None]
        return ks[-1] if ks else cur_m
    pb_ref = _ref(pb)
    pe_ref = _ref(pe)
    ratio_ref = _ref(ratio_m)
    pb_stale = (pb_ref != cur_m)
    cur = {
        "m": cur_m,
        "close": all_month_close.get(cur_m),
        "pb": pb.get(pb_ref),
        "pb_ref": pb_ref,
        "pb_stale": pb_stale,
        "pb_pct": pct_expand(pb, pb_ref),
        "pe": pe.get(pe_ref),
        "pe_ref": pe_ref,
        "pe_pct": pct_expand(pe, pe_ref),
        "ma_dev": ma_dev_s.get(cur_m),
        "dd": dd_s.get(cur_m),
        "macd": macd_all.get(macd_ref),
        "macd_ref": macd_ref,
        "partial": partial,
        "ratio": ratio_m.get(ratio_ref),
        "ratio_ref": ratio_ref,
        "ratio_stale": (ratio_ref != cur_m),
        # 股债比率需要 24 个月最少历史：2014-12 只有 12 个月数据时
        # 分位会算成 100%，产生假顶部信号（当月距年线 +49%，之后还涨 37%）。
        "ratio_pct": pct_expand(ratio_m, ratio_ref, 24),
        "macd_state": ("gold" if macd_all.get(macd_ref)
                       and macd_all[macd_ref][0] > macd_all[macd_ref][1]
                       else ("dead" if macd_all.get(macd_ref) else "na")),
    }

    def win(d):
        lo = f"{int(cur_m[:4]) - 10}-{cur_m[5:]}"
        return {k: v for k, v in d.items() if k >= lo}

    # 统一 X 轴基准：所有子图都用这一份月份列表定位
    _ms = sorted(win(all_month_close))

    return {
        "ms": _ms,
        "pb": win(pb), "pe": win(pe),
        "ma_dev": win(ma_dev_s), "dd": win(dd_s),
        "ratio": win(ratio_m) if ratio_m else {},
        "ratio_full": ratio_m,
        "close": win(all_month_close),
        "macd": win(macd_all),
        "macd_gold": gold, "macd_dead": dead,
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
    fig = plt.figure(figsize=(15, 21.6))
    outer = fig.add_gridspec(6, 1,
                             height_ratios=[0.86, 0.80, 0.80, 0.80, 0.84, 2.10],
                             hspace=0.40)
    axs = [fig.add_subplot(outer[i]) for i in range(6)]
    fig.subplots_adjust(left=0.070, right=0.862, top=0.880, bottom=0.042)

    def fv(v, fmt=".2f", alt="缺失"):
        """缺数据显示「缺失」而不是 0，避免无法与真实 0 区分。"""
        return format(v, fmt) if v is not None else alt

    BASE = D.get("ms") or []
    if not BASE:
        print("!! 无月度数据（日线为空），无法出图")
        return

    def mk(ax, vals, color, title, ylab, idx_):
        # 空数据保护 + 统一用 BASE 定位
        ks = [k for k in sorted(vals) if k in BASE] if vals and BASE else []
        if not ks:
            ax.set_title(f"{idx_} {title}（数据缺失）", fontsize=12.2,
                         loc="left", pad=8, fontweight="bold")
            ax.text(0.5, 0.5, "数据缺失", transform=ax.transAxes,
                    ha="center", va="center", fontsize=12, color="#999999")
            ax.set_xticks([]); ax.set_yticks([])
            return [], []
        xs = [BASE.index(k) for k in ks]
        vs = [vals[k] for k in ks]
        ax.plot(xs, vs, color=color, lw=1.8, zorder=6)
        ax.grid(alpha=0.13, ls=":")
        ax.tick_params(labelsize=9)
        ax.set_ylabel(ylab, fontsize=10.5)
        ax.set_title(f"{idx_} {title}", fontsize=12.2, loc="left", pad=8,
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

    base = BASE                     # 统一 X 轴基准

    # ① 估值
    ks, vs = mk(axs[0], D["pb"], "#B22222",
                "估值：沪深300 PB 整体法（左）与 PE(TTM)（右）", "PB（整体法）", "①")
    axs[0].yaxis.label.set_color("#B22222")
    axs[0].tick_params(axis="y", colors="#B22222")
    if D.get("pe"):
        ax2 = axs[0].twinx()
        k2 = [k for k in base if k in D["pe"]]
        ax2.plot([base.index(k) for k in k2], [D["pe"][k] for k in k2],
                 color="#1F4FBF", lw=1.6, ls="--", zorder=5)
        ax2.set_ylabel("PE(TTM)（右轴）", fontsize=9.5, color="#1F4FBF")
        ax2.tick_params(axis="y", labelsize=8.5, colors="#1F4FBF")
        ax2.set_xlim(axs[0].get_xlim())
        axs[0].text(0.012, 0.94, "实线=PB（左）　虚线=PE(TTM)（右）",
                    transform=axs[0].transAxes, fontsize=8.5, color="#666666",
                    va="top")
    axs[0].text(0.985, 0.94,
                f"PB {fv(cur.get('pb'))}（{fp(cur.get('pb_pct'))}）　"
                f"PE {fv(cur.get('pe'))}（{fp(cur.get('pe_pct'))}）",
                transform=axs[0].transAxes, fontsize=9.2, ha="right", va="top",
                fontweight="bold", color="#555555",
                bbox=dict(boxstyle="round,pad=0.3", fc="white",
                          ec="#DDDDDD", alpha=0.92))

    # ② 距年线
    ks2, vs2 = mk(axs[1], D["ma_dev"], "#D68910",
                  "偏离度：距离年线偏离（%）（≥18% 仅作极度过热标记）", "距年线偏离（%）", "②")
    axs[1].axhline(18, color="#C0392B", lw=1.7, ls="--", alpha=0.95, zorder=4)
    axs[1].axhline(0, color="#999999", lw=1.0, ls=":", alpha=0.8, zorder=3)
    if vs2:
        axs[1].fill_between([0, max(len(BASE) - 1, 0)], 18,
                            max(max(vs2), 20) * 1.18,
                            color="#C0392B", alpha=0.08, zorder=1)
    axs[1].text(0.012, 18.4, "18%：极度过热标记（仅展示，不作触发条件）",
                fontsize=9.0, color="#C0392B", va="bottom", ha="left",
                fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.28", fc="white", ec="none",
                          alpha=0.9))
    dv = cur.get("ma_dev")
    axs[1].text(0.985, 0.94,
                (f"当前 {dv:+.1f}%　" + ("已属极度过热" if dv >= 18 else
                                      f"离过热线还差 {18 - dv:.1f}pct"))
                if dv is not None else "当前数据缺失",
                transform=axs[1].transAxes, fontsize=9.4, ha="right", va="top",
                fontweight="bold",
                color="#C0392B" if dv >= 18 else "#555555",
                bbox=dict(boxstyle="round,pad=0.3", fc="white",
                          ec="#DDDDDD", alpha=0.92))

    # ③ 回撤
    ks3, vs3 = mk(axs[2], D["dd"], "#1B7A3F",
                  "回撤：距 250 日高回撤（%）（仅展示，不参与分档）", "回撤（%）", "③")
    axs[2].axhline(-15, color="#1B7A3F", lw=1.5, ls="--", alpha=0.9, zorder=4)
    if vs3:
        axs[2].fill_between([0, max(len(BASE) - 1, 0)], -15,
                            min(min(vs3), -20) * 1.1,
                            color="#1B7A3F", alpha=0.08, zorder=1)
    axs[2].text(0.012, -14.2, "-15%：参考线（仅展示）", fontsize=8.8, color="#1B7A3F",
                va="top", ha="left", fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none",
                          alpha=0.88))
    ddn = cur.get("dd")
    # 放左下角：右上角会被曲线右端压住
    axs[2].text(0.012, 0.06,
                (f"当前 {ddn:+.1f}%（"
                 + ("跌幅已超 15%" if ddn <= -15 else "未超 15%") + "）"
                 if ddn is not None else "当前数据缺失"),
                transform=axs[2].transAxes, fontsize=9.4, ha="left", va="bottom",
                fontweight="bold",
                color="#1B7A3F" if ddn <= -15 else "#555555",
                bbox=dict(boxstyle="round,pad=0.3", fc="white",
                          ec="#DDDDDD", alpha=0.92))

    # ④ 股债相对：H00300 ÷ 930897
    if D.get("ratio"):
        ks4, vs4 = mk(axs[3], D["ratio"], "#6A3D9A",
                      "股债相对：沪深300全收益 ÷ 中证非纯债债券型基金（越低越便宜）",
                      "股债比率", "④")
        rp = cur.get("ratio_pct")
        # 25% / 90% 分位线：每月按「扩张窗口」重算，与判定口径完全一致，
        # 不用未来数据（原来是把近10年整段排序，图上线与表里分位对不上）
        full = D.get("ratio_full") or {}
        _qln = {}
        for _q, _col, _lab, _ls in ((0.25, "#1B7A3F", "25% 深仓线", "-"),
                                    (0.30, "#6A3D9A", "30% 加仓线", "--"),
                                    (0.90, "#C0392B", "90% 顶部线", "--")):
            qx, qv = [], []
            for k in ks4:
                v = q_expand(full, k, _q)
                if v is not None:
                    qx.append(base.index(k)); qv.append(v)
            _qln[_q] = qv
            if qv:
                axs[3].plot(qx, qv, color=_col, lw=1.4, ls=_ls, alpha=0.9,
                            zorder=4, label=_lab)
        # 底色跟着动态阈值线走（原来用固定水平带，和线本身对不上）
        if vs4 and _qln.get(0.30):
            _q30x = [base.index(k) for k in ks4
                     if q_expand(full, k, 0.30) is not None]
            if _q30x:
                _lo = min(min(vs4), min(_qln[0.30])) * 0.96
                axs[3].fill_between(_q30x, _lo, _qln[0.30],
                                    color="#1B7A3F", alpha=0.07, zorder=1)
        if vs4 and _qln.get(0.90):
            _q90x = [base.index(k) for k in ks4
                     if q_expand(full, k, 0.90) is not None]
            if _q90x:
                _hi = max(max(vs4), max(_qln[0.90])) * 1.04
                axs[3].fill_between(_q90x, _qln[0.90], _hi,
                                    color="#C0392B", alpha=0.07, zorder=1)
        # 三条阈值线用图例说明（放在左上空白区，不压数据线）；
        # 数据不足 24 个月时没有阈值线，此时不创建图例（否则 matplotlib 报警告）
        if any(_qln.values()):
            _lg = axs[3].legend(loc="upper left", fontsize=8.2, framealpha=0.92,
                                ncol=2, handlelength=2.0, columnspacing=1.2)
            _lg.get_frame().set_edgecolor("#DDDDDD")
        else:
            axs[3].text(0.5, 0.5, "股债比率数据不足 24 个月，无法计算阈值线",
                        transform=axs[3].transAxes, ha="center", va="center",
                        fontsize=10, color="#999999")
        axs[3].text(0.985, 0.94,
                    f"当前 {fv(cur.get('ratio'), '.4f')}"
                    f"（{fp(rp)} 分位）　"
                    + ("已达深仓区" if rp is not None and rp <= 0.25
                       else f"离 25% 分位还差 {(rp - 0.25) * 100:.0f}pct"
                       if rp is not None else ""),
                    transform=axs[3].transAxes, fontsize=9.2, ha="right",
                    va="top", fontweight="bold", color="#6A3D9A",
                    bbox=dict(boxstyle="round,pad=0.3", fc="white",
                              ec="#DDDDDD", alpha=0.92))

    # ⑤ MACD
    macd = D.get("macd") or {}
    if macd:
        m5 = [k for k in base if k in macd]
        xs5 = [base.index(k) for k in m5]
        barv = [macd[k][2] for k in m5]
        axs[4].bar(xs5, barv, width=0.55,
                   color=["#C0392B" if b >= 0 else "#1B7A3F" for b in barv],
                   alpha=0.45, zorder=2)
        axs[4].plot(xs5, [macd[k][0] for k in m5], color="#1F4FBF", lw=1.5,
                    label="DIF", zorder=6)
        axs[4].plot(xs5, [macd[k][1] for k in m5], color="#D68910", lw=1.5,
                    label="DEA", zorder=5)
        axs[4].axhline(0, color="#888888", lw=1.0, ls=":", zorder=3)
        gi = [k for k in D.get("macd_gold", []) if k in base]
        di = [k for k in D.get("macd_dead", []) if k in base]
        if gi:
            axs[4].scatter([base.index(k) for k in gi], [macd[k][0] for k in gi],
                           marker="^", s=120, color="#1B7A3F",
                           edgecolors="white", linewidths=1.1, zorder=9)
        if di:
            axs[4].scatter([base.index(k) for k in di], [macd[k][0] for k in di],
                           marker="v", s=120, color="#C0392B",
                           edgecolors="white", linewidths=1.1, zorder=9)
        axs[4].set_xlim(-1, len(base) + 5)
        axs[4].grid(alpha=0.13, ls=":")
        axs[4].tick_params(labelsize=9)
        axs[4].set_ylabel("MACD", fontsize=10.5)
        axs[4].set_title("⑤ 月K MACD(12,26,9)：▲金叉 ▼死叉（确认维度，不作触发）",
                         fontsize=12.0, loc="left", pad=8, fontweight="bold")
        ticks, labs, seen = [], [], set()
        for i, k in enumerate(base):
            y = k[:4]
            if y not in seen and int(y) % 2 == 0:
                seen.add(y); ticks.append(i); labs.append(y)
        axs[4].set_xticks(ticks); axs[4].set_xticklabels(labs, fontsize=9)
        axs[4].set_xlabel(f"年份（{base[0]} ~ {base[-1]}）", fontsize=9.2)
        lg = axs[4].legend(loc="upper left", fontsize=8.2, framealpha=0.9,
                           ncol=2)
        lg.get_frame().set_edgecolor("#DDDDDD")
        mv = cur.get("macd")
        if mv:
            axs[4].text(0.985, 0.94,
                        f"DIF {mv[0]:.0f}　DEA {mv[1]:.0f}　柱 {mv[2]:.0f}　"
                        + ("金叉" if mv[0] > mv[1] else "死叉"),
                        transform=axs[4].transAxes, fontsize=9.0, ha="right",
                        va="top", fontweight="bold",
                        color="#1B7A3F" if mv[0] > mv[1] else "#C0392B",
                        bbox=dict(boxstyle="round,pad=0.3", fc="white",
                                  ec="#DDDDDD", alpha=0.92))

    # ⑥ 表 + 结论
    ax = axs[5]
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    ax.set_title("⑥ 指标解读与双向判定（股债比率分位 × PB 分位 × MACD 确认）",
                 fontsize=12, loc="left", pad=8, fontweight="bold")

    rows = []

    def add(nm, val, thr, txt, col):
        rows.append((nm, val, thr, txt, col))

    pbp = cur.get("pb_pct")
    _pbtag = (f"　截至 {cur['pb_ref']}" if cur.get("pb_stale") else "")
    _rttag = (f"　截至 {cur['ratio_ref']}" if cur.get("ratio_stale") else "")
    if pbp is None:
        add("PB 分位（整体）", f"{fv(cur.get('pb'))}（—）",
            "≤10%", "数据缺失", "#888888")
    elif pbp <= 0.02:
        add("PB 分位（整体）", f"{fv(cur.get('pb'))}（{fp(pbp)}）" + _pbtag,
            "≤2% 极深", f"极深底部（{fp(pbp)} ≤ 2%）", "#6A3D9A")
    elif pbp <= 0.05:
        add("PB 分位（整体）", f"{fv(cur.get('pb'))}（{fp(pbp)}）" + _pbtag,
            "≤5% 深度", f"估值极低（{fp(pbp)} ≤ 5%）", "#1B7A3F")
    elif pbp <= 0.10:
        add("PB 分位（整体）", f"{fv(cur.get('pb'))}（{fp(pbp)}）" + _pbtag,
            "≤10% 定投区", f"定投区（{fp(pbp)} ≤ 10%）", "#1B7A3F")
    else:
        add("PB 分位（整体）", f"{fv(cur.get('pb'))}（{fp(pbp)}）" + _pbtag,
            "≤10%", f"未到定投区（{fp(pbp)} > 10%）", "#888888")

    pep = cur.get("pe_pct")
    add("PE(TTM) 分位", f"{fv(cur.get('pe'))}（{fp(pep)}）",
        "≤10%", f"交叉验证（{fp(pep)}）",
        "#1B7A3F" if pep is not None and pep <= 0.10 else "#888888")

    dev = cur.get("ma_dev")
    if dev is None:
        add("距年线偏离", "数据缺失", "≥25%", "数据缺失", "#888888")
    elif dev >= 25:
        add("距年线偏离", f"{dev:+.1f}%", "≥25%",
            f"极度高估（{dev:+.1f}% ≥ 25%）", "#8E44AD")
    elif dev >= 18:
        add("距年线偏离", f"{dev:+.1f}%", "≥18%",
            f"极度过热（{dev:+.1f}% ≥ 18%，仅标记）", "#C0392B")
    elif dev >= 12:
        add("距年线偏离", f"{dev:+.1f}%", "≥18%",
            f"偏高（{dev:+.1f}%，离 18% 差 {18 - dev:.1f}pct）", "#D68910")
    else:
        add("距年线偏离", f"{dev:+.1f}%", "≥18%",
            f"无顶部风险（{dev:+.1f}% < 18%）", "#888888")

    dd = cur.get("dd")
    if dd is None:
        add("250 日回撤", "数据缺失", "≤-15%", "数据缺失", "#888888")
    elif dd <= -15:
        add("250 日回撤", f"{dd:+.1f}%", "≤-15%",
            f"跌幅已超 15%（{dd:+.1f}%）", "#1B7A3F")
    else:
        add("250 日回撤", f"{dd:+.1f}%", "≤-15%",
            f"跌幅不够（{dd:+.1f}% > -15%）", "#888888")

    mv = cur.get("macd")
    if mv:
        if mv[0] > mv[1]:
            add("月K MACD", f"DIF {mv[0]:.0f} / DEA {mv[1]:.0f}", "确认维度",
                f"金叉（DIF 高于 DEA {mv[0]-mv[1]:.0f}）", "#1B7A3F")
        else:
            add("月K MACD", f"DIF {mv[0]:.0f} / DEA {mv[1]:.0f}", "确认维度",
                f"死叉（DIF 低于 DEA {mv[1]-mv[0]:.0f}）", "#C0392B")
    else:
        add("月K MACD", "数据缺失", "确认维度", "数据缺失", "#888888")

    rp = cur.get("ratio_pct")
    if rp is None:
        add("股债比率分位", "数据缺失", "≤25%", "数据缺失", "#888888")
    elif rp <= 0.25:
        add("股债比率分位", f"{fv(cur.get('ratio'), '.4f')}（{fp(rp)}）" + _rttag,
            "≤25% 深度", f"深仓区（{fp(rp)} ≤ 25%）", "#6A3D9A")
    elif rp <= 0.30:
        add("股债比率分位", f"{fv(cur.get('ratio'), '.4f')}（{fp(rp)}）" + _rttag,
            "≤30% 加仓", f"加仓区（{fp(rp)} ≤ 30%）", "#1B7A3F")
    else:
        add("股债比率分位", f"{fv(cur.get('ratio'), '.4f')}（{fp(rp)}）" + _rttag,
            "≤25% / ≤30%",
            f"未到底部（{fp(rp)} > 30%，离 25% 差 {(rp - 0.25) * 100:.0f}pct）",
            "#888888")

    y = 0.880
    ax.text(0.005, 0.945, "指标", fontsize=9.2, color="#888888", va="top")
    ax.text(0.210, 0.945, "当前值", fontsize=9.2, color="#888888", va="top")
    ax.text(0.445, 0.945, "阈值", fontsize=9.2, color="#888888", va="top")
    ax.text(0.580, 0.945, "状态（是否达标 / 差多少）", fontsize=9.2,
            color="#888888", va="top")
    for nm, v, thr, txt, col in rows:
        ax.text(0.005, y, nm, fontsize=9.4, color="#555555", va="top")
        ax.text(0.210, y, v, fontsize=9.3, color="#111111",
                fontweight="bold", va="top")
        ax.text(0.445, y, thr, fontsize=8.9, color="#888888", va="top")
        ax.text(0.580, y, txt, fontsize=9.2, color=col, va="top",
                fontweight="bold")
        y -= 0.048

    cmap = {"warn": "#C0392B", "watch": "#D68910",
            "deep": "#6A3D9A", "heavy": "#1B7A3F", "buy": "#1B7A3F",
            "low": "#2E86C1",
            "mid": "#1F4FBF", "none": "#555555",
            "na": "#999999"}
    col = cmap.get(vd.get("tier"), "#555555")
    ax.text(0.005, 0.505, vd.get("short", "—"), fontsize=13.2, color=col,
            fontweight="bold", va="top")

    tt = {"warn": "顶部区间", "watch": "股价偏热",
          "none": "无风险", "na": "缺数据"}
    bt = {"deep": "深仓区", "heavy": "加仓区", "buy": "定投区",
          "low": "偏低", "mid": "中性",
          "na": "缺数据"}
    ax.text(0.005, 0.460,
            f"顶部判定：{tt.get(vd.get('top_tier'), '—')}　｜　"
            f"底部判定：{bt.get(vd.get('bot_tier'), '—')}",
            fontsize=9.8, color="#444444", va="top", fontweight="bold")

    yy = 0.412
    for ln in (vd.get("lines") or []):
        ax.text(0.015, yy, "· " + ln, fontsize=9.0, color="#555555", va="top")
        yy -= 0.038

    tg = vd.get("triggers") or []
    if tg:
        yy -= 0.010
        ax.text(0.005, yy, "触发/解除条件：", fontsize=9.5, color="#333333",
                va="top", fontweight="bold")
        yy -= 0.044
        for t in tg:
            ax.text(0.015, yy, "→ " + t, fontsize=8.8, color="#1B7A3F",
                    va="top")
            yy -= 0.036

    fig.text(0.5, 0.972, "沪深300 · 顶部与底部判断", ha="center", fontsize=20,
             fontweight="bold")
    _pbsuf = (f"·截{cur['pb_ref'][2:]}" if cur.get("pb_stale") else "")
    _rsuf = (f"·截{cur['ratio_ref'][2:]}" if cur.get("ratio_stale") else "")
    _ptag = (f"　{cur['m']} 未走完" if cur.get("partial") else "")
    fig.text(0.5, 0.943,
             f"PB {fv(cur.get('pb'))}{_pbsuf}（{fp(pbp)} 分位）　×　"
             f"距年线 {fv(cur.get('ma_dev'), '+.1f')}%　×　"
             f"股债比率 {fv(cur.get('ratio'), '.3f')}{_rsuf}（{fp(cur.get('ratio_pct'))}）　×　"
             f"回撤 {fv(cur.get('dd'), '+.1f')}%　×　"
             + ("MACD "
                + ("金叉" if (cur.get("macd") and cur["macd"][0] > cur["macd"][1])
                   else "死叉") + "　" if cur.get("macd") else "")
             + f"→　{vd.get('short', '—')}" + _ptag,
             ha="center", fontsize=10.2, color="#B22222", fontweight="bold")
    fig.text(0.5, 0.917,
             "判定：股债比率分位 ≥90% 顶部区间｜≤30% 加仓区 / ≤25% 深仓区｜"
             "PB 分位 ≤10% 定投区｜距年线 ≥18% 仅作极度过热标记｜"
             "不用抱团度、不用 ERP（原因见文件头注释）",
             ha="center", fontsize=9.2, color="#666666")
    fig.text(0.070, 0.020,
             "口径：分位一律用逐步扩张窗口（只用当时可知数据）｜PB/PE 为整体法｜"
             "股债比率 = H00300 ÷ 930897（全收益口径）",
             fontsize=7.6, color="#999999", va="bottom")
    fig.text(0.070, 0.008,
             f"数据：新浪 000300｜乐咕 PB/PE（000300.SH）｜"
             f"中证官网 H00300 / 930897　"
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

    def fp(v):
        return f"{v:.0%}" if v is not None else "—"

    print("=" * 70)
    print(f"最新月份 {cur['m']}" + ("（当月未走完，指标会随月内波动）"
                                    if cur.get("partial") else "（已收盘）"))
    print("=" * 70)
    def num(v, fmt=">10.0f", alt="—"):
        return format(v, fmt) if v is not None else alt

    print(f"  沪深300 点位      {num(cur.get('close'))}")
    _pbtag = (f"  （截至 {cur['pb_ref']}）" if cur.get("pb_stale") else "")
    print(f"  PB（整体法）      {num(cur.get('pb'), '>10.2f')}   分位 {fp(cur.get('pb_pct'))}{_pbtag}")
    print(f"  PE(TTM 整体)      {num(cur.get('pe'), '>10.2f')}   分位 {fp(cur.get('pe_pct'))}")
    print(f"  距年线偏离        {num(cur.get('ma_dev'), '>+10.1f')}%")
    print(f"  距250日高回撤     {num(cur.get('dd'), '>+10.1f')}%")
    if cur.get("ratio") is not None:
        _rttag = (f"  （截至 {cur['ratio_ref']}）" if cur.get("ratio_stale") else "")
        print(f"  股债比率          {cur.get('ratio'):>10.4f}   分位 {fp(cur.get('ratio_pct'))}{_rttag}"
              f"   （H00300 ÷ 930897）")
    if cur.get("macd"):
        mv = cur["macd"]
        print(f"  月K MACD          DIF {mv[0]:>7.1f}  DEA {mv[1]:>7.1f}  "
              f"柱 {mv[2]:>8.1f}  "
              f"{'金叉' if mv[0] > mv[1] else '死叉'}（确认维度）")
    print("\n" + "=" * 70)
    print(f"判定：{vd.get('full')}")
    print("=" * 70)
    for ln in vd.get("lines") or []:
        print(f"  {ln}")
    print(f"\n顶部判定：{vd.get('top_txt')}")
    print(f"底部判定：{vd.get('bot_txt')}")
    print("\n触发/解除条件：")
    for t in vd.get("triggers") or []:
        print(f"  → {t}")

    fn = f"hs300_cycle_{datetime.now():%Y%m%d_%H%M}.png"
    draw(D, os.path.join(OUT, fn))


if __name__ == "__main__":
    main()
