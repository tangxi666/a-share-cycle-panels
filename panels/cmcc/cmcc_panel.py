#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中国移动（600941.SH）· 收息规则面板 · 计算层

定位：不预测股价，不做 DCF/DDM/PEG/目标价。只回答三件事：
  1) 是不是好公司（质量分 70：股息与分红 / 现金流覆盖 / 盈利与成长 / 财务安全）
  2) 现在贵不贵（可建仓价 = 三锚取低 × 覆盖折价；合理股价范围 = 历史估值分布区间）
  3) 结论档位（4% 闸门 → 一票否决 → 质量分 → 买点分 30）

关键口径（全部自动抓取，无人工确认字段）：
  · 报表用港股合并报表（人民币、科目完整、历史 1999 年至今）；A 股报表用于扣非 / 毛利率 / 公告日
  · TTM = 本期累计 + 上一年年报 − 上年同期累计（季报/半年报滚动）；年报即全年
  · 可持续 DPS = 最近一个"完整财政年度"（中期 + 末期均已宣告）的常规每股股息（剔除特别股息）
      - dps_cny：公司宣告的人民币口径（港股公告），用于派息率 / DGR 拆分
      - dps_a  ：A 股实际到手人民币（东财分红明细），用于 A 股股息率与股息率锚
      - dps_hkd：港元口径（港股公告），仅用于汇率中性的 DGR / 分红同比，不展示
  · FCF_覆盖 = 经营现金流净额 − |购建固定资产| − |偿还融资租赁|（租赁本金来自港股现金流量表"偿还融资租赁"）
  · 覆盖倍数 cov = ΣFCF / Σ分红（>1 表示 FCF 能覆盖分红；与"分红/FCF"互为倒数）
  · 正常化 EBITDA = 经营溢利 + 折旧与摊销（港股利润表口径。经营溢利本身已在利息收入、
    融资成本、溢利其他项目之上：经营溢利 + 利息收入 + 溢利其他项目 − 融资成本 = 除税前溢利，
    故不再加减利息收支；溢利其他项目 = 投资收益 / 公允价值变动 / 铁塔权益法损益 / 处置等）
  · EV（A 股口径，只买 A 股）= A 股收盘价 × 总股本 + 有息负债(含租赁负债) + 少数股东权益
        − 现金及等价物 − 短期存款 − 中长期存款 − 中国铁塔股权市值（EBITDA 不含铁塔权益法收益）
        锚的股权价值中再把中国铁塔股权市值加回（27.93% ≈ 49.15 亿股 × 铁塔股价，2018-08 上市前为 0）
  · 三锚：股息率锚、EV/EBITDA 锚、绝对上限（DPS / max(10Y+1%, 4%)）→ 取低 → 覆盖偏紧 ×0.95
  · 合理股价范围：股息率法（P20/P80 股息率）与 EV/EBITDA 法（P20/P80 倍数）分别给区间，能交集取交集
  · 一票否决 4 条；审计意见无稳定结构化接口 → 明确列为数据缺口（不评分、不参与否决）
