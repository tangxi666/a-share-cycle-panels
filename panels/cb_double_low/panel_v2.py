#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可转债双低 · V2 精简面板（策略主题）· 计算与快照组装

策略（V2 精简 = 第 3 + 4 条）：
  · 池子：沪深交易所上市可转债（剔除北交所 .NQ、2019 前退市、未上市）
  · 筛选（调仓日收盘可得信息）：当日有真实成交、上市满 10 个交易日、收盘价 < 130 元、
    发行规模 ≥ 2 亿元、剔除公告口径退出窗口内的券；不做评级/ST/价格下限/临期/动量过滤
  · 打分：双低值 = 收盘价 + 转股溢价率（百分点），取最低 30 只等权
  · 估值温度降仓：全市场有价转债每日中位价 ≥130 且 <110 元占比 <5% → 25% 仓；
    仅一项 → 50% 仓；否则 100% 仓（调仓日按目标仓位计算每只目标市值）
  · 退出（公告口径，无未来函数）：到期(原因5)按最后交易日前 10 个交易日剔除；强赎(原因4)
    仅公告日后才按 10 日窗口剔除；其他/未知退出沿用 10 日窗口；最后交易日当天不买/收盘强退
  · 每周最后一个交易日收盘调仓；2019-01-02 收盘建仓；整手（10 张）、双边万 1、利息税后入账

