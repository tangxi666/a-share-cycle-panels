#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
重建红利ETF（515180）面板的两个静态输入文件（panels/dividend/data/）

1) nav_515180.csv —— 分红派息明细（用于「减法式前复权」）
   源：天天基金 F10 分红送配页 https://fundf10.eastmoney.com/fhsp_515180.html
   字段（面板 adjust_for_dividend 只用到 date / div）：
       date = 除息日（对除息日之前的价格减去该笔分红）
       div  = 每份分红金额（元） = 页面「每10份派现金X元」/ 10
   2020~2026 共 7 次：0.051 / 0.051 / 0.044 / 0.062 / 0.063 / 0.061 / 0.061

2) valuation_monthly.csv —— 中证红利（000922）月度估值背景（2011-07 起）
   源：中证指数官网行情接口（含滚动市盈率与成交金额）
       https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode=000922
       https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode=000985
       10Y 国债：乐咕乐股（china-10-year-bond-yield-data，失败时退回 baijiu 缓存）
   字段：
       date    月末最后一个交易日
       close   中证红利指数收盘
       pe      滚动市盈率（官方 peg）
       bond10  10 年期国债月度收益率（%）
       ey      盈利收益率 = 100 / pe（%）
       spread  ey − bond10（百分点）
       crowd   中证红利成交额 / 中证全指成交额（%，当月日均）

用法：
    python tools/build_dividend_inputs.py            # 两个文件都重建
    python tools/build_dividend_inputs.py --nav      # 只重建 nav
    python tools/build_dividend_inputs.py --val      # 只重建 valuation_monthly