"""

import bisect
import json
import math
import os
import sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fetch  # noqa: E402

# ------------------------------------------------------------------ 配置（慢变量）
META = {
    "id": "cmcc", "name": "中国移动", "code": "600941",
    "code_tower": "00788", "market": "A",
}
TOWER_STAKE_SHARES = 4_915_095_371      # 中移通信持有中国铁塔 27.93%（2025 年报关联交易公告）
GATE_FLOOR = 0.04                       # 4% 闸门 / 绝对上限下限
TENOR_SPREAD = 0.01                     # 绝对上限：10Y 国债 + 1pct

# 历史股本（仅用于 EV 历史序列与往年派息率；来源：年报股本数 / 期权行权公告）
SHARES_HIST = [
    ("1997-10-23", 20_475_482_897, 0),            # 仅 H 股
    ("2022-01-05", 21_378_250_764, 902_767_867),  # A 股上市（含绿鞋后）
    ("2025-12-31", 21_644_606_612, 902_767_867),  # 2025 年末（期权行权后）
    ("2026-12-30", 21_707_718_514, 902_767_867),  # 当前
]

# 静态口径提示（年报文本 / 公告，非评分字段）
STATIC_NOTES = [
    "2024 年起公司将部分 5G 相关设备折旧年限由 7 年调整为 10 年（一次性会计估计变更），"
    "2024–2025 年折旧摊销与利润的同比口径受影响；本面板不做重述，评分中的利润率用前两年均值对照、ROE 用 5 年均值平滑。",
    "只覆盖 A 股（600941）：股息率与股息率历史自 2022-09 起（首个滚动 12 个月含两次派息的时点）；"
    "EV/EBITDA 序列自 A 股上市（2022-01-05）起，不借用其他市场数据补样本，样本偏短已注明。",
    "分红币种：公司按港元宣告、同时给出人民币等值；A 股实际到手人民币按股东会/派息日汇率折算"
    "（如 2025 年末期 A 股 2.2012 元 vs 公司公告人民币等值 2.276 元）。A 股股息率用 A 股实际到手口径。",
]

# 审计意见无法自动结构化获取；其余"半自动字段"已按调研结论放弃或替代
DROPPED_FIELDS = [
    "审计意见（年报 PDF 文本，无稳定结构化接口）→ 不评分，否决第 4 条仅核监管公告部分",
    "受限货币资金 / 财务公司存款明细 → 现金口径保守取「现金及等价物 + 短期存款 + 中长期存款」",
    "铁塔租赁费、关联交易占比 → 不评分（改以铁塔股权市值进入 EV）",
    "ARPU / 用户数 / 5G 渗透 / 分部经营利润 / CAPEX 指引 / 分红承诺原文 → 不纳入",
]

REG_KEYWORDS = ["立案", "行政处罚", "监管措施", "警示函", "问询函", "监管工作函",
                "关注函", "责令改正", "通报批评", "公开谴责", "纪律处分"]


# ------------------------------------------------------------------ 小工具
def _q(vals, q):
    """分位数（线性插值，与 numpy percentile 默认一致）。"""
    v = sorted(x for x in vals if x is not None)
    n = len(v)
    if n == 0:
        return None
    if n == 1:
        return v[0]
    pos = (n - 1) * q
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def _div(a, b, nd=1):
    if a is None or b in (None, 0):
        return None
    return round(a / b, nd)


def _pct(a, b, nd=1):
    if a is None or b in (None, 0):
        return None
    return round((a / b - 1) * 100, nd)


def _cagr(v0, v1, n):
    if v0 is None or v1 is None or n <= 0 or v0 <= 0 or v1 <= 0:
        return None
    return (v1 / v0) ** (1.0 / n) - 1


def _r(x, nd=2):
    if x is None:
        return None
    return round(x, nd)


def _f(x, nd=1, mul=1.0, suffix=""):
    """格式化读数：None → '—'，避免缺数据时 f-string 抛 TypeError。"""
    if x is None:
        return "—"
    return f"{x * mul:.{nd}f}{suffix}"


def _sgn(x, nd=1, mul=100.0, suffix="%"):
    if x is None:
        return "—"
    return f"{x * mul:+.{nd}f}{suffix}"


def _fmt_time(ts):
    """腾讯行情时间 → 'YYYY-MM-DD HH:MM:SS'（A 股为 20261230143640，H 股为 2026/12/30 14:21:36）。"""
    if not ts:
        return ""
    s = str(ts).strip()
    if "/" in s:
        return s.replace("/", "-")
    if len(s) >= 14 and s[:14].isdigit():
        return f"{s[0:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}:{s[12:14]}"
    return s


_LIVE_SHARES = None      # build() 写入 (price_date, 总股本, A 股股本)：跨年后为历史序列续接最新股本


def _shares_for(date_str):
    hist = list(SHARES_HIST)
    if _LIVE_SHARES and _LIVE_SHARES[0] > hist[-1][0]:
        hist.append(_LIVE_SHARES)
    out = hist[0]
    for d, tot, a in hist:
        if date_str >= d:
            out = (d, tot, a)
    return out[1], out[2]


def _dod(st):
    """{'dates': [...], 'items': {name: [v...]}} → {date: {name: v}}。"""
    out = {}
    for i, d in enumerate(st["dates"]):
        out[d] = {nm: vals[i] for nm, vals in st["items"].items()}
    return out


def _asof(series, d):
    """series: [(date_str, value), ...] 升序；返回 <= d 的最后一个值。"""
    if not series:
        return None
    i = bisect.bisect_right([x[0] for x in series], d) - 1
    return series[i][1] if i >= 0 else None


# ------------------------------------------------------------------ 主计算
def build():
    data = fetch.load_all()
    q = data["quote"]
    for k in ("a", "tower"):
        if not q.get(k) or q[k].get("price") is None:
            raise RuntimeError(f"行情数据缺失（{k}），无法计算 {META['name']} 面板；请检查 fetch 缓存")
    aq, tq = q["a"], q["tower"]
    hq = q.get("h") or {}

    P_A, P_T = aq["price"], tq["price"]
    # 行情时间 → 价格日
    ts = aq.get("time") or ""
    price_date = f"{ts[0:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 and ts[:8].isdigit() else \
        str(hq.get("time") or "")[:10].replace("/", "-")
    if len(price_date) != 10:
        raise RuntimeError("行情时间字段异常，无法确定价格日")
    # 总股本 / A 股股本：H 行情带的总股本与 A 股口径一致；H 缺失时用 A 行情总股本兜底
    total_now = int(hq.get("shares_total") or aq.get("shares_total_a") or 0)
    if total_now <= 0:
        raise RuntimeError("总股本缺失，无法计算 EV")
    h_now = int(hq.get("shares_h") or 0)
    a_now = int(aq.get("shares_a") or 0) or (total_now - h_now)
    if a_now + h_now != total_now:                    # 行情字段异常时按总股本倒算
        if 0 < h_now < total_now:
            a_now = total_now - h_now
    global _LIVE_SHARES
    _LIVE_SHARES = (price_date, total_now, a_now)

    # 汇率（外管局中间价，取 ≤ price_date 的最后一天）
    fx_map = data["fx"]
    fx_dates = sorted(fx_map.keys())
    fx_i = bisect.bisect_right(fx_dates, price_date) - 1
    if fx_i < 0:
        raise RuntimeError(f"汇率数据缺失（无 ≤ {price_date} 的港元兑人民币中间价），无法计算 EV/铁塔股权市值")
    fx_date = fx_dates[fx_i]
    FX = fx_map[fx_date]

    inc = _dod(data["statements"]["income"])
    cf = _dod(data["statements"]["cashflow"])
    bs = _dod(data["statements"]["balance"])
    a_main = data["a_main"]
    a_by_date = {r["date"]: r for r in a_main}

    today = price_date

    def _avail(dt):
        """报告期可得日：优先取 A 股定期报告公告日；缺失时按法定披露截止日保守估计。"""
        r = a_by_date.get(dt)
        if r and r.get("notice"):
            return r["notice"]
        if dt.endswith("03-31"):
            return f"{dt[:4]}-04-30"
        if dt.endswith("06-30"):
            return f"{dt[:4]}-08-31"
        if dt.endswith("09-30"):
            return f"{dt[:4]}-10-31"
        return f"{int(dt[:4]) + 1}-04-30"

    # ---------------- 1) 年度序列
    years = sorted(d[:4] for d in inc if d.endswith("12-31") and d <= today
                   and inc[d].get("营运收入") is not None and _avail(d) <= today)
    FY = int(years[-1])                                  # 最新完整年报年度

    def incv(fy, name):
        return inc.get(f"{fy}-12-31", {}).get(name)

    def cfv(fy, name):
        return cf.get(f"{fy}-12-31", {}).get(name)

    def bsv(fy, name):
        return bs.get(f"{fy}-12-31", {}).get(name)

    annual = {}
    for y in years:
        fy = int(y)
        rev = incv(fy, "营运收入")
        op = incv(fy, "经营溢利")
        da = incv(fy, "折旧与摊销")
        ii = incv(fy, "利息收入")
        fc = incv(fy, "融资成本")
        oth = incv(fy, "溢利其他项目")
        np_ = incv(fy, "股东应占溢利")
        ocf = cfv(fy, "经营业务现金净额")
        capex = cfv(fy, "购建固定资产")
        lease = cfv(fy, "偿还融资租赁")
        ebitda = (op + da) if None not in (op, da) else None
        fcf = (ocf - abs(capex or 0) - abs(lease or 0)) if ocf is not None else None
        annual[fy] = {
            "rev": rev, "op": op, "da": da, "int_inc": ii, "fin_cost": fc, "other": oth,
            "np": np_,
            "ebitda": ebitda, "ocf": ocf, "capex": abs(capex) if capex is not None else None,
            "lease": abs(lease) if lease is not None else None, "fcf": fcf,
            "cash": bsv(fy, "现金及等价物"), "st_dep": bsv(fy, "短期存款") or 0,
            "lt_dep": bsv(fy, "中长期存款") or 0,
            "debt": (bsv(fy, "长期贷款") or 0) + (bsv(fy, "短期贷款") or 0)
                    + (bsv(fy, "融资租赁负债(流动)") or 0)
                    + (bsv(fy, "融资租赁负债(非流动)") or 0),
            "minority": bsv(fy, "少数股东权益") or 0,
            "equity": bsv(fy, "股东权益"), "goodwill": bsv(fy, "商誉") or 0,
            "assets": bsv(fy, "总资产"), "liab": bsv(fy, "总负债"),
        }

    # ---------------- 2) 最新报告期（TTM）
    q_dates = sorted(d for d in inc if d <= today and inc[d].get("营运收入") is not None
                     and _avail(d) <= today)
    Q = q_dates[-1]                                     # 最新报告期（如 2026-09-30）
    qy, qm = int(Q[:4]), Q[5:7]

    def _prev_fy(d):
        return f"{int(d[:4]) - 1}-12-31"

    def _same_prev(d):
        return f"{int(d[:4]) - 1}{d[4:]}"

    def ttm(stmt, name, d=Q):
        cur = stmt.get(d, {}).get(name)
        if cur is None:
            return None
        if d.endswith("12-31"):
            return cur
        prev_fy = stmt.get(_prev_fy(d), {}).get(name)
        prev_same = stmt.get(_same_prev(d), {}).get(name)
        if prev_fy is None or prev_same is None:
            return None
        return cur + prev_fy - prev_same

    ttm_names = ["营运收入", "经营溢利", "折旧与摊销", "利息收入", "融资成本", "股东应占溢利",
                 "经营业务现金净额", "购建固定资产", "偿还融资租赁"]
    T = {}
    for nm in ttm_names:
        st = cf if nm in ("经营业务现金净额", "购建固定资产", "偿还融资租赁") else inc
        T[nm] = ttm(st, nm)
    T["ebitda"] = (T["经营溢利"] + T["折旧与摊销"]) \
        if None not in (T["经营溢利"], T["折旧与摊销"]) else None
    T["fcf"] = (T["经营业务现金净额"] - abs(T["购建固定资产"] or 0) - abs(T["偿还融资租赁"] or 0)) \
        if T["经营业务现金净额"] is not None else None

    # 去年同期 TTM（用于同比）
    Q_prev = _same_prev(Q)
    T_prev = {}
    for nm in ["营运收入", "经营溢利", "折旧与摊销", "利息收入", "融资成本", "股东应占溢利"]:
        T_prev[nm] = ttm(inc, nm, Q_prev)
    T_prev["ebitda"] = (T_prev["经营溢利"] + T_prev["折旧与摊销"]) \
        if None not in (T_prev["经营溢利"], T_prev["折旧与摊销"]) else None
    T_prev["np"] = T_prev["股东应占溢利"]

    # 扣非（A 股口径，累计值 → TTM）
    a_cur = a_by_date.get(Q)
    a_prev_fy = a_by_date.get(_prev_fy(Q))
    a_prev_same = a_by_date.get(Q_prev)
    np_ded_ttm = None
    if all(x is not None and x.get("np_ded") is not None for x in (a_cur, a_prev_fy, a_prev_same)):
        np_ded_ttm = a_cur["np_ded"] + a_prev_fy["np_ded"] - a_prev_same["np_ded"]
    # 去年同期扣非 TTM
    a_cur2, a_pfy2, a_ps2 = a_prev_same, a_by_date.get(_prev_fy(Q_prev)), a_by_date.get(_same_prev(Q_prev))
    np_ded_prev = None
    if all(x is not None and x.get("np_ded") is not None for x in (a_cur2, a_pfy2, a_ps2)):
        np_ded_prev = a_cur2["np_ded"] + a_pfy2["np_ded"] - a_ps2["np_ded"]

    # 最新资产负债表
    bs_dates = sorted(d for d in bs if d <= today and bs[d].get("总资产") is not None
                      and _avail(d) <= today)
    BQ = bs_dates[-1]
    b = bs[BQ]

    def bq(name):
        return b.get(name)

    latest_b = {
        "date": BQ,
        "cash": bq("现金及等价物") or 0,
        "st_dep": bq("短期存款") or 0,
        "lt_dep": bq("中长期存款") or 0,
        "fv_cur": bq("指定以公允价值记账之金融资产(流动)") or 0,
        "fv_ncur": bq("指定以公允价值记账之金融资产") or 0,
        "long_loan": bq("长期贷款") or 0,
        "short_loan": bq("短期贷款") or 0,
        "lease_cur": bq("融资租赁负债(流动)") or 0,
        "lease_nc": bq("融资租赁负债(非流动)") or 0,
        "minority": bq("少数股东权益") or 0,
        "equity": bq("股东权益"),
        "goodwill": bq("商誉"),          # 缺失时保持 None，避免被当成 0 拿满分
        "assets": bq("总资产"), "liab": bq("总负债"),
    }
    cash_like = latest_b["cash"] + latest_b["st_dep"] + latest_b["lt_dep"]
    debt_all = (latest_b["long_loan"] + latest_b["short_loan"]
                + latest_b["lease_cur"] + latest_b["lease_nc"])
    debt_ex_lease = latest_b["long_loan"] + latest_b["short_loan"]
    net_cash = cash_like - debt_all

    # ---------------- 3) 分红
    hk_div = data["hk_div"]
    # 同一 (fy, type) 只保留最新公告
    recs = {}
    for r in hk_div:
        if not r.get("fy"):
            continue
        if r.get("announce") and r["announce"] > today:
            continue
        key = (r["fy"], "interim" if "中期" in (r["type"] or "") else
               ("final" if "年度" in (r["type"] or "") or "末期" in (r["type"] or "") else r["type"]))
        if key not in recs or (r.get("announce") or "") >= (recs[key].get("announce") or ""):
            recs[key] = r

    def _fx_at(d):
        i = bisect.bisect_right(fx_dates, d) - 1
        return fx_map[fx_dates[i]] if i >= 0 else None

    all_fy = sorted({k[0] for k in recs})
    div_by_fy = {}
    for fy in all_fy:
        it = recs.get((fy, "interim"))
        fn = recs.get((fy, "final"))
        sp = [v for k, v in recs.items() if k[0] == fy and k[1] not in ("interim", "final")]
        if not it and not fn:
            continue
        hkd = sum((x or {}).get("hkd") or 0 for x in (it, fn)) or None
        cny = 0.0
        cny_ok = True
        for x in (it, fn):
            if not x:
                continue
            if x.get("cny") is not None:
                cny += x["cny"]
            elif x.get("hkd") is not None:
                fx_ = _fx_at(f"{fy}-12-31")
                if fx_ is None:
                    cny_ok = False
                else:
                    cny += x["hkd"] * fx_
            else:
                cny_ok = False
        div_by_fy[fy] = {
            "fy": fy,
            "interim": it, "final": fn,
            "special": bool(sp),
            "dps_hkd": _r(hkd, 4) if hkd else None,
            "dps_cny": _r(cny, 4) if cny_ok and cny > 0 else None,
            "complete": bool(it and fn),
            "last_announce": max([x["announce"] for x in (it, fn) if x and x.get("announce")] or [""]),
        }

    # A 股实际到手人民币 DPS
    # 注意：以「方案公告日」而非「除权日」判断是否已宣告——年报分红 3 月公告、6 月才除权，
    # 若按除权日过滤会出现 3–6 月间 dps_a 缺失、闸门“无数据”的断档。
    a_div = data["a_div"]
    a_div_by_fy = {}
    for r in a_div:
        if r.get("fy") is None or r.get("dps") is None:
            continue
        known = r.get("plan_notice") or r.get("ex_date")
        if known and known > today:
            continue
        mm = (r.get("period") or "")[5:7]
        slot = "interim" if mm == "06" else ("final" if mm == "12" else None)
        if slot is None:                      # 只认中期(06)/年度(12) 两个期满；其他报告期不计入 DPS
            continue
        k = r["fy"]
        cur_slot = a_div_by_fy.setdefault(k, {"interim": None, "final": None})
        old = cur_slot[slot]
        if old is None or (r.get("plan_notice") or "") >= (old.get("plan_notice") or ""):
            cur_slot[slot] = r

    def dps_a_for(fy):
        x = a_div_by_fy.get(fy)
        if not x or not x.get("interim") or not x.get("final"):
            return None
        return x["interim"]["dps"] + x["final"]["dps"]

    # 最近一个"完整财政年度"：中期+末期均已宣告且公告日 ≤ 今天；
    # 若 A 股实际派息口径也已可得则优先取最新（港股年报结果常比 A 股年报早 1 天，避免当天闸门“无数据”）
    complete_fys = [fy for fy, v in div_by_fy.items()
                    if v["complete"] and v["last_announce"] and v["last_announce"] <= today]
    if not complete_fys:
        raise RuntimeError("没有找到中期+末期均已宣告的完整分红年度，无法确定可持续 DPS")
    a_ready = [fy for fy in complete_fys if dps_a_for(fy) is not None]
    DIV_FY = max(a_ready or complete_fys)

    dps_a = dps_a_for(DIV_FY)
    dps_cny = div_by_fy[DIV_FY]["dps_cny"]
    dps_hkd = div_by_fy[DIV_FY]["dps_hkd"]

    y_a = dps_a / P_A if (dps_a and P_A) else None

    # 派息率历史（公司口径：dps_cny × 年末股本 / 归母净利）
    # 覆盖最新年报年度与分红年度两个窗口（二者在年中可能相差一年）
    payout = {}
    for fy in range(min(FY, DIV_FY) - 5, max(FY, DIV_FY) + 1):
        dv = div_by_fy.get(fy)
        np_ = annual.get(fy, {}).get("np")
        if dv and dv["dps_cny"] and np_:
            sh = _shares_for(f"{fy}-12-31")[0]
            payout[fy] = dv["dps_cny"] * sh / np_
    payout_now = payout.get(DIV_FY)
    dividends_fy = dps_cny * _shares_for(f"{DIV_FY}-12-31")[0] if dps_cny else None

    # 连续分红 / 单年降幅
    div_flags = []
    for fy in range(DIV_FY - 4, DIV_FY + 1):
        dv = div_by_fy.get(fy)
        prev = div_by_fy.get(fy - 1)
        has = bool(dv and (dv["interim"] or dv["final"]))
        drop = (dv["dps_hkd"] / prev["dps_hkd"] - 1) if (
            dv and prev and dv.get("complete") and prev.get("complete")
            and dv["dps_hkd"] and prev["dps_hkd"]) else None
        div_flags.append({"fy": fy, "has": has, "dps_hkd": dv["dps_hkd"] if dv else None, "drop": drop})

    # DGR（港元口径，剔除特别股息；汇率中性）
    # 净利/营收 CAGR 与 DGR 对齐到同一窗口（分红年度 DIV_FY-5 → DIV_FY）
    dgr5 = None
    base = div_by_fy.get(DIV_FY - 5)
    if base and base["dps_hkd"] and dps_hkd:
        dgr5 = _cagr(base["dps_hkd"], dps_hkd, 5)
    np_cagr5 = _cagr(annual.get(DIV_FY - 5, {}).get("np"), annual.get(DIV_FY, {}).get("np"), 5)
    rev_cagr5 = _cagr(annual.get(DIV_FY - 5, {}).get("rev"), annual.get(DIV_FY, {}).get("rev"), 5)
    payout_contrib = None
    if payout.get(DIV_FY) and payout.get(DIV_FY - 5):
        payout_contrib = (payout[DIV_FY] / payout[DIV_FY - 5]) ** (1 / 5) - 1
    payout_driven = bool(
        (dgr5 is not None and np_cagr5 is not None and dgr5 - np_cagr5 > 0.015)
        or (payout_contrib is not None and payout_contrib > 0.015)
    )

    # ---------------- 4) 覆盖（近 3 个完整年度，FCF / 分红）
    cov_years = []
    for fy in range(DIV_FY - 2, DIV_FY + 1):
        dv = div_by_fy.get(fy)
        a_ = annual.get(fy, {})
        fcf = a_.get("fcf")
        div_amt = dv["dps_cny"] * _shares_for(f"{fy}-12-31")[0] if (dv and dv["dps_cny"]) else None
        cov_years.append({
            "fy": fy, "ocf": a_.get("ocf"), "capex": a_.get("capex"), "lease": a_.get("lease"),
            "fcf": fcf, "div": div_amt, "cov": (fcf / div_amt) if (fcf is not None and div_amt) else None,
        })
    # 只对「FCF 与分红同时可得」的年份配对求和——避免某年 FCF 缺失时分子少一年、分母仍含该年分红
    cov_pairs = [(x["fcf"], x["div"]) for x in cov_years
                 if x["fcf"] is not None and x["div"] is not None]
    fcf_sum = sum(p[0] for p in cov_pairs)
    div_sum = sum(p[1] for p in cov_pairs)
    cov3 = (fcf_sum / div_sum) if (cov_pairs and div_sum) else None

    # OCF / 净利（近 5 年）
    ocf_ni_years = []
    for fy in range(FY - 4, FY + 1):
        a_ = annual.get(fy, {})
        ocf_ni_years.append({"fy": fy, "ocf": a_.get("ocf"), "np": a_.get("np"),
                             "v": (a_["ocf"] / a_["np"]) if a_.get("ocf") and a_.get("np") else None})
    ocf_ni_vals = [x["v"] for x in ocf_ni_years if x["v"] is not None]
    ocf_ni_5y = (sum(ocf_ni_vals) / len(ocf_ni_vals)) if ocf_ni_vals else None

    # FCF 趋势（近 5 年）
    fcf5 = [(fy, annual.get(fy, {}).get("fcf")) for fy in range(FY - 4, FY + 1)]
    fcf_vals = [v for _, v in fcf5 if v is not None]
    fcf_neg = sum(1 for v in fcf_vals if v < 0)
    consec_neg = any(fcf5[i][1] is not None and fcf5[i][1] < 0 and fcf5[i + 1][1] is not None and fcf5[i + 1][1] < 0
                     for i in range(len(fcf5) - 1))
    consec_drop = any(
        fcf5[i][1] is not None and fcf5[i - 1][1] is not None and fcf5[i - 2][1] is not None
        and fcf5[i][1] < fcf5[i - 1][1] and fcf5[i - 1][1] < fcf5[i - 2][1]
        for i in range(2, len(fcf5)))

    # CAPEX 趋势（最新年度 vs 两年前）
    capex_now = annual.get(FY, {}).get("capex")
    capex_base = annual.get(FY - 2, {}).get("capex")
    capex_chg = (capex_now / capex_base - 1) if (capex_now and capex_base) else None

    # ---------------- 5) 盈利与成长
    roe = {}
    for fy in range(FY - 5, FY + 1):
        a_ = annual.get(fy, {})
        prev_eq = annual.get(fy - 1, {}).get("equity")
        if a_.get("np") and a_.get("equity") and prev_eq:
            roe[fy] = a_["np"] / ((a_["equity"] + prev_eq) / 2)
    roe_vals = [roe[fy] for fy in range(FY - 4, FY + 1) if roe.get(fy) is not None]
    roe_avg5 = (sum(roe_vals) / len(roe_vals)) if roe_vals else None
    # TTM ROE
    eq_prev_q = bs.get(Q_prev, {}).get("股东权益")
    roe_ttm = (T["股东应占溢利"] / ((latest_b["equity"] + eq_prev_q) / 2)) if (
        T["股东应占溢利"] and latest_b["equity"] and eq_prev_q) else None

    margins = {}
    for fy in range(FY - 4, FY + 1):
        a_ = annual.get(fy, {})
        am = a_by_date.get(f"{fy}-12-31", {})
        margins[fy] = {
            "gross": (am.get("gross_margin") / 100) if am.get("gross_margin") is not None else None,
            "net": (a_["np"] / a_["rev"]) if a_.get("np") and a_.get("rev") else None,
            "ebitda": (a_["ebitda"] / a_["rev"]) if a_.get("ebitda") and a_.get("rev") else None,
        }
    margin_stable = {}
    for key in ("gross", "net", "ebitda"):
        now = margins[FY][key]
        avg_prev = [margins[y][key] for y in (FY - 2, FY - 1) if margins[y][key] is not None]
        if now is None or not avg_prev:
            margin_stable[key] = None
            continue
        # 稳定 = 未较前两年均值下滑超过 1pct（改善不扣分）
        margin_stable[key] = now >= sum(avg_prev) / len(avg_prev) - 0.01
    margins_falling = sum(1 for v in margin_stable.values() if v is False)

    # 扣非
    np_ttm = T["股东应占溢利"]
    ded_ratio = (np_ded_ttm / np_ttm) if (np_ded_ttm and np_ttm) else None
    ded_drop_years = []
    for fy in range(FY - 2, FY + 1):
        cur = a_by_date.get(f"{fy}-12-31", {}).get("np_ded")
        pre = a_by_date.get(f"{fy - 1}-12-31", {}).get("np_ded")
        if cur and pre:
            ded_drop_years.append((fy, cur / pre - 1))
    ded_big_drop = any(v < -0.20 for _, v in ded_drop_years)
    ded_yoy = (np_ded_ttm / np_ded_prev - 1) if (np_ded_ttm and np_ded_prev) else None

    # ---------------- 6) 财务安全
    asset_liab = (latest_b["liab"] / latest_b["assets"]) if (latest_b["liab"] and latest_b["assets"]) else None
    int_debt_ratio = (debt_ex_lease / latest_b["assets"]) if latest_b["assets"] else None
    gw_ratio = (latest_b["goodwill"] / latest_b["equity"]) if (latest_b["goodwill"] is not None and latest_b["equity"]) else None

    # 流动性：A 股近 3 个月日均成交额、流通市值
    kline_a = data["kline"]["a"]
    kline_t = data["kline"]["tower"]
    # 用最新行情补齐当日（A 股当日成交量来自行情字段 idx6，单位「手」）
    if not kline_a or kline_a[-1][0] < price_date:
        kline_a = kline_a + [[price_date, P_A, aq.get("vol")]]
    if kline_t and kline_t[-1][0] < price_date:
        kline_t = kline_t + [[price_date, P_T, None]]
    a_turn_recent = [r for r in kline_a if r[0] > (datetime.strptime(price_date, "%Y-%m-%d")
                                                  - timedelta(days=92)).strftime("%Y-%m-%d")]
    # 腾讯 A 股 K 线成交量单位：手（1 手=100 股）；缺成交量的行（如合成行）不参与均值
    amt_list = [(r[2] * 100) * r[1] for r in a_turn_recent if r[2] is not None and r[2] > 0]
    avg_amt_3m = sum(amt_list) / len(amt_list) if amt_list else None
    float_mcap_a = P_A * a_now

    # 股价涨跌（近 1 年，未复权收盘）
    a_series = [(r[0], r[1]) for r in kline_a]
    one_year_ago = (datetime.strptime(price_date, "%Y-%m-%d") - timedelta(days=365)).strftime("%Y-%m-%d")
    p_a_1y = _asof(a_series, one_year_ago)
    ret1y = (P_A / p_a_1y - 1) if p_a_1y else None
    # 52 周高低（A 股近 1 年收盘；窗口内无数据时为 None）
    recent_a = [r[1] for r in kline_a if r[0] > one_year_ago]
    p_52w_high = max(recent_a) if recent_a else None
    p_52w_low = min(recent_a) if recent_a else None

    # 监管公告检索（近 12 个月）
    ann = data["announcements"]
    ann_from = one_year_ago
    ann_window = [x for x in ann if ann_from <= x["d"] <= today]
    ann_hits = [x for x in ann_window if any(kw in x["t"] for kw in REG_KEYWORDS)]
    ann_earliest = min((x["d"] for x in ann if x.get("d")), default=None)

    # ---------------- 7) 估值：10Y、CPI、EV/EBITDA 历史、股息率历史
    bond = (data.get("bond10") or [{}])[0]
    y10 = (bond["y10"] / 100.0) if bond.get("y10") is not None else None
    cpi = (data.get("cpi") or [{}])[0]
    cpi_yoy = (cpi["yoy"] / 100.0) if cpi.get("yoy") is not None else None
    # 10Y 缺失时只用 4% 下限，偏保守（门槛不因缺数据而降低）
    y_threshold = max((y10 + TENOR_SPREAD) if y10 is not None else GATE_FLOOR, GATE_FLOOR)

    # 中国铁塔市值（当前）
    tower_value = TOWER_STAKE_SHARES * P_T * FX

    # 当前 EV（A 股口径：全部股本按 A 股价格计；只买 A 股，不用 H 股折价）
    # EBITDA 不含铁塔权益法收益，故 EV 中扣除铁塔股权市值（在锚的股权价值中再加回）
    mcap_a = P_A * total_now
    ev_now = mcap_a + debt_all + latest_b["minority"] - cash_like - tower_value
    evda_now = ev_now / T["ebitda"] if T["ebitda"] else None

    # ---- A 股上市以来月度 EV/EBITDA 序列（2022-01 至今）
    def _by_period(events):
        """events: [(可得日, 报告期, ...)]。按可得日排序后丢弃「可得日更晚但报告期更早」的条目
        （东财对早年报告的公告日有批量补录日期），保证任一日期取到的是当时可得的最新报告期。"""
        out, best = [], ""
        for e in sorted(events, key=lambda x: (x[0], x[1])):
            if e[1] > best:
                best = e[1]
                out.append(e)
        return out

    # 季度 TTM EBITDA 事件（含可得日）
    ebitda_events = []
    for qd in q_dates:
        if qd < "2012-12-31":
            continue
        cur = inc.get(qd, {})
        if qd.endswith("12-31"):
            op_, da_ = cur.get("经营溢利"), cur.get("折旧与摊销")
            if op_ is None or da_ is None:
                continue
            eb = op_ + da_
        else:
            pf = inc.get(_prev_fy(qd), {})
            ps = inc.get(_same_prev(qd), {})
            need = (cur.get("经营溢利"), cur.get("折旧与摊销"),
                    pf.get("经营溢利"), pf.get("折旧与摊销"),
                    ps.get("经营溢利"), ps.get("折旧与摊销"))
            if any(x is None for x in need):
                continue
            eb = ((cur["经营溢利"] + pf["经营溢利"] - ps["经营溢利"])
                  + (cur["折旧与摊销"] + pf["折旧与摊销"] - ps["折旧与摊销"]))
        ebitda_events.append((_avail(qd), qd, eb))
    ebitda_events = _by_period(ebitda_events)

    # 资产负债表事件（可得日 → 负债/现金/少数股东）
    bs_events = []
    for d in sorted(bs):
        if d < "2013-12-31":
            continue
        row = bs[d]
        if row.get("总资产") is None:
            continue
        av = _avail(d)                        # 与利润表同一可得日规则（公告日优先，缺失按法定截止日）
        if av is None:
            continue
        cash_l = (row.get("现金及等价物") or 0) + (row.get("短期存款") or 0) + (row.get("中长期存款") or 0)
        debt_l = (row.get("长期贷款") or 0) + (row.get("短期贷款") or 0) + \
                 (row.get("融资租赁负债(流动)") or 0) + \
                 (row.get("融资租赁负债(非流动)") or 0)
        bs_events.append((av, d, debt_l, (row.get("少数股东权益") or 0), cash_l))
    bs_events = _by_period(bs_events)

    a_map = {r[0]: r[1] for r in kline_a}
    t_map = {r[0]: r[1] for r in kline_t}
    a_dates = sorted(a_map)
    t_dates = sorted(t_map)

    # A 股上市（2022-01-05）以来每个月最后一个 A 股交易日
    month_end = {}
    for d in a_dates:
        if d >= "2022-01-01":
            month_end[d[:7]] = d
    ev_hist = []
    for ym in sorted(month_end):
        d = month_end[ym]
        pa = a_map[d]
        tot, _ = _shares_for(d)
        mc = pa * tot
        # 最新可得财报（公告日之后才计入，无未来函数）
        ev_i = bisect.bisect_right([x[0] for x in ebitda_events], d) - 1
        bs_i = bisect.bisect_right([x[0] for x in bs_events], d) - 1
        if ev_i < 0 or bs_i < 0:
            continue
        eb = ebitda_events[ev_i][2]
        _, _, debt_l, minority_l, cash_l = bs_events[bs_i]
        tv = 0.0
        if t_dates and d >= "2018-08-08":
            fxr = _fx_at(d)
            pt = _asof([(x, t_map[x]) for x in t_dates], d)
            if fxr and pt:
                tv = TOWER_STAKE_SHARES * pt * fxr
        ev_l = mc + debt_l + minority_l - cash_l - tv
        if eb and eb > 0:
            ev_hist.append({"d": d, "v": round(ev_l / eb, 3)})

    hist_all = [x["v"] for x in ev_hist]
    d5 = (datetime.strptime(price_date, "%Y-%m-%d") - timedelta(days=365 * 5)).strftime("%Y-%m-%d")
    hist5 = [x["v"] for x in ev_hist if x["d"] >= d5]
    # 样本不足 12 个月时不给分位/中位数（否则「中位数 = 当前倍数」形成循环论证）
    enough_ev = len(hist_all) >= 12
    mult_med = _q(hist_all, 0.5) if enough_ev else None
    mult_med5 = _q(hist5, 0.5) if (hist5 and len(hist5) >= 12) else None
    mult_p20 = _q(hist_all, 0.2) if enough_ev else None
    mult_p80 = _q(hist_all, 0.8) if enough_ev else None
    mult_target = mult_med
    ev_hist_years = len(ev_hist) / 12.0 if ev_hist else 0

    # ---- A 股股息率历史（自 2022-09-06 起，滚动 12 个月实际派息 / 收盘价）
    yield_div_events = sorted([(r["ex_date"], r["dps"]) for r in a_div
                               if r.get("ex_date") and r.get("dps") and r["ex_date"] <= today])
    yield_series = []
    if len(yield_div_events) >= 2:
        start_d = yield_div_events[1][0]
        for d, p in a_series:
            if d < start_d:
                continue
            dt = (datetime.strptime(d, "%Y-%m-%d") - timedelta(days=365)).strftime("%Y-%m-%d")
            tr = sum(x[1] for x in yield_div_events if dt < x[0] <= d)
            if tr > 0 and p:
                yield_series.append((d, tr / p))
    yl_vals = [v for _, v in yield_series]
    # 样本不足 1 年不给中位/分位（只用 1 天数据算「历史中位数」等于拿现价当锚）
    enough_y = len(yl_vals) >= 242
    y_med = _q(yl_vals, 0.5) if enough_y else None
    y_p20 = _q(yl_vals, 0.2) if enough_y else None
    y_p80 = _q(yl_vals, 0.8) if enough_y else None
    y_n_years = len(yl_vals) / 242.0 if yl_vals else 0

    # ---------------- 8) 三锚与可建仓价
    # 历史中位股息率样本不足（<1 年）时不给股息率锚，而不是退化成「DPS ÷ 4%」（那会与绝对上限重复、虚高）
    p_div = (dps_a / max(y_med, GATE_FLOOR)) if (dps_a and y_med is not None) else None
    p_cap = dps_a / y_threshold if dps_a else None

    def _eq_value(mult):
        """EV/EBITDA 倍数 → A 股每股股权价值。EV 不含铁塔，股权价值加回铁塔市值。"""
        if mult is None or T["ebitda"] is None:
            return None
        eqv = mult * T["ebitda"] - debt_all - latest_b["minority"] + cash_like + tower_value
        return eqv / total_now

    p_ev = _eq_value(mult_target)
    anchors = [
        {"k": "div", "name": "股息率锚", "v": _r(p_div),
         "formula": "DPS_A ÷ max(A股历史股息率中位数, 4%)",
         "inputs": f"{_f(dps_a, 4)} ÷ {_f(max(y_med or 0, GATE_FLOOR), 2, 100, '%')}",
         "note": f"A 股上市以来样本（{y_n_years:.1f} 年）中位股息率 {_f(y_med, 2, 100, '%')}；下限 4%"
                 if y_med else "样本不足"},
        {"k": "ev", "name": "EV/EBITDA 锚", "v": _r(p_ev),
         "formula": "(中位倍数 × EBITDA_TTM − 有息负债 − 少数股东权益 + 类现金 + 铁塔股权) ÷ 总股本",
         "inputs": f"{_f(mult_target, 2, 1, 'x')} × {_f(T['ebitda'], 0, 1e-8, '亿')} − {_f(debt_all, 0, 1e-8, '亿')} − "
                   f"{_f(latest_b['minority'], 0, 1e-8, '亿')} + {_f(cash_like, 0, 1e-8, '亿')} + {_f(tower_value, 0, 1e-8, '亿')}",
         "note": (f"中位倍数取 A 股上市以来（{ev_hist_years:.1f} 年，{len(ev_hist)} 个月）月度 EV/EBITDA 中位数；"
                  "EV 按 A 股收盘价 × 总股本计（全部股本按 A 股价格）；EBITDA = 经营溢利 + 折旧与摊销")
                 if mult_target is not None else
                 f"样本不足（当前仅 {len(ev_hist)} 个月度点，需 ≥12 个月），不给 EV 锚；见数据缺口说明"},
        {"k": "cap", "name": "绝对上限", "v": _r(p_cap),
         "formula": "DPS_A ÷ max(10Y 国债 + 1%, 4%)",
         "inputs": f"{_f(dps_a, 4)} ÷ {_f(y_threshold, 2, 100, '%')}（10Y {_f(y10, 2, 100, '%')}）",
         "note": "10Y + 1pct 低于 4% 时取 4%"},
    ]
    anchor_vals = [x["v"] for x in anchors if x["v"] is not None]
    # 至少两个锚可用才给可建仓价（只剩「绝对上限」一个锚时说明历史估值样本缺失，不应当成买点）
    p_buy_raw = min(anchor_vals) if len(anchor_vals) >= 2 else None
    discount = 0.95 if (cov3 is not None and cov3 < 1.0) else 1.0
    p_buy = (p_buy_raw * discount) if p_buy_raw is not None else None

    # 合理股价范围
    band_div = None
    if dps_a and y_p80 and y_p20:
        band_div = (round(dps_a / y_p80, 2), round(dps_a / max(y_p20, y_threshold), 2))
    band_ev = None
    if mult_p20 and mult_p80:
        bv_lo, bv_hi = _eq_value(mult_p20), _eq_value(mult_p80)
        if bv_lo is not None and bv_hi is not None:
            band_ev = (round(bv_lo, 2), round(bv_hi, 2))
    combined = None
    if band_div and band_ev:
        lo, hi = max(band_div[0], band_ev[0]), min(band_div[1], band_ev[1])
        combined = (round(lo, 2), round(hi, 2)) if lo <= hi else None

    # 买点分（30）
    if p_buy and P_A:
        ratio = P_A / p_buy
        if ratio <= 0.8:
            buy_score = 30
        elif ratio <= 1.0:
            buy_score = 20
        elif ratio <= 1.15:
            buy_score = 8
        else:
            buy_score = 0
    else:
        ratio = None
        buy_score = 0

    # ---------------- 9) 质量评分（70 分，缺失项不计入分母，按占比折算）
    items = []

    def add(group, key, label, w, e, readout, rule, st=None, structural=False):
        if e is None:
            st = "gap"
        elif st is None:
            st = "ok" if e >= w * 0.999 else ("warn" if e > 0 else "fail")
        items.append({"g": group, "k": key, "label": label, "w": w,
                      "e": (None if e is None else round(e, 1)),
                      "read": readout, "rule": rule, "st": st,
                      "structural": structural})

    G_A, G_B, G_C, G_D = "股息与分红质量", "现金流与分红覆盖", "盈利与成长匹配", "财务安全与排雷"

    # A 股息与分红质量 (20)
    if y_a is None:
        e = None
    elif y_a >= y_threshold:
        e = 6
    elif y_a >= 0.03:
        e = 2
    else:
        e = 0
    add(G_A, "A1", "可持续股息率", 6, e,
        f"A 股股息率 {_f(y_a, 2, 100, '%')}（DPS_A {_f(dps_a, 4)} ÷ 现价 {_f(P_A, 2)}）；门槛 {_f(y_threshold, 2, 100, '%')}",
        "≥max(10Y+1%,4%) 得 6；3%~门槛 得 2；<3% 得 0")

    if cov3 is None or payout_now is None:
        e = None
    elif cov3 < 1.0 or payout_now < 0.30 or payout_now > 1.0:
        e = 0
    elif cov3 >= 1.25 and 0.40 <= payout_now <= 0.85:
        e = 4
    else:
        e = 2
    add(G_A, "A2", "派息率与 FCF 覆盖匹配", 4, e,
        f"派息率 {_f(payout_now, 1, 100, '%')}；近 3 年 FCF/分红 = {_f(cov3, 2)}（<1 表示分红超过 FCF）",
        "覆盖≥1.25 且派息率 40–85% 得 4；覆盖≥1.25 但派息率 30–40% / 85–100%，或覆盖 1.0–1.25 得 2；覆盖<1 或派息率异常得 0")

    if not div_flags:
        e = None
    elif all(x["has"] for x in div_flags) and all((x["drop"] is None or x["drop"] > -0.30) for x in div_flags):
        e = 4
    elif all(x["has"] for x in div_flags):
        e = 2
    else:
        e = 0
    min_drop = min([x["drop"] for x in div_flags if x["drop"] is not None], default=None)
    a3_head = (f"近 5 个财年 {DIV_FY - 4}–{DIV_FY} " +
               ("均有派息" if div_flags and all(x["has"] for x in div_flags) else "存在断档"))
    add(G_A, "A3", "连续分红与稳定性", 4, e,
        a3_head + f"；单年 DPS 最小同比 {_sgn(min_drop, 1)}（港元口径，汇率中性）",
        "无断档且无单年降幅≥30% 得 4；有降幅≥30% 得 2；断档得 0")

    if dgr5 is None:
        e = None
    elif dgr5 <= 0:
        e = 0
    elif payout_driven:
        e = 1
    elif cpi_yoy is not None and dgr5 >= cpi_yoy:
        e = 3
    else:
        e = 1
    add(G_A, "A4", "股息增长质量", 3, e,
        f"DGR(5年，汇率中性) {_f(dgr5, 1, 100, '%')} vs 净利润 CAGR {_f(np_cagr5, 1, 100, '%')} / CPI {_f(cpi_yoy, 1, 100, '%')}；"
        f"派息率贡献 {_f(payout_contrib, 1, 100, '%')}/年 → {'比例驱动' if payout_driven else '利润驱动'}",
        "DGR≥CPI 且利润驱动得 3；比例驱动（超额>1.5pct/年）或低于 CPI 最多 1；DGR≤0 得 0")

    pay5 = [payout[fy] for fy in range(DIV_FY - 4, DIV_FY + 1) if payout.get(fy) is not None]
    if len(pay5) < 3:
        e = None
    else:
        prange = max(pay5) - min(pay5)
        if prange <= 0.10 and all(0.40 <= x <= 0.85 for x in pay5):
            e = 3
        elif all(0.30 <= x <= 1.0 for x in pay5):
            e = 1
        else:
            e = 0
    add(G_A, "A5", "派息率稳定性", 3, e,
        (f"近 5 年派息率 {_f(min(pay5), 1, 100, '%')} → {_f(max(pay5), 1, 100, '%')}"
         f"（波动 {_f(max(pay5) - min(pay5), 1, 100, 'pp')}）") if pay5 else "派息率样本不足",
        "波动≤10pp 且均在 40–85% 得 3；均在 30–100% 得 1；否则 0")

    # B 现金流与分红覆盖 (25)
    if cov3 is None:
        e = None
    elif cov3 >= 1.5:
        e = 10
    elif cov3 >= 1.25:
        e = 7
    elif cov3 >= 1.0:
        e = 3
    else:
        e = 0
    add(G_B, "B1", "3 年 FCF 覆盖分红", 10, e,
        f"近 3 年 FCF 合计 {_f(fcf_sum, 1, 1e-8)} 亿 ÷ 分红合计 {_f(div_sum, 1, 1e-8)} 亿 = {_f(cov3, 2)}",
        "≥1.5 得 10；1.25–1.5 得 7；1.0–1.25 得 3；<1 得 0")

    if ocf_ni_5y is None:
        e = None
    else:
        e = 5 if ocf_ni_5y >= 1.5 else (3 if ocf_ni_5y >= 1.0 else 0)
    add(G_B, "B2", "经营现金流 / 净利润", 5, e,
        f"近 5 年均值 {_f(ocf_ni_5y, 2)}（{FY - 4}–{FY}）",
        "≥1.5 得 5；1.0–1.5 得 3；<1 得 0")

    if not fcf_vals:
        e = None
    elif consec_neg:
        e = 0
    elif fcf_neg > 0:
        e = 2
    elif consec_drop:
        e = 2
    else:
        e = 5
    fcf_prev = annual.get(FY - 1, {}).get("fcf")
    fcf_now = annual.get(FY, {}).get("fcf")
    fcf_drop_now = bool(fcf_prev and fcf_prev > 0 and fcf_now is not None and fcf_now < 0.5 * fcf_prev)
    add(G_B, "B3", "FCF 趋势", 5, e,
        (f"近 5 年 FCF：{'、'.join(f'{fy}:{v / 1e8:.0f}亿' for fy, v in fcf5 if v is not None)}"
         + (f"（{FY} 同比大幅下滑，但未连续两年恶化）" if fcf_drop_now and not consec_drop else "")) if fcf_vals else "数据不足",
        "近 5 年均为正且无连续两年恶化得 5；单年负或连续两年下降得 2；连续两年为负得 0")

    if capex_chg is None:
        e = None
        ctxt = "数据不足"
    elif capex_chg <= 0:
        e = 5
        ctxt = f"最新年度 {capex_now / 1e8:.0f} 亿 vs {FY - 2} 年 {capex_base / 1e8:.0f} 亿（{capex_chg * 100:+.1f}%）"
    elif capex_chg <= 0.05:
        e = 3
        ctxt = f"最新年度 {capex_now / 1e8:.0f} 亿 vs {FY - 2} 年 {capex_base / 1e8:.0f} 亿（{capex_chg * 100:+.1f}%）"
    else:
        e = 0
        ctxt = f"最新年度 {capex_now / 1e8:.0f} 亿 vs {FY - 2} 年 {capex_base / 1e8:.0f} 亿（{capex_chg * 100:+.1f}%）"
    add(G_B, "B4", "资本开支趋势", 5, e, ctxt,
        f"最新年度资本开支较 {FY - 2} 年：≤0 得 5；0–5% 得 3；>5% 得 0")

    # C 盈利与成长匹配 (15)
    if roe_avg5 is None:
        e = None
    else:
        e = 5 if roe_avg5 >= 0.08 else (3 if roe_avg5 >= 0.06 else 0)
    add(G_C, "C1", "ROE 水平", 5, e,
        f"近 5 年平均 ROE {_f(roe_avg5, 1, 100, '%')}；TTM ROE {_f(roe_ttm, 1, 100, '%')}",
        "近 5 年均值≥8% 得 5；6–8% 得 3；<6% 得 0（运营商锚 6%）")

    if all(v is None for v in margin_stable.values()):
        e = None
    elif margins_falling == 0:
        e = 4
    elif margins_falling == 1:
        e = 2
    else:
        e = 0
    m_now = margins.get(FY) or {}
    add(G_C, "C2", "利润率稳定性", 4, e,
        f"{FY} 年毛利率 {_f(m_now.get('gross'), 1, 100, '%')} / 净利率 {_f(m_now.get('net'), 1, 100, '%')} / "
        f"EBITDA 率 {_f(m_now.get('ebitda'), 1, 100, '%')}；较前两年均值下滑超 1pp 的项数：{margins_falling}",
        "毛利率 / 净利率 / EBITDA 率均未较前两年均值下滑超 1pp 得 4；一项下滑得 2；两项及以上得 0")

    if ded_ratio is None:
        e = None
    elif ded_ratio > 0.90 and not ded_big_drop:
        e = 3
    elif ded_ratio >= 0.80 or ded_big_drop:
        e = 1.5
    else:
        e = 0
    add(G_C, "C3", "扣非质量", 3, e,
        f"扣非 TTM 占比 {_f(ded_ratio, 1, 100, '%')}（TTM 扣非 {_f(np_ded_ttm, 1, 1e-8)} 亿）；"
        + ("存在单年降幅>20%" if ded_big_drop else "近 3 年无单年降幅>20%"),
        "占比>90% 且无单年降幅>20% 得 3；占比≥80% 或一次大降得 1.5；其余得 0")

    chk1 = (rev_cagr5 is not None and rev_cagr5 >= 0)
    chk2 = (dgr5 is not None and rev_cagr5 is not None and dgr5 >= 0.5 * rev_cagr5)
    chk3 = bool(payout_now is not None and 0.40 <= payout_now <= 0.85 and cov3 is not None and cov3 >= 1.0)
    n_chk = int(chk1) + int(chk2) + int(chk3)
    e = None if (rev_cagr5 is None or dgr5 is None) else {3: 3, 2: 1.5}.get(n_chk, 0)
    add(G_C, "C4", "主业与分红匹配", 3, e,
        f"营收 CAGR(5年) {_f(rev_cagr5, 1, 100, '%')}（≥0 {'✓' if chk1 else '✗'}）；"
        f"DGR≥营收增速一半 {'✓' if chk2 else '✗'}；派息率与覆盖达标 {'✓' if chk3 else '✗'}",
        "三项全满足得 3；满足两项得 1.5；否则 0（低增长不扣分）")

    # D 财务安全与排雷 (10)
    if asset_liab is None or int_debt_ratio is None:
        e = None
    elif asset_liab <= 0.50 and int_debt_ratio < 0.15:
        e = 4
    elif asset_liab <= 0.50 or int_debt_ratio < 0.15:
        e = 2
    else:
        e = 0
    add(G_D, "D1", "资产负债率与有息负债", 4, e,
        f"资产负债率 {_f(asset_liab, 1, 100, '%')}（≤50%）；有息负债率（不含租赁）{_f(int_debt_ratio, 2, 100, '%')}（<15%）",
        "两项均达标得 4；一项达标得 2；均不达标得 0")

    if gw_ratio is None:
        e = None
    elif gw_ratio < 0.10:
        e = 2
    elif gw_ratio < 0.20:
        e = 1
    else:
        e = 0
    add(G_D, "D2", "商誉占净资产", 2, e,
        f"商誉 {_f(latest_b['goodwill'], 0, 1e-8)} 亿 ÷ 归母净资产 {_f(latest_b['equity'], 0, 1e-8)} 亿 = {_f(gw_ratio, 2, 100, '%')}",
        "<10% 得 2；10–20% 得 1；≥20% 得 0")

    add(G_D, "D3", "审计意见", 1, None,
        "无稳定结构化接口（需年报 PDF 文本）；列为结构性信息缺口",
        "近 3 年标准无保留审计——结构性缺口，不计入分母", structural=True)

    if not ann:
        e = None
        d4_txt = "公告数据未获取（缺口）"
    else:
        e = 0 if ann_hits else 1
        d4_txt = (f"近 12 个月公告 {len(ann_window)} 条，标题命中立案/处罚/问询等关键词 {len(ann_hits)} 条"
                  + (f"（公告列表覆盖 {ann_earliest} 起）" if ann_earliest else ""))
    add(G_D, "D4", "监管与处罚公告", 1, e, d4_txt,
        "近 12 个月无立案/重大处罚/监管措施得 1；命中得 0 并触发否决")

    if avg_amt_3m is None:
        e = None
    else:
        ok1 = avg_amt_3m > 3e7
        ok2 = float_mcap_a > 5e9
        e = 2 if (ok1 and ok2) else (1 if (ok1 or ok2) else 0)
    add(G_D, "D5", "流动性", 2, e,
        f"A 股近 3 月日均成交额 {_f(avg_amt_3m, 2, 1e-8)} 亿（>0.3 亿，收盘价×成交量估算）；"
        f"流通市值 {_f(float_mcap_a, 0, 1e-8)} 亿（>50 亿）" if avg_amt_3m else "数据不足",
        "日均成交额>3000 万且流通市值>50 亿得 2；一项达标得 1；否则 0")

    # 口径：结构性缺口（D3 审计意见）不计入分母；数据缺口按 0 分计（防止缺数据反而抬高得分）
    earned = sum(i["e"] for i in items if i["e"] is not None)
    possible = sum(i["w"] for i in items if not i.get("structural"))
    quality = round(earned / possible * 70, 1) if possible else None
    group_scores = []
    for g, gmax in ((G_A, 20), (G_B, 25), (G_C, 15), (G_D, 10)):
        gi = [i for i in items if i["g"] == g]
        ge = sum(i["e"] for i in gi if i["e"] is not None)
        gp = sum(i["w"] for i in gi if not i.get("structural"))
        # 各组按全局系数 70/possible 折算，保证各组折算分之和 = 总分
        group_scores.append({"g": g, "e": round(ge, 1), "p": gp, "max": gmax,
                             "scaled": round(ge / possible * 70, 1) if possible else None})

    # ---------------- 10) 一票否决
    drop_pairs = [(x["fy"], x["drop"]) for x in div_flags if x["drop"] is not None]
    drop2 = [d for _, d in drop_pairs]
    # 只有相邻两个财年（fy 连续）都降幅 >20% 才触发，避免中间年份缺失时把不相邻的两年拼在一起
    drop_map = dict(drop_pairs)
    v3_hit = any(drop_map.get(fy) is not None and drop_map[fy] < -0.20
                 and drop_map.get(fy + 1) is not None and drop_map[fy + 1] < -0.20
                 for fy, _ in drop_pairs)
    vetoes = [
        {"k": "V1", "name": "暴跌 + 高股息 / 盈利急降（虚高股息）",
         "hit": bool(ret1y is not None and ret1y < -0.30 and ((y_a or 0) > 0.08 or (ded_yoy is not None and ded_yoy < -0.20))),
         "detail": f"A 股近一年涨跌 {_sgn(ret1y, 1)}（未含分红；<−30% 才可能触发）；股息率 {_f(y_a, 2, 100, '%')}；"
                   f"扣非 TTM 同比 {_sgn(ded_yoy, 1)}"},
        {"k": "V2", "name": "分红超过 FCF 且无净现金补足",
         "hit": bool(cov3 is not None and cov3 < 1.0 and net_cash is not None and dividends_fy is not None and net_cash < dividends_fy),
         "detail": f"近 3 年 FCF/分红 = {_f(cov3, 2)}；净现金（类现金−有息负债）{_f(net_cash, 0, 1e-8)} 亿 vs 最近年度分红 {_f(dividends_fy, 0, 1e-8)} 亿"
                   f"（净现金可覆盖 {_f(net_cash / dividends_fy if dividends_fy else None, 2)} 年）"},
        {"k": "V3", "name": "常规 DPS 连续两年降幅 >20%",
         "hit": bool(v3_hit),
         "detail": f"近 5 年 DPS 同比：{'、'.join(f'{x * 100:+.1f}%' for x in drop2[-4:]) if drop2 else '—'}（汇率中性口径，剔除特别股息）"},
        {"k": "V4", "name": "审计非标 / 立案或重大处罚",
         "hit": bool(ann_hits) if ann else False,
         "detail": (f"近 12 个月公告标题命中监管关键词 {len(ann_hits)} 条" + (
             f"：{'；'.join(x['t'][:40] for x in ann_hits[:3])}" if ann_hits else "") if ann else "公告数据未获取")
                   + "；审计意见无结构化来源（缺口，未核验）"},
    ]
    veto_hit = any(v["hit"] for v in vetoes)

    # ---------------- 11) 闸门 / 档位 / 结论
    if y_a is None:
        gate, gate_tone = "无数据", "out"
    elif y_a >= y_threshold:
        gate, gate_tone = "进池", "ok"
    elif y_a >= 0.03:
        gate, gate_tone = "观察", "watch"
    else:
        gate, gate_tone = "剔除", "out"

    gap_to_buy = ((P_A / p_buy - 1) * 100) if (P_A and p_buy) else None

    # 警告：FCF 大幅下滑时给出实际同比拆解（不写死归因）
    warn_fcf = []
    if fcf_drop_now and not veto_hit:
        a_p, a_c = annual.get(FY - 1, {}), annual.get(FY, {})
        drv = []
        if a_p.get("ocf") is not None and a_c.get("ocf") is not None:
            drv.append(f"经营现金流 {a_p['ocf'] / 1e8:.0f}→{a_c['ocf'] / 1e8:.0f} 亿")
        if a_p.get("capex") is not None and a_c.get("capex") is not None:
            drv.append(f"资本开支 {a_p['capex'] / 1e8:.0f}→{a_c['capex'] / 1e8:.0f} 亿")
        if a_p.get("lease") is not None and a_c.get("lease") is not None:
            drv.append(f"租赁本金 {a_p['lease'] / 1e8:.0f}→{a_c['lease'] / 1e8:.0f} 亿")
        warn_fcf = [f"{FY} 年 FCF 同比大幅下滑（{fcf_prev / 1e8:.0f} → {fcf_now / 1e8:.0f} 亿"
                    + (f"：{'、'.join(drv)}" if drv else "") + "），需跟踪下一份年报现金流"]
    # 闸门门槛价（观察时展示：DPS / 门槛）
    gate_price = (dps_a / y_threshold) if dps_a else None
    if gate == "无数据":
        tier, tier_tone = "无数据", "out"
        tier_txt = "可持续股息率数据缺失（A 股实际 DPS 未取得），无法判定 4% 闸门；评分仅供跟踪。"
    elif gate != "进池":
        tier = "观察" if gate == "观察" else "剔除"
        tier_tone = "watch" if gate == "观察" else "out"
        tier_txt = (f"闸门未通过：可持续股息率 {_f(y_a, 2, 100, '%')} < 门槛 {_f(y_threshold, 2, 100, '%')}，"
                    f"档位只给「{tier}」（评分仅供跟踪，不输出买入档位；门槛价 ¥{_f(gate_price)}）。")
    elif veto_hit:
        tier, tier_tone = "回避", "out"
        tier_txt = "触发一票否决：" + "；".join(v["name"] for v in vetoes if v["hit"])
    elif quality is None:
        tier, tier_tone = "数据不足", "out"
        tier_txt = "质量评分数据不足，暂不建仓。"
    elif quality < 42:
        tier, tier_tone = "不建仓", "out"
        tier_txt = f"质量分 {quality}/70 < 42，不建仓。"
    elif p_buy is None:
        tier, tier_tone = "数据不足", "watch"
        tier_txt = "估值锚数据不足，暂不给出可建仓价。"
    elif buy_score >= 20:
        tier, tier_tone = ("低估·可分批" if buy_score >= 30 else "可建仓·首档"), "buy"
        tier_txt = f"质量分 {quality}/70；现价 {P_A:.2f} ≤ 可建仓价 {p_buy:.2f}，按档位纪律执行。"
    else:
        tier, tier_tone = "好公司，等价格", "watch"
        tier_txt = (f"质量分 {quality}/70；现价 {P_A:.2f} 高于可建仓价 {p_buy:.2f}（溢价 {_sgn((P_A / p_buy - 1), 1)}），"
                    f"当前不买，等回落或分红增长。")

    # ---------------- 12) 快照数据
    np_ttm_yi = (np_ttm / 1e8) if np_ttm is not None else None
    pe_a = (P_A * total_now / np_ttm) if np_ttm else None
    pb_a = (P_A * total_now / latest_b["equity"]) if latest_b["equity"] else None
    fv_total = latest_b["fv_cur"] + latest_b["fv_ncur"]

    div_hist = []
    for fy in range(DIV_FY - 5, DIV_FY + 1):
        dv = div_by_fy.get(fy) or {}
        div_hist.append({
            "fy": fy,
            "dps_cny": dv.get("dps_cny"),
            "dps_a": _r(dps_a_for(fy), 4),
            "payout": _r(payout[fy] * 100, 1) if payout.get(fy) is not None else None,
            "np": _r(annual.get(fy, {}).get("np") / 1e8, 1) if annual.get(fy, {}).get("np") else None,
            "special": bool(dv.get("special")),
        })

    latest_fy_row = annual.get(DIV_FY) or {}
    waterfall = [
        {"k": "经营现金流", "v": _r(latest_fy_row["ocf"] / 1e8, 1) if latest_fy_row.get("ocf") is not None else None},
        {"k": "资本开支", "v": _r(-latest_fy_row["capex"] / 1e8, 1) if latest_fy_row.get("capex") is not None else None},
        {"k": "租赁本金", "v": _r(-latest_fy_row["lease"] / 1e8, 1) if latest_fy_row.get("lease") is not None else None},
        {"k": "FCF", "v": _r(latest_fy_row["fcf"] / 1e8, 1) if latest_fy_row.get("fcf") is not None else None},
        {"k": "现金分红", "v": _r(-dividends_fy / 1e8, 1) if dividends_fy is not None else None},
    ]

    cov_years_out = [{
        "fy": x["fy"], "ocf": _r(x["ocf"] / 1e8, 1) if x["ocf"] else None,
        "capex": _r(x["capex"] / 1e8, 1) if x["capex"] else None,
        "lease": _r(x["lease"] / 1e8, 1) if x["lease"] else None,
        "fcf": _r(x["fcf"] / 1e8, 1) if x["fcf"] is not None else None,
        "div": _r(x["div"] / 1e8, 1) if x["div"] is not None else None,
        "cov": _r(x["cov"], 2) if x["cov"] is not None else None,
    } for x in cov_years]

    roe_hist = [{"fy": fy, "roe": _r((roe.get(fy) or 0) * 100, 2) if roe.get(fy) is not None else None}
                for fy in range(FY - 4, FY + 1)]
    margin_hist = [{"fy": fy,
                    "gross": _r((margins.get(fy) or {}).get("gross") * 100, 2) if (margins.get(fy) or {}).get("gross") is not None else None,
                    "net": _r((margins.get(fy) or {}).get("net") * 100, 2) if (margins.get(fy) or {}).get("net") is not None else None,
                    "ebitda": _r((margins.get(fy) or {}).get("ebitda") * 100, 2) if (margins.get(fy) or {}).get("ebitda") is not None else None}
                   for fy in range(FY - 4, FY + 1)]

    # 报告事件（最近 5 期，累计口径，含公告日）
    rep_events = []
    for r in a_main:
        if r["date"] > today or (r.get("notice") and r["notice"] > today):
            continue
        rep_events.append({
            "d": r["notice"] or r["date"], "kind": r["kind"], "period": r["date"],
            "rev": _r(r["rev"] / 1e8, 1) if r.get("rev") is not None else None,
            "rev_yoy": _r(r.get("rev_yoy"), 1), "np": _r(r["np"] / 1e8, 1) if r.get("np") is not None else None,
            "np_yoy": _r(r.get("np_yoy"), 1), "np_ded_yoy": _r(r.get("np_ded_yoy"), 1),
            "ded": _r(r["np_ded"] / 1e8, 1) if r.get("np_ded") is not None else None,
        })
        if len(rep_events) >= 5:
            break

    div_events_out = [{
        "d": r["ex_date"], "period": r["period"], "dps": _r(r["dps"], 4),
        "note": ("中期" if r["interim"] else "末期") + f" {r['dps']:.4f} 元/股",
    } for r in sorted([x for x in a_div if x.get("ex_date") and x.get("dps") is not None
                       and x["ex_date"] <= today],
                      key=lambda x: x["ex_date"], reverse=True)][:6]

    # 核心指标卡片
    pe_a_txt = _f(pe_a, 1, 1, "x")
    pb_a_txt = _f(pb_a, 2, 1, "x")
    core = [
        {"k": "PE (TTM)", "v": pe_a_txt,
         "s": f"TTM 归母 {_f(np_ttm_yi, 0)} 亿（总市值按 A 股现价 × 总股本）" if pe_a else ""},
        {"k": "PB", "v": pb_a_txt,
         "s": f"归母净资产 {_f(latest_b['equity'], 0, 1e-8)} 亿（每股净资产 ¥{_f(latest_b['equity'] / total_now if latest_b['equity'] else None, 2)}）" if pb_a else ""},
        {"k": "EV / EBITDA (TTM)", "v": _f(evda_now, 2, 1, "x"),
         "s": f"EV {_f(ev_now, 0, 1e-8)} 亿 ÷ 正常化 EBITDA {_f(T['ebitda'], 0, 1e-8)} 亿（= 经营溢利 + 折旧摊销）"},
        {"k": "股息率（A 股）", "v": _f(y_a, 2, 100, "%"),
         "s": f"DPS_A ¥{_f(dps_a, 4)} ÷ 现价 ¥{_f(P_A, 2)}"},
        {"k": "派息率", "v": _f(payout_now, 1, 100, "%"),
         "s": f"FY{DIV_FY}：DPS {_f(dps_cny, 3)} 元 × {_shares_for(f'{DIV_FY}-12-31')[0] / 1e8:.1f} 亿股 ÷ 归母 {_f(latest_fy_row.get('np'), 0, 1e-8)} 亿"},
        {"k": "FCF 覆盖分红（3年）", "v": _f(cov3, 2, 1, "x"),
         "s": f"FCF {_f(fcf_sum, 0, 1e-8)} 亿 ÷ 分红 {_f(div_sum, 0, 1e-8)} 亿 · {'不足' if (cov3 is not None and cov3 < 1) else '充足'}"},
        {"k": "OCF / 净利润（5年）", "v": _f(ocf_ni_5y, 2, 1, "x"), "s": f"{FY - 4}–{FY} 年均值"},
        {"k": "ROE (TTM)", "v": _f(roe_ttm, 1, 100, "%") if roe_ttm else "—",
         "s": f"近 5 年均值 {_f(roe_avg5, 1, 100, '%')}"},
        {"k": "营收 TTM 同比", "v": _sgn(T["营运收入"] / T_prev["营运收入"] - 1, 1) if (T.get("营运收入") and T_prev.get("营运收入")) else "—",
         "s": f"TTM 营收 {_f(T.get('营运收入'), 0, 1e-8)} 亿（{Q}）"},
        {"k": "归母 TTM 同比", "v": _sgn(np_ttm / T_prev["np"] - 1, 1) if (np_ttm and T_prev.get("np")) else "—",
         "s": (f"TTM 归母 {_f(np_ttm_yi, 0)} 亿；扣非 {_f(np_ded_ttm, 0, 1e-8)} 亿（占比 {_f(ded_ratio, 0, 100, '%')}）"
               if (np_ded_ttm and ded_ratio) else "")},
        {"k": "资产负债率", "v": _f(asset_liab, 1, 100, "%"),
         "s": f"有息负债（不含租赁）{_f(debt_ex_lease, 0, 1e-8)} 亿 · 商誉占净资产 {_f(gw_ratio, 1, 100, '%')}"},
        {"k": "净现金", "v": f"{_f(net_cash, 0, 1e-8)} 亿",
         "s": f"类现金 {_f(cash_like, 0, 1e-8)} 亿 − 有息负债 {_f(debt_all, 0, 1e-8)} 亿（不含 {_f(fv_total, 0, 1e-8)} 亿理财/金融资产）"},
    ]

    hero = {
        "price_a": P_A, "pct_a": aq["pct"],
        "yield_a": _r(y_a * 100, 2) if y_a is not None else None,
        "dps_a": _r(dps_a, 4), "dps_cny": _r(dps_cny, 4),
        "buy_price": _r(p_buy), "buy_price_raw": _r(p_buy_raw), "discount": discount,
        "gap_to_buy": _r(gap_to_buy, 1),
        "gate_price": _r(gate_price), "threshold": _r(y_threshold * 100, 2),
        "quality": quality, "buy_score": buy_score, "tier": tier, "tier_tone": tier_tone, "tier_txt": tier_txt,
        "band": {"div": band_div, "ev": band_ev, "combined": combined},
        "p52_high": _r(p_52w_high), "p52_low": _r(p_52w_low),
    }

    valuation = {
        "anchors": anchors, "buy_price_raw": _r(p_buy_raw), "discount": discount, "buy_price": _r(p_buy),
        "ratio": _r(ratio, 2) if ratio is not None else None,
        "yield": {"median": _r(y_med * 100, 2) if y_med is not None else None,
                  "p20": _r(y_p20 * 100, 2) if y_p20 is not None else None,
                  "p80": _r(y_p80 * 100, 2) if y_p80 is not None else None, "n_days": len(yl_vals),
                  "years": _r(y_n_years, 1)},
        "evda": {"cur": _r(evda_now, 2), "median": _r(mult_med, 2), "median5": _r(mult_med5, 2),
                 "target": _r(mult_target, 2), "p20": _r(mult_p20, 2), "p80": _r(mult_p80, 2),
                 "n": len(ev_hist), "years": _r(ev_hist_years, 1)},
        "band": {"div": band_div, "ev": band_ev, "combined": combined},
        "inputs": {"ebitda_ttm": _r(T["ebitda"] / 1e8, 1) if T.get("ebitda") is not None else None,
                   "debt": _r(debt_all / 1e8, 1),
                   "minority": _r(latest_b["minority"] / 1e8, 1), "cash_like": _r(cash_like / 1e8, 1),
                   "tower": _r(tower_value / 1e8, 1), "shares": total_now / 1e8,
                   "mcap_a": _r(mcap_a / 1e8, 1),
                   "ev": _r(ev_now / 1e8, 1), "y10": _r(y10 * 100, 2) if y10 is not None else None,
                   "cpi": _r(cpi_yoy * 100, 1) if cpi_yoy is not None else None,
                   "bs_date": BQ, "report_period": Q, "fy": FY, "div_fy": DIV_FY},
    }

    snap = {
        "schema": 1,
        "index": META,
        "asof": {
            "price_date": price_date, "quote_time_a": _fmt_time(aq["time"]),
            "fx_date": fx_date, "report_period": Q, "report_kind": (a_by_date.get(Q) or {}).get("kind"),
            "report_notice": (a_by_date.get(Q) or {}).get("notice"),
            "bs_date": BQ, "fy": FY, "div_fy": DIV_FY,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "degraded": fetch.degraded_sources(),
        },
        "verdict": {
            "gate": gate, "gate_tone": gate_tone,
            "gate_txt": f"4% 闸门（10Y {_f(y10, 2, 100, '%')} + 1pct 与 4% 取高 = {y_threshold * 100:.2f}%）："
                        f"可持续股息率 {_f(y_a, 2, 100, '%')} → {gate}；门槛价 ¥{_f(gate_price)}（DPS_A ÷ 门槛）",
            "veto_hit": veto_hit, "vetoes": vetoes,
            "quality": quality, "quality_earned": _r(earned, 1), "quality_possible": possible,
            "groups": group_scores, "buy_score": buy_score, "tier": tier, "tone": tier_tone, "tier_txt": tier_txt,
            "warnings": ([f"分红覆盖偏紧：近 3 年 FCF 仅覆盖分红 {cov3 * 100:.0f}%，缺口由净现金补足（净现金 ≈ {net_cash / dividends_fy:.1f} 年分红）"]
                         if (cov3 is not None and cov3 < 1 and not veto_hit and dividends_fy) else [])
                        + warn_fcf
                        + ([f"TTM 归母同比 {_sgn(np_ttm / T_prev['np'] - 1, 1)}、扣非 TTM 同比 {_sgn(ded_yoy, 1)}，盈利处于下行期"]
                           if (np_ttm is not None and T_prev.get("np") and ded_yoy is not None
                               and np_ttm < 0.95 * T_prev["np"] and ded_yoy < 0) else []),
        },
        "hero": hero,
        "core": core,
        "score_items": items,
        "dividend": {
            "fy": DIV_FY, "dps_cny": _r(dps_cny, 4), "dps_a": _r(dps_a, 4),
            "payout": _r(payout_now * 100, 1) if payout_now is not None else None,
            "dgr5": _r(dgr5 * 100, 1) if dgr5 is not None else None,
            "np_cagr5": _r(np_cagr5 * 100, 1) if np_cagr5 is not None else None,
            "rev_cagr5": _r(rev_cagr5 * 100, 1) if rev_cagr5 is not None else None,
            "payout_contrib": _r(payout_contrib * 100, 1) if payout_contrib is not None else None,
            "payout_driven": payout_driven, "history": div_hist, "waterfall": waterfall,
            "coverage": {"y3": _r(cov3, 2),
                         "fcf3": _r(fcf_sum / 1e8, 1) if cov_pairs else None,
                         "div3": _r(div_sum / 1e8, 1) if div_sum else None,
                         "years": cov_years_out},
            "ocf_ni": {"avg5": _r(ocf_ni_5y, 2),
                       "years": [{"fy": x["fy"], "v": _r(x["v"], 2)} for x in ocf_ni_years]},
        },
        "profit": {
            "roe_ttm": _r(roe_ttm * 100, 1) if roe_ttm is not None else None,
            "roe_avg5": _r(roe_avg5 * 100, 1) if roe_avg5 is not None else None,
            "roe_hist": roe_hist, "margin_hist": margin_hist,
            "ded_ttm": _r(np_ded_ttm / 1e8, 1) if np_ded_ttm is not None else None,
            "ded_ratio": _r(ded_ratio * 100, 1) if ded_ratio is not None else None,
            "ded_yoy": _r(ded_yoy * 100, 1) if ded_yoy is not None else None,
            "rev_ttm": _r(T["营运收入"] / 1e8, 0) if T.get("营运收入") is not None else None,
            "np_ttm": _r(np_ttm / 1e8, 0) if np_ttm is not None else None,
            "rev_ttm_yoy": _r((T["营运收入"] / T_prev["营运收入"] - 1) * 100, 1) if (T.get("营运收入") and T_prev.get("营运收入")) else None,
            "np_ttm_yoy": _r((np_ttm / T_prev["np"] - 1) * 100, 1) if (np_ttm and T_prev.get("np")) else None,
            "ebitda_ttm": _r(T["ebitda"] / 1e8, 0) if T.get("ebitda") is not None else None,
        },
        "safety": {
            "asset_liab": _r(asset_liab * 100, 1) if asset_liab is not None else None,
            "int_debt_ratio": _r(int_debt_ratio * 100, 2) if int_debt_ratio is not None else None,
            "goodwill_ratio": _r(gw_ratio * 100, 2) if gw_ratio is not None else None,
            "cash_like": _r(cash_like / 1e8, 0), "fv_assets": _r(fv_total / 1e8, 0),
            "debt_all": _r(debt_all / 1e8, 0), "debt_ex_lease": _r(debt_ex_lease / 1e8, 0),
            "net_cash": _r(net_cash / 1e8, 0),
            "avg_amt_3m_yi": _r(avg_amt_3m / 1e8, 2) if avg_amt_3m else None,
            "float_mcap_yi": _r(float_mcap_a / 1e8, 0),
            "ret1y": _r(ret1y * 100, 1) if ret1y is not None else None,
            "reg_window": len(ann_window), "reg_hits": len(ann_hits),
            "ann_earliest": ann_earliest,
        },
        "valuation": valuation,
        "events": {"reports": rep_events, "dividends": div_events_out},
        "gaps": [
            {"item": "审计意见", "why": "年报 PDF 文本无稳定结构化接口：D3 不评分、已从分母剔除；否决 V4 仅核监管公告部分。"},
            {"item": "受限资金 / 财务公司存款", "why": "合并报表未单独披露：类现金统一取「现金及等价物 + 短期存款 + 中长期存款」，"
                                                   f"剔除 {fv_total / 1e8:.0f} 亿公允价值计量的金融资产（偏保守）。"},
            {"item": "ARPU / 用户数 / 5G 渗透 / 分部利润 / CAPEX 指引", "why": "无结构化接口，按约定放弃，不参与评分。"},
            {"item": "分红承诺原文", "why": "文本披露：放弃；以连续分红、DGR、派息率稳定性替代。"},
        ],
        "dropped_fields": DROPPED_FIELDS,
        "notes": STATIC_NOTES + [
            f"FY{DIV_FY} 分红口径：公司公告人民币 DPS {_f(dps_cny, 4)}（用于派息率）；"
            f"A 股实际到手 {_f(dps_a, 4)}（用于股息率、股息率锚与 DGR 走势）。",
            "部分年度公司公告只披露港币 DPS（如 FY2020、FY2022 及 FY2023 末期），折算人民币时按该年末汇率计算；"
            "有人民币公告口径的派息直接用公告值。",
            f"历史股本分段：2022 年 A 股上市后 213.78 亿股（其中 A 股 9.03 亿股）、2025 年末 216.45 亿股、当前 {total_now / 1e8:.2f} 亿股；"
            "段内期权行权造成的小幅变动忽略不计（对 EV/EBITDA 分位影响 <0.5%）。",
            "正常化 EBITDA = 经营溢利 + 折旧与摊销（合并利润表口径）。经营溢利本身已位于利息收入、融资成本与"
            "「溢利其他项目」之上，因此不再加减利息收支；溢利其他项目（投资收益、公允价值变动、铁塔权益法损益、处置等）"
            "不进入 EBITDA。",
            f"EV/EBITDA 序列只买 A 股口径：EV = A 股收盘价 × 总股本 + 有息负债 + 少数股东权益 − 类现金 − 铁塔股权市值，"
            f"月度滚动（TTM EBITDA 与最新可得资产负债表在公告日之后才计入，无未来函数）；样本自 A 股上市（2022-01）起"
            f"仅 {ev_hist_years:.1f} 年（{len(ev_hist)} 个月），中位 {_f(mult_med, 2, 1, 'x')}、P20 {_f(mult_p20, 2, 1, 'x')}、"
            f"P80 {_f(mult_p80, 2, 1, 'x')}；只用 A 股价格与 A 股上市以来样本。",
            "新租赁准则（IFRS16）：租赁负债计入有息负债，使用权资产折旧包含在 D&A 中（EBITDA 已加回），"
            "租赁利息位于经营溢利之下。",
            "铁塔：EBITDA 不含铁塔权益法收益，因此序列 EV 中扣除、锚的股权价值中加回中移通信持有的中国铁塔"
            "49.15 亿股（27.93%）× 铁塔市价；铁塔 2018-08 上市前按 0 处理。",
            f"股息率历史自 A 股 2022-09（首个滚动 12 个月含两次派息的时点）起（{y_n_years:.1f} 年，{len(yl_vals)} 个交易日），"
            f"滚动 12 个月实际派息 ÷ 收盘价；中位数 {_f(y_med, 2, 100, '%')}、P20 {_f(y_p20, 2, 100, '%')}、P80 {_f(y_p80, 2, 100, '%')}。"
            if y_med else "股息率历史样本不足。",
        ],
    }
    return _clean(snap)


def _clean(obj):
    """numpy / NaN → JSON 安全值。"""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    if hasattr(obj, "item"):            # numpy 标量
        return _clean(obj.item())
    return obj


def main():
    snap = build()
    h = snap["hero"]
    v = snap["verdict"]
    print(f"=== 中国移动 {snap['asof']['price_date']} ===")
    print(f"A {h['price_a']} ({h['pct_a']:+.2f}%) | 股息率 {h['yield_a']}% | DPS_A {h['dps_a']} | 门槛 {h['threshold']}% | 闸门 {v['gate']}")
    print(f"质量分 {v['quality']}/70 | 买点分 {v['buy_score']}/30 | 档位 {v['tier']} — {v['tier_txt']}")
    print(f"三锚: " + " | ".join(f"{a['name']} {a['v']}" for a in snap["valuation"]["anchors"]))
    print(f"可建仓价 {h['buy_price']} (raw {h['buy_price_raw']} × {h['discount']}) | 现价溢价 {h['gap_to_buy']}%")
    print(f"合理区间: 股息率法 {h['band']['div']} | EV法 {h['band']['ev']} | 交集 {h['band']['combined']}")
    print("覆盖:", snap["dividend"]["coverage"]["y3"], "| 派息率:", snap["dividend"]["payout"],
          "| DGR5:", snap["dividend"]["dgr5"], "| 净利CAGR:", snap["dividend"]["np_cagr5"])
    print("估值:", {k: snap["valuation"]["evda"][k] for k in ("cur", "median", "target", "p20", "p80")})
    print("否决:", [(x["k"], x["hit"]) for x in v["vetoes"]])
    print("警告:", v["warnings"])
    for it in snap["score_items"]:
        print(f"  [{it['g']}] {it['k']} {it['label']}: {it['e']}/{it['w']} ({it['st']}) — {it['read']}")


if __name__ == "__main__":
    main()
