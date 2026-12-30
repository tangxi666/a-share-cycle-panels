#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中国平安（601318.SH，A 股）· 金融收息规则面板 · 数据抓取层

只抓 A 股相关公开数据（不做 H 股行情、不做 A/H 对照）。全部数据来自公开 HTTP 接口，
仅依赖标准库；每个源写缓存到 panels/pingan/cache/*.json：
  · 缓存未过期（TTL）→ 直接用缓存
  · 过期或强制刷新 → 重新抓取；失败时回退旧缓存并在快照 asof.degraded 标注
  · 环境变量 PINGAN_REFRESH=1 强制刷新

数据源：
  · 行情：腾讯 qt.gtimg.cn（sh601318，仅 A 股）；同业行情用于行业对比（仅 A 股）
  · A 股主要财务指标：东方财富 RPT_F10_FINANCE_MAINFINADATA
    （保险专属字段：NBV_LIFE 新业务价值 / NBV_RATE 新业务价值率 / SOLVENCY_AR 集团综合偿付能力充足率 /
      NET_ROI 净投资收益率 / TOTAL_ROI 综合投资收益率 / EARNED_PREMIUM 已赚保费）
  · 保险三张报表（年 + 季）：RPT_F10_FINANCE_GINCOME / ICASHFLOW / IBALANCE
  · 分红：RPT_SHAREBONUS_DET（含中期分红；对应年度以报告期为准）
  · 一致预期：RPT_WEB_RESPREDICT
  · K 线：腾讯 web.ifzq.gtimg.cn（不复权，2015 起）
  · 10Y 国债：RPTA_WEB_TREASURYYIELD（近 1 年日频）；CPI：RPT_ECONOMY_CPI（近 200 个月）
  · 公告标题：东方财富 np-anotice-stock
  · 年度常量披露项（营运利润 / 寿险内含价值 / ROEV / 产险综合成本率等）：见 STATIC_DISCLOSURES
"""

import json
import os
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "cache")
A_CODE = "601318"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# 同业（仅 A 股上市险企；用于行业地位 / 股息率对比，不做 H 股行情）
PEERS = [("601628", "中国人寿"), ("601601", "中国太保"), ("601336", "新华保险"), ("601319", "中国人保")]

TTL = {
    "quote.json": 6,
    "a_main.json": 12,
    "a_div.json": 12,
    "income.json": 12,
    "cashflow.json": 12,
    "balance.json": 12,
    "consensus.json": 24,
    "kline.json": 6,
    "bond10.json": 12,
    "cpi.json": 72,
    "announcements.json": 12,
    "peers.json": 12,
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
            if fresh and os.environ.get("PINGAN_REFRESH") != "1":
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

    # 说明：f[44]/f[45] 为流通市值/总市值（亿元）；f[73] 为总股本（股）


def fetch_quote():
    raw = _http("https://qt.gtimg.cn/q=sh" + A_CODE, timeout=20).decode("gbk", "ignore")
    for line in raw.strip().splitlines():
        if line.startswith("v_sh" + A_CODE) and "=" in line:
            return {"a": _parse_quote(line)}
    raise RuntimeError("腾讯行情为空：sh" + A_CODE)


# ------------------------------------------------------------------ 主要财务指标
_A_MAIN_COLS = ("SECUCODE,REPORT_DATE,REPORT_TYPE,REPORT_DATE_NAME,NOTICE_DATE,EPSJB,EPSKCJB,BPS,"
                "TOTALOPERATEREVE,PARENTNETPROFIT,KCFJCXSYJLR,TOTALOPERATEREVETZ,PARENTNETPROFITTZ,"
                "KCFJCXSYJLRTZ,ROEJQ,XSMLL,XSJLL,ZCFZL,TOTAL_SHARE,A_FREE_SHARE,INTEREST_DEBT_RATIO,"
                "NBV_LIFE,NBV_RATE,SOLVENCY_AR,RISK_COVERAGE,NET_ROI,TOTAL_ROI,"
                "EARNED_PREMIUM,NCO_NETPROFIT,JYXJLYYSR,ZZCJLL")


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
        "net_margin": r.get("XSJLL"), "debt_ratio": r.get("ZCFZL"),
        "shares": r.get("TOTAL_SHARE"),
        "nbv": r.get("NBV_LIFE"), "nbv_rate": r.get("NBV_RATE"),
        "solvency": r.get("SOLVENCY_AR"), "risk_coverage": r.get("RISK_COVERAGE"),
        "net_roi": r.get("NET_ROI"), "total_roi": r.get("TOTAL_ROI"),
        "earned_premium": r.get("EARNED_PREMIUM"),
        "nco_np": r.get("NCO_NETPROFIT"), "jyxj_ratio": r.get("JYXJLYYSR"),
        "roa": r.get("ZZCJLL"),
    } for r in out]


def a_main():
    return _cached("a_main.json", _fetch_a_main)


# ------------------------------------------------------------------ 三张报表（保险口径）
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
        "cashflow": _cached("cashflow.json", lambda: _fetch_statement("RPT_F10_FINANCE_ICASHFLOW")),
        "balance": _cached("balance.json", lambda: _fetch_statement("RPT_F10_FINANCE_IBALANCE")),
    }


# ------------------------------------------------------------------ 分红（含中期）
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
            "profile": r.get("IMPL_PLAN_PROFILE"),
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
        "token": "894050c76af8597a853f5b408b759f5d", "p": "1", "ps": "500",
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


# ------------------------------------------------------------------ 公告（标题/日期）
def _fetch_announcements():
    out, seen = [], set()
    # 36 个月窗口（零.0.5 分红承诺变脸、1.4 融资核查等需要 3 年公告）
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


# ------------------------------------------------------------------ 同业（A 股上市险企）
def _fetch_peers():
    codes = [A_CODE] + [c for c, _ in PEERS]
    raw = _http("https://qt.gtimg.cn/q=" + ",".join("sh" + c for c in codes), timeout=20).decode("gbk", "ignore")
    quotes = {}
    for line in raw.strip().splitlines():
        if "=" in line and line.startswith("v_sh"):
            q = _parse_quote(line)
            quotes[q["code"]] = q

    def peer_div(code):
        # 同业近 12 个月已宣告/已实施每股分红合计（按公告日滚动，用于 TTM 股息率对比）
        try:
            d = _get_json("https://datacenter.eastmoney.com/securities/api/data/v1/get", params={
                "reportName": "RPT_SHAREBONUS_DET", "columns": "ALL",
                "filter": '(SECURITY_CODE="%s")' % code, "pageNumber": "1", "pageSize": "12",
                "sortColumns": "REPORT_DATE", "sortTypes": "-1", "source": "WEB", "client": "WEB",
            }, referer="https://data.eastmoney.com/")
            rows = (d.get("result") or {}).get("data") or []
            now = time.time()
            cut = time.strftime("%Y-%m-%d", time.localtime(now - 365 * 86400))
            out = []
            for r in rows:
                dt = str(r.get("PLAN_NOTICE_DATE") or r.get("EX_DIVIDEND_DATE") or "")[:10]
                per10 = r.get("PRETAX_BONUS_RMB")
                if dt >= cut and per10 not in (None, ""):
                    out.append(float(per10) / 10.0)
            return round(sum(out), 4), len(out)
        except Exception:                   # noqa: BLE001
            return None, 0

    out = []
    for code, nm in [(A_CODE, "中国平安")] + PEERS:
        q = quotes.get(code) or {}
        tdps, n = peer_div(code)
        price = q.get("price")
        out.append({"code": code, "name": nm, "price": price, "pct": q.get("pct"),
                    "mktcap_total_yi": q.get("mktcap_total_yi"),
                    "pe_ttm": q.get("pe_ttm"), "pb": q.get("pb"),
                    "ttm_dps": tdps, "ttm_comp": n,
                    "ttm_yield": round(tdps / price * 100.0, 2) if (tdps and price) else None})
    return out


def peers():
    return _cached("peers.json", _fetch_peers)


# ------------------------------------------------------------------ 年度常量披露项
# 无法从结构化接口稳定取得的年度披露项（均取自公司年度报告 / 年度报告摘要原文，按年更新）。
# 更新规则：每年年报发布后补一行；缺失年份留空并按缺口处理（不沿用旧值、不编造）。
STATIC_DISCLOSURES = {
    # 归母营运利润（亿元）：年报摘要「集团业绩」表；2023–2025 为 2025 年报可比口径（2024 年起调整长期投资回报率等假设并追溯）
    "opat_yi": {
        "source": "中国平安年度报告摘要「集团业绩·归属于母公司股东的营运利润」（2021 年取 2023 年报，2022–2025 取 2024/2025 年报可比口径）",
        "values": {2021: 1479.61, 2022: 1468.95, 2023: 1117.28, 2024: 1218.62, 2025: 1344.15},
        "note": "2022 年原披露 1483.65 亿、2023 年原披露 1179.89 亿，均按 2024 年假设调整后追溯（1468.95 / 1117.28），本表统一用追溯值。"
    },
    # 寿险及健康险新业务价值 NBV（亿元）与 NBV 率（%，按标准保费）：年报摘要「寿险及健康险业务关键指标」披露口径
    "nbv_fy_yi": {
        "source": "中国平安年度报告摘要「寿险及健康险业务关键指标·新业务价值（披露口径）」",
        "values": {2024: 285.34, 2025: 368.97},
        "note": "2024 年另有可比口径 400.24 亿（按 2023 年假设），2025 年披露口径 368.97 亿同比 +29.3%（对应 2024 披露口径 285.34 亿）；统一用披露口径。"
    },
    "nbv_rate_fy": {
        "source": "中国平安年度报告摘要「新业务价值率（按标准保费，%）」",
        "values": {2024: 22.7, 2025: 28.5},
        "note": "2025 年同比上升 5.8pp。"
    },
    # 寿险及健康险业务内含价值（亿元）：年报摘要「寿险及健康险业务关键指标」
    "ev_life_yi": {
        "source": "中国平安年度报告摘要「寿险及健康险业务关键指标·内含价值」（披露口径）",
        "values": {2024: 8350.93, 2025: 9286.30},
        "note": "2024 年按 2025 年假设（长期投资回报率 4.0%、风险贴现率 8.5%/7.5%）重述的可比口径为 9606.08 亿；本表用披露口径 8350.93 亿，同比 +11.2%。"
    },
    # 寿险及健康险业务内含价值营运回报率 ROEV（%）
    "roev_pct": {
        "source": "中国平安年度报告摘要「内含价值营运回报率」（披露口径）",
        "values": {2024: 11.0, 2025: 11.2},
        "note": "2024 年起长期投资回报率假设 4.0%、风险贴现率 8.5%/7.5% 口径下的披露值（2025 年报与 2024 年报可比）。"
    },
    # 平安寿险综合偿付能力充足率（%）：年报摘要「偿付能力」，仅作集团口径补充
    "life_solvency_pct": {
        "source": "中国平安年度报告摘要「平安寿险综合偿付能力充足率（%）」",
        "values": {2023: 194.7, 2024: 189.2, 2025: 175.7},
        "note": "集团综合偿付能力见东财主要指标（2025 年末 193.3%）；寿险子公司偿付能力按年补录。"
    },
    # 产险综合成本率（%）
    "cor_pc_pct": {
        "source": "中国平安年度报告摘要「财产保险业务·综合成本率」",
        "values": {2023: 100.7, 2024: 98.3, 2025: 96.8},
        "note": "2025 年车险综合成本率 95.8%，同比优化 2.3pp。"
    },
    # 保险资金综合投资收益率（%）
    "invest_yield_pct": {
        "source": "中国平安年度报告摘要「保险资金投资组合·综合投资收益率」",
        "values": {2024: 5.8, 2025: 6.3},
        "note": "2025 年同比上升 0.5pp；近 10 年平均净投资收益率 4.8%、平均综合投资收益率 4.9%。"
    },
    # 股东回报规划比例承诺（2024-2026 年度）：公告原文《未来三年股东回报规划（2024-2026年度）》2024-03-22
    "dividend_commit": {
        "source": "《中国平安未来三年股东回报规划（2024-2026年度）》（2024-03-22 公告）",
        "values": {"2024-2026": {"low": 20, "high": 50, "basis": "上年度经审计归母净利润", "ann_date": "2024-03-22"}},
        "note": "原文：每一盈利年度在当年可分配利润为正值且偿付能力达标前提下，每年分红金额原则上为上年度经审计归母净利润的 20%-50%。2024 年 36.7%、2025 年 36.3%，均在区间内。"
    },
    # 集团营运 ROE（%）
    "op_roe_pct": {
        "source": "中国平安年度报告摘要「集团业绩·营运ROE」",
        "values": {2023: 12.5, 2024: 12.7, 2025: 12.7},
        "note": "营运 ROE = 归母营运利润 ÷ 平均归母股东权益（公司披露口径）。"
    },
    # 基本每股营运收益（元）
    "op_eps": {
        "source": "中国平安年度报告摘要「集团业绩·基本每股营运收益」",
        "values": {2023: 6.31, 2024: 6.89, 2025: 7.66},
        "note": "用于核对营运利润与股本口径。"
    },
    # 对外担保余额（亿元）：公告库未检索到具体余额披露 → 缺口
    "guarantee_yi": {
        "source": "中国平安公告/年报（未取得对外担保余额）",
        "values": {},
        "note": "公告库未见具体担保余额；按缺口处理，0.7 项不自动触发并在缺口列示。"
    },
    # 大股东质押率：腾讯/东财结构化接口未提供，公告库未见新增质押 → 缺口按 0 推断
    "pledge_ratio_pct": {
        "source": "中国平安公告（窗口内未见新增质押/平仓公告）",
        "values": {},
        "note": "质押率未在结构化接口；以公告关键词检索替代并列为缺口。"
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
        "a_div": a_div(),
        "consensus": consensus(),
        "kline": kline(),
        "bond10": bond10(),
        "cpi": cpi(),
        "announcements": announcements(),
        "peers": peers(),
    }
