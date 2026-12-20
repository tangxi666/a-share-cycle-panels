#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
半导体 · 适配器：semi_panel.build() → 快照 JSON（供 export_snapshot.py 写入 web/）

只做形状转换，不改任何计算逻辑：
  · D 是月度列表 → 按 months 拆成对齐数组
  · 档位一律用面板的 tier_seq()（带滞回的序列，与 draw ①/⑤ 同一条）
  · bands = tier_seq 中 bottom/pending/top 的连续区间（同 draw ① 的 axvspan）
  · verdict 文案照 tier_of / tier_margin / margin_parts 原函数输出；
    历史统计直接调 tier_stat / cell_stat / analogs（含 MIN_N 门槛，不另算）
  · 阈值全部从面板模块常量读取
"""

import math
import sys
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import semi_panel as P  # noqa: E402

META = {"id": "semi", "name": "半导体", "code": "801081"}


def _fin(v):
    if v is None:
        return None
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def _pct(v):
    """分位小数（0~1）→ 百分比文本"""
    return "—" if v is None else f"{v:.0%}"


def _num(v, fmt):
    return "—" if v is None else format(v, fmt)


def _bands(D, seq):
    """同一档位（bottom / pending / top）连续月份合并成区间；其余档位不上色。"""
    out = []
    cur = None
    for i, k in enumerate(seq):
        if k not in ("bottom", "pending", "top"):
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


def _stat_dict(st):
    if not st:
        return None
    return {"n": st.get("n"), "segs": len(st.get("segs") or []),
            "med": _fin(st.get("med")), "worst": _fin(st.get("worst")),
            "best": _fin(st.get("best"))}


def _verdict(D, cur, seq):
    pb_p, inv_p, ppi_v = cur.get("p_pb"), cur.get("p_inv"), cur.get("ppi")
    tkey = seq[-1]
    name = P.TIER_NAMES.get(tkey, "数据不足")
    st_t, st_n, st_note = P.tier_of(pb_p, inv_p, ppi_v)
    pbi, ivi = P.band(pb_p), P.band(inv_p)

    # ---------------- 结论文案（同 draw ⑤ / main 的语义） ----------------
    if tkey == "bottom":
        full = (f"底部区：PB 分位 {_pct(pb_p)} < {P.BAND[1]:.0%}"
                + (f"，电子存货分位 {_pct(inv_p)} 未到 {P.BOTTOM_VETO_INV:.0%} 否决线"
                   if inv_p is not None else "，存货分位缺失（未触发否决）"))
    elif tkey == "pending":
        full = (f"高位待确认：PB 分位 {_pct(pb_p)} ≥ {P.BAND[2]:.0%}，"
                f"但 电子设备PPI {_num(ppi_v, '.1f')} ≤ {P.TOP_PPI:.0f}"
                f"（同比 {_num(ppi_v - 100 if ppi_v is not None else None, '+.1f')}%，价格端未确认）")
    elif tkey == "top":
        if st_t == "top":
            full = (f"顶部确认：PB 分位 {_pct(pb_p)} ≥ {P.BAND[2]:.0%} 且 "
                    f"电子设备PPI {_num(ppi_v, '.1f')} > {P.TOP_PPI:.0f}"
                    f"（同比 {_num(ppi_v - 100 if ppi_v is not None else None, '+.1f')}%，价格端确认）")
        else:
            full = (f"顶部确认（滞回保持）：PB 分位 {_pct(pb_p)} 已低于 {P.BAND[2]:.0%} "
                    f"但仍在 {P.TOP_EXIT_PB:.0%} 之上，电子设备PPI {_num(ppi_v, '.1f')} 仍 > {P.TOP_PPI:.0f}"
                    f"（退出条件：PB 跌破 {P.TOP_EXIT_PB:.0%} 或 PPI 回落 ≤{P.TOP_PPI:.0f}）")
    elif tkey == "mid":
        if st_note:
            full = f"中间区：{st_note}（PB 分位 {_pct(pb_p)}）"
        else:
            full = (f"中间区：PB 分位 {_pct(pb_p)}"
                    f"（底部区 <{P.BAND[1]:.0%}，高位侧 ≥{P.BAND[2]:.0%}）")
    else:
        full = f"数据不足：{st_note or 'PB 分位缺失'}"

    hyster = (tkey != st_t)
    if hyster:
        hyster_note = f"滞回保持当前档位（静态判定为{st_n}）"
    else:
        hyster_note = None

    # ---------------- 边界余量（面板原函数） ----------------
    mg = P.tier_margin(pb_p, inv_p, ppi_v, tkey)
    margin_txt, narrow = P.margin_parts(mg) if mg else ("", False)
    warn = margin_txt if narrow else None
    margin = None if narrow else (margin_txt or None)

    # ---------------- 数据过期提示（同 main 的检查） ----------------
    notes = []
    for nm, mk, lim in (("存货", cur.get("inv_src"), 2), ("PPI", cur.get("ppi_src"), 2)):
        age = P.stale_months(mk)
        if age is not None and age > lim:
            notes.append(f"{nm}数据已滞后 {age} 个月（最新 {mk}），检查统计局接口或 PPI 分段 cid")

    # ---------------- 判定腿 ✓（同 draw ⑤ 的语义：支持当前档位才打勾） ----------------
    ok_inv_lo = ivi is not None and ivi == 0
    ok_ppi_hi = ppi_v is not None and ppi_v > P.TOP_PPI
    m_pb, m_iv, m_pp = {
        "bottom": (pbi == 0, ok_inv_lo, False),
        "top": (pbi == 2, False, ok_ppi_hi),
        "pending": (pbi == 2, False, False),
    }.get(tkey, (False, False, False))
    legs = []
    if pbi is not None:
        legs.append({"name": "PB 分位", "value": f"{pb_p:.0%}",
                     "state": P.BAND_NAMES[pbi], "ok": bool(m_pb), "color": "#C0392B"})
    if ivi is not None:
        legs.append({"name": "存货分位", "value": f"{inv_p:.0%}",
                     "state": P.BAND_NAMES[ivi], "ok": bool(m_iv), "color": "#1F6FB2"})
    if ppi_v is not None:
        legs.append({"name": "电子设备PPI", "value": f"{ppi_v:.1f}",
                     "state": "已转正" if ok_ppi_hi else "未转正",
                     "ok": bool(m_pp), "color": "#D68910"})

    # ---------------- 历史统计（直接用面板函数；带滞回同一序列） ----------------
    stats = {"tier": _stat_dict(P.tier_stat(D, tkey, seq))}
    cc = P.cell_stat(D, pbi, ivi) if pbi is not None and ivi is not None else None
    if cc:
        stats["cell"] = {"n": cc["n"], "segs": cc["segs"], "med": _fin(cc["med"]),
                         "worst": _fin(cc["worst"])}

    # ---------------- 最相似的历史月份（面板 analogs） ----------------
    ag = P.analogs(D, {"p_pb": pb_p, "p_inv": inv_p}, k=5)
    analogs = [{"m": d["m"], "p_pb": _fin(d["p_pb"]), "p_inv": _fin(d["p_inv"]),
                "p_ppi": _fin(d["p_ppi"]), "ppi": _fin(d["ppi"]),
                "fwd": _fin(d["fwd"]), "dist": round(dist, 3)}
               for dist, d in ag]

    # ---------------- 说明行 ----------------
    lines = [
        f"指数 {_num(cur.get('close'), '.1f')}　PB {_num(cur.get('pb'), '.2f')}"
        f"（分位 {_pct(pb_p)}）",
        f"电子产成品存货 {_num(cur.get('inv'), '+.1f')}%（{cur.get('inv_src') or '—'}）"
        f"　分位 {_pct(inv_p)}",
        f"电子设备PPI {_num(ppi_v, '.1f')}"
        f"（同比 {_num(cur.get('ppi_yoy'), '+.1f')}%，{cur.get('ppi_src') or '—'}）"
        f"　分位 {_pct(cur.get('p_ppi'))}",
        f"判定：底部区 PB<{P.BAND[1]:.0%}（存货≥{P.BOTTOM_VETO_INV:.0%} 否决）｜"
        f"高位待确认 PB≥{P.BAND[2]:.0%} 且 PPI≤{P.TOP_PPI:.0f}｜"
        f"顶部确认 PB≥{P.BAND[2]:.0%} 且 PPI>{P.TOP_PPI:.0f}"
        f"（滞回：PB 跌破 {P.TOP_EXIT_PB:.0%} 或 PPI≤{P.TOP_PPI:.0f} 退出）",
        f"口径：存货/PPI 按发布滞后 {P.INV_LAG} 个月对齐（统计局次月公布）；"
        f"PB 分位滚动 60 月（2013 起可算），存货分位 2021 起可算",
    ]

    # ---------------- 切换条件 ----------------
    now = f"{_pct(pb_p)} / {_pct(inv_p)} / {_num(ppi_v, '.1f')}"
    if tkey == "bottom":
        trig = [f"PB 分位回升 ≥{P.BAND[1]:.0%} 或 存货分位升到 ≥{P.BOTTOM_VETO_INV:.0%}（否决）"
                f" → 退出底部区（当前 PB / 存货 / PPI：{now}）"]
    elif tkey == "top":
        trig = [f"PB 分位跌破 {P.TOP_EXIT_PB:.0%} 或 电子设备PPI 回落 ≤{P.TOP_PPI:.0f}"
                f" → 退出顶部确认（滞回退出条件；当前 {now}）"]
    elif tkey == "pending":
        trig = [f"电子设备PPI 升破 {P.TOP_PPI:.0f}（同比转正）→ 升为顶部确认；"
                f"PB 分位跌破 {P.BAND[2]:.0%} → 回到中间区（当前 {now}）"]
    elif tkey == "mid":
        if pbi == 0 and ivi == 2:
            trig = [f"存货分位回落到 <{P.BOTTOM_VETO_INV:.0%} → 进入底部区"
                    f"（PB 已 <{P.BAND[1]:.0%}；当前 {now}）"]
        else:
            trig = [f"PB 分位跌破 {P.BAND[1]:.0%}（且存货分位 <{P.BOTTOM_VETO_INV:.0%}）→ 底部区；"
                    f"PB 升破 {P.BAND[2]:.0%} → 高位侧（PPI>{P.TOP_PPI:.0f} 为顶部确认，否则高位待确认）"
                    f"（当前 {now}）"]
    else:
        trig = ["等待 PB 分位 / 电子存货 / PPI 数据恢复后重判"]

    return {
        "tier": tkey,
        "name": name,
        "short": name,
        "full": full,
        "static_tier": st_t,
        "static_name": st_n,
        "hysteresis": {"active": hyster, "note": hyster_note},
        "margin": margin,
        "warn": warn,
        "notes": notes,
        "legs": legs,
        "stats": stats,
        "analogs": analogs,
        "lines": lines,
        "triggers": trig,
        "thresholds": {
            "band_lo": P.BAND[1], "band_hi": P.BAND[2],
            "top_ppi": P.TOP_PPI, "top_exit_pb": P.TOP_EXIT_PB,
            "veto_inv": P.BOTTOM_VETO_INV, "inv_lag": P.INV_LAG,
            "ppi_lag": P.PPI_LAG, "max_stale": P.MAX_STALE, "min_n": P.MIN_N,
        },
    }


def make_snapshot():
    D = P.build()
    if not D:
        return None

    ms = [d["m"] for d in D]
    cur0 = D[-1]
    aux = P.cached("semi_aux", P.fetch_aux)
    if not isinstance(aux, list):
        aux = []

    seq = P.tier_seq(D)

    cur = {
        "m": cur0.get("m"),
        "close": _fin(cur0.get("close")),
        "pb": _fin(cur0.get("pb")),
        "p_pb": _fin(cur0.get("p_pb")),
        "inv": _fin(cur0.get("inv")),
        "inv_src": cur0.get("inv_src"),
        "p_inv": _fin(cur0.get("p_inv")),
        "ppi": _fin(cur0.get("ppi")),
        "ppi_src": cur0.get("ppi_src"),
        "ppi_yoy": _fin(cur0["ppi"] - 100) if cur0.get("ppi") is not None else None,
        "p_ppi": _fin(cur0.get("p_ppi")),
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
            "inv": [_fin(d.get("inv")) for d in D],
            "ppi": [_fin(d.get("ppi")) for d in D],
            "p_pb": [_fin(d.get("p_pb")) for d in D],
            "p_inv": [_fin(d.get("p_inv")) for d in D],
            "p_ppi": [_fin(d.get("p_ppi")) for d in D],
        },
        "tiers": list(seq),
        "bands": _bands(D, seq),
        "aux": aux,
        "cur": cur,
        "verdict": _verdict(D, cur, seq),
    }
