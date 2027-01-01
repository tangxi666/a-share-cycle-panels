#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
伊利股份（600887.SH，A 股）· 消费收息规则面板（B1 乳制品） · 数据抓取层

只抓 A 股相关公开数据（不做 H 股行情、不做 A/H 对照）。全部数据来自公开 HTTP 接口，
仅依赖标准库；每个源写缓存到 panels/yili/cache/*.json：
  · 缓存未过期（TTL）→ 直接用缓存
  · 过期或强制刷新 → 重新抓取；失败时回退旧缓存并在快照 asof.degraded 标注
  · 环境变量 YILI_REFRESH=1 强制刷新

数据源：
  · 行情：腾讯 qt.gtimg.cn（sh600887，仅 A 股）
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
A_CODE = "600887"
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
            if fresh and os.environ.get("YILI_REFRESH") != "1":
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
    # 公司年报「产销量情况分析表」液体乳销售量（吨 → 万吨）；量价拆分用液体乳分部收入 ÷ 销量
    "sales_volume_wan": {
        "source": "伊利股份 2021–2025 年年度报告 产销量情况分析表（液体乳销售量，吨÷1e4）",
        "values": {2021: 961.2677, 2022: 949.4903, 2023: 969.4655, 2024: 892.6606, 2025: 875.5359},
        "note": "液体乳销量：FY2021 9,612,677 吨、FY2022 9,494,903（−1.23%）、FY2023 9,694,655（+2.10%）、FY2024 8,926,606（−7.92%）、FY2025 8,755,359（−1.92%）；吨价与单位成本按液体乳分部收入/成本 ÷ 销量计算，不用公司总营收。",
    },
    # 行业乳制品/液体乳需求序列：未取得可比口径连续 3 年数据 → 需求失败不触发（缺口）
    "industry_beer_wan_kl": {
        "source": "未取得统一口径的全国液体乳/乳制品年度需求序列（国家统计局与行业协会口径不一）",
        "values": {},
        "note": "按 13.12 缺口处理：0.3 需求失败需要品类总需求连续 2 年负增长 + 公司销量跌幅大于品类，行业序列未取得 → 不触发，不自行估算。",
    },
    # 13.9 计入扣非的补贴：年报政府补助主要在「其他收益」并计入非经常性损益（FY2025 10.4820 亿），
    # 未单列计入营业收入/冲减销售费用或营业成本的补助金额 → 按缺口处理，13.9 还原 = 0
    "subsidy_in_ded_yi": {"source": "伊利股份年报附注（计入扣非的补贴未单列）", "values": {},
                          "note": "非经常性损益表「计入当期损益的政府补助」FY2021–2025 分别 9.5861/11.1126/4.3217/3.9437/10.4820 亿，已从扣非剔除；计入扣非的补贴金额未单列，按缺口不估算，含补贴价=还原价。"},
    "gov_subsidy_nonrec_yi": {"source": "伊利股份年报 非经常性损益表（计入当期损益的政府补助）",
                               "values": {2021: 9.5861, 2022: 11.1126, 2023: 4.3217, 2024: 3.9437, 2025: 10.4820},
                               "note": "仅作列示，均已从扣非归母净利润中剔除，不重复扣减。"},
    # 对外担保余额 A（不含对子公司，亿元）：年报「重大合同及其履行情况·担保情况」报告期末担保余额合计（A）
    "guarantee_yi": {"source": "伊利股份年报 担保情况 报告期末担保余额合计（A）（不包括对子公司的担保）",
                      "values": {2021: 23.8661, 2022: 23.3951, 2023: 15.7452, 2024: 25.3463, 2025: 22.7458},
                      "note": "含惠商融资担保对上下游经销商/供应商的担保；0.2-7 按对外担保余额 A / 归母净资产判定，近 5 年均 <6%，不触发。"},
    # 担保总额（A+B）占净资产比例 %（含对子公司担保，用于维度六或有事项更保守口径）
    "guarantee_total_ratio_pct": {"source": "伊利股份年报 担保总额（A+B）占公司净资产的比例(%)",
                                   "values": {2021: 16.53, 2022: 31.73, 2023: 22.16, 2024: 19.24, 2025: 10.49},
                                   "note": "FY2025 10.49% <15%，维度六或有事项可得 1 分；FY2022 31.73% 为历史高点，但 A（不含子公司）仅约 4.7%，0.2-7 不触发。"},
    # 大股东质押率 %（持股 ≥5% 主要股东中最高：呼和浩特投资有限责任公司）
    "pledge_ratio_pct": {"source": "伊利股份年报 前十名股东持股情况（呼和浩特投资有限责任公司质押股数 ÷ 持股数）",
                          "values": {2022: 40.40, 2023: 41.33, 2024: 40.84, 2025: 38.14},
                          "note": "公司无控股股东、无实际控制人；持股 ≥5% 股东中呼和浩特投资 8.51% 质押率最高（FY2025 205,380,000/538,535,826=38.14%），<50%，0.2-4 终止条件不成立。董事长潘刚持股 4.53%（<5%）质押 228,199,869/286,746,628=79.58%，单列风险提示。"},
    "chairman_pledge_pct": {"source": "伊利股份年报 前十名股东持股情况（潘刚质押股数 ÷ 持股数）",
                             "values": {2022: 63.83, 2023: 68.03, 2024: 69.35, 2025: 79.58},
                             "note": "潘刚为董事长/最大自然人股东，持股 4.53% <5% 且非控股股东，质押率 79.58% 作风险提示，不按 0.2-4 大股东口径终止。"},
    # 受限货币资金（亿元）：年报「其他货币资金明细」合计
    "restricted_cash_yi": {"source": "伊利股份年报 其他货币资金明细合计（法定存款准备金+担保保证金等）",
                            "values": {2021: 4.8156, 2022: 6.9467, 2023: 10.7067, 2024: 8.8572, 2025: 18.0673},
                            "note": "FY2025 18.07 亿主要为财务公司存放央行法定存款准备金 17.61 亿，占总资产 1.19%。"},
    # 前五名客户销售额占比 %
    "customer_top5_pct": {"source": "伊利股份年报 主要销售客户情况（前五名客户销售额占年度销售总额）",
                           "values": {2021: 4.86, 2022: 5.14, 2023: 5.13, 2024: 6.17, 2025: 8.15},
                           "note": "客户高度分散，G1③ 同一控制人合并单一客户 >50% 不成立。"},
    # 境外资产占比（年报「境外资产情况」）：FY2025 205.66 亿元 / 总资产 13.52%
    "overseas_asset_ratio_pct": {"source": "伊利股份年报 境外资产情况",
                                 "values": {2025: 13.52},
                                 "note": "年报按国内地区披露收入，未单列境外收入；境外资产占比 13.52%，经营描述未见大额海外业务 → 1.1 第 6 条满足。"},
    # 境外收入占比 ≤30% → 1.1 第 6 条自动满足，无需母公司现金
    "parent_cash_yi": {"source": "不适用（境外收入 ≤30%）", "values": {}},
    # 排除品类收入占比（0.0 边界：>0 且 ≤30% 降 1 档；>30% 整家不覆盖）
    "excluded_category_share": {"source": "年报分产品收入（排除品类 = 白酒/黄酒/软饮/休闲食品等）", "values": {},
                                 "note": "主营液体乳及乳制品制造业占 97.73%，其余为其他业务，未命中 0.0 排除品类；按 0 处理"},
    # 非主业利润占比（>20% 且分部利润未取得 → 降 1 档）
    "nonmain_profit_share": {"source": "年报分部利润", "values": {}, "note": "未单列；当前按缺口处理、不触发"},
    # 经销商兜底余额（回购/保底/装修补贴，亿元；>10% 净资产 → 降 1 档）
    "dealer_guarantee_yi": {"source": "年报/公告（经销商兜底）", "values": {}, "note": "未单列；惠商担保对经销商融资担保已计入 guarantee_yi，不重复计"},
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
