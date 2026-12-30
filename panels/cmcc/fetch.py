#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中国移动（600941.SH / 00941.HK）· 数据抓取层

全部数据走公开 HTTP 接口（只依赖标准库），每月/每日自动刷新，不设人工确认字段。
每个源写一份缓存到 panels/cmcc/cache/*.json：
  · 缓存未过期（TTL）→ 直接用缓存
  · 过期或强制刷新 → 重新抓取；抓取失败时回退到旧缓存（并在快照里标注降级）
  · 可用环境变量 CMCC_REFRESH=1 强制刷新

数据源：
  · 行情：腾讯 qt.gtimg.cn（A 股 / H 股 / 中国铁塔）
  · 港股三大报表（年度 + 报告期）：东方财富 datacenter RPT_HKF10_FN_*
  · 港股分红：东方财富 RPT_HKF10_MAIN_DIVBASIC
  · A 股主要财务指标（累计口径，含公告日 / 扣非 / 毛利率）：RPT_F10_FINANCE_MAINFINADATA
  · A 股分红方案（实际人民币派息）：RPT_SHAREBONUS_DET
  · K 线（未复权收盘）：腾讯 web.ifzq.gtimg.cn
  · 10 年期国债：RPTA_WEB_TREASURYYIELD；CPI 同比：RPT_ECONOMY_CPI
  · 港元兑人民币中间价：国家外汇管理局 RMBQuery
  · 公告标题（监管检索）：东方财富 np-anotice-stock
"""

import json
import os
import re
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "cache")

A_CODE = "600941"
H_CODE = "00941"
TOWER_CODE = "00788"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# 各源缓存有效期（小时）
TTL = {
    "quote.json": 6,
    "hk_income.json": 12,
    "hk_cashflow.json": 12,
    "hk_balance.json": 12,
    "a_main.json": 12,
    "hk_div.json": 12,
    "a_div.json": 12,
    "kline_a.json": 6,
    "kline_tower.json": 6,
    "bond10.json": 12,
    "cpi.json": 72,
    "fx.json": 12,
    "announcements.json": 12,
}

_DEGRADED = []          # 本次运行中回退到旧缓存的源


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
    raw = _http(url, params=params, referer=referer, timeout=timeout)
    return json.loads(raw.decode("utf-8", "ignore"))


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
            if fresh and os.environ.get("CMCC_REFRESH") != "1":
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


# ------------------------------------------------------------------ 行情
def _parse_quote(line):
    """腾讯行情一行 → dict（字段下标见 qt.gtimg.cn 约定，已逐个核对）。"""
    body = line.split('="', 1)[1].rsplit('"', 1)[0]
    f = body.split("~")

    def g(i):
        try:
            v = f[i].strip()
            return float(v) if v not in ("", "-") else None
        except Exception:                   # noqa: BLE001
            return None

    return {"name": f[1], "price": g(3), "prev": g(4), "time": f[30], "vol": g(6),
            "amount": g(37), "chg": g(31), "pct": g(32), "high": g(33), "low": g(34),
            "pe": g(39), "mktcap_float_yi": g(44), "mktcap_total_yi": g(45),
            "shares_a": g(72), "shares_total_a": g(73),
            "shares_total": g(69), "shares_h": g(70)}


def fetch_quote():
    raw = _http("https://qt.gtimg.cn/q=sh600941,hk00941,hk00788", timeout=20).decode("gbk", "ignore")
    out = {}
    for line in raw.strip().splitlines():
        if "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        out[key.replace("v_", "")] = _parse_quote(line)
    # H 行情只用来取总股本（A 股口径不用 H 股价）；缺失时面板会回退到 A 行情里的总股本
    return {"a": out.get("sh600941"), "h": out.get("hk00941"), "tower": out.get("hk00788")}


# ------------------------------------------------------------------ 港股三大报表
_HK_REPORT = {
    "income": ("RPT_HKF10_FN_INCOME_PC", "hk_income.json"),
    "cashflow": ("RPT_HKF10_FN_CASHFLOW_PC", "hk_cashflow.json"),
    "balance": ("RPT_HKF10_FN_BALANCE_PC", "hk_balance.json"),
}


def _hk_report_list():
    d = _get_json("https://datacenter.eastmoney.com/securities/api/data/v1/get", params={
        "reportName": "RPT_CUSTOM_HKSK_APPFN_CASHFLOW_SUMMARY",
        "columns": "SECUCODE,SECURITY_CODE,SECURITY_NAME_ABBR,START_DATE,REPORT_DATE,FISCAL_YEAR,"
                   "CURRENCY,ACCOUNT_STANDARD,REPORT_TYPE",
        "quoteColumns": "", "filter": f'(SECUCODE="{H_CODE}.HK")',
        "source": "F10", "client": "PC", "v": "02092616586970355",
    }, referer="https://emweb.securities.eastmoney.com/")
    rows = d["result"]["data"][0]["REPORT_LIST"]
    return sorted({r["REPORT_DATE"][:10] for r in rows if r.get("REPORT_DATE")})


def _fetch_hk_statement(key):
    report_name, _ = _HK_REPORT[key]
    all_dates = _hk_report_list()
    dates = sorted(set(all_dates))                      # 年度 + 中期 + 2022 年起季度
    flt = '(SECUCODE="%s.HK")(REPORT_DATE in (%s))' % (
        H_CODE, ",".join("'%s'" % d for d in dates))
    rows, page = [], 1
    while True:
        d = _get_json("https://datacenter.eastmoney.com/securities/api/data/v1/get", params={
            "reportName": report_name,
            "columns": "SECUCODE,REPORT_DATE,STD_ITEM_CODE,STD_ITEM_NAME,AMOUNT",
            "quoteColumns": "", "filter": flt, "pageNumber": str(page), "pageSize": "5000",
            "sortTypes": "1,1", "sortColumns": "REPORT_DATE,STD_ITEM_CODE",
            "source": "F10", "client": "PC", "v": "01975982096513973",
        }, referer="https://emweb.securities.eastmoney.com/")
        res = d.get("result") or {}
        rows.extend(res.get("data") or [])
        if page >= int(res.get("pages") or 1):
            break
        page += 1
    # 透视：items[name] = [amount per date]，dates 升序
    idx = {dt: i for i, dt in enumerate(dates)}
    items, codes = {}, {}
    for r in rows:
        dt = str(r["REPORT_DATE"])[:10]
        if dt not in idx:
            continue
        nm = r["STD_ITEM_NAME"]
        if nm not in items:
            items[nm] = [None] * len(dates)
            codes[nm] = r["STD_ITEM_CODE"]
        items[nm][idx[dt]] = r["AMOUNT"]
    return {"dates": dates, "items": items, "codes": codes}


def hk_statements():
    return {k: _cached(fname, lambda kk=k: _fetch_hk_statement(kk))
            for k, (_, fname) in _HK_REPORT.items()}


# ------------------------------------------------------------------ A 股主要财务指标
_A_MAIN_COLS = ("SECUCODE,REPORT_DATE,REPORT_TYPE,REPORT_DATE_NAME,NOTICE_DATE,EPSJB,EPSKCJB,BPS,"
                "TOTALOPERATEREVE,PARENTNETPROFIT,KCFJCXSYJLR,TOTALOPERATEREVETZ,PARENTNETPROFITTZ,"
                "KCFJCXSYJLRTZ,ROEJQ,XSMLL,XSJLL,ZCFZL,TOTAL_SHARE,A_FREE_SHARE,INTEREST_DEBT_RATIO")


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
    } for r in out]


def a_main():
    return _cached("a_main.json", _fetch_a_main)


# ------------------------------------------------------------------ 分红
def _num(text, pat):
    m = re.search(pat, text or "")
    return float(m.group(1)) if m else None


def _fetch_hk_div():
    d = _get_json("https://datacenter.eastmoney.com/securities/api/data/v1/get", params={
        "reportName": "RPT_HKF10_MAIN_DIVBASIC",
        "columns": "SECURITY_CODE,NOTICE_DATE,UPDATE_DATE,REPORT_TYPE,EX_DIVIDEND_DATE,DIVIDEND_DATE,"
                   "TRANSFER_END_DATE,YEAR,PLAN_EXPLAIN,IS_BFP",
        "quoteColumns": "", "filter": f'(SECURITY_CODE="{H_CODE}")(IS_BFP="0")',
        "pageNumber": "1", "pageSize": "200", "sortTypes": "-1,-1",
        "sortColumns": "YEAR,NOTICE_DATE", "source": "F10", "client": "PC",
        "v": "035584639294227527",
    }, referer="https://emweb.securities.eastmoney.com/")
    rows = (d.get("result") or {}).get("data") or []
    out = []
    for r in rows:
        plan = r.get("PLAN_EXPLAIN") or ""
        typ = r.get("REPORT_TYPE") or ""
        out.append({
            "fy": int(str(r.get("YEAR"))[:4]),
            "type": typ,
            "special": ("特别" in typ) or ("特别" in plan),
            "cny": _num(plan, r"人民币\s*([0-9]+(?:\.[0-9]+)?)\s*元"),
            "hkd": _num(plan, r"港币\s*([0-9]+(?:\.[0-9]+)?)\s*元"),
            "plan": plan,
            # 宣告日优先 NOTICE_DATE（年度股息 3 月随年报宣告；UPDATE_DATE 可能是 5 月股东会日）
            "announce": str(r.get("NOTICE_DATE") or r.get("UPDATE_DATE") or "")[:10].replace("/", "-") or None,
            "ex_date": str(r.get("EX_DIVIDEND_DATE") or "")[:10].replace("/", "-") or None,
            "pay_date": str(r.get("DIVIDEND_DATE") or "")[:10].replace("/", "-") or None,
        })
    return out


def hk_div():
    return _cached("hk_div.json", _fetch_hk_div)


def _fetch_a_div():
    d = _get_json("https://datacenter.eastmoney.com/securities/api/data/v1/get", params={
        "reportName": "RPT_SHAREBONUS_DET", "columns": "ALL",
        "filter": '(SECURITY_CODE="%s")' % A_CODE, "pageNumber": "1", "pageSize": "50",
        "sortColumns": "REPORT_DATE", "sortTypes": "-1", "source": "WEB", "client": "WEB",
    }, referer="https://data.eastmoney.com/")
    rows = (d.get("result") or {}).get("data") or []
    out = []
    for r in rows:
        per10 = r.get("PRETAX_BONUS_RMB")
        date = str(r.get("REPORT_DATE") or "")[:10]
        out.append({
            "period": date,
            "fy": int(date[:4]) if date else None,
            "interim": date[5:7] == "06",
            "dps": (float(per10) / 10.0) if per10 not in (None, "") else None,
            "plan_notice": str(r.get("PLAN_NOTICE_DATE") or "")[:10] or None,
            "ex_date": str(r.get("EX_DIVIDEND_DATE") or "")[:10] or None,
            "progress": r.get("ASSIGN_PROGRESS"),
        })
    out.sort(key=lambda r: r["period"] or "", reverse=True)
    return out


def a_div():
    return _cached("a_div.json", _fetch_a_div)


# ------------------------------------------------------------------ K 线（腾讯，未复权）
def _tx_kline(symbol, beg, end, count=640):
    """腾讯日 K（不复权收盘 + 成交量）。A 股走 kline/kline，港股两者皆可。"""
    arr = None
    for path, key in (("kline/kline", "day"), ("fqkline/get", "day")):
        d = _get_json("https://web.ifzq.gtimg.cn/appstock/app/" + path, params={
            "param": f"{symbol},day,{beg},{end},{count}"}, timeout=25)
        node = (d.get("data") or {}).get(symbol) or {}
        arr = node.get(key)
        if arr:
            break
    if not arr:
        raise RuntimeError(f"腾讯K线为空: {symbol} {beg}~{end}")
    return [[x[0], float(x[2]), float(x[5]) if len(x) > 5 and x[5] not in ("", None) else None]
            for x in arr]


def _fetch_kline(symbol, start_year, end_year):
    rows = {}
    y = start_year
    while y <= end_year:
        y2 = min(y + 1, end_year)
        for r in _tx_kline(symbol, f"{y}-01-01", f"{y2}-12-31"):
            rows[r[0]] = r
        y += 2
    return [rows[k] for k in sorted(rows)]


def klines():
    # 结束年份必须跟随当前年份，否则跨年后 K 线永远停在旧年份 → 面板行情/EV 序列冻结
    end_year = max(time.localtime().tm_year, 2022)
    return {
        "a": _cached("kline_a.json", lambda: _fetch_kline("sh600941", 2022, end_year)),
        "tower": _cached("kline_tower.json", lambda: _fetch_kline("hk00788", 2018, end_year)),
    }


# ------------------------------------------------------------------ 利率 / CPI / 汇率
def _fetch_bond10():
    d = _get_json("https://datacenter.eastmoney.com/api/data/get", params={
        "type": "RPTA_WEB_TREASURYYIELD", "sty": "ALL", "st": "SOLAR_DATE", "sr": "-1",
        "token": "894050c76af8597a853f5b408b759f5d", "p": "1", "ps": "8",
    }, referer="https://data.eastmoney.com/cjsj/zmgzsyl.html")
    return [{"d": str(x["SOLAR_DATE"])[:10], "y10": x.get("EMM00166466"),
             "y2": x.get("EMM00588704")} for x in d["result"]["data"]]


def bond10():
    return _cached("bond10.json", _fetch_bond10)


def _fetch_cpi():
    d = _get_json("https://datacenter-web.eastmoney.com/api/data/v1/get", params={
        "columns": "REPORT_DATE,TIME,NATIONAL_SAME,NATIONAL_SEQUENTIAL",
        "pageNumber": "1", "pageSize": "6", "sortColumns": "REPORT_DATE", "sortTypes": "-1",
        "source": "WEB", "client": "WEB", "reportName": "RPT_ECONOMY_CPI",
    }, referer="https://data.eastmoney.com/cjsj/cpi.html")
    return [{"month": x["TIME"], "yoy": x.get("NATIONAL_SAME")}
            for x in d["result"]["data"]]


def cpi():
    return _cached("cpi.json", _fetch_cpi)


def _fetch_fx():
    """外管局人民币汇率中间价（100 港元兑人民币 → 每 1 港元兑人民币）。"""
    raw = _http("https://www.safe.gov.cn/AppStructured/hlw/RMBQuery.do",
                data={"startDate": "2013-01-01", "endDate": time.strftime("%Y-%m-%d"),
                      "queryYN": "true"},
                referer="https://www.safe.gov.cn/safe/rmbhlzjj/index.html", timeout=60)
    text = raw.decode("utf-8", "ignore")
    out = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S):
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)]
        if len(cells) < 6 or not re.match(r"^\d{4}-\d{2}-\d{2}$", cells[0]):
            continue
        try:
            out[cells[0]] = float(cells[4]) / 100.0     # 第 5 列 = 港元
        except ValueError:
            continue
    if len(out) < 500:
        raise RuntimeError(f"外管局汇率表解析异常，仅 {len(out)} 行")
    return dict(sorted(out.items()))


def fx():
    return _cached("fx.json", _fetch_fx)


# ------------------------------------------------------------------ 公告（监管检索）
def _fetch_announcements():
    """翻页直到覆盖 ≥400 天（V4/D4 只核近 12 个月，留足冗余；避免固定 2 页在公告变多时截断窗口）。"""
    out, seen = [], set()
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - 400 * 86400))
    for page in range(1, 9):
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


# ------------------------------------------------------------------ 汇总
def load_all():
    _DEGRADED.clear()
    return {
        "quote": _cached("quote.json", fetch_quote),
        "statements": hk_statements(),
        "a_main": a_main(),
        "hk_div": hk_div(),
        "a_div": a_div(),
        "kline": klines(),
        "bond10": bond10(),
        "cpi": cpi(),
        "fx": fx(),
        "announcements": announcements(),
    }
