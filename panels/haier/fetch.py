#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
海尔智家（600690.SH，A 股）· 消费收息规则面板 · 数据抓取层

只抓 A 股相关公开数据（不做 H 股行情、不做 A/H 对照）。全部数据来自公开 HTTP 接口，
仅依赖标准库；每个源写缓存到 panels/haier/cache/*.json：
  · 缓存未过期（TTL）→ 直接用缓存
  · 过期或强制刷新 → 重新抓取；失败时回退旧缓存并在快照 asof.degraded 标注
  · 环境变量 HAIER_REFRESH=1 强制刷新

数据源：
  · 行情：腾讯 qt.gtimg.cn（sh600690，仅 A 股）
  · A 股主要财务指标：东方财富 RPT_F10_FINANCE_MAINFINADATA（公告日 / 扣非 / ROE / 毛利率 / 股本）
  · A 股三大报表（年 + 季）：RPT_F10_FINANCE_GINCOME / GCASHFLOW / GBALANCE
  · 主营构成（境内外、产品）：RPT_F10_FN_MAINOP
  · 分红：RPT_SHAREBONUS_DET
  · 一致预期：RPT_WEB_RESPREDICT
  · K 线：腾讯 web.ifzq.gtimg.cn（不复权，2015 起）
  · 10Y 国债：RPTA_WEB_TREASURYYIELD（近 1 年日频）；CPI：RPT_ECONOMY_CPI（近 200 个月）
  · 公告标题：东方财富 np-anotice-stock
  · 年度常量披露项（景气序列 / 产销量 / 母公司现金等）：见 STATIC_DISCLOSURES
"""

import json
import os
import re
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "cache")
A_CODE = "600690"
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
            if fresh and os.environ.get("HAIER_REFRESH") != "1":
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
        raise RuntimeError(f"腾讯K线为空: {symbol} {beg}~{end}")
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
            out.append({"d": dt, "t": title, "c": ",".join(x for x in cols if x)})
        if len(lst) < 100 or any(x["d"] and x["d"] <= cutoff for x in out):
            break
    return out


def announcements():
    return _cached("announcements.json", _fetch_announcements)


# ------------------------------------------------------------------ 年度常量披露项
# 无法从结构化接口稳定取得的年度披露项（均为公司年报/国家统计局公开原文数值，按年更新）。
# 更新规则：每年年报/统计局发布后补一行；缺失年份留空并按 13.12 处理。
STATIC_DISCLOSURES = {
    # 社零「家用电器和音像器材类」限额以上零售额（亿元），国家统计局年度发布稿
    "retail_appliance_yi": {
        "source": "国家统计局 社会消费品零售总额主要数据（年度）",
        "values": {
            2016: {"v": 9004, "yoy": 8.7},
            2017: {"v": 9454, "yoy": 9.3},
            2018: {"v": 8863, "yoy": 8.9},
            2019: {"v": 9139, "yoy": 5.6},
            2020: {"v": 8571, "yoy": -6.5},
            2021: {"v": 9340, "yoy": 8.9},
            2022: {"v": 8890, "yoy": -3.9},
            2023: {"v": 8719, "yoy": 0.4},
            2024: {"v": 10307, "yoy": 12.3},
            2025: {"v": 11695, "yoy": 11.0},
        },
    },
    # 公司年报「产销量情况分析表」家用电器（万台/套），销售量
    "sales_volume_wan": {
        "source": "海尔智家年报 产销量情况分析表（家用电器）",
        "values": {2021: 11388, 2022: 11263, 2023: 11979, 2024: 12693, 2025: 13695},
    },
    # 母公司货币资金（亿元），年报母公司资产负债表
    "parent_cash_yi": {
        "source": "海尔智家 2025 年年度报告 母公司资产负债表「货币资金」",
        "values": {2025: 68.24},
    },
    # 对外担保余额（亿元），公司公告
    "guarantee_yi": {
        "source": "海尔智家关于对外担保的公告（截至公告日对外担保余额）",
        "values": {2025: 70.59},
        "note": "2024 年末对子公司担保余额 128.04 亿元（2025-03 公告）；2025 年三季报口径对外担保 84.67 亿元（占净资产 7.6%）。",
    },
    # 13.9 补贴还原：计入扣非的政府补助（亿元）
    # = 年报附注「其他收益」按性质分类的政府补助合计（与收益相关 + 与资产相关）
    #   − 非经常性损益明细表「计入当期损益的政府补助」
    "subsidy_in_ded_yi": {
        "source": "海尔智家 2021–2025 年年度报告：附注「其他收益」政府补助合计，及「非经常性损益项目和金额」中政府补助一项",
        "values": {
            2021: {"other": 9.5851, "nonrec": 7.1708, "in_ded": 2.4143},
            2022: {"other": 10.6976, "nonrec": 7.6643, "in_ded": 3.0334},
            2023: {"other": 17.1617, "nonrec": 10.9358, "in_ded": 6.2259},
            2024: {"other": 17.0428, "nonrec": 13.2418, "in_ded": 3.8010},
            2025: {"other": 18.8156, "nonrec": 13.1543, "in_ded": 5.6613},
        },
        "note": ("计入其他收益的政府补助总额扣除非经常性部分，即 13.9 的「计入扣非的补贴」；"
                 "假设非经常性政府补助全部来自其他收益（营业外收入未单列政府补助），因此 in_ded 为下限；"
                 "计入营业收入或冲减成本费用的补助未单列，未纳入。"
                 "TTM 计入扣非补贴按 TTM 其他收益 × 近 5 年（计入扣非 ÷ 其他收益）中位占比估算。"),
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
        "bond10": bond10(),
        "cpi": cpi(),
        "announcements": announcements(),
    }
