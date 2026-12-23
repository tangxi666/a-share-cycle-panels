#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
宏观环境 · 一页判断面板（自包含单文件）

一个面板对应一个文件：取数、计算、画图全在里面，直接运行即可出图。

四个层次
  ① 社融存量同比（2020-12 起）—— 信用周期的位置（2019-12 后的可比段）
  ② 国债收益率曲线（当日期限结构）
  ③ 指标解读表（13 项，每项标注「当前值 / 分位 / 数据月 / 一句话解读」）
  ④ 综合结论

数据源
  社融            商务部增量（data.mofcom.gov.cn，2015-01 起）
                  + Pipeworx 官方存量/同比（近 12 月，作锚点）
                  按重叠月均残差校准后往前推到 2019-12；同比自 2020-12 起
                  （2018–2019 年统计口径多次调整，更早的存量不能跨口径反推）
  M1/M2/PMI/CPI   东财 datacenter  RPT_ECONOMY_CURRENCY_SUPPLY / _PMI / _CPI / _PPI
  社零/出口/工增   东财 datacenter  RPT_ECONOMY_TOTAL_RETAIL / _CUSTOMS / _INDUS_GROW
  沪深300 PB      乐咕 api/stockdata/index-basic-pb（整体法 addPb）
  期限利差         Pipeworx china_rates → yield_curve（1Y/10Y SDDS 口径，仅展示）
  FDR007          Pipeworx china_rates → repo_fixing（参考项，只做短端校验）

⚠ M1/M2 字段映射（用 Pipeworx 官方值交叉验证过）
     RPT_ECONOMY_CURRENCY_SUPPLY 里
       BASIC_CURRENCY_SAME = M2 同比
       CURRENCY_SAME       = M1 同比
     写反了会导致剪刀差方向完全相反。

历史研究记录（已不进入面板判断，仅备查）
  早期曾做过一组前瞻检验（沪深300 未来 24 个月，Spearman ρ），结论是：
  宏观指标单独择时基本无效（|ρ| 多在 0.27 以内），只有社融存量同比与 PB 分位较强。
  但前瞻收益依赖长样本与固定窗口，容易过拟合，且样本被数据起点（可比的社会
  融资重建自 2020-12 起）严重截断，故本面板已彻底移除前瞻计算，改为纯状态判断：
    政策底 = 信用紧（社融分位 <33%）+ 流动性松（10Y 收益率分位 <50%）+ 景气弱（PMI <50）
    估值底 = 沪深300 PB 分位 <33%
  两个底各自成立与否，直接决定结论。

流动性口径：历史与当前都只用 10Y 国债收益率分位（唯一有长历史的口径）。
期限利差只作展示，不参与判定——它没有 60 个月以上的历史，拿它当判据会让
「历史同组合」变成两套口径的拼接。

数据缺失一律按「未知」处理：不参与比较、不生成结论性文案，面板上显示「待数据」，
页脚列出缺项。抓取结果不完整时不写缓存，下次运行重试。

分位口径：滚动 60 个观测，最少 36 个观测；多数月度序列跨度约 5 年，
社零/工增因 1–2 月缺失约 6 年（表下按序列实际跨度写）。

社融反推：月均残差每次按当期重叠月（增量 − 存量变动）重算，不写死；重叠月
不足 3 个就停用反推并报警（图① 只剩近 12 个月，分位不足 36 期会显示数据不全）；
商务部月份缺月时在缺口处停止反推并报警，避免月份标签错位。
可比段只保留 2019-12 之后；同比序列起点由数据算出（当前 2020-12），历史组合
样本起点由 36 期分位规则自然得到（当前 2023-11）。

Pipeworx 匿名配额 50 次/天（绑 GitHub 免费账号 200 次/天），本脚本一次刷新 3 次 MCP 调用
（社融存量 / 收益率曲线 / repo_fixing），并全部落盘缓存（cache/macro_*.json），
当日重复运行不再消耗配额。

用法
  python panels/macro/macro_panel.py
