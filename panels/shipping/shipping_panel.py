#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
集装箱航运 · 双维判断面板（中远海控 PB × 单季营收同比）

跟踪中远海控（601919），不跟踪申万航运指数。
  申万航运 851761 的月收益与招商轮船相关 +0.64、与中远海能 +0.58，
  与中远海控只有 +0.21；中远海控和招商轮船之间是 −0.06。
  指数跟着油轮走，装进面板会把另一轮周期当成集装箱。

进公式的两个维度。市净率从 2018 才有月度序列，两个分位同时有数从 2020-12 起，
满 24 个月的只有 48 个月，实质上只覆盖 2021 这一轮。阈值不能再往下抠。
分位和后复权收益的 Spearman（负号＝分位越低、之后收益越高；样本是两个分位都有数的月份）：
  12 个月  市净率 −0.339、营收同比 −0.816（n=60）
  24 个月  市净率 −0.834、营收同比 −0.793（n=48）
  两个分位彼此相关 +0.465，不是同一个东西。一轮景气里这个相关会偏高。

档位（tier_of() 是唯一入口；两个都要有数，缺一个就不定档）

  底部区    PB 分位 <30%  且  营收同比分位 <50%
  顶部确认  PB 分位 ≥67%  且  营收同比分位 ≥67%
  中间区    其余

收益用等比后复权，分红算进去。不复权会把除息当成暴跌：
2021-07-14 报价从 30.88 收到 23.16（−25%），后复权当天只从 32.20 到 31.40（−2.5%）。
加法复权（腾讯的 hfq）是 hfq = a×报价 + 常数（2021-07-14 之前 a=1，之后 a=1.3），
那个常数项让非除权日的涨跌幅被压扁到原始的 0.66~0.70 倍（2023 年以后），
24 个月收益会低 20~30 个百分点，所以这里用新浪的等比复权因子乘不复权收盘。
图上的曲线是后复权（2026-12-15 收 44.25），标题另注当天的报价（17.43）。

按段首计 24 个月后复权（月末对月末；可判定的 48 个月中位 +44.0%）：
  底部  2022-10   24 个月 +94.6%   期间低点 0（没有更低的月末）
        这一段连着到 2024-03，共 18 个月（2023-03 也没有断）。
        段内 2023-04 那一个月自己的后 24 个月是 +63.7%、低点 −6.0%，比段首差。
  顶部  2021-04   24 个月 −0.7%    期间低点 −16.8%
        这是规则刚亮的月份，后面价格还涨到 6 月。
        段内高点 2021-06 如果当进场，24 个月 −42.4%，低点 −50.2%。
        只有这一段走完了，段内每个月不是新的独立样本。
        2026-10 起的一段还没走完。

  为什么底部要带上营收，而且营收用 50% 不是更严的 40%
    2022-03 市净率分位已经 13%，但用的还是 2021 年三季报，营收同比分位 95%。
    后复权 24 个月 +1.1%，期间先跌 24.5%。这是盈利还没跌完的假便宜。
    营收分位降到 50% 以下是 2022-10（分位 41%），24 个月 +94.6%，月末没有回撤。
    再等到 40% 以下要到 2023-04，24 个月只剩 +63.7%，把 2022-10 这次更好的进场漏掉。

  为什么顶部不用营收同比单独判断
    同比分位高的时候，市净率不一定贵。2024-08 营收分位 68%、市净率分位 34%，
    之后 24 个月后复权 +61.2%，比「随便一个月」的 +44.0% 还高，不是顶。
    两个一起 ≥67% 才标顶部。67% 和 70% 在现有样本里是同一段。

  顶部结束不等于跌完
    2021-08 之后规则熄了。2021-09 作为中间区的段首，24 个月 −18.2%，低点 −32.3%，
    比 2021-04 刚亮灯的那个月更差。

被剔除的（都测过）
  市盈率分位      12 个月 ρ 为正，周期股盈利暴增时市盈率最低
  波罗的海干散货、油轮运价指数   与中远海控未来收益的相关接近 0，不是这一轮
  换手率          几乎没有预测力
  中国出口集装箱运价指数 CCFI  航交所历史序列要订阅，公开页只有本期和上期。
                  只在表里展示，并按周把新读数攒进缓存；不进公式，没有回测过。

口径
  走势和收益：新浪等比复权因子 × 新浪不复权收盘，取每月最后一个交易日。
        因子表 16 行：1900 占位、2007-06-26 上市日（因子 1）、14 个除权日，
        累计 2.5389；所以起点还是真实挂牌价 16.38。非除权日逐日收益与报价一致，
        除权日两边连续。
        校验：因子单调不减、覆盖上市日、单日涨跌幅落在 −15%~+50%，否则本次不更新。
        除权日不在报价序列里只打印提示、仍然出图（因子按日期查表，缺那天只是
        那天没有对应的价格行，调整本身不受影响）。
        不用腾讯 hfq（加法复权），也不向前翻页拼接，没有拼缝。
        不用前复权。累计分红超过早期报价，前复权会出现负价格。
  报价：新浪不复权，只显示在标题里，不参与涨跌幅。与后复权同源、同一天。
  市净率：东方财富 PB_MRQ（日线，取月末）
  营收：累计营业收入做差得到单季。一季度就是当季累计；
        后面三个季度必须同一年里上一季存在才能做差，缺一季就断开，不跨空档去减。
        同比的基期必须是正数。
        披露时点用法定截止月的月末，不用接口里的 UPDATE_DATE
        （那个字段会被后来的报表刷新，不是当时的公告日）：
          一季报 4 月、半年报 8 月、三季报 10 月、年报次年 4 月。
        同一个月有两份报告可看时（每年 4 月同时有年报和一季报），用报告期更晚的那份。
  分位：滚动 60 个月、至少 36 个月，窗口含当月、不含未来。同值用中位秩
        （小于 + 半个等于），不用「小于等于」计数：一份报表管三个月，
        营收同比连续几个月不变时，「小于等于」会让分位随窗口滚动每月涨 1/n。
        2023-03 在旧口径下就是这么正好爬到 50.0%，把 2022-10~2024-03 的底部区切成两段。
        营收同比的窗口用 2018 年以前的月份，避免把分位只放在景气这一段里算。
  未来收益：后复权收盘价，满 24 个日历月才记；当月没走完，不能拿它当 24 个月后的结果。

