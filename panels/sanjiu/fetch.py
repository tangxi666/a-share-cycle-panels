#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
华润三九（000999.SZ，A 股）· 医药收息规则面板 · 数据抓取层

只抓 A 股相关公开数据（不做港股/其他市场）。全部数据来自公开 HTTP 接口，
仅依赖标准库；每个源写缓存到 panels/sanjiu/cache/*.json：
  · 缓存未过期（TTL）→ 直接用缓存
  · 过期或强制刷新 → 重新抓取；失败时回退旧缓存并在快照 asof.degraded 标注
  · 环境变量 SANJIU_REFRESH=1 强制刷新

数据源：
  · 行情：腾讯 qt.gtimg.cn（sz000999，仅 A 股）；同业行情用于行业对比（仅 A 股）
  · A 股主要财务指标：东方财富 RPT_F10_FINANCE_MAINFINADATA
  · 三大报表（年 + 季）：RPT_F10_FINANCE_GINCOME / GCASHFLOW / GBALANCE
  · 主营构成：RPT_F10_FN_MAINOP
  · 分红：RPT_SHAREBONUS_DET（含中期/前三季度分红；对应年度以报告期为准）
  · 一致预期：RPT_WEB_RESPREDICT
  · K 线：腾讯 web.ifzq.gtimg.cn（不复权用于挂单下沿/PE；前复权用于波动率/回撤）
  · 10Y 国债：RPTA_WEB_TREASURYYIELD（近 1 年日频）；CPI：RPT_ECONOMY_CPI（近 200 个月）
  · 公告标题：东方财富 np-anotice-stock（近 5 年窗口）
  · 年度常量披露项（受限资金/对外担保/集采品种/资本化研发等）：见 STATIC_DISCLOSURES
"""

import json
import os
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "cache")
A_CODE = "000999"
A_PREFIX = "sz"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# 同业（A 股中药/OTC 可比公司；仅用于行业地位与股息率对比，不做港股行情）
PEERS = [
    ("000538", "云南白药"), ("600436", "片仔癀"), ("600085", "同仁堂"),
    ("600285", "羚锐制药"), ("600750", "江中药业"), ("600993", "马应龙"),
    ("000423", "东阿阿胶"), ("002275", "桂林三金"),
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
            if fresh and os.environ.get("SANJIU_REFRESH") != "1":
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
        raise RuntimeError(f"腾讯K线为空: {symbol} {beg}~{end} {fq}")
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
    for code, nm in [(A_CODE, "华润三九")] + PEERS:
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
        "source": "华润三九 2021–2025 年年度报告「研发投入情况」：研发投入金额 2021 年 6.3128 亿、2022 年 7.3638 亿、2023 年 8.8895 亿、2024 年 9.5298 亿、2025 年 17.3351 亿",
        "values": {2021: 6.3128, 2022: 7.3638, 2023: 8.8895, 2024: 9.5298, 2025: 17.3351},
        "note": "2025 年费用化 12.6807 亿 + 资本化 4.6931 亿 = 17.3738 亿，与年报披露合计 17.3351 亿尾差 0.039 亿；面板以年报披露合计口径计算研发投入/营收与 3 年变动，资本化率用资本化/合计=27.07%。",
    },
    # 研发投入资本化金额（亿元）：年报「研发投入情况」；利润表「研发费用」为费用化部分
    "rd_capitalized_yi": {
        "source": "华润三九 2021–2025 年年度报告「研发投入情况」：资本化金额 2021 年 0.9186 亿、2022 年 1.6456 亿、2023 年 1.7445 亿、2024 年 1.5123 亿、2025 年 4.6931 亿",
        "values": {2021: 0.9186, 2022: 1.6456, 2023: 1.7445, 2024: 1.5123, 2025: 4.6931},
        "note": "2025 年研发总投入 17.335 亿元（费用化 12.681 + 资本化 4.693），资本化率 27.07%；2024 年 15.87%、2023 年 19.62%。2025 年上升主要因并购天士力并表（研发型子公司）及自研投入增加，按 0.2-8 规则属「并入研发型子公司」情形，只披露、不按削减研发处理。",
    },
    # 受限货币资金（亿元）：年报「资产权利受限情况」
    "restricted_cash_yi": {
        "source": "华润三九 2025 年年度报告「截至报告期末的资产权利受限情况」：货币资金 1.4714 亿元（保证金、专用维修基金、工会经费、受限共管账户、担保及诉前保全冻结）；2024 年 1.5566 亿元",
        "values": {2024: 1.5566, 2025: 1.4714},
        "note": "受限资金占货币资金 3.2%（2025）；2023 年及以前未逐年录入，按 0 处理并在缺口说明。",
    },
    # 对外担保（对合并范围外主体，亿元）：2025 年报「重大担保」A4=0
    "guarantee_out_yi": {
        "source": "华润三九 2025 年年度报告「公司及其子公司对外担保情况（不包括对子公司的担保）」：报告期末实际对外担保余额 0 元",
        "values": {2025: 0.0},
        "note": "对外担保（并表范围外）为 0；担保余额全部为对并表子/孙公司担保，按 0.2-7 不计入分子。",
    },
    # 对外担保总额（含对并表子公司，亿元）：2025 年报「重大担保」
    "guarantee_total_yi": {
        "source": "华润三九 2025 年年度报告「重大担保」：报告期末实际担保余额合计 24,697.3 万元（均为对并表子公司/孙公司），占净资产 1.11%",
        "values": {2025: 2.46973},
        "note": "担保总额 2.47 亿元，全部为对并表子公司/孙公司担保；其中为资产负债率 >70% 对象担保 1,015.41 万元；无违规对外担保。",
    },
    # 集采品种：年报未单独披露集采品种收入与毛利率，只有分部与投资者关系口径
    "collection_products": {
        "source": "华润三九 2025 年年度报告分部数据 + 2026-04-13 投资者关系活动记录表 + 2024-05-11 投资者关系活动记录表",
        "values": {
            2025: {
                "product": "处方药（含天士力创新中药、昆药三七/精品国药）及中药配方颗粒/饮片",
                "revenue_yi": None,
                "share_pct": None,
                "segment_revenue_yi": 120.94,
                "segment_share_pct": 38.27,
                "segment_gross_margin_pct": 58.81,
                "batch": "主要处方药品种已基本纳入国家/省级集采；配方颗粒山东十五省联采平均降价约 40%；饮片品种全面中选全国集采；部分配方颗粒市场尚未完成集采",
                "gross_margin_disclosed": False,
                "status": "已中选并执行（非失标）",
                "reprice_cut_pct": 40.0,
            },
        },
        "note": "年报未单独披露集采品种收入、占比、毛利率与院内收入；按 prompt「数据不可得」口径填未披露，不计算集采收入占比，按「其他成熟医药」处理，A/B 情景只作定性、不算覆盖倍数、不据此降档。处方药收入 120.94 亿元、占营收 38.27%，作为集采收入占比的上限参考；CHC 核心 OTC 品种不在集采范围。",
    },
    # 分红承诺：公司章程「最近三年现金累计分红不少于最近三年年均可分配利润的 60%」
    "dividend_commit": {
        "source": "华润三九《公司章程》（2023-05、2024-09、2025-12 修订）第一百七十一条：最近三年以现金方式累计分配的利润不少于最近三年实现的年均可分配利润的 60%",
        "values": {2023: 60.0, 2024: 60.0, 2025: 60.0, 2026: 60.0},
        "cut_years": [],
        "note": "2023、2024、2025 三版章程下限均为 60%，未下调；2023–2025 年实际累计现金分红 49.08 亿元，占三年年均归母净利润 152.72%（公司年报口径）。另按成熟期/成长期现金分红比例指引 20%–80% 执行，实际年度分红率约 50%–55%。",
    },
    # 控股股东持股比例（%）：2025 年报前 10 名股东
    "controlling_share_pct": {
        "source": "华润三九 2025 年年度报告「前 10 名股东持股情况」：华润医药控股有限公司持股 63.22%（2024 年 63.02%）",
        "values": {2024: 63.02, 2025: 63.22},
        "note": "控股股东为华润医药控股有限公司，实际控制人为中国华润有限公司；2025 年持股比例因回购注销限制性股票小幅上升。",
    },
    # 大股东质押比例（%）：2025 年报前十大股东「质押、标记或冻结」均为 0
    "pledge_ratio_pct": {
        "source": "华润三九 2025 年年度报告「前 10 名股东持股情况」：前十大股东质押、标记或冻结数量均为 0",
        "values": {2024: 0.0, 2025: 0.0},
        "note": "控股股东及前十大股东质押比例 0%，无平仓风险；中登公司逐笔质押明细未接入，按年报披露列示。",
    },
    # 客户/供应商集中度（%）：2025 年报
    "customer_concentration": {
        "source": "华润三九 2025 年年度报告「主要销售客户和主要供应商情况」：前五大客户 13.08%（第一大 5.13%，关联方销售 1.79%）；前五大供应商 4.93%（关联方采购 0.82%）",
        "values": {2025: {"top5_pct": 13.08, "top1_pct": 5.13, "supplier_top5_pct": 4.93, "related_pct": 1.79}},
        "note": "客户集中度低（前五 13.08%，第一大 5.13%）；关联方销售 1.79%（华润湖南医药）；供应商集中度低（前五 4.93%）。",
    },
    # 员工持股/限制性股票：2025 年末已授予且未解锁 0 股
    "esop_pct": {
        "source": "华润三九 2025 年年度报告「股权激励计划」：2021 年限制性股票激励计划第三个解锁期条件未成就，2025-09 及 2025-11 回购注销后，期末已授予且尚未解锁 0 股",
        "values": {2025: 0.0},
        "note": "2021 年限制性股票激励计划已全部回购注销/解锁完毕，期末无剩余限制性股票；无员工持股计划、无可转债。",
    },
    # 送转记录
    "share_split_note": {
        "source": "华润三九 2023 年度、2024 年度权益分派实施公告：每 10 股转增 3 股（分别于 2024-06-14、2025-06-06 实施）",
        "values": {2025: "2023 年度、2024 年度连续两次每 10 股转增 3 股（2024-06-14、2025-06-06 实施）；2025 年度不送转"},
        "note": "2022 年及以前 DPS 按 1.69 倍、2024 年 DPS 按 1.30 倍复权至当前股本；历史股息率序列用当时实际 DPS 与当时股价，天然可比；总量分红、派息率不受送转影响。",
    },
    # 送转事件（用于挂单下沿价格复权：只复权送转、不复权分红）
    "split_events": {
        "source": "华润三九 2023、2024 年度权益分派实施公告：每 10 股转增 3 股，除权除息日 2024-06-14、2025-06-06",
        "events": [
            {"ex_date": "2024-06-14", "factor": 1.3, "desc": "2023 年度 10 转 3"},
            {"ex_date": "2025-06-06", "factor": 1.3, "desc": "2024 年度 10 转 3"},
        ],
        "note": "历史价格按「当前股本 ÷ 当时股本」折算（除以累计送转因子），仅用于挂单下沿；分红除息不调价，避免把派息造成的价格下降当成更低买点。",
    },
    # 特别股息年度（若有）：从可持续股息、DGR、历史股息率序列中剔除；
    # 结构化接口无「是否特别股息」字段，先按分红方案文本含「特别」自动识别，再以本清单兜底补录。
    "special_dividend_years": {
        "source": "华润三九 2008–2026 年各年度利润分配方案：均为常规现金分红（中期/前三季度分红并入所属年度），未出现特别股息",
        "values": {},
        "note": "values 以 {年度: 说明} 记录特别股息年度；某年含无法拆分的特别股息时，该年从近 10 年股息率中位数样本中剔除并注明。",
    },
    # 并购并表（2023 昆药、2025 天士力）：收入/净利润均为「自购买日至当年 12-31」的并表期间口径
    "ma_deal": {
        "source": "华润三九 2023 年年度报告「非同一控制下企业合并」：2023-01-19 取得昆药集团控制权，自购买日至 2023-12-31 昆药营业收入 71.41 亿元、净利润 4.252 亿元、商誉 11.29 亿元；2025 年年度报告：2025-03-27 取得天士力 28% 股权并取得控制权，自购买日至 2025-12-31 天士力营业收入 61.82 亿元、净利润 7.356 亿元、净现金流入 14.25 亿元，合并成本 59.90 亿元、商誉 19.39 亿元",
        "values": {
            2023: {
                "target": "昆药集团股份有限公司",
                "stake_pct": 28.01,
                "control_ratio_pct": 100.0,
                "consolidation_date": "2023-01-19",
                "goodwill_yi": 11.29,
                "consol_rev_yi": 71.41,
                "consol_np_yi": 4.252,
                "months_consolidated": 11,
                "parent_share_pct": 28.01,
                "parent_np_contrib_est_yi": 0.94,
                "parent_ded_contrib_est_yi": 0.94,
                "note": "2022-12-30 完成 28% 股份过户，2023-01-19 董监事会改组后取得控制权、100% 并表；自购买日至 2023-12-31 昆药营业收入 71.41 亿元、净利润 4.252 亿元（约 11 个月，全年营收 77.03 亿元）；归母贡献按昆药归母净利 3.351 亿元 × 28.01% ≈ 0.94 亿元估算（4.252 亿元含昆药自身少数股东损益，误差约 ±0.1 亿元）；商誉 11.29 亿元按 100% 计入。",
            },
            2025: {
                "target": "天士力医药集团股份有限公司",
                "stake_pct": 28.0,
                "control_ratio_pct": 100.0,
                "consolidation_date": "2025-03-27",
                "goodwill_yi": 19.39,
                "consol_rev_yi": 61.82,
                "consol_np_yi": 7.356,
                "months_consolidated": 9,
                "parent_share_pct": 28.0,
                "parent_np_contrib_est_yi": 2.06,
                "parent_ded_contrib_est_yi": 2.06,
                "note": "28% 持股但取得控制权、100% 并表；自购买日至 2025-12-31（9 个月）天士力营业收入 61.82 亿元、净利润 7.356 亿元；归母贡献按 28%×净利润 ≈ 2.06 亿元估算（未单独披露 9 个月归母扣非，且 7.356 亿元为天士力合并净利润、未扣其自身少数股东损益，误差约 ±0.2 亿元）；商誉 19.39 亿元按 100% 计入。",
            },
        },
        "note": "并购并表按年录入：FY2023 昆药（2023-01-19 并表，价格折让至 2026-01-18）、FY2025 天士力（2025-03-27 并表，价格折让至 2028-03-26）；按 9.0 第 3 项，扣非 PE 中枢只用并表完成后、首个含完整季度并表利润的报告期之后的月度样本，并表完成后 3 年内可建仓价乘 0.90、满 3 年恢复 1.00。",
    },
}

def load_all():
    _DEGRADED.clear()
    st = statements()
    return {
        "quote": _cached("quote.json", fetch_quote),
        "a_main": a_main(),
        "income": st["income"],
        "cashflow": st["cashflow"],
        "balance": st["balance"],
        "mainop": mainop(),
        "a_div": a_div(),
        "consensus": consensus(),
        "kline": kline(),
        "kline_qfq": kline_qfq(),
        "bond10": bond10(),
        "cpi": cpi(),
        "announcements": announcements(),
        "peers": peers(),
    }
