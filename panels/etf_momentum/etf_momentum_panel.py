#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ETF 动量策略 · 回测跟踪面板（策略主题）

策略规则
  · 池子：创业板ETF易方达(159915) / 红利ETF广发(159589) / 黄金ETF易方达(159934)
  · 信号：每个交易日收盘，计算三只 ETF 近 20 个交易日涨幅（复权收盘价 / 20 个交易日前收盘 - 1），
          涨幅最高者即为目标持仓；并列时优先保留当前持仓，否则按池子顺序。
  · 交易：T 日收盘按 T 日收盘价调仓（T 日收盘价计算信号、同时按该收盘价成交）：
          目标 != 当前持仓 → 卖出当前持仓、用全部资金买入目标；目标 == 当前持仓 → 继续持有；永不空仓。
  · 资金：初始 100,000 元；买入按 100 份整数倍（LOT_SIZE，可改 1）；双边佣金 万三（FEE_RATE，可改 0）；
          不足一手/一手的零钱留存现金，逐日统计。
  · 价格：前复权收盘价（自建：腾讯不复权日K + 天天基金分红送配数据），复权价保留 4 位小数并用于全部计算。

数据源
  · 腾讯行情 newfqkline（不复权日K）
  · 天天基金 fhsp 页（分红送配 / 份额折算）

用法
  python panels/etf_momentum/etf_momentum_panel.py              # 抓数/回测 → out/ 下 Excel + HTML + snapshot.json
  python panels/etf_momentum/etf_momentum_panel.py --offline    # 只用本地缓存
  （导出到 web/ 由 export_snapshot.py 调 adapter.py 完成）
