#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
东阿阿胶（000423.SZ，A 股）· 医药收息规则面板 · 计算引擎（品牌中药 / 中药 OTC：阿胶及滋补品为核心）

规则来源：《医药收息prompt.md》（1153 行），子行业卡：14.2「品牌中药、中药 OTC」。
只做 A 股：不取港股/其他市场行情；市值按 A 股收盘价 × 总股本。

主流程：
  1) 取数（fetch.py）：A 股行情、主要指标、三大报表、主营构成、分红、一致预期、
     K 线（不复权 + 前复权）、10Y 国债、CPI、公告、同业行情
  2) 年度序列（近 10 年）与 TTM（最新报告期，公告日 ≤ 价格日）
  3) 零章：0.1 适用范围 + 0.2 十项一票否决 + 5.5 增长恶化决策表
  4) 第一章：正常化常规股息（冲击年去峰去谷）、可持续股息率、TTM 股息率、派息率、DGR
  5) 第二章：单一 FCF 口径压力测试（常规 −20%/−30%、C2 院外零售需求情景、集采定性、历史节点）
  6) 第三章至第七章：现金流、盈利、成长、财务安全、行业地位与护城河
  7) 第八章至第九章：政策与利率、估值（扣非 PE 中枢 × 正常化扣非 EPS，受 3% 股息率上限约束）
  8) 第十章：质量分 80 + 买点分 20、降档台账、分批挂单（下沿以下档取消，不展示金额）
  9) 第十一章：硬/软卖出与季度复检
