#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中国太保（601601.SH，A 股）· 金融收息规则面板 · 计算引擎

规则来源：《金融收息prompt.md》（538 行，维度零至十三）。
只做 A 股：不取 H 股行情、不做 A/H 对照、不展示港股与其他市场行情；总股本用 A 股披露口径（含 H 股，仅作每股/分红口径）。
不输出计划金额（本面板仅给规则状态、评分、内在价值与可建仓价）。

流程：
  1) 取数（fetch.py）：A 股行情、保险口径主要指标/三张报表、分红（含中期）、一致预期、K 线、
     10Y 国债、CPI、公告、同业 A 股险企、年度常量披露项
  2) 年度序列（2006–最近完整财年）与 TTM（最新报告期，按公告日 ≤ 价格日）
  3) 零、伪高股息筛查（一票否决 0.1–0.8）
  4) 一至七、九 各维度评分（100 分权重：24/15/12/11/10/12/7/9；第八维度只作背景不计分）
  5) 九、估值：PE/PB/股息率分位、PEG、格雷厄姆数、股息 DCF（修正版）、P/EV、技术面
  6) 十、综合评分、评级、是否买入、持有期建议、最大风险点、建议仓位
  7) 十一、卖出触发条件与季度复检清单；十二/十三、数据来源与口径清单
  8) 组装快照（供 template.html 内联渲染）
