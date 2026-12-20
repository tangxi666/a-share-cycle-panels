#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
造纸 · 适配器：paper_panel.build() → 快照 JSON（供 export_snapshot.py 写入 web/）

只做形状转换，不改任何计算逻辑：
  · D 是月度列表 → 按 months 拆成对齐数组
  · 区间一律调 paper_panel.tier_of() / in_top_zone()；历史统计调 zone_stats()
  · ④ 直接调 compute_conditions(D) 与 verdict_of()（含 improving 字段）
  · 新鲜度/过期守卫调 freshness() / stale_sources()，阈值从 STALE_LIMITS 读
  · bands = bottom_zone / top_zone 连续月份（同 draw ① 的 axvspan）
"""

import math
import sys
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import paper_panel as P  # noqa: E402

META = {"id": "paper", "name": "造纸", "code": "801143"}

TIER_KEY = {"底部区": "bottom", "中间区": "mid", "无法判定": "na"}


def _s(v):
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
    """底部区 / 顶部区连续月份合并（同 draw ① 的逐月 axvspan）。"""
    out, cur = [], None
    for i, d in enumerate(D):
        if P.bottom_zone(d):
            k = "bottom"
        elif P.top_zone(d):
            k = "top"
        else:
            k = None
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


def _zone_dict(zs):
    return {"n_seg": zs["n_seg"], "n_full": zs["n_full"], "n_neg": zs["n_neg"],
            "median": _s(zs["median"]), "episodes": zs["episodes"],
            "episodes_full": zs["episodes_full"]}


def _checks_list(checks):
    return [{"name": c.name, "value": c.value, "sub": c.sub, "trend": c.trend,
             "tcol": c.tcol, "ok": bool(c.ok), "improving": bool(c.improving)}
            for c in checks]


def _verdict(D, cur, checks, fr, bad):
    pb_p, ppi_p = cur.get("p_pb"), cur.get("p_ppi")
    tier_name = P.tier_of(pb_p, ppi_p)
    key = TIER_KEY.get(tier_name, "na")
    topz = P.in_top_zone(pb_p, ppi_p)
    blocked_core = bool({"指数", "造纸PPI"} & set(bad))
    blocked_cond = bool(bad)

    lo_pb, lo_ppi = P.ZONE_BOTTOM
    hi_pb, hi_ppi = P.ZONE_TOP

    if key == "bottom":
        full = (f"底部区：PB 分位 {_pct(pb_p)} < {lo_pb:.0%} 且 "
                f"造纸PPI 分位 {_pct(ppi_p)} < {lo_ppi:.0%}")
    elif key == "mid":
        full = (f"中间区：PB 分位 {_pct(pb_p)}、造纸PPI 分位 {_pct(ppi_p)}"
                f"（底部区需 PB<{lo_pb:.0%} 且 PPI<{lo_ppi:.0%}）")
    else:
        full = "无法判定：PB 分位或造纸PPI 分位缺失"
    if blocked_core:
        full += "　⚠ 核心数据过期，结论仅供参考"

    top_note = None
    if topz:
        top_note = (f"顶部特征已出现：PB 分位 {_pct(pb_p)} ≥ {hi_pb:.0%} 且 "
                    f"造纸PPI 分位 {_pct(ppi_p)} ≥ {hi_ppi:.0%}"
                    f"（仅在图上紫色标注，不参与区间结论）")

    notes = []
    for k, v in fr.items():
        if k not in bad:
            continue
        lim = P.STALE_LIMITS.get(k, 3)
        desc = "没有任何数据" if v is None else f"落后 {v} 个月（上限 {lim}）"
        notes.append(f"数据新鲜度告警：{k} {desc}")
    if blocked_core:
        notes.append("指数 / 造纸PPI 过期 → ④⑤ 结论位已关闭")
    elif blocked_cond:
        notes.append("仅存货 / 固投过期 → ④ 条件判断关闭，⑤（PB×PPI）仍可用")

    checks_verdict, _ = P.verdict_of(checks, blocked_cond)
    r_pb, r_ppi = P.rho(D, "p_pb"), P.rho(D, "p_ppi")

    lines = [
        f"指数 {_num(cur.get('close'), '.1f')}　PB {_num(cur.get('pb'), '.2f')}"
        f"（分位 {_pct(pb_p)}）",
        f"造纸PPI {_num(cur.get('ppi'), '.1f')}"
        f"（同比 {_num(cur.get('ppi_yoy'), '+.1f')}%）　分位 {_pct(ppi_p)}"
        f"　数据月 {cur.get('src_ppi') or '—'}",
    ]
    if cur.get("pulp") is not None:
        lines.append(f"纸浆期货 SP0 {cur['pulp']:.0f} 元/吨（{cur.get('src_pulp') or '—'}）")
    lines.append(
        f"24月 ρ：PB {_num(r_pb, '+.2f')}　造纸PPI {_num(r_ppi, '+.2f')}"
        f"（Spearman，负值＝分位越低未来收益越高）")
    lines.append(
        f"口径：PB / 造纸PPI 滚动 60 个月（最少 36）；统计局来源统一滞后 "
        f"{P.LAG_PPI} 个月对齐；未来收益按日历月 +{P.HORIZON}")

    now = f"{_pct(pb_p)} / {_pct(ppi_p)}"
    if key == "bottom":
        trig = [f"PB 分位回升 ≥{lo_pb:.0%} 或 造纸PPI 分位回升 ≥{lo_ppi:.0%}"
                f" → 退出底部区（当前 {now}）"]
    elif key == "mid":
        trig = [f"PB 分位跌破 {lo_pb:.0%} 且 造纸PPI 分位跌破 {lo_ppi:.0%} → 进入底部区；"
                f"PB≥{hi_pb:.0%} 且 PPI≥{hi_ppi:.0%} → 顶部特征（仅标注）（当前 {now}）"]
    else:
        trig = ["等待 PB 分位 / 造纸PPI 分位数据恢复后重判"]

    return {
        "tier": key,
        "name": tier_name,
        "short": tier_name,
        "full": full,
        "top_zone": bool(topz),
        "top_note": top_note,
        "blocked": {"core": blocked_core, "cond": blocked_cond},
        "notes": notes,
        "checks": _checks_list(checks),
        "checks_verdict": checks_verdict,
        "checks_note": ("回测：①满24月3段中2段为负（−20%/−7%/+9%）　"
                        "②仅2段、无前瞻→无法验证　"
                        "③满24月13段中8段为负、中位 −10.8%（与「利好」相反）"),
        "rho": {"pb": _s(r_pb), "ppi": _s(r_ppi)},
        "zone": {"bottom": _zone_dict(P.zone_stats(D, P.bottom_zone)),
                 "top": _zone_dict(P.zone_stats(D, P.top_zone))},
        "lines": lines,
        "triggers": trig,
        "thresholds": {"bot_pb": lo_pb, "bot_ppi": lo_ppi,
                       "top_pb": hi_pb, "top_ppi": hi_ppi,
                       "lag_ppi": P.LAG_PPI, "lag_inv": P.LAG_INV,
                       "lag_cap": P.LAG_CAP, "stale": dict(P.STALE_LIMITS)},
    }


def make_snapshot():
    D = P.build()
    if not D:
        return None

    ms = [d["m"] for d in D]
    cur0 = D[-1]

    fr = P.freshness(D)
    bad = P.stale_sources(D)
    checks = P.compute_conditions(D)

    cur = {
        "m": cur0.get("m"),
        "close": _s(cur0.get("close")),
        "pb": _s(cur0.get("pb")),
        "p_pb": _s(cur0.get("p_pb")),
        "ppi": _s(cur0.get("ppi")),
        "ppi_yoy": _s(cur0["ppi"] - 100) if cur0.get("ppi") is not None else None,
        "src_ppi": cur0.get("src_ppi"),
        "p_ppi": _s(cur0.get("p_ppi")),
        "pulp": _s(cur0.get("pulp")),
        "src_pulp": cur0.get("src_pulp"),
        "inv": _s(cur0.get("inv")),
        "src_inv": cur0.get("src_inv"),
        "p_inv": _s(cur0.get("p_inv")),
        "cap": _s(cur0.get("cap")),
        "src_cap": cur0.get("src_cap"),
        "p_cap": _s(cur0.get("p_cap")),
        "partial": cur0.get("m") == P.ym_now(),
    }

    return {
        "schema": 1,
        "index": META,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "months": ms,
        "series": {
            "close": [_s(d.get("close")) for d in D],
            "pb": [_s(d.get("pb")) for d in D],
            "ppi": [_s(d.get("ppi")) for d in D],
            "pulp": [_s(d.get("pulp")) for d in D],
            "p_pb": [_s(d.get("p_pb")) for d in D],
            "p_ppi": [_s(d.get("p_ppi")) for d in D],
        },
        "bands": _bands(D),
        "cur": cur,
        "verdict": _verdict(D, cur, checks, fr, bad),
    }