用法
  ../cyb_div_ratio/.venv/bin/python shipping_panel.py
"""
import json
import math
import os
import ssl
import time
import urllib.parse
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
CACHE = os.path.join(HERE, "cache")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
NAME = "中远海控"
CODE = "601919"
HORIZON = 24
PB_LO, REV_LO = 0.30, 0.50
PB_HI, REV_HI = 2 / 3, 2 / 3
WIN, MINN = 60, 36

TIER_NAMES = {"bottom": "底部区", "top": "顶部确认", "mid": "中间区",
              "na": "数据不足"}


def _ctx():
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c


def _get(url, referer, timeout=40):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Referer": referer, "Accept": "application/json, */*"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
        return r.read()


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
        # 按小时算年龄：days < 1（0.5 就是 12 小时）也能生效，原来按日历天
        # 取整，days < 1 时 int(days) - 1 是负数，缓存永远不命中
        age = (time.time() - os.path.getmtime(p)) / 86400.0
        if days > 0 and age < days and old:
            return old
    try:
        obj = fn()
    except Exception as e:
        print(f"  ! {key} 抓取异常 {type(e).__name__}")
        obj = None
    if isinstance(obj, dict) and isinstance(old, dict):
        merged = dict(old)
        for k, v in obj.items():
            if v is not None and v != "":
                merged[k] = v
        obj = merged
    elif isinstance(obj, list) and isinstance(old, list):
        if len(obj) < len(old):
            print(f"  ! {key} 新数据 {len(obj)} 条少于旧的 {len(old)} 条，沿用旧缓存")
            obj = old
    if obj:
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False)
        return obj
    if old:
        print(f"  ! {key} 抓取失败，沿用旧缓存")
        return old
    return obj if obj is not None else []


def fetch_price():
    """不复权日线。前复权会因为大额分红变成负数，这里不用。"""
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           "CN_MarketData.getKLineData?symbol=sh601919&scale=240&ma=no&datalen=8000")
    arr = json.loads(_get(url, "https://finance.sina.com.cn/"))
    out = []
    for x in arr:
        try:
            c = float(x["close"])
        except (TypeError, ValueError, KeyError):
            continue
        if c <= 0:
            continue
        out.append({"d": x["day"][:10], "close": c})
    out.sort(key=lambda r: r["d"])
    if len(out) < 3000 or out[0]["d"] > "2008-01-01":
        print(f"    !! 股价只有 {len(out)} 条，起点 {out[0]['d'] if out else '无'}，本次不更新")
        return []
    last = datetime.strptime(out[-1]["d"], "%Y-%m-%d").date()
    if (datetime.now().date() - last).days > 20:
        print(f"    !! 股价停在 {out[-1]['d']}，本次不更新")
        return []
    return out


def _em_pages(report, columns, filt, sort_col):
    base = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    rows = []
    page = 1
    total = None
    while page <= 30:
        q = {"reportName": report, "columns": columns, "filter": filt,
             "pageSize": "500", "pageNumber": str(page),
             "sortColumns": sort_col, "sortTypes": "1",
             "source": "WEB", "client": "WEB"}
        url = base + "?" + urllib.parse.urlencode(q)
        j = json.loads(_get(url, "https://data.eastmoney.com/"))
        result = j.get("result") or {}
        data = result.get("data") or []
        if page == 1:
            total = result.get("count")
        if not data and page == 1:
            return []
        rows += data
        pages = result.get("pages") or 1
        if page >= pages:
            break
        page += 1
        time.sleep(0.2)
    if not total or len(rows) < total:
        print(f"    !! {report} 拿到 {len(rows)} 条，接口计数 {total}，本次不更新")
        return []
    return rows


def fetch_factors():
    """新浪等比复权因子（后复权）。返回 [(除权日, 累计因子)]，升序。

    不用腾讯的 hfq：那是加法复权，两次除权之间满足 hfq = a×报价 + b，
    b 是累计分红项（不为 0），所以非除权日的涨跌幅被压扁
    （2021-07-14 之后 a=1.3、之前 a=1，2023 年以后只剩原始的 0.66~0.70 倍），
    拿它算 24 个月收益会系统性偏低 20~30 个百分点。
    等比复权在非除权日严格保留原始涨跌幅，除权日两边连续。
    """
    url = "https://finance.sina.com.cn/realstock/company/sh601919/hfq.js"
    txt = _get(url, "https://finance.sina.com.cn/").decode("gbk", "ignore")
    i, j = txt.find("{"), txt.rfind("}")
    if i < 0 or j <= i:
        raise ValueError("复权因子不是 JSON")
    arr = json.loads(txt[i:j + 1]).get("data") or []
    if not isinstance(arr, list):
        raise ValueError("复权因子 data 不是列表")
    out = {}
    for x in arr:
        d = str(x.get("d") or "")[:10]
        try:
            f = float(x["f"])
        except (KeyError, TypeError, ValueError):
            continue
        if d and f > 0:
            out[d] = f
    out = sorted(out.items())
    if len(out) < 5:
        raise ValueError(f"复权因子只有 {len(out)} 条")
    if out[0][0] > "2007-06-26":
        raise ValueError(f"复权因子最早只到 {out[0][0]}，盖不住上市日")
    for (da, fa), (db, fb) in zip(out, out[1:]):
        if fb < fa - 1e-9:
            raise ValueError(f"复权因子在 {db} 反而变小了")
    return out


def make_hfq(price, fac):
    """后复权 = 不复权收盘 × 当日累计因子。

    与报价同源，所以「报价」和「后复权」永远是同一天，不会一边新一边旧。
    因子表里带 1900-01-01 的占位行，2007-06-26 的因子是 1，起点仍是真实挂牌价。
    """
    if not price or not fac:
        return []
    price = sorted(price, key=lambda r: r["d"])
    fac = sorted(fac)
    out, k, cur = [], 0, 1.0
    for r in price:
        while k < len(fac) and fac[k][0] <= r["d"]:
            cur = fac[k][1]
            k += 1
        out.append({"d": r["d"], "close": r["close"] * cur})
    if len(out) < 4000 or out[0]["d"] > "2008-01-01":
        print(f"    !! 后复权只有 {len(out)} 条，起点 {out[0]['d'] if out else '无'}，本次不更新")
        return []
    known = {r["d"] for r in price}
    missing = [d for d, _ in fac if d >= out[0]["d"] and d not in known]
    if missing:
        print(f"    !! 复权因子有 {len(missing)} 个除权日不在报价序列里：{missing[:5]}")
    for a, b in zip(out, out[1:]):
        r = b["close"] / a["close"] - 1 if a["close"] > 0 else 0.0
        if a["close"] <= 0 or r < -0.15 or r > 0.50:
            print(f"    !! 后复权 {b['d']} 单日 {r:+.1%} 异常，本次不更新")
            return []
    last = datetime.strptime(out[-1]["d"], "%Y-%m-%d").date()
    if (datetime.now().date() - last).days > 20:
        print(f"    !! 后复权停在 {out[-1]['d']}，本次不更新")
        return []
    return out


def fetch_pb():
    rows = _em_pages(
        "RPT_VALUEANALYSIS_DET", "TRADE_DATE,PB_MRQ,PE_TTM",
        f'(SECURITY_CODE="{CODE}")', "TRADE_DATE")
    out = []
    for x in rows:
        d = str(x.get("TRADE_DATE") or "")[:10]
        if not d or x.get("PB_MRQ") is None:
            continue
        try:
            pb = float(x["PB_MRQ"])
        except (TypeError, ValueError):
            continue
        pe = x.get("PE_TTM")
        try:
            pe = float(pe) if pe is not None else None
        except (TypeError, ValueError):
            pe = None
        out.append({"d": d, "pb": pb, "pe": pe})
    out.sort(key=lambda r: r["d"])
    # 同一天可能重复，留最后一条
    dedup = {}
    for r in out:
        dedup[r["d"]] = r
    out = [dedup[d] for d in sorted(dedup)]
    if len(out) < 1500 or out[0]["d"] > "2018-06-01":
        print(f"    !! 市净率只有 {len(out)} 条，本次不更新")
        return []
    last = datetime.strptime(out[-1]["d"], "%Y-%m-%d").date()
    if (datetime.now().date() - last).days > 20:
        print(f"    !! 市净率停在 {out[-1]['d']}，本次不更新")
        return []
    return out


def fetch_fin():
    rows = _em_pages(
        "RPT_LICO_FN_CPD", "REPORTDATE,TOTAL_OPERATE_INCOME",
        f'(SECURITY_CODE="{CODE}")', "REPORTDATE")
    out = []
    for x in rows:
        d = str(x.get("REPORTDATE") or "")[:10]
        v = x.get("TOTAL_OPERATE_INCOME")
        if not d or v is None:
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        out.append({"d": d, "rev": v})
    dedup = {}
    for r in out:
        dedup[r["d"]] = r
    out = [dedup[d] for d in sorted(dedup)]
    due = _latest_due_report(datetime.now().date())
    newest = out[-1]["d"] if out else ""
    if newest < due:
        print(f"    !! 营收最新只到 {newest or '无'}，法定已该有 {due}，本次不更新")
        return []
    return out


def _latest_due_report(day):
    """法定截止日当天及之后，才要求那份报告已经在列。

    一季报和年报 4 月 30 日，半年报 8 月 31 日，三季报 10 月 31 日。
    """
    y, md = day.year, (day.month, day.day)
    due = [f"{y - 1:04d}-09-30"]
    if md >= (4, 30):
        due.append(f"{y - 1:04d}-12-31")
        due.append(f"{y:04d}-03-31")
    if md >= (8, 31):
        due.append(f"{y:04d}-06-30")
    if md >= (10, 31):
        due.append(f"{y:04d}-09-30")
    return max(due)


def fetch_ccfi():
    """公开页只有综合指数的本期和上期。按日期攒进缓存，不构成可回测的历史序列。"""
    url = "https://en.sse.net.cn/currentIndex?indexName=ccfi"
    j = json.loads(_get(url, "https://en.sse.net.cn/"))
    data = j.get("data") or {}
    comp = None
    for item in data.get("lineDataList") or []:
        name = ((item.get("properties") or {}).get("lineName_EN") or "")
        if name == "COMPOSITE INDEX":
            comp = item
            break
    if not comp or comp.get("currentContent") is None:
        return {}
    cur_d = str(data.get("currentDate") or "")[:10]
    last_d = str(data.get("lastDate") or "")[:10]
    out = {}
    if cur_d:
        out[cur_d] = float(comp["currentContent"])
    if last_d and comp.get("lastContent") is not None:
        out[last_d] = float(comp["lastContent"])
    return out


def _month_end(rows, date_key, fields):
    last = {}
    for r in rows:
        mk = r[date_key][:7]
        last[mk] = r
    return {mk: {f: last[mk][f] for f in fields} for mk in last}


def single_quarter(cum_by_date):
    """累计营业收入 → 单季。一季度等于累计；缺了上一季就不跨空档做差。"""
    years = {}
    for d, v in cum_by_date.items():
        years.setdefault(d[:4], {})[d[5:]] = v
    out = {}
    for y, qs in years.items():
        prev = None
        for md in ("03-31", "06-30", "09-30", "12-31"):
            if md not in qs:
                prev = None
                continue
            if md == "03-31":
                out[f"{y}-{md}"] = qs[md]
                prev = qs[md]
                continue
            if prev is None:
                prev = qs[md]
                continue
            out[f"{y}-{md}"] = qs[md] - prev
            prev = qs[md]
    return out


def avail_month(report_date):
    """法定截止月。年报次年 4 月，和一季报同一个月，调用方再按报告期择晚。"""
    y = int(report_date[:4])
    md = report_date[5:]
    if md == "03-31":
        return f"{y:04d}-04"
    if md == "06-30":
        return f"{y:04d}-08"
    if md == "09-30":
        return f"{y:04d}-10"
    if md == "12-31":
        return f"{y + 1:04d}-04"
    return None


def yoy_series(quarter_rev):
    out = {}
    for d, v in quarter_rev.items():
        base = quarter_rev.get(f"{int(d[:4]) - 1}{d[4:]}")
        if base is None or base <= 0 or v is None:
            continue
        out[d] = v / base - 1
    return out


def month_is_finished(mk):
    """当月还没过完，不能拿它的价格当成 24 个月后的结果。"""
    return mk < f"{datetime.now():%Y-%m}"


def add_months(mk, n):
    y, m = int(mk[:4]), int(mk[5:7]) + n
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f"{y:04d}-{m:02d}"


def pf(series, i, w=WIN, minn=MINN):
    """滚动分位。中位秩定同值：(小于 + 半个等于) / 窗口内有效个数。

    不用「小于等于」计数：一份报表管三个月，营收同比连续几个月不变时，
    「小于等于」会让分位随窗口滚动每月涨 1/n。2023-03 就是这么从 46.7%
    爬到 48.3% 再到 50.0%，正好等于 50%，把一整段底部切成两段。
    中位秩下同值只算半个，连续几个月不变的同一个读数不会自己跨过阈值。
    """
    if series[i] is None:
        return None
    win = [v for v in series[max(0, i - w + 1):i + 1] if v is not None]
    if len(win) < minn:
        return None
    x = series[i]
    less = sum(1 for v in win if v < x)
    equal = sum(1 for v in win if v == x)
    return (less + 0.5 * equal) / len(win)


def _spearman(xs, ys):
    pairs = [(a, b) for a, b in zip(xs, ys) if a is not None and b is not None]
    n = len(pairs)
    if n < 12:
        return None, n

    def rank(a):
        order = sorted(range(n), key=lambda i: a[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and a[order[j + 1]] == a[order[i]]:
                j += 1
            avg = (i + j) / 2 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r

    rx, ry = rank([p[0] for p in pairs]), rank([p[1] for p in pairs])
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    dy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if dx == 0 or dy == 0:
        return None, n
    return num / (dx * dy), n


def build():
    price = cached("cosco_price", fetch_price)
    fac = cached("cosco_hfq_factor", fetch_factors)
    hfq = make_hfq(price, fac) if price and fac else []
    pb_rows = cached("cosco_pb", fetch_pb)
    fin = cached("cosco_fin", fetch_fin)
    ccfi = cached("ccfi_composite", fetch_ccfi) or {}
    if not hfq or not price or not pb_rows or not fin:
        return [], ccfi, []

    px = _month_end(hfq, "d", ["close"])
    quote = _month_end(price, "d", ["close"])
    pb = _month_end(pb_rows, "d", ["pb", "pe"])
    cum = {r["d"]: r["rev"] for r in fin}
    quarters = single_quarter(cum)
    yoy = yoy_series(quarters)
    releases = sorted(
        (avail_month(d), d, v) for d, v in yoy.items() if avail_month(d))

    months = sorted(m for m in px if m >= "2009-01")
    rev, ref = [], []
    j = 0
    cur = cur_d = None
    for m in months:
        while j < len(releases) and releases[j][0] <= m:
            cur_d, cur = releases[j][1], releases[j][2]
            j += 1
        rev.append(cur)
        ref.append(cur_d)
    pbs = [pb[m]["pb"] if m in pb else None for m in months]
    pes = [pb[m]["pe"] if m in pb else None for m in months]
    closes = [px[m]["close"] for m in months]
    quotes = [quote[m]["close"] if m in quote else None for m in months]
    p_rev = [pf(rev, i) for i in range(len(months))]
    p_pb = [pf(pbs, i) for i in range(len(months))]

    full = []
    for i, m in enumerate(months):
        fut = add_months(m, HORIZON)
        fwd = None
        if fut in px and closes[i] and month_is_finished(fut):
            fwd = px[fut]["close"] / closes[i] - 1
        full.append({
            "m": m, "close": closes[i], "quote": quotes[i],
            "pb": pbs[i], "pe": pes[i],
            "rev_yoy": rev[i], "rev_ref": ref[i],
            "p_pb": p_pb[i], "p_rev": p_rev[i], "fwd": fwd,
        })
    # 图从市净率有数的月份画起；分位已经用到更早的营收
    shown = [d for d in full if d["m"] >= "2018-01"]
    return shown, ccfi, full


def tier_of(pb_pct, rev_pct):
    if pb_pct is None or rev_pct is None:
        return "na", TIER_NAMES["na"]
    if pb_pct < PB_LO and rev_pct < REV_LO:
        return "bottom", TIER_NAMES["bottom"]
    if pb_pct >= PB_HI and rev_pct >= REV_HI:
        return "top", TIER_NAMES["top"]
    return "mid", TIER_NAMES["mid"]


def _mi(mk):
    return int(mk[:4]) * 12 + int(mk[5:7])


def main():
    built = build()
    if not built or not built[0]:
        print("\n!! 数据为空（数据源不可用且无可用缓存），本次不生成面板")
        return
    D, ccfi = built[0], built[1]
    full = built[2]
    cur = D[-1]
    print(f"\n{NAME}  月度 {len(D)} 期  {D[0]['m']} ~ {cur['m']}")
    today = f"{datetime.now():%Y-%m}"
    tag = "（当月未走完，指标会随月内波动）" if cur["m"] == today else "（已收盘）"
    print(f"当前 {cur['m']}{tag}")

    def fnum(v, fmt):
        return format(v, fmt) if v is not None else "—"

    print(f"  报价        {fnum(cur['quote'], '>8.2f')}   （不复权，不参与涨跌幅）")
    print(f"  后复权      {fnum(cur['close'], '>8.2f')}")
    print(f"  PB          {fnum(cur['pb'], '>8.2f')}   分位 {fnum(cur['p_pb'], '>6.1%')}")
    print(f"  市盈率TTM    {fnum(cur['pe'], '>8.1f')}   （不进公式）")
    if cur["rev_yoy"] is not None:
        print(f"  单季营收同比  {cur['rev_yoy'] * 100:>+7.1f}%   "
              f"分位 {fnum(cur['p_rev'], '>6.1%')}   报告期 {cur['rev_ref']}")
    ky, kn = tier_of(cur["p_pb"], cur["p_rev"])
    print(f"  当前档位    {kn}")

    pbs_all = [d["pb"] for d in full]
    rvs_all = [d["rev_yoy"] for d in full]
    i_all = len(full) - 1

    def flip(series, other, w=WIN):
        """当月值走到窗口里哪个价位才换档。返回 (向下, 向上)，元素是 (价位, 新档位)。"""
        cur_v = series[i_all]
        if cur_v is None or other is None:
            return None, None
        win = sorted({v for v in series[max(0, i_all - w + 1):i_all + 1]
                      if v is not None})
        base = tier_of(pf(series, i_all, w), other)[0]

        def at(x):
            s = list(series)
            s[i_all] = x
            return tier_of(pf(s, i_all, w), other)[0]

        down = up = None
        for v in reversed([x for x in win if x < cur_v - 1e-12]):
            t = at(v - 1e-9)
            if t != base:
                down = (v, t)
                break
        for v in [x for x in win if x > cur_v + 1e-12]:
            t = at(v + 1e-9)
            if t != base:
                up = (v, t)
                break
        return down, up

    has_both = (cur["pb"] is not None and cur["p_pb"] is not None
                and cur["p_rev"] is not None and cur["rev_yoy"] is not None)
    if has_both:
        pb_d, pb_u = flip(pbs_all, cur["p_rev"])
        rv_d, rv_u = flip(rvs_all, cur["p_pb"])
    else:
        pb_d = pb_u = rv_d = rv_u = None

    def flip_str(name, v, d, u, lv, dv):
        """lv: 价位怎么写；dv: 距离怎么写（市净率用百分比、营收用百分点）。"""
        if v is None:
            return f"  {name:<6} 当前         —   —"
        bits = []
        if d is not None:
            bits.append(f"跌破 {lv(d[0])}（{dv(d[0], v)}）→ {TIER_NAMES[d[1]]}")
        if u is not None:
            bits.append(f"涨破 {lv(u[0])}（{dv(u[0], v)}）→ {TIER_NAMES[u[1]]}")
        if not bits:
            return f"  {name:<6} 当前 {lv(v):>9s}   窗口内没有换档价位"
        return f"  {name:<6} 当前 {lv(v):>9s}   " + "；".join(bits)

    print("\n【贴线：当月值走到哪里才换档（窗口内的相邻价位，其余条件不动）】")
    if has_both:
        print(flip_str("市净率", cur["pb"], pb_d, pb_u,
                       lambda x: f"{x:.4f}",
                       lambda x, v: f"{x / v - 1:+.1%}"))
        print(flip_str("营收同比", cur["rev_yoy"], rv_d, rv_u,
                       lambda x: f"{x:+.1%}",
                       lambda x, v: f"{(x - v) * 100:+.1f}pp"))
    else:
        print("  市净率或营收同比缺一个，本次不判贴线")

    print("\n【分位窗口敏感性（同一读数、只换窗口长度）】")
    print("  窗口       市净率分位   营收分位   档位")
    sens = []
    for w in (36, 48, 60, 72, 84):
        a, b = pf(pbs_all, i_all, w), pf(rvs_all, i_all, w)
        sens.append((w, a, b))
        print(f"  {w:>2} 个月   {fnum(a, '>7.1%')}   {fnum(b, '>7.1%')}   {tier_of(a, b)[1]}")
    n_same = sum(1 for _, a, b in sens if tier_of(a, b)[0] == ky)

    if ky == "top" and pb_d is not None:
        margin = (f"市净率跌破 {pb_d[0]:.4f}（{pb_d[0] / cur['pb'] - 1:+.1%}）"
                  f"就离开顶部；5 种窗口里 {n_same} 个仍是顶部")
    elif ky == "bottom" and pb_u is not None:
        margin = (f"市净率涨破 {pb_u[0]:.4f}（{pb_u[0] / cur['pb'] - 1:+.1%}）"
                  f"就离开底部；5 种窗口里 {n_same} 个仍是底部")
    elif ky == "na":
        margin = "市净率或营收同比缺一个，不定档，也不做贴线判断"
    else:
        bits = []
        if pb_d is not None:
            bits.append(f"跌破 {pb_d[0]:.4f} → {TIER_NAMES[pb_d[1]]}")
        if pb_u is not None:
            bits.append(f"涨破 {pb_u[0]:.4f} → {TIER_NAMES[pb_u[1]]}")
        if bits:
            margin = "市净率" + "，".join(bits) + f"；5 种窗口里 {n_same} 个仍是{kn}"
        else:
            margin = f"5 种窗口里 {n_same} 个仍是{kn}"
    print(f"\n  贴线提示    {margin}")

    # 相关只在「两个分位都有、且满 24 个月」的月份上算，和档位用的是同一段样本
    both = [d for d in full if d["p_pb"] is not None and d["p_rev"] is not None]
    print("\n【分位 vs 未来收益，Spearman；负号＝分位越低、收益越高】")
    for h, key in ((12, None), (24, "fwd")):
        if h == 12:
            ys = []
            xs_pb, xs_rev = [], []
            for d in both:
                fut = add_months(d["m"], 12)
                hit = next((x for x in full if x["m"] == fut), None)
                if hit is None or not month_is_finished(fut):
                    continue
                xs_pb.append(d["p_pb"])
                xs_rev.append(d["p_rev"])
                ys.append(hit["close"] / d["close"] - 1)
        else:
            xs_pb = [d["p_pb"] for d in both]
            xs_rev = [d["p_rev"] for d in both]
            ys = [d["fwd"] for d in both]
        r1, n1 = _spearman(xs_pb, ys)
        r2, n2 = _spearman(xs_rev, ys)
        print(f"  {h:>2} 个月  PB {fnum(r1, '+.3f'):>7s} (n={n1})   "
              f"营收同比 {fnum(r2, '+.3f'):>7s} (n={n2})")
    rr, nr = _spearman([d["p_pb"] for d in both], [d["p_rev"] for d in both])
    print(f"  PB 分位 vs 营收同比分位 {fnum(rr, '+.3f')} (n={nr})")

    by_m = {d["m"]: d for d in D}

    def seg_perf(seg):
        start = seg[0]["m"]
        end_m = add_months(start, HORIZON)
        full_ok = end_m in by_m and month_is_finished(end_m)
        if not seg[0]["close"]:
            return None, None, full_ok
        last_m = end_m if full_ok else D[-1]["m"]
        path = [d for d in D if start <= d["m"] <= last_m]
        ret = (by_m[end_m]["close"] / seg[0]["close"] - 1) if full_ok else None
        mdd = min(d["close"] for d in path) / seg[0]["close"] - 1
        return ret, mdd, full_ok

    def tier_segs(key):
        hits = [d for d in D if tier_of(d["p_pb"], d["p_rev"])[0] == key]
        out = []
        for d in hits:
            if out and _mi(d["m"]) - _mi(out[-1][-1]["m"]) == 1:
                out[-1].append(d)
            else:
                out.append([d])
        return out

    judged = [d["fwd"] for d in full
              if d["p_pb"] is not None and d["p_rev"] is not None
              and d["fwd"] is not None]
    if judged:
        judged.sort()
        print(f"\n可判定且满 24 个月的月份 n={len(judged)}  "
              f"后复权中位 {judged[len(judged) // 2] * 100:+.1f}%")
    print("\n【按档位统计（未来 24 个月后复权，段首才是进场；重叠月把同一段数了很多次）】")
    for key in ("bottom", "mid", "top"):
        segs = tier_segs(key)
        vals = [d["fwd"] for sg in segs for d in sg if d["fwd"] is not None]
        name = TIER_NAMES[key]
        if len(vals) < 1:
            print(f"  {name:<8}还没有走完 24 个月的月份")
        else:
            v = sorted(vals)
            print(f"  {name:<8}重叠月 n={len(v):<4} 中位 {v[len(v) // 2] * 100:>+7.1f}%  "
                  f"最差 {min(v) * 100:>+7.1f}%   共 {len(segs)} 段")
        for sg in segs:
            ret, mdd, ok = seg_perf(sg)
            if ok and ret is not None:
                rt, head = f"{ret * 100:>+8.1f}%", "段首后24月"
            else:
                last = D[-1]["m"]
                span = _mi(last) - _mi(sg[0]["m"])
                if not month_is_finished(last):
                    span -= 1
                rt, head = f"未满(仅{span}月)", "段首后收益"
            md = "—" if mdd is None else (
                "0.0%" if mdd >= -0.00005 else f"{mdd * 100:.1f}%")
            print(f"      {sg[0]['m']}~{sg[-1]['m']}  {len(sg):>3}月  "
                  f"{head} {rt}   {'期间' if ok else '至今'}低点 {md}")

    anchors = {
        "2021-04": ("top", "2021-03-31"),
        "2022-03": ("mid", "2021-09-30"),
        "2022-10": ("bottom", "2022-09-30"),
        "2023-04": ("bottom", "2023-03-31"),
        "2024-08": ("mid", "2024-06-30"),
    }
    print("\n【锚点（用来发现披露滞后或单季拆分写错）】")
    bad = False
    for m, (expect, report) in anchors.items():
        d = by_m.get(m)
        if d is None:
            print(f"  !! 缺少 {m}")
            bad = True
            continue
        got = tier_of(d["p_pb"], d["p_rev"])[0]
        ok = got == expect and d["rev_ref"] == report
        if not ok:
            bad = True
        flag = "  " if ok else "!!"
        pbs = fnum(d["p_pb"], ".0%")
        rvs = fnum(d["p_rev"], ".0%")
        yys = f"{d['rev_yoy'] * 100:+.0f}%" if d["rev_yoy"] is not None else "—"
        print(f"  {flag} {m} 档位 {got}（期望 {expect}）  "
              f"PB分位 {pbs}  营收 {yys} 分位 {rvs}  "
              f"报告 {d['rev_ref'] or '—'}（期望 {report}）")
        if d["rev_ref"] and avail_month(d["rev_ref"]) > m:
            print(f"  !! {m} 用了尚未到披露月的报告 {d['rev_ref']}")
            bad = True
    if any(d["close"] is not None and d["close"] <= 0 for d in D):
        print("  !! 出现非正股价")
        bad = True
    if not bad:
        print("  锚点与回测一致，没有用到披露月之前的报告")

    if ccfi:
        dates = sorted(ccfi)
        print(f"\nCCFI 综合指数（缓存 {len(dates)} 个周五，不进公式）")
        for d in dates[-2:]:
            print(f"  {d}  {ccfi[d]:.2f}")

    os.makedirs(OUT, exist_ok=True)
    fn = f"shipping_panel_{datetime.now():%Y%m%d_%H%M}.png"
    draw(D, cur, os.path.join(OUT, fn), ccfi, margin if ky != "na" else "")


def draw(D, cur, path, ccfi, margin=""):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("\n!! 未安装 matplotlib")
        return
    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC",
                                       "Arial Unicode MS", "STHeiti", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False

    fig = plt.figure(figsize=(15, 14.6))
    outer = fig.add_gridspec(5, 1, height_ratios=[1.15, 0.95, 0.70, 0.42, 0.55],
                             hspace=0.38)
    ax_px = fig.add_subplot(outer[0])
    ax_pct = fig.add_subplot(outer[1], sharex=ax_px)
    ax_yoy = fig.add_subplot(outer[2], sharex=ax_px)
    ax_aux = fig.add_subplot(outer[3])
    ax_sum = fig.add_subplot(outer[4])
    fig.subplots_adjust(left=0.07, right=0.86, top=0.86, bottom=0.04)

    xs = list(range(len(D)))
    closes = [d["close"] for d in D]
    for i, d in enumerate(D):
        k = tier_of(d["p_pb"], d["p_rev"])[0]
        if k == "bottom":
            ax_px.axvspan(i - 0.5, i + 0.5, color="#1B7A3F", alpha=0.22, lw=0)
        elif k == "top":
            ax_px.axvspan(i - 0.5, i + 0.5, color="#8E44AD", alpha=0.20, lw=0)
    ax_px.plot(xs, closes, color="#1A5276", lw=2.0, zorder=5)
    ax_px.plot([xs[-1]], [closes[-1]], marker="o", ms=8, mfc="white",
               mec="#1A5276", mew=2.2, zorder=7)
    ax_px.annotate(f"{closes[-1]:.2f}", xy=(xs[-1], closes[-1]),
                   xytext=(8, 0), textcoords="offset points",
                   fontsize=9, color="#1A5276", fontweight="bold", va="center")
    ax_px.set_ylabel("后复权（元，含分红）", fontsize=10.5, color="#1A5276")
    ax_px.tick_params(labelsize=9, labelbottom=False)
    ax_px.grid(alpha=0.13, ls=":")
    ax_px.set_xlim(-0.5, len(D) - 0.5)
    ax_px.set_title("① 后复权走势（含分红，不是券商里的报价）　绿底=底部区　紫底=顶部确认",
                    fontsize=12, loc="left", pad=8, fontweight="bold")

    pb = [d["p_pb"] for d in D]
    rv = [d["p_rev"] for d in D]
    # 两条分位线的阈值不一样（净率 30%/67%，营收 50%/67%），共用一根轴，
    # 所以只画各自的点线，不画「0~30 绿色阴影」那种只对市净率成立的分区
    for y, c in ((PB_LO * 100, "#C0392B"), (PB_HI * 100, "#C0392B"),
                 (REV_LO * 100, "#D68910"), (REV_HI * 100, "#D68910")):
        ax_pct.axhline(y, color=c, lw=0.9, ls=":", alpha=0.7, zorder=2)
    i1 = [i for i in xs if pb[i] is not None]
    i2 = [i for i in xs if rv[i] is not None]
    ax_pct.plot(i1, [pb[i] * 100 for i in i1], color="#C0392B", lw=2.1,
                label="PB 分位（60 个月）", zorder=6)
    ax_pct.plot(i2, [rv[i] * 100 for i in i2], color="#D68910", lw=2.0,
                label="单季营收同比分位（60 个月）", zorder=5)
    ax_pct.set_ylim(0, 104)
    ax_pct.set_ylabel("滚动分位（%）", fontsize=10.5)
    ax_pct.tick_params(labelsize=9, labelbottom=False)
    ax_pct.grid(alpha=0.13, ls=":")
    ax_pct.set_title(f"② 底部＝市净率 <{PB_LO:.0%} 且营收同比 <{REV_LO:.0%}"
                     f"　　顶部＝两个都 ≥{PB_HI:.0%}（点线为各自阈值）",
                     fontsize=12, loc="left", pad=8, fontweight="bold")
    ax_pct.legend(loc="upper left", fontsize=8.5, framealpha=0.94)
    placed = []
    for ser, col, v in ((pb, "#C0392B", cur["p_pb"]),
                        (rv, "#D68910", cur["p_rev"])):
        if v is None:
            continue
        y = v * 100
        for prev in placed:
            if abs(y - prev) < 7:
                y = prev - 7
        placed.append(y)
        ax_pct.plot([len(D) - 1], [v * 100], marker="o", ms=8, mfc="white",
                    mec=col, mew=2.2, zorder=8)
        ax_pct.annotate(f"{v:.0%}", xy=(len(D) - 1, v * 100),
                        xytext=(len(D) + 0.4, y),
                        fontsize=9, color=col, fontweight="bold",
                        va="center", annotation_clip=False, clip_on=False)

    yoy = [d["rev_yoy"] for d in D]
    iy = [i for i in xs if yoy[i] is not None]
    ax_yoy.axhline(0, color="#888", lw=1.0, ls="--")
    ax_yoy.plot(iy, [yoy[i] * 100 for i in iy], color="#1A5276", lw=1.8,
                drawstyle="steps-post")
    ax_yoy.set_ylabel("单季营收同比（%）", fontsize=10.5)
    ax_yoy.tick_params(labelsize=9)
    ax_yoy.grid(alpha=0.13, ls=":")
    ax_yoy.set_title("③ 营收同比原值（2021 年超过 +80% 时，分位顶在 99% 附近，要看这根线本身）",
                     fontsize=12, loc="left", pad=8, fontweight="bold")
    if iy:
        ax_yoy.annotate(f"{yoy[iy[-1]] * 100:+.0f}%",
                        xy=(iy[-1], yoy[iy[-1]] * 100),
                        xytext=(len(D) + 0.4, yoy[iy[-1]] * 100),
                        fontsize=9, color="#1A5276", fontweight="bold",
                        va="center", annotation_clip=False, clip_on=False)
    ticks, labs, seen = [], [], set()
    for i, d in enumerate(D):
        y = d["m"][:4]
        if y not in seen and d["m"][5:7] <= "02":
            seen.add(y)
            ticks.append(i)
            labs.append(y)
    ax_yoy.set_xticks(ticks)
    ax_yoy.set_xticklabels(labs, fontsize=9)
    ax_yoy.set_xlim(-0.5, len(D) + 4)

    ax_aux.set_xlim(0, 1)
    ax_aux.set_ylim(0, 1)
    ax_aux.axis("off")
    ax_aux.set_title("④ 不进公式的对照", fontsize=12, loc="left", pad=6,
                     fontweight="bold")
    dates = sorted(ccfi) if ccfi else []
    if len(dates) >= 2:
        a, b = dates[-2], dates[-1]
        ch = ccfi[b] / ccfi[a] - 1 if ccfi[a] else None
        chs = f"{ch:+.1%}" if ch is not None else "—"
        line1 = f"CCFI 综合指数  {b}  {ccfi[b]:.0f}    上期 {a}  {ccfi[a]:.0f}    {chs}"
    elif len(dates) == 1:
        line1 = f"CCFI 综合指数  {dates[0]}  {ccfi[dates[0]]:.0f}"
    else:
        line1 = "CCFI 综合指数  暂无"
    ax_aux.text(0.02, 0.62, line1, fontsize=11, color="#1A5276", va="center",
                fontweight="bold")
    ax_aux.text(0.02, 0.28,
                "航交所公开页只有本期和上期，历史要订阅。这里只把新的周五读数攒起来，没有回测，不进档位。",
                fontsize=9.5, color="#666666", va="center")

    ax_sum.set_xlim(0, 1)
    ax_sum.set_ylim(0, 1)
    ax_sum.axis("off")
    ax_sum.set_title("⑤ 当前档位", fontsize=12, loc="left", pad=6,
                     fontweight="bold")
    ky, kn = tier_of(cur["p_pb"], cur["p_rev"])
    col = {"bottom": "#1B7A3F", "top": "#8E44AD",
           "mid": "#666666", "na": "#999999"}[ky]
    ax_sum.text(0.02, 0.72, kn, fontsize=20, fontweight="bold", color=col, va="top")
    note = {
        "bottom": "2022-10 到 2024-03 一整段，段首后 24 个月 +94.6%；段内 2023-04 起算只有 +63.7%。2022-03 市净率已低但营收还在高位，不进底部。",
        "top": "2021-04 刚亮起后 24 个月 −0.7%；段内高点 2021-06 之后是 −42.4%。平时 24 个月大约 +44.0%。当前这段还没走完。",
        "mid": ("2021-09~2022-02：PB 2.0~2.5、营收分位 96~99% → 24 个月 −6.6%~−22.4%\n"
                "2024-08~11：PB 0.95~1.13、营收分位 67~79% → 24 个月 +23.7%~+61.2%\n"
                "同一格里两簇方向相反；2022-03 是假便宜（+1.1%，先跌 24.5%）"),
        "na": "市净率或营收同比缺一个，不定档。",
    }[ky]
    ax_sum.text(0.02, 0.52, margin, fontsize=9.5, color="#555555", va="top")
    ax_sum.text(0.02, 0.38, note, fontsize=9.5 if ky == "mid" else 11,
                color="#333333", va="top", linespacing=1.55)

    fig.text(0.5, 0.955, "集装箱航运 · 中远海控（市净率 × 单季营收同比）",
             ha="center", fontsize=18, fontweight="bold")
    open_tag = "　当月未走完" if cur["m"] == f"{datetime.now():%Y-%m}" else ""
    pb_s = f"{cur['p_pb']:.0%}" if cur["p_pb"] is not None else "—"
    rv_s = f"{cur['p_rev']:.0%}" if cur["p_rev"] is not None else "—"
    yoy_s = f"{cur['rev_yoy'] * 100:+.0f}%" if cur["rev_yoy"] is not None else "—"
    q_s = f"{cur['quote']:.2f}" if cur.get("quote") else "—"
    pb_lvl = f"{cur['pb']:.2f}" if cur.get("pb") is not None else "—"
    fig.text(0.5, 0.925,
             f"报价 {q_s}　后复权 {cur['close']:.2f}　"
             f"PB {pb_lvl}（分位 {pb_s}） × 营收同比 {yoy_s}"
             f"（分位 {rv_s}，报告 {cur['rev_ref'] or '—'}）　→　{kn}{open_tag}",
             ha="center", fontsize=12, color="#B22222", fontweight="bold")
    fig.text(0.07, 0.012,
             "走势：新浪等比后复权（含分红）　报价：新浪不复权　市净率：东方财富　"
             "营收：单季同比，法定截止月之后才用　分位 60 个月　CCFI 不进公式　"
             f"生成 {datetime.now():%Y-%m-%d %H:%M}",
             fontsize=8, color="#999999")
    fig.savefig(path, dpi=140, facecolor="white")
    plt.close(fig)
    print(f"\n图已生成 {path}")


if __name__ == "__main__":
    main()
