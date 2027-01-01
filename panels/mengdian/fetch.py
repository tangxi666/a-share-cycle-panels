#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
华能蒙电（600863.SH，A 股）· 电力收息规则面板（火电卡） · 数据抓取层

只抓 A 股相关公开数据（不做 H 股行情）。全部来自公开 HTTP 接口，仅依赖标准库；
每个源写缓存到 panels/mengdian/cache/*.json：
  · 缓存未过期（TTL）→ 直接用缓存
  · 过期或强制刷新 → 重新抓取；失败时回退旧缓存并在快照 asof.degraded 标注
  · 环境变量 MENGDIAN_REFRESH=1 强制刷新

数据源：
  · 行情：腾讯 qt.gtimg.cn（sh600863，仅 A 股）
  · A 股主要财务指标：东方财富 RPT_F10_FINANCE_MAINFINADATA
  · A 股三大报表（年 + 季）：RPT_F10_FINANCE_GINCOME / GCASHFLOW / GBALANCE
  · 主营构成：RPT_F10_FN_MAINOP
  · 分红：RPT_SHAREBONUS_DET
  · 一致预期：RPT_WEB_RESPREDICT
  · K 线：腾讯 web.ifzq.gtimg.cn（不复权，2015 起）
  · 10Y 国债：RPTA_WEB_TREASURYYIELD；CPI：RPT_ECONOMY_CPI
  · 公告标题：东方财富 np-anotice-stock
  · 年度披露常量（装机/电量/电价/煤价/长协/担保/质押等）：见 STATIC_DISCLOSURES
"""

import json
import os
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "cache")
A_CODE = "600863"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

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
    "bond10.json": 12,
    "cpi.json": 72,
    "announcements.json": 12,
}

_DEGRADED = []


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
            if fresh and os.environ.get("MENGDIAN_REFRESH") != "1":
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
            "pe_ttm": g(39), "pb": g(46), "mktcap_float_yi": g(44),
            "mktcap_total_yi": g(45), "shares_total": g(73)}


def fetch_quote():
    raw = _http("https://qt.gtimg.cn/q=sh" + A_CODE, timeout=20).decode("gbk", "ignore")
    for line in raw.strip().splitlines():
        if line.startswith("v_sh" + A_CODE) and "=" in line:
            return {"a": _parse_quote(line)}
    raise RuntimeError("腾讯行情为空：sh" + A_CODE)


# ------------------------------------------------------------------ 主要财务指标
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
            "filter": '(SECUCODE="%s.SH")' % A_CODE, "pageNumber": str(page), "pageSize": "200",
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
            "total_inc": r.get("TOTAL_BUSINESS_INCOME"),
        })
    return out


def mainop():
    return _cached("mainop.json", _fetch_mainop)


# ------------------------------------------------------------------ 分红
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


# ------------------------------------------------------------------ K 线（腾讯，不复权）
def _tx_kline(symbol, beg, end, count=640):
    d = _get_json("https://web.ifzq.gtimg.cn/appstock/app/kline/kline", params={
        "param": f"{symbol},day,{beg},{end},{count}"}, timeout=25)
    node = (d.get("data") or {}).get(symbol) or {}
    arr = node.get("day")
    if not arr:
        return []
    return [[x[0], float(x[2]), float(x[5]) if len(x) > 5 and x[5] not in ("", None) else None]
            for x in arr]


def _fetch_kline():
    rows = {}
    end_year = max(time.localtime().tm_year, 2022)
    y = 2015
    while y <= end_year:
        y2 = min(y + 1, end_year)
        for r in _tx_kline("sh" + A_CODE, f"{y}-01-01", f"{y2}-12-31"):
            rows[r[0]] = r
        y += 2
    if not rows:
        raise RuntimeError(f"腾讯K线全空: sh{A_CODE}")
    return [rows[k] for k in sorted(rows)]


def kline():
    return _cached("kline.json", _fetch_kline)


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


# ------------------------------------------------------------------ 公告
def _fetch_announcements():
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
            out.append({"d": dt, "t": title, "c": ",".join(x for x in cols if x),
                        "art": it.get("art_code")})
        if len(lst) < 100 or any(x["d"] and x["d"] <= cutoff for x in out):
            break
    return out


def announcements():
    return _cached("announcements.json", _fetch_announcements)


# ------------------------------------------------------------------ 年度披露常量
# 无法从结构化接口稳定取得的年度披露项（公司年报/公告原文数值，按年更新）。
# 更新规则：每年年报发布后补一行；缺失年份留空或按已公开季度/公告口径补齐，不编数。
_ANN_NOTICE = {2021: "2022-04-27", 2022: "2023-04-28", 2023: "2024-04-26",
               2024: "2025-04-25", 2025: "2026-04-23"}

# 年报/公告原文披露的年度经营数据（均按对应公告日 as-of 生效，不前视）
# 注：2025 年报对 2024 电量按同一控制下合并追溯调整为 635.36 亿千瓦时，
#     此处保留各年年报原始披露值，避免用后见之明改写历史时点。
STATIC_DISCLOSURES = {
    "gen_yi": {
        "source": "内蒙华电/华能蒙电 2021–2025 年度报告「主要业绩驱动因素」（发电量，亿千瓦时）",
        "notice": _ANN_NOTICE,
        "values": {2021: 572.12, 2022: 610.71, 2023: 607.13, 2024: 586.46, 2025: 582.19},
        "note": "2025 年报追溯调整后 2024 发电量为 635.36 亿千瓦时（纳入正蓝旗/多伦风电）；此处按各年原始公告口径。",
    },
    "ongrid_yi": {
        "source": "内蒙华电/华能蒙电 2021–2025 年度报告「电力市场化交易」（总上网电量，亿千瓦时）",
        "notice": _ANN_NOTICE,
        "values": {2021: 530.20, 2022: 566.14, 2023: 562.71, 2024: 542.98, 2025: 540.75},
        "note": "2025 年销售量完成情况公告为 540.75 亿千瓦时，与年报一致。",
    },
    "thermal_gen_yi": {
        "source": "内蒙华电/华能蒙电 2021–2025 年度报告「发电效率情况分析」（蒙西+华北火电发电量合计，亿千瓦时）",
        "notice": _ANN_NOTICE,
        "values": {2021: 540.99, 2022: 576.21, 2023: 572.48, 2024: 550.17, 2025: 497.34},
        "note": "2025 年报明确火电发电量 497.34 亿千瓦时，占总发电量 85.43%。",
    },
    "sell_price_yuan_kkwh": {
        "source": "内蒙华电/华能蒙电 2021–2025 年度报告（平均售电单价，元/千千瓦时，不含税）",
        "notice": _ANN_NOTICE,
        "values": {2021: 308.67, 2022: 366.81, 2023: 343.94, 2024: 336.37, 2025: 333.10},
        "note": "不含税口径；333.10 元/千千瓦时 = 0.3331 元/千瓦时，可由电力销售收入 180.13 亿 ÷ 上网电量 540.75 亿千瓦时交叉验证。",
    },
    "std_coal_price_yuan_t": {
        "source": "内蒙华电/华能蒙电 2021–2025 年度报告（入炉标煤单价，元/吨，不含税）",
        "notice": _ANN_NOTICE,
        "values": {2021: 618.77, 2022: 672.54, 2023: 594.62, 2024: 584.62, 2025: 513.66},
        "note": "2025 年报披露 513.66 元/吨（不含税），同比下降 12.14%。",
    },
    "market_pct": {
        "source": "内蒙华电/华能蒙电 2021–2025 年度报告「电力市场化交易」（市场化电量占上网电量比 %）",
        "notice": _ANN_NOTICE,
        "values": {2021: 62.11, 2022: 96.29, 2023: 97.11, 2024: 97.47, 2025: 97.57},
        "note": "市场化电量不等于无托底电量：年度及以上中长期合同、容量电价均属托底，年报未拆分年度合同占比 → 9.1 无托底占比按缺口不触发。",
    },
    "cap_gw": {
        "source": "内蒙华电/华能蒙电 2021–2025 年度报告（可控装机容量，GW）",
        "notice": _ANN_NOTICE,
        "values": {2021: 12.8462, 2022: 12.8462, 2023: 13.2262, 2024: 13.2762, 2025: 15.0262},
        "note": "2025 年末 1,502.62 万千瓦（火电 1,140 万千瓦 75.87%，风电 297.62 万千瓦，光伏 65 万千瓦）。",
    },
    "thermal_cap_gw": {
        "source": "内蒙华电/华能蒙电 2021–2025 年度报告（火电装机，GW）",
        "notice": _ANN_NOTICE,
        "values": {2021: 11.40, 2022: 11.40, 2023: 11.40, 2024: 11.40, 2025: 11.40},
        "note": "报告期火电装机稳定 1,140 万千瓦（蒙西 636 + 华北 504）。",
    },
    "pit_mine_cap_gw": {
        "source": "华能蒙电 2025 年度报告「装机容量情况分析」（魏家峁煤电一体化火电装机，GW）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 1.32},
        "note": "魏家峁公司两台火电机组 132 万千瓦，煤矿产能 1,500 万吨/年；煤电一体化装机 ÷ 火电装机 = 11.58% < 50%，护城河量化门槛不达标。",
    },
    "thermal_hours_mengxi": {
        "source": "内蒙华电/华能蒙电 2021–2025 年度报告「发电效率情况分析」（蒙西火电利用小时）",
        "notice": _ANN_NOTICE,
        "values": {2021: 4988, 2022: 5351, 2023: 5602, 2024: 5462, 2025: 4974.84},
        "note": "蒙西火电装机 636 万千瓦。",
    },
    "thermal_hours_huabei": {
        "source": "内蒙华电/华能蒙电 2021–2025 年度报告「发电效率情况分析」（华北火电利用小时）",
        "notice": _ANN_NOTICE,
        "values": {2021: 4439, 2022: 4681, 2023: 4290, 2024: 4023, 2025: 3590.00},
        "note": "华北火电装机 504 万千瓦（上都电厂点对网外送 + 魏家峁特高压外送）。",
    },
    "pledge_ratio_pct": {
        "source": "华能蒙电 2025 年度报告「前十名股东持股情况」（控股股东北方联合电力质押股数 ÷ 持股数）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 0.0},
        "note": "北方公司质押/标记/冻结数量 0 股；0.2-4 高质押+高分红不触发。",
    },
    "guarantee_yi": {
        "source": "华能蒙电 2025 年度报告「重大合同及其履行情况·担保情况」（不适用）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 0.0},
        "note": "年报「担保情况 □适用 √不适用」，对外担保（不含全资并表子公司）按 0 计，0.2-7 不触发。",
    },
    "restricted_cash_yi": {
        "source": "华能蒙电 2025 年度报告「主要资产受限情况」（受限货币资金）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 5.3611},
        "note": "536,106,822.45 元为矿山恢复治理基金、复垦保证金；另有应收账款收费权质押 14.8311 亿元，不计入可动用现金。",
    },
    "perpetual_coupon_yi": {
        "source": "华能蒙电 2025 年度报告「利润分配预案」注（2025 年度可续期公司债利息）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 0.4675},
        "note": "46,747,301.45 元，扣除后归母普通股净利润 24.4669 亿元；永续债票息属刚性现金支出，从可分配现金流中扣除后再测分红覆盖。",
    },
    "div_commit_ratio_pct": {
        "source": "华能蒙电《未来三年（2025-2027 年）股东回报规划》（2025 年报「现金分红政策」披露）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 70.0},
        "note": "每年现金分红原则上不少于当年合并报表可供分配利润的 70%，且每股派息不低于 0.1 元（含税）；属下限承诺，不直接充当目标派息率。",
    },
    "audit_standard": {
        "source": "内蒙华电/华能蒙电 2021–2025 年度报告（大信/中证天通审计意见）",
        "notice": _ANN_NOTICE,
        "values": {2021: 1, 2022: 1, 2023: 1, 2024: 1, 2025: 1},
        "note": "FY2025 大信会计师事务所出具标准无保留意见，内控亦为标准无保留。",
    },
    "report_delay": {
        "source": "内蒙华电/华能蒙电 2021–2025 年度报告披露日期（4 月，无延迟）",
        "notice": _ANN_NOTICE,
        "values": {2021: 0, 2022: 0, 2023: 0, 2024: 0, 2025: 0},
        "note": "近 5 年年报均于次年 4 月披露。",
    },
    "div_total_yi": {
        "source": "内蒙华电/华能蒙电年度报告「利润分配」与权益分派实施公告（对应年度现金分红总额，亿元）",
        "notice": {2021: "2022-04-27", 2022: "2023-04-28", 2023: "2024-04-26",
                   2024: "2025-04-25", 2025: "2026-04-23"},
        "values": {2021: 6.5269, 2022: 10.7043, 2023: 12.0745, 2024: 14.3592, 2025: 17.2374},
        "note": "按对应年度每股股息 × 实施时总股本：FY2024 0.22×65.2689 亿股=14.3592 亿；FY2025 0.22×78.3519 亿股=17.2374 亿（权益分派实施公告 1,723,741,703.20 元）。",
    },
    "national_thermal_hours": {
        "source": "华能蒙电 2025 年度报告「行业情况」（全国火电平均利用小时）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 4147},
        "note": "维度四「利用小时不低于同类 15%」比较基准；仅按对应年报公告日后生效，不外推至更早年份。",
    },
    "pledged_receivable_yi": {
        "source": "华能蒙电 2025 年度报告「主要资产受限情况」（电费收费权质押应收账款）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 14.8311},
        "note": "为电费收费权质押，非可再生能源补贴应收，不用于 0.2-9.2 判定。",
    },
    "inner_mongolia_gen_yi": {
        "source": "华能蒙电 2025 年度报告（内蒙古全区发电量，亿千瓦时）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 8645},
        "note": "仅用于维度七全区份额列示，不用于省内前三名次判定（年报未写明名次）。",
    },
    "inner_mongolia_cap_gw": {
        "source": "华能蒙电 2025 年度报告（内蒙古全区装机容量，GW）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 293.01},
        "note": "仅用于维度七全区装机份额列示。",
    },
    "construction_capex_yi": {
        "source": "华能蒙电年度报告「资本性支出」（基建工程投资，亿元）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 19.24},
        "note": "2025 年报：资本性支出 29.95 亿元，其中 19.24 亿元用于基建工程投资。",
    },
    "capacity_price_policy_114": {
        "source": "华能蒙电 2025 年度报告「行业情况」（发改价格〔2026〕114 号《关于完善发电侧容量电价机制的通知》）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 1},
        "note": "政策方向评分与该政策叙述仅在对应年报公告日后生效，不外推至更早时点。",
    },
    "ongrid_restated_2024_yi": {
        "source": "华能蒙电 2025 年度报告「总上网电量」（同一控制下合并追溯调整后 2024 年上网电量，亿千瓦时）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 589.79},
        "note": "2025 年报将 2024 上网电量由原披露 542.98 追溯调整为 589.79（同比 −8.31%）；用于同口径判定「上网电量连续 2 年下滑」，避免跨合并口径误判。",
    },
    "fuel_cost_thermal_yi": {
        "source": "华能蒙电 2025 年度报告「电量、收入及成本情况」（火电燃料费，亿元）",
        "notice": {2025: "2026-04-23"},
        "values": {2025: 79.29},
        "note": "用于维度二火电物理压力情景；其他年度未取得分电源燃料费明细，按缺口不测算，不沿用 2025 数值。",
    },
    "coal_longterm_ratio_pct": {
        "source": "华能蒙电年报（长协煤覆盖率）",
        "values": {},
        "note": "年报仅披露「长协+自产+市场」采购模式，未披露长协覆盖率 → 按缺口处理；9.0.1 火电重算列与 EV 锚不采用，不自行估算。",
    },
    "capacity_price_yuan_kw": {
        "source": "华能蒙电年报（容量电价补偿标准/收入）",
        "values": {},
        "note": "年报仅披露容量电价政策（发改价格〔2026〕114 号），未披露公司容量电价收入或补偿标准 → 按缺口处理，不估算。",
    },
    "coal_consumption_g_kwh": {
        "source": "华能蒙电年报（供电煤耗）",
        "values": {},
        "note": "年报未披露全公司供电煤耗数值 → 按缺口处理，不估算；火电重算列无法计算。",
    },
    "maintenance_capex_yi": {
        "source": "华能蒙电年报（维护性资本开支）",
        "values": {},
        "note": "年报资本性支出仅拆为基建/一般技改环保及小型基建/购置固定资产，未单列维护性资本开支；按 13.1 用折旧摊销 × 火电系数 1.15 近似。",
    },
    "subsidy_receivable_yi": {
        "source": "华能蒙电年报（可再生能源补贴应收账款余额）",
        "values": {},
        "note": "年报未单列补贴应收余额与回收率；受限应收账款 14.8311 亿元为电费收费权质押（含聚达资产支持票据），非补贴应收 → 9.2 按缺口不触发。",
    },
    "gov_subsidy_nonrec_yi": {
        "source": "华能蒙电年报（计入当期损益的政府补助，其他收益，亿元）",
        "notice": _ANN_NOTICE,
        "values": {2021: 0.62, 2022: 0.63, 2023: 0.60, 2024: 0.51, 2025: 0.53},
        "note": "利润表「其他收益」数额，均已计入非经常性损益并从扣非剔除，仅作列示不重复扣减。",
    },
    # 以下为空占位键：当前年报未披露，按缺口不触发；后续年报补录数值后引擎自动启用对应判定，不编数。
    "unhedged_market_pct": {
        "source": "年报（无托底覆盖电量占比，= 1 − 年度及以上中长期合同/容量电价/机制电价/政府定价电量占比）",
        "values": {},
        "note": "年报仅披露市场化电量占比，未拆分年度及以上中长期合同电量占比 → 0.2-9.1 按缺口不触发。",
    },
    "subsidy_recovery_pct": {
        "source": "年报（可再生能源补贴应收账款回收率 = 当年实际回收额 ÷ 期初补贴应收余额）",
        "values": {},
        "note": "年报未单列补贴应收余额与回收率 → 0.2-9.2 与五.5 第 9 行按缺口不触发。",
    },
    "region_demand_neg2": {
        "source": "中电联/内蒙古统计局（所在区域用电量连续 2 年负增长标记）",
        "values": {},
        "note": "未取得区域用电量连续 2 年负增长数据 → 0.2-8 第 1 项、五.5 第 2 行按缺口不触发。",
    },
    "tariff_top_policy": {
        "source": "年报/政策文件（上网电价处于近 10 年 90 分位以上且已有明确下调政策标记）",
        "values": {},
        "note": "未见明确电价顶部下调政策 → 0.2-3 电价顶部不触发、不额外降档。",
    },
}

# 季度「销售量完成情况公告」经营数据（按 notice as-of 生效，动态随季报/半年报/年报更新）
QUARTER_OPS = [
    {"period": "2026-03-31", "notice": "2026-04-23", "gen_yi": 127.83, "ongrid_yi": 118.49,
     "market_yi": 115.64, "market_pct": 97.59, "sell_price": 331.09,
     "coal_prod": 320.90, "coal_sales": 149.68, "coal_price": 269.65},
    {"period": "2026-06-30", "notice": "2026-07-21", "gen_yi": 253.06, "ongrid_yi": 234.18,
     "market_yi": 228.92, "market_pct": 97.76, "sell_price": 319.55,
     "coal_prod": 669.20, "coal_sales": 323.33, "coal_price": 297.69},
    {"period": "2026-09-30", "notice": "2026-10-22", "gen_yi": 415.70, "ongrid_yi": 384.80,
     "market_yi": 377.37, "market_pct": 98.07, "sell_price": 312.16,
     "coal_prod": 1043.60, "coal_sales": 431.36, "coal_price": 301.60},
]

# 股本变动与重组事件（按公告日生效，避免前视）
SHARE_EVENTS = [
    {"d": "2000-01-01", "shares": 6526887811, "event": "历史稳定股本 65.27 亿股"},
    {"d": "2026-01-10", "shares": 7244552314, "event": "发行股份购买正蓝旗/多伦风电资产登记完成（+771,864,503 股）"},
    {"d": "2026-02-11", "shares": 7835189560, "event": "配套募集资金非公开发行登记完成（+536,437,246 股）"},
    {"d": "2026-12-16", "shares": 7821431207, "event": "回购注销业绩补偿股份（−13,758,353 股）"},
]
RESTRUCTURE_NOTICE = "2026-01-10"   # 9.0.1 重组后 PB/EV 倍数窗口重置起点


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
        "bond10": bond10(),
        "cpi": cpi(),
        "announcements": announcements(),
    }


if __name__ == "__main__":
    d = load_all()
    for k, v in d.items():
        if isinstance(v, list):
            print(k, "list", len(v))
        elif isinstance(v, dict):
            print(k, "dict", len(v))
        else:
            print(k, type(v).__name__)
