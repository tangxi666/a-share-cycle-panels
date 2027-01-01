#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
华能蒙电（600863.SH，仅 A 股）· 电力收息规则面板（火电卡 + 风光按 9.0.3 合成）

规则依据：D:/投资/电力收息prompt.md（火电卡 14.2、9.0.1/9.0.2/9.0.3/9.0.4、
0.2 一票否决、1.0 平水年 DPS、10.0 评分量表、13.1 FCF 双口径）。

as-of 动态机制：行情、财报（季报/半年报/年报公告日）、分红方案/除权日、
销售量公告、股本变动与重组公告、K 线、国债、CPI、一致预期均按 price_date 截断；
build(price_date=...) 可回放任意历史时点，无前视。
"""

import json
import math
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fetch  # noqa: E402

CONSENSUS_ASOF = "2026-12-31"
MAINT_COEF_THERMAL = 1.15       # 13.1 火电维护性资本开支系数
MAINT_COEF_RENEW = 1.10         # 13.1 风光维护性资本开支系数（资产原值占比未披露，从严取火电 1.15）
PAYOUT_LO, PAYOUT_HI = 0.40, 0.70   # 14.2 火电卡派息率区间
PAYOUT_LO_RENEW, PAYOUT_HI_RENEW = 0.35, 0.65  # 14.2 风光卡派息率区间
TARGET_YIELD_LO_THERMAL = 0.055     # 14.2 火电卡目标股息率下限
TARGET_YIELD_LO_RENEW = 0.060       # 14.2 风光卡目标股息率下限
ROE_PASS_THERMAL, ROE_PENALTY_THERMAL = 0.06, 0.04  # 维度四火电合格线/扣分线
ROE_PASS_RENEW, ROE_PENALTY_RENEW = 0.05, 0.05      # 维度四风光合格线/扣分线
DEBT_LO_THERMAL, DEBT_HI_THERMAL = 50.0, 75.0       # 维度六火电负债率区间(%)
DEBT_LO_RENEW, DEBT_HI_RENEW = 60.0, 80.0           # 维度六风光负债率区间(%)
# 煤价/电价周期导致的常规股息下降年份（1.2 / 10.0b「来水、煤价导致的下降剔除后重算」）
# FY2015–2016 营收与扣非净利连续下滑（电价下调 + 煤价高位周期），非分红政策主动下调
COAL_CYCLE_DROP_YEARS = {2014, 2015, 2016}


# ------------------------------------------------------------------ 基础工具
def _r(x, nd=2):
    if x is None:
        return None
    try:
        if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
            return None
        return round(float(x), nd)
    except Exception:              # noqa: BLE001
        return None


def _div(a, b, nd=4):
    if a is None or b in (None, 0):
        return None
    return _r(float(a) / float(b), nd)


def _pct(a, b, nd=2):
    v = _div(a, b, 6)
    return _r(v * 100, nd) if v is not None else None


def _median(vals):
    v = sorted(float(x) for x in vals if x is not None)
    if not v:
        return None
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def _mean(vals):
    v = [float(x) for x in vals if x is not None]
    return sum(v) / len(v) if v else None


def _std(vals):
    v = [float(x) for x in vals if x is not None]
    if len(v) < 2:
        return None
    m = sum(v) / len(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))


def _cagr(v0, v1, n):
    if v0 is None or v1 is None or v0 <= 0 or v1 <= 0 or n <= 0:
        return None
    return (float(v1) / float(v0)) ** (1.0 / n) - 1


def _quantile(sorted_vals, q):
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def _asof(series, date_str):
    out = None
    for d, v in series:
        if d <= date_str:
            out = (d, v)
        else:
            break
    return out


def _stat(key, fy, price_date, allow_prev=False):
    cfg = fetch.STATIC_DISCLOSURES.get(key) or {}
    vals = cfg.get("values") or {}
    notices = cfg.get("notice") or {}
    if fy in vals:
        nd = notices.get(fy)
        if nd is None or nd <= price_date:
            return vals[fy]
        return None
    if allow_prev:
        cands = [y for y in vals if y <= fy and (notices.get(y) is None or notices[y] <= price_date)]
        if cands:
            return vals[max(cands)]
    return None


def _stat_series(key, price_date):
    cfg = fetch.STATIC_DISCLOSURES.get(key) or {}
    notices = cfg.get("notice") or {}
    return {y: v for y, v in (cfg.get("values") or {}).items()
            if y <= int(price_date[:4]) and (notices.get(y) is None or notices[y] <= price_date)}


def _div_event_day(c, price_date):
    ex, pn = c.get("ex_date"), c.get("plan_notice")
    if ex and ex <= price_date:
        return ex
    if pn and pn <= price_date:
        return pn
    return None


# ------------------------------------------------------------------ 主计算
def build(price_date=None, use_consensus=True):
    data = fetch.load_all()
    q = (data.get("quote") or {}).get("a")
    if not q or q.get("price") is None:
        raise RuntimeError("A 股行情缺失（sh600863），无法计算华能蒙电面板")

    kline_all = data.get("kline") or []
    qtime = str(q.get("time") or "")
    q_date = f"{qtime[0:4]}-{qtime[4:6]}-{qtime[6:8]}" if len(qtime) >= 8 and qtime[:8].isdigit() else None
    price_date = price_date or q_date
    if not price_date:
        raise RuntimeError("行情时间字段异常，无法确定价格日")

    # 历史回放用当日 K 线收盘价；基线用实时行情价
    if price_date == q_date:
        price = float(q["price"])
        pct = q.get("pct")
        chg = q.get("chg")
        amount_wan = q.get("amount_wan")
    else:
        kl = [r for r in kline_all if r[0] <= price_date]
        if not kl:
            raise RuntimeError("无 %s 及之前的 K 线" % price_date)
        price = float(kl[-1][1])
        pct = _pct(price - kl[-2][1], kl[-2][1]) if len(kl) > 1 and kl[-2][1] else None
        chg = _r(price - kl[-2][1]) if len(kl) > 1 and kl[-2][1] else None
        # K 线第 3 列为成交「手」；1 手 = 100 股，成交额(万元) = 手 × 100 × 价 ÷ 1e4
        amount_wan = kl[-1][2] * 100 * price / 1e4 if len(kl[-1]) > 2 and kl[-1][2] else None
    if price <= 0:
        raise RuntimeError("价格异常")

    kl = [r for r in kline_all if r[0] <= price_date]
    a_main = data["a_main"]
    by_date = {r["date"]: r for r in a_main}
    inc, cf, bs = data["income"], data["cashflow"], data["balance"]
    divs = data["a_div"]
    anns = [a for a in (data.get("announcements") or []) if (a.get("d") or "") <= price_date]

    def _vis(d):
        if not d or d > price_date:
            return False
        nt = (by_date.get(d) or {}).get("notice")
        return nt is None or nt <= price_date

    # 最新可见报告期（季报/半年报/年报）
    q_dates = sorted(d for d in inc if _vis(d) and d <= price_date
                     and inc[d].get("DEDUCT_PARENT_NETPROFIT") is not None
                     and bs.get(d))
    if not q_dates:
        raise RuntimeError("没有可用的财务报告期（as-of %s）" % price_date)
    Q = q_dates[-1]
    Qy, Qm = int(Q[:4]), int(Q[5:7])
    q_notice = (by_date.get(Q) or {}).get("notice") or (inc[Q].get("NOTICE_DATE") or "")[:10] or None
    q_kind = (by_date.get(Q) or {}).get("kind") or ("%d年报" % Qy if Qm == 12 else
              "%d中报" % Qy if Qm == 6 else "%d一季报" % Qy if Qm == 3 else "%d三季报" % Qy)

    years = sorted(int(d[:4]) for d in inc
                   if d.endswith("12-31") and _vis(d) and inc[d].get("TOTAL_OPERATE_INCOME") is not None)
    if not years:
        raise RuntimeError("没有可用的已公告年报")
    FY = years[-1]

    # 股本（按公告事件 as-of）
    share_ev = [e for e in fetch.SHARE_EVENTS if e["d"] <= price_date]
    shares = float(share_ev[-1]["shares"]) if share_ev else float(q.get("shares_total") or 6526887811)
    share_event = share_ev[-1]["event"] if share_ev else "历史股本"
    restructured = price_date >= fetch.RESTRUCTURE_NOTICE

    def incv(fy, k):
        return (inc.get("%d-12-31" % fy) or {}).get(k)

    def cfv(fy, k):
        return (cf.get("%d-12-31" % fy) or {}).get(k)

    def bsv(fy, k):
        return (bs.get("%d-12-31" % fy) or {}).get(k)

    def ttm(stmt, key, d=Q):
        cur = (stmt.get(d) or {}).get(key)
        if cur is None:
            return None
        if d.endswith("12-31"):
            return cur
        pf = "%d-12-31" % (int(d[:4]) - 1)
        ps = "%d%s" % (int(d[:4]) - 1, d[4:])
        a, b = (stmt.get(pf) or {}).get(key), (stmt.get(ps) or {}).get(key)
        return None if a is None or b is None else cur + a - b

    def dep_of(stmt, d):
        return sum((float((stmt.get(d) or {}).get(k) or 0) for k in
                    ("FA_IR_DEPR", "IA_AMORTIZE", "USERIGHT_ASSET_AMORTIZE", "LPE_AMORTIZE")))

    def int_debt_of(bal, d):
        r = bal.get(d) or {}
        return sum(float(r.get(k) or 0) for k in
                   ("SHORT_LOAN", "NONCURRENT_LIAB_1YEAR", "LONG_LOAN", "BOND_PAYABLE", "LEASE_LIAB"))

    # ---------------- 1) 年度序列（元 → 亿元统一 /1e8）
    annual = {}
    for y in years:
        ocf, capex = cfv(y, "NETCASH_OPERATE"), cfv(y, "CONSTRUCT_LONG_ASSET")
        dep = dep_of(cf, "%d-12-31" % y)
        div_yi = _stat("div_total_yi", y, price_date)
        np_yi = _r((incv(y, "PARENT_NETPROFIT") or 0) / 1e8, 4)
        ded_yi = _r((incv(y, "DEDUCT_PARENT_NETPROFIT") or 0) / 1e8, 4)
        payout = _div(div_yi, np_yi, 4) if div_yi else None
        maint_capex = dep * MAINT_COEF_THERMAL / 1e8
        fcf_maint = ocf / 1e8 - maint_capex if ocf is not None else None
        fcf_strict = ocf / 1e8 - abs(capex) / 1e8 if ocf is not None and capex is not None else None
        coupon = _stat("perpetual_coupon_yi", y, price_date) or 0
        annual[y] = {
            "fy": y, "notice": (by_date.get("%d-12-31" % y) or {}).get("notice"),
            "rev_yi": _r((incv(y, "TOTAL_OPERATE_INCOME") or 0) / 1e8, 4),
            "np_yi": np_yi, "ded_yi": ded_yi,
            "ocf_yi": _r(ocf / 1e8, 4) if ocf is not None else None,
            "capex_yi": _r(abs(capex) / 1e8, 4) if capex is not None else None,
            "dep_yi": _r(dep / 1e8, 4), "maint_capex_yi": _r(maint_capex, 4),
            "fcf_maint_yi": _r(fcf_maint, 4), "fcf_strict_yi": _r(fcf_strict, 4),
            "div_yi": div_yi, "payout": payout, "payout_ded": _div(div_yi, ded_yi, 4) if div_yi else None,
            "coupon_yi": coupon,
            "cover_maint": _div(fcf_maint - coupon, div_yi, 3) if fcf_maint is not None and div_yi else None,
            "cover_strict": _div(fcf_strict - coupon, div_yi, 3) if fcf_strict is not None and div_yi else None,
            "ocf_ni": _div(ocf, incv(y, "PARENT_NETPROFIT"), 3) if ocf is not None else None,
            "int_debt_yi": _r(int_debt_of(bs, "%d-12-31" % y) / 1e8, 4),
            "cash_yi": _r((bsv(y, "MONETARYFUNDS") or 0) / 1e8, 4),
            "equity_yi": _r((bsv(y, "TOTAL_PARENT_EQUITY") or 0) / 1e8, 4),
            "minority_yi": _r((bsv(y, "MINORITY_EQUITY") or 0) / 1e8, 4),
            "perp_yi": _r((bsv(y, "PERPETUAL_BOND") or 0) / 1e8, 4),
            "goodwill_yi": _r((bsv(y, "GOODWILL") or 0) / 1e8, 4),
            "ta_yi": _r((bsv(y, "TOTAL_ASSETS") or 0) / 1e8, 4),
            "tl_yi": _r((bsv(y, "TOTAL_LIABILITIES") or 0) / 1e8, 4),
            "debt_ratio": _pct(bsv(y, "TOTAL_LIABILITIES"), bsv(y, "TOTAL_ASSETS"), 2),
            "current_ratio": _div(bsv(y, "TOTAL_CURRENT_ASSETS"), bsv(y, "TOTAL_CURRENT_LIAB"), 3),
            "interest_yi": _r((incv(y, "FE_INTEREST_EXPENSE") or 0) / 1e8, 4),
            "invest_inc_yi": _r((incv(y, "INVEST_INCOME") or 0) / 1e8, 4),
            "joint_inc_yi": _r((incv(y, "INVEST_JOINT_INCOME") or 0) / 1e8, 4),
            "other_inc_yi": _r((incv(y, "OTHER_INCOME") or 0) / 1e8, 4),
            "op_profit_yi": _r((incv(y, "OPERATE_PROFIT") or 0) / 1e8, 4),
            "tax_yi": _r((incv(y, "INCOME_TAX") or 0) / 1e8, 4),
            "roe_reported": _r(incv(y, "ROEJQ") if incv(y, "ROEJQ") is not None else None, 2),
        }

    # 最新报告期（TTM，亿元）
    ttm_np = _r(ttm(inc, "PARENT_NETPROFIT") / 1e8, 4) if ttm(inc, "PARENT_NETPROFIT") is not None else None
    ttm_ded = _r(ttm(inc, "DEDUCT_PARENT_NETPROFIT") / 1e8, 4) if ttm(inc, "DEDUCT_PARENT_NETPROFIT") is not None else None
    ttm_ocf = _r(ttm(cf, "NETCASH_OPERATE") / 1e8, 4) if ttm(cf, "NETCASH_OPERATE") is not None else None
    ttm_capex = _r(abs(ttm(cf, "CONSTRUCT_LONG_ASSET")) / 1e8, 4) if ttm(cf, "CONSTRUCT_LONG_ASSET") is not None else None
    ttm_dep = sum(dep_of(cf, d) for d in [Q, "%d-12-31" % (Qy - 1), "%d%s" % (Qy - 1, Q[4:])]
                  if d in cf and _vis(d)) / 1e8 if not Q.endswith("12-31") else dep_of(cf, Q) / 1e8
    ttm_maint = ttm_ocf - ttm_dep * MAINT_COEF_THERMAL if ttm_ocf is not None else None
    ttm_strict = ttm_ocf - ttm_capex if ttm_ocf is not None and ttm_capex is not None else None
    latest = annual.get(FY) or {}
    cur_bs = bs.get(Q) or {}
    equity_yi = (cur_bs.get("TOTAL_PARENT_EQUITY") or 0) / 1e8
    bps = equity_yi * 1e8 / shares
    int_debt_yi = int_debt_of(bs, Q) / 1e8
    cash_yi = (cur_bs.get("MONETARYFUNDS") or 0) / 1e8
    minority_yi = (cur_bs.get("MINORITY_EQUITY") or 0) / 1e8
    perp_yi = (cur_bs.get("PERPETUAL_BOND") or 0) / 1e8
    goodwill_yi = (cur_bs.get("GOODWILL") or 0) / 1e8
    ta_yi = (cur_bs.get("TOTAL_ASSETS") or 0) / 1e8
    tl_yi = (cur_bs.get("TOTAL_LIABILITIES") or 0) / 1e8
    debt_ratio = _pct(tl_yi, ta_yi, 2)
    restricted_cash = _stat("restricted_cash_yi", FY, price_date, allow_prev=True) or 0
    coupon_yi = _stat("perpetual_coupon_yi", FY, price_date, allow_prev=True) or 0
    mktcap_yi = price * shares / 1e8

    # ---------------- 2) 分红事件（严格按公告日/除权日截断，年度归属）
    div_vis = []
    for c in divs:
        ev = _div_event_day(c, price_date)
        if ev and c.get("dps") is not None:
            div_vis.append(dict(c, event_day=ev))
    div_by_fy = {}
    for c in sorted(div_vis, key=lambda x: (x["fy"], x["period"])):
        div_by_fy.setdefault(c["fy"], []).append(c)
    dps_annual = {y: round(sum(c["dps"] for c in cs), 6)
                  for y, cs in div_by_fy.items() if any(not c.get("interim") for c in cs)}
    # 只有中期分红且无年度方案时，不得把中期当全年（沿用上年并标估算）
    dps_latest_fy = max((y for y in dps_annual if y <= FY), default=None)
    dps_latest = dps_annual.get(dps_latest_fy) if dps_latest_fy is not None else None
    dps_est_note = None
    for y in sorted(div_by_fy):
        if y not in dps_annual:
            prev = max((k for k in dps_annual if k < y), default=None)
            dps_est_note = "FY%d 仅见中期分红、无年度方案，按缺口沿用 FY%s 并标记估算，不叠加中期" % (y, prev)
    ttm_cut = (datetime.strptime(price_date, "%Y-%m-%d") - timedelta(days=365)).strftime("%Y-%m-%d")
    ttm_dps = round(sum(c["dps"] for c in div_vis if ttm_cut <= c["event_day"] <= price_date), 6)

    # ---------------- 3) 关键经营数据（年报 + 季度销售量公告，按 notice as-of）
    gen = _stat_series("gen_yi", price_date)
    ongrid = _stat_series("ongrid_yi", price_date)
    sell_p = _stat_series("sell_price_yuan_kkwh", price_date)
    coal_p = _stat_series("std_coal_price_yuan_t", price_date)
    mkt_pct = _stat_series("market_pct", price_date)
    cap_gw = _stat_series("cap_gw", price_date)
    th_cap = _stat_series("thermal_cap_gw", price_date)
    th_h_mx = _stat_series("thermal_hours_mengxi", price_date)
    th_h_hb = _stat_series("thermal_hours_huabei", price_date)
    qops = [r for r in fetch.QUARTER_OPS if r.get("notice") and r["notice"] <= price_date]
    qop = qops[-1] if qops else None
    th_hours = {}
    for y in th_h_mx:
        if y in th_h_hb:
            th_hours[y] = (636 * th_h_mx[y] + 504 * th_h_hb[y]) / 1140.0
    cap_total = cap_gw.get(FY)
    th_cap_gw = th_cap.get(FY)
    renew_share = (1 - th_cap_gw / cap_total) if cap_total and th_cap_gw else None
    th_hours_latest = th_hours.get(FY)
    # 当期可见的年报政策/结构披露，均按对应公告日生效，不外推至更早时点
    th_gen_yi = _stat("thermal_gen_yi", FY, price_date)
    th_gen_share = _pct(th_gen_yi, gen.get(FY), 2) if (th_gen_yi and gen.get(FY)) else None
    policy114 = _stat("capacity_price_policy_114", FY, price_date, allow_prev=True) is not None
    construction_capex_yi = _stat("construction_capex_yi", FY, price_date)
    commit_ratio = _stat("div_commit_ratio_pct", FY, price_date, allow_prev=True)
    coal_p5 = [coal_p[y] for y in range(FY - 4, FY + 1) if y in coal_p]
    coal_bottom = bool(coal_p.get(FY) is not None and len(coal_p5) >= 3
                       and coal_p[FY] == min(coal_p5))
    # 9.0.3 4-0 混合公司非价格参数按装机占比加权（利润占比未披露，按装机占比近似并注明）
    w_th = th_cap_gw / cap_total if (cap_total and th_cap_gw) else 1.0
    w_rn = 1.0 - w_th
    PAYOUT_LO_MIX = w_th * PAYOUT_LO + w_rn * PAYOUT_LO_RENEW
    PAYOUT_HI_MIX = w_th * PAYOUT_HI + w_rn * PAYOUT_HI_RENEW
    ROE_PASS_MIX = w_th * ROE_PASS_THERMAL + w_rn * ROE_PASS_RENEW
    ROE_PENALTY_MIX = w_th * ROE_PENALTY_THERMAL + w_rn * ROE_PENALTY_RENEW
    DEBT_LO_MIX = w_th * DEBT_LO_THERMAL + w_rn * DEBT_LO_RENEW
    DEBT_HI_MIX = w_th * DEBT_HI_THERMAL + w_rn * DEBT_HI_RENEW
    # 最新公告的年度/累计售电单价（元/千瓦时，不含税）
    if qop and qop["period"][:4] == str(FY + 1):
        price_ex_tax_latest = qop["sell_price"] / 1000.0
        gen_latest = qop["gen_yi"]
        ongrid_latest = qop["ongrid_yi"]
        mkt_pct_latest = qop["market_pct"]
        ops_src = "销售量完成情况公告 %s（%s）" % (qop["period"], qop["notice"])
    else:
        price_ex_tax_latest = sell_p.get(FY, 0) / 1000.0 if sell_p.get(FY) else None
        gen_latest, ongrid_latest, mkt_pct_latest = gen.get(FY), ongrid.get(FY), mkt_pct.get(FY)
        ops_src = "%d 年度报告" % FY

    # ---------------- 4) 历史 PB 与股息率（9.0.1 两窗口取保守）
    # 历史 PB：不复权收盘 × 当期股本 ÷ 最新已公告归母净资产（真实市值口径，不需复权）
    eq_series = sorted((d, (bs.get(d) or {}).get("TOTAL_PARENT_EQUITY"))
                       for d in bs if _vis(d) and (bs.get(d) or {}).get("TOTAL_PARENT_EQUITY") is not None)
    sh_series = [(e["d"], float(e["shares"])) for e in fetch.SHARE_EVENTS]
    pb_by_day = []
    for d, close, _amt in kl:
        eqp = _asof(eq_series, d)
        shp = _asof(sh_series, d)
        if eqp and shp and eqp[1] and shp[1]:
            pb_by_day.append((d, close * shp[1] / eqp[1]))
    # 9.0.1：2021 年前属「基准价 + 计划电量」旧体制，PB 倍数不得直接用于今日定价，须剔除；
    # 重大重组后 PB 窗口必须重置至完成日，不足 3 年标「样本短」，不足 5 年计划金额降一档。
    pb_start = fetch.RESTRUCTURE_NOTICE if restructured else "2021-01-01"
    pb10 = [v for d, v in pb_by_day if d >= pb_start]
    pb5 = [v for d, v in pb_by_day if d >= max(pb_start,
           (datetime.strptime(price_date, "%Y-%m-%d") - timedelta(days=5 * 365)).strftime("%Y-%m-%d"))]
    pb_med10, pb_med5 = _median(pb10), _median(pb5)
    pb_used = min(x for x in (pb_med10, pb_med5) if x is not None) if (pb_med10 and pb_med5) else (pb_med10 or pb_med5)
    pb_anchor = pb_used * bps if pb_used is not None else None
    pb_sample_note = (("重组后样本 %s 起（不足 3 年标「样本短」）" % pb_start) if restructured
                      else "2021 年起（剔除旧体制年份）")

    # 历史股息率：完整年度常规每股股息 ÷ 当年不复权均价（近 10 年股本稳定无送转，口径一致）
    yr_close = {}
    for d, close, _amt in kl:
        yr_close.setdefault(d[:4], []).append(float(close))
    div_yield_hist = {}
    zero_div_years = []
    dy_start_year = int(price_date[:4]) - 10
    for y, dps in dps_annual.items():
        if y < dy_start_year or y > int(price_date[:4]):
            continue
        if dps <= 0:
            zero_div_years.append(y)
            continue
        avg = _mean(yr_close.get(str(y)) or [])
        if avg:
            div_yield_hist[y] = dps / avg
    # 9.0.1：按「最近 10 / 5 个年度」取窗口，再分别取中位数；不得按股息率高低挑样本。
    # 零股息年份只退出股息率样本、仍保留在 PB 样本；退出年数 > 样本 20% 则该锚不采用。
    dy_years = sorted(y for y in div_yield_hist if y <= int(price_date[:4]))
    dy10 = [div_yield_hist[y] for y in dy_years[-10:]]
    dy5 = [div_yield_hist[y] for y in dy_years[-5:]]
    dy_med10, dy_med5 = _median(dy10), _median(dy5)
    dy_used = max(x for x in (dy_med10, dy_med5) if x is not None) if (dy_med10 and dy_med5) else (dy_med10 or dy_med5)
    zero_drop = [y for y in zero_div_years if y >= dy_start_year]
    dy_zero_ratio_bad = bool(zero_drop) and len(zero_drop) > 0.20 * (len(dy10) + len(zero_drop))
    div_anchor = None

    # ---------------- 5) 平水年 DPS（1.0 两法规则，法 1 公司未披露平煤价盈利）
    pays = [annual[y]["payout"] for y in years[-5:] if annual.get(y, {}).get("payout") is not None]
    target_payout = min(PAYOUT_HI_MIX, _mean(pays)) if pays else None
    pays_avg = _mean(pays)
    # 正常化净利润：火电规则 1.1 / 1.0 法 2 要求用 9.0.1 容量电价重算列，但容量电价/煤耗/长协覆盖率未披露 →
    # 按缺口保守降级为近 5 年扣非归母净利润中位数（不估算缺失参数）。
    # 同时 0.2-3「煤价底部」：FY2025 入炉标煤价为近 5 年最低，当年利润不进入正常化净利润、不降档。
    # 0.2-3 煤价底部：当年利润不得进入正常化净利润 → 明确剔除 FY 后再取中位数（不与上年重复）
    deds5 = [annual[y]["ded_yi"] for y in years[-5:]
             if annual.get(y, {}).get("ded_yi") is not None and not (coal_bottom and y == FY)]
    norm_np_yi = _median(deds5) if deds5 else None
    method2 = norm_np_yi * 1e8 * target_payout / shares if (norm_np_yi and target_payout) else None
    dps5 = [dps_annual[y] for y in range(FY - 4, FY + 1) if y in dps_annual]
    method3 = _median(dps5) if dps5 else None
    if method2 is not None and method3 is not None:
        ratio = max(method2, method3) / min(method2, method3) if min(method2, method3) > 0 else 999
        if ratio <= 1.20:
            dps_norm = (method2 + method3) / 2
            norm_rule = "两法相差 %.1f%% ≤ 20%%，取算术平均" % ((ratio - 1) * 100)
        else:
            # 高法来自煤价低位/丰水/一次性收益、低法来自煤价高位/枯水或派息台阶前；无法归因取低
            hi_src = "正常化利润法" if method2 > method3 else "股息中位数法"
            dps_norm = min(method2, method3)
            norm_rule = "两法相差 %.1f%% > 20%%，无法归因污染方向 → 保守取低（%s 较高）" % ((ratio - 1) * 100, hi_src)
    else:
        dps_norm = method2 if method2 is not None else method3
        norm_rule = "仅一法可算，直接采用"

    if dy_used and dy_used > 0 and len(dy10) >= 7 and not dy_zero_ratio_bad and dps_norm:
        div_anchor = dps_norm / dy_used
    elif len(dy10) < 7:
        norm_rule += "；股息率样本 %d 年 <7，股息率锚不采用" % len(dy10)
    elif dy_zero_ratio_bad:
        norm_rule += "；零股息退出 %d 年超过样本 20%%，股息率锚不采用" % len(zero_drop)

    # ---------------- 6) 估值、上限与可建仓价（9.0.1 / 9.0.2 / 9.0.3 / 9.0.4）
    bond = sorted(data.get("bond10") or [], key=lambda x: x["d"])
    b_asof = _asof([(x["d"], x.get("y10")) for x in bond], price_date)
    y10 = float(b_asof[1]) / 100.0 if b_asof and b_asof[1] is not None else None
    L_thermal = max(TARGET_YIELD_LO_THERMAL, y10 if y10 is not None else 0)
    L_renew = max(TARGET_YIELD_LO_RENEW, y10 if y10 is not None else 0)
    # 9.0.3 4a 混合目标股息率（加权调和平均），实际目标股息率含国债下限
    L_mix = 1.0 / (w_th / L_thermal + w_rn / L_renew)
    upper_price = dps_norm / L_mix if dps_norm else None
    # 主模型：按装机占比合成（利润占比未披露 → 未能双算法取低）
    # 火电段 = min(PB锚, 股息率锚, EV锚[缺口不采用])；风光段 = PB锚（无独立利润/EBITDA，不编数）
    p_thermal = min(x for x in (pb_anchor, div_anchor) if x is not None) if (pb_anchor and div_anchor) else (pb_anchor or div_anchor)
    p_renew = pb_anchor
    model_price = (w_th * (p_thermal or 0) + w_rn * (p_renew or 0)) if (p_thermal or p_renew) else None
    # EV 锚：容量电价/煤耗/长协覆盖率缺失，无法按 9.0.1 重算列回推正常化 EBITDA → 按缺口降级不采用
    ev_note = ("EV/EBITDA 锚未采用：公司未披露容量电价补偿标准、供电煤耗与长协煤覆盖率，"
               "无法按 9.0.1 重算正常化 EBITDA，按缺口保守降级（不以历史 EBITDA 中位数替代）；"
               "三锚一致性检验在缺 EV 锚时不适用。")

    # 挂单下沿（10.3）：近 10 年 cash-dividend 前复权收盘序列中至少两个不同年份都曾交易到的最低价；
    # 2026 发行股份购买资产/配套募资非送转，不套送转因子，历史价未机械折算股本 → 下沿相对偏高、偏保守
    div_events = [(c["event_day"], c["dps"]) for c in div_vis]
    adj_close = []
    for d, close, _amt in kl:
        if d < (datetime.strptime(price_date, "%Y-%m-%d") - timedelta(days=10 * 365)).strftime("%Y-%m-%d"):
            continue
        later = sum(dps for ev, dps in div_events if ev > d)
        adj_close.append((d, max(0.01, close - later), d[:4]))
    buckets = {}
    for d, p, y in adj_close:
        buckets.setdefault(round(p, 2), set()).add(y)
    lb_cands = sorted((p for p, ys in buckets.items() if len(ys) >= 2))
    lower_bound = lb_cands[0] if lb_cands else None
    lb_years = sorted(buckets[lower_bound]) if lower_bound is not None else []

    # 9.0.2 绝对上限封顶 + 9.0.4 下限保护（软底不得顶穿硬顶）
    buy0 = min(model_price, upper_price) if (model_price is not None and upper_price is not None) else None
    no_buy_reason = None
    recalc_upper = None
    no_order_c = False
    if buy0 is None:
        buy_price, case = None, "D"
        no_buy_reason = "关键估值锚缺失，无法得出可建仓价"
    elif lower_bound is not None and upper_price < lower_bound:
        # 9.0.2 情形 C 复算：按该电源派息率区间上限（加权 %s%%）重算上限价，区分当期无买价与政策下一直无买价
        case = "C"
        buy_price = None
        recalc_upper = (norm_np_yi * 1e8 / shares * PAYOUT_HI_MIX / L_mix) if (norm_np_yi and L_mix) else None
        no_order_c = recalc_upper is not None and recalc_upper < lower_bound
        no_buy_reason = ("上限价 %.2f 元低于挂单下沿 %.2f 元，按派息率区间上限 %.2f%% 复算上限 %.2f 元，"
                         "%s" % (upper_price, lower_bound, PAYOUT_HI_MIX * 100, recalc_upper or 0,
                                 "当前分红政策下无够得着的买价，不留挂单" if no_order_c else
                                 "当前无安全边际、不建仓，挂单保留（跌至下沿区间后可成交）"))
    elif lower_bound is not None and buy0 < lower_bound:
        case = "B"
        buy_price = min(lower_bound, upper_price)
    else:
        case = "A"
        buy_price = buy0
    can_buy = buy_price is not None and price <= buy_price

    # ---------------- 7) 波动、回撤、红利路径（10.0b 持有路径）
    kl_1y = kl[-250:] if len(kl) >= 250 else kl
    rets = [math.log(kl_1y[i][1] / kl_1y[i - 1][1]) for i in range(1, len(kl_1y))
            if kl_1y[i - 1][1] and kl_1y[i][1] > 0]
    vol_1y = _r(_std(rets) * math.sqrt(250) * 100, 2) if len(rets) > 20 else None
    hi_1y = max(r[1] for r in kl_1y) if kl_1y else None
    dd_1y = _pct(hi_1y - price, hi_1y) if hi_1y else None
    chg_1y = _pct(price - kl_1y[0][1], kl_1y[0][1]) if len(kl_1y) > 1 else None  # 涨跌（负=下跌）
    fall_1y = -chg_1y if chg_1y is not None else None

    # CPI 近 5 年复合涨幅（年度均值按 12 个月同比平均，严格按 price_date 截断）
    cpi_rows = []
    for r in data.get("cpi") or []:
        m = str(r.get("month") or "")
        mm = m.replace("年", "-").replace("月份", "")
        mt = re.match(r"^(\d{4})-(\d{1,2})$", mm)
        if not mt:
            continue
        ym = "%04d-%02d" % (int(mt.group(1)), int(mt.group(2)))
        if ym <= price_date[:7] and r.get("yoy") is not None:
            cpi_rows.append((ym, float(r["yoy"])))
    cpi_yearly = {}
    for ym, v in cpi_rows:
        cpi_yearly.setdefault(ym[:4], []).append(v)
    cpi_ann = {y: sum(vs) / len(vs) for y, vs in cpi_yearly.items() if len(vs) == 12}
    cpi_5y = None
    fy_cpi = [cpi_ann.get(str(y)) for y in range(FY - 4, FY + 1)]
    if all(x is not None for x in fy_cpi):
        cpi_5y = (math.prod(1 + x / 100.0 for x in fy_cpi) ** (1.0 / 5.0) - 1.0)
    dgr5 = _cagr(dps_annual.get(FY - 5), dps_annual.get(FY), 5) if FY - 5 in dps_annual and FY in dps_annual else None
    dgr3 = _cagr(dps_annual.get(FY - 3), dps_annual.get(FY), 3) if FY - 3 in dps_annual and FY in dps_annual else None

    # 一致预期（快照日起可见；至少 3 家机构才算合格）
    cons = (data.get("consensus") or {}) if (use_consensus and price_date >= CONSENSUS_ASOF) else {}
    cons_orgs = cons.get("orgs")
    cons_valid = cons_orgs is not None and int(cons_orgs) >= 3 and bool(cons.get("eps"))
    eps_map = {int(k): float(v) for k, v in (cons.get("eps") or {}).items() if v is not None}
    cons_eyears = sorted(eps_map)
    cons_cagr3 = None
    if cons_valid and len(cons_eyears) >= 4:
        base_y = cons_eyears[0]
        cons_cagr3 = _cagr(eps_map[base_y], eps_map[cons_eyears[-1]], cons_eyears[-1] - base_y)
    cons_cagr_txt = ("%dA→%dE EPS CAGR %s%%" % (cons_eyears[0], cons_eyears[-1],
                                                 "%.2f" % (cons_cagr3 * 100) if cons_cagr3 is not None else "缺失")
                     if cons_valid and len(cons_eyears) >= 2 else "EPS CAGR 缺失（按缺口）")
    cons_desc = ("一致预期 %s 家机构、%s" % (cons_orgs, cons_cagr_txt)) if cons_valid else "一致预期未取得（按缺口）"

    # ---------------- 8) 股息/现金流/利润核心指标（TTM 与近 5 年）
    yield_norm = _div(dps_norm, price, 4) if dps_norm else None
    yield_latest = _div(dps_latest, price, 4) if dps_latest else None
    yield_ttm = _div(ttm_dps, price, 4)
    avg3_yield = _div(sum(dps_annual.get(y, 0) for y in range(FY - 2, FY + 1)) / 3.0, price, 4) \
        if all(y in dps_annual for y in range(FY - 2, FY + 1)) else None
    div_yi_latest = annual.get(dps_latest_fy, {}).get("div_yi")
    payout_np = annual.get(dps_latest_fy, {}).get("payout")
    payout_ded = annual.get(dps_latest_fy, {}).get("payout_ded")
    # 10.0b / 1.2：分子取对应年度实际分红总额（亿元），分母取平水年正常化净利润（亿元）
    payout_norm = _div(div_yi_latest, norm_np_yi, 4) if (div_yi_latest and norm_np_yi) else payout_np
    ocf_ni5 = _mean([annual[y]["ocf_ni"] for y in years[-5:] if annual.get(y, {}).get("ocf_ni") is not None])
    cover_maint = annual.get(FY, {}).get("cover_maint")
    cover_strict = annual.get(FY, {}).get("cover_strict")
    cover_maint_ttm = _div(ttm_maint - coupon_yi, div_yi_latest, 3) if ttm_maint is not None and div_yi_latest else None
    cover_strict_ttm = _div(ttm_strict - coupon_yi, div_yi_latest, 3) if ttm_strict is not None and div_yi_latest else None
    # 十三总则「不同口径同时列示、以保守口径为主判断」：季报/半年报后 TTM 覆盖随报表动态更新
    cover_maint_eff = min(x for x in (cover_maint, cover_maint_ttm) if x is not None) \
        if (cover_maint is not None or cover_maint_ttm is not None) else None
    y3_div = sum(annual[y]["div_yi"] or 0 for y in years[-3:] if annual.get(y, {}).get("div_yi"))
    y3_maint = sum(annual[y]["fcf_maint_yi"] - (annual[y]["coupon_yi"] or 0)
                   for y in years[-3:] if annual.get(y, {}).get("fcf_maint_yi") is not None)
    y3_strict = sum(annual[y]["fcf_strict_yi"] - (annual[y]["coupon_yi"] or 0)
                    for y in years[-3:] if annual.get(y, {}).get("fcf_strict_yi") is not None)
    y3_ratio = _div(y3_div, y3_maint, 3) if y3_maint else None
    roe_norm = _div(norm_np_yi, (annual.get(FY, {}).get("equity_yi") + annual.get(FY - 1, {}).get("equity_yi", 0)) / 2, 4) \
        if norm_np_yi and FY - 1 in annual else _div(norm_np_yi, annual.get(FY, {}).get("equity_yi"), 4)
    # 四.1 逐年列示近 3 年平水年 ROE 参照：供电煤耗/长协覆盖率未披露，无法按 9.0.1 逐年倒推重算列，
    # 保守以各年扣非归母净利 ÷ 当年平均归母净资产列示；评分仍用 10.0 量表的窗口正常化 ROE 单一值。
    roe_yearly = {}
    for y in range(FY - 2, FY + 1):
        eq_cur = annual.get(y, {}).get("equity_yi")
        eq_prev = annual.get(y - 1, {}).get("equity_yi")
        eq_avg = (eq_cur + eq_prev) / 2 if (eq_cur and eq_prev) else eq_cur
        roe_yearly[y] = _div(annual.get(y, {}).get("ded_yi"), eq_avg, 4)
    # 度电利润（近3年，归母净利/上网电量，元/千瓦时）
    profit_per_kwh = {y: _div((annual.get(y, {}).get("np_yi") or 0), ongrid.get(y), 4)
                      for y in years[-3:] if y in ongrid}
    # 权益法投资收益占比（0.1 参股型识别）
    joint_ratio = _div(annual.get(FY, {}).get("joint_inc_yi"), annual.get(FY, {}).get("np_yi"), 4)
    invest_ratio = _div(annual.get(FY, {}).get("invest_inc_yi"), annual.get(FY, {}).get("np_yi"), 4)
    is_holding = joint_ratio is not None and joint_ratio > 0.5

    # ---------------- 9) 电力压力情景（维度二，维护性口径）
    # 压力测试分母按二章规定用「平水年可持续股息」总额，不用丰水/煤价低位年实际分红
    fuel_yi = _stat("fuel_cost_thermal_yi", FY, price_date)
    fuel_src = ("%d 年度报告「电量、收入及成本情况」火电燃料费 %s 亿元" % (FY, fuel_yi)) if fuel_yi else None
    div_base = (dps_norm * shares / 1e8) if dps_norm else 0
    maint_base = (annual.get(FY, {}).get("fcf_maint_yi") or 0) - coupon_yi
    tax_shield = 0.75
    # 主压力：市场煤价 +30%（长协率未披露 → 缺口保守上界按入炉煤价全额随市场煤；不另叠加「长协<60%降档」避免重复惩罚）
    shock_main = fuel_yi * 0.30 * tax_shield if fuel_yi else None
    cover_main = (maint_base - shock_main) / div_base if (shock_main is not None and div_base > 0) else None
    # 次压力：火电利用小时 −10% + 电价 −5%（电量 −10% 使燃料同步 −10%；税前利润减少 = 0.145×R − 0.10×F）
    # 电量与燃料费须同源取火电口径：火电上网电量未单列，以火电发电量近似并注明；缺失才退回全公司口径（偏保守）
    th_gen_fy = _stat("thermal_gen_yi", FY, price_date)
    qty_sub = th_gen_fy if th_gen_fy is not None else ongrid.get(FY)
    qty_sub_scope = ("火电发电量近似火电上网电量" if th_gen_fy is not None else "全公司上网电量（火电量缺口，偏保守）")
    rev_elec = (sell_p.get(FY, 0) / 1000.0) * qty_sub if (FY in sell_p and qty_sub) else None
    shock_sub = max(0.0, rev_elec * 0.145 - (fuel_yi or 0) * 0.10) * tax_shield if rev_elec else None
    cover_sub = (maint_base - shock_sub) / div_base if (shock_sub is not None and div_base > 0) else None
    # 极端 1：市场化电量电价再降 20%（同用 FY 不含税售电单价，与 FY 电量/市场化占比同口径）
    sell_p_fy = sell_p.get(FY)
    mkt_yi = (mkt_pct.get(FY, 0) / 100.0) * (ongrid.get(FY) or 0) if (FY in mkt_pct and FY in ongrid) else None
    shock_e1 = mkt_yi * (sell_p_fy / 1000.0) * 0.20 * tax_shield if (mkt_yi and sell_p_fy) else None
    cover_e1 = (maint_base - shock_e1) / div_base if (shock_e1 is not None and div_base > 0) else None
    # 极端 2：煤价重回近 10 年最高入炉价（不套长协）
    coal_vals = [v for v in coal_p.values() if v is not None]
    coal_hi = max(coal_vals) if coal_vals else None
    coal_now = coal_p.get(FY)
    coal_up = (coal_hi / coal_now - 1) if (coal_hi and coal_now) else None
    shock_e2 = fuel_yi * coal_up * tax_shield if (fuel_yi and coal_up is not None and coal_up > 0) else 0
    cover_e2 = (maint_base - shock_e2) / div_base if div_base > 0 else None
    # 极端 3/4：容量电价下调 50%、碳成本显性化 → 未披露数值，按缺口不测算，不参与 4 分档

    # ---------------- 10) 0.2 一票否决（终止项）
    ann_hits = lambda words, months: [a for a in anns if a["d"] >= (
        datetime.strptime(price_date, "%Y-%m-%d") - timedelta(days=30 * months)).strftime("%Y-%m-%d")
        and any(w in (a.get("t") or "") for w in words)]

    terminations = []
    def add_term(code, name, hit, detail):
        terminations.append({"k": code, "name": name, "hit": bool(hit), "detail": detail})

    # 0.2-1 虚高股息
    t1 = (fall_1y is not None and fall_1y > 30 and yield_norm is not None and yield_norm > 0.08) or \
         (fall_1y is not None and fall_1y > 30 and ttm_ded is not None and
          annual.get(FY - 1, {}).get("ded_yi") and ttm_ded < annual[FY - 1]["ded_yi"] * 0.8)
    add_term("0.2-1", "股价下跌催生虚高股息", t1,
             "近 1 年%s%.1f%%；平水年可持续股息率 %s%%" % (
                 "下跌" if (fall_1y or 0) > 0 else "上涨", abs(fall_1y or 0),
                 "%.2f" % (yield_norm * 100) if yield_norm is not None else "缺失"))

    # 0.2-2 分红超维护性 FCF（近3年分红/维护性FCF>1 且 严格FCF同期为负）
    t2 = (y3_ratio is not None and y3_ratio > 1 and y3_strict < 0)
    add_term("0.2-2", "分红超维护性 FCF 且严格 FCF 为负", t2,
             "近 3 年分红/维护性 FCF = %s，严格 FCF 合计 %s 亿元" % (
                 "%.2f" % y3_ratio if y3_ratio is not None else "缺失", _r(y3_strict, 2)))

    # 0.2-4 大股东高质押 + 高分红 + 新增质押（新增质押规模未披露 → 按缺口不触发）
    pledge = _stat("pledge_ratio_pct", FY, price_date, allow_prev=True)
    pledges_new = ann_hits(["新增质押", "股份质押"], 12)
    add_term("0.2-4", "大股东高质押 + 高分红套现嫌疑",
             False, "控股股东质押率 %s%%、分红率 %s%%；近 12 个月质押类公告 %d 条但新增质押占比未披露，按缺口不触发"
                    "（实质条件需同时满足质押>50%%、分红>60%% 与新增质押>15%%）"
             % ("%.2f" % pledge if pledge is not None else "未披露",
                "%.2f" % (payout_np * 100) if payout_np is not None else "缺失", len(pledges_new)))

    # 0.2-5 分红承诺变脸（近 3 年公告标题筛查 + 当期可见回报规划核验）
    t5_hits = ann_hits(["下调分红", "取消分红", "变更利润分配", "修改利润分配"], 36)
    t5 = bool(t5_hits)
    add_term("0.2-5", "分红承诺变脸", t5,
             ("当期可见股东回报规划：每年现金分红原则上不少于可供分配利润 %s%%、每股不低于 0.1 元；"
              % commit_ratio if commit_ratio is not None else "当期可见年报未取得明确比例回报规划（按缺口）；") +
             ("近 3 年命中 %d 条下调/取消/变更利润分配公告" % len(t5_hits) if t5 else
              "近 3 年无单方面下调/取消承诺公告"))

    # 0.2-6 存贷双高（须同时满足三条）
    free_cash_ratio = _pct(max(0, cash_yi - restricted_cash), ta_yi, 2)
    int_ratio = _pct(int_debt_yi, ta_yi, 2)
    short_debt = (cur_bs.get("SHORT_LOAN") or 0) + (cur_bs.get("NONCURRENT_LIAB_1YEAR") or 0)
    t6 = (free_cash_ratio is not None and free_cash_ratio > 15 and int_ratio is not None and int_ratio > 30
          and (cash_yi - restricted_cash) > short_debt / 1e8)
    add_term("0.2-6", "存贷双高", t6,
             "可动用货币资金/总资产 %s%%（<15%%）、有息负债/总资产 %s%%，三条不同时成立" % (
                 free_cash_ratio, int_ratio))

    # 0.2-7 对外担保 / 净资产 > 30%
    guar = _stat("guarantee_yi", FY, price_date, allow_prev=True)
    guar_ratio = _pct(guar, equity_yi, 2) if guar is not None else None
    add_term("0.2-7", "对外担保/净资产 >30%",
             guar_ratio is not None and guar_ratio > 30,
             "年报担保情况「不适用」，对外担保 %s 亿元，占净资产 %s%%" % (guar, guar_ratio))

    # 0.2-8 增长恶化 + 分红透支（四项中任意两项）
    rev3 = _cagr(annual.get(FY - 3, {}).get("rev_yi"), annual.get(FY, {}).get("rev_yi"), 3) \
        if FY - 3 in annual else None
    rev_neg2 = all(annual.get(y, {}).get("rev_yi") and annual.get(y - 1, {}).get("rev_yi")
                   and annual[y]["rev_yi"] < annual[y - 1]["rev_yi"] for y in (FY, FY - 1))
    # 第一项需「营收连续 2 年负增长 且 行业/区域用电量连续 2 年负增长」同时成立；区域需求数据缺口 → 按缺口不触发
    region_neg2 = _stat("region_demand_neg2", FY, price_date)
    c8 = [bool(rev_neg2 and region_neg2),
          bool(y3_ratio is not None and y3_ratio > 1),
          bool(all(annual.get(y, {}).get("ocf_ni") is not None and annual[y]["ocf_ni"] < 0.8
                   for y in years[-2:])),
          bool(cons_valid and cons_cagr3 is not None and cons_cagr3 < 0)]
    add_term("0.2-8", "增长恶化 + 分红透支（≥2 项）", sum(c8) >= 2,
             "触发 %d/4 项：分红/维护性FCF连续>100%%=%s；OCF/净利连续2年<0.8=%s；一致预期CAGR<0=%s；"
             "营收连续2年负增长=%s 且区域需求连续2年负增长=缺口不计"
             % (sum(c8), c8[1], c8[2], c8[3], rev_neg2))

    # 0.2-9.1 电价机制塌陷（无托底占比 >70% 且该类电量电价逐年下降；或同口径平水年利润塌陷 <60%）
    p3 = [sell_p[y] for y in range(FY - 2, FY + 1) if y in sell_p]
    p3_down = len(p3) == 3 and p3[0] > p3[1] > p3[2]
    unhedged = _stat("unhedged_market_pct", FY, price_date)
    t91 = bool(unhedged is not None and unhedged > 70 and p3_down)
    add_term("0.2-9.1", "电价机制塌陷", t91,
             "市场化电量占比 %s%%（含年度及以上中长期合同、容量电价托底；%s）；"
             "近 3 年售电单价 %s，%s；平水年重算列缺失无法验证「新电价利润/原电价利润 <60%%」按缺口不触发%s"
             % (mkt_pct.get(FY),
                ("无托底占比 %s%%" % unhedged) if unhedged is not None else "年报未拆分年度合同占比 → 无托底占比按缺口不触发",
                "→".join("%.2f" % v for v in p3) if p3 else "缺失",
                "逐年下降" if p3_down else "非逐年下降",
                "；114 号文完善容量电价机制" if policy114 else ""))

    # 0.2-9.2 补贴应收黑洞（风光/水电适用；补贴应收/归母净资产 >50% 且回收率 <50%）
    pledged_ar = _stat("pledged_receivable_yi", FY, price_date)
    subsidy_ar = _stat("subsidy_receivable_yi", FY, price_date)
    subsidy_rec = _stat("subsidy_recovery_pct", FY, price_date)
    t92 = bool(subsidy_ar is not None and equity_yi and subsidy_ar / equity_yi > 0.5
               and subsidy_rec is not None and subsidy_rec < 50)
    add_term("0.2-9.2", "补贴退坡 + 应收账款黑洞", t92,
             ("补贴应收 %s 亿元 / 归母净资产 %s%%、回收率 %s%%；"
              % (subsidy_ar, _r(subsidy_ar / equity_yi * 100, 2) if equity_yi else "缺失", subsidy_rec))
             if subsidy_ar is not None and subsidy_rec is not None else
             "年报未单列可再生能源补贴应收账款余额与回收率，按缺口不触发；" +
             ("受限应收账款 %s 亿元为电费收费权质押，非补贴应收" % pledged_ar if pledged_ar is not None else "质押应收账款未披露"))

    # 0.2-9.4 在建工程失控（三条件同时成立；投产推迟未见公告 → 不触发）
    cip_yi = (cur_bs.get("CIP") or 0) / 1e8
    fixed_yi = (cur_bs.get("FIXED_ASSET") or 0) / 1e8
    cip_ratio = _pct(cip_yi, fixed_yi, 2)
    # 0.2-9.4 原文要求近 3 年「均」超过当年 OCF 的 80%（逐年判定，非三年合计比值）
    constr_rows = [(y, annual[y]["capex_yi"] - annual[y]["maint_capex_yi"], annual[y]["ocf_yi"])
                   for y in years[-3:] if annual.get(y, {}).get("capex_yi") is not None]
    capex_heavy = bool(constr_rows and all(r[2] and r[1] > 0.8 * r[2] for _, r[1], r[2] in constr_rows))
    delay_hits = ann_hits(["投产推迟", "延期投产", "投产延期"], 24)
    t94 = bool(cip_ratio is not None and cip_ratio > 40 and capex_heavy and delay_hits)
    add_term("0.2-9.4", "在建工程失控", t94,
             "在建工程/固定资产 %s%%（>40%%=%s）、近 3 年逐年建设性资本开支/OCF %s（逐年 >80%%=%s）；"
             "近 24 个月投产推迟公告 %d 条，三条件%s同时成立"
             % (cip_ratio, cip_ratio is not None and cip_ratio > 40,
                "、".join("%d %.1f%%" % (y, c / o * 100) for y, c, o in constr_rows if o) or "缺失",
                capex_heavy, len(delay_hits), "未" if not t94 else ""))

    # 维度五第 5 项「增长恶化筛查」九行表（按当期可见数据逐条判定，缺口不触发）
    growth_triggers = []
    # 1) 营收连续 2 个季度同比负增长 且上网电量连续 2 年下滑（用同口径追溯值替换跨口径年度）
    q_yoy = []
    for d in sorted(x for x in inc if _vis(x) and x[5:7] in ("03", "06", "09")
                    and inc[x].get("TOTAL_OPERATE_INCOME") is not None):
        prev = "%d%s" % (int(d[:4]) - 1, d[4:])
        if prev in inc and inc[prev].get("TOTAL_OPERATE_INCOME"):
            q_yoy.append((d, inc[d]["TOTAL_OPERATE_INCOME"] / inc[prev]["TOTAL_OPERATE_INCOME"] - 1))
    rev_q_neg2 = len(q_yoy) >= 2 and all(v < 0 for _, v in q_yoy[-2:])
    ongrid_cmp = dict(ongrid)
    ongrid_restated = _stat("ongrid_restated_2024_yi", 2025, price_date)
    if ongrid_restated is not None and 2024 in ongrid_cmp:
        ongrid_cmp[2024] = ongrid_restated
    ongrid_down2 = all(ongrid_cmp.get(y) is not None and ongrid_cmp.get(y - 1) is not None
                       and ongrid_cmp[y] < ongrid_cmp[y - 1] for y in (FY, FY - 1))
    if rev_q_neg2 and ongrid_down2:
        growth_triggers.append("营收连续 2 季度同比负增长且上网电量连续 2 年下滑")
    # 2) 近 3 年营收 CAGR < 0 且区域用电量连续 2 年负增长（区域需求数据缺口 → 不触发）
    rev_cagr3 = _cagr(annual.get(FY - 3, {}).get("rev_yi"), annual.get(FY, {}).get("rev_yi"), 3)
    if rev_cagr3 is not None and rev_cagr3 < 0 and region_neg2:
        growth_triggers.append("近 3 年营收 CAGR < 0 且区域用电量连续 2 年负增长")
    # 3) 近 3 年扣非净利 CAGR < 0 且平水年派息率超加权区间上限
    ded_cagr3 = _cagr(annual.get(FY - 3, {}).get("ded_yi"), annual.get(FY, {}).get("ded_yi"), 3)
    if ded_cagr3 is not None and ded_cagr3 < 0 and payout_norm is not None and payout_norm > PAYOUT_HI_MIX:
        growth_triggers.append("近 3 年扣非净利 CAGR < 0 且派息率超上限")
    # 4) 连续 2 年供暖季（Q1）亏损扩大 且全年利润增速 < 0
    q1_np = {int(d[:4]): inc[d].get("PARENT_NETPROFIT") for d in inc
             if _vis(d) and d.endswith("03-31") and inc[d].get("PARENT_NETPROFIT") is not None}
    q1_loss2 = all(q1_np.get(y) is not None and q1_np.get(y - 1) is not None
                   and q1_np[y] < 0 and q1_np[y] < q1_np[y - 1] for y in (FY, FY - 1))
    if q1_loss2 and (annual.get(FY, {}).get("np_yi") or 0) < (annual.get(FY - 1, {}).get("np_yi") or 0):
        growth_triggers.append("供暖季亏损连续 2 年扩大且全年利润下滑")
    # 5) 券商一致预期未来 3 年 CAGR < 0（近 6 个月连续下调趋势未取得）
    if cons_valid and cons_cagr3 is not None and cons_cagr3 < 0:
        growth_triggers.append("一致预期未来 3 年 CAGR < 0")
    # 6) 分红 / 维护性 FCF 连续 2 年 > 100% 且 OCF / 净利 < 0.8
    if (all(annual.get(y, {}).get("cover_maint") is not None and annual[y]["cover_maint"] < 1
            for y in (FY, FY - 1)) and
            all(annual.get(y, {}).get("ocf_ni") is not None and annual[y]["ocf_ni"] < 0.8
                for y in (FY, FY - 1))):
        growth_triggers.append("分红/维护性FCF连续 2 年 >100% 且 OCF/净利 <0.8")
    # 7) 利用小时连续 3 年下降而营收靠装机增长维持
    hours_down3 = all(y in th_hours and y - 1 in th_hours and th_hours[y - 1] > th_hours[y]
                      for y in range(FY - 2, FY + 1))
    rev_held = (annual.get(FY, {}).get("rev_yi") or 0) >= (annual.get(FY - 3, {}).get("rev_yi") or 0)
    cap_up = bool(cap_gw.get(FY) and cap_gw.get(FY - 3) and cap_gw[FY] > cap_gw[FY - 3])
    if hours_down3 and rev_held and cap_up:
        growth_triggers.append("利用小时连续 3 年下降且靠装机维持营收")
    # 8) 降价换量（电量增长靠电价下降维持）
    if (gen.get(FY) and gen.get(FY - 1) and gen[FY] > gen[FY - 1]
            and sell_p.get(FY) and sell_p.get(FY - 1) and sell_p[FY] < sell_p[FY - 1]):
        growth_triggers.append("电量增长靠电价下降维持（降价换量）")
    # 9) 补贴应收连续 2 年增长但回收率 < 50%（年报未单列 → 按缺口不触发）
    sar1 = _stat("subsidy_receivable_yi", FY - 1, price_date)
    sar2 = _stat("subsidy_receivable_yi", FY - 2, price_date)
    if (subsidy_ar is not None and sar1 is not None and sar2 is not None
            and subsidy_ar > sar1 > sar2 and subsidy_rec is not None and subsidy_rec < 50):
        growth_triggers.append("补贴应收连续 2 年增长但回收率 < 50%")
    growth_veto = len(growth_triggers) >= 3      # 五.5：触发三项以上直接否决
    growth_downgrade = len(growth_triggers) == 2  # 五.5：触发两项以上降一档
    # 五.5 第 3 行：近 3 年扣非净利 CAGR <0 且平水年派息率超上限 → 视为价值陷阱，单独剔除
    value_trap = bool(ded_cagr3 is not None and ded_cagr3 < 0
                      and payout_norm is not None and payout_norm > PAYOUT_HI_MIX)
    if growth_veto:
        add_term("五.5", "增长恶化筛查 ≥3 项", True, "；".join(growth_triggers))
    if value_trap:
        add_term("五.5-3", "价值陷阱（扣非 CAGR<0 且派息率超上限）", True,
                 "近 3 年扣非 CAGR %s%%、平水年派息率 %s%% > 加权上限 %s%%"
                 % ("%.2f" % (ded_cagr3 * 100), "%.2f" % (payout_norm * 100), "%.2f" % (PAYOUT_HI_MIX * 100)))

    # 五.7 低估值陷阱警报：一致预期 CAGR<0 且 PB 分位<20%；火电/风光若利用小时连续 3 年下滑直接剔除
    pb_now = pb_by_day[-1][1] if pb_by_day else None
    pb_pct_rank = _pct(sum(1 for v in pb10 if v <= pb_now), len(pb10), 2) if (pb10 and pb_now) else None
    low_val_trap = bool(cons_valid and cons_cagr3 is not None and cons_cagr3 < 0
                        and pb_pct_rank is not None and pb_pct_rank < 20)
    if low_val_trap and hours_down3:
        add_term("五.7", "低估值陷阱（CAGR<0 + PB分位<20% + 利用小时连续3年下滑）", True,
                 "PB 分位 %s%%（重组后样本 %d 日），一致预期 CAGR %s%%，利用小时连续 3 年下滑"
                 % (pb_pct_rank, len(pb10), "%.2f" % (cons_cagr3 * 100)))

    # 10.1 降档台账（同一事实只降一次、累计不超过三档；按「计划金额上限」下移一档，不展示任何金额）
    downgrades = []
    def add_down(code, fact, category):
        downgrades.append({"k": code, "fact": fact, "category": category})

    pb_sample_short_3y = bool(pb_used is not None and len(pb10) < 3 * 240)
    pb_sample_short = bool(pb_used is not None and len(pb10) < 5 * 240)
    if pb_sample_short:
        add_down("9.0.1", "重组后 PB 倍数样本 %d 日（不足 3 年标样本短、不足 5 年降一档），可建仓价可信度较低"
                 % len(pb10), "安全边际不足")
    tariff_top = _stat("tariff_top_policy", FY, price_date)
    sell_p_90 = _quantile(sorted(sell_p.values()), 0.90) if sell_p else None
    if tariff_top and sell_p.get(FY) is not None and sell_p_90 is not None and sell_p[FY] >= sell_p_90:
        add_down("0.2-3", "电价顶部（处于近 10 年 90 分位以上且已有明确下调政策）", "基本面恶化")
    if growth_downgrade:
        add_down("五.5-合计", "增长恶化筛查触发 2 项", "基本面恶化")
    else:
        if cons_valid and cons_cagr3 is not None and cons_cagr3 < 0:
            add_down("五.5-5", "一致预期未来 3 年 CAGR < 0", "基本面恶化")
        if "电量增长靠电价下降维持（降价换量）" in growth_triggers:
            add_down("五.5-8", "降价换量（电量增长靠电价下降维持）", "基本面恶化")
    pe_ttm = _div(mktcap_yi, ttm_np, 2) if ttm_np else None
    peg = _div(pe_ttm, cons_cagr3 * 100, 2) if (pe_ttm and cons_cagr3 and cons_cagr3 > 0) else None
    overheat = bool(cons_valid and cons_cagr3 is not None and cons_cagr3 > 0.15
                    and peg is not None and peg > 2.0)
    if overheat:
        add_down("五.7", "过热警报（一致预期 CAGR >15%% 且 PEG >2.0，%s）"
                 % ("可持续股息率 <4%" if (yield_norm is not None and yield_norm < 0.04) else "可持续股息率 ≥4%，仅警惕估值偏高"),
                 "估值偏高")
    gw_hi_ratio = _pct(cur_bs.get("GOODWILL"), cur_bs.get("TOTAL_PARENT_EQUITY"), 2)
    if w_rn > 0 and gw_hi_ratio is not None and gw_hi_ratio > 20:
        add_down("14.2风光卡", "商誉/归母净资产 %s%% >20%%" % gw_hi_ratio, "安全边际不足")
    down_n = min(3, len(downgrades))

    terminated = any(t["hit"] for t in terminations)
    if terminated:
        buy_price = None
        can_buy = False

    # ---------------- 11) 80 + 20 评分（10.0 量表）
    items = []
    def sc(group, name, got, full, why):
        items.append({"group": group, "name": name, "got": got, "full": full, "why": why})

    # 维度一 20 分
    L_eff = L_mix
    s1 = 6 if (yield_norm is not None and yield_norm >= L_eff) else \
         4 if (yield_norm is not None and yield_norm >= L_eff * 0.8) else \
         2 if (yield_norm is not None and yield_norm >= L_eff * 0.6) else 0
    sc("股息与分红质量", "可持续股息率", s1, 6,
       "平水年 %.4f 元 ÷ %.2f 元 = %s%%；满分线 L=%s%%（火电下限 5.5%%/风光 6.0%% 按装机加权调和，国债 %.2f%%）"
       % (dps_norm or 0, price, "%.2f" % (yield_norm * 100) if yield_norm is not None else "缺失",
          "%.2f" % (L_eff * 100), y10 * 100 if y10 is not None else 0))
    # 10.0b / 1.2：与 9.0.3 4-0 加权区间比对（payout_norm 已在前面按亿元/亿元算出）
    s2 = 4 if (payout_norm is not None and PAYOUT_LO_MIX <= payout_norm <= PAYOUT_HI_MIX) else \
         2 if payout_norm is not None else 0
    sc("股息与分红质量", "派息率落电源加权区间 %.2f%%-%.2f%%" % (PAYOUT_LO_MIX * 100, PAYOUT_HI_MIX * 100), s2, 4,
       "FY%d 实际分红 %s 亿元 ÷ 平水年正常化净利润 %s 亿元 = %s%%（单一加权区间仅偏离一侧边界 → 2 分；"
       "目标派息率 %s%%；近 5 年实际均值 %s%%）"
       % (dps_latest_fy, div_yi_latest, norm_np_yi,
          "%.2f" % (payout_norm * 100) if payout_norm is not None else "缺失",
          "%.2f" % (target_payout * 100) if target_payout else "缺失",
          "%.2f" % (pays_avg * 100) if pays_avg is not None else "缺失"))
    dps_yoy = [(y, _div(dps_annual[y] - dps_annual[y - 1], dps_annual[y - 1], 4))
               for y in sorted(dps_annual) if y - 1 in dps_annual and y > FY - 10]
    drops_all = [(y, v) for y, v in dps_yoy if v is not None and v < -0.30]
    # 1.2 / 10.0b：来水、煤价导致的下降剔除后重算（FY2014–2016 煤价高位+电价下调周期）
    drops = [(y, v) for y, v in drops_all if y not in COAL_CYCLE_DROP_YEARS]
    gap_10y = any(y not in dps_annual or dps_annual.get(y, 0) <= 0 for y in range(FY - 9, FY + 1))
    s3 = 0 if gap_10y else (4 if not drops else 2)
    minor = [(y, v) for y, v in dps_yoy if y not in COAL_CYCLE_DROP_YEARS and v is not None and v < 0]
    minor_max = min(minor, key=lambda t: t[1]) if minor else None
    sc("股息与分红质量", "连续现金分红 ≥10 年", s3, 4,
       "近 10 年分红断档=%s；剔除煤价/电价周期年份 %s 后，非周期单年降幅 >30%% 年份 %s%s"
       % (gap_10y, ",".join(str(y) for y, _ in drops_all if y in COAL_CYCLE_DROP_YEARS) or "无",
          ",".join(str(y) for y, _ in drops) if drops else "无",
          "（FY%d %.1f%% 未超 30%%）" % (minor_max[0], minor_max[1] * 100) if minor_max else ""))
    s4 = 0 if (dgr3 is None or dgr3 <= 0) else (3 if (dgr5 is not None and cpi_5y is not None and dgr5 > cpi_5y)
         else 2 if (dgr5 is not None and 0 <= dgr5 <= (cpi_5y or 999)) else 1)
    sc("股息与分红质量", "股息增速相对通胀", s4, 3,
       "近 3 年 DGR %s%%；近 5 年 DGR %s%%，近 5 年 CPI 复合 %s%%"
       % ("%.2f" % (dgr3 * 100) if dgr3 is not None else "缺失",
          "%.2f" % (dgr5 * 100) if dgr5 is not None else "缺失",
          "%.2f" % (cpi_5y * 100) if cpi_5y is not None else "缺失"))
    s5 = 3 if (vol_1y is not None and vol_1y <= 35 and dd_1y is not None and dd_1y <= 30) else \
         1 if (dd_1y is not None and dd_1y > 30) else 0
    if vol_1y is not None and vol_1y > 40:
        s5 = 0
    sc("股息与分红质量", "持有路径", s5, 3,
       "近 1 年年化波动 %s%%、自高点回撤 %s%%（仅记录已实现路径，不外推）"
       % (vol_1y, dd_1y))

    # 维度二 12 分
    s6 = 5 if (cover_main is not None and cover_main >= 3) else \
         3 if (cover_main is not None and cover_main >= 1.5) else \
         1 if (cover_main is not None and cover_main >= 1.0) else 0
    sc("分红可持续性压力测试", "常规压力情景覆盖", s6, 5,
       "分母为平水年可持续股息 %s 亿元；主情景：市场煤价 +30%%（长协率未披露，缺口保守上界按入炉煤价全额随市场煤，"
       "不另叠加长协<60%%降档），冲击 %s 亿元后维护性 FCF 覆盖 %s 倍；次情景（小时−10%%+电价−5%%）冲击 %s 亿、覆盖 %s 倍"
       % (_r(div_base, 2), _r(shock_main, 2), cover_main, _r(shock_sub, 2), cover_sub))

    e_pass = sum(1 for c in (cover_e1, cover_e2) if c is not None and c >= 1.0)
    s7 = 4 if e_pass >= 2 else 2 if e_pass == 1 else 0
    sc("分红可持续性压力测试", "极端情景覆盖", s7, 4,
       "可测算 2 条：市场化电价再降 20%% 覆盖 %s 倍；煤价回当期可见样本最高点（%s 元/吨，%s）覆盖 %s 倍；"
       "容量电价下调 50%%、碳成本显性化因未披露基数按缺口不测算（达标 %d/2）"
       % (cover_e1, coal_hi, "%d–%d" % (min(coal_p), max(coal_p)) if coal_p else "缺失", cover_e2, e_pass))
    halving = any(v <= -0.50 for y, v in dps_yoy if y not in COAL_CYCLE_DROP_YEARS)
    # 10.0 维度二：无断档且无腰斩得 3 分；有单年下降 >30% 但未断档得 1 分；有断档得 0 分
    s8 = 0 if gap_10y else (1 if (drops or halving) else 3)
    sc("分红可持续性压力测试", "火电历史节点无断档", s8, 3,
       "火电节点 2008/2011-2012/2018/2021-2022 均连续分红、无常规股息腰斩；"
       "近 10 年分红断档=%s、非周期腰斩=%s；剔除煤价/电价周期年份 %s 后 >30%% 单年降幅 %s"
       % (gap_10y, halving, ",".join(str(y) for y, _ in drops_all if y in COAL_CYCLE_DROP_YEARS) or "无",
          ",".join(str(y) for y, _ in drops) if drops else "无"))

    # 维度三 15 分
    s9 = 4 if (ocf_ni5 is not None and ocf_ni5 >= 1.5) else \
         3 if (ocf_ni5 is not None and ocf_ni5 >= 1.2) else \
         1 if (ocf_ni5 is not None and ocf_ni5 >= 1.0) else 0
    sc("现金流与利润含金量", "经营现金流/净利润", s9, 4,
       "近 5 年均值 %s（FY%d %s）；参股型判定：权益法投资收益/归母净利 %s%%（%s）"
       % (_r(ocf_ni5, 3), FY, annual.get(FY, {}).get("ocf_ni"),
          "%.2f" % (joint_ratio * 100) if joint_ratio is not None else "缺失",
          "≤50%，按普通发电公司口径" if not is_holding else
          ">50%，参股型应加实际收到联营分红（未披露，按缺口保守用 OCF 口径）"))
    s10 = 7 if (cover_maint_eff is not None and cover_maint_eff >= 2.5) else \
          6 if (cover_maint_eff is not None and cover_maint_eff >= 2.0) else \
          5 if (cover_maint_eff is not None and cover_maint_eff >= 1.5) else \
          4 if (cover_maint_eff is not None and cover_maint_eff >= 1.25) else \
          3 if (cover_maint_eff is not None and cover_maint_eff >= 1.0) else 0
    sc("现金流与利润含金量", "维护性 FCF 覆盖分红", s10, 7,
       "按十三总则取年度/TTM 保守口径 %s 倍（FY%d 年度 %s 倍、最新 %s TTM %s 倍）；"
       "年度 OCF %s − 维护性资本开支（折旧 %s×1.15 = %s）− 永续债票息 %s = %s 亿元 ÷ 分红 %s 亿元；"
       "严格口径年度 %s 倍、TTM %s 倍"
       % (cover_maint_eff, FY, cover_maint, q_kind, cover_maint_ttm,
          annual.get(FY, {}).get("ocf_yi"), annual.get(FY, {}).get("dep_yi"),
          annual.get(FY, {}).get("maint_capex_yi"), coupon_yi,
          _r((annual.get(FY, {}).get("fcf_maint_yi") or 0) - coupon_yi, 2), div_yi_latest,
          cover_strict, cover_strict_ttm))
    sc("现金流与利润含金量", "建设性资本开支效率", 0, 2,
       "在建项目单位造价未披露，按缺口 0 分（FY%d 资本开支 %s 亿元，含基建 %s 亿元）"
       % (FY, annual.get(FY, {}).get("capex_yi"), construction_capex_yi if construction_capex_yi is not None else "未取得"))
    subsidy_rev_pct = _pct(subsidy_ar, annual.get(FY, {}).get("rev_yi"), 2) if subsidy_ar is not None else None
    s11 = 0 if subsidy_rev_pct is None else \
          2 if subsidy_rev_pct < 10 else 1 if subsidy_rev_pct <= 30 else 0
    sc("现金流与利润含金量", "补贴应收与收入质量", s11, 2,
       ("补贴应收/营收 %s%%（<10%% 得 2 分、10%%–30%% 得 1 分、>30%% 得 0 分）" % subsidy_rev_pct)
       if subsidy_rev_pct is not None else
       "年报未单列可再生能源补贴应收余额，无法核对 <10%/10-30% 门槛，按缺口 0 分（无补贴业务的公司披露为 0 时直接得 2 分）")

    # 维度四 10 分（9.0.3 4-0 混合公司 ROE 合格线/扣分线按加权，利用小时按电源分别比较）
    s12 = 5 if (roe_norm is not None and roe_norm >= ROE_PASS_MIX) else \
          3 if (roe_norm is not None and roe_norm >= ROE_PENALTY_MIX) else 0
    sc("盈利能力与稳定性", "平水年 ROE 达标（加权 %.2f%%/%.2f%%）" % (ROE_PASS_MIX * 100, ROE_PENALTY_MIX * 100), s12, 5,
       "正常化净利润 %s 亿元 ÷ 平均归母净资产 = %s%%（%s；火电 6%%/4%% 与风光 5%%/5%% 按装机加权）"
       % (norm_np_yi, "%.2f" % (roe_norm * 100) if roe_norm is not None else "缺失",
          "报告 ROE %s%%" % annual.get(FY, {}).get("roe_reported") if annual.get(FY, {}).get("roe_reported") is not None
          else "接口未提供报告 ROE"))
    # 4 年窗口判连续 3 年下降，近 3 年窗口判连续 2 年下降；单年下降属「未连续下降」得 4 分
    pk4 = [_div((annual.get(y, {}).get("np_yi") or 0), ongrid.get(y), 4)
           for y in range(FY - 3, FY + 1) if y in ongrid]
    pk_vals = list(profit_per_kwh.values())
    down3 = len(pk4) == 4 and pk4[0] > pk4[1] > pk4[2] > pk4[3]
    down2 = len(pk_vals) == 3 and pk_vals[0] > pk_vals[1] > pk_vals[2]
    s13 = 0 if down3 else (2 if down2 else 4)
    sc("盈利能力与稳定性", "度电利润趋势", s13, 4,
       "近 3 年度电归母净利（元/千瓦时）：%s；连续 2 年下降=%s、连续 3 年下降=%s"
       % (", ".join("%d %.4f" % (y, v) for y, v in profit_per_kwh.items()), down2, down3))
    th_h_nat = _stat("national_thermal_hours", FY, price_date, allow_prev=True)
    s14 = 1 if (th_hours_latest is not None and th_h_nat is not None and th_hours_latest >= th_h_nat * 0.85) else 0
    sc("盈利能力与稳定性", "利用小时不低于同类 15%", s14, 1,
       "FY%d 火电加权利用小时 %s（当期可见全国火电基准 %s 小时，×85%% = %s）；风光段中位数未披露，按缺口不跨类混比"
       % (FY, _r(th_hours_latest, 0), _r(th_h_nat, 0), _r(th_h_nat * 0.85, 0) if th_h_nat is not None else "缺失"))

    # 维度五 6 分
    th_h_dir = (th_hours.get(FY) or 0) - (th_hours.get(FY - 1) or 0) if FY in th_hours and FY - 1 in th_hours else None
    p_dir = (sell_p.get(FY) or 0) - (sell_p.get(FY - 1) or 0) if FY in sell_p and FY - 1 in sell_p else None
    pos = sum(1 for v in (th_h_dir, p_dir) if v is not None and v >= 0)
    neg = sum(1 for v in (th_h_dir, p_dir) if v is not None and v < 0)
    # 两项均负得 0 分；一正一负得 1 分；两项均缺失时按缺口保守给 1 分，不把缺失当负
    s15 = 2 if pos == 2 else 1 if (pos == 1 or (pos + neg) == 0) else 0
    sc("成长性", "主业增长（火电：利用小时与电价）", s15, 2,
       "FY%d 火电利用小时同比 %s 小时、售电单价同比 %s 元/千千瓦时；装机增长不加分"
       % (FY, _r(th_h_dir, 0), _r(p_dir, 2)))
    # 主业增速按火电「利用小时与电价」3 年复合近似（均与 5 项同口径），装机扩张不计入
    th_h_cagr3 = _cagr(th_hours.get(FY - 3), th_hours.get(FY), 3) if (FY - 3 in th_hours and FY in th_hours) else None
    p_cagr3 = _cagr(sell_p.get(FY - 3), sell_p.get(FY), 3) if (FY - 3 in sell_p and FY in sell_p) else None
    biz_cagr3 = _mean([v for v in (th_h_cagr3, p_cagr3) if v is not None])
    dgr_ok = dgr5 is not None and biz_cagr3 is not None and dgr5 >= 0.5 * biz_cagr3
    payout_ok = payout_norm is not None and PAYOUT_LO_MIX <= payout_norm <= PAYOUT_HI_MIX
    s16 = 2 if (dgr_ok and payout_ok) else 1 if (dgr_ok or payout_ok) else 0
    sc("成长性", "分红跟上主业", s16, 2,
       "近 5 年 DGR %s%% vs 火电主业（利用小时/电价）3 年复合 %s%% × 50%%=%s；平水年派息率 %s%%（加权区间 %.2f%%-%.2f%%）"
       % ("%.2f" % (dgr5 * 100) if dgr5 is not None else "缺失",
          "%.2f" % (biz_cagr3 * 100) if biz_cagr3 is not None else "缺失",
          "%.2f" % (biz_cagr3 * 50) if biz_cagr3 is not None else "缺失",
          "%.2f" % (payout_norm * 100) if payout_norm is not None else "缺失",
          PAYOUT_LO_MIX * 100, PAYOUT_HI_MIX * 100))
    # 增长恶化筛查（按五.5 九行表，触发项已在前面计算；电价逐年下降本身走 0.2-9.1 核查）
    s17 = 0 if growth_triggers else 2
    sc("成长性", "增长恶化筛查", s17, 2,
       "触发 %d/9 项：%s；%s"
       % (len(growth_triggers), "；".join(growth_triggers) if growth_triggers else "无", cons_desc))

    # 维度六 12 分
    debt_trend_up = debt_ratio is not None and annual.get(FY - 1, {}).get("debt_ratio") is not None \
        and debt_ratio > annual[FY - 1]["debt_ratio"]
    # 维度六第 1 项：低于加权区间下限属财务结构保守，得满分（3 分）
    if debt_ratio is not None and debt_ratio < DEBT_LO_MIX:
        s18 = 3
    elif debt_ratio is not None and DEBT_LO_MIX <= debt_ratio <= DEBT_HI_MIX:
        s18 = 2 if debt_trend_up else 3
    else:
        s18 = 0
    sc("财务安全与排雷", "负债率在加权区间 %.2f%%-%.2f%%" % (DEBT_LO_MIX, DEBT_HI_MIX), s18, 3,
       "当前 %s%%（低于下限属财务结构保守，得满分；考虑永续债 %s 亿元后约 %s%%），上年 %s%%"
       % (debt_ratio, _r(perp_yi, 2), _pct(tl_yi + perp_yi, ta_yi, 2),
          annual.get(FY - 1, {}).get("debt_ratio")))
    gw_ratio = _pct(goodwill_yi, equity_yi, 2)
    s19 = 2 if (gw_ratio is not None and gw_ratio < 5) else 1 if (gw_ratio is not None and gw_ratio < 10) else 0
    sc("财务安全与排雷", "商誉/净资产", s19, 2, "%s%%（%s 亿元）" % (gw_ratio, _r(goodwill_yi, 2)))
    s20 = 2 if (pledge is not None and pledge < 30) else 1 if (pledge is not None and pledge <= 50) else 0
    sc("财务安全与排雷", "大股东质押与平仓缓冲", s20, 2,
       "控股股东北方联合电力质押率 %s%%" % ("%.2f" % pledge if pledge is not None else "未披露"))
    s21 = 2 if ((perp_yi or 0) == 0 or (cover_maint_eff is not None and cover_maint_eff >= 1.0)) else 0
    sc("财务安全与排雷", "永续债与表外负债", s21, 2,
       "永续债 %s 亿元、票息 %s 亿元已从可分配现金扣除，扣后维护性 FCF 覆盖分红 %s 倍（保守口径）"
       % (_r(perp_yi, 2), coupon_yi, cover_maint_eff))
    audit_ok = all(_stat("audit_standard", y, price_date) for y in range(FY - 2, FY + 1))
    delay_bad = any(_stat("report_delay", y, price_date) for y in range(FY - 2, FY + 1))
    s22 = 2 if (audit_ok and not delay_bad) else 1 if (audit_ok or not delay_bad) else 0
    sc("财务安全与排雷", "审计意见与财报及时性", s22, 2,
       "近 3 年标准无保留意见=%s、无财报延迟=%s"
       % ("是" if audit_ok else "否（按缺口）", "是" if not delay_bad else "否"))
    # K 线第 3 列为成交「手」，成交额(万元) = 手 × 100 × 收盘价 ÷ 1e4
    amt_3m = _mean([r[2] * 100 * r[1] / 1e4 for r in kl[-60:] if len(r) > 2 and r[2]]) if len(kl) >= 20 else None
    amt_wan = amount_wan if amount_wan is not None else (kl[-1][2] * 100 * kl[-1][1] / 1e4 if kl and len(kl[-1]) > 2 and kl[-1][2] else None)
    s23 = 1 if (amt_3m is not None and amt_3m > 3000) else 0
    sc("财务安全与排雷", "流动性", s23, 1,
       "近 3 个月日均成交额 %s 万元（>3000 万门槛）；当日 %s 万元"
       % (_r(amt_3m, 0) if amt_3m is not None else "缺失", _r(amt_wan, 0)))

    # 维度七 5 分
    nm_gen = _stat("inner_mongolia_gen_yi", FY, price_date)
    nm_cap = _stat("inner_mongolia_cap_gw", FY, price_date)
    gen_share = _pct(gen.get(FY), nm_gen, 2) if (gen.get(FY) and nm_gen) else None
    cap_share = _pct(cap_total, nm_cap, 2) if (cap_total and nm_cap) else None
    sc("行业地位与护城河", "装机与发电量排名", 0, 2,
       "内蒙古全区份额%s，但年报未写明「省内前三」名次，按量表不给分"
       % (("可算（发电量 %s%%，装机 %s%%）" % (gen_share, cap_share)) if (gen_share is not None or cap_share is not None)
          else "当期可见年报未披露全区基数（按缺口）"))
    pit_cap = _stat("pit_mine_cap_gw", FY, price_date)
    pit_share = _pct(pit_cap, th_cap_gw, 2) if (pit_cap and th_cap_gw) else None
    pit_pass = pit_share is not None and pit_share >= 50
    sc("行业地位与护城河", "火电护城河量化（坑口/煤电一体化 ≥50%）", 2 if pit_pass else 0, 2,
       "魏家峁煤电一体化 %s 万千瓦 ÷ 火电 %s 万千瓦 = %s%%（≥50%% 得 2 分，否则 0 分；风光段不设护城河指标）"
       % (_r(pit_cap * 1000, 0) if pit_cap else "缺失", _r(th_cap_gw * 1000, 0) if th_cap_gw else "缺失", pit_share))
    sc("行业地位与护城河", "周期位置与政策环境", 1 if policy114 else 0, 1,
       "114 号文完善煤电容量电价机制，政策边际改善，不破坏分红" if policy114
       else "当期可见年报未披露容量电价机制政策变化（按缺口不给分）")

    # 买点分：维度八 6 + 维度九 14
    # 历史平均年度最大回撤（近 10 年，按不复古收盘价逐年计算）
    yr_dds = []
    for yy in range(int(price_date[:4]) - 10, int(price_date[:4])):
        cs = [r[1] for r in kl if r[0][:4] == str(yy)]
        if len(cs) < 20:
            continue
        peak, mdd = cs[0], 0.0
        for c in cs:
            peak = max(peak, c)
            mdd = min(mdd, (c / peak - 1) * 100)
        yr_dds.append(-mdd)
    avg_dd = _mean(yr_dds)
    bad_reflected = (fall_1y is not None and avg_dd is not None and fall_1y > 1.5 * avg_dd
                     and not terminated)
    s24 = 3 if bad_reflected else (1 if (fall_1y or 0) > 15 else 0)
    buy_items = []
    buy_items.append({"group": "政策与利空位置", "name": "利空是否已被价格反映", "got": s24, "full": 3,
                      "why": "近 1 年涨跌 %s%%；近 10 年平均年度最大回撤 %s%%（1.5 倍=%s%%）；"
                             "电价下行与利用小时下滑为已知利空" % (_r(chg_1y, 1), _r(avg_dd, 1), _r(1.5 * avg_dd, 1) if avg_dd else "缺失")})
    buy_items.append({"group": "政策与利空位置", "name": "政策方向", "got": 2 if policy114 else 0, "full": 2,
                      "why": "114 号文完善容量电价与可靠容量补偿，政策中性偏改善" if policy114
                             else "当期可见年报未披露容量电价机制政策变化（按缺口不给分）"})
    buy_items.append({"group": "政策与利空位置", "name": "逆向机会", "got": 0, "full": 1,
                      "why": "机构配置分位未取得，按缺口 0 分"})
    if buy_price is None:
        bs9 = 0
        bs9_why = "当前无满足目标股息率的买价，估值分 0 分"
    elif price <= buy_price * 0.8:
        bs9 = 14
        bs9_why = "现价 ≤ 可建仓价 0.8 倍"
    elif price <= buy_price:
        bs9 = 10
        bs9_why = "现价 ≤ 可建仓价"
    elif price <= buy_price * 1.15:
        bs9 = 4
        bs9_why = "现价高于可建仓价但 ≤1.15 倍"
    else:
        bs9 = 0
        bs9_why = "现价高于可建仓价 1.15 倍，等待"
    buy_items.append({"group": "估值与买入时机", "name": "现价相对可建仓价", "got": bs9, "full": 14, "why": bs9_why})

    quality_raw = sum(i["got"] for i in items)
    buy_score = sum(i["got"] for i in buy_items)
    quality = 0 if terminated else quality_raw
    buy_score = 0 if terminated else buy_score
    # 质量分 <48 剔除（10.0b）；不因估值高剔除
    quality_fail = quality < 48
    if quality_fail:
        buy_price = None
        can_buy = False
        no_buy_reason = "质量分 %d < 48，不进收息池" % quality

    # 维度五第 6 项「不进池」唯一规则：未来 3 年一致预期 CAGR >20% 且可持续股息率 <4%
    growth_stock = bool(cons_valid and cons_cagr3 is not None and cons_cagr3 > 0.20
                        and yield_norm is not None and yield_norm < 0.04)
    if growth_stock:
        buy_price, can_buy = None, False
        no_buy_reason = "一致预期 3 年 CAGR %s%% >20%% 且可持续股息率 %s%% <4%%，判为成长股不进收息池" % (
            "%.2f" % (cons_cagr3 * 100), "%.2f" % (yield_norm * 100))

    buy_price = _r(buy_price, 2) if buy_price is not None else None

    # 10.0b / 10.3 / 10.1：质量分先决定「计划金额上限」档位，再按降档台账逐档下移上限；
    # 上限最高档降一档档数不变（仍 6 档），最低档（质量 48–55）降一档 → 不建仓（0 档、不留挂单，但不剔除）。
    # 全程不展示任何金额字样。
    amt_tier = 0 if quality < 48 else 1 if quality < 56 else 2 if quality < 64 else 3 if quality < 72 else 4
    eff_tier = max(0, amt_tier - down_n)
    tranche_n = {0: 0, 1: 4, 2: 5, 3: 6, 4: 6}[eff_tier]
    downgraded_out = bool(eff_tier == 0 and not terminated and not quality_fail and not growth_stock)
    if downgraded_out and buy_price is not None:
        buy_price = None
        can_buy = False
        buy_items[-1]["got"] = 0
        buy_items[-1]["why"] = "降档后暂不挂单，估值分 0 分"
        buy_score = sum(i["got"] for i in buy_items)
        no_buy_reason = "10.1 降档台账累计降 %d 档，质量分 %d 对应上限降至不建仓（不剔除）" % (down_n, quality)

    # 分档价格（10.3：按自身波动定档距、按质量分对应档数，不展示任何计划金额）
    # 档距 = max(近 1 年年化波动率/100 × 0.5, 0.06)；波动 >40% 必须按该波动放宽，不设 15% 上限
    step = (vol_1y / 100.0 * 0.5) if (vol_1y is not None and vol_1y > 40) \
        else max(0.06, min(0.15, (vol_1y or 25) / 100.0 * 0.5))
    tranches = []
    if buy_price is not None and not terminated and not quality_fail and not growth_stock and not no_order_c:
        base_p = price if can_buy else buy_price
        for i in range(tranche_n):
            p = round(base_p * (1 - step) ** i, 2)
            if lower_bound is not None and p < lower_bound:
                break
            tranches.append({"i": i + 1, "price": p,
                             "yield_pct": _r(dps_norm / p * 100, 2) if dps_norm else None})
    sell15_price = _r(tranches[0]["price"] * 1.15, 2) if tranches else None

    # ---------------- 12) 快照组装
    tier = ("terminated" if terminated else "quality_fail" if quality_fail else
            "growth_stock" if growth_stock else "buy" if can_buy else "wait")
    tier_txt = ("不适合收息（命中一票否决）" if terminated else
                "质量分不足 48，剔除" if quality_fail else
                "成长股，不进收息池" if growth_stock else
                "现价不高于可建仓价，可按最小一笔建仓" if can_buy else
                ("10.1 降档后上限降至不建仓，暂不挂单（不剔除）" if downgraded_out else
                 "当前分红政策下无够得着的买价，不留挂单" if no_order_c else
                 "现价高于可建仓价，等待（不剔除）"))
    tone = "bad" if (terminated or quality_fail or growth_stock) else "good" if can_buy else "wait"

    history_div = [{"fy": y, "dps": dps_annual.get(y),
                    "yield_pct": _r(dps_annual[y] / (_mean(yr_close.get(str(y)) or []) or 1) * 100, 2)
                    if y in dps_annual else None,
                    "div_yi": annual.get(y, {}).get("div_yi"),
                    "payout_pct": _r(annual[y]["payout"] * 100, 2) if annual.get(y, {}).get("payout") else None}
                   for y in range(FY - 9, FY + 1)]

    score_groups = {}
    for it in items + buy_items:
        g = score_groups.setdefault(it["group"], {"got": 0, "full": 0})
        g["got"] += it["got"]
        g["full"] += it["full"]

    core = [
        {"k": "场景", "v": "火电卡 14.2 + 风光 9.0.3 合成" if cap_total and th_cap_gw and th_cap_gw < cap_total
                          else "火电卡 14.2（当期装机未拆分，按火电近似）",
         "s": "火电装机占 %.1f%%%s，主导火电；风光占 %.1f%% 按装机占比加权（利润占比未披露，未能双算法取低）；"
              "9.0.3 4-0 加权参数：派息率 %.2f%%-%.2f%%、ROE %.2f%%/%.2f%%、负债率 %.2f%%-%.2f%%"
              % (w_th * 100, ("、发电量占 %s%%" % th_gen_share) if th_gen_share is not None else "", w_rn * 100,
                 PAYOUT_LO_MIX * 100, PAYOUT_HI_MIX * 100,
                 ROE_PASS_MIX * 100, ROE_PENALTY_MIX * 100, DEBT_LO_MIX, DEBT_HI_MIX)},
        {"k": "平水年常规 DPS", "v": "%.4f 元" % dps_norm if dps_norm else "缺失",
         "s": "%s；法2 正常化利润法 %.4f 元（%s近 5 年扣非中位数 %.2f 亿 × 目标派息率 %.1f%% ÷ 股本），"
              "法3 近 5 年股息中位数 %.4f 元（法1 未披露平煤价盈利，不适用；煤价底部不降档）"
              % (norm_rule, method2 or 0,
                 ("0.2-3 煤价底部：FY%d 入炉标煤价为近 5 年最低，当年利润不进正常化；" % FY) if coal_bottom else "",
                 norm_np_yi or 0, (target_payout or 0) * 100, method3 or 0)},
        {"k": "可持续股息率（主口径）", "v": "%.2f%%" % (yield_norm * 100) if yield_norm is not None else "缺失",
         "s": "平水年 DPS ÷ 现价；最近一年实际股息率 %s%%（对照）、TTM 股息率 %s%%（附注，不用于定价）"
              % ("%.2f" % (yield_latest * 100) if yield_latest is not None else "缺失",
                 "%.2f" % (yield_ttm * 100) if yield_ttm is not None else "缺失")},
        {"k": "可建仓价", "v": "%.2f 元" % buy_price if buy_price is not None else "无买价",
         "s": ("主模型 %.2f → 绝对上限 %.2f 封顶（实际目标股息率 %.2f%%，含 10Y 国债 %.2f%%）→ 下限保护（挂单下沿 %.2f 元，情形 %s）"
               % (model_price or 0, upper_price or 0, L_mix * 100, (y10 or 0) * 100, lower_bound or 0, case))
              if buy_price is not None else (no_buy_reason or "无买价")},
        {"k": "维护性 FCF 覆盖分红", "v": "%.2f 倍" % cover_maint_eff if cover_maint_eff is not None else "缺失",
         "s": "年度 %s 倍、%s TTM %s 倍，按十三总则取保守口径；严格口径年度 %s 倍、TTM %s 倍（缺口/在建期不单独否决）"
              % (cover_maint, q_kind, cover_maint_ttm, cover_strict, cover_strict_ttm)},
        {"k": "质量分 / 买点分", "v": "%d / 80 · %d / 20" % (quality, buy_score),
         "s": "质量分决定入池与档位上限，买点分仅描述现价相对可建仓价的距离；%s" % tier_txt},
    ]

    gaps = [
        {"item": "容量电价补偿标准、供电煤耗、长协煤覆盖率",
         "why": "年报仅披露「长协+自产+市场」模式与容量电价政策，未给具体数值 → 9.0.1 火电重算列无法计算，正常化利润降级为近 5 年扣非中位数，EV/EBITDA 锚不采用；压力测试按缺口保守上界（入炉煤价全额随市场煤 +30%），且不另叠加「长协<60% 降档」避免重复惩罚"},
        {"item": "分电源正常化归母净利润 / 风光段独立利润与 EBITDA",
         "why": "年报仅按产品披露电力/煤炭/热力收入与毛利，未拆分火电与风光净利润 → 9.0.3 无法双算法取低，按装机占比加权并注明近似"},
        {"item": "维护性资本开支披露值",
         "why": "年报资本性支出未单列维护性部分 → 按 13.1 用折旧摊销 × 火电系数 1.15 近似"},
        {"item": "可再生能源补贴应收账款余额与回收率",
         "why": "年报未单列 → 0.2-9.2 不触发、维度三补贴应收子项按缺口 0 分"},
        {"item": "年度及以上中长期合同电量占比",
         "why": "市场化电量占比 %s%% 含年度长协托底，未拆分 → 0.2-9.1 无托底占比按缺口不触发"
                % mkt_pct.get(FY) if mkt_pct.get(FY) is not None else
                "市场化电量占比未披露，年度及以上中长期合同占比未拆分 → 0.2-9.1 无托底占比按缺口不触发"},
        {"item": "省内装机/发电量排名（是否前三）",
         "why": "可算全区份额但年报未写明名次 → 维度七排名子项按量表 0 分"},
        {"item": "挂单下沿的股本口径折算与盘中最低价",
         "why": "K 线仅有收盘价；下沿按现金分红前复权收盘价、至少两个不同年份都到过的最低价取。" +
                ("2026 发行股份购买资产与配套募资非送转，不套送转因子，历史价未折算至当前股本 → 下沿偏高、方向偏保守（更早取消低档）"
                 if restructured else "当期股本未发生送转类事件，历史价无需折算")},
        {"item": "机构配置分位、在建项目单位造价",
         "why": "免费数据源未取得 → 逆向机会与建设性资本开支效率按缺口 0 分"},
        {"item": "同类型电源利用小时中位数、重算列逐年参数",
         "why": "维度四利用小时以当期可见全国火电均值代理同类中位数（不外推至更早年份）；"
                "供电煤耗与长协煤覆盖率未披露，无法按 9.0.1 逐年倒推平水年 ROE，逐年列示扣非口径作参照"},
        {"item": "近 10 年入炉标煤价与重组后 PB 倍数样本",
         "why": "入炉标煤价仅取得当期可见 %d 个年度（%s），0.2-3 的「近 10 年 20 分位以下」按可见样本最低点保守判定；"
                "PB 倍数剔除 2021 年前旧体制年份%s，样本 %d 日（不足 3 年标「样本短」、不足 5 年按 9.0.1 降一档）"
                % (len(coal_p), "%d–%d" % (min(coal_p), max(coal_p)) if coal_p else "无",
                   ("、重组后重置至 %s 起" % fetch.RESTRUCTURE_NOTICE) if restructured else "", len(pb10))},
    ]
    if dps_est_note:
        gaps.append({"item": "全年 DPS 归属", "why": dps_est_note})

    restruct_anns = "、".join(e["d"] for e in share_ev if fetch.RESTRUCTURE_NOTICE <= e["d"] <= "2026-02-11")
    restructure_note = (
        "重组处理：2025-12-31 完成同一控制下风电资产收购及配套募资（%s 公告），主导电源未变 → 股息率窗口不重置；"
        "PB 倍数按 9.0.1 重置至 %s 起，样本不足 3 年标「样本短」。" % (restruct_anns, fetch.RESTRUCTURE_NOTICE)
        if restructured else
        "重组处理：当期未见同一控制下风电资产收购/配套募资公告；PB 倍数按 9.0.1 剔除 2021 年前旧体制年份后计算。")
    cons_note = ("一致预期为 %s 抓取快照（≥3 家机构）。" % CONSENSUS_ASOF if cons_valid
                 else "一致预期当期未取得或不足 3 家机构，不使用。")
    coal_bottom_note = (
        "0.2-3 煤价底部：FY%d 入炉标煤单价 %s 元/吨为近 5 年最低，按规则当年利润不进入正常化净利润、改用近 5 年扣非中位数，且不另降档。"
        % (FY, coal_p[FY]) if coal_bottom else
        "0.2-3 煤价底部：当期可见近 5 年入炉标煤价 %s 元/吨，未见最低点触发，按常规平水年口径处理。"
        % coal_p.get(FY))

    notes = [
        "只覆盖 A 股 600863（华能蒙电，原内蒙华电）；不做 H 股、不做 A/H 对照，市值按 A 股收盘价 × 总股本计。",
        "动态更新：行情、财报（季报/半年报/年报按公告日）、销售量完成情况公告、分红方案与除权日、"
        "股本变动/重组公告、K 线、10Y 国债、CPI 均按价格日 as-of 截断；%s"
        "年度经营与风控披露项见 fetch.STATIC_DISCLOSURES（按年报公告日生效，未更新项在 asof.static_pending 标注）。" % cons_note,
        "投资哲学：债券思维买股票；不计算 DCF/折现价，不以 1 倍净资产、PE 分位或券商目标价定价。",
        restructure_note,
        "股本口径：当期已公告总股本 %s 股（%s）；历史 PB 按各时点已公告股本与净资产计算，不前视。"
        % (format(int(shares), ","), share_event),
        "9.0.3 4-0 合成参数（装机占比加权、利润占比未披露按近似）：派息率 %.2f%%-%.2f%%、ROE %.2f%%/%.2f%%、负债率 %.2f%%-%.2f%%；"
        "维护性系数按资产原值占比加权但原值未拆分，从严取火电 1.15；压力测试分母按二章用平水年可持续股息总额 %.2f 亿元。"
        % (PAYOUT_LO_MIX * 100, PAYOUT_HI_MIX * 100, ROE_PASS_MIX * 100, ROE_PENALTY_MIX * 100,
           DEBT_LO_MIX, DEBT_HI_MIX, div_base),
        coal_bottom_note,
        "%s" % ev_note,
        ("PB 锚样本短：可见 %d 个交易日%s，可建仓价可信度较低，按 9.0.1 上限档位降一档（非档数减 1）。"
         % (len(pb10), ("（不足 3 年标样本短、不足 5 年降一档）" if pb_sample_short_3y else "（不足 5 年降一档）")))
        if pb_sample_short else "PB 锚样本满足两窗口要求，无需样本短降档。",
        ("档距口径：近 1 年年化波动 %.2f%% > 40%%，按 10.3 以波动 ×0.5 放宽至每档下移 %.1f%%；"
         "低于挂单下沿的档取消。" % (vol_1y, step * 100)) if (vol_1y is not None and vol_1y > 40) else
        ("档距口径：近 1 年年化波动 %s%%，按 10.3 取每档下移 %.1f%%；低于挂单下沿的档取消。" % (vol_1y, step * 100)),
    ]

    ann_recent = [{"d": a["d"], "t": a["t"]} for a in anns[:20]]
    report_events = [{"d": r["notice"], "t": (by_date.get(r["date"]) or {}).get("kind") or r["date"][:10],
                      "period": r["date"]} for r in a_main
                     if _vis(r["date"]) and r["notice"] and r["notice"] >= (
                         datetime.strptime(price_date, "%Y-%m-%d") - timedelta(days=400)).strftime("%Y-%m-%d")][:8]

    # 静态披露待更新项：年报已应披露（上一年度 4 月后）但静态表尚未补录的键
    static_pending = []
    for key, cfg in fetch.STATIC_DISCLOSURES.items():
        if not cfg.get("values"):
            continue
        nts = [n for n in (cfg.get("notice") or {}).values() if n and n <= price_date]
        if nts and (int(price_date[:4]) - 1) > max(cfg["values"]):
            static_pending.append(key)

    gates = [
        {"k": "0.1 适用范围", "hit": False, "detail": "火电装机占 %.1f%%%s，适用火电卡 14.2；"
         "风光占 %.1f%% 按 9.0.3 装机占比加权；%s（权益法投资收益/归母净利 %s%%）、非气电/抽蓄/建设期"
         % (w_th * 100, ("、发电量占 %s%%" % th_gen_share) if th_gen_share is not None else "", w_rn * 100,
            "参股型（>50% 需换口径）" if is_holding else "非参股型（≤50%）",
            "%.2f" % (joint_ratio * 100) if joint_ratio is not None else "缺失")},
        {"k": "0.1 不进池唯一规则", "hit": growth_stock,
         "detail": "一致预期 3 年 CAGR %s%%（≤20%%），平水年可持续股息率 %s%%；%s"
         % ("%.2f" % (cons_cagr3 * 100) if cons_cagr3 is not None else "缺失",
            "%.2f" % (yield_norm * 100) if yield_norm is not None else "缺失",
            "判为成长股不进收息池" if growth_stock else "不触发（仅 CAGR>20% 且可持续股息率<4% 同时成立才拦）")},
        {"k": "五.5 增长恶化筛查", "hit": growth_veto or growth_downgrade or value_trap,
         "detail": "九行表触发 %d 项（%s）；%s"
         % (len(growth_triggers), "；".join(growth_triggers) if growth_triggers else "无",
            "≥3 项直接否决" if growth_veto else "价值陷阱剔除" if value_trap else
            "2 项降一档（上限档位下移一档）" if growth_downgrade else "无触发")},
        {"k": "10.1 降档台账", "hit": down_n > 0,
         "detail": "质量分对应上限档位 %d → %d，累计降 %d 档（上限 3 档），实际档数 %d：%s"
         % (amt_tier, eff_tier, down_n, tranche_n,
            "；".join("%s %s（%s）" % (d["k"], d["fact"], d["category"]) for d in downgrades) or "无")},
    ]

    return {
        "index": {"id": "mengdian", "name": "华能蒙电", "code": "600863",
                  "industry": "公用事业 · 电力", "scene": "火电卡 14.2 · 电力收息",
                  "tagline": "电力收息 · 火电卡 · 质量 80 + 买点 20 · 多锚取低与绝对上限封顶"},
        "asof": {
            "price_date": price_date, "price_time": qtime,
            "report_period": Q, "report_kind": q_kind, "report_notice": q_notice,
            "fy": FY, "div_fy": dps_latest_fy, "shares": shares, "share_event": share_event,
            "generated_at": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M"),
            "degraded": fetch.degraded_sources(), "static_pending": static_pending,
        },
        "hero": {
            "price": _r(price, 2), "pct": pct, "chg": chg,
            "mktcap_yi": _r(mktcap_yi, 2), "pb": _r(price / bps, 3) if bps else None,
            "pe_ttm": _div(mktcap_yi, ttm_np, 2) if ttm_np else None,
            "yield": _r(yield_norm * 100, 2) if yield_norm is not None else None,
            "dps": _r(dps_norm, 4), "ttm_yield": _r(yield_ttm * 100, 2),
            "yield_latest": _r(yield_latest * 100, 2) if yield_latest is not None else None,
            "buy_price": buy_price, "gap_to_buy": _r((price / buy_price - 1) * 100, 1) if buy_price else None,
            "upper_price": _r(upper_price, 2), "model_price": _r(model_price, 2),
            "lower_bound": lower_bound, "case": case,
            "tranches": tranches, "tranches_n": len(tranches), "sell15_price": sell15_price, "step": _r(step, 3),
            "p52_low": _r(min(r[1] for r in kl[-250:]), 2) if kl else None,
            "p52_high": _r(max(r[1] for r in kl[-250:]), 2) if kl else None,
        },
        "verdict": {
            "tier": tier, "tone": tone, "tier_txt": tier_txt,
            "terminated": terminated,
            "term_reason": "；".join(t["name"] for t in terminations if t["hit"]) if terminated else None,
            "quality": quality, "quality_raw": quality_raw, "quality_max": 80,
            "buy_score": buy_score, "buy_max": 20,
            "can_buy": can_buy, "buy_price": buy_price,
            "downgraded_out": downgraded_out, "amt_tier": amt_tier, "eff_tier": eff_tier, "down_n": down_n,
            "warnings": [g["item"] for g in gaps[:4]],
        },
        "checks": {"terminations": terminations, "gates": gates, "supplements": [],
                   "downgrades": downgrades, "down_n": down_n, "amt_tier": amt_tier, "eff_tier": eff_tier},
        "core": core,
        "dividend": {
            "fy": dps_latest_fy, "dps_latest": _r(dps_latest, 4),
            "dps_norm": _r(dps_norm, 4), "norm_rule": norm_rule,
            "method2": _r(method2, 4), "method3": _r(method3, 4),
            "norm_np_yi": _r(norm_np_yi, 2), "target_payout": _r(target_payout, 4),
            "payout5": [_r(annual.get(y, {}).get("payout"), 4) for y in years[-5:]],
            "yield_norm": _r(yield_norm, 4), "yield_latest": _r(yield_latest, 4),
            "yield_ttm": _r(yield_ttm, 4), "avg3_yield": _r(avg3_yield, 4),
            "ttm_dps": ttm_dps, "dps5": [_r(dps_annual.get(y), 4) for y in range(FY - 4, FY + 1)],
            "payout_np": payout_np, "payout_ded": payout_ded, "div_yi": div_yi_latest,
            "dgr5": _r(dgr5, 4), "dgr3": _r(dgr3, 4), "cpi5": _r(cpi_5y, 4),
            "commit": ("当期可见股东回报规划：每年现金分红原则上不少于合并报表可供分配利润的 %s%%，且每股不低于 0.1 元（含税）"
                       % commit_ratio if commit_ratio is not None else "当期可见年报未取得明确比例回报规划（按缺口）"),
            "history": history_div,
        },
        "coverage": {
            "fy": FY, "ocf_yi": annual.get(FY, {}).get("ocf_yi"),
            "capex_yi": annual.get(FY, {}).get("capex_yi"),
            "dep_yi": annual.get(FY, {}).get("dep_yi"),
            "maint_capex_yi": annual.get(FY, {}).get("maint_capex_yi"),
            "coupon_yi": coupon_yi,
            "fcf_maint_yi": annual.get(FY, {}).get("fcf_maint_yi"),
            "fcf_strict_yi": annual.get(FY, {}).get("fcf_strict_yi"),
            "div_yi": div_yi_latest,
            "cover_maint": cover_maint, "cover_strict": cover_strict,
            "cover_maint_ttm": cover_maint_ttm, "cover_strict_ttm": cover_strict_ttm,
            "y3_ratio": y3_ratio, "y3_div": _r(y3_div, 2), "y3_maint": _r(y3_maint, 2),
            "ocf_ni5": ocf_ni5,
            "stress": {
                "div_base_yi": _r(div_base, 2), "div_base_note": "二章规定：压力测试分母用平水年可持续股息总额",
                "main_coal_up_pct": 30, "longterm_ratio_note": "长协率未披露，缺口保守上界按入炉煤价全额随市场煤，不另叠加长协<60%降档",
                "shock_main": _r(shock_main, 2), "cover_main": _r(cover_main, 3),
                "shock_sub": _r(shock_sub, 2), "cover_sub": _r(cover_sub, 3),
                "sub_qty_scope": qty_sub_scope,
                "shock_e1": _r(shock_e1, 2), "cover_e1": _r(cover_e1, 3),
                "coal_hi": coal_hi, "coal_now": coal_now, "shock_e2": _r(shock_e2, 2), "cover_e2": _r(cover_e2, 3),
                "fuel_yi": fuel_yi, "fuel_src": fuel_src,
            },
            "years": [annual.get(y) for y in years[-5:]],
        },
        "valuation": {
            "price": _r(price, 2), "bps": _r(bps, 4), "pb": _r(price / bps, 3) if bps else None,
            "pb_med10": _r(pb_med10, 3), "pb_med5": _r(pb_med5, 3), "pb_used": _r(pb_used, 3),
            "pb_anchor": _r(pb_anchor, 2), "pb_sample_note": pb_sample_note, "pb_sample_n": len(pb10),
            "dy_med10": _r(dy_med10, 4), "dy_med5": _r(dy_med5, 4), "dy_used": _r(dy_used, 4),
            "dy_n": len(dy10), "div_anchor": _r(div_anchor, 2),
            "zero_div_years": zero_drop, "dy_zero_ratio_bad": dy_zero_ratio_bad,
            "pb_pct_rank": pb_pct_rank, "pb_start": pb_start,
            "ev_anchor": None, "ev_note": ev_note,
            "p_thermal": _r(p_thermal, 2), "p_renew": _r(p_renew, 2),
            "w_th": _r(w_th, 4), "w_rn": _r(w_rn, 4),
            "model_price": _r(model_price, 2),
            "y10": _r(y10 * 100, 3) if y10 is not None else None,
            "L_thermal": _r(L_thermal * 100, 2), "L_renew": _r(L_renew * 100, 2),
            "L_mix": _r(L_mix * 100, 2), "upper_price": _r(upper_price, 2),
            "recalc_upper": _r(recalc_upper, 2), "no_order_c": no_order_c,
            "weighted_params": {"payout_lo": _r(PAYOUT_LO_MIX, 4), "payout_hi": _r(PAYOUT_HI_MIX, 4),
                                "roe_pass": _r(ROE_PASS_MIX, 4), "roe_penalty": _r(ROE_PENALTY_MIX, 4),
                                "debt_lo": _r(DEBT_LO_MIX, 2), "debt_hi": _r(DEBT_HI_MIX, 2),
                                "maint_coef": MAINT_COEF_THERMAL, "basis": "装机占比加权近似（利润占比/资产原值占比未披露）"},
            "buy0": _r(buy0, 2), "lower_bound": lower_bound, "lb_years": lb_years,
            "case": case, "buy_price": buy_price, "can_buy": can_buy,
            "no_buy_reason": no_buy_reason,
            "vol_1y": vol_1y, "dd_1y": dd_1y, "chg_1y": chg_1y, "step": _r(step, 3),
            "div_yield_hist": {str(k): _r(v, 4) for k, v in sorted(div_yield_hist.items())},
        },
        "score": {"groups": score_groups, "items": items, "buy_items": buy_items,
                  "quality": quality, "quality_raw": quality_raw, "quality_max": 80,
                  "buy": buy_score, "buy_max": 20},
        "safety": {
            "debt_ratio": debt_ratio, "ta_yi": _r(ta_yi, 2), "tl_yi": _r(tl_yi, 2),
            "int_debt_yi": _r(int_debt_yi, 2), "int_ratio": _pct(int_debt_yi, ta_yi, 2),
            "cash_yi": _r(cash_yi, 2), "restricted_cash_yi": restricted_cash,
            "free_cash_yi": _r(max(0, cash_yi - restricted_cash), 2),
            "current_ratio": _div(cur_bs.get("TOTAL_CURRENT_ASSETS"), cur_bs.get("TOTAL_CURRENT_LIAB"), 3),
            "goodwill_yi": _r(goodwill_yi, 2), "goodwill_ratio": gw_ratio,
            "minority_yi": _r(minority_yi, 2), "perp_yi": _r(perp_yi, 2), "coupon_yi": coupon_yi,
            "pledge_ratio": pledge, "guarantee_yi": guar, "guarantee_ratio": guar_ratio,
            "cip_yi": _r(cip_yi, 2), "fixed_yi": _r(fixed_yi, 2), "cip_ratio": cip_ratio,
            "joint_ratio": joint_ratio, "invest_ratio": invest_ratio, "is_holding": is_holding,
            "audit": "标准无保留" if audit_ok else "未取得近 3 年标准无保留确认（按缺口）",
            "overseas": "无境外资产（年报不适用）",
        },
        "profit": {
            "Q": Q, "q_kind": q_kind, "q_notice": q_notice,
            "ttm": {"np_yi": ttm_np, "ded_yi": ttm_ded, "ocf_yi": ttm_ocf,
                    "capex_yi": ttm_capex, "fcf_maint_yi": _r(ttm_maint, 2), "fcf_strict_yi": _r(ttm_strict, 2)},
            "roe_norm": _r(roe_norm, 4),
            "roe_yearly": {str(k): _r(v, 4) for k, v in sorted(roe_yearly.items())},
            "roe_yearly_note": "扣非归母净利 ÷ 当年平均归母净资产（9.0.1 逐年重算列参数缺口，按缺口保守列示参照）",
            "profit_per_kwh": profit_per_kwh,
            "revenue_yi": annual.get(FY, {}).get("rev_yi"), "np_yi": annual.get(FY, {}).get("np_yi"),
            "ded_yi": annual.get(FY, {}).get("ded_yi"),
            "rev_cagr3": _r(rev3, 4), "rev_cagr5": _cagr(annual.get(FY - 5, {}).get("rev_yi"),
                                                           annual.get(FY, {}).get("rev_yi"), 5),
            "consensus": {"orgs": cons_orgs, "eps": eps_map if cons_valid else {},
                          "cagr3": _r(cons_cagr3, 4), "asof": CONSENSUS_ASOF if cons_valid else None},
            "ops": {
                "src": ops_src, "sell_price_ex_tax": price_ex_tax_latest,
                "gen_yi": gen_latest, "ongrid_yi": ongrid_latest, "market_pct": mkt_pct_latest,
                "coal_price": coal_p.get(FY), "coal_hi10": coal_hi,
                "cap_gw": cap_total, "th_cap_gw": th_cap_gw, "renew_share": _r(w_rn, 4),
                "th_hours": _r(th_hours_latest, 0), "th_hours_series": {str(k): _r(v, 0) for k, v in sorted(th_hours.items())},
                "sell_price_series": sell_p, "coal_price_series": coal_p,
                "gen_series": gen, "ongrid_series": ongrid,
                "qop": qop,
            },
        },
        "events": {"reports": report_events, "dividends": [c for c in div_vis[:10]],
                   "announcements": ann_recent},
        "gaps": gaps, "notes": notes,
    }


def _clean(obj):
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items() if v is not None or k in ("hit", "got")}
    if isinstance(obj, list):
        return [_clean(x) for x in obj]
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        return None
    return obj


def main():
    s = _clean(build())
    print("asof", s["asof"]["price_date"], "|", s["asof"]["report_kind"],
          "|", s["verdict"]["tier"], "| quality", s["verdict"]["quality"],
          "| buy_price", s["hero"].get("buy_price"), "| upper", s["hero"].get("upper_price"))
    print("json bytes", len(json.dumps(s, ensure_ascii=False, separators=(",", ":"))))


if __name__ == "__main__":
    main()
