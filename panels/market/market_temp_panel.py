#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
市场宽度与资金温度（A股温度计）· 计算脚本

指标：
  ① 量能       全市场成交额 = 沪市 + 深市 + 北交所全部股票日成交额
               （与同花顺 App 大盘页「总成交额」同口径）+ 20日均 + 250日分位
               ＋ 换手率 = 成交额 ÷ 流通市值（东财两融口径，2022-04 起）
  ② 杠杆       两融余额 / 占流通市值 / 20日·60日变化 / 融资买入额占成交比（东财 RPTA_RZRQ_LSHJ）
  ③ 结构强弱   中证2000÷沪深300 / 300成长÷300价值 / 中证红利÷300成长（全部中证官网指数，2014 起）
  ④ 行业涨幅榜 申万三级行业（336 个）：5日 / 10日 / 20日 涨幅前五（申万宏源 index_analysis_report 批量拉取）
  ＋ 长周期：中证全指月K（2005-01 起，MA12 年线 / MA60 五年线；当月未走完标题标 *）—— 替代同花顺「平均股价 830000」

展示（图/表/徽章）由 panels/market/adapter.py + template.html 负责；本脚本只负责取数、计算与状态判定。
徽章 = 量能 · 杠杆 · 风格（红利/成长 × 成长/价值）· 大小盘；各维度状态由 state_of() 按当前数据实时判定。

已剔除：
  × 行业广度（上涨行业占比、站上60日线占比）→ 太粗（仅 31 个一级行业），改为三级行业 5/10/20日涨幅榜
  × 估值与波动（PE / PB / 20日已实现波动率）→ 慢变量、参考价值低，且不再依赖韭圈儿 PB 源
  × 中证全指 000985 官方成交额当「全A成交额」：000985 成交额只含其样本股（不含北交所、ST 等），
    比全市场总成交额低约 4%（2026-12-24：11,659 亿 vs 全市场 12,058 亿）→ 量能改用全市场成交额
  × 前5行业成交占比、行业成交额：申万 bargainamount 口径异常（31 行业合计约 918 亿，全 A 成交 12,739 亿）
  × 行业20日收益离散度：样本过小、噪声大
  × 新浪行情源（沪深300 / 创业板指）：仅 900 日截断，改用中证官网 000300 / 000918 等

数据源
  腾讯行情 newfqkline（sh000001 上证综指 / sz399106 深证综指 / bj899050 北证50 日成交额 → 合成全市场成交额）
  中证指数官网 index-perf（000985 / 000300 / 932000 / 000918 / 000919 / 000922）
  申万宏源 index_analysis_report（三级 / 二级行业各一次拉取全行业近 50 天）
  东方财富数据中心 RPTA_RZRQ_LSHJ（两融历史，2010-03 起）
  清洗：中证序列会剔除节假日重复填充行（如周六 2026-11-14 与 11-16 数值完全相同）

用法
  python panels/market/market_temp_panel.py           # 用当天缓存，缺则抓取，打印指标读数
  python panels/market/market_temp_panel.py --force   # 强制重抓
