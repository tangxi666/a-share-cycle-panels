#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
白酒 · 适配器：baijiu_panel.build() → 快照 JSON（供 export_snapshot.py 写入 web/）

只做形状转换，不改任何计算逻辑：
  · D 是月度列表 → 按 months 拆成对齐数组
  · 档位一律调 baijiu_panel.tier_of()；着色/统计用 eff_tier()（顶部仅连续 2 月确认才算）
  · 引擎结论、拐点四条规则直接调 verdict() / inflection_flags()
  · 过期提示调 stale_notes()；阈值从 TH_BOT_PB / TH_TOP_PB / TH_PPI 读
  · bands = 有效档位（bottom/top/reduce）连续月份（同 draw ① 的 axvspan）
  · 按档位统计用 eff_tier 分组、_median 取中位（与面板 main() 同口径）
"""

import math
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import baijiu_panel as P  # noqa: E402

META = {"id": "baijiu", "name": "白酒", "code": "399997"}

TONE_COLORS = {"bottom": "#1B7A3F", "top": "#7B2D8E",
               "reduce": "#C0392B", "mid": "#666666", "na": "#8a8f98"}


def _fin(v):
    if v is None:
        return None
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def _pct(v):
    return "—" if v is None else f"{v:.0%}"


def _num(v, fmt):
    return "—" if v is None else format(v, fmt)


def _bands(D):
    """有效档位（bottom / top / reduce）连续月份合并 —— 同 draw ① 的 axvspan。
    顶部未确认的单月被 eff_tier 归入 mid，不上色、也不计入顶部统计。"""
    out, cur = [], None
    for i, d in enumerate(D):
        k = P.eff_tier(d)
        if k not in ("bottom", "top", "reduce"):
            if cur:
                out.append(cur)
                cur = None
            continue
        if cur and cur["tier"] == k and cur["to"] == i - 1:
            cur["to"] = i
        else:
            if cur:
                out.append(cur)
            cur = {"tier": k, "from": i, "to": i}
    if cur:
        out.append(cur)
    return out


def _tier_segs(D, key):
    hits = [d for d in D if P.eff_tier(d) == key]
    out = []
    for d in hits:
        if out and P._mi(d["m"]) - P._mi(out[-1][-1]["m"]) == 1:
            out[-1].append(d)
        else:
            out.append([d])
    return out


def _tier_stats(D):
    """按档位统计（与面板 main() 同口径：n / 段数 / 中位 / 最差；n<4 标样本不足）。"""
    out = {}
    for key in ("bottom", "mid", "reduce", "top"):
        segs = _tier_segs(D, key)
        vals = [d["fwd"] for sg in segs for d in sg if d["fwd"] is not None]
        if len(vals) < 4:
            out[key] = {"n": len(vals), "segs": len(segs), "median": None,
                        "worst": None, "insufficient": True}
            continue
        out[key] = {"n": len(vals), "segs": len(segs),
                    "median": _fin(P._median(vals)),
                    "worst": _fin(min(vals)), "insufficient": False}
    return out


def _aux_rows(D, cur):
    """⑤ 拐点灯与辅助指标（同 draw ⑤ 的 aux_rows，颜色在服务端定好）。"""
    rows = []
    if cur.get("pj_o"):
        yb, sb = cur["pj_o"], cur.get("pj_s")
        prem = cur.get("prem")
        sub = f"对合同价 {P.PRICE_CONTRACT:.0f} 溢价 {prem:+.0%}" if prem is not None \
            else f"合同价 {P.PRICE_CONTRACT:.0f}"
        if cur.get("pj_yoy") is not None:
            sub += f" · 同比 {cur['pj_yoy']:+.0%}"
        rows.append({"name": "飞天批价（原箱）", "value": f"{yb:.0f} 元",
                     "sub": sub,
                     "color": "#1B7A3F" if (prem is not None and prem > 0.2) else "#C0392B"})
        if sb:
            rows.append({"name": "飞天批价（散瓶）", "value": f"{sb:.0f} 元",
                         "sub": f"散瓶对原箱折价 {sb / yb - 1:+.1%}（历史上正常 50~100 元）",
                         "color": "#333333"})
    if cur.get("rev_yoy") is not None:
        t = f"营收 {cur['rev_yoy']:+.1f}%"
        if cur.get("profit_yoy") is not None:
            t += f" / 利润 {cur['profit_yoy']:+.1f}%"
        rows.append({"name": "规上酒饮茶 营收/利润", "value": t,
                     "sub": f"{cur.get('ind_ref') or '—'} · 累计同比 · 降幅收窄＝报表出清",
                     "color": "#1B7A3F" if cur["rev_yoy"] > 0 else "#C0392B"})
    if cur.get("fund_pct") is not None:
        ser = [d["fund_pct"] for d in D if d.get("fund_pct") is not None
               and d["m"] >= "2016-01"]
        pct = sum(1 for x in ser if x <= cur["fund_pct"]) / len(ser) if ser else None
        sub = f"{cur.get('fund_ref') or '—'}"
        if pct is not None:
            sub += f" · 2016 以来分位 {pct:.0%}"
        rows.append({"name": "基金持股占流通市值", "value": f"{cur['fund_pct']:.2f}%",
                     "sub": sub,
                     "color": "#1B7A3F" if (pct is not None and pct <= 0.30) else
                              "#C0392B" if (pct is not None and pct >= 0.70) else "#333333"})
    if cur.get("div") and cur.get("bond"):
        spread = cur["div"] - cur["bond"]
        rows.append({"name": "股息率 − 10Y 国债",
                     "value": f"{cur['div']:.2f}% − {cur['bond']:.2f}%",
                     "sub": f"利差 {spread:+.2f}pct · 股息率取申万白酒Ⅱ(801125)、国债滞后1月",
                     "color": "#1B7A3F" if spread > 1.5 else "#333333"})
    if cur.get("cash_rev"):
        rows.append({"name": "销售收现 / 营业收入",
                     "value": f"{cur['cash_rev'] * 100:.0f}%",
                     "sub": f"TTM 口径 · 截至 {cur.get('cash_ref') or '—'} · "
                            f"<100% 说明收入靠赊销或压货",
                     "color": "#1B7A3F" if cur["cash_rev"] >= 1.0 else "#C0392B"})
    if cur.get("prod") is not None:
        py = cur.get("prod_yoy")
        rows.append({"name": "白酒产量（折65度）", "value": f"{cur['prod']:.1f} 万千升",
                     "sub": (f"同比 {py:+.1f}%（{cur.get('prod_ref') or '—'}）· 供给仍在收缩"
                             if py is not None
                             else f"{cur.get('prod_ref') or '—'} · 同比缺失"),
                     "color": "#1B7A3F" if (py or 0) < 0 else "#C0392B"})
    else:
        rows.append({"name": "白酒产量（折65度）", "value": "—",
                     "sub": "统计局接口未返回", "color": "#999999"})
    if cur.get("p_pe") is not None and cur.get("p_pb") is not None:
        gap = cur["p_pe"] - cur["p_pb"]
        rows.append({"name": "PE 分位 − PB 分位",
                     "value": f"{cur['p_pe']:.0%} − {cur['p_pb']:.0%}",
                     "sub": f"差 {gap * 100:+.0f}pct · 盈利塌陷时 PE 分位失真，以 PB 为准",
                     "color": "#C0392B" if gap > 0.15 else "#333333"})
    return rows


def _verdict(D, cur, cur0):
    pb_p, ppi_p = cur.get("p_pb"), cur.get("ppi")
    ky, kn = P.tier_of(pb_p, ppi_p)
    eff = P.eff_tier(cur0)

    vl, vd, tone = P.verdict(D, cur["m"])
    fl = P.inflection_flags(D, cur["m"])
    checks = [{"name": n,
               "ok": None if f is None else bool(f),
               "mark": "✓" if f else ("✗" if f is False else "—"),
               "detail": d} for n, f, d in fl]
    ok_n = sum(1 for _n, f, _d in fl if f)
    av_n = sum(1 for _n, f, _d in fl if f is not None)

    inflate = ppi_p is not None and ppi_p >= P.TH_PPI
    ppi_yoy = (ppi_p - 100) if ppi_p is not None else None

    if ky == "bottom":
        full = (f"底部区：PB 扩张分位 {_pct(pb_p)} < {P.TH_BOT_PB:.0%} 且 "
                f"白酒PPI 同比 {_num(ppi_yoy, '+.1f')}% < +1%（{P.TH_PPI:.0f}）"
                f" —— 便宜 + 提价能力丧失")
    elif ky == "top":
        full = (f"顶部确认：PB 扩张分位 {_pct(pb_p)} ≥ {P.TH_TOP_PB:.0%} 且 "
                f"白酒PPI 同比 {_num(ppi_yoy, '+.1f')}% ≥ +1%（{P.TH_PPI:.0f}）")
        if not cur0.get("top_conf"):
            full += "　（只满足 1 个月，连续 2 个月才算确认 → 引擎归为「顶部未确认」）"
    elif ky == "reduce":
        full = (f"减仓区：PB 扩张分位 {_pct(pb_p)} ≥ {P.TH_TOP_PB:.0%}，"
                f"但白酒PPI 同比 {_num(ppi_yoy, '+.1f') if ppi_p is not None else '缺失'}"
                f"{'%' if ppi_p is not None else ''} 未达 +1% → 估值已贵、提价能力转弱")
    elif ky == "mid":
        full = "中间区：" + P.mid_reason(pb_p, ppi_p)
    else:
        full = "数据不足：" + ("PB 分位缺失" if pb_p is None else
                             "白酒PPI 数据缺失（2014-01 起才有分行业 PPI），无法判定")

    lines = [
        f"指数 {_num(cur.get('close'), '.0f')}　PB {_num(cur.get('pb'), '.2f')}"
        f"（扩张分位 {_pct(pb_p)}）　PE(TTM) {_num(cur.get('pe'), '.1f')}"
        f"（{_pct(cur.get('p_pe'))}，仅参照不进分档）",
        f"白酒PPI {_num(ppi_p, '.1f')}（同比 {_num(ppi_yoy, '+.1f')}%）"
        f"　截至 {cur.get('ppi_ref') or '—'}",
        f"产成品存货同比 {_num(cur.get('inv'), '+.1f')}%　截至 {cur.get('inv_ref') or '—'}"
        f"　｜　合同负债同比 "
        f"{_num(cur['cl_yoy'] * 100 if cur.get('cl_yoy') is not None else None, '+.1f')}%"
        f"　截至 {cur.get('cl_ref') or '—'}",
        f"销售收现/营收 "
        f"{_num(cur['cash_rev'] * 100 if cur.get('cash_rev') is not None else None, '.1f')}%"
        f"　｜　规上酒饮茶营收 {_num(cur.get('rev_yoy'), '+.1f')}% / 利润 "
        f"{_num(cur.get('profit_yoy'), '+.1f')}%（截至 {cur.get('ind_ref') or '—'}，累计）",
        f"基金持股占流通市值 {_num(cur.get('fund_pct'), '.2f')}%"
        f"（截至 {cur.get('fund_ref') or '—'}）　｜　白酒产量 "
        f"{_num(cur.get('prod'), '.1f')} 万千升（同比 {_num(cur.get('prod_yoy'), '+.1f')}%）",
    ]
    if cur.get("pj_o"):
        lines.append(
            f"飞天批价 原箱 {cur['pj_o']:.0f} / 散瓶 "
            f"{_num(cur.get('pj_s'), '.0f')} 元　同比 "
            f"{_num(cur['pj_yoy'] * 100 if cur.get('pj_yoy') is not None else None, '+.1f')}%"
            f"　对合同价 {P.PRICE_CONTRACT:.0f} 溢价 {_num(cur.get('prem') * 100 if cur.get('prem') is not None else None, '+.0f')}%")

    now = f"{_pct(pb_p)} / {_num(ppi_yoy, '+.1f') + '%' if ppi_yoy is not None else '—'}"
    if ky == "bottom":
        trig = [f"PB 扩张分位回升 ≥{P.TH_BOT_PB:.0%} 或 白酒PPI 同比回升 ≥+1%"
                f"（{P.TH_PPI:.0f}）→ 退出底部区（当前 {now}）"]
    elif ky == "top":
        trig = [f"PB 扩张分位回落 <{P.TH_TOP_PB:.0%} 或 白酒PPI 同比回落 <+1%"
                f"→ 退出顶部确认（当前 {now}）"]
    elif ky == "reduce":
        trig = [f"PB 扩张分位回落 <{P.TH_TOP_PB:.0%} → 回到中间区；"
                f"白酒PPI 同比回升 ≥+1% → 转为顶部确认（需连续 2 个月）（当前 {now}）"]
    elif ky == "mid":
        trig = [f"PB 分位 <{P.TH_BOT_PB:.0%} 且 白酒PPI 同比 <+1% → 底部区；"
                f"PB ≥{P.TH_TOP_PB:.0%} 且 PPI ≥+1% → 顶部确认（连续 2 月）；"
                f"PB ≥{P.TH_TOP_PB:.0%} 且 PPI <+1% → 减仓区（当前 {now}）"]
    else:
        trig = ["等待 PB 扩张分位 / 白酒PPI 数据恢复后重判"]

    return {
        "tier": eff,
        "tone": tone,
        "name": vl,
        "short": vl,
        "label": kn,
        "label_key": ky,
        "full": full,
        "engine": {"label": vl, "detail": vd, "tone": tone},
        "top_conf": bool(cur0.get("top_conf")),
        "checks": checks,
        "checks_ok": ok_n,
        "checks_av": av_n,
        "stats": _tier_stats(D),
        "aux": _aux_rows(D, cur),
        "lines": lines,
        "triggers": trig,
        "thresholds": {"bot_pb": P.TH_BOT_PB, "top_pb": P.TH_TOP_PB,
                       "ppi_th": P.TH_PPI,
                       "price_contract": P.PRICE_CONTRACT,
                       "price_lookback": P.PRICE_LOOKBACK,
                       "price_min_up": P.PRICE_MIN_UP},
    }


def make_snapshot():
    D, price = P.build()
    if not D:
        return None

    ms = [d["m"] for d in D]
    cur0 = D[-1]

    cur = {
        "m": cur0.get("m"),
        "close": _fin(cur0.get("close")),
        "pb": _fin(cur0.get("pb")),
        "p_pb": _fin(cur0.get("p_pb")),
        "pe": _fin(cur0.get("pe")),
        "p_pe": _fin(cur0.get("p_pe")),
        "ppi": _fin(cur0.get("ppi")),
        "ppi_yoy": (_fin(cur0["ppi"] - 100) if cur0.get("ppi") is not None else None),
        "ppi_ref": cur0.get("ppi_ref"),
        "inv": _fin(cur0.get("inv")),
        "inv_ref": cur0.get("inv_ref"),
        "cl_yoy": _fin(cur0.get("cl_yoy")),
        "cl_ref": cur0.get("cl_ref"),
        "cash_rev": _fin(cur0.get("cash_rev")),
        "cash_ref": cur0.get("cash_ref"),
        "rev_yoy": _fin(cur0.get("rev_yoy")),
        "profit_yoy": _fin(cur0.get("profit_yoy")),
        "ind_ref": cur0.get("ind_ref"),
        "fund_pct": _fin(cur0.get("fund_pct")),
        "fund_ref": cur0.get("fund_ref"),
        "prod": _fin(cur0.get("prod")),
        "prod_yoy": _fin(cur0.get("prod_yoy")),
        "prod_ref": cur0.get("prod_ref"),
        "pj_o": _fin(cur0.get("pj_o")),
        "pj_s": _fin(cur0.get("pj_s")),
        "pj_yoy": _fin(cur0.get("pj_yoy")),
        "prem": (_fin(cur0["pj_o"] / P.PRICE_CONTRACT - 1)
                 if cur0.get("pj_o") else None),
        "div": _fin(cur0.get("div")),
        "bond": _fin(cur0.get("bond")),
        "bond_ref": cur0.get("bond_ref"),
        "partial": cur0.get("m") == datetime.now().strftime("%Y-%m"),
    }

    vd = _verdict(D, cur, cur0)
    notes = list(P.stale_notes(cur))
    notes.append("批价无公开长历史，只做当前值展示；估值底历史上领先批价底约 10 个月")
    notes.append("2020-06~2021-01 为减仓区已知误报（其后 +77%、零回撤），规则保留不收紧阈值")
    vd["notes"] = notes

    return {
        "schema": 1,
        "index": META,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "months": ms,
        "series": {
            "close": [_fin(d.get("close")) for d in D],
            "pb": [_fin(d.get("pb")) for d in D],
            "pe": [_fin(d.get("pe")) for d in D],
            "p_pb": [_fin(d.get("p_pb")) for d in D],
            "p_pe": [_fin(d.get("p_pe")) for d in D],
            "ppi": [_fin(d.get("ppi")) for d in D],
            "inv": [_fin(d.get("inv")) for d in D],
            "cl_yoy": [_fin(d.get("cl_yoy")) for d in D],
            "cash_rev": [_fin(d.get("cash_rev")) for d in D],
            "rev_yoy": [_fin(d.get("rev_yoy")) for d in D],
            "profit_yoy": [_fin(d.get("profit_yoy")) for d in D],
            "fund_pct": [_fin(d.get("fund_pct")) for d in D],
            "prod": [_fin(d.get("prod")) for d in D],
            "prod_yoy": [_fin(d.get("prod_yoy")) for d in D],
            "pj_o": [_fin(d.get("pj_o")) for d in D],
            "pj_s": [_fin(d.get("pj_s")) for d in D],
            "div": [_fin(d.get("div")) for d in D],
            "bond": [_fin(d.get("bond")) for d in D],
        },
        "bands": _bands(D),
        "cur": cur,
        "verdict": vd,
    }
