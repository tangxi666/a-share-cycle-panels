#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
丽珠集团（000513.SZ，A 股）· 医药收息规则面板 · 数据抓取层

只抓 A 股相关公开数据（不做港股/其他市场）。全部数据来自公开 HTTP 接口，
仅依赖标准库；每个源写缓存到 panels/lirui/cache/*.json：
  · 缓存未过期（TTL）→ 直接用缓存
  · 过期或强制刷新 → 重新抓取；失败时回退旧缓存并在快照 asof.degraded 标注
  · 环境变量 LIRUI_REFRESH=1 强制刷新

数据源：
  · 行情：腾讯 qt.gtimg.cn（sz000513，仅 A 股）；同业行情用于行业对比（仅 A 股）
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
A_CODE = "000513"
A_PREFIX = "sz"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# 同业（A 股化学制药/仿制药/原料药可比公司；仅用于行业地位与股息率对比，不做港股行情）
PEERS = [
    ("002422", "科伦药业"), ("000963", "华东医药"), ("000739", "普洛药业"),
    ("002020", "京新药业"), ("002294", "信立泰"), ("000756", "新华制药"),
    ("600521", "华海药业"), ("600380", "健康元"),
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
            if fresh and os.environ.get("LIRUI_REFRESH") != "1":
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
    failed = []
    today = time.strftime("%Y-%m-%d")
    end_year = max(time.localtime().tm_year, 2022)
    recent_cut = "%d-01-01" % (int(today[:4]) - 2)
    y = 2015
    while y <= end_year:
        y2 = min(y + 1, end_year)
        beg, end = f"{y}-01-01", f"{y2}-12-31"
        if beg >= today:
            break
        if end > today:
            end = today
        try:
            for r in _tx_kline(A_PREFIX + A_CODE, beg, end, fq=fq):
                rows[r[0]] = r
        except RuntimeError:                # noqa: BLE001
            if end >= recent_cut:
                failed.append("%s~%s" % (beg, end))
        y += 2
    if failed:
        # 近 2 年分段失败按整源失败处理：交给 _cached 回退旧缓存并标记 degraded，避免「新数据静默缺失」
        raise RuntimeError("K线近端分段抓取失败（%s），避免使用不完整K线" % "、".join(failed))
    if not rows:
        raise RuntimeError("K线为空")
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
    for code, nm in [(A_CODE, "丽珠集团")] + PEERS:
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
    # 研发投入合计（亿元）：年报「研发投入情况」披露的研发投入金额（费用化+资本化，年报口径）
    "rd_total_yi": {
        "source": "丽珠集团 2021–2025 年年度报告「研发投入」：研发投入金额 2021 年 15.2326 亿、2022 年 14.0127 亿、2023 年 12.3511 亿、2024 年 10.4433 亿、2025 年 10.5627 亿；占营收 12.63%、11.10%、9.94%、8.84%、8.79%",
        "values": {2021: 15.2326, 2022: 14.0127, 2023: 12.3511, 2024: 10.4433, 2025: 10.5627},
        "note": "研发投入金额取年报「研发投入情况」表披露值；2025 年费用化 9.3795 亿（利润表研发费用）+ 资本化 1.4438 亿 = 10.8232 亿，与年报披露 10.5627 亿存在 0.2605 亿尾差（2024 年尾差 0.2567 亿），年报未说明差异原因；面板以年报披露研发投入金额为主判定 0.2-8，资本化率取年报披露值（2025 年 13.67%、2024 年 3.51%、2023 年 14.52%、2022 年 7.28%、2021 年 24.79%）。",
    },
    # 研发投入资本化金额（亿元）：年报「研发投入情况」披露的资本化金额
    "rd_capitalized_yi": {
        "source": "丽珠集团 2021–2025 年年度报告「研发投入」：研发投入资本化的金额 2021 年 3.7755 亿、2022 年 1.0203 亿、2023 年 1.7938 亿、2024 年 0.3665 亿、2025 年 1.4438 亿",
        "values": {2021: 3.7755, 2022: 1.0203, 2023: 1.7938, 2024: 0.3665, 2025: 1.4438},
        "note": "资本化率 2021–2025 年：24.79%、7.28%、14.52%、3.51%、13.67%；2025 年较 2022 年上升 6.39 个百分点，同期研发总投入由 14.0127 亿元降至 10.5627 亿元（−24.6%）。",
    },
    # 受限货币资金（亿元）：年报「所有权或使用权受到限制的资产」/「使用受限的货币资金明细」
    "restricted_cash_yi": {
        "source": "丽珠集团 2021–2025 年年度报告附注「使用受限的货币资金明细」：2021 年保函等业务保证金 109.38 万元、2022 年 94.69 万元、2023 年 496.60 万元、2024 年 933.03 万元、2025 年 186,501.95 万元（股权收购及保函等业务保证金，主要为越南 IMP 要约收购保证金）",
        "values": {2021: 0.0109, 2022: 0.0009, 2023: 0.0050, 2024: 0.0933, 2025: 18.6502},
        "note": "2025 年末受限货币资金 18.65 亿元（较 2024 年末 0.09 亿元大幅增加，系股权收购及保函等业务保证金）；2025 年末货币资金 93.05 亿元，剔除受限后 74.40 亿元，与现金流量表期末现金及现金等价物 74.40 亿元一致；另应收票据 1.41 亿元质押（票据池）。",
    },
    # 对外担保（对合并范围外主体，亿元）：各年年报「担保情况」中对外担保（不含对子公司）均为 0
    "guarantee_out_yi": {
        "source": "丽珠集团 2021–2025 年年度报告「重要事项—担保情况」：报告期内对外担保（不包括对子公司的担保）发生额及余额均为 0；担保均为对合并报表范围内子公司的担保",
        "values": {2021: 0.0, 2022: 0.0, 2023: 0.0, 2024: 0.0, 2025: 0.0},
        "note": "对合并范围外主体担保余额为 0；0.2-7 对外担保 >30% 净资产不触发。",
    },
    # 担保总额（含对并表子公司，亿元）：年报「公司担保总额（A4+B4+C4）」
    "guarantee_total_yi": {
        "source": "丽珠集团 2021–2025 年年度报告「重要事项—担保情况」：报告期末实际担保余额合计 2021 年 15.8657 亿、2022 年 23.0249 亿、2023 年 26.6435 亿、2024 年 22.7302 亿、2025 年 16.2150 亿；全部为对子公司担保",
        "values": {2021: 15.8657, 2022: 23.0249, 2023: 26.6435, 2024: 22.7302, 2025: 16.2150},
        "note": "2025 年末担保总额 16.2150 亿元、占净资产 11.68%，全部为对合并范围内子公司担保（含对丽珠单抗 8.49 亿元，其他股东已提供反担保）；对合并范围外主体担保为 0。",
    },
    # 集采品种：年报未单独披露集采品种收入与占比（按「未披露」处理，不做估算）
    "collection_products": {
        "source": "丽珠集团 2021–2025 年年度报告「主营业务分析」「主要药（产）品基本情况」及 2026 年半年度报告：年报仅按化学制剂/原料药和中间体/中药制剂/诊断试剂及设备/生物制品披露分部收入，未单独披露集采品种收入、集采品种毛利率与批次；2026 年半年报披露艾普拉唑钠系列、注射用尿促性素受医保谈判降价影响，注射用亮丙瑞林微球广东联盟地区降价，马来酸氟伏沙明片自 2026 年起执行第十一批国家集采",
        "values": {
            2021: {"product": "艾普拉唑系列、亮丙瑞林微球、尿促性素等（年报未单独披露集采品种）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": None, "segment_share_pct": None, "segment_gross_margin_pct": None, "batch": "年报未披露集采品种与批次", "gross_margin_disclosed": False, "status": "未披露", "reprice_cut_pct": None},
            2022: {"product": "艾普拉唑系列、亮丙瑞林微球、尿促性素等（年报未单独披露集采品种）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": None, "segment_share_pct": None, "segment_gross_margin_pct": None, "batch": "年报未披露集采品种与批次", "gross_margin_disclosed": False, "status": "未披露", "reprice_cut_pct": None},
            2023: {"product": "艾普拉唑系列、亮丙瑞林微球、尿促性素等（年报未单独披露集采品种）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": None, "segment_share_pct": None, "segment_gross_margin_pct": None, "batch": "年报未披露集采品种与批次", "gross_margin_disclosed": False, "status": "未披露", "reprice_cut_pct": None},
            2024: {"product": "艾普拉唑系列、亮丙瑞林微球、尿促性素等（年报未单独披露集采品种）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": None, "segment_share_pct": None, "segment_gross_margin_pct": None, "batch": "年报未披露集采品种与批次", "gross_margin_disclosed": False, "status": "未披露", "reprice_cut_pct": None},
            2025: {"product": "艾普拉唑钠系列、注射用亮丙瑞林微球、注射用尿促性素、马来酸氟伏沙明片等（年报未单独披露集采品种收入）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": None, "segment_share_pct": None, "segment_gross_margin_pct": None, "batch": "年报未单独披露集采批次与品种收入", "gross_margin_disclosed": False, "status": "未披露（年报未单独披露集采品种收入）", "reprice_cut_pct": None},
        },
        "note": "年报未单独披露集采品种收入、集采品种毛利率与集采协议期限；2026 年半年报化学制剂收入 24.42 亿元、同比 −25.33%，公司说明主要受艾普拉唑钠系列、注射用尿促性素医保谈判降价，注射用亮丙瑞林微球广东联盟降价，马来酸氟伏沙明片第十一批国家集采影响；按第十三章口径，集采收入占比填「未披露」，5.5 归入「其他成熟医药」并注明偏乐观；集采品种 A/B/C1 只作定性、不算覆盖倍数、不据此降档。",
    },
    # 分红承诺：公司章程 + 2026-2028 年股东回报规划
    "dividend_commit": {
        "source": "丽珠集团《公司章程》（2026-03 修订）第二百一十九条：最近三年以现金方式累计分配的利润不少于最近三年实现的年均可分配利润的 30%；成熟期无重大资金支出安排时现金分红占本次利润分配最低 80%。《未来三年（2026-2028 年）股东回报规划》（2026-10-24 董事会、2026-11-13 临时股东会通过）：每年度现金分红总额（含年度、中期及特殊分红，回购视同）原则上不少于当年度可分配利润的 90%，且每年派发现金红利合计不低于人民币 20 亿元（含税），不足 20 亿元由累计未分配利润补足",
        "values": {2021: 30.0, 2022: 30.0, 2023: 30.0, 2024: 30.0, 2025: 30.0, 2026: 90.0},
        "cut_years": [],
        "note": "2021–2025 年适用章程下限（三年累计 ≥30% 年均可分配利润；2025 年实际现金分红 12.70 亿元，占归母 62.8%、扣非 63.2%，并另以回购 5.80 亿元视同分红）；2026 年起新规划承诺每年现金分红（含回购视同）≥当年可分配利润 90% 且 ≥20 亿元，承诺大幅上调、无下调记录；2026 年已实施半年度 1.02 元/股（9.06 亿元）+ 三季度 1.239 元/股（11.00 亿元），合计 20.06 亿元，已超过 20 亿元下限。",
    },
    # 控股股东持股比例（%）：各年年报前 10 名股东（健康元直接持股，占总股本）
    "controlling_share_pct": {
        "source": "丽珠集团 2021–2025 年年度报告「前 10 名股东持股情况」：健康元药业集团股份有限公司直接持有 A 股 221,376,789 股，2021 年 23.60%、2022 年 23.66%、2023 年 23.96%、2024 年 24.29%、2025 年 24.93%（回购注销后持股比例被动上升）；实际控制人朱保国；与一致行动人（保科力、海滨制药、天诚实业）合计 47.18%（2025 年末）",
        "values": {2021: 23.60, 2022: 23.66, 2023: 23.96, 2024: 24.29, 2025: 24.93},
        "note": "控股股东为健康元（600380.SH），直接持股 24.93%；一致行动人合计 47.18%（含天诚实业 H 股 163,364,672 股、保科力 17,306,329 股、海滨制药 16,830,835 股）。",
    },
    # 大股东质押比例（%）：控股股东健康元直接持股无质押；保科力所持 17,306,329 股自 2004 年起质押并冻结（质押给健康元）
    "pledge_ratio_pct": {
        "source": "丽珠集团 2021–2025 年年度报告「前 10 名股东持股情况」：控股股东健康元药业集团股份有限公司所持 221,376,789 股均无质押/冻结；一致行动人广州市保科力贸易公司（原广州市保科力贸易公司）所持 17,306,329 股 A 股（占总股本 1.95%）为「质押并冻结」，系 2004 年股权转让时质押给健康元的历史遗留（质押股份占健康元一致行动人合计持股 4.13%）",
        "values": {2021: 0.0, 2022: 0.0, 2023: 0.0, 2024: 0.0, 2025: 0.0},
        "note": "控股股东健康元本身无质押；若按控股股东及一致行动人合并口径，质押比例 17,306,329 / 418,878,625 = 4.13%，仍远低于 50%；无新增质押公告（近 5 年公告标题无质押/平仓记录）；平仓线未披露。",
    },
    # 客户/供应商集中度（%）：各年年报「主要销售客户和主要供应商情况」
    "customer_concentration": {
        "source": "丽珠集团 2021–2025 年年度报告「主要销售客户和主要供应商情况」：前五名客户占比 2021 年 8.78%、2022 年 8.77%、2023 年 8.19%、2024 年 8.10%、2025 年 8.48%（第一大客户 2.20%、1.97%、2.02%、1.87%、2.03%）；前五名供应商占比 29.10%、26.36%、26.06%、32.15%、30.64%；前五名供应商关联方采购占比 7.74%、7.31%、8.68%、10.19%、12.38%；客户关联方销售均为 0",
        "values": {2021: {"top5_pct": 8.78, "top1_pct": 2.20, "supplier_top5_pct": 29.10, "related_pct": 0.0, "supplier_related_pct": 7.74},
                   2022: {"top5_pct": 8.77, "top1_pct": 1.97, "supplier_top5_pct": 26.36, "related_pct": 0.0, "supplier_related_pct": 7.31},
                   2023: {"top5_pct": 8.19, "top1_pct": 2.02, "supplier_top5_pct": 26.06, "related_pct": 0.0, "supplier_related_pct": 8.68},
                   2024: {"top5_pct": 8.10, "top1_pct": 1.87, "supplier_top5_pct": 32.15, "related_pct": 0.0, "supplier_related_pct": 10.19},
                   2025: {"top5_pct": 8.48, "top1_pct": 2.03, "supplier_top5_pct": 30.64, "related_pct": 0.0, "supplier_related_pct": 12.38}},
        "note": "客户集中度低（前五名 8.5%、第一大 2.0%）；供应商集中度约 30%，其中前五名供应商含关联方采购 12.38%（主要为向控股股东健康元之子焦作健康元采购原料药，按市场价协商），金额 2.24 亿元、占采购 10.19% 左右（2024 年口径），属持续性关联采购，未构成一票否决；年报未披露关联采购定价公允性量化分析。",
    },
    # 员工持股/持股计划：期末有效持股计划合计持股 ÷ 总股本
    "esop_pct": {
        "source": "丽珠集团 2021–2025 年年度报告「中长期事业合伙人持股计划 / 员工持股计划」：第一期持股计划 2021-05-26 以集中竞价购入 2,348,960 股（约占当时总股本 0.25%，锁定期 2021-05-27 至 2024-05-26）；第二期 2,057,711 股、第三期 2,077,100 股；2025 年末有效持股计划合计 4,134,811 股，占总股本 0.47%",
        "values": {2021: 0.25, 2022: 0.25, 2023: 0.25, 2024: 0.45, 2025: 0.47},
        "note": "持股计划资金来源为公司计提的专项基金（奖励基金），无新增发行股份（二级市场购买/过户），不摊薄每股收益；2025 年末第二期 2,057,711 股、第三期 2,077,100 股，合计 0.47%；第一期已届满/卖出。",
    },
    # 送转记录
    "share_split_note": {
        "source": "丽珠集团 2016–2025 年度权益分派实施公告：2016 年度 10 转 3（2017-07-07 实施）、2017 年度 10 转 3（2018-06-22 实施）、2018 年度 10 转 3（2019-07-03 实施）；2019 年度起至 2025 年度无送转（期间股本因回购注销由 934.9 百万股降至 887.9 百万股）",
        "values": {2021: "2016–2018 年度三次 10 转 3（最近实施 2019-07-03）；2020 年度起无送转", 2022: "2016–2018 年度三次 10 转 3（最近实施 2019-07-03）；2020 年度起无送转", 2023: "2016–2018 年度三次 10 转 3（最近实施 2019-07-03）；2020 年度起无送转", 2024: "2016–2018 年度三次 10 转 3（最近实施 2019-07-03）；2020 年度起无送转", 2025: "2016–2018 年度三次 10 转 3（最近实施 2019-07-03）；2020 年度起无送转"},
        "note": "近 10 年（2016-12-31 起）有三次送转；历史 DPS 按 split_events 精确复权（除权日不早于该年度分红除权日的送转因子相乘），不混入回购注销；历史月份 PE/PB 按送转因子折算股本、并按当年末实际总股本回算；挂单下沿只取最近一次送转除权日（2019-07-03）之后的交易日，按不复权收盘价。",
    },
    # 送转事件（用于挂单下沿/历史估值价格与 DPS 复权：只复权送转、不复权分红）
    "split_events": {
        "source": "丽珠集团 2016–2018 年度权益分派实施公告：2016 年度 10 转 3（除权除息日 2017-07-07）、2017 年度 10 转 3（2018-06-22）、2018 年度 10 转 3（2019-07-03）",
        "events": [
            {"ex_date": "2017-07-07", "factor": 1.3, "desc": "2016 年度 10 转 3"},
            {"ex_date": "2018-06-22", "factor": 1.3, "desc": "2017 年度 10 转 3"},
            {"ex_date": "2019-07-03", "factor": 1.3, "desc": "2018 年度 10 转 3"},
        ],
        "note": "近 10 年三次 10 转 3；挂单下沿只取 2019-07-03 之后交易日；历史月份 PE/PB 按送转因子折算股本。",
    },
    # 特别股息年度（若有）：从可持续股息、DGR、历史股息率序列中剔除
    "special_dividend_years": {
        "source": "丽珠集团 2000–2026 年度利润分配方案：均为常规现金分红；2026 年半年度 1.02 元/股（占半年归母 97.15%）与三季度 1.239 元/股均为 A 股公告的「2026 年半年度/第三季度利润分配预案」，未标注为特别股息（2026-08-28 H 股公告议程曾称「建议派发特别股息」，但 A 股董事会决议为半年度利润分配）",
        "values": {},
        "note": "未识别出特别股息；2026 年的大额分红按常规中期/季度分红计入 FY2026（FY2026 年度方案未出，不进入正常化 DPS / DGR 基期）。",
    },
    # 并购并表：2025 年无重大并表（2026-05 并表越南 IMP 67.87%，FY2025 不适用）
    "ma_deal": {
        "source": "丽珠集团 2025 年年度报告：2025 年度无非同一控制下企业合并；2026 年半年度报告/2026-05-12 公告：2026-05-08 并表越南 Imexpharm Corporation（IMP）67.87% 股权，合并成本 15.49 亿元，2026-06-30 商誉 10.95 亿元（较 2025 年末 1.25 亿元增加 9.70 亿元），2026-05-08 至 2026-06-30 IMP 营业收入 0.97 亿元、净利润 −0.14 亿元",
        "values": {},
        "note": "FY2025 无并表；2026 年 5 月 8 日起并表越南 IMP 67.87%（2026-05-12 过户完成公告），营收/利润占比很小（IMP 自购买日至 6 月末收入 0.97 亿元，占 2026H1 营收 1.9%），不触发 30% 阈值；FY2026 年报披露后需在 ma_deal 补录 2026 年度并表数据（商誉 9.70 亿元计入 2026 年）。",
    },
    # 大额存单 + 定期存款（亿元，含一年内到期部分）：年报附注「一年内到期的非流动资产」「其他非流动资产」
    "deposit_cash_yi": {
        "source": "丽珠集团 2021–2025 年年度报告附注：一年内到期定期存款+其他非流动资产定期存款 2021 年 0、2022 年 0、2023 年 5.70 亿（一年内到期 2.70 亿+其他非流动资产 3.00 亿）、2024 年 4.67 亿（其他非流动资产 4.67 亿）、2025 年 5.84 亿（一年内到期 2.71 亿+其他非流动资产 3.14 亿）",
        "values": {2021: 0.0, 2022: 0.0, 2023: 5.70, 2024: 4.67, 2025: 5.84},
        "note": "定期存款计入类现金资产（与货币资金、交易性金融资产并列）；2025 年末交易性金融资产 13.45 亿元（其中结构性存款 12.63 亿元）已计入类现金，不再重复；2025 年末类现金 93.69 亿元 = 不受限货币资金 74.40 + 交易性金融资产 13.45 + 定期存款 5.84；有息负债 30.60 亿元，净现金约 63.09 亿元。",
    },
    # 年度现金分红总额（亿元，对应年度实际派发，含税）：年报「现金分红总额」/利润分配公告
    "dividend_total_actual_yi": {
        "source": "丽珠集团 2021–2025 年年度报告「利润分配」及分红公告：现金分红总额 2021 年 12.1535 亿、2022 年 14.9688 亿、2023 年 12.4763 亿（实际派发 1,247,632,149.02 元，回购专户股份不参与分配）、2024 年 9.8206 亿（982,059,732.50 元）、2025 年 12.6971 亿（1,269,707,254.53 元）",
        "values": {2021: 12.1535, 2022: 14.9688, 2023: 12.4763, 2024: 9.8206, 2025: 12.6971},
        "note": "按年报/公告实际派发额；2023、2024 年回购专户股份不参与分配，实际派发低于「DPS × 登记总股本」约 0.2%/1.3%；面板优先使用本表实际派发额计算派息率与分红/FCF，缺年度时用 DPS × 分红登记股本。",
    },
    # 年末总股本（股）：用于历史月份 PE/PB 的市值回算（回购注销导致股本逐年变动）
    "share_history": {
        "source": "丽珠集团 2021–2025 年度权益分派实施公告/年报：分红登记总股本 2021 年 934,886,818 股、2022 年 935,552,687 股、2023 年 926,325,484 股、2024 年 904,100,430 股、2025 年末 887,907,171 股（2025-12-31 注销回购 A 股 16,193,259 股后）；2023–2025 年回购注销 9.23/22.23/16.19 百万股",
        "values": {2021: 934886818, 2022: 935552687, 2023: 926325484, 2024: 904100430, 2025: 887907171, 2026: 887907171},
        "note": "2022–2026 年各月 PE/PB 按当年末总股本近似（2025 年内股本由 904.1 百万股降至 887.9 百万股，统一按年末 887.9 百万股近似，对 2025 年月度 PE 影响 <2%）；2021 年及以前按当前股本 ÷ 送转因子回算。",
    },
    # 股份回购（亿元，现金口径，含 A 股与 H 股回购注销，用于资本配置强度）
    "buyback_yi": {
        "source": "丽珠集团 2023–2025 年年度报告「现金分红及回购注销情况」：2023 年回购注销总额 3.4615 亿、2024 年 8.3107 亿、2025 年 5.7954 亿（2025 年累计回购 A 股 1,546.95 万股使用 5.73 亿元、H 股 27.16 万股使用 737.28 万港元）；2021–2022 年无回购",
        "values": {2021: 0.0, 2022: 0.0, 2023: 3.4615, 2024: 8.3107, 2025: 5.7954},
        "note": "回购金额为现金口径（A+H 股回购注销），与现金分红合计为广义股东回报；2025 年现金分红 12.70 亿元 + 回购 5.80 亿元 = 18.49 亿元，占归母净利润 91.4%。",
    },
    # 存货账面余额与跌价准备（亿元）：年报附注「存货」明细合计
    "inventory_prov_yi": {
        "source": "丽珠集团 2025 年年度报告附注「存货」：期末存货账面余额 1,639,250,731.15 元（16.3925 亿元）、存货跌价准备 78,043,263.03 元（0.7804 亿元）、账面价值 1,561,207,468.12 元（15.6121 亿元）",
        "values": {2025: {"gross_yi": 16.3925, "prov_yi": 0.7804}},
        "note": "计提比例 = 跌价准备 ÷ 账面余额 = 4.76%；仅披露、不评分；缺年度按缺口处理（不估算）。",
    },
    # 最近半年报下滑驱动（文字说明；仅用于面板文字，不参与评分）
    "h1_drivers": {
        "source": "丽珠集团 2026 年半年度报告「经营情况讨论与分析」：化学制剂板块收入 24.42 亿元、同比 −25.33%，重点品种艾普拉唑钠系列、注射用尿促性素受医保降价影响，注射用亮丙瑞林广东联盟地区销售下滑，马来酸氟伏沙明片自 2026 年起执行第十一批国家集采；中药制剂板块 −34.83%，诊断试剂及设备、生物制品合计 −21.25%，主要受 2026Q1 流感及呼吸道疾病发病率回落影响",
        "values": {2026: "艾普拉唑钠系列、注射用尿促性素医保谈判降价，注射用亮丙瑞林微球广东联盟降价，马来酸氟伏沙明片第十一批国家集采；中药制剂与诊断试剂受呼吸道需求回落影响"},
        "note": "按半年报年度录入；缺年度时面板只写分部同比、不列具体品种驱动。",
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
