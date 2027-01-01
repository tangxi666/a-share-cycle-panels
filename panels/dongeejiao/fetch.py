#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
东阿阿胶（000423.SZ，A 股）· 医药收息规则面板 · 数据抓取层

只抓 A 股相关公开数据（不做港股/其他市场）。全部数据来自公开 HTTP 接口，
仅依赖标准库；每个源写缓存到 panels/dongeejiao/cache/*.json：
  · 缓存未过期（TTL）→ 直接用缓存
  · 过期或强制刷新 → 重新抓取；失败时回退旧缓存并在快照 asof.degraded 标注
  · 环境变量 DONGEEJIAO_REFRESH=1 强制刷新

数据源：
  · 行情：腾讯 qt.gtimg.cn（sz000423，仅 A 股）；同业行情用于行业对比（仅 A 股）
  · A 股主要财务指标：东方财富 RPT_F10_FINANCE_MAINFINADATA
  · 三大报表（年 + 季）：RPT_F10_FINANCE_GINCOME / GCASHFLOW / GBALANCE
  · 主营构成：RPT_F10_FN_MAINOP
  · 分红：RPT_SHAREBONUS_DET（含中期/前三季度分红；对应年度以报告期为准）
  · 一致预期：RPT_WEB_RESPREDICT
  · K 线：腾讯 web.ifzq.gtimg.cn（不复权用于挂单下沿/PE；前复权用于波动率/回撤）
  · 10Y 国债：RPTA_WEB_TREASURYYIELD（近 1 年日频）；CPI：RPT_ECONOMY_CPI（近 200 个月）
  · 公告标题：东方财富 np-anotice-stock（近 5 年窗口）
  · 注：东阿阿胶近 10 年无送转（最近一次送转 FY2003 10 送 2 转 3，2004-06 实施），历史 DPS 与挂单下沿无需送转复权
  · 年度常量披露项（受限资金/对外担保/集采品种/资本化研发等）：见 STATIC_DISCLOSURES
"""

import json
import os
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "cache")
A_CODE = "000423"
A_PREFIX = "sz"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# 同业（A 股中药/OTC 可比公司；仅用于行业地位与股息率对比，不做港股行情）
PEERS = [
    ("000538", "云南白药"), ("600436", "片仔癀"), ("600085", "同仁堂"),
    ("000999", "华润三九"), ("600750", "江中药业"), ("600993", "马应龙"),
    ("002275", "桂林三金"), ("600285", "羚锐制药"),
]

TTL = {
    "quote.json": 6,
    "a_main.json": 12,
    "a_div.json": 12,
    "income.json": 12,
    "cashflow.json": 12,
    "balance.json": 12,
    "mainop.json": 12,
    "consensus.json": 24,
    "kline.json": 6,
    "kline_qfq.json": 6,
    "bond10.json": 12,
    "cpi.json": 72,
    "announcements.json": 12,
    "peers.json": 12,
}

_DEGRADED = []


def _prefix(code):
    return "sh" if str(code).startswith(("6", "9")) else "sz"


# ------------------------------------------------------------------ HTTP / 缓存
def _http(url, params=None, data=None, referer=None, timeout=30, retries=3):
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    body = urllib.parse.urlencode(data).encode("utf-8") if data is not None else None
    headers = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "zh-CN,zh;q=0.9"}
    if referer:
        headers["Referer"] = referer
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:              # noqa: BLE001
            last = e
            if i + 1 < retries:
                time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"请求失败 {url.split('?')[0]}: {type(last).__name__}: {last}")


def _get_json(url, params=None, referer=None, timeout=30):
    return json.loads(_http(url, params=params, referer=referer, timeout=timeout)
                      .decode("utf-8", "ignore"))


def _cached(name, fn):
    path = os.path.join(CACHE_DIR, name)
    now = time.time()
    stale = None
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                obj = json.load(fh)
            stale = obj.get("data")
            fresh = now - float(obj.get("ts", 0)) < TTL.get(name, 12) * 3600
            if fresh and os.environ.get("DONGEEJIAO_REFRESH") != "1":
                return obj["data"]
        except Exception:                   # noqa: BLE001
            stale = None
    try:
        data = fn()
    except Exception as e:                  # noqa: BLE001
        if stale is not None:
            _DEGRADED.append({"source": name, "error": f"{type(e).__name__}: {e}"})
            return stale
        raise
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"ts": now, "data": data}, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)
    return data


def degraded_sources():
    return list(_DEGRADED)


# ------------------------------------------------------------------ 行情（仅 A 股）
def _parse_quote(line):
    body = line.split('="', 1)[1].rsplit('"', 1)[0]
    f = body.split("~")

    def g(i):
        try:
            v = f[i].strip()
            return float(v) if v not in ("", "-") else None
        except Exception:                   # noqa: BLE001
            return None

    return {"name": f[1], "code": f[2], "price": g(3), "prev": g(4),
            "open": g(5), "vol": g(6), "time": f[30], "chg": g(31), "pct": g(32),
            "high": g(33), "low": g(34), "amount_wan": g(37), "turnover": g(38),
            "pe_ttm": g(39), "mktcap_float_yi": g(44), "mktcap_total_yi": g(45), "pb": g(46),
            "shares_total": g(73)}


def fetch_quote():
    raw = _http("https://qt.gtimg.cn/q=" + A_PREFIX + A_CODE, timeout=20).decode("gbk", "ignore")
    for line in raw.strip().splitlines():
        if line.startswith("v_" + A_PREFIX + A_CODE) and "=" in line:
            return {"a": _parse_quote(line)}
    raise RuntimeError("腾讯行情为空：" + A_PREFIX + A_CODE)


# ------------------------------------------------------------------ 主要财务指标
_A_MAIN_COLS = ("SECUCODE,REPORT_DATE,REPORT_TYPE,REPORT_DATE_NAME,NOTICE_DATE,EPSJB,EPSKCJB,BPS,"
                "TOTALOPERATEREVE,PARENTNETPROFIT,KCFJCXSYJLR,TOTALOPERATEREVETZ,PARENTNETPROFITTZ,"
                "KCFJCXSYJLRTZ,ROEJQ,XSMLL,XSJLL,ZCFZL,TOTAL_SHARE,A_FREE_SHARE,INTEREST_DEBT_RATIO,ZZCJLL")


def _fetch_a_main():
    out, page = [], 1
    while True:
        d = _get_json("https://datacenter.eastmoney.com/securities/api/data/v1/get", params={
            "reportName": "RPT_F10_FINANCE_MAINFINADATA", "columns": _A_MAIN_COLS,
            "filter": '(SECUCODE="%s.SZ")' % A_CODE, "pageNumber": str(page), "pageSize": "50",
            "sortColumns": "REPORT_DATE", "sortTypes": "-1", "source": "F10", "client": "PC",
        }, referer="https://emweb.securities.eastmoney.com/")
        res = d.get("result") or {}
        rows = res.get("data") or []
        out.extend(rows)
        if page >= int(res.get("pages") or 1):
            break
        page += 1
    out.sort(key=lambda r: str(r["REPORT_DATE"]), reverse=True)
    return [{
        "date": str(r["REPORT_DATE"])[:10],
        "kind": r.get("REPORT_DATE_NAME"),
        "notice": str(r.get("NOTICE_DATE") or "")[:10] or None,
        "eps": r.get("EPSJB"), "eps_k": r.get("EPSKCJB"), "bps": r.get("BPS"),
        "rev": r.get("TOTALOPERATEREVE"), "np": r.get("PARENTNETPROFIT"),
        "np_ded": r.get("KCFJCXSYJLR"),
        "rev_yoy": r.get("TOTALOPERATEREVETZ"), "np_yoy": r.get("PARENTNETPROFITTZ"),
        "np_ded_yoy": r.get("KCFJCXSYJLRTZ"), "roe": r.get("ROEJQ"),
        "gross_margin": r.get("XSMLL"), "net_margin": r.get("XSJLL"),
        "debt_ratio": r.get("ZCFZL"), "shares": r.get("TOTAL_SHARE"),
        "float_a": r.get("A_FREE_SHARE"), "int_debt_ratio": r.get("INTEREST_DEBT_RATIO"),
        "roa": r.get("ZZCJLL"),
    } for r in out]


def a_main():
    return _cached("a_main.json", _fetch_a_main)


# ------------------------------------------------------------------ 三大报表
def _fetch_statement(report_name):
    rows, page = [], 1
    while True:
        d = _get_json("https://datacenter.eastmoney.com/securities/api/data/v1/get", params={
            "reportName": report_name, "columns": "ALL",
            "filter": '(SECUCODE="%s.SZ")' % A_CODE, "pageNumber": str(page), "pageSize": "200",
            "sortColumns": "REPORT_DATE", "sortTypes": "-1", "source": "F10", "client": "PC",
        }, referer="https://emweb.securities.eastmoney.com/")
        res = d.get("result") or {}
        rows.extend(res.get("data") or [])
        if page >= int(res.get("pages") or 1):
            break
        page += 1
    out = {}
    for r in rows:
        dt = str(r.get("REPORT_DATE") or "")[:10]
        if not dt:
            continue
        rec = {k: v for k, v in r.items() if k not in ("SECUCODE", "SECURITY_CODE", "SECURITY_NAME_ABBR",
                                                        "ORG_CODE", "ORG_TYPE", "REPORT_DATE",
                                                        "REPORT_DATE_NAME", "SECURITY_TYPE_CODE",
                                                        "UPDATE_DATE", "CURRENCY", "REPORT_TYPE")}
        rec["report_type"] = r.get("REPORT_TYPE")
        rec["notice"] = str(r.get("NOTICE_DATE") or "")[:10] or None
        out[dt] = rec
    return out


def statements():
    return {
        "income": _cached("income.json", lambda: _fetch_statement("RPT_F10_FINANCE_GINCOME")),
        "cashflow": _cached("cashflow.json", lambda: _fetch_statement("RPT_F10_FINANCE_GCASHFLOW")),
        "balance": _cached("balance.json", lambda: _fetch_statement("RPT_F10_FINANCE_GBALANCE")),
    }


# ------------------------------------------------------------------ 主营构成
def _fetch_mainop():
    rows, page = [], 1
    while True:
        d = _get_json("https://datacenter.eastmoney.com/securities/api/data/v1/get", params={
            "reportName": "RPT_F10_FN_MAINOP", "columns": "ALL",
            "filter": '(SECUCODE="%s.SZ")' % A_CODE, "pageNumber": str(page), "pageSize": "100",
            "source": "F10", "client": "PC",
        }, referer="https://emweb.securities.eastmoney.com/")
        res = d.get("result") or {}
        rows.extend(res.get("data") or [])
        if page >= int(res.get("pages") or 1):
            break
        page += 1
    out = []
    for r in rows:
        out.append({
            "date": str(r.get("REPORT_DATE") or "")[:10],
            "type": str(r.get("MAINOP_TYPE") or ""),
            "name": r.get("ITEM_NAME") or "",
            "inc": r.get("MAIN_BUSINESS_INCOME"),
            "ratio": r.get("MBI_RATIO"),
            "gross": r.get("GROSS_RPOFIT_RATIO"),
        })
    return out


def mainop():
    return _cached("mainop.json", _fetch_mainop)


# ------------------------------------------------------------------ 分红（含中期/前三季度）
def _fetch_a_div():
    d = _get_json("https://datacenter.eastmoney.com/securities/api/data/v1/get", params={
        "reportName": "RPT_SHAREBONUS_DET", "columns": "ALL",
        "filter": '(SECURITY_CODE="%s")' % A_CODE, "pageNumber": "1", "pageSize": "100",
        "sortColumns": "REPORT_DATE", "sortTypes": "-1", "source": "WEB", "client": "WEB",
    }, referer="https://data.eastmoney.com/")
    rows = (d.get("result") or {}).get("data") or []
    out = []
    for r in rows:
        date = str(r.get("REPORT_DATE") or "")[:10]
        if not date:
            continue
        per10 = r.get("PRETAX_BONUS_RMB")
        out.append({
            "period": date,
            "fy": int(date[:4]),
            "interim": date[5:7] in ("06", "09"),
            "dps": (float(per10) / 10.0) if per10 not in (None, "") else None,
            "plan_notice": str(r.get("PLAN_NOTICE_DATE") or "")[:10] or None,
            "ex_date": str(r.get("EX_DIVIDEND_DATE") or "")[:10] or None,
            "progress": r.get("ASSIGN_PROGRESS"),
            "plan": str(r.get("IMPL_PLAN_PROFILE") or ""),
            "shares": r.get("TOTAL_SHARES"),
        })
    out.sort(key=lambda r: r["period"], reverse=True)
    return out


def a_div():
    return _cached("a_div.json", _fetch_a_div)


# ------------------------------------------------------------------ 一致预期
def _fetch_consensus():
    d = _get_json("https://datacenter-web.eastmoney.com/api/data/v1/get", params={
        "reportName": "RPT_WEB_RESPREDICT", "columns": "ALL",
        "filter": '(SECURITY_CODE="%s")' % A_CODE, "pageNumber": "1", "pageSize": "10",
        "source": "WEB", "client": "WEB",
    }, referer="https://data.eastmoney.com/")
    rows = (d.get("result") or {}).get("data") or []
    if not rows:
        return None
    r = rows[0]
    years, eps = [], {}
    for i in range(1, 5):
        y = r.get(f"YEAR{i}")
        if y:
            years.append({"year": int(y), "mark": r.get(f"YEAR_MARK{i}"), "eps": r.get(f"EPS{i}")})
            eps[int(y)] = r.get(f"EPS{i}")
    return {"orgs": r.get("RATING_ORG_NUM"), "buy": r.get("RATING_BUY_NUM"),
            "add": r.get("RATING_ADD_NUM"), "years": years, "eps": eps,
            "industry": r.get("INDUSTRY_BOARD")}


def consensus():
    return _cached("consensus.json", _fetch_consensus)


# ------------------------------------------------------------------ K 线（腾讯：不复权 + 前复权）
def _tx_kline(symbol, beg, end, fq="", count=640):
    url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get" if fq
           else "https://web.ifzq.gtimg.cn/appstock/app/kline/kline")
    param = f"{symbol},day,{beg},{end},{count}" + (f",{fq}" if fq else "")
    d = _get_json(url, params={"param": param}, timeout=25)
    node = (d.get("data") or {}).get(symbol) or {}
    arr = node.get("qfqday") if fq else node.get("day")
    if not arr:
        # 该时间段无数据（如尚未开盘的当前年份段），由调用方跳过
        return []
    return [[x[0], float(x[2]), float(x[5]) if len(x) > 5 and x[5] not in ("", None) else None]
            for x in arr]


def _fetch_kline(fq=""):
    rows = {}
    end_year = max(time.localtime().tm_year, 2022)
    y = 2015
    while y <= end_year:
        y2 = min(y + 1, end_year)
        for r in _tx_kline(A_PREFIX + A_CODE, f"{y}-01-01", f"{y2}-12-31", fq=fq):
            rows[r[0]] = r
        y += 2
    if not rows:
        raise RuntimeError(f"腾讯K线全空: {A_PREFIX}{A_CODE} {fq}")
    return [rows[k] for k in sorted(rows)]


def kline():
    return _cached("kline.json", lambda: _fetch_kline(""))


def kline_qfq():
    return _cached("kline_qfq.json", lambda: _fetch_kline("qfq"))


# ------------------------------------------------------------------ 利率 / CPI
def _fetch_bond10():
    d = _get_json("https://datacenter.eastmoney.com/api/data/get", params={
        "type": "RPTA_WEB_TREASURYYIELD", "sty": "ALL", "st": "SOLAR_DATE", "sr": "-1",
        "token": "894050c76af8597a853f5b408b759f5d", "p": "1", "ps": "320",
    }, referer="https://data.eastmoney.com/cjsj/zmgzsyl.html")
    return [{"d": str(x["SOLAR_DATE"])[:10], "y10": x.get("EMM00166466"),
             "y2": x.get("EMM00588704")} for x in d["result"]["data"]]


def bond10():
    return _cached("bond10.json", _fetch_bond10)


def _fetch_cpi():
    d = _get_json("https://datacenter-web.eastmoney.com/api/data/v1/get", params={
        "columns": "REPORT_DATE,TIME,NATIONAL_SAME,NATIONAL_SEQUENTIAL",
        "pageNumber": "1", "pageSize": "200", "sortColumns": "REPORT_DATE", "sortTypes": "-1",
        "source": "WEB", "client": "WEB", "reportName": "RPT_ECONOMY_CPI",
    }, referer="https://data.eastmoney.com/cjsj/cpi.html")
    return [{"month": x["TIME"], "yoy": x.get("NATIONAL_SAME")}
            for x in d["result"]["data"]]


def cpi():
    return _cached("cpi.json", _fetch_cpi)


# ------------------------------------------------------------------ 公告（标题/日期，近 5 年）
def _fetch_announcements():
    out, seen = [], set()
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - 5 * 366 * 86400))
    for page in range(1, 26):
        d = _get_json("https://np-anotice-stock.eastmoney.com/api/security/ann", params={
            "sr": "-1", "page_size": "100", "page_index": str(page), "ann_type": "A",
            "client_source": "web", "stock_list": A_CODE, "f_node": "0",
        }, timeout=25)
        lst = (d.get("data") or {}).get("list") or []
        if not lst:
            break
        for it in lst:
            cols = [c.get("column_name") for c in (it.get("columns") or [])]
            dt = str(it.get("notice_date") or "")[:10]
            title = it.get("title") or ""
            key = (dt, title)
            if key in seen:
                continue
            seen.add(key)
            out.append({"d": dt, "t": title, "c": ",".join(x for x in cols if x)})
        if len(lst) < 100 or any(x["d"] and x["d"] <= cutoff for x in out):
            break
    return out


def announcements():
    return _cached("announcements.json", _fetch_announcements)


# ------------------------------------------------------------------ 同业（A 股中药/OTC）
def _peer_ttm_div(code, price_date):
    try:
        d = _get_json("https://datacenter.eastmoney.com/securities/api/data/v1/get", params={
            "reportName": "RPT_SHAREBONUS_DET", "columns": "ALL",
            "filter": '(SECURITY_CODE="%s")' % code, "pageNumber": "1", "pageSize": "12",
            "sortColumns": "REPORT_DATE", "sortTypes": "-1", "source": "WEB", "client": "WEB",
        }, referer="https://data.eastmoney.com/")
        rows = (d.get("result") or {}).get("data") or []
        cut = time.strftime("%Y-%m-%d", time.localtime(time.time() - 365 * 86400))
        out = []
        for r in rows:
            dt = str(r.get("EX_DIVIDEND_DATE") or r.get("PLAN_NOTICE_DATE") or "")[:10]
            per10 = r.get("PRETAX_BONUS_RMB")
            if dt and dt >= cut and dt <= price_date and per10 not in (None, ""):
                out.append(float(per10) / 10.0)
        return round(sum(out), 4), len(out)
    except Exception:                       # noqa: BLE001
        return None, 0


def _fetch_peers():
    codes = [A_CODE] + [c for c, _ in PEERS]
    qs = ",".join(_prefix(c) + c for c in codes)
    raw = _http("https://qt.gtimg.cn/q=" + qs, timeout=20).decode("gbk", "ignore")
    quotes = {}
    for line in raw.strip().splitlines():
        if "=" in line and line.startswith("v_"):
            q = _parse_quote(line)
            quotes[q["code"]] = q
    price_date = None
    for q in quotes.values():
        t = str(q.get("time") or "")
        if len(t) >= 8 and t[:8].isdigit():
            price_date = f"{t[:4]}-{t[4:6]}-{t[6:8]}"
            break
    price_date = price_date or time.strftime("%Y-%m-%d")
    out = []
    for code, nm in [(A_CODE, "东阿阿胶")] + PEERS:
        q = quotes.get(code) or {}
        tdps, n = _peer_ttm_div(code, price_date)
        price = q.get("price")
        out.append({"code": code, "name": nm, "price": price, "pct": q.get("pct"),
                    "mktcap_total_yi": q.get("mktcap_total_yi"),
                    "pe_ttm": q.get("pe_ttm"), "pb": q.get("pb"),
                    "ttm_dps": tdps, "ttm_comp": n,
                    "ttm_yield": round(tdps / price * 100.0, 2) if (tdps and price) else None})
    return out


def peers():
    return _cached("peers.json", _fetch_peers)


# ------------------------------------------------------------------ 年度静态披露项
# 无法从结构化接口稳定取得的年度披露项（取自公司年报/季报/临时公告原文，按年更新）。
# 更新规则：每年年报发布后补一行；缺失年份留空并按缺口处理（不沿用旧值、不编造）。
STATIC_DISCLOSURES = {
    # 研发投入合计（亿元）：年报「研发投入情况」；费用化部分见利润表 RESEARCH_EXPENSE
    "rd_total_yi": {
        "source": "东阿阿胶 2021-2025 年年度报告「研发投入情况」：研发投入金额 2021 年 147,749,402.42 元、2022 年 137,705,813.17 元、2023 年 164,497,366.08 元、2024 年 209,941,773.61 元、2025 年 337,196,812.70 元（+60.61%，占营收 5.03%、较上年 3.41% 提高 1.62pp）",
        "values": {2021: 1.4775, 2022: 1.3771, 2023: 1.6450, 2024: 2.0994, 2025: 3.3720},
        "note": "2025 年费用化 3.1056 亿 + 资本化 0.2664 亿 = 3.3720 亿，与年报披露合计一致；面板以年报披露合计口径计算研发投入/营收与 3 年变动；FY2025 大幅增长主要系研发项目增多、委外投入增加与研发人才引进（年报披露口径）。",
    },
    # 研发投入资本化金额（亿元）：年报「研发投入情况」；利润表「研发费用」为费用化部分
    "rd_capitalized_yi": {
        "source": "东阿阿胶 2021-2025 年年度报告「研发投入情况」：资本化金额 2021 年 0 元、2022 年 0 元、2023 年 4,718,735.13 元、2024 年 25,780,932.31 元、2025 年 26,641,034.48 元",
        "values": {2021: 0.0, 2022: 0.0, 2023: 0.0472, 2024: 0.2578, 2025: 0.2664},
        "note": "资本化率 2021-2025 年：0%、0%、2.87%、12.28%、7.90%；按 14.2 品牌中药/中药 OTC 卡研发只披露、不评分、不触发 0.2-8。",
    },
    # 受限货币资金（亿元）：年报附注「所有权或使用权受到限制的资产」
    "restricted_cash_yi": {
        "source": "东阿阿胶 2021-2025 年年度报告附注：2021 年受限货币资金 204,172,195.97 元（直销企业保证金 0.20 亿 + 诉讼冻结 1.8417 亿）、2022 年 29,199,673.94 元（直销保证金 0.20 亿 + 诉讼冻结 0.0920 亿）、2023 年 28,360,900.22 元（诉讼及保证金）、2024 年 20,000,000.00 元（直销企业保证金）、2025 年 54,554,848.26 元（直销企业保证金 0.20 亿 + 票据保证金 0.3455 亿）",
        "values": {2021: 2.0417, 2022: 0.2920, 2023: 0.2836, 2024: 0.2000, 2025: 0.5455},
        "note": "受限货币资金占总资产比例始终 <2%；2021 年诉讼冻结 1.84 亿为与关海股权纠纷一次性事项（后续年度已解除）；2025 年票据保证金对应银行承兑汇票 0.3455 亿。",
    },
    # 对外担保（对合并范围外主体，亿元）：各年年报「重大担保」均为不适用
    "guarantee_out_yi": {
        "source": "东阿阿胶 2021-2025 年年度报告「重要事项—重大担保」：各报告期均为「不适用/公司报告期无违规对外担保情况」",
        "values": {2021: 0.0, 2022: 0.0, 2023: 0.0, 2024: 0.0, 2025: 0.0},
        "note": "各年末对外担保余额均为 0；0.2-7 对外担保 >30% 净资产不触发。",
    },
    # 对外担保总额（含对并表子公司，亿元）
    "guarantee_total_yi": {
        "source": "东阿阿胶 2021-2025 年年度报告「重要事项—重大担保」：均为不适用（公司报告期不存在重大担保情况）",
        "values": {2021: 0.0, 2022: 0.0, 2023: 0.0, 2024: 0.0, 2025: 0.0},
        "note": "无对外担保，也无对并表子公司的担保余额。",
    },
    # 集采品种：年报全文无「集采/带量采购」相关表述，未披露集采品种收入/占比
    "collection_products": {
        "source": "东阿阿胶 2021-2025 年年度报告全文检索「集采/带量采购」：均无相关披露（阿胶块、复方阿胶浆、桃花姬阿胶糕等核心产品为 OTC/滋补品，主要渠道为零售药店与电商，未纳入药品集采范围）",
        "values": {
            2021: {"product": "年报未披露集采品种（阿胶系列为 OTC/滋补品）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": None, "segment_share_pct": None, "segment_gross_margin_pct": None, "batch": "年报无集采/带量采购相关表述", "gross_margin_disclosed": False, "status": "未披露/不适用", "reprice_cut_pct": None},
            2022: {"product": "年报未披露集采品种（阿胶系列为 OTC/滋补品）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": None, "segment_share_pct": None, "segment_gross_margin_pct": None, "batch": "年报无集采/带量采购相关表述", "gross_margin_disclosed": False, "status": "未披露/不适用", "reprice_cut_pct": None},
            2023: {"product": "年报未披露集采品种（阿胶系列为 OTC/滋补品）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": None, "segment_share_pct": None, "segment_gross_margin_pct": None, "batch": "年报无集采/带量采购相关表述", "gross_margin_disclosed": False, "status": "未披露/不适用", "reprice_cut_pct": None},
            2024: {"product": "年报未披露集采品种（阿胶系列为 OTC/滋补品）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": None, "segment_share_pct": None, "segment_gross_margin_pct": None, "batch": "年报无集采/带量采购相关表述", "gross_margin_disclosed": False, "status": "未披露/不适用", "reprice_cut_pct": None},
            2025: {"product": "年报未披露集采品种（阿胶系列为 OTC/滋补品）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": None, "segment_share_pct": None, "segment_gross_margin_pct": None, "batch": "年报无集采/带量采购相关表述", "gross_margin_disclosed": False, "status": "未披露/不适用", "reprice_cut_pct": None},
        },
        "note": "东阿阿胶以阿胶及系列产品（占营收 92%+）为主，属 OTC/滋补品零售属性，年报未披露任何集采品种收入/占比/批次；按「其他成熟医药」处理，0.2-3 集采顶部陷阱、5.5 第 3 行受集采直接剔除与第 5 行套餐一情景均不触发；若后续中成药集采覆盖复方阿胶浆等品种，年报披露后需重判。",
    },
    # 分红承诺：公司章程（年报未逐字引述比例）；近 3 年实际派息率（归母）约 100%
    "dividend_commit": {
        "source": "东阿阿胶 2025 年年度报告「公司利润分配及资本公积金转增股本情况」：利润分配方案严格按照《公司章程》中现金分红政策执行（是否符合章程规定/股东会决议：是；分红标准和比例明确清晰：是）；年报未逐字引述章程分红比例条款，也无《未来三年股东回报规划》专项公告（价格日前未检索到）；按证监会《上市公司监管指引第 3 号》最低口径 30% 记录",
        "values": {2021: 30.0, 2022: 30.0, 2023: 30.0, 2024: 30.0, 2025: 30.0},
        "cut_years": [],
        "note": "承诺下限按监管最低口径 30% 记录（章程原文比例未在年报逐字披露，按缺口保守处理）；实际执行远高于下限：FY2023-FY2025 派息率（扣非）105.5%/108.1%/106.4%，归母口径均约 100%，累计现金分红（按登记股本口径）约 44.5 亿元。",
    },
    # 控股股东持股比例（%）：各年年报前 10 名股东（华润东阿阿胶有限公司；一致行动人华润医药投资另计）
    "controlling_share_pct": {
        "source": "东阿阿胶 2021-2025 年年度报告「前 10 名股东持股情况」：华润东阿阿胶有限公司（国有法人）持股 151,351,731 股，2021-2022 年 23.14%、2023-2025 年 23.50%；一致行动人华润医药投资有限公司持股由 2021 年 8.86% 增至 2025 年 10.19%（2024-12 起增持计划，2025-05 完成，2026-11 董事长增持）；实际控制人为中国华润有限公司（国务院国资委）",
        "values": {2021: 23.14, 2022: 23.14, 2023: 23.50, 2024: 23.50, 2025: 23.50},
        "note": "控股股东为华润东阿阿胶有限公司，实际控制人为中国华润有限公司（中央国资）；华润系（控股股东 + 一致行动人）合计持股约 33.69%，5 年稳定且略有增持；控股股东报告期内未变更。",
    },
    # 大股东质押比例（%）：控股股东质押股数 ÷ 其持股数（年报前十大股东表）
    "pledge_ratio_pct": {
        "source": "东阿阿胶 2021-2025 年年度报告「前 10 名股东持股情况」：华润东阿阿胶有限公司、华润医药投资有限公司质押/标记或冻结情况均为「不适用 0」",
        "values": {2021: 0.0, 2022: 0.0, 2023: 0.0, 2024: 0.0, 2025: 0.0},
        "note": "华润系股东零质押，5 年均为 0；0.2-4 大股东高质押 + 高分红不触发。",
    },
    # 客户/供应商集中度（%）：各年年报「主要销售客户和主要供应商情况」
    "customer_concentration": {
        "source": "东阿阿胶 2021-2025 年年度报告：前五名客户合计销售占年度销售总额比例 2021 年 22.27%（关联方 2.32%）、2022 年 23.87%（关联方 0）、2023 年 26.81%（关联方 0）、2024 年 29.82%（关联方 0）、2025 年 60.53%（关联方 9.82%，第一大客户占 34.05%）；前五名供应商占年度采购总额比例 25.73%/30.13%/29.19%/30.02%（关联 4.29%）/25.56%（关联 4.13%）",
        "values": {2021: {"top5_pct": 22.27, "top1_pct": None, "supplier_top5_pct": 25.73, "related_pct": 2.32},
                   2022: {"top5_pct": 23.87, "top1_pct": None, "supplier_top5_pct": 30.13, "related_pct": 0.0},
                   2023: {"top5_pct": 26.81, "top1_pct": None, "supplier_top5_pct": 29.19, "related_pct": 0.0},
                   2024: {"top5_pct": 29.82, "top1_pct": None, "supplier_top5_pct": 30.02, "related_pct": 0.0},
                   2025: {"top5_pct": 60.53, "top1_pct": 34.05, "supplier_top5_pct": 25.56, "related_pct": 9.82}},
        "note": "FY2025 前五名客户占比由 29.82% 骤升至 60.53%（第一大客户 34.05%、关联方销售 9.82%），客户集中度明显偏高（年报按客户 1-5 匿名列示，未披露客户身份）；列入定性提示、不评分，后续需跟踪；供应商集中度约三成、关联采购占比约 4%。",
    },
    # 员工持股/限制性股票：期末已授予且未解锁股数 ÷ 总股本
    "esop_pct": {
        "source": "东阿阿胶 2025 年年度报告及公告：第一期限制性股票激励计划首次授予 95.8739 万股（172 人，授予价 35.95 元/股，2025-07-18 上市；股票来源为 2024-01 回购专用账户股份）；预留授予于 2026-03-02 登记完成；2026-10/12 回购注销部分限制性股票（FY2026 事项）",
        "values": {2021: 0.0, 2022: 0.0, 2023: 0.0, 2024: 0.0, 2025: 0.15},
        "note": "2025 年末已授予未解锁限制性股票约 95.87 万股，占总股本 6.4398 亿股约 0.15%；2024 年 1 月回购 151.24 万股（7,587 万）用于股权激励，2025 年授予 95.87 万股、其余仍在回购专户；FY2026 预留授予与回购注销事项待 FY2026 年报后更新。",
    },
    # 送转记录
    "share_split_note": {
        "source": "东阿阿胶 1995-2025 年权益分派实施公告：最近一次送转为 2003 年度 10 送 2 转 3（2004-06-17 实施）；此前 2000 年度 10 转 3、1999 年度 10 转 2、1996/1995 年度送转；2004 年度起至今（FY2025）均无送股/转增",
        "values": {2021: "近 10 年无送转", 2022: "近 10 年无送转", 2023: "近 10 年无送转", 2024: "近 10 年无送转", 2025: "近 10 年无送转"},
        "note": "近 10 年（FY2016-FY2025）无送股/转增；历史 DPS 与挂单下沿无需送转复权（2004 年以前送转不在近 10 年窗口内）；2022-2023 年与 2025-2026 年两次回购注销使总股本由 654,021,537 股降至 639,826,824 股，回购注销不调整历史 DPS。",
    },
    # 送转事件（用于挂单下沿价格复权：只复权送转、不复权分红）
    "split_events": {
        "source": "东阿阿胶 2004 年度起至 2025 年度权益分派实施公告：无送转；最近一次送转为 2003 年度 10 送 2 转 3（2004-06-17 实施）",
        "events": [],
        "note": "近 10 年窗口（2016-12-31 起）内无送转事件，挂单下沿与历史 PE/PB 不需要送转复权。",
    },
    # 特别股息年度（若有）：从可持续股息、DGR、历史股息率序列中剔除
    "special_dividend_years": {
        "source": "东阿阿胶 1996-2025 年各年度利润分配方案：均为常规现金分红（2024 年度起含中期分红，属常规半年度分红），未出现特别股息",
        "values": {},
        "note": "values 以 {年度: 说明} 记录特别股息年度；当前无特别股息。",
    },
    # 并购并表：FY2025 收购内蒙古阿拉善苁蓉集团 80%（非同一控制）+ 同一控制取得东阿阿胶国际(BVI) 100%，均为小额、对经营影响较小
    "ma_deal": {
        "source": "东阿阿胶 2025 年年度报告「合并范围的变更」：本年度通过非同一控制下企业合并收购内蒙古阿拉善苁蓉集团有限责任公司 80% 股权；通过同一控制下企业合并取得东阿阿胶国际(BVI) 有限公司 100% 股权；新设立苏州东阿阿胶健康产业有限公司；年报披露「公司合并对当期经营及业绩影响较小」；现金流量表「取得子公司及其他营业单位支付的现金净额」95,857,132.48 元；商誉由 0.0915 亿元增至 0.1190 亿元（+0.0276 亿）",
        "values": {},
        "note": "FY2025 并购均为小额（合并成本约 0.96 亿、商誉增加仅 0.03 亿），年报明确「对当期经营及业绩影响较小」：营收/总资产年度变动 +8.8%/+2.2%，远低于 30% 阈值，不触发 PE 窗口限制与 0.90 价格折让，不录入 ma_deal.values（引擎按无并表处理）；若未来出现 >30% 变动的并购需补录。",
    },
    # 大额存单 + 定期存款（亿元）：年报附注「其他非流动资产」等
    "deposit_cash_yi": {
        "source": "东阿阿胶 2021-2025 年年度报告附注：大额定期存款（列示于其他非流动资产）2021 年 0 元、2022 年 0 元、2023 年 102,475,000.00 元、2024 年 106,485,753.42 元、2025 年 0 元（2025 年到期收回，现金流量表注「收到理财产品赎回及到期大额存单增加」）；另有银行理财（委托理财）计入交易性金融资产：2025 年末余额约 38 亿元（低风险 9.9 亿 + 中低风险 28.1 亿）",
        "values": {2021: 0.0, 2022: 0.0, 2023: 1.0248, 2024: 1.0649, 2025: 0.0},
        "note": "大额定期存款金额较小；类现金资产主体为货币资金 + 交易性金融资产（银行理财/结构性存款，2025 年末 38.15 亿）；有息负债仅租赁负债约 0.39 亿，净现金充裕。",
    },
}

def _align_qfq(kline, qfq):
    """前复权 K 线补齐最后一个交易日：腾讯前复权接口偶发滞后一日，缺失时用不复权收盘价按最后共同日的
    qfq/raw 比例折算补上，保证波动率、回撤、52 周高低点包含最新收盘价。"""
    if not kline or not qfq:
        return qfq
    raw_map = {r[0]: r[1] for r in kline if r and r[1] is not None}
    last_d, last_q = qfq[-1][0], qfq[-1][1]
    if last_q is None or not raw_map.get(last_d):
        return qfq
    fac = last_q / raw_map[last_d]
    out = list(qfq)
    for r in kline:
        if r[0] > last_d and r[1] is not None:
            out.append([r[0], round(r[1] * fac, 2), r[2] if len(r) > 2 else None])
    return out


def load_all():
    _DEGRADED.clear()
    st = statements()
    _kl = kline()
    return {
        "quote": _cached("quote.json", fetch_quote),
        "a_main": a_main(),
        "income": st["income"],
        "cashflow": st["cashflow"],
        "balance": st["balance"],
        "mainop": mainop(),
        "a_div": a_div(),
        "consensus": consensus(),
        "kline": _kl,
        "kline_qfq": _align_qfq(_kl, kline_qfq()),
        "bond10": bond10(),
        "cpi": cpi(),
        "announcements": announcements(),
        "peers": peers(),
    }
