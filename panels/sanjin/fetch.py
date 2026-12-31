#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
桂林三金（002275.SZ，A 股）· 医药收息规则面板 · 数据抓取层

只抓 A 股相关公开数据（不做港股/其他市场）。全部数据来自公开 HTTP 接口，
仅依赖标准库；每个源写缓存到 panels/sanjin/cache/*.json：
  · 缓存未过期（TTL）→ 直接用缓存
  · 过期或强制刷新 → 重新抓取；失败时回退旧缓存并在快照 asof.degraded 标注
  · 环境变量 SANJIN_REFRESH=1 强制刷新

数据源：
  · 行情：腾讯 qt.gtimg.cn（sz002275，仅 A 股）；同业行情用于行业对比（仅 A 股）
  · A 股主要财务指标：东方财富 RPT_F10_FINANCE_MAINFINADATA
  · 三大报表（年 + 季）：RPT_F10_FINANCE_GINCOME / GCASHFLOW / GBALANCE
  · 主营构成：RPT_F10_FN_MAINOP
  · 分红：RPT_SHAREBONUS_DET（含中期/前三季度分红；对应年度以报告期为准）
  · 一致预期：RPT_WEB_RESPREDICT
  · K 线：腾讯 web.ifzq.gtimg.cn（不复权用于挂单下沿/PE；前复权用于波动率/回撤）
  · 10Y 国债：RPTA_WEB_TREASURYYIELD（近 1 年日频）；CPI：RPT_ECONOMY_CPI（近 200 个月）
  · 公告标题：东方财富 np-anotice-stock（36 个月窗口）
  · 年度常量披露项（受限资金/对外担保/集采品种/资本化研发等）：见 STATIC_DISCLOSURES
"""

import json
import os
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "cache")
A_CODE = "002275"
A_PREFIX = "sz"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# 同业（A 股中药/OTC 可比公司；仅用于行业地位与股息率对比，不做港股行情）
PEERS = [
    ("000999", "华润三九"), ("000538", "云南白药"), ("600436", "片仔癀"),
    ("600085", "同仁堂"), ("600285", "羚锐制药"), ("600750", "江中药业"),
    ("600993", "马应龙"), ("000423", "东阿阿胶"),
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
            if fresh and os.environ.get("SANJIN_REFRESH") != "1":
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


# ------------------------------------------------------------------ 公告（标题/日期，36 个月）
def _fetch_announcements():
    out, seen = [], set()
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - 1100 * 86400))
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
    for code, nm in [(A_CODE, "桂林三金")] + PEERS:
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
    # 研发投入资本化金额（亿元）：年报「研发投入情况」表。费用化研发见利润表 RESEARCH_EXPENSE。
    "rd_capitalized_yi": {
        "source": "桂林三金 2023–2025 年年度报告「研发投入情况」：研发投入资本化的金额 0.00 元",
        "values": {2023: 0.0, 2024: 0.0, 2025: 0.0},
        "note": "2023–2025 年研发投入全部费用化，资本化率 0%；利润表「研发费用」即研发总投入（2025 年 1.6004 亿元、占营收 7.82%）。2021–2022 年资本化金额未逐年核对，按费用化口径列示并标注。",
    },
    # 受限货币资金（亿元）：年报「资产权利受限情况」（定期存款及利息）
    "restricted_cash_yi": {
        "source": "桂林三金 2025 年年度报告「截至报告期末的资产权利受限情况」：定期存款及利息 1.9165 亿元，使用受限",
        "values": {2025: 1.92},
        "note": "受限资金为定期存款及利息 191,652,993.26 元；2024 年及以前未逐年录入，按 0 处理并在缺口说明。",
    },
    # 对外担保（对合并范围外主体，亿元）：年报「担保情况」全部为对子公司/孙公司担保
    "guarantee_out_yi": {
        "source": "桂林三金 2025 年年度报告「公司及其子公司对外担保情况」：报告期末实际担保余额 2.47 亿元，全部为对合并报表内子公司担保",
        "values": {2025: 0.0},
        "note": "2.47 亿元全部为对并表子公司/孙公司担保（占净资产 7.74%）；按 0.7 对外担保口径（仅合并范围外主体）为 0，不触发；无违规对外担保。",
    },
    # 集采品种收入（亿元 / 占比）：2026-08-04 公告披露拉莫三嗪片 2025 年收入 7,389.99 万元、占 3.61%
    "collection_products": {
        "source": "桂林三金 2026-08-04 公告《关于全资子公司产品拟中选第十二批全国药品集中采购的公告》",
        "values": {
            2025: {"product": "拉莫三嗪片（湖南三金，治疗癫痫）", "revenue_yi": 0.7390, "share_pct": 3.61,
                   "batch": "第十二批国家组织药品集采（2026-07-31 拟中选，采购周期至 2029-12-31）",
                   "gross_margin_disclosed": False},
        },
        "note": "2025 年该品种尚未执行集采（2026 年 7 月拟中选），3.61% 为拟中选品种的 2025 年收入占比；年报未单列该品种毛利率，情景 A/B 只作定性、不算覆盖倍数。其他核心品种（三金片/西瓜霜系列）以 OTC 零售为主，不在集采范围。",
    },
    # 股东回报规划承诺：现金分红下限（%）
    "dividend_commit": {
        "source": "桂林三金《未来三年（2026-2028 年）股东回报规划》（2026-04-29）及《2023-2025 年股东回报规划（2024 年 4 月修订）》",
        "values": {2023: 10.0, 2024: 10.0, 2025: 10.0, 2026: 10.0, 2027: 10.0, 2028: 10.0},
        "cut_years": [],
        "note": "承诺：每年现金分红不低于当年可供分配利润的 10%，且最近三年累计现金分红不低于最近三年年均可分配利润的 30%；成熟期无重大支出时现金分红占本次利润分配最低 80%。2024-04 修订 2023-2025 规划：现金下限由「分配利润≥20% 且现金占分配≥30%（折合≥6%）」改为「现金≥可供分配利润 10%」，现金下限实际提高，不构成下调。",
    },
    # 控股股东持股比例（%）：2025 年报前十大股东表
    "controlling_share_pct": {
        "source": "桂林三金 2025 年年度报告「前 10 名股东持股情况」：桂林三金集团股份有限公司持股 62.07%",
        "values": {2025: 62.07},
        "note": "控股股东为桂林三金集团股份有限公司；实际控制人邹节明家族。",
    },
    # 大股东质押比例（%）：2025 年报前十大股东表（质押/冻结均为 0）
    "pledge_ratio_pct": {
        "source": "桂林三金 2025 年年度报告「前 10 名股东持股情况」：前十大股东所持股份质押/冻结数量均为 0",
        "values": {2025: 0.0},
        "note": "控股股东及前十大股东质押比例 0%，无平仓线风险；中登公司逐笔质押明细未接入，按年报披露推断。",
    },
    # 对外担保总额（含对并表子公司，亿元）：2025 年报担保情况
    "guarantee_total_yi": {
        "source": "桂林三金 2025 年年度报告「公司及其子公司对外担保情况」：报告期末实际担保余额 2.47 亿元（均为对并表子公司/孙公司）",
        "values": {2025: 2.47},
        "note": "全部为对合并报表内子公司/孙公司担保，按第零章第 7 条不计入对外担保分子；仅作披露。",
    },
    # 客户/供应商集中度（%）：2025 年报
    "customer_concentration": {
        "source": "桂林三金 2025 年年度报告「主要销售客户及主要供应商情况」",
        "values": {2025: {"top5_pct": 45.01, "top1_pct": 31.19, "supplier_top5_pct": 33.44, "related_pct": 0.0}},
        "note": "前五大客户合计 45.01%（第一大 31.19%，均非关联方）；前五大供应商 33.44%；客户集中度偏高（经销/流通大客户），需跟踪渠道变化。",
    },
    # 员工持股计划（%）：2026-11 终止后剩余
    "esop_pct": {
        "source": "桂林三金 2026-11 公告：第一期员工持股计划终止，剩余份额 0.20%",
        "values": {2025: 0.20},
        "note": "第一期员工持股计划剩余 0.20%，2026-11 终止；无股权激励、无可转债摊薄。",
    },
    # 送转记录：近 10 年无送转
    "share_split_note": {
        "source": "桂林三金历年权益分派实施公告",
        "values": {2025: "近 10 年无送转（最近一次为 2010 年 10 转 3）"},
        "note": "DPS/DGR 无需按送转复权；挂单下沿用不复权实际成交价。",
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