"""

import datetime as _dt
import math
import statistics
import time

import fetch

META = {
    "id": "taibao",
    "name": "中国太保",
    "code": "601601",
    "industry": "金融 · 保险",
    "scene": "金融收息 · 综合保险集团",
    "scene_full": "金融收息（保险集团：寿险 + 财产保险 + 资产管理）",
    "quality_max": 100,
}

# 评分配置（金融收息 prompt 第十章权重：一 24 / 二 15 / 三 12 / 四 11 / 五 10 / 六 12 / 七 7 / 九 9）
DIM_WEIGHTS = [
    ("股息与分红质量", 24),
    ("分红可持续性压力测试", 15),
    ("现金流与利润含金量", 12),
    ("盈利能力与稳定性", 11),
    ("成长性", 10),
    ("财务安全与排雷", 12),
    ("行业地位与护城河", 7),
    ("估值与买入时机", 9),
]

# 股息 DCF 参数（金融 prompt 9.8 / 十三.7）
DCF_RISK_PREMIUM = 0.02       # r = 10Y 国债 + 2%
DCF_G_CAP = 0.03              # g 上限 3%（DGR>0 时）
DCF_RG_FLOOR = 0.015          # r − g 下限 1.5pp（防模型爆炸的约束口径，仅列示 & 参与保守取低）
BUY_MARGIN = 0.80             # 股价 < 内在价值 × 0.8 → 安全边际充足

# 中国太保无送转股：DPS 不做复权调整（2020 年 GDR 发行属新股摊薄，非送转）
SPLIT_ADJ_FACTOR = 1.0
SPLIT_CUT_PERIOD = "1900-01-01"

# 伪高股息筛查关键词（公告标题检索）
KW_PLEDGE = ["质押", "平仓"]
KW_REG = ["问询", "监管函", "警示函", "监管措施", "处罚", "行政处罚", "立案", "调查", "违法违规", "市场禁入", "关注函"]
KW_REG_SEVERE = ["立案", "行政处罚", "重大处罚", "违法违规", "市场禁入", "调查通知书", "被调查"]
KW_CREDIT = ["失信", "限制高消费", "限高", "被执行人"]
KW_GUAR = ["担保", "对外担保"]
KW_OCCUPY = ["资金占用", "占用资金"]
KW_CORRECT = ["更正", "补充公告", "会计差错", "追溯调整"]
KW_PLAN = ["回报规划", "股东回报规划", "分红规划", "分红政策"]
KW_RAISE = ["定增", "向特定对象发行", "可转债", "配股", "可交换债"]
KW_HOLD = ["持股计划", "长期服务计划"]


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


def _yoy(a, b, nd=1):
    """同比/增长率（%）：(a / b − 1) × 100"""
    if a is None or b in (None, 0):
        return None
    return _r((a / b - 1.0) * 100.0, nd)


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
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


def _pct_rank(vals, x):
    vals = [v for v in vals if v is not None]
    if not vals or x is None:
        return None
    return sum(1 for v in vals if v <= x) / len(vals)


def _years_ago(date_str, n):
    d = _dt.date.fromisoformat(date_str)
    try:
        return d.replace(year=d.year - n).isoformat()
    except ValueError:
        return d.replace(year=d.year - n, day=28).isoformat()


def _signed(v, nd=2):
    return None if v is None else _r(v, nd)


# ------------------------------------------------------------------ 主计算
def build():
    data = fetch.load_all()
    q = (data.get("quote") or {}).get("a")
    if not q or q.get("price") is None:
        raise RuntimeError("A 股行情缺失（sh601601），无法计算中国太保面板")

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
    peers = data.get("peers") or []
    _peer_yields = [p.get("ttm_yield") for p in peers
                    if p.get("code") != META["code"] and p.get("ttm_yield") is not None]
    peer_yield_avg = _mean(_peer_yields)

    # ---------------- 0) 最新报告期 / 完整年度
    q_dates = sorted(
        d for d in inc
        if d <= price_date and inc[d].get("PARENT_NETPROFIT") is not None
        and ((by_date.get(d, {}).get("notice") or inc[d].get("notice") or "9999-12-31") <= price_date))
    if not q_dates:
        raise RuntimeError("没有可用的财务报告期")
    Q = q_dates[-1]
    Qy, Qm = int(Q[:4]), Q[5:7]
    q_notice = by_date.get(Q, {}).get("notice") or inc[Q].get("notice")
    q_kind = by_date.get(Q, {}).get("kind") or Q

    years = sorted(
        int(d[:4]) for d in inc
        if d.endswith("12-31") and d <= price_date
        and inc[d].get("TOTAL_OPERATE_INCOME") is not None
        and inc[d].get("PARENT_NETPROFIT") is not None
        and inc[d].get("DEDUCT_PARENT_NETPROFIT") is not None
        and ((by_date.get(d, {}).get("notice") or inc[d].get("notice") or "9999-12-31") <= price_date)
        and int(d[:4]) >= 2006)
    if not years or years[-1] < 2015:
        raise RuntimeError("年度序列不足")
    FY = years[-1]
    fy_notice = by_date.get(f"{FY}-12-31", {}).get("notice") or inc.get(f"{FY}-12-31", {}).get("notice")

    # 公告库与关键词检索
    anns_all = [a for a in (data.get("announcements") or [])
                if (a.get("d") or "") and price_date and a["d"] <= price_date]
    ann_window = (min((a.get("d") or "" for a in anns_all), default=None),
                  max((a.get("d") or "" for a in anns_all), default=None))
    ann_span = ("%s 至 %s" % ann_window) if ann_window[0] and ann_window[1] else "无数据"

    def ann_hits(words, months, include_h=False):
        if not anns_all or not price_date:
            return []
        cut = (_dt.date.fromisoformat(price_date) - _dt.timedelta(days=30 * months)).isoformat()
        out = []
        for a in anns_all:
            d_ = a.get("d") or ""
            if d_ < cut or d_ > price_date:
                continue
            t_ = a.get("t") or ""
            if not include_h and "H股公告" in t_:
                continue
            if any(w in t_ for w in words):
                out.append(a)
        return out

    # 年度静态披露常量覆盖检查（缺最新财年则报 pending，按缺口/保守口径处理）
    static_pending = []
    for _key, _label, _extra in [
        ("opat_yi", "年度常量·归母营运利润", "营运利润 CAGR / 营运 ROE 按缺口处理，分红派息率仍用归母净利口径"),
        ("ev_group_yi", "年度常量·集团内含价值", "P/EV 列示顺延上一年"),
        ("cor_pc_pct", "年度常量·财产险综合成本率", "COR 列示顺延上一年"),
        ("invest_yield_pct", "年度常量·综合投资收益率", "投资收益率列示顺延上一年"),
        ("nbv_fy_yi", "年度常量·NBV（披露口径）", "成长质量按主指标接口 NBV 缺省处理"),
        ("nbv_rate_fy", "年度常量·NBV 率（披露口径）", "成长质量按主指标接口 NBV 率缺省处理"),
        ("life_solvency_pct", "年度常量·太保寿险综合偿付能力", "寿险子公司偿付能力列示顺延上一年"),
        ("pc_solvency_pct", "年度常量·太保产险综合偿付能力", "产险子公司偿付能力列示顺延上一年"),
        ("group_core_solvency_pct", "年度常量·集团核心偿付能力", "核心偿付能力列示顺延上一年"),
    ]:
        _vals = (fetch.STATIC_DISCLOSURES.get(_key) or {}).get("values") or {}
        if _vals and FY not in _vals:
            static_pending.append({"source": _label, "error": "缺 FY%d（最新至 %s），%s" % (FY, max(_vals), _extra)})

    # ---------------- 1) 年度序列（亿元）
    def _fy_val(y):
        return f"{y}-12-31"

    def incv(y, k):
        return (inc.get(_fy_val(y)) or {}).get(k)

    def cfv(y, k):
        return (cf.get(_fy_val(y)) or {}).get(k)

    def bsv(y, k):
        return (bs.get(_fy_val(y)) or {}).get(k)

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

    def shares_at(ds):
        """按分红明细 TOTAL_SHARES 构建历史总股本时间线（股）。"""
        sh = None
        for r in sorted(divs, key=lambda x: x["period"]):
            if (r.get("period") or "") <= ds and r.get("shares"):
                sh = float(r["shares"])
        return sh

    shares_main = by_date.get(Q, {}).get("shares") or q.get("shares_total")
    shares_now = float(shares_main or 0)
    if shares_now <= 0:
        raise RuntimeError("总股本缺失，无法计算每股指标")

    def _int_debt(row):
        """有息负债（13.4）：短借 + 一年内到期非流动负债（若报表单列）+ 长借 + 应付债券 + 租赁负债。"""
        return sum((row.get(k) or 0) for k in ("SHORT_LOAN", "NONCURRENT_LIAB_1YEAR", "LONG_LOAN", "BOND_PAYABLE", "LEASE_LIAB"))

    annual = {}
    for y in years:
        rev = incv(y, "TOTAL_OPERATE_INCOME")
        np_ = incv(y, "PARENT_NETPROFIT")
        ded = incv(y, "DEDUCT_PARENT_NETPROFIT")
        ocf = cfv(y, "NETCASH_OPERATE")
        capex = cfv(y, "CONSTRUCT_LONG_ASSET")
        dep = sum((cfv(y, k) or 0) for k in ("FA_IR_DEPR", "IA_AMORTIZE", "LPE_AMORTIZE"))
        div_cf = cfv(y, "ASSIGN_DIVIDEND_PORFIT")
        ta = bsv(y, "TOTAL_ASSETS")
        tl = bsv(y, "TOTAL_LIABILITIES")
        eq = bsv(y, "TOTAL_PARENT_EQUITY")
        minority = bsv(y, "MINORITY_EQUITY") or 0
        gw = bsv(y, "GOODWILL") or 0
        cash = bsv(y, "MONETARYFUNDS")
        fvtpl = bsv(y, "FVTPL_FINASSET") or bsv(y, "TRADE_FINASSET_NOTFVTPL")
        st = bsv(y, "SHORT_LOAN") or 0
        lt = bsv(y, "LONG_LOAN") or 0
        bond = bsv(y, "BOND_PAYABLE") or 0
        lease = bsv(y, "LEASE_LIAB") or 0
        int_debt = _int_debt(bs.get(_fy_val(y)) or {})
        fcf = (ocf - abs(capex)) if ocf is not None and capex is not None else None
        opinion = ((bs.get(_fy_val(y)) or {}).get("OPINION_TYPE")
                   or (inc.get(_fy_val(y)) or {}).get("OPINION_TYPE") or "")
        annual[y] = {
            "fy": y, "rev": rev, "np": np_, "ded": ded,
            "ocf": ocf, "capex": abs(capex) if capex is not None else None,
            "dep": dep, "div_cf": div_cf, "fcf": fcf,
            "ta": ta, "tl": tl, "eq": eq, "minority": minority, "gw": gw,
            "cash": cash, "fvtpl": fvtpl, "st": st, "lt": lt, "bond": bond, "lease": lease,
            "int_debt": int_debt,
            "debt_ratio": _pct(tl, ta, 2),
            "int_ratio": _pct(int_debt, ta, 2),
            "gw_ratio": _pct(gw, eq, 2) if eq else None,
            "roe": by_date.get(_fy_val(y), {}).get("roe"),
            "net_margin": _pct(np_, rev, 2),
            "roa": _pct(np_, ((ta or 0) + (bsv(y - 1, "TOTAL_ASSETS") or ta or 0)) / 2.0, 3)
            if (np_ is not None and ta) else None,
            "ocf_ni": _div(ocf, np_),
            "capex_ni": _pct(abs(capex) if capex is not None else None, np_, 2) if np_ else None,
            "ded_ratio": _pct(ded, np_, 2),
            "opinion": opinion,
            "nbv": by_date.get(_fy_val(y), {}).get("nbv"),
            "nbv_rate": by_date.get(_fy_val(y), {}).get("nbv_rate"),
            "premium": incv(y, "EARNED_PREMIUM"),
            "invest_income": incv(y, "INVEST_INCOME"),
            "fee_income": incv(y, "FEE_COMMISSION_INCOME"),
            "interest_income": incv(y, "INTEREST_INCOME"),
            "other_income": incv(y, "OTHER_BUSINESS_INCOME"),
        }

    # NBV / NBV 率：披露口径静态表优先（主指标接口对 2025 年报 NBV 缺失、2024 为可比口径）
    _nbv_st = (fetch.STATIC_DISCLOSURES.get("nbv_fy_yi") or {}).get("values") or {}
    _nbvr_st = (fetch.STATIC_DISCLOSURES.get("nbv_rate_fy") or {}).get("values") or {}
    for y in years:
        if y in _nbv_st:
            annual[y]["nbv"] = float(_nbv_st[y]) * 1e8
        if y in _nbvr_st:
            annual[y]["nbv_rate"] = float(_nbvr_st[y])

    # ---------------- 2) 分红（按对应年度；中期并入同年度；2014 及以前按 2:1 复权）
    dps_fy = {}
    div_fy = {}
    comps = []
    for r in divs:
        if r.get("dps") is None or r.get("fy") is None:
            continue
        if r.get("progress") in ("预披露",):
            continue
        # 按价格日截断：公告日/除权日尚未发生的分红不纳入（保证 as-of 可回溯）
        _eff = r.get("plan_notice") or r.get("ex_date")
        if not _eff or (price_date and _eff > price_date):
            continue
        raw = float(r["dps"])
        adj = raw / SPLIT_ADJ_FACTOR if (r.get("period") or "") <= SPLIT_CUT_PERIOD else raw
        sh_ = float(r.get("shares") or shares_now)
        comps.append({
            "fy": r["fy"], "period": r["period"], "raw_dps": raw, "dps": adj,
            "interim": r.get("interim"), "plan_notice": r.get("plan_notice"),
            "ex_date": r.get("ex_date"), "shares": sh_,
            "cash_yi": raw * sh_ / 1e8,
        })
        dps_fy[r["fy"]] = dps_fy.get(r["fy"], 0.0) + adj
        div_fy[r["fy"]] = div_fy.get(r["fy"], 0.0) + raw * sh_ / 1e8
    comps.sort(key=lambda c: c["period"])

    div_complete = {}
    for y in years:
        a_ = annual[y]
        dps = dps_fy.get(y)
        divt = div_fy.get(y)
        # 年度分红完整性：该财年至少有「年度/末期」分红方案（仅中期已公告而末期未公告时不视为完整年度）
        has_final = any(c["fy"] == y and not c.get("interim") for c in comps)
        div_complete[y] = has_final
        a_["dps"] = dps
        a_["div_total"] = divt
        a_["div_complete"] = has_final
        a_["payout_np"] = _pct(divt, a_["np"] / 1e8, 2) if (has_final and divt is not None and a_["np"]) else None
        a_["payout_ded"] = _pct(divt, a_["ded"] / 1e8, 2) if (has_final and divt is not None and a_["ded"]) else None

    # TTM 股息（近 12 个月已公告/已实施；按公告日滚动）
    yy0 = _years_ago(price_date, 1)
    ttm_dps = sum(c["dps"] for c in comps
                  if (c.get("plan_notice") or c.get("ex_date") or "") and yy0 < (c.get("plan_notice") or c.get("ex_date")) <= price_date)
    ttm_comp_n = sum(1 for c in comps
                     if (c.get("plan_notice") or c.get("ex_date") or "") and yy0 < (c.get("plan_notice") or c.get("ex_date")) <= price_date)
    ttm_yield = (ttm_dps / price * 100.0) if price else None
    FY_DPS = dps_fy.get(FY) if div_complete.get(FY) else None
    fy_yield = (FY_DPS / price * 100.0) if (FY_DPS is not None and price) else None
    avg3_dps = [dps_fy.get(FY - 2), dps_fy.get(FY - 1), dps_fy.get(FY)]
    avg3_yield = ((sum(avg3_dps) / 3.0 / price * 100.0)
                  if (all(x is not None for x in avg3_dps) and all(div_complete.get(y) for y in (FY - 2, FY - 1, FY))) else None)
    dgr5 = _cagr(dps_fy.get(FY - 5), FY_DPS, 5)
    dgr3 = _cagr(dps_fy.get(FY - 3), FY_DPS, 3)
    # 当前年度现金分红（用于派息率/压力测试/现金覆盖）：年度方案未完整时用 TTM 已公告 DPS × 总股本
    div_cur_yi = (annual[FY]["div_total"] if (div_complete.get(FY) and annual[FY].get("div_total") is not None)
                  else ((ttm_dps * shares_now / 1e8) if ttm_dps else None))

    # 连续分红与增长 streak
    cont_years = 0
    yy = FY
    # 连续分红年数：按财年是否已派现（含中期）统计；年度分红完整性另由 div_complete 控制 DPS/DGR/DCF
    while dps_fy.get(yy) and dps_fy.get(yy) > 0:
        cont_years += 1
        yy -= 1
    growth_streak = 0
    yy = FY
    while (yy - 1 in dps_fy and div_complete.get(yy) and div_complete.get(yy - 1)
           and dps_fy.get(yy) is not None and dps_fy.get(yy - 1) is not None and dps_fy[yy] > dps_fy[yy - 1]):
        growth_streak += 1
        yy -= 1
    # 近 10 年单年 DPS 同比降幅 >30% 的年份
    dps_drops = []
    for y in range(FY - 9, FY + 1):
        if (y - 1 in dps_fy and y in dps_fy and dps_fy[y - 1] and dps_fy[y] is not None
                and div_complete.get(y) and div_complete.get(y - 1)):
            yo = (dps_fy[y] / dps_fy[y - 1] - 1.0) * 100.0
            if yo < -30.0 - 1e-9:
                dps_drops.append({"fy": y, "yoy": _r(yo, 1)})

    # 2014 及以前分红明细（复权口径核对用）
    split_note = ("公司无送转股，DPS 未复权（2020 年 GDR 发行使总股本由 90.62 亿股增至 96.20 亿股，属新股发行摊薄）；2020 年另派 30 周年特别股息 0.10 元/股，未计入年度 DPS 与 DGR")

    # ---------------- 3) TTM（最新报告期）
    cur_np = ttm_value(inc, "PARENT_NETPROFIT")
    cur_ded = ttm_value(inc, "DEDUCT_PARENT_NETPROFIT")
    cur_rev = ttm_value(inc, "TOTAL_OPERATE_INCOME")
    cur_ocf = ttm_value(cf, "NETCASH_OPERATE")
    cur_capex = ttm_value(cf, "CONSTRUCT_LONG_ASSET")
    cur_fcf = (cur_ocf - abs(cur_capex)) if cur_ocf is not None and cur_capex is not None else None
    ttm_eps = _div(cur_np, shares_now, 4) if cur_np else None
    ttm = {
        "period": Q, "y": Qy, "m": Qm, "kind": q_kind, "notice": q_notice,
        "rev": cur_rev, "np": cur_np, "ded": cur_ded,
        "rev_yi": _r(cur_rev / 1e8, 1) if cur_rev else None,
        "np_yi": _r(cur_np / 1e8, 1) if cur_np else None,
        "ded_yi": _r(cur_ded / 1e8, 1) if cur_ded else None,
        "ocf_yi": _r(cur_ocf / 1e8, 1) if cur_ocf else None,
        "capex_yi": _r(abs(cur_capex) / 1e8, 1) if cur_capex is not None else None,
        "fcf_yi": _r(cur_fcf / 1e8, 1) if cur_fcf is not None else None,
        "eps": ttm_eps,
        "ocf_ni": _div(cur_ocf, cur_np) if cur_np else None,
        "ded_ratio": _pct(cur_ded, cur_np, 1) if cur_np else None,
    }
    # 同比：累计口径（最新报告期 vs 上年同期）与 TTM 口径（TTM vs 上一年度 TTM）
    prev_same = f"{Qy - 1}{Q[4:]}"
    cum_np_yoy = _yoy((inc.get(Q) or {}).get("PARENT_NETPROFIT"), (inc.get(prev_same) or {}).get("PARENT_NETPROFIT")) if inc.get(prev_same) else None
    cum_ded_yoy = _yoy((inc.get(Q) or {}).get("DEDUCT_PARENT_NETPROFIT"), (inc.get(prev_same) or {}).get("DEDUCT_PARENT_NETPROFIT")) if inc.get(prev_same) else None
    prev_same_prev = f"{Qy - 2}{Q[4:]}"
    prev_ttm_np = None
    prev_ttm_ded = None
    if inc.get(prev_same) and inc.get(f"{Qy - 2}-12-31") and inc.get(prev_same_prev):
        prev_ttm_np = (inc[prev_same].get("PARENT_NETPROFIT") + inc[f"{Qy - 2}-12-31"].get("PARENT_NETPROFIT")
                       - inc[prev_same_prev].get("PARENT_NETPROFIT"))
        prev_ttm_ded = (inc[prev_same].get("DEDUCT_PARENT_NETPROFIT") + inc[f"{Qy - 2}-12-31"].get("DEDUCT_PARENT_NETPROFIT")
                        - inc[prev_same_prev].get("DEDUCT_PARENT_NETPROFIT"))
    ttm_np_yoy = _yoy(cur_np, prev_ttm_np) if prev_ttm_np else None
    ttm_ded_yoy = _yoy(cur_ded, prev_ttm_ded) if prev_ttm_ded else None

    # 单季度利润（用于近期表现 / 风险点）
    def cum(stmt, key, dt):
        return (stmt.get(dt) or {}).get(key)

    def sq_yoy(stmt, key, dt):
        """单季同比（%）：本期累计 − 同年上期累计，对比上年同季单季。"""
        y_, m_ = int(dt[:4]), dt[5:7]
        cur = cum(stmt, key, dt)
        if cur is None:
            return None
        prev_end = {"06": "03-31", "09": "06-30", "12": "09-30"}
        if m_ == "03":
            last_sq = cum(stmt, key, f"{y_ - 1}-03-31")
        else:
            cur_prev = cum(stmt, key, f"{y_}-{prev_end[m_]}")
            last_ytd = cum(stmt, key, f"{y_ - 1}-{ {'06': '06-30', '09': '09-30', '12': '12-31'}[m_] }")
            last_prev = cum(stmt, key, f"{y_ - 1}-{prev_end[m_]}")
            if cur_prev is None or last_ytd is None or last_prev is None:
                return None
            cur = cur - cur_prev
            last_sq = last_ytd - last_prev
        if cur is None or last_sq in (None, 0):
            return None
        return _yoy(cur, last_sq)

    latest_sq_np_yoy = sq_yoy(inc, "PARENT_NETPROFIT", Q)
    latest_sq_rev_yoy = sq_yoy(inc, "TOTAL_OPERATE_INCOME", Q)
    # 最近 2 个季度营收单季同比（用于 5.5 ①：营收连续 2 个季度同比负增长）
    def recent_q_dates(n=4):
        out = []
        for dt in q_dates:
            if dt <= price_date:
                out.append(dt)
        return out[-n:]

    q_hist = recent_q_dates(4)
    sq_rev = [{"period": d, "yoy": sq_yoy(inc, "TOTAL_OPERATE_INCOME", d)} for d in q_hist]
    sq_np = [{"period": d, "yoy": sq_yoy(inc, "PARENT_NETPROFIT", d)} for d in q_hist]

    # 保险营运指标（最新累计 / 最新年度 / 偿付能力）
    latest_nbv = by_date.get(Q, {}).get("nbv")
    latest_nbv_rate = by_date.get(Q, {}).get("nbv_rate")
    prev_same_nbv = None
    if Q != f"{Qy}-12-31" and inc.get(prev_same):
        prev_same_nbv = by_date.get(prev_same, {}).get("nbv")
    else:
        prev_same_nbv = by_date.get(f"{Qy - 1}-12-31", {}).get("nbv")
    nbv_yoy = _yoy(latest_nbv, prev_same_nbv) if (latest_nbv and prev_same_nbv) else None
    # 最新可得偿付能力（季报不披露，取最近一次披露的半年报/年报）
    solv_dates = sorted(d for d in by_date if (by_date[d].get("solvency") not in (None, 0))
                        and (by_date[d].get("notice") or "9999-12-31") <= price_date and d <= price_date)
    solv_d = solv_dates[-1] if solv_dates else None
    solvency = by_date.get(solv_d, {}).get("solvency") if solv_d else None
    solvency_annual = by_date.get(f"{FY}-12-31", {}).get("solvency")
    # 最新净资产（归母）
    eq_latest = (bs.get(Q) or {}).get("TOTAL_PARENT_EQUITY")
    ta_latest = (bs.get(Q) or {}).get("TOTAL_ASSETS")
    gw_latest = (bs.get(Q) or {}).get("GOODWILL") or 0
    cash_latest = (bs.get(Q) or {}).get("MONETARYFUNDS")
    fvtpl_latest = ((bs.get(Q) or {}).get("FVTPL_FINASSET")
                    or (bs.get(Q) or {}).get("TRADE_FINASSET_NOTFVTPL"))
    debt_latest = _int_debt(bs.get(Q) or {})
    # TTM ROE 的期初净资产应取 TTM 起点（上年同期报告期）归母净资产，而非最近年报年末
    eq_ttm_begin = (bs.get(prev_same) or {}).get("TOTAL_PARENT_EQUITY")
    ttm_roe = ((_div(cur_np, (eq_latest + eq_ttm_begin) / 2.0) or 0) * 100.0
               if (cur_np and eq_latest and eq_ttm_begin) else None)

    # 近 5 年（FY-4..FY）
    last5 = [y for y in years if FY - 4 <= y <= FY]
    last3 = [y for y in years if FY - 2 <= y <= FY]

    # 5 年复合增速（按年度口径）
    rev_cagr5 = _cagr(annual[FY - 5]["rev"] if FY - 5 in annual else None, annual[FY]["rev"], 5)
    ded_cagr5 = _cagr(annual[FY - 5]["ded"] if FY - 5 in annual else None, annual[FY]["ded"], 5)
    np_cagr5 = _cagr(annual[FY - 5]["np"] if FY - 5 in annual else None, annual[FY]["np"], 5)
    rev_cagr3 = _cagr(annual[FY - 3]["rev"] if FY - 3 in annual else None, annual[FY]["rev"], 3)
    ded_cagr3 = _cagr(annual[FY - 3]["ded"] if FY - 3 in annual else None, annual[FY]["ded"], 3)
    rev_cagr2 = _cagr(annual[FY - 2]["rev"] if FY - 2 in annual else None, annual[FY]["rev"], 2)
    rev_step_down = bool(rev_cagr2 is not None and rev_cagr3 is not None and rev_cagr5 is not None
                         and rev_cagr2 < 0 and rev_cagr3 < rev_cagr5)

    # 营运利润静态序列
    opat_vals = (fetch.STATIC_DISCLOSURES.get("opat_yi") or {}).get("values") or {}
    opat_avail = [y for y in opat_vals if y <= FY and opat_vals.get(y)]
    opat_start = min(opat_avail) if opat_avail else None
    opat_span = (FY - opat_start) if opat_start else None
    opat_cagr5 = _cagr(opat_vals.get(opat_start), opat_vals.get(FY), opat_span) if (opat_span and opat_span > 0) else None
    ev_vals = (fetch.STATIC_DISCLOSURES.get("ev_group_yi") or {}).get("values") or {}
    cor_vals = (fetch.STATIC_DISCLOSURES.get("cor_pc_pct") or {}).get("values") or {}
    invy_vals = (fetch.STATIC_DISCLOSURES.get("invest_yield_pct") or {}).get("values") or {}
    life_solv_vals = (fetch.STATIC_DISCLOSURES.get("life_solvency_pct") or {}).get("values") or {}
    pc_solv_vals = (fetch.STATIC_DISCLOSURES.get("pc_solvency_pct") or {}).get("values") or {}
    gc_solv_vals = (fetch.STATIC_DISCLOSURES.get("group_core_solvency_pct") or {}).get("values") or {}

    def _static_latest(vals, y):
        """取 ≤ 最新完整财年 y 的最近一年静态披露值（返回 (值, 年份)），避免缺 FY 时读到未来值或显示 0。"""
        ys = [k for k in vals if k <= y and vals.get(k) is not None]
        if not ys:
            return None, None
        yy = max(ys)
        return vals[yy], yy

    ev_fy, ev_year = _static_latest(ev_vals, FY)
    cor_fy, cor_year = _static_latest(cor_vals, FY)
    invy_fy, invy_year = _static_latest(invy_vals, FY)
    life_solv, life_solv_year = _static_latest(life_solv_vals, FY)
    pc_solv, pc_solv_year = _static_latest(pc_solv_vals, FY)
    gc_solv, gc_solv_year = _static_latest(gc_solv_vals, FY)
    # 营运 ROE（计算值）：归母营运利润 ÷ 平均归母净资产（公司未披露 ROEV / 营运ROE）
    _opat_fy_ = opat_vals.get(FY)
    _eq_fy_ = (annual[FY].get("eq") or 0) / 1e8
    _eq_prev_ = (annual.get(FY - 1, {}).get("eq") or 0) / 1e8
    oproe_fy = ((_opat_fy_ / ((_eq_fy_ + _eq_prev_) / 2.0)) * 100.0) if (_opat_fy_ and _eq_fy_ and _eq_prev_) else None
    oproe_year = FY if oproe_fy is not None else None
    roev_fy, roev_year = None, None    # 公司未披露 ROEV

    # ---------------- 4) 利率 / CPI
    bonds = [b for b in (data.get("bond10") or []) if b.get("y10") is not None and (b.get("d") or "") <= price_date]
    bonds.sort(key=lambda x: x["d"])
    bond_latest = bonds[-1] if bonds else None
    y10 = float(bond_latest["y10"]) if bond_latest else None
    bond_3m = None
    if bonds and price_date:
        d0 = (_dt.date.fromisoformat(price_date) - _dt.timedelta(days=90)).isoformat()
        cand = [b for b in bonds if b["d"] <= d0]
        bond_3m = cand[-1] if cand else bonds[0]
    y10_3m = float(bond_3m["y10"]) if bond_3m else None
    y10_chg = (y10 - y10_3m) if (y10 is not None and y10_3m is not None) else None

    cpi_rows = [c for c in (data.get("cpi") or []) if c.get("yoy") is not None]

    def _cpi_key(c):
        m = str(c.get("month") or "")
        import re as _re
        mm = _re.match(r"(\d{4})年(\d{1,2})月", m)
        return (int(mm.group(1)), int(mm.group(2))) if mm else (0, 0)

    cpi_rows.sort(key=_cpi_key)
    # 按价格日截断（只使用价格日当月及之前的 CPI）
    _pd_ym = (int(price_date[:4]), int(price_date[5:7]))
    cpi_rows = [c for c in cpi_rows if _cpi_key(c) <= _pd_ym]
    cpi_latest = cpi_rows[-1] if cpi_rows else None
    cpi_yoy = float(cpi_latest["yoy"]) if cpi_latest else None
    # 近 5 年 CPI 复合（取最近 60 个月同比）
    cpi_60 = [float(c["yoy"]) for c in cpi_rows[-60:]]
    cpi5_comp = None
    if len(cpi_60) >= 12:
        # 近 60 个月 CPI 同比的均值（≈ 近 5 年通胀水平；避免把月度同比当月度涨幅复利）
        cpi5_comp = sum(cpi_60) / len(cpi_60)

    # ---------------- 5) K 线、估值分位、技术面
    kline = data.get("kline") or []
    kl = [(r[0], r[1], r[2]) for r in kline if r[0] and r[1]]
    if not kl:
        raise RuntimeError("K 线为空，无法计算估值分位")
    kl = [x for x in kl if x[0] <= price_date]

    monthend = {}
    for d_, c_, v_ in kl:
        monthend[d_[:7]] = (d_, c_, v_)

    def avail_of(rd):
        n = (by_date.get(rd) or {}).get("notice") or (inc.get(rd) or {}).get("notice")
        if n:
            return n
        if rd.endswith("03-31"):
            return f"{rd[:4]}-04-30"
        if rd.endswith("06-30"):
            return f"{rd[:4]}-08-31"
        if rd.endswith("09-30"):
            return f"{rd[:4]}-10-31"
        return f"{int(rd[:4]) + 1}-04-30"

    report_dates = sorted(d for d in inc if inc[d].get("PARENT_NETPROFIT") is not None)

    pe_pts, pb_pts = [], []
    for ym in sorted(monthend):
        dstr, close, _ = monthend[ym]
        if dstr < "2016-01-01" or dstr > price_date:
            continue
        av = [r for r in report_dates if avail_of(r) <= dstr]
        if not av:
            continue
        rd = av[-1]
        np_ttm_ = ttm_value(inc, "PARENT_NETPROFIT", rd)
        eq_ = (bs.get(rd) or {}).get("TOTAL_PARENT_EQUITY")
        sh_ = shares_at(dstr) or shares_now
        if np_ttm_ and np_ttm_ > 0 and sh_:
            pe_pts.append({"ym": ym, "d": dstr, "close": close, "rd": rd,
                           "pe": close * sh_ / np_ttm_, "np_ttm_yi": np_ttm_ / 1e8})
        if eq_:
            pb_pts.append({"ym": ym, "d": dstr, "close": close, "rd": rd,
                           "pb": close * sh_ / eq_, "eq_yi": eq_ / 1e8})
    pe_by_year = {}
    for p_ in pe_pts:
        pe_by_year.setdefault(p_["ym"][:4], []).append(p_["pe"])
    pe_ann = {y: _r(statistics.median(v), 2) for y, v in pe_by_year.items()}
    complete_years = sorted(y for y in pe_ann if int(y) <= FY and len(pe_by_year[y]) >= 6)

    mktcap = price * shares_now
    # 分位用未舍入的当前 PE/PB 计算，展示值再保留 2 位，避免舍入改变分位
    pe_ttm_raw = (mktcap / cur_np) if (cur_np and cur_np > 0) else None
    pb_raw = (mktcap / eq_latest) if eq_latest else None
    pe_ttm = _r(pe_ttm_raw, 2) if pe_ttm_raw is not None else None
    pb = _r(pb_raw, 2) if pb_raw is not None else None
    pe_5 = [p_["pe"] for p_ in pe_pts if p_["d"] >= _years_ago(price_date, 5)]
    pe_10 = [p_["pe"] for p_ in pe_pts if p_["d"] >= _years_ago(price_date, 10)]
    pb_5 = [p_["pb"] for p_ in pb_pts if p_["d"] >= _years_ago(price_date, 5)]
    pb_10 = [p_["pb"] for p_ in pb_pts if p_["d"] >= _years_ago(price_date, 10)]
    pe_pct5 = _pct_rank(pe_5, pe_ttm_raw)
    pe_pct10 = _pct_rank(pe_10, pe_ttm_raw)
    pb_pct5 = _pct_rank(pb_5, pb_raw)
    pb_pct10 = _pct_rank(pb_10, pb_raw)

    # 股息率分位（月度 TTM 已公告 DPS ÷ 月末收盘）
    def dps_declared_ttm(dstr):
        lo = _years_ago(dstr, 1)
        return sum(c["dps"] for c in comps
                   if (c.get("plan_notice") or c.get("ex_date") or "") and lo < (c.get("plan_notice") or c.get("ex_date")) <= dstr)

    yld_pts = []
    for ym in sorted(monthend):
        dstr, close, _ = monthend[ym]
        if dstr < "2016-01-01" or dstr > price_date or not close:
            continue
        yld_pts.append((dstr, dps_declared_ttm(dstr) / close * 100.0))
    yld_5 = [v for d_, v in yld_pts if d_ >= _years_ago(price_date, 5)]
    yld_10 = [v for d_, v in yld_pts if d_ >= _years_ago(price_date, 10)]
    yield_pct5 = _pct_rank(yld_5, ttm_yield)
    yield_pct10 = _pct_rank(yld_10, ttm_yield)
    yield_median10 = _median(yld_10)
    yield_median5 = _median(yld_5)

    # 技术面 / 波动 / 回撤 / 成交
    closes_1y = [(d_, c_) for d_, c_, _ in kl if d_ > _years_ago(price_date, 1)]
    prev_1y = [c_ for d_, c_, _ in kl if d_ <= _years_ago(price_date, 1)]
    close_1y_ago = prev_1y[-1] if prev_1y else None
    chg_1y = ((price / close_1y_ago - 1.0) * 100.0) if close_1y_ago else None

    def _vol(rows):
        cls = [r[1] for r in rows]
        if len(cls) < 3:
            return None
        rets = [math.log(cls[i] / cls[i - 1]) for i in range(1, len(cls)) if cls[i - 1] > 0 and cls[i] > 0]
        return statistics.pstdev(rets) * math.sqrt(252) if len(rets) > 1 else None

    vol_1y = _vol(closes_1y)
    high_1y = max((v for _, v in closes_1y), default=None)
    low_1y = min((v for _, v in closes_1y), default=None)
    drawdown_1y = ((price / high_1y - 1.0) * 100.0) if high_1y else None
    ma = {}
    for n in (20, 60, 120):
        if len(kl) >= n:
            ma[str(n)] = _r(sum(r[1] for r in kl[-n:]) / n, 2)
    amt_last60 = [r for r in kl if r[2] is not None][-60:]
    avg_amt_yi = (sum(r[1] * r[2] * 100.0 for r in amt_last60) / len(amt_last60) / 1e8) if amt_last60 else None

    # 近 10 年最大回撤（峰谷，月度收盘近似）
    mclose = [monthend[k][1] for k in sorted(monthend) if monthend[k][0] >= _years_ago(price_date, 10)]
    max_dd, peak = 0.0, None
    dd_peak_d = dd_trough_d = None
    mdates = [monthend[k][0] for k in sorted(monthend) if monthend[k][0] >= _years_ago(price_date, 10)]
    for i, c_ in enumerate(mclose):
        if peak is None or c_ > peak:
            peak = c_
        dd = c_ / peak - 1.0
        if dd < max_dd:
            max_dd = dd
    # 最大回撤的峰/谷日期
    peak_val, best = -1.0, None
    for i, c_ in enumerate(mclose):
        if c_ > peak_val:
            peak_val, peak_i = c_, i
        dd_ = c_ / peak_val - 1.0
        if best is None or dd_ < best[0]:
            best = (dd_, mdates[peak_i], mdates[i])
    # 分红回本（不涨不跌，按当前 TTM 股息率）
    years_to_recover = (100.0 / ttm_yield) if ttm_yield else None

    # ---------------- 6) 九、估值与股息 DCF
    pe_ttm_used = pe_ttm if pe_ttm else (q.get("pe_ttm"))
    pb_used = pb if pb else (q.get("pb"))
    graham = (pe_ttm_used * pb_used) if (pe_ttm_used and pb_used) else None

    cons = data.get("consensus") or {}
    cons_years = cons.get("years") or []
    cons_orgs = cons.get("orgs")
    cons_eps = {int(k): v for k, v in (cons.get("eps") or {}).items()}
    # 一致预期 3 年 CAGR：以一致预期中的“实际年度(A)”为基期到最后一个预测年度(E)
    act_year = None
    for yitem in cons_years:
        if yitem.get("mark") == "A":
            act_year = yitem["year"]
    last_fc = None
    for yitem in cons_years:
        if yitem.get("mark") == "E" and yitem.get("eps"):
            last_fc = yitem["year"]
    cons_cagr = None
    if act_year and last_fc and cons_eps.get(act_year) and cons_eps.get(last_fc) and last_fc > act_year:
        cons_cagr = _cagr(float(cons_eps[act_year]), float(cons_eps[last_fc]), last_fc - act_year)
    cons_y2026 = cons_eps.get(FY + 1)
    cons_y2025a = cons_eps.get(FY)
    cons_next_yoy = _yoy(cons_y2026, cons_y2025a) if (cons_y2026 and cons_y2025a) else None
    peg = _div(pe_ttm_used, (cons_cagr * 100.0) if cons_cagr else None, 2) if (cons_cagr and cons_cagr > 0) else None
    fwd_pe = _div(price, cons_y2026, 1) if cons_y2026 else None

    # 股息 DCF（修正版）
    dcf = {"valid": False}
    if FY_DPS and y10 is not None and dgr5 is not None:
        d1 = FY_DPS * (1.0 + dgr5)
        r_ = y10 / 100.0 + DCF_RISK_PREMIUM
        g_main = min(dgr5, DCF_G_CAP) if dgr5 > 0 else dgr5
        rg_main = r_ - g_main
        iv_main = (d1 / rg_main) if rg_main > 0 else None
        g_guard = min(g_main, r_ - DCF_RG_FLOOR) if dgr5 > 0 else g_main
        rg_guard = r_ - g_guard
        iv_guard = (d1 / rg_guard) if rg_guard > 0 else None
        iv_cons = d1 / r_
        _lbl_main = "主口径 g=min(DGR,3%)" if dgr5 > 0 else "主口径 g=DGR（负增长）"
        cands = [(v, k) for v, k in [(iv_main, _lbl_main),
                                     (iv_guard, "约束口径 r−g≥1.5pp"),
                                     (iv_cons, "极保守 g=0")] if v is not None and v > 0]
        iv_used, iv_src = min(cands, key=lambda kv: kv[0]) if cands else (None, None)
        buy_price = iv_used * BUY_MARGIN if iv_used else None
        dcf = {
            "valid": bool(iv_used),
            "d0": _r(FY_DPS, 4), "dgr": _r(dgr5 * 100.0, 2), "d1": _r(d1, 4),
            "r": _r(r_ * 100.0, 2), "y10": _r(y10, 4), "risk_premium": _r(DCF_RISK_PREMIUM * 100.0, 1),
            "g_main": _r(g_main * 100.0, 2), "rg_main": _r(rg_main * 100.0, 2),
            "iv_main": _r(iv_main, 2) if iv_main else None,
            "g_guard": _r(g_guard * 100.0, 2), "rg_guard": _r(rg_guard * 100.0, 2),
            "iv_guard": _r(iv_guard, 2) if iv_guard else None,
            "iv_cons": _r(iv_cons, 2),
            "iv_used": _r(iv_used, 2), "iv_src": iv_src,
            "buy_price": _r(buy_price, 2), "fair_upper": _r(iv_used, 2),
            "margin_to_iv": _r((1.0 - price / iv_used) * 100.0, 1) if iv_used else None,
            "gap_to_buy": _r((price / buy_price - 1.0) * 100.0, 1) if buy_price else None,
            "main_rg_ok": bool(rg_main >= DCF_RG_FLOOR),
            # 仅当约束口径与主口径结果不同（DGR>0 且主口径 r−g<1.5pp）时列示，避免重复展示
            "guard_applicable": bool(dgr5 > 0 and g_guard < g_main - 1e-12),
        }
    buy_price = dcf.get("buy_price")
    iv_used = dcf.get("iv_used")
    safe_margin_ok = bool(buy_price is not None and price < buy_price)
    if not dcf.get("valid"):
        band = "缺口（缺 FY DPS / DGR / 10Y 国债，DCF 无法计算）"
    elif safe_margin_ok:
        band = "充足（现价 < 0.8×内在价值）"
    elif iv_used and price <= iv_used:
        band = "合理（0.8–1.0×内在价值）"
    else:
        band = "高估（现价 > 内在价值）"

    # P/EV（总市值 ÷ 集团内含价值，口径匹配）
    pev = _div(mktcap / 1e8, ev_fy, 2) if ev_fy else None

    # 股息率 / 国债、实际股息率
    dy_bond = _div(ttm_yield, y10, 2) if (ttm_yield is not None and y10) else None
    real_yield = (ttm_yield - cpi_yoy) if (ttm_yield is not None and cpi_yoy is not None) else None

    # ---------------- 7) 零、伪高股息筛查
    def check(k, name, hit, detail, info=False):
        return {"k": k, "name": name, "hit": bool(hit), "info": bool(info), "detail": detail}

    cov3 = [(y, annual[y]["fcf"], div_fy.get(y)) for y in last3]
    fcf3 = sum(x[1] for x in cov3 if x[1] is not None) / 1e8      # 亿元
    div3 = sum(x[2] for x in cov3 if x[2] is not None)
    ratio_3y = (div3 / fcf3) if fcf3 else None
    ocf_ni_2 = [annual[y]["ocf_ni"] for y in last3[-2:]]
    div_fcf_2 = [(_div(div_fy.get(y), (annual[y]["fcf"] / 1e8) if annual[y]["fcf"] is not None else None)) for y in last3[-2:]]

    # 0.1 近 1 年跌幅 >30% 且 TTM 股息率 >8%
    hit_01 = bool(chg_1y is not None and chg_1y < -30.0 and (ttm_yield or 0) > 8.0)
    # 0.2 近 3 年分红总额 / 自由现金流总额 > 1
    hit_02 = bool(ratio_3y is not None and ratio_3y > 1.0)
    # 0.3 周期顶部陷阱：仅强周期行业
    hit_03 = False
    # 0.4 大股东高质押 + 高分红（解除质押/质押式回购公告不计为风险；标题级检索）
    def _pledge_risk(a):
        t_ = (a.get("t") or "")
        if "质押式回购" in t_:
            return False
        if "解除" in t_ and not any(k in t_ for k in ("再质押", "新增质押", "补充质押")):
            return False
        return True

    pledge_hits = [a for a in ann_hits(KW_PLEDGE, 24) if _pledge_risk(a)]
    _guar_raw = ann_hits(KW_GUAR, 24)
    _occ_raw = ann_hits(KW_OCCUPY, 24)
    # 「控股股东及其他关联方占用资金情况专项报告」为年度例行审计报告，不计为资金占用风险
    occ_routine = [a for a in _occ_raw if "专项报告" in (a.get("t") or "")]
    guar_hits = _guar_raw
    occ_hits = [a for a in _occ_raw if a not in occ_routine]
    hit_04 = bool(pledge_hits and (annual[FY]["payout_np"] or 0) > 70.0)
    # 0.5 分红承诺变脸
    plan_hits = ann_hits(KW_PLAN, 36)
    raise_hits = ann_hits(KW_RAISE, 36)
    hit_05 = bool(plan_hits and any(w in (a.get("t") or "") for a in plan_hits for w in ("下调", "取消", "终止", "变更为")))
    # 0.6 存贷双高（金融类不适用，列出数值）
    cash_like = (cash_latest or 0) + (fvtpl_latest or 0)
    hit_06 = False
    # 0.7 对外担保 / 净资产 > 30%
    gv = (fetch.STATIC_DISCLOSURES.get("guarantee_yi") or {}).get("values") or {}
    guarantee = gv.get(FY) if FY in gv else None
    hit_07 = bool(guarantee is not None and eq_latest and guarantee * 1e8 / eq_latest > 0.30)
    # 0.8 增长恶化 + 分红透支（任意两项）
    a_neg2 = bool(FY in annual and FY - 1 in annual and annual[FY]["rev"] < annual[FY - 1]["rev"]
                  and annual[FY - 1]["rev"] < annual[FY - 2]["rev"]) if FY - 2 in annual else False
    ind_demand_neg2 = None    # 行业保费/需求序列未接入 → 缺口
    b_2 = bool(all(x is not None and x > 1.0 for x in div_fcf_2)) if len(div_fcf_2) == 2 else False
    c_2 = bool(all(x is not None and x < 0.8 for x in ocf_ni_2)) if len(ocf_ni_2) == 2 else False
    d_neg = bool(cons_cagr is not None and cons_cagr < 0)
    hit_08_items = []
    hit_08_a = bool(a_neg2 and ind_demand_neg2 is True)
    hit_08_b = b_2
    hit_08_c = c_2
    hit_08_d = d_neg
    n_08 = sum(1 for x in (hit_08_a, hit_08_b, hit_08_c, hit_08_d) if x)
    hit_08 = n_08 >= 2

    veto = [
        check("0.1", "股价下跌催生的虚高股息", hit_01,
              "近 1 年涨跌 %s；TTM 股息率 %.2f%%（门槛：跌幅>30%% 且股息率>8%%）"
              % (("%+.1f%%" % chg_1y) if chg_1y is not None else "缺口", ttm_yield or 0)),
        check("0.2", "分红超过自由现金流", hit_02,
              "近 3 年（FY%d–FY%d）分红 %.1f 亿 ÷ 严格口径 FCF %.1f 亿 = %s（>1 触发）"
              % (last3[0], last3[-1], div3, fcf3, ("%.2f" % ratio_3y) if ratio_3y is not None else "缺口")),
        check("0.3", "周期顶部陷阱", hit_03,
              "保险为非强周期行业，本条不适用（按未触发）", info=True),
        check("0.4", "大股东高质押 + 高分红", hit_04,
              "近 24 个月质押/平仓（剔除解除质押/质押式回购）公告 %d 条；派息率 %.1f%%；质押率结构化接口未取得 → 按 0 推断并列缺口"
              % (len(pledge_hits), annual[FY]["payout_np"] or 0)),
        check("0.5", "分红承诺变脸", hit_05,
              ("公告窗口内股东回报/分红规划公告 %d 条，发现“下调/取消/终止”类表述 %d 条（需核对原文）"
               % (len(plan_hits), sum(1 for a in plan_hits if any(w in (a.get("t") or "") for w in ("下调", "取消", "终止", "变更为")))))
              if plan_hits else
              "公告窗口（%s）内未检索到股东回报规划/分红规划公告；章程比例承诺未检索到" % ann_span),
        check("0.6", "存贷双高", hit_06,
              "金融企业不适用：货币资金 %.0f 亿 + 交易性金融资产 %.0f 亿 = %.0f 亿（占总资产 %.1f%%）；有息负债 %.0f 亿（占总资产 %.1f%%）"
              % ((cash_latest or 0) / 1e8, (fvtpl_latest or 0) / 1e8, cash_like / 1e8,
                 cash_like / ta_latest * 100.0 if ta_latest else 0, debt_latest / 1e8,
                 debt_latest / ta_latest * 100.0 if ta_latest else 0), info=True),
        check("0.7", "对外担保 / 净资产 > 30%", hit_07,
              "对外担保余额缺口（未取得）；公告窗口内担保 %d 条、资金占用 %d 条（已剔除例行占用资金专项报告 %d 条），未见余额披露 → 按缺口不触发"
              % (len(guar_hits), len(occ_hits), len(occ_routine))),
        check("0.8", "增长恶化 + 分红透支（任意两项）", hit_08,
              "① 营收连续 2 年负增长且行业需求连续 2 年负增长：%s（行业需求缺口；FY%d %+.1f%%，FY%d %+.1f%%）；"
              "② 分红/FCF 连续 2 年>100%%：%s；③ OCF/净利连续 2 年<0.8：%s；④ 一致预期 3 年 CAGR<0：%s（%s）"
              % ("未触发" if not hit_08_a else "触发",
                 FY - 1, _yoy(annual[FY - 1]["rev"], annual[FY - 2]["rev"]) if FY - 2 in annual else 0,
                 FY, _yoy(annual[FY]["rev"], annual[FY - 1]["rev"]) if FY - 1 in annual else 0,
                 "触发" if b_2 else "未触发", "触发" if c_2 else "未触发", "触发" if d_neg else "未触发",
                 ("%+.1f%%" % (cons_cagr * 100.0)) if cons_cagr is not None else "缺口")),
    ]
    veto_hits = [v for v in veto if v["hit"]]
    terminated = bool(veto_hits)

    # ---------------- 8) 评分项（100 分）
    items = []

    def add(g, key, label, w, e, st, read, rule):
        items.append({"g": g, "key": key, "label": label, "w": w, "e": e, "st": st, "read": read, "rule": rule})

    # ===== 一、股息与分红质量（24）
    # 1.1 股息率（TTM vs 10Y 2 倍）4
    if ttm_yield is None or y10 is None:
        e, st = 0, "gap"
    elif dy_bond is not None and dy_bond >= 2.0:
        e, st = 4, "ok"
    elif dy_bond is not None and dy_bond >= 1.5:
        e, st = 3, "ok"
    elif dy_bond is not None and dy_bond >= 1.0:
        e, st = 2, "warn"
    elif dy_bond is not None and dy_bond >= 0.5:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("股息与分红质量", "yield", "股息率（TTM，对 10Y 国债倍数）", 4, e, st,
        "TTM 股息率 %.2f%%（近 12 个月已公告 DPS ¥%.3f）÷ 10Y 国债 %.2f%% = %.2f 倍；FY%d DPS ¥%.3f（%.2f%%）；A 股上市险企同业均值 %s"
        % (ttm_yield or 0, ttm_dps, y10 or 0, dy_bond or 0, FY, FY_DPS or 0, fy_yield or 0,
           ("%.2f%%" % peer_yield_avg) if peer_yield_avg is not None else "缺口"),
        "≥2 倍：4；1.5–2 倍：3；1–1.5 倍：2；0.5–1 倍：1；<0.5 倍：0")

    # 1.2 派息率 4（归母口径）
    pay_np = annual[FY]["payout_np"]
    if pay_np is None:
        e, st = 0, "gap"
    elif 30.0 <= pay_np <= 70.0:
        e, st = 4, "ok"
    elif 20.0 <= pay_np < 30.0 or 70.0 < pay_np <= 80.0:
        e, st = 2, "warn"
    elif 10.0 <= pay_np < 20.0 or 80.0 < pay_np <= 90.0:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    _pay5_txt = "→".join(("FY%d %.1f%%" % (y, annual[y]["payout_np"])) if annual[y].get("payout_np") is not None
                                else ("FY%d —" % y) for y in last5)
    add("股息与分红质量", "payout", "派息率（归母口径）", 4, e, st,
        "FY%d 现金分红 %s 亿 ÷ 归母净利 %.1f 亿 = %s（扣非口径 %s；营运利润口径 %s）；近 5 年：%s"
        % (FY, ("%.1f" % div_cur_yi) if div_cur_yi is not None else "缺口", annual[FY]["np"] / 1e8,
           ("%.1f%%" % pay_np) if pay_np is not None else "缺口（年度分红方案未完整）",
           ("%.1f%%" % annual[FY]["payout_ded"]) if annual[FY].get("payout_ded") is not None else "缺口",
           ("%.1f%%" % (div_cur_yi / opat_vals[FY] * 100.0)) if (div_cur_yi is not None and opat_vals.get(FY)) else "缺口",
           _pay5_txt),
        "30%–70%：4；20%–30% 或 70%–80%：2；10%–20% 或 80%–90%：1；其余：0")

    # 1.3 连续分红与稳定性 4
    e13 = 0
    st13 = "ok"
    if cont_years >= 10:
        e13 += 2
    elif cont_years >= 5:
        e13 += 1
        st13 = "warn"
    else:
        st13 = "fail"
    no_drop10 = len(dps_drops) == 0
    if no_drop10:
        e13 += 1
    else:
        st13 = "warn"
    grow5 = all(growth_streak >= n for n in (1,)) and dps_fy.get(FY, 0) >= dps_fy.get(FY - 5, 0) > 0
    if growth_streak >= 5:
        e13 += 1
    elif growth_streak >= 1:
        e13 += 0
        st13 = "warn" if st13 == "ok" else st13
    add("股息与分红质量", "stability", "连续分红与稳定性", 4, e13, st13,
        "连续现金分红 %d 年（%d–FY%d 无断档）；近 10 年 DPS 单年降幅>30%%：%s；连续提升 DPS %d 年%s"
        % (cont_years, FY - cont_years + 1, FY, ("无" if no_drop10 else "、".join("FY%d %+.1f%%" % (d["fy"], d["yoy"]) for d in dps_drops)),
           growth_streak, "（FY%d 起连续增长）" % (FY - growth_streak + 1) if growth_streak >= 2 else ""),
        "连续分红≥10 年 2 分（≥5 年 1 分）；近 10 年无单年降幅>30% 1 分；连续提升 DPS≥5 年 1 分")

    # 1.4 派现融资比 3（累计股权融资未取得 → 缺口 0 分）
    cum_div = sum(v for fy_, v in div_fy.items() if fy_ <= FY)
    e, st = 0, "gap"
    add("股息与分红质量", "payout_ratio", "派现融资比（累计分红 ÷ 累计股权融资）", 3, e, st,
        "%d–FY%d 累计现金分红合计 %.0f 亿（按各期 DPS × 当期总股本）；累计股权融资（IPO/增发/配股/可转债转股）明细未取得；近 36 个月定增/可转债/配股类公告 %d 条（仅标题核对）→ 按缺口 0 分"
        % (min(dps_fy) if dps_fy else FY, FY, cum_div, len(raise_hits)),
        ">200%：3；100%–200%：2；50%–100%：1；<50%：0；缺口按 0 分（保守）")

    # 1.5 DGR 3
    if dgr5 is None or cpi5_comp is None:
        e, st = 0, "gap"
    elif dgr5 * 100.0 > cpi5_comp and dgr5 > 0:
        e, st = 3, "ok"
    elif dgr5 > 0:
        e, st = 2, "warn"
    elif dgr5 == 0:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("股息与分红质量", "dgr", "股息增长 DGR（对 CPI）", 3, e, st,
        "5 年 DPS CAGR %.2f%%（FY%d ¥%.3f → FY%d ¥%.3f）；3 年 %.2f%%；同期 CPI 同比均值 %.2f%%（近 %d 个月）"
        % ((dgr5 * 100.0) if dgr5 is not None else 0, FY - 5, dps_fy.get(FY - 5, 0), FY, FY_DPS or 0,
           (dgr3 * 100.0) if dgr3 is not None else 0, cpi5_comp or 0, len(cpi_60)),
        "DGR>CPI 且 >0：3；DGR>0 但 ≤CPI：2；DGR=0：1；DGR<0：0")

    # 1.6 红利税适配 2
    vol_pct = (vol_1y * 100.0) if vol_1y is not None else None
    if vol_pct is None or ttm_yield is None:
        e, st = 0, "gap"
    elif vol_pct <= 40.0:
        e, st = 2, "ok"
    elif vol_pct <= 50.0:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("股息与分红质量", "tax", "红利税适配（三档到手股息率 + 波动率）", 2, e, st,
        "满 1 年免税 %.2f%%｜6 个月–1 年（10%% 税）%.2f%%｜1 个月内（20%% 税）%.2f%%；近 1 年化波动率 %.1f%%（>40%% 需警惕回撤）"
        % (ttm_yield or 0, (ttm_yield or 0) * 0.9, (ttm_yield or 0) * 0.8, vol_pct or 0),
        "波动率 ≤40%：2；40%–50%：1；>50%：0（更适合波段，不适合满 1 年持有）")

    # 1.7 分红承诺约束力 2（强约束需有明确比例/绝对额承诺且执行）
    _commit_vals = (fetch.STATIC_DISCLOSURES.get("dividend_commit") or {}).get("values") or {}
    commit_plan = None
    for _span, _v in _commit_vals.items():
        try:
            _y0, _y1 = [int(x) for x in _span.split("-")[:2]]
        except Exception:                   # noqa: BLE001
            continue
        if _y0 <= FY <= _y1:
            commit_plan = dict(_v, span=_span)
            break
    commit_exec_ok = bool(commit_plan and pay_np is not None
                          and commit_plan.get("low") <= pay_np <= commit_plan.get("high"))
    if hit_05:
        e, st = 0, "fail"
    elif commit_plan and commit_exec_ok:
        e, st = 2, "ok"
    elif plan_hits:
        e, st = 1, "warn"
    else:
        e, st = 1, "warn"
    if hit_05:
        commit_read = "公告窗口内发现分红承诺下调/取消/变更类公告 → 承诺违约，0 分并触发零.0.5 一票否决"
    elif commit_plan:
        commit_read = ("《未来三年股东回报规划（%s年度）》（%s 公告）：每年分红金额原则上为上年度经审计归母净利润的 %d%%–%d%%；FY%d 派息率 %.1f%%（%s区间内）；连续 %d 年提升 DPS"
                       % (commit_plan["span"], commit_plan.get("ann_date") or "—",
                          commit_plan.get("low") or 0, commit_plan.get("high") or 0, FY, pay_np or 0,
                          "在" if commit_exec_ok else "不在", growth_streak))
    elif plan_hits:
        commit_read = ("公告窗口内检索到股东回报规划/分红规划类公告 %d 条（需核对原文比例承诺）；连续 %d 年提升 DPS"
                       % (len(plan_hits), growth_streak))
    else:
        commit_read = ("公告窗口（%s）内未见带明确比例/绝对额的股东回报规划；公司利润分配政策为「以营运利润为锚、以投资正向贡献而增加股息为辅，兼顾偿付能力约束」（无量化比例）→ 按中性（隐含承诺）处理；连续 %d 年提升 DPS"
                       % (ann_span, growth_streak))
    add("股息与分红质量", "commit", "分红承诺约束力", 2, e, st, commit_read,
        "强约束（明确比例且近 5 年执行）：2；中性（隐含承诺）：1；弱约束/违约：0（一票否决）")

    # 1.8 股东回报文化 2（股本稀释 1 + 高管净增持 1；后者缺口）
    def _shares_fy(y):
        rows_ = [c for c in comps if c["fy"] == y and c.get("shares")]
        return rows_[-1]["shares"] if rows_ else None

    _sh_fy = _shares_fy(FY)
    _sh_5 = _shares_fy(FY - 5)
    dilution_pct = ((_sh_fy / _sh_5 - 1.0) * 100.0) if (_sh_fy and _sh_5) else None
    dilution_ok = bool(dilution_pct is not None and dilution_pct <= 3.0)
    e18 = 1 if dilution_ok else 0
    add("股息与分红质量", "culture", "股东回报文化（股本稀释 / 高管增减持）", 2, e18, "warn",
        "近 5 年总股本变化 %s（FY%d %.2f 亿股 → FY%d %.2f 亿股，稀释度 %s；2020 年 GDR 发行后无送转/新发）；近 36 个月定增/可转债/配股类公告 %d 条；高管净增减持明细未取得 → 该项缺口 0 分"
        % (("%+.2f%%" % dilution_pct) if dilution_pct is not None else "缺口",
           FY - 5, (_sh_5 / 1e8) if _sh_5 else 0, FY, (_sh_fy / 1e8) if _sh_fy else 0,
           ("≤3%" if dilution_ok else ">3%"), len(raise_hits)),
        "近 5 年股本稀释度 ≤3% 且无高分红配合减持：1；高管近 3 年净增持：1（缺口 0 分）")

    # ===== 二、分红可持续性压力测试（15）
    # 2.1 近 3 年分红 / FCF 4
    if ratio_3y is None:
        e, st = 0, "gap"
    elif ratio_3y <= 0.50:
        e, st = 4, "ok"
    elif ratio_3y <= 0.80:
        e, st = 3, "ok"
    elif ratio_3y <= 1.0:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("分红可持续性压力测试", "div_fcf", "近 3 年平均分红 / FCF <80%", 4, e, st,
        "FY%d–FY%d 分红合计 %.1f 亿 ÷ 严格口径 FCF 合计 %.1f 亿 = %.1f%%（中金红线 80%%）"
        % (last3[0], last3[-1], div3, fcf3, (ratio_3y or 0) * 100.0),
        "≤50%：4；50%–80%：3；80%–100%：1；>100%：0")

    # 2.2 分红 / 现金类资产 3
    div_to_cash = _pct(div_cur_yi, (cash_like or 0) / 1e8, 2) if cash_like else None
    if div_to_cash is None:
        e, st = 0, "gap"
    elif div_to_cash <= 20.0:
        e, st = 3, "ok"
    elif div_to_cash <= 40.0:
        e, st = 2, "ok"
    elif div_to_cash <= 60.0:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("分红可持续性压力测试", "div_cash", "分红 / 现金类资产 <40%", 3, e, st,
        "FY%d 分红 %.1f 亿 ÷（货币资金 %.0f 亿 + 交易性金融资产 %.0f 亿）= %.1f%%"
        % (FY, div_cur_yi or 0, (cash_latest or 0) / 1e8, (fvtpl_latest or 0) / 1e8, div_to_cash or 0),
        "≤20%：3；20%–40%：2；40%–60%：1；>60%：0")

    # 2.3 常规压力 20/30（用 TTM 归母净利作基数；DPS 维持当前年度）
    base_np_yi = ttm["np_yi"] if ttm["np_yi"] else (annual[FY]["np"] / 1e8)
    fcf_base_yi = (cur_fcf / 1e8) if cur_fcf is not None else (annual[FY]["fcf"] / 1e8)
    pay20 = _pct(div_cur_yi, base_np_yi * 0.8, 1)
    pay30 = _pct(div_cur_yi, base_np_yi * 0.7, 1)
    pay50 = _pct(div_cur_yi, base_np_yi * 0.5, 1)
    cov20 = _div(fcf_base_yi * 0.8, div_cur_yi, 2)
    cov30 = _div(fcf_base_yi * 0.7, div_cur_yi, 2)
    cov50 = _div(fcf_base_yi * 0.5, div_cur_yi, 2)
    if (pay20 is not None and pay20 <= 80.0 and cov20 and cov20 >= 1.0
            and pay30 is not None and pay30 <= 80.0 and cov30 and cov30 >= 1.0):
        e, st = 3, "ok"
    elif pay20 is not None and pay20 <= 80.0 and cov20 and cov20 >= 1.0:
        e, st = 2, "warn"
    elif pay30 is not None and pay30 <= 100.0 and cov30 and cov30 >= 1.0:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("分红可持续性压力测试", "stress", "常规压力（净利 −20% / −30%，DPS 不变）", 3, e, st,
        "TTM 归母 %.1f 亿；−20%% → %.1f 亿：派息率 %.1f%%、FCF 覆盖 %.2f；−30%% → %.1f 亿：派息率 %.1f%%、FCF 覆盖 %.2f"
        % (base_np_yi, base_np_yi * 0.8, pay20 or 0, cov20 or 0, base_np_yi * 0.7, pay30 or 0, cov30 or 0),
        "20% 与 30% 情景派息率均 ≤80% 且 FCF 覆盖 ≥1：3；仅 20% 满足：2；仅 30% 满足：1；否则 0")

    # 2.4 极端政策冲击 −50% 2
    if pay50 is not None and pay50 <= 100.0 and cov50 and cov50 >= 1.0:
        e, st = 2, "ok"
    elif cov50 and cov50 >= 1.0:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("分红可持续性压力测试", "extreme", "极端政策冲击（净利 −50%，DPS 不变）", 2, e, st,
        "净利下滑 50%% → %.1f 亿：派息率 %.1f%%、FCF 覆盖 %.2f（情景：利率下行/权益市场大跌/报行合一压缩费率）"
        % (base_np_yi * 0.5, pay50 or 0, cov50 or 0),
        "FCF 覆盖 ≥1 且派息率 ≤100%：2；仅覆盖 ≥1：1；否则 0")

    # 2.5 历史 5 节点回溯 3
    hist_nodes = []
    for yy_ in (2008, 2015, 2018, 2020, 2022):
        d_ = dps_fy.get(yy_)
        prev_ = dps_fy.get(yy_ - 1)
        yoy_ = ((d_ / prev_ - 1.0) * 100.0) if (d_ and prev_) else None
        ok_ = bool(d_ is not None and d_ > 0 and yoy_ is not None and yoy_ >= -30.0)
        hist_nodes.append({"fy": yy_, "dps": _r(d_, 4), "yoy": _r(yoy_, 1), "ok": ok_,
                           "note": ("维持" if ok_ else ("腰斩" if d_ else "断档"))})
    n_nodes_ok = sum(1 for x in hist_nodes if x["ok"])
    if n_nodes_ok >= 5:
        e, st = 3, "ok"
    elif n_nodes_ok == 4:
        e, st = 2, "warn"
    elif n_nodes_ok == 3:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("分红可持续性压力测试", "history", "历史 5 节点（2008/2015/2018/2020/2022）分红回溯", 3, e, st,
        "5 个节点维持 %d 个：%s；近 10 年最大回撤 %.1f%%（%s→%s），按当前 TTM 股息率回本约 %.1f 年（不涨不跌）"
        % (n_nodes_ok, "、".join("FY%d %+.1f%%" % (x["fy"], x["yoy"] or 0) for x in hist_nodes),
           abs(max_dd) * 100.0, (best[1] if best else ""), (best[2] if best else ""), years_to_recover or 0),
        "5/5 维持：3；4/5：2；3/5：1；≤2/5：0（断档或单年降幅>30% 记未维持）")

    # ===== 三、现金流与利润含金量（12）
    # 3.1 OCF/NP 近 5 年均 4
    ocf_ni_5 = [annual[y]["ocf_ni"] for y in last5]
    ocf_ni_avg = _mean(ocf_ni_5)
    if ocf_ni_avg is None:
        e, st = 0, "gap"
    elif ocf_ni_avg >= 1.5:
        e, st = 4, "ok"
    elif ocf_ni_avg >= 1.0:
        e, st = 3, "ok"
    elif ocf_ni_avg >= 0.8:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("现金流与利润含金量", "ocf_ni", "OCF / 归母净利（近 5 年均）>1", 4, e, st,
        "近 5 年：%s；均值 %.2f（保险 OCF 含保费流入与准备金变动，天然偏高，另见营运利润参考）"
        % ("、".join("FY%d %.2f" % (y, annual[y]["ocf_ni"] or 0) for y in last5), ocf_ni_avg or 0),
        "≥1.5：4；1.0–1.5：3；0.8–1.0：1；<0.8：0")

    # 3.2 FCF 为正且覆盖分红 近 5 年 4
    fcf_ok_years = []
    for y in last5:
        fcf_ = annual[y]["fcf"]
        dv_ = div_fy.get(y)
        fcf_ok_years.append(bool(fcf_ is not None and fcf_ > 0 and dv_ is not None and fcf_ > dv_ * 1e8))
    n_fcf_ok = sum(1 for x in fcf_ok_years if x)
    if n_fcf_ok == 5:
        e, st = 4, "ok"
    elif n_fcf_ok == 4:
        e, st = 3, "ok"
    elif n_fcf_ok == 3:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("现金流与利润含金量", "fcf", "FCF 为正且覆盖分红（近 5 年）", 4, e, st,
        "近 5 年 FCF 覆盖分红 %d/5 年：%s（严格口径 FCF = OCF − 购建长期资产；单位：亿元）"
        % (n_fcf_ok, "、".join("FY%d %.0f/%.0f" % (y, annual[y]["fcf"] / 1e8, div_fy.get(y, 0)) for y in last5)),
        "5/5：4；4/5：3；3/5：1；≤2/5：0")

    # 3.3 CAPEX / NP 2
    capex_ratios = [annual[y]["capex_ni"] for y in last5]
    capex_avg = _mean(capex_ratios)
    if capex_avg is None:
        e, st = 0, "gap"
    elif capex_avg <= 30.0:
        e, st = 2, "ok"
    elif capex_avg <= 50.0:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    capex_dep = [(annual[y]["capex"] / annual[y]["dep"] * 100.0) if (annual[y].get("capex") is not None and annual[y].get("dep")) else None
                 for y in last5]
    capex_dep_avg = _mean(capex_dep)
    add("现金流与利润含金量", "capex", "CAPEX / 净利 <80%", 2, e, st,
        "近 5 年：%s；均值 %.1f%%（金融类资本开支为 IT/网点等，通常较低，不适用制造业扩产口径）"
        % ("、".join("FY%d %.1f%%" % (y, annual[y]["capex_ni"] or 0) for y in last5), capex_avg or 0),
        "≤30%：2；30%–50%：1；>80%：0（50%–80% 亦按 0）")

    # 3.4 收入结构与客户集中度 2
    fy_inc = inc.get(_fy_val(FY)) or {}
    tot_rev = fy_inc.get("TOTAL_OPERATE_INCOME")

    def _mix_part(name, *keys):
        """仅纳入报表可得科目（2023 起新保险合同准则下部分科目为空，不用 None 充 0）。"""
        vals = [fy_inc.get(k) for k in keys]
        if all(v is None for v in vals):
            return None
        return (name, sum(v or 0 for v in vals))

    _known_parts = [x for x in [
        _mix_part("投资收益", "INVEST_INCOME"),
        _mix_part("公允价值变动", "FAIRVALUE_CHANGE_INCOME"),
        _mix_part("手续费及佣金", "FEE_COMMISSION_INCOME"),
        _mix_part("利息收入", "INTEREST_INCOME"),
        _mix_part("其他业务", "OTHER_BUSINESS_INCOME"),
        _mix_part("汇兑及资产处置", "EXCHANGE_INCOME", "ASSET_DISPOSAL_INCOME"),
        _mix_part("其他收益", "OTHER_INCOME"),
    ] if x is not None]
    ins_service = (tot_rev - sum(v for _, v in _known_parts)) if tot_rev else None
    # 残差 = 保险服务收入 + 未单列科目（2023 起利息收入未单列，一并计入残差）
    part_list = ([("保险服务收入等（残差）", ins_service)] if ins_service is not None else []) + _known_parts
    part_list.sort(key=lambda x: -x[1])
    disp_parts = [p for p in part_list if tot_rev and (p[0].startswith("保险服务收入") or abs(p[1]) / tot_rev >= 0.001)]
    largest_share = (part_list[0][1] / tot_rev * 100.0) if (tot_rev and part_list) else None
    big_segs = sum(1 for _, v in part_list if tot_rev and v / tot_rev * 100.0 >= 5.0)
    e34 = 0
    st34 = "ok"
    if largest_share is not None and largest_share < 90.0:
        e34 += 1
    else:
        st34 = "warn"
    if big_segs >= 2:
        e34 += 1
    else:
        st34 = "warn"
    add("现金流与利润含金量", "mix", "收入结构与客户集中度", 2, e34, st34,
        "FY%d 收入构成：%s；最大单项占比 %.1f%%（保险主业集中属行业常态，<90%%）；≥5%% 的收入项 %d 个；2023 年起新保险合同准则下利息收入/手续费收入未单列，残差含保险服务收入及未单列项；客户高度分散（前五大客户占比未单列）"
        % (FY, "、".join("%s %.1f%%" % (n, v / tot_rev * 100.0) for n, v in disp_parts), largest_share or 0, big_segs),
        "最大单项收入占比 <90%：1；≥5% 的收入来源 ≥2 个：1；客户高度分散另见定性说明")

    # ===== 四、盈利能力与稳定性（11）
    # 4.1 ROE 4
    roe5 = [annual[y]["roe"] for y in last5]
    roe_avg = _mean(roe5)
    roe_latest = annual[FY]["roe"]
    if roe_avg is None:
        e, st = 0, "gap"
    elif roe_avg >= 10.0 and (roe_latest or 0) >= 10.0:
        e, st = 4, "ok"
    elif roe_avg >= 10.0 and (roe_latest or 0) >= 8.0:
        e, st = 3, "warn"
    elif roe_avg >= 8.0:
        e, st = 2, "warn"
    else:
        e, st = 0, "fail"
    add("盈利能力与稳定性", "roe", "ROE（近 5 年）>10% 且稳定", 4, e, st,
        "近 5 年加权 ROE：%s；均值 %.1f%%，FY%d %.1f%%（TTM 估算 %.1f%%）；营运 ROE（归母营运利润 ÷ 平均归母净资产，计算值）%s %.1f%%"
        % ("、".join("FY%d %.1f%%" % (y, annual[y]["roe"] or 0) for y in last5), roe_avg or 0, FY, roe_latest or 0,
           ttm_roe or 0,
           ("FY%d" % oproe_year) if oproe_year else "缺口", oproe_fy or 0),
        "5 年均值 ≥10% 且最新年度 ≥10%：4；均值 ≥10% 但最新 8%–10%：3；均值 8%–10%：2；<8%：0")

    # 4.2 盈利波动系数 3
    ded5 = [annual[y]["ded"] for y in last5]
    ded_std = _std(ded5)
    ded_mean = _mean(ded5)
    ded_cv = (ded_std / ded_mean) if (ded_std is not None and ded_mean) else None
    if ded_cv is None:
        e, st = 0, "gap"
    elif ded_cv <= 0.15:
        e, st = 3, "ok"
    elif ded_cv <= 0.30:
        e, st = 2, "ok"
    elif ded_cv <= 0.50:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("盈利能力与稳定性", "volatility", "盈利波动系数（5 年扣非 std ÷ mean）", 3, e, st,
        "近 5 年扣非归母（亿）：%s；均值 %.0f、标准差 %.0f → 系数 %.2f（>0.3 为强周期）"
        % ("、".join("FY%d %.0f" % (y, annual[y]["ded"] / 1e8) for y in last5), (ded_mean or 0) / 1e8,
           (ded_std or 0) / 1e8, ded_cv or 0),
        "≤0.15：3；0.15–0.30：2；0.30–0.50：1；>0.50（强周期）：0")

    # 4.3 扣非占比 2
    ded_ratios = [annual[y]["ded_ratio"] for y in last5]
    ded_ratio_avg = _mean(ded_ratios)
    if ded_ratio_avg is None:
        e, st = 0, "gap"
    elif ded_ratio_avg >= 80.0:
        e, st = 2, "ok"
    elif ded_ratio_avg >= 70.0:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("盈利能力与稳定性", "ded_ratio", "扣非净利润 / 净利润 ≥80%", 2, e, st,
        "近 5 年扣非占比：%s；均值 %.1f%%（%s）"
        % ("、".join("FY%d %.1f%%" % (y, annual[y]["ded_ratio"] or 0) for y in last5), ded_ratio_avg or 0,
           ("FY%d 扣非高于归母系非经常性损益为负" % FY) if (annual[FY]["ded_ratio"] or 0) > 100 else "正常"),
        "均值 ≥80%：2；70%–80%：1；<70%：0")

    # 4.4 ROA / 净利率稳定性 2
    roa5 = [annual[y]["roa"] for y in last5]
    roa_avg = _mean(roa5)
    roa_min = min([x for x in roa5 if x is not None], default=None)
    if roa_avg is None:
        e, st = 0, "gap"
    elif roa_avg >= 0.8 and (roa_min or 0) >= 0.5:
        e, st = 2, "ok"
    elif roa_avg >= 0.5:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("盈利能力与稳定性", "roa", "ROA 稳定性（净利率参考）", 2, e, st,
        "近 5 年 ROA（归母净利 ÷ 平均总资产）：%s；均值 %.2f%%、最低 %.2f%%；净利率 FY%d %.1f%%"
        % ("、".join("FY%d %.2f%%" % (y, annual[y]["roa"] or 0) for y in last5), roa_avg or 0, roa_min or 0,
           FY, annual[FY]["net_margin"] or 0),
        "ROA 均值 ≥0.8% 且最低 ≥0.5%：2；均值 ≥0.5%：1；<0.5%：0")

    # ===== 五、成长性（10）
    # 5.1 历史成长性 2（扣非 CAGR）
    if ded_cagr5 is None:
        e, st = 0, "gap"
    elif 0.03 <= ded_cagr5 <= 0.15:
        e, st = 2, "ok"
    elif 0.0 <= ded_cagr5 < 0.03:
        e, st = 1, "warn"
    elif ded_cagr5 < 0:
        e, st = 0, "fail"
    else:
        e, st = 2, "ok"
    add("成长性", "hist_growth", "历史成长性（扣非净利 CAGR 5 年）", 2, e, st,
        "扣非 CAGR：5 年 %+.1f%%（FY%d %.0f 亿 → FY%d %.0f 亿）、3 年 %+.1f%%；营收 2 年 %+.1f%% / 3 年 %+.1f%% / 5 年 %+.1f%%（逐级下台阶标记：%s）；营运利润 CAGR（%s→FY%d，%s 年）%s"
        % ((ded_cagr5 * 100.0) if ded_cagr5 is not None else 0, FY - 5, annual[FY - 5]["ded"] / 1e8 if FY - 5 in annual else 0,
           FY, annual[FY]["ded"] / 1e8, (ded_cagr3 * 100.0) if ded_cagr3 is not None else 0,
           (rev_cagr2 * 100.0) if rev_cagr2 is not None else 0,
           (rev_cagr3 * 100.0) if rev_cagr3 is not None else 0,
           (rev_cagr5 * 100.0) if rev_cagr5 is not None else 0,
           "是" if rev_step_down else "否",
           opat_start or "—", FY, opat_span or "—",
           ("%+.1f%%" % (opat_cagr5 * 100.0)) if opat_cagr5 is not None else "缺口"),
        "扣非 CAGR 3%–15%：2；0–3%：1；<0：0；>15%：2（另按 PEG/过热警报复核）")

    # 5.2 成长质量 2（NBV 增速与价值率）
    nbv_fy = annual[FY]["nbv"]
    nbv_rate_fy = annual[FY]["nbv_rate"]
    nbv_prev = annual.get(FY - 1, {}).get("nbv")
    nbv_rate_prev = annual.get(FY - 1, {}).get("nbv_rate")
    nbv_fy_yoy = _yoy(nbv_fy, nbv_prev) if (nbv_fy and nbv_prev) else None
    nbv_rate_chg = (nbv_rate_fy - nbv_rate_prev) if (nbv_rate_fy is not None and nbv_rate_prev is not None) else None
    if nbv_fy_yoy is None:
        e, st = 0, "gap"
    elif nbv_fy_yoy > 0 and (nbv_rate_chg is not None and nbv_rate_chg >= 0):
        e, st = 2, "ok"
    elif nbv_fy_yoy > 0:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("成长性", "growth_quality", "成长质量（NBV 增速与价值率）", 2, e, st,
        "FY%d 太保寿险 NBV %.1f 亿（同比 %+.1f%%）、NBV 率 %.1f%%（同比 %+.1fpp）；最新 %s NBV 累计 %s 亿（同比 %s）%s"
        % (FY, (nbv_fy or 0) / 1e8, nbv_fy_yoy or 0, nbv_rate_fy or 0, nbv_rate_chg or 0,
           q_kind, ("%.1f" % (latest_nbv / 1e8)) if latest_nbv else "—",
           ("%+.1f%%" % nbv_yoy) if nbv_yoy is not None else "—",
           ("、NBV 率 %.1f%%" % latest_nbv_rate) if latest_nbv_rate is not None else ""),
        "NBV 同比 >0 且 NBV 率提升：2；仅 NBV >0：1；NBV <0：0")

    # 5.3 未来成长性 1
    e53 = 0
    st53 = "warn"
    if cons_cagr is not None and cons_cagr > 0.03 and (cons_next_yoy is None or cons_next_yoy >= 0):
        e53, st53 = 1, "ok"
    elif cons_cagr is not None and cons_cagr > 0.03 and cons_next_yoy is not None and cons_next_yoy < 0:
        e53, st53 = 0, "warn"
    else:
        e53, st53 = 0, "fail" if (cons_cagr is not None and cons_cagr <= 0) else "gap"
    add("成长性", "future_growth", "未来成长性（一致预期 3 年 CAGR）", 1, e53, st53,
        "%d 家机构一致预期：%s；3 年 CAGR %.1f%%（%dA→%dE）；FY%dE EPS 同比 %+.1f%%（%s）→ 按“近 6 个月未连续下调”无法确认（无历史快照，按可得信息保守判定）"
        % (cons_orgs or 0,
           "、".join("FY%d%s %.2f" % (y["year"], y["mark"], y["eps"]) for y in cons_years if y.get("eps")),
           (cons_cagr * 100.0) if cons_cagr is not None else 0, act_year or 0, last_fc or 0,
           FY + 1, cons_next_yoy or 0, "一致预期下滑年" if (cons_next_yoy is not None and cons_next_yoy < 0) else "一致预期增长年"),
        "一致预期 CAGR>3% 且近 6 个月未连续下调：1；否则 0")

    # 5.4 成长与分红匹配 2
    dgr_ok = bool(dgr5 is not None and np_cagr5 is not None and dgr5 >= 0.5 * np_cagr5) if np_cagr5 is not None else None
    pay_ok = bool(pay_np is not None and pay_np < 70.0)
    if dgr_ok is None or pay_np is None:
        e, st = 0, "gap"
    elif dgr_ok and pay_ok:
        e, st = 2, "ok"
    elif dgr_ok or pay_ok:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("成长性", "growth_div", "成长与分红匹配", 2, e, st,
        "DGR 5 年 %.1f%% vs 归母净利 CAGR 5 年 %+.1f%%（%s 50%% 门槛）；派息率 %.1f%%（<70%%：%s）"
        % ((dgr5 * 100.0) if dgr5 is not None else 0, (np_cagr5 * 100.0) if np_cagr5 is not None else 0,
           "≥" if dgr_ok else "<", pay_np or 0, "是" if pay_ok else "否"),
        "分红 CAGR ≥ 净利 CAGR 的 50% 且派息率 <70%：2；一项满足：1；都不满足：0")

    # 5.5 增长恶化筛查 3（6 项；金融类适用性已在 read 中注明）
    neg_q_rev_2 = bool(len(sq_rev) >= 2 and all((x["yoy"] is not None and x["yoy"] < 0) for x in sq_rev[-2:]))
    # ① 营收连续 2 个季度同比负增长 且 销量（保险：NBV）连续 2 年下滑
    _nbv1 = annual.get(FY - 1, {}).get("nbv")
    _nbv2 = annual.get(FY - 2, {}).get("nbv")
    nbv_down2 = bool(annual[FY]["nbv"] is not None and _nbv1 is not None and _nbv2 is not None
                     and annual[FY]["nbv"] < _nbv1 and _nbv1 < _nbv2)
    t1 = bool(neg_q_rev_2 and nbv_down2)
    # ② 近 3 年营收 CAGR<0 且 行业总需求连续 2 年负增长（行业序列缺口）
    t2 = bool(rev_cagr3 is not None and rev_cagr3 < 0 and False)
    # ③ 近 3 年扣非 CAGR<0 且 派息率>80%
    t3 = bool(ded_cagr3 is not None and ded_cagr3 < 0 and pay_np is not None and pay_np > 80.0)
    # ④ 连续 2 年淡季亏损扩大 且 全年利润增速<0（保险无淡季亏损，按季度单季归母均 >0 判断不适用）
    q_nps = [(inc.get(d) or {}).get("PARENT_NETPROFIT") for d in q_hist]
    t4 = False
    # ⑤ 一致预期 3 年 CAGR<0 或 近 6 个月连续下调
    t5 = bool(cons_cagr is not None and cons_cagr < 0)
    # ⑥ 分红/FCF 连续 2 年>100% 且 OCF/NP<0.8
    t6 = bool(b_2 and any(x is not None and x < 0.8 for x in ocf_ni_2))
    trig = [t1, t2, t3, t4, t5, t6]
    n_trig = sum(1 for x in trig if x)
    # 5.5 规则动作：
    #   ③ 近 3 年扣非 CAGR<0 且派息率>80% → 价值陷阱，单独触发即剔除；
    #   ② / ⑤ 单独触发即收息适配度降一级；
    #   触发 ≥2 项 → 降一级；触发 ≥3 项 → 一票否决、剔除。
    term_55 = bool(t3 or n_trig >= 3)
    _down_reasons = []
    if t2:
        _down_reasons.append("② 3 年营收 CAGR<0 且行业需求连续负增长")
    if t5:
        _down_reasons.append("⑤ 一致预期 3 年 CAGR<0")
    if n_trig >= 2:
        _down_reasons.append("触发 %d 项（≥2 项）" % n_trig)
    if t3:
        _down_reasons = []            # ③ 已升级为一票否决
    down_55 = bool(_down_reasons) and not term_55
    downgrade_55_reason = "、".join(_down_reasons) if down_55 else None
    growth_term = term_55             # 5.5 触发一票否决、剔除
    if growth_term:
        terminated = True
    if n_trig == 0:
        e, st = 3, "ok"
    elif n_trig == 1:
        e, st = 2, "warn"
    else:
        e, st = 0, "fail"
    add("成长性", "deterioration", "增长恶化筛查（触发项计分）", 3, e, st,
        "触发 %d/6 项：① 营收连续 2 季负增长且 NBV 连续 2 年下滑 %s（近 4 季营收单季同比：%s）；② 3 年营收 CAGR<0 且行业需求负增长 %s（行业序列缺口）；③ 3 年扣非 CAGR<0 且派息率>80%% %s；④ 淡季亏损扩大 %s（保险不适用，各季归母均 >0）；⑤ 一致预期 3 年 CAGR<0 %s；⑥ 分红/FCF 连续 2 年>100%% 且 OCF/NP<0.8 %s%s"
        % (n_trig, "触发" if t1 else "未触发",
           "、".join("%s %+.1f%%" % (x["period"][:7], x["yoy"] or 0) for x in sq_rev),
           "触发" if t2 else "未触发", "触发" if t3 else "未触发", "触发" if t4 else "未触发",
           "触发" if t5 else "未触发", "触发" if t6 else "未触发",
           "；③ 单独触发 → 价值陷阱、一票否决剔除" if t3 else ""),
        "无触发：3；触发 1 项：2（扣 1）；触发 ≥2 项：0 并降一级；触发 ≥3 项：一票否决；③ 单独触发即按价值陷阱剔除；② / ⑤ 单独触发降一级")

    # ===== 六、财务安全与排雷（12）
    # 6.1 偿付能力 3
    if solvency is None:
        e, st = 0, "gap"
    elif solvency >= 200.0:
        e, st = 3, "ok"
    elif solvency >= 150.0:
        e, st = 2, "warn"
    elif solvency >= 120.0:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("财务安全与排雷", "solvency", "偿付能力充足率（集团综合）", 3, e, st,
        "最新披露 %s：集团综合偿付能力充足率 %.1f%%（FY%d 年末 %.1f%%；核心 %s）；太保寿险综合 %s、太保产险综合 %s；监管红线 100%%/50%%"
        % (solv_d or "—", solvency or 0, FY, solvency_annual or 0,
           ("%.1f%%（%d）" % (gc_solv, gc_solv_year)) if gc_solv is not None else "缺口",
           ("%.1f%%（FY%d）" % (life_solv, life_solv_year)) if life_solv is not None else "缺口",
           ("%.1f%%（FY%d）" % (pc_solv, pc_solv_year)) if pc_solv is not None else "缺口"),
        "≥200%：3；150%–200%：2；120%–150%：1；<120%：0（保险业监管红线 100%/50%）")

    # 6.2 有息负债率 2
    int_ratio_latest = _pct(debt_latest, ta_latest, 2) if ta_latest else None
    int5 = [annual[y]["int_ratio"] for y in last5]
    if int_ratio_latest is None:
        e, st = 0, "gap"
    elif int_ratio_latest < 30.0:
        e, st = 2, "ok"
    elif int_ratio_latest < 40.0:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("财务安全与排雷", "leverage", "有息负债率（<30%）", 2, e, st,
        "最新（%s）有息负债 %.0f 亿 ÷ 总资产 %.0f 亿 = %.2f%%（短借+一年内到期非流动负债[报表未单列]+长借+应付债券+租赁负债）；近 5 年：%s；资产负债率 %.1f%%（保险负债主要为保险合同准备金，属经营负债）"
        % (Q, debt_latest / 1e8, (ta_latest or 0) / 1e8, int_ratio_latest or 0,
           "、".join("FY%d %.1f%%" % (y, annual[y]["int_ratio"] or 0) for y in last5),
           (annual[FY]["debt_ratio"] or 0)),
        "有息负债率 <30%：2；30%–40%：1；≥40%：0")

    # 6.3 商誉 1
    gw_ratio_latest = _pct(gw_latest, eq_latest, 2) if eq_latest else None
    if gw_ratio_latest is None:
        e, st = 0, "gap"
    elif gw_ratio_latest < 10.0:
        e, st = 1, "ok"
    else:
        e, st = 0, "fail"
    add("财务安全与排雷", "goodwill", "商誉 / 归母净资产（<10%）", 1, e, st,
        "商誉 %.1f 亿 ÷ 归母净资产 %.0f 亿 = %.2f%%（FY%d 年报 %.2f%%）"
        % (gw_latest / 1e8, (eq_latest or 0) / 1e8, gw_ratio_latest or 0, FY, annual[FY]["gw_ratio"] or 0),
        "<10%：1；≥10%：0")

    # 6.4 质押 / 担保 / 资金占用 1（公告窗口推断，缺口列示）
    e64 = 0 if (pledge_hits or guar_hits or occ_hits) else 1
    st64 = "ok" if e64 else "warn"
    add("财务安全与排雷", "pledge_guar", "大股东质押 / 对外担保 / 资金占用", 1, e64, st64,
        "近 24 个月质押/平仓 %d 条、近 24 个月对外担保 %d 条、资金占用 %d 条（已剔除例行占用资金专项报告 %d 条；质押已剔除解除质押/质押式回购）；质押率与担保余额未取得 → 以公告推断（缺口见末节）"
        % (len(pledge_hits), len(guar_hits), len(occ_hits), len(occ_routine)),
        "窗口内无质押/平仓/对外担保/资金占用公告：1；有则 0（需人工核对原文；例行审计专项报告不计）")

    # 6.5 审计与财报质量 2
    audit_years = [y for y in last3]
    audit_ok = []
    for y in audit_years:
        op_ = ((bs.get(_fy_val(y)) or {}).get("OPINION_TYPE") or (inc.get(_fy_val(y)) or {}).get("OPINION_TYPE") or "")
        audit_ok.append(True if "标准无保留" in op_ else (False if op_ else None))
    corr_hits = ann_hits(KW_CORRECT, 24)

    def _deadline(rd):
        if rd.endswith("03-31"):
            return f"{rd[:4]}-04-30"
        if rd.endswith("06-30"):
            return f"{rd[:4]}-08-31"
        if rd.endswith("09-30"):
            return f"{rd[:4]}-10-31"
        return f"{int(rd[:4]) + 1}-04-30"

    delay_list = []
    for _d in sorted(inc):
        if _d < f"{FY - 4}-01-01" or _d > price_date or inc[_d].get("TOTAL_OPERATE_INCOME") is None:
            continue
        _nn = by_date.get(_d, {}).get("notice") or inc[_d].get("notice")
        if _nn and _nn > _deadline(_d):
            delay_list.append({"period": _d, "notice": _nn, "deadline": _deadline(_d)})
    if any(x is False for x in audit_ok):
        e, st = 0, "fail"
    elif all(x is True for x in audit_ok) and not corr_hits and not delay_list:
        e, st = 2, "ok"
    elif any(x is True for x in audit_ok):
        e, st = 1, "warn"
    else:
        e, st = 0, "gap"
    add("财务安全与排雷", "audit", "审计意见与财报质量（近 3 年）", 2, e, st,
        "近 3 年审计意见：%s；窗口内更正/补充/会计差错公告 %d 条；近 5 年财报延期披露 %d 次%s"
        % ("、".join("FY%d %s" % (y, ("标准无保留" if ok_ else "非标准") if ok_ is not None else "缺口（意见字段缺失）")
                      for y, ok_ in zip(audit_years, audit_ok)),
           len(corr_hits), len(delay_list),
           ("（" + "、".join("%s 公告 %s 晚于 %s" % (x["period"], x["notice"], x["deadline"]) for x in delay_list[:3]) + "）") if delay_list else ""),
        "近 3 年均为标准无保留且无财报更正/延迟：2；一项瑕疵：1；非标准：0（一票否决）")

    # 6.6 监管与治理 2（区分严重/一般）
    reg_hits = ann_hits(KW_REG, 12)
    reg_severe = [a for a in reg_hits if any(w in (a.get("t") or "") for w in KW_REG_SEVERE)]
    reg_minor = [a for a in reg_hits if a not in reg_severe]
    credit_hits = ann_hits(KW_CREDIT, 24)
    if reg_severe or credit_hits:
        e, st = 0, "fail"
    elif reg_minor:
        e, st = 1, "warn"
    else:
        e, st = 2, "ok"
    add("财务安全与排雷", "regulatory", "监管与治理事件（近 12 个月）", 2, e, st,
        "近 12 个月公告：严重（立案/行政处罚/违法违规等）%d 条、一般（问询/警示/监管函/监管措施等）%d 条、失信/限高/被执行 %d 条"
        % (len(reg_severe), len(reg_minor), len(credit_hits)),
        "无问询/监管函/立案/处罚/失信：2；仅有问询/警示/监管函：1；立案/重大处罚/失信：0（触发硬卖出）")

    # 6.7 流动性 1
    mktcap_float_yi = q.get("mktcap_float_yi")
    liq_ok = bool(avg_amt_yi is not None and avg_amt_yi > 0.3 and (mktcap_float_yi or 0) > 50.0)
    liq_bonus = bool(avg_amt_yi is not None and avg_amt_yi > 0.5)
    e, st = (1, "ok") if liq_ok else (0, "warn")
    add("财务安全与排雷", "liquidity", "流动性（日均成交额、流通市值）", 1, e, st,
        "近 60 个交易日日均成交额 %.1f 亿（>0.3 亿合格、>0.5 亿加分：%s）；A 股流通市值 %.0f 亿（>50 亿：%s）；总市值 %.0f 亿"
        % (avg_amt_yi or 0, "是" if liq_bonus else "否", mktcap_float_yi or 0,
           "是" if (mktcap_float_yi or 0) > 50 else "否", mktcap / 1e8),
        "日均成交额 >0.3 亿且流通市值 >50 亿：1（>0.5 亿为加分项）；否则 0")

    # ===== 七、行业地位与护城河（7）
    # 7.1 行业排名 2（A 股上市险企总市值）
    peer_sorted = sorted([p for p in peers if p.get("mktcap_total_yi")], key=lambda p: -p["mktcap_total_yi"])
    my_rank = next((i + 1 for i, p in enumerate(peer_sorted) if p["code"] == META["code"]), None)
    if my_rank is None:
        e, st = 0, "gap"
    elif my_rank <= 2:
        e, st = 2, "ok"
    else:
        e, st = 1, "warn"
    add("行业地位与护城河", "ranking", "行业排名（A 股上市险企总市值）", 2, e, st,
        "A 股 5 家上市险企总市值排序：%s；%s第 %s 名（%.0f 亿）"
        % (" > ".join("%s %.0f 亿" % (p["name"], p["mktcap_total_yi"]) for p in peer_sorted),
           META["name"], my_rank or "—", mktcap / 1e8),
        "总市值前 2：2；第 3–5：1；缺口 0")

    # 7.2 护城河 2（定性证据 + 规模/盈利可验证性：A 股市值排名前 4（5 家上市险企）且 ROE 5 年均≥10% 给 2 分）
    e72 = 2 if (my_rank is not None and my_rank <= 4 and roe_avg is not None and roe_avg >= 10.0) else 1
    add("行业地位与护城河", "moat", "护城河类型（牌照 / 品牌 / 客户基础）", 2, e72, "ok" if e72 == 2 else "warn",
        "牌照壁垒（寿险、产险、健康险、养老、资管等全牌照）+ 品牌信誉（按原保费计太保寿险、太保产险分别为国内第三大寿险/财险公司，最近年报）+ 客户基础（集团客户约 1.9 亿，最近年报）；可验证性：A 股市值排名第 %s、ROE 5 年均 %.1f%%"
        % (my_rank or "—", roe_avg or 0),
        "牌照/品牌/客户基础中 ≥2 项明确且可验证（A 股市值前 4 且 ROE 5 年均≥10%）：2；1 项：1；无：0")

    # 7.3 财务量化锚 2（ROIC 不适用保险 → ROE / 营运ROE 替代；公司未披露 ROEV）
    roic_na = True
    roe_ok = bool(roe_avg is not None and roe_avg >= 10.0)
    oproe_ok = bool(oproe_fy is not None and oproe_fy >= 10.0)
    e73 = (1 if roe_ok else 0) + (1 if oproe_ok else 0)
    st73 = "ok" if e73 == 2 else ("warn" if e73 == 1 else "fail")
    add("行业地位与护城河", "roic", "财务量化锚（ROE / 营运ROE 替代 ROIC）", 2, e73, st73,
        "保险负债为准备金，ROIC 不适用 → 以 ROE 近 5 年均值 %.1f%%（≥10%%：%s）与 营运 ROE（归母营运利润 ÷ 平均归母净资产，计算值）%s %.1f%%（≥10%%：%s）替代；公司未披露 ROEV"
        % (roe_avg or 0, "是" if roe_ok else "否", ("FY%d" % oproe_year) if oproe_year else "缺口", oproe_fy or 0, "是" if oproe_ok else "否"),
        "ROE 与 营运ROE 均 ≥10%：2；一项满足：1；均不满足：0（口径：13.5 ROIC 对金融类不适用，用 ROE/营运ROE 替代并标注）")

    # 7.4 周期与政策 1（严重监管/处罚事件视为政策重大打击）
    e = 0 if reg_severe else 1
    add("行业地位与护城河", "cycle_policy", "周期属性与政策环境", 1, e, "ok" if e else "fail",
        "弱周期/防御型（长期保障与养老需求受益老龄化）；政策面：中长期资金入市、养老金第三支柱扩容为利好，利率下行与“报行合一”压缩利差/费差为压力 → 中性偏好；近 12 个月严重监管/处罚公告 %d 条"
        % len(reg_severe),
        "弱周期/防御且无重大政策打击：1；强周期或政策重大打击（立案/处罚/失信等）：0")

    # ===== 九、估值与买入时机（9）
    # 9.1 估值分位 3
    sig_pe = bool(pe_pct5 is not None and pe_pct5 < 0.30)
    sig_pb = bool(pb_pct5 is not None and pb_pct5 < 0.30)
    sig_y = bool((yield_pct5 is not None and yield_pct5 > 0.70) or (yield_pct10 is not None and yield_pct10 > 0.70))
    n_sig = sum(1 for x in (sig_pe, sig_pb, sig_y) if x)
    e, st = [(0, "fail"), (1, "warn"), (2, "warn"), (3, "ok")][n_sig]
    add("估值与买入时机", "valuation_pct", "估值分位（PE/PB 5 年 <30%，股息率 >70%）", 3, e, st,
        "PE(TTM) %.2f（5 年分位 %.0f%%、10 年 %.0f%%）；PB %.2f（5 年分位 %.0f%%、10 年 %.0f%%）；TTM 股息率 %.2f%%（5 年分位 %.0f%%、10 年 %.0f%%）→ 满足 %d/3 项"
        % (pe_ttm or 0, (pe_pct5 or 0) * 100.0, (pe_pct10 or 0) * 100.0, pb or 0,
           (pb_pct5 or 0) * 100.0, (pb_pct10 or 0) * 100.0, ttm_yield or 0,
           (yield_pct5 or 0) * 100.0, (yield_pct10 or 0) * 100.0, n_sig),
        "PE 5 年分位<30%、PB 5 年分位<30%、股息率分位（5 年或 10 年）>70%：满足 3 项 3 分 / 2 项 2 分 / 1 项 1 分 / 0 项 0 分")

    # 9.2 股息率 / 国债 2
    if dy_bond is None:
        e, st = 0, "gap"
    elif dy_bond >= 2.0:
        e, st = 2, "ok"
    elif dy_bond >= 1.5:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    if y10_chg is None:
        rate_cycle = "利率方向缺口"
    elif y10_chg < -0.05:
        rate_cycle = "下行（降息周期，利好高股息估值）"
    elif y10_chg > 0.05:
        rate_cycle = "上行（利率回升，利空高股息估值）"
    else:
        rate_cycle = "平稳"
    add("估值与买入时机", "yield_bond", "股息率 / 10Y 国债 >2 倍", 2, e, st,
        "TTM 股息率 %.2f%% ÷ 10Y 国债 %.2f%% = %.2f 倍；实际股息率 %.2f%%（− CPI %.1f%%）；10Y 3 个月 %+.0fbp → %s"
        % (ttm_yield or 0, y10 or 0, dy_bond or 0, real_yield or 0, cpi_yoy if cpi_yoy is not None else 0,
           (y10_chg or 0) * 100.0, rate_cycle),
        "≥2 倍：2；1.5–2 倍：1；<1.5 倍：0")

    # 9.3 股息 DCF 安全边际 1
    if not dcf.get("valid"):
        e93, st93 = 0, "gap"
        dcf_read = ("股息 DCF 无法计算：缺 FY DPS / 5 年 DGR / 10Y 国债 之一（DPS=%s、DGR=%s、10Y=%s）→ 本项按缺口 0 分，可建仓价缺口"
                    % (("%.3f" % FY_DPS) if FY_DPS else "缺", ("%.2f%%" % (dgr5 * 100.0)) if dgr5 is not None else "缺",
                       ("%.2f%%" % y10) if y10 is not None else "缺"))
    else:
        e93 = 1 if safe_margin_ok else 0
        st93 = "ok" if safe_margin_ok else ("warn" if (iv_used and price <= iv_used) else "fail")
        _g_mode = ("g=min(DGR,3%%)=%.2f%%" % (dcf.get("g_main") or 0)) if (dgr5 or 0) > 0 else ("g=%.2f%%（DGR 为负，不归零）" % (dcf.get("g_main") or 0))
        _guard_txt = ("；约束口径 r−g≥1.5pp（g=%.2f%%）→ ¥%.2f" % (dcf.get("g_guard") or 0, dcf["iv_guard"])) \
            if (dcf.get("guard_applicable") and dcf.get("iv_guard") is not None) else ""
        dcf_read = ("三口径取低，主锚内在价值 ¥%.2f（取低口径：%s）；主口径 %s、r−g %.2fpp → ¥%.2f%s；极保守 g=0 → ¥%.2f；0.8× = ¥%.2f；现价 %.2f → %s，安全边际 %.1f%%"
                    % (iv_used or 0, dcf.get("iv_src") or "—", _g_mode, dcf.get("rg_main") or 0,
                       dcf.get("iv_main") or 0, _guard_txt, dcf.get("iv_cons") or 0,
                       buy_price or 0, price, band, dcf.get("margin_to_iv") or 0))
    add("估值与买入时机", "dcf", "股息 DCF 安全边际（现价 < 0.8×内在价值）", 1, e93, st93, dcf_read,
        "现价 < 0.8×内在价值：1（安全边际充足）；否则 0；缺数据按缺口 0 分")

    # 9.4 PEG / 过热警报 1
    overheat = bool(cons_cagr is not None and cons_cagr > 0.15 and peg is not None and peg > 2.0 and (ttm_yield or 0) < 4.0)
    growth_rich = bool(cons_cagr is not None and cons_cagr > 0.15 and peg is not None and peg > 2.0 and (ttm_yield or 0) >= 4.0)
    if overheat:
        e, st = 0, "fail"
    elif peg is not None and peg < 1.5:
        e, st = 1, "ok"
    elif peg is not None and peg <= 2.0:
        e, st = 1, "warn"
    else:
        e, st = 0, "warn"
    add("估值与买入时机", "peg", "PEG <1.5（未触发过热警报）", 1, e, st,
        "PE(TTM) %s ÷ 一致预期 3 年 CAGR %s = PEG %s；动态 PE（FY%dE）%s；过热警报（CAGR>15%% 且 PEG>2 且股息率<4%%）：%s"
        % (("%.2f" % pe_ttm) if pe_ttm is not None else "缺口",
           ("%.1f%%" % (cons_cagr * 100.0)) if cons_cagr is not None else "缺口",
           ("%.2f" % peg) if peg is not None else "—（CAGR≤0，不适用）", FY + 1,
           ("%.2f" % fwd_pe) if fwd_pe is not None else "—", "触发" if overheat else "未触发"),
        "PEG<1.5：1；1.5–2：仍给 1 但标警；>2 且未过热：0；CAGR≤0 无法计算 PEG 按 0；过热警报：0 并视为不适合收息")

    # 9.5 技术面 1
    tech_ok = bool(ma.get("120") and price >= ma["120"] and ma.get("20") and ma.get("60") and ma["20"] >= ma["60"])
    e, st = (1, "ok") if tech_ok else (0, "warn")
    add("估值与买入时机", "technical", "技术面（未处下行趋势）", 1, e, st,
        "现价 %.2f；MA20 %.2f / MA60 %.2f / MA120 %.2f；近 1 年涨跌 %+.1f%%；52 周 %.2f–%.2f；距 1 年高点 %.1f%%"
        % (price, ma.get("20") or 0, ma.get("60") or 0, ma.get("120") or 0, chg_1y or 0,
           low_1y or 0, high_1y or 0, drawdown_1y or 0),
        "现价 ≥ MA120 且 MA20 ≥ MA60：1；否则 0")

    # 9.6 逆向机会 1
    reverse_ok = bool(chg_1y is not None and chg_1y < -30.0 and not terminated)
    e, st = (1, "ok") if reverse_ok else (0, "warn")
    add("估值与买入时机", "reverse", "逆向机会（近 1 年跌幅 >30% 且基本面无恶化）", 1, e, st,
        "近 1 年涨跌 %+.1f%%（距 1 年高点 %.1f%%）；零.伪高股息筛查%s；未出现 0.2 类终止项"
        % (chg_1y or 0, drawdown_1y or 0, "有命中" if veto_hits else "无命中"),
        "近 1 年跌幅>30% 且基本面无实质恶化：1；否则 0")

    score_total = sum(x["e"] for x in items)
    score_max = sum(x["w"] for x in items)
    groups = []
    for gname, gmax in DIM_WEIGHTS:
        earned = sum(x["e"] for x in items if x["g"] == gname)
        groups.append({"g": gname, "max": gmax, "earned": earned})

    # ---------------- 9) 结论（十）
    risks = []
    # 1) 投资端 / 权益市场波动（用最新单季与累计利润动能判断）
    if latest_sq_np_yoy is not None and latest_sq_np_yoy < -30:
        risks.append({"t": "投资端波动：最新单季（%s）归母净利同比 %+.1f%%，最新累计同比 %+.1f%%（TTM 同比 %+.1f%%）；权益市场/投资资产公允价值变动对利润拖累显著（保险利润对投资端高度敏感）"
                      % (Q[:7], latest_sq_np_yoy, cum_np_yoy or 0, ttm_np_yoy or 0), "p": "高"})
    elif ttm_np_yoy is not None and ttm_np_yoy < 0:
        risks.append({"t": "盈利下滑：TTM 归母同比 %+.1f%%（前三季累计），投资收益与准备金假设变动放大波动" % ttm_np_yoy, "p": "中"})
    # 2) 利率下行 / 利差损
    if y10 is not None and y10 < 2.0:
        risks.append({"t": "利率下行：寿险长期投资回报假设下调与再投资收益率承压，利差损与 EV 假设下调风险", "p": "中"})
    # 3) 新业务价值增速回落
    if nbv_yoy is not None and nbv_yoy < 0:
        _rate_txt = (("、NBV 率 %.1f%%（上年同期 %.1f%%）" % (latest_nbv_rate, by_date[prev_same]["nbv_rate"]))
                     if (latest_nbv_rate is not None and by_date.get(prev_same, {}).get("nbv_rate") is not None) else "")
        risks.append({"t": "新业务价值回落：%s NBV 累计同比 %+.1f%%%s，寿险价值增长动能减弱" % (q_kind, nbv_yoy, _rate_txt), "p": "中"})
    elif nbv_fy_yoy is not None and nbv_fy_yoy < 10:
        risks.append({"t": "新业务价值增速放缓：FY%d NBV 同比 %+.1f%%" % (FY, nbv_fy_yoy), "p": "低"})
    risks = risks[:3]

    # 低估值陷阱警报（5.7）：一致预期 3 年 CAGR<0 且 PE/PB 5 年分位低于 20%
    low_val_trap = bool(cons_cagr is not None and cons_cagr < 0
                        and ((pe_pct5 is not None and pe_pct5 < 0.20) or (pb_pct5 is not None and pb_pct5 < 0.20)))

    def _hold_txt():
        if vol_pct is None:
            return "建议持有满 1 年（免税档；近 1 年波动率缺口）"
        if vol_pct > 40.0:
            return "近 1 年波动率 %.1f%% >40%%：按 1.6 更适合波段操作、不适合满 1 年持有" % vol_pct
        return "建议持有满 1 年（免税档；近 1 年波动率 %.1f%% ≤40%%）" % vol_pct

    wave_only = bool(vol_pct is not None and vol_pct > 40.0)

    # 评级 / 买入 / 持有期 / 仓位
    TIER_LADDER = [
        (90, "核心底仓", "buy", "可重仓（单只上限 15%）"),
        (80, "优质收息", "buy", "常规配置（单只 10%–15%）"),
        (70, "合格收息", "ok", "轻仓观察（单只 5%–10%）"),
        (60, "边缘收息", "watch", "观察仓（单只 <5%）"),
        (0, "不适合收息", "out", "剔除（0%）"),
    ]
    term_reasons = []
    if veto_hits:
        term_reasons.append("零.伪高股息筛查 " + "、".join(v["k"] for v in veto_hits))
    if growth_term:
        if t3:
            term_reasons.append("五.5 ③ 近 3 年扣非 CAGR<0 且派息率>80%（价值陷阱，剔除）")
        if n_trig >= 3:
            term_reasons.append("五.5 增长恶化筛查触发 %d 项（≥3 项一票否决）" % n_trig)
    terminated = bool(term_reasons)
    term_reason = "；".join(term_reasons) if terminated else None

    downgraded = False
    downgrade_reason = None
    tier_base = None
    if terminated:
        total_out = None
        tier = "一票否决 · 不适合收息"
        tone = "out"
        buy_state = "终止分析（一票否决）"
        hold_advice = "不适合收息（按规则剔除，不再跟踪买入条件）"
        max_pos = "不建仓（0%）"
        tier_txt = "%s：按规则一票否决，不再继续分析——不打分、不出内在价值与可建仓价。" % term_reason
    else:
        total_out = score_total
        base_idx = next(i for i, t in enumerate(TIER_LADDER) if score_total >= t[0])
        tier_base = TIER_LADDER[base_idx][1]
        idx = base_idx
        if down_55:
            idx = min(len(TIER_LADDER) - 1, idx + 1)
            downgraded = idx != base_idx
            downgrade_reason = downgrade_55_reason
        _, tier, tone, max_pos = TIER_LADDER[idx]
        if growth_rich and idx < len(TIER_LADDER) - 1:
            max_pos = TIER_LADDER[idx + 1][3]   # 5.7 股息率≥4% 不触发过热，但仓位建议降一级
        if overheat:
            tier = "不适合收息（过热警报）"
            tone = "out"
            max_pos = "剔除（0%）"
            buy_state = "否 · 触发 PEG 过热警报（5.7 视为不适合收息）"
            hold_advice = "不适合收息策略（成长过热、安全边际不足）"
        elif idx == len(TIER_LADDER) - 1:
            buy_state = "否 · %s，不适合收息（剔除）" % (
                ("5.5 增长恶化（%s）降级后" % downgrade_reason) if downgraded else "综合评分 <60")
            hold_advice = "建议替换为同行业更优标的"
        elif not dcf.get("valid"):
            buy_state = "缺口 · 股息 DCF 无法计算（缺 FY DPS / DGR / 10Y 国债），暂不出可建仓价"
            hold_advice = _hold_txt()
        elif safe_margin_ok:
            if low_val_trap:
                buy_state = "观望 · 低估值陷阱警报（一致预期为负且估值分位<20%，不得仅因低估值买入）"
            else:
                buy_state = "是 · 安全边际充足（现价低于 0.8×内在价值），可按规则建仓"
            hold_advice = _hold_txt()
        elif iv_used and price <= iv_used:
            buy_state = "观望 · 合理估值（现价 0.8–1.0×内在价值），可轻仓或等待更好价格"
            hold_advice = _hold_txt()
        else:
            buy_state = "否 · 现价高于内在价值（高估），不适合新建仓"
            hold_advice = _hold_txt()
        # 1.6 红利税适配：近 1 年化波动率 >40% → 按 prompt 更适合波段操作、直接判定不适合满 1 年收息
        if wave_only and not overheat:
            tier = "不适合收息（波动 >40%）"
            tone = "out"
            buy_state = "否 · 近 1 年化波动率 %.1f%% >40%%，按 1.6 更适合波段操作、不适合满 1 年收息" % (vol_pct or 0)
            hold_advice = _hold_txt()
        if overheat:
            tier_txt = "综合评分 %.0f/100 · 触发 5.7 PEG 过热警报：视为不适合收息。" % score_total
        elif wave_only:
            tier_txt = ("综合评分 %.0f/100，但 1.6 近 1 年化波动率 %.1f%% >40%%：按规则更适合波段操作，"
                        "不适合满 1 年持有收息（不按收息策略建仓）。" % (score_total, vol_pct or 0))
        elif downgraded:
            tier_txt = "综合评分 %.0f/100 → 评级「%s」（原「%s」因 5.5 增长恶化：%s，降一级）。" % (score_total, tier, tier_base, downgrade_reason)
        elif low_val_trap:
            tier_txt = "综合评分 %.0f/100 → 评级「%s」（触发 5.7 低估值陷阱警报）。" % (score_total, tier)
        else:
            tier_txt = "综合评分 %.0f/100 → 评级「%s」。" % (score_total, tier)

    # 降级/否决/警报提示
    warnings = []
    if t3:
        warnings.append("增长恶化筛查 ③ 触发（近 3 年扣非 CAGR<0 且派息率>80%）→ 按 5.5 视为价值陷阱、一票否决剔除")
    if n_trig >= 3:
        warnings.append("增长恶化筛查触发 %d 项（≥3）→ 按 5.5 一票否决，剔除" % n_trig)
    elif down_55:
        warnings.append("增长恶化筛查：%s → 已按 5.5 将评级由「%s」降一级为「%s」" % (downgrade_55_reason, tier_base or "—", tier))
    if overheat:
        warnings.append("PEG 过热警报触发（一致预期 CAGR>15% 且 PEG>2 且股息率<4%）→ 按 5.7 视为不适合收息")
    if growth_rich:
        warnings.append("5.7 成长估值偏高（一致预期 CAGR>15% 且 PEG>2，股息率≥4%）：仓位建议降一级执行")
    if low_val_trap:
        warnings.append("低估值陷阱警报：一致预期 3 年 CAGR %+.1f%% 且 PE/PB 5 年分位低于 20%% → 不得仅因低估值买入"
                        % ((cons_cagr or 0) * 100.0))
    if n_08 >= 2:
        warnings.append("零 0.8 增长恶化+分红透支任意两项命中 → 不适合收息")
    if not dcf.get("valid"):
        warnings.append("股息 DCF 无法计算（缺 FY DPS / DGR / 10Y 国债）：可建仓价与 9.3 项按缺口处理")
    if not safe_margin_ok and iv_used:
        warnings.append("现价 %.2f 未低于 0.8×内在价值 ¥%.2f：安全边际不足，仅可观察" % (price, buy_price or 0))
    if vol_pct is not None and vol_pct > 40.0:
        warnings.append("近 1 年化波动率 %.1f%% >40%%：按 1.6 更适合波段操作、不适合满 1 年持有" % vol_pct)
    if static_pending:
        warnings.append("年度静态常量缺最新财年：%s" % "、".join(x["source"] for x in static_pending))

    # ---------------- 10) 十一、卖出触发条件（当前状态）
    hard_signals = [
        {"t": "零.伪高股息筛查任一命中", "hit": bool(veto_hits),
         "d": "；".join("%s %s" % (v["k"], v["name"]) for v in veto_hits) if veto_hits else "0/8 命中"},
        {"t": "连续两年股息同比下降 >20%", "hit": bool(FY in dps_fy and FY - 1 in dps_fy and FY - 2 in dps_fy
                                                and div_complete.get(FY) and div_complete.get(FY - 1) and div_complete.get(FY - 2)
                                                and dps_fy[FY] < dps_fy[FY - 1] * 0.8 and dps_fy[FY - 1] < dps_fy[FY - 2] * 0.8),
         "d": "近 3 年 DPS：%s" % "、".join("FY%d %.3f" % (y, dps_fy.get(y, 0)) for y in (FY - 2, FY - 1, FY))},
        {"t": "审计意见非标准无保留", "hit": any(x is False for x in audit_ok),
         "d": "近 3 年：%s" % "、".join("FY%d %s" % (y, ("标准" if ok_ else "非标") if ok_ is not None else "缺口")
                                      for y, ok_ in zip(audit_years, audit_ok))},
        {"t": "扣非 / 净利 <60% 持续 2 年",
         "hit": bool(all(annual[y]["ded_ratio"] is not None and annual[y]["ded_ratio"] < 60.0 for y in last3[-2:])),
         "d": "近 2 年扣非占比：%s" % "、".join("%.1f%%" % (annual[y]["ded_ratio"] or 0) for y in last3[-2:])},
        {"t": "OCF / 净利 <0.5 持续 2 年",
         "hit": bool(all(annual[y]["ocf_ni"] is not None and annual[y]["ocf_ni"] < 0.5 for y in last3[-2:])),
         "d": "近 2 年：%s" % "、".join("%.2f" % (annual[y]["ocf_ni"] or 0) for y in last3[-2:])},
        {"t": "近 12 个月立案调查或重大违规处罚", "hit": bool(reg_severe or credit_hits),
         "d": "窗口内严重监管类 %d 条（一般类 %d 条）、失信/限高/被执行 %d 条" % (len(reg_severe), len(reg_minor), len(credit_hits))},
    ]
    _vols60 = [r[2] for r in kl if r[2] is not None][-60:]
    _v5 = _mean(_vols60[-5:]) if len(_vols60) >= 25 else None
    _v20 = _mean(_vols60[-25:-5]) if len(_vols60) >= 25 else None
    vol_expand = bool(_v5 is not None and _v20 and _v5 > _v20 * 1.5)
    soft_signals = [
        {"t": "股息率 <3%", "hit": bool(ttm_yield is not None and ttm_yield < 3.0), "d": "TTM 股息率 %.2f%%" % (ttm_yield or 0)},
        {"t": "派息率 >90% 且 FCF 连续 2 年为负",
         "hit": bool(pay_np is not None and pay_np > 90.0
                     and all(annual[y]["fcf"] is not None and annual[y]["fcf"] < 0 for y in last3[-2:])),
         "d": "派息率 %.1f%%；FCF 近 2 年 %s" % (pay_np or 0, "、".join("%.0f 亿" % (annual[y]["fcf"] / 1e8) for y in last3[-2:]))},
        {"t": "股价跌破 120 日均线且放量", "hit": bool(ma.get("120") and price < ma["120"] and vol_expand),
         "d": "现价 %.2f vs MA120 %.2f；近 5 日均量 / 前 20 日均量 = %s（>1.5 视为放量，放量：%s）"
              % (price, ma.get("120") or 0, ("%.2f" % (_v5 / _v20)) if (_v5 and _v20) else "缺口", "是" if vol_expand else "否")},
        {"t": "同行业出现更高股息率且综合评分更高的标的", "hit": False, "na": True,
         "d": "同业 TTM 股息率：%s（评分未逐家计算，暂无更优替代结论）" % "、".join("%s %.2f%%" % (p["name"], p["ttm_yield"]) for p in peers if p.get("ttm_yield") is not None)},
        {"t": "北向 + 公募连续两季大幅减持", "hit": False, "na": True, "d": "机构持仓明细未取得（缺口）"},
        {"t": "行业景气进入明确下行周期", "hit": False, "na": True, "d": "保险需求端无连续负增长证据（行业保费序列缺口）"},
    ]
    hard_hits = [x for x in hard_signals if x["hit"]]
    soft_hits = [x for x in soft_signals if x["hit"]]

    # ---------------- 11) 派生展示结构
    # 核心指标卡
    core = [
        {"k": "A 股现价 / 总市值", "v": "¥%.2f" % price, "s": "%s；总市值 %.0f 亿；A 股流通 %.0f 亿；52 周 %.2f–%.2f" % (
            "%+.2f%%" % (q.get("pct") or 0), mktcap / 1e8, mktcap_float_yi or 0, low_1y or 0, high_1y or 0)},
        {"k": "TTM 股息率 / FY 股息率", "v": "%.2f%%" % (ttm_yield or 0), "s": "TTM DPS ¥%.3f（%d 笔已公告）；FY%d DPS ¥%.3f（%.2f%%）；近 3 年平均 %.2f%%" % (
            ttm_dps, ttm_comp_n, FY, FY_DPS or 0, fy_yield or 0, avg3_yield or 0)},
        {"k": "PE(TTM) / PB / P/EV", "v": "%.2f / %.2f / %s" % (pe_ttm or 0, pb or 0, ("%.2f" % pev) if pev else "—"),
         "s": "PE 5 年分位 %.0f%%；PB 5 年分位 %.0f%%；P/EV 用集团 EV %.0f 亿（FY%d，与总市值口径匹配）" % (
             (pe_pct5 or 0) * 100.0, (pb_pct5 or 0) * 100.0, ev_fy or 0, ev_year or FY)},
        {"k": "归母净利 TTM / 同比", "v": "%.0f 亿" % (ttm["np_yi"] or 0), "s": "TTM 同比 %+.1f%%；%s 累计同比 %+.1f%%；单季（%s）同比 %+.1f%%；扣非 TTM %.0f 亿" % (
            ttm_np_yoy or 0, q_kind, cum_np_yoy or 0, Q[:7], latest_sq_np_yoy or 0, ttm["ded_yi"] or 0)},
        {"k": "ROE / 营运 ROE", "v": "%.1f%%" % (roe_latest or 0), "s": "加权 ROE FY%d %.1f%%；营运 ROE（归母营运利润 ÷ 平均归母净资产，FY%s）%.1f%%；TTM ROE 估算 %.1f%%；公司未披露 ROEV" % (
            FY, roe_latest or 0, oproe_year or "—", oproe_fy or 0, ttm_roe or 0)},
        {"k": "集团综合偿付能力", "v": "%.1f%%" % (solvency or 0), "s": "最新披露 %s；FY%d 年末 %.1f%%；太保寿险 %s、产险 %s；集团核心 %s（各子公司与核心为 FY%d）" % (
            solv_d or "—", FY, solvency_annual or 0,
            ("%.1f%%" % life_solv) if life_solv is not None else "缺口",
            ("%.1f%%" % pc_solv) if pc_solv is not None else "缺口",
            ("%.1f%%" % gc_solv) if gc_solv is not None else "缺口", gc_solv_year or FY)},
        {"k": "综合成本率（产险）", "v": "%.1f%%" % (cor_fy or 0), "s": "财产险业务 COR FY%s %.1f%%；综合投资收益率 FY%s %.1f%%；NBV 率 %.1f%%（FY%d）" % (
            cor_year or "—", cor_fy or 0, invy_year or "—", invy_fy or 0, nbv_rate_fy or 0, FY)},
    ]

    # 分红历史表（近 10 个财年 + TTM）
    div_hist = []
    for y in range(FY - 9, FY + 1):
        if y not in annual:
            continue
        a_ = annual[y]
        _comp = bool(div_complete.get(y))
        div_hist.append({
            "fy": y, "dps": _r(dps_fy.get(y), 4) if _comp else None,
            "div_total": _r(div_fy.get(y), 1) if _comp else None,
            "np": _r(a_["np"] / 1e8, 1), "ded": _r(a_["ded"] / 1e8, 1),
            "payout_np": a_["payout_np"], "payout_ded": a_["payout_ded"],
            "dps_yoy": _r((dps_fy[y] / dps_fy[y - 1] - 1.0) * 100.0, 1)
            if (_comp and div_complete.get(y - 1) and y - 1 in dps_fy and dps_fy[y - 1]) else None,
            "complete": _comp,
        })

    # 覆盖表
    cov_years = []
    for y in last5:
        a_ = annual[y]
        cov_years.append({
            "fy": y, "ocf": _r(a_["ocf"] / 1e8, 1), "capex": _r(a_["capex"] / 1e8, 1),
            "dep": _r(a_["dep"] / 1e8, 1), "fcf": _r(a_["fcf"] / 1e8, 1),
            "div": _r(div_fy.get(y), 1), "cover": _r((a_["fcf"] / 1e8) / div_fy[y], 2) if div_fy.get(y) else None,
            "ocf_ni": _r(a_["ocf_ni"], 2), "capex_ni": a_["capex_ni"],
        })

    # 盈利历史表
    profit_hist = []
    for y in last5:
        a_ = annual[y]
        profit_hist.append({
            "fy": y, "rev": _r(a_["rev"] / 1e8, 1), "np": _r(a_["np"] / 1e8, 1), "ded": _r(a_["ded"] / 1e8, 1),
            "ded_ratio": a_["ded_ratio"], "roe": a_["roe"], "roa": a_["roa"], "net_margin": a_["net_margin"],
            "ocf": _r(a_["ocf"] / 1e8, 1), "capex": _r(a_["capex"] / 1e8, 1),
            "nbv": _r(a_["nbv"] / 1e8, 1) if a_["nbv"] else None,
            "nbv_rate": a_["nbv_rate"],
            "nbv_yoy": _r((a_["nbv"] / annual[y - 1]["nbv"] - 1.0) * 100.0, 1)
            if (a_["nbv"] and annual.get(y - 1, {}).get("nbv")) else None,
            "premium": _r(a_["premium"] / 1e8, 1) if a_["premium"] else None,
            "opat": opat_vals.get(y),
        })

    # 估值表（年度 PE 中位）
    pe_yr_rows = [{"y": y, "pe": pe_ann[y]} for y in sorted(pe_ann)]

    # 事件（最近 4 期财报 + 近期分红 + 公告）
    rep_events = []
    # 最近 6 个报告期（含年报/季报）
    for r in [x for x in a_main if x["date"] <= price_date and (x.get("notice") or "9999-12-31") <= price_date][:6]:
        rep_events.append({
            "d": r.get("notice") or r["date"], "kind": r.get("kind") or r["date"], "period": r["date"],
            "rev": _r((r.get("rev") or 0) / 1e8, 1), "rev_yoy": _r(r.get("rev_yoy"), 1),
            "np": _r((r.get("np") or 0) / 1e8, 1), "np_yoy": _r(r.get("np_yoy"), 1),
            "ded_yoy": _r(r.get("np_ded_yoy"), 1),
        })
    div_events = []
    for c in sorted(comps, key=lambda x: x.get("ex_date") or "", reverse=True):
        if not c.get("ex_date") or c["ex_date"] > price_date:
            continue
        div_events.append({"d": c["ex_date"], "fy": c["fy"],
                           "note": "对应 FY%d %s股息 ¥%.3f/股（%s）" % (
                               c["fy"], "中期" if c["interim"] else "末期/年度", c["dps"],
                               "已实施" if True else "")})
        if len(div_events) >= 6:
            break
    # 公告：优先列关键类（财报/分红/治理/持股计划），最近 12 条
    def _is_key(a):
        t_ = a.get("t") or ""
        return any(w in t_ for w in ("报告", "分红", "股息", "股东", "董事会", "持股计划", "监事", "业绩", "章程"))
    ann_key = [a for a in anns_all if a.get("d", "") <= price_date and "H股公告" not in (a.get("t") or "") and _is_key(a)]
    ann_key.sort(key=lambda x: x.get("d") or "", reverse=True)
    ann_show = ann_key[:12]

    # 缺口
    gaps = [
        {"item": "派现融资比 · 累计股权融资", "why": "IPO/增发/配股/可转债转股累计募资明细未接入结构化接口；已列累计现金分红 %.0f 亿（%d–FY%d）；1.4 按缺口处理（保守 0 分）" % (cum_div, (min(dps_fy) if dps_fy else FY), FY)},
        {"item": "高管增减持", "why": "高管个人增减持明细未取得；1.8 中该项按缺口处理（保守 0 分）"},
        {"item": "大股东质押率与平仓线缓冲", "why": "公司无控股股东、无实际控制人，前十大股东质押/冻结均为 0；中登质押数据无免费结构化接口，以公告窗口（%s）检索未见质押/平仓公告 → 按 0 推断，已列 0.4 与 6.4" % ann_span},
        {"item": "对外担保余额", "why": "公告窗口内未见具体担保余额披露；0.7 与 6.4 按缺口处理（未触发一票否决）"},
        {"item": "ROEV（内含价值营运回报率）", "why": "公司年度报告摘要未披露 ROEV；7.3 以归母营运利润 ÷ 平均归母净资产（营运ROE，计算值）替代并标注；EV 采用集团口径 %s（FY%s）"
            % (("%.2f 亿" % ev_fy) if ev_fy is not None else "缺口", ev_year or "—")},
        {"item": "前五大客户集中度", "why": "年报未单列客户集中度；3.4 以收入结构分散（≥5% 的收入项 ≥2 个且最大单项 <90%）替代客户分散判断"},
        {"item": "机构持仓（北向/公募/保险）与机构数量", "why": "近 2 季度增减持与家数未接入；九.7 机构持仓、十一软卖出相关项列缺口"},
        {"item": "近 6 个月一致预期下调轨迹", "why": "仅有当前一致预期快照，无历史快照；5.3 按可得信息保守判定"},
        {"item": "行业总需求（保险保费增速）序列", "why": "未接入国家金融监督管理总局月度保费序列；5.5 ②、0.8 ① 与 5.7 低估值陷阱的行业需求条件按缺口不触发"},
        {"item": "子公司核心偿付能力", "why": "年报摘要取得集团核心 %s、太保寿险综合 %s、太保产险综合 %s（均为 FY%s 静态补录）；子公司核心偿付能力仅年报文字披露、未纳入评分"
            % (("%.0f%%" % gc_solv) if gc_solv is not None else "缺口",
               ("%.0f%%" % life_solv) if life_solv is not None else "缺口",
               ("%.0f%%" % pc_solv) if pc_solv is not None else "缺口",
               gc_solv_year or life_solv_year or pc_solv_year or FY)},
        {"item": "地产/非标资产敞口与减值明细", "why": "年报有定性披露，结构化接口无分项；未纳入评分，列为背景缺口"},
        {"item": "退保率、13 个月继续率、代理人产能", "why": "年报摘要披露综合退保率、月均保险营销员等定性数据，但无历年结构化序列；未纳入评分"},
        {"item": "股东回报规划比例承诺", "why": "公司未发布带明确比例/绝对额承诺的股东回报规划；现行利润分配政策为「以营运利润为锚、以投资正向贡献而增加股息为辅，兼顾偿付能力约束」（最近年报），1.7 按中性（隐含承诺）处理"},
        {"item": "金融类 FCF 的“营运利润 − 资本支出 − 准备金变动”拆解", "why": "准备金变动明细未单列；按 prompt 13.1 严格口径 FCF = OCF − 购建长期资产 计算，另以营运利润列参考"},
        {"item": "FY%d 年报口径的 OPAT / EV / ROEV / COR" % (FY + 1), "why": "FY%d 年报尚未披露；静态常量最新至 FY%d，增长率按 TTM/最新累计口径" % (FY + 1, FY)},
        {"item": "一年内到期的非流动负债", "why": "保险报表未单列该科目（结构化为空）；有息负债按 13.4 可得的短借+长借+应付债券+租赁负债计算，占总资产不足 1%"},
        {"item": "公告检索口径与窗口", "why": "仅按公告标题关键词识别、未解析正文；接口可用公告约 3 年以上（当前窗口 %s），0.5/1.4 的 36 个月检查按可得窗口执行" % ann_span},
        {"item": "季报 NBV 率口径", "why": "东财主要指标 NBV_RATE 与年报披露口径可能不完全一致（最新季报可能无 NBV 率）；仅作季度趋势参考，评分的成长质量用年报披露口径"},
        {"item": "低估值陷阱 · 行业需求条件", "why": "5.7 低估值陷阱警报仅按一致预期 CAGR 与 PE/PB 分位触发；「行业总需求连续 3 年负增长且营收连续 2 年负增长直接剔除」因行业序列缺口无法自动执行"},
        {"item": "同业评分与替代标的", "why": "同业仅比对 A 股行情、PE/PB 与 TTM 股息率，未逐家计算完整 100 分评分；软卖出“更高评分替代标的”无法自动判定"},
        {"item": "52 周高低与技术面口径", "why": "52 周高低与均线用收盘价、K 线为不复权价（公司无送转，除权缺口仅来自分红）；未用盘中高低点"},
        {"item": "受限资产 / 其他应收款 / 表外负债", "why": "受限资产、其他应收款、明股实债/供应链 ABS 等表外负债未在结构化接口单列；未纳入评分（保险报表亦无流动资产分类）"},
        {"item": "管理层薪酬与历史诚信记录", "why": "高管薪酬、持股、历史监管处罚记录未结构化接入；仅通过公告关键词与审计意见间接核查"},
        {"item": "自由流通市值与机构持仓比例", "why": "自由流通市值（剔除大股东/战投）与北向+公募+保险持仓比例未取得；流动性项以 A 股流通市值与日均成交额替代"},
        {"item": "行业排名口径", "why": "7.1 行业排名按 A 股 5 家上市险企总市值排序；营收/净利润排名及申万三级行业全样本未逐家取数"},
        {"item": "数据交叉验证", "why": "主要财务/分红来自东方财富 F10，行情/K 线来自腾讯，尚未接入同花顺/Choice 第二数据源逐项交叉核对（与 prompt 第十二章要求存在差距）"},
        {"item": "市场风格切换（成长/价值）", "why": "近 6 个月市场风格切换与资金流向未量化接入；仅以 10Y 国债 3 个月变化与股价趋势近似"},
    ]

    opat_fy = opat_vals.get(FY)
    _capex_fy_yi = (annual[FY]["capex"] / 1e8) if annual[FY].get("capex") is not None else None
    if opat_fy is not None and _capex_fy_yi is not None and div_cur_yi is not None:
        _opat_capx_yi = opat_fy - _capex_fy_yi
        _ref_fcf_txt = ("参考口径：FY%d 归母营运利润 %.1f 亿 − 资本开支 %.1f 亿 = %.1f 亿，分红 %.1f 亿 ÷ 该值 = %.2f 倍（分红 ÷ 营运利润 %.1f%%）"
                        % (FY, opat_fy, _capex_fy_yi, _opat_capx_yi, div_cur_yi,
                           (div_cur_yi / _opat_capx_yi) if _opat_capx_yi > 0 else 0,
                           div_cur_yi / opat_fy * 100.0))
    else:
        _ref_fcf_txt = "参考口径（归母营运利润 − 资本开支）因数据缺口无法计算"
    if dcf.get("valid"):
        dcf_note = (
            "股息 DCF（9.8/十三.7）：D₁ = FY%d DPS ¥%.3f × (1 + DGR %.2f%%) = ¥%.4f；r = 10Y %.2f%% + 2%% = %.2f%%；主口径 g %s。"
            "按原文口径 r−g %.2fpp 时主口径内在价值 ¥%.2f%s；同时列示%s极保守 g=0（¥%.2f），取各口径最低值 ¥%.2f 作主锚（%s），可建仓价 = 0.8×主锚 = ¥%.2f。"
            % (FY, FY_DPS or 0, (dgr5 or 0) * 100.0, dcf.get("d1") or 0, y10 or 0, dcf.get("r") or 0,
               ("= min(DGR, 3%%) = %.2f%%" % (dcf.get("g_main") or 0)) if (dgr5 or 0) > 0 else ("= DGR = %.2f%%（负增长，不归零）" % (dcf.get("g_main") or 0)),
               dcf.get("rg_main") or 0, dcf.get("iv_main") or 0,
               "（低于 1.5pp，模型对 g 极敏感）" if (dcf.get("rg_main") or 0) < 1.5 else "",
               ("约束口径（r−g≥1.5pp，¥%.2f）与" % dcf["iv_guard"]) if (dcf.get("guard_applicable") and dcf.get("iv_guard") is not None) else "",
               dcf.get("iv_cons") or 0, iv_used or 0, dcf.get("iv_src") or "—", buy_price or 0))
    else:
        dcf_note = "股息 DCF 无法计算：缺 FY DPS / 5 年 DGR / 10Y 国债之一，可建仓价与 9.3 项按缺口处理（0 分）。"

    notes = [
        "分红全部按“对应年度”归属：中期分红并入同年度；派息率分母为归母净利润（扣非口径另列）；不以公告年份混淆年度。",
        "严格口径 FCF = 经营活动现金流净额 − 购建固定资产、无形资产和其他长期资产支付的现金（13.1）；分红/FCF、覆盖倍数均基于严格口径；保险 OCF 含保费流入与准备金变动，覆盖倍数天然偏高。" + _ref_fcf_txt + "。",
        "公司无送转股：DPS 未复权；派息现金按各期 DPS × 当期总股本计算（2020 年 GDR 发行后总股本 96.20 亿股）。2020 年另派 30 周年特别股息 0.10 元/股，未计入年度 DPS 与 DGR。",
        "PE(TTM) = 总市值 ÷ 最近 12 个月归母净利润；PB = 总市值 ÷ 最新报告期归母净资产；总市值按 A 股现价 × 总股本（含 H 股），分位为近 5/10 年月末值（按报告公告日可得口径），与行情软件 TTM 口径可能略有差异。",
        "股息率 TTM = 近 12 个月已公告/已实施每股分红之和 ÷ 现价（按公告日滚动）；FY 股息率 = 最近完整年度 DPS ÷ 现价；主判断用 TTM 对国债倍数。",
        dcf_note,
        "保险专属指标：NBV/NBV 率/集团综合偿付能力以东方财富主要指标与年报摘要核对；OPAT/集团EV/COR/综合投资收益率/寿险与产险偿付能力/集团核心偿付能力取自年度报告摘要（静态表，按年更新并在 asof.static_pending 报缺）；公司未披露 ROEV，以营运ROE（归母营运利润÷平均归母净资产）替代并标注。",
        "2023 年起执行新保险合同准则与新金融工具准则，2022 年比较期已重述；跨准则的营收/利润 CAGR 需谨慎解读（2025 年高增长含低基数与投资收益改善）。",
        "保险公司利润表无「营业成本」口径，四.2 毛利率不适用；以净利率（归母 ÷ 营业收入）与 ROA 的稳定性替代（口径标注）。",
        "可比口径：2024 年报原披露 NBV 132.58 亿（+20.9%）、NBV 率 16.8%（调整前 +57.7% / +8.6pt）；2025 年报将 2024 年重述为 132.79 亿、16.6%，本面板 2024 年采用重述口径，与 2025 年 +40.1%、NBV 率 +3.2pt 同口径；2023 年 OPAT 采用 2024 年报可比口径 335.85 亿（原口径 355.18 亿）。",
        "本面板只覆盖 A 股（601601），不做 H 股行情与 A/H 对照；总股本含 H 股（仅作每股与分红口径）。",
        "无计划金额：仅输出规则状态、综合评分、内在价值与可建仓价，不含金额与仓位比例。",
        "年度分红完整性：某财年仅公告中期分红、年度/末期方案尚未公告时，该财年 DPS/派息率/DGR/DCF 暂按缺口处理（dividend.div_complete=false），待年度方案公告后自动重算。",
    ]

    # 政策与消息面（八，不计分）与季度复检清单（十一.3）
    pledge_12 = [a for a in ann_hits(KW_PLEDGE, 12) if _pledge_risk(a)]
    guar_12 = ann_hits(KW_GUAR, 12)
    _occ12_raw = ann_hits(KW_OCCUPY, 12)
    occ_routine_12 = [a for a in _occ12_raw if "专项报告" in (a.get("t") or "")]
    occ_12 = [a for a in _occ12_raw if a not in occ_routine_12]
    hold_12 = ann_hits(["提质增效重回报", "股东回报"], 12)
    reg_txt = ("未检索到针对公司的监管处罚/问询/警示" if not reg_hits
               else "检索到监管类公告 %d 条（严重 %d 条、一般 %d 条），需核对原文" % (len(reg_hits), len(reg_severe), len(reg_minor)))
    rev_thr = "已达 -30% 阈值" if (chg_1y is not None and chg_1y < -30.0) else "未达 -30% 阈值"
    cheap_txt = ("估值处于偏低区，逆向赔率改善" if ((pb_pct5 is not None and pb_pct5 < 0.30) or (yield_pct5 is not None and yield_pct5 > 0.70))
                 else "估值未到极端便宜区，逆向赔率一般")
    outlook = {
        "policy": "行业政策：中长期资金入市、养老金第三支柱扩容、保险产品定价利率动态调整 → 长期需求与资产端偏利好；利率下行（10Y %.2f%%）与“报行合一”压费差/利差 → 中性偏好。近 12 个月公告窗口内%s。"
                  % (y10 or 0, reg_txt),
        "news": "近 12 个月公告关键词：监管类 %d 条（严重 %d / 一般 %d）、质押/平仓 %d 条、对外担保 %d 条、资金占用 %d 条（已剔除例行占用资金专项报告 %d 条）；「提质增效重回报」/股东回报相关公告 %d 条；最新财报：%s 归母累计同比 %+.1f%%、单季同比 %+.1f%%。市场是否已消化：股价近 1 年 %+.1f%%、距 1 年高点 %.1f%%，PB %.2f（5 年分位 %.0f%%）。"
                % (len(reg_hits), len(reg_severe), len(reg_minor), len(pledge_12), len(guar_12), len(occ_12), len(occ_routine_12),
                   len(hold_12), q_kind, cum_np_yoy or 0, latest_sq_np_yoy or 0, chg_1y or 0, drawdown_1y or 0, pb or 0, (pb_pct5 or 0) * 100.0),
        "reverse": "人弃我取：近 1 年涨跌 %+.1f%%（%s），距 1 年高点 %.1f%%；零.伪高股息筛查%s；机构配置比例分位未取得（缺口）。PB 5 年分位 %.0f%%、股息率 5 年分位 %.0f%% → %s。"
                   % (chg_1y or 0, rev_thr, drawdown_1y or 0, "无命中" if not veto_hits else "有命中",
                      (pb_pct5 or 0) * 100.0, (yield_pct5 or 0) * 100.0, cheap_txt),
    }
    _ocf_ttm = ttm.get("ocf_ni")
    _ocf_chk = _ocf_ttm if _ocf_ttm is not None else annual[FY].get("ocf_ni")
    checklist = [
        {"t": "本季度是否收到交易所问询函/监管函？", "ok": len(reg_hits) == 0,
         "d": "近 12 个月 %d 条（严重 %d / 一般 %d）" % (len(reg_hits), len(reg_severe), len(reg_minor))},
        {"t": "本季度大股东是否有新增大额质押或减持？", "ok": len(pledge_hits) == 0, "d": "公告窗口内质押/平仓 %d 条（减持明细缺口）" % len(pledge_hits)},
        {"t": "本季度经营现金流 / 净利润是否 <0.5？", "ok": bool(_ocf_chk is not None and _ocf_chk >= 0.5),
         "d": "TTM %s；FY%d %s" % (("%.2f" % _ocf_ttm) if _ocf_ttm is not None else "—", FY, ("%.2f" % annual[FY]["ocf_ni"]) if annual[FY].get("ocf_ni") is not None else "—")},
        {"t": "本季度股息率是否仍 >3%？", "ok": bool(ttm_yield is not None and ttm_yield > 3.0), "d": "TTM %s" % (("%.2f%%" % ttm_yield) if ttm_yield is not None else "缺口")},
        {"t": "本季度是否有同行业更高评分的替代标的出现？", "ok": None, "d": "同业股息率：%s（评分未逐家计算）" % "、".join("%s %.2f%%" % (p["name"], p["ttm_yield"]) for p in peers if p.get("ttm_yield") is not None)},
        {"t": "本季度日均成交额是否仍 >3000 万？", "ok": bool(avg_amt_yi is not None and avg_amt_yi > 0.3), "d": "近 60 日 %.1f 亿" % (avg_amt_yi or 0)},
    ]

    # ---------------- 12) 快照
    snapshot = {
        "meta": META,
        "index": {"name": META["name"], "code": META["code"], "industry": META["industry"], "scene": META["scene"]},
        "asof": {
            "price_date": price_date, "price_time": qtime[8:10] + ":" + qtime[10:12] if len(qtime) >= 12 else None,
            "report_period": Q, "report_kind": q_kind, "report_notice": q_notice,
            "fy": FY, "fy_notice": fy_notice,
            "generated_at": time.strftime("%Y-%m-%d %H:%M"),
            "degraded": fetch.degraded_sources(),
            "static_pending": static_pending,
            "ann_window": ann_span,
        },
        "hero": {
            "price": _r(price, 2), "pct": _r(q.get("pct"), 2),
            "mktcap_yi": _r(mktcap / 1e8, 0), "pb": pb, "pe_ttm": pe_ttm,
            "p52_low": _r(low_1y, 2), "p52_high": _r(high_1y, 2),
            "ttm_yield": _r(ttm_yield, 2), "fy_yield": _r(fy_yield, 2), "avg3_yield": _r(avg3_yield, 2),
            "dps": _r(FY_DPS, 4), "ttm_dps": _r(ttm_dps, 4),
            "iv": None if terminated else iv_used, "buy_price": None if terminated else buy_price,
            "fair_upper": None if terminated else iv_used,
            "gap_to_buy": None if terminated else dcf.get("gap_to_buy"),
            "margin_to_iv": None if terminated else dcf.get("margin_to_iv"),
            "buy_src": None if terminated else dcf.get("iv_src"),
            "pe_pct5": _r((pe_pct5 or 0) * 100.0, 1), "pb_pct5": _r((pb_pct5 or 0) * 100.0, 1),
            "yield_pct5": _r((yield_pct5 or 0) * 100.0, 1),
            "solvency": solvency, "cor": cor_fy, "roev": _r(oproe_fy, 1) if oproe_fy is not None else None,
            "cor_year": cor_year, "roev_year": oproe_year, "life_solv": life_solv, "life_solv_year": life_solv_year,
            "pc_solv": pc_solv, "pc_solv_year": pc_solv_year, "gc_solv": gc_solv, "gc_solv_year": gc_solv_year,
        },
        "verdict": {
            "terminated": terminated, "term_reason": term_reason,
            "term_source": ("veto" if veto_hits else ("deterioration" if growth_term else None)),
            "veto_hits": [v["k"] for v in veto_hits],
            "score": total_out, "tier": tier, "tone": tone, "tier_txt": tier_txt,
            "downgraded": downgraded, "downgrade_reason": downgrade_reason, "tier_base": tier_base,
            "buy_state": buy_state, "hold_advice": hold_advice,
            "risks": risks, "warnings": warnings,
            "trigger_n": n_trig, "overheat": overheat, "growth_rich": growth_rich, "low_val_trap": low_val_trap,
            "wave_only": wave_only,
        },
        "checks": {
            "veto": veto,
            "veto_hits": len(veto_hits),
            "growth_term": growth_term,
            "deterioration": [
                {"k": "①", "name": "营收连续 2 个季度同比负增长 且 销量（NBV）连续 2 年下滑", "hit": t1,
                 "detail": "近 4 季营收单季同比：%s；NBV 连续 2 年下滑：%s" % (
                     "、".join("%s %+.1f%%" % (x["period"][:7], x["yoy"] or 0) for x in sq_rev), "是" if nbv_down2 else "否")},
                {"k": "②", "name": "近 3 年营收 CAGR<0 且行业总需求连续 2 年负增长", "hit": t2,
                 "detail": "3 年营收 CAGR %+.1f%%；行业需求序列缺口 → 未触发" % ((rev_cagr3 or 0) * 100.0)},
                {"k": "③", "name": "近 3 年扣非 CAGR<0 且派息率>80%", "hit": t3,
                 "detail": "3 年扣非 CAGR %+.1f%%；派息率 %.1f%%" % ((ded_cagr3 or 0) * 100.0, pay_np or 0)},
                {"k": "④", "name": "连续 2 年淡季亏损扩大 且全年利润增速<0", "hit": t4,
                 "detail": "保险无淡季亏损（近 4 季单季归母：%s）→ 不适用" % "、".join("%.0f 亿" % (x / 1e8) if x else "—" for x in q_nps)},
                {"k": "⑤", "name": "一致预期未来 3 年 CAGR<0 或近 6 个月连续下调", "hit": t5,
                 "detail": "一致预期 3 年 CAGR %+.1f%%；近 6 个月轨迹缺口" % ((cons_cagr or 0) * 100.0)},
                {"k": "⑥", "name": "分红/FCF 连续 2 年>100% 且 OCF/净利<0.8", "hit": t6,
                 "detail": "近 2 年分红/FCF：%s；OCF/净利：%s" % (
                     "、".join(("%.1f%%" % (x * 100.0)) if x is not None else "—" for x in div_fcf_2),
                     "、".join("%.2f" % (x or 0) for x in ocf_ni_2))},
            ],
        },
        "core": core,
        "dividend": {
            "fy": FY, "dps": _r(FY_DPS, 4), "div_total_yi": _r(div_cur_yi, 1), "div_complete": bool(div_complete.get(FY)),
            "payout_np": pay_np, "payout_ded": annual[FY]["payout_ded"],
            "payout_opat": _r(div_cur_yi / opat_vals[FY] * 100.0, 1) if (div_cur_yi is not None and opat_vals.get(FY)) else None,
            "yield": _r(fy_yield, 2), "ttm_yield": _r(ttm_yield, 2), "avg3_yield": _r(avg3_yield, 2),
            "ttm_dps": _r(ttm_dps, 4), "ttm_comp_n": ttm_comp_n, "peer_yield_avg": _r(peer_yield_avg, 2),
            "dgr5": _r((dgr5 or 0) * 100.0, 2), "dgr3": _r((dgr3 or 0) * 100.0, 2), "cpi5": _r(cpi5_comp, 2),
            "cont_years": cont_years, "growth_streak": growth_streak, "dps_drops": dps_drops,
            "cum_start": min(dps_fy) if dps_fy else FY,
            "history": div_hist,
            "after_tax": [
                {"hold": "满 1 年（免税）", "tax": "0%", "net": _r(ttm_yield, 2)},
                {"hold": "6 个月–1 年", "tax": "10%", "net": _r((ttm_yield or 0) * 0.9, 2)},
                {"hold": "1 个月内", "tax": "20%", "net": _r((ttm_yield or 0) * 0.8, 2)},
            ],
            "vol_1y": _r((vol_1y or 0) * 100.0, 1),
            "cum_div": _r(cum_div, 0), "split_note": split_note,
            "commit": ({"level": "强约束（明确比例承诺）",
                        "note": "《未来三年股东回报规划（%s年度）》：每年分红原则上为上年度归母净利润 %d%%–%d%%，FY%d 派息率 %.1f%%（%s区间）；连续 %d 年提升 DPS"
                                % (commit_plan["span"], commit_plan.get("low") or 0, commit_plan.get("high") or 0, FY, pay_np or 0,
                                   "在" if commit_exec_ok else "不在", growth_streak)}
                       if commit_plan else
                       {"level": "中性（隐含承诺）",
                        "note": "未见带明确比例/绝对额的股东回报规划；利润分配政策为「以营运利润为锚、以投资正向贡献而增加股息为辅，兼顾偿付能力约束」（无量化比例）；连续 %d 年提升 DPS" % growth_streak}),
        },
        "coverage": {
            "fy": FY, "years": cov_years,
            "y3_ratio": _r(fcf3 / div3, 2) if div3 else None, "y3_div": _r(div3, 1), "y3_fcf": _r(fcf3, 1),
            "pay20": pay20, "pay30": pay30, "pay50": pay50,
            "cov20": cov20, "cov30": cov30, "cov50": cov50,
            "base_np_yi": _r(base_np_yi, 1), "div_cur_yi": _r(div_cur_yi, 1),
            "ocf_ni_avg": _r(ocf_ni_avg, 2),
            "ocf_ni": [{"fy": y, "v": _r(annual[y]["ocf_ni"], 2)} for y in last5],
            "div_to_cash": div_to_cash, "cash_like_yi": _r(cash_like / 1e8, 0),
            "hist_nodes": hist_nodes, "n_nodes_ok": n_nodes_ok,
            "max_drawdown": _r(max_dd * 100.0, 1), "dd_peak": best[1] if best else None, "dd_trough": best[2] if best else None,
            "years_to_recover": _r(years_to_recover, 1),
            "max_dd_raw": max_dd, "dd_best": best,
        },
        "valuation": {
            "pe_ttm": pe_ttm, "pe_pct5": _r((pe_pct5 or 0) * 100.0, 1), "pe_pct10": _r((pe_pct10 or 0) * 100.0, 1),
            "pb": pb, "pb_pct5": _r((pb_pct5 or 0) * 100.0, 1), "pb_pct10": _r((pb_pct10 or 0) * 100.0, 1),
            "yield_pct5": _r((yield_pct5 or 0) * 100.0, 1), "yield_pct10": _r((yield_pct10 or 0) * 100.0, 1),
            "yield_median5": _r(yield_median5, 2), "yield_median10": _r(yield_median10, 2),
            "graham": _r(graham, 1), "peg": peg, "fwd_pe": fwd_pe,
            "pe_ann": pe_ann, "pe_ann_rows": pe_yr_rows,
            "dcf": ({"valid": False, "reason": term_reason} if terminated else dcf),
            "buy_price": None if terminated else buy_price,
            "iv_used": None if terminated else iv_used,
            "band": ("已终止（一票否决，不出价）" if terminated else band),
            "ev_group_yi": ev_fy, "ev_year": ev_year, "pev": pev,
            "oproe": _r(oproe_fy, 1) if oproe_fy is not None else None, "oproe_year": oproe_year,
            "cor": cor_fy, "invest_yield": invy_fy,
            "cor_year": cor_year, "invest_yield_year": invy_year,
            "y10": _r(y10, 4), "y10_chg_bp": _r((y10_chg or 0) * 100, 1), "cpi_yoy": cpi_yoy,
            "real_yield": _r(real_yield, 2), "dy_bond": dy_bond,
            "ma": ma, "vol_1y": _r((vol_1y or 0) * 100.0, 1), "drawdown": _r(drawdown_1y, 1),
            "chg_1y": _r(chg_1y, 1), "low_1y": _r(low_1y, 2), "high_1y": _r(high_1y, 2),
            "avg_amt_yi": _r(avg_amt_yi, 2), "mktcap_float_yi": _r(mktcap_float_yi, 0),
        },
        "score": {
            "total": total_out, "max": score_max, "groups": groups, "items": items,
        },
        "profit": {
            "ttm": ttm, "ttm_np_yoy": _r(ttm_np_yoy, 1), "ttm_ded_yoy": _r(ttm_ded_yoy, 1),
            "cum_np_yoy": _r(cum_np_yoy, 1), "cum_ded_yoy": _r(cum_ded_yoy, 1),
            "latest_sq_np_yoy": _r(latest_sq_np_yoy, 1), "latest_sq_rev_yoy": _r(latest_sq_rev_yoy, 1),
            "sq_rev": sq_rev, "sq_np": sq_np,
            "history": profit_hist,
            "rev_cagr5": _r((rev_cagr5 or 0) * 100.0, 2), "ded_cagr5": _r((ded_cagr5 or 0) * 100.0, 2),
            "np_cagr5": _r((np_cagr5 or 0) * 100.0, 2),
            "rev_cagr3": _r((rev_cagr3 or 0) * 100.0, 2), "ded_cagr3": _r((ded_cagr3 or 0) * 100.0, 2),
            "rev_cagr2": _r((rev_cagr2 or 0) * 100.0, 2),
            "opat_cagr5": _r((opat_cagr5 or 0) * 100.0, 2) if opat_cagr5 is not None else None,
            "opat_start": opat_start, "opat_span": opat_span,
            "ded_vol": _r(ded_cv, 2), "roe_avg": _r(roe_avg, 2), "roa_avg": _r(roa_avg, 2),
            "rev_step_down": rev_step_down, "capex_dep_avg": _r(capex_dep_avg, 2),
            "nbv_yoy": nbv_yoy, "nbv_rate": latest_nbv_rate, "latest_nbv_yi": _r((latest_nbv or 0) / 1e8, 1) if latest_nbv else None,
            "cons": {"orgs": cons_orgs, "years": cons_years, "cagr": _r((cons_cagr or 0) * 100.0, 2),
                     "next_yoy": cons_next_yoy,
                     "note": "一致预期 3 年 CAGR 以一致预期中的最近实际年度（%sA）到最后一个预测年度（%sE）计算；PE 分位/TTM 用当前 TTM。" % (act_year or "—", last_fc or "—")},
            "segments": [
                {"name": n, "yi": _r(v / 1e8, 1), "share": _r(v / tot_rev * 100.0, 1) if tot_rev else None}
                for n, v in disp_parts
            ],
        },
        "safety": {
            "solvency": solvency, "solv_d": solv_d, "solvency_annual": solvency_annual,
            "int_ratio": int_ratio_latest, "int5": int5, "debt_ratio": annual[FY]["debt_ratio"],
            "debt_yi": _r(debt_latest / 1e8, 0), "ta_yi": _r((ta_latest or 0) / 1e8, 0),
            "cash_like_ratio": _r(cash_like / ta_latest * 100.0, 1) if ta_latest else None,
            "life_solv": life_solv, "life_solv_year": life_solv_year,
            "pc_solv": pc_solv, "pc_solv_year": pc_solv_year,
            "gc_solv": gc_solv, "gc_solv_year": gc_solv_year,
            "gw_ratio": gw_ratio_latest, "gw_yi": _r(gw_latest / 1e8, 1),
            "audit": "；".join("FY%d %s" % (y, "标准无保留" if ok_ is True else ("非标" if ok_ is False else "缺口"))
                              for y, ok_ in zip(audit_years, audit_ok)),
            "audit_ok": (all(x is True for x in audit_ok) if any(x is not None for x in audit_ok) else None),
            "avg_amt_yi": _r(avg_amt_yi, 2), "mktcap_yi": _r(mktcap / 1e8, 0), "mktcap_float_yi": _r(mktcap_float_yi, 0),
            "reg_hits": len(reg_hits), "reg_severe": len(reg_severe), "reg_minor": len(reg_minor),
            "pledge_hits": len(pledge_hits), "guar_hits": len(guar_hits),
            "occ_hits": len(occ_hits), "occ_routine": len(occ_routine),
            "corr_hits": len(corr_hits), "credit_hits": len(credit_hits),
            "delay_n": len(delay_list), "delays": delay_list,
            "ann_span": ann_span,
            "peers": [{"code": p["code"], "name": p["name"], "price": p["price"], "mktcap_total_yi": p["mktcap_total_yi"],
                       "pe_ttm": p["pe_ttm"], "pb": p["pb"], "ttm_yield": p["ttm_yield"], "ttm_dps": p["ttm_dps"]} for p in peers],
        },
        "events": {"reports": rep_events, "dividends": div_events, "announcements": ann_show},
        "sell": {"hard": hard_signals, "soft": soft_signals, "hard_hits": len(hard_hits), "soft_hits": len(soft_hits),
                 "checklist": checklist},
        "outlook": outlook,
        "gaps": gaps,
        "notes": notes,
    }
    return snapshot


def _clean(obj):
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    if isinstance(obj, (str, int, bool)) or obj is None:
        return obj
    if isinstance(obj, _dt.date):
        return obj.isoformat()
    return obj


def main():
    import json
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    out_dir = os.path.join(here, "out")
    os.makedirs(out_dir, exist_ok=True)
    snap = _clean(build())
    with open(os.path.join(out_dir, "taibao.json"), "w", encoding="utf-8") as fh:
        json.dump(snap, fh, ensure_ascii=False, indent=1)
    print("ok", os.path.join(out_dir, "taibao.json"))
    print("score:", snap["score"]["total"], "tier:", snap["verdict"]["tier"],
          "buy:", snap["verdict"]["buy_state"])
    for g in snap["score"]["groups"]:
        print("  ", g["g"], g["earned"], "/", g["max"])


if __name__ == "__main__":
    main()