"""

import argparse
import csv
import hashlib
import http.cookiejar
import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "panels", "dividend", "data")

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36")


def _open(req, timeout=30):
    """默认 SSL；本机证书链异常时退回 unverified（与其它面板本地调试一致）。"""
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.URLError as e:
        if isinstance(getattr(e, "reason", None), ssl.SSLCertVerificationError) or \
                "CERTIFICATE_VERIFY_FAILED" in str(e):
            ctx = ssl._create_unverified_context()
            return urllib.request.urlopen(req, timeout=timeout, context=ctx)
        raise


def _get(url, referer=None, timeout=30):
    h = {"User-Agent": UA}
    if referer:
        h["Referer"] = referer
    with _open(urllib.request.Request(url, headers=h), timeout) as r:
        return r.read()


# ---------------------------------------------------------------------------
# 1) 分红明细 → nav_515180.csv
# ---------------------------------------------------------------------------
def build_nav():
    html = _get("https://fundf10.eastmoney.com/fhsp_515180.html",
                "https://fund.eastmoney.com/").decode("utf-8", "ignore")
    # <tr><td>2026年</td><td>权益登记日</td><td>除息日</td><td>每10份派现金0.6100元</td>...
    rows = re.findall(
        r"<tr>\s*<td>\d{4}年</td>\s*<td>(\d{4}-\d{2}-\d{2})</td>\s*"
        r"<td>(\d{4}-\d{2}-\d{2})</td>\s*<td>每10份派现金([\d.]+)元</td>",
        html)
    out = []
    seen = set()
    for _reg, ex, amt in rows:
        if ex in seen:
            continue
        seen.add(ex)
        out.append((ex, round(float(amt) / 10.0, 6)))
    out.sort()
    if not out:
        raise RuntimeError("未解析到 515180 分红明细（页面结构可能变化）")
    os.makedirs(DATA, exist_ok=True)
    p = os.path.join(DATA, "nav_515180.csv")
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["date", "div"])
        for d, v in out:
            w.writerow([d, f"{v:.6f}".rstrip("0").rstrip(".")])
    print(f"[nav] {p}  {len(out)} 笔分红  {out[0][0]} ~ {out[-1][0]}  "
          f"合计 {sum(v for _, v in out):.3f}")
    return out


# ---------------------------------------------------------------------------
# 2) 估值背景 → valuation_monthly.csv
# ---------------------------------------------------------------------------
def _csindex_perf(code, start="20110601"):
    q = urllib.parse.urlencode({
        "indexCode": code,
        "startDate": start,
        "endDate": datetime.now().strftime("%Y%m%d"),
    })
    url = "https://www.csindex.com.cn/csindex-home/perf/index-perf?" + q
    last = None
    for k in range(3):
        try:
            raw = _get(url, "https://www.csindex.com.cn/")
            j = json.loads(raw)
            data = j.get("data") or []
            if data:
                return pd.DataFrame(data)
            raise RuntimeError(f"空数据: {j}")
        except Exception as e:
            last = e
            time.sleep(2 * (k + 1))
    raise last


def _bond10_monthly():
    """乐咕乐股 10Y 国债月度（%）；失败退回 baijiu 缓存。"""
    try:
        tok = hashlib.md5(datetime.now().date().isoformat().encode()).hexdigest()
        cj = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        for pg in ("hs300-pb",):
            try:
                op.open(urllib.request.Request(
                    f"https://legulegu.com/stockdata/{pg}",
                    headers={"User-Agent": UA}), timeout=25).read()
            except Exception:
                pass
            time.sleep(0.5)
        u = (f"https://legulegu.com/stockdata/china-10-year-bond-yield-data"
             f"?token={tok}")
        req = urllib.request.Request(u, headers={
            "User-Agent": UA,
            "Referer": "https://legulegu.com/stockdata/china-10-year-bond-yield"})
        arr = json.loads(op.open(req, timeout=30).read())
        m = {x["date"][:7]: float(x["debtInterestRate"])
             for x in arr if x.get("debtInterestRate")}
        if m:
            print(f"[bond] 乐咕 {len(m)} 个月，最新 {max(m)} = {m[max(m)]}")
            return m
    except Exception as e:
        print(f"[warn] 乐咕 10Y 国债抓取失败({type(e).__name__}: {e})，尝试本地缓存")
    for cand in (os.path.join(ROOT, "panels", "baijiu", "cache", "baijiu_bond10y.json"),
                 os.path.join(ROOT, "cache", "bond10y.json")):
        if os.path.exists(cand):
            m = json.load(open(cand, encoding="utf-8"))
            m = {k: float(v) for k, v in m.items() if v is not None}
            print(f"[bond] 缓存 {cand} {len(m)} 个月，最新 {max(m)} = {m[max(m)]}")
            return m
    raise RuntimeError("拿不到 10Y 国债月度数据")


def build_val():
    d922 = _csindex_perf("000922")
    d985 = _csindex_perf("000985")
    for df in (d922, d985):
        df["d"] = pd.to_datetime(df["tradeDate"], format="%Y%m%d")
        df.set_index("d", inplace=True)
        for c in ("close", "tradingValue", "peg"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df = pd.DataFrame({
        "close": d922["close"],
        "pe": d922["peg"],
        "amt922": d922["tradingValue"],
        "amt985": d985["tradingValue"],
    })
    df["ratio"] = df["amt922"] / df["amt985"] * 100.0
    bond = _bond10_monthly()

    rows = []
    df["m"] = df.index.strftime("%Y-%m")
    for m, g in df.groupby("m", sort=True):
        if m < "2011-07":          # 官方 peg 自 2011-06-28 起，2011-06 为不完整月
            continue
        g = g.dropna(subset=["pe", "close"])
        if g.empty:
            continue
        last = g.iloc[-1]
        b = bond.get(m)
        if b is None:                      # 缺失时沿用前值/后值
            prev = [bond[k] for k in bond if k <= m]
            b = bond[max(prev)] if prev else None
        if b is None:
            continue
        pe = round(float(last["pe"]), 2)
        ey = round(100.0 / pe, 2)
        spread = round(ey - b, 2)
        crowd = round(float(g["ratio"].mean()), 2)
        rows.append({
            "date": g.index[-1].strftime("%Y-%m-%d"),
            "close": round(float(last["close"]), 2),
            "pe": pe,
            "spread": spread,
            "bond10": round(b, 3),
            "ey": ey,
            "crowd": crowd,
        })
    if not rows:
        raise RuntimeError("估值月度表为空")
    p = os.path.join(DATA, "valuation_monthly.csv")
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["date", "close", "pe", "spread",
                                           "bond10", "ey", "crowd"])
        w.writeheader()
        w.writerows(rows)
    last = rows[-1]
    print(f"[val] {p}  {len(rows)} 个月  {rows[0]['date']} ~ {last['date']}  "
          f"PE {last['pe']}  spread {last['spread']}  crowd {last['crowd']}%  "
          f"bond10 {last['bond10']}")
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nav", action="store_true")
    ap.add_argument("--val", action="store_true")
    a = ap.parse_args()
    os.makedirs(DATA, exist_ok=True)
    if not a.nav and not a.val:
        build_nav()
        build_val()
    else:
        if a.nav:
            build_nav()
        if a.val:
            build_val()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"!! 失败: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