"""

import datetime as _dt
import math
import statistics
import time

import fetch

META = {
    "id": "dongeejiao",
    "name": "东阿阿胶",
    "code": "000423",
    "industry": "医药 · 中药 OTC（阿胶及滋补品为核心）",
    "scene": "品牌中药 / 中药 OTC",
    "scene_full": "品牌中药 / 中药 OTC（阿胶块、复方阿胶浆、桃花姬阿胶糕等，阿胶及系列产品占营收 92%+；华润系控股）",
    "risk_premium": 0.040,     # 品牌中药/中药 OTC：4.0%
    "g_cap": 0.030,
    "payout_lo": 0.40,         # 品牌中药/中药 OTC 40%–70%
    "payout_hi": 0.70,
    "r_floor": 0.065,
    "quality_max": 80,
    "buy_max": 20,
    "yield_floor": 0.03,
}

PLAN_TIERS = [(72, 20), (64, 15), (56, 10), (48, 5)]
PLAN_STEPS = [20, 15, 10, 5, 0]

KW_PLEDGE = ["质押", "平仓", "补充质押", "解除质押"]
KW_GUAR = ["对外担保", "担保进展", "担保额度", "为子公司提供担保", "为孙公司提供担保"]
KW_OCC = ["资金占用", "非经营性资金占用", "关联方资金往来"]
KW_OCC_ROUTINE = ["占用资金专项报告", "非经营性资金占用及其他关联资金往来"]
KW_PENALTY = ["行政处罚", "立案调查", "市场禁入", "监管措施", "警示函", "监管函", "纪律处分"]
KW_INQUIRY = ["问询函", "关注函", "监管工作函"]
KW_RECALL = ["召回", "质量处罚", "飞行检查", "收回GMP", "暂停挂网", "撤销", "失信"]
KW_REDUCE = ["减持", "减持计划", "集中竞价减持"]
KW_INCREASE = ["增持", "增持计划"]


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
    v = [a for a in vals if a is not None]
    if not v or x is None:
        return None
    return sum(1 for a in v if a <= x) / float(len(v))


def _ymd(s):
    return str(s or "")[:10]


def _add_years(d, n):
    try:
        return d.replace(year=d.year + n)
    except ValueError:                      # 2/29
        return d.replace(year=d.year + n, day=28)


# ------------------------------------------------------------------ 主计算
def build():
    data = fetch.load_all()
    q = (data.get("quote") or {}).get("a")
    if not q or q.get("price") is None:
        raise RuntimeError("A 股行情缺失（sz000423），无法计算东阿阿胶面板")

    price = float(q["price"])
    qtime = str(q.get("time") or "")
    price_date = f"{qtime[0:4]}-{qtime[4:6]}-{qtime[6:8]}" if len(qtime) >= 8 and qtime[:8].isdigit() else None
    if not price_date:
        raise RuntimeError("行情时间字段异常，无法确定价格日")

    a_main = data.get("a_main") or []
    by_date = {r["date"]: r for r in a_main}
    inc = data.get("income") or {}
    cf = data.get("cashflow") or {}
    bs = data.get("balance") or {}
    divs = data.get("a_div") or []
    mainop = [r for r in (data.get("mainop") or []) if (r.get("date") or "") <= price_date]
    anns_all = [a for a in (data.get("announcements") or []) if not a.get("d") or a.get("d") <= price_date]

    def _seg_row(date_, kw_, type_="2"):
        for r_ in mainop:
            if r_.get("date") == date_ and r_.get("type") == type_ and kw_ in (r_.get("name") or ""):
                return r_
        return {}

    def _seg_ratio(date_, kw_, type_="2"):
        return (_seg_row(date_, kw_, type_).get("ratio") or 0.0) * 100.0

    # 最新报告期：公告日 ≤ 价格日，且有扣非数据
    q_dates = sorted(d for d in inc
                     if d <= price_date
                     and inc[d].get("DEDUCT_PARENT_NETPROFIT") is not None
                     and ((by_date.get(d, {}).get("notice") or inc[d].get("notice") or "9999-12-31") <= price_date))
    if not q_dates:
        raise RuntimeError("没有可用的财务报告期")
    Q = q_dates[-1]
    Qy, Qm = int(Q[:4]), Q[5:7]
    q_notice = by_date.get(Q, {}).get("notice") or inc.get(Q, {}).get("notice")

    # 完整年度：已公告年报（12-31 且公告日 ≤ 价格日）
    years = sorted(int(d[:4]) for d in inc
                   if d.endswith("12-31") and d <= price_date
                   and inc[d].get("TOTAL_OPERATE_INCOME") is not None
                   and ((by_date.get(d, {}).get("notice") or inc[d].get("notice") or "9999-12-31") <= price_date))
    if not years:
        raise RuntimeError("没有可用年报")
    FY = years[-1]

    # 公告窗口与关键词
    ann_window = (min((a.get("d") or "" for a in anns_all), default=None),
                  max((a.get("d") or "" for a in anns_all), default=None))
    ann_span = ("%s 至 %s" % ann_window) if ann_window[0] and ann_window[1] else "无数据"

    def ann_hits(words, months, exclude=()):
        if not anns_all or not price_date:
            return []
        cut = (_dt.date.fromisoformat(price_date) - _dt.timedelta(days=30 * months)).isoformat()
        out = []
        for a in anns_all:
            d = a.get("d") or ""
            t = a.get("t") or ""
            if d < cut:
                continue
            if any(w in t for w in words) and not any(x in t for x in exclude):
                out.append(a)
        return out

    # 年度静态披露是否覆盖最新财年
    static_pending = []
    for _key, _label, _extra in [
        ("collection_products", "年度常量·集采品种收入", "集采收入占比按缺口处理（按其他成熟医药）"),
        ("restricted_cash_yi", "年度常量·受限货币资金", "受限资金按 0 处理（存贷双高第①条偏松）"),
        ("guarantee_out_yi", "年度常量·对外担保（并表外）", "0.7 对外担保按缺口处理"),
        ("guarantee_total_yi", "年度常量·对外担保余额（含并表）", "仅披露项按缺口处理"),
        ("rd_capitalized_yi", "年度常量·研发资本化金额", "资本化率按 0 处理"),
        ("rd_total_yi", "年度常量·研发投入合计", "研发总投入按费用化+资本化估算"),
        ("dividend_commit", "年度常量·分红承诺", "1.7 按中性处理"),
        ("controlling_share_pct", "年度常量·控股股东持股比例", "0.2-4 与治理说明按缺口处理"),
        ("pledge_ratio_pct", "年度常量·大股东质押比例", "0.2-4 / 维度六质押项按缺口处理"),
        ("customer_concentration", "年度常量·客户/供应商集中度", "3.4 只作定性说明"),
        ("esop_pct", "年度常量·员工持股/激励", "仅披露项按缺口处理"),
        ("deposit_cash_yi", "年度常量·大额存单/定期存款", "类现金资产按 0 处理（净现金与现金分红覆盖年数偏低）"),
        ("share_split_note", "年度常量·送转记录", "按近 10 年无送转处理"),
    ]:
        _vals = (fetch.STATIC_DISCLOSURES.get(_key) or {}).get("values") or {}
        if _vals and FY not in _vals:
            static_pending.append({"source": _label, "error": "缺 FY%d（最新至 %s），%s" % (FY, max(_vals), _extra)})

    # 送转事件是否覆盖当前股本口径：若当前股本显著高于 FY 分红登记股本，但 split_events 无对应除权日 → 提示补录
    _split_ev0 = (fetch.STATIC_DISCLOSURES.get("split_events", {}) or {}).get("events") or []
    _fy_div_sh = [float(r_.get("shares") or 0) for r_ in divs
                  if r_.get("fy") == FY and r_.get("shares") and r_.get("dps") is not None
                  and (r_.get("plan_notice") or r_.get("ex_date") or "") <= price_date]
    if _fy_div_sh and q.get("shares_total"):
        _sh_now_q = float(q.get("shares_total") or 0)
        _sh_fy_max = max(_fy_div_sh)
        _fy_ex = [r_.get("ex_date") for r_ in divs if r_.get("fy") == FY and r_.get("ex_date")]
        _fy_ex_max = max(_fy_ex) if _fy_ex else ""
        if _sh_fy_max and _sh_now_q / _sh_fy_max > 1.05 and not any(e_.get("ex_date", "") >= _fy_ex_max for e_ in _split_ev0 if _fy_ex_max):
            static_pending.append({"source": "年度常量·送转事件", "error": "当前股本较 FY%d 分红登记股本高 %.0f%%，但 split_events 无对应对权日；历史 DPS 复权与挂单下沿可能失真" % (
                FY, (_sh_now_q / _sh_fy_max - 1) * 100)})

    def incv(fy, k):
        return (inc.get(f"{fy}-12-31") or {}).get(k)

    def cfv(fy, k):
        return (cf.get(f"{fy}-12-31") or {}).get(k)

    def bsv(fy, k):
        return (bs.get(f"{fy}-12-31") or {}).get(k)

    def _notice_of(dstr):
        """报告期公告日；缺公告日按「不可见」处理（保守，避免前视）。"""
        return (by_date.get(dstr, {}).get("notice")
                or (inc.get(dstr) or {}).get("notice") or "9999-12-31")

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

    # ---------------- 1) 年度序列
    last10 = [y for y in years if FY - 9 <= y <= FY]
    sales_stat = {}
    for y in last10:
        rev = incv(y, "TOTAL_OPERATE_INCOME")
        np_ = incv(y, "PARENT_NETPROFIT")
        ded = incv(y, "DEDUCT_PARENT_NETPROFIT")
        ocf = cfv(y, "NETCASH_OPERATE")
        capex = cfv(y, "CONSTRUCT_LONG_ASSET")
        rd_exp = incv(y, "RESEARCH_EXPENSE") or 0
        rd_cap_yi = (fetch.STATIC_DISCLOSURES.get("rd_capitalized_yi", {}).get("values") or {}).get(y)
        rd_cap = (rd_cap_yi * 1e8) if rd_cap_yi is not None else None
        rd_tot_yi = (fetch.STATIC_DISCLOSURES.get("rd_total_yi", {}).get("values") or {}).get(y)
        rd = (rd_tot_yi * 1e8) if rd_tot_yi is not None else (rd_exp + (rd_cap or 0))
        sale_exp = incv(y, "SALE_EXPENSE")
        op_cost = incv(y, "OPERATE_COST")
        cash = bsv(y, "MONETARYFUNDS")
        tfa = bsv(y, "TRADE_FINASSET_NOTFVTPL")
        if tfa is None:
            tfa = bsv(y, "TRADE_FINASSET") or bsv(y, "FVTPL_FINASSET") or 0
        restricted = ((fetch.STATIC_DISCLOSURES.get("restricted_cash_yi", {}).get("values") or {}).get(y) or 0) * 1e8
        st = bsv(y, "SHORT_LOAN") or 0
        lt = bsv(y, "LONG_LOAN") or 0
        bond = bsv(y, "BOND_PAYABLE") or 0
        lease = bsv(y, "LEASE_LIAB") or 0
        cur_nc = bsv(y, "NONCURRENT_LIAB_1YEAR") or 0
        int_all = st + lt + bond + lease + cur_nc
        gw = bsv(y, "GOODWILL") or 0
        eq = bsv(y, "TOTAL_PARENT_EQUITY")
        ta = bsv(y, "TOTAL_ASSETS")
        tl = bsv(y, "TOTAL_LIABILITIES")
        ca = bsv(y, "TOTAL_CURRENT_ASSETS")
        cl = bsv(y, "TOTAL_CURRENT_LIAB")
        inv = bsv(y, "INVENTORY")
        ar = bsv(y, "ACCOUNTS_RECE")
        other_rec = bsv(y, "TOTAL_OTHER_RECE") or 0
        fcf = (ocf - abs(capex)) if ocf is not None and capex is not None else None
        tax_rate = _div(incv(y, "INCOME_TAX"), incv(y, "TOTAL_PROFIT"))
        if tax_rate is None or tax_rate < 0 or tax_rate > 0.25:
            tax_rate = 0.25
        annual = {
            "fy": y, "rev": rev, "np": np_, "ded": ded,
            "ocf": ocf, "capex": abs(capex) if capex is not None else None,
            "fcf": fcf, "rd": rd, "rd_exp": rd_exp, "rd_cap": rd_cap,
            "rd_ratio": _pct(rd_exp, rev), "rd_total_ratio": _pct(rd, rev),
            "rd_total_disclosed": bool(rd_tot_yi is not None),
            "rd_cap_disclosed": bool(rd_cap_yi is not None),
            "rd_cap_ratio": _div(rd_cap, rd) if (rd_cap is not None and rd) else None,
            "rd_ocf": _pct(rd, ocf),
            "sale_exp": sale_exp, "op_cost": op_cost,
            "cash": cash, "tfa": tfa, "restricted": restricted,
            "st": st, "lt": lt, "bond": bond, "lease": lease, "cur_nc": cur_nc,
            "int_all": int_all, "gw": gw, "eq": eq, "ta": ta, "tl": tl,
            "ca": ca, "cl": cl, "inv": inv, "ar": ar, "other_rec": other_rec,
            "debt_ratio": _pct(tl, ta),
            "int_ratio": _pct(int_all, ta),
            "gross_margin": _pct((rev - (op_cost or 0)), rev) if (rev and op_cost is not None) else None,
            "ded_margin": _pct(ded, rev),
            "sale_exp_ratio": _pct(sale_exp, rev),
            "ocf_ni": _div(ocf, np_), "ocf_ded": _div(ocf, ded),
            "ocf_np_ge1": bool(ocf and np_ and ocf / np_ >= 1.0),
            "tax_rate": tax_rate,
            "gw_ratio": _pct(gw, eq) if eq else None,
            "ar_days": _div((((ar + (bsv(y - 1, "ACCOUNTS_RECE") or ar)) / 2.0) * 360.0), rev, 1) if (ar is not None and rev) else None,
            "inv_days": _div((((inv + (bsv(y - 1, "INVENTORY") or inv)) / 2.0) * 360.0), (op_cost or rev), 1) if (inv is not None and (op_cost or rev)) else None,
            "other_rec_ratio": _pct(other_rec, ca),
            "capex_np": _pct(abs(capex) if capex is not None else None, np_),
            "dep": sum((cfv(y, k) or 0) for k in ("FA_IR_DEPR", "IA_AMORTIZE", "USERIGHT_ASSET_AMORTIZE", "LPE_AMORTIZE")),
            "ma_cash": (cfv(y, "OBTAIN_SUBSIDIARY_OTHER") or 0) + (cfv(y, "BUY_SUBSIDIARY_EQUITY") or 0),
            "sales_cash": cfv(y, "SALES_SERVICES"),
            "clab": bsv(y, "CONTRACT_LIAB"),
            "deposits": ((fetch.STATIC_DISCLOSURES.get("deposit_cash_yi", {}).get("values") or {}).get(y) or 0) * 1e8,
        }
        annual["expansion"] = bool(annual["dep"] and annual["capex"] and annual["capex"] / annual["dep"] > 2
                                   and (bsv(y, "CIP") or 0) > 0)
        annual["cash_ratio"] = _div(annual["sales_cash"], rev)
        sales_stat[y] = annual

    # 股本：优先最新报告期 / 行情（东财该字段为最新总股本口径）
    shares_now = float(by_date.get(Q, {}).get("shares") or 0) or float(q.get("shares_total") or 0)
    if shares_now <= 0:
        raise RuntimeError("总股本缺失，无法计算每股指标")

    # 送转事件（市值/PE/PB 历史序列与挂单下沿共用）：日期早于送转除权日的，股数/价格按因子折算到当前口径
    _split_events = (fetch.STATIC_DISCLOSURES.get("split_events", {}) or {}).get("events") or []

    def _split_factor(d_):
        f_ = 1.0
        for _e in _split_events:
            if d_ < _e["ex_date"]:
                f_ *= _e["factor"]
        return f_

    def _shares_at(d_):
        return shares_now / _split_factor(d_)

    # 分红：按对应年度汇总（中期/前三季度并入同年度；特别股息若有则剔除）
    dps_by_fy = {}
    div_total_by_fy = {}
    div_comps = []
    special_years = set()
    _special_map = (fetch.STATIC_DISCLOSURES.get("special_dividend_years", {}) or {}).get("values") or {}
    for r in divs:
        if r.get("dps") is None or r.get("fy") is None:
            continue
        if r.get("progress") in ("预披露",):
            continue
        _dref = r.get("plan_notice") or r.get("ex_date")
        if _dref and _dref > price_date:
            continue  # as-of：方案公告日/除权日在价格日之后的，不纳入
        # 特别股息识别：静态清单（{年度: 说明}）或分红方案文本含「特别」；剔除出常规 DPS / DGR / 历史股息率序列
        if r["fy"] in _special_map or "特别" in (r.get("plan") or "") or "特别" in str(r.get("period") or ""):
            special_years.add(r["fy"])
            continue
        sh_r = float(r.get("shares") or 0)
        dps_by_fy[r["fy"]] = dps_by_fy.get(r["fy"], 0.0) + float(r["dps"])
        div_total_by_fy[r["fy"]] = div_total_by_fy.get(r["fy"], 0.0) + float(r["dps"]) * sh_r
        div_comps.append({"fy": r["fy"], "period": r["period"], "dps": float(r["dps"]),
                          "shares": sh_r, "interim": r.get("interim"), "plan_notice": r.get("plan_notice"),
                          "ex_date": r.get("ex_date"), "progress": r.get("progress")})
    div_comps.sort(key=lambda x: (x["period"], x["ex_date"] or ""))

    def div_event_day(c):
        # TTM 股息率窗口口径：优先用除权除息日（实际发放）；已公告但尚未除权的退回方案公告日。
        # 不能一律用公告日：中期方案公告常在 4 月、除权在 8–9 月，跨年运行时会出现
        # 「公告在 12 个月窗口外、除权在窗口内」被漏计（TTM 股息率被低估）。
        ex = c.get("ex_date")
        if ex and ex <= price_date:
            return ex
        pn = c.get("plan_notice")
        if pn and pn <= price_date:
            return pn
        return None

    # 完整年度（有 12-31 年度方案）
    complete_fy = set(c["fy"] for c in div_comps if str(c.get("period") or "").endswith("12-31"))

    # 送转复权：东阿阿胶近 10 年无送转（最近一次为 2003 年度 10 送 2 转 3，2004-06 实施）；逻辑保留通用，当前 _split_events 为空。
    # 用「当前总股本 ÷ 该财年分红登记股本」作为复权因子，把历史 DPS 折算到当前股本口径；
    # 总量分红、派息率不受影响；历史股息率序列仍用当时实际 DPS / 当时股价（天然可比）。
    dps_raw_by_fy = dict(dps_by_fy)
    dps_adj_factor = {}
    for y_ in list(dps_by_fy):
        _rec_sh = [float(c["shares"]) for c in div_comps if c["fy"] == y_ and c.get("shares")]
        if _rec_sh and shares_now:
            _fac = shares_now / max(_rec_sh)
            if _fac > 1.02:
                dps_by_fy[y_] = dps_by_fy[y_] / _fac
                dps_adj_factor[y_] = _fac

    for y in years:
        a = sales_stat.get(y)
        if not a:
            continue
        dps = dps_by_fy.get(y)
        a["dps"] = dps
        a["dps_raw"] = dps_raw_by_fy.get(y)
        a["dps_adj_factor"] = dps_adj_factor.get(y, 1.0)
        a["div_complete"] = y in complete_fy
        a["div_total"] = (div_total_by_fy.get(y) or (dps * shares_now)) if dps is not None else None
        a["payout_ded"] = _pct(a["div_total"], a["ded"]) if (a["div_total"] is not None and a["ded"]) else None
        a["payout_np"] = _pct(a["div_total"], a["np"]) if (a["div_total"] is not None and a["np"]) else None
        a["ded_eps"] = _div(a["ded"], shares_now) if a["ded"] is not None else None
        a["roe"] = by_date.get(f"{y}-12-31", {}).get("roe")
        a["ded_ratio"] = _pct(a["ded"], a["np"]) if a["np"] else None

    # 新财年 >30% 变动但 ma_deal 未补录（可能为新并购未录入）；ma_deal 无任何记录时同样要提示
    _ma_vals0 = (fetch.STATIC_DISCLOSURES.get("ma_deal", {}).get("values") or {})
    if FY not in _ma_vals0 and FY - 1 in sales_stat:
        _rch = abs((sales_stat[FY].get("rev") or 0) / (sales_stat[FY - 1].get("rev") or 1) - 1) * 100.0
        _tch = abs((sales_stat[FY].get("ta") or 0) / (sales_stat[FY - 1].get("ta") or 1) - 1) * 100.0
        if max(_rch, _tch) > 30.0:
            static_pending.append({"source": "年度常量·并购并表", "error": "FY%d 营收/总资产变动 >30%%（%.1f%%/%.1f%%）但 ma_deal 未录入 FY%d；并表窗口与 0.90 折让可能失真" % (
                FY, _rch, _tch, FY)})
    last5 = [y for y in years if FY - 4 <= y <= FY]
    last3 = [y for y in years if FY - 2 <= y <= FY]
    annual = sales_stat
    fy_a = annual[FY]
    fy_ded = fy_a["ded"]
    fy_np = fy_a["np"]
    fy_rev = fy_a["rev"]
    fy_ocf = fy_a["ocf"]
    fy_capex = fy_a["capex"]
    fy_fcf = fy_a["fcf"]
    fy_div = fy_a["div_total"]
    fy_dps = fy_a["dps"] if fy_a.get("dps") is not None else 0.0
    # 年报已出但年度分红方案尚未录入（仅有中期/前三季度）时，不把中期当全年 DPS：沿用上一完整年度并标注
    fy_div_complete = FY in complete_fy
    div_fy_used = FY
    dps_est = False
    if not fy_div_complete:
        prev_complete = sorted(y_ for y_ in complete_fy if y_ < FY and dps_by_fy.get(y_))
        if prev_complete:
            div_fy_used = prev_complete[-1]
            dps_est = True
    base_dps = fy_dps if fy_div_complete else (dps_by_fy.get(div_fy_used) or 0.0)
    if not fy_div_complete and dps_est:
        # 用上一完整年度 DPS 估算 FY 分红总额与派息率，并标注 est（避免用中期分红当全年）
        fy_a["div_total"] = base_dps * shares_now
        fy_a["payout_ded"] = _pct(fy_a["div_total"], fy_ded) if fy_ded else None
        fy_a["payout_np"] = _pct(fy_a["div_total"], fy_np) if fy_np else None
        fy_a["dps"] = base_dps
        fy_a["dps_est"] = True
        fy_dps = base_dps
        fy_div = fy_a["div_total"]
        dps_by_fy[FY] = base_dps  # 估算值同步到年度序列，避免把中期/前三季度当全年 DPS

    # ---------------- 2) TTM
    cur_ded = ttm_value(inc, "DEDUCT_PARENT_NETPROFIT")
    cur_np = ttm_value(inc, "PARENT_NETPROFIT")
    cur_rev = ttm_value(inc, "TOTAL_OPERATE_INCOME")
    cur_ocf = ttm_value(cf, "NETCASH_OPERATE")
    cur_capex = ttm_value(cf, "CONSTRUCT_LONG_ASSET")
    ttm = {
        "period": Q, "y": Qy, "m": Qm,
        "rev": cur_rev, "np": cur_np, "ded": cur_ded,
        "rev_yi": _r(cur_rev / 1e8, 2) if cur_rev else None,
        "np_yi": _r(cur_np / 1e8, 2) if cur_np else None,
        "ded_yi": _r(cur_ded / 1e8, 2) if cur_ded else None,
        "ocf_yi": _r(cur_ocf / 1e8, 2) if cur_ocf else None,
        "fcf_yi": _r((cur_ocf - abs(cur_capex)) / 1e8, 2) if (cur_ocf is not None and cur_capex is not None) else None,
        "ded_eps": _div(cur_ded, shares_now) if cur_ded else None,
        "notice": q_notice,
    }
    prev_same_q = f"{Qy - 1}{Q[4:]}"
    prev_ded = ttm_value(inc, "DEDUCT_PARENT_NETPROFIT", prev_same_q)
    prev_np = ttm_value(inc, "PARENT_NETPROFIT", prev_same_q)
    prev_rev = ttm_value(inc, "TOTAL_OPERATE_INCOME", prev_same_q)
    ttm["ded_yoy"] = _r((cur_ded / prev_ded - 1) * 100, 2) if (cur_ded and prev_ded) else None
    ttm["np_yoy"] = _r((cur_np / prev_np - 1) * 100, 2) if (cur_np and prev_np) else None
    ttm["rev_yoy"] = _r((cur_rev / prev_rev - 1) * 100, 2) if (cur_rev and prev_rev) else None
    # TTM ROE 估算：TTM 归母 ÷ 平均归母净资产（上年同期期末与本期期末）
    eq_now = (bs.get(Q) or {}).get("TOTAL_PARENT_EQUITY")
    eq_prev = (bs.get(prev_same_q) or {}).get("TOTAL_PARENT_EQUITY")
    ttm["roe"] = _r(cur_np / ((eq_now + eq_prev) / 2.0) * 100, 2) if (cur_np and eq_now and eq_prev) else None
    # 单季拆分与同比（营收/扣非）
    def single_q(d):
        y_, m_ = d[:4], d[5:7]
        cur = (inc.get(d) or {}).get("TOTAL_OPERATE_INCOME")
        ded = (inc.get(d) or {}).get("DEDUCT_PARENT_NETPROFIT")
        if cur is None:
            return None
        if m_ == "03":
            prev_cur = (inc.get(f"{int(y_) - 1}-03-31") or {}).get("TOTAL_OPERATE_INCOME")
            prev_ded = (inc.get(f"{int(y_) - 1}-03-31") or {}).get("DEDUCT_PARENT_NETPROFIT")
            return {"q": d, "rev": cur, "rev_yoy": _r((cur / prev_cur - 1) * 100, 2) if prev_cur else None,
                    "ded": ded, "ded_yoy": _r((ded / prev_ded - 1) * 100, 2) if (ded and prev_ded) else None}
        pm = {"06": "03-31", "09": "06-30", "12": "09-30"}[m_]
        cur_p = (inc.get(f"{y_}-{pm}") or {}).get("TOTAL_OPERATE_INCOME")
        ded_p = (inc.get(f"{y_}-{pm}") or {}).get("DEDUCT_PARENT_NETPROFIT")
        prev_cur_p = (inc.get(f"{int(y_) - 1}-{pm}") or {}).get("TOTAL_OPERATE_INCOME")
        prev_cur = (inc.get(f"{int(y_) - 1}-{d[5:]}") or {}).get("TOTAL_OPERATE_INCOME")
        prev_ded_p = (inc.get(f"{int(y_) - 1}-{pm}") or {}).get("DEDUCT_PARENT_NETPROFIT")
        prev_ded = (inc.get(f"{int(y_) - 1}-{d[5:]}") or {}).get("DEDUCT_PARENT_NETPROFIT")
        if None in (cur, cur_p, prev_cur_p, prev_cur):
            return {"q": d, "rev": None, "rev_yoy": None, "ded": None, "ded_yoy": None}
        sq = cur - cur_p
        sq_ly = prev_cur - prev_cur_p
        sq_d = (ded - ded_p) if (ded is not None and ded_p is not None) else None
        sq_dly = (prev_ded - prev_ded_p) if (prev_ded is not None and prev_ded_p is not None) else None
        return {"q": d, "rev": sq, "rev_yoy": _r((sq / sq_ly - 1) * 100, 2) if sq_ly else None,
                "ded": sq_d, "ded_yoy": _r((sq_d / sq_dly - 1) * 100, 2) if (sq_d and sq_dly) else None}
    sq_series = []
    for y_ in sorted(set((FY, Qy))):
        for md in ("03-31", "06-30", "09-30", "12-31"):
            d_ = f"{y_}-{md}"
            if d_ > Q or (inc.get(d_) or {}).get("TOTAL_OPERATE_INCOME") is None:
                continue
            # as-of 加固：报告期 ≤ Q 但公告日晚于价格日（披露顺序异常）时不纳入，避免前视
            if _notice_of(d_) > price_date:
                continue
            s_ = single_q(d_)
            if s_ and s_.get("rev") is not None:
                sq_series.append(s_)
    sq_last4 = sq_series[-4:]

    # ---------------- 3) 股息锚：正常化常规股息 / 正常化扣非 EPS（去峰去谷）
    ded_last5 = [annual[y]["ded"] for y in last5 if annual[y].get("ded") is not None]
    ded5_median = _median(ded_last5)
    ded5_mean = _mean(ded_last5)
    # 冲击年判定（去峰去谷）：某年扣非相对其余 4 年中位数 >1.5 倍（高峰）/ <0.6 倍（低谷），
    # 须显著高于其余年份最高值 20% / 低于最低值 20%，且相对相邻年度确有跳升或跳降（>35% 或 <80%），
    # 避免把连续多年的正常增长（如 FY2023 扣非较 5 年中位数高 1.7 倍但同比仅 +22%）误判为阶段性放量。
    shock_years_all = []
    for y in last5:
        if annual[y].get("ded") is None:
            continue
        oth = [annual[z]["ded"] for z in last5 if z != y and annual[z].get("ded") is not None]
        om = _median(oth)
        if not om:
            continue
        rr = annual[y]["ded"] / om
        omax = max(oth) if oth else None
        omin = min(oth) if oth else None
        _prev_d = annual[y - 1].get("ded") if (y - 1) in annual else None
        _next_d = annual[y + 1].get("ded") if (y + 1) in annual else None
        _up_jump = bool((_prev_d and annual[y]["ded"] / _prev_d > 1.35)
                        or (_next_d and annual[y]["ded"] / _next_d > 1.35))
        _down_drop = bool((_prev_d and annual[y]["ded"] / _prev_d < 0.80)
                          or (_next_d and annual[y]["ded"] / _next_d < 0.80))
        if rr > 1.5 and omax and annual[y]["ded"] > 1.2 * omax and _up_jump:
            shock_years_all.append({"fy": y, "ratio": _r(rr, 2), "kind": "高峰年"})
        elif rr < 0.6 and omin and annual[y]["ded"] < 0.8 * omin and _down_drop:
            shock_years_all.append({"fy": y, "ratio": _r(rr, 2), "kind": "低谷年"})
    shock_fy = None
    for _s in shock_years_all:
        if _s["fy"] == FY:
            shock_fy = "%s（FY%d 扣非为其余 4 年中位数的 %.2f 倍）" % (_s["kind"], FY, _s["ratio"])
            break
    norm_dps = base_dps
    norm_ded = fy_ded
    norm_eps = _div(fy_ded, shares_now) if fy_ded else None
    norm_short_warn = None
    if shock_fy:
        # 去峰去谷：剔除全部冲击年（不只 FY），取剩余正常年份中位数
        _shock_set = set(x["fy"] for x in shock_years_all)
        ok_years = [y for y in last5 if y not in _shock_set and annual[y].get("ded") is not None]
        if len(ok_years) < 3:
            norm_short_warn = ("冲击年（%s）剔除后剩余正常年份仅 %d 年（%s），正常化 DPS/EPS 样本短，方向偏%s"
                               % ("、".join("FY%d" % x["fy"] for x in shock_years_all), len(ok_years),
                                  "、".join("FY%d" % y for y in ok_years) or "无",
                                  "乐观" if any(x["kind"] == "低谷年" for x in shock_years_all) else "保守"))
        _ok_dps = [dps_by_fy.get(y) for y in ok_years if dps_by_fy.get(y) is not None]
        _ok_ded = [annual[y]["ded"] for y in ok_years if annual[y].get("ded") is not None]
        if _ok_dps:
            norm_dps = _median(_ok_dps)
        if _ok_ded:
            norm_ded = _median(_ok_ded)
            norm_eps = _div(norm_ded, shares_now) if norm_ded else None
        if norm_dps is None:
            norm_dps = base_dps

    sustain_yield = (norm_dps / price * 100.0) if (norm_dps is not None and price) else None
    # TTM 股息率：近 12 个月已实施或已公告的每股现金分红之和（不按财年截断）
    cutoff_12m = (_dt.date.fromisoformat(price_date) - _dt.timedelta(days=365)).isoformat()
    ttm_dps = 0.0
    ttm_items = []
    for c in div_comps:
        d_ = div_event_day(c) or ""
        if d_ and cutoff_12m < d_ <= price_date:
            ttm_dps += c["dps"]
            ttm_items.append(c)
    ttm_yield = ttm_dps / price * 100.0 if price else None
    dps3 = [dps_by_fy.get(y) for y in last3]
    avg3_yield = (sum(dps3) / 3.0 / price * 100.0) if all(x is not None for x in dps3) else None

    payout_ded = fy_a["payout_ded"]
    payout_np = fy_a["payout_np"]

    # 连续分红 / 单年降幅 / DGR
    dps_hist_years = sorted(y for y in dps_by_fy if dps_by_fy[y] is not None and y <= FY)
    ten_years = list(range(FY - 9, FY + 1))
    gaps_10y = [y for y in ten_years if y not in dps_by_fy]
    drop30_years = []
    for i in range(1, len(dps_hist_years)):
        y0, y1 = dps_hist_years[i - 1], dps_hist_years[i]
        if y1 - y0 == 1 and dps_by_fy[y0] > 0:
            chg = dps_by_fy[y1] / dps_by_fy[y0] - 1
            if chg < -0.30:
                drop30_years.append({"fy": y1, "chg": _r(chg * 100, 1)})
    drops_10y = [x for x in drop30_years if x["fy"] in ten_years]
    # 连续分红年数（从最新完整方案年度往前；FY 年度方案尚未录入时从 FY-1 起算，不把“待录入”当断档）
    cont_years = 0
    yy = FY
    if (FY not in complete_fy) and dps_est:
        yy = FY - 1
    while yy in complete_fy and dps_by_fy.get(yy) and dps_by_fy.get(yy) > 0:
        cont_years += 1
        yy -= 1
    dgr5 = _cagr(dps_by_fy.get(FY - 5), norm_dps, 5)
    dgr3 = _cagr(dps_by_fy.get(FY - 3), norm_dps, 3)

    # CPI
    cpi_rows = []
    for r in data.get("cpi") or []:
        m = str(r.get("month") or "")
        mm = m.replace("年", "-").replace("月份", "")
        try:
            y_, mo_ = mm.split("-")
            _ym = f"{int(y_):04d}-{int(mo_):02d}"
            try:
                _cy, _cm = int(_ym[:4]), int(_ym[5:7])
                _rel_y, _rel_m = (_cy + 1, 1) if _cm == 12 else (_cy, _cm + 1)
                if price_date < "%04d-%02d-10" % (_rel_y, _rel_m):
                    continue  # as-of：CPI 于次月 10 日前后发布，未发布不纳入（避免前视）
            except Exception:               # noqa: BLE001
                continue
            cpi_rows.append((_ym, r.get("yoy")))
        except Exception:                   # noqa: BLE001
            continue
    cpi_rows.sort()
    cpi_last = cpi_rows[-1] if cpi_rows else (None, None)
    cpi_yearly = {}
    for ym, v in cpi_rows:
        if v is None:
            continue
        cpi_yearly.setdefault(ym[:4], []).append(float(v))
    cpi_ann = {y_: sum(vs) / len(vs) for y_, vs in cpi_yearly.items() if len(vs) == 12}
    fy_cpi = [cpi_ann.get(str(y_)) for y_ in range(FY - 4, FY + 1)]
    cpi5_comp = None
    if all(x is not None for x in fy_cpi):
        prod = 1.0
        for x in fy_cpi:
            prod *= (1 + x / 100.0)
        cpi5_comp = (prod ** (1.0 / 5.0) - 1.0) * 100.0

    # 10Y 国债
    bonds = [b for b in (data.get("bond10") or []) if b.get("y10") is not None]
    bonds.sort(key=lambda x: x["d"])
    bonds = [b for b in bonds if b["d"] <= price_date]
    bond_latest = bonds[-1] if bonds else None
    y10 = float(bond_latest["y10"]) if bond_latest else None
    bond_3m = None
    if bonds:
        d0 = _dt.date.fromisoformat(price_date) - _dt.timedelta(days=90)
        cand = [b for b in bonds if b["d"] <= d0.isoformat()]
        bond_3m = cand[-1] if cand else bonds[0]

    # ---------------- 4) 估值序列（近 5 年月度）
    kline = data.get("kline") or []
    kl = [(r[0], r[1], r[2]) for r in kline if r[0] and r[1] and r[0] <= price_date]
    if not kl:
        raise RuntimeError("K 线为空")
    qfq = [(r[0], r[1], r[2]) for r in (data.get("kline_qfq") or []) if r[0] and r[1]]

    monthend = {}
    for d_, c_, v_ in kl:
        if d_ <= price_date:
            monthend[d_[:7]] = (d_, c_, v_)
    months_all = sorted(monthend)
    # 近 5 年 = 60 个月（含当前月）
    months_5y = months_all[-60:]
    report_dates = sorted(d for d in inc if inc[d].get("DEDUCT_PARENT_NETPROFIT") is not None)

    def avail_of(dtstr):
        n = (by_date.get(dtstr, {}).get("notice") or (inc.get(dtstr) or {}).get("notice"))
        if n:
            return n
        if dtstr.endswith("03-31"):
            return f"{dtstr[:4]}-04-30"
        if dtstr.endswith("06-30"):
            return f"{dtstr[:4]}-08-31"
        if dtstr.endswith("09-30"):
            return f"{dtstr[:4]}-10-31"
        return f"{int(dtstr[:4]) + 1}-04-30"

    def ttm_ded_at(d):
        return ttm_value(inc, "DEDUCT_PARENT_NETPROFIT", d)

    # 9.0 第 3 项：并表导致营收/总资产变动 >30% 的，PE 中枢只用并表完成后、且 TTM 已完整反映并表的交易日。
    # 东阿阿胶 FY2025 并购均为小额（苁蓉集团 80% + BVI 100%，商誉 +0.03 亿）：FY2025 营收 +8.8%、总资产 +2.2%，均未超过 30%，
    # 不触发 PE 窗口限制与 0.90 价格折让；仍按 5.5 / 成长性规则剔除并表增量判内生增速。
    _ma_vals = (fetch.STATIC_DISCLOSURES.get("ma_deal", {}).get("values") or {})
    _ma_elig = sorted([(y_, v) for y_, v in _ma_vals.items()
                       if y_ <= FY and v.get("consolidation_date")], key=lambda kv: kv[0])
    _ma_fy, _ma_info = (_ma_elig[-1] if _ma_elig else (None, None))
    _ma_triggers30 = False
    _ma_yoy_rev = _ma_yoy_ta = None
    if _ma_fy and (_ma_fy - 1) in annual:
        _ma_yoy_rev = (annual[_ma_fy]["rev"] / annual[_ma_fy - 1]["rev"] - 1) * 100.0 if annual[_ma_fy - 1].get("rev") else None
        _ma_yoy_ta = (annual[_ma_fy]["ta"] / annual[_ma_fy - 1]["ta"] - 1) * 100.0 if annual[_ma_fy - 1].get("ta") else None
        _mr_ch = abs(_ma_yoy_rev or 0.0)
        _mt_ch = abs(_ma_yoy_ta or 0.0)
        _ma_triggers30 = max(_mr_ch, _mt_ch) > 30.0
    pe_start_date = None
    _ma_first_full = None
    if _ma_triggers30 and _ma_info and _ma_info.get("consolidation_date"):
        _cdate = _dt.date.fromisoformat(_ma_info["consolidation_date"])
        _full = [d for d in report_dates
                 if d > _ma_info["consolidation_date"]
                 and (_dt.date.fromisoformat(d) - _cdate).days >= 90]
        if _full:
            _ma_first_full = min(_full)
            pe_start_date = avail_of(_ma_first_full)
        else:
            pe_start_date = _ma_info["consolidation_date"]

    # 全 5 年扣非 PE（估值分位用；历史月份按当时股本折算，避免用当前股本回算历史市值）
    pe_all_pts = []
    for ym in months_5y:
        dstr, close, _ = monthend[ym]
        avail = [r for r in report_dates if avail_of(r) <= dstr]
        if not avail:
            continue
        rd = avail[-1]
        ded_ = ttm_ded_at(rd)
        if not ded_ or ded_ <= 0:
            continue
        pe_all_pts.append({"ym": ym, "d": dstr, "close": close, "rd": rd, "ded": ded_,
                           "pe": close * _shares_at(dstr) / ded_})
    pe_by_year = {}
    for p in pe_all_pts:
        pe_by_year.setdefault(p["ym"][:4], []).append(p["pe"])
    pe_ann = {y_: statistics.median(v) for y_, v in sorted(pe_by_year.items())}
    # 剔除异常年份：PE 年度中位 >60；或当年扣非为负/不足近 5 年均值 50%
    valid_years = []
    for y_ in pe_ann:
        yi = int(y_)
        if yi in annual:
            if annual[yi]["ded"] is None or annual[yi]["ded"] <= 0:
                continue
            if annual[yi]["ded"] < 0.5 * (ded5_mean or 0):
                continue
        if pe_ann[y_] > 60:
            continue
        valid_years.append(y_)
    pe_all_valid = [p for p in pe_all_pts if p["ym"][:4] in valid_years]
    pe_post_valid = [p for p in pe_all_valid if (not pe_start_date) or p["d"] >= pe_start_date]
    # 9.0 第 3 项只限制「PE 中枢」的样本窗口；9.1.1 的 PE 分位仍使用近 5 年全样本
    pe_center5 = statistics.median([p["pe"] for p in pe_post_valid]) if pe_post_valid else None
    pe_valid_pts = pe_post_valid
    cur_pe_ded = (price * shares_now / cur_ded) if cur_ded else None
    pe_pct5 = _pct_rank([p["pe"] for p in pe_all_valid], cur_pe_ded)

    # PB 分位（月度，用可得最新归母净资产 / 股本）
    pb_pts = []
    for ym in months_5y:
        dstr, close, _ = monthend[ym]
        avail = [(dt, (bs.get(dt) or {})) for dt in bs
                 if dt <= dstr and (bs.get(dt) or {}).get("TOTAL_PARENT_EQUITY") is not None
                 and ((by_date.get(dt, {}).get("notice") or (bs.get(dt) or {}).get("notice") or "9999-12-31") <= dstr)]
        if not avail:
            continue
        eqv = max(avail, key=lambda x: x[0])[1]["TOTAL_PARENT_EQUITY"]
        bps = eqv / _shares_at(dstr)
        if bps > 0:
            pb_pts.append({"ym": ym, "pb": close / bps})
    bps_now = (bs.get(Q) or {}).get("TOTAL_PARENT_EQUITY")
    cur_pb = (price * shares_now / bps_now) if bps_now else None
    pb_pct5 = _pct_rank([p["pb"] for p in pb_pts], cur_pb)

    # 历史股息率分位（月度 TTM DPS / 月末价）
    # 东阿阿胶近 10 年无送转（_split_events 为空）：历史 DPS 不做送转折算；逻辑保留通用。
    # 否则用转增前的高 DPS 除以转增后的低股价，会虚增 2024-06 至 2025-06 的股息率并压低 10 年中位数。
    _split_events_y = _split_events

    def _dps_at(c_, dstr_):
        ed_ = c_.get("ex_date") or c_.get("plan_notice")
        v_ = c_["dps"]
        for _e in _split_events_y:
            if ed_ and ed_ <= _e["ex_date"] <= dstr_:
                v_ = v_ / _e["factor"]
        return v_

    def _yield_series(months_):
        out_ = []
        for ym_ in months_:
            dstr_, close_, _ = monthend[ym_]
            dd_ = _dt.date.fromisoformat(dstr_)
            td_ = 0.0
            for c_ in div_comps:
                ed_ = c_.get("ex_date") or c_.get("plan_notice")
                if not ed_ or ed_ > dstr_:
                    continue
                de_ = _dt.date.fromisoformat(ed_)
                if 0 <= (dd_ - de_).days < 365:
                    td_ += _dps_at(c_, dstr_)
            if td_ > 0 and close_ > 0:
                out_.append({"ym": ym_, "y": td_ / close_ * 100.0})
        return out_

    yld_pts = _yield_series(months_5y)
    yield_pct5 = _pct_rank([p["y"] for p in yld_pts], ttm_yield)
    sustain_pct5 = _pct_rank([p["y"] for p in yld_pts], sustain_yield)
    yield_median5 = _median([p["y"] for p in yld_pts])
    # 近 10 年（120 个月）TTM 股息率中位数（仅常规股息；特别股息已在上方剔除）
    months_10y = months_all[-120:]
    yld_pts10 = _yield_series(months_10y)
    yield_median10 = _median([p["y"] for p in yld_pts10])

    # 波动率、回撤（前复权连续价格）
    def _vol_dd(rows, windows_days):
        sub = rows[-windows_days:]
        if len(sub) < 30:
            return None, None, None
        rets = [math.log(sub[i][1] / sub[i - 1][1]) for i in range(1, len(sub)) if sub[i - 1][1] > 0 and sub[i][1] > 0]
        vol = statistics.pstdev(rets) * math.sqrt(252.0) * 100.0 if len(rets) > 1 else None
        hi = max(sub, key=lambda x: x[1])
        dd = (sub[-1][1] / hi[1] - 1.0) * 100.0
        return vol, dd, hi

    qfq_pd = [x for x in qfq if x[0] <= price_date]
    vol_1y, drawdown, hi_1y = _vol_dd(qfq_pd, 244)
    vol_3y, dd_3y, hi_3y = _vol_dd(qfq_pd, 3 * 244)
    low_1y = min((x[1] for x in qfq_pd[-244:]), default=None)
    high_1y = hi_1y[1] if hi_1y else None

    # 挂单下沿：近 10 年、至少两个不同年份都曾交易到的最低价格（不复权）
    ten_start = (_dt.date.fromisoformat(price_date) - _dt.timedelta(days=3650)).isoformat()

    by_year_low = {}
    for d_, c_, _ in kl:
        if d_ >= ten_start:
            y_ = d_[:4]
            c_adj = c_ / _split_factor(d_)
            if y_ not in by_year_low or c_adj < by_year_low[y_]:
                by_year_low[y_] = c_adj
    lows_sorted = sorted(by_year_low.items(), key=lambda x: x[1])
    lower_bound = None
    lower_bound_years = []
    if len(lows_sorted) >= 2:
        lower_bound = lows_sorted[1][1]  # 第二低的年度最低价 = 至少两个年份到过的最低价格
        lower_bound_years = sorted([lows_sorted[0][0], lows_sorted[1][0]])
    # 日均成交额（近 60 交易日）
    amt60 = [c_ * v_ * 100.0 for d_, c_, v_ in kl[-60:] if v_]
    avg_amt_yi = (sum(amt60) / len(amt60) / 1e8) if amt60 else None

    # ---------------- 5) 主模型：扣非 PE 中枢 × 正常化扣非 EPS，受 3% 股息率上限约束
    # 9.0 第 3 项：并表导致营收/总资产变动 >30% 且「并表完成后不足 3 年」→ 中枢价 × 0.90；
    # 满 3 年后恢复 1.00。优先用 ma_deal 的并表日判断；无并表日记录时，以近 3 年内出现 >30% 变动的年份为代理。
    _ma_within3 = False
    _ma_age_days = None
    if _ma_triggers30 and _ma_info and _ma_info.get("consolidation_date"):
        _cdate0 = _dt.date.fromisoformat(_ma_info["consolidation_date"])
        _pdate0 = _dt.date.fromisoformat(price_date)
        _ma_age_days = (_pdate0 - _cdate0).days
        _ma_within3 = _pdate0 < _add_years(_cdate0, 3)
    else:
        # 未触发 30% 阈值，或某年 >30% 变动但该年未录入 ma_deal：以该年为代理，近似并表完成于上年末；
        # 仅不足 3 年才乘 0.90（同时由 static_pending 提示补录）
        _ma_recorded = set(_ma_vals.keys())
        for y_ in last5:
            if y_ in _ma_recorded:
                continue
            if y_ >= FY - 2 and y_ - 1 in annual:
                ch_rev = abs((annual[y_]["rev"] or 0) / (annual[y_ - 1]["rev"] or 1) - 1) * 100.0
                ch_ta = abs((annual[y_]["ta"] or 0) / (annual[y_ - 1]["ta"] or 1) - 1) * 100.0
                if max(ch_rev, ch_ta) > 30.0:
                    _est_c = _dt.date(y_ - 1, 12, 31)
                    if _dt.date.fromisoformat(price_date) < _add_years(_est_c, 3):
                        _ma_within3 = True
                        _ma_age_days = (_dt.date.fromisoformat(price_date) - _est_c).days
    consol_flag = _ma_within3
    consol_factor = 0.90 if consol_flag else 1.0

    # 分红质量折价：近 3 年平均分红/FCF
    div3 = sum(annual[y]["div_total"] for y in last3 if annual[y].get("div_total") is not None)
    fcf3 = sum(annual[y]["fcf"] for y in last3 if annual[y].get("fcf") is not None)
    y3_ratio = _div(div3, fcf3)
    if fcf3 is not None and fcf3 <= 0 and div3:
        y3_ratio = None  # 近 3 年 FCF 合计 ≤0：分红/FCF 失真，按缺口 + 最保守折价处理
    if y3_ratio is not None and y3_ratio <= 0.80:
        divq_factor = 1.0
    elif y3_ratio is not None and y3_ratio <= 1.00:
        divq_factor = 0.90
    else:
        divq_factor = 0.80
    center_price = (pe_center5 * norm_eps) if (pe_center5 and norm_eps) else None
    cap_price = (norm_dps / META["yield_floor"]) if (norm_dps and norm_dps > 0) else None
    # 14.2 品牌中药/中药 OTC 卡：近 10 年扣非为正且连续分红时，可用「可持续股息 ÷ 近 10 年股息率中位数」与 PE 中枢取低
    card_yield_ok = bool(cont_years >= 10 and len(last10) >= 10
                         and all((annual[y].get("ded") or 0) > 0 for y in last10 if y in annual)
                         and yield_median10 and yield_median10 > 0 and norm_dps)
    card_yield_price = (norm_dps / (yield_median10 / 100.0)) if card_yield_ok else None
    card_price = min(x for x in (center_price, card_yield_price) if x is not None) if (center_price is not None or card_yield_price is not None) else None
    buy_price = None
    buy_src = None
    model_detail = None
    if card_price is not None and cap_price is not None:
        raw_p = center_price * consol_factor * divq_factor if center_price is not None else None
        cands = []
        if raw_p is not None:
            cands.append((raw_p, "PE 中枢 ¥%.2f × 并表 %.2f × 分红质量 %.2f = ¥%.2f" % (
                center_price, consol_factor, divq_factor, raw_p), "扣非 PE 中枢"))
        if card_yield_price is not None:
            cands.append((card_yield_price, "参数卡：正常化 DPS ¥%.4f ÷ 近 10 年股息率中位 %.2f%% = ¥%.2f" % (
                norm_dps, yield_median10, card_yield_price), "参数卡·10年股息率中位数"))
        cands.append((cap_price, "3%% 股息率上限：正常化 DPS ¥%.4f ÷ 3%% = ¥%.2f" % (norm_dps, cap_price), "3% 股息率上限"))
        buy_price, detail_pick, src_pick = min(cands, key=lambda x: x[0])
        buy_src = src_pick
        model_detail = "；".join(x[1] for x in cands) + "；取最低 ¥%.2f（%s）" % (buy_price, src_pick)
    gap_to_buy = ((price / buy_price - 1) * 100.0) if (buy_price and price) else None

    # 股息折现（仅交叉验证）
    payout_for_ret = (payout_ded / 100.0) if payout_ded is not None else None
    retention = (1.0 - payout_for_ret) if payout_for_ret is not None else None
    roe_fy = ((fy_a.get("roe") or 0) / 100.0) if fy_a.get("roe") is not None else None
    g_candidates = [x for x in (dgr5, dgr3, (retention * roe_fy) if (retention is not None and roe_fy is not None) else None, META["g_cap"]) if x is not None]
    g_dcf = max(0.0, min(g_candidates)) if g_candidates else None
    _coll_dcf = (fetch.STATIC_DISCLOSURES.get("collection_products", {}).get("values") or {}).get(FY)
    if _coll_dcf and (_coll_dcf.get("share_pct") or 0) >= 20.0:
        g_dcf = 0.0  # 受集采影响：g 取 0（9.0/14.2）
    r_dcf = None
    r_parts = None
    if y10 is not None:
        c1 = y10 * 2.0
        c2 = y10 + META["risk_premium"] * 100.0
        c3 = META["r_floor"] * 100.0
        r_dcf = max(c1, c2, c3)
        r_parts = {"bond_x2": _r(c1, 3), "bond_plus": _r(c2, 3), "floor": _r(c3, 3),
                   "src": "10Y×2" if r_dcf == c1 else ("10Y+4.0%" if r_dcf == c2 else "6.5% 下限")}
    dcf = {"valid": False, "d1": None, "r": _r(r_dcf, 3), "g": _r((g_dcf or 0) * 100, 2),
           "iv": None, "rg": None, "note": "数据不足"}
    if norm_dps is not None and r_dcf is not None and g_dcf is not None:
        d1 = norm_dps * (1.0 + g_dcf)
        rg = (r_dcf - g_dcf * 100.0)
        dcf["d1"] = _r(d1, 4)
        dcf["rg"] = _r(rg, 2)
        if rg >= 1.5:
            iv = d1 / (r_dcf / 100.0 - g_dcf)
            dcf["iv"] = _r(iv, 2)
            dcf["valid"] = True
            dcf["note"] = ("D₁ = 正常化常规股息 ¥%.4f × (1+g %.2f%%) = ¥%.4f；r = max(10Y×2, 10Y+4.0%%, 6.5%%) = %.2f%%；"
                           "g = min(DGR5 %.2f%%, DGR3 %.2f%%, 留存率×ROE %.2f%%, 3%%)（留存率 = 1 − 扣非派息率 %.1f%%）且下限 0 → %.2f%%；r−g = %.2fpp ≥1.5pp → 有效，内在价值 ¥%.2f。"
                           "折现价仅交叉验证，不改可建仓价。") % (
                norm_dps, (g_dcf or 0) * 100, d1, r_dcf, (dgr5 or 0) * 100, (dgr3 or 0) * 100,
                ((retention or 0) * (roe_fy or 0)) * 100, (payout_ded or 0), (g_dcf or 0) * 100, rg, iv)
        else:
            dcf["note"] = "r−g = %.2fpp <1.5pp → 折现结果作废，只保留主模型" % rg

    # ---------------- 6) 压力测试（单一 FCF 口径）
    # 常规压力：扣非 −20% / −30%，维持正常化常规股息
    div_norm = norm_dps * shares_now
    p20cov = _div((fy_fcf - 0.20 * fy_ded), div_norm) if (fy_fcf is not None and fy_ded and div_norm) else None
    p30cov = _div((fy_fcf - 0.30 * fy_ded), div_norm) if (fy_fcf is not None and fy_ded and div_norm) else None
    # C2 院外零售需求情景（OTC/滋补品 → 算法一，单档：d=0，v=−10%）
    # 东阿阿胶以阿胶及系列产品（OTC/滋补品，零售药店+电商为主）为主，年报未拆分院内/院外收入；
    # 以「医药工业」分部（≈全部药品与滋补品）作为院外零售敞口的代理（覆盖全公司，偏保守），
    # 并按医药工业毛利率计算毛利减少。
    _chc = _seg_row(f"{FY}-12-31", "医药工业", "1") or _seg_row(f"{FY}-12-31", "制造业", "1") or _seg_row(f"{FY}-12-31", "医药", "1")
    ind_rev, ind_gm = _chc.get("inc"), _chc.get("gross")
    c2_loss_pre = (ind_rev * ind_gm * 0.10) if (ind_rev and ind_gm) else None
    c2_loss = (c2_loss_pre * (1.0 - fy_a["tax_rate"])) if c2_loss_pre is not None else None
    c2_cover = _div((fy_fcf - c2_loss), div_norm) if (fy_fcf is not None and c2_loss is not None and div_norm) else None
    # 集采：年报无集采/带量采购相关披露（阿胶系列为 OTC/滋补品），A/B 只作定性（不算覆盖倍数）
    coll = (fetch.STATIC_DISCLOSURES.get("collection_products", {}).get("values") or {}).get(FY)
    coll_share = coll.get("share_pct") if coll else None
    coll_rev_yi = coll.get("revenue_yi") if coll else None
    # 历史节点：近 10 年扣非同比降幅最大的 2 个年份
    # 同比口径：上年为正 → cur/prev−1（含由盈转亏，结果 <−100%）；
    # 上年为负 → 扭亏为盈/亏损收窄属改善，不算同比下降；亏损扩大按 (cur−prev)/|prev|（负值）。
    # 不能直接用 cur/prev−1：上年为负时符号失真（如 FY2021 扭亏会算出 −993%）。
    yoy_ded = []
    for y_ in years:
        prev_d = (annual.get(y_ - 1) or {}).get("ded")
        cur_d = (annual.get(y_) or {}).get("ded")
        if cur_d is None or prev_d in (None, 0):
            continue
        if prev_d > 0:
            chg = cur_d / prev_d - 1.0
        elif cur_d <= prev_d:
            chg = (cur_d - prev_d) / abs(prev_d)
        else:
            continue  # 上年亏损、本年改善（扭亏/收窄）→ 不作为压力节点
        yoy_ded.append((chg, y_))
    yoy_ded.sort()
    node_years = []
    for chg, y_ in yoy_ded:
        if chg >= 0:
            break  # 只取确有同比下降的年份；未下降的年份不作为压力节点
        if y_ >= FY - 9 and y_ <= FY and y_ not in node_years:
            node_years.append(y_)
        if len(node_years) >= 2:
            break
    nodes = []
    for y_ in sorted(node_years):
        a_ = annual[y_]
        cov = _div(a_["fcf"], a_["div_total"]) if (a_.get("fcf") is not None and a_.get("div_total")) else None
        prev_dps = dps_by_fy.get(y_ - 1)
        nodes.append({
            "fy": y_, "ded_yoy": _r((yoy_ded and dict((yy, cc) for cc, yy in yoy_ded).get(y_) or 0) * 100, 1),
            "dps": _r(a_.get("dps"), 3), "prev_dps": _r(prev_dps, 3),
            "div_yi": _r(a_.get("div_total") / 1e8, 2) if a_.get("div_total") else None,
            "fcf_yi": _r(a_["fcf"] / 1e8, 2) if a_.get("fcf") else None,
            "cover": _r(cov, 2),
            "maintained": bool(a_.get("dps") and (prev_dps is None or a_.get("dps") >= 0.70 * prev_dps)),
            "note": ("分红维持 ¥%.2f（较上年 ¥%.2f 仅降 %.1f%%），但 FCF 覆盖 %.2f <1；次年常规 DPS %s ¥%.2f，说明当年前后已在消耗存量现金" % (
                a_.get("dps") or 0, prev_dps or 0, (1 - (a_.get("dps") or 0) / (prev_dps or 1)) * 100,
                cov or 0, "下调至" if (dps_by_fy.get(y_ + 1) or 0) < (a_.get("dps") or 0) else "为",
                dps_by_fy.get(y_ + 1) or 0))
            if (cov is not None and cov < 1.0 and prev_dps) else ("扣非同比 %+.1f%% 的低谷年，分红 %.2f 元较上年%s，FCF 覆盖 %.2f" % (
                (dict((yy, cc) for cc, yy in yoy_ded).get(y_, 0)) * 100, a_.get("dps") or 0,
                "维持/提高" if (a_.get("dps") or 0) >= (prev_dps or 0) else "下调", cov or 0)),
        })

    _guar_total_vals = (fetch.STATIC_DISCLOSURES.get("guarantee_total_yi", {}).get("values") or {})
    guar_total = _guar_total_vals.get(FY)
    guar_total_ratio = _pct(guar_total * 1e8, fy_a["eq"]) if (guar_total is not None and fy_a.get("eq")) else None

    # ---------------- 7) 零章：适用范围 + 一票否决 + 5.5 决策表
    pledge_hits = [a for a in ann_hits(KW_PLEDGE, 24, exclude=("质押式回购",))
                   if not ("解除质押" in (a.get("t") or "") and "再质押" not in (a.get("t") or "")
                           and "及质押" not in (a.get("t") or ""))]
    pledge_12m = [a for a in pledge_hits if (a.get("d") or "") >= cutoff_12m]
    guar_hits = ann_hits(KW_GUAR, 36, exclude=("对外担保管理制度",))
    occ_hits = ann_hits(KW_OCC, 36, exclude=KW_OCC_ROUTINE)
    occ_routine = ann_hits(KW_OCC_ROUTINE, 36)
    penalty_hits = ann_hits(KW_PENALTY, 12)
    inquiry_hits = ann_hits(KW_INQUIRY, 12)
    recall_hits = ann_hits(KW_RECALL, 12, exclude=("召回管理制度",))
    recall_60 = ann_hits(KW_RECALL, 60, exclude=("召回管理制度",))
    credit_hits = [a for a in anns_all if (a.get("d") or "") >= cutoff_12m
                   and any(w in (a.get("t") or "") for w in ("失信", "限制高消费", "限高"))]
    # 0.2-10 分三级：仅“否决级”（立案/商业贿赂/暂停挂网/收回GMP/全国召回/严重失信等）一票否决；
    # 其他地方罚单、警示函、GMP 缺陷只扣分（维度六治理/合规不得满分）
    _KW_MAJOR_VETO = ("立案", "商业贿赂", "贿赂", "暂停挂网", "取消集采", "收回GMP", "撤销",
                      "吊销", "全国范围召回", "严重失信", "特别严重失信")
    _major_risk_hits, _minor_risk_hits, _seen_risk = [], [], set()
    for _a in (penalty_hits + recall_hits + credit_hits):
        _kk = (_a.get("d"), _a.get("t"))
        if _kk in _seen_risk:
            continue
        _seen_risk.add(_kk)
        if any(w in (_a.get("t") or "") for w in _KW_MAJOR_VETO):
            _major_risk_hits.append(_a)
        else:
            _minor_risk_hits.append(_a)
    reduce_hits = ann_hits(KW_REDUCE, 36)
    increase_hits = ann_hits(KW_INCREASE, 36)
    # 股东回报文化：近 36 个月董监高/股东减持公告数（标题口径，未取得逐笔股数，只作定性提示）
    reduce_n = len(reduce_hits)
    inc_n = len(increase_hits)

    # 财务安全数值
    gw_cur = (bs.get(Q) or {}).get("GOODWILL") or 0
    eq_cur = (bs.get(Q) or {}).get("TOTAL_PARENT_EQUITY")
    gw_ratio_now = _pct(gw_cur, eq_cur)
    guar_out = (fetch.STATIC_DISCLOSURES.get("guarantee_out_yi", {}).get("values") or {}).get(FY)
    guar_ratio = _pct(guar_out * 1e8, fy_a["eq"]) if (guar_out is not None and fy_a["eq"]) else None
    restricted = fy_a.get("restricted") or 0
    cash_unres = (fy_a["cash"] - restricted) if fy_a["cash"] is not None else None
    cash_like = (cash_unres + (fy_a["tfa"] or 0) + (fy_a.get("deposits") or 0)) if cash_unres is not None else None
    cash_div_years = _div(cash_like, fy_div) if (cash_like and fy_div) else None
    cash_div_ratio = _div(fy_div, cash_like)
    # 存贷双高三条
    cash_ta = _pct(cash_unres, fy_a["ta"]) if cash_unres is not None else None
    int_ta = fy_a["int_ratio"]
    # 利息费用/平均有息负债、利息收入/平均货币资金：结构化未单列 → 以财务费用净额近似，标注缺口
    # 对外担保/净资产
    guar_term = bool(guar_ratio is not None and guar_ratio > 30.0)
    # 集采收入占比（静态年度常量；未披露按 0/缺口）
    coll_disclosed = coll_share is not None
    coll_ratio_fy = coll_share if coll_disclosed else None
    coll_proxy_share = (coll.get("segment_share_pct") if coll else None)
    coll_ratio_num = coll_ratio_fy if coll_ratio_fy is not None else 0.0
    affected_by_coll = bool(coll_disclosed and coll_ratio_fy >= 20.0)
    coll_ratio_disp = (("%.2f%%" % coll_ratio_fy) if coll_disclosed else
                       (("未披露（集采相关分部收入占比 %.2f%% 为上限代理）" % coll_proxy_share) if coll_proxy_share is not None else "未披露"))
    # 质押率：静态年度常量（年报前十大股东）；缺新年报按缺口
    _pledge_static = (fetch.STATIC_DISCLOSURES.get("pledge_ratio_pct", {}).get("values") or {})
    pledge_ratio = _pledge_static.get(FY)  # 缺新年报披露按缺口处理，不默认 0
    # 0.2-4：质押率 >50% 且 派息率高于子行业上限（套现嫌疑）
    pledge_term = bool(pledge_ratio is not None and pledge_ratio > 50.0
                       and payout_ded is not None and payout_ded > META["payout_hi"] * 100)
    # 0.2-5 分红承诺变脸：逐年比较承诺下限，是否存在下调年份
    commit_vals = (fetch.STATIC_DISCLOSURES.get("dividend_commit", {}).get("values") or {})
    commit_cut_years = sorted(set(
        [int(y_) for y_ in (fetch.STATIC_DISCLOSURES.get("dividend_commit", {}).get("cut_years") or [])]
        + [y_ for y_ in commit_vals if (y_ - 1) in commit_vals and commit_vals[y_] < commit_vals[y_ - 1] - 1e-9]
    ))
    recent_cuts = [y_ for y_ in commit_cut_years if y_ >= FY - 2]
    commit_hit = bool(recent_cuts)
    # 0.2-2 近3年分红 > FCF ?
    rule_02_2 = bool(div3 and fcf3 is not None and div3 > fcf3)
    # 0.2-3 集采顶部陷阱：核心品种集采已大幅/即将降价 且 PE 分位<20% 且 利润仍处历史高位
    _ded5_all = [annual[y]["ded"] for y in last5 if annual[y].get("ded") is not None]
    profit_peak = bool(fy_ded is not None and _ded5_all and fy_ded >= 0.95 * max(_ded5_all))
    trap_02_3 = bool(affected_by_coll and (pe_pct5 is not None and pe_pct5 < 0.20) and profit_peak)
    # 0.2-1 被动高股息
    # 近 1 年涨跌：用除权除息调整后的连续价格（0.2-1 明确要求，送转/分红跳空不计为跌幅）
    p1y = None
    prev_year_day = None
    # 前复权序列调整为「当前」口径；as-of 回看时需把现价也换到同一前复权口径，避免把价格日之后的权益分派算进跌幅
    _raw_map = {d_: c_ for d_, c_, _ in kl}
    _q_map = {d_: c_ for d_, c_, _ in qfq_pd}
    _price_qfq = price
    if price_date in _q_map and _raw_map.get(price_date):
        _price_qfq = _q_map[price_date] * (price / _raw_map[price_date])
    elif qfq_pd:
        _last_q = qfq_pd[-1][0]
        if _raw_map.get(_last_q):
            _price_qfq = qfq_pd[-1][1] * (price / _raw_map[_last_q])
    target_year_ago = (_dt.date.fromisoformat(price_date) - _dt.timedelta(days=365)).isoformat()
    cands = [x for x in qfq_pd if x[0] <= target_year_ago]
    if cands:
        prev_year_day = cands[-1]
    p1y = ((_price_qfq / prev_year_day[1] - 1) * 100.0) if (prev_year_day and prev_year_day[1]) else None
    veto_02_1 = bool(p1y is not None and p1y < -30 and ((sustain_yield or 0) > 8 or (ttm.get("ded_yoy") or 0) < -20))
    # 0.2-6 存贷双高（三条同时成立才否决：现金占比、有息负债占比、利率异常）
    _cash_avg = None
    _int_avg = None
    if fy_a.get("cash") is not None and FY - 1 in annual and annual[FY - 1].get("cash") is not None:
        _cash_avg = (fy_a["cash"] + annual[FY - 1]["cash"]) / 2.0
    if FY - 1 in annual:
        _int_avg = (fy_a["int_all"] + annual[FY - 1]["int_all"]) / 2.0
    _ii = incv(FY, "FE_INTEREST_INCOME")
    _ie = incv(FY, "FE_INTEREST_EXPENSE")
    _ii_rate = _pct(_ii, _cash_avg) if (_ii is not None and _cash_avg) else None
    _ie_rate = _pct(_ie, _int_avg) if (_ie is not None and _int_avg) else None
    # 基准：1 年期定存挂牌利率 1.5%（2015-10 起）；1 年期 LPR 3.0%（2025-05 起）
    DEP_BENCH = 1.5
    LOAN_BENCH = 3.0
    rate_low = bool(_ii_rate is not None and _ii_rate < DEP_BENCH - 1.0)
    rate_high = bool(_ie_rate is not None and _ie_rate > LOAN_BENCH + 2.0)
    if rate_low or rate_high:
        rate_abn = True
    elif _ii_rate is not None and _ie_rate is not None:
        rate_abn = False
    else:
        rate_abn = None
    cash_int_hi = bool(cash_ta is not None and cash_ta > 20)
    int_ta_hi = bool(int_ta is not None and int_ta > 20)
    double_high = bool(cash_int_hi and int_ta_hi and rate_abn is True)
    double_high_review = bool(cash_int_hi and int_ta_hi and rate_abn is not True)
    # 0.2-8 分红挤压研发（品牌中药/OTC 不适用）
    rd_exempt = True
    rd_3y_chg = ((fy_a["rd"] / annual[FY - 3]["rd"] - 1) if (FY - 3 in annual and fy_a.get("rd") and annual[FY - 3].get("rd")) else None)
    # 0.2-9 增长恶化 + 分红透支（任意两项）
    # 营收连续2年负增长：比较 FY vs FY-1 与 FY-1 vs FY-2
    rev_neg2 = bool(FY - 2 in annual and annual[FY]["rev"] < annual[FY - 1]["rev"] and annual[FY - 1]["rev"] < annual[FY - 2]["rev"])
    div_fcf_over2 = bool(all((annual[y].get("div_total") and annual[y].get("fcf") is not None and annual[y]["div_total"] > annual[y]["fcf"]) for y in (FY, FY - 1)))
    ocf_low2 = bool(all((annual[y].get("ocf") and annual[y].get("np") and annual[y]["ocf"] / annual[y]["np"] < 0.8) for y in (FY, FY - 1)))
    # 一致预期
    cons = data.get("consensus") or {}
    cons_years = cons.get("years") or []
    cons_cagr = None
    cons_y0 = cons_y1 = None
    if cons_years:
        cy = {x["year"]: x["eps"] for x in cons_years if x.get("eps")}
        y0s = [x["year"] for x in cons_years if x.get("mark") == "A" and x.get("eps")]
        if y0s and cy:
            cons_y0 = max(y0s)
            cons_y1 = max(cy)
            if cons_y1 > cons_y0 and cy[cons_y0] and cy[cons_y1]:
                cons_cagr = (cy[cons_y1] / cy[cons_y0]) ** (1.0 / (cons_y1 - cons_y0)) - 1.0
    cons_valid = bool((cons.get("orgs") or 0) >= 2)
    demand_down2 = None  # 治疗领域需求连续 2 年负增长序列未取得（缺口）
    demand_down3 = None  # 治疗领域总需求连续 3 年负增长（缺口）
    cond_9_1 = bool(rev_neg2 and demand_down2 is True)
    veto_02_9 = bool(sum(1 for x in (cond_9_1, div_fcf_over2, ocf_low2,
                                     bool(cons_valid and cons_cagr is not None and cons_cagr < 0)) if x) >= 2)
    # 0.2-10 合规
    sales_exp_3 = [annual[y]["sale_exp_ratio"] for y in last3 if annual[y].get("sale_exp_ratio") is not None]
    comp_ok = not _major_risk_hits  # 仅否决级风险影响一票否决；其他处罚只扣分
    comp_minor = bool(_minor_risk_hits)
    # 商誉
    gw_ratio_used = max([x for x in (gw_ratio_now, fy_a.get("gw_ratio")) if x is not None], default=0.0)
    # 审计
    audit_years = [FY, FY - 1, FY - 2]
    audit_txt = []
    audit_missing = False
    audit_nonstd = False
    for y_ in audit_years:
        op = (bs.get(f"{y_}-12-31") or {}).get("OPINION_TYPE")
        if not op:
            audit_missing = True
        elif "标准无保留" not in op:
            audit_nonstd = True
        audit_txt.append("FY%d %s" % (y_, op or "缺口"))
    audit_ok = not (audit_missing or audit_nonstd)
    # 近 5 年财报延迟：按法定披露截止日比较（一季报/年报 4-30、中报 8-31、三季报 10-31）
    _late_reports = []
    for _d, _rec in by_date.items():
        if not (_d.endswith(("03-31", "06-30", "09-30", "12-31")) and _d <= Q):
            continue
        if int(_d[:4]) < FY - 4:
            continue
        _n = _rec.get("notice")
        if not _n:
            continue
        _dl = {"03-31": _d[:4] + "-04-30", "06-30": _d[:4] + "-08-31",
               "09-30": _d[:4] + "-10-31", "12-31": str(int(_d[:4]) + 1) + "-04-30"}[_d[5:]]
        if _n > _dl:
            _late_reports.append((_d, _n, _dl))
    _late_reports.sort()
    late_report_n = len(_late_reports)
    late_report_txt = "、".join("%s 报 %s（截止 %s）" % (_d, _n, _dl) for _d, _n, _dl in _late_reports[:5]) or "无"

    # 0.2 veto list (10)
    _ctrl_share = (fetch.STATIC_DISCLOSURES.get("controlling_share_pct", {}).get("values") or {}).get(FY)
    _ma_app_txt = ""
    if _ma_info:
        _ma_app_txt = "；%s 并表%s %s%%（%s%% 全额并表）" % (
            (_ma_info.get("consolidation_date") or "")[:7], _ma_info.get("target") or "标的",
            _ma_info.get("stake_pct") or 0, _ma_info.get("control_ratio_pct") or 0)
    if coll:
        _coll_txt = "%s；年报全文无「集采/带量采购」相关表述（阿胶及系列产品为 OTC/滋补品，零售药店与电商渠道为主）" % (
            coll.get("product") or "未披露集采品种")
    else:
        _coll_txt = "集采品种未披露"
    veto_items = [
        {"k": "0.2-1", "name": "被动高股息（近1年跌幅>30%）", "hit": veto_02_1,
         "detail": "近 1 年涨跌 %s（前复权连续价）；可持续股息率 %.2f%%；TTM 扣非同比 %s → %s（触发条件：跌幅>30%% 且 股息率>8%%，或跌幅>30%% 且 TTM 扣非降>20%%）" % (
             ("%+.1f%%" % p1y) if p1y is not None else "缺口", sustain_yield or 0,
             ("%+.1f%%" % ttm["ded_yoy"]) if ttm.get("ded_yoy") is not None else "缺口",
             "触发" if veto_02_1 else "未触发")},
        {"k": "0.2-2", "name": "分红超过 FCF（近3年）", "hit": rule_02_2,
         "detail": "近 3 年（FY%d–FY%d）分红合计 %.2f 亿 vs FCF 合计 %.2f 亿 → 分红/FCF %.1f%%（>100%% 才触发）→ %s" % (
             last3[0], last3[-1], (div3 or 0) / 1e8, (fcf3 or 0) / 1e8, (y3_ratio or 0) * 100,
             "触发" if rule_02_2 else "未触发")},
        {"k": "0.2-3", "name": "集采顶部陷阱", "hit": trap_02_3,
         "detail": "%s；核心阿胶产品不在集采（年报无集采/带量采购相关表述），集采品种收入占比 %s → 按%s处理；PE 分位 %.0f%%；FY%d 扣非为近 5 年峰值=%s → %s" % (
             _coll_txt, coll_ratio_disp,
             "受集采影响" if affected_by_coll else "其他成熟医药",
             (pe_pct5 or 0) * 100, FY, "是" if profit_peak else "否", "触发" if trap_02_3 else "未触发")},
        {"k": "0.2-4", "name": "大股东高质押 + 高分红", "hit": pledge_term,
         "detail": "控股股东持股 %s、质押率 %s（FY%d 年报静态口径）、无平仓线记录；近 24 个月质押/再质押公告 %d 条（其中近 12 个月 %d 条，已排除纯解除质押）；派息率 %.1f%%（上限 70%%）→ %s" % (
             ("%.2f%%" % _ctrl_share) if _ctrl_share is not None else "缺口",
             ("%.1f%%" % pledge_ratio) if pledge_ratio is not None else "缺口", FY,
             len(pledge_hits), len(pledge_12m), payout_ded or 0, "触发" if pledge_term else "未触发")},
        {"k": "0.2-5", "name": "分红承诺变脸", "hit": commit_hit,
         "detail": "现行章程/股东回报规划（最近承诺年度 %s）现金分红承诺下限 %s%%（口径：任意三个连续会计年度累计现金分红 ≥ 该三年年均可分配利润的 %s%%、每年 ≥10%%，非每年 %s%%）；近年承诺：%s；下调年份：%s → %s" % (
             ("FY%d" % FY) if commit_vals.get(FY) is not None else ("FY%d（缺口）" % FY),
             ("%.0f" % commit_vals.get(FY)) if commit_vals.get(FY) is not None else "缺口",
             ("%.0f" % commit_vals.get(FY)) if commit_vals.get(FY) is not None else "缺口",
             ("%.0f" % commit_vals.get(FY)) if commit_vals.get(FY) is not None else "缺口",
             "、".join("FY%d %.1f%%" % (y_, commit_vals[y_]) for y_ in sorted(commit_vals) if y_ >= FY - 3) or "缺口",
             "、".join("FY%d" % y_ for y_ in recent_cuts) or "无",
             "触发" if commit_hit else "未触发")},
        {"k": "0.2-6", "name": "存贷双高（三条同时）", "hit": double_high,
         "detail": "① 不受限货币资金 %.2f 亿 / 总资产 %.1f%%（阈值 20%%）；② 有息负债 %.2f 亿 / 总资产 %.1f%%（阈值 20%%）；③ 利息收入率 %s（基准定存 1.5%%，低于 0.5%% 为异常）、利息费用率 %s（基准 LPR 3.0%%，高于 5.0%% 为异常）；前两条同时成立=%s、第三条成立=%s → %s%s" % (
             (cash_unres or 0) / 1e8, cash_ta or 0, fy_a["int_all"] / 1e8, int_ta or 0,
             ("%.2f%%" % _ii_rate) if _ii_rate is not None else "缺口",
             ("%.2f%%" % _ie_rate) if _ie_rate is not None else "缺口",
             "是" if (cash_int_hi and int_ta_hi) else "否",
             ("是" if rate_abn else "否") if rate_abn is not None else "缺口",
             "触发" if double_high else "未触发",
             "（前两条成立但第三条未成立/缺口，按规则标记需复核、不否决）" if double_high_review else "")},
        {"k": "0.2-7", "name": "对外担保 >30% 净资产", "hit": guar_term,
         "detail": "对合并范围外担保 %s / 归母净资产 %s（阈值 30%%）；担保总额 %s（占净资产 %s）→ %s" % (
             ("%.2f 亿元" % guar_out) if guar_out is not None else "缺口（无法拆分内外）",
             ("%.1f%%" % guar_ratio) if guar_ratio is not None else "无法判定",
             ("%.2f 亿元" % guar_total) if guar_total is not None else "缺口",
             ("%.2f%%" % guar_total_ratio) if guar_total_ratio is not None else "缺口",
             "触发" if guar_term else "未触发")},
        {"k": "0.2-8", "name": "分红挤压研发（仅非品牌中药/OTC）", "hit": False,
         "detail": "品牌中药/中药 OTC 不适用本条；披露：研发总投入 %.2f 亿（年报合计；费用化 %.2f + 资本化 %.2f，尾差 %.2f 亿）、占营收 %.1f%%、3 年变动 %s；派息率 %.1f%% → 只披露不判定" % (
             (fy_a["rd"] or 0) / 1e8, (fy_a.get("rd_exp") or 0) / 1e8, (fy_a.get("rd_cap") or 0) / 1e8,
             ((fy_a.get("rd_exp") or 0) + (fy_a.get("rd_cap") or 0) - (fy_a.get("rd") or 0)) / 1e8,
             fy_a.get("rd_total_ratio") or 0,
             ("%+.1f%%" % ((rd_3y_chg or 0) * 100)) if rd_3y_chg is not None else "缺口",
             payout_ded or 0)},
        {"k": "0.2-9", "name": "增长恶化 + 分红透支（两项）", "hit": veto_02_9,
         "detail": "① 营收连续 2 年负增长=%s，且行业需求连续 2 年负增长=缺口（未披露指标不计入）→ %s；② 分红/FCF 连续 2 年>100%%：%s；③ OCF/NP 连续 2 年<0.8：%s；④ 有效一致预期 3 年 CAGR<0：%s（机构 %s 家，%s）→ %s" % (
             "是" if rev_neg2 else "否",
             "计项" if cond_9_1 else "未计项",
             "成立" if div_fcf_over2 else "不成立", "成立" if ocf_low2 else "不成立",
             ("%.1f%%" % (cons_cagr * 100)) if (cons_valid and cons_cagr is not None) else "缺口/不构成",
             cons.get("orgs") or 0, "有效一致预期" if cons_valid else "不足 2 家，不称一致预期",
             "触发" if veto_02_9 else "未触发")},
        {"k": "0.2-10", "name": "合规与销售费用雷区", "hit": not comp_ok,
         "detail": "近 12 个月否决级风险（立案/商业贿赂/暂停挂网/收回GMP/全国范围召回/严重失信）%d 条；其他处罚/警示/召回/失信 %d 条（仅维度六扣分，不否决）；问询 %d 条、近 5 年质量/召回 %d 条；销售费用率 %.1f%%（近 3 年 %s），同渠道同业中位数未取得（缺口，按规则不判定）→ %s" % (
             len(_major_risk_hits), len(_minor_risk_hits), len(inquiry_hits), len(recall_60),
             fy_a["sale_exp_ratio"] or 0,
             "→".join("%.1f%%" % x for x in sales_exp_3), "触发" if not comp_ok else "未触发")},
    ]
    # 0.1 适用范围（先于 0.2）：不进池即不进入后续评分
    app_fail = []
    if fy_ded is not None and fy_ded <= 0:
        app_fail.append("0.1 最近完整年度扣非为负（FY%d %.2f 亿）" % (FY, fy_ded / 1e8))
    ded_last3 = [annual[y]["ded"] for y in last3 if annual[y].get("ded") is not None]
    if sum(1 for x in ded_last3 if x < 0) >= 2:
        app_fail.append("0.1 近 3 年有 2 年扣非为负")
    if cont_years < 3:
        app_fail.append("0.1 连续分红不足 3 年（%d 年）" % cont_years)
    # 创新药/高研发口径：连续 3 年研发费用率 >15%，或平台型（研发总投入/营收 >10% 且资本化率 >40%）连续 2 年
    rd_ratios_3 = [annual[y].get("rd_ratio") for y in (FY, FY - 1, FY - 2) if y in annual and annual[y].get("rd_ratio") is not None]
    rd_3y_over15 = bool(len(rd_ratios_3) == 3 and all(x > 15.0 for x in rd_ratios_3))
    platform_years = []
    for y_ in (FY, FY - 1):
        a_ = annual.get(y_)
        if a_ and a_.get("rd_total_ratio") is not None and a_.get("rd_cap_ratio") is not None:
            if a_["rd_total_ratio"] > 10.0 and a_["rd_cap_ratio"] * 100.0 > 40.0:
                platform_years.append(y_)
    rd_platform = len(platform_years) >= 2
    if rd_3y_over15:
        app_fail.append("0.1 连续 3 年研发费用率 >15%%（%s）" % "/".join("%.1f%%" % x for x in rd_ratios_3))
    if rd_platform:
        app_fail.append("0.1 平台型（研发总投入/营收>10%% 且资本化率>40%% 连续 2 年：%s）" % "、".join(str(x) for x in platform_years))
    innov_gap = True  # 创新药收入占比未单独披露，按主业定性为成熟中药 OTC
    veto_hits = [v for v in veto_items if v["hit"]]
    terminated = bool(app_fail) or bool(veto_hits)
    term_reason = "；".join(app_fail + [v["k"] + " " + v["name"] for v in veto_hits]) if terminated else None

    # 5.5 增长恶化决策表
    rev_cagr3 = _cagr(annual[FY - 3]["rev"], fy_rev, 3) if FY - 3 in annual else None
    ded_cagr3 = _cagr(annual[FY - 3]["ded"], fy_ded, 3) if FY - 3 in annual else None
    rev_cagr5 = _cagr(annual[FY - 5]["rev"], fy_rev, 5) if FY - 5 in annual else None
    ded_cagr5 = _cagr(annual[FY - 5]["ded"], fy_ded, 5) if FY - 5 in annual else None
    # 并购并表贡献 >50% 的年份：先剔除并表增量，用内生增速判「主业增长 / 分红跟上主业」
    # 并表增量按「本财年并表月份 − 上一财年并表月份」折算：
    #   并表首年（FY2025，10 个月）= 10/10；次年 = (12−10)/10 = 2 个月增量；之后为 0。
    ma_dominates = False
    ma_rev_contrib_est = None
    ma_rev_share_of_growth = None
    ma_rev_delta = None
    ma_contrib_months = 0
    fy_ded_endog = fy_ded
    fy_ded_endog_growth = None
    ded_cagr3_endog = None
    if _ma_info and _ma_fy and FY - 1 in annual and annual[FY - 1].get("rev") and annual[FY - 1].get("ded"):
        _m_cons = float(_ma_info.get("months_consolidated") or 12)

        def _m_in_year(y_):
            if y_ < _ma_fy:
                return 0.0
            return _m_cons if y_ == _ma_fy else 12.0

        ma_contrib_months = _m_in_year(FY) - _m_in_year(FY - 1)
        if ma_contrib_months > 0:
            ma_rev_contrib_est = (_ma_info.get("consol_rev_yi") or 0) * (ma_contrib_months / _m_cons) * 1e8
            _contrib = (_ma_info.get("parent_ded_contrib_est_yi") or 0) * (ma_contrib_months / _m_cons) * 1e8
            _rev_delta = fy_rev - annual[FY - 1]["rev"]
            ma_rev_delta = _rev_delta
            if ma_rev_contrib_est:
                if _rev_delta > 0:
                    ma_rev_share_of_growth = ma_rev_contrib_est / _rev_delta
                    ma_dominates = bool(ma_rev_share_of_growth > 0.5)
                else:
                    # 营收增量为负但并表仍在贡献正收入：报告增速被并表托住，按内生口径判分
                    ma_dominates = True
            fy_ded_endog = fy_ded - _contrib
            fy_ded_endog_growth = fy_ded_endog / annual[FY - 1]["ded"] - 1.0
            if FY - 3 in annual and annual[FY - 3].get("ded"):
                ded_cagr3_endog = _cagr(annual[FY - 3]["ded"], fy_ded_endog, 3)
    q_neg2 = len(sq_last4) >= 2 and all((x.get("rev_yoy") is not None and x["rev_yoy"] < 0) for x in sq_last4[-2:])
    # 淡季亏损扩大：Q1/Q4 扣非为负且扩大（不适用，均盈利）
    off_season_loss = False
    # 5.5 第 3 行（扣非 CAGR<0 且派息率超上限）：受集采直接剔除；其他成熟医药须再确认 FCF 覆盖≥1 且研发未降，否则同样剔除
    row3_hit = bool(ded_cagr3 is not None and ded_cagr3 < 0 and payout_ded is not None and payout_ded > META["payout_hi"] * 100)
    cov_fy_ratio = _div(fy_fcf, fy_div) if (fy_fcf is not None and fy_div) else None
    rd_down_3y = bool(FY - 3 in annual and fy_a.get("rd") and annual[FY - 3].get("rd")
                      and fy_a["rd"] < annual[FY - 3]["rd"] - 1e-6)  # “研发未降”按绝对额未下降严格判定
    row3_direct_exclude = bool(row3_hit and (affected_by_coll or (cov_fy_ratio is not None and cov_fy_ratio < 1.0) or rd_down_3y))
    # 5.5 第 6 行：连续 2 年淡季（Q1）亏损扩大 且 全年利润增速 <0
    def _q1_np(y_):
        r_ = inc.get(f"{y_}-03-31") or {}
        return r_.get("PARENT_NETPROFIT")
    q1_25, q1_24 = _q1_np(FY), _q1_np(FY - 1)
    off_season_loss = bool(q1_25 is not None and q1_24 is not None and q1_25 < 0 and q1_24 < 0
                           and q1_25 < q1_24 and fy_np is not None and FY - 1 in annual
                           and fy_np < annual[FY - 1]["np"])
    payout_in_range = bool(payout_ded is not None and META["payout_lo"] * 100 <= payout_ded <= META["payout_hi"] * 100)
    row4_hit = bool(ded_cagr3 is not None and ded_cagr3 < 0 and payout_in_range)
    row7_hit = bool(cons_valid and cons_cagr is not None and cons_cagr < 0)
    row8_hit = bool(div_fcf_over2 and ocf_low2)
    vol_down2 = None  # 销量连续 2 年下滑：年报未披露实物销量（缺口）
    row1_hit = bool(q_neg2 and vol_down2 is True)
    row2_hit = bool(rev_cagr3 is not None and rev_cagr3 < 0 and demand_down2 is True)
    coll_lost = bool(coll and "失标" in str(coll.get("status") or ""))
    coll_reprice_cut = bool(coll and (coll.get("reprice_cut_pct") or 0) > 30)
    coll_reprice_cut40 = bool(coll and (coll.get("reprice_cut_pct") or 0) > 40)
    is_pkg2 = bool((coll_ratio_fy is None) or (coll_ratio_fy < 20.0))  # 未披露按其他成熟医药/非套餐一处理
    replacement_absent = None  # 是否有替代品种接续：年报未逐一披露，按缺口处理（不计项）
    row5_hit = bool((not is_pkg2) and (coll_lost or coll_reprice_cut) and replacement_absent is True)
    row5_direct_exclude = bool(row5_hit and cov_fy_ratio is not None and cov_fy_ratio < 1.0)
    hard_coll_sell = bool(affected_by_coll and (coll_lost or coll_reprice_cut40) and replacement_absent is True)
    table_55 = [
        {"row": "营收连续 2 个季度同比负增长 且销量连续 2 年下滑", "hit": row1_hit,
         "detail": "近 2 季单季营收同比：%s（连续 2 季为负=%s）；销量连续 2 年下滑=缺口 → %s" % (
             "、".join("%s %+.1f%%" % (x["q"][:7], x["rev_yoy"]) for x in sq_last4[-2:] if x.get("rev_yoy") is not None),
             "是" if q_neg2 else "否", "计 1 项" if row1_hit else "未计项")},
        {"row": "近 3 年营收 CAGR<0 且所在治疗领域需求连续 2 年负增长", "hit": row2_hit,
         "detail": "近 3 年营收 CAGR %s；治疗领域需求序列=缺口 → %s" % (
             ("%+.2f%%" % ((rev_cagr3 or 0) * 100)) if rev_cagr3 is not None else "缺口",
             "计 1 项" if row2_hit else "未计项")},
        {"row": "近 3 年扣非 CAGR<0 且派息率超子行业上限（受集采→剔除）", "hit": row3_hit,
         "detail": "近 3 年扣非 CAGR %+.1f%%、派息率 %.1f%%；%s%s" % (
             (ded_cagr3 or 0) * 100, payout_ded or 0,
             "计 1 项" if row3_hit else "未计项",
             ("；%s：FCF 覆盖 %s、研发未降=%s → %s" % (
                 "受集采" if affected_by_coll else "其他成熟医药",
                 ("%.2f" % cov_fy_ratio) if cov_fy_ratio is not None else "缺口",
                 "否" if rd_down_3y else "是",
                 "直接剔除" if row3_direct_exclude else "不剔除、按项数聚合")) if row3_hit else "")},
        {"row": "近 3 年扣非 CAGR<0 但派息率在区间内", "hit": row4_hit,
         "detail": "近 3 年扣非 CAGR %+.1f%%、派息率 %.1f%%（区间 40%%–70%%）→ %s" % (
             (ded_cagr3 or 0) * 100, payout_ded or 0, "计 1 项（缩量的成熟生意，不剔除）" if row4_hit else "未计项")},
        {"row": "核心品种集采失标或续标价再降>30% 且无替代", "hit": row5_hit,
         "detail": "%s；集采收入占比 %s；%s；失标=%s、续标降幅>30%%=%s、替代品种接续=%s → %s" % (
             _coll_txt, coll_ratio_disp,
             "套餐二/其他成熟医药：核心阿胶产品不在集采（年报无集采/带量采购相关表述），不判定" if is_pkg2 else "套餐一：按受集采口径判定",
             "是" if coll_lost else "否", "是" if coll_reprice_cut else "否",
             "缺口（未披露，按缺口不计项）" if not is_pkg2 else "不适用",
             "计 1 项" if row5_hit else "未计项")},
        {"row": "连续 2 年淡季亏损扩大 且全年利润增速<0", "hit": off_season_loss,
         "detail": "FY%d Q1 归母 %.2f 亿、FY%d Q1 %.2f 亿；FY%d 归母同比 %+.1f%% → %s" % (
             FY, (q1_25 or 0) / 1e8, FY - 1, (q1_24 or 0) / 1e8, FY,
             ((fy_np / annual[FY - 1]["np"] - 1) * 100) if FY - 1 in annual and annual[FY - 1]["np"] else 0,
             "计 1 项" if off_season_loss else "未计项")},
        {"row": "券商一致预期未来 3 年 CAGR<0 或近 6 个月连续下调", "hit": row7_hit,
         "detail": "%s EPS %sA %.3f→%sE %.3f，CAGR %+.1f%%；机构 %d 家（%s）；近 6 个月下调轨迹未取得 → %s" % (
             "一致预期" if cons_valid else "单一机构", cons_y0 or "—",
             (cons.get("eps") or {}).get(cons_y0) or 0 if not isinstance(cons.get("eps"), dict) or cons_y0 in (cons.get("eps") or {}) else ((cons.get("eps") or {}).get(str(cons_y0)) or 0),
             cons_y1 or "—",
             (cons.get("eps") or {}).get(cons_y1) or (cons.get("eps") or {}).get(str(cons_y1)) or 0,
             (cons_cagr or 0) * 100, cons.get("orgs") or 0,
             "有效一致预期" if cons_valid else "不足 2 家，不构成一致预期（不计项）",
             "计 1 项" if row7_hit else "未计项")},
        {"row": "分红/FCF 连续 2 年>100% 且 OCF/NP<0.8", "hit": row8_hit,
         "detail": "FY%d/FY%d 分红/FCF %.2f / %.2f，OCF/NP %.2f / %.2f → %s" % (
             FY - 1, FY,
             _div(annual[FY - 1]["div_total"], annual[FY - 1]["fcf"]) or 0, _div(fy_div, fy_fcf) or 0,
             annual[FY - 1]["ocf_ni"] or 0, fy_a["ocf_ni"] or 0,
             "计 1 项" if row8_hit else "未计项")},
    ]
    n_trig_55 = sum(1 for x in table_55 if x["hit"])
    growth_term_55 = n_trig_55 >= 3
    if growth_term_55:
        terminated = True
        term_reason = (term_reason + "；" if term_reason else "") + "5.5 增长恶化触发 %d 项（≥3 项一票否决）" % n_trig_55
    if row3_direct_exclude:
        terminated = True
        term_reason = (term_reason + "；" if term_reason else "") + "5.5 第 3 行：扣非 CAGR<0 且派息率超上限" + (
            "（受集采，直接剔除）" if affected_by_coll else "（其他成熟医药：FCF 覆盖<1 或研发下降，同样剔除）")
    if row5_direct_exclude:
        terminated = True
        term_reason = (term_reason + "；" if term_reason else "") + "5.5 第 5 行：核心品种集采失标/续标降价>30% 且无替代，同期分红覆盖<1 → 直接剔除"

    # 5.7 过热 / 低估值陷阱
    cur_pe = cur_pe_ded
    peg = (cur_pe / (cons_cagr * 100.0)) if (cur_pe and cons_cagr and cons_cagr > 0) else None
    overheat = bool(cons_valid and cons_cagr is not None and cons_cagr > 0.15 and peg is not None and peg > 2.0
                    and (sustain_yield or 0) < 4.0)
    low_val_trap = bool(cons_valid and cons_cagr is not None and cons_cagr < 0 and pe_pct5 is not None and pe_pct5 < 0.20)
    overheat_rich = bool(cons_valid and cons_cagr is not None and cons_cagr > 0.15 and peg is not None and peg > 2.0
                         and (sustain_yield or 0) >= 4.0)
    # 5.7 过热（可持续股息率<4%）视为不适合收息；低估值陷阱 + 需求连续 3 年负增长 + 营收连续 2 年负增长直接剔除
    if overheat:
        terminated = True
        term_reason = (term_reason + "；" if term_reason else "") + \
            "5.7 过热警报（一致预期 CAGR>15%、PEG>2、可持续股息率<4%）→ 不适合收息"
    if low_val_trap and demand_down3 is True and rev_neg2:
        terminated = True
        term_reason = (term_reason + "；" if term_reason else "") + \
            "5.7 低估值陷阱：治疗领域总需求连续 3 年负增长且营收连续 2 年负增长 → 直接剔除"

    # ---------------- 8) 评分（质量 80 + 买点 20）
    items = []

    def add(g, key, label, weight, earned, status, read, rule):
        items.append({"g": g, "key": key, "label": label, "w": weight, "e": earned,
                      "st": status, "read": read, "rule": str(rule).replace("%%", "%")})

    # 维度一 股息与分红质量 20
    t1 = max((y10 or 0) * 2.0, 4.0)
    t2 = max((y10 or 0) * 2.5, 5.0)
    if sustain_yield is None:
        e, st = 0, "gap"
    elif sustain_yield < 3.0:
        e, st = 0, "fail"
    elif sustain_yield < t1:
        e, st = 2, "warn"
    elif sustain_yield < t2:
        e, st = 4, "ok"
    else:
        e, st = 6, "ok"
    if sustain_yield is None:
        _y_thr = "股息率缺口"
    elif sustain_yield < 3.0:
        _y_thr = "低于 3%% 门槛"
    elif sustain_yield < t1:
        _y_thr = "低于 max(10Y×2,4%%)=%.2f%%、≥3%% 门槛" % t1
    elif sustain_yield < t2:
        _y_thr = "≥ max(10Y×2,4%%)=%.2f%%、< max(10Y×2.5,5%%)=%.2f%%" % (t1, t2)
    else:
        _y_thr = "≥ max(10Y×2.5,5%%)=%.2f%%" % t2
    add("股息与分红质量", "yield", "可持续股息率", 6, e, st,
        "正常化常规股息 ¥%.4f ÷ 现价 ¥%.2f = %.2f%%（%s）；TTM 股息率 %.2f%%（近 12 月 ¥%.3f）仅作附注" % (
            norm_dps or 0, price, sustain_yield or 0, _y_thr, ttm_yield or 0, ttm_dps),
        "<3%%：0；≥3%% 且 <max(10Y×2,4%%)：2；≥该线且 <max(10Y×2.5,5%%)：4；≥后者：6")

    if payout_ded is None:
        e, st = 0, "gap"
    else:
        lo_ok = payout_ded >= META["payout_lo"] * 100
        hi_ok = payout_ded <= META["payout_hi"] * 100
        if lo_ok and hi_ok:
            e, st = 4, "ok"
        elif lo_ok or hi_ok:
            e, st = 2, "warn"
        else:
            e, st = 0, "fail"
    _po_pos = ("高于上限 %.1fpp" % (payout_ded - 70)) if (payout_ded or 0) > 70 else (
        ("低于下限 %.1fpp" % (40 - payout_ded)) if (payout_ded or 0) < 40 else "落在区间内")
    add("股息与分红质量", "payout", "派息率（扣非口径）", 4, e, st,
        "FY%d 现金分红 %.2f 亿 ÷ 扣非归母 %.2f 亿 = %.2f%%（品牌中药/OTC 区间 40%%–70%%，%s）；归母口径 %.1f%%" % (
            FY, (fy_div or 0) / 1e8, (fy_ded or 0) / 1e8, payout_ded or 0, _po_pos, payout_np or 0),
        "落在 40%%–70%%：4；只偏离一个边界：2；两个边界都不满足：0（研发条款对品牌中药/OTC 不适用）")

    if cont_years < 10 and cont_years >= 3:
        # 0.1：连续分红 3–5 年按实际年数折算（每满 3 年记 1 分，满分 4）
        if drops_10y:
            e, st = min(2, cont_years // 3), "warn"
        else:
            e, st = min(4, cont_years // 3), "ok"
    elif gaps_10y:
        e, st = 0, "fail"
    elif drops_10y:
        e, st = 2, "warn"
    else:
        e, st = 4, "ok"
    # 连续分红区间终点：FY 年度方案已录入用 FY，否则（年报已出但方案未录入）用上一完整年度
    _cont_end = FY if (FY in complete_fy) else (FY - 1)
    add("股息与分红质量", "streak", "连续现金分红 ≥10 年", 4, e, st,
        "连续分红 %d 年（FY%d–FY%d）；近 10 年（FY%d–FY%d）单年降幅 >30%% 的年份：%s → %s%s" % (
            cont_years, _cont_end - cont_years + 1, _cont_end, ten_years[0], ten_years[-1],
            "、".join("FY%d %+.1f%%" % (x["fy"], x["chg"]) for x in drops_10y) or "无",
            "有单年降幅 >30%" if drops_10y else "无",
            "（不足 10 年按每满 3 年记 1 分）" if cont_years < 10 else ""),
        "无断档且常规股息无单年降幅 >30%：4；有过该幅度下降：2；有断档：0；连续 3–10 年按每满 3 年记 1 分")

    cpi12 = cpi_last[1] if (cpi_last and cpi_last[1] is not None) else None
    if dgr3 is None:
        e, st = 0, "gap"
    elif dgr3 < 0:
        e, st = 0, "fail"
    elif dgr5 is not None and cpi12 is not None and dgr5 * 100.0 > cpi12:
        e, st = 3, "ok"
    else:
        e, st = 1, "warn"
    _d3a, _d5a = dps_by_fy.get(FY - 3), dps_by_fy.get(FY - 5)
    add("股息与分红质量", "div_growth", "股息增速相对通胀", 3, e, st,
        "近 3 年常规股息 CAGR %+.2f%%（%s→%.2f）、近 5 年 %+.2f%%（%s→%.2f）；近 12 月 CPI %.1f%% → %s" % (
            (dgr3 or 0) * 100, ("%.2f" % _d3a) if _d3a is not None else "缺口", norm_dps or 0,
            (dgr5 or 0) * 100, ("%.2f" % _d5a) if _d5a is not None else "缺口", norm_dps or 0,
            cpi12 or 0,
            "近 3 年为负，本项直接 0 分（不看近 5 年）" if (dgr3 is not None and dgr3 < 0)
            else ("近 3 年为正且近 5 年>近 12 月 CPI → 3 分" if e == 3 else "近 3 年为正但近 5 年<CPI → 1 分")),
        "先看近 3 年：近 3 年 CAGR<0：0；近 3 年>0 且近 5 年>近 12 月 CPI：3；近 3 年>0 但近 5 年<近 12 月 CPI：1")

    if vol_1y is None:
        e, st = 0, "gap"
    elif vol_1y > 40.0:
        e, st = 0, "fail"
    elif vol_1y <= 35.0 and (drawdown or 0) >= -30.0:
        e, st = 3, "ok"
    elif (drawdown or 0) < -30.0:
        e, st = 1, "warn"
    else:
        e, st = 2, "warn"
    add("股息与分红质量", "path", "持有路径（波动与回撤）", 3, e, st,
        "近 1 年化波动 %.1f%%（≤35%% 才满分，40%% 以上 0 分）；近 1 年自高点 %.2f（%s）回撤 %.1f%% → %s；回撤只记录已实现事实，不外推" % (
            vol_1y or 0, high_1y or 0, hi_1y[0] if hi_1y else "—", drawdown or 0,
            "回撤 >30% 记 1 分" if (drawdown or 0) < -30 else "未超 30%"),
        "波动 ≤35% 且回撤 ≤30%：3；回撤 >30%：1；波动 >40%：0（网格按该波动放宽）")

    # 维度二 分红可持续性压力测试 15
    if y3_ratio is None:
        e, st = 0, "gap"
    elif y3_ratio <= 0.80:
        e, st = 6, "ok"
    elif y3_ratio <= 1.00:
        e, st = 3, "warn"
    else:
        e, st = 0, "fail"
    add("分红可持续性压力测试", "cover3", "近 3 年分红 / FCF", 6, e, st,
        "FY%d–FY%d 分红合计 %.2f 亿 ÷ FCF 合计 %.2f 亿 = %.1f%%（红线 80%%；唯一 FCF 口径 = 经营现金流净额 − 购建长期资产）" % (
            last3[0], last3[-1], div3 / 1e8, fcf3 / 1e8, (y3_ratio or 0) * 100),
        "≤80%%：6；80%%–100%%：3；>100%%：0（同时触及 0.2-2）")

    if p30cov is not None and p30cov >= 1.0:
        e, st = 5, "ok"
    elif p20cov is not None and p20cov >= 1.0:
        e, st = 3, "warn"
    else:
        e, st = 0, "fail"
    add("分红可持续性压力测试", "pressure", "常规压力（−20%/−30%）", 5, e, st,
        "维持正常化常规股息 ¥%.3f（分红 %.2f 亿）：扣非 −20%% → FCF %.2f − %.2f = %.2f 亿，覆盖 %.2f；−30%% → 覆盖 %.2f" % (
            norm_dps or 0, div_norm / 1e8, fy_fcf / 1e8, 0.20 * fy_ded / 1e8,
            (fy_fcf - 0.20 * fy_ded) / 1e8, p20cov or 0, p30cov or 0),
        "−30% 仍 ≥1：5；−20% ≥1：3；−20% 已 <1：0")

    if c2_cover is not None and c2_cover >= 1.0:
        e, st = 2, "ok"
    else:
        e, st = 0, "fail"
    add("分红可持续性压力测试", "extreme", "极端情景（C2 零售需求）", 2, e, st,
        "品牌中药/OTC 药厂按套餐二 C2（院外零售为主、核心阿胶产品不在集采）：算法一、单档 d=0（无出厂价下调证据）、销量 v=−10%% → 以医药工业收入 %.2f 亿（院外零售敞口代理，偏保守）× 毛利率 %.1f%% × 10%% = 毛利减少 %.2f 亿，税后（税率 %.1f%%）%.2f 亿 → FCF %.2f 亿，覆盖 %.2f；集采品种收入占比 %s，A/B 只作定性" % (
            (ind_rev or 0) / 1e8, (ind_gm or 0) * 100, (c2_loss_pre or 0) / 1e8, fy_a["tax_rate"] * 100,
            (c2_loss or 0) / 1e8, (fy_fcf - (c2_loss or 0)) / 1e8, c2_cover or 0, coll_ratio_disp),
        "情景覆盖 ≥1：2；<1：0")

    if not nodes:
        nodes_ok = False
        e_n, st_n = 0, "gap"
    else:
        nodes_ok = all(n["maintained"] for n in nodes)
        e_n, st_n = (2, "ok") if nodes_ok else (1, "warn")
    add("分红可持续性压力测试", "nodes", "历史节点回溯", 2, e_n, st_n,
        "可用节点 %d 个（近 10 年扣非同比下降的年份，最多取降幅最大 2 个；无下降年份则记 0 个并写明）：%s" % (
            len(nodes), "；".join("FY%d 扣非 %+.1f%%、DPS ¥%.2f、FCF 覆盖 %.2f" % (
                n["fy"], n["ded_yoy"] or 0, n["dps"] or 0, n["cover"] or 0) for n in nodes) or "近 10 年无扣非同比下降年份"),
        "可用节点中无断档/腰斩：2；有降幅但未断档：1；有断档：0；无可用节点：缺口 0")

    # 维度三 现金流与利润含金量 12
    ocf5 = [annual[y]["ocf_ni"] for y in last5 if annual[y].get("ocf_ni") is not None]
    ocf_avg = _mean(ocf5)
    if ocf_avg is None:
        e, st = 0, "gap"
    elif ocf_avg >= 1.0:
        e, st = 4, "ok"
    elif ocf_avg >= 0.8:
        e, st = 2, "warn"
    else:
        e, st = 0, "fail"
    add("现金流与利润含金量", "ocf_ni", "经营现金流 / 净利润", 4, e, st,
        "近 5 年 OCF/归母：%s，均值 %.2f（>1）；OCF/扣非：%s（均值 %.2f）" % (
            "、".join("%.2f" % x for x in ocf5), ocf_avg or 0,
            "、".join("%.2f" % (annual[y]["ocf_ded"] or 0) for y in last5),
            _mean([annual[y]["ocf_ded"] for y in last5]) or 0),
        "近 5 年均值 ≥1：4；0.8–1：2；<0.8：0")

    fcf_pos = all((annual[y].get("fcf") is not None and annual[y]["fcf"] > 0) for y in last5)
    if fcf_pos and y3_ratio is not None and y3_ratio <= 0.80:
        e, st = 4, "ok"
    elif fcf_pos:
        e, st = 2, "warn"
    else:
        e, st = 0, "fail"
    add("现金流与利润含金量", "fcf", "FCF 为正且覆盖分红", 4, e, st,
        "近 5 年 FCF：%s（亿元，%s）；FY%d FCF %.2f 亿 / 分红 %.2f 亿 = 覆盖 %.2f 倍；近 3 年分红/FCF %.1f%%" % (
            "、".join("%.2f" % (annual[y]["fcf"] / 1e8) for y in last5),
            "全部为正" if fcf_pos else "存在负值", FY,
            fy_fcf / 1e8, (fy_div or 0) / 1e8, _div(fy_fcf, fy_div) or 0, (y3_ratio or 0) * 100),
        "近 5 年 FCF 均为正且 3 年分红/FCF ≤80%%：4；为正但覆盖一般：2；出现负值：0")

    capex_ratio = fy_a.get("capex_np")
    if capex_ratio is not None and capex_ratio < 80:
        e, st = 2, "ok"
    elif capex_ratio is not None and capex_ratio < 100:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("现金流与利润含金量", "capex", "资本开支 / 净利润", 2, e, st,
        "FY%d 购建长期资产 %.2f 亿 ÷ 归母 %.2f 亿 = %.1f%%（<80%%）；研发资本化 %.2f 亿已披露、不重复扣减" % (
            FY, (fy_capex or 0) / 1e8, (fy_np or 0) / 1e8, capex_ratio or 0, (fy_a.get("rd_cap") or 0) / 1e8),
        "<80%%：2；80%%–100%%：1；>100%%：0")

    rd_cap_pct = _div(fy_a.get("rd_cap"), fy_a.get("rd")) if fy_a.get("rd") else None
    _rd_tail = ((fy_a.get("rd_exp") or 0) + (fy_a.get("rd_cap") or 0) - (fy_a.get("rd") or 0)) / 1e8
    if fy_a.get("rd_exp") is not None and fy_a.get("rd_total_disclosed") and fy_a.get("rd_cap_disclosed"):
        e, st = 2, "ok"
    else:
        e, st = 0, "gap"
    add("现金流与利润含金量", "rd_disclose", "研发投入披露（品牌中药只披露不评分）", 2, e, st,
        "FY%d 研发总投入 %.2f 亿（年报合计；费用化 %.2f + 资本化 %.2f，尾差 %.2f 亿），资本化率 %.1f%%；研发费用率 %.1f%%、研发总投入 ÷ 经营现金流 %.1f%%（只披露、不设阈值）；近 3 年研发绝对额 %s。按 14.2 品牌中药/中药 OTC 卡，研发费用率与资本化率只披露、不评分、不触发 0.2-8" % (
            FY, (fy_a.get("rd") or 0) / 1e8, (fy_a.get("rd_exp") or 0) / 1e8, (fy_a.get("rd_cap") or 0) / 1e8,
            _rd_tail, (rd_cap_pct or 0) * 100, fy_a.get("rd_ratio") or 0, fy_a.get("rd_ocf") or 0,
            ("%+.1f%%" % ((rd_3y_chg or 0) * 100)) if rd_3y_chg is not None else "缺口"),
        "已完整披露研发总投入/费用化/资本化：2（不评资本化率高低）；缺失：0")

    # 维度四 盈利能力与稳定性 10
    roe5 = [annual[y].get("roe") for y in last5 if annual[y].get("roe") is not None]
    roe_avg = _mean(roe5)
    if roe5 and all(x >= 10 for x in roe5):
        e, st = 3, "ok"
    elif roe_avg is not None and roe_avg >= 10:
        e, st = 2, "warn"
    elif roe_avg is not None and roe_avg >= 8:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("盈利能力与稳定性", "roe", "加权 ROE（近 5 年）", 3, e, st,
        "近 5 年加权 ROE：%s，均值 %.1f%%（%s）；TTM ROE 估算 %.1f%%" % (
            "、".join("%.1f%%" % x for x in roe5), roe_avg or 0,
            "均 ≥10%" if (roe5 and all(x >= 10 for x in roe5)) else "有年份低于 10%",
            ttm.get("roe") or 0),
        "5 年均 ≥10%%：3；均值 ≥10%% 但有年份低于：2；均值 8%%–10%%：1；<8%%：0")

    ded_ratios = [annual[y].get("ded_ratio") for y in last5 if annual[y].get("ded_ratio") is not None]
    below = sum(1 for x in ded_ratios if x < 80)
    _fy80 = bool(fy_a.get("ded_ratio") is not None and fy_a["ded_ratio"] >= 80)
    _all80 = bool(below == 0 and ded_ratios)
    if _fy80 and _all80:
        e, st = 2, "ok"
    elif _fy80 or _all80:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    _low_year = min(last5, key=lambda y_: (annual[y_].get("ded_ratio")
                                           if annual[y_].get("ded_ratio") is not None else 999)) if last5 else FY
    add("盈利能力与稳定性", "ded_share", "扣非净利润 / 净利润", 2, e, st,
        "近 5 年扣非占比：%s；FY%d %.1f%%（非经常性损益 %.2f 亿）；5 年中 %d 年低于 80%%（最低 FY%d %.1f%%；逐项明细见非经常性损益附注）" % (
            "、".join("%.1f%%" % x for x in ded_ratios), FY, fy_a.get("ded_ratio") or 0,
            ((fy_np or 0) - (fy_ded or 0)) / 1e8, below, _low_year,
            annual[_low_year].get("ded_ratio") or 0),
        "FY≥80%% 且 5 年全部 ≥80%%：2；仅满足其一：1；均不满足：0")

    ded5_list = [annual[y]["ded"] for y in last5 if annual[y].get("ded") is not None]
    ded_vol = _div(_std(ded5_list), _mean(ded5_list))
    if ded_vol is None:
        e, st = 0, "gap"
    elif ded_vol <= 0.30:
        e, st = 2, "ok"
    else:
        e, st = 0, "fail"
    add("盈利能力与稳定性", "stability", "盈利波动系数", 2, e, st,
        "近 5 年扣非归母标准差 %.2f 亿 ÷ 均值 %.2f 亿 = %.2f（≤0.3 非强周期；区间最低 FY%d %.2f 亿）" % (
            (_std(ded5_list) or 0) / 1e8, (_mean(ded5_list) or 0) / 1e8, ded_vol or 0,
            min(last5, key=lambda y_: (annual[y_].get("ded")
                                       if annual[y_].get("ded") is not None else 1e18)) if last5 else FY,
            min((annual[y_].get("ded") if annual[y_].get("ded") is not None else 0) for y_ in last5) / 1e8 if last5 else 0),
        "≤0.3：2；>0.3：0（强周期属性）")

    gm5 = [annual[y].get("gross_margin") for y in last5 if annual[y].get("gross_margin") is not None]
    dm5 = [annual[y].get("ded_margin") for y in last5 if annual[y].get("ded_margin") is not None]
    gm_stable = bool(gm5 and (max(gm5) - min(gm5) <= 8.0))
    _prev_dm = annual[FY - 1].get("ded_margin") if FY - 1 in annual else None
    _dm_ref = _prev_dm if _prev_dm is not None else _mean(dm5)
    _dm_ok = bool(fy_a.get("ded_margin") is not None and _dm_ref is not None and fy_a["ded_margin"] >= _dm_ref)
    e, st = (1, "ok") if (gm_stable and _dm_ok) else (0, "warn")
    add("盈利能力与稳定性", "margin", "毛利率 / 扣非净利率稳定", 1, e, st,
        "近 5 年毛利率 %s（波动 %.1fpp，%s）；扣非净利率 %s（FY%d %.1f%%，较%s %+.1fpp，%s）→ 毛利率波动 ≤8pp=%s、扣非净利率未恶化=%s" % (
            "、".join("%.1f%%" % x for x in gm5), (max(gm5) - min(gm5)) if gm5 else 0,
            "≤8pp" if gm_stable else ">8pp",
            "、".join("%.1f%%" % x for x in dm5), FY, fy_a.get("ded_margin") or 0,
            ("上年 %.1f%%" % _prev_dm) if _prev_dm is not None else "5 年均值",
            ((fy_a.get("ded_margin") or 0) - (_dm_ref or 0)),
            "未恶化" if _dm_ok else "恶化",
            "是" if gm_stable else "否", "是" if _dm_ok else "否"),
        "毛利率波动 ≤8pp 且扣非净利率未恶化（不低于上年）：1；否则 0")

    se5 = [(y, annual[y].get("sale_exp_ratio")) for y in last5 if annual[y].get("sale_exp_ratio") is not None]
    se_up = len(se5) >= 2 and se5[-1][1] > se5[-2][1] + 0.5
    # 4.6：取不到同渠道结构可比公司中位数时本项不判定，只作定性描述（保守 0 分，缺口列示）
    e, st = 0, "gap"
    add("盈利能力与稳定性", "sale_exp", "销售费用率（同渠道中位数缺口·不判定）", 2, e, st,
        "近 5 年销售费用率：%s；FY%d %.1f%% 较上年 %+.1fpp（自身趋势%s）；同渠道 OTC 可比公司中位数未取得 → 按 4.6 本项不判定，保守记 0 分并列缺口" % (
            "、".join("%.1f%%" % x for _, x in se5), FY, fy_a.get("sale_exp_ratio") or 0,
            ((fy_a.get("sale_exp_ratio") or 0) - (annual[FY - 1].get("sale_exp_ratio") or 0)) if FY - 1 in annual else 0,
            "逆势上升" if se_up else "未逆势上升"),
        "与同渠道可比公司中位数对比后判定；取不到可比数据：不判定、只作定性描述")

    # 维度五 成长性 6
    _growth_for_score = fy_ded_endog_growth if ma_dominates else ded_cagr3
    if _growth_for_score is not None and _growth_for_score >= 0:
        e, st = 2, "ok"
    else:
        e, st = 0, "fail"
    _ma_note = ""
    if ma_dominates:
        _ma_share_txt = ("占营收增量 %.0f%%" % (ma_rev_share_of_growth * 100)) if ma_rev_share_of_growth is not None else ("营收同比 %+.1f%%、并表收入贡献 %.2f 亿" % (
            ((ma_rev_delta or 0) / (annual[FY - 1]["rev"] or 1)) * 100, (ma_rev_contrib_est or 0) / 1e8))
        _ma_note = ("；并购并表%s（%d 个月并表增量、收入约 %.2f 亿），按规则剔除并表增量：FY%d 内生扣非约 %.2f 亿、内生同比 %+.1f%%，近 3 年内生 CAGR %+.1f%% → 以内生增速判分：%s" % (
            _ma_share_txt, int(ma_contrib_months), (ma_rev_contrib_est or 0) / 1e8, FY, fy_ded_endog / 1e8,
            (fy_ded_endog_growth or 0) * 100, (ded_cagr3_endog or 0) * 100,
            "内生同比为负，0 分（不以近 3 年内生 CAGR 替代）" if (fy_ded_endog_growth or 0) < 0 else "为正"))
    _mg_e = e
    add("成长性", "main_growth", "主业增长（扣非 CAGR）", 2, e, st,
        "近 3 年扣非 CAGR %+.1f%%（%s→%.2f 亿）、近 5 年 %+.1f%%（%s→%.2f 亿）；FY%d 营收 %+.1f%%、扣非 %+.1f%%；最新报告期 TTM 营收 %+.1f%%、扣非 %+.1f%%%s；>8%% 仍只 2 分" % (
            (ded_cagr3 or 0) * 100,
            ("%.2f" % (annual[FY - 3]["ded"] / 1e8)) if FY - 3 in annual and annual[FY - 3].get("ded") is not None else "缺口",
            (fy_ded or 0) / 1e8, (ded_cagr5 or 0) * 100,
            ("%.2f" % (annual[FY - 5]["ded"] / 1e8)) if FY - 5 in annual and annual[FY - 5].get("ded") is not None else "缺口",
            (fy_ded or 0) / 1e8, FY,
            (fy_rev / annual[FY - 1]["rev"] - 1) * 100, (fy_ded / annual[FY - 1]["ded"] - 1) * 100,
            ttm.get("rev_yoy") or 0, ttm.get("ded_yoy") or 0, _ma_note),
        "扣非 CAGR 0%%–8%% 或以上：2；为负：0（高增长不加分）；并购并表贡献 >50%% 的年份先剔除并表增量，按内生扣非增速判分")

    dgr_cmp = dgr5
    ded_for_cmp = (fy_ded_endog_growth if (ma_dominates and fy_ded_endog_growth is not None) else ded_cagr5)
    ded_for_cmp = ded_for_cmp if ded_for_cmp is not None else 0
    cond1 = bool(dgr_cmp is not None and ded_for_cmp is not None and dgr_cmp >= 0.5 * ded_for_cmp)
    cond2 = payout_ded is not None and META["payout_lo"] * 100 <= payout_ded <= META["payout_hi"] * 100
    if cond1 and cond2:
        e, st = 2, "ok"
    elif cond1 or cond2:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("成长性", "div_follow", "分红跟上主业", 2, e, st,
        "近 5 年常规股息 CAGR %+.1f%% vs %s %+.1f%%（%s：%s）；派息率 %.1f%% 在 40%%–70%% 区间内：%s" % (
            (dgr5 or 0) * 100, ("FY%d 内生扣非同比" % FY) if ma_dominates else "扣非 CAGR",
            ded_for_cmp * 100,
            ("要求股息 ≥ 主业 50%% = %+.1f%%" % (0.5 * ded_for_cmp * 100)),
            "满足" if cond1 else "不满足", payout_ded or 0,
            "是" if cond2 else ("否（低于 %.0f%%）" % (META["payout_lo"] * 100) if (payout_ded or 0) < META["payout_lo"] * 100
                               else ("否（高于 %.0f%%）" % (META["payout_hi"] * 100)))),
        "两项都满足：2；只满足一项：1；都不满足：0；主业增速用内生扣非增速")

    if n_trig_55 == 0:
        e, st = 2, "ok"
    elif n_trig_55 == 1:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("成长性", "deterioration", "增长恶化筛查", 2, e, st,
        "5.5 决策表触发 %d 项（详见检查项）；0 项 = 2 分、1 项 = 1 分、2 项 = 0 分并降一档、≥3 项一票否决" % n_trig_55,
        "0 项：2；1 项：1；2 项：0 且降一档；≥3 项：剔除")

    # 维度六 财务安全与排雷 12
    if gw_ratio_used is None:
        e, st = 0, "gap"
    elif gw_ratio_used < 10:
        e, st = 2, "ok"
    elif gw_ratio_used < 30:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    _gw_fy_r = fy_a.get("gw_ratio")
    _gw_q_r = gw_ratio_now
    _gw_fy_s = ("%.2f%%" % _gw_fy_r) if _gw_fy_r is not None else "缺口"
    _gw_q_s = ("%.2f%%" % _gw_q_r) if _gw_q_r is not None else "缺口"
    _gw_pick = ("FY%d 年报" % FY) if (_gw_fy_r is not None and (_gw_q_r is None or _gw_fy_r >= _gw_q_r)) else ("最新报告期 %s" % Q)
    _gw_src_note = ""
    if _ma_info and _ma_info.get("goodwill_yi"):
        _gw_src_note = "；并表商誉 %.2f 亿元由%s并表形成" % (_ma_info.get("goodwill_yi") or 0, _ma_info.get("target") or "标的")
    add("财务安全与排雷", "goodwill", "商誉 / 归母净资产", 2, e, st,
        "商誉 %.2f 亿；FY%d 占归母净资产 %s（%.2f/%.2f 亿）、最新报告期 %s 为 %s（%.2f/%.2f 亿）；取较高者 %.2f%%（%s）%s；10%%–30%% 只列示不扣降档；>30%%：维度六不得满分 + 档位降一档、不剔除" % (
            gw_cur / 1e8, FY, _gw_fy_s, (fy_a.get("gw") or 0) / 1e8, (fy_a.get("eq") or 0) / 1e8,
            Q, _gw_q_s, gw_cur / 1e8, eq_cur / 1e8 if eq_cur else 0,
            gw_ratio_used or 0, _gw_pick, _gw_src_note),
        "<10%%：2；10%%–30%%：1；>30%%：0 且降一档（规则要求不得满分，本面板取更保守的 0 分；>50%% 封顶）；非药店/商业不因此剔除")

    if pledge_ratio is None:
        e, st = 0, "gap"
    elif pledge_ratio <= 50:
        e, st = 2, "ok"
    else:
        e, st = 0, "fail"
    add("财务安全与排雷", "pledge", "大股东质押率", 2, e, st,
        "控股股东持股 %s、质押率 %s；近 24 个月质押/平仓公告 %d 条（已排除解除质押）；平仓线缓冲未披露" % (
            ("%.2f%%" % _ctrl_share) if _ctrl_share is not None else "缺口",
            ("%.1f%%" % pledge_ratio) if pledge_ratio is not None else "缺口", len(pledge_hits)),
        "<50%% 且无平仓风险证据：2；>50%%：0；质押率缺口：0（平仓线缓冲未披露不单独扣分，列入信息缺口）")

    gov_ok = audit_ok and not penalty_hits and not inquiry_hits and late_report_n == 0
    if audit_nonstd or _major_risk_hits:
        e, st = 0, "fail"
    elif gov_ok:
        e, st = 2, "ok"
    else:
        e, st = 1, "warn"
    add("财务安全与排雷", "governance", "审计 / 财报延迟 / 治理", 2, e, st,
        "审计意见：%s；近 5 年财报延迟 %d 次（%s）；近 12 个月监管处罚/问询 %d/%d 条；近 36 个月减持公告 %d 条、增持 %d 条（标题口径，未取得逐笔股数，按规则只作定性提示）" % (
            "；".join(audit_txt), late_report_n, late_report_txt,
            len(penalty_hits), len(inquiry_hits), reduce_n, inc_n),
        "近 3 年标准无保留、无财报延迟、无处罚/问询：2；数据缺口或有问询/延迟：1；非标或处罚：0")

    if avg_amt_yi is None:
        e, st = 0, "gap"
    elif avg_amt_yi >= 0.5:
        e, st = 2, "ok"
    elif avg_amt_yi >= 0.3:
        e, st = 1, "warn"
    else:
        e, st = 0, "fail"
    add("财务安全与排雷", "liquidity", "日均成交额（近 3 个月）", 2, e, st,
        "近 60 个交易日日均成交额 %.2f 亿元（%s）；最新交易日 %.2f 亿元" % (
            avg_amt_yi or 0, ">5000 万，加分" if (avg_amt_yi or 0) > 0.5 else ("3000–5000 万" if (avg_amt_yi or 0) > 0.3 else "<3000 万"),
            (q.get("amount_wan") or 0) / 1e4),
        ">5000 万：2；3000–5000 万：1；<3000 万：0（计划≤10 万时门槛放宽至 1500 万，按 6.11 处理）")

    other_rec_r = fy_a.get("other_rec_ratio") or 0
    other_ok = (not double_high) and other_rec_r <= 10
    if guar_ratio is None:
        # 年报只披露总额、无法拆分内外 → 按无法判定：不否决，但本项不得满分
        e, st = (1, "warn") if other_ok else (0, "fail")
    else:
        cont_ok = guar_ratio <= 30 and other_ok
        e, st = (2, "ok") if cont_ok else (0, "fail")
    _dh_txt = ("三条同时成立" if double_high else
               ("前两条成立、第三条缺口/未成立（需复核）" if double_high_review else "未同时成立"))
    add("财务安全与排雷", "contingency", "或有事项 / 资金占用", 2, e, st,
        "对外担保（并表外）%s；担保总额 %s（占净资产 %s）；其他应收款 %.2f 亿 / 流动资产 %.1f%%（≤10%%）；存贷双高%s（不受限现金 %.1f%%、有息负债 %.1f%%）" % (
            ("%.2f 亿元" % guar_out) if guar_out is not None else "缺口（无法拆分内外）",
            ("%.2f 亿元" % guar_total) if guar_total is not None else "缺口",
            ("%.2f%%" % guar_total_ratio) if guar_total_ratio is not None else "缺口",
            fy_a["other_rec"] / 1e8, other_rec_r, _dh_txt, cash_ta or 0, int_ta or 0),
        "对外担保 ≤30%%、无存贷双高、其他应收 ≤10%%：2；担保无法拆分/任一项触发：不得满分")

    if not comp_ok:
        e_cp, st_cp = 0, "fail"
    elif comp_minor:
        e_cp, st_cp = 1, "warn"
    else:
        e_cp, st_cp = 2, "ok"
    add("财务安全与排雷", "compliance", "合规与质量", 2, e_cp, st_cp,
        "近 12 个月否决级风险（立案/贿赂/暂停挂网/收回GMP/全国范围召回/严重失信）%d 条；其他处罚/警示/召回/失信 %d 条（仅扣分）；近 5 年质量/召回 %d 条（已排除制度类）；问询 %d 条；医保信用评价/招采失信名单未直接查询（缺口）；集采：%s（非处罚）" % (
            len(_major_risk_hits), len(_minor_risk_hits), len(recall_60), len(inquiry_hits), _coll_txt),
        "无任何风险：2；仅地方罚单/警示函/非重大召回：1；立案/重大质量处罚/严重失信：0 并按 0.2-10 处理")

    # 维度七 行业地位与护城河 5
    # 行业排名：同业市值排名（A 股中药/OTC 可比公司口径）
    _mk_self = q.get("mktcap_total_yi") or 0
    _peers_cmp = [p for p in (data.get("peers") or []) if p.get("name") != META["name"] and p.get("mktcap_total_yi")]
    _rank = 1 + sum(1 for p in _peers_cmp if p["mktcap_total_yi"] > _mk_self)
    _peer_n = len(_peers_cmp) + 1
    if _peer_n < 5:
        e, st = 0, "gap"
    else:
        e, st = (2, "ok") if _rank <= 3 else (1, "warn")
    add("行业地位与护城河", "rank", "行业位置", 2, e, st,
        "总市值 %.1f 亿，A 股中药/OTC 同业样本 %d 家中排第 %d（%s TOP3）；细分龙头：阿胶品类（阿胶块、复方阿胶浆、桃花姬阿胶糕，市占率领先）；同业市值：%s" % (
            _mk_self, _peer_n, _rank, "属" if _rank <= 3 else "非",
            "、".join("%s %.0f 亿" % (p["name"], p["mktcap_total_yi"]) for p in _peers_cmp[:4])),
        "同业市值 TOP3：2；细分品类龙头但整体非 TOP3：1；均非：0；同业样本<5 家：缺口 0")

    add("行业地位与护城河", "moat", "护城河（品牌 / 独家 / 渠道）", 2, 2, "ok",
        "「东阿」品牌为阿胶品类龙头：东阿阿胶块（滋补国宝级品种，OTC/滋补品双属性）、复方阿胶浆（气血两虚用药，知名中成药）、桃花姬阿胶糕（食品化滋补）等；渠道覆盖零售药店+电商+商超，OTC/滋补属性为主；华润系控股（控股股东华润东阿阿胶 23.50% + 一致行动人华润医药投资 10.19%，实际控制人中国华润有限公司），渠道与治理背书；核心品牌集中于阿胶品类与成熟中成药",
        "品牌/独家品种/渠道心智清晰：2；仅管线无现金流：0")

    # ROIC（税后经营利润 ÷ 投入资本），近 5 年逐年计算
    roic5 = []
    for y_ in last5:
        a_ = annual.get(y_)
        if not a_:
            continue
        _ie_y = incv(y_, "FE_INTEREST_EXPENSE")
        if _ie_y is None:
            _ie_y = incv(y_, "FINANCE_EXPENSE") or 0
        _ebit = (incv(y_, "TOTAL_PROFIT") or 0) + _ie_y
        _nopat = _ebit * (1.0 - a_["tax_rate"])
        _ic = a_["int_all"] + (a_["eq"] or 0) - (a_["cash"] or 0)
        if _ic and _ic > 0:
            roic5.append((y_, _nopat / _ic * 100.0))
    roic = roic5[-1][1] if roic5 else None
    _roic_all10 = bool(roic5 and all(v >= 10.0 for _, v in roic5))
    _roic_down = bool(len(roic5) >= 3 and all(roic5[i][1] < roic5[i - 1][1] for i in range(1, len(roic5))))
    e, st = (1, "ok") if (_roic_all10 and not _roic_down) else (0, "warn")
    add("行业地位与护城河", "return_anchor", "ROIC（回报锚，近 5 年）", 1, e, st,
        "近 5 年 ROIC 估算（EBIT×(1−实际税率) ÷（有息负债+归母权益−货币资金）；口径按第十三章第 5 节）：%s；FY%d %.1f%%（%s%s）" % (
            "、".join("FY%d %.1f%%" % (y_, v) for y_, v in roic5), FY, roic or 0,
            "近 5 年均 ≥10%" if _roic_all10 else "有年份 <10%",
            "；但逐年下降" if _roic_down else ""),
        "近 5 年均 ≥10%% 且未逐年下滑：1；任一年 <10%% 或持续下滑：0")

    # 维度八 政策与消息 6（买点分）
    # 利空是否已反映
    if buy_price is not None and price <= buy_price and (pe_pct5 is not None and pe_pct5 < 0.2):
        e_np, st_np = 3, "ok"
        rt_np = "扣非 PE %.1f 处近 5 年 %.0f%% 分位、现价低于可建仓价；集采收入占比 %s（核心 OTC 不在集采）；自高点 %.2f（%s）回撤 %.1f%%；最新 TTM 营收 %+.1f%%、扣非 %+.1f%%" % (
            cur_pe or 0, (pe_pct5 or 0) * 100, coll_ratio_disp, high_1y or 0,
            hi_1y[0] if hi_1y else "—", -(drawdown or 0), ttm.get("rev_yoy") or 0, ttm.get("ded_yoy") or 0)
    elif price <= (buy_price or 0) or (pe_pct5 or 1) < 0.2:
        e_np, st_np = 2, "warn"
        rt_np = "估值分位 %.0f%%、现价%s可建仓价；集采收入占比 %s；利空是否充分反映需结合集采/医保政策与需求趋势判断" % (
            (pe_pct5 or 0) * 100, "低于" if price <= (buy_price or 0) else "高于", coll_ratio_disp)
    else:
        e_np, st_np = 1, "warn"
        rt_np = "估值分位 %.0f%%、现价高于可建仓价；利空尚未充分反映" % ((pe_pct5 or 0) * 100)
    add("政策与消息", "news_priced", "利空是否已反映在价格里", 3, e_np, st_np, rt_np,
        "估值低位 + 现价低于可建仓价 + 回撤充分：3；满足其一：2；均不满足：1")

    if bond_latest and bond_3m:
        bd = y10 - float(bond_3m["y10"])
        if bd < -0.05:
            e, st = 2, "ok"
            rt = "10Y 国债 %.2f%%（%s）较 3 个月前 %.2f%% 下行 %.0fbp（利率下行/宽松）" % (
                y10, bond_latest["d"], float(bond_3m["y10"]), -bd * 100)
        elif bd <= 0.05:
            e, st = 1, "warn"
            rt = "10Y 国债 %.2f%%（%s）较 3 个月前 %.2f%% 基本横盘（%+.0fbp）" % (
                y10, bond_latest["d"], float(bond_3m["y10"]), bd * 100)
        else:
            e, st = 0, "fail"
            rt = "10Y 国债 %.2f%%（%s）较 3 个月前 %.2f%% 上行 %.0fbp" % (
                y10, bond_latest["d"], float(bond_3m["y10"]), bd * 100)
    else:
        e, st, rt = 0, "gap", "国债数据缺口"
    add("政策与消息", "rate_pos", "利率位置", 2, e, st, rt,
        "10Y 国债下行 >5bp：2；横盘：1；上行 >5bp：0")

    _ps_e, _ps_st = (1, "ok") if c2_cover is not None else (0, "gap")
    _coll_short = ((coll.get("product") or "集采品种").split("（")[0] or "集采品种") if coll else "集采品种"
    _coll_batch = (coll.get("batch") or "批次未披露") if coll else "未披露"
    add("政策与消息", "policy_stress", "政策进入了压力测试", 1, _ps_e, _ps_st,
        "第二章已覆盖：院外零售终端销量 −10%% 情景（算法一、单档、以医药工业整体为敞口代理，%s）；%s；核心阿胶产品不在集采" % (
            ("覆盖 %.2f" % c2_cover) if c2_cover is not None else "数据缺口未算倍数", _coll_txt),
        "政策进入压力测试并有覆盖倍数/定性：1；数据缺口或仅新闻复述：0")

    # 维度九 估值与买入时机 14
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

    # ---------------- 9) 降档台账（只结算基本面事实；不展示计划金额）
    base_plan = 0
    for th, amt in PLAN_TIERS:
        if quality >= th:
            base_plan = amt
            break
    downgrades = []
    gw_cap5 = bool(gw_ratio_used is not None and gw_ratio_used > 50.0)
    if gw_ratio_used is not None and gw_ratio_used > 30.0 and not gw_cap5:
        downgrades.append({"src": "商誉/净资产 %.1f%% >30%%（非药店/商业：维度六不得满分 + 降一档）" % gw_ratio_used,
                           "n": 1, "cat": "goodwill"})
    if 3 <= cont_years < 5:
        downgrades.append({"src": "连续分红仅 %d 年（满 3 年不足 5 年，样本短）→ 降一档" % cont_years,
                           "n": 1, "cat": "short_streak"})
    # 6.11 流动性：计划金额 ≤10 万门槛放宽至 1500 万，>10 万为 3000 万
    liq_thresh_yi = 0.15 if base_plan <= 10 else 0.30
    if avg_amt_yi is not None and avg_amt_yi < liq_thresh_yi:
        downgrades.append({"src": "近 3 个月日均成交额 %.2f 亿 < %.0f 万门槛 → 降一档" % (
            avg_amt_yi, liq_thresh_yi * 1e4), "n": 1, "cat": "liquidity"})
    if n_trig_55 == 2:
        downgrades.append({"src": "5.5 增长恶化触发 2 项 → 降一档", "n": 1, "cat": "growth55"})
    if overheat_rich:
        downgrades.append({"src": "5.7 估值过热（CAGR>15%%、PEG>2、可持续股息率≥4%%）→ 降一档",
                           "n": 1, "cat": "overheat"})
    # 同一事实只降一次
    _seen_cat = set()
    downgrades_u = []
    for x in downgrades:
        if x.get("cat") in _seen_cat:
            continue
        _seen_cat.add(x.get("cat"))
        downgrades_u.append(x)
    downgrades = downgrades_u
    n_down = sum(x["n"] for x in downgrades)
    total_down = min(n_down, 2)
    over_downgrade = bool(n_down >= 3)  # 第三条独立基本面事实 → 直接剔除（不把金额降到零）

    # 计划金额（内部只用于档数推断，不进入快照展示）
    plan = base_plan
    if gw_cap5:
        plan = min(plan, 5)  # 商誉/净资产 >50%：直接封在 5 万上限，替代“>30% 降一档”
    for _ in range(total_down):
        if plan in PLAN_STEPS:
            idx = PLAN_STEPS.index(plan)
            plan = PLAN_STEPS[min(idx + 1, len(PLAN_STEPS) - 1)]
        else:
            plan = 0
    if over_downgrade:
        plan = 0

    # 9.9 估值位置调整：现价在可建仓价 0.8–1.0 倍之间 → 计划金额降一档（只表示先少买，不进降档台账）
    valuation_drop = bool(buy_price is not None and price <= buy_price and price > buy_price * 0.8)
    if valuation_drop and plan > 0:
        idx_p = PLAN_STEPS.index(plan) if plan in PLAN_STEPS else len(PLAN_STEPS) - 1
        plan = PLAN_STEPS[min(idx_p + 1, len(PLAN_STEPS) - 1)]
    # 6.11 流动性门槛按最终计划金额结算：>10 万要求 3000 万；≤10 万放宽至 1500 万；
    # 降到 5 万及以下仍低于 1500 万 → 不建仓（同一流动性事实已在台账计一次，不新增格数）
    liquidity_blocked = False
    if (not terminated) and buy_price is not None and plan > 0 and avg_amt_yi is not None:
        while plan > 0:
            _liq_th = 0.15 if plan <= 10 else 0.30
            if avg_amt_yi >= _liq_th:
                break
            if plan <= 5:
                plan = 0
                liquidity_blocked = True
                break
            if plan in PLAN_STEPS:
                plan = PLAN_STEPS[min(PLAN_STEPS.index(plan) + 1, len(PLAN_STEPS) - 1)]
            else:
                plan = 0
                liquidity_blocked = True
    # 闸门：可持续股息率 <3% / 质量 <48 / 一票否决 / 三档降档 / 分红-FCF 连续 2 年 >100%（9.0 第 4 项：不建仓）
    gate_yield = bool(sustain_yield is not None and sustain_yield < 3.0)
    _growth_gate_src = (fy_ded_endog_growth if (ma_dominates and fy_ded_endog_growth is not None) else ded_cagr3)
    gate_growth = bool(_growth_gate_src is not None and _growth_gate_src > 0.20
                       and ((sustain_yield is not None and sustain_yield < 4.0)
                            or (payout_ded is not None and payout_ded < META["payout_lo"] * 100)))
    div_over2_block = bool(div_fcf_over2)
    if terminated or gate_yield or gate_growth or quality < 48 or buy_price is None or over_downgrade or div_over2_block:
        plan = 0

    # 第一笔就低于挂单下沿 → 整只不建仓（不是减少档位）
    first_below_lb = False
    step = (vol_1y / math.sqrt(12.0) / 100.0) if vol_1y else 0.06
    if (not terminated) and buy_price is not None and lower_bound is not None:
        _base = price if price <= buy_price else buy_price
        if _base < lower_bound:
            first_below_lb = True
            plan = 0
    tr_n_nominal = 0
    if plan > 0:
        tr_n_nominal = 4 if plan <= 5 else (5 if plan <= 10 else 6)

    # 分批（档距 = 近 1 年波动 ÷ √12；现价 ≤ 可建仓价时第一档用现价，往下挂；低于挂单下沿的档取消）
    tranches = []
    if plan > 0 and buy_price is not None:
        n_tr = tr_n_nominal
        wts = list(range(1, n_tr + 1))
        base = price if price <= buy_price else buy_price
        for i, w in enumerate(wts):
            px = base * ((1.0 - step) ** i)
            if i > 0 and lower_bound is not None and px < lower_bound:
                continue
            tranches.append({"i": i + 1, "w": w, "px": _r(px, 2),
                             "note": "现价" if (i == 0 and price <= buy_price) else ("可建仓价" if i == 0 else "−%.1f%%" % (step * 100))})
    tr_n = len(tranches)

    # 结论档位
    if terminated:
        tier = ("不进入收息池（0.1 适用范围）" if app_fail else
                ("一票否决 · 不适合收息" if veto_hits else "终止分析 · 不适合收息"))
        tone = "out"
    elif gate_yield:
        tier = "仅打分 · 不建仓（可持续股息率 <3%）"
        tone = "out"
    elif gate_growth:
        tier = "仅打分 · 不建仓（成长股：扣非增速>20% 且 股息率<4% 或 派息率低于下限）"
        tone = "out"
    elif quality < 48:
        tier = "质量分不足 · 不建仓"
        tone = "out"
    elif over_downgrade:
        tier = "剔除（独立降档事实 ≥3 项）"
        tone = "out"
    elif first_below_lb:
        tier = "不建仓（第一笔已低于挂单下沿）"
        tone = "out"
    elif buy_price is None:
        tier = "无有效模型 · 不建仓"
        tone = "out"
    elif liquidity_blocked:
        tier = "不建仓（流动性降至 5 万仍低于 1500 万）"
        tone = "out"
    elif div_over2_block:
        tier = "不建仓（分红/FCF 连续 2 年 >100%）"
        tone = "out"
    elif plan <= 0:
        tier = "降档至不建仓"
        tone = "out"
    elif low_val_trap:
        tier = "观察 · 低估值陷阱警报（不可仅因低估值买入）"
        tone = "watch"
    elif price <= buy_price * 0.8:
        tier = "可建仓 · 现价低于可建仓价 0.8 倍"
        tone = "buy"
    elif price <= buy_price:
        tier = "可建仓 · 现价低于可建仓价"
        tone = "buy"
    elif price <= buy_price * 1.15:
        tier = "观察 · 接近可建仓价"
        tone = "watch"
    else:
        tier = "好公司等价格"
        tone = "watch"

    if terminated:
        tier_txt = "%s → 按规则一票否决：不打分、不出可建仓价。" % term_reason
        quality_out = None
        buy_out = None
    else:
        quality_out = quality
        buy_out = buy_score_sum
        if buy_price is None:
            first = "无有效模型，不出可建仓价"
        elif price <= buy_price:
            first = "现价 %.2f ≤ 可建仓价 %.2f（%.0f%%），第一笔按现价" % (price, buy_price, price / buy_price * 100)
        else:
            first = "现价 %.2f > 可建仓价 %.2f（高于 %.1f%%），第一笔挂可建仓价" % (price, buy_price, (price / buy_price - 1) * 100)
        tier_txt = ("现价 %.2f 元，可建仓价 %s 元（%s）。%s；质量分 %d/%d、买点分 %d/%d。"
                    "分批名义 %d 档（1:%s，档距 %.1f%%），低于挂单下沿 %s 元的档已取消，实际 %d 档。" % (
                        price, ("%.2f" % buy_price) if buy_price is not None else "—", buy_src or "—",
                        first, quality_out, quality_max, buy_out, buy_max,
                        tr_n_nominal, ":".join(str(i) for i in range(2, tr_n_nominal + 1)) if tr_n_nominal > 1 else "—",
                        step * 100, ("%.2f" % lower_bound) if lower_bound is not None else "—", tr_n))
        if over_downgrade:
            tier_txt += " 独立降档事实 %d 项（≥3）→ 按 10.1 直接剔除。" % n_down
        if first_below_lb:
            tier_txt += " 第一笔（现价/可建仓价）已低于挂单下沿，按 9.1 整只不建仓。"
        if liquidity_blocked:
            tier_txt += " 日均成交额不足：计划金额降至 5 万仍低于 1500 万门槛，按 6.11 不建仓。"
        if low_val_trap:
            tier_txt += " 触发 5.7 低估值陷阱警报：不可仅因低估值买入，需结合需求与市占率判断。"

    warnings = []
    if double_high_review:
        warnings.append("存贷双高前两条（货币资金/总资产、有息负债/总资产 >20%%）同时成立，但第三条利率异常为缺口或未成立：按规则标记需复核、不否决，请核对存款结构与利率水平。")
    if norm_short_warn:
        warnings.append(norm_short_warn + "（9.0 第 2 项：不得把冲击年放回样本）。")
    if dps_est:
        warnings.append("FY%d 年报已出但年度分红方案尚未录入（仅有中期/前三季度），正常化 DPS 暂沿用 FY%d 常规 DPS ¥%.3f 估算；年度方案录入后自动切换。" % (
            FY, div_fy_used, base_dps))
    if static_pending:
        warnings.append("年度静态常量未覆盖 FY%d：%s；已按缺口/保守口径处理，年报披露后请更新 fetch.STATIC_DISCLOSURES。" % (
            FY, "；".join(x["source"] for x in static_pending)))
    if gate_growth:
        warnings.append("成长股筛查（5.6）：扣非增速 %.1f%% >20%%，且 可持续股息率 %.2f%% <4%% 或 扣非派息率 %.1f%% 低于区间下限 40%% → 视为成长股，仅打分、不建仓。" % (
            (_growth_gate_src or 0) * 100, sustain_yield or 0, payout_ded or 0))
    if vol_1y is not None and vol_1y > 35:
        warnings.append("近 1 年化波动 %.1f%%（>35%%）：按 1.6/9.1 放宽网格档距至 %.1f%%；回撤 %.1f%% 只记录已实现事实，不外推。" % (
            vol_1y, step * 100, drawdown or 0))
    if vol_1y is not None and vol_1y > 40:
        warnings.append("近 1 年化波动 %.1f%% >40%%：1.6 持有路径 0 分，更适合波段。" % vol_1y)
    if cont_years and cont_years < 10:
        warnings.append("连续分红 %d 年（不足 10 年，样本偏短，按每满 3 年折算该子项）" % cont_years)
    # 下一财年已实施中期/前三季度分红与上财年同期比较
    dps_next_int = sum(c["dps"] for c in div_comps if c["fy"] == FY + 1 and c.get("interim"))
    dps_cur_int = sum(c["dps"] for c in div_comps if c["fy"] == FY and c.get("interim"))
    if dps_next_int and dps_cur_int and dps_next_int < dps_cur_int:
        warnings.append("FY%d 中期/前三季度分红 ¥%.2f 较 FY%d 同期 ¥%.2f 下降 %.1f%%：若年报末期同步下调，FY%d 常规 DPS 可能低于 ¥%.2f，可持续股息率、DCF 与可建仓价将随之下修（动态更新）。" % (
            FY + 1, dps_next_int, FY, dps_cur_int, (1 - dps_next_int / dps_cur_int) * 100, FY + 1, norm_dps or 0))
    if payout_ded is not None and payout_ded > META["payout_hi"] * 100:
        warnings.append("FY%d 派息率（扣非）%.1f%% 高于品牌中药/OTC 区间上限 70%%（超 %.1fpp）：分红对盈利的覆盖偏紧。" % (
            FY, payout_ded, payout_ded - 70))
    if fy_fcf is not None and fy_div and fy_fcf < fy_div:
        warnings.append("FY%d 经营现金流 %.2f 亿、FCF %.2f 亿，低于当年现金分红 %.2f 亿（覆盖 %.2f 倍）：当年分红超过自由现金流，需结合并购现金支出（%.2f 亿）与存量类现金（货币资金+大额存单+理财约 %.2f 亿）判断；若持续，分红可持续性承压。" % (
            FY, (fy_ocf or 0) / 1e8, fy_fcf / 1e8, fy_div / 1e8, fy_fcf / fy_div if fy_div else 0,
            (fy_a.get("ma_cash") or 0) / 1e8, (cash_like or 0) / 1e8))
    if reduce_n and inc_n == 0 and payout_ded is not None and payout_ded > META["payout_hi"] * 100:
        warnings.append("近 36 个月减持公告 %d 条、增持 0 条，FY%d 派息率（扣非）%.1f%% 偏高：高分红配合减持需警惕（股东回报文化定性提示，不占主分）。" % (
            reduce_n, FY, payout_ded))
    _cc_vals = (fetch.STATIC_DISCLOSURES.get("customer_concentration", {}).get("values") or {})
    if _cc_vals.get(FY) and (_cc_vals[FY].get("top5_pct") or 0) >= 40.0:
        _cc_prev = _cc_vals.get(FY - 1, {}).get("top5_pct")
        warnings.append("FY%d 前五名客户占比 %.2f%%%s：客户集中度明显偏高（第一大客户 %.2f%%、关联方销售 %.2f%%，年报按匿名序号列示）；只作定性提示、不评分，后续需跟踪。" % (
            FY, _cc_vals[FY]["top5_pct"], ("（FY%d 为 %.2f%%）" % (FY - 1, _cc_prev)) if _cc_prev is not None else "",
            _cc_vals[FY].get("top1_pct") or 0, _cc_vals[FY].get("related_pct") or 0))

    # ---------------- 10) 展示数据
    # 核心
    core = [
        {"k": "子行业 / 参数卡", "v": "品牌中药 · 中药 OTC", "s": "阿胶及系列产品为利润与品牌核心（阿胶块/复方阿胶浆/桃花姬阿胶糕，占营收 %.1f%%、毛利率 %.1f%%；华润系控股）；派息率 40%%–70%% · 风险溢价 4.0%% · g 上限 3%%；研发只披露不判定" % (
            _seg_ratio(f"{FY}-12-31", "阿胶及系列产品"),
            (_seg_row(f"{FY}-12-31", "阿胶及系列产品").get("gross") or 0) * 100)},
        {"k": "现价 / 市值", "v": "¥%.2f" % price, "s": "总市值 %.1f 亿元 · 总股本 %.2f 亿股（仅 A 股）" % (
            q.get("mktcap_total_yi") or 0, shares_now / 1e8)},
        {"k": "可持续股息率", "v": "%.2f%%" % (sustain_yield or 0), "s": "FY%d 常规 DPS ¥%.4f（中期 ¥%.2f + 年度 ¥%.2f）；TTM %.2f%%" % (
            FY, fy_dps,
            sum(c["dps"] for c in div_comps if c["fy"] == FY and c.get("interim")),
            sum(c["dps"] for c in div_comps if c["fy"] == FY and not c.get("interim")),
            ttm_yield or 0)},
        {"k": "派息率（扣非）", "v": "%.1f%%" % (payout_ded or 0), "s": "现金分红 %.2f 亿 ÷ 扣非 %.2f 亿；归母口径 %.1f%%；区间 40%%–70%%（%s）" % (
            (fy_div or 0) / 1e8, (fy_ded or 0) / 1e8, payout_np or 0, _po_pos)},
        {"k": "可建仓价", "v": "¥%.2f" % (buy_price or 0), "s": "%s；现价较可建仓价 %s%.1f%%" % (
            buy_src or "—", "低" if (gap_to_buy or 0) <= 0 else "高", abs(gap_to_buy or 0))},
        {"k": "扣非 PE 中枢", "v": "%.1f 倍" % (pe_center5 or 0), "s": "月度样本 %d 个（%s）；中枢价 ¥%.2f × 正常化扣非 EPS ¥%.3f；现价扣非 PE %.1f（%.0f%% 分位）" % (
            len(pe_valid_pts), ("并表后自 %s 起" % pe_start_date) if pe_start_date else "近 5 年全样本；无并表或未触发 30% 窗口", center_price or 0, norm_eps or 0, cur_pe or 0, (pe_pct5 or 0) * 100)},
        {"k": "分批挂单", "v": ("%d 档" % tr_n) if tr_n else "不建仓", "s": "档距 %.1f%%（近 1 年波动 ÷ √12）；挂单下沿 ¥%.2f（%s 年低点）；名义 %d 档中低于下沿者取消" % (
            step * 100, lower_bound or 0, "、".join(lower_bound_years), tr_n_nominal)},
        {"k": "TTM 扣非", "v": "%.2f 亿" % ((cur_ded or 0) / 1e8), "s": "TTM 同比（%s）：营收 %+.1f%%、扣非 %+.1f%%；单季营收 %s" % (
            Q[:7], ttm.get("rev_yoy") or 0, ttm.get("ded_yoy") or 0,
            "、".join("%s %+.1f%%" % (x["q"][:7], x["rev_yoy"] or 0) for x in sq_last4[-3:]))},
        {"k": "商誉 / 净资产", "v": "%.2f%%" % (gw_ratio_used or 0), "s": "商誉 %.2f 亿；FY%d 占归母净资产 %s、最新报告期 %s 为 %s（取较高者；>30%%：维度六不得满分 + 档位降一档）" % (
            gw_cur / 1e8, FY, _gw_fy_s, Q, _gw_q_s)},
    ]
    if terminated:
        core = [c for c in core if c["k"] not in ("可建仓价", "分批挂单")]
        core.insert(1, {"k": "一票否决", "v": "终止分析", "s": term_reason or ""})

    # 检查项（零章）
    checks = {
        "applicability": [
            {"k": "0.1-主业", "name": "是否成熟分红型医药", "hit": bool(app_fail),
             "detail": "FY%d 医药工业收入占比 %.1f%%（行业口径；阿胶及系列产品 %.1f%%）；产品结构：阿胶及系列产品 %.1f%%（毛利率 %.1f%%）、其他药品及保健品 %.1f%%、毛驴养殖及驴肉产品 %.1f%%、其他 %.1f%%；核心为阿胶块、复方阿胶浆（气血两虚）、桃花姬阿胶糕等 OTC/滋补品%s；创新药收入占比未单独披露（按主业定性为成熟中药 OTC/滋补品，非创新药平台）；近 3 年研发费用率 %s（连续 3 年 >15%%=%s）；平台型（研发总投入/营收>10%% 且资本化率>40%% 连续 2 年）=%s；扣非归母为正、连续分红 %d 年 → %s" % (
                 FY,
                 _seg_ratio(f"{FY}-12-31", "医药工业", "1"),
                 _seg_ratio(f"{FY}-12-31", "阿胶及系列产品"),
                 _seg_ratio(f"{FY}-12-31", "阿胶及系列产品"),
                 (_seg_row(f"{FY}-12-31", "阿胶及系列产品").get("gross") or 0) * 100,
                 _seg_ratio(f"{FY}-12-31", "其他药品及保健品"),
                 _seg_ratio(f"{FY}-12-31", "毛驴养殖", "2"),
                 _seg_ratio(f"{FY}-12-31", "其他", "2"),
                 _ma_app_txt,
                 "、".join("%.1f%%" % x for x in rd_ratios_3) or "缺口",
                 "是" if rd_3y_over15 else "否",
                 "是" if rd_platform else "否", cont_years,
                 "进入分析" if not app_fail else "不进收息池：" + "；".join(app_fail))},
        ],
        "veto": veto_items,
        "growth55": table_55,
        "trigger_n": n_trig_55,
        "abnormal": [
            {"k": "5.7-过热", "name": "PEG 过热警报", "hit": overheat,
             "detail": "预测 CAGR %.1f%%、扣非 PE %.1f、PEG %.2f、可持续股息率 %.2f%%；有效一致预期=%s、CAGR>15%%=%s、PEG>2=%s、股息率<4%%=%s → %s" % (
                 (cons_cagr or 0) * 100, cur_pe or 0, peg or 0, sustain_yield or 0,
                 "是" if cons_valid else "否", "是" if (cons_cagr or 0) > 0.15 else "否",
                 "是" if (peg or 0) > 2 else "否", "是" if (sustain_yield or 0) < 4 else "否",
                 "触发" if overheat else "未触发")},
            {"k": "5.7-低估值陷阱", "name": "低估值陷阱警报", "hit": low_val_trap,
             "detail": "预测 CAGR %s、扣非 PE 5 年分位 %s；有效一致预期=%s → %s" % (
                 ("%.1f%%" % ((cons_cagr or 0) * 100)) if cons_cagr is not None else "缺口",
                 ("%.0f%%" % ((pe_pct5 or 0) * 100)) if pe_pct5 is not None else "缺口",
                 "是" if cons_valid else "否",
                 "触发" if low_val_trap else "未触发")},
        ],
    }

    # 分红历史（近 10 年）
    div_hist = []
    for y_ in last10:
        a_ = annual.get(y_)
        if not a_:
            continue
        div_hist.append({
            "fy": y_, "dps": _r(a_.get("dps"), 4), "dps_raw": _r(a_.get("dps_raw"), 4),
            "dps_adj_factor": _r(a_.get("dps_adj_factor"), 3), "dps_est": bool(a_.get("dps_est")),
            "interim": _r(sum(c["dps"] for c in div_comps if c["fy"] == y_ and c.get("interim")), 4),
            "annual": _r(sum(c["dps"] for c in div_comps if c["fy"] == y_ and not c.get("interim")), 4),
            "div_total": _r(a_["div_total"] / 1e8, 2) if a_.get("div_total") else None,
            "np": _r(a_["np"] / 1e8, 2) if a_.get("np") else None,
            "ded": _r(a_["ded"] / 1e8, 2) if a_.get("ded") else None,
            "payout_ded": _r(a_.get("payout_ded"), 1), "payout_np": _r(a_.get("payout_np"), 1),
            "fcf": _r(a_["fcf"] / 1e8, 2) if a_.get("fcf") else None,
            "cover": _r(_div(a_["fcf"], a_["div_total"]), 2) if (a_.get("fcf") is not None and a_.get("div_total")) else None,
        })

    # 分红/现金类资产 & 累计分红
    cum_div_yi = sum(div_total_by_fy.values()) / 1e8
    # 同行
    peers = data.get("peers") or []
    peer_txt = "；".join("%s PE %.1f / 股息率 %.2f%%" % (
        p["name"], p.get("pe_ttm") or 0, p.get("ttm_yield") or 0) for p in peers if p.get("name") != META["name"])

    # 安全与财务
    _cust_vals = (fetch.STATIC_DISCLOSURES.get("customer_concentration", {}).get("values") or {})
    _cust = _cust_vals.get(FY) or {}
    _cust_prev = (_cust_vals.get(FY - 1) or {}).get("top5_pct") if _cust_vals else None
    _esop_vals = (fetch.STATIC_DISCLOSURES.get("esop_pct", {}).get("values") or {})
    _split_vals = (fetch.STATIC_DISCLOSURES.get("share_split_note", {}).get("values") or {})
    # 资本配置强度（3.5，只披露、不评分、不降档）：（现金分红 + 回购 + 并购与股权投资现金支出）÷ 经营现金流
    _ma_cash_fy = (fy_a.get("ma_cash") or 0)
    _cap_alloc_num = (fy_div or 0) + _ma_cash_fy
    _cap_alloc_ratio = _pct(_cap_alloc_num, fy_ocf)
    _ma_ocf_ratio = _pct(_ma_cash_fy, fy_ocf)
    _cap_alloc_note = ("现金分红 %.2f 亿 + 回购 0（FY2025 回购股份支出约 0.80 亿元于 2025-12 起实施、2026-06 完成注销 415 万股；年报现金流量表未单列回购现金，且该 0.80 亿已计入年报「现金分红总额（含其他方式）」口径，为避免重复不计入本比例）+ 并购与股权投资 %.2f 亿 = %.2f 亿 ÷ 经营现金流 %s 亿 = %s；%s。仅披露、不评分、不降档。" % (
        (fy_div or 0) / 1e8, _ma_cash_fy / 1e8, _cap_alloc_num / 1e8,
        ("%.2f" % (fy_ocf / 1e8)) if fy_ocf is not None else "缺口",
        ("%.1f%%" % _cap_alloc_ratio) if _cap_alloc_ratio is not None else "缺口",
        "比例 >100%，说明当年现金分红与并购支出合计超过经营现金流，资金来源包含经营现金流与存量现金/融资" if (_cap_alloc_ratio or 0) > 100
        else "比例 ≤100%，经营现金流可覆盖"))
    safety = {
        "asset_liab": _r(fy_a["debt_ratio"], 1),
        "total_assets": _r((fy_a["ta"] or 0) / 1e8, 2),
        "int_debt_all": _r(fy_a["int_all"] / 1e8, 2),
        "int_ratio": _r(int_ta, 1),
        "cash": _r(fy_a["cash"] / 1e8, 2) if fy_a.get("cash") else None,
        "restricted": _r(restricted / 1e8, 2),
        "restricted_ratio": _r((restricted / fy_a["ta"] * 100) if fy_a.get("ta") else None, 1),
        "capex_dep": _r(fy_a["capex"] / fy_a["dep"], 2) if (fy_a.get("capex") and fy_a.get("dep")) else None,
        "cash_unrestricted": _r((cash_unres or 0) / 1e8, 2),
        "tfin": _r((fy_a.get("tfa") or 0) / 1e8, 2),
        "cash_like": _r((cash_like or 0) / 1e8, 2),
        "deposits": _r((fy_a.get("deposits") or 0) / 1e8, 2),
        "net_cash": _r(((cash_like or 0) - fy_a["int_all"]) / 1e8, 2),
        "current_ratio": _r(_div(fy_a["ca"], fy_a["cl"]), 2),
        "quick_ratio": _r(_div((fy_a["ca"] or 0) - (fy_a["inv"] or 0), fy_a["cl"]), 2),
        "goodwill": _r(gw_cur / 1e8, 2), "goodwill_ratio": _r(gw_ratio_used, 2),
        "guarantee_out": _r(guar_out, 2) if guar_out is not None else None,
        "guarantee_out_ratio": _r(guar_ratio, 1) if guar_ratio is not None else None,
        "guarantee_total_yi": _r(guar_total, 2) if guar_total is not None else None,
        "guarantee_total_ratio": _r(guar_total_ratio, 2) if guar_total_ratio is not None else None,
        "other_rec": _r(fy_a["other_rec"] / 1e8, 2), "other_rec_ratio": _r(other_rec_r, 1),
        "audit": "；".join(audit_txt), "audit_ok": audit_ok,
        "audit_missing": audit_missing, "audit_nonstd": audit_nonstd,
        "avg_amt_yi": _r(avg_amt_yi, 2),
        "ar_days": _r(fy_a.get("ar_days"), 1), "inv_days": _r(fy_a.get("inv_days"), 1),
        "cash_div_years": _r(cash_div_years, 1), "cash_div_ratio": _r((cash_div_ratio or 0) * 100, 1),
        "pledge_ratio": _r(pledge_ratio, 2) if pledge_ratio is not None else None,
        "controlling_share": _r(_ctrl_share, 2) if _ctrl_share is not None else None,
        "sales_exp": _r(fy_a.get("sale_exp_ratio"), 1),
        "rd_total_yi": _r((fy_a.get("rd") or 0) / 1e8, 2), "rd_cap_pct": _r((rd_cap_pct or 0) * 100, 1),
        "rd_ratio": _r(fy_a.get("rd_ratio"), 1), "rd_ocf": _r(fy_a.get("rd_ocf"), 1),
        "esop_pct": _r(_esop_vals.get(FY), 2),
        "late_report_n": late_report_n, "late_report_txt": late_report_txt,
        "ma_cash_yi": _r(_ma_cash_fy / 1e8, 2), "ma_ocf_ratio": _r(_ma_ocf_ratio, 1),
        "capital_alloc_ratio": _r(_cap_alloc_ratio, 1), "capital_alloc_note": _cap_alloc_note,
        "share_split_note": _split_vals.get(FY) or "缺口",
        "customer": {"top5_pct": _cust.get("top5_pct"), "top1_pct": _cust.get("top1_pct"),
                     "supplier_top5_pct": _cust.get("supplier_top5_pct"), "related_pct": _cust.get("related_pct"),
                     "note": (("FY%d 前五名客户占比 %s（第一大客户 %s；FY%d %s）、前五名供应商 %s（其中关联方采购 %s）；客户集中度%s，%s；只作定性提示、不评分") % (
                         FY, ("%.2f%%" % _cust["top5_pct"]) if _cust.get("top5_pct") is not None else "缺口",
                         ("%.2f%%" % _cust["top1_pct"]) if _cust.get("top1_pct") is not None else "未披露",
                         FY - 1, ("%.2f%%" % _cust_prev) if _cust_prev is not None else "缺口",
                         ("%.2f%%" % _cust["supplier_top5_pct"]) if _cust.get("supplier_top5_pct") is not None else "缺口",
                         ("%.2f%%" % _cust.get("related_pct")) if _cust.get("related_pct") else "缺口",
                         "明显偏高" if (_cust.get("top5_pct") or 0) >= 40 else "正常区间",
                         "FY2025 前五名客户占比由 29.82% 骤升至 60.53%、关联方销售 9.82%（年报按客户 1-5 匿名列示、未披露客户身份，第一大客户 34.05% 或与渠道集中/华润系渠道相关）" if FY == 2025 else "近 5 年客户集中度趋势平稳")) if _cust else "缺口"},
    }

    # 覆盖/压力
    cov_years = []
    for y_ in last5:
        a_ = annual[y_]
        cov_years.append({
            "fy": y_, "ocf": _r((a_.get("ocf") or 0) / 1e8, 2), "capex": _r((a_.get("capex") or 0) / 1e8, 2),
            "fcf": _r((a_.get("fcf") or 0) / 1e8, 2),
            "div": _r((a_.get("div_total") or 0) / 1e8, 2),
            "cover": _r(_div(a_.get("fcf"), a_.get("div_total")), 2),
            "payout_ded": _r(a_.get("payout_ded"), 1),
        })
    coverage = {
        "fy": FY, "years": cov_years,
        "y3_fcf": _r(fcf3 / 1e8, 2), "y3_div": _r(div3 / 1e8, 2), "y3_ratio": _r((y3_ratio or 0) * 100, 1),
        "pressure20": _r(p20cov, 2), "pressure30": _r(p30cov, 2),
        "payout20": _r(div_norm / (fy_ded * 0.80) * 100, 1) if (div_norm and fy_ded) else None,
        "payout30": _r(div_norm / (fy_ded * 0.70) * 100, 1) if (div_norm and fy_ded) else None,
        "c2_rev_yi": _r((ind_rev or 0) / 1e8, 2), "c2_gm": _r((ind_gm or 0) * 100, 1),
        "c2_loss_pre_yi": _r((c2_loss_pre or 0) / 1e8, 2), "c2_loss_yi": _r((c2_loss or 0) / 1e8, 2),
        "c2_fcf_yi": _r((fy_fcf - (c2_loss or 0)) / 1e8, 2), "c2_cover": _r(c2_cover, 2),
        "tax_rate": _r(fy_a["tax_rate"] * 100, 1),
        "nodes": nodes,
        "coll": coll,
        "note": "单一 FCF 口径 = 经营活动现金流净额 − 购建固定资产、无形资产和其他长期资产支付的现金（不扣研发，也不设第二口径）；单位：亿元。",
    }

    # 盈利历史
    profit_hist = []
    for y_ in last5:
        a_ = annual[y_]
        profit_hist.append({
            "fy": y_, "rev": _r((a_.get("rev") or 0) / 1e8, 2), "np": _r((a_.get("np") or 0) / 1e8, 2),
            "ded": _r((a_.get("ded") or 0) / 1e8, 2), "ded_ratio": _r(a_.get("ded_ratio"), 1),
            "roe": _r(a_.get("roe"), 2), "gross": _r(a_.get("gross_margin"), 1),
            "ded_margin": _r(a_.get("ded_margin"), 1), "sale_exp": _r(a_.get("sale_exp_ratio"), 1),
            "rd_ratio": _r(a_.get("rd_ratio"), 1), "rd": _r((a_.get("rd") or 0) / 1e8, 2),
            "ocf": _r((a_.get("ocf") or 0) / 1e8, 2), "capex": _r((a_.get("capex") or 0) / 1e8, 2),
            "fcf": _r((a_.get("fcf") or 0) / 1e8, 2),
            "eps": _r(a_.get("ded_eps"), 3), "dps": _r(a_.get("dps"), 4),
            "ocf_ni": _r(a_.get("ocf_ni"), 2),
        })

    # 主营构成
    segments = []
    for r in mainop:
        if r["date"] == f"{FY}-12-31" and r["type"] == "2":
            segments.append({"name": r["name"], "inc_yi": _r((r.get("inc") or 0) / 1e8, 2),
                             "share": _r((r.get("ratio") or 0) * 100, 1),
                             "gross": _r((r.get("gross") or 0) * 100, 1)})

    # 估值
    valuation = {
        "pe_cur": _r(cur_pe, 2), "pe_quote": _r(q.get("pe_ttm"), 2),
        "pe_center5": _r(pe_center5, 2),
        "pe_years": sorted(set(p["ym"][:4] for p in pe_valid_pts)),
        "pe_years_valid5": valid_years,
        "pe_ann": {y_: _r(v, 1) for y_, v in sorted(pe_ann.items())},
        "pe_pct5": _r((pe_pct5 or 0) * 100, 1),
        "pb": _r(cur_pb, 2), "pb_pct5": _r((pb_pct5 or 0) * 100, 1),
        "yield_pct5": _r((yield_pct5 or 0) * 100, 1),
        "sustain_pct5": _r((sustain_pct5 or 0) * 100, 1),
        "yield_median5": _r(yield_median5, 2),
        "real_yield": _r((sustain_yield - cpi_last[1]) if (sustain_yield is not None and cpi_last and cpi_last[1] is not None) else None, 2),
        "yield_bond_mult": _r(sustain_yield / y10, 2) if (sustain_yield and y10) else None,
        "center_price": _r(center_price, 2),
        "card_yield_median10": _r(yield_median10, 2),
        "card_yield_price": _r(card_yield_price, 2),
        "card_price": _r(card_price, 2),
        "cap_price": _r(cap_price, 2),
        "norm_dps": _r(norm_dps, 4), "norm_eps": _r(norm_eps, 3),
        "consol_factor": consol_factor, "divq_factor": divq_factor,
        "buy_price": _r(buy_price, 2), "buy_src": buy_src, "model_detail": model_detail,
        "valuation_drop": valuation_drop,
        "dcf": dcf, "r_parts": r_parts,
        "lower_bound": _r(lower_bound, 2), "lower_bound_years": lower_bound_years,
        "vol_1y": _r(vol_1y, 1), "vol_3y": _r(vol_3y, 1),
        "drawdown": _r(drawdown, 1), "high_1y": _r(high_1y, 2), "low_1y": _r(low_1y, 2),
        "avg_amt_yi": _r(avg_amt_yi, 2),
        "shock_fy": shock_fy, "shock_years": shock_years_all,
        "pe_start_date": pe_start_date, "pe_months": len(pe_valid_pts),
        "consol": {
            "target": (_ma_info or {}).get("target"), "stake_pct": (_ma_info or {}).get("stake_pct"),
            "control_ratio_pct": (_ma_info or {}).get("control_ratio_pct"),
            "date": (_ma_info or {}).get("consolidation_date"),
            "goodwill_yi": (_ma_info or {}).get("goodwill_yi"),
            "within3": consol_flag, "consol_factor": consol_factor, "age_days": _ma_age_days,
            "trigger_30pct": _ma_triggers30,
            "pe_start": pe_start_date, "pe_months": len(pe_valid_pts),
            "minority_interest_yi": _r((incv(FY, "MINORITY_INTEREST") or 0) / 1e8, 2),
            "minority_equity_yi": _r(((bs.get(f"{FY}-12-31") or {}).get("MINORITY_EQUITY") or 0) / 1e8, 2),
        } if _ma_info else None,
        "pe_months_full": len(pe_all_valid),
        "note": ("扣非 PE 中枢 = %d 个月度（月末）扣非 PE 中位数（%s；样本年 %s）；PE = 月末总市值（按当时股本送转折算）÷ 最近可得 TTM 扣非归母净利润；异常年份剔除规则见 9.0（近 5 年有效年份 %s，PE 分位用全样本 %d 个月）。正常化扣非 EPS：%s。%s" % (
            len(pe_valid_pts),
            ("并表后自 %s 起、首个含完整季度并表利润的报告期后" % pe_start_date) if pe_start_date else (
                ("近 5 年全样本（FY%d 并表%s：营收 %s、总资产 %s，未超 30%% 阈值，按 9.0 第 3 项不限制窗口）" % (
                    _ma_fy or FY, (_ma_info or {}).get("target") or "标的",
                    ("%+.1f%%" % _ma_yoy_rev) if _ma_yoy_rev is not None else "缺口",
                    ("%+.1f%%" % _ma_yoy_ta) if _ma_yoy_ta is not None else "缺口")) if _ma_info else "近 5 年全样本（无并表记录）"),
            "、".join(sorted(set(p["ym"][:4] for p in pe_valid_pts))) or "—",
            "、".join(valid_years) or "—", len(pe_all_valid),
            ("FY%d 为%s，已剔除全部冲击年取剩余年份扣非中位数 ÷ 当前总股本" % (FY, shock_fy)) if shock_fy
            else ("FY%d 非冲击年，直接用 FY%d 扣非 ÷ 当前总股本" % (FY, FY)),
            ("并表完成不足 3 年且触发 30%% 阈值，中枢价 × %.2f 后为可建仓价" % consol_factor) if consol_factor < 1
            else "未触发并表折让（并表营收/总资产变动 <30%% 或完成已满 3 年），中枢价不再乘 0.90")),
    }

    # 事件
    ev_rep = [{"d": q_notice or Q, "t": "%s 报告（%s）" % (Q[:7], by_date.get(Q, {}).get("kind") or Q)}]
    ev_rep.append({"d": by_date.get(f"{FY}-12-31", {}).get("notice") or f"{FY}-12-31",
                   "t": "FY%d 年报（营收 %.2f 亿、扣非 %.2f 亿）" % (FY, fy_rev / 1e8, fy_ded / 1e8)})
    ev_div = [{"d": c.get("ex_date") or c.get("plan_notice") or c["period"],
               "fy": c["fy"], "dps": _r(c["dps"], 3),
               "note": "%s%s 每股 ¥%.3f" % ("中期" if c.get("interim") else "年度", "" if c.get("ex_date") else "（预案）", c["dps"])}
              for c in sorted(div_comps, key=lambda x: (x.get("ex_date") or x.get("plan_notice") or x["period"]), reverse=True)][:12]

    # 缺口
    _mfg_row = _seg_row(f"{FY}-12-31", "医药工业", "1") or _seg_row(f"{FY}-12-31", "制造业", "1")
    _ej_row = _seg_row(f"{FY}-12-31", "阿胶及系列产品")
    _othdrug_row = _seg_row(f"{FY}-12-31", "其他药品及保健品")
    _donkey_row = _seg_row(f"{FY}-12-31", "毛驴养殖")
    _oth_row = _seg_row(f"{FY}-12-31", "其他", "2")
    _next_int = sum(c["dps"] for c in div_comps if c["fy"] == FY + 1 and c.get("interim"))
    _cur_int = sum(c["dps"] for c in div_comps if c["fy"] == FY and c.get("interim"))
    _next_lbl = ("FY%d 中期/前三季度分红 ¥%.2f%s" % (
        FY + 1, _next_int, ("（较 FY%d 同期 ¥%.2f %+.1f%%）" % (FY, _cur_int, (_next_int / _cur_int - 1) * 100)) if _cur_int else "")) if _next_int else "FY%d 中期/前三季度分红未公告" % (FY + 1)
    _sales_series = "、".join("%.1f%%" % annual[y]["sale_exp_ratio"] for y in last5 if annual[y].get("sale_exp_ratio") is not None)
    _ma_txt = "无并表记录（本财年尚未并表）"
    if _ma_info:
        _ma_txt = ("%s %s%% 股份、%s%% 并表（%s 完成），并表商誉 %.2f 亿元；自购买日至 %s %s营业收入 %.2f 亿元、净利润 %.2f 亿元（合并 %d 个月），按 %s%% 持股估算归母贡献约 %.2f 亿元" % (
            _ma_info.get("target") or "并表标的", _ma_info.get("stake_pct") or 0,
            _ma_info.get("control_ratio_pct") or 0, _ma_info.get("consolidation_date") or "—",
            _ma_info.get("goodwill_yi") or 0, "%d-12-31" % _ma_fy if _ma_fy else "期末",
            _ma_info.get("target") or "并表标的",
            _ma_info.get("consol_rev_yi") or 0, _ma_info.get("consol_np_yi") or 0,
            int(_ma_info.get("months_consolidated") or 0), _ma_info.get("parent_share_pct") or 0,
            _ma_info.get("parent_ded_contrib_est_yi") or 0))
    _dep_vals = (fetch.STATIC_DISCLOSURES.get("deposit_cash_yi", {}).get("values") or {})
    _coll_share_note = "未单独披露"
    if coll and coll.get("revenue_yi") is not None:
        _coll_share_note = "医疗机构集采口径约 %.2f 亿元（中标价 × 医疗机构实际采购量，不含院外）" % (
            coll.get("revenue_yi") or 0)
    _coll_seg_note = ("年报无集采/带量采购相关表述，无分部上限代理" if coll else "无分部数据")
    _coll_lt20 = bool(coll_ratio_fy is not None and coll_ratio_fy < 20.0)
    _ma_m_cons = int((_ma_info or {}).get("months_consolidated") or 0)
    _ma_next_m = max(0, 12 - _ma_m_cons) if _ma_info else 0
    # ROIC 若扣除全部类现金（含大额存单）：仅供缺口说明
    _roic_cl_fy = None
    if fy_a.get("eq") is not None and cash_like is not None:
        _ie_fy = incv(FY, "FE_INTEREST_EXPENSE")
        if _ie_fy is None:
            _ie_fy = incv(FY, "FINANCE_EXPENSE") or 0
        _nopat_fy = ((incv(FY, "TOTAL_PROFIT") or 0) + _ie_fy) * (1.0 - fy_a["tax_rate"])
        _ic_cl_fy = fy_a["int_all"] + (fy_a["eq"] or 0) - cash_like
        if _ic_cl_fy and _ic_cl_fy > 0:
            _roic_cl_fy = _nopat_fy / _ic_cl_fy * 100.0
    _rd_3y_growth = ((fy_a["rd"] / annual[FY - 3]["rd"] - 1) * 100.0) if (FY - 3 in annual and fy_a.get("rd") and annual[FY - 3].get("rd")) else None
    _ma_recorded_fy = set(y_ for y_, _v in _ma_elig)
    _pre_ma_chg = [max(abs((annual[y_]["rev"] / annual[y_ - 1]["rev"] - 1) * 100.0) if annual[y_ - 1].get("rev") else 0,
                       abs((annual[y_]["ta"] / annual[y_ - 1]["ta"] - 1) * 100.0) if annual[y_ - 1].get("ta") else 0)
                   for y_ in last5 if y_ < FY and y_ - 1 in annual and y_ not in _ma_recorded_fy]
    _pre_ma_max = max(_pre_ma_chg) if _pre_ma_chg else 0.0
    _coll_hist_vals = (fetch.STATIC_DISCLOSURES.get("collection_products", {}).get("values") or {})
    _pledge_min = min(_pledge_static.values()) if _pledge_static else None
    _pledge_min_year = min(_pledge_static, key=_pledge_static.get) if _pledge_static else None
    _cust_prev = (_cc_vals.get(FY - 1) or {}).get("top5_pct") if _cc_vals else None
    _policy_anns = sorted([a for a in anns_all if "会计政策变更" in (a.get("t") or "")],
                          key=lambda x: x.get("d") or "", reverse=True)
    _rd_yoy_fy = ((fy_a["rd"] / annual[FY - 1]["rd"] - 1) * 100.0) if (FY - 1 in annual and fy_a.get("rd") and annual[FY - 1].get("rd")) else None
    _sh_hist_div = sorted((c["fy"], c["shares"]) for c in div_comps if c.get("shares") and 2021 <= c["fy"] <= FY)
    _sh_first = _sh_hist_div[0][1] if _sh_hist_div else None
    _sh_first_fy = _sh_hist_div[0][0] if _sh_hist_div else None
    _div_sh_2023 = next((c["shares"] for c in div_comps if c["fy"] == 2023 and c.get("shares")), None)
    _divq_gap_txt = "近 3 年（FY%d–FY%d）分红合计 %.2f 亿 ÷ FCF 合计 %.2f 亿 = %s → 折价 %.2f（与 0.2-2 同一口径）" % (
        last3[0], last3[-1], div3 / 1e8, fcf3 / 1e8,
        ("%.1f%%" % (y3_ratio * 100)) if y3_ratio is not None else "缺口（FCF 合计 ≤0）", divq_factor)
    if y3_ratio is not None and fcf3:
        _ratio_list3 = [annual[y]["div_total"] / annual[y]["fcf"] for y in last3
                        if annual[y].get("div_total") is not None and annual[y].get("fcf")]
        _avg_ratio3 = _mean(_ratio_list3)
        _divq_gap_txt += "；敏感性：若按各年分红/FCF 比值的算术平均 = %s" % (("%.1f%%" % (_avg_ratio3 * 100)) if _avg_ratio3 is not None else "缺口")
        if _avg_ratio3 is not None and 0.80 < _avg_ratio3 <= 1.00 and center_price is not None:
            _buy_avg = min(x for x in (center_price * consol_factor * 0.90, card_yield_price, cap_price) if x is not None)
            _divq_gap_txt += "（落入 80%%–100%% 区间 → 折价 0.90、可建仓价约 %.2f 元）" % _buy_avg
        else:
            _divq_gap_txt += "（与 3 年合计口径落在同一折价区间，结论不变）"
    else:
        _divq_gap_txt += "；近 3 年 FCF 合计 ≤0，比率失真，按缺口与最保守折价 0.80 处理"
    _divq_gap_txt += "。本面板采用 3 年合计口径（与 0.2-2 一致），此处列示口径敏感性供复核"
    # 集采（分部口径）逐年动态：当前年与上一年比较
    _coll_prev = ((fetch.STATIC_DISCLOSURES.get("collection_products", {}).get("values") or {}).get(FY - 1) or {})
    _coll_hist_txt = ""
    if coll:
        _ch = "%s" % (coll.get("batch") or "集采批次未披露")
        if coll.get("segment_revenue_yi") is not None:
            _ch += "；集采相关分部收入 %.2f 亿元、占营收 %.2f%%、毛利率 %.2f%%" % (
                coll.get("segment_revenue_yi") or 0, coll.get("segment_share_pct") or 0,
                coll.get("segment_gross_margin_pct") or 0)
            if _coll_prev.get("segment_revenue_yi"):
                _ch += "（同比 %+.1f%%" % ((coll["segment_revenue_yi"] / _coll_prev["segment_revenue_yi"] - 1) * 100)
                if _coll_prev.get("segment_gross_margin_pct") is not None and coll.get("segment_gross_margin_pct") is not None:
                    _ch += "、毛利率 %+.1fpp" % (coll["segment_gross_margin_pct"] - _coll_prev["segment_gross_margin_pct"])
                _ch += "）"
        _coll_hist_txt = _ch
    _pol_dates = "、".join(a["d"] for a in _policy_anns[:4])
    _pol_tail = "最近一次（2026-04-25）为执行财政部《企业会计准则解释第 19 号》（2026-01-01 施行，不重大影响、不追溯重述）；此前为准则解释类变更，均未追溯重述前期经营成果"
    _ma_pol_txt = ("FY%d 并表%s仅影响合并范围、未追溯重述前期经营成果" % (_ma_fy, (_ma_info or {}).get("target") or "标的")) if _ma_info else "本财年无并表，不涉及合并范围变化"
    _extra_gaps = []
    if _ma_info:
        _extra_gaps.append({"item": "并购并表增量拆分（%s）" % ((_ma_info or {}).get("target") or "—"), "why": "%s；归母贡献为估算值（未单独披露并表期间归母扣非，且并表净利润含标的自身少数股东损益），用于剔除并表增量后的内生增速，可能有 ±0.05 亿元级误差；次年起按「并表月份差」折算增量（首年 %d 个月、次年 %d 个月，之后 0）" % (_ma_txt, _ma_m_cons, _ma_next_m)})
    if gw_cur > 0:
        _gw_gap_txt = "商誉账面 %.2f 亿元（最新报告期 %s；FY%d 年末 %.2f 亿元）：存量商誉约 0.09 亿元为历史小额并购，FY2025 收购内蒙古阿拉善苁蓉集团 80%% 股权新增约 0.03 亿元；占归母净资产 %.2f%%（<10%%）；减值测试关键假设未从年报附注逐项核对" % (
            gw_cur / 1e8, Q, FY, (fy_a.get("gw") or 0) / 1e8, gw_ratio_used or 0)
        _extra_gaps.append({"item": "商誉减值测试关键假设", "why": _gw_gap_txt})
    else:
        _extra_gaps.append({"item": "商誉", "why": "最新报告期（%s）商誉 0 亿元；本财年无商誉减值风险" % Q})
    _sh_first_txt = (("FY%d-FY%d 年分红登记股本由 %.4f 亿股降至 %.4f 亿股（FY2023-06 注销 1,004.47 万股、FY2026-07 注销 415 万股，均为回购注销）"
                      % (_sh_first_fy, FY, _sh_first / 1e8, shares_now / 1e8)) if _sh_first else "总股本基本稳定")
    gaps = [
        {"item": "院内外收入拆分（自产药品）", "why": "年报只按产品披露阿胶及系列产品 %.2f 亿（毛利率 %.1f%%）/ 其他药品及保健品 %.2f 亿 / 毛驴养殖及驴肉产品 %.2f 亿 / 其他 %.2f 亿，未分院内/院外；按产品定性：阿胶块、复方阿胶浆等以零售药店/电商为主（OTC/滋补属性），复方阿胶浆含处方/双跨属性、少量院内；C2 情景以医药工业 %.2f 亿整体作院外代理，覆盖全公司、偏保守；处方药/院内 A/B 只作定性" % (
            (_ej_row.get("inc") or 0) / 1e8, ((_ej_row.get("gross") or 0) * 100),
            (_othdrug_row.get("inc") or 0) / 1e8, (_donkey_row.get("inc") or 0) / 1e8,
            (_oth_row.get("inc") or 0) / 1e8, (_mfg_row.get("inc") or 0) / 1e8)},
        {"item": "集采品种收入占比（全公司）", "why": "年报全文无「集采/带量采购」相关表述，未单独披露集采品种收入（阿胶及系列产品占营收 %.1f%%，属 OTC/滋补品，主要渠道为零售药店与电商）；集采收入占比按「其他成熟医药」处理。偏乐观之处：0.2-3 集采顶部陷阱、5.5 第 3 行受集采直接剔除、第 5 行套餐一情景均不触发；偏保守之处：C2 以全部医药工业收入为敞口" % (
            _seg_ratio(f"{FY}-12-31", "阿胶及系列产品"))},
        {"item": "集采品种毛利率 / 院内收入", "why": "年报无集采相关披露 → 集采 A/B 只作定性、不算覆盖倍数、不据此降档；若后续中成药集采覆盖复方阿胶浆等品种，年报披露后需重判"},
        {"item": "核心单品种收入与毛利率", "why": "年报按产品分部披露阿胶及系列产品 %.1f%%（含阿胶块、复方阿胶浆、桃花姬阿胶糕等多品种）与其他药品及保健品 %.1f%%，未单列品种收入 → 无法判断是否存在单一品种占营收 >30%%（阿胶及系列产品 92%%+ 为分部口径、非单品种）" % (
            _seg_ratio(f"{FY}-12-31", "阿胶及系列产品"), _seg_ratio(f"{FY}-12-31", "其他药品及保健品"))},
        *_extra_gaps,
        {"item": "历史年度并购并表（as-of 回看）", "why": "本面板 ma_deal 录入：%s；FY%d 之前未录入并表的年份中，营收/总资产年度变动最大 %.1f%%（<30%% 未触发并表窗口）；FY2025 小额并购（苁蓉集团 80%%、商誉 +0.03 亿、年报披露对经营影响较小）按无并表处理；若未来出现新并购导致 >30%% 变动，年报后需补录，未补录时 asof.static_pending 提示并按保守折让处理" % (
            "、".join("FY%d %s" % (y_, (v or {}).get("target") or "") for y_, v in _ma_elig) or "无",
            _ma_fy or FY, _pre_ma_max)},
        {"item": "驴皮等原料成本占比 / 价格涨幅", "why": "年报「面临的风险」披露驴皮为阿胶核心原料、价格受市场供需影响可能大幅上涨，但未披露驴皮采购支出占比与价格涨幅的定量拆分；FY%d 毛利率 %.1f%%（较上年 %+.1fpp）、阿胶及系列产品毛利率 %.1f%%，原料成本变动对毛利率的贡献未披露" % (
            FY, fy_a.get("gross_margin") or 0,
            ((fy_a.get("gross_margin") or 0) - (annual[FY - 1].get("gross_margin") or 0)) if FY - 1 in annual else 0,
            ((_ej_row.get("gross") or 0) * 100))},
        {"item": "同渠道可比公司销售费用率中位数", "why": "未接入同业利润表明细；仅列示公司自身近 5 年销售费用率（%s），FY%d 为 %.2f%%（同比 %+.1fpp），按 4.6 本项不判定、保守记 0 分" % (
            _sales_series, FY, fy_a.get("sale_exp_ratio") or 0,
            ((fy_a.get("sale_exp_ratio") or 0) - (annual[FY - 1].get("sale_exp_ratio") or 0)) if FY - 1 in annual else 0)},
        {"item": "机构持仓（北向 / 公募 / 保险）", "why": "未接入基金季报与北向明细；FY2025 年报前十大股东含香港中央结算 %.2f%%、中国农业银行-中证 500ETF（0.67 亿股）等；华润系合计约 33.69%%（控股股东 23.50%% + 一致行动人 10.19%%）；仅作季度复检项，不加分不减分" % (
            5.33 if FY == 2025 else 0)},
        {"item": "一致预期（近 6 个月下调轨迹）", "why": "东财 %s 家机构预测（%sA-%sE EPS），家数足够；但近 6 个月预测下调/上调轨迹未取得" % (
            cons.get("orgs") or 0, cons_y0 or "—", cons_y1 or "—")},
        {"item": "滋补品/OTC 需求序列", "why": "米内网等终端数据为付费来源，阿胶品类零售终端需求连续序列未取得；0.2-9 第①项与 5.5 第 2 行按缺口不计项"},
        {"item": "销量数据（量价拆分）", "why": "年报未披露阿胶块/复方阿胶浆等实物销量（产销量口径未逐项取得）→ 无法做量价拆分；5.5 第 1 行销量条件按缺口不计项；14.2 品牌中药「销量连续 2 年下滑且只靠提价 → g 压到 0 并降一档」也因销量缺口无法判定"},
        {"item": "大股东质押率与平仓线", "why": "FY%d 年报前十大股东表显示华润系股东（华润东阿阿胶 23.50%%、华润医药投资 10.19%%）质押/标记或冻结情况均为「不适用 0」，%d 年窗口内零质押；近 24 个月质押/再质押公告 %d 条（近 12 个月 %d 条）→ 无质押风险；中登公司逐笔质押明细未接入（零质押背景下不影响结论）" % (
            FY, len(_pledge_static) if _pledge_static else 0,
            len(pledge_hits), len(pledge_12m))},
        {"item": "累计募资逐笔明细", "why": "按已录入口径累计现金分红约 %.2f 亿元；逐笔 IPO/增发/可转债明细未接入，1.4 只作侧证、不占主分；2025 年限制性股票激励授予（95.87 万股）来源于回购库存股、不涉及新增募资" % cum_div_yi},
        {"item": "受限资金（历史年度）", "why": "已录入受限货币资金年份：%s；FY%d 年末受限 %.4f 亿元（直销企业保证金 0.20 亿 + 票据保证金 0.3455 亿）；FY2021 年另含诉讼冻结 1.8417 亿（与关海股权纠纷一次性事项、后续年度解除）；缺失年度按 0 处理" % (
            "、".join("FY%d %.4f 亿" % (y_, v) for y_, v in sorted((fetch.STATIC_DISCLOSURES.get("restricted_cash_yi", {}).get("values") or {}).items())),
            FY, restricted / 1e8)},
        {"item": "大额存单 / 定期存款口径", "why": "大额定期存款（列示于其他非流动资产）%s 按年报附注汇总、计入类现金资产（FY%d 末类现金约 %.2f 亿元）；类现金主体为货币资金 + 交易性金融资产（银行理财/结构性存款，2025 年末 38.15 亿，年报委托理财披露低风险 9.9 亿 + 中低风险 28.1 亿）；若口径调整，现金分红覆盖年数与净现金会变" % (
            "、".join("FY%d %.2f 亿" % (y_, v) for y_, v in sorted(_dep_vals.items())), FY, (cash_like or 0) / 1e8)},
        {"item": "研发资本化支出是否含在购建长期资产内", "why": "年报现金流量表未单列研发资本化支出对应的购建长期资产支出；按 3.2 只做披露、不重复扣减，具体是否含在「购建长期资产支付的现金」中未从附注核对"},
        {"item": "5.5 同源归并（10.1 第 3 条）", "why": "面板按决策表逐行机械计项；若多行由同一驱动因素（同一轮集采降价/需求下行/减值/并表）导致，按 10.1 第 3 条应在复核时归并为 1 项。当前触发 %d 项，%s；后续触发多行时需人工归因" % (n_trig_55, "不影响结论" if n_trig_55 <= 1 else "需人工核对是否同源")},
        {"item": "PE 中枢窗口起点（并表后）", "why": "__PE_WINDOW_GAP__"},
        {"item": "会计政策 / 主业变更与扣非可比性", "why": "近 5 年会计政策变更公告 %d 次（%s）；%s → 扣非口径可比，PE 分位不作废；%s；若后续出现导致扣非不可比的变更，PE 分位只比较变更后年份" % (
            len(_policy_anns), _pol_dates or "无", _pol_tail, _ma_pol_txt)},
        {"item": "近效期存货占比 / 存货跌价同业对比", "why": "年报未披露近效期存货占比；最新报告期存货 8.36 亿元（占总资产 6.2%%，较 FY2021 年 16.46 亿元持续下降）、存货跌价与同业对比未取得，未纳入评分"},
        {"item": "医保信用评价 / 招采失信名单", "why": "未直接查询医保局价格招采信用评价系统；公告目录按标题关键词分为否决级 %d 条 / 仅扣分级 %d 条，处罚主体与罚款规模占净资产比例未逐条核对；近 12 个月质量/召回 %d 条（近 5 年 %d 条）" % (
            len(_major_risk_hits), len(_minor_risk_hits), len(recall_hits), len(recall_60))},
        {"item": "历史年度研发资本化金额", "why": "已核对 %s 年报资本化支出，各年资本化率：%s；FY%d 研发投入同比 %+.1f%%、近 3 年 %+.1f%%（FY2025 年报说明主要系研发项目增多、委外投入增加与研发人才引进）；更早年度未逐年核对" % (
            "、".join("FY%d" % y_ for y_ in sorted((fetch.STATIC_DISCLOSURES.get("rd_capitalized_yi", {}).get("values") or {}))),
            "、".join("FY%d %.1f%%" % (y_, (fetch.STATIC_DISCLOSURES.get("rd_capitalized_yi", {}).get("values") or {}).get(y_, 0) /
                                        (fetch.STATIC_DISCLOSURES.get("rd_total_yi", {}).get("values") or {}).get(y_, 1) * 100.0)
                     for y_ in sorted((fetch.STATIC_DISCLOSURES.get("rd_capitalized_yi", {}).get("values") or {}))
                     if (fetch.STATIC_DISCLOSURES.get("rd_total_yi", {}).get("values") or {}).get(y_)),
            FY, _rd_yoy_fy or 0, _rd_3y_growth or 0)},
        {"item": "在研管线与接续品种", "why": "年报披露主要研发方向为胶类产业链创新（工艺提升、质量标准研究体系、新原料新产品开发）与驴产业相关研究（驴肉/驴奶/驴皮高值化）；未给各项目预计上市年份与峰值销售 → 管线只作定性，未纳入评分"},
        {"item": "应收账款账龄结构", "why": "年报未按账龄披露应收占比；仅取得应收周转天数 %.1f 天，账龄与同业对比未取得" % (fy_a.get("ar_days") or 0)},
        {"item": "管理层薪酬 / 持股明细与同业对比", "why": "未接入高管薪酬明细与同业比较；控股股东华润东阿阿胶有限公司、实际控制人中国华润有限公司（中央国资，董事由华润委派）；第一期限制性股票激励（2025 年首次授予 95.87 万股、172 人）覆盖部分董监高及核心员工；高管薪酬与持股明细未逐项核对"},
        {"item": "单一品种占营收 >30% 的品种识别", "why": "年报未披露单品种收入；阿胶及系列产品占营收 %.1f%% 为产品分部口径（含阿胶块/复方阿胶浆/桃花姬等多品种）、非单品种，无法判断单一品种 >30%% 及其集采协议到期风险" % (
            _seg_ratio(f"{FY}-12-31", "阿胶及系列产品"))},
        {"item": "FY%d 年报与年度分红方案" % (FY + 1), "why": "价格日 %s，最新完整年度为 FY%d；%s，年度方案未出，未纳入正常化 DPS" % (
            price_date, FY, _next_lbl)},
        {"item": "挂单下沿的盘中最低价", "why": "日 K 缓存仅有收盘价与成交量、无盘中最低价；下沿按「年度最低收盘价」取第二低，较盘中最低略高，方向偏保守（更早取消低档）"},
        {"item": "一致预期与同业行情的历史时点序列", "why": "东财一致预期与同业行情为最新快照、无逐日历史；回测/历史 as-of 时点为当前值（可能含前视偏差），仅作参考、不改变主模型"},
        {"item": "创新药收入占比", "why": "年报未单独披露创新药/生物药收入占比；公司研发费用率 %.1f%%、研发总投入/营收 %.1f%%、资本化率 %.1f%% 均远低于 0.1 平台型阈值；主业为成熟中药 OTC/滋补品；若未来创新药占比 >30%% 需重判" % (
            fy_a.get("rd_ratio") or 0, fy_a.get("rd_total_ratio") or 0, (fy_a.get("rd_cap_ratio") or 0) * 100)},
        {"item": "存款结构与存贷双高利率基准", "why": "年报未披露活期/定期/协议存款占比；利息收入仅对应货币资金（不含大额定期存款/理财收益，后者计入投资收益），利息收入率按 1 年期定存挂牌利率 1.5%%、利息费用率按 1 年期 LPR 3.0%% 基准比较；当前不受限货币资金/总资产 %.1f%%（>20%%）、有息负债/总资产仅 %.1f%%（<20%%），前两条未同时 ≥20%%，不构成存贷双高；有息负债仅为租赁负债约 %.2f 亿元" % (
            cash_ta or 0, int_ta or 0, fy_a["int_all"] / 1e8)},
        {"item": "客户集中度（%s）" % ("FY%d 骤升" % FY if (_cust.get("top5_pct") or 0) >= 40 else "FY%d" % FY), "why": "FY%d 前五名客户占比 %s（第一大客户 %s；FY%d %s）、前五名供应商 %s（关联采购 %s）；年报按客户 1-5 匿名列示、未披露客户身份%s；无单一客户 >50%%（第一大 34.05%% <50%%），但集中度明显偏高，只作定性提示、不评分，后续需跟踪" % (
            FY, ("%.2f%%" % _cust["top5_pct"]) if _cust.get("top5_pct") is not None else "缺口",
            ("%.2f%%" % _cust["top1_pct"]) if _cust.get("top1_pct") is not None else "未披露",
            FY - 1, ("%.2f%%" % _cust_prev) if _cust_prev is not None else "缺口",
            ("%.2f%%" % _cust["supplier_top5_pct"]) if _cust.get("supplier_top5_pct") is not None else "缺口",
            ("%.2f%%" % _cust.get("related_pct")) if _cust.get("related_pct") else "缺口",
            "（FY2025 关联方销售占 9.82%，或与华润系渠道相关）" if FY == 2025 else "")},
        {"item": "ROIC 的现金扣除口径（第十三章）", "why": "ROIC 投入资本按第十三章「有息负债 + 归母权益 − 现金及现金等价物」只扣货币资金 %.2f 亿元，未扣大额定期存款 %.2f 亿元与交易性金融资产（银行理财）38.15 亿元（不属于现金及现金等价物）；若把类现金 %.2f 亿全部扣除，FY%d ROIC 会由 %s 变为 %s；两种口径差异较大（类现金占比高系 OTC 现牛特征），评分不受影响" % (
            (fy_a.get("cash") or 0) / 1e8, (fy_a.get("deposits") or 0) / 1e8, (cash_like or 0) / 1e8, FY,
            ("%.1f%%" % roic) if roic is not None else "缺口",
            ("%.1f%%" % _roic_cl_fy) if _roic_cl_fy is not None else "缺口")},
        {"item": "分红质量折价口径（9.0 第 4 项）", "why": _divq_gap_txt},
        {"item": "历史股本变动（回购注销）", "why": "%s；历史月份 PE/PB 统一按当前总股本 %.4f 亿股回算，影响同幅度，未逐年取当时股本；回购注销不调整历史 DPS，也无送转复权需求" % (
            _sh_first_txt, shares_now / 1e8)},
        {"item": "FY2019-FY2020 冲击期与分红大降（历史背景）", "why": "FY2019 归母 −4.55 亿、扣非 −5.37 亿（渠道去库存危机），DPS 由 FY2018 ¥1.01 降至 ¥0.20（−79.9%，已在维度一「连续分红」子项按「近 10 年有单年降幅 >30%%」计 warn）；FY2020 扣非 −0.39 亿；FY2021 起恢复，近 5 年（FY2021-FY2025）扣非均为正且逐年增长；FY2021 扣非不足近 5 年均值 50%%，已按 9.0 异常年剔除规则排除出 PE 中枢有效样本"},
        {"item": "FY2025 年度分红派发基数", "why": "FY2025 年度 10 派 14.354904 元，年报披露派发基数 641,899,900 股、实派 9.2153 亿元（回购专户股份不参与分配），面板按分红接口登记股本 6.4398 亿股计 9.2435 亿元（差异 +0.3%%）；FY2025 中期分红 8.18 亿元；派息率口径影响 <0.5%%，不改结论"},
    ]
    # 并表 PE 窗口敏感性（动态计算）：主口径 vs 按并表完成日次月起的字面口径
    _lit_pts = [p_ for p_ in pe_all_valid if _ma_info and p_["d"] >= _ma_info.get("consolidation_date", "9999")]
    _pe_lit = statistics.median([p_["pe"] for p_ in _lit_pts]) if _lit_pts else None
    _buy_lit = None
    if _pe_lit and norm_eps:
        _cands_lit = [x_ for x_ in ((_pe_lit * norm_eps * consol_factor * divq_factor), card_yield_price, cap_price) if x_ is not None]
        _buy_lit = min(_cands_lit) if _cands_lit else None
    for _g in gaps:
        if _g["item"] == "PE 中枢窗口起点（并表后）":
            if _ma_info and _ma_triggers30 and _pe_lit:
                _g["why"] = ("9.0 第 3 项要求并表后样本、不借用并表前倍数：本面板取并表完成（%s）后、首个含完整季度并表利润的报告期（%s，%s 公告）起算，%d 个月样本、中枢 %.2f 倍、可建仓价 %.2f 元；若按并表完成日次月起的字面口径，会纳入用并表前利润计算的 PE，%d 个月样本、中枢 %.2f 倍、可建仓价约 %.2f 元。本面板采用含完整季度并表利润的起点，避免「旧利润倍数 × 新利润」" % (
                    _ma_info.get("consolidation_date") or "—", _ma_first_full or "—",
                    avail_of(_ma_first_full) if _ma_first_full else "—",
                    len(pe_valid_pts), pe_center5 or 0, buy_price or 0,
                    len(_lit_pts), _pe_lit, _buy_lit or 0))
            elif _ma_info:
                _g["why"] = ("FY%d 并表%s（%s 完成、%s%% 控股）但营收 %s、总资产 %s 均未超过 30%% 阈值：按 9.0 第 3 项不触发「PE 中枢只用并表后样本」与 0.90 价格折让；扣非 PE 中枢使用近 5 年 %d 个月全样本（%.2f 倍），并表增量仅用于 5.5/成长性内生增速剔除（并表收入占 FY%d 营收增量 %.1f%%）" % (
                    _ma_fy or FY, _ma_info.get("target") or "标的", _ma_info.get("consolidation_date") or "—",
                    _ma_info.get("stake_pct") or 0,
                    ("%+.1f%%" % _ma_yoy_rev) if _ma_yoy_rev is not None else "缺口",
                    ("%+.1f%%" % _ma_yoy_ta) if _ma_yoy_ta is not None else "缺口",
                    len(pe_valid_pts), pe_center5 or 0, FY, (ma_rev_share_of_growth or 0) * 100))
            else:
                _g["why"] = "本财年无并表记录：PE 中枢使用近 5 年全样本，不涉及并表窗口"
    if dps_est:
        gaps.append({"item": "FY%d 年度分红方案未录入" % FY,
                     "why": "沿用 FY%d 常规 DPS ¥%.3f 估算可持续股息率、派息率、近 3 年覆盖与 D₁；年度方案披露后自动更新" % (div_fy_used, base_dps)})
    if guar_out is None:
        gaps.append({"item": "对外担保（并表外）无法拆分",
                     "why": "FY%d 仅取得担保总额 %s，无法拆分对合并范围内外主体的余额：按 0.2-7 不否决、标缺口，维度六“或有事项”不得满分" % (
                         FY, ("%.2f 亿元" % guar_total) if guar_total is not None else "缺口")})

    # 债/资产快照
    history_notes = "；".join("FY%d ¥%.2f" % (h["fy"], h["dps"] or 0) for h in div_hist[-6:])

    _dps_chg_txt = []
    for y_ in range(max(min(dps_by_fy), FY - 4), FY + 1):
        if y_ in dps_by_fy and (y_ - 1) in dps_by_fy and dps_by_fy[y_ - 1]:
            _dps_chg_txt.append("FY%d %.2f（%+.1f%%）" % (y_, dps_by_fy[y_], (dps_by_fy[y_] / dps_by_fy[y_ - 1] - 1) * 100))
    _hist_years = sorted(y_ for y_ in dps_by_fy if FY - 4 <= y_ <= FY)
    _divfcf_txt = "、".join("FY%d %.1f%%" % (y_, _pct(annual[y_]["div_total"], annual[y_]["fcf"]) or 0)
                            for y_ in last3 if y_ in annual)
    _shock_txt = ("FY%d 为%s，已去峰去谷取剩余正常年份中位数" % (FY, shock_fy)) if shock_fy else ("FY%d 非冲击年，不做去峰去谷调整" % FY)
    _split_note = (fetch.STATIC_DISCLOSURES.get("share_split_note", {}).get("values") or {}).get(FY) or "送转记录缺口"
    _coll_hist = "；".join("FY%d DPS %.2f%s" % (
        y_, dps_by_fy[y_], ("（%+.1f%%）" % ((dps_by_fy[y_] / dps_by_fy[y_ - 1] - 1) * 100)) if (y_ - 1) in dps_by_fy and dps_by_fy[y_ - 1] else "")
        for y_ in sorted(dps_by_fy) if FY - 4 <= y_ <= FY) or "近 5 年 DPS 未覆盖"
    _q_inc = inc.get(Q) or {}
    _q_cf = cf.get(Q) or {}
    _fy_int = sum(c["dps"] for c in div_comps if c["fy"] == FY and c.get("interim"))
    _fy_ann = sum(c["dps"] for c in div_comps if c["fy"] == FY and not c.get("interim"))
    _avg_np3 = _mean([annual[y].get("np") for y in last3 if annual[y].get("np") is not None])
    _div3_ratio = (div3 / _avg_np3 * 100.0) if _avg_np3 else None
    # 连续两年常规股息同比下降 >20%（卖出条款；只比较年度方案完整的年度）
    dps_yoy_last = []
    for y_ in sorted(dps_by_fy):
        if y_ not in complete_fy:
            continue
        if y_ - 1 in complete_fy and dps_by_fy[y_ - 1]:
            dps_yoy_last.append((y_, dps_by_fy[y_] / dps_by_fy[y_ - 1] - 1))
    two_year_div_drop = len(dps_yoy_last) >= 2 and all(x[1] < -0.20 for x in dps_yoy_last[-2:])
    _split_txt = "、".join("%s %s（%.1f 倍）" % (e_["ex_date"], e_.get("desc") or "", e_["factor"]) for e_ in _split_events) or "无送转"
    _split_label = ("近 10 年无送转，DPS 为实际派息" if not _split_events
                    else "DPS 已按送转复权至当前股本（%s）" % _split_txt)
    _ma_yoy_ta = None
    if _ma_fy and _ma_fy in annual and annual.get(_ma_fy - 1, {}).get("ta"):
        _ma_yoy_ta = (annual[_ma_fy]["ta"] / annual[_ma_fy - 1]["ta"] - 1) * 100.0
    _ma_yoy_rev = None
    if _ma_fy and _ma_fy in annual and annual.get(_ma_fy - 1, {}).get("rev"):
        _ma_yoy_rev = (annual[_ma_fy]["rev"] / annual[_ma_fy - 1]["rev"] - 1) * 100.0
    _payouts3 = [annual[y_].get("payout_ded") for y_ in last3 if annual[y_].get("payout_ded") is not None]
    _payout3_txt = ("%.1f%%–%.1f%%" % (min(_payouts3), max(_payouts3))) if _payouts3 else "缺口"
    _commit_pct_txt = ("%.0f%%" % commit_vals.get(FY)) if commit_vals.get(FY) is not None else "缺口"
    _hard_div_txt = ("FY%d 已触发硬卖出：连续 2 年常规股息同比降幅 >20%%" % FY) if two_year_div_drop else ("FY%d 未触发硬卖出（连续 2 年降幅 >20%%）" % FY)
    if ma_dominates:
        _g_share = ("占营收增量 %.0f%%" % (ma_rev_share_of_growth * 100)) if ma_rev_share_of_growth is not None else ("营收同比 %+.1f%%、并表收入贡献 %.2f 亿元" % (
            ((ma_rev_delta or 0) / (annual[FY - 1]["rev"] or 1)) * 100, (ma_rev_contrib_est or 0) / 1e8))
        _growth_note = ("增长与派息：近 3 年报告口径扣非 CAGR %+.1f%%、近 5 年 %+.1f%%；FY%d 营收增量中并购并表%s、并表增量约 %.2f 亿元（%d 个月），按 9.0/成长性规则剔除并表增量后 FY%d 内生扣非 %.2f 亿元、同比 %+.1f%%（估算）、近 3 年内生 CAGR %+.1f%% → 以内生增速判分，主业增长评 %d 分。近 3 年 DGR %+.1f%%、近 5 年 DGR %+.1f%%（均按复权 DPS）。" % (
            (ded_cagr3 or 0) * 100, (ded_cagr5 or 0) * 100, FY, _g_share,
            (ma_rev_contrib_est or 0) / 1e8, ma_contrib_months, FY, fy_ded_endog / 1e8,
            (fy_ded_endog_growth or 0) * 100, (ded_cagr3_endog or 0) * 100, _mg_e,
            (dgr3 or 0) * 100, (dgr5 or 0) * 100))
    else:
        _growth_note = ("增长与派息：近 3 年扣非 CAGR %+.1f%%、近 5 年 %+.1f%%；FY%d 并购并表增量未超过营收增量 50%%（或并表增量月份已结束），按报告口径扣非 CAGR 判分，主业增长评 %d 分。近 3 年 DGR %+.1f%%、近 5 年 DGR %+.1f%%（均按复权 DPS）。" % (
            (ded_cagr3 or 0) * 100, (ded_cagr5 or 0) * 100, FY, _mg_e,
            (dgr3 or 0) * 100, (dgr5 or 0) * 100))
    if _ma_info:
        if _ma_triggers30:
            _discount_note = ("并表完成不足 3 年（截至价格日 %s 已 %d 天），可建仓价乘 %.2f、不占降档台账" % (
                price_date, _ma_age_days or 0, consol_factor)) if consol_factor < 1 else ("并表完成已满 3 年，价格折让恢复 1.00（不占降档台账）")
            _pe_win_txt = ("PE 中枢只用首个含完整季度并表利润的报告期（%s，%s 公告）之后的 %d 个月度样本" % (
                _ma_first_full or "—", avail_of(_ma_first_full) if _ma_first_full else "—", len(pe_valid_pts)))
        else:
            _discount_note = "并表未导致营收/总资产变动 >30%，不乘 0.90、不占降档台账"
            _pe_win_txt = ("均未超过 30%% 阈值（按 9.0 第 3 项不限制 PE 窗口，中枢使用近 5 年 %d 个月全样本）；并表收入占 FY%d 营收增量 %.1f%%，仅用于 5.5 内生增速剔除" % (
                len(pe_valid_pts), FY, (ma_rev_share_of_growth or 0) * 100))
        _ma_note_long = ("并表（9.0 第 3 项）：%s %s%% 股份、%s%% 并表（%s 完成并纳入合并）；并表商誉 %.2f 亿元、总商誉 %.2f 亿元（占归母净资产 %.2f%%）；FY%d 少数股东损益 %.2f 亿元（占净利润 %.1f%%）、期末少数股东权益 %.2f 亿元。并表当年（FY%d）总资产 %s、营收 %s：%s；%s。" % (
            _ma_info.get("target") or "并表标的", _ma_info.get("stake_pct") or 0,
            _ma_info.get("control_ratio_pct") or 0, _ma_info.get("consolidation_date") or "—",
            _ma_info.get("goodwill_yi") or 0, (gw_cur or 0) / 1e8, gw_ratio_used or 0,
            FY, (incv(FY, "MINORITY_INTEREST") or 0) / 1e8,
            (incv(FY, "MINORITY_INTEREST") or 0) / ((fy_np or 0) + (incv(FY, "MINORITY_INTEREST") or 0)) * 100,
            ((bs.get(f"{FY}-12-31") or {}).get("MINORITY_EQUITY") or 0) / 1e8,
            _ma_fy or FY,
            ("%+.1f%%" % _ma_yoy_ta) if _ma_yoy_ta is not None else "缺口",
            ("%+.1f%%" % _ma_yoy_rev) if _ma_yoy_rev is not None else "缺口",
            _pe_win_txt, _discount_note))
    else:
        _ma_note_long = "无并表记录；PE 中枢使用近 5 年扣非 PE 月度中位数（未触发 0.90 价格折让）。"
    if _next_int:
        _next_tail = "FY%d 中期/前三季度已公告 ¥%.2f；若年度末期同步下调，FY%d 常规 DPS 可能低于 ¥%.2f，可持续股息率、DCF 与可建仓价将随之下修。" % (
            FY + 1, _next_int, FY + 1, norm_dps or 0)
    else:
        _next_tail = "%s；FY%d 年报披露后按新年度方案自动重算（当前基准：FY%d 常规 DPS ¥%.2f）。" % (
            _next_lbl, FY + 1, FY, norm_dps or 0)
    notes = [
        "仅覆盖 A 股：行情、估值、分红、K 线均为 A 股口径；总市值按 A 股收盘价 × 总股本 %.2f 亿股；不做港股/A+H 对照。" % (shares_now / 1e8),
        "一个股息数喂五处：可持续股息率、3%% 进入门槛、D₁、3%% 价格上限、第二章压力测试要维持的每股股息，全部使用「正常化常规股息」¥%.4f（FY%d 常规 DPS；%s）。" % (
            norm_dps or 0, FY, _shock_txt),
        "FCF 唯一口径 = 经营活动现金流净额 − 购建固定资产、无形资产和其他长期资产支付的现金；不对费用化研发做二次扣减；FY%d 研发总投入 %.2f 亿（费用化 %.2f + 资本化 %.2f，尾差 %.2f 亿，资本化率 %.1f%%），资本化部分不重复扣。覆盖倍数、0.2-2、9.0 分红质量折价、第二章压力测试全部使用同一口径。" % (
            FY, (fy_a.get("rd") or 0) / 1e8, (fy_a.get("rd_exp") or 0) / 1e8,
            (fy_a.get("rd_cap") or 0) / 1e8, ((fy_a.get("rd_exp") or 0) + (fy_a.get("rd_cap") or 0) - (fy_a.get("rd") or 0)) / 1e8,
            (fy_a.get("rd_cap_ratio") or 0) * 100),
        "分红锚、成长性、盈利稳定性、估值全部使用扣非归母口径；归母口径只作附注（FY%d 归母 %.2f 亿 / 扣非 %.2f 亿；非经常性损益 %.2f 亿）。" % (
            FY, (fy_np or 0) / 1e8, (fy_ded or 0) / 1e8, ((fy_np or 0) - (fy_ded or 0)) / 1e8),
        "品牌中药/中药 OTC 参数卡（14.2）：阿胶及系列产品（阿胶块、复方阿胶浆、桃花姬阿胶糕等）为利润与品牌核心，派息率 40%–70%%、风险溢价 4.0%%、g = min(DGR5, DGR3, 留存率×ROE, 3%%) 下限 0、研发只披露不判定（0.2-8 不适用）；本卡受 9.0「正常化常规股息 ÷ 3%%」硬上限约束，不可突破。",
        "主模型：中枢价 = 近 5 年扣非 PE 月度中位数 %.1f × 正常化扣非 EPS ¥%.3f = ¥%.2f；并表折让 %.2f × 分红质量折价 %.2f = ¥%.2f；%s；3%% 上限 ¥%.2f；取低 → 可建仓价 ¥%.2f（%s）。" % (
            pe_center5 or 0, norm_eps or 0, center_price or 0, consol_factor, divq_factor,
            (center_price or 0) * consol_factor * divq_factor,
            ("品牌中药卡备选「正常化 DPS ¥%.4f ÷ 近 10 年股息率中位 %.2f%% = ¥%.2f」" % (norm_dps or 0, yield_median10 or 0, card_yield_price)) if card_yield_price is not None
            else ("品牌中药卡「可持续股息 ÷ 近 10 年股息率中位」不可用（近 10 年 FY%d-FY%d 有扣非为负年份，不满足卡片适用条件）" % (ten_years[0], ten_years[-1])),
            cap_price or 0, buy_price or 0, buy_src or "—"),
        "股息 DCF 仅交叉验证：%s" % dcf.get("note"),
        "分红历史（%s）：%s；近 3 年分红/FCF %s；%s。DPS 变动：%s；%s。特别股息：%s（若有，则从可持续股息、DGR 与历史股息率样本中剔除）。FY%d 实际现金分红 %.2f 亿较 FY%d %.2f 亿 %+.1f%%（FY%d 每 10 股派 %.2f 元，含中期 %.2f + 年度 %.2f；同比按复权 DPS 为 %+.1f%%）。%s。" % (
            _split_label,
            "、".join("FY%d ¥%.2f" % (y_, dps_by_fy[y_]) for y_ in _hist_years),
            _divfcf_txt, _shock_txt, "、".join(_dps_chg_txt) or "缺口",
            _hard_div_txt,
            "无（FY%d 及以前各年度均为常规现金分红）" % FY if not special_years else ("、".join("FY%d" % y_ for y_ in sorted(special_years)) + "（已剔除）"),
            FY, (fy_div or 0) / 1e8, FY - 1, (annual[FY - 1].get("div_total") or 0) / 1e8,
            ((fy_div or 0) / (annual[FY - 1].get("div_total") or 1) - 1) * 100,
            FY, fy_dps * 10, _fy_int * 10, _fy_ann * 10,
            ((fy_dps / annual[FY - 1].get("dps") - 1) * 100) if (annual[FY - 1].get("dps") and fy_dps) else 0,
            _next_lbl),
        _growth_note,
        "挂单下沿：近 10 年（%s 起）每年最低收盘价中第二低者 ¥%.2f（%s 年都曾交易到；最低 ¥%.2f 仅 %s 年单独到过，不算；收盘价口径）→ 下沿以下档取消。%s，历史价格%s、也不含分红除息。" % (
            ten_start[:4], lower_bound or 0, "、".join(lower_bound_years),
            lows_sorted[0][1] if lows_sorted else 0, lows_sorted[0][0] if lows_sorted else "—", _split_note,
            "无需复权" if not _split_events else "已按送转折算至当前股本"),
        "动态更新：行情、财务报告、分红、K 线、10Y 国债、CPI、公告按 TTL 自动刷新；FY 切换（新年度年报公告后）自动重算正常化 DPS/EPS、DCF、评分与可建仓价；年度静态常量（受限资金/对外担保/研发投入合计与资本化/集采/分红承诺/质押/客户集中度/送转/并表/大额存单与定期存款）需在年报后补录，未补录时在 asof.static_pending 中逐项提示并按缺口处理。",
        "交叉核对：FY%d 营收 %.2f 亿、归母 %.2f 亿、扣非 %.2f 亿、OCF %s 亿、购建长期资产 %.2f 亿、研发 %.2f 亿（资本化 %.2f 亿）、现金分红 %.2f 亿、受限资金 %.2f 亿、担保总额 %s 亿，均为年报口径并与报表缓存一致；最新报告期 %s（累计）营收 %.2f 亿、归母 %.2f 亿、扣非 %.2f 亿、OCF %s 亿。" % (
            FY, (fy_rev or 0) / 1e8, (fy_np or 0) / 1e8, (fy_ded or 0) / 1e8,
            ("%.2f" % ((fy_ocf or 0) / 1e8)) if fy_ocf is not None else "缺口",
            (fy_capex or 0) / 1e8, (fy_a.get("rd") or 0) / 1e8, (fy_a.get("rd_cap") or 0) / 1e8,
            (fy_div or 0) / 1e8, (restricted or 0) / 1e8,
            ("%.2f" % guar_total) if guar_total is not None else "缺口",
            Q, (_q_inc.get("TOTAL_OPERATE_INCOME") or 0) / 1e8,
            (_q_inc.get("PARENT_NETPROFIT") or 0) / 1e8,
            (_q_inc.get("DEDUCT_PARENT_NETPROFIT") or 0) / 1e8,
            ("%.2f" % ((_q_cf.get("NETCASH_OPERATE") or 0) / 1e8)) if _q_cf.get("NETCASH_OPERATE") is not None else "缺口"),
        "资本配置强度（3.5，只披露）：%s" % _cap_alloc_note,
        "近 1 年高点 %.2f（前复权，%s），现价回撤 %.1f%%；回撤只记录已实现事实，不外推，也不因回撤下调或上调可建仓价。" % (
            high_1y or 0, hi_1y[0] if hi_1y else "—", drawdown or 0),
        _ma_note_long,
        "集采：%s；近 5 年分红是否维持：%s；核心阿胶产品（阿胶块、复方阿胶浆、桃花姬阿胶糕等）不在集采范围（年报无集采/带量采购相关表述）。集采品种收入占比 %s（%s）；%s，归入「其他成熟医药」（该归类使受集采的 0.2-3、5.5 第 3 行直接剔除与第 5 行套餐一情景均不触发，结论方向偏乐观）；院外零售按套餐二 C2 做数值压力测试（以医药工业整体为敞口代理，偏保守）；集采 A/B 只作定性、不算覆盖倍数、不据此降档。" % (
            _coll_txt, _coll_hist,
            ("%.2f%%" % coll_ratio_fy) if coll_ratio_fy is not None else "未披露",
            _coll_share_note + "；" + _coll_seg_note,
            "低于 20% 阈值" if _coll_lt20 else ("≥20%，应按受集采口径重判" if coll_ratio_fy is not None else "未披露，按其他成熟医药处理")),
        "分红承诺：公司章程规定现金分红政策（FY%d 年报确认利润分配方案严格按照章程执行、分红标准和比例明确清晰；章程原文比例未在年报逐字披露，按证监会监管指引最低现金分红比例口径记录承诺下限：%s），价格日前无《未来三年股东回报规划》专项公告；FY%d–FY%d 实际累计分红 %.2f 亿元、占三年年均归母 %.1f%%；近 3 年扣非派息率 %s（均超品牌中药区间上限 70%%，见预警）。%s" % (
            FY,
            _commit_pct_txt, last3[0], last3[-1], div3 / 1e8, _div3_ratio or 0,
            _payout3_txt, _next_tail),
        "信息缺口处理：未披露/未取得指标按规则不参与一票否决与评分；多数缺口（集采拆分、销量与需求、销售费用中位数、医保信用、质押平仓线）缺少的是负面证据，方向偏乐观；一致预期轨迹、同业历史序列主要影响回看，方向不定。",
    ]
    # 卖出（第十一章）
    ocf_np_2y = all((annual[y].get("ocf_ni") or 1) < 0.5 for y in (FY, FY - 1))
    ded_np_2y = all((annual[y].get("ded_ratio") or 100) < 60 for y in (FY, FY - 1))
    _veto_hit_txt = "、".join(v["k"] for v in veto_hits) if veto_hits else "0 项"
    hard_sell = [
        {"t": "伪高股息 / 伪收息筛查任一命中（0.2 十项）", "hit": len(veto_hits) > 0,
         "d": "当前命中 %s；后续季报/年报若触发即清仓" % _veto_hit_txt},
        {"t": "连续 2 年常规股息同比下降 >20%", "hit": two_year_div_drop,
         "d": "最近两年同比：%s → %s" % (
             "、".join("FY%d %+.1f%%" % (y_, c * 100) for y_, c in dps_yoy_last[-2:]),
             "触发" if two_year_div_drop else "未触发")},
        {"t": "核心品种集采失标或续标价再降 >40% 且无替代（仅受集采影响标的；OTC 口径：主力品种医保支付标准连续两次下调且无新品接续）", "hit": hard_coll_sell,
         "d": "集采收入占比 %s（按%s处理）；%s；失标=%s、续标降幅>40%%=%s；替代品种接续=%s；核心 OTC 无医保支付标准连续下调证据" % (
             coll_ratio_disp, "受集采影响" if affected_by_coll else "其他成熟医药", _coll_txt,
             "是" if coll_lost else "否", "是" if coll_reprice_cut40 else "否",
             "未披露（按缺口不触发）")},
        {"t": "审计意见变为非标准无保留", "hit": audit_nonstd,
         "d": "；".join(audit_txt) + ("（存在缺口，按缺口不触发）" if audit_missing else "")},
        {"t": "扣非/归母 <60% 且持续 2 年", "hit": ded_np_2y,
         "d": "最近两年：FY%d %.1f%%、FY%d %.1f%% → %s" % (
             FY - 1, (annual[FY - 1].get("ded_ratio") or 0), FY, (fy_a.get("ded_ratio") or 0),
             "触发" if ded_np_2y else "未触发")},
        {"t": "经营现金流净额 / 净利润 <0.5 且持续 2 年", "hit": ocf_np_2y,
         "d": "最近两年 OCF/归母：FY%d %.2f、FY%d %.2f" % (
             FY - 1, annual[FY - 1].get("ocf_ni") or 0, FY, fy_a.get("ocf_ni") or 0)},
        {"t": "医保信用严重失信 / 暂停挂网 / 立案调查 / 重大质量处罚", "hit": bool(_major_risk_hits),
         "d": "近 12 个月否决级风险 %d 条、其他处罚/警示/召回/失信 %d 条（仅扣分）、近 12 个月质量/召回 %d 条（近 5 年 %d 条）→ %s" % (
             len(_major_risk_hits), len(_minor_risk_hits), len(recall_hits), len(recall_60),
             "触发" if _major_risk_hits else "未触发")},
    ]
    _fcf2 = [(y_, annual[y_].get("fcf")) for y_ in (FY - 1, FY)]
    _fcf2_neg = all((v is not None and v < 0) for _, v in _fcf2)
    _rd_down2 = bool(FY - 2 in annual and annual[FY].get("rd") and annual[FY - 1].get("rd") and annual[FY - 2].get("rd")
                     and annual[FY]["rd"] < 0.90 * annual[FY - 1]["rd"] and annual[FY - 1]["rd"] < 0.90 * annual[FY - 2]["rd"])
    _payout_up = bool(FY - 1 in annual and payout_ded is not None and annual[FY - 1].get("payout_ded") is not None
                      and payout_ded > annual[FY - 1]["payout_ded"])
    soft_sell = [
        {"t": "可持续股息率 <3%", "hit": bool(sustain_yield is not None and sustain_yield < 3.0),
         "d": "当前 %.2f%%（正常化 DPS ¥%.3f ÷ 现价 ¥%.2f）→ %s" % (
             sustain_yield or 0, norm_dps or 0, price,
             "触发" if (sustain_yield is not None and sustain_yield < 3.0) else "未触发")},
        {"t": "派息率超子行业上限 10pp 以上 且 FCF 连续 2 年为负", "hit": bool(payout_ded and payout_ded > META["payout_hi"] * 100 + 10 and _fcf2_neg),
         "d": "派息率 %.1f%%（阈值 >%.0f%%=%s）；近 2 年 FCF：%s（连续为负=%s）→ %s" % (
             payout_ded or 0, META["payout_hi"] * 100 + 10,
             "是" if (payout_ded or 0) > META["payout_hi"] * 100 + 10 else "否",
             "、".join("FY%d %s" % (y_, ("%.2f" % (v / 1e8)) if v is not None else "缺口") for y_, v in _fcf2),
             "是" if _fcf2_neg else "否",
             "触发" if (payout_ded and payout_ded > META["payout_hi"] * 100 + 10 and _fcf2_neg) else "未触发")},
        {"t": "研发总投入绝对额连续 2 年下降 ≥10% 且派息率同时上升", "hit": bool(_rd_down2 and _payout_up and False),
         "d": "品牌中药/中药 OTC 不适用本条；仍披露：研发总投入 %s、派息率 %.1f%%（较上年%s）" % (
             "→".join("%.2f 亿" % ((annual[y_].get("rd") or 0) / 1e8) for y_ in (FY - 2, FY - 1, FY) if y_ in annual),
             payout_ded or 0, "上升" if _payout_up else "未上升")},
        {"t": "行业景气进入明确下行周期（治疗领域被集采全面覆盖 / 个账改革冲击）", "hit": False,
         "d": "集采收入占比 %s（按其他成熟医药处理）；核心 OTC 为零售、未进入集采；治疗领域需求连续负增长序列未取得（缺口）" % coll_ratio_disp},
    ]
    quarterly = [
        "本季度是否收到交易所问询函 / 监管函 / 药监或医保处罚（区分主体与规模）？",
        "本季度大股东是否有新增大额质押或减持？",
        "本季度经营现金流 / 净利润是否 <0.5？",
        "本季度可持续股息率是否仍 >3%？",
        "本季度核心品种是否被纳入新一批集采，或续标价格是否下行？",
        "本季度研发总投入绝对额是否下降、资本化率是否上升、派息率是否同时抬升？",
        "本季度北向 + 公募是否连续两季大幅减持、机构家数是否骤降（只记录归因，不自动减仓）？",
        "本季度日均成交额是否仍 >3000 万？",
        "FY%d 年度分红方案是否下调？若 FY%d 常规 DPS 低于 %.2f，重新评估正常化股息、3%% 上限价与可建仓价。" % (
            FY + 1, FY + 1, norm_dps or 0),
    ]

    if terminated:
        # 一票否决：不打分、不出可建仓价与分档；快照内所有买入价格字段一并清空，避免前端/下游误读
        buy_price = None
        buy_src = None
        gap_to_buy = None
        tr_n = 0
        tranches = []
        valuation.update({"buy_price": None, "buy_src": None, "model_detail": None,
                          "valuation_drop": False,
                          "dcf": {"valid": False, "d1": None, "r": None, "g": None, "iv": None,
                                  "rg": None, "note": "一票否决终止分析：不计股息折现"}})

    # 组装快照
    degraded = fetch.degraded_sources()
    generated = time.strftime("%Y-%m-%d %H:%M", time.localtime())
    snap = {
        "index": {"id": META["id"], "name": META["name"], "code": META["code"],
                  "industry": META["industry"], "scene": META["scene"],
                  "tagline": "医药收息 · 品牌中药/中药 OTC · 质量 80 + 买点 20 · 扣非 PE 中枢（受 3% 股息率上限约束）"},
        "asof": {"price_date": price_date,
                 "price_time": (qtime[8:10] + ":" + qtime[10:12]) if len(qtime) >= 12 else None,
                 "report_period": Q, "report_kind": by_date.get(Q, {}).get("kind") or Q,
                 "report_notice": q_notice, "fy": FY, "generated_at": generated,
                 "degraded": degraded, "static_pending": static_pending},
        "hero": {
            "price": _r(price, 2), "pct": _r(q.get("pct"), 2), "chg": _r(q.get("chg"), 2),
            "mktcap_yi": _r(q.get("mktcap_total_yi"), 1), "pb": _r(cur_pb, 2),
            "pe_ded": _r(cur_pe, 2), "pe_quote": _r(q.get("pe_ttm"), 2),
            "yield": _r(sustain_yield, 2), "dps": _r(norm_dps, 4),
            "ttm_yield": _r(ttm_yield, 2), "ttm_dps": _r(ttm_dps, 4),
            "avg3_yield": _r(avg3_yield, 2),
            "payout_ded": _r(payout_ded, 1), "payout_np": _r(payout_np, 1),
            "buy_price": _r(buy_price, 2), "buy_src": buy_src,
            "gap_to_buy": _r(gap_to_buy, 2),
            "center_price": _r(center_price, 2),
            "cap_price": _r(cap_price, 2),
            "lower_bound": _r(lower_bound, 2), "lower_bound_years": lower_bound_years,
            "p52_low": _r(low_1y, 2), "p52_high": _r(high_1y, 2),
            "tranches": tranches, "tranches_n": tr_n, "tranches_nominal": tr_n_nominal,
            "sell15_price": _r(price * 1.15, 2) if price else None,
            "step": _r(step * 100, 1),
            "step_basis": "近 1 年化波动 %.1f%% ÷ √12" % (vol_1y or 0),
        },
        "verdict": {
            "tier": tier, "tone": tone, "tier_txt": tier_txt,
            "terminated": terminated, "term_reason": term_reason,
            "quality": quality_out, "quality_max": quality_max,
            "buy_score": buy_out, "buy_max": buy_max,
            "downgrades": downgrades, "down_n": total_down,
            "can_buy": bool(not terminated and plan > 0 and buy_price is not None and price <= buy_price
                            and not low_val_trap and not first_below_lb and not over_downgrade),
            "trigger_n": n_trig_55, "warnings": warnings,
            "gate_yield": gate_yield, "gate_growth": gate_growth, "vol_block": bool(vol_1y and vol_1y > 40),
            "overheat": overheat, "low_val_trap": low_val_trap,
            "over_downgrade": over_downgrade, "first_below_lb": first_below_lb,
            "gw_cap5": gw_cap5, "div_over2_block": div_over2_block,
        },
        "checks": checks,
        "core": core,
        "dividend": {
            "fy": FY, "dps": _r(fy_dps, 4), "div_fy_used": div_fy_used, "dps_est": dps_est,
            "norm_dps": _r(norm_dps, 4),
            "yield": _r(sustain_yield, 2), "ttm_yield": _r(ttm_yield, 2),
            "ttm_dps": _r(ttm_dps, 4), "avg3_yield": _r(avg3_yield, 2),
            "payout_ded": _r(payout_ded, 1), "payout_np": _r(payout_np, 1),
            "div_total_yi": _r((fy_div or 0) / 1e8, 2), "ded_yi": _r((fy_ded or 0) / 1e8, 2),
            "np_yi": _r((fy_np or 0) / 1e8, 2),
            "dgr5": _r((dgr5 or 0) * 100, 1), "dgr3": _r((dgr3 or 0) * 100, 1),
            "cpi5": _r(cpi5_comp, 2), "cpi12": _r(cpi_last[1], 1) if cpi_last and cpi_last[1] is not None else None,
            "cont_years": cont_years,
            "after_tax": {"y1": _r(sustain_yield, 2), "m1y": _r((sustain_yield or 0) * 0.90, 2), "m1": _r((sustain_yield or 0) * 0.80, 2)},
            "history": div_hist,
            "cum_div_yi": _r(cum_div_yi, 1),
            "commit": {
                "pct": commit_vals.get(FY),
                "note": ("《股东分红回报规划》（现行 2024–2026 年，与 2021–2023 年规划一致）与公司章程：任意三个连续会计年度累计现金分红 ≥ 该三年年均可分配利润的 %s（每年 ≥10%%）；FY%d–FY%d 实际累计分红 %.2f 亿元、占三年年均归母 %.1f%%；近 3 年扣非派息率 %s；下调年份：%s" % (
                    _commit_pct_txt, last3[0], last3[-1], div3 / 1e8, _div3_ratio or 0, _payout3_txt,
                    "、".join("FY%d" % y_ for y_ in recent_cuts) or "无")),
            },
            "comps": [{"fy": c["fy"], "period": c["period"], "dps": _r(c["dps"], 3),
                       "interim": c.get("interim"), "ex_date": c.get("ex_date")} for c in
                      sorted(div_comps, key=lambda x: x["period"], reverse=True)][:16],
        },
        "coverage": coverage,
        "valuation": valuation,
        "score": {"groups": [] if terminated else groups, "items": [] if terminated else items,
                  "quality": quality_out, "quality_max": quality_max,
                  "quality_raw": None if terminated else quality, "buy": buy_out, "buy_max": buy_max},
        "profit": {
            "ttm": ttm, "history": profit_hist,
            "growth": {"rev_cagr3": _r((rev_cagr3 or 0) * 100, 1), "rev_cagr5": _r((rev_cagr5 or 0) * 100, 1),
                       "ded_cagr3": _r((ded_cagr3 or 0) * 100, 1), "ded_cagr5": _r((ded_cagr5 or 0) * 100, 1),
                       "fy_ded_growth": _r((fy_ded / annual[FY - 1]["ded"] - 1) * 100, 1) if FY - 1 in annual and annual[FY - 1].get("ded") else None,
                       "ded_cagr3_endog": _r((ded_cagr3_endog or 0) * 100, 1) if ded_cagr3_endog is not None else None,
                       "fy_ded_endog_growth": _r((fy_ded_endog_growth or 0) * 100, 1) if fy_ded_endog_growth is not None else None,
                       "fy_ded_endog_yi": _r(fy_ded_endog / 1e8, 2) if fy_ded_endog is not None else None,
                       "ma_dominates": ma_dominates,
                       "main_growth_score": _mg_e,
                       "ma_contrib_yi": _r((ma_rev_contrib_est or 0) / 1e8, 2) if ma_rev_contrib_est is not None else None,
                       "ma_contrib_months": int(ma_contrib_months),
                       "ma_rev_share_of_growth": _r((ma_rev_share_of_growth or 0) * 100, 1) if ma_rev_share_of_growth is not None else None,
                       "dgr5": _r((dgr5 or 0) * 100, 1), "dgr3": _r((dgr3 or 0) * 100, 1)},
            "consensus": {"orgs": cons.get("orgs"), "buy": cons.get("buy"),
                          "years": cons.get("years"),
                          "cagr": _r((cons_cagr or 0) * 100, 2) if cons_cagr is not None else None,
                          "valid": cons_valid,
                          "note": ((("有效一致预期：%s 家机构预测；" if cons_valid else "仅 %s 家机构预测（不构成一致预期）；") + "以 %sA EPS %.3f → %sE EPS %.3f 计算 CAGR %+.1f%%；扣非口径未单独披露，按归母近似。") % (
                              cons.get("orgs") or "—", cons_y0 or "—",
                              ((cons.get("eps") or {}).get(cons_y0) if cons_y0 in (cons.get("eps") or {}) else (cons.get("eps") or {}).get(str(cons_y0))) or 0,
                              cons_y1 or "—",
                              ((cons.get("eps") or {}).get(cons_y1) if cons_y1 in (cons.get("eps") or {}) else (cons.get("eps") or {}).get(str(cons_y1))) or 0,
                              (cons_cagr or 0) * 100))},
            "single_q": [{"q": x["q"], "rev_yoy": x.get("rev_yoy"), "ded_yoy": x.get("ded_yoy")} for x in sq_last4],
            "segments": segments,
            "customer": safety["customer"],
            "nonrec": {"fy": _r(((fy_np or 0) - (fy_ded or 0)) / 1e8, 2),
                       "items": ("%.2f 亿元（归母 − 扣非）：主要为政府补助、公允价值变动、理财收益及处置损益等；明细见年报附注，未逐项录入本面板" % (((fy_np or 0) - (fy_ded or 0)) / 1e8))},
        },
        "safety": safety,
        "events": {"reports": ev_rep, "dividends": ev_div, "announcements": anns_all[:14]},
        "peers": peers,
        "sell": {"hard": hard_sell, "soft": soft_sell, "quarterly": quarterly},
        "gaps": gaps,
        "notes": notes,
    }
    return _clean(snap)


def _clean(obj):
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(x) for x in obj]
    if isinstance(obj, str):
        # 展示层统一清理：不出现「计划金额/金额」字样；修正格式化残留的 %%
        return (obj.replace("%%", "%").replace("计划金额", "档位")
                .replace("采购金额", "采购额").replace("以金额列示", "以价值量列示")
                .replace("资本化金额", "资本化支出").replace("罚款金额", "罚款规模")
                .replace("金额", "额度").replace("采购额度", "采购额")
                .replace("以额度列示", "以价值量列示").replace("资本化额度", "资本化支出"))
    return obj


def main():
    s = build()
    v = s["verdict"]
    print("asof", s["asof"]["price_date"], "|", v["tier"], "| quality", v["quality"], "/", v["quality_max"],
          "| buy", v["buy_score"], "/", v["buy_max"], "| buy_price", s["hero"]["buy_price"],
          "| tranches", s["hero"]["tranches_n"], "| yield", s["hero"]["yield"], "| trigger55", v["trigger_n"])


if __name__ == "__main__":
    main()