数据（见 cb_data.py）：腾讯不复权日K（真实成交日+收盘）+ 东财估值表（转股价值/溢价率）
+ 东财转债列表（退出原因/公告日/票面利率等）+ 中证指数官网 000832 日线 + 深交所交易日历。
面板生成前自动核对现金、僵尸持仓、盈亏恒等、仓位档位、公告口径、月度复利、权重与数据质量。
"""

import json
import os
import statistics as st
import time
from datetime import date, timedelta
from decimal import Decimal

import cb_data as D
import cb_double_low_panel as M

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = D.CACHE
OUT = os.path.join(HERE, "out")
os.makedirs(OUT, exist_ok=True)

N_HOLD = 30
BIG = 10 ** 6


def now_str():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def build_exit_info(rows=None):
    """退出事件表：code -> {"reason","notice","exec","ev"}（取 SH/HS 两套字段中最新事件）。"""
    if rows is None:
        rows = D.fetch_list(refresh=False)
    out = {}
    for r in rows:
        ev = D.pick_exit(r)
        if ev:
            out[r["SECURITY_CODE"]] = ev
    return out


def build_market_temp(panel, cal):
    """全市场每日估值温度：中位价、<110 元占比（用当日全部有价转债）。"""
    px = {b["code"]: {d: c for d, c, _ in b["rows"] if c is not None} for b in panel["bonds"]}
    out = {}
    for d in cal:
        vals = [px[c][d] for c in px if d in px[c]]
        if not vals:
            continue
        out[d] = {"medpx": st.median(vals), "low110": sum(1 for v in vals if v < 110) / len(vals),
                  "n": len(vals)}
    return out


def exposure_map(temp, cal, rule="blend"):
    """每日目标仓位（按估值温度规则）。"""
    m = {}
    for d in cal:
        t = temp.get(d)
        if not t:
            m[d] = 1.0
            continue
        med, low = t["medpx"], t["low110"]
        if rule == "blend":
            bad = (med >= 130) + (low < 0.05)
            m[d] = 1.0 if bad == 0 else (0.5 if bad == 1 else 0.25)
        else:
            m[d] = 1.0
    return m


def avg_exposure(res, cal, cur_year):
    """按调仓区间加权平均目标仓位：整体与分年度。"""
    rbs = sorted(res["rebal_details"], key=lambda x: x["d"])
    if not rbs:
        return 1.0, {}
    pos = {d: i for i, d in enumerate(cal)}
    tot = {}
    for k, rb in enumerate(rbs):
        i0 = pos[rb["d"]]
        i1 = pos[rbs[k + 1]["d"]] if k + 1 < len(rbs) else len(cal)
        n = i1 - i0
        y = int(rb["d"][:4])
        ex = rb.get("exposure", 1.0)
        a, b = tot.get(y, (0.0, 0.0))
        tot[y] = (a + ex * n, b + n)
    yr = {y: (a / b if b else None) for y, (a, b) in tot.items()}
    alln = sum(b for _, b in tot.values())
    return (sum(a for a, _ in tot.values()) / alln if alln else 1.0), yr


def build_configs(panel, ds):
    temp = build_market_temp(panel, ds["cal"])
    exm = exposure_map(temp, ds["cal"], "blend")
    exit_info = build_exit_info()
    raw = D.fetch_list(refresh=False)
    st_codes = sorted(r["SECURITY_CODE"] for r in raw
                      if "ST" in str(r.get("SECURITY_SHORT_NAME") or "").upper())
    real = {"min_issue": 2.0, "exit_mode": "announcement", "exit_before": 10, "exit_info": exit_info}
    cfg_slim = dict(real, exposure_map=exm, n_hold=N_HOLD)
    cfg_strict = dict(real, min_rating="AA-", exclude_codes=st_codes, price_floor=95,
                      max_remain_days=365, max_drop=0.15, drop_window=20,
                      exposure_map=exm, n_hold=N_HOLD)
    cfg_orig = {}
    return temp, exm, cfg_slim, cfg_strict, cfg_orig


def check_slim(res, sm, ds, panel, cfg):
    """一致性检查：返回 (ok, msgs)。"""
    msgs = []
    ok = True

    def chk(name, cond, detail=""):
        nonlocal ok
        msgs.append(f"[check] {'OK  ' if cond else 'FAIL'} {name}{(' — ' + detail) if detail else ''}")
        if not cond:
            ok = False

    rows = res["rows"]
    cal = ds["cal"]
    n_cal = len(cal)
    # 1) 现金非负
    neg = [r["d"] for r in rows if r["cash"] < -1e-6]
    chk("现金非负", not neg, f"{len(neg)} 天为负")
    # 2) 无退市/到期后冻结的僵尸持仓
    zombies = [c for c in res["pos"] if res["last_i"].get(c, BIG) < n_cal - 1]
    chk("无僵尸持仓（退市/到期后仍持仓）", not zombies, str(zombies[:5]))
    # 3) 盈亏分解恒等式
    initial = Decimal(str(res["params"]["initial"]))
    final = Decimal(str(rows[-1]["total"]))
    closed_pnl = sum((Decimal(str(t["pnl"])) for t in res["closed"]), Decimal("0"))
    open_real = Decimal("0")
    unreal = Decimal("0")
    for c, p in res["pos"].items():
        open_real += (p["rb_sell"] - p["rb_sell_fee"]) - (p["rb_buy"] + p["rb_buy_fee"] - p["cost"])
        unreal += Decimal(p["lots"]) * res["params"]["lot"] * Decimal(str(res["last_px"][c])) - p["cost"]
    coupon = sum((Decimal(str(r["coupon"])) for r in rows), Decimal("0"))
    diff = closed_pnl + open_real + unreal + coupon - (final - initial)
    chk("盈亏恒等式（已平仓+浮动盈亏+利息 = 期末−期初）", abs(diff) <= Decimal("0.02"), f"diff={diff}")
    # 4) 目标仓位 ∈ {25%, 50%, 100%}
    bad_ex = [x["d"] for x in res["rebal_details"] if x.get("exposure") not in (0.25, 0.5, 1.0)]
    chk("调仓目标仓位 ∈ {25%, 50%, 100%}", not bad_ex, str(bad_ex[:3]))
    # 5) 每次调仓后持仓 ≤ 30 只（+ 停牌保留）
    bad_n = [(x["d"], len(x["holdings"]), len(x.get("suspended") or []))
             for x in res["rebal_details"]
             if len(x["holdings"]) > N_HOLD + len(x.get("suspended") or [])]
    chk("每次调仓后持仓 ≤ 30 只（+ 停牌保留）", not bad_n, str(bad_n[:3]))
    # 6) 公告口径退出：无违规买入
    meta = res["meta"]
    pos_idx = res["pos_idx"]
    bad_buy = []
    for o in res["orders"]:
        if o["side"] != "buy":
            continue
        c, d = o["code"], o["d"]
        li = res["last_i"].get(c, BIG)
        i = pos_idx[d]
        rem = li - i
        if rem > cfg.get("exit_before", 10):
            continue
        ei = meta[c].get("exit_info") or {}
        r = str(ei.get("reason") or "")
        nd = ei.get("notice") or ""
        if rem <= 0:
            bad_buy.append((d, c, "最后交易日及之后买入"))
        elif r == "4" and nd and d < nd:
            pass  # 强赎公告前买入允许（当时尚不知道最后交易日）
        elif r == "4":
            bad_buy.append((d, c, "强赎公告后 10 日内买入"))
        elif r == "5":
            bad_buy.append((d, c, "到期前 10 日内买入"))
        else:
            bad_buy.append((d, c, "其他退出前 10 日内买入"))
    chk("公告口径退出：无违规买入", not bad_buy, str(bad_buy[:4]))
    # 7) 年度收益 == 年内月度复利
    comp_bad = []
    for y in sm["years"]:
        comp = 1.0
        for mo in y["months"]:
            comp *= 1.0 + mo["ret"]
        comp -= 1.0
        if abs(comp - y["ret"]) > 5e-4:
            comp_bad.append((y["year"], round(comp, 6), y["ret"]))
    chk("年内月度复利 == 年度收益", not comp_bad, str(comp_bad))
    # 8) 最新持仓权重 + 现金 ≈ 100%
    latest = sm["latest"]
    wsum = sum(h["weight"] for h in latest["holdings"]) + latest["cash_ratio"]
    chk("最新持仓权重 + 现金占比 ≈ 100%", abs(wsum - 1.0) < 0.002, f"{wsum:.6f}")
    chk(f"最新持仓 ≤ {N_HOLD} 只且现金非负", latest["n"] <= N_HOLD and latest["cash"] >= -1e-6,
        f"n={latest['n']}")
    # 9) 日线数据质量：腾讯收盘与东财 FCLOSE 0 差异；行日期严格递增；日历均为工作日
    pst = panel["stats"]
    asc_bad = [b["code"] for b in panel["bonds"]
               if any(b["rows"][k][0] <= b["rows"][k - 1][0] for k in range(1, len(b["rows"])))]
    wk_bad = [d for d in cal if date.fromisoformat(d).weekday() >= 5]
    chk("数据质量：收盘交叉核对 0 差异、行日期严格递增、日历均为工作日",
        pst.get("n_close_diff", 0) == 0 and not asc_bad and not wk_bad,
        f"close_diff={pst.get('n_close_diff')} non_asc={asc_bad[:3]} weekend={wk_bad[:3]}")
    # 10) 最新交易日估值覆盖（有成交券中溢价率可得占比 ≥ 98%）
    tr, pk = pst.get("traded_last", 0), pst.get("prem_ok_last", 0)
    chk("最新交易日估值覆盖 ≥ 98%", tr > 0 and pk / tr >= 0.98,
        f"{pk}/{tr}" + (f"；回退自 {pst['fallback_from']}" if pst.get("fallback_from") else ""))
    return ok, msgs


def _rs(x, n=6):
    return None if x is None else round(float(x), n)


def build_snapshot(panel, ds, sm, res, orig_res, orig_sm, strict_res, strict_sm, temp, exm, checks):
    meta = res["meta"]
    cal = ds["cal"]
    asof = ds["asof"]
    o = sm["overall"]
    latest = sm["latest"]
    cy = int(asof[:4])
    avg_ex, yr_ex = avg_exposure(res, cal, cy)

    rb_sorted = sorted(res["rebal_details"], key=lambda x: x["d"])
    rb_ex = {x["d"]: x.get("exposure", 1.0) for x in rb_sorted}
    day_ex = {}
    cur_ex = 1.0
    for d in cal:
        if d in rb_ex:
            cur_ex = rb_ex[d]
        day_ex[d] = cur_ex

    # 最新持仓：加低价标记
    holdings = []
    for h in latest["holdings"]:
        h2 = dict(h)
        h2["low"] = bool(h["price"] < 100)
        holdings.append(h2)
    held_codes = {h["code"] for h in holdings}

    # 上次调仓当天的委托明细
    last_rb = latest["last_rebal"]
    last_orders = [x for x in res["orders"] if x["d"] == last_rb]
    last_trades = {
        "date": last_rb,
        "buys": [{"code": x["code"], "name": x["name"], "lots": x["lots"], "price": x["price"],
                  "amount": x["amount"], "reason": x["reason"]} for x in last_orders if x["side"] == "buy"],
        "sells": [{"code": x["code"], "name": x["name"], "lots": x["lots"], "price": x["price"],
                   "amount": x["amount"], "pnl": x["pnl"], "reason": x["reason"]} for x in last_orders if x["side"] == "sell"],
    }

    # 以最新收盘价模拟下期调仓候选：规则过滤后双低前 30
    i_now = len(cal) - 1
    cand = res["eligible"](i_now, asof, for_buy=True)
    rank = []
    for rk, (dbl, cl, c, prem) in enumerate(cand[:40], start=1):
        rank.append({"rank": rk, "code": c, "name": meta[c]["name"], "price": float(cl),
                     "prem": float(prem), "dbl": float(dbl), "held": c in held_codes,
                     "target": rk <= N_HOLD})
    top = [x[2] for x in cand[:N_HOLD]]
    tset = set(top)
    new_buy = []
    for rk, (dbl, cl, c, prem) in enumerate(cand[:N_HOLD], start=1):
        if c not in held_codes:
            new_buy.append({"code": c, "name": meta[c]["name"], "price": float(cl),
                            "prem": float(prem), "dbl": float(dbl), "rank": rk})
    sell_out = []
    for h in holdings:
        if h["code"] not in tset:
            sell_out.append({"code": h["code"], "name": h["name"], "price": h["price"],
                             "prem": h["prem"], "dbl": h["dbl"], "weight": h["weight"],
                             "lots": h["lots"], "status": h["status"]})
    sim_next = {
        "base_date": asof, "target_date": latest["next_rebal"], "n_target": N_HOLD,
        "n_eligible": len(cand),
        "held_in_target": sum(1 for c in top if c in held_codes),
        "new_buy": new_buy, "sell_out": sell_out,
    }

    # 年度：逐日行压缩为数组 [d,total,cash,mv,pnl,ret,cum_ret,dd,n,dbl,op,rb,exposure]
    years = []
    for y in sm["years"]:
        rows_c = []
        for r in y["rows"]:
            rows_c.append([r["d"], _rs(r["total"], 2), _rs(r["cash"], 2), _rs(r["mv"], 2),
                           _rs(r["pnl"], 2), _rs(r["ret"], 6), _rs(r["cum_ret"], 6), _rs(r["dd"], 6),
                           r["n"], _rs(r["dbl"], 4), r["op"] or "", 1 if r["rb"] else 0,
                           _rs(day_ex.get(r["d"], 1.0), 4)])
        years.append({
            "year": y["year"], "complete": y["complete"], "first": y["first"], "last": y["last"],
            "days": y["days"], "start_assets": y["start_assets"], "end_assets": y["end_assets"],
            "pnl": y["pnl"], "ret": y["ret"], "max_dd": y["max_dd"], "max_dd_date": y["max_dd_date"],
            "n_rebal": y["n_rebal"], "n_buy": y["n_buy"], "n_sell": y["n_sell"],
            "closed": y["closed"], "wins": y["wins"], "losses": y["losses"], "win_rate": y["win_rate"],
            "avg_win": y["avg_win"], "avg_loss": y["avg_loss"], "avg_days": y["avg_days"],
            "max_win": y["max_win"], "max_loss": y["max_loss"], "fees": y["fees"],
            "turnover": y["turnover"], "bench_ret": y["bench_ret"], "eqw_ret": y["eqw_ret"],
            "excess": y["excess"], "months": y["months"], "best_day": y["best_day"],
            "worst_day": y["worst_day"], "avg_exposure": _rs(yr_ex.get(y["year"], 1.0), 4),
            "text": y["text"], "rows": rows_c,
        })

    # 温度序列 [d, 中位价, <110 占比, 目标仓位]
    temp_series = [[d, round(temp[d]["medpx"], 2), round(temp[d]["low110"], 4),
                    round(exm.get(d, 1.0), 4)] for d in cal if d in temp]

    # 净值序列 [d, 精简, 原版, 中证转债, 等权转债]
    orig_rows = orig_res["rows"]
    equity = []
    for i, r in enumerate(res["rows"]):
        d = r["d"]
        equity.append([d, _rs(r["total"] / 100000.0, 6), _rs(orig_rows[i]["total"] / 100000.0, 6),
                       _rs(ds["bench"].get(d), 6), _rs(ds["eqw"].get(d), 6)])

    # 已平仓轮次（压缩数组）：[code,name,buy,sell,days,pnl,ret,n_buy,n_sell,reason]
    closed_c = [[t["code"], t["name"], t["buy_date"], t["sell_date"], t["days"], _rs(t["pnl"], 2),
                 _rs(t["ret"], 6), t["n_buy"], t["n_sell"], t["reason"]] for t in res["closed"]]

    def pack(sm_, res_):
        oo = sm_["overall"]
        yy = next((y for y in sm_["years"] if y["year"] == cy), sm_["years"][-1])
        avex, _ = avg_exposure(res_, cal, cy)
        return {
            "total": oo["total"], "ret": oo["ret"], "annual": oo["annual"], "max_dd": oo["max_dd"],
            "max_dd_date": oo["max_dd_date"], "vol": oo["vol"], "sharpe": oo["sharpe"],
            "calmar": oo["calmar"], "fees": oo["fees"], "win_rate": oo["win_rate"],
            "avg_exposure": avex, "cur_ret": yy["ret"], "cur_dd": yy["max_dd"],
            "bench_ret": oo["bench_ret"], "eqw_ret": oo["eqw_ret"],
        }

    compare = [
        dict(pack(orig_sm, orig_res), id="orig", name="原版"),
        dict(pack(strict_sm, strict_res), id="v2_strict", name="V2 严格（1–4 条）"),
        dict(pack(sm, res), id="v2_slim", name="V2 精简（3+4 条）"),
    ]

    # 当前温度
    n_now = temp[asof]["n"] if asof in temp else 0
    tnow = temp[asof]
    exnow = exm[asof]
    bad = (1 if tnow["medpx"] >= 130 else 0) + (1 if tnow["low110"] < 0.05 else 0)
    cond_txt = ("中位价 ≥130 且 <110 占比 <5% → 25% 仓" if bad == 2 else
                "仅一项触发（中位价 ≥130 或 <110 占比 <5%）→ 50% 仓" if bad == 1 else
                "两项都未触发 → 100% 仓")

    y_cur = next((y for y in sm["years"] if y["year"] == cy), sm["years"][-1])
    overall = {
        "start": o["start"], "asof": o["asof"], "cur_year": cy, "days": o["days"],
        "initial": o["initial"], "total": o["total"], "ret": o["ret"], "pnl": o["pnl"],
        "annual": o["annual"], "max_dd": o["max_dd"], "max_dd_date": o["max_dd_date"],
        "vol": o["vol"], "sharpe": o["sharpe"], "calmar": o["calmar"],
        "fees": o["fees"], "coupon": o["coupon"], "orders": o["orders"], "closed": o["closed"],
        "wins": o["wins"], "losses": o["losses"], "win_rate": o["win_rate"],
        "avg_hold_days": o["avg_hold_days"], "turnover": o["turnover"],
        "avg_cash_ratio": o["avg_cash_ratio"], "bench_ret": o["bench_ret"], "eqw_ret": o["eqw_ret"],
        "avg_exposure": avg_ex, "yr_exposure": {str(k): _rs(v, 4) for k, v in yr_ex.items() if v is not None},
        "cur_ret": y_cur["ret"], "cur_dd": y_cur["max_dd"], "cur_dd_date": y_cur["max_dd_date"],
    }

    st_ = panel["stats"]
    universe = {k: st_.get(k) for k in ("n_bonds", "n_rows", "n_miss_prem", "n_close_diff",
                                         "n_skipped_no_tx", "n_no_rates", "traded_last",
                                         "prem_ok_last", "fallback_from", "built", "source")}
    universe["n_cal"] = len(cal)
    universe["n_fut"] = len(ds.get("fut_days") or [])

    snap = {
        "meta": {
            "title": "可转债双低 · V2 精简",
            "short": "V2 精简（第 3+4 条）",
            "sub": "公告口径退出 + 估值温度降仓 + 30 只等权 · 每周最后交易日收盘调仓",
            "start": o["start"], "asof": o["asof"], "generated": now_str(), "cur_year": cy,
            "n_hold": N_HOLD, "price_cap": 130.0, "min_issue": 2.0, "min_list_days": 10,
            "exit_before": 10, "fee_rate": 0.0001, "lot": 10, "initial": 100000.0,
            "universe": universe,
            "temp_now": {"date": asof, "medpx": round(tnow["medpx"], 2),
                         "low110": round(tnow["low110"], 4), "exposure": exnow,
                         "n": n_now, "bad": bad, "cond": cond_txt},
            "last_rebal": latest["last_rebal"], "next_rebal": latest["next_rebal"],
        },
        "overall": overall,
        "latest": {
            "date": latest["date"], "total": latest["total"], "cash": latest["cash"],
            "cash_ratio": latest["cash_ratio"], "n": latest["n"], "avg_dbl": latest["avg_dbl"],
            "last_rebal": latest["last_rebal"], "next_rebal": latest["next_rebal"],
            "holdings": holdings, "last_trades": last_trades,
            "rebal_buys": latest["rebal_buys"], "rebal_sells": latest["rebal_sells"],
        },
        "years": years,
        "temp": temp_series,
        "equity": equity,
        "closed": closed_c,
        "rank": rank,
        "sim_next": sim_next,
        "compare": compare,
        "checks": checks,
        "params": {
            "blend_rule": "全市场有价转债每日中位价 ≥130 且 <110 元占比 <5% → 25% 仓；仅满足一项 → 50%；都不满足 → 100% 仓",
            "exit_rule": "公告口径：到期(原因5)按最后交易日前 10 个交易日剔除；强赎(原因4)仅自公告日起按 10 日窗口剔除；其他/未知退出沿用 10 日窗口；最后交易日当天不买",
        },
    }
    return snap


def build(offline=False, wait_seconds=None):
    """完整构建：刷新数据 → 回测（精简/严格/原版）→ 自检 → 快照 dict。"""
    t0 = time.time()
    panel = M.load_panel(offline=offline, wait_seconds=wait_seconds)
    cal_days = D.cached_calendars()
    ds = M.prepare(panel, fut_days=cal_days)
    temp, exm, cfg_slim, cfg_strict, cfg_orig = build_configs(panel, ds)
    res = M.run_backtest(panel, ds, cfg_slim)
    sm = M.summarize(panel, ds, res)
    ok, check_msgs = check_slim(res, sm, ds, panel, cfg_slim)
    if not ok:
        raise RuntimeError("一致性检查未通过：\n" + "\n".join(x for x in check_msgs if "FAIL" in x))
    orig_res = M.run_backtest(panel, ds, cfg_orig)
    orig_sm = M.summarize(panel, ds, orig_res)
    strict_res = M.run_backtest(panel, ds, cfg_strict)
    strict_sm = M.summarize(panel, ds, strict_res)
    snap = build_snapshot(panel, ds, sm, res, orig_res, orig_sm, strict_res, strict_sm,
                          temp, exm, check_msgs)
    snap["_elapsed"] = round(time.time() - t0, 1)
    return snap


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="只用本地 cache（不联网）")
    ap.add_argument("--wait", type=int, default=None, help="等待数据就绪的最长秒数")
    a = ap.parse_args()
    s = build(offline=a.offline, wait_seconds=a.wait)
    o, m = s["overall"], s["meta"]
    for line in s["checks"]:
        print(line)
    print(f"[panel_v2] asof {o['asof']} days {o['days']} total {o['total']:,.2f} "
          f"ret {o['ret']*100:+.2f}% annual {o['annual']*100:+.2f}% "
          f"maxdd {o['max_dd']*100:.2f}% ({o['max_dd_date']}) "
          f"{o['cur_year']} {o['cur_ret']*100:+.2f}% / dd {o['cur_dd']*100:.2f}%")
    print(f"[panel_v2] latest {s['latest']['date']} n={s['latest']['n']} cash {s['latest']['cash']:,.2f} "
          f"last_rebal {m['last_rebal']} next_rebal {m['next_rebal']} "
          f"temp {m['temp_now']['medpx']} / {m['temp_now']['low110']*100:.1f}% -> "
          f"{m['temp_now']['exposure']*100:.0f}% "
          f"sim new_buy {[x['name'] for x in s['sim_next']['new_buy']]} "
          f"sell_out {[x['name'] for x in s['sim_next']['sell_out']]}")
    print(f"[panel_v2] checks {len(s['checks'])} ok, elapsed {s['_elapsed']}s")
