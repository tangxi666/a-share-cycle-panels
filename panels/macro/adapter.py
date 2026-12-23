#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
宏观 · 适配器：macro_panel.build() → 快照 JSON（供 export_snapshot.py 写入 web/）

只做形状转换与展示文案整理，不改任何计算逻辑：
  · 判定结论直接透传 macro_panel.judge() 的返回值（verdict / tier / lines / trigger）
  · 指标解读表 13 行按 macro_panel.draw() 表③ 的同一套口径（by_band / by_val）
    生成「当前值 / 分位 / 数据月 / 一句话解读」，颜色在服务端定好
  · 分位显示统一调 macro_panel.pct_txt()（一位小数，与 0.33/0.67 阈值一致）
  · 图表数据：① 社融存量同比 ② 国债收益率曲线 ③ 沪深300 PB（月度）
"""

import math
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import macro_panel as P  # noqa: E402

META = {"id": "macro", "name": "国内宏观经济", "code": "宏观环境"}

TIER_NAMES = {
    "double": "政策底 + 估值底 共振",
    "policy": "政策底已现",
    "val": "估值底 · 政策未转向",
    "none": "两个底都不具备",
    "na": "数据不全",
}

NOTES = [
    "判断框架：政策底（信用紧 + 流动性松 + 景气弱）与估值底（沪深300 PB 分位 <33%）"
    "各自是否成立；只做状态判断，不含任何前瞻收益",
    "流动性只用 10Y 国债收益率分位（<50% 为松，唯一有长历史的口径）；"
    "期限利差与 FDR007 仅作展示/短端校验，不参与判定",
    "分位口径：滚动 60 个观测（含当月）、最少 36 个观测；数据缺失按「未知」处理，"
    "不生成结论性文案，表内显示「待数据」",
    "社融同比：2019-12 之后的可比段（商务部增量 + Pipeworx 存量锚点按重叠月均残差反推），"
    "同比自 2020-12 起；历史组合样本起点由 36 期分位自然得到",
]


def _fin(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v if math.isfinite(float(v)) else None
    return None


def _fmt(v, spec, suf=""):
    v = _fin(v)
    return "—" if v is None else format(v, spec) + suf


def _table(D, cur, lc, spread, fdr):
    """指标解读表（与 macro_panel.draw() 表③ 同一套文案与配色）。"""
    now_month = datetime.now().strftime("%Y-%m")

    def V(k):
        return _fin(cur.get(k, {}).get("v"))

    def Pk(k):
        return _fin(cur.get(k, {}).get("p"))

    def M(k):
        return cur.get(k, {}).get("m") or "—"

    NA = ("待数据", "#999999")

    def by_band(p, lo_txt, mid_txt, hi_txt, lo_col, mid_col, hi_col):
        if p is None:
            return NA
        if p < P.TH_PCT:
            return lo_txt, lo_col
        if p < P.TH_PCT_HI:
            return mid_txt, mid_col
        return hi_txt, hi_col

    def by_val(v, fn):
        return NA if v is None else fn(v)

    def fv(k, spec, suf=""):
        return _fmt(V(k), spec, suf)

    def fp(k):
        p = Pk(k)
        return "—" if p is None else f"{P.pct_txt(p)} 分位"

    m1, m2 = V("M1"), V("M2")
    scissor = (f"{m1 - m2:+.1f}pct"
               if m1 is not None and m2 is not None else "—")
    mmonth = (max(M("M1"), M("M2")) if (m1 is not None and m2 is not None)
              else M("M1") if m1 is not None else M("M2"))
    pb_month = M("PB")
    if pb_month == now_month:
        pb_month += "*"

    fdrv = f"{fdr.get('fdr007'):.2f}%" if fdr.get("fdr007") is not None else "—"
    fdr_p = _fin(fdr.get("pct30"))
    if fdr.get("fdr007") is None:
        fdr_note = NA
        fdr_pct = "—"
    elif fdr_p is None:
        fdr_note = ("无近30日分布，仅作参考", "#999999")
        fdr_pct = "—"
    else:
        fdr_note = by_band(fdr_p, "资金面宽松", "资金面中性", "资金面偏紧",
                           "#1B7A3F", "#666666", "#C0392B")
        fdr_pct = f"近30日 {P.pct_txt(fdr_p)}"

    if spread is None:
        spr_note = NA
    elif spread > 0.35:
        spr_note = ("偏陡 → 复苏预期", "#1B7A3F")
    elif spread > 0.15:
        spr_note = ("中性", "#666666")
    else:
        spr_note = ("偏平 → 衰退预期", "#C0392B")

    if m1 is None or m2 is None:
        scissor_note = NA
    elif m1 < m2:
        scissor_note = ("为负 → 资金不活化，经济活力弱", "#C0392B")
    elif m1 > m2:
        scissor_note = ("为正 → 资金活化，经济活性强", "#1B7A3F")
    else:
        scissor_note = ("为 0 → 资金活化程度持平", "#666666")

    groups = [
        ("信用与流动性", [
            ("社融存量同比", fv("社融", "+.1f", "%"), fp("社融"), M("社融"),
             *by_band(Pk("社融"), "历史低位，信用收缩", "中位", "历史高位，信用扩张",
                      "#C0392B", "#666666", "#1B7A3F")),
            ("M1 同比", fv("M1", "+.1f", "%"), fp("M1"), M("M1"),
             *by_band(Pk("M1"), "活钱偏少，投资意愿弱", "中性", "活钱充裕",
                      "#C0392B", "#666666", "#1B7A3F")),
            ("M2 同比", fv("M2", "+.1f", "%"), fp("M2"), M("M2"),
             *by_band(Pk("M2"), "货币扩张偏慢", "中性", "货币扩张偏快",
                      "#C0392B", "#666666", "#1B7A3F")),
            ("M1−M2 剪刀差", scissor, "—", mmonth, *scissor_note),
            ("期限利差 10年−1年",
             f"{spread:+.3f}pct" if spread is not None else "—",
             "无长历史", lc.get("date") or "—", *spr_note),
            ("FDR007（银行间 7 天）", fdrv, fdr_pct,
             fdr.get("date") or "—", *fdr_note),
        ]),
        ("景气与通胀", [
            ("PMI 制造业", fv("PMI", ".1f"), fp("PMI"), M("PMI"),
             *by_val(V("PMI"), lambda v: (
                 "荣枯线下（<50），景气偏弱", "#C0392B") if v < P.TH_PMI else (
                 "荣枯线上，景气扩张", "#1B7A3F"))),
            ("工增 同比", fv("工增", "+.1f", "%"), fp("工增"), M("工增"),
             *by_band(Pk("工增"), "生产偏弱", "中性", "生产偏强",
                      "#C0392B", "#666666", "#1B7A3F")),
            ("CPI 同比", fv("CPI", "+.1f", "%"), fp("CPI"), M("CPI"),
             *by_val(V("CPI"), lambda v: (
                 "低通胀，无政策压力", "#1B7A3F") if v < 2 else (
                 "通胀偏高，政策受限", "#C0392B"))),
            ("PPI 同比", fv("PPI", "+.1f", "%"), fp("PPI"), M("PPI"),
             *by_val(V("PPI"), lambda v: (
                 "工业品价格回升", "#1B7A3F") if v > 0 else (
                 "工业品价格通缩", "#666666"))),
        ]),
        ("需求", [
            ("社零 同比", fv("社零", "+.1f", "%"), fp("社零"), M("社零"),
             *by_band(Pk("社零"), "内需极弱", "内需中性", "内需偏强",
                      "#C0392B", "#666666", "#1B7A3F")),
            ("出口 同比", fv("出口", "+.1f", "%"), fp("出口"), M("出口"),
             *by_band(Pk("出口"), "外需偏弱", "外需中性", "外需过热，高位难持续",
                      "#666666", "#666666", "#C0392B")),
        ]),
        ("估值（对照）", [
            ("沪深300 PB", fv("PB", ".2f"), fp("PB"), pb_month,
             *by_band(Pk("PB"), "偏低估", "中性，不算便宜", "偏高估",
                      "#1B7A3F", "#666666", "#C0392B")),
        ]),
    ]
    return [
        {"group": g,
         "rows": [{"name": r[0], "value": r[1], "pct": r[2], "month": r[3],
                   "note": r[4], "color": r[5]} for r in rows]}
        for g, rows in groups
    ]


def make_snapshot():
    D = P.build()
    cur0 = D.get("cur") or {}
    # 完全没取到数据时返回 None（让 Actions 标红重试，不用空快照覆盖旧页面）
    have = sum(1 for k in ("社融", "M1", "M2", "PMI", "CPI", "PPI",
                           "社零", "出口", "工增", "PB")
               if _fin((cur0.get(k) or {}).get("v")) is not None)
    if have < 2:
        print("  ! 宏观面板有效指标不足 2 个，跳过导出")
        return None

    cur = {}
    for k, d in cur0.items():
        p = _fin(d.get("p"))
        cur[k] = {
            "v": _fin(d.get("v")), "p": p,
            "pct": P.pct_txt(p),
            "m": d.get("m"), "n": d.get("n"), "span": d.get("span"),
        }

    vd = D.get("verdict") or {}
    liq_p = _fin(vd.get("liq_p"))
    verdict = {
        "ok": bool(vd.get("ok")),
        "tier": vd.get("tier") or "na",
        "name": TIER_NAMES.get(vd.get("tier"), "—"),
        "label": vd.get("verdict") or "—",
        "full": vd.get("verdict") or "—",
        "credit": vd.get("credit") or "—",
        "liq": vd.get("liq") or "—",
        "liq_p": liq_p,
        "liq_pct": P.pct_txt(liq_p),
        "prosper": vd.get("prosper") or "—",
        "val": vd.get("val") or "—",
        "lines": list(vd.get("lines") or []),
        "triggers": list(vd.get("trigger") or []),
        "hist_ready": bool(vd.get("hist_ready")),
        "hist_start": vd.get("hist_start"),
        "hist_reason": vd.get("hist_reason") or "",
        "hist_months": list(vd.get("hist_months") or []),
        "key": vd.get("key"),
        "notes": NOTES,
    }

    yoy = D.get("yoy") or {}
    sr_months = sorted(yoy)
    sr_vals = [round(float(yoy[m]), 4) for m in sr_months]
    shrz = {
        "months": sr_months, "values": sr_vals,
        "min": min(sr_vals) if sr_vals else None,
        "max": max(sr_vals) if sr_vals else None,
        "last": sr_vals[-1] if sr_vals else None,
        "m": sr_months[-1] if sr_months else None,
        "pct": (cur.get("社融") or {}).get("pct"),
    }

    cv = D.get("curve") or {}
    lc = D.get("lc") or {}
    pts = []
    n_hidden = 0
    for x in (cv.get("points") or cv.get("curve_points") or []):
        try:
            m = float(x["remaining_maturity_years"])
            yv = float(x["mid_yield_pct"])
        except (KeyError, TypeError, ValueError):
            continue
        if m > 32:
            n_hidden += 1
            continue
        pts.append({"m": round(m, 3), "y": round(yv, 4)})
    pts.sort(key=lambda z: z["m"])
    spread = _fin(D.get("spread"))
    if spread is None:
        spread_note = "—"
    elif spread > 0.35:
        spread_note = "偏陡 → 市场预期未来增长/通胀回升"
    elif spread > 0.15:
        spread_note = "中性"
    else:
        spread_note = "偏平/倒挂 → 衰退预期"
    curve = {
        "points": pts, "hidden": n_hidden,
        "one_y": _fin(lc.get("yield_1y_pct")),
        "ten_y": _fin(lc.get("yield_10y_pct")),
        "date": lc.get("date") or cv.get("as_of"),
        "spread": spread,
        "spread_txt": (f"{spread:+.3f}pct" if spread is not None else "—"),
        "spread_note": spread_note,
    }

    pb = D.get("pb") or {}
    pb_months = sorted(pb)
    pb_vals = [round(float(pb[m]), 4) for m in pb_months]
    pb_chart = {
        "months": pb_months, "values": pb_vals,
        "last": pb_vals[-1] if pb_vals else None,
        "m": pb_months[-1] if pb_months else None,
        "pct": (cur.get("PB") or {}).get("pct"),
    }

    fdr = D.get("fdr") or {}
    health = list(D.get("health") or [])
    calib = D.get("calib")

    return {
        "schema": 1,
        "index": META,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "asof": curve["date"] or datetime.now().strftime("%Y-%m-%d"),
        "thresholds": {"pct_lo": P.TH_PCT, "pct_hi": P.TH_PCT_HI,
                       "pmi": P.TH_PMI, "liq": P.TH_LIQ},
        "cur": cur,
        "verdict": verdict,
        "table": _table(D, cur0, lc, spread, fdr),
        "charts": {"shrz": shrz, "curve": curve, "pb": pb_chart},
        "meta": {
            "liq_month": D.get("liq_month"),
            "hist_start": D.get("hist_start"),
            "hist_reason": D.get("hist_reason") or "",
            "calib": ({k: _fin(v) for k, v in calib.items()}
                      if isinstance(calib, dict) else None),
            "fdr": {"date": fdr.get("date"), "fdr007": _fin(fdr.get("fdr007")),
                    "pct30": _fin(fdr.get("pct30")), "n": fdr.get("n")},
            "curve_as_of": cv.get("as_of"),
        },
        "health": health,
    }


if __name__ == "__main__":
    import json
    s = make_snapshot()
    if not s:
        print("None")
    else:
        print("asof", s["asof"], "tier", s["verdict"]["tier"], s["verdict"]["label"])
        print("health", s["health"])
        print("table rows", sum(len(g["rows"]) for g in s["table"]))
        print("charts", {k: len(v.get("months") or v.get("points") or []) for k, v in s["charts"].items()})
        print(json.dumps(s, ensure_ascii=False)[:600])