"""

import argparse
import concurrent.futures as cf
import json
import os
import ssl
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36")


# ══════════════════════════════════════════════════════════════════════
# 取数
# ══════════════════════════════════════════════════════════════════════

def _open(req, timeout=40):
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except Exception as e:
        msg = str(getattr(e, "reason", e))
        if isinstance(e, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in msg:
            return urllib.request.urlopen(
                req, timeout=timeout, context=ssl._create_unverified_context())
        raise


def _fresh(path):
    """缓存 1 小时内有效：避免盘前/盘中抓的缓存被 16:00 定时任务当成当日数据复用。"""
    if not os.path.exists(path):
        return False
    age = datetime.now() - datetime.fromtimestamp(os.path.getmtime(path))
    return age.total_seconds() < 3600


def load_cached(name, fn, force=False):
    """当天缓存优先；过期则抓取，失败退回旧缓存。"""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, name)
    old = None
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as fh:
                old = json.load(fh)
        except Exception:
            old = None
        if old is not None and not force and _fresh(p):
            return old
    try:
        obj = fn()
    except Exception as e:
        print(f"  ! {name} 抓取失败: {type(e).__name__}: {e}")
        obj = None
    if obj is not None:
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False)
        os.replace(tmp, p)
        return obj
    if old is not None:
        print(f"  ! {name} 沿用旧缓存")
        return old
    raise RuntimeError(f"{name} 无可用数据")


CS_BASE = "https://www.csindex.com.cn/csindex-home/perf/index-perf?"
# 2014 起的指数全量约 3155 行、2005 起的 000985 约 5338 行；明显更少说明响应被截断
MIN_CS_ROWS = 2000


def _cs_rows(code, start, end, tries=3):
    """请求中证官网 index-perf；`_` 时间戳打破 CDN 缓存。"""
    q = urllib.parse.urlencode({"indexCode": code, "startDate": start,
                                "endDate": end, "_": str(int(time.time() * 1000))})
    url = CS_BASE + q
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Referer": "https://www.csindex.com.cn/",
                "Accept": "application/json, text/plain, */*"})
            with _open(req, 45) as r:
                j = json.loads(r.read())
            rows = []
            for x in (j.get("data") or []):
                if x.get("open") is None or x.get("close") is None:
                    continue
                rows.append({
                    "d": str(x["tradeDate"])[:8],
                    "o": float(x["open"]), "h": float(x["high"]),
                    "l": float(x["low"]), "c": float(x["close"]),
                    "pe": None if x.get("peg") is None else float(x["peg"]),
                    "tv": None if x.get("tradingValue") is None else float(x["tradingValue"]),
                })
            if not rows:
                raise RuntimeError("empty rows")
            return rows
        except Exception as e:
            last = e
            time.sleep(2 + 2 * i)
    raise RuntimeError(str(last))


def _clean_cs_rows(rows):
    """剔除非交易日 / 节假日重复填充行（中证官网偶发）。

    实测中证官网会把下一交易日的数据原样复制到节假日：
      · 2026-11-14（周六）与 2026-11-16 完全一致
      · 2005-01-01 与 2005-01-04、2014-01-01 与 2014-01-02 完全一致
    若不剔除，序列会多出"交易日"，使按行数取窗口的 250 日分位、60 日涨跌等
    整体错位一天（如小盘/大盘 60 日会被算成 59 个交易日的涨跌）。
    规则：先丢周末；再丢弃与下一行 o/h/l/c/tv 完全相同的行（留真实交易日）。
    """
    rows = [r for r in rows if pd.Timestamp(r["d"]).weekday() < 5]
    out = []
    for i, r in enumerate(rows):
        nxt = rows[i + 1] if i + 1 < len(rows) else None
        if nxt is not None and all(r[k] == nxt[k] for k in ("o", "h", "l", "c", "tv")):
            continue
        out.append(r)
    return out


def fetch_csindex(code, start="20050101", tries=3):
    """全历史 + 近 40 天短区间两段抓取后合并。

    实测中证官网大区间请求（startDate=20050101）会被 CDN 缓存成 1~2 天前的快照
    （盘后仍只到 T-2），而短区间请求是新数据；因此用短区间结果覆盖最近几日。
    """
    end = datetime.now().strftime("%Y%m%d")
    tail_start = (datetime.now() - timedelta(days=40)).strftime("%Y%m%d")
    full = _cs_rows(code, start, end, tries)
    if len(full) < 100:
        raise RuntimeError("too few rows")
    by_d = {r["d"]: r for r in full}
    try:
        for r in _cs_rows(code, tail_start, end, 2):
            by_d[r["d"]] = r
    except Exception as e:
        print(f"  ! {code} 尾部补抓失败，沿用全量快照: {e}")
    rows = _clean_cs_rows([by_d[k] for k in sorted(by_d)])
    if len(rows) < MIN_CS_ROWS:
        raise RuntimeError(f"too few rows after clean: {len(rows)}")
    # 防 CDN 截断：000985 须从 2005-01 起、其余须从 2014-01 起；末行需为近期交易日
    exp_first = "20050110" if start == "20050101" else "20140110"
    if rows[0]["d"] > exp_first:
        raise RuntimeError(f"历史被截断: first={rows[0]['d']} expected<={exp_first}")
    if (datetime.now() - pd.Timestamp(rows[-1]["d"])).days > 20:
        raise RuntimeError(f"末行过旧: {rows[-1]['d']}")
    return {"code": code, "rows": rows}


SW_API = ("https://www.swsresearch.com/institute-sw/api/"
          "index_analysis/index_analysis_report/")
SW3_LOOKBACK_DAYS = 55      # 拉近 55 个自然日（≈37 个交易日），够算 20 日涨幅


def fetch_sw(index_type, min_items, prefix, tries=3):
    """申万行业指数（二级 / 三级）近 1 个多月收盘价：接口不带 swindexcode 时按页返回全部行业。

    三级行业代码 85xxxx，二级行业代码 801xxx。
    """
    last = None
    for attempt in range(tries):
        try:
            start = (datetime.now() - timedelta(days=SW3_LOOKBACK_DAYS)).strftime("%Y-%m-%d")
            rows, page = [], 1
            while True:
                q = {"page": str(page), "page_size": "5000", "index_type": index_type,
                     "start_date": start, "end_date": datetime.now().strftime("%Y-%m-%d"),
                     "type": "DAY"}
                req = urllib.request.Request(SW_API + "?" + urllib.parse.urlencode(q), headers={
                    "User-Agent": UA, "Referer": "https://www.swsresearch.com/institute_sw/home"})
                with _open(req, 45) as r:
                    j = json.loads(r.read())
                d = j.get("data") or {}
                res = d.get("results") or []
                rows += res
                if len(res) < 5000:
                    break
                page += 1
                if page > 10:          # 约 5 万行；正常 55 天×470 个行业只需 4 页
                    raise RuntimeError(f"{index_type} 分页超过 10 页，拒绝静默截断")
            items = {}
            for x in rows:
                code = str(x.get("swindexcode") or "")
                if not code.startswith(prefix):
                    continue
                it = items.setdefault(code, {"name": x["swindexname"], "rows": {}})
                it["rows"][str(x["bargaindate"])[:10]] = float(x["closeindex"])
            out_items = {}
            for code, v in items.items():
                if len(v["rows"]) < 21:
                    continue
                ser = sorted(v["rows"].items())
                out_items[code] = {"name": v["name"], "rows": [[d, c] for d, c in ser]}
            if len(out_items) < min_items or not rows:
                raise RuntimeError(f"{index_type} too few: items={len(out_items)} rows={len(rows)}")
            dates = sorted({str(x["bargaindate"])[:10] for x in rows})
            if (datetime.now() - pd.Timestamp(dates[-1])).days > 20:
                raise RuntimeError(f"{index_type} 末行过旧: {dates[-1]}")
            # 当日数据需覆盖足够多行业，否则视为接口只返回了部分行业 / 部分日期
            fresh_n = sum(1 for v in out_items.values() if v["rows"][-1][0] == dates[-1])
            if fresh_n < min_items:
                raise RuntimeError(f"{index_type} 当日覆盖不足: {fresh_n}/{len(out_items)} @ {dates[-1]}")
            return {"asof": dates[-1], "rows": len(rows), "items": out_items}
        except Exception as e:
            last = e
            time.sleep(2 + attempt * 2)
    raise RuntimeError(f"{index_type}: {last}")


def fetch_margin(tries=3):
    base = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    last = None
    for attempt in range(tries):
        try:
            rows, page, pages = [], 1, None
            while True:
                q = {"reportName": "RPTA_RZRQ_LSHJ", "columns": "ALL",
                     "pageNumber": str(page), "pageSize": "500",
                     "sortColumns": "DIM_DATE", "sortTypes": "-1",
                     "source": "WEB", "client": "WEB"}
                req = urllib.request.Request(base + "?" + urllib.parse.urlencode(q), headers={
                    "User-Agent": UA, "Referer": "https://data.eastmoney.com/rzrq/total.html"})
                with _open(req, 30) as r:
                    j = json.loads(r.read())
                res = j.get("result") or {}
                if pages is None:
                    pages = int(res.get("pages") or 1)
                rows += res.get("data") or []
                if page >= pages:
                    break
                page += 1
                time.sleep(0.3)
            # 按日期去重（幂等）：重复日期若保留，会让 20/60 日窗口整体错位一天
            by_d = {}
            for x in rows:
                d = str(x["DIM_DATE"])[:10]
                by_d[d] = {"d": d,
                           "rzrqye": float(x["RZRQYE"]) if x.get("RZRQYE") is not None else None,
                           "ltsz": float(x["LTSZ"]) if x.get("LTSZ") is not None else None,
                           "rzmre": float(x["RZMRE"]) if x.get("RZMRE") is not None else None}
            out = [by_d[k] for k in sorted(by_d)]
            if len(out) < 1000 or out[0]["d"] > "2011-01-01":
                raise RuntimeError(f"margin 序列不完整: n={len(out)} first={out[0]['d'] if out else None}")
            if (datetime.now() - pd.Timestamp(out[-1]["d"])).days > 30:
                raise RuntimeError(f"margin 末行过旧: {out[-1]['d']}")
            return {"rows": out}
        except Exception as e:
            last = e
            time.sleep(2 + attempt * 2)
    raise RuntimeError(f"margin: {last}")


TX_KLINE = ("https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
            "?param={code},day,,,{lmt},qfq")
MKT_PARTS = (("sh000001", "上证综指"), ("sz399106", "深证综指"), ("bj899050", "北证50"))
MKT_LMT = 2000          # 腾讯单次上限 2000 根（约 8 年），确保覆盖 2022-04-29 北证50 上市以来完整序列
MIN_MKT_ROWS = 900      # 2022-04 至今约 1100 个交易日


def _tx_kline(code, lmt=MKT_LMT, tries=3):
    """腾讯行情日K：返回 {YYYY-MM-DD: 成交额（亿元）}。数组第 9 位（下标 8）为成交额，单位万元。"""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(TX_KLINE.format(code=code, lmt=lmt), headers={
                "User-Agent": UA, "Referer": "https://gu.qq.com/"})
            with _open(req, 30) as r:
                j = json.loads(r.read())
            d = (j.get("data") or {}).get(code) or {}
            arr = d.get("day") or d.get("qfqday") or []
            out = {}
            for x in arr:
                if len(x) < 9 or x[8] in (None, ""):
                    continue
                out[str(x[0])[:10]] = float(x[8]) / 1e4      # 万元 → 亿元
            if not out:
                raise RuntimeError("empty kline")
            return out
        except Exception as e:
            last = e
            time.sleep(2 + 2 * i)
    raise RuntimeError(f"{code}: {last}")


def fetch_mkt_tv():
    """全市场 A 股日成交额（亿元）= 上证综指 + 深证综指 + 北证50 的日成交额。

    口径 = 沪市 + 深市 + 北交所全部股票成交额，即同花顺 App 大盘页「总成交额」。
    已与同花顺全A(沪深京) 883957 的日成交额逐日核对：近 722 个交易日平均差 3 亿、
    近月差 1~2 亿（相对误差 ≤0.02%）；而中证全指 000985 的官方成交额（旧口径）
    只含其样本股（不含北交所、ST 等），比全市场低约 4%，不能当「全A成交额」。
    北证50 自 2022-04-29 才有数据，合成序列自该日起（约 1100 个交易日，够 250 日分位与 500 日图）。
    """
    parts = {code: _tx_kline(code) for code, _ in MKT_PARTS}
    days = sorted(set.intersection(*(set(v) for v in parts.values())))
    by_d = {}
    for d in days:
        if pd.Timestamp(d).weekday() >= 5:
            continue
        rec = {"d": d.replace("-", ""),
               "tv": round(sum(parts[c][d] for c, _ in MKT_PARTS), 2)}
        for c, _ in MKT_PARTS:
            rec[c] = round(parts[c][d], 2)
        by_d[rec["d"]] = rec
    rows = [by_d[k] for k in sorted(by_d)]
    if len(rows) < MIN_MKT_ROWS:
        raise RuntimeError(f"mkt_tv too few rows: {len(rows)}")
    if any(r["tv"] <= 0 for r in rows):
        raise RuntimeError("mkt_tv 存在非正成交额")
    if (datetime.now() - pd.Timestamp(rows[-1]["d"])).days > 15:
        raise RuntimeError(f"mkt_tv 末行过旧: {rows[-1]['d']}")
    if rows[0]["d"] > "20220430":
        raise RuntimeError(f"mkt_tv 起点过晚: {rows[0]['d']}（应覆盖 2022-04-29 起，否则「2022年以来」分位失真）")
    return {"rows": rows}


# ══════════════════════════════════════════════════════════════════════
# 加载数据
# ══════════════════════════════════════════════════════════════════════

CS_CODES = {
    "000985": ("20050101", "中证全指"),
    "000300": ("20140101", "沪深300"),
    "932000": ("20140101", "中证2000"),
    "000918": ("20140101", "300成长"),
    "000919": ("20140101", "300价值"),
    "000922": ("20140101", "中证红利"),
}


def load_all(force=False):
    tasks = {}
    for code, (start, _) in CS_CODES.items():
        tasks[f"cs_{code}.json"] = (lambda c=code, s=start: fetch_csindex(c, s))
    tasks["margin.json"] = fetch_margin
    tasks["mkt_tv.json"] = fetch_mkt_tv
    tasks["sw3.json"] = lambda: fetch_sw("三级行业", 250, "85")
    tasks["sw2.json"] = lambda: fetch_sw("二级行业", 100, "801")
    res = {}
    with cf.ThreadPoolExecutor(max_workers=4) as ex:
        futs = {k: ex.submit(load_cached, k, fn, force) for k, fn in tasks.items()}
        for k, f in futs.items():
            res[k] = f.result()
    return res


def _df(rows):
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["d"])
    return df.set_index("date").sort_index()


def pct_in(s, window):
    s = s.dropna()
    w = s.iloc[-window:]
    return float((w <= s.iloc[-1]).mean() * 100)


def pct_all(s):
    s = s.dropna()
    return float((s <= s.iloc[-1]).mean() * 100)


def _clean_ind(name):
    return str(name).replace("Ⅲ", "").replace("Ⅱ", "").strip()


# ══════════════════════════════════════════════════════════════════════
# 计算
# ══════════════════════════════════════════════════════════════════════

W = 500     # 图表窗口：最近 500 个交易日


def build(res):
    # 建库时再清洗一次：兼容历史缓存里已经写入了的伪交易日行（清洗幂等）
    cs = {c: _clean_cs_rows(res[f"cs_{c}.json"]["rows"]) for c in CS_CODES}
    d985 = _df(cs["000985"])
    st = {}
    st["asof"] = d985.index[-1].strftime("%Y-%m-%d")
    st["close"] = float(d985["c"].iloc[-1])
    st["chg"] = float((d985["c"].iloc[-1] / d985["c"].iloc[-2] - 1) * 100)

    # ---------- ① 量能：全市场成交额（沪市+深市+北交所，与同花顺「总成交额」同口径）+ 换手率 ----------
    mk = _df(res["mkt_tv.json"]["rows"])
    mk = mk[~mk.index.duplicated(keep="last")]
    tv = mk["tv"].astype(float).dropna()
    tv_ma20 = tv.rolling(20).mean()
    st["tv_last"] = float(tv.iloc[-1])
    st["tv_ma20"] = float(tv_ma20.iloc[-1])
    st["tv_pct250"] = pct_in(tv, 250)
    st["tv_asof"] = tv.index[-1].strftime("%Y-%m-%d")

    mg = _df(res["margin.json"]["rows"]).dropna(subset=["rzrqye", "ltsz", "rzmre"])
    mg = mg[~mg.index.duplicated(keep="last")]      # 兼容旧缓存中可能存在的重复日期
    mg["bal"] = mg["rzrqye"] / 1e8                          # 亿元
    mg["ratio"] = mg["rzrqye"] / mg["ltsz"] * 100           # 占流通市值 %
    # 成交额与两融按交易日对齐；两融 T+1 发布，所以换手率/融资买入占比截至 mg_date。
    # 若某天成交额缺数据，该日不参与这两项统计，避免整列变 NaN。
    tv_al = tv.reindex(mg.index).dropna()
    turn = (tv_al * 1e8 / mg.loc[tv_al.index, "ltsz"] * 100).dropna()   # 换手率 %
    mg["turn"] = turn
    st["to"] = float(turn.iloc[-1])
    st["to_date"] = turn.index[-1].strftime("%Y-%m-%d")
    st["to_pct250"] = pct_in(turn, 250)                    # 250日分位
    st["to_pct"] = pct_all(turn)                           # 2022-04（北证50 起）以来分位

    # ---------- ② 杠杆：两融 ----------
    buy = (mg.loc[tv_al.index, "rzmre"] / (tv_al * 1e8) * 100).dropna()   # 融资买入占成交 %
    mg["buy_share"] = buy
    st["mg_date"] = mg.index[-1].strftime("%Y-%m-%d")
    st["mg_bal"] = float(mg["bal"].iloc[-1])
    st["mg_ratio"] = float(mg["ratio"].iloc[-1])
    st["mg_ratio_pct"] = pct_all(mg["ratio"])
    st["mg_chg20"] = float((mg["bal"].iloc[-1] / mg["bal"].iloc[-21] - 1) * 100)
    st["mg_chg60"] = float((mg["bal"].iloc[-1] / mg["bal"].iloc[-61] - 1) * 100)
    st["mg_buy"] = float(buy.iloc[-1])
    st["mg_buy_ma20"] = float(buy.iloc[-20:].mean())
    # 融资买入占比需要「成交额 + 两融」两源同日；若两融日比成交额更新，须按实际共同末日标注
    st["mg_buy_date"] = buy.index[-1].strftime("%Y-%m-%d")

    # ---------- ③ 结构强弱（全部中证官网指数） ----------
    c300 = _df(cs["000300"])["c"]
    c2000 = _df(cs["932000"])["c"]
    cg = _df(cs["000918"])["c"]
    cv_ = _df(cs["000919"])["c"]
    cdiv = _df(cs["000922"])["c"]
    ratios = pd.concat({
        "s1": (c2000 / c300).dropna(),
        "s2": (cg / cv_).dropna(),
        "s3": (cdiv / cg).dropna(),
    }, axis=1).dropna()
    # 结构比值取五个指数共同的最新交易日（个别指数如 300 偶尔晚一天发布，故单列日期）
    st["st_asof"] = ratios.index[-1].strftime("%Y-%m-%d")
    r_stat = {}
    for k, nm in [("s1", "中证2000/沪深300"), ("s2", "300成长/300价值"), ("s3", "中证红利/300成长")]:
        r = ratios[k]
        r_stat[k] = {"name": nm, "last": float(r.iloc[-1]),
                     "chg20": float((r.iloc[-1] / r.iloc[-21] - 1) * 100),
                     "chg60": float((r.iloc[-1] / r.iloc[-61] - 1) * 100),
                     "pct250": pct_in(r, 250)}
    st["ratios"] = r_stat

    # ---------- ④ 行业涨幅榜（申万三级 + 二级） ----------
    def _rank_of(key, level_lab):
        sw = res[key]
        # 以行业代码为列（避免清洗后同名覆盖），逐行业排序去重，按各自序列计算区间涨幅
        sers, names = {}, {}
        for code, v in sw["items"].items():
            s_ = pd.Series({pd.Timestamp(d): c for d, c in v["rows"]}, dtype="float64")
            s_ = s_[~s_.index.duplicated(keep="last")].sort_index()
            if s_.empty:
                continue
            sers[str(code)] = s_
            names[str(code)] = _clean_ind(v["name"])
        # 最新日期取“多数行业共同的最新日”，避免个别行业多出一行把全表基准日带偏
        last_dates = [s.index[-1] for s in sers.values()]
        rk_last = max(set(last_dates), key=lambda d: (last_dates.count(d), d))
        R = pd.DataFrame(sers).loc[:rk_last].sort_index()
        # 只保留截至基准日、近 21 个交易日数据完整的行业（5/10/20 日涨幅都需要 21 个收盘价）
        tail = R.tail(21)
        valid = list(tail.columns[tail.notna().all()])
        if len(valid) < 5:
            raise RuntimeError(f"{key} 有效行业不足: {len(valid)} @ {rk_last.date()}")
        Rv = R[valid]
        last_close = Rv.iloc[-1]
        out = {"asof": rk_last.strftime("%Y-%m-%d"), "n": int(len(valid)), "label": level_lab}
        for key_n, n in (("w5", 5), ("w10", 10), ("w20", 20)):
            ret = (last_close / Rv.iloc[-1 - n] - 1) * 100
            top = ret.sort_values(ascending=False).head(5)
            out[key_n] = [{"name": str(names[k]), "ret": round(float(v), 1)} for k, v in top.items()]
        return out

    st["rank"] = _rank_of("sw3.json", "申万三级")
    st["rank2"] = _rank_of("sw2.json", "申万二级")

    # ---------- ⑤ 月K（中证全指） ----------
    m = d985.resample("ME").agg({"o": "first", "h": "max", "l": "min",
                                 "c": "last", "tv": "sum", "pe": "last"}).dropna(subset=["c"])
    m["ma12"] = m["c"].rolling(12).mean()
    m["ma60"] = m["c"].rolling(60).mean()
    st["m_first"] = m.index[0].strftime("%Y-%m")
    st["m_last"] = m.index[-1].strftime("%Y-%m")
    # 只有当最新数据所在月就是当前自然月、且当前尚未到该月最后一天时，才算「本月未完结」。
    # 旧逻辑 d985.index[-1] < m.index[-1] 会在月末最后几天（如 11-28 收盘、11-30 为周末）误标 *，
    # 并在已进入下月后把上月已收官月K仍标成未完结。
    today = pd.Timestamp(datetime.now().date())
    st["m_partial"] = bool(d985.index[-1].to_period("M") == today.to_period("M")
                           and today < m.index[-1])
    st["m_pct"] = pct_all(m["c"])
    st["m_hi"] = float(m["c"].max())
    st["m_hi_date"] = m["c"].idxmax().strftime("%Y-%m")
    st["m_dd"] = float((m["c"].iloc[-1] / m["c"].max() - 1) * 100)
    st["m_ma12"] = float(m["ma12"].iloc[-1])
    st["m_ma60"] = float(m["ma60"].iloc[-1])
    st["m_dev12"] = float((m["c"].iloc[-1] / m["ma12"].iloc[-1] - 1) * 100)
    st["m_dev60"] = float((m["c"].iloc[-1] / m["ma60"].iloc[-1] - 1) * 100)
    st["m_n"] = int(len(m))

    # ---------- 组装图表数据 ----------
    def arr(s, nd=2):
        return [None if (v is None or pd.isna(v)) else round(float(v), nd) for v in s]

    def dstr(idx):
        return [d.strftime("%Y-%m-%d") for d in idx]

    # ① 成交额 + 换手率
    t500 = tv.iloc[-W:]
    ch_tv = {"dates": dstr(t500.index), "values": arr(t500, 1),
             "ma20": arr(tv_ma20.iloc[-W:], 1),
             "turn": arr(mg["turn"].reindex(t500.index), 3)}

    # ② 两融
    mg500 = mg.iloc[-W:]
    ch_mg = {"dates": dstr(mg500.index),
             "bal": arr(mg500["bal"] / 10000.0, 3),        # 万亿
             "buy": arr(mg500["buy_share"], 2)}

    # ③ 结构（窗口内 rebase=100）
    r500 = ratios.iloc[-W:]
    rebase = r500 / r500.iloc[0] * 100
    ch_st = {"dates": dstr(r500.index),
             "s1": arr(rebase["s1"], 1), "s2": arr(rebase["s2"], 1), "s3": arr(rebase["s3"], 1)}

    # ⑤ 月K
    m_dates = [d.strftime("%Y-%m") for d in m.index]
    bars_m = [[round(float(o), 2), round(float(c), 2), round(float(l), 2), round(float(h), 2)]
              for o, h, l, c in zip(m["o"], m["h"], m["l"], m["c"])]
    pks = [("2007-09", "2007-09-30"), ("2015-05", "2015-05-31"),
           ("2021-12", "2021-12-31"), ("2026-06", "2026-06-30")]
    lows = [("2005-07", "2005-07-31"), ("2008-10", "2008-10-31"),
            ("2018-12", "2018-12-31"), ("2024-08", "2024-08-31")]
    ann = []
    for lab, ds in pks:
        v = float(m.loc[pd.Timestamp(ds), "c"])
        ann.append({"date": lab, "value": round(v, 2), "text": f"{lab} {v:,.0f}", "pos": "left"})
    for lab, ds in lows:
        v = float(m.loc[pd.Timestamp(ds), "c"])
        ann.append({"date": lab, "value": round(v, 2), "text": f"{lab} {v:,.0f}", "pos": "bottom"})
    ch_m = {"dates": m_dates, "bars": bars_m,
            "ma12": arr(m["ma12"], 1), "ma60": arr(m["ma60"], 1), "ann": ann}

    snap = {"tv": ch_tv, "mg": ch_mg, "st": ch_st, "month": ch_m,
            "meta": {"asof": st["asof"], "tv_asof": st["tv_asof"], "m_last": st["m_last"],
                     "m_partial": st["m_partial"], "rank_asof": st["rank"]["asof"],
                     "rank2_asof": st["rank2"]["asof"]}}
    return st, snap


STYLE_TH = 10.0      # 结构三组比值 60 日变化的强/弱阈值（对称）


def _style_of(d, g):
    """风格标签。d = 红利/成长 60日变化，g = 成长/价值 60日变化。

    比值上行代表分子跑赢分母：d>0 红利跑赢成长；g>0 成长跑赢价值。
    """
    if d >= STYLE_TH:
        if g <= -STYLE_TH:
            return "红利价值双强"        # 红利 > 成长 且 价值 > 成长
        return "红利强"
    if d <= -STYLE_TH:
        if g <= -STYLE_TH:
            return "价值强"              # 价值 > 成长 > 红利
        return "成长强"                  # 成长 > 红利 且 成长 >= 价值
    if g >= STYLE_TH:
        return "偏成长"                  # 成长 > 价值，红利与成长相当
    if g <= -STYLE_TH:
        return "偏价值"
    return "风格均衡"


def state_of(st):
    """各维度状态词 + 徽章（量能 / 杠杆 / 风格 / 大小盘 全部进入徽章）。"""
    # 量能：按成交额 250 日分位判定（换手率在结论文本中同步给出，仅供对照）
    if st["tv_pct250"] <= 20:
        tv_s = "地量区"
    elif st["tv_pct250"] >= 80:
        tv_s = "放量区"
    else:
        tv_s = "常态区"
    # 杠杆
    if st["mg_ratio_pct"] >= 70:
        mg_lvl = "高位"
    elif st["mg_ratio_pct"] <= 30:
        mg_lvl = "低位"
    else:
        mg_lvl = "中位"
    if st["mg_chg20"] > 1.5:
        mg_tr = "近20日回升"
    elif st["mg_chg20"] < -1.5:
        mg_tr = "近20日回落"
    else:
        mg_tr = "近20日走平"
    mg_s = f"{mg_lvl} · {mg_tr}"
    # 结构：风格（红利/成长 × 成长/价值） + 大小盘
    s3 = st["ratios"]["s3"]
    s2 = st["ratios"]["s2"]
    s1 = st["ratios"]["s1"]
    st_s = _style_of(s3["chg60"], s2["chg60"])
    if s1["chg60"] >= STYLE_TH:
        size_s = "小盘强"
    elif s1["chg60"] <= -STYLE_TH:
        size_s = "大盘强"
    else:
        size_s = "大小盘均衡"

    rk = st["rank"]
    w5, w10, w20 = rk["w5"], rk["w10"], rk["w20"]
    lead5 = "、".join(f"{x['name']} {x['ret']:+.1f}%" for x in w5[:3])
    lead10 = "、".join(f"{x['name']} {x['ret']:+.1f}%" for x in w10[:3])
    lead20 = "、".join(f"{x['name']} {x['ret']:+.1f}%" for x in w20[:3])

    badge = f"量能{tv_s} · 杠杆{mg_lvl} · {st_s} · {size_s}"
    short = f"交投{tv_s}，{st_s}；5日领涨 {w5[0]['name']} {w5[0]['ret']:+.1f}%"

    texts = {
        "tv": f"全市场成交额 {st['tv_last']:,.0f} 亿（20日均 {st['tv_ma20']:,.0f} 亿），"
              f"250日分位 {st['tv_pct250']:.1f}% → {tv_s}；"
              f"换手率（成交额÷流通市值，截至 {st['to_date'][5:]}）{st['to']:.2f}%"
              f"（250日分位 {st['to_pct250']:.1f}%；2022年以来 {st['to_pct']:.1f}% 分位，仅供对照）",
        "mg": f"两融余额（截至 {st['mg_date'][5:]}）{st['mg_bal']:,.0f} 亿，占流通市值 {st['mg_ratio']:.2f}%"
              f"（2010年以来 {st['mg_ratio_pct']:.1f}% 分位），20日 {st['mg_chg20']:+.1f}%、"
              f"60日 {st['mg_chg60']:+.1f}% → {mg_s}；"
              f"融资买入占成交（截至 {st['mg_buy_date'][5:]}）{st['mg_buy']:.1f}%（20日均 {st['mg_buy_ma20']:.1f}%）",
        "st": f"截至 {st['st_asof'][5:]}：红利/成长 60日 {s3['chg60']:+.1f}%（比值250日 {s3['pct250']:.1f}% 分位）；"
              f"成长/价值 60日 {s2['chg60']:+.1f}%（比值250日 {s2['pct250']:.1f}% 分位）；"
              f"小盘/大盘 20日 {s1['chg20']:+.1f}%、60日 {s1['chg60']:+.1f}% → {st_s} · {size_s}",
        "rank": f"申万三级行业 {rk['n']} 个（截至 {rk['asof']}）：5日领先 {lead5}；"
                f"10日领先 {lead10}；20日领先 {lead20}，"
                f"二级 {st['rank2']['n']} 个（截至 {st['rank2']['asof']}）5日领先 " +
                "、".join(f"{x['name']} {x['ret']:+.1f}%" for x in st["rank2"]["w5"][:3]),
    }

    return {"badge": badge, "short": short,
            "states": {"tv": tv_s, "mg": mg_s, "mg_lvl": mg_lvl, "st": st_s, "size": size_s},
            "texts": texts}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    res = load_all(force=a.force)
    st, snap = build(res)

    print(f"asof {st['asof']}  中证全指 {st['close']:,.2f} ({st['chg']:+.2f}%)")
    print(f"量能: 全市场成交 {st['tv_last']:,.1f}亿(截至{st['tv_asof']})  20日均 {st['tv_ma20']:,.1f}  250日分位 {st['tv_pct250']:.1f}%  换手 {st['to']:.3f}% ({st['to_pct250']:.1f}%分位/250日, {st['to_pct']:.1f}%分位/2022起)")
    print(f"杠杆: 两融 {st['mg_bal']:,.0f}亿  占流通市值 {st['mg_ratio']:.2f}% ({st['mg_ratio_pct']:.1f}%分位)  20日 {st['mg_chg20']:+.1f}%  60日 {st['mg_chg60']:+.1f}%  买入占比 {st['mg_buy']:.2f}% (20日均 {st['mg_buy_ma20']:.2f}%)")
    for k in ("s1", "s2", "s3"):
        r = st["ratios"][k]
        print(f"结构 {r['name']}: 20日 {r['chg20']:+.1f}%  60日 {r['chg60']:+.1f}%  250日分位 {r['pct250']:.1f}%")
    print(f"行业榜（申万三级 {st['rank']['n']} 个，截至 {st['rank']['asof']}）:")
    for key, lab in (("w5", "5日"), ("w10", "10日"), ("w20", "20日")):
        print("  " + lab + " 前五: " + "  ".join(f"{x['name']} {x['ret']:+.1f}%" for x in st["rank"][key]))
    print(f"月K: {st['m_first']}~{st['m_last']} 共 {st['m_n']} 根; 分位 {st['m_pct']:.1f}%  回撤 {st['m_dd']:+.1f}%  MA12 {st['m_dev12']:+.1f}%  MA60 {st['m_dev60']:+.1f}%")
    print(f"状态: {state_of(st)['badge']}")


if __name__ == "__main__":
    main()
