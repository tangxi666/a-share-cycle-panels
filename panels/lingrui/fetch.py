#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
羚锐制药（600285.SH，A 股）· 医药收息规则面板 · 数据抓取层

只抓 A 股相关公开数据（不做港股/其他市场）。全部数据来自公开 HTTP 接口，
仅依赖标准库；每个源写缓存到 panels/lingrui/cache/*.json：
  · 缓存未过期（TTL）→ 直接用缓存
  · 过期或强制刷新 → 重新抓取；失败时回退旧缓存并在快照 asof.degraded 标注
  · 环境变量 LINGRUI_REFRESH=1 强制刷新

数据源：
  · 行情：腾讯 qt.gtimg.cn（sh600285，仅 A 股）；同业行情用于行业对比（仅 A 股）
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
A_CODE = "600285"
A_PREFIX = "sh"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# 同业（A 股中药/OTC 可比公司；仅用于行业地位与股息率对比，不做港股行情）
PEERS = [
    ("000538", "云南白药"), ("600436", "片仔癀"), ("600085", "同仁堂"),
    ("000999", "华润三九"), ("600750", "江中药业"), ("600993", "马应龙"),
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
            if fresh and os.environ.get("LINGRUI_REFRESH") != "1":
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
            "filter": '(SECUCODE="%s.SH")' % A_CODE, "pageNumber": str(page), "pageSize": "50",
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
            "filter": '(SECUCODE="%s.SH")' % A_CODE, "pageNumber": str(page), "pageSize": "200",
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
            "filter": '(SECUCODE="%s.SH")' % A_CODE, "pageNumber": str(page), "pageSize": "100",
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
    for code, nm in [(A_CODE, "羚锐制药")] + PEERS:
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
        "source": "羚锐制药 2021–2025 年年度报告「研发投入情况」：研发投入合计 2021 年 0.8780 亿、2022 年 1.1388 亿、2023 年 1.0698 亿、2024 年 1.2183 亿、2025 年 1.7753 亿",
        "values": {2021: 0.8780, 2022: 1.1388, 2023: 1.0698, 2024: 1.2183, 2025: 1.7753},
        "note": "2025 年费用化 1.6912 亿 + 资本化 0.0841 亿 = 1.7753 亿，与年报披露合计 1.7753 亿一致（尾差为 0）；面板以年报披露合计口径计算研发投入/营收与 3 年变动，资本化率用资本化/合计 = 4.74%。",
    },
    # 研发投入资本化金额（亿元）：年报「研发投入情况」；利润表「研发费用」为费用化部分
    "rd_capitalized_yi": {
        "source": "羚锐制药 2021–2025 年年度报告「研发投入情况」：资本化金额 2021 年 0.0160 亿、2022 年 0.0966 亿、2023 年 0.0691 亿、2024 年 0.0556 亿、2025 年 0.0841 亿",
        "values": {2021: 0.0160, 2022: 0.0966, 2023: 0.0691, 2024: 0.0556, 2025: 0.0841},
        "note": "资本化率 2021–2025 年：1.82%、8.48%、6.46%、4.56%、4.74%，均低于 10%，不存在「由 <10% 升至 >30%」情形；按 14.2 品牌中药/中药 OTC 卡研发只披露、不评分。",
    },
    # 受限货币资金（亿元）：年报「所有权或使用权受限资产」/「受限制的货币资金明细」
    "restricted_cash_yi": {
        "source": "羚锐制药 2021–2025 年年度报告：2021 年受限银行存款 661.96 元、2022 年 9,570.25 元、2023 年银行承兑汇票保证金 0.0862 亿元、2024 年银行承兑汇票保证金 0.0862 亿元、2025 年货币资金无受限（仅应收票据 0.1406 亿元质押）",
        "values": {2021: 0.0001, 2022: 0.0001, 2023: 0.0862, 2024: 0.0862, 2025: 0.0},
        "note": "2025 年末受限货币资金为 0；受限资产仅为应收票据 1,405.77 万元（票据池质押）。",
    },
    # 对外担保（对合并范围外主体，亿元）：各年年报「担保情况」均为「不适用」
    "guarantee_out_yi": {
        "source": "羚锐制药 2021–2025 年年度报告「重要事项—担保情况」：各报告期均为「不适用」（无对外担保，也无对子公司担保）",
        "values": {2021: 0.0, 2022: 0.0, 2023: 0.0, 2024: 0.0, 2025: 0.0},
        "note": "各年末担保余额均为 0；0.2-7 对外担保 >30% 净资产不触发。",
    },
    # 对外担保总额（含对并表子公司，亿元）
    "guarantee_total_yi": {
        "source": "羚锐制药 2021–2025 年年度报告「重要事项—担保情况」：均为「不适用」",
        "values": {2021: 0.0, 2022: 0.0, 2023: 0.0, 2024: 0.0, 2025: 0.0},
        "note": "无对外担保，也无对并表子公司的担保余额。",
    },
    # 集采品种：年报披露参芪降糖胶囊集采中标价与医疗机构采购量，未单独披露集采品种收入/毛利率
    "collection_products": {
        "source": "羚锐制药 2021–2025 年年度报告「主要药（产）品基本情况」「集中招标采购中标情况」「按治疗领域分类经营数据」",
        "values": {
            2021: {"product": "参芪降糖胶囊等（内分泌类）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": 1.7893, "segment_share_pct": 6.64, "segment_gross_margin_pct": 62.03, "batch": "集采前", "gross_margin_disclosed": False, "status": "未集采/未披露", "reprice_cut_pct": None},
            2022: {"product": "参芪降糖胶囊等（内分泌类）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": 1.6380, "segment_share_pct": 5.46, "segment_gross_margin_pct": 64.80, "batch": "集采前", "gross_margin_disclosed": False, "status": "未集采/未披露", "reprice_cut_pct": None},
            2023: {"product": "参芪降糖胶囊等（内分泌类）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": 2.3365, "segment_share_pct": 7.05, "segment_gross_margin_pct": 66.85, "batch": "集采执行前", "gross_margin_disclosed": False, "status": "未集采/未披露", "reprice_cut_pct": None},
            2024: {"product": "参芪降糖胶囊（内分泌类）", "revenue_yi": None, "share_pct": None, "segment_revenue_yi": 2.5389, "segment_share_pct": 7.25, "segment_gross_margin_pct": 69.22, "batch": "集采前（主要药品集中招标采购中标情况不适用）", "gross_margin_disclosed": False, "status": "未集采/未披露", "reprice_cut_pct": None},
            2025: {"product": "参芪降糖胶囊（内分泌类，全国中成药采购联盟集采中选）", "revenue_yi": 0.63, "share_pct": 1.63, "segment_revenue_yi": 2.1284, "segment_share_pct": 5.52, "segment_gross_margin_pct": 79.94, "batch": "2025 年中选全国中成药采购联盟集中带量采购：中标价 25.01 元/盒，医疗机构合计实际采购量 250.38 万盒（约 0.63 亿元），采购周期至 2027-12-31", "gross_margin_disclosed": False, "status": "已中选并执行（非失标）", "reprice_cut_pct": None},
        },
        "note": "年报未单独披露集采品种收入、毛利率；2025 年可按「中标价 × 医疗机构实际采购量」估算参芪降糖胶囊集采口径收入约 0.63 亿元（占营收 1.63%，不含院外零售）；内分泌领域收入 2.13 亿元、占营收 5.52% 作为上限代理；2023 年报「集中招标采购中标情况」为不适用、2024 年报同为不适用，即 2025 年首次中选。集采收入占比 <20%，按「其他成熟医药」处理，A/B 只作定性、不算覆盖倍数、不据此降档；核心骨科贴膏 OTC（通络祛痛膏/两只老虎系列等）不在集采范围。",
    },
    # 分红承诺：公司章程与《未来三年（2024-2026 年）股东分红回报规划》
    "dividend_commit": {
        "source": "羚锐制药《未来三年（2024 年-2026 年）股东分红回报规划》及《公司章程》（2024-11、2025-10 修订）：任意三个连续会计年度内累计现金分红原则上不少于该三年年均可分配利润的 30%；如无重大投资计划或重大现金支出，每年现金分配不少于每年可分配利润的 10%；与《未来三年（2021-2023 年）股东分红回报规划》一致",
        "values": {2021: 30.0, 2022: 30.0, 2023: 30.0, 2024: 30.0, 2025: 30.0},
        "cut_years": [],
        "note": "承诺下限 30% 未下调；2023–2025 年按登记股本累计现金分红 15.88 亿元（实际派发约 15.85 亿元，差异系回购专户股份不参与分配），占三年年均归母净利润 6.83 亿元的约 232%，远高于承诺下限；2025 年度分红率（归母）约 82.1%。",
    },
    # 控股股东持股比例（%）：各年年报前 10 名股东
    "controlling_share_pct": {
        "source": "羚锐制药 2021–2025 年年度报告「前 10 名股东持股情况」：河南羚锐集团有限公司持股 121,817,898 股，2021 年 21.46%、2022 年 21.47%、2023–2025 年 21.48%；实际控制人熊伟",
        "values": {2021: 21.46, 2022: 21.47, 2023: 21.48, 2024: 21.48, 2025: 21.48},
        "note": "控股股东为河南羚锐集团有限公司，实际控制人为熊伟（任公司董事长、总经理）；持股比例 5 年稳定在 21.5% 左右。",
    },
    # 大股东质押比例（%）：控股股东质押股数 ÷ 其持股数（年报前十大股东表）
    "pledge_ratio_pct": {
        "source": "羚锐制药 2021–2025 年年度报告「前 10 名股东持股情况」：河南羚锐集团有限公司质押股数 2021 年 79,504,395 股（65.26%）、2022 年 71,284,315 股（58.52%）、2023 年 55,094,148 股（45.23%）、2024 年 42,994,148 股（35.29%）、2025 年 28,350,000 股（23.27%）",
        "values": {2021: 65.26, 2022: 58.52, 2023: 45.23, 2024: 35.29, 2025: 23.27},
        "note": "控股股东质押比例连续 4 年下降（65.3%→23.3%）；2021、2022 年末 >50%（历史 as-of 若同时派息率 >70% 会触发 0.2-4）；2025 年末 23.27% <50%。平仓线未披露。",
    },
    # 客户/供应商集中度（%）：各年年报「主要销售客户及主要供应商情况」
    "customer_concentration": {
        "source": "羚锐制药 2021–2025 年年度报告「主要销售客户及主要供应商情况」：前五名客户占比 2021 年 14.58%、2022 年 11.58%、2023 年 12.71%、2024 年 14.29%、2025 年 48.15%；前五名供应商占比 23.66%、31.13%、16.25%、15.87%、9.31%；关联方销售/采购均为 0",
        "values": {2021: {"top5_pct": 14.58, "top1_pct": None, "supplier_top5_pct": 23.66, "related_pct": 0.0},
                   2022: {"top5_pct": 11.58, "top1_pct": None, "supplier_top5_pct": 31.13, "related_pct": 0.0},
                   2023: {"top5_pct": 12.71, "top1_pct": None, "supplier_top5_pct": 16.25, "related_pct": 0.0},
                   2024: {"top5_pct": 14.29, "top1_pct": None, "supplier_top5_pct": 15.87, "related_pct": 0.0},
                   2025: {"top5_pct": 48.15, "top1_pct": None, "supplier_top5_pct": 9.31, "related_pct": 0.0}},
        "note": "2025 年前五名客户占比由 14.29% 骤升至 48.15%（年报按同一控制人合并列示，且新增客户第四名 0.92 亿元/2.39%），主要系销售渠道集中/并表银谷后客户口径变化；无单一客户 >50%，但集中度明显偏高，列入定性提示；第一大客户占比未披露。",
    },
    # 员工持股/限制性股票：期末已授予且未解锁股数 ÷ 总股本（按解锁批次估算）
    "esop_pct": {
        "source": "羚锐制药 2021–2025 年年度报告「股权激励计划 / 员工持股计划」：2021 年授予限制性股票 13,720,600 股（三期 40%/30%/30%）+ 2021 年员工持股计划 2,159,400 股（三期 40%/30%/30%）；2024 年授予限制性股票 125 万股（2025-01-09 登记，2026/2027 分两期解锁）+ 2024 年员工持股计划 1,956,325 股（2025-01-07 过户，2026/2027 各 50%）",
        "values": {2021: 2.80, 2022: 1.68, 2023: 0.84, 2024: 0.0, 2025: 0.57},
        "note": "2022–2023 年按解锁批次估算期末未解锁比例；2024 年末 2021 计划已全部解锁/回购注销，2024 年新授予尚未登记；2025 年末未解锁 3,206,325 股（0.57%）。",
    },
    # 送转记录
    "share_split_note": {
        "source": "羚锐制药 2007–2025 年权益分派实施公告：2007 年 10 转 10、2012 年度 10 转 5（2013-07-01 实施）、2013 年度 10 转 5（2014-07-02 实施）；2014 年度至 2025 年度均无送转",
        "values": {2021: "近 10 年无送转", 2022: "近 10 年无送转", 2023: "近 10 年无送转", 2024: "近 10 年无送转", 2025: "近 10 年无送转"},
        "note": "近 10 年（FY2016–FY2025）无送股/转增；历史 DPS 与挂单下沿无需送转复权（2014 年以前送转不在近 10 年窗口内）。",
    },
    # 送转事件（用于挂单下沿价格复权：只复权送转、不复权分红）
    "split_events": {
        "source": "羚锐制药 2014 年度起至 2025 年度权益分派实施公告：无送转；最近一次送转为 2013 年度 10 转 5（2014-07-02 实施）",
        "events": [],
        "note": "近 10 年窗口（2016-12-31 起）内无送转事件，挂单下沿与历史 PE/PB 不需要送转复权。",
    },
    # 特别股息年度（若有）：从可持续股息、DGR、历史股息率序列中剔除
    "special_dividend_years": {
        "source": "羚锐制药 2000–2025 年各年度利润分配方案：均为常规现金分红（2016 年含中期 10 派 1.5 + 年度 10 派 1.5，属常规分红），未出现特别股息",
        "values": {},
        "note": "values 以 {年度: 说明} 记录特别股息年度；当前无特别股息。",
    },
    # 并购并表（2025 银谷制药）：收入/净利润为「自购买日至当年 12-31」的并表期间口径
    "ma_deal": {
        "source": "羚锐制药 2025 年年度报告「非同一控制下企业合并」：2025-01-26 董事会通过，以 70,390.80 万元收购银谷制药 90% 股权；2025 年 3 月完成工商变更并纳入合并范围；自 2025 年 3 月至 2025-12-31 银谷制药营业收入 26,614.72 万元、净利润 4,301.01 万元、经营活动现金流量净额 6,939.08 万元；合并成本 70,390.80 万元、可辨认净资产公允价值份额 22,189.18 万元、商誉 48,201.62 万元",
        "values": {
            2025: {
                "target": "银谷制药有限责任公司",
                "stake_pct": 90.0,
                "control_ratio_pct": 100.0,
                "consolidation_date": "2025-03-01",
                "goodwill_yi": 4.8202,
                "consol_rev_yi": 2.6615,
                "consol_np_yi": 0.4301,
                "months_consolidated": 10,
                "parent_share_pct": 90.0,
                "parent_np_contrib_est_yi": 0.3871,
                "parent_ded_contrib_est_yi": 0.3871,
                "note": "90% 控股、100% 全额并表、10% 少数股东；2025 年 3 月完成工商变更并纳入合并（年报未单列具体购买日，按 2025-03-01 近似，合并 10 个月）；自 2025 年 3 月至期末银谷营业收入 2.6615 亿元、净利润 0.4301 亿元；归母贡献按 90% × 净利润 ≈ 0.3871 亿元估算（银谷自身净利润含其少数股东损益、未单独披露归母扣非，误差约 ±0.05 亿元）；商誉 4.82 亿元按 100% 计入；业绩承诺：无。",
            },
        },
        "note": "并购并表按年录入：FY2025 银谷制药（2025-03 并表，90% 控股）。并表使 FY2025 营收 +10.1%、总资产 +12.3%，均未超过 30%，按 9.0 第 3 项不触发「PE 中枢只用并表后样本」与 0.90 价格折让；但并表收入约 2.66 亿元占 FY2025 营收增量 3.52 亿元的 75.5%（>50%），按 5.5 / 成长性规则剔除并表增量后用内生扣非增速判分。",
    },
    # 大额存单 + 定期存款（亿元，含一年内到期部分）：年报附注「一年内到期的非流动资产」「其他非流动资产」「其他流动资产」
    "deposit_cash_yi": {
        "source": "羚锐制药 2021–2025 年年度报告附注：大额存单与定期存款（含一年内到期）2021 年约 2.32 亿、2022 年 4.23 亿、2023 年 8.27 亿、2024 年 14.53 亿、2025 年 18.19 亿（2025 年：一年内到期 5.30 亿 + 其他流动资产 0.17 亿 + 其他非流动资产 12.72 亿）",
        "values": {2021: 2.32, 2022: 4.23, 2023: 8.27, 2024: 14.53, 2025: 18.19},
        "note": "大额存单/定期存款计入类现金资产（与货币资金、交易性金融资产并列），用于现金分红覆盖年数与净现金计算；2025 年末类现金资产合计约 23.62 亿元（货币资金 3.83 + 交易性金融资产 1.60 + 大额存单/定期存款 18.19），有息负债 3.99 亿元（其中票据贴现借款 3.82 亿元），净现金约 19.6 亿元。",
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