"""

import hashlib
import http.cookiejar
import json
import os
import time
import unicodedata
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
OUT = os.path.join(HERE, "out")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36")
PIPEWORX = "https://gateway.pipeworx.io/china-macro/mcp"
EM = "https://datacenter-web.eastmoney.com/api/data/v1/get"


# ---------------------------------------------------------------- 缓存

def cached(key, fn, days=1.0, ok=None):
    """读缓存；过期、缺失或结果不完整则重新抓取。

    新鲜度按「自然日」算（与其他面板一致）：days=1 表示当天写过才算新鲜，
    跨天就重抓；避免每天 16:00 定时跑时因文件 mtime 差几分钟满 24 小时而沿用昨日数据。

    ok  判定「这份结果够不够用」。不够用（比如东财 8 条只抓到 5 条）就不写盘，
        下次运行会重试；已有旧缓存时仍会退回旧缓存，不因为一次失败把面板清空。
    """
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, key + ".json")
    old = None
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as fh:
                old = json.load(fh)
        except Exception:
            old = None
        age_days = (datetime.now().date()
                    - datetime.fromtimestamp(os.path.getmtime(p)).date()).days
        fresh = days > 0 and age_days < days
        if fresh and old and (ok is None or ok(old)):
            return old
    try:
        obj = fn()
        why = None
    except Exception as e:          # 抓取异常不再静默
        obj, why = None, e
    if obj and (ok is None or ok(obj)):
        tmp = p + ".tmp"            # 原子写，避免并发运行写出半截 JSON
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False)
        os.replace(tmp, p)
        return obj
    if obj:
        print(f"  ! {key} 结果不完整，不写缓存（下次运行重试）")
    elif why is not None:
        print(f"  ! {key} 抓取失败：{why}")
    else:
        print(f"  ! {key} 无数据返回，不写缓存（下次运行重试）")
    if old:
        print(f"  ! {key} 沿用旧缓存" +
              ("（不完整，缺项会显示为 —）" if ok is not None and not ok(old) else ""))
        return old
    return {}


# ---------------------------------------------------------------- 抓取

def _mcp(name, args, tries=4):
    """调 Pipeworx MCP 工具，返回已解析的 data 字段。"""
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args}}
    for i in range(tries):
        try:
            req = urllib.request.Request(
                PIPEWORX, data=json.dumps(body).encode(),
                headers={"User-Agent": UA, "Content-Type": "application/json",
                         "Accept": "*/*", "Connection": "close"}, method="POST")
            with urllib.request.urlopen(req, timeout=70) as r:
                j = json.loads(r.read())
            return json.loads(j["result"]["content"][0]["text"])
        except Exception:
            if i < tries - 1:       # 最后一次失败不再空等
                time.sleep(5)
    return None


def fetch_shrz_biz():
    """商务部社会融资规模增量 → {YYYY-MM: 亿元}"""
    for i in range(3):
        try:
            req = urllib.request.Request(
                "https://data.mofcom.gov.cn/datamofcom/front/gnmy/shrzgmQuery",
                data=b"",
                headers={"User-Agent": UA, "Accept": "application/json",
                         "Referer": "https://data.mofcom.gov.cn/gnmy/shrzgm.shtml",
                         "Connection": "close"}, method="POST")
            with urllib.request.urlopen(req, timeout=45) as r:
                arr = json.loads(r.read())
            break
        except Exception:
            if i == 2:
                raise
            time.sleep(3)
    out = {}
    for x in arr:
        d = str(x.get("date") or "")
        if len(d) == 6 and isinstance(x.get("tiosfs"), (int, float)):
            out[f"{d[:4]}-{d[4:6]}"] = float(x["tiosfs"])
    return out


def fetch_shrz_pipe():
    """Pipeworx 社融存量 + 同比（近 12 月）"""
    d = _mcp("china_social_financing", {"months": 12})
    if not d or not d.get("series"):
        return {}
    out = {}
    for x in d["series"]:
        if x.get("stock_cny_100m") and x.get("month"):
            out[x["month"]] = {"stock": x["stock_cny_100m"],
                               "yoy": x.get("stock_yoy_pct")}
    return out


def _em(report, fields):
    """东财宏观报表 → {字段名: {YYYY-MM: value}}（一张报表取多个字段）"""
    u = (f"{EM}?reportName={report}&columns=ALL&pageNumber=1"
         f"&pageSize=1000&source=WEB&client=WEB")
    req = urllib.request.Request(u, headers={
        "User-Agent": UA, "Referer": "https://data.eastmoney.com/",
        "Connection": "close"})
    with urllib.request.urlopen(req, timeout=45) as r:
        raw = r.read()
    rows = (json.loads(raw.replace(b"NaN", b"null")).get("result") or {}).get("data") or []
    out = {nm: {} for nm in fields}
    for x in rows:
        d = str(x.get("REPORT_DATE") or "")[:7]
        if not d:
            continue
        for nm, fld in fields.items():
            v = x.get(fld)
            if isinstance(v, (int, float)):
                out[nm][d] = float(v)
    return out


EM_SPEC = [
    ("RPT_ECONOMY_CURRENCY_SUPPLY",
     {"M2": "BASIC_CURRENCY_SAME", "M1": "CURRENCY_SAME"}),
    ("RPT_ECONOMY_PMI", {"PMI": "MAKE_INDEX"}),
    ("RPT_ECONOMY_CPI", {"CPI": "NATIONAL_SAME"}),
    ("RPT_ECONOMY_PPI", {"PPI": "BASE_SAME"}),
    ("RPT_ECONOMY_TOTAL_RETAIL", {"社零": "RETAIL_TOTAL_SAME"}),
    ("RPT_ECONOMY_CUSTOMS", {"出口": "EXIT_BASE_SAME"}),
    ("RPT_ECONOMY_INDUS_GROW", {"工增": "BASE_SAME"}),
]
EM_REQUIRED = ("M1", "M2", "PMI", "CPI", "PPI", "社零", "出口", "工增")


def fetch_em_all():
    """一次抓齐东财的 8 条序列（M1/M2 共用一张报表，只请求一次）"""
    out = {}
    for rpt, fields in EM_SPEC:
        try:
            got = _em(rpt, fields)
        except Exception:
            got = {}
        for nm, s in got.items():
            if s:
                out[nm] = s
        time.sleep(0.8)
    return out


def _em_ok(obj):
    """够不够写缓存：至少 6/8 条序列，避免半失败的抓取被固化一整天。"""
    return isinstance(obj, dict) and \
        sum(1 for k in EM_REQUIRED if obj.get(k)) >= 6


def fetch_hs300_pb():
    """沪深300 PB 整体法（乐咕）"""
    tok = hashlib.md5(datetime.now().date().isoformat().encode()).hexdigest()
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    try:
        op.open(urllib.request.Request(
            "https://legulegu.com/stockdata/hs300-pb",
            headers={"User-Agent": UA}), timeout=25).read()
    except Exception:
        pass
    time.sleep(1.0)
    url = (f"https://legulegu.com/api/stockdata/index-basic-pb"
           f"?token={tok}&indexCode=000300.SH")
    for _ in range(4):
        try:
            r = op.open(urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Referer": "https://legulegu.com/stockdata/hs300-pb"}), timeout=30)
            j = json.loads(r.read())
            d = j.get("data") if isinstance(j, dict) else j
            if d:
                # 日频 → 月频：显式按日期升序，保证取到当月最后一个交易日
                rows = sorted(d, key=lambda x: str(x.get("date") or ""))
                out = {}
                for x in rows:
                    if x.get("addPb") and x.get("date"):
                        out[str(x["date"])[:7]] = float(x["addPb"])
                if out:
                    return out
        except Exception:
            pass
        time.sleep(5)
    return {}


def fetch_curve():
    """国债收益率曲线 + 1Y/10Y"""
    d = _mcp("china_rates", {"series": "yield_curve", "periods": 60})
    if not d or not d.get("found"):
        return {}
    return {"points": d.get("curve_points") or [],
            "latest": d.get("latest_1y_10y") or {},
            "as_of": d.get("data_as_of")}


def fetch_fdr():
    """银行间 7 天回购定盘利率；保留近 30 日分布，用于三态判断（不写死阈值）"""
    d = _mcp("china_rates", {"series": "repo_fixing", "days": 30})
    if not d or not d.get("found"):
        return {}
    h = [x for x in (d.get("history") or []) if x.get("fdr007_pct") is not None]
    if not h:
        return {}
    h = sorted(h, key=lambda x: str(x.get("date") or ""))   # 升序，最后一条是最新
    vals = [float(x["fdr007_pct"]) for x in h]
    last = h[-1]
    pct30 = sum(1 for v in vals if v <= vals[-1]) / len(vals)
    return {"date": last.get("date"), "fdr007": float(last["fdr007_pct"]),
            "pct30": pct30, "n": len(vals)}


def fetch_bond10():
    """10 年期国债收益率（乐咕，2005 起）"""
    tok = hashlib.md5(datetime.now().date().isoformat().encode()).hexdigest()
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    try:
        op.open(urllib.request.Request(
            "https://legulegu.com/stockdata/china-10-year-bond-yield-data",
            headers={"User-Agent": UA}), timeout=25).read()
    except Exception:
        pass
    time.sleep(1.0)
    # 乐咕实际数据接口是 /stockdata/china-10-year-bond-yield-data?token=...（返回 list）；
    # 旧的两个 /api/stockdata/... 路径实测 404，保留作兜底但放在后面。
    urls = [
        f"https://legulegu.com/stockdata/china-10-year-bond-yield-data?token={tok}",
        f"https://legulegu.com/api/stockdata/china-10-year-bond-yield?token={tok}",
        f"https://legulegu.com/api/stockdata/bond-yield-curve?token={tok}",
    ]
    for url in urls:
        try:
            r = op.open(urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Referer": "https://legulegu.com/stockdata/china-10-year-bond-yield"
            }), timeout=30)
            j = json.loads(r.read())
            d = j.get("data") if isinstance(j, dict) else j
            if d:
                out = {}
                for x in sorted(d, key=lambda z: str(z.get("date") or "")):
                    if x.get("date") and x.get("debtInterestRate") is not None:
                        try:
                            out[str(x["date"])[:7]] = float(x["debtInterestRate"])
                        except (TypeError, ValueError):
                            continue
                if out:
                    return out
        except Exception:
            pass
        time.sleep(4)
    # 回退：项目里已有的 10Y 缓存
    fp = os.path.join(CACHE, "bond10y.json")
    if os.path.exists(fp):
        try:
            with open(fp, encoding="utf-8") as fh:
                arr = json.load(fh)
            out = {}
            for x in sorted(arr, key=lambda z: str(z.get("date") or "")):
                if x.get("date") and x.get("debtInterestRate"):
                    out[str(x["date"])[:7]] = float(x["debtInterestRate"])
            if out:
                return out
        except Exception:
            pass
    return {}


# ---------------------------------------------------------------- 计算

def pct(series, month, w=60, minn=36):
    """滚动分位（含当月在窗口内）。w 是观测数，不是自然月数；最少 minn 个观测。"""
    if not series or month not in series or series[month] is None:
        return None
    upto = sorted(k for k in series if k <= month)
    if not upto:
        return None
    win = [series[k] for k in upto[-w:] if series[k] is not None]
    if len(win) < minn:
        return None
    return sum(1 for v in win if v <= series[month]) / len(win)


MIN_OVERLAP = 3     # 反推至少要这么多个重叠月；不足就停用，不写死残差


def _next_month(m):
    y, mo = int(m[:4]), int(m[5:])
    return f"{y + (1 if mo == 12 else 0)}-{(mo % 12) + 1:02d}"


def build_shrz_yoy(biz, pipe):
    """用 Pipeworx 官方存量做锚点，商务部增量往前反推，得到可比段的存量同比。

    2019-12 之前社融统计口径多次调整（2018 年纳入 ABS/贷款核销/地方专项债，
    2019-12 起纳入国债与地方一般债），跨口径反推没有意义，所以只推回到
    2019-12，同比自 2020-12 起。反推按重叠期月均残差校准：

        上月存量 = 本月存量 - 本月增量 + 月均残差

    月均残差每次用当前缓存里「增量 - 存量变动」的重叠月重算，不写死。
    返回 (yoy, warn, calib)：warn 是红字报警（降级/对账），calib 是灰色
    页脚用的校准说明（n / mean / lo / hi）。
    """
    if not pipe:
        return {}, "社融：无 Pipeworx 存量数据", None
    only_yoy = {m: v["yoy"] for m, v in pipe.items()
                if v.get("yoy") is not None}
    if not biz:
        return only_yoy, "社融：商务部增量不可用，图① 只有近 12 个月", None
    anchors = sorted([m for m, v in pipe.items() if v.get("stock")])
    if not anchors:
        return only_yoy, "社融：Pipeworx 无存量锚点，只有同比", None
    base = anchors[0]
    ks = sorted(biz)
    if base not in ks:
        return only_yoy, f"社融：商务部数据未覆盖锚点 {base}，图① 只有近 12 个月", None

    # 重叠月残差 = 商务部增量 - 存量变动；只用相邻两月都在 pipe 里、且有增量的月份
    res = []
    for m in sorted(pipe):
        if m <= base:
            continue
        y0, mo0 = int(m[:4]), int(m[5:])
        prev = f"{y0}-{mo0 - 1:02d}" if mo0 > 1 else f"{y0 - 1}-12"
        if prev in pipe and m in biz:
            res.append(biz[m] - (pipe[m]["stock"] - pipe[prev]["stock"]))
    if len(res) < MIN_OVERLAP:
        return (only_yoy,
                f"社融：重叠月只有 {len(res)} 个（<{MIN_OVERLAP}），停用反推，"
                "图① 只有近 12 个月", None)
    mean_res = sum(res) / len(res)

    stock = {base: pipe[base]["stock"]}
    i0 = ks.index(base)
    gap = None
    for j in range(i0 - 1, -1, -1):
        nxt = ks[j + 1]
        if nxt not in stock:
            break
        prev = ks[j]
        if prev < "2019-12":
            # 只反推到 2019-12；若上一个可得月已早于 2019-12 而 nxt 又不是 2019-12，
            # 说明缺的正是 2019-12（或之后某月，如 2019-11 与 2020-01 之间缺 2019-12），
            # 需要报警；若 nxt 恰是 2019-12，则缺口全在可比段之前，不报警也不反推。
            if nxt != "2019-12":
                gap = (prev, nxt)
            break
        if _next_month(prev) != nxt:
            gap = (prev, nxt)
            break
        stock[prev] = stock[nxt] - biz[nxt] + mean_res
    for m, v in pipe.items():
        if v.get("stock"):
            stock[m] = v["stock"]

    out = {}
    for m in sorted(stock):
        off = (pipe.get(m) or {}).get("yoy")
        if off is not None:
            out[m] = off
            continue
        y = f"{int(m[:4]) - 1}-{m[5:]}"
        if y in stock and stock[y] > 0 and stock[m] > 0:
            out[m] = (stock[m] / stock[y] - 1) * 100

    warn = []
    if gap:
        warn.append(f"社融：商务部增量在 {gap[0]} 与 {gap[1]} 之间缺月，"
                    f"反推只保留 {gap[1]} 之后")
    y = f"{int(base[:4]) - 1}-{base[5:]}"
    off = (pipe.get(base) or {}).get("yoy")
    if off is not None and y in stock and stock[y] > 0:
        err = (stock[base] / stock[y] - 1) * 100 - off
        if abs(err) > 0.3:
            warn.append(f"社融：增量反推与官方同比在 {base} 对账差 {err:+.2f}pct"
                        "（校准均值可能已漂移）")
    bad = [m for m in sorted(stock) if stock[m] <= 0]
    if bad:
        warn.append(f"社融：反推存量出现非正值（{bad[0]} 起 {len(bad)} 个月）")
    if not (1e5 < pipe[base]["stock"] < 1e7):
        warn.append(f"社融：锚点存量量级异常（{pipe[base]['stock']}），单位可能不一致")
    calib = {"n": len(res), "mean": mean_res, "lo": min(res), "hi": max(res)}
    return out, "；".join(warn), calib


TH_PCT = 0.33       # 信用 / 估值分位阈值（<33% 低，≥33% 中，≥67% 高）
TH_PCT_HI = 0.67    # 分位高位阈值（与页面「67%」文案一致；不要用 2*TH_PCT=0.66）
TH_PMI = 50.0       # PMI 荣枯线
TH_LIQ = 0.5        # 10Y 收益率分位 → 流动性松


def pct_txt(p):
    """分位显示（一位小数）。

    阈值用字面 0.33 / 0.67，显示保留一位小数——对分位口径（count/n，n≤60）
    的所有可能取值，四舍五入后不会在 33.0% / 67.0% 边界上与判定结论矛盾
    （例：33.3% 判「中」，文案「≥33%」；32.9% 判「低」，文案「<33%」）。
    """
    if p is None:
        return "—"
    return f"{p:.1%}"


def band_val(p):
    if p is None:
        return None
    return "低" if p < TH_PCT else ("中" if p < TH_PCT_HI else "高")


def credit_band(p):
    """信用状态：当前判定与历史组合共用同一个函数，避免两套口径。"""
    return "紧" if p < TH_PCT else ("中" if p < TH_PCT_HI else "宽")


def liq_state(bond10, month):
    """流动性：10Y 国债收益率分位（唯一有长历史的口径）。

    返回 (label, p)；label ∈ {"松", "紧", "—"}，"—" 表示数据缺失，
    调用方必须当「未知」处理，不能当成「紧」。
    """
    p = pct(bond10, month) if bond10 else None
    if p is None:
        return "—", None
    return ("松" if p < TH_LIQ else "紧"), p


def build_hist(series, bond10):
    """历史四维状态 → 出现过的月份列表（不做前瞻，只看状态本身）。

    流动性与当前判定用同一个 liq_state()，这样 key 才可比。
    bond10 缺失时返回空字典，由调用方按「历史口径不可用」处理。
    """
    from collections import defaultdict
    g = defaultdict(list)
    ms = sorted(set(series["社融"]) & set(series["PMI"]) & set(series["PB"]))
    for m in ms:
        pc = pct(series["社融"], m)
        pv = pct(series["PB"], m)
        lq, _ = liq_state(bond10, m)
        if pc is None or pv is None or lq == "—":
            continue
        key = (credit_band(pc), lq,
               "弱" if series["PMI"][m] < TH_PMI else "强",
               band_val(pv))
        g[key].append(m)
    return {("|".join(k)): v for k, v in g.items()}


def judge(cur, hist, liq, liq_p, fdr, hist_ready, hist_start=None, hist_reason=""):
    """规则引擎：只判断当前状态，不涉及任何前瞻收益。

    liq        流动性状态（"松"/"紧"/"—"）
    liq_p      10Y 收益率分位（None = 缺数据）
    hist_ready 历史组合是否真的建得出来（同比/分位样本不足时为 False）
    hist_start 历史组合样本的起始月（由 build_hist 的月份算出，不写死）
    hist_reason 建不出历史组合时的实际原因（社融/PB/10Y/PMI 哪一项不够）
    """
    def P(k):
        return cur.get(k, {}).get("p")

    def V(k):
        return cur.get(k, {}).get("v")

    sz_p, pb_p, pmi_v = P("社融"), P("PB"), V("PMI")
    cpi_v, ppi_v = V("CPI"), V("PPI")
    rt_p, ex_p = P("社零"), P("出口")
    m1, m2 = V("M1"), V("M2")

    miss = [n for n, v in (("社融", sz_p), ("沪深300 PB", pb_p), ("PMI", pmi_v))
            if v is None]
    if miss:
        return {"ok": False, "verdict": "数据不全，无法判断", "tier": "na",
                "lines": ["缺少 " + "、".join(miss) + "，判据不成立。"],
                "trigger": [], "credit": "—", "liq": liq, "liq_p": liq_p,
                "prosper": "—", "val": "—", "hist_months": [],
                "hist_ready": hist_ready, "hist_start": hist_start,
                "hist_reason": hist_reason}

    credit = credit_band(sz_p)
    prosper = "弱" if pmi_v < TH_PMI else "强"
    val = band_val(pb_p)
    key = f"{credit}|{liq}|{prosper}|{val}"
    months = (hist or {}).get(key, [])
    policy_bottom = None if liq == "—" else \
        (credit == "紧" and liq == "松" and prosper == "弱")
    val_bottom = (val == "低")

    if policy_bottom is None:
        verdict, tier = "流动性数据缺失 → 政策底无法判定", "na"
    elif policy_bottom and val_bottom:
        verdict, tier = "政策底与估值底共振 → 可以进场", "double"
    elif policy_bottom:
        verdict, tier = "政策底已现，估值未到底 → 等估值", "policy"
    elif val_bottom:
        verdict, tier = "估值便宜，但政策未转向 → 继续等", "val"
    else:
        verdict, tier = "两个底都不具备 → 没有信号", "none"

    lines = []
    # 短端校验：FDR007 与 10Y 分位背离时提示，只提示、不改结论
    fp = (fdr or {}).get("pct30")
    if fp is not None and liq != "—":
        if liq == "松" and fp >= 0.8:
            lines.append("注意：10Y 分位偏低（松）但短端资金价格处于近 30 日高位，"
                         "流动性判断打折")
        elif liq == "紧" and fp <= 0.2:
            lines.append("注意：10Y 分位偏高（紧）但短端资金价格处于近 30 日低位，"
                         "流动性判断打折")

    # 历史出现次数（只看状态，不看后续表现）
    if months:
        shown = "、".join(months[-8:])
        more = f" 等 {len(months)} 个月" if len(months) > 8 else ""
        lines.append(f"该组合历史上出现过：{shown}{more}")
    elif hist_ready:
        lines.append(f"该组合在历史上从未出现过（组合样本 {hist_start or '—'} 起，"
                     "10Y 分位口径）")
    else:
        lines.append(f"{hist_reason or '历史样本不足'}，无法与历史组合比对")

    if cpi_v is not None and ppi_v is not None:
        if cpi_v < 2 and ppi_v > 0:
            lines.append("通胀：低通胀 + PPI 回升 → 利于利润修复，不构成阻碍")
        elif cpi_v < 2:
            lines.append("通胀：低通胀 + PPI 通缩 → 需求不足，压制盈利")
        else:
            lines.append("通胀：CPI 偏高 → 货币政策受限，是负面因素")
    if rt_p is not None and ex_p is not None:
        if rt_p < TH_PCT and ex_p > 0.8:
            lines.append("需求：内需弱 + 外需过热 → 政策受外需约束，节奏偏后")
        elif rt_p < TH_PCT:
            lines.append("需求：内需弱 + 外需平 → 政策空间大，容易发力")
        else:
            lines.append("需求：内需中性 → 不是当前主要矛盾")
    if m1 is not None and m2 is not None:
        if m1 < m2:
            lines.append("货币：M1−M2 为负，资金不活化，经济活力弱")
        elif m1 > m2:
            lines.append("货币：M1−M2 为正，资金活化，活性改善")
        else:
            lines.append("货币：M1−M2 为 0，资金活化程度持平")

    # 改变结论需要什么
    trig = []
    if not val_bottom:
        trig.append(f"沪深300 PB 分位跌破 33%（当前 {pct_txt(pb_p)}）→ 估值底成立")
    if credit != "紧":
        trig.append("社融存量同比回到 33% 分位以下 → 信用重新收缩")
    if prosper == "强":
        trig.append("PMI 回落到 50 以下 → 景气重新走弱")
    if liq == "—":
        trig.append("补齐 10Y 国债收益率数据 → 才能判定流动性")
    elif liq != "松":
        trig.append(f"10Y 收益率分位回到 50% 以下（当前 {pct_txt(liq_p)}）→ 流动性转松")
    if not trig:
        trig.append("已在最优位置，只需监控指标是否反向恶化")

    return {"ok": True, "verdict": verdict, "tier": tier,
            "credit": credit, "liq": liq, "liq_p": liq_p,
            "prosper": prosper, "val": val,
            "lines": lines, "trigger": trig, "hist_months": months,
            "hist_ready": hist_ready, "hist_start": hist_start,
            "hist_reason": hist_reason, "key": key}


def build():
    print("取数中…")
    em = cached("macro_em", fetch_em_all, days=1, ok=_em_ok)
    biz = cached("macro_shrz_biz", fetch_shrz_biz, days=1)
    pipe = cached("macro_shrz_pipe", fetch_shrz_pipe, days=1)
    pb = cached("macro_hs300_pb", fetch_hs300_pb, days=1)
    cv = cached("macro_curve", fetch_curve, days=1)
    fdr = cached("macro_fdr", fetch_fdr, days=1)
    bond10 = cached("macro_bond10", fetch_bond10, days=7)

    health = []
    miss = [k for k in EM_REQUIRED if not em.get(k)]
    if miss:
        health.append("东财缺项：" + "、".join(miss))
    yoy, w, calib = build_shrz_yoy(biz, pipe)
    if w:
        health.append(w)
    if not pb:
        health.append("沪深300 PB 缺失 → 估值底无法判定")
    if not cv.get("latest"):
        health.append("收益率曲线缺失")
    if not fdr:
        health.append("FDR007 缺失（仅影响短端校验）")
    elif fdr.get("n", 30) < 20:
        health.append(f"FDR007 近 30 日只有 {fdr['n']} 天，短端校验偏噪声")

    series = {
        "社融": yoy,
        "M1": em.get("M1", {}),
        "M2": em.get("M2", {}),
        "PMI": em.get("PMI", {}),
        "CPI": em.get("CPI", {}),
        "PPI": em.get("PPI", {}),
        "社零": em.get("社零", {}),
        "出口": em.get("出口", {}),
        "工增": em.get("工增", {}),
        "PB": pb,
    }
    cur = {}
    for k, s in series.items():
        if not s:
            cur[k] = {"v": None, "p": None, "m": None, "n": 0}
            continue
        m = max(s)
        keys = sorted(s)
        w60 = keys[-60:]
        first, last = w60[0], w60[-1]
        span = (int(last[:4]) * 12 + int(last[5:])
                - int(first[:4]) * 12 - int(first[5:]) + 1)
        cur[k] = {"v": s[m], "p": pct(s, m), "m": m, "n": len(s), "span": span}

    lc = cv.get("latest") or {}
    spread = None
    if lc.get("yield_10y_pct") and lc.get("yield_1y_pct"):
        spread = lc["yield_10y_pct"] - lc["yield_1y_pct"]

    liq, liq_p = liq_state(bond10, max(bond10) if bond10 else None)
    hist = build_hist(series, bond10)
    hist_ready = bool(hist)
    hist_start = min(m for v in hist.values() for m in v) if hist_ready else None
    hist_reason = ""
    if not hist_ready:
        reasons = []
        if len(yoy) < 36:
            reasons.append("社融同比不足 36 期")
        if not em.get("PMI"):
            reasons.append("PMI 缺失")
        if len(pb) < 36:
            reasons.append("PB 不足 36 期")
        if len(bond10) < 36:
            reasons.append("10Y 不足 36 期")
        if not reasons:
            reasons.append("社融/PMI/PB/10Y 月份交集为空")
        hist_reason = "；".join(reasons)
    # hist_ready 用「历史 key 真的建出来了」而不是「bond10 非空」：
    # 10Y 样本不足 36 个观测时同样建不出历史，不能声称「历史上从未出现」
    verdict = judge(cur, hist, liq, liq_p, fdr, hist_ready, hist_start, hist_reason)
    if liq == "—":
        health.append("10Y 收益率历史缺失或不足 → 流动性无法判定、历史组合不可比")
    elif not hist_ready:
        health.append("历史组合不可比：" + hist_reason)
    return {"series": series, "cur": cur, "yoy": yoy, "pb": pb,
            "curve": cv, "lc": lc, "spread": spread, "fdr": fdr,
            "hist": hist, "verdict": verdict, "health": health,
            "liq": liq, "liq_p": liq_p,
            "liq_month": max(bond10) if bond10 else None,
            "calib": calib, "hist_start": hist_start, "hist_reason": hist_reason}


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

    cur, yoy, spread = D["cur"], D["yoy"], D["spread"]
    lc, cv, fdr = D["lc"], D["curve"], D["fdr"]

    def V(k):
        return cur.get(k, {}).get("v")

    def P(k):
        return cur.get(k, {}).get("p")

    def M(k):
        return cur.get(k, {}).get("m") or "—"

    now_month = datetime.now().strftime("%Y-%m")

    fig = plt.figure(figsize=(15, 15.4))
    outer = fig.add_gridspec(4, 1, height_ratios=[1.10, 0.84, 1.18, 0.98],
                             hspace=0.44)
    ax1 = fig.add_subplot(outer[0])
    ax2 = fig.add_subplot(outer[1])
    ax3 = fig.add_subplot(outer[2])
    ax4 = fig.add_subplot(outer[3])
    fig.subplots_adjust(left=0.068, right=0.878, top=0.884, bottom=0.032)

    # ---------- ① 社融存量同比 ----------
    if not yoy:
        ax1.text(0.5, 0.5, "社融数据缺失", ha="center", va="center",
                 fontsize=11, color="#999999", transform=ax1.transAxes)
        ax1.set_title("① 社融存量同比", fontsize=12.5, loc="left", pad=8,
                      fontweight="bold")
    if yoy:
        ks = sorted(yoy)
        xs = list(range(len(ks)))
        vs = [yoy[k] for k in ks]
        ax1.plot(xs, vs, color="#1F4FBF", lw=2.2, zorder=6)
        lo, hi = min(vs), max(vs)
        pad = max((hi - lo) * 0.32, 1.0)
        ax1.set_ylim(lo - pad, hi + pad)
        ax1.axhline(lo, color="#C0392B", lw=1.0, ls="--", alpha=0.55, zorder=3)
        ax1.axhline(hi, color="#1B7A3F", lw=1.0, ls="--", alpha=0.55, zorder=3)
        ax1.text(1, lo, f" 历史最低 {lo:.1f}%", fontsize=8.6, color="#C0392B",
                 va="top", ha="left")
        ax1.text(1, hi, f" 历史最高 {hi:.1f}%", fontsize=8.6, color="#1B7A3F",
                 va="bottom", ha="left")
        ax1.set_ylabel("社融存量同比（%）", fontsize=10.5)
        ax1.grid(alpha=0.13, ls=":")
        ax1.tick_params(labelsize=9)
        ax1.set_title("① 社融存量同比　｜　信用周期的位置"
                      + (f"（当前 {pct_txt(P('社融'))} 分位）" if P("社融") is not None else ""),
                      fontsize=12.5, loc="left", pad=8, fontweight="bold")
        ax1.plot([len(ks) - 1], [vs[-1]], marker="o", ms=9, mfc="white",
                 mec="#1F4FBF", mew=2.3, zorder=8)
        ps = P("社融")
        ax1.annotate(f"{vs[-1]:.1f}%" + (f"（{pct_txt(ps)} 分位）" if ps is not None else ""),
                     xy=(len(ks) - 1, vs[-1]),
                     xytext=(len(ks) + 1.2, vs[-1]), textcoords="data",
                     fontsize=10, color="#1F4FBF", fontweight="bold",
                     ha="left", va="center", annotation_clip=False,
                     clip_on=False)
        ticks, labs, seen = [], [], set()
        for i, k in enumerate(ks):
            y = k[:4]
            if y in seen:
                continue
            seen.add(y)
            # 截断后首月落在年末（如 2020-12），与下一年的 1 月只隔一格，跳过该年标签
            if i == 0 and k[5:7] >= "07":
                continue
            ticks.append(i); labs.append(y)
        ax1.set_xticks(ticks)
        ax1.set_xticklabels(labs, fontsize=9)
        ax1.set_xlim(-1, len(ks) + 5)
        ax1.set_xlabel(f"年份（月度数据，{ks[0]} ~ {ks[-1]}）", fontsize=9.5)

    # ---------- ② 收益率曲线 ----------
    # 兼容旧缓存：老版本把曲线点存在 curve_points 键下。字段统一转 float，
    # 接口偶尔会回字符串，直接比较大小会抛 TypeError。
    cp = []
    for x in (cv.get("points") or cv.get("curve_points") or []):
        try:
            cp.append({"remaining_maturity_years":
                       float(x["remaining_maturity_years"]),
                       "mid_yield_pct": float(x["mid_yield_pct"])})
        except (KeyError, TypeError, ValueError):
            continue
    # 横轴只画到 30 年：44/49 年的超长债会把 1Y–10Y 压扁，且原代码会让曲线
    # 在右边界外被裁掉、看上去像「30 年处变平」。剔掉并在轴标题里注明。
    n_hidden = sum(1 for z in cp if z["remaining_maturity_years"] > 32)
    cp = [z for z in cp if z["remaining_maturity_years"] <= 32]
    if not cp:
        ax2.text(0.5, 0.5, "收益率曲线数据缺失", ha="center", va="center",
                 fontsize=11, color="#999999", transform=ax2.transAxes)
    if cp:
        cp = sorted(cp, key=lambda z: z["remaining_maturity_years"])
        mx = [x["remaining_maturity_years"] for x in cp]
        my = [x["mid_yield_pct"] for x in cp]
        ax2.plot(mx, my, "o-", color="#B22222", lw=2.0, ms=7,
                 mfc="white", mew=1.7, zorder=6)
        for xv, yv in zip(mx, my):
            if 1.5 <= xv:
                ax2.annotate(f"{yv:.2f}", xy=(xv, yv), xytext=(0, 9),
                             textcoords="offset points", fontsize=8,
                             color="#B22222", ha="center")
        ax2.set_xlim(0, 32)
        ax2.set_ylim(min(my) - 0.08, max(my) + 0.24)
        # 3 月这个刻度在 0–32 的线性轴上会和「1 年」挤在一起，且不对应任何一只券
        ax2.set_xticks([1, 2, 3, 5, 7, 10, 15, 20, 30])
        ax2.set_xticklabels(["1年", "2年", "3年", "5年", "7年",
                             "10年", "15年", "20年", "30年"], fontsize=9)
        xlab = "债券距到期还剩多久（横轴越往右 = 借得越久）"
        if n_hidden:      # 写进轴标题，避免和图内的 1Y/10Y 标注挤在一起
            xlab += f"｜仅绘至 30 年，另有 {n_hidden} 只超长期国债未绘"
        ax2.set_xlabel(xlab, fontsize=9.5)
        ax2.set_ylabel("到期收益率（%）", fontsize=10.5)
        ax2.grid(alpha=0.13, ls=":")
        ax2.tick_params(labelsize=9)
        ax2.set_title("② 国债收益率曲线（当日）　｜　横轴 = 期限，"
                      "纵轴 = 借钱一年的利息　｜　越往右越高＝期限越长利息越高",
                      fontsize=12.5, loc="left", pad=8, fontweight="bold")
        for lab, yv, col in (("1年", lc.get("yield_1y_pct"), "#1F4FBF"),
                             ("10年", lc.get("yield_10y_pct"), "#B22222")):
            if yv:
                ax2.axhline(yv, color=col, lw=1.0, ls="--", alpha=0.65, zorder=3)
                ax2.text(30.5, yv + 0.035, f"{lab}期 {yv:.3f}%", fontsize=9,
                         color=col, va="bottom", ha="right", fontweight="bold")
        if spread is not None:
            ax2.text(0.015, 0.93,
                     f"期限利差（10年 − 1年）= {spread:+.3f}pct　"
                     + ("偏陡 → 市场预期未来增长/通胀回升" if spread > 0.35 else
                        "中性" if spread > 0.15 else "偏平/倒挂 → 衰退预期"),
                     transform=ax2.transAxes, fontsize=10, color="#B22222",
                     ha="left", va="top", fontweight="bold")

    # ---------- ③ 指标解读表 ----------
    def table(ax):
        ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
        ax.set_title("③ 指标解读：每个指标现在在哪，意味着什么",
                     fontsize=12, loc="left", pad=8, fontweight="bold")

        def fv(k, spec, suf=""):
            v = V(k)
            return "—" if v is None else format(v, spec) + suf

        def fp(k):
            p = P(k)
            return "—" if p is None else f"{pct_txt(p)} 分位"

        NA = ("待数据", "#999999")

        def by_band(p, lo_txt, mid_txt, hi_txt, lo_col, mid_col, hi_col):
            """分位 → (解读, 颜色)。p 缺失时返回「待数据」，不生成结论性文案。"""
            if p is None:
                return NA
            if p < TH_PCT:
                return lo_txt, lo_col
            if p < TH_PCT_HI:
                return mid_txt, mid_col
            return hi_txt, hi_col

        def by_val(v, fn):
            return NA if v is None else fn(v)

        m1, m2 = V("M1"), V("M2")
        scissor = (f"{m1 - m2:+.1f}pct"
                   if m1 is not None and m2 is not None else "—")
        mmonth = (max(M("M1"), M("M2")) if (m1 is not None and m2 is not None)
                  else M("M1") if m1 is not None else M("M2"))
        pb_month = M("PB")
        if pb_month == now_month:      # PB 是日频坍成月频，当月值不是整月
            pb_month += "*"
        fdrv = (f"{fdr.get('fdr007'):.2f}%"
                if fdr.get("fdr007") is not None else "—")
        fdr_p = fdr.get("pct30")
        if fdr.get("fdr007") is None:
            fdr_note = NA
        elif fdr_p is None:      # 旧缓存没有 30 日分布：不硬给结论
            fdr_note = ("无近30日分布，仅作参考", "#999999")
        else:
            fdr_note = by_band(fdr_p, "资金面宽松", "资金面中性", "资金面偏紧",
                               "#1B7A3F", "#666666", "#C0392B")
        if spread is None:
            spr_note = NA
        elif spread > 0.35:
            spr_note = ("偏陡 → 复苏预期", "#1B7A3F")
        elif spread > 0.15:
            spr_note = ("中性", "#666666")
        else:
            spr_note = ("偏平 → 衰退预期", "#C0392B")

        if m1 is None or m2 is None:
            scissor_note = NA
        elif m1 < m2:
            scissor_note = ("为负 → 资金不活化，经济活力弱", "#C0392B")
        elif m1 > m2:
            scissor_note = ("为正 → 资金活化，经济活性强", "#1B7A3F")
        else:
            scissor_note = ("为 0 → 资金活化程度持平", "#666666")

        groups = [
            ("信用与流动性", [
                ("社融存量同比", fv("社融", "+.1f", "%"), fp("社融"), M("社融"),
                 *by_band(P("社融"), "历史低位，信用收缩", "中位", "历史高位，信用扩张",
                          "#C0392B", "#666666", "#1B7A3F")),
                ("M1 同比", fv("M1", "+.1f", "%"), fp("M1"), M("M1"),
                 *by_band(P("M1"), "活钱偏少，投资意愿弱", "中性", "活钱充裕",
                          "#C0392B", "#666666", "#1B7A3F")),
                ("M2 同比", fv("M2", "+.1f", "%"), fp("M2"), M("M2"),
                 *by_band(P("M2"), "货币扩张偏慢", "中性", "货币扩张偏快",
                          "#C0392B", "#666666", "#1B7A3F")),
                ("M1−M2 剪刀差", scissor, "—", mmonth, *scissor_note),
                ("期限利差 10年−1年",
                 f"{spread:+.3f}pct" if spread is not None else "—",
                 "无长历史", lc.get("date") or "—", *spr_note),
                ("FDR007（银行间 7 天）", fdrv,
                 (f"近30日 {pct_txt(fdr_p)}" if fdr_p is not None else "—"),
                 fdr.get("date") or "—", *fdr_note),
            ]),
            ("景气与通胀", [
                ("PMI 制造业", fv("PMI", ".1f"), fp("PMI"), M("PMI"),
                 *by_val(V("PMI"), lambda v: (
                     "荣枯线下（<50），景气偏弱", "#C0392B") if v < TH_PMI else (
                     "荣枯线上，景气扩张", "#1B7A3F"))),
                ("工增 同比", fv("工增", "+.1f", "%"), fp("工增"), M("工增"),
                 *by_band(P("工增"), "生产偏弱", "中性", "生产偏强",
                          "#C0392B", "#666666", "#1B7A3F")),
                ("CPI 同比", fv("CPI", "+.1f", "%"), fp("CPI"), M("CPI"),
                 *by_val(V("CPI"), lambda v: (
                     "低通胀，无政策压力", "#1B7A3F") if v < 2 else (
                     "通胀偏高，政策受限", "#C0392B"))),
                ("PPI 同比", fv("PPI", "+.1f", "%"), fp("PPI"), M("PPI"),
                 *by_val(V("PPI"), lambda v: (
                     "工业品价格回升", "#1B7A3F") if v > 0 else (
                     "工业品价格通缩", "#666666"))),
            ]),
            ("需求", [
                ("社零 同比", fv("社零", "+.1f", "%"), fp("社零"), M("社零"),
                 *by_band(P("社零"), "内需极弱", "内需中性", "内需偏强",
                          "#C0392B", "#666666", "#1B7A3F")),
                ("出口 同比", fv("出口", "+.1f", "%"), fp("出口"), M("出口"),
                 *by_band(P("出口"), "外需偏弱", "外需中性", "外需过热，高位难持续",
                          "#666666", "#666666", "#C0392B")),
            ]),
            ("估值（对照）", [
                ("沪深300 PB", fv("PB", ".2f"), fp("PB"), pb_month,
                 *by_band(P("PB"), "偏低估", "中性，不算便宜", "偏高估",
                          "#1B7A3F", "#666666", "#C0392B")),
            ]),
        ]
        nrow = sum(len(r) for _, r in groups)
        step = 0.86 / (nrow + len(groups) * 1.33)
        y = 0.950
        for gname, rows in groups:
            ax.text(0.005, y, gname, fontsize=10.5, fontweight="bold",
                    color="#333333", va="top")
            y -= step * 1.05
            for nm, v, p, mm, note, col in rows:
                ax.text(0.030, y, nm, fontsize=9.8, color="#555555", va="top")
                ax.text(0.265, y, v, fontsize=9.8, color="#111111",
                        fontweight="bold", va="top")
                ax.text(0.365, y, p, fontsize=9.4, color="#888888", va="top")
                ax.text(0.458, y, mm, fontsize=8.6, color="#AAAAAA", va="top")
                ax.text(0.535, y, note, fontsize=9.6, color=col, va="top")
                y -= step
            y -= step * 0.28
        spans = {k: cur.get(k, {}).get("span") for k in
                 ("社融", "M1", "M2", "PMI", "CPI", "PPI", "社零", "出口",
                  "工增", "PB")}
        long_names = [k for k, sp in spans.items() if sp and sp > 60]
        if long_names:
            max_span = max(spans[k] for k in long_names)
            span_txt = (f"{'、'.join(long_names)} 窗口跨度约 {max_span / 12:.0f} 年，"
                        "其余约 5 年")
        else:
            span_txt = "窗口跨度约 5 年"
        ax.text(0.030, 0.006,
                "数据月 = 该指标最新可得月份（统计局/东财通常滞后 1–2 个月，利率为当日值）"
                f"｜分位 = 滚动 60 个观测（含当月），{span_txt}"
                "｜* 当月未满（PB/10Y）",
                fontsize=8.2, color="#999999", va="bottom")

    table(ax3)

    # ---------- ④ 综合结论（规则引擎驱动，无前瞻） ----------
    def concl(ax):
        ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
        ax.set_title("④ 综合结论（按当前四维状态推导，不含前瞻收益）",
                     fontsize=12, loc="left", pad=8, fontweight="bold")
        vd = D.get("verdict") or {}
        tier = vd.get("tier")

        liq_txt = vd.get("liq", "—")
        if vd.get("liq_p") is not None:
            liq_txt += f"（{pct_txt(vd['liq_p'])} 分位）"
        ax.text(0.005, 0.985,
                f"当前（各指标最新月）：信用 {vd.get('credit', '—')}　·　"
                f"流动性 {liq_txt}　·　"
                f"景气 {vd.get('prosper', '—')}　·　"
                f"估值 {vd.get('val', '—')}",
                fontsize=10.2, color="#333333", va="top", fontweight="bold")
        liq_m = D.get("liq_month") or "—"
        if liq_m == now_month:
            liq_m += "*"
        pb_m = cur.get("PB", {}).get("m") or "—"
        if pb_m == now_month:
            pb_m += "*"
        ax.text(0.005, 0.915,
                f"数据月：社融 {cur.get('社融', {}).get('m') or '—'}　|　"
                f"10Y {liq_m}　|　PMI {cur.get('PMI', {}).get('m') or '—'}　|　"
                f"PB {pb_m}　（* 当月未满）",
                fontsize=9.0, color="#666666", va="top")

        cmap = {"double": "#1B7A3F", "policy": "#D68910",
                "val": "#1F4FBF", "none": "#666666", "na": "#C0392B"}
        col = cmap.get(tier, "#666666")
        ax.text(0.005, 0.825, vd.get("verdict", "—"), fontsize=16.5,
                color=col, fontweight="bold", va="top")

        # 两个底的判定
        ax.text(0.005, 0.705,
                "两个底各自是否成立：", fontsize=9.8, color="#333333",
                va="top", fontweight="bold")
        pb_p = P("PB"); sz_p = P("社融")
        if pb_p is None:
            pb_txt = "沪深300 PB 数据缺失，无法判定"
            pb_col = "#999999"
        elif pb_p < TH_PCT:
            pb_txt = f"沪深300 PB {pct_txt(pb_p)} 分位 → 已到底部区（<33%）"
            pb_col = "#1B7A3F"
        else:
            pb_txt = f"沪深300 PB {pct_txt(pb_p)} 分位 → 未到底部区（≥33%）"
            pb_col = "#999999"

        if vd.get("liq") == "—":
            po_txt = "流动性数据缺失（10Y 收益率），政策底无法判定"
            po_col = "#999999"
        elif sz_p is None or V("PMI") is None:
            po_txt = "社融 / PMI 数据缺失，政策底无法判定"
            po_col = "#999999"
        else:
            lp = pct_txt(vd.get("liq_p"))
            okp = tier in ("double", "policy")
            po_txt = (f"社融 {pct_txt(sz_p)} 分位 + 流动性{vd.get('liq')}"
                      f"（10Y {lp} 分位）+ PMI {V('PMI'):.1f} → "
                      + ("三件套齐备" if okp else "三件套不齐"))
            po_col = "#1B7A3F" if okp else "#999999"
        ax.text(0.020, 0.625, "· 估值底：" + pb_txt, fontsize=9.3,
                color=pb_col, va="top")
        ax.text(0.020, 0.558, "· 政策底：" + po_txt, fontsize=9.3,
                color=po_col, va="top")

        lines_list = vd.get("lines") or []
        trig = vd.get("trigger") or []
        # 行数随数据变化（FDR 背离提示会多一行），步长自适应，避免压到脚注
        blocks = len(lines_list) + (1.22 if trig else 0) + len(trig)
        step = min(0.062, 0.365 / max(1.0, blocks))
        y = 0.460
        for ln in lines_list:
            c = "#C0392B" if ln.startswith("注意") else "#555555"
            ax.text(0.020, y, "· " + ln, fontsize=9.1, color=c, va="top")
            y -= step

        if trig:
            y -= step * 0.16
            ax.text(0.005, y, "结论改变的条件：", fontsize=9.6, color="#333333",
                    va="top", fontweight="bold")
            y -= step * 1.06
            for t in trig:
                ax.text(0.020, y, "→ " + t, fontsize=9.2, color="#1B7A3F",
                        va="top")
                y -= step

        if vd.get("hist_ready"):
            hist_note = (f"历史组合=同月口径（组合样本 {vd.get('hist_start') or '—'} 起，"
                         "10Y 分位）")
        else:
            hist_note = f"历史组合不可比：{vd.get('hist_reason') or '样本不足'}"
        calib = D.get("calib")
        calib_note = ""
        if calib:
            calib_note = (f"；社融反推：{calib['n']} 个重叠月均值 "
                          f"{calib['mean']:,.0f} 亿（{calib['lo']:,.0f}–{calib['hi']:,.0f}）校准")
        ax.text(0.005, 0.020,
                "说明：只做状态判断，不含前瞻收益。" + hist_note +
                "；当前档=各指标最新月拼接（* 当月未满：PB/10Y）" + calib_note,
                fontsize=7.8, color="#999999", va="bottom")

    concl(ax4)

    # ---------- 标题 ----------
    sp_ = P("社融"); pb_ = P("PB")
    vd = D.get("verdict") or {}
    liq, liq_p = D.get("liq") or "—", D.get("liq_p")
    if sp_ is not None and pb_ is not None:
        liq_bit = (f"10Y {pct_txt(liq_p)} 分位（流动性 {liq}）" if liq_p is not None
                   else "流动性 —")
        head = (f"社融 {pct_txt(sp_)} 分位　×　{liq_bit}　×　"
                f"沪深300 PB {pct_txt(pb_)} 分位　→　{vd.get('verdict', '—')}")
    else:
        head = "宏观环境快照"
    fig.text(0.5, 0.972, "宏观环境 · 一页判断", ha="center", fontsize=20,
             fontweight="bold")
    fig.text(0.5, 0.944, head, ha="center", fontsize=12.5,
             color="#B22222", fontweight="bold")
    fig.text(0.5, 0.918,
             "判断框架：政策底（信用紧 + 流动性松 + 景气弱）与估值底（PB < 33%）"
             "各自是否成立　｜　流动性 = 10Y 收益率分位 <50%，期限利差仅作展示"
             "　｜　本面板只做状态判断，不引用任何前瞻收益",
             ha="center", fontsize=9.5, color="#666666")
    if D.get("health"):
        fig.text(0.068, 0.020, "数据状态：" + "；".join(D["health"]),
                 fontsize=7.6, color="#B22222")
    fig.text(0.068, 0.008,
             f"数据：社融（商务部 + Pipeworx 拼接，{min(yoy) if yoy else '—'} ~ "
             f"{max(yoy) if yoy else '—'}）｜M1/M2/PMI/CPI/PPI/社零/出口（东财）｜"
             f"沪深300 PB（乐咕）｜利率（Pipeworx，当日）　"
             f"生成 {datetime.now():%Y-%m-%d %H:%M}",
             fontsize=7.8, color="#999999")

    os.makedirs(OUT, exist_ok=True)
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)
    print(f"\n图已生成 {path}")


# ---------------------------------------------------------------- 输出

def _tw(s):
    """终端显示宽度：全角/宽字符按 2 列算，否则 CJK 表头会错位。"""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1
               for c in str(s))


def _cell(s, width, align="<"):
    s = str(s)
    gap = " " * max(0, width - _tw(s))
    return gap + s if align == ">" else s + gap


def main():
    D = build()
    cur = D["cur"]
    for h in D.get("health") or []:
        print("  ! " + h)

    cols = (("指标", 12, "<"), ("当前值", 10, ">"), ("分位（60期）", 12, ">"),
            ("数据月", 12, ">"), ("样本", 6, ">"))
    sep = "  "
    width = sum(w for _, w, _ in cols) + len(sep) * (len(cols) - 1)

    def row(*cells):
        return sep.join(_cell(c, w, a) for c, (_, w, a) in zip(cells, cols))

    print("=" * width)
    print(row("指标", "当前值", "分位（60期）", "数据月", "样本"))
    print("-" * width)
    now_month = datetime.now().strftime("%Y-%m")
    for k in ("社融", "M1", "M2", "PMI", "CPI", "PPI", "社零", "出口", "工增", "PB"):
        d = cur.get(k, {})
        v, p = d.get("v"), d.get("p")
        mk = d.get("m") or "—"
        if k == "PB" and mk == now_month:
            mk += "*"
        print(row(k,
                  f"{v:+.2f}" if v is not None else "—",
                  pct_txt(p),
                  mk,
                  d.get("n") or 0))
    if D["spread"] is not None:
        lc = D["lc"]
        print(row("期限利差", f"{D['spread']:+.3f}", "—",
                  lc.get("date") or "—", "") +
              f"  (1Y {lc.get('yield_1y_pct')} / 10Y {lc.get('yield_10y_pct')})")
    if D["fdr"].get("fdr007") is not None:
        fp = D["fdr"].get("pct30")
        print(row("FDR007", f"{D['fdr']['fdr007']:+.2f}",
                  f"近30日 {pct_txt(fp)}" if fp is not None else "—",
                  D["fdr"].get("date") or "—", ""))
    lm = D.get("liq_month") or "—"
    if lm == now_month:
        lm += "*"
    print(row("流动性", D["liq"], pct_txt(D["liq_p"]), lm, ""))
    if D.get("calib"):
        c = D["calib"]
        ys = min(D["yoy"]) if D.get("yoy") else "—"
        print(f"注：社融反推用 {c['n']} 个重叠月均值 {c['mean']:,.0f} 亿"
              f"（{c['lo']:,.0f}–{c['hi']:,.0f}）校准；同比自 {ys} 起")
    if cur.get("PB", {}).get("m") == now_month or D.get("liq_month") == now_month:
        print("注：* 当月未满（PB/10Y）")
    fn = f"macro_panel_{datetime.now():%Y%m%d_%H%M}.png"
    draw(D, os.path.join(OUT, fn))


if __name__ == "__main__":
    main()
