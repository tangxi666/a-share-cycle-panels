#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
有色金属 · 适配器：nonferrous_panel.build() → 快照 JSON（供 export_snapshot.py 写入 web/）

只做形状转换，不改任何计算逻辑：
  · D 是月度列表 → 按 months 拆成对齐数组；档位一律调 nonferrous_panel.tier_of()
  · bands：把同一档位（bottom / top）的连续月份合并成区间（同 draw ③ 的 axvspan）
  · aux 原样取 cached("nonferrous_aux", fetch_aux)（含申万二级行业 PB 行）
  · verdict 文案照 panel 的 tier_of / mid_reason / stale_notes / cg_warning 原文案
  · 阈值全部从面板模块常量读取，不另设
"""

import math
import sys
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import nonferrous_panel as P  # noqa: E402

META = {"id": "nonferrous", "name": "有色金属", "code": "801050"}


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
    """同档位（bottom / top）连续月份合并；与 draw ③ 一致逐月调 tier_of。"""
    out = []
    cur = None
    for i, d in enumerate(D):
        key = P.tier_of(d.get("p_pb"), d.get("p_cg"), d.get("p_nppi"))[0]
        k = key if key in ("bottom", "top") else None
        if k is None:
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


def _verdict(cur, D, aux):
    pb_p, cg_p, ppi_p = cur.get("p_pb"), cur.get("p_cg"), cur.get("p_nppi")
    ky, kn = P.tier_of(pb_p, cg_p, ppi_p)

    if ky == "bottom":
        full = (f"底部区：PB 分位 {_pct(pb_p)} < {P.TH_BOT_PB:.0%} 且 铜金比 分位 "
                f"{_pct(cg_p)} < {P.TH_BOT_CG:.0%}（估值便宜 + 风险偏好低）")
        note = "PB 便宜且风险偏好低 · 双确认底部"
    elif ky == "top":
        full = (f"顶部确认：PB 分位 {_pct(pb_p)} ≥ {P.TH_TOP_PB:.0%} 且 冶炼PPI 分位 "
                f"{_pct(ppi_p)} ≥ {P.TH_TOP_PPI:.0%}（估值贵 + 产品价格高，PPI 滞后 1 月）")
        note = "PB 已贵且产品价格在高位 · 双确认顶部"
    elif ky == "na":
        full = f"数据不足：{kn}"
        note = "PB 分位或铜金比分位缺失，无法定档"
    else:
        note = "卡在 " + P.mid_reason(pb_p, cg_p, ppi_p)
        extra = []
        if ppi_p is not None and ppi_p >= 0.67:
            extra.append(f"PPI {ppi_p:.0%} 仍处高位")
        hi = max((d["close"] for d in D if d.get("close")), default=None)
        if hi and cur.get("close") is not None:
            dd = cur["close"] / hi - 1
            if dd < -0.10:
                extra.append(f"指数已自高点回落 {abs(dd):.0%}")
        if extra:
            note += "；" + "，".join(extra)
        full = "中间区：" + note

    notes = list(P.stale_notes(cur))
    sat, sat_msg = P.cg_warning(D)
    if sat:
        notes.append(sat_msg)

    subs = [r for r in aux if r.get("is_sub")]
    sub_note = None
    if len(subs) >= 2:
        ordered = sorted(subs, key=lambda r: r["rank"])
        txt = "、".join(f"{r['name'][:-2]} {r['rank']:.0%}" for r in ordered)
        spread = ordered[-1]["rank"] - ordered[0]["rank"]
        sub_note = ("子行业 PB 分位：" + txt
                    + ("｜板块内部周期错位明显" if spread >= 0.40 else ""))

    lines = [
        f"指数 {_num(cur.get('close'), '.1f')}　PB {_num(cur.get('pb'), '.2f')}"
        f"（分位 {_pct(pb_p)}）",
        f"铜金比 {_num(cur.get('cg'), '.0f')}（分位 {_pct(cg_p)}"
        + (f"，数据月 {cur['cg_ref']}" if cur.get("cg_ref") and cur["cg_ref"] != cur.get("m") else "")
        + "）",
        f"冶炼PPI {_num(cur.get('nppi'), '.1f')}"
        f"（同比 {_num(cur.get('nppi_yoy'), '+.1f')}%）　分位 {_pct(ppi_p)}"
        f"　截至 {cur.get('nppi_ref') or '—'}",
        f"门槛：底部区 PB<{P.TH_BOT_PB:.0%} 且 铜金比<{P.TH_BOT_CG:.0%}　｜　"
        f"顶部确认 PB≥{P.TH_TOP_PB:.0%} 且 冶炼PPI≥{P.TH_TOP_PPI:.0%}",
    ]
    if cur.get("dxy") is not None:
        lines.append(
            f"美元指数 {cur['dxy']:.1f}"
            + (f"（12 月 {cur['dxy_yoy']:+.0%}）" if cur.get("dxy_yoy") is not None else "")
            + "　定价锚，不进公式")

    now = f"{_pct(pb_p)} / {_pct(cg_p)} / {_pct(ppi_p)}"
    if ky == "bottom":
        trig = [f"PB 分位回升 ≥{P.TH_BOT_PB:.0%} 或 铜金比 分位回升 ≥{P.TH_BOT_CG:.0%}"
                f" → 退出底部区（当前 PB / 铜金 / PPI：{now}）"]
    elif ky == "top":
        trig = [f"PB 分位回落 <{P.TH_TOP_PB:.0%} 或 冶炼PPI 分位回落 <{P.TH_TOP_PPI:.0%}"
                f" → 退出顶部确认（当前 PB / 铜金 / PPI：{now}）"]
    elif ky == "mid":
        if pb_p is not None and pb_p < P.TH_BOT_PB:
            trig = [f"铜金比 分位跌到 <{P.TH_BOT_CG:.0%} → 进入底部区（当前 {now}）"]
        elif pb_p is not None and pb_p < P.TH_TOP_PB:
            trig = [f"PB 分位跌到 <{P.TH_BOT_PB:.0%}（且铜金比<{P.TH_BOT_CG:.0%}）→ 底部区；"
                    f"PB≥{P.TH_TOP_PB:.0%} 且 冶炼PPI≥{P.TH_TOP_PPI:.0%} → 顶部确认（当前 {now}）"]
        else:
            trig = [f"冶炼PPI 分位升到 ≥{P.TH_TOP_PPI:.0%} → 进入顶部确认（当前 {now}）"]
    else:
        trig = ["等待 PB / 铜金比 / 冶炼PPI 分位数据恢复后重判"]

    return {
        "tier": ky,
        "name": kn,
        "short": kn,
        "full": full,
        "note": note,
        "notes": notes,
        "sub_note": sub_note,
        "lines": lines,
        "triggers": trig,
        "thresholds": {
            "bot_pb": P.TH_BOT_PB, "bot_cg": P.TH_BOT_CG,
            "top_pb": P.TH_TOP_PB, "top_ppi": P.TH_TOP_PPI,
            "pb_win": 60, "cg_win": P.CG_PCT_WIN, "ppi_win": 60,
        },
    }


def make_snapshot():
    D = P.build()
    if not D:
        return None

    ms = [d["m"] for d in D]
    cur0 = D[-1]
    aux = P.cached("nonferrous_aux", P.fetch_aux) or []

    # 美元指数 12 个月变化（与 draw ③ 的 dx[id_[-1]-12] 同口径，按月份索引）
    dxy_idx = [i for i, d in enumerate(D) if d.get("dxy") is not None]
    dxy_yoy = None
    if dxy_idx and dxy_idx[-1] >= 12 and D[dxy_idx[-1] - 12].get("dxy"):
        dxy_yoy = D[dxy_idx[-1]]["dxy"] / D[dxy_idx[-1] - 12]["dxy"] - 1

    cur = {
        "m": cur0.get("m"),
        "close": _fin(cur0.get("close")),
        "pb": _fin(cur0.get("pb")),
        "p_pb": _fin(cur0.get("p_pb")),
        "cg": _fin(cur0.get("cg")),
        "cg_ref": cur0.get("cg_ref"),
        "p_cg": _fin(cur0.get("p_cg")),
        "nppi": _fin(cur0.get("nppi")),
        "nppi_yoy": _fin(cur0["nppi"] - 100) if cur0.get("nppi") is not None else None,
        "nppi_ref": cur0.get("nppi_ref"),
        "p_nppi": _fin(cur0.get("p_nppi")),
        "dxy": _fin(cur0.get("dxy")),
        "dxy_ref": cur0.get("dxy_ref"),
        "dxy_yoy": _fin(dxy_yoy),
        "partial": cur0.get("m") == datetime.now().strftime("%Y-%m"),
    }

    return {
        "schema": 1,
        "index": META,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "months": ms,
        "series": {
            "close": [_fin(d.get("close")) for d in D],
            "pb": [_fin(d.get("pb")) for d in D],
            "cg": [_fin(d.get("cg")) for d in D],
            "nppi": [_fin(d.get("nppi")) for d in D],
            "dxy": [_fin(d.get("dxy")) for d in D],
            "p_pb": [_fin(d.get("p_pb")) for d in D],
            "p_cg": [_fin(d.get("p_cg")) for d in D],
            "p_nppi": [_fin(d.get("p_nppi")) for d in D],
        },
        "bands": _bands(D),
        "aux": aux,
        "cur": cur,
        "verdict": _verdict(cur, D, aux),
    }