"""

import argparse
import json
import os
import re
import time
import urllib.request
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
OUT = os.path.join(HERE, "out")
os.makedirs(CACHE, exist_ok=True)
os.makedirs(OUT, exist_ok=True)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36")

# ══════════════════════════════════════════════════════════════════════
# 策略参数
# ══════════════════════════════════════════════════════════════════════
POOL = [
    {"code": "159915", "symbol": "sz159915", "name": "创业板ETF易方达", "short": "创业板ETF"},
    {"code": "159589", "symbol": "sz159589", "name": "红利ETF广发", "short": "红利ETF"},
    {"code": "159934", "symbol": "sz159934", "name": "黄金ETF易方达", "short": "黄金ETF"},
]
SYMS = [p["symbol"] for p in POOL]
SHORT = {p["symbol"]: p["short"] for p in POOL}
FULLNAME = {p["symbol"]: p["name"] for p in POOL}
CODE = {p["symbol"]: p["code"] for p in POOL}

LOOKBACK = 20                 # 动量窗口（交易日）
START_DATE = "2025-01-02"     # 回测起始日
INITIAL_CAPITAL = 100000.00   # 初始资金（元）
FEE_RATE = 0.0003             # 单边佣金费率（万三）；ETF 无印花税、无过户费，未设最低 5 元
LOT_SIZE = 100                # 买入最小单位：A股 ETF 1 手 = 100 份（改成 1 即按 1 份整数）
RAW_START = "2023-01-01"      # 行情抓取起点（2025-01-02 前需留足 20 日回看，另留足分红复权区间）

# 已知份额合并/折算（除权日、精确比例来自基金公告；页面上只显示 4 位小数）
KNOWN_SPLITS = {
    ("159934", "2025-09-19"): {
        "ex_date": "2025-09-22",
        "ratio": 0.948126035,   # 合并比例：1 份 → 0.948126035 份（易方达黄金ETF 2025-09-22 除权）
        "note": "易方达黄金ETF 份额合并 0.948126035，2025-09-22 除权",
    },
}

# 分红明细下限自检：防止分红页改版/抓空时静默按「无分红」计算（红利ETF 159589 为月度分红）
MIN_DIVS = {"159589": 20}

Q2 = Decimal("0.01")


# ══════════════════════════════════════════════════════════════════════
# 取数
# ══════════════════════════════════════════════════════════════════════
def _http(url, ref=None, timeout=25, tries=3):
    last = None
    for k in range(tries):
        try:
            headers = {"User-Agent": UA}
            if ref:
                headers["Referer"] = ref
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.8 * (k + 1))
    raise RuntimeError(f"请求失败 {url}: {last}")


def fetch_raw(symbol):
    """腾讯不复权日K（2000 根上限，自 RAW_START 起）。"""
    today = datetime.now().strftime("%Y-%m-%d")
    url = (f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?"
           f"param={symbol},day,{RAW_START},{today},2000,")
    j = json.loads(_http(url, ref="https://gu.qq.com/"))
    d = (j.get("data") or {}).get(symbol) or {}
    arr = d.get("day") or []
    if not arr:
        raise RuntimeError(f"{symbol} 无行情返回: {str(j)[:200]}")
    rows = []
    for r in arr:
        rows.append({
            "d": str(r[0]), "o": float(r[1]), "c": float(r[2]),
            "h": float(r[3]), "l": float(r[4]), "v": float(r[5]),
        })
    _validate_raw(symbol, rows)
    out = {"symbol": symbol, "fetched_at": datetime.now().isoformat(timespec="seconds"), "rows": rows}
    with open(os.path.join(CACHE, f"raw_{symbol}.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    return rows


def _validate_raw(symbol, rows):
    ds = [r["d"] for r in rows]
    if len(rows) < 300:
        raise RuntimeError(f"{symbol} 行情行数过少: {len(rows)}")
    if ds != sorted(ds) or len(ds) != len(set(ds)):
        raise RuntimeError(f"{symbol} 日期未严格递增或存在重复")
    age = (datetime.now() - datetime.strptime(ds[-1], "%Y-%m-%d")).days
    if age > 20:
        raise RuntimeError(f"{symbol} 末行过旧: {ds[-1]}（距今 {age} 天）")
    for r in rows:
        o, c, h, l = r["o"], r["c"], r["h"], r["l"]
        if min(o, c, h, l) <= 0 or l > min(o, c) + 1e-9 or h < max(o, c) - 1e-9:
            raise RuntimeError(f"{symbol} 行情异常行: {r}")
    for a, b in zip(rows[-320:], rows[-319:]):
        mv = b["c"] / a["c"] - 1
        if abs(mv) > 0.25:
            raise RuntimeError(f"{symbol} 单日异常波动 {a['d']}→{b['d']} {mv:+.1%}（若为份额折算请先登记 KNOWN_SPLITS）")


DIV_RE = re.compile(
    r"<tr><td>\d{4}年</td><td>([\d-]+)</td><td>([\d-]+)</td><td>每10份派现金([\d.]+)元</td><td>([\d-]+)</td></tr>")
SPLIT_RE = re.compile(
    r"<tr><td>\d{4}年</td><td>([\d-]+)</td><td>(份额折算|份额分拆|份额合并)</td><td>1:([\d.]+)</td></tr>")


def fetch_fhsp(code):
    """天天基金分红送配页 → 分红（按除息日）与份额折算（按权益登记日）。"""
    html = _http(f"https://fundf10.eastmoney.com/fhsp_{code}.html", ref="https://fundf10.eastmoney.com/").decode("utf-8", "ignore")
    divs = []
    for rec, ex, per10, pay in DIV_RE.findall(html):
        divs.append({"record": rec, "ex": ex, "per_share": float(per10) / 10.0, "pay": pay})
    splits = []
    for rec, typ, ratio in SPLIT_RE.findall(html):
        splits.append({"record": rec, "type": typ, "ratio_page": ratio})
    return {"divs": divs, "splits": splits}


def load_events(dates, raw_close, offline=False):
    """合并缓存与线上分红/折算信息，生成复权事件（含乘数 k）。"""
    events = []
    adj_notes = []
    for p in POOL:
        code, sym = p["code"], p["symbol"]
        path = os.path.join(CACHE, f"fhsp_{code}.json")
        has_cache = os.path.exists(path)
        cached = {"divs": [], "splits": []}
        if has_cache:
            with open(path, encoding="utf-8") as f:
                cached = json.load(f)
        fresh = None
        if not offline:
            try:
                fresh = fetch_fhsp(code)
            except Exception as e:  # noqa: BLE001
                if not has_cache:
                    # 无缓存兜底时必须报错，不能把抓取失败当成「没有分红」静默算错
                    raise RuntimeError(f"{code} 分红页抓取失败且无本地缓存，无法确认分红/折算: {e}")
                print(f"[warn] {code} 分红页抓取失败，用缓存: {e}")
        src = fresh or cached
        # 并集（按除息日 / 登记日去重）
        divs = {x["ex"]: x for x in cached.get("divs", [])}
        for x in src.get("divs", []):
            divs[x["ex"]] = x
        splits = {x["record"]: x for x in cached.get("splits", [])}
        for x in src.get("splits", []):
            splits[x["record"]] = x
        merged = {"divs": [divs[k] for k in sorted(divs)], "splits": [splits[k] for k in sorted(splits)]}
        if len(merged["divs"]) < MIN_DIVS.get(code, 0):
            raise RuntimeError(
                f"{code} 分红明细仅 {len(merged['divs'])} 条（预期至少 {MIN_DIVS[code]} 条），"
                f"请检查天天基金 fhsp 页面结构或缓存")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, indent=1)

        first_d, last_d = dates[0], dates[-1]
        n_div = 0
        used_ex = []
        for x in merged["divs"]:
            ex = x["ex"]
            if ex <= first_d or ex > last_d:
                continue
            # 除息日必须是交易日；若不是，取其后第一个交易日
            k_eff = ex
            if k_eff not in raw_close.index:
                later = [d for d in raw_close.index if d > ex]
                if not later:
                    continue
                k_eff = later[0]
            prev = [d for d in raw_close.index if d < k_eff]
            if not prev:
                continue
            prev = prev[-1]
            p_prev = float(raw_close.at[prev, sym])
            per = float(x["per_share"])
            if not (0 < per < p_prev):
                raise RuntimeError(f"{code} 分红异常: {x} prev={p_prev}")
            k = (p_prev - per) / p_prev
            events.append({"symbol": sym, "type": "div", "ex": k_eff, "k": k,
                           "info": f"{code} 分红 {per:.4f} 元/份，除息日 {k_eff}"})
            n_div += 1
            used_ex.append(k_eff)
        if n_div:
            adj_notes.append(f"{p['short']} {code}：{n_div} 次现金分红已做前复权调整（{used_ex[0]} ~ {used_ex[-1]}）")
        for x in merged["splits"]:
            rec = x["record"]
            if rec < "2024-01-01":
                continue  # 早于行情起点的折算不影响回测
            key = (code, rec)
            if key not in KNOWN_SPLITS:
                raise RuntimeError(f"{code} 出现未登记的份额折算 {x}，请核对公告比例并补入 KNOWN_SPLITS")
            info = KNOWN_SPLITS[key]
            ex = info["ex_date"]
            if ex not in raw_close.index:
                raise RuntimeError(f"{code} 份额折算除权日 {ex} 不在行情内")
            events.append({"symbol": sym, "type": "split", "ex": ex, "k": 1.0 / info["ratio"],
                           "info": info["note"]})
            adj_notes.append(f"{p['short']} {code}：{info['note']}，已按 1/0.948126035 复权")
    return events, adj_notes


def build_adjusted(raw_close, events):
    """前复权：除权日前的价格乘以 k；结果保留 4 位小数。"""
    factor = pd.DataFrame(1.0, index=raw_close.index, columns=raw_close.columns)
    for ev in events:
        mask = factor.index < ev["ex"]
        factor.loc[mask, ev["symbol"]] = factor.loc[mask, ev["symbol"]] * ev["k"]
    adj = (raw_close * factor).round(4)
    return adj, factor


# ══════════════════════════════════════════════════════════════════════
# 回测引擎
# ══════════════════════════════════════════════════════════════════════
def _q2(x):
    return Decimal(x).quantize(Q2, rounding=ROUND_HALF_UP)


def run_backtest(adj):
    """逐日回测（全部金额用 Decimal 分位记账）。返回 rows / trades / equity。"""
    dates = list(adj.index)
    pos = {d: i for i, d in enumerate(dates)}
    bt_dates = [d for d in dates if d >= START_DATE]
    if not bt_dates:
        raise RuntimeError("无回测区间数据")
    # 首个回测日必须有 20 个交易日回看
    if pos[bt_dates[0]] < LOOKBACK:
        raise RuntimeError("回看数据不足 20 个交易日")

    fee_rate = Decimal(str(FEE_RATE))
    lot = int(LOT_SIZE)
    init = _q2(INITIAL_CAPITAL)

    cash = init
    hold = None
    shares = 0
    cost_total = Decimal("0.00")
    buy_price = None
    buy_date = None
    realized_cum = Decimal("0.00")
    prev_total = init
    peak = init
    trades = []
    open_idx = None
    rows = []
    equity = []
    ref0 = None

    def buy(code, px, day):
        nonlocal cash, hold, shares, cost_total, buy_price, buy_date, open_idx
        lots = int(cash / (px * lot * (Decimal("1") + fee_rate)))
        while True:
            sh = lots * lot
            amt = _q2(px * sh)
            fee = _q2(amt * fee_rate)
            if amt + fee <= cash or lots == 0:
                break
            lots -= 1
        if lots == 0:
            raise RuntimeError(f"{day} 可用现金 {cash} 不足买入一手 {SHORT[code]}（价 {px}）")
        cash -= amt + fee
        shares, cost_total, buy_price, buy_date, hold = sh, amt + fee, px, day, code
        trades.append({
            "id": len(trades) + 1, "symbol": code, "code": CODE[code], "name": FULLNAME[code],
            "buy_date": day, "buy_price": float(px), "shares": sh,
            "buy_amount": float(amt), "buy_fee": float(fee), "buy_total": float(amt + fee),
            "sell_date": None, "sell_price": None, "sell_amount": None, "sell_fee": None,
            "sell_net": None, "pnl": None, "ret": None, "hold_td": None, "hold_cd": None,
            "status": "open", "sell_buy_total": float(amt + fee),
        })
        open_idx = len(trades) - 1
        return fee

    def sell(px, day):
        nonlocal cash, shares, cost_total, hold, realized_cum, open_idx
        code = hold
        amt = _q2(px * shares)
        fee = _q2(amt * fee_rate)
        net = amt - fee
        pnl = net - cost_total
        cash += net
        realized_cum += pnl
        tr = trades[open_idx]
        tr.update({
            "sell_date": day, "sell_price": float(px), "sell_shares": shares, "sell_amount": float(amt),
            "sell_fee": float(fee), "sell_net": float(net), "pnl": float(pnl),
            "ret": float(pnl / Decimal(str(tr["buy_total"]))), "hold_td": pos[day] - pos[tr["buy_date"]],
            "hold_cd": (datetime.strptime(day, "%Y-%m-%d") - datetime.strptime(tr["buy_date"], "%Y-%m-%d")).days,
            "status": "closed",
        })
        hold, shares, cost_total, buy_price, buy_date, open_idx = None, 0, Decimal("0.00"), None, None, None
        return fee, pnl

    global_idx = {}  # date -> index in all dates
    for d in bt_dates:
        i = pos[d]
        px = {s: Decimal(str(adj.at[d, s])) for s in SYMS}
        chg1 = {s: round(float(adj.at[d, s] / adj.at[dates[i - 1], s] - 1), 6) for s in SYMS}
        chg20 = {s: round(float(adj.at[d, s] / adj.at[dates[i - LOOKBACK], s] - 1), 6) for s in SYMS}
        best = max(chg20.values())
        cands = [s for s in SYMS if chg20[s] >= best - 1e-12]
        sig = hold if hold in cands else cands[0]

        fee_today = Decimal("0.00")
        sell_pnl = None
        sell_code = None
        if hold is None:
            fee_today += buy(sig, px[sig], d)
            action = f"建仓 {SHORT[sig]}"
        elif sig != hold:
            old = hold
            f1, pnl = sell(px[old], d)
            sell_pnl, sell_code = pnl, old
            fee_today += f1
            fee_today += buy(sig, px[sig], d)
            action = f"卖出 {SHORT[old]} → 买入 {SHORT[sig]}"
        else:
            action = "持有"

        mv = _q2(px[hold] * shares) if hold else Decimal("0.00")
        total = cash + mv
        daily_pnl = total - prev_total
        floating = (mv - cost_total) if hold else Decimal("0.00")
        if total > peak:
            peak = total
        dd = float(total / peak - 1)   # 回撤：先更新历史峰值再算，≤ 0

        rows.append({
            "d": d,
            "px": {s: float(px[s]) for s in SYMS},
            "chg1": chg1, "chg20": chg20, "sig": sig, "hold": hold, "action": action,
            "shares": shares,
            "cost_price": float(cost_total / shares) if shares else None,
            "mv": float(mv), "cash": float(cash), "total": float(total),
            "pnl": float(daily_pnl), "ret": round(float(daily_pnl / prev_total), 6) if prev_total else 0.0,
            "cum_pnl": float(total - init), "cum_ret": round(float(total / init - 1), 6),
            "float_pnl": float(floating), "sell_pnl": (float(sell_pnl) if sell_pnl is not None else None),
            "sell_code": sell_code, "realized": float(realized_cum), "fee": float(fee_today),
            "dd": round(dd, 6),
        })
        if ref0 is None:
            ref0 = {s: float(adj.at[d, s]) for s in SYMS}
        equity.append({
            "d": d, "total": float(total),
            "bm": {s: round(float(adj.at[d, s] / ref0[s]), 6) for s in SYMS},
        })
        prev_total = total
        global_idx[d] = len(rows) - 1

    # 期末仍持有的交易
    if hold is not None and open_idx is not None:
        tr = trades[open_idx]
        tr["status"] = "open"
        tr["float_pnl"] = float(mv - cost_total)
        tr["float_ret"] = float((mv - cost_total) / Decimal(str(tr["buy_total"])))

    state = {
        "asof": bt_dates[-1], "rows": rows, "trades": trades, "equity": equity,
        "final": {"total": float(total), "cash": float(cash), "mv": float(mv), "hold": hold,
                  "shares": shares, "cost_price": float(cost_total / shares) if shares else None,
                  "float_pnl": float(mv - cost_total) if hold else 0.0,
                  "realized": float(realized_cum)},
    }
    return state


# ══════════════════════════════════════════════════════════════════════
# 年度汇总
# ══════════════════════════════════════════════════════════════════════
def _year_complete(year, asof):
    """年份是否已完结：早于数据所在年份；或数据已到该年最后一个工作日之后（含 12-31 为周末情形）。"""
    y_asof = int(asof[:4])
    if year < y_asof:
        return True
    if year > y_asof:
        return False
    d = datetime.strptime(asof, "%Y-%m-%d").date()
    cur = d + timedelta(days=1)
    end = date(year, 12, 31)
    while cur <= end:
        if cur.weekday() < 5:
            return False
        cur += timedelta(days=1)
    return True


def _year_stats(adj, state, year):
    rows = state["rows"]
    trades = state["trades"]
    dates = list(adj.index)
    pos = {d: i for i, d in enumerate(dates)}
    asof = state["asof"]
    yr = [r for r in rows if r["d"][:4] == str(year)]
    if not yr:
        return None
    first_d, last_d = yr[0]["d"], yr[-1]["d"]
    # 年度起点资金：首年 = 初始资金；之后 = 上年最后一个交易日总资产
    prev_rows = [r for r in rows if r["d"] < first_d]
    start_assets = float(INITIAL_CAPITAL) if not prev_rows else prev_rows[-1]["total"]
    end_assets = yr[-1]["total"]
    ypnl = end_assets - start_assets
    yret = end_assets / start_assets - 1
    complete = _year_complete(year, asof)

    # 年度最大回撤：以年初资金为初始峰值，按年内总资产最高点逐日计算（年初处于回撤中也能如实反映年内回撤）
    peak_y = start_assets
    mdd, mdd_date = 0.0, first_d
    for r in yr:
        if r["total"] > peak_y:
            peak_y = r["total"]
        v = r["total"] / peak_y - 1
        if v < mdd:
            mdd, mdd_date = v, r["d"]
    max_dd, max_dd_date = round(mdd, 6), mdd_date

    closed = [t for t in trades if t["status"] == "closed" and t["sell_date"] in {r["d"] for r in yr}]
    bought = [t for t in trades if t["buy_date"] in {r["d"] for r in yr}]
    wins = [t for t in closed if t["pnl"] > 0]
    losses = [t for t in closed if t["pnl"] <= 0]
    fees = sum(r["fee"] for r in yr)

    # 基准：上年末收盘（首年为首个回测日收盘）→ 本年最后一个交易日收盘
    if prev_rows:
        ref_d = prev_rows[-1]["d"]
    else:
        ref_d = first_d
    bench = {}
    for s in SYMS:
        bench[s] = float(adj.at[last_d, s] / adj.at[ref_d, s] - 1)
    bench["equal"] = sum(bench[s] for s in SYMS) / len(SYMS)

    # 持仓天数（盘后持仓）与盈亏归因（按当日所持 ETF 归因，含换手费用）
    hold_days = {s: 0 for s in SYMS}
    contrib = {s: 0.0 for s in SYMS}
    all_rows = rows
    for k, r in enumerate(all_rows):
        if r["d"][:4] != str(year):
            continue
        hold_days[r["hold"]] += 1
        src = all_rows[k - 1]["hold"] if k > 0 else r["hold"]
        contrib[src] += r["pnl"]

    # 月度收益
    months = []
    prev_total = start_assets
    for m in range(1, 13):
        tag = f"{year}-{m:02d}"
        mr = [r for r in yr if r["d"][:7] == tag]
        if not mr:
            continue
        end = mr[-1]["total"]
        months.append({"m": m, "ret": end / prev_total - 1, "pnl": round(end - prev_total, 2)})
        prev_total = end

    # 最好/最差单日
    best_day = max(yr, key=lambda r: r["ret"])
    worst_day = min(yr, key=lambda r: r["ret"])

    # 基准年内走势（用于文字对比）
    order = sorted(SYMS, key=lambda s: -bench[s])
    beat = [s for s in SYMS if yret > bench[s]]

    st = {
        "year": year, "complete": complete, "first": first_d, "last": last_d, "days": len(yr),
        "start_assets": round(start_assets, 2), "end_assets": round(end_assets, 2),
        "pnl": round(ypnl, 2), "ret": yret,
        "max_dd": max_dd, "max_dd_date": max_dd_date,
        "buys": len(bought), "sells": len(closed),
        "wins": len(wins), "losses": len(losses),
        "win_rate": (len(wins) / len(closed)) if closed else None,
        "avg_win": round(sum(t["pnl"] for t in wins) / len(wins), 2) if wins else None,
        "avg_loss": round(sum(t["pnl"] for t in losses) / len(losses), 2) if losses else None,
        "max_win": max((t["pnl"] for t in closed), default=None),
        "max_loss": min((t["pnl"] for t in closed), default=None),
        "fees": round(fees, 2),
        "hold_days": hold_days, "contrib": {s: round(v, 2) for s, v in contrib.items()},
        "bench": bench, "bench_order": order, "bench_ref": ref_d,
        "months": months,
        "best_day": {"d": best_day["d"], "ret": best_day["ret"]},
        "worst_day": {"d": worst_day["d"], "ret": worst_day["ret"]},
        "end_hold": yr[-1]["hold"], "end_shares": yr[-1]["shares"],
        "end_float_pnl": yr[-1]["float_pnl"],
        "beat": [SHORT[s] for s in beat],
        "bench_lead": SHORT[order[0]], "bench_lead_ret": bench[order[0]],
        "rows": yr,
    }
    # 文字总结
    comp = "全年" if complete else f"年内（截至 {asof}）"
    rank_txt = "、".join(f"{SHORT[s]} {bench[s]:+.2%}" for s in order)
    if yret >= bench[order[0]]:
        cmp_txt = f"跑赢全部三只 ETF 与等权组合"
    elif beat:
        cmp_txt = f"跑输 {SHORT[order[0]]}（{bench[order[0]]:+.2%}），但跑赢 {'、'.join(SHORT[s] for s in beat)}"
    else:
        cmp_txt = f"跑输三只 ETF（最佳为 {SHORT[order[0]]} {bench[order[0]]:+.2%}）"
    hold_txt = "、".join(f"{SHORT[s]} {hold_days[s]} 天" for s in sorted(SYMS, key=lambda s: -hold_days[s]))
    wr = f"{st['win_rate']:.1%}" if closed else "—"
    st["text"] = (
        f"{year} 年{comp}：策略收益 {yret:+.2%}（盈亏 {ypnl:+,.2f} 元），{cmp_txt}；"
        f"同期三只 ETF 买入持有：{rank_txt}，等权 {bench['equal']:+.2%}。"
        f"最大回撤 {max_dd:.2%}（{max_dd_date}）。{'全年' if complete else '年内'}换仓 {len(closed)} 次、胜率 {wr}，"
        f"手续费合计 {fees:,.2f} 元；盘后持仓 {hold_txt}；期末总资产 {end_assets:,.2f} 元。"
    )
    return st


# ══════════════════════════════════════════════════════════════════════
# 总入口
# ══════════════════════════════════════════════════════════════════════
def build(offline=False, refresh=False):
    raw_close = {}
    for p in POOL:
        sym = p["symbol"]
        path = os.path.join(CACHE, f"raw_{sym}.json")
        rows = None
        if not offline:
            try:
                rows = fetch_raw(sym)
            except Exception as e:  # noqa: BLE001
                print(f"[warn] {sym} 行情抓取失败，用缓存: {e}")
        if rows is None:
            if not os.path.exists(path):
                raise RuntimeError(f"缺少缓存 {path}")
            with open(path, encoding="utf-8") as f:
                rows = json.load(f)["rows"]
            _validate_raw(sym, rows)
        raw_close[sym] = {r["d"]: r["c"] for r in rows}
        print(f"  {p['code']} {p['short']}: {len(rows)} 行 {rows[0]['d']} ~ {rows[-1]['d']}")

    df = pd.DataFrame(raw_close).sort_index()
    # 只保留三只 ETF 都有行情的交易日（从最晚上市/起始日算起，检查缺失比例）
    common_start = max(df[s].first_valid_index() for s in SYMS)
    df = df.loc[df.index >= common_start]
    union = df.index
    df = df.dropna()
    if len(df) < 0.99 * len(union):
        print(f"[warn] 三只 ETF 交易日并集 {len(union)}，交集 {len(df)}，缺失 {len(union)-len(df)} 天")
    dates = list(df.index)

    events, adj_notes = load_events(dates, df, offline=offline)
    adj, factor = build_adjusted(df, events)

    # 复权自检：调整后单日波动不应出现异常跳变（除权日被正确抹平）
    chk = adj.pct_change().abs().max()
    limit = {"sz159915": 0.21, "sz159589": 0.12, "sz159934": 0.12}  # 创业板ETF 涨跌停 20%
    for s in SYMS:
        if chk[s] > limit[s]:
            raise RuntimeError(f"{s} 复权后仍有异常日波动 {chk[s]:.1%}，检查复权事件")

    with open(os.path.join(CACHE, "adjusted.json"), "w", encoding="utf-8") as f:
        json.dump({
            "asof": dates[-1],
            "rows": [{"d": d, **{s: float(adj.at[d, s]) for s in SYMS}} for d in dates],
            "events": events,
        }, f, ensure_ascii=False, indent=1)

    state = run_backtest(adj)
    years = sorted({int(r["d"][:4]) for r in state["rows"]})
    year_stats = [_year_stats(adj, state, y) for y in years]
    year_stats = [y for y in year_stats if y]

    # 总览
    init = INITIAL_CAPITAL
    final = state["final"]
    overall_ret = final["total"] / init - 1
    overall_dd = min(r["dd"] for r in state["rows"])
    closed_all = [t for t in state["trades"] if t["status"] == "closed"]
    n_days = len(state["rows"])
    years_span = n_days / 250.0
    ann = (final["total"] / init) ** (1 / years_span) - 1 if years_span > 0 else 0.0
    overall = {
        "start": state["rows"][0]["d"], "asof": state["asof"], "days": n_days,
        "initial": init, "total": final["total"], "pnl": final["total"] - init, "ret": overall_ret,
        "ann": ann, "max_dd": overall_dd, "max_dd_date": min(state["rows"], key=lambda r: r["dd"])["d"],
        "trades": len(state["trades"]), "sells": len(closed_all),
        "wins": len([t for t in closed_all if t["pnl"] > 0]),
        "win_rate": (len([t for t in closed_all if t["pnl"] > 0]) / len(closed_all)) if closed_all else None,
        "fees": sum(r["fee"] for r in state["rows"]),
        "hold_days": {s: sum(1 for r in state["rows"] if r["hold"] == s) for s in SYMS},
        "bench": {**{s: float(adj.at[state["asof"], s] / adj.at[state["rows"][0]["d"], s] - 1) for s in SYMS}},
    }
    overall["bench"]["equal"] = sum(overall["bench"][s] for s in SYMS) / len(SYMS)
    snap = {
        "meta": {
            "start": START_DATE, "asof": state["asof"],
            "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "initial": init, "fee_rate": FEE_RATE, "lot": LOT_SIZE, "lookback": LOOKBACK,
            "pool": [{"sym": p["symbol"], "code": p["code"], "name": p["name"], "short": p["short"]} for p in POOL],
            "adj_notes": adj_notes,
            "events": [{"d": e["ex"], "symbol": e["symbol"], "type": e["type"], "info": e["info"]} for e in events],
        },
        "overall": overall,
        "years": year_stats,
        "trades": state["trades"],
        "equity": state["equity"],
        "latest": {
            "d": state["asof"],
            "px": state["rows"][-1]["px"], "chg1": state["rows"][-1]["chg1"], "chg20": state["rows"][-1]["chg20"],
            "signal": state["rows"][-1]["sig"], "hold": final["hold"], "shares": final["shares"],
            "cost_price": final["cost_price"], "mv": final["mv"], "cash": final["cash"],
            "total": final["total"], "float_pnl": final["float_pnl"], "action": state["rows"][-1]["action"],
            "cum_ret": state["rows"][-1]["cum_ret"], "dd": state["rows"][-1]["dd"],
        },
    }
    with open(os.path.join(OUT, "snapshot.json"), "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    return snap


def render_html(snap):
    tpl = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
    data = (json.dumps(snap, ensure_ascii=False, separators=(",", ":"))
            .replace("</", "<\\/").replace("<!--", "<\\!--"))
    html = tpl.replace("<!--SNAPSHOT_DATA-->", "<script>window.INLINE_SNAPSHOT=" + data + ";</script>")
    out = os.path.join(OUT, "etf_momentum_panel.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    return out


def write_outputs(snap):
    from excel_out import write_excel
    xlsx = write_excel(snap, os.path.join(OUT, "etf_momentum_backtest.xlsx"))
    html = render_html(snap)
    return xlsx, html


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="只用本地缓存")
    ap.add_argument("--data-only", action="store_true", help="只算数据，不写 Excel/HTML")
    args = ap.parse_args()
    snap = build(offline=args.offline)
    o = snap["overall"]
    print(f"\n回测区间 {o['start']} ~ {o['asof']}，{o['days']} 个交易日")
    print(f"初始 {o['initial']:,.2f} → 期末 {o['total']:,.2f}（{o['ret']:+.2%}，年化 {o['ann']:+.2%}），最大回撤 {o['max_dd']:.2%}")
    print(f"换仓 {o['sells']} 次，胜率 {o['win_rate']:.1%}，手续费合计 {o['fees']:.2f}")
    for y in snap["years"]:
        print("\n" + y["text"])
        print("  基准:", {SHORT[s]: f"{y['bench'][s]:+.2%}" for s in SYMS}, f"等权 {y['bench']['equal']:+.2%}")
        print("  归因:", {SHORT[s]: round(y["contrib"][s], 2) for s in SYMS})
    print("\n最新:", snap["latest"])
    if not args.data_only:
        xlsx, html = write_outputs(snap)
        print("\n已生成:")
        print("  Excel:", xlsx)
        print("  HTML :", html)


if __name__ == "__main__":
    main()
