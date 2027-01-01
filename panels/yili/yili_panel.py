#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
伊利股份（600887.SH，A 股）· 消费收息规则面板 · 计算引擎（B1 乳制品）

规则来源：《消费收息prompt.md》（1104 行），场景 B1 乳制品。
只做 A 股：不取 H 股行情、不做 A/H 对照、不展示港股与其他市场行情；总股本仍用 A 股披露口径（含 H 股总股本，仅作每股口径）。

流程：
  1) 取数（fetch.py）：A 股行情、主要指标、三大报表、主营构成、分红、一致预期、K 线、
     10Y 国债、CPI、公告、年度常量披露项
  2) 年度序列（最近完整会计年度 + 近 5/10 年）与 TTM（最新报告期）
  3) 闸门 G1–G8 / 终止项 0.2 / 补充筛查 0.3 / 1.1 高派息豁免
  4) 场景 B1：盈利脉冲 / 原奶成本红利 → 中周期，利润锚、模型 A / B、挂单下沿、分批
  5) 质量分 80 + 买点分 20（10.0 给分表）、降档台账、计划金额
  6) 组装快照（供 template.html 内联渲染）
"""

import datetime as _dt
import math
import statistics
import time

import fetch

META = {
    "id": "yili",
    "name": "伊利股份",
    "code": "600887",
    "industry": "食品饮料 · 乳制品",
    "scene": "B1 乳制品",
    "scene_full": "B1 乳制品（液体乳 / 奶粉及奶制品 / 冷饮；液奶量、吨价、结构分开列示）",
    "risk_premium": 0.045,
    "g_cap": 0.03,
    "payout_lo": 0.30,
    "payout_hi": 0.70,
    "r_floor": 0.065,
    "quality_max": 80,
    "buy_max": 20,
}

# 情景卡 B1 专属 & 规则参数（B1 无 C1–C3 的景气开关/误入；盈利脉冲或原奶成本红利 → 改中周期）
COST_PULSE_GM_UP_PP = 1.0      # 毛利率同比上升 ≥1pp 且单位成本下降 → 按成本红利（盈利脉冲）处理
BUBBLE_FACTOR = 1.5

# 计划金额档位（10.2）
PLAN_TIERS = [(72, 20), (64, 15), (56, 10), (48, 5)]
PLAN_STEPS = [20, 15, 10, 5, 0]

# 分红承诺：《未来三年（2025-2027年）股东回报规划》现金分红占归母 ≥75% 且每股 ≥1.22 元
# 公告日 2025-11-18：价格日在此之前不得引用该规划（避免前视）
COMMIT_NOTICE = "2025-11-18"
DIV_COMMIT = {2025: 0.75, 2026: 0.75, 2027: 0.75}
COMMIT_DPS_FLOOR = 1.22      # 同一规划约定的每股现金红利下限（元）
# 一致预期为抓取时快照（无历史日期）；早于该日的历史时点不得引用，避免前视
CONSENSUS_ASOF = "2026-12-31"

# 境外收入占比用主营构成；母公司货币资金、担保余额来自 fetch.STATIC_DISCLOSURES


# ------------------------------------------------------------------ 小工具
def _r(x, nd=2):
    if x is None:
        return None
    try:
        v = round(float(x), nd)
    except Exception:                       # noqa: BLE001
        return None
    return v


def _div(a, b, nd=4):
    if a is None or b in (None, 0):
        return None
    return _r(a / b, nd)


def _pct(a, b, nd=2):
    if a is None or b in (None, 0):
        return None
    return _r(a / b * 100.0, nd)


def _median(vals):
    v = [x for x in vals if x is not None]
    return statistics.median(v) if v else None


def _mean(vals):
    v = [x for x in vals if x is not None]
    return statistics.mean(v) if v else None


def _std(vals):
    v = [x for x in vals if x is not None]
    return statistics.pstdev(v) if len(v) > 1 else None


def _cagr(v0, v1, n):
    if v0 is None or v1 is None or n <= 0 or v0 <= 0 or v1 <= 0:
        return None
    return (v1 / v0) ** (1.0 / n) - 1.0


def _quantile(sorted_vals, q):
    """线性插值分位数（与 numpy 默认一致）。"""
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


def _asof(series, date_str):
    """取 <= date_str 的最后一条（series 为按日期升序的 [(d, v)]）。"""
    out = None
    for d, v in series:
        if d <= date_str:
            out = (d, v)
        else:
            break
    return out


def _fmt_date(s):
    return s[:10] if s else None


# ------------------------------------------------------------------ 主计算
def build():
    data = fetch.load_all()
    q = (data.get("quote") or {}).get("a")
    if not q or q.get("price") is None:
        raise RuntimeError("A 股行情缺失（sh600887），无法计算伊利股份面板")

    price = float(q["price"])
    qtime = str(q.get("time") or "")
    price_date = f"{qtime[0:4]}-{qtime[4:6]}-{qtime[6:8]}" if len(qtime) >= 8 and qtime[:8].isdigit() else None
    if not price_date:
        raise RuntimeError("行情时间字段异常，无法确定价格日")

    a_main = data["a_main"]
    by_date = {r["date"]: r for r in a_main}
    inc = data["income"]
    cf = data["cashflow"]
    bs = data["balance"]
    divs = data["a_div"]
    mainop = [r for r in (data.get("mainop") or []) if (r.get("date") or "") <= price_date]

    # 最新报告期
    q_dates = sorted(d for d in inc
                     if d <= price_date and inc[d].get("DEDUCT_PARENT_NETPROFIT") is not None
                     and ((by_date.get(d, {}).get("notice") or "9999-12-31") <= price_date))
    if not q_dates:
        raise RuntimeError("没有可用的财务报告期")
    Q = q_dates[-1]
    Qy, Qm = int(Q[:4]), Q[5:7]
    q_notice = by_date.get(Q, {}).get("notice")

    # 完整年度：只取已公告年报（12-31 且公告日 <= price_date）
    years = sorted(int(d[:4]) for d in inc
                   if d.endswith("12-31") and d <= price_date
                   and inc[d].get("TOTAL_OPERATE_INCOME") is not None
                   and ((by_date.get(d, {}).get("notice") or "9999-12-31") <= price_date))
    FY = years[-1]

    # 公告库（标题/日期）与关键词检索：用于 0.2-4 / 0.2-9 / 0.2-10 / 0.3-11 与治理、质押项
    # as-of 截断：价格日之后的公告一律不可见，避免前视
    anns_all = [a for a in (data.get("announcements") or []) if (a.get("d") or "") <= price_date]
    ann_window = (min((a.get("d") or "" for a in anns_all), default=None),
                  max((a.get("d") or "" for a in anns_all), default=None))
    ann_span = ("%s 至 %s" % ann_window) if ann_window[0] and ann_window[1] else "无数据"

    def ann_hits(words, months):
        if not anns_all or not price_date:
            return []
        cut = (_dt.date.fromisoformat(price_date) - _dt.timedelta(days=30 * months)).isoformat()
        return [a for a in anns_all if (a.get("d") or "") >= cut and any(w in (a.get("t") or "") for w in words)]

    # 年度静态披露常量（fetch.STATIC_DISCLOSURES）是否覆盖最新财年；未覆盖时逐项标注，避免静默沿用旧值
    static_pending = []
    for _key, _label, _extra in [
        ("sales_volume_wan", "年度常量·液体乳销量", "量价拆分/CAGR 按缺口 0 分处理"),
        ("subsidy_in_ded_yi", "年度常量·计入扣非补贴", "13.9 按 0 还原（含补贴价=还原价）"),
        ("pledge_ratio_pct", "年度常量·大股东质押率", "0.2-4 质押超 50% 按缺口不触发"),
        ("guarantee_total_ratio_pct", "年度常量·担保总额占净资产", "或有事项按缺口处理"),
    ]:
        _vals = {k: v for k, v in ((fetch.STATIC_DISCLOSURES.get(_key) or {}).get("values") or {}).items() if k <= FY}
        if _vals and FY not in _vals:
            static_pending.append({"source": _label, "error": "缺 FY%d（最新至 %s），%s" % (FY, max(_vals), _extra)})

    def _stat_fy(key, fy, allow_prev=False):
        vals = (fetch.STATIC_DISCLOSURES.get(key) or {}).get("values") or {}
        if fy in vals:
            return vals[fy]
        if allow_prev:
            prev = max((k for k in vals if k <= fy), default=None)
            return vals.get(prev)
        return None

    def div_event_day(c):
        ex = c.get("ex_date")
        if ex and ex <= price_date:
            return ex
        pn = c.get("plan_notice")
        if pn and pn <= price_date:
            return pn
        return None

    # 年度静态披露的派生展示值（按 FY 动态取，不在文案中写死年份与数字）
    top5_pct = _stat_fy("customer_top5_pct", FY)
    gov_nonrec_yi = _stat_fy("gov_subsidy_nonrec_yi", FY)
    seg_infant = {r["date"][:4]: r for r in mainop
                  if str(r.get("type")) == "2" and "奶粉" in str(r.get("name"))
                  and str(r.get("date") or "").endswith("12-31")}
    _infant_ratio = (seg_infant.get(str(FY)) or {}).get("ratio")
    infant_share_pct = _r(_infant_ratio * 100, 2) if _infant_ratio is not None else None

    def incv(fy, k):
        return (inc.get(f"{fy}-12-31") or {}).get(k)

    def cfv(fy, k):
        return (cf.get(f"{fy}-12-31") or {}).get(k)

    def bsv(fy, k):
        return (bs.get(f"{fy}-12-31") or {}).get(k)

    def ttm_value(stmt, key, d=Q):
        cur = (stmt.get(d) or {}).get(key)
        if cur is None:
            return None
        if d.endswith("12-31"):
            return cur
        prev_fy = f"{int(d[:4]) - 1}-12-31"
        prev_same = f"{int(d[:4]) - 1}{d[4:]}"
        a = (stmt.get(prev_fy) or {}).get(key)
        b = (stmt.get(prev_same) or {}).get(key)
        if a is None or b is None:
            return None
        return cur + a - b

    # ---------------- 1) 年度序列（亿）
    annual = {}
    for y in years:
        rev = incv(y, "TOTAL_OPERATE_INCOME")
        np_ = incv(y, "PARENT_NETPROFIT")
        ded = incv(y, "DEDUCT_PARENT_NETPROFIT")
        ocf = cfv(y, "NETCASH_OPERATE")
        capex = cfv(y, "CONSTRUCT_LONG_ASSET")
        dep = sum((cfv(y, k) or 0) for k in
                  ("FA_IR_DEPR", "IA_AMORTIZE", "USERIGHT_ASSET_AMORTIZE", "LPE_AMORTIZE"))
        sale_exp = incv(y, "SALE_EXPENSE")
        op_cost = incv(y, "OPERATE_COST")
        sales_cash = cfv(y, "SALES_SERVICES")
        cash = bsv(y, "MONETARYFUNDS")
        inv = bsv(y, "INVENTORY")
        ar = bsv(y, "ACCOUNTS_RECE")
        nr = bsv(y, "NOTE_RECE") or 0
        ap = bsv(y, "ACCOUNTS_PAYABLE")
        npay = bsv(y, "NOTE_PAYABLE") or 0
        clab = bsv(y, "CONTRACT_LIAB")
        st = bsv(y, "SHORT_LOAN") or 0
        lt = bsv(y, "LONG_LOAN") or 0
        bond = bsv(y, "BOND_PAYABLE") or 0
        lease = bsv(y, "LEASE_LIAB") or 0
        cur_nc = bsv(y, "NONCURRENT_LIAB_1YEAR") or 0
        cip = bsv(y, "CIP") or 0
        gw = bsv(y, "GOODWILL") or 0
        eq = bsv(y, "TOTAL_PARENT_EQUITY")
        minority = bsv(y, "MINORITY_EQUITY") or 0
        ta = bsv(y, "TOTAL_ASSETS")
        tl = bsv(y, "TOTAL_LIABILITIES")
        ca = bsv(y, "TOTAL_CURRENT_ASSETS")
        cl = bsv(y, "TOTAL_CURRENT_LIAB")
        other_rec = bsv(y, "TOTAL_OTHER_RECE") or 0
        int_all = st + lt + bond + lease + cur_nc
        int_ex_lease = st + lt + bond + cur_nc      # 0.2 第 6 条 / 1.1 第 2 条口径（不含租赁）
        fcf = (ocf - abs(capex)) if ocf is not None and capex is not None else None
        expansion = (dep > 0 and abs(capex) / dep > 2 and cip > 0)
        annual[y] = {
            "fy": y, "rev": rev, "np": np_, "ded": ded,
            "ocf": ocf, "capex": abs(capex) if capex is not None else None,
            "dep": dep, "sale_exp": sale_exp, "op_cost": op_cost,
            "sales_cash": sales_cash,
            "cash": cash, "inv": inv, "ar": ar, "nr": nr, "ap": ap, "npay": npay,
            "clab": clab, "st": st, "lt": lt, "bond": bond, "lease": lease,
            "cur_nc": cur_nc, "cip": cip, "gw": gw, "eq": eq, "minority": minority,
            "ta": ta, "tl": tl, "ca": ca, "cl": cl, "other_rec": other_rec,
            "int_all": int_all, "int_ex_lease": int_ex_lease,
            "int_ratio_all": _div(int_all, ta), "int_ratio_ex_lease": _div(int_ex_lease, ta),
            "debt_ratio": _pct(tl, ta, 2),
            "fcf": fcf, "fcf_strict": fcf, "expansion": expansion,
            "gross_margin": _pct(rev - (op_cost or 0), rev, 2) if op_cost is not None else None,
            "sale_exp_ratio": _pct(sale_exp, rev, 2),
            "gross_sale_gap": _r(_pct(rev - (op_cost or 0), rev, 4) - _pct(sale_exp, rev, 4), 2)
            if op_cost is not None and sale_exp is not None else None,
            "ocf_ni": _div(ocf, np_), "cash_ratio": _div(sales_cash, rev),
            "ar_days": _div(ar * 365.0, rev, 1) if ar is not None and rev else None,
            "inv_days": _div(inv * 365.0, (op_cost or rev), 1) if inv is not None and (op_cost or rev) else None,
        }

    # 分红：按对应年度汇总常规 DPS（中期并入同年度；特别股息若有则剔除）
    dps_by_fy = {}
    div_comps = []
    for r in divs:
        if r["dps"] is None or r["fy"] is None:
            continue
        if r.get("progress") in ("预披露",):
            continue
        # 特别股息标记（当前数据无，保留判断）
        if "特别" in str(r.get("period") or ""):
            continue
        # as-of：方案公告日/除权日在价格日之后的分红不纳入
        _dref = r.get("plan_notice") or r.get("ex_date")
        if _dref and _dref > price_date:
            continue
        dps_by_fy[r["fy"]] = dps_by_fy.get(r["fy"], 0.0) + float(r["dps"])
        div_comps.append({"fy": r["fy"], "period": r["period"], "dps": float(r["dps"]),
                          "interim": r["interim"], "plan_notice": r.get("plan_notice"),
                          "ex_date": r.get("ex_date")})

    # 完整年度常规 DPS：必须包含该财年 12-31 年度方案；仅有中期分红时不算完整年度，
    # 避免年报已出但年度分红未录入时把中期 DPS 当成全年 DPS（DGR/派息率/模型 B 严重失真）
    complete_div_fy = set(c["fy"] for c in div_comps if str(c.get("period") or "").endswith("12-31"))
    dps_full_by_fy = {y: v for y, v in dps_by_fy.items() if y in complete_div_fy}

    shares_now = float(by_date.get(Q, {}).get("shares") or 0) or float(q.get("shares_total") or 0)
    if shares_now <= 0:
        raise RuntimeError("总股本缺失，无法计算每股指标")

    for y in years:
        d_ = annual[y]
        dps = dps_full_by_fy.get(y)
        d_["dps"] = dps
        d_["div_total"] = (dps * shares_now) if dps is not None else None   # 元（展示时除 1e8 转亿元）
        d_["payout_ded"] = _pct(d_["div_total"], d_["ded"]) if dps is not None and d_["ded"] else None
        d_["payout_np"] = _pct(d_["div_total"], d_["np"]) if dps is not None and d_["np"] else None
        d_["ded_eps"] = _div(d_["ded"], shares_now) if d_["ded"] is not None else None
        d_["ocf_ni"] = _div(d_["ocf"], d_["np"]) if d_["np"] else None
        d_["ded_ratio"] = _pct(d_["ded"], d_["np"]) if d_["np"] else None
        d_["roe"] = by_date.get(f"{y}-12-31", {}).get("roe")
        d_["gw_ratio"] = _pct(d_["gw"], d_["eq"]) if d_["eq"] else None

    # 近 5 年数组（FY-4 .. FY）
    last5 = [y for y in years if FY - 4 <= y <= FY]
    last3 = [y for y in years if FY - 2 <= y <= FY]
    # 扩张期（13.1）：capex / 折旧摊销 >2 且有在建工程；扩张期校验口径 = OCF − 维护性资本开支
    expansion_years = [y for y in last5 if annual[y].get("expansion")]
    expansion_last3 = [y for y in last3 if annual[y].get("expansion")]

    # ---------------- 2) TTM（最新报告期）
    cur_ded = ttm_value(inc, "DEDUCT_PARENT_NETPROFIT")
    cur_np = ttm_value(inc, "PARENT_NETPROFIT")
    cur_rev = ttm_value(inc, "TOTAL_OPERATE_INCOME")
    cur_ocf = ttm_value(cf, "NETCASH_OPERATE")
    cur_capex = ttm_value(cf, "CONSTRUCT_LONG_ASSET")
    ttm = {
        "period": Q, "y": Qy, "m": Qm,
        "rev": cur_rev, "np": cur_np, "ded": cur_ded,
        "ocf": cur_ocf, "capex": abs(cur_capex) if cur_capex is not None else None,
        "fcf": (cur_ocf - abs(cur_capex)) if cur_ocf is not None and cur_capex is not None else None,
        "ded_ttm": cur_ded, "np_ttm": cur_np, "rev_ttm": cur_rev,
        "ded_ttm_yi": _r(cur_ded / 1e8, 2) if cur_ded else None,
        "np_ttm_yi": _r(cur_np / 1e8, 2) if cur_np else None,
        "rev_ttm_yi": _r(cur_rev / 1e8, 2) if cur_rev else None,
        "ocf_ttm_yi": _r(cur_ocf / 1e8, 2) if cur_ocf else None,
        "capex_ttm_yi": _r(abs(cur_capex) / 1e8, 2) if cur_capex is not None else None,
        "fcf_ttm_yi": _r((cur_ocf - abs(cur_capex)) / 1e8, 2) if cur_ocf is not None and cur_capex is not None else None,
        "notice": q_notice,
    }
    # 去年同期 TTM
    prev_same_q = f"{Qy - 1}{Q[4:]}"
    prev_ded = ttm_value(inc, "DEDUCT_PARENT_NETPROFIT", prev_same_q)
    prev_np = ttm_value(inc, "PARENT_NETPROFIT", prev_same_q)
    prev_rev = ttm_value(inc, "TOTAL_OPERATE_INCOME", prev_same_q)
    ttm["ded_yoy"] = _r((cur_ded / prev_ded - 1) * 100, 2) if cur_ded and prev_ded else None
    ttm["np_yoy"] = _r((cur_np / prev_np - 1) * 100, 2) if cur_np and prev_np else None
    ttm["rev_yoy"] = _r((cur_rev / prev_rev - 1) * 100, 2) if cur_rev and prev_rev else None
    ttm["ded_eps"] = _div(cur_ded, shares_now) if cur_ded else None

    # ---------------- 2b) 13.9 补贴还原（还原后扣非 = 扣非 − 计入扣非的补贴）
    sub_stat = fetch.STATIC_DISCLOSURES.get("subsidy_in_ded_yi", {}).get("values", {})
    sub_rows = []
    # 第一遍：已有年度常量的口径占比；第二遍：缺失财年按该财年「其他收益 × 占比中位」估算（与 TTM 同法，标注 est）
    _known_shares = []
    for y in last5:
        s_ = sub_stat.get(y)
        if s_ and s_.get("other"):
            _known_shares.append(s_["in_ded"] / s_["other"] * 100.0)
    sub_share_med = _median(_known_shares) if _known_shares else None
    for y in last5:
        s_ = sub_stat.get(y)
        est = False
        other_src = None
        if s_ is not None:
            other_y, nonrec_y, in_ded_y = s_.get("other"), s_.get("nonrec"), s_.get("in_ded")
        else:
            other_y = _div(incv(y, "OTHER_INCOME"), 1e8, 2)
            nonrec_y = None
            in_ded_y = _r(other_y * sub_share_med / 100.0, 2) if (other_y is not None and sub_share_med is not None) else None
            est = in_ded_y is not None
            other_src = "按其他收益 × 占比中位估算" if est else "缺口"
        ded_r = (annual[y]["ded"] - in_ded_y * 1e8) if (in_ded_y is not None and annual[y]["ded"] is not None) else None
        annual[y]["sub_in_ded"] = (in_ded_y * 1e8) if in_ded_y is not None else None
        annual[y]["sub_est"] = est
        annual[y]["ded_restored"] = ded_r
        sub_rows.append({
            "fy": y,
            "other": _r(other_y, 2),
            "nonrec": _r(nonrec_y, 2) if nonrec_y is not None else None,
            "in_ded": _r(in_ded_y, 2),
            "share": _r((in_ded_y / other_y * 100.0), 1) if (in_ded_y is not None and other_y) else None,
            "ded": _r(annual[y]["ded"] / 1e8, 2) if annual[y]["ded"] is not None else None,
            "ded_restored": _r(ded_r / 1e8, 2) if ded_r is not None else None,
            "denial_share": _r(in_ded_y / (annual[y]["ded"] / 1e8) * 100.0, 1)
            if (in_ded_y is not None and annual[y]["ded"]) else None,
            "est": est, "other_src": other_src,
        })
    ttm_other_inc = ttm_value(inc, "OTHER_INCOME")
    ttm_sub_ded = (ttm_other_inc * sub_share_med / 100.0) if (ttm_other_inc is not None and sub_share_med is not None) else None
    ttm_ded_restored = (cur_ded - ttm_sub_ded) if (cur_ded is not None and ttm_sub_ded is not None) else None
    ttm["sub_in_ded_yi"] = _r(ttm_sub_ded / 1e8, 2) if ttm_sub_ded is not None else None
    ttm["ded_restored_yi"] = _r(ttm_ded_restored / 1e8, 2) if ttm_ded_restored is not None else None
    ttm["other_income_ttm_yi"] = _r(ttm_other_inc / 1e8, 2) if ttm_other_inc is not None else None
    ded5_median = _median([annual[y]["ded"] for y in last5])
    ded5_median_restored = _median([annual[y].get("ded_restored") for y in last5])
    # 若新财年静态补贴数据尚未补录，退回含补贴口径（不因缺常量导致锚为空）
    if ded5_median_restored is None:
        ded5_median_restored = ded5_median
    if ttm_ded_restored is None:
        ttm_ded_restored = cur_ded
    subsidy = {
        "rows": sub_rows, "share_med_pct": _r(sub_share_med, 1) if sub_share_med is not None else None,
        "ttm_other_yi": _r(ttm_other_inc / 1e8, 2) if ttm_other_inc is not None else None,
        "ttm_in_ded_yi": _r(ttm_sub_ded / 1e8, 2) if ttm_sub_ded is not None else None,
        "ttm_ded_yi": _r(cur_ded / 1e8, 2) if cur_ded is not None else None,
        "ttm_restored_yi": _r(ttm_ded_restored / 1e8, 2) if ttm_ded_restored is not None else None,
        "fy": FY,
        "fy_est": bool(annual[FY].get("sub_est")),
        "fy_other_yi": _r((sub_stat.get(FY) or {}).get("other"), 2),
        "fy_nonrec_yi": _r((sub_stat.get(FY) or {}).get("nonrec"), 2),
        "fy_ded_yi": _r(annual[FY]["ded"] / 1e8, 2) if annual[FY]["ded"] is not None else None,
        "fy_in_ded_yi": _r(annual[FY].get("sub_in_ded") / 1e8, 2) if annual[FY].get("sub_in_ded") is not None else None,
        "fy_restored_yi": _r(annual[FY].get("ded_restored") / 1e8, 2) if annual[FY].get("ded_restored") is not None else None,
        "median5_restored_yi": _r(ded5_median_restored / 1e8, 2) if ded5_median_restored is not None else None,
    }

    # ---------------- 3) 股息与估值基础
    # 最近完整会计年度常规 DPS；若 FY 年报已出但分红方案尚未录入（或仅预披露），沿用上一个有分红年度并标注估算，
    # 避免新财年切换时 DPS 掉成 0 导致 G4 误触发、派息率/覆盖倍数分母为空
    DPS = dps_full_by_fy.get(FY)
    DIV_FY = FY
    dps_est = False
    if DPS is None:
        _prev_div = sorted(y for y in dps_full_by_fy if y < FY and dps_full_by_fy.get(y))
        if _prev_div:
            DIV_FY = _prev_div[-1]
            DPS = dps_full_by_fy[DIV_FY]
            dps_est = True
            annual[FY]["div_total"] = DPS * shares_now
            annual[FY]["payout_ded"] = _pct(annual[FY]["div_total"], annual[FY]["ded"]) if annual[FY]["ded"] else None
            annual[FY]["payout_np"] = _pct(annual[FY]["div_total"], annual[FY]["np"]) if annual[FY]["np"] else None
        else:
            DPS = 0.0
    sustain_yield = price and DPS / price * 100.0
    # TTM 股息率（近 12 个月已实施或已公告的每股分红；按 plan_notice / ex_date 任一落入窗口）
    cutoff_12m = f"{int(price_date[:4]) - 1}{price_date[4:]}"
    by_fy_ttm = {}
    for c in div_comps:
        d_ = div_event_day(c)
        if d_ and d_ > cutoff_12m:
            by_fy_ttm[c["fy"]] = by_fy_ttm.get(c["fy"], 0.0) + c["dps"]
    # L27：不得把两个会计年度叠成永续股息 —— 窗口跨两个财年时只取最新财年的分红合计
    ttm_dps = by_fy_ttm[max(by_fy_ttm)] if by_fy_ttm else 0.0
    ttm_yield = ttm_dps / price * 100.0 if price else None
    # 近 3 年平均（三年常规股息之和 / 3 / 现价）
    dps3 = [DPS if (y == FY and dps_est) else dps_full_by_fy.get(y) for y in last3]
    avg3_yield = (sum(x for x in dps3 if x is not None) / 3.0 / price * 100.0) if all(x is not None for x in dps3) else None

    # 连续分红 / 股息下降
    dps_hist_years = sorted(y for y in dps_full_by_fy if dps_full_by_fy[y] is not None)
    # 近 10 年常规股息单年下降超过 30%（含送转复权的简化：2015 前送转影响不在近 10 年窗口）
    drop30_years = []
    for i in range(1, len(dps_hist_years)):
        y0, y1 = dps_hist_years[i - 1], dps_hist_years[i]
        if y1 - y0 == 1 and dps_full_by_fy[y0] > 0:
            chg = dps_full_by_fy[y1] / dps_full_by_fy[y0] - 1
            if chg < -0.30:
                drop30_years.append({"fy": y1, "chg": _r(chg * 100, 1)})
    # 近 10 年内（FY-9..FY）是否有断档 / 单年下降 >30%
    ten_years = list(range(FY - 9, FY + 1))
    gaps_10y = [y for y in ten_years if dps_full_by_fy.get(y) is None]
    # 年报已出但年度分红方案尚未录入（dps_est）时，当年不算「断档」，只在 warnings/gaps 中标注估算
    gaps_10y_eval = [y for y in gaps_10y if not (dps_est and y == FY)]
    drops_10y = [x for x in drop30_years if x["fy"] in ten_years]

    # 股息 CAGR（近 5 个年度，FY-4→FY）
    dps_5y_cagr = _cagr(dps_full_by_fy.get(FY - 4), DPS, 4)
    dps_3y_cagr = _cagr(dps_full_by_fy.get(FY - 2), DPS, 2)

    # CPI
    cpi_rows = []
    for r in data.get("cpi") or []:
        m = str(r.get("month") or "")
        mm = m.replace("年", "-").replace("月份", "")
        try:
            y_, mo_ = mm.split("-")
            ym = f"{int(y_):04d}-{int(mo_):02d}"
            if ym <= price_date[:7]:
                cpi_rows.append((ym, r.get("yoy")))
        except Exception:                   # noqa: BLE001
            continue
    cpi_rows.sort()
    cpi_last = cpi_rows[-1] if cpi_rows else (None, None)
    cpi_yearly = {}
    for ym, v in cpi_rows:
        if v is None:
            continue
        cpi_yearly.setdefault(ym[:4], []).append(float(v))
    cpi_ann = {y: sum(vs) / len(vs) for y, vs in cpi_yearly.items() if len(vs) == 12}
    cpi_5y_comp = None
    fy_cpi = [cpi_ann.get(str(y)) for y in range(FY - 4, FY + 1)]
    if all(x is not None for x in fy_cpi):
        prod = 1.0
        for x in fy_cpi:
            prod *= (1 + x / 100.0)
        cpi_5y_comp = (prod ** (1.0 / 5.0) - 1.0) * 100.0

    # 10Y 国债
    bonds = [b for b in (data.get("bond10") or []) if b.get("y10") is not None and b.get("d") <= price_date]
    bonds.sort(key=lambda x: x["d"])
    bond_latest = bonds[-1] if bonds else None
    y10 = float(bond_latest["y10"]) if bond_latest else None
    bond_3m = None
    if bond_latest:
        # 90 天前
        d0 = _dt.date.fromisoformat(price_date) - _dt.timedelta(days=90)
        cand = [b for b in bonds if b["d"] <= d0.isoformat()]
        bond_3m = cand[-1] if cand else (bonds[0] if bonds else None)

    # ---------------- 4) 估值（扣非 PE 中枢 / 分位 / PB / 股息率分位）
    kline = data.get("kline") or []
    kl = [(r[0], r[1], r[2]) for r in kline if r[0] and r[1] and r[0] <= price_date]
    if not kl:
        raise RuntimeError("K 线为空，无法计算估值分位")

    monthend = {}
    for d_, c_, v_ in kl:
        monthend[d_[:7]] = (d_, c_, v_)

    def avail_of(dtstr):
        n = by_date.get(dtstr, {}).get("notice")
        if n:
            return n
        if dtstr.endswith("03-31"):
            return f"{dtstr[:4]}-04-30"
        if dtstr.endswith("06-30"):
            return f"{dtstr[:4]}-08-31"
        if dtstr.endswith("09-30"):
            return f"{dtstr[:4]}-10-31"
        return f"{int(dtstr[:4]) + 1}-04-30"

    report_dates = sorted(d for d in inc if inc[d].get("DEDUCT_PARENT_NETPROFIT") is not None)

    def ttm_ded_at(d):
        return ttm_value(inc, "DEDUCT_PARENT_NETPROFIT", d)

    pe_pts = []
    for ym in sorted(monthend):
        dstr, close, _ = monthend[ym]
        if dstr < "2016-01-01" or dstr > price_date:
            continue
        avail = [r for r in report_dates if avail_of(r) <= dstr]
        if not avail:
            continue
        rd = avail[-1]
        ded_ = ttm_ded_at(rd)
        sh_ = (by_date.get(rd, {}).get("shares") or shares_now)
        if not ded_ or ded_ <= 0 or not sh_:
            continue
        pe_pts.append({"ym": ym, "d": dstr, "close": close, "rd": rd,
                       "ded": ded_, "shares": sh_, "pe": close * sh_ / ded_})
    # 年度中位数（完整年度；2020 准则切换后）
    pe_by_year = {}
    for p in pe_pts:
        pe_by_year.setdefault(p["ym"][:4], []).append(p["pe"])
    pe_ann = {y: statistics.median(v) for y, v in pe_by_year.items() if y >= "2020"}
    # 只取近 10 个完整年度（最新已公告年报年度及之前，当年未完则不进入中枢）
    complete_years = sorted(y for y in pe_ann if FY - 9 <= int(y) <= FY)
    # 泡沫年：PE 年度中位 > 窗口中位×1.5 且 当年还原后扣非 >= 窗口还原后扣非中位（9.0 + 13.9）
    win_pe_median = statistics.median([pe_ann[y] for y in complete_years]) if complete_years else None

    def _ded_r(yy):
        if yy not in annual:
            return None
        return annual[yy]["ded_restored"] if annual[yy].get("ded_restored") is not None else annual[yy]["ded"]

    win_ded_vals = [_ded_r(int(y)) for y in complete_years if _ded_r(int(y)) is not None]
    win_ded_median = statistics.median(win_ded_vals) if win_ded_vals else None
    bubble_years = []
    for y in complete_years:
        yy = int(y)
        if win_pe_median and pe_ann[y] > win_pe_median * BUBBLE_FACTOR:
            if win_ded_median and _ded_r(yy) is not None and _ded_r(yy) >= win_ded_median:
                bubble_years.append({"fy": yy, "pe": _r(pe_ann[y], 2), "ded_yi": _r(_ded_r(yy) / 1e8, 2)})
    valid_years = [y for y in complete_years if int(y) not in {b["fy"] for b in bubble_years}]
    pe_center_10 = statistics.median([pe_ann[y] for y in valid_years]) if valid_years else None
    _pe5_vals = [pe_ann[y] for y in valid_years if int(y) >= FY - 4]
    pe_center_5 = statistics.median(_pe5_vals) if _pe5_vals else None
    pe_used = pe_center_10
    pe_src = "10 年"
    if pe_center_10 is not None and pe_center_5 is not None and pe_center_5 > 0 and pe_center_10 > pe_center_5 * 1.3:
        pe_used = pe_center_5
        pe_src = "5 年（10 年中枢高于 5 年 30% 以上，取低）"
    pe_a_valid = len(valid_years) >= 5
    cur_pe_ded = (price * shares_now / cur_ded) if cur_ded else None

    def pct_rank(vals, x):
        vals = [v for v in vals if v is not None]
        if not vals or x is None:
            return None
        return sum(1 for v in vals if v <= x) / len(vals)

    def _years_ago(n):
        d = _dt.date.fromisoformat(price_date)
        try:
            return d.replace(year=d.year - n).isoformat()
        except ValueError:
            return (d.replace(year=d.year - n, day=28)).isoformat()

    pe_5 = [p["pe"] for p in pe_pts if p["d"] >= _years_ago(5)]
    pe_10 = [p["pe"] for p in pe_pts if p["d"] >= _years_ago(10) and p["d"] >= "2020-01-01"]
    pe_pct5 = pct_rank(pe_5, cur_pe_ded)
    pe_pct10 = pct_rank(pe_10, cur_pe_ded)

    # PB 分位（用季报 BPS）
    pb_pts = []
    for ym in sorted(monthend):
        dstr, close, _ = monthend[ym]
        if dstr < "2020-01-01" or dstr > price_date:
            continue
        avail = [r for r in report_dates if avail_of(r) <= dstr]
        if not avail:
            continue
        rd = avail[-1]
        bps = by_date.get(rd, {}).get("bps")
        if bps and bps > 0:
            pb_pts.append({"d": dstr, "pb": close / bps})
    cur_bps = by_date.get(Q, {}).get("bps")
    cur_pb = price / cur_bps if cur_bps else None
    pb_5 = [p["pb"] for p in pb_pts if p["d"] >= _years_ago(5)]
    pb_pct5 = pct_rank(pb_5, cur_pb)

    # 股息率分位（TTM 已宣告 DPS 近似，月度）
    def dps_declared_ttm(dstr):
        lo = f"{int(dstr[:4]) - 1}{dstr[4:]}"
        s = 0.0
        for c in div_comps:
            pd_ = div_event_day(c)
            if pd_ and lo < pd_ <= dstr:
                s += c["dps"]
        return s
    yld_pts = []
    for ym in sorted(monthend):
        dstr, close, _ = monthend[ym]
        if dstr < "2016-01-01" or dstr > price_date or not close:
            continue
        yv = dps_declared_ttm(dstr) / close * 100.0
        yld_pts.append((dstr, yv))
    yld_5 = [v for d_, v in yld_pts if d_ >= _years_ago(5)]
    yld_10 = [v for d_, v in yld_pts if d_ >= _years_ago(10)]
    yield_pct5 = pct_rank(yld_5, ttm_yield)
    yield_pct10 = pct_rank(yld_10, ttm_yield)

    # 波动 / 回撤 / 均线 / 成交额 / 下沿
    closes_1y = [(r[0], r[1]) for r in kl if r[0] > _years_ago(1)]
    def _vol(rows):
        cls = [r[1] for r in rows]
        if len(cls) < 3:
            return None
        rets = [math.log(cls[i] / cls[i - 1]) for i in range(1, len(cls)) if cls[i - 1] > 0 and cls[i] > 0]
        return statistics.pstdev(rets) * math.sqrt(252) if len(rets) > 1 else None
    vol_1y = _vol(closes_1y)
    closes_3y = [(r[0], r[1]) for r in kl if r[0] > _years_ago(3)]
    vol_3y = _vol(closes_3y)
    high_1y = max((v for _, v in closes_1y), default=None)
    low_1y = min((v for _, v in closes_1y), default=None)
    drawdown = (price / high_1y - 1.0) * 100.0 if high_1y else None
    # 52 周高低（近 1 年）
    ma = {}
    for n in (20, 60, 120):
        if len(kl) >= n:
            ma[str(n)] = _r(sum(r[1] for r in kl[-n:]) / n, 2)
    amt_last60 = [r for r in kl if r[2] is not None][-60:]
    avg_amt_yi = sum(r[1] * r[2] * 100.0 for r in amt_last60) / len(amt_last60) / 1e8 if amt_last60 else None

    # 近 10 个完整年度（含当年至今）里至少两个不同年份都到过的最低价（挂单下沿）：年度最低价排序第二低
    ann_lows = {}
    low_cut_year = f"{int(price_date[:4]) - 10}-01-01"
    for d_, c_, _ in kl:
        if d_ < low_cut_year or d_ > price_date:
            continue
        y_ = d_[:4]
        ann_lows[y_] = min(ann_lows.get(y_, c_), c_)
    low_sorted = sorted((v, y) for y, v in ann_lows.items())
    lower_bound = low_sorted[1][0] if len(low_sorted) >= 2 else (low_sorted[0][0] if low_sorted else None)
    lower_bound_years = [low_sorted[0][1], low_sorted[1][1]] if len(low_sorted) >= 2 else []

    # ---------------- 5) B1 利润锚（无景气开关；盈利脉冲 / 原奶成本红利 → 中周期）
    ded_current = cur_ded
    ded_current_restored = ttm_ded_restored
    pulse = bool(ded_current_restored is not None and ded5_median_restored and ded_current_restored > ded5_median_restored * 1.30)
    pulse_annual = bool(annual[FY].get("ded_restored") is not None and ded5_median_restored
                        and annual[FY]["ded_restored"] > ded5_median_restored * 1.30)

    # 量价拆分（B1：液奶销量、吨价、结构分开列示；吨价/单位成本按液体乳分部收入与毛利率计算）
    # 静态年度常量按最新已公告年报年度截断：早于 FY 的历史时点不得看到未来年度销量/行业数据
    vol = {y: v for y, v in fetch.STATIC_DISCLOSURES.get("sales_volume_wan", {}).get("values", {}).items() if y <= FY}
    v_years = sorted(vol)
    v_growth = {y: (vol[y] / vol[y - 1] - 1.0) for y in v_years if y - 1 in vol}
    v_cagr5 = _cagr(vol.get(FY - 4), vol.get(FY), 4) if (vol.get(FY - 4) and vol.get(FY)) else None
    seg_liquid = {r["date"][:4]: r for r in mainop
                  if str(r.get("type")) == "2" and r.get("name") == "液体乳"
                  and str(r.get("date") or "").endswith("12-31")}
    asp, unit_cost = {}, {}
    for y in v_years:
        sr = seg_liquid.get(str(y)) or seg_liquid.get(y)
        if sr and sr.get("inc") and vol.get(y):
            asp[y] = sr["inc"] / (vol[y] * 1e4)          # 元/吨（液体乳分部收入 ÷ 液体乳销量）
            unit_cost[y] = asp[y] * (1.0 - (sr.get("gross") or 0))
    asp_growth = {y: (asp[y] / asp[y - 1] - 1.0) for y in asp if y - 1 in asp}
    asp_yoy = asp_growth.get(FY)

    # B1 场景卡：原奶下跌带来的毛利率上升按盈利脉冲
    # 近似判定：液体乳分部毛利率同比 ≥1pp 且单位成本下降且吨价未升 → 原奶成本红利 → 按盈利脉冲处理
    _seg_fy = seg_liquid.get(str(FY)) or seg_liquid.get(FY)
    _seg_prev = seg_liquid.get(str(FY - 1)) or seg_liquid.get(FY - 1)
    gm_fy = (_seg_fy.get("gross") * 100.0) if (_seg_fy and _seg_fy.get("gross") is not None) else annual[FY]["gross_margin"]
    gm_prev = ((_seg_prev.get("gross") * 100.0) if (_seg_prev and _seg_prev.get("gross") is not None)
               else (annual[FY - 1]["gross_margin"] if FY - 1 in annual else None))
    unit_cost_fy = unit_cost.get(FY)
    unit_cost_prev = unit_cost.get(FY - 1)
    unit_cost_yoy = (unit_cost_fy / unit_cost_prev - 1.0) if (unit_cost_fy and unit_cost_prev) else None
    gm_up_pp = (gm_fy - gm_prev) if (gm_fy is not None and gm_prev is not None) else None
    cost_pulse = bool(gm_up_pp is not None and gm_up_pp >= COST_PULSE_GM_UP_PP
                      and unit_cost_yoy is not None and unit_cost_yoy < 0
                      and (asp_yoy is not None and asp_yoy <= 0.005))
    pulse_trig = bool(pulse or cost_pulse)
    # B1 没有 C1–C3 的高位/低位开关与「最赚钱时误入」
    high_pos = low_pos = misentry = False

    ded_anchor_cur = ded_current_restored
    ded_anchor_median = ded5_median_restored
    if pulse_trig:
        anchor_val = ded_anchor_median if ded_anchor_median is not None else ded_anchor_cur
        pick_current = False
        anchor_src = "中周期（原奶成本红利，近 5 年还原后扣非中位数）" if cost_pulse else "中周期（盈利脉冲，近 5 年还原后扣非中位数）"
        anchor_mode = "mid_cycle"
    else:
        anchor_val = ded_anchor_cur if ded_anchor_cur is not None else ded_anchor_median
        pick_current = True
        anchor_src = "最新还原后扣非（TTM）"
        anchor_mode = "current"
    anchor_gross = (ded_current if pick_current else ded5_median) if anchor_val is not None else None
    anchor_eps = _div(anchor_val, shares_now) if anchor_val is not None else None
    anchor_eps_gross = _div(anchor_gross, shares_now) if anchor_gross is not None else None

    # 模型 A（还原价 + 同锚含补贴价）
    model_a = None
    if pe_used is not None and anchor_eps is not None and pe_a_valid:
        p_restored = pe_used * anchor_eps
        p_gross = (pe_used * anchor_eps_gross) if anchor_eps_gross is not None else p_restored
        model_a = {
            "pe": _r(pe_used, 2), "eps": _r(anchor_eps, 3), "eps_gross": _r(anchor_eps_gross, 3) if anchor_eps_gross else None,
            "price": _r(p_restored, 2), "price_gross": _r(p_gross, 2),
            "valid": True,
            "formula": "价格 A = 扣非 PE 中枢 × 利润锚 EPS（含补贴价与还原价取低）",
            "detail": "中枢 %.2fx（%s）× 还原后利润锚 %.2f 亿 ÷ %.2f 亿股 = ¥%.2f（EPS ¥%.3f）；同锚含补贴价 ¥%.2f（%.2f 亿）→ 取低 ¥%.2f"
                      % (pe_used, pe_src, anchor_val / 1e8, shares_now / 1e8, p_restored, anchor_eps,
                         p_gross, (anchor_gross or 0) / 1e8, min(p_restored, p_gross)),
        }
    else:
        model_a = {"pe": _r(pe_used, 2) if pe_used else None, "eps": _r(anchor_eps, 3) if anchor_eps else None,
                   "price": None, "price_gross": None, "valid": False, "formula": "价格 A = 扣非 PE 中枢 × 利润锚 EPS",
                   "detail": "样本不足 5 年或数据缺失，模型 A 不作废但不单独决定可建仓价"}

    # 模型 B
    # D1_利润：B1 常规用最近完整年度常规股息；盈利脉冲 / 原奶成本红利成立 → 中周期股息
    payout_ded_fy = annual[FY]["payout_ded"] / 100.0 if annual[FY]["payout_ded"] is not None else None

    def _mid_div(med_profit):
        if med_profit is None or payout_ded_fy is None:
            return None
        return _div(min(med_profit * 1e8 * min(payout_ded_fy, 1.0), med_profit * 1e8) / 1e8, shares_now)

    mid_dividend = _mid_div(ded5_median_restored)
    mid_dividend_gross = _mid_div(ded5_median)
    if anchor_mode == "mid_cycle":
        d1_profit = mid_dividend
        d1_profit_gross = mid_dividend_gross
        d1_profit_src = "中周期股息（%s，还原后）" % ("盈利脉冲" if pulse and not cost_pulse else ("原奶成本红利按盈利脉冲" if cost_pulse else "盈利脉冲"))
    else:
        d1_profit = DPS
        d1_profit_gross = DPS
        d1_profit_src = "最近完整会计年度常规股息"

    # D1_现金：近 3 年每年 min(常规 DPS, 每股校验口径 FCF) 的算术平均
    cash_leg = []
    for y in last3:
        a_ = annual[y]
        dps_y = dps_full_by_fy.get(y)
        if dps_y is None and y == FY and dps_est:
            dps_y = DPS
        fcf_ps = _div(a_["fcf"], shares_now) if a_["fcf"] is not None and shares_now else None
        if a_.get("expansion"):
            cash_leg.append({"fy": y, "dps": _r(dps_y, 4) if dps_y is not None else None, "fcf_ps": None,
                             "v": None, "note": "扩张期维护性资本开支未拆开 → 按 13.1 写未取得"})
            continue
        if dps_y is None or fcf_ps is None:
            cash_leg.append({"fy": y, "dps": _r(dps_y, 4) if dps_y is not None else None,
                             "fcf_ps": _r(fcf_ps, 4) if fcf_ps is not None else None, "v": None})
            continue
        v = 0.0 if fcf_ps <= 0 else min(dps_y, fcf_ps)
        cash_leg.append({"fy": y, "dps": _r(dps_y, 4), "fcf_ps": _r(fcf_ps, 4), "v": _r(v, 4)})
    if all(x["v"] is not None for x in cash_leg) and cash_leg:
        d1_cash = sum(x["v"] for x in cash_leg) / len(cash_leg)
        d1_cash_src = "近 3 年 min(DPS, 每股 FCF) 均值"
    elif expansion_last3:
        d1_cash = None
        d1_cash_src = "近 3 年含扩张期（FY%s）且维护性资本开支未拆开 → 按 13.1 D₁_现金 未取得" % "、".join(str(y) for y in expansion_last3)
    else:
        d1_cash = None
        d1_cash_src = "近 3 年 FCF 数据不足"
    d1_base = min(x for x in (d1_profit, d1_cash) if x is not None) if (d1_profit is not None or d1_cash is not None) else None
    d1_base_gross = min(x for x in (d1_profit_gross, d1_cash) if x is not None) if (d1_profit_gross is not None or d1_cash is not None) else None
    d1_min_src = ""
    if d1_profit is not None and d1_cash is not None:
        d1_min_src = "D₁ = min(利润 %.4f, 现金 %.4f) = %.4f" % (d1_profit, d1_cash, d1_base)
    # g = min(常规股息增速, max(留存率×ROE,0), 场景上限 3%)；三问任一失败 g=0
    payout_for_ret = payout_ded_fy
    retention = (1.0 - payout_for_ret) if payout_for_ret is not None else None
    roe_fy = annual[FY]["roe"] / 100.0 if annual[FY]["roe"] is not None else None
    g_div = dps_5y_cagr
    g_roe = (retention * roe_fy) if (retention is not None and roe_fy is not None) else None
    g = None
    g_parts = {}
    if g_div is not None and g_roe is not None:
        g = min(g_div, max(g_roe, 0.0), META["g_cap"])
        g_parts = {"div_growth": _r(g_div * 100, 2), "retention_roe": _r(g_roe * 100, 2),
                   "cap": META["g_cap"] * 100}
    price_fail = False
    demand_fail = False
    channel_fail = False
    sanwen = {"price": price_fail, "demand": demand_fail, "channel": channel_fail}

    # r
    r_cands = None
    r = None
    r_src = ""
    if y10 is not None:
        c1 = y10 * 2.0
        c2 = y10 + META["risk_premium"] * 100.0
        c3 = META["r_floor"] * 100.0
        r_cands = {"bond_x2": _r(c1, 2), "bond_plus_prem": _r(c2, 2), "floor": _r(c3, 2)}
        r = max(c1, c2, c3)
        r_src = "10Y×2" if r == c1 else ("10Y+4.5%" if r == c2 else "6.5% 下限")
    model_b = {"valid": False}
    if d1_base is not None and d1_base <= 0:
        model_b = {"valid": False, "reason": "D₁ 平均结果为 0，模型 B 作废"}
    elif d1_base is not None and r is not None and g is not None:
        d1 = d1_base * (1.0 + g)
        rg = r - g * 100.0
        if rg >= 1.5:
            b_price = d1 / (rg / 100.0)
            d1_gross = (d1_base_gross * (1.0 + g)) if d1_base_gross is not None else None
            b_price_gross = (d1_gross / (rg / 100.0)) if d1_gross is not None else b_price
            model_b = {
                "valid": True, "d1_profit": _r(d1_profit, 4), "d1_profit_gross": _r(d1_profit_gross, 4) if d1_profit_gross is not None else None,
                "d1_cash": _r(d1_cash, 4) if d1_cash is not None else None,
                "d1_base": _r(d1_base, 4), "d1": _r(d1, 4), "g": _r(g * 100, 2), "r": _r(r, 2), "r_minus_g": _r(rg, 2),
                "price": _r(min(b_price, b_price_gross), 2), "price_restored": _r(b_price, 2), "price_gross": _r(b_price_gross, 2),
                "r_cands": r_cands, "r_src": r_src,
                "d1_profit_src": d1_profit_src, "d1_min_src": d1_min_src,
                "cash_leg": cash_leg, "g_parts": g_parts,
                "formula": "内在价值 B = D₁ / (r − g)，D₁ = min(D₁_利润, D₁_现金) × (1 + g)（还原价与含补贴价取低）",
                "detail": "D₁ = %.4f × %.3f = %.4f；r = %.2f%%（%s），g = %.2f%%，r−g = %.2f%% → 还原价 ¥%.2f%s"
                          % (d1_base, 1 + g, d1, r, r_src, g * 100, rg, b_price,
                             ("（含补贴价 ¥%.2f → 取低 ¥%.2f）" % (b_price_gross, min(b_price, b_price_gross)))
                             if abs(b_price_gross - b_price) > 0.005 else ""),
            }
        else:
            model_b = {"valid": False, "reason": "r − g < 1.5pp，模型 B 作废", "d1_base": _r(d1_base, 4),
                       "g": _r(g * 100, 2), "r": _r(r, 2), "r_minus_g": _r(rg, 2)}
    else:
        model_b = {"valid": False, "reason": "D₁ 或 r 或 g 数据不足"}

    # 可建仓价（13.9 第四步：含补贴价与还原价取低；两个模型、同一锚下各自算含补贴/还原两价）
    cands = []
    if model_a.get("valid") and model_a.get("price") is not None:
        cands.append(("模型 A · 还原价", model_a["price"]))
        if model_a.get("price_gross") is not None and abs(model_a["price_gross"] - model_a["price"]) > 0.004:
            cands.append(("模型 A · 含补贴价", model_a["price_gross"]))
    if model_b.get("valid") and model_b.get("price") is not None:
        cands.append(("模型 B · 还原价", model_b["price"]))
        if model_b.get("price_gross") is not None and abs(model_b["price_gross"] - model_b["price"]) > 0.004:
            cands.append(("模型 B · 含补贴价", model_b["price_gross"]))
    if cands:
        buy_price = min(v for _, v in cands)
        buy_src = [k for k, v in cands if v == buy_price][0]
    else:
        buy_price = None
        buy_src = None
    buy_price_alt = None          # B1 无高位开关/误入，不做另一口径对照
    gap_to_buy = ((price / buy_price - 1.0) * 100.0) if buy_price else None
    buy_score = (14 if price <= buy_price * 0.8 else (10 if price <= buy_price else (4 if price <= buy_price * 1.15 else 0))) if buy_price else 0

    # ---------------- 6) 三问（0.3 #12）
    # 需求：品类总需求连续 2 年负增长 + 公司销量跌幅大于品类；行业液奶/乳制品需求序列未取得 → 按缺口不触发
    ind = {y: v for y, v in fetch.STATIC_DISCLOSURES.get("industry_beer_wan_kl", {}).get("values", {}).items() if y <= FY}
    ind_years = sorted(ind)
    r_yoy = {y: ind[y].get("yoy") for y in ind_years} if ind_years else {}
    ry = ind_years[-2:]
    demand_neg2 = bool(len(ry) == 2 and all(r_yoy.get(y) is not None and r_yoy[y] < 0 for y in ry))
    demand_fail = bool(demand_neg2 and len(v_years) >= 2 and all(
        v_growth.get(y, 0) < (r_yoy.get(y) or 0) / 100.0 for y in v_years[-2:]))
    # 价格失败：同一主力产品同规格提价 + 销量连续 2 年下滑；B1 不另设吨价门槛
    price_hits = ann_hits(["提价", "涨价"], 24)
    vol_down2_all = bool(len(v_years) >= 2 and all(v_growth.get(y, 0) < 0 for y in v_years[-2:]))
    price_fail = bool(price_hits and vol_down2_all)
    # 渠道透支：合同负债连续 2 年下降 + 应收周转天数连续 2 年上升 + 经销占比未下降
    clab_years = [annual[y]["clab"] for y in last5 if annual[y]["clab"] is not None]
    clab_down2 = len(clab_years) >= 3 and clab_years[-1] < clab_years[-2] < clab_years[-3]
    ar_days = [annual[y]["ar_days"] for y in last5 if annual[y]["ar_days"] is not None]
    ar_up2 = len(ar_days) >= 3 and ar_days[-1] > ar_days[-2] > ar_days[-3]
    dealer_ratio_known = False
    channel_fail = bool(clab_down2 and ar_up2 and dealer_ratio_known)
    sanwen = {"price": price_fail, "demand": demand_fail, "channel": channel_fail}
    sanwen_n = sum(1 for v in sanwen.values() if v)

    # 回填 g=0（三问任一失败）
    if sanwen_n > 0:
        g = 0.0
        if d1_base is not None and d1_base > 0 and r is not None:
            d1 = d1_base
            rg = r
            if rg >= 1.5:
                b_price = d1 / (rg / 100.0)
                b_price_gross = (d1_base_gross / (rg / 100.0)) if d1_base_gross is not None else b_price
                model_b.update({"valid": True, "g": 0.0, "d1": _r(d1, 4), "r_minus_g": _r(rg, 2),
                                "price": _r(min(b_price, b_price_gross), 2),
                                "price_restored": _r(b_price, 2), "price_gross": _r(b_price_gross, 2),
                                "detail": "三问失败 → g=0；D₁ = %.4f；r = %.2f%% → ¥%.2f" % (d1, r, b_price)})
                cands = []
                if model_a.get("valid") and model_a.get("price") is not None:
                    cands.append(("模型 A · 还原价", model_a["price"]))
                    if model_a.get("price_gross") is not None and abs(model_a["price_gross"] - model_a["price"]) > 0.004:
                        cands.append(("模型 A · 含补贴价", model_a["price_gross"]))
                cands.append(("模型 B · 还原价", model_b["price"]))
                if model_b.get("price_gross") is not None and abs(model_b["price_gross"] - model_b["price"]) > 0.004:
                    cands.append(("模型 B · 含补贴价", model_b["price_gross"]))
                buy_price = min(v for _, v in cands)
                buy_src = [k for k, v in cands if v == buy_price][0]
                gap_to_buy = (price / buy_price - 1.0) * 100.0
                buy_score = 14 if price <= buy_price * 0.8 else (10 if price <= buy_price else (4 if price <= buy_price * 1.15 else 0))

    # ---------------- 7) 1.1 高派息豁免（6 条）
    one_one = []
    # 1) 近 5 年每年 FCF 覆盖 >1
    cov5 = [_div(annual[y]["fcf"], annual[y]["div_total"]) if annual[y]["fcf"] is not None and annual[y]["div_total"] else None for y in last5]
    one_one.append({"k": "1", "name": "校验口径 FCF 覆盖分红，近 5 年每年 >1",
                    "value": "、".join(("%.2f" % c) if c is not None else "缺口" for c in cov5)
                    + ("；扩张期 FY%s 维护性资本开支未拆开 → 校验口径不可用" % "、".join(str(y) for y in expansion_years) if expansion_years else ""),
                    "pass": (not expansion_years) and all(c is not None and c > 1 for c in cov5),
                    "detail": "近 5 年（FY%d–FY%d）FCF / 现金分红；校验口径 = OCF − 购建长期资产（非扩张期，与严格口径一致）%s" % (
                        last5[0], last5[-1], "；扩张期按 13.1：维护性支出未取得时 1.1 不成立，严格口径仅作参考" if expansion_years else "")})
    # 2) 有息负债率（不含租赁）5 年上升幅度 <3pp
    ir0 = annual[last5[0]]["int_ratio_ex_lease"] * 100 if annual[last5[0]]["int_ratio_ex_lease"] is not None else None
    ir1 = annual[last5[-1]]["int_ratio_ex_lease"] * 100 if annual[last5[-1]]["int_ratio_ex_lease"] is not None else None
    ir_chg = (ir1 - ir0) if (ir0 is not None and ir1 is not None) else None
    one_one.append({"k": "2", "name": "有息负债率近 5 年上升幅度 <3 个百分点",
                    "value": "%.2f%% → %.2f%%（%+.2fpp）" % (ir0, ir1, ir_chg) if ir_chg is not None else "缺口",
                    "pass": bool(ir_chg is not None and ir_chg < 3.0),
                    "detail": "合并口径借款与债券（短借+长借+应付债券+一年内到期非流动负债；不含租赁负债）÷ 总资产"})
    # 3) 举债分红
    debt_new = annual[FY]["int_ex_lease"] - annual[FY - 1]["int_ex_lease"] if FY - 1 in annual else None
    _fin_raw = ann_hits(["定增", "向特定对象发行", "可转债", "配股", "公司债", "中期票据", "短期融资券", "超短期融资券"], 36)
    # 兑付/偿还属于偿债而非举债；募集资金用途（补流 vs 借新还旧）公告未单列，命中发行类按保守口径
    fin_hits = [a for a in _fin_raw if not any(w in (a.get("t") or "") for w in ("兑付", "偿还", "到期"))]
    one_one.append({"k": "3", "name": "不存在举债分红",
                    "value": "当年新增有息负债净额 %s 当年分红 %.2f 亿；近 36 个月定增/发债发行公告 %d 条（排除兑付/偿还 %d 条）" % (
                        ("%.1f 亿 <" % (debt_new / 1e8)) if debt_new is not None else "缺口；",
                        (annual[FY]["div_total"] or 0) / 1e8, len(fin_hits), len(_fin_raw) - len(fin_hits)),
                    "pass": bool(debt_new is not None and annual[FY]["div_total"] is not None
                                 and debt_new < annual[FY]["div_total"] and not fin_hits),
                    "detail": "分红当年新增有息负债净额 < 当年分红，且公告库（窗口 %s）未见分红同时大额定增/发债发行；募集资金用途（补流/借新还旧）未单列，命中发行类按保守口径" % ann_span})
    # 4) 大股东质押与资金需求：伊利无控股股东/实控人，按持股 ≥5% 主要股东质押率与担保替代信号核对
    gv_stat = fetch.STATIC_DISCLOSURES.get("guarantee_yi", {}).get("values", {})
    guar_year = FY if FY in gv_stat else (max((k for k in gv_stat if k <= FY), default=None))
    guar = float(gv_stat[guar_year]) if (guar_year is not None and gv_stat.get(guar_year) is not None) else None
    guar_fallback = (guar_year is not None and guar_year != FY)
    guar_ratio = _pct(guar, annual[FY]["eq"] / 1e8) if (guar is not None and annual[FY]["eq"]) else None
    gt_stat = fetch.STATIC_DISCLOSURES.get("guarantee_total_ratio_pct", {}).get("values", {})
    gt_year = FY if FY in gt_stat else (max((k for k in gt_stat if k <= FY), default=None))
    guar_total_pct = float(gt_stat[gt_year]) if gt_year is not None else None
    pl_stat = fetch.STATIC_DISCLOSURES.get("pledge_ratio_pct", {}).get("values", {})
    pl_year = FY if FY in pl_stat else (max((k for k in pl_stat if k <= FY), default=None))
    pledge_pct = float(pl_stat[pl_year]) if pl_year is not None else None
    ch_stat = fetch.STATIC_DISCLOSURES.get("chairman_pledge_pct", {}).get("values", {})
    ch_year = FY if FY in ch_stat else (max((k for k in ch_stat if k <= FY), default=None))
    chairman_pledge_pct = float(ch_stat[ch_year]) if ch_year is not None else None
    other_rec_ratio = _pct(annual[FY]["other_rec"] / 1e8, annual[FY]["ca"] / 1e8) if annual[FY]["ca"] else None
    pledge_hits = ann_hits(["质押", "平仓"], 24)
    reduce_hits = ann_hits(["减持"], 24)
    inquiry_hits = ann_hits(["问询"], 12)
    warn_hits = ann_hits(["警示函", "监管函"], 12)
    probe_hits = ann_hits(["立案", "调查", "行政处罚", "重大违规", "处罚"], 12)
    credit_hits = ann_hits(["失信", "限制高消费", "限高", "被执行人"], 24)
    recall_hits = ann_hits(["召回", "食品安全", "停产整改", "质量事故", "不合格"], 36)
    _payout_fy = annual[FY]["payout_ded"]
    payout_above_hi = bool(_payout_fy is not None and _payout_fy > META["payout_hi"] * 100)
    _audit_ok3 = all("标准无保留" in (((bs.get(f"{y}-12-31") or {}).get("OPINION_TYPE")) or "") for y in last3)
    _audit_txt3 = "；".join("FY%d %s" % (y, ((bs.get(f"{y}-12-31") or {}).get("OPINION_TYPE") or "缺口")) for y in last3)
    _b4_ok = bool(pledge_pct is not None and pledge_pct < 50
                  and (guar_total_pct is None or guar_total_pct < 15)
                  and (other_rec_ratio is None or other_rec_ratio < 10))
    one_one.append({"k": "4", "name": "控股股东没有迫切现金需求（无控股股东/实控人，按主要股东替代信号核对）",
                    "value": "持股 ≥5%% 主要股东最高质押率 %s%%；担保总额/净资产 %s%%；其他应收/流动资产 %.2f%%" % (
                        ("%.2f" % pledge_pct) if pledge_pct is not None else "缺口",
                        ("%.2f" % guar_total_pct) if guar_total_pct is not None else "缺口", other_rec_ratio or 0),
                    "pass": _b4_ok,
                    "detail": "年报确认公司无控股股东、无实际控制人；按持股 ≥5%% 主要股东替代信号核对，质押率 %s%% <50%%、担保总额(A+B)/净资产 %s%% <15%%、其他应收/流动资产 %.2f%% <10%%；董事长潘刚（最大自然人股东，持股 <5%%）质押率 %s 单列风险提示" % (
                        ("%.2f" % pledge_pct) if pledge_pct is not None else "缺口",
                        ("%.2f" % guar_total_pct) if guar_total_pct is not None else "缺口",
                        other_rec_ratio or 0,
                        ("%.2f%%" % chairman_pledge_pct) if chairman_pledge_pct is not None else "缺口")})
    # 0.2-1 / 0.2-7 / 0.2-8 / 0.2-9 / 0.2-10 与 0.1 G1–G3 的判定提前计算，
    # 保证 checks 展示的 hit 与 terminated 执行完全一致（命中即终止/不打分，不留「展示命中但未执行」）
    p1y = None
    if kl:
        _d1y = (_dt.date.fromisoformat(price_date) - _dt.timedelta(days=365)).isoformat()
        _past = [r for r in kl if r[0] <= _d1y]
        if _past:
            p1y = (price / _past[-1][1] - 1) * 100
    term_02_1 = bool((p1y is not None and p1y < -30)
                     and ((sustain_yield or 0) > 8 or (ttm.get("ded_yoy") or 0) < -20))
    guar_term = bool(guar_ratio is not None and guar_ratio > 30)
    audit_term = bool(not _audit_ok3)
    probe_term = bool(probe_hits)
    credit_term = bool(credit_hits)
    # G1① 代工/贴牌：公司自主品牌，不适用；② 纯养殖或大宗农产品贸易 >50%：不适用；③ 单一客户 >50%
    # 年报前五大客户合计 <50% 时单一客户必 <50%；数据缺口不自动触发
    g1_customer = bool(top5_pct is not None and top5_pct > 50)
    g2_no_profit = bool(annual[FY]["ded"] is not None and annual[FY]["ded"] <= 0)
    _g3_cont, _g3_y = 0, DIV_FY
    while _g3_y in dps_full_by_fy and dps_full_by_fy[_g3_y] is not None:
        _g3_cont += 1
        _g3_y -= 1
    g3_short = bool((FY - 1993) < 3 or _g3_cont < 5)
    term_extra = []
    # 5) 经营性负债增加额合计 ≤ 近 5 年现金分红合计 30%
    opl_inc = 0.0
    op_prev = None
    for y in range(last5[0] - 1, last5[-1] + 1):
        if y not in annual:
            continue
        val = (annual[y]["ap"] or 0) + (annual[y]["npay"] or 0)
        if op_prev is not None and val > op_prev:
            opl_inc += (val - op_prev)
        op_prev = val
    div5_sum = sum(annual[y]["div_total"] for y in last5 if annual[y]["div_total"] is not None)
    one_one.append({"k": "5", "name": "近 5 年经营性负债增加额合计 ≤ 近 5 年现金分红合计的 30%",
                    "value": "%.1f 亿 vs 上限 %.1f 亿（分红合计 %.1f 亿 × 30%%）" % (opl_inc / 1e8, div5_sum * 0.3 / 1e8, div5_sum / 1e8),
                    "pass": bool(opl_inc <= div5_sum * 0.3),
                    "detail": "经营性负债 = 应付票据 + 应付账款（保证金未单列，缺口）；只统计增加年，减少不计；不含合同负债"})
    # 6) 境外利润/收入占比 >30% 时才要求母公司货币资金 ≥ 最近年度分红；占比 ≤30% 本条满足
    overseas_ratio = None
    for r in mainop:
        if r["date"] == f"{FY}-12-31" and r["type"] == "3" and ("海外" in r["name"] or "国外" in r["name"] or "境外" in r["name"]):
            overseas_ratio = r["ratio"]
            break
    parent_cash = fetch.STATIC_DISCLOSURES.get("parent_cash_yi", {}).get("values", {}).get(FY)
    pc_txt = ("%.2f 亿" % parent_cash) if parent_cash is not None else "不适用"
    ov_asset_pct = _stat_fy("overseas_asset_ratio_pct", FY, allow_prev=True)
    ov_no_large = bool(overseas_ratio is None and ov_asset_pct is not None and ov_asset_pct <= 30)
    ov_low = bool((overseas_ratio is not None and overseas_ratio <= 0.30) or ov_no_large)
    ov_pass = bool(ov_low or (parent_cash is not None and annual[FY]["div_total"] is not None
                              and parent_cash >= annual[FY]["div_total"] / 1e8 and overseas_ratio is not None))
    ov_txt = ("%.1f%%" % (overseas_ratio * 100)) if overseas_ratio is not None else (
        "未单列（境外资产 %.2f%%）" % ov_asset_pct if ov_asset_pct is not None else "未单列（缺口）")
    one_one.append({"k": "6", "name": "境外利润/收入占比 >30% 时，母公司货币资金 ≥ 最近年度分红",
                    "value": "境外收入占比 %s（%s）；最近年度分红 %.2f 亿" % (
                        ov_txt,
                        "≤30%，本条满足" if ov_low else (">30%，需母公司现金 ≥ 分红" if overseas_ratio is not None else "未单列，按缺口保守不成立"),
                        (annual[FY]["div_total"] or 0) / 1e8),
                    "pass": ov_pass,
                    "detail": (("年报按地区披露收入（华北/华南/华中/华东/其他），未单列境外收入；境外资产占 %.2f%% ≤30%%，经营描述未见大额海外业务 → 本条满足；母公司现金无需列示" % ov_asset_pct)
                               if ov_no_large else
                               ("年报按地区披露收入，未单列境外收入占比 → 按缺口保守判定本条不成立；母公司现金未列示"
                                if overseas_ratio is None else
                                "年报按地区披露收入，境外收入占比 %.1f%%（%s30%%）→ 本条%s；母公司现金 %s" % (
                                    overseas_ratio * 100, "≤" if ov_low else ">", "满足" if ov_pass else "不成立", pc_txt)))})
    one_one_all = all(x["pass"] for x in one_one)
    # 0.2-4：持股 ≥5% 主要股东质押率 >50% 且派息率高于上限、1.1 不成立 → 终止；
    # 平仓缓冲（质押时股价×质押率×警戒线）未披露，按缺口单列，不凭空估算
    pledge_term = bool(pledge_pct is not None and pledge_pct > 50 and payout_above_hi and not one_one_all)
    if pledge_term:
        term_extra.append("0.2-4 主要股东质押率 %.1f%% >50%% + 派息率高于上限且 1.1 不成立" % pledge_pct)
    if term_02_1:
        _c21 = ("可持续股息率 %.2f%% >8%%" % sustain_yield) if (sustain_yield or 0) > 8 else (
            "TTM 扣非同比 %+.1f%% <-20%%" % (ttm.get("ded_yoy") or 0))
        term_extra.append("0.2-1 被动高股息（近 1 年跌幅 %+.1f%% >30%%，且%s）" % (p1y or 0, _c21))
    if guar_term:
        term_extra.append("0.2-7 对外担保余额 / 归母净资产 %.1f%% >30%%" % guar_ratio)
    if audit_term:
        term_extra.append("0.2-8 近 3 年审计意见非标准（%s）" % _audit_txt3)
    if probe_term:
        term_extra.append("0.2-9 近 12 个月立案/重大处罚公告 %d 条（需人工核对原文）" % len(probe_hits))
    if credit_term:
        term_extra.append("0.2-10 失信/限高公告 %d 条（需人工核对原文）" % len(credit_hits))
    if g1_customer:
        term_extra.append("G1 适用性：前五大客户合计 %.2f%% >50%%（同一控制人合并后单一客户 >50%%）" % top5_pct)
    if g2_no_profit:
        term_extra.append("G2 盈利存在性：FY%d 扣非归母净利 %.2f 亿 ≤0" % (FY, (annual[FY]["ded"] or 0) / 1e8))
    if g3_short:
        term_extra.append("G3 历史长度：上市 %d 年、截至 FY%d 连续常规分红 %d 年（上市不足 3 年或连续分红不足 5 年）" % (
            FY - 1993, DIV_FY, _g3_cont))

    # ---------------- 8) 得分（10.0 给分表）
    items = []

    def add(g, key, label, weight, earned, status, read, rule):
        items.append({"g": g, "key": key, "label": label, "w": weight, "e": earned,
                      "st": status, "read": read, "rule": rule})

    # 维度一 股息与分红质量（20）
    # 1) 可持续股息率 6
    t_low = 3.0
    t_mid = max(y10 * 2.0 if y10 is not None else 0, 4.0)
    t_high = max(y10 * 2.5 if y10 is not None else 0, 5.0)
    sy = sustain_yield
    if sy is None:
        e, st = 0, "gap"
    elif sy < t_low:
        e, st = 0, "fail"
    elif sy < t_mid:
        e, st = 2, "warn"
    elif sy < t_high:
        e, st = 4, "ok"
    else:
        e, st = 6, "ok"
    add("股息与分红质量", "yield", "可持续股息率", 6, e, st,
        "FY%d 常规 DPS %.4f 元 ÷ 现价 %.2f 元 = %.2f%%；门槛 3%% / %.1f%%（max(10Y×2,4%%)）/ %.1f%%（max(10Y×2.5,5%%)）"
        % (FY, DPS, price, sy or 0, t_mid, t_high),
        "<3% 为 0；≥3% 但低于 max(10Y×2,4%) 为 2；达到该线但低于 max(10Y×2.5,5%) 为 4；达到 max(10Y×2.5,5%) 为 6")
    # 2) 派息率 4
    payout_ded_pct = annual[FY]["payout_ded"]
    if payout_ded_pct is None:
        e, st = 0, "gap"
        rtxt = "派息率缺口"
    elif (META["payout_lo"] * 100 <= payout_ded_pct <= META["payout_hi"] * 100) or (one_one_all and (annual[FY]["ded"] or 0) > 0):
        e, st = 4, "ok"
        rtxt = ("扣非派息率 %.1f%% 落在成熟期区间 30%%–70%%（归母口径 %.1f%%）" % (payout_ded_pct, annual[FY]["payout_np"] or 0)) if (
            META["payout_lo"] * 100 <= payout_ded_pct <= META["payout_hi"] * 100) else (
            "扣非派息率 %.1f%% 高于上限，但 1.1 六条全部成立 → 4 分（归母口径 %.1f%%）" % (
                payout_ded_pct, annual[FY]["payout_np"] or 0))
    elif payout_ded_pct >= 15 and not (payout_ded_pct > 100 and not one_one_all):
        e, st = 2, "warn"
        rtxt = "扣非派息率 %.1f%% 高于上限或低于 30%%，但 ≥15%%" % payout_ded_pct
    else:
        e, st = 0, "fail"
        rtxt = "扣非派息率 %.1f%%：<15%% 或 >100%% 且豁免不成立" % payout_ded_pct
    add("股息与分红质量", "payout", "派息率（扣非口径）", 4, e, st,
        rtxt, "落在 14.1 区间内或 1.1 六条全部成立：4；高于上限或低于 30% 但 ≥15%：2；<15% 或 >100% 且豁免不成立：0")
    # 3) 连续现金分红 4
    _cont_n, _cy = 0, FY
    while _cy in dps_full_by_fy and dps_full_by_fy[_cy] is not None:
        _cont_n += 1
        _cy -= 1
    if gaps_10y_eval and not g3_short and 5 <= _cont_n < 10:
        e, st = 2, "warn"
        rtxt = "已通过 G3、连续分红 %d 年（FY%d–FY%d）不满 10 年，近 10 年断档 %s → 按 10.0 最高 2 分" % (
            _cont_n, _cy + 1, FY, "、".join(str(y) for y in gaps_10y_eval))
    elif gaps_10y_eval:
        e, st = 0, "fail"
        rtxt = "近 10 年有断档年份：%s（连续分红 %d 年）" % ("、".join(str(y) for y in gaps_10y_eval), _cont_n)
    elif drops_10y:
        e, st = 2, "warn"
        rtxt = "近 10 年连续分红，但单年常规股息下降超过 30%%：%s" % "、".join("FY%d(%s%%)" % (x["fy"], x["chg"]) for x in drops_10y)
    else:
        e, st = 4, "ok"
        rtxt = "连续分红 ≥10 年（FY%d–FY%d 无断档），单年常规股息未出现 >30%% 下降%s" % (
            ten_years[0], ten_years[-1], "；FY%d 分红未录入沿用估算、不计断档" % FY if dps_est else "")
    add("股息与分红质量", "streak", "连续现金分红 ≥10 年", 4, e, st,
        rtxt, "无断档且单年常规股息未降超 30%：4；有过该幅度下降：2；有断档：0；已通过 G3 且连续分红满 5 年不满 10 年：最高 2")
    # 4) 股息增速 vs 通胀 3
    if dps_5y_cagr is not None and cpi_5y_comp is not None:
        if dps_5y_cagr * 100 > cpi_5y_comp:
            e, st = 3, "ok"
        elif dps_3y_cagr is not None and dps_3y_cagr > 0:
            e, st = 1, "warn"
        else:
            e, st = 0, "fail"
        rtxt = "近 5 个年度（FY%d–FY%d）常规 DPS 复合增速 %.1f%% vs 同一 5 年 CPI 复合增速 %.2f%%（近 3 个年度 DPS 复合 %.1f%%）" % (FY - 4, FY, dps_5y_cagr * 100, cpi_5y_comp, (dps_3y_cagr or 0) * 100)
    else:
        e, st, rtxt = 0, "gap", "股息增速或 CPI 缺口"
    add("股息与分红质量", "div_growth", "股息增速相对通胀", 3, e, st,
        rtxt, "近 5 年常规股息复合增速 > 同一 5 年 CPI 复合增速：3；近 3 年为正、近 5 年为负：1；近 3 年仍为负：0")
    # 5) 持有路径 3
    if vol_1y is None:
        e, st = 0, "gap"
        rtxt = "波动率缺口"
    elif vol_1y > 0.40:
        e, st = 0, "fail"
        rtxt = "近 1 年年化波动 %.1f%% >40%%" % (vol_1y * 100)
    elif drawdown is not None and drawdown < -30:
        e, st = 1, "warn"
        rtxt = "回撤 %.1f%%（自高点 %.2f）超过 30%%，波动 %.1f%% ≤40%%" % (drawdown, high_1y or 0, vol_1y * 100)
    elif vol_1y <= 0.35 and (drawdown is None or drawdown >= -30):
        e, st = 3, "ok"
        rtxt = "近 1 年年化波动 %.1f%% ≤35%%，自 1 年高点 %.2f 回撤 %.1f%%（≤30%%）" % (vol_1y * 100, high_1y or 0, drawdown or 0)
    else:
        e, st = 2, "ok"
        rtxt = "波动 %.1f%% ≤40%%、回撤 %.1f%% ≤30%%" % (vol_1y * 100, drawdown or 0)
    add("股息与分红质量", "path", "持有路径（波动与回撤）", 3, e, st,
        rtxt, "按顺序取第一档：波动>40% 为 0；回撤>30% 且波动≤40% 为 1；波动≤40% 且回撤≤30% 为 2；波动≤35% 且回撤≤30% 为 3")

    # 维度二 分红可持续性压力测试（15）
    fcf_fy = annual[FY]["fcf"]
    ded_fy = annual[FY]["ded"]
    div_fy = annual[FY]["div_total"]
    p20cov = _div((fcf_fy - 0.20 * ded_fy) if fcf_fy is not None and ded_fy is not None else None, div_fy)
    p30cov = _div((fcf_fy - 0.30 * ded_fy) if fcf_fy is not None and ded_fy is not None else None, div_fy)
    e50_1 = _div((fcf_fy - 0.50 * ded_fy) if fcf_fy is not None and ded_fy is not None else None, div_fy)
    # 近 3 年覆盖
    fcf3 = sum(annual[y]["fcf"] for y in last3 if annual[y]["fcf"] is not None)
    div3 = sum(annual[y]["div_total"] for y in last3 if annual[y]["div_total"] is not None)
    y3_ratio = _div(fcf3, div3)
    if y3_ratio is None or not fcf3:
        e, st = 0, "gap"
    elif div3 / fcf3 > 1.0:
        e, st = 0, "fail"
    elif div3 / fcf3 >= 0.80:
        e, st = 3, "ok"
    else:
        e, st = 6, "ok"
    add("分红可持续性压力测试", "cover3", "近 3 年覆盖", 6, e, st,
        "近 3 年（FY%d–FY%d）FCF 合计 %.1f 亿 ÷ 现金分红合计 %.1f 亿 = %.0f%%（FCF/分红 %.2f）" % (last3[0], last3[-1], fcf3 / 1e8, div3 / 1e8, (div3 / fcf3 * 100) if fcf3 else 0, y3_ratio or 0),
        "分红总额/FCF 总额 <80%：6；80%–100%：3；未终止但分红合计超过 FCF 合计：0")
    if p30cov is not None and p30cov >= 1:
        e2, st2 = 5, "ok"
        r2 = "扣非下滑 30%%：FCF %.1f − 0.3×%.1f = %.1f 亿 ÷ 分红 %.1f = %.2f，仍覆盖" % (fcf_fy / 1e8, ded_fy / 1e8, (fcf_fy - 0.3 * ded_fy) / 1e8, div_fy / 1e8, p30cov)
    elif p20cov is not None and p20cov >= 1:
        e2, st2 = 2, "warn"
        r2 = "扣非下滑 20%% 可覆盖（%.2f），30%% 不可覆盖（%.2f）" % (p20cov, p30cov or 0)
    else:
        e2, st2 = 0, "fail"
        r2 = "扣非下滑 20%% 已不能覆盖（%.2f）" % (p20cov or 0)
    add("分红可持续性压力测试", "pressure", "常规压力", 5, e2, st2,
        r2, "扣非利润下滑 30% 仍覆盖：5；20% 能覆盖、30% 不能：2；20% 已不能：0")
    # 极端情景：两个情景均按利润下滑 50%
    # 极端情景：按规则两个相关情景均以「利润下滑 50%」测试（触发原因不同，幅度同为 50%）
    e3, st3 = (2, "ok") if (e50_1 is not None and e50_1 >= 1) else (0, "fail")
    add("分红可持续性压力测试", "extreme", "极端情景", 2, e3, st3,
        "按规则两个相关情景均以「利润下滑 50%%」测试（同幅度、两个触发原因）：①原奶价格大幅上涨、成本无法传导或行业价格战 → FCF %.1f − 0.5×%.1f = %.1f 亿 ÷ 分红 %.1f = %.2f；②食品安全事件导致召回与渠道去库存 → 同为 %.2f → %s"
        % ((fcf_fy or 0) / 1e8, (ded_fy or 0) / 1e8, ((fcf_fy - 0.5 * ded_fy) if fcf_fy and ded_fy else 0) / 1e8,
           (div_fy or 0) / 1e8, e50_1 or 0, e50_1 or 0, "覆盖" if (e50_1 or 0) >= 1 else "不覆盖"),
        "两个相关情景在利润下滑 50% 后仍覆盖：2；否则 0（规则对两个情景规定同一 50% 幅度，失败不终止、不降档）")
    # 历史节点 2：第二章 2.5 固定五个节点 2008/2015/2018/2020/2022（上市前不记分）；数据缺口单列、不计为断档
    node_years = sorted(y for y in (2008, 2015, 2018, 2020, 2022) if y <= FY)
    node_txt = []
    node_eval = []
    node_gap_years = []
    node_down = False
    node_drops = []
    for ny in node_years:
        d_ = dps_full_by_fy.get(ny)
        prev = dps_full_by_fy.get(ny - 1)
        if d_ is None:
            node_gap_years.append(ny)
            node_txt.append("FY%d 缺口" % ny)
            continue
        node_eval.append(ny)
        chg = (d_ / prev - 1) * 100 if prev else None
        node_txt.append("FY%d %.3f%s" % (ny, d_, ("(%+.1f%%)" % chg) if chg is not None else ""))
        if chg is not None and chg < 0:
            node_down = True
            node_drops.append("%d 年 %+.1f%%" % (ny, chg))
    if len(node_eval) < 3:
        e_n, st_n = 1, "warn"
        node_note = "可评估节点 %d 个 <3 → 最高 1 分" % len(node_eval)
    elif node_down:
        e_n, st_n = 1, "warn"
        node_note = "有下降无断档（下降：%s）→ 1 分" % "、".join(node_drops)
    else:
        e_n, st_n = 2, "ok"
        node_note = "节点均无下降 → 2 分"
    if node_gap_years:
        node_note += "；缺口节点 FY%s 未计入（单列缺口）" % "、".join(str(y) for y in node_gap_years)
    add("分红可持续性压力测试", "nodes", "历史节点", 2, e_n, st_n,
        "、".join(node_txt) + "（%s）" % node_note,
        "上市后 2008/2015/2018/2020/2022 五个节点可评估者均无断档、常规股息无下降：2；有下降无断档：1；可评估节点少于 3 个：最高 1；数据缺口单列不计断档")

    # 维度三 现金流与利润含金量（12）
    ocf_ni_5 = [annual[y]["ocf_ni"] for y in last5]
    if all(v is not None for v in ocf_ni_5):
        avg_ocf = sum(ocf_ni_5) / len(ocf_ni_5)
        if avg_ocf >= 1 and all(v >= 0.8 for v in ocf_ni_5):
            e, st = 4, "ok"
        elif avg_ocf >= 1:
            e, st = 2, "warn"
        else:
            e, st = 0, "fail"
        rtxt = "近 5 年 OCF/归母净利：" + "、".join("%.2f" % v for v in ocf_ni_5) + "，均值 %.2f" % avg_ocf
    else:
        e, st, rtxt = 0, "gap", "OCF/净利缺口"
    add("现金流与利润含金量", "ocf_ni", "经营现金流 / 净利润", 4, e, st,
        rtxt, "近 5 年平均 ≥1 且每年 ≥0.8：4；平均 ≥1：2；平均 <1：0")
    fcf5 = [annual[y]["fcf"] for y in last5]
    cov5_list = [(_div(annual[y]["fcf"], annual[y]["div_total"])) for y in last5]
    if all(v is not None and v > 0 for v in fcf5) and all(c is not None and c >= 1 for c in cov5_list):
        e, st = 4, "ok"
        rtxt = "近 5 年 FCF 均为正且每年覆盖分红（覆盖：" + "、".join("%.2f" % c for c in cov5_list) + "）"
    elif sum(v for v in fcf5 if v is not None) > 0 and div5_sum / sum(v for v in fcf5 if v is not None) <= 1:
        e, st = 2, "warn"
        rtxt = "近 5 年合计 FCF %.1f 亿覆盖分红 %.1f 亿，但存在单年未覆盖（覆盖：" % (
            sum(v for v in fcf5 if v is not None) / 1e8, div5_sum / 1e8) + "、".join(
            ("%.2f" % c) if c is not None else "缺口" for c in cov5_list) + "）"
    else:
        e, st, rtxt = 0, "fail", "近 5 年 FCF 未覆盖分红"
    add("现金流与利润含金量", "fcf", "校验口径 FCF", 4, e, st,
        rtxt, "近 5 年每年为正且每年覆盖分红：4；5 年合计为正且合计覆盖：2；否则 0")
    capex_ni = _div(annual[FY]["capex"], annual[FY]["np"]) if annual[FY]["capex"] is not None and annual[FY]["np"] else None
    e, st = (2, "ok") if (capex_ni is not None and capex_ni < 0.80) else (0, "fail")
    add("现金流与利润含金量", "capex", "资本开支", 2, e, st,
        "FY%d 购建长期资产 %.1f 亿 ÷ 归母净利 %.1f 亿 = %.0f%%（非扩张期：capex/折旧摊销 %.2f ≤2，无大额在建扩张）"
        % (FY, (annual[FY]["capex"] or 0) / 1e8, (annual[FY]["np"] or 0) / 1e8, (capex_ni or 0) * 100,
           (annual[FY]["capex"] / annual[FY]["dep"]) if annual[FY]["dep"] else 0),
        "非扩张期资本开支/净利润 <80%，或扩张期维护性资本开支/净利润 <80%：2；否则 0")
    cr_last2 = [annual.get(y, {}).get("cash_ratio") for y in [FY - 1, FY]]
    e, st = (2, "ok") if all(v is not None and v >= 1 for v in cr_last2) else (0, "fail")
    add("现金流与利润含金量", "cash_collect", "收现比", 2, e, st,
        "FY%d / FY%d 收现比 %.2f / %.2f（销售商品提供劳务收到的现金 ÷ 营业收入）"
        % (FY - 1, FY, cr_last2[0] or 0, cr_last2[1] or 0),
        "近 2 年收现比都 ≥1，且合同负债没有被写成分红能力：2；否则 0")

    # 维度四 盈利能力与稳定性（10）
    roe5 = [annual[y]["roe"] for y in last5]
    if all(v is not None and v >= 10 for v in roe5):
        e, st = 4, "ok"
    elif _median(roe5) is not None and _median(roe5) >= 10:
        e, st = 2, "warn"
    else:
        e, st = 0, "fail"
    add("盈利能力与稳定性", "roe", "加权 ROE", 4, e, st,
        "近 5 年加权 ROE：" + "、".join(("%.2f%%" % v) if v is not None else "缺口" for v in roe5)
        + ("（均 ≥10%）" if all(v is not None and v >= 10 for v in roe5)
           else ("（中位数 %.2f%%）" % (_median(roe5) or 0))),
        "近 5 年每年 ≥10%：4；中位数 ≥10%：2；中位数 <10%：0")
    ded_ratio5 = [annual[y]["ded_ratio"] for y in last5]
    if all(v is not None and v >= 80 for v in ded_ratio5):
        e, st = 3, "ok"
    elif _median(ded_ratio5) is not None and _median(ded_ratio5) >= 80:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("盈利能力与稳定性", "ded_share", "扣非占比", 3, e, st,
        "近 5 年扣非/归母：" + "、".join("%.1f%%" % v for v in ded_ratio5 if v is not None)
        + ("（均 ≥80%）" if all(v is not None and v >= 80 for v in ded_ratio5)
           else (("（中位数 %.1f%% ≥80%%，%d 年低于 80%%）" % (_median(ded_ratio5) or 0,
                                                          sum(1 for v in ded_ratio5 if v is not None and v < 80)))
                 if (_median(ded_ratio5) or 0) >= 80 else
                 ("（中位数 %.1f%% <80%%）" % (_median(ded_ratio5) or 0)))),
        "近 5 年每年 ≥80%：3；中位数 ≥80%：1；否则 0")
    ded5 = [annual[y]["ded"] for y in last5]
    vol_coef = (_std(ded5) / _mean(ded5)) if _std(ded5) is not None and _mean(ded5) else None
    gaps5 = [annual[y]["gross_sale_gap"] for y in last5]
    gap_range = (max(gaps5) - min(gaps5)) if all(v is not None for v in gaps5) else None
    sale_up3 = all(annual[y]["sale_exp_ratio"] is not None for y in last5) and \
        annual[last5[-1]]["sale_exp_ratio"] > annual[last5[-2]]["sale_exp_ratio"] > annual[last5[-3]]["sale_exp_ratio"]
    if vol_coef is not None and vol_coef > 0.3 and not pulse_trig:
        e, st = 0, "fail"
        rtxt = "盈利波动系数 %.2f >0.3 且未使用中周期口径" % vol_coef
    elif sale_up3 or cost_pulse:
        e, st = 1, "warn"
        rtxt = ("毛利率改善来自成本端（液体乳分部毛利率 %+.1fpp、单位成本 %+.1f%%、吨价 %+.1f%%；B1 按原奶成本红利核对盈利脉冲）→ 1 分" % (
            gm_up_pp or 0, (unit_cost_yoy or 0) * 100, (asp_yoy or 0) * 100)) if cost_pulse else "销售费用率连续 3 年上升"
    elif gap_range is not None and gap_range < 5:
        e, st = 3, "ok"
        rtxt = "毛销差近 5 年极差 %.1f 个百分点（<5pp）；盈利波动系数 %.2f；销售费用率未连续 3 年上升" % (gap_range, vol_coef or 0)
    else:
        e, st = 2, "ok"
        rtxt = "毛销差极差 %.1fpp ≥5pp、费用率未连续 3 年上升" % (gap_range or 0)
    add("盈利能力与稳定性", "stability", "稳定性", 3, e, st,
        rtxt + "；毛销差：" + "、".join("%.2f" % v for v in gaps5 if v is not None),
        "按顺序取第一档：①波动>0.3 且未用规定中周期 →0；②销售费用率连续 3 年上升或毛利率改善只来自原材料 →1；③毛销差近 5 年极差<5pp →3；④其余 →2")

    # 维度五 成长性（6）
    share_fy = (vol.get(FY) / ind[FY]["v"]) if (vol.get(FY) and ind.get(FY, {}).get("v")) else None
    share_then = (vol.get(FY - 4) / ind[FY - 4]["v"]) if (vol.get(FY - 4) and ind.get(FY - 4, {}).get("v")) else None
    share_kept = bool(share_fy is not None and share_then is not None and share_fy >= share_then - 0.01)
    if v_cagr5 is None or price_fail or demand_fail:
        e, st = 0, ("gap" if v_cagr5 is None else "fail")
        rtxt = "主指标量 CAGR 缺口" if v_cagr5 is None else "量或价格/需求失败"
    elif v_cagr5 >= 0:
        e, st = 2, "ok"
        rtxt = "液体乳销量 %d 年 %.1f 万吨 → %d 年 %.1f 万吨，4 年 CAGR %.2f%%（0%%–8%% 区间）" % (
            FY - 4, vol[FY - 4], FY, vol[FY], v_cagr5 * 100)
    elif share_kept:
        e, st = 1, "warn"
        rtxt = "液体乳销量 %d 年 %.1f 万吨 → %d 年 %.1f 万吨，4 年 CAGR %.2f%% 为负；份额 %.1f%% → %.1f%% 未丢失 + 吨价/结构升级 → 按 1 分核对" % (
            FY - 4, vol[FY - 4], FY, vol[FY], v_cagr5 * 100, (share_then or 0) * 100, (share_fy or 0) * 100)
    else:
        e, st = 0, "fail"
        rtxt = ("液体乳销量 %d 年 %.1f 万吨 → %d 年 %.1f 万吨，4 年 CAGR %.2f%% 为负；份额下降（%.1f%%→%.1f%%）" % (
            FY - 4, vol[FY - 4], FY, vol[FY], v_cagr5 * 100, (share_then or 0) * 100, (share_fy or 0) * 100)
            if (share_then is not None and share_fy is not None) else
            "液体乳销量 %d 年 %.1f 万吨 → %d 年 %.1f 万吨，4 年 CAGR %.2f%% 为负；行业液奶需求序列未取得，份额是否守住无法核实 → 保守 0 分" % (
                FY - 4, vol[FY - 4], FY, vol[FY], v_cagr5 * 100))
    add("成长性", "main_growth", "主业增长", 2, e, st,
        rtxt, "主指标量 CAGR 在 0%–8%，或高于 8%：2；量为负但结构升级且份额未丢：1；价格/需求失败或量未取得：0")

    ded_np_5y_cagr = _cagr(annual.get(FY - 4, {}).get("ded"), annual[FY]["ded"], 4)
    cond_a = (v_cagr5 is not None and v_cagr5 >= 0)
    cond_b = (dps_5y_cagr is not None and ded_np_5y_cagr is not None and dps_5y_cagr >= 0.5 * ded_np_5y_cagr)
    cond_c = bool(payout_ded_pct is not None and (
        META["payout_lo"] * 100 <= payout_ded_pct <= META["payout_hi"] * 100 or one_one_all))
    # 口径：量为非负 → 三项全满足 2；只满足部分（1–2 项）1；0 项 0。量为负 → 最高 1，需常规股息增速 ≥0 且派息率合格
    if not cond_a:
        if dps_5y_cagr is not None and dps_5y_cagr >= 0 and cond_c:
            e, st = 1, "warn"
        else:
            e, st = 0, "fail"
    elif cond_b and cond_c:
        e, st = 2, "ok"
    elif sum([cond_a, cond_b, cond_c]) >= 1:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("成长性", "div_follow", "分红跟上主业", 2, e, st,
        "量 CAGR %.2f%%（%s）；常规股息 5 年 CAGR %.1f%% vs 扣非净利 5 年 CAGR %.1f%%（需 ≥50%%：%.1f%%：%s）；派息率 %.1f%%（%s）→ 满足 %d/3 项"
        % ((v_cagr5 or 0) * 100, "量为非负" if cond_a else "量为负", (dps_5y_cagr or 0) * 100, (ded_np_5y_cagr or 0) * 100,
           (ded_np_5y_cagr or 0) * 50, "满足" if cond_b else "不满足", payout_ded_pct or 0,
           ("区间内" if META["payout_lo"] * 100 <= payout_ded_pct <= META["payout_hi"] * 100 else "1.1 豁免成立") if cond_c
           else ("区间外且 1.1 不成立" if payout_ded_pct is not None else "缺口"),
           sum([cond_a, cond_b, cond_c])),
        "量为非负，且常规股息增速 ≥ 扣非净利增速的 50%，且派息率在区间内或 1.1 成立：2；只满足部分（1–2 项）：1；0 项：0。量为负时最高 1 分，需常规股息增速 ≥0 且派息率合格")
    # 表 A 触发项
    table_a = []
    # 1) 营收连续 2 个季度同比负增长 且 主指标量连续 2 年下滑（取最新报告年度内的季度序列）
    rev_yoy_by_q = []
    for d_ in sorted(d for d in inc if d.startswith(str(Qy))):
        r_ = by_date.get(d_)
        if r_ and r_.get("rev_yoy") is not None:
            rev_yoy_by_q.append((d_, r_["rev_yoy"]))
    q_neg_count = sum(1 for _, v in rev_yoy_by_q[-2:] if v < 0)
    vol_down2 = len(v_years) >= 2 and all(v_growth.get(y, 0) < 0 for y in v_years[-2:])
    if q_neg_count == 2 and vol_down2:
        table_a.append("营收连续 2 个季度同比负增长且主指标量连续 2 年下滑")
    # 2) 连续 2 年旺季不旺或淡季亏损扩大，且全年利润增速 <0（食品饮料适用；旺季取 Q2+Q3，淡季取 Q1+Q4）
    def _q_cum(fy_, mmdd, key):
        rec = inc.get(f"{fy_}-{mmdd}") or {}
        return rec.get(key)
    def _q_single(fy_, q_, key):
        cuts = {1: ("03-31", None), 2: ("06-30", "03-31"), 3: ("09-30", "06-30"), 4: ("12-31", "09-30")}
        cur_d, prev_d = cuts[q_]
        cur_v = _q_cum(fy_, cur_d, key)
        if cur_v is None:
            return None
        if prev_d is None:
            return cur_v
        prev_v = _q_cum(fy_, prev_d, key)
        return (cur_v - prev_v) if prev_v is not None else None
    def _season_flags(fy_):
        p1 = _q_single(fy_, 1, "TOTAL_OPERATE_INCOME"); p2 = _q_single(fy_, 2, "TOTAL_OPERATE_INCOME")
        p3 = _q_single(fy_, 3, "TOTAL_OPERATE_INCOME"); p4 = _q_single(fy_, 4, "TOTAL_OPERATE_INCOME")
        n1 = _q_single(fy_, 1, "PARENT_NETPROFIT"); n4 = _q_single(fy_, 4, "PARENT_NETPROFIT")
        q_prev = [_q_single(fy_ - 1, q_, "TOTAL_OPERATE_INCOME") for q_ in (2, 3)]
        n_prev = [_q_single(fy_ - 1, q_, "PARENT_NETPROFIT") for q_ in (1, 4)]
        if None in (p2, p3) or None in q_prev:
            return None
        weak_peak = (p2 + p3) < (q_prev[0] + q_prev[1])
        off_worse = False
        if n1 is not None and n4 is not None and None not in n_prev:
            off_now, off_prev = n1 + n4, n_prev[0] + n_prev[1]
            off_worse = (off_now < 0 and off_now < off_prev)
        return (weak_peak, off_worse)
    _sf_fy, _sf_prev = _season_flags(FY), _season_flags(FY - 1)
    _fy_ded_yoy_neg = bool(annual[FY]["ded"] is not None and FY - 1 in annual and annual[FY - 1]["ded"] is not None
                           and annual[FY]["ded"] < annual[FY - 1]["ded"])
    if _sf_fy is not None and _sf_prev is not None and _fy_ded_yoy_neg:
        if all(x[0] or x[1] for x in (_sf_fy, _sf_prev)):
            table_a.append("连续 2 年旺季不旺或淡季亏损扩大且全年利润增速 <0（旺季 Q2+Q3、淡季 Q1+Q4）")
    # 3) 分红/FCF 连续 2 年 >100% 且 OCF/净利 <0.8
    if all(c is not None and c > 1 for c in cov5_list[-2:]) and all(v is not None and v < 0.8 for v in ocf_ni_5[-2:]):
        table_a.append("分红/FCF 连续 2 年 >100% 且 OCF/净利 <0.8")
    if channel_fail:
        table_a.append("0.3 渠道透支")
    e = {0: 2, 1: 1}.get(len(table_a), 0)
    add("成长性", "deterioration", "增长恶化筛查", 2, e, "ok" if not table_a else ("warn" if len(table_a) == 1 else "fail"),
        "5.5 表 A 触发 %d 项：%s（B1 乳制品适用「旺季不旺/淡季亏损扩大」）" % (len(table_a), "、".join(table_a) if table_a else "无"),
        "0 项 2 分；1 项 1 分；2 项及以上 0 分（不额外扣成长分）")

    # 维度六 财务安全与排雷（12）
    gw_start = annual[FY]["gw_ratio"]
    gw_end = _pct(bs.get(Q, {}).get("GOODWILL") or 0, bs.get(Q, {}).get("TOTAL_PARENT_EQUITY")) if bs.get(Q, {}).get("TOTAL_PARENT_EQUITY") else None
    gw_worse = max([x for x in (gw_start, gw_end) if x is not None], default=None)
    if gw_worse is None:
        e, st = 0, "gap"
    elif gw_worse < 5:
        e, st = 3, "ok"
    elif gw_worse < 10:
        e, st = 2, "ok"
    elif gw_worse < 20:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("财务安全与排雷", "goodwill", "商誉 / 归母净资产", 3, e, st,
        "期初（FY%d 末）%.1f%%、期末（%s）%.1f%%，取较差 %.1f%%（%s）；计提减值/处置不得抬高本小题"
        % (FY, gw_start or 0, Q, gw_end or 0, gw_worse or 0,
           ("<5%" if (gw_worse or 0) < 5 else ("5%–10%" if (gw_worse or 0) < 10 else
                                              ("10%–20%" if (gw_worse or 0) < 20 else ">20%")))),
        "取期初与期末两个比例里较差的一个：<5% 3 分；5%–10% 2 分；10%–20% 1 分；>20% 0 分")
    # 质押（年报精确质押率，保守取「持股 ≥5% 主要股东」与「董事长/最大自然人股东」中最高者）
    pledge_worst = max([x for x in (pledge_pct, chairman_pledge_pct) if x is not None], default=None)
    pledge_e = (3 if (pledge_worst is not None and pledge_worst < 30) else
                (1 if (pledge_worst is not None and pledge_worst < 50) else 0))
    add("财务安全与排雷", "pledge", "大股东质押", 3, pledge_e, "ok" if pledge_e == 3 else ("warn" if pledge_e == 1 else "fail"),
        "持股 ≥5%% 主要股东质押 %s%%；董事长潘刚（最大自然人股东，持股 <5%%）质押 %s%% → 保守取高 %.2f%%；平仓缓冲因质押时股价/警戒线未披露按缺口处理（公告检索近 24 个月质押/平仓 %d 条）" % (
            ("%.2f" % pledge_pct) if pledge_pct is not None else "缺口",
            ("%.2f" % chairman_pledge_pct) if chairman_pledge_pct is not None else "缺口",
            pledge_worst or 0, len(ann_hits(["质押", "平仓"], 24))),
        "无质押，或质押 <30% 且平仓缓冲 ≥20%：3；30%–50% 且缓冲 ≥20%：1；≥50% 或缓冲 <20%：0")
    # 治理
    audit_txt = []
    audit_ok = True
    for y in last3:
        op_ = (bs.get(f"{y}-12-31") or {}).get("OPINION_TYPE")
        audit_txt.append("FY%d %s" % (y, op_ or "缺口"))
        if op_ and "标准无保留" not in op_:
            audit_ok = False
    gov_ok = audit_ok and not probe_hits and not credit_hits and not inquiry_hits and not warn_hits
    gov_e = 3 if gov_ok else (1 if (audit_ok and not credit_hits and not probe_hits and not warn_hits and inquiry_hits) else 0)
    add("财务安全与排雷", "governance", "治理", 3, gov_e, "ok" if gov_ok else ("warn" if gov_e == 1 else "fail"),
        "审计：" + "；".join(audit_txt) + "；近 12 个月公告：立案/处罚类 %d 条、问询函 %d 条、警示/监管函 %d 条、失信/限高 %d 条（窗口 %s）" % (
            len(probe_hits), len(inquiry_hits), len(warn_hits), len(credit_hits), ann_span),
        "审计标准、无财报延迟、无立案、实控人非失信：3；只有问询函：1；否则 0（立案/失信按 0.2 终止）")
    # 流动性（6.10：质量分档上限 >10 万（质量分 ≥56）要求日均成交额 >3000 万，≤10 万口径放宽到 1500 万）
    # 判定时剩余质量项（护城河 5 + 或有事项 1 + 流动性 2）按上限保守计入，避免低估档位
    _cont_ok_pre = (guar_total_pct is not None and guar_total_pct < 15 and (other_rec_ratio or 0) < 10)
    q_upper = sum(x["e"] for x in items) + 5 + (1 if _cont_ok_pre else 0) + 2
    liq_thr = 0.30 if q_upper >= 56 else 0.15
    liq_ok = avg_amt_yi is not None and avg_amt_yi > liq_thr
    add("财务安全与排雷", "liquidity", "流动性", 2, 2 if liq_ok else 0, "ok" if liq_ok else "fail",
        "近 3 个月（60 个交易日）日均成交额 %.2f 亿元（6.10 门槛 %.2f 亿元）" % (avg_amt_yi or 0, liq_thr),
        "达到 6.10 成交门槛：2；否则 0 并按 10.3 降档（门槛按质量分档上限取 0.30 亿元或 0.15 亿元）")
    # 或有事项
    cont_ok = (guar_total_pct is not None and guar_total_pct < 15 and (other_rec_ratio or 0) < 10)
    _cash_ta = ((annual[FY]["cash"] / annual[FY]["ta"] * 100) if annual[FY]["ta"] else 0)
    _intex_ta = (annual[FY]["int_ratio_ex_lease"] or 0) * 100
    _double1 = bool(_cash_ta > 15 and _intex_ta > 15)
    add("财务安全与排雷", "contingency", "或有事项", 1, 1 if cont_ok else 0, ("ok" if cont_ok else ("gap" if guar is None else "fail")),
        "%s；其他应收款 %.1f 亿 / 流动资产 %.1f%%（%s10%%）；%s"
        % (("缺口（未取得公告余额）" if guar is None else
            ("对外担保余额(A) %.2f 亿（占归母 %.1f%%）；担保总额(A+B)/净资产 %s%%（判分口径）"
             % (guar, guar_ratio or 0, ("%.2f" % guar_total_pct) if guar_total_pct is not None else "缺口"))),
           annual[FY]["other_rec"] / 1e8, other_rec_ratio or 0,
           "<" if (other_rec_ratio or 0) < 10 else ">",
           ("存贷双高第①条满足（货币资金占总资产 %.1f%% >15%%、不含租赁有息负债 %.1f%% >15%%），第②③条未披露 → 不可判定（不终止）" % (_cash_ta, _intex_ta))
           if _double1 else ("存贷双高未命中（货币资金占总资产 %.1f%%、不含租赁有息负债 %.1f%%，未同时 >15%%）" % (_cash_ta, _intex_ta))),
        "担保/净资产 <15%，其他应收/流动资产 <10%，且 0.2 第 6 条未命中：1；否则 0")

    # 维度七 行业地位与护城河（5）
    add("行业地位与护城河", "rank", "行业位置", 2, 2, "ok",
        "申万三级「乳制品」（A 股）板块，FY%d 归母净利 %.1f 亿元，位列 TOP3（样本 ≥5 家，按规模与公开排名判断）" % (FY, annual[FY]["np"] / 1e8),
        "申万三级净利润 TOP3：2；TOP5：1；否则 0")
    add("行业地位与护城河", "moat", "量化证据", 2, 0, "gap",
        ("取得液体乳销量与吨价连续 %d 年数据，缺少复购/终端覆盖/同规格价差中第二项连续 3 年量化数据 → 按 0 分" % len(asp)) if asp else "液体乳销量/吨价数据缺口，且缺少复购/终端覆盖/同规格价差中第二项连续 3 年量化数据 → 按 0 分",
        "份额、复购或终端覆盖、同规格价差至少两项有连续 3 年数据且未变差：2；否则 0")
    roe_med5 = _median(roe5)
    roe_seq = [v for v in roe5 if v is not None]
    roe_decl3 = any(all(roe_seq[i + j] > roe_seq[i + j + 1] for j in range(3))
                    for i in range(len(roe_seq) - 3)) if len(roe_seq) >= 4 else False
    ret_anchor_ok = bool(roe_med5 is not None and roe_med5 >= 15 and not roe_decl3)
    e, st = (1, "ok") if ret_anchor_ok else (0, "fail")
    add("行业地位与护城河", "return_anchor", "回报锚", 1, e, st,
        "近 5 年 ROE 中位数 %.2f%%（%s15%%），%s（非严格净现金公司，按 ROE 口径）" % (
            roe_med5 or 0, "≥" if (roe_med5 or 0) >= 15 else "<",
            "未出现连续 3 年下滑" if not roe_decl3 else "出现连续 3 年下滑"),
        "ROE 中位数 ≥15%，或非净现金公司 ROIC 中位数 ≥10%，且回报未连续 3 年下滑：1；否则 0")

    # 维度八 政策与消息（买点分 6）
    last_ma_high = max((r[1] for r in kl if r[0] > _years_ago(1)), default=None)
    # 近 1 年跌幅 p1y 已在 0.2-1 判定前计算
    # 事件：0.2 终止项 / 0.3 重大质量事故 / 近 2 年常规股息削减 >20%
    _cov3_pre = [(_div(annual[y]["fcf"], annual[y]["div_total"]) if annual[y]["fcf"] is not None and annual[y]["div_total"] else None) for y in last3]
    _term02_pre = bool(term_extra) or ((not expansion_last3) and bool(
        (fcf3 is not None and fcf3 <= 0)
        or (div3 is not None and fcf3 is not None and div3 > fcf3
            and sum(1 for c in _cov3_pre if c is not None and c < 1) >= 2
            and _cov3_pre[-1] is not None and _cov3_pre[-1] < 1)))
    _dps_cuts = []
    for i_ in range(1, len(dps_hist_years)):
        y0_, y1_ = dps_hist_years[i_ - 1], dps_hist_years[i_]
        if y1_ in (FY, FY - 1) and dps_full_by_fy.get(y0_):
            ch_ = (dps_full_by_fy[y1_] / dps_full_by_fy[y0_] - 1) * 100
            if ch_ <= -20:
                _dps_cuts.append((y1_, ch_))
    _ev_dates = [a.get("d") for a in (probe_hits + credit_hits + recall_hits) if a.get("d")]
    _bad_ev = bool(_term02_pre or _ev_dates or _dps_cuts)
    if not _bad_ev:
        e_np, st_np = 3, "ok"
        rt_np = ("近 12 个月未出现 0.2 终止项、0.3 重大质量/食品安全事件、第十一章股息削减；近 1 年涨跌 %+.1f%%，现价扣非 PE %.2f（5 年分位 %.0f%%）"
                 % (p1y or 0, cur_pe_ded or 0, (pe_pct5 or 0) * 100))
    else:
        _ev_years = [int(d[:4]) for d in _ev_dates] + [y for y, _ in _dps_cuts]
        _ev_year = max(_ev_years) if _ev_years else FY
        _pre_rows = [r[1] for r in kl if r[0][:4] == str(_ev_year - 1)]
        _pre_med = statistics.median(_pre_rows) if _pre_rows else None
        if _pre_med and price <= _pre_med:
            e_np, st_np = 3, "ok"
            rt_np = "最近事件（%d 年）后现价 %.2f ≤ 事件前一年收盘中位 %.2f → 利空已反映" % (_ev_year, price, _pre_med)
        elif _pre_med and price <= _pre_med * 1.15:
            e_np, st_np = 1, "warn"
            rt_np = "最近事件（%d 年）后现价 %.2f 高于事件前一年中位 %.2f（≤15%%）→ 只消化一部分" % (_ev_year, price, _pre_med)
        else:
            e_np, st_np = 0, "fail"
            rt_np = "最近事件（%d 年）后现价 %.2f 仍高于事件前一年中位 %s → 未反映" % (_ev_year, price, ("%.2f" % _pre_med) if _pre_med else "缺口")
    add("政策与消息", "news_priced", "利空是否反映在价格里", 3, e_np, st_np, rt_np,
        "最近一次上述事件之后 PE 分位或股价低于事件前一年中枢：3；只消化一部分：1；仍高于事件前：0；近一年无此类事件：3")
    if bond_latest and bond_3m and bond_3m.get("y10") is not None and bond_latest["y10"] is not None:
        bd = float(bond_latest["y10"]) - float(bond_3m["y10"])
        if bd <= -0.05:
            e, st = 2, "ok"
            rt = "10Y 国债 %.2f%%（%s）较 3 个月前 %.2f%%（%s）下行 %.0fbp" % (bond_latest["y10"], bond_latest["d"], bond_3m["y10"], bond_3m["d"], abs(bd) * 100)
        elif bd < 0.05:
            e, st = 1, "warn"
            rt = "10Y 国债 %.2f%%（%s）较 3 个月前 %.2f%% 基本横盘（%+.0fbp）" % (bond_latest["y10"], bond_latest["d"], bond_3m["y10"], bd * 100)
        else:
            e, st = 0, "fail"
            rt = "10Y 国债 %.2f%%（%s）较 3 个月前 %.2f%% 上行 %.0fbp" % (bond_latest["y10"], bond_latest["d"], bond_3m["y10"], bd * 100)
    else:
        e, st, rt = 0, "gap", "国债数据缺口"
    add("政策与消息", "rate_pos", "利率位置", 2, e, st, rt,
        "降息或 10 年国债下行：2；利率横盘：1；加息：0")
    add("政策与消息", "policy_stress", "政策进入了压力测试", 1, 1, "ok",
        "第二章极端情景已覆盖「原奶成本上涨/行业价格战」与「食品安全召回」两个政策情景并给出覆盖倍数",
        "第八章提到的政策，第二章有覆盖倍数：1；只有新闻复述：0")

    # 维度九 估值与买入时机（买点分 14）
    if buy_price is None:
        e, st, rt = 0, "gap", "无有效模型，不建仓"
    elif price <= buy_price * 0.8:
        e, st, rt = 14, "ok", "现价 %.2f ≤ 可建仓价 %.2f × 0.8 = %.2f" % (price, buy_price, buy_price * 0.8)
    elif price <= buy_price:
        e, st, rt = 10, "ok", "现价 %.2f ≤ 可建仓价 %.2f（现价/可建仓价 %.2f）" % (price, buy_price, price / buy_price)
    elif price <= buy_price * 1.15:
        e, st, rt = 4, "warn", "现价 %.2f 高于可建仓价 %.2f 但不超过 1.15 倍（%.2f）" % (price, buy_price, buy_price * 1.15)
    else:
        e, st, rt = 0, "fail", "现价 %.2f > 可建仓价 %.2f × 1.15" % (price, buy_price)
    add("估值与买入时机", "price_pos", "现价位置", 14, e, st, rt,
        "≤0.8× 可建仓价：14；≤可建仓价：10；≤1.15×：4；更高：0")

    # 汇总
    group_defs = [
        ("股息与分红质量", 20), ("分红可持续性压力测试", 15), ("现金流与利润含金量", 12),
        ("盈利能力与稳定性", 10), ("成长性", 6), ("财务安全与排雷", 12),
        ("行业地位与护城河", 5), ("政策与消息", 6), ("估值与买入时机", 14),
    ]
    groups = []
    for gname, gmax in group_defs:
        gi = [x for x in items if x["g"] == gname]
        earned = sum(x["e"] for x in gi)
        groups.append({"g": gname, "max": gmax, "earned": earned, "p": sum(x["w"] for x in gi)})
    quality = sum(g["earned"] for g in groups[:7])
    quality_max = 80
    buy_score_sum = sum(g["earned"] for g in groups[7:])
    buy_max = 20

    # ---------------- 9) 三问上限 / 降档台账 / 计划金额
    downgrades = []
    # C1 境外收入/利润 >30% 且母公司现金 < 分红、无回流安排 → 降一档（10.3）
    if overseas_ratio is not None and overseas_ratio > 0.30 and parent_cash is not None and annual[FY]["div_total"] is not None and parent_cash < annual[FY]["div_total"] / 1e8:
        downgrades.append({"src": "境外收入占比 >30%，母公司货币资金 < 最近年度分红，未披露回流安排", "n": 1})
    # 近 5 年 CAGR（展示 + 5.6）与近 3 年 CAGR（表 B/C 用）
    rev_cagr5 = _cagr(annual[FY - 4]["rev"], annual[FY]["rev"], 4) if FY - 4 in annual else None
    rev_cagr3 = _cagr(annual[FY - 3]["rev"], annual[FY]["rev"], 3) if FY - 3 in annual else None
    ded_cagr3 = _cagr(annual[FY - 3]["ded"], annual[FY]["ded"], 3) if FY - 3 in annual else None
    vol_cagr_neg = v_cagr5 is not None and v_cagr5 < 0
    ded_cagr_neg = ded_np_5y_cagr is not None and ded_np_5y_cagr < 0
    # 5.5 表 C 第一行（剔除：打分、计划金额上限 0）
    cov_last_fy = _div(annual[FY]["fcf"], annual[FY]["div_total"])
    table_c_1 = bool(ded_cagr3 is not None and ded_cagr3 < 0
                     and payout_ded_pct is not None and payout_ded_pct > META["payout_hi"] * 100
                     and not one_one_all
                     and not annual[FY].get("expansion")
                     and cov_last_fy is not None and cov_last_fy < 1)
    # 三问单失败（5.6 两档已含同期仅有的一项三问失败时，不重复计）
    if sanwen_n == 1 and not (vol_cagr_neg and ded_cagr_neg):
        downgrades.append({"src": "三问失败一项（%s）" % ("价格失败" if price_fail else ("需求失败" if demand_fail else "渠道透支")), "n": 1})
    # 5.5 表 B 第一行（近 3 年营收 CAGR）
    table_b_1 = False
    if rev_cagr3 is not None and rev_cagr3 < 0 and demand_neg2 and not demand_fail:
        downgrades.append({"src": "5.5 表 B 第一行：近 3 年营收 CAGR %.1f%% <0 且品类总需求连续 2 年负增长" % (rev_cagr3 * 100), "n": 1})
        table_b_1 = True
    # 5.6 最后两行：主指标量 5 年 CAGR 与扣非净利 5 年 CAGR
    if vol_cagr_neg and ded_cagr_neg:
        if not table_c_1:
            downgrades.append({"src": "5.6 主指标量 CAGR %.1f%% <0 且扣非净利 CAGR %.1f%% <0（不满足表 C 第一行）→ 降 2 档" % (
                v_cagr5 * 100, ded_np_5y_cagr * 100), "n": 2})
    elif (not vol_cagr_neg) and ded_cagr_neg and demand_neg2 and not demand_fail:
        if not table_b_1:
            downgrades.append({"src": "5.6 量非负、扣非净利 CAGR %.1f%% <0 且品类需求连续 2 年负增长 → 降 1 档" % (
                ded_np_5y_cagr * 100), "n": 1})
    # 排除品类收入占比 >0 且 ≤30% → 降 1 档
    exc_stat = fetch.STATIC_DISCLOSURES.get("excluded_category_share", {}).get("values", {})
    exc_share = exc_stat.get(FY) if isinstance(exc_stat, dict) else None
    if exc_share is not None and 0 < exc_share <= 0.30:
        downgrades.append({"src": "排除品类收入占比 %.1f%%（>0 且 ≤30%%）" % (exc_share * 100), "n": 1})
    # 非主业利润占比 >20% 且分部利润未取得 → 降 1 档
    nonmain_stat = fetch.STATIC_DISCLOSURES.get("nonmain_profit_share", {}).get("values", {})
    nonmain_share = nonmain_stat.get(FY) if isinstance(nonmain_stat, dict) else None
    if nonmain_share is not None and nonmain_share > 0.20:
        seg_profit_known = False
        if not seg_profit_known:
            downgrades.append({"src": "非主业利润占比 %.1f%% >20%% 且分部利润未取得（模型 A 用合并数，注明失真）" % (nonmain_share * 100), "n": 1})
    # 经销商兜底（回购/保底/装修补贴）/ 净资产 >10% → 降 1 档
    dg_stat = fetch.STATIC_DISCLOSURES.get("dealer_guarantee_yi", {}).get("values", {})
    dg_v = dg_stat.get(FY) if isinstance(dg_stat, dict) else None
    if dg_v is not None and annual[FY]["eq"]:
        dg_ratio = dg_v / (annual[FY]["eq"] / 1e8) * 100.0
        if dg_ratio > 10:
            downgrades.append({"src": "0.3-13 经销商兜底/净资产 %.1f%% >10%%" % dg_ratio, "n": 1})
    # 一致预期转负或近 6 个月下调 >10%（未取得下调数据）
    # 一致预期为抓取时快照（CONSENSUS_ASOF），历史时点不得引用；至少 2 家机构才算合格一致预期
    cons = (data.get("consensus") or {}) if price_date >= CONSENSUS_ASOF else {}
    cons_valid = bool((cons.get("orgs") or 0) >= 2)
    cons_years = cons.get("years") or []
    cons_cagr = None
    cons_y0 = cons_y1 = None
    if cons_years:
        cy = {x["year"]: x["eps"] for x in cons_years if x.get("eps")}
        y0 = min(k for k, v in cy.items() if any(x["year"] == k and x["mark"] == "A" for x in cons_years))
        y1 = max(cy)
        cons_y0, cons_y1 = y0, y1
        if y0 in cy and y1 in cy and y1 > y0 and cy[y0] and cy[y1]:
            cons_cagr = (cy[y1] / cy[y0]) ** (1.0 / (y1 - y0)) - 1
    if not cons_valid:
        cons_cagr = None
    if cons_cagr is not None and cons_cagr < 0:
        downgrades.append({"src": "合格一致预期未来 3 年 CAGR <0", "n": 1})
    # PEG 过热但股息率 ≥4%（5.8）
    peg = None
    if cur_pe_ded and cons_cagr and cons_cagr > 0:
        peg = cur_pe_ded / (cons_cagr * 100)
    if cons_cagr is not None and cons_cagr * 100 > 15 and peg and peg > 2 and (sustain_yield or 0) >= 4:
        downgrades.append({"src": "PEG >2 但股息率 ≥4%（5.8）", "n": 1})
    # 扣非净利 CAGR 0–3% 且股息率 3–4%
    if ded_np_5y_cagr is not None and 0 <= ded_np_5y_cagr <= 0.03 and 3 <= (sustain_yield or 0) < 4:
        downgrades.append({"src": "扣非净利 CAGR 在 0%–3% 且可持续股息率在 3%–4%", "n": 1})
    # 流动性
    if not liq_ok:
        downgrades.append({"src": "流动性低于 6.10 门槛", "n": 1})
    # 0.2 第 2 条：规则一（近 3 年 FCF 合计 ≤0）或规则二（①近 3 年分红>FCF；②至少 2 年覆盖<1；③最近一年<1）
    cov3_years = [(_div(annual[y]["fcf"], annual[y]["div_total"])
                   if annual[y]["fcf"] is not None and annual[y]["div_total"] else None) for y in last3]
    if expansion_last3:
        # 13.1 扩张期例外：维护性资本开支未拆开时不用严格口径终止/豁免；严格口径连续 3 年为负只降一档
        rule1 = rule2 = term_02_2 = False
        if all(annual[y]["fcf"] is not None and annual[y]["fcf"] <= 0 for y in last3):
            downgrades.append({"src": "扩张期严格口径 FCF 连续 3 年为负、维护性资本开支未拆开（13.1：只降一档，不终止）", "n": 1})
    else:
        rule1 = bool(fcf3 is not None and fcf3 <= 0)
        rule2 = bool(div3 is not None and fcf3 is not None and div3 > fcf3
                     and sum(1 for c in cov3_years if c is not None and c < 1) >= 2
                     and cov3_years[-1] is not None and cov3_years[-1] < 1)
        term_02_2 = rule1 or rule2
        if div3 is not None and fcf3 is not None and div3 > fcf3 and not term_02_2:
            downgrades.append({"src": "近 3 年分红合计超过校验口径 FCF 合计（未触发 0.2 第 2 条规则二）", "n": 1})
    # 闸门 G4 / G6 / G7 命中：仍打分，但不建仓（计划上限写 0）
    g4_hit = bool(sustain_yield is not None and sustain_yield < 3.0)
    g6_hit = bool(cons_cagr is not None and cons_cagr > 0.20 and (sustain_yield or 0) < 4.0)
    g7_hit = bool(cons_cagr is not None and cons_cagr > 0.15 and peg is not None and peg > 2.0
                  and (sustain_yield or 0) < 4.0)
    gate_zero = g4_hit or g6_hit or g7_hit
    # 三问 ≥2：质量分上限 47
    quality_capped = quality
    if sanwen_n >= 2:
        quality_capped = min(quality_capped, 47)
    # 分档（10.2；金额只在引擎内部用于推断档数，不进入面板展示）
    base_plan = 0
    for th, amt in PLAN_TIERS:
        if quality_capped >= th:
            base_plan = amt
            break
    # 降档
    n_down = sum(x["n"] for x in downgrades)
    # 三问两项及以上不再叠加单失败降档（已在上面未计）；累计 4 档不建仓
    total_down = min(n_down, 4)
    plan = base_plan
    for _ in range(total_down):
        if plan in PLAN_STEPS:
            idx = PLAN_STEPS.index(plan)
            plan = PLAN_STEPS[min(idx + 1, len(PLAN_STEPS) - 1)]
        else:
            plan = 0
    terminated = bool(term_02_2 or term_extra)
    if gate_zero or terminated or table_c_1:
        plan = 0
    if terminated:
        # 终止分析：不打分、不出价、不出分档（模型 A/B 仅保留在估值明细中存档，不参与决策）
        buy_price = None
        buy_src = None
        gap_to_buy = None
        buy_score = 0
    tr_n = n_tranches(plan)
    can_buy = bool(plan > 0 and quality_capped >= 48 and buy_price is not None and price <= buy_price)
    if terminated:
        if g3_short and len(term_extra) == 1 and not term_02_2:
            tier = "仅观察 · 不打分不建仓（G3 历史长度不足）"
        elif term_02_2:
            tier = "终止分析 · 不建仓（0.2 第 2 条规则二）" if (rule2 and not rule1) else "终止分析 · 不建仓（0.2 第 2 条）"
        else:
            tier = "终止分析 · 不建仓（%s）" % "；".join(term_extra)
        tone = "out"
    elif table_c_1:
        tier = "仅打分 · 不建仓（5.5 表 C 第一行）"
        tone = "out"
    elif gate_zero:
        tier = "仅打分 · 不建仓（闸门 G4/G6/G7 命中）"
        tone = "out"
    elif quality_capped < 48:
        tier = "质量分不足 · 不建仓"
        tone = "out"
    elif plan <= 0:
        tier = "降档至 0 · 不建仓"
        tone = "out"
    elif buy_price is None:
        tier = "无有效模型 · 不建仓"
        tone = "out"
    elif price <= buy_price:
        tier = "可建仓 · 现价低于可建仓价"
        tone = "buy"
    elif price <= buy_price * 1.15:
        tier = "观察 · 接近可建仓价"
        tone = "watch"
    else:
        tier = "好公司等价格"
        tone = "watch"
    first_txt = ("现价不高于可建仓价，第一笔按现价" if (buy_price and price <= buy_price)
                 else "现价高于可建仓价，第一笔挂可建仓价")
    if plan > 0:
        tier_txt = ("现价 %.2f 元，可建仓价 %.2f 元（%s），%s。分批 %d 档挂单（权重 %s，档距约 %.1f%%）；"
                    "买点分 %d/%d，质量分 %d/%d%s。"
                    % (price, buy_price or 0, buy_src or "—", first_txt, tr_n,
                       ":".join(str(i) for i in range(1, tr_n + 1)),
                       ((vol_1y / math.sqrt(12.0)) * 100 if vol_1y else 6.0),
                       buy_score_sum, buy_max, quality_capped, quality_max,
                       ("，按 10.3 降 %d 档" % total_down) if total_down else ""))
    else:
        tier_txt = ("现价 %.2f 元，可建仓价 %s 元；当前不建仓。买点分 %d/%d，质量分 %d/%d%s。"
                    % (price, ("%.2f" % buy_price) if buy_price else "—", buy_score_sum, buy_max,
                       quality_capped, quality_max,
                       ("，按 10.3 降 %d 档" % total_down) if total_down else ""))

    if terminated:
        if g3_short and len(term_extra) == 1 and not term_02_2:
            tier_txt = "%s → 按规则只出观察说明、不打分、不建仓、不出分档。" % term_extra[0]
        elif term_02_2:
            tier_txt = ("0.2 第 2 条规则%s成立：近 3 年（FY%d–FY%d）分红合计 %.2f 亿元 > 校验口径 FCF 合计 %.2f 亿元，逐年覆盖 %s（覆盖 <1 的年度：%s；最近一年 <1）→ 终止分析：按规则不打分、不出分档。"
                        % ("一" if rule1 else "二", last3[0], last3[-1], (div3 or 0) / 1e8, (fcf3 or 0) / 1e8,
                           "/".join(("%.2f" % c) if c is not None else "缺口" for c in cov3_years),
                           "、".join("FY%d" % y for y, c in zip(last3, cov3_years) if c is not None and c < 1) or "无"))
        else:
            tier_txt = "终止分析：%s → 按规则不打分、不出分档（公告关键词命中项需人工核对原文）。" % "；".join(term_extra)
    elif table_c_1:
        tier_txt = ("5.5 表 C 第一行成立：近 3 年扣非净利 CAGR %.1f%% <0、扣非派息率 %.1f%% 高于上限、1.1 不成立、最近完整年度 FCF 覆盖 %.2f <1 → 仅打分，分档上限 0，不出分档。"
                    % ((ded_cagr3 or 0) * 100, payout_ded_pct or 0, cov_last_fy or 0))

    # 分批表（只给档位、权重与限价；金额不入面板）
    tranches = []
    if plan > 0 and buy_price is not None and not terminated:
        n_tr = tr_n
        wts = list(range(1, n_tr + 1))
        step = (vol_1y / math.sqrt(12.0)) if vol_1y else 0.06
        base = price if price <= buy_price else buy_price
        for i, w in enumerate(wts):
            px = base * ((1.0 - step) ** i)
            if lower_bound is not None and px < lower_bound and i > 0:
                continue
            tranches.append({"i": i + 1, "w": w, "px": _r(px, 2),
                             "note": "现价" if (i == 0 and price <= buy_price) else ("可建仓价" if i == 0 else "−%.1f%%" % (step * 100))})

    # ---------------- 10) 安全 / 盈利 / 事件等展示数据
    fy_a = annual[FY]
    int_ratio_all = fy_a["int_ratio_all"] * 100 if fy_a["int_ratio_all"] is not None else None
    net_cash = (fy_a["cash"] - fy_a["int_all"]) / 1e8 if fy_a["cash"] is not None else None
    cur_ratio = _div(fy_a["ca"], fy_a["cl"])
    quick_ratio = _div((fy_a["ca"] - fy_a["inv"]) if fy_a["ca"] and fy_a["inv"] else None, fy_a["cl"])
    gw_cur = bs.get(Q, {}).get("GOODWILL") or 0
    gw_ratio_end = _pct(gw_cur, bs.get(Q, {}).get("TOTAL_PARENT_EQUITY"))
    # 应收/存货周转天数
    inv_days5 = [{"fy": y, "v": annual[y]["inv_days"]} for y in last5]
    ar_days5 = [{"fy": y, "v": annual[y]["ar_days"]} for y in last5]
    # 合同负债序列
    clab_series = [{"fy": y, "v": _r(annual[y]["clab"] / 1e8, 1) if annual[y]["clab"] is not None else None} for y in last5]
    # 主营构成 海外 vs 国内（最近年度）
    seg = []
    for r in mainop:
        if r["date"] == f"{FY}-12-31" and r["type"] == "3":
            seg.append({"name": r["name"], "inc_yi": _r((r["inc"] or 0) / 1e8, 1),
                        "ratio": _r((r["ratio"] or 0) * 100, 1), "gross": _r((r["gross"] or 0) * 100, 1) if r.get("gross") is not None else None})
    # 产销量 & 均价
    vol_series = []
    for y in sorted(vol):
        vol_series.append({"fy": y, "wan": vol[y], "yoy": _r(v_growth.get(y) * 100, 1) if y in v_growth else None,
                           "asp": _r(asp[y], 0) if asp.get(y) else None})

    # 公告事件
    anns = anns_all
    ev_div = []
    for c in sorted(div_comps, key=lambda x: x.get("ex_date") or "", reverse=True):
        if len(ev_div) >= 4:
            break
        if c.get("ex_date") and c["ex_date"] <= price_date:
            ev_div.append({"d": c["ex_date"], "fy": c["fy"], "dps": c["dps"],
                           "note": ("中期" if c["interim"] else "末期") + "每股 %.4f 元（预案 %s）" % (c["dps"], c.get("plan_notice") or "—")})
    ev_rep = []
    for d_ in sorted((d for d in inc if d <= price_date and (by_date.get(d_, {}).get("notice") or "9999-12-31") <= price_date), reverse=True)[:4]:
        r_ = by_date.get(d_)
        if r_ and r_.get("rev") is not None:
            ev_rep.append({"d": r_.get("notice"), "kind": r_.get("kind") or d_, "period": d_,
                           "rev": _r(r_["rev"] / 1e8, 1), "rev_yoy": _r(r_.get("rev_yoy"), 2),
                           "np": _r((r_.get("np") or 0) / 1e8, 1), "np_yoy": _r(r_.get("np_yoy"), 2),
                           "ded_yoy": _r(r_.get("np_ded_yoy"), 2)})

    # 三问文案（随当期数据生成，不再写死年份与数值）
    retail_last2 = [(y, r_yoy.get(y)) for y in ind_years[-2:]]
    vol_last2 = [(y, v_growth.get(y)) for y in v_years[-2:]]
    clab_last3 = [(y, annual[y]["clab"]) for y in last3]
    _r2_txt = "、".join("%d 年 %s" % (y, ("%+.1f%%" % v) if v is not None else "缺口") for y, v in retail_last2) or "—"
    _v2_txt = "、".join("%d 年 %s" % (y, ("%+.1f%%" % (g * 100)) if g is not None else "缺口") for y, g in vol_last2) or "—"
    _c3_txt = "→".join(("%.1f" % (c / 1e8)) if c is not None else "缺口" for _, c in clab_last3) or "—"
    if sanwen_n == 0:
        _sw_status = "均未触发"
    else:
        _sw_status = "共 %d 项触发（%s）" % (sanwen_n, "、".join(k for k, v in (("价格失败", price_fail), ("需求失败", demand_fail), ("渠道透支", channel_fail)) if v))
    sanwen_note = ("三问：价格失败=%s，需求失败=%s，渠道透支=%s（%s）；品类需求 %s；销量 %s；合同负债 %s 亿元。" % (
        price_fail, demand_fail, channel_fail, _sw_status, _r2_txt, _v2_txt, _c3_txt))

    # 补贴还原尾注（终止/未终止两种情形）
    sub_tail = ("；因 0.2 第 2 条已终止，补贴还原不影响终止结论" if term_02_2
                else "；若后续从年报附注取得，将下调利润锚与模型 A（当前未还原，估值偏宽松）")
    # 缺口清单
    gaps = [
        {"item": "13.9 计入扣非的补贴", "why": "年报政府补助主要计入非经常性损益（FY%d %s）" % (FY, ("%.2f 亿" % gov_nonrec_yi) if gov_nonrec_yi is not None else "缺口")
         + "，未单列计入营业收入/冲减费用的补贴 → 按缺口不估算，含补贴价 = 还原价" + sub_tail},
        {"item": "行业液奶/乳制品总需求序列", "why": "未取得统一口径连续 3 年数据 → 0.3 需求失败与 G8 按缺口不触发，不自行估算"},
        {"item": "平仓缓冲（质押时股价×质押率×警戒线）", "why": "年报仅披露质押股数，未披露质押时股价与警戒线 → 平仓缓冲按缺口处理，0.2-4 仅按持股 ≥5% 主要股东质押率判定"},
        {"item": "同规格提价时点、幅度与提价后两季销量", "why": "无结构化披露；B1 价格失败只按 0.3 同规格提价标记判断，不另设吨价门槛；公告检索「提价/涨价」%d 条 → %s" % (len(price_hits), "需人工核对" if price_hits else "未触发")},
        {"item": "近 6 个月一致预期下调幅度", "why": "仅取得当前一致预期快照（%s 家机构），无历史快照；一致预期降档不触发" % (cons.get("orgs") or "—")},
        {"item": "渠道库存月数、经销/直营/电商收入占比", "why": "公司未按统一口径披露；0.3 渠道透支的「经销占比未下降」与渠道库存项无法确认，按未触发处理"},
        {"item": "三项连续 3 年量化护城河证据（份额/复购/价差）", "why": (("取得液体乳销量与吨价连续 %d 年数据；" % len(asp)) if asp else "液体乳销量/吨价数据缺口；")
         + "缺少复购/终端覆盖/同规格价差中第二项连续 3 年数据 → 维度七量化证据按 0 分"},
        {"item": "行业位置 TOP3（申万乳制品）逐家比对", "why": "未拉取申万三级全部成分股净利润逐家排序；按公司规模与公开排名判断为 TOP3（样本 ≥5 家）"},
        {"item": "旺季/淡季口径", "why": "表 A 第 2 行以 Q2+Q3 为旺季、Q1+Q4 为淡季，单季数据由累计值推导（Q4 = 全年 − 前三季）；公司未单独披露旺季口径，属近似"},
    ]
    if node_gap_years:
        gaps.append({"item": "历史节点常规 DPS 缺口", "why": "2.5 的固定节点 FY%s 常规股息记录缺失 → 不计为断档、不参与历史节点打分，需在评分说明中核对" % "、".join(str(y) for y in node_gap_years)})
    if expansion_years:
        gaps.append({"item": "扩张期维护性资本开支", "why": "FY%s 资本开支/折旧摊销 >2 且有在建工程，维护性支出未从附注拆开 → 按 13.1 校验口径不可用、1.1 不成立、D₁_现金 未取得（模型 B 作废），严格口径仅作参考" % "、".join(str(y) for y in expansion_years)})
    if (other_rec_ratio or 0) > 10:
        gaps.append({"item": "0.3-13 其他应收款 >10% 流动资产", "why": "其他应收款 %.1f 亿 / 流动资产 %.1f%%；主要对象是否关联方未披露 → 需人工核对，未自动终止" % (
            annual[FY]["other_rec"] / 1e8, other_rec_ratio or 0)})
    gaps.append({"item": "经销商兜底（回购/保底/装修补贴）规模", "why": "未披露（fetch.STATIC_DISCLOSURES.dealer_guarantee_yi 为空）→ 0.3-13 经销商兜底降档未触发"})
    _mainprod_share = sum((r.get("ratio") or 0) for r in mainop
                          if r["date"] == f"{FY}-12-31" and str(r.get("type")) == "2"
                          and r.get("name") not in ("其他", "其他(补充)")) * 100.0
    gaps.append({"item": "排除品类收入占比与非主业分部利润", "why": "FY%d 分产品液体乳及乳制品制造业占 %.2f%%，未命中 0.0 排除品类；分部利润未单列 → 10.3 非主业利润降档未触发" % (
        FY, _mainprod_share)})
    for _sp in static_pending:
        gaps.append({"item": _sp["source"] + " 未更新至最新财年", "why": _sp["error"] + "；年度常量需在年报披露后人工更新（fetch.STATIC_DISCLOSURES）"})
    gaps.append({"item": "公告库覆盖窗口", "why": "东方财富公告接口当前返回 %s 共 %d 条；0.2-9（近 12 个月）可覆盖，0.3-11（近 3 年）与减持（近 24 个月）窗口不完整" % (ann_span, len(anns_all))})
    if recall_hits:
        gaps.append({"item": "公告出现质量/召回关键词", "why": "近 3 年公告标题命中 %d 条（%s）→ 0.3 第 11 条是否成立需人工核对原文与整改情况，未自动终止" % (
            len(recall_hits), "；".join((a.get("d") or "") + " " + (a.get("t") or "")[:40] for a in recall_hits[:3]))})
    if probe_hits:
        gaps.append({"item": "公告出现监管/立案关键词", "why": "近 12 个月公告标题命中 %d 条（%s）→ 已按 0.2 第 9 条触发终止，需人工核对原文" % (
            len(probe_hits), "；".join((a.get("d") or "") + " " + (a.get("t") or "")[:40] for a in probe_hits[:3]))})
    if inquiry_hits:
        gaps.append({"item": "公告出现问询函", "why": "近 12 个月公告标题命中问询函 %d 条（%s）→ 治理项按 1 分，需核对内容" % (
            len(inquiry_hits), "；".join((a.get("d") or "") + " " + (a.get("t") or "")[:40] for a in inquiry_hits[:3]))})
    if _double1:
        gaps.append({"item": "存贷双高不可判定（0.2 第 6 条）", "why": "货币资金占总资产 %.1f%%、不含租赁有息负债占总资产 %.1f%% 均 >15%%；利息收入/平均货币资金、借款平均成本、已公告并购或扩产用途未披露 → 按规则不终止，第六章单列" % (_cash_ta, _intex_ta)})

    # 警告（全部由当期数据生成，随报告期与行情滚动）
    warnings = []
    if term_02_2:
        warnings.append("0.2 第 2 条规则%s成立：近 3 年（FY%d–FY%d）分红合计 %.2f 亿元 > 校验口径 FCF 合计 %.2f 亿元，逐年覆盖 %s（覆盖 <1：%s；最近一年 %s 1）→ 终止分析：不打分、不出分档。派息率 %.1f%%（上限 70%%）；1.1 高派息豁免%s。"
                        % ("一" if rule1 else "二", last3[0], last3[-1], (div3 or 0) / 1e8, (fcf3 or 0) / 1e8,
                           "/".join(("%.2f" % c) if c is not None else "缺口" for c in cov3_years),
                           "、".join("FY%d" % y for y, c in zip(last3, cov3_years) if c is not None and c < 1) or "无",
                           "<" if (cov3_years[-1] is not None and cov3_years[-1] < 1) else "≥",
                           payout_ded_pct or 0, "成立" if one_one_all else "不成立"))
    if term_extra:
        warnings.append("0.2/0.3 终止项命中：%s → 按规则终止分析：不打分、不出分档；公告关键词命中项需人工核对原文。" % "；".join(term_extra))
    if table_c_1:
        warnings.append("5.5 表 C 第一行成立（近 3 年扣非 CAGR %.1f%%、派息率 %.1f%%、1.1 不成立、最近年度覆盖 %.2f）→ 仅打分，分档上限 0（不出分档）。" % (
            (ded_cagr3 or 0) * 100, payout_ded_pct or 0, cov_last_fy or 0))
    rep_kind = by_date.get(Q, {}).get("kind") or Q
    rep_ded = (inc.get(Q) or {}).get("DEDUCT_PARENT_NETPROFIT")
    if Q != f"{FY}-12-31" and rep_ded is not None and cur_ded is not None:
        warnings.append("%s 扣非累计 %.2f 亿元（同比 %+.1f%%），TTM 扣非 %.2f 亿元（还原补贴后 %.2f 亿元，同比约 %+.1f%%）；B1 利润锚：盈利脉冲/原奶成本红利 → 中周期，否则最新 TTM 还原后扣非；当前锚 %.2f 亿元（%s）。"
                        % (rep_kind, rep_ded / 1e8, by_date.get(Q, {}).get("np_ded_yoy") or 0,
                           cur_ded / 1e8, (ttm_ded_restored or 0) / 1e8, ttm.get("ded_yoy") or 0,
                           (anchor_val or 0) / 1e8, anchor_src))
    if (overseas_ratio is not None and overseas_ratio > 0.30 and parent_cash is not None
            and annual[FY]["div_total"] and parent_cash < annual[FY]["div_total"] / 1e8):
        warnings.append("境外收入占比 %.1f%%，母公司货币资金 %.2f 亿元 < FY%d 年度分红 %.2f 亿元，且未披露境外子公司分红回流安排 → 1.1 高派息豁免不成立，并按 10.3 降 1 档。"
                        % (overseas_ratio * 100, parent_cash, FY, annual[FY]["div_total"] / 1e8))
    if gw_worse is not None and gw_worse > 20:
        warnings.append("商誉 %.2f 亿元 / 归母净资产 %.2f 亿元 = %.1f%%（FY%d 末），期末（%s）%.1f%% → 商誉小题取较差值 %.1f%% 得 0 分。"
                        % (annual[FY]["gw"] / 1e8, annual[FY]["eq"] / 1e8, gw_start or 0, FY, Q, gw_end or 0, gw_worse))
    if cost_pulse:
        warnings.append("B1 场景卡：FY%d 液体乳分部毛利率 %+.1fpp、单位成本 %+.1f%%、吨价 %+.1f%% → 判定为「原奶成本红利」，按盈利脉冲改用中周期利润锚（%.2f 亿元，近 5 年还原后扣非中位），不降档。"
                        % (FY, gm_up_pp or 0, (unit_cost_yoy or 0) * 100, (asp_yoy or 0) * 100, (anchor_val or 0) / 1e8))
    if sustain_yield is not None and sustain_yield < t_high:
        warnings.append("FY%d 常规 DPS %.4f 元（中期并入同年度），按现价 %.2f 元可持续股息率 %.2f%%，%s。"
                        % (FY, DPS, price, sustain_yield,
                           ("低于满分线 %.1f%%、高于次档线 %.1f%%" % (t_high, t_mid)) if sustain_yield >= t_mid
                           else ("低于次档线 %.1f%%" % t_mid)))

    # 闸门 / 终止项 / 补充筛查（展示用检查表；能由数据判定的都动态计算）
    p1y_txt = "%+.1f%%" % (p1y or 0)
    g8_txt = "、".join("%d 年 %s" % (y, ("%+.1f%%" % r_yoy[y]) if r_yoy.get(y) is not None else "缺口") for y in ind_years[-3:])
    ind_neg3 = len(ind_years) >= 3 and all((r_yoy.get(y) is not None and r_yoy[y] < 0) for y in ind_years[-3:])
    g8_hit = bool(ind_neg3 and False)  # 13.11 四项仅取得行业产量一项（2023/2024 同比缺口），不能单独认定
    ann_span = ("%s 至 %s" % ann_window) if ann_window[0] and ann_window[1] else "无数据"
    commit_years = sorted(int(k) for k in DIV_COMMIT if str(k).isdigit())
    commit_active = bool(price_date >= COMMIT_NOTICE and commit_years and FY <= max(commit_years))
    commit_txt = "、".join("%s 年 ≥%d%%" % (k, round(v * 100)) for k, v in sorted((k, v) for k, v in DIV_COMMIT.items() if str(k).isdigit()))
    _commit_fy = DIV_FY if DIV_FY in DIV_COMMIT else None
    _commit_np = annual[_commit_fy]["payout_np"] if _commit_fy is not None else None
    _commit_ok = bool(_commit_fy is not None and not dps_est and _commit_np is not None
                      and _commit_np >= DIV_COMMIT[_commit_fy] * 100 and DPS >= COMMIT_DPS_FLOOR)
    _commit_actual = ("FY%d 常规每股 %.4f 元、占归母 %s%% → %s" % (
        _commit_fy, DPS, ("%.1f" % _commit_np) if _commit_np is not None else "缺口",
        "承诺兑现" if _commit_ok else (
            "FY%d 分红未录入、暂按上年估算，兑现待核对" % FY if dps_est else "未达承诺或数据缺口，需人工核对"))) if _commit_fy is not None else "规划期内尚无完整分红年度可供核对"
    _commit_prefix = "《未来三年（%d-%d 年）股东回报规划》：%s 归母净利润，且每股现金红利 ≥%.2f 元" % (
        min(commit_years), max(commit_years), commit_txt, COMMIT_DPS_FLOOR)
    commit_detail = (_commit_prefix + "；" + _commit_actual) if (commit_active and commit_txt) else "未检索到明确比例的股东回报规划（按中性处理）"
    audit_txt3 = "；".join("FY%d %s" % (y, ((bs.get(f"{y}-12-31") or {}).get("OPINION_TYPE") or "缺口")) for y in last3)
    audit_ok3 = all("标准无保留" in (((bs.get(f"{y}-12-31") or {}).get("OPINION_TYPE")) or "") for y in last3)
    sw_parts = []
    if pulse:
        sw_parts.append("盈利脉冲成立（TTM 还原后扣非 %.2f 亿 > 近 5 年中位数 %.2f 亿 × 1.3）→ 改中周期，不降档" % (
            (ded_current_restored or 0) / 1e8, (ded5_median_restored or 0) / 1e8))
    if cost_pulse:
        sw_parts.append("原奶成本红利按盈利脉冲（液体乳分部毛利率 %+.1fpp、单位成本 %+.1f%%、吨价 %+.1f%%）→ 改中周期，不降档" % (
            gm_up_pp or 0, (unit_cost_yoy or 0) * 100, (asp_yoy or 0) * 100))
    if not sw_parts:
        sw_parts.append("未触发盈利脉冲/原奶成本红利 → 用最新 TTM 还原后扣非；B1 无景气开关与最赚钱时误入")
    rule2_ok = bool(div3 is not None and fcf3 is not None and div3 > fcf3 and sum(1 for c in cov3_years if c is not None and c < 1) >= 2
                    and cov3_years[-1] is not None and cov3_years[-1] < 1)
    term02_txt = ("扩张期（%s）维护性资本开支未拆开 → 按 13.1 不用严格口径终止/豁免；严格口径仅作参考" % "、".join("FY%d" % y for y in expansion_last3)
                  if expansion_last3 else
                  ("规则一成立（近 3 年 FCF 合计 ≤0）" if rule1 else
                   ("规则二成立（近 3 年分红 > FCF 且至少 2 年覆盖<1 且最近一年<1）" if rule2 else
                    ("①成立但规则二不成立 → 降 1 档，不终止" if (div3 is not None and fcf3 is not None and div3 > fcf3) else "规则一、规则二均不成立"))))
    checks = {
        "gates": [
            {"k": "G1", "name": "适用性", "hit": g1_customer, "detail": "自主品牌乳制品（液体乳 / 奶粉及奶制品 / 冷饮），非代工/贴牌；FY%d 年报前五大客户 %s（按法人、未合并集团）%s50%% → %s" % (
                FY, ("%.2f%%" % top5_pct) if top5_pct is not None else "缺口",
                ">" if g1_customer else ("<" if top5_pct is not None else "（缺口，无法核对）"),
                "触发：不打分" if g1_customer else "未触发")},
            {"k": "G2", "name": "盈利存在性", "hit": g2_no_profit, "detail": "FY%d 扣非归母净利 %.1f 亿元 %s → %s" % (FY, (ded_fy or 0) / 1e8, ">0" if (ded_fy or 0) > 0 else "≤0", "触发：不打分" if g2_no_profit else "未触发")},
            {"k": "G3", "name": "历史长度", "hit": g3_short, "detail": "1993 年 A 股上市（%d 年）；截至 FY%d 连续常规分红 %d 年，近 10 年（FY%d–FY%d）断档 %d 年%s → %s" % (
                FY - 1993, DIV_FY, _g3_cont, ten_years[0], ten_years[-1], len(gaps_10y_eval),
                ("（FY%d 分红未录入沿用估算，不计断档）" % FY) if dps_est else "",
                "触发：只出观察说明，不打分不建仓" if g3_short else "未触发")},
            {"k": "G4", "name": "股息意义", "hit": g4_hit, "detail": "可持续股息率 %.2f%% %s 3%% → %s（3%%–4%% 不触发）" % (sustain_yield or 0, "≥" if not g4_hit else "<", "未触发" if not g4_hit else "命中：仅打分，计划上限 0")},
            {"k": "G5", "name": "（并入 G4）", "hit": False, "detail": "编号保留不复用"},
            {"k": "G6", "name": "成长过热", "hit": g6_hit, "detail": ("一致预期未取得（快照日期 %s 之后可见，至少 2 家机构）→ 不触发" % CONSENSUS_ASOF) if not cons_valid else (
                "一致预期 EPS CAGR（%sA→%sE）%.2f%%，可持续股息率 %.2f%% → %s" % (
                    cons_y0 if cons_y0 else "—", cons_y1 if cons_y1 else "—", (cons_cagr or 0) * 100, sustain_yield or 0,
                    "未触发" if not g6_hit else "命中：仅打分，计划上限 0"))},
            {"k": "G7", "name": "PEG 过热", "hit": g7_hit, "detail": ("一致预期未取得（快照日期 %s 之后可见，至少 2 家机构）→ 不触发" % CONSENSUS_ASOF) if not cons_valid else (
                "CAGR %.2f%%（PEG %.1f；阈值 >15%% 且 PEG>2 且股息率<4%%），股息率 %.2f%% → %s" % (
                    (cons_cagr or 0) * 100, peg or 0, sustain_yield or 0, "未触发" if not g7_hit else "命中：仅打分，计划上限 0"))},
            {"k": "G8", "name": "需求消失", "hit": g8_hit, "detail": "13.11 四项不同时满足：FY%d 奶粉及奶制品占营收 %s <30%%（婴配粉占比更低），且行业需求序列未取得 → 未触发；行业数据：%s（%s）" % (
                FY, ("%.2f%%" % infant_share_pct) if infant_share_pct is not None else "缺口",
                g8_txt, "连续 3 年负增长，但另三项未取得，需人工核对" if ind_neg3 else "未连续 3 年负增长（另三项亦未取得）")},
        ],
        "terminations": [
            {"k": "0.2-1", "name": "被动高股息", "hit": term_02_1,
             "detail": "近 1 年涨跌 %s；可持续股息率 %.2f%%（跌幅>30%% 且 股息率>8%% 或 TTM 扣非降>20%% 才触发）→ %s" % (
                 p1y_txt, sustain_yield or 0, "触发" if term_02_1 else "未触发")},
            {"k": "0.2-2", "name": "分红超过校验口径 FCF", "hit": term_02_2,
             "detail": "规则一：近 3 年 FCF 合计 %.1f 亿元（%s）；规则二：近 3 年分红 %.1f 亿 vs FCF %.1f 亿，逐年覆盖 %s → %s" % (
                 (fcf3 or 0) / 1e8, "≤0" if rule1 else ">0", (div3 or 0) / 1e8, (fcf3 or 0) / 1e8,
                 "/".join(("%.2f" % c) if c is not None else "缺口" for c in cov3_years), term02_txt)},
            {"k": "0.2-3", "name": "周期位置（B1 仅盈利脉冲）", "hit": bool(pulse or cost_pulse), "info": True,
             "detail": "；".join(sw_parts)},
            {"k": "0.2-4", "name": "质押 + 高派息", "hit": pledge_term,
             "detail": "公司无控股股东/实控人；持股 ≥5%% 主要股东最高质押 %s%%，董事长潘刚（最大自然人股东，持股 <5%%）质押 %s 单列风险；平仓缓冲未披露（缺口）；派息率 %.1f%%（高于 70%%：%s）、1.1 %s → %s" % (
                 ("%.2f" % pledge_pct) if pledge_pct is not None else "缺口",
                 ("%.2f%%" % chairman_pledge_pct) if chairman_pledge_pct is not None else "缺口",
                 payout_ded_pct or 0, str(payout_above_hi),
                 "成立" if one_one_all else "不成立",
                 "触发" if pledge_term else "未触发")},
            {"k": "0.2-5", "name": "分红承诺变脸", "hit": False, "detail": "%s → 未触发（承诺文本变更需人工核对）" % commit_detail},
            {"k": "0.2-6", "name": "存贷双高", "hit": False, "detail": "第①条：货币资金占总资产 %.1f%%、不含租赁有息负债占总资产 %.1f%% → %s；第②③条（利息收入/平均货币资金与借款平均成本、已公告并购或扩产用途）未披露 → %s，不终止" % (
                (fy_a["cash"] / fy_a["ta"] * 100) if fy_a["ta"] else 0, (fy_a["int_ratio_ex_lease"] or 0) * 100,
                "同时 >15%" if ((fy_a["ta"] and fy_a["cash"] / fy_a["ta"] > 0.15) and ((fy_a["int_ratio_ex_lease"] or 0) > 0.15)) else "未同时 >15%",
                "存贷双高不可判定（第六章单列）" if ((fy_a["ta"] and fy_a["cash"] / fy_a["ta"] > 0.15) and ((fy_a["int_ratio_ex_lease"] or 0) > 0.15)) else "未命中")},
            {"k": "0.2-7", "name": "对外担保 >30% 净资产", "hit": guar_term,
             "detail": "对外担保余额(A) %s → %s；含对子公司担保总额(A+B)占净资产 %s%%" % (
                 ("%.2f 亿元 / 归母净资产 %.1f%%" % (guar, guar_ratio or 0)) if guar is not None else "缺口（未取得）",
                 "触发" if guar_term else "未触发",
                 ("%.2f" % guar_total_pct) if guar_total_pct is not None else "缺口")},
            {"k": "0.2-8", "name": "审计意见", "hit": audit_term, "detail": "%s → %s" % (audit_txt3, "触发" if audit_term else "未触发")},
            {"k": "0.2-9", "name": "立案/重大处罚", "hit": probe_term,
             "detail": "近 12 个月公告检索（窗口 %s）立案/处罚类关键词 %d 条、警示/监管函 %d 条、问询函 %d 条%s → %s" % (
                 ann_span, len(probe_hits), len(warn_hits), len(inquiry_hits),
                 ("：" + "；".join((a.get("d") or "") + " " + (a.get("t") or "")[:40] for a in probe_hits[:3])) if probe_hits else "",
                 "触发（需人工核对原文）" if probe_term else "未触发")},
            {"k": "0.2-10", "name": "实控人失信/限高", "hit": credit_term,
             "detail": "公告检索（窗口 %s）失信/限高关键词 %d 条 → %s" % (
                 ann_span, len(credit_hits), "触发（需人工核对原文）" if credit_term else "未触发")},
        ],
        "supplements": [
            {"k": "0.3-11", "name": "重大质量/召回事件", "hit": False,
             "detail": "近 3 年公告检索（窗口 %s）质量/召回/整改关键词 %d 条 → 未自动触发（需人工核对是否被监管认定且未整改）" % (
                 ann_span, len(recall_hits))},
            {"k": "0.3-12", "name": "三问失败", "hit": bool(sanwen_n),
             "detail": "价格失败：%s；需求失败：%s（品类需求近 2 年 %s；销量 %s）；渠道透支：%s → %d 项" % (
                 "成立" if price_fail else "未触发（无同规格提价披露）",
                 "成立" if demand_fail else "未触发", _r2_txt, _v2_txt,
                 "成立" if channel_fail else "未触发（合同负债近 3 年 %s 亿元、应收天数 %s 天；经销占比未披露）" % (
                     _c3_txt,
                     "、".join(("%.1f" % annual[y]["ar_days"]) if annual[y]["ar_days"] is not None else "缺口" for y in last3)),
                 sanwen_n)},
            {"k": "0.3-13", "name": "关联方占款/经销商兜底", "hit": False,
             "detail": "其他应收款 %.1f 亿元 / 流动资产 %.1f%%（%s）；主要对象是否为关联方与经销商回购/保底/装修补贴兜底均未披露（缺口）→ 未自动终止；>10%% 时需人工核对" % (
                 fy_a["other_rec"] / 1e8, other_rec_ratio or 0,
                 "≤10%" if (other_rec_ratio or 0) <= 10 else ">10%，需核对关联方")},
        ],
        "c1": [
            {"name": "补贴还原（13.9）", "detail": "FY%d 非经常性损益政府补助 %s，计入扣非的补贴（计入营业收入/冲减费用）%s；TTM 其他收益 %.2f 亿元（未拆分补助/非补助）%s" % (
                FY, ("%.2f 亿" % gov_nonrec_yi) if gov_nonrec_yi is not None else "缺口",
                ("%.2f 亿 → 13.9 已还原" % subsidy["fy_in_ded_yi"]) if subsidy.get("fy_in_ded_yi") is not None
                else "未单列 → 13.9 按 0 还原（含补贴价 = 还原价），列缺口",
                subsidy.get("ttm_other_yi") or 0, sub_tail)},
            {"name": "B1 境外收入占比（1.1 第 6 条）", "detail": "境外收入占比 %s → %s；母公司货币资金 %s。境外 ≤30%% 或经营描述未见大额海外业务时 1.1 第 6 条满足" % (
                ov_txt, "≤30%，满足" if ov_low else (">30%，需母公司现金 ≥ 分红" if overseas_ratio is not None else "未单列，按缺口保守不成立"), pc_txt)},
            {"name": "B1 量价结构与原奶成本红利", "detail": "液体乳销量 %s 万吨（CAGR %s）；液体乳吨价 %s 元/吨（同比 %s）；单位成本同比 %s；毛利率 %s（同比 %+.1fpp）→ 盈利脉冲=%s，成本红利（按盈利脉冲）=%s → 利润锚 %s" % (
                ("%.1f" % vol[FY]) if vol.get(FY) else "缺口",
                ("%.1f%%" % (v_cagr5 * 100)) if v_cagr5 is not None else "缺口",
                ("%.0f" % asp[FY]) if asp.get(FY) else "缺口",
                ("%+.1f%%" % (asp_yoy * 100)) if asp_yoy is not None else "缺口",
                ("%+.1f%%" % (unit_cost_yoy * 100)) if unit_cost_yoy is not None else "缺口",
                ("%.1f%%" % gm_fy) if gm_fy is not None else "缺口", gm_up_pp or 0,
                str(pulse), str(cost_pulse), anchor_src)},
            {"name": "渠道库存月数上升且应收上升", "detail": "渠道库存月数未披露；应收账款 %s 亿元（%s 末 %s 亿元）、存货 %s 亿元（%s 末 %s 亿元）→ 证据不足，不触发" % (
                ("%.1f" % (bs.get(Q, {}).get("ACCOUNTS_RECE") / 1e8)) if bs.get(Q, {}).get("ACCOUNTS_RECE") is not None else "缺口",
                FY, ("%.1f" % (bs.get(f"{FY}-12-31", {}).get("ACCOUNTS_RECE") / 1e8)) if bs.get(f"{FY}-12-31", {}).get("ACCOUNTS_RECE") is not None else "缺口",
                ("%.1f" % (bs.get(Q, {}).get("INVENTORY") / 1e8)) if bs.get(Q, {}).get("INVENTORY") is not None else "缺口",
                FY, ("%.1f" % (bs.get(f"{FY}-12-31", {}).get("INVENTORY") / 1e8)) if bs.get(f"{FY}-12-31", {}).get("INVENTORY") is not None else "缺口")},
        ],
    }

    # ---------------- 11) 组装快照
    degraded = fetch.degraded_sources()
    generated = time.strftime("%Y-%m-%d %H:%M", time.localtime())
    if parent_cash is None and not ov_low:
        warnings.append("FY%d 母公司货币资金未录入 STATIC_DISCLOSURES → 1.1 第 6 条按缺口不成立（保守）。" % FY)
    if static_pending:
        warnings.append("年度静态常量未覆盖 FY%d：%s；已按缺口/保守口径处理，年报披露后请更新 fetch.STATIC_DISCLOSURES。" % (
            FY, "；".join(x["source"] for x in static_pending)))
    if dps_est:
        warnings.append("FY%d 年报已出但常规分红方案尚未录入（或为预披露），可持续股息率、派息率与覆盖倍数暂沿用 FY%d 常规 DPS %.4f 元估算；分红方案披露后自动切换。"
                        % (FY, DIV_FY, DPS))
        gaps.append({"item": "FY%d 常规分红方案未录入" % FY,
                     "why": "沿用 FY%d 常规 DPS %.4f 元估算可持续股息率、派息率、近 3 年覆盖与 D₁；预案披露后自动更新" % (DIV_FY, DPS)})
    if expansion_years:
        warnings.append("FY%s 判定为扩张期（资本开支/折旧摊销 >2 且有在建工程），维护性资本开支未拆开 → 按 13.1 校验口径不可用、1.1 不成立、D₁_现金 未取得（模型 B 作废），严格口径仅作参考。"
                        % "、".join(str(y) for y in expansion_years))
    snap = {
        "index": {"id": META["id"], "name": META["name"], "code": META["code"],
                  "industry": META["industry"], "scene": META["scene"],
                  "tagline": "消费收息 · B1 乳制品 · 质量 80 + 买点 20 · 模型 A/B 取低"},
        "asof": {"price_date": price_date, "price_time": qtime[8:10] + ":" + qtime[10:12] if len(qtime) >= 12 else None,
                 "report_period": Q, "report_kind": by_date.get(Q, {}).get("kind") or Q,
                 "report_notice": q_notice, "fy": FY, "div_fy": DIV_FY,
                 "generated_at": generated, "degraded": degraded, "static_pending": static_pending},
        "hero": {
            "price": _r(price, 2), "pct": _r(q.get("pct"), 2), "chg": _r(q.get("chg"), 2),
            "mktcap_yi": _r(q.get("mktcap_total_yi"), 1), "pb": _r(cur_pb, 2),
            "pe_ded": _r(cur_pe_ded, 2), "pe_quote": _r(q.get("pe_ttm"), 2),
            "yield": _r(sustain_yield, 2), "dps": _r(DPS, 4),
            "ttm_yield": _r(ttm_yield, 2), "avg3_yield": _r(avg3_yield, 2),
            "payout_ded": _r(payout_ded_pct, 1), "payout_np": _r(annual[FY]["payout_np"], 1),
            "buy_price": _r(buy_price, 2), "buy_src": buy_src, "gap_to_buy": _r(gap_to_buy, 2),
            "model_a": model_a.get("price"), "model_b": model_b.get("price") if model_b.get("valid") else None,
            "lower_bound": _r(lower_bound, 2), "lower_bound_years": lower_bound_years,
            "p52_low": _r(low_1y, 2), "p52_high": _r(high_1y, 2),
            "tranches": tranches, "tranches_n": tr_n,
            "sell15_price": _r(price * 1.15, 2) if price else None,
            "step": _r((vol_1y / math.sqrt(12.0)) * 100, 1) if vol_1y else None,
        },
        "verdict": {
            "tier": tier, "tone": tone, "tier_txt": tier_txt, "terminated": terminated,
            "term_reason": (("0.2 第 2 条规则%s" % ("一" if rule1 else "二")) if term_02_2
                            else ("；".join(term_extra) if term_extra else "")),
            "term_extra": term_extra, "table_c_1": table_c_1, "table_b_1": table_b_1,
            "quality": None if terminated else quality_capped,
            "quality_raw": None if terminated else quality, "quality_max": quality_max,
            "buy_score": None if terminated else buy_score_sum, "buy_max": buy_max,
            "downgrades": downgrades, "down_n": total_down, "tranches_n": tr_n,
            "can_buy": can_buy, "buy_price": _r(buy_price, 2),
            "sanwen": sanwen, "sanwen_n": sanwen_n,
            "warnings": warnings,
        },
        "checks": checks,
        "core": [
            {"k": "场景", "v": "B1 乳制品", "s": "%s（capex/折旧摊销 %.2f %s2）· 风险溢价 4.5%% · g 上限 3%% · 仅盈利脉冲/原奶成本红利改中周期" % (
                "扩张期" if annual[FY]["expansion"] else "成熟期",
                (annual[FY]["capex"] / annual[FY]["dep"]) if annual[FY]["dep"] else 0,
                ">" if annual[FY]["expansion"] else "<")},
            {"k": "现价 / 市值", "v": "¥%.2f" % price, "s": "总市值 %.0f 亿元 · 总股本 %.2f 亿股（仅 A 股价计）" % (q.get("mktcap_total_yi") or 0, shares_now / 1e8)},
            {"k": "可持续股息率", "v": "%.2f%%" % (sustain_yield or 0), "s": "FY%d 常规 DPS ¥%.4f（中期并入同年度）" % (FY, DPS)},
            {"k": "派息率（扣非）", "v": "%.1f%%" % (payout_ded_pct or 0), "s": "现金分红 %.1f 亿 ÷ 扣非 %.1f 亿；归母口径 %.1f%%" % (div_fy / 1e8, ded_fy / 1e8, annual[FY]["payout_np"] or 0)},
            {"k": "可建仓价", "v": ("¥%.2f" % buy_price) if buy_price is not None else "未取得",
             "s": "模型 A %s / 模型 B %s，取低（%s）" % (
                 ("¥%.2f" % model_a["price"]) if model_a.get("price") is not None else "未取得",
                 ("¥%.2f" % model_b["price"]) if model_b.get("price") is not None else "未取得",
                 buy_src or "—")},
            {"k": "分批挂单", "v": ("%d 档" % tr_n) if tr_n else "不建仓", "s": "权重 1:%s · 档距 %.1f%%（近 1 年波动 ÷ √12）· 按 10.3 降 %d 档" % (
                ":".join(str(i) for i in range(2, tr_n + 1)) if tr_n else "—",
                ((vol_1y / math.sqrt(12.0)) * 100 if vol_1y else 6.0), total_down)},
            {"k": "盈利脉冲 / 成本红利", "v": ("触发" if pulse_trig else "未触发"), "s": "销量 CAGR %.1f%% · 吨价 %+.1f%% · 单位成本 %+.1f%% · 毛利率 %+.1fpp → 利润锚 %s" % (
                (v_cagr5 or 0) * 100, (asp_yoy or 0) * 100, (unit_cost_yoy or 0) * 100, gm_up_pp or 0, anchor_src)},
            {"k": "TTM 扣非", "v": "%.1f 亿" % ((cur_ded or 0) / 1e8), "s": "同比 %+.1f%%；ROE(TTM 年化近似) %.2f%%" % (ttm.get("ded_yoy") or 0, by_date.get(Q, {}).get("roe") or 0)},
            {"k": "商誉 / 净资产", "v": "%.1f%%" % (gw_worse or 0), "s": "期初 %.1f%% / 期末 %.1f%%，取较差；>20%% 得 0 分" % (gw_start or 0, gw_ratio_end or 0)},
        ],
        "dividend": {
            "fy": FY, "dps": _r(DPS, 4), "yield": _r(sustain_yield, 2), "ttm_yield": _r(ttm_yield, 2),
            "ttm_dps": _r(ttm_dps, 4), "avg3_yield": _r(avg3_yield, 2),
            "payout_ded": _r(payout_ded_pct, 1), "payout_np": _r(annual[FY]["payout_np"], 1),
            "div_total_yi": _r(div_fy / 1e8, 2), "ded_yi": _r(ded_fy / 1e8, 2), "np_yi": _r(annual[FY]["np"] / 1e8, 2),
            "dgr5": _r(dps_5y_cagr * 100, 1) if dps_5y_cagr is not None else None,
            "dgr3": _r(dps_3y_cagr * 100, 1) if dps_3y_cagr is not None else None,
            "np_cagr5": _r(ded_np_5y_cagr * 100, 1) if ded_np_5y_cagr is not None else None,
            "rev_cagr5": _r(rev_cagr5 * 100, 1) if rev_cagr5 is not None else None,
            "cpi5": _r(cpi_5y_comp, 2), "cpi12": _r(cpi_last[1], 1) if cpi_last else None,
            "history": [{"fy": y, "dps": _r(annual[y]["dps"], 4) if annual[y]["dps"] is not None else None,
                         "div_total": _r(annual[y]["div_total"] / 1e8, 1) if annual[y]["div_total"] is not None else None,
                         "np": _r(annual[y]["np"] / 1e8, 1), "ded": _r(annual[y]["ded"] / 1e8, 1),
                         "payout_ded": _r(annual[y]["payout_ded"], 1), "payout_np": _r(annual[y]["payout_np"], 1)}
                        for y in range(FY - 9, FY + 1) if y in annual],
            "commit": DIV_COMMIT if commit_active else {},
            "commit_note": ("分红承诺：" + _commit_prefix + "；" + _commit_actual + "。") if (commit_active and commit_txt)
            else "未检索到明确比例的股东回报规划（按中性处理）。",
            "comps": div_comps,
        },
        "coverage": {
            "fy": FY,
            "years": [{"fy": y, "ocf": _r(annual[y]["ocf"] / 1e8, 1), "capex": _r(annual[y]["capex"] / 1e8, 1),
                       "dep": _r(annual[y]["dep"] / 1e8, 1), "fcf": _r(annual[y]["fcf"] / 1e8, 1),
                       "div": _r(annual[y]["div_total"] / 1e8, 1),
                       "cover": _r(_div(annual[y]["fcf"], annual[y]["div_total"]), 2)} for y in last5],
            "y3_fcf": _r(fcf3 / 1e8, 1), "y3_div": _r(div3 / 1e8, 1), "y3_ratio": _r(y3_ratio, 2),
            "pressure20": _r(p20cov, 2), "pressure30": _r(p30cov, 2), "extreme50": _r(e50_1, 2),
            "ocf_ni": [{"fy": y, "v": _r(annual[y]["ocf_ni"], 2)} for y in last5],
            "ocf_ni_avg": _r(_mean([annual[y]["ocf_ni"] for y in last5]), 2),
            "cash_ratio": [{"fy": y, "v": _r(annual[y]["cash_ratio"], 2)} for y in last5],
            "clab": clab_series,
            "inv_days": inv_days5, "ar_days": ar_days5,
            "expansion": annual[FY]["expansion"],
            "note": "%s；单位：亿元" % (
                "校验口径 = 严格口径 = 经营现金流净额 − 购建固定资产、无形资产和其他长期资产支付的现金（非扩张期，capex/折旧摊销 %.2f ≤2）" % (
                    (annual[FY]["capex"] / annual[FY]["dep"]) if annual[FY]["dep"] else 0)
                if not annual[FY]["expansion"] else
                "扩张期：校验口径需维护性资本开支，未从附注拆开 → 按 13.1 校验口径不可用、严格口径仅作参考（capex/折旧摊销 %.2f >2）" % (
                    (annual[FY]["capex"] / annual[FY]["dep"]) if annual[FY]["dep"] else 0)),
        },
        "valuation": {
            "pe_cur": _r(cur_pe_ded, 2), "pe_quote": _r(q.get("pe_ttm"), 2),
            "pe_center10": _r(pe_center_10, 2), "pe_center5": _r(pe_center_5, 2), "pe_used": _r(pe_used, 2),
            "pe_src": pe_src, "pe_years": len(valid_years), "pe_years_list": valid_years,
            "bubble_years": bubble_years, "pe_a_valid": pe_a_valid,
            "pe_ann": {y: _r(v, 2) for y, v in sorted(pe_ann.items())},
            "pe_pct5": _r((pe_pct5 or 0) * 100, 1), "pe_pct10": _r((pe_pct10 or 0) * 100, 1),
            "pb": _r(cur_pb, 2), "pb_pct5": _r((pb_pct5 or 0) * 100, 1),
            "yield_pct5": _r((yield_pct5 or 0) * 100, 1), "yield_pct10": _r((yield_pct10 or 0) * 100, 1),
            "yield_median5": _r(_median(yld_5), 2), "yield_median10": _r(_median(yld_10), 2),
            "modelA": model_a, "modelB": model_b,
            "anchor": {"value_yi": _r(anchor_val / 1e8, 2) if anchor_val else None, "src": anchor_src,
                       "gross_yi": _r(anchor_gross / 1e8, 2) if anchor_gross else None,
                       "current_yi": _r(ttm_ded_restored / 1e8, 2) if ttm_ded_restored is not None else None,
                       "current_gross_yi": _r(cur_ded / 1e8, 2) if cur_ded else None,
                       "median5_yi": _r(ded5_median_restored / 1e8, 2) if ded5_median_restored is not None else None,
                       "median5_gross_yi": _r(ded5_median / 1e8, 2) if ded5_median else None,
                       "eps": _r(anchor_eps, 3), "eps_gross": _r(anchor_eps_gross, 3) if anchor_eps_gross else None,
                       "alt_price": buy_price_alt},
            "subsidy": subsidy,
            "buy_price": _r(buy_price, 2), "buy_src": buy_src,
            "lower_bound": _r(lower_bound, 2), "lower_bound_years": lower_bound_years,
            "ma": ma, "vol_1y": _r((vol_1y or 0) * 100, 1), "vol_3y": _r((vol_3y or 0) * 100, 1),
            "drawdown": _r(drawdown, 1), "high_1y": _r(high_1y, 2),
            "avg_amt_yi": _r(avg_amt_yi, 2),
            "note": "模型 A 中枢 PE 仅取 2020 年收入准则切换后的完整年度（%s）；2016–2019 不混入。PE = 月末总市值 ÷ 最近可得 TTM 扣非归母净利润。" % "、".join(valid_years),
        },
        "cycle": {
            "pulse": pulse, "cost_pulse": cost_pulse, "pulse_trig": pulse_trig,
            "gm_up_pp": _r(gm_up_pp, 2) if gm_up_pp is not None else None,
            "unit_cost_yoy": _r(unit_cost_yoy * 100, 1) if unit_cost_yoy is not None else None,
            "asp_yoy": _r(asp_yoy * 100, 1) if asp_yoy is not None else None,
            "profit_anchor": {"value_yi": _r(anchor_val / 1e8, 2) if anchor_val else None, "src": anchor_src,
                              "current_ttm_yi": _r(ttm_ded_restored / 1e8, 2) if ttm_ded_restored is not None else None,
                              "current_ttm_gross_yi": _r(cur_ded / 1e8, 2) if cur_ded else None,
                              "fy_yi": _r(annual[FY].get("ded_restored") / 1e8, 2) if annual[FY].get("ded_restored") else _r(annual[FY]["ded"] / 1e8, 2),
                              "median5_yi": _r(ded5_median_restored / 1e8, 2) if ded5_median_restored is not None else None,
                              "median5_gross_yi": _r(ded5_median / 1e8, 2) if ded5_median else None,
                              "alt_price": buy_price_alt},
            "sanwen": sanwen, "sanwen_n": sanwen_n,
            "price_fail": price_fail, "demand_fail": demand_fail, "channel_fail": channel_fail,
            "volume": [{"fy": y, "v": vol[y], "yoy": _r(v_growth.get(y) * 100, 1) if y in v_growth else None,
                        "asp": _r(asp.get(y), 0) if asp.get(y) else None,
                        "asp_yoy": _r(asp_growth.get(y) * 100, 1) if y in asp_growth else None} for y in v_years],
            "industry": [{"year": y, "v": ind[y]["v"], "yoy": ind[y].get("yoy")} for y in ind_years],
            "source": "伊利股份 FY%d–FY%d 年度报告 产销量情况分析表（液体乳销量，万吨）；液体乳分部收入/毛利率取主营构成" % (v_years[0], v_years[-1]) if v_years else "伊利股份年度报告 产销量情况分析表（液体乳销量，万吨）；液体乳分部收入/毛利率取主营构成",
            "note": "B1 乳制品无高位/低位景气开关、无「最赚钱时误入」；盈利脉冲（当年还原后扣非 > 近 5 年中位数×1.3）或原奶成本红利（液体乳分部毛利率上升且吨价未升、单位成本下降）→ 改中周期（近 5 年还原后扣非中位数），不降档。FY%d 奶粉及奶制品占营收 %s <30%%，G8 不触发。" % (
                FY, ("%.2f%%" % infant_share_pct) if infant_share_pct is not None else "缺口"),
        },
        "score": {"groups": groups, "items": items, "quality": quality_capped, "quality_raw": quality,
                  "quality_max": quality_max, "buy": buy_score_sum, "buy_max": buy_max},
        "safety": {
            "asset_liab": _r(fy_a["debt_ratio"], 1),
            "int_debt_all": _r(fy_a["int_all"] / 1e8, 1), "int_debt_ex_lease": _r(fy_a["int_ex_lease"] / 1e8, 1),
            "int_ratio_all": _r(int_ratio_all, 2), "int_ratio_ex_lease": _r((fy_a["int_ratio_ex_lease"] or 0) * 100, 2),
            "cash": _r(fy_a["cash"] / 1e8, 1), "net_cash": _r(net_cash, 1),
            "current_ratio": _r(cur_ratio, 2), "quick_ratio": _r(quick_ratio, 2),
            "goodwill": _r(gw_cur / 1e8, 1), "goodwill_start": _r(gw_start, 1), "goodwill_end": _r(gw_ratio_end, 1),
            "goodwill_used": _r(gw_worse, 1),
            "guarantee": _r(guar, 2), "guarantee_ratio": _r(guar_ratio, 1),
            "other_rec": _r(fy_a["other_rec"] / 1e8, 1), "other_rec_ratio": _r(other_rec_ratio, 1),
            "audit": "; ".join(audit_txt),
            "avg_amt_yi": _r(avg_amt_yi, 2), "liq_thr": liq_thr, "mktcap_yi": _r(q.get("mktcap_total_yi"), 0),
            "p11": [{"k": x["k"], "name": x["name"], "value": x["value"], "pass": x["pass"], "detail": x["detail"]} for x in one_one],
            "p11_all": one_one_all,
            "segments": seg, "overseas_ratio": _r((overseas_ratio or 0) * 100, 1), "parent_cash": parent_cash,
        },
        "profit": {
            "ttm": ttm,
            "history": [{"fy": y, "rev": _r(annual[y]["rev"] / 1e8, 1), "np": _r(annual[y]["np"] / 1e8, 1),
                         "ded": _r(annual[y]["ded"] / 1e8, 1), "ded_ratio": _r(annual[y]["ded_ratio"], 1),
                         "roe": _r(annual[y]["roe"], 2), "gross": _r(annual[y]["gross_margin"], 2),
                         "sale_exp": _r(annual[y]["sale_exp_ratio"], 2), "gap": _r(annual[y]["gross_sale_gap"], 2),
                         "ocf": _r(annual[y]["ocf"] / 1e8, 1), "capex": _r(annual[y]["capex"] / 1e8, 1),
                         "eps": _r(annual[y]["ded_eps"], 2), "dps": _r(annual[y]["dps"], 4)}
                        for y in last5],
            "vol": vol_series,
            "vol_cagr5": _r((v_cagr5 or 0) * 100, 1) if v_cagr5 is not None else None,
            "consensus": {"orgs": cons.get("orgs"), "buy": cons.get("buy"), "add": cons.get("add"),
                          "years": cons.get("years"), "cagr": _r((cons_cagr or 0) * 100, 2) if cons_cagr is not None else None,
                          "note": "东财一致预期为归母 EPS（%s 家机构），以 %sA→%sE EPS 计算 CAGR；扣非口径未单独披露，按近似处理（FY%d 扣非占比 %s%%）" % (
                              cons.get("orgs") or "—", cons_y0 or "—", cons_y1 or "—", FY, _r(annual[FY]["ded_ratio"], 1) if annual[FY]["ded_ratio"] is not None else "—")},
            "sanwen_note": sanwen_note,
        },
        "events": {"reports": ev_rep, "dividends": ev_div, "announcements": anns[:12]},
        "gaps": gaps,
        "notes": [
            "只覆盖 A 股：行情、估值、分红均按 A 股口径；市值按 A 股收盘价 × 总股本计（统一估值口径）。",
            "可持续股息率 = 最近完整会计年度（FY%d）常规每股股息 ÷ 现价；FY%d 常规 DPS %.4f 元（%s）；TTM 股息率仅作附注。" % (
                DIV_FY, DIV_FY, DPS,
                ("FY%d 分红方案未录入，沿用该年度 DPS（估算）" % FY) if dps_est else
                ("、".join(("中期 %.4f 元" if c["interim"] else "末期 %.4f 元") % c["dps"]
                          for c in sorted([x for x in div_comps if x["fy"] == DIV_FY],
                                          key=lambda x: (x["interim"] is False, x["ex_date"] or ""))) or "—")),
            "覆盖倍数、1.1、压力测试、D₁_现金统一使用 13.1 校验口径（非扩张期 = 严格口径 = OCF − 购建长期资产）；每股指标（EPS、每股 FCF、D₁_现金）按当前总股本 %.2f 亿股计（a_main 无逐年股本，见缺口）。" % (shares_now / 1e8),
            "「利润锚」按 9.0（B1）：先按 13.9 还原补贴（计入扣非的补贴未单列，按 0 还原）；盈利脉冲（当年还原后扣非 > 近 5 年中位数 ×1.3）或原奶成本红利（液体乳分部毛利率上升且吨价未升、单位成本下降）→ 用近 5 年还原后扣非中位数（中周期）；否则用最新 TTM 还原后扣非；B1 无高位/低位景气开关与最赚钱时误入。当前锚 %.2f 亿元（%s）；当年 TTM 还原后 %.2f 亿元（含补贴 %.2f）、近 5 年还原后中位 %.2f 亿元（含补贴 %.2f）。" % (
                (anchor_val or 0) / 1e8, anchor_src, (ttm_ded_restored or 0) / 1e8, (cur_ded or 0) / 1e8,
                (ded5_median_restored or 0) / 1e8, (ded5_median or 0) / 1e8),
            "补贴还原（13.9）：年报政府补助主要计入非经常性损益（FY%d %s），计入扣非的补贴未单列 → 按缺口不估算、还原=0（含补贴价 = 还原价）；TTM 其他收益 %.2f 亿元%s。" % (
                FY, ("%.2f 亿" % gov_nonrec_yi) if gov_nonrec_yi is not None else "缺口", subsidy.get("ttm_other_yi") or 0, sub_tail),
            "B1 场景卡：液体乳量（万吨）、吨价（元/吨）、单位成本分开列示，液奶与奶粉分部列示；价格失败只依 0.3 同规格提价标记，不另设吨价门槛；盈利脉冲与原奶成本红利不降档、只把利润锚切到中周期。",
            "动态更新：行情、财务报告（含季报/半年报/年报）、分红、K 线、10Y 国债、CPI、公告按缓存 TTL 自动刷新；液体乳销量、质押率、担保、受限资金、客户集中度等为年度静态披露（fetch.STATIC_DISCLOSURES），需在年报发布后更新一次，未更新时在 asof.static_pending / 缺口 中逐项标注；一致预期为 %s 抓取快照（至少 2 家机构才构成合格预期，早于该日的历史时点按缺口不触发 G6/G7）。公告检索窗口 %s。" % (CONSENSUS_ASOF, ann_span),
        ],
    }
    if terminated:
        snap["core"] = [c for c in snap["core"] if c["k"] not in ("可建仓价", "分批挂单")]
        if term_02_2:
            _term_s = "近 3 年分红 %.2f 亿 > FCF %.2f 亿，覆盖 %s → 不打分、不出分档" % (
                (div3 or 0) / 1e8, (fcf3 or 0) / 1e8,
                "/".join(("%.2f" % c) if c is not None else "缺口" for c in cov3_years))
        else:
            _term_s = "；".join(term_extra) + " → 不打分、不出分档"
        snap["core"].insert(1, {"k": "终止项", "v": "终止分析", "s": _term_s})
    return _clean(snap)


def n_tranches(plan):
    if plan <= 0:
        return 0
    if plan <= 5:
        return 4
    if plan <= 10:
        return 5
    return 6


def _clean(obj):
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(x) for x in obj]
    return obj


def main():
    s = build()
    v = s["verdict"]
    print("asof", s["asof"]["price_date"], "|", v["tier"], "| quality", v["quality"], "| buy", v["buy_score"],
          "| buy_price", s["hero"]["buy_price"], "| A", s["hero"]["model_a"], "| B", s["hero"]["model_b"],
          "| tranches", s["hero"]["tranches_n"])


if __name__ == "__main__":
    main()
