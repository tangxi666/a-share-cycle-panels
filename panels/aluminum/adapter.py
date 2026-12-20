#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
电解铝（申万三级 850551）· 适配器：aluminum_panel.build() → 快照 JSON

只做形状转换，不改任何计算逻辑：
  · build() 返回 (D, cur)；D 是月度列表 → 按 months 拆成对齐数组
  · 档位/结论一律调 aluminum_panel.tier_of() / verdict_of()（build 内已算好 d["tier"]/d["verdict"]）
  · 拐点确认调 inflection_flags() / inflection_flags_top()；底部拐点直接用 build 里的
    turn_flags / turn_count / bottom_turn
  · 按档位统计用 verdict_segs() + seg_perf()（同 main() 口径）
  · bands = 结论底色（bottom_c / bottom_w / top_c / top_w）连续月份（同 draw ① 的 axvspan）
  · 成本/库存/现货价格全部原样透传（验证项，不进档位）
"""

import math
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import aluminum_panel as P  # noqa: E402

META = {"id": "aluminum", "name": "电解铝", "code": "850551"}

VERDICT_KEYS = ("bottom_c", "bottom_w", "mid", "top_w", "top_c")


def _fin(v):
    if v is None:
        return None
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def _pct(v):
    return "—" if v is None else f"{v:.0%}"


def _pct1(v):
    """PB 分位接近阈值（29.9%）时用一位小数，避免显示「30% < 30%」的自相矛盾。"""
    return "—" if v is None else f"{v:.1%}"


def _num(v, fmt):
    return "—" if v is None else format(v, fmt)


def _bands(D):
    """结论底色连续月份合并（bottom_c / bottom_w / top_c / top_w）——
    同 draw ① 的 axvspan：确认更浓、待确认更淡，mid 不上色。"""
    out, cur = [], None
    for i, d in enumerate(D):
        k = d.get("verdict") or "na"
        if k not in ("bottom_c", "bottom_w", "top_c", "top_w"):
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


def _flag_list(d, top=False):
    f, n = (P.inflection_flags_top(d) if top else P.inflection_flags(d))
    items = [{"name": k, "ok": bool(v)} for k, v in f.items()]
    return {"items": items, "count": n, "total": len(items),
            "marks": " ".join(("✓" + k) for k, v in f.items() if v) or "（无）"}


def _stats(D):
    """按档位（结论状态）统计：n / 中位 / 最差 / 段数 + 每段明细（同 main()）。"""
    idx_map = {d["m"]: i for i, d in enumerate(D)}
    out = {}
    for key in VERDICT_KEYS:
        segs = P.verdict_segs(D, key)
        vals = [d["fwd"] for sg in segs for d in sg if d["fwd"] is not None]
        v = sorted(vals)
        seg_list = []
        for sg in segs:
            ret, mdd, full = P.seg_perf(D, idx_map, sg)
            span = len(D) - 1 - idx_map[sg[0]["m"]]
            seg_list.append({
                "from": sg[0]["m"], "to": sg[-1]["m"], "months": len(sg),
                "ret": _fin(ret), "mdd": _fin(mdd), "full": bool(full),
                "span": span if not full else None,
            })
        insufficient = len(vals) < 4
        out[key] = {
            "name": P.VERDICT_NAMES[key],
            "n": len(vals),
            "segs": len(segs),
            "insufficient": insufficient,
            "median": None if insufficient else _fin(P._median(v)),
            "worst": None if insufficient or not v else _fin(min(v)),
            "seg_list": seg_list,
        }
    return out


def _verdict(D, cur):
    p_pb = cur.get("p_pb")
    kv = cur.get("verdict") or "na"
    kn = P.VERDICT_NAMES.get(kv, "数据缺失")
    ky, kyn = P.tier_of(p_pb)

    if kv == "bottom_w":
        full = (f"底部待确认：PB 扩张分位 {_pct1(p_pb)} < {P.TH_BOT_PB:.0%}"
                f"（首月，连续 2 个月才升级为底部确认）")
    elif kv == "bottom_c":
        full = (f"底部确认：PB 扩张分位 {_pct1(p_pb)} < {P.TH_BOT_PB:.0%}，"
                f"且已连续 2 个月")
    elif kv == "top_w":
        full = (f"顶部待确认：PB 扩张分位 {_pct1(p_pb)} ≥ {P.TH_TOP_PB:.0%}"
                f"（首月，连续 2 个月才升级为顶部确认）")
    elif kv == "top_c":
        full = (f"顶部确认：PB 扩张分位 {_pct1(p_pb)} ≥ {P.TH_TOP_PB:.0%}，"
                f"且已连续 2 个月")
    elif kv == "mid":
        full = (f"中间区：PB 扩张分位 {_pct1(p_pb)}（底部区要 <{P.TH_BOT_PB:.0%}，"
                f"顶部确认要 ≥{P.TH_TOP_PB:.0%}）")
    else:
        full = "数据缺失：PB 扩张分位缺失（2017-04 起扩张分位，最少 24 个月）"

    flags_b = _flag_list(cur, top=False)
    flags_t = _flag_list(cur, top=True)
    tf = cur.get("turn_flags") or {}
    turn_names = [k for k, v in tf.items() if v]
    turn = {
        "signal": bool(cur.get("bottom_turn")),
        "count": cur.get("turn_count") or 0,
        "items": [{"name": k, "ok": bool(v)} for k, v in tf.items()],
        "names": turn_names,
    }

    wr_chg = cur.get("wr_chg3")
    wr_lab = ("去库加速" if (wr_chg is not None and wr_chg <= -0.20) else
              "去库放缓" if (wr_chg is not None and wr_chg < 0) else
              "累库" if wr_chg is not None else "—")

    lines = [
        f"估值位置：PB {_num(cur.get('pb'), '.2f')}（扩张分位 {_pct1(p_pb)}）→ {kn}",
        f"成本距离：铝价 {_num(cur.get('al'), '.0f')} 元/吨 vs 模型完全成本 "
        f"{_num(cur.get('cost'), '.0f')} ｜ 利润代理 {_num(cur.get('profit'), '+.0f')}"
        f"（未含折旧/费用）｜ 价差 {_num(cur.get('spread'), '.0f')}",
        f"库存边际：仓单 {_num(cur.get('wr'), '.0f')} 吨"
        f"（{cur.get('wr_src') or '—'}），近 3 月 "
        f"{_num(wr_chg * 100 if wr_chg is not None else None, '+.1f')}%（{wr_lab}）"
        f" ｜ 滚动 60 月分位 {_pct(cur.get('wr_pct'))}",
        f"供给/需求：原铝产量 {_num(cur.get('prod'), '.0f')} 万吨（同比 "
        f"{_num(cur.get('prod_yoy'), '+.1f')}%，截至 {cur.get('prod_ref') or '—'}）"
        f" ｜ 有色冶炼产能利用率 {_num(cur.get('cap'), '.1f')}%"
        f"（截至 {cur.get('cap_ref') or '—'}）",
        f"需求：新能源车产量同比 {_num(cur.get('nev_yoy'), '+.1f')}% ｜ "
        f"太阳能电池 {_num(cur.get('pv_yoy'), '+.1f')}% ｜ "
        f"汽车产量同比 {_num(cur.get('auto_yoy'), '+.1f')}%（需求 flag）",
    ]
    spot = cur.get("spot") or {}
    if spot.get("spot") is not None:
        lines.append(
            f"现货（生意社 {spot.get('date')}）：铝现货 {_num(spot.get('spot'), '.0f')}"
            f" ｜ 近月合约 {spot.get('near_contract') or '—'} "
            f"{_num(spot.get('near'), '.0f')} ｜ 基差 {_num(spot.get('basis'), '+.0f')}"
            f"（{spot.get('basis_pct', '—')}%）　不进公式")

    now = f"{_pct1(p_pb)}"
    if ky == "bottom":
        trig = [f"PB 扩张分位回升 ≥{P.TH_BOT_PB:.0%} → 回中间区（当前 {now}）；"
                f"连续 2 月 <{P.TH_BOT_PB:.0%} → 升级「底部确认」"]
    elif ky == "top":
        trig = [f"PB 扩张分位回落 <{P.TH_TOP_PB:.0%} → 回中间区（当前 {now}）；"
                f"连续 2 月 ≥{P.TH_TOP_PB:.0%} → 升级「顶部确认」"]
    elif ky == "mid":
        trig = [f"PB 分位 <{P.TH_BOT_PB:.0%} → 底部区（首月报「底部待确认」）；"
                f"PB 分位 ≥{P.TH_TOP_PB:.0%} → 顶部区（首月报「顶部待确认」）；"
                f"连续 2 个月在同侧才升级为「确认」"]
    else:
        trig = ["等待 PB 分位数据恢复后重判"]

    notes = [
        "档位只用 PB 扩张分位（2017-04 起、最少 24 个月；2019-03 起可判定）；"
        "成本、库存、拐点只做产业验证，不进档位",
        "成本模型：1.93×氧化铝 + 13500kWh×0.45 + 0.45t×4500 + 其他1000 —— "
        "电价/阳极/其他是假设值（免费端拿不到分省电价与阳极价），未含折旧/期间费用；"
        "研报含税完全成本 16,177–16,243（2026）仅作参照锚",
        "已知缺口：社会库存（周度需抓文章）、运行产能/开工率（周度）、分省电价、"
        "LME 库存（JS 渲染）；铝材出口（HS 7604/7606）未接",
        "PB 与利润高度同向（ρ≈+0.66）→ PB 只是估值位置，不是周期位置；"
        "铝价同比 ρ≈−0.11 不进档位（原草案「PB<30% 且铝价同比<0」把最好的几个月筛掉了）",
        "需求 flag 用汽车产量同比（2014-03 起）而非新能源车产量（仅 2023-04 起）；"
        "拐点 5 项单项无超额、合计计数单调，只做条件清单；底部拐点历史 n=11、中位 +27.1%（样本小）",
    ]

    return {
        "tier": kv,
        "name": kn,
        "short": kn,
        "full": full,
        "position": {"key": ky, "name": kyn},
        "flags": {"bottom": flags_b, "top": flags_t},
        "turn": turn,
        "cost": {
            "al": _fin(cur.get("al")), "ao": _fin(cur.get("ao")),
            "cost": _fin(cur.get("cost")), "profit": _fin(cur.get("profit")),
            "spread": _fin(cur.get("spread")),
            "anchor": list(P.COST_ANCHOR),
        },
        "wr": {
            "wr": _fin(cur.get("wr")), "src": cur.get("wr_src"),
            "pct": _fin(cur.get("wr_pct")), "chg3": _fin(wr_chg),
            "label": wr_lab,
        },
        "spot": spot,
        "stats": _stats(D),
        "lines": lines,
        "triggers": trig,
        "notes": notes,
        "policy": [{"m": p[0], "name": p[1], "color": p[2], "short": p[3]}
                   for p in P.POLICY],
        "thresholds": {
            "bot_pb": P.TH_BOT_PB, "top_pb": P.TH_TOP_PB,
            "turn_pb_max": P.TURN_PB_MAX, "pb_start": P.PB_START,
            "pb_min": P.PB_MIN, "regime_start": P.REGIME_START,
            "horizon": P.HORIZON, "wr_win": P.WR_WIN, "wr_min": P.WR_MIN,
            "cost_anchor": list(P.COST_ANCHOR),
        },
    }


def make_snapshot():
    D, cur0 = P.build()
    if not D:
        return None

    ms = [d["m"] for d in D]

    cur = {k: _fin(cur0.get(k)) for k in (
        "m", "close", "pb", "pe", "p_pb", "al", "ao", "price_yoy", "spread",
        "cost", "profit", "wr", "wr_pct", "wr_chg3", "prod", "prod_yoy",
        "nev_yoy", "pv_yoy", "cap", "auto_yoy")}
    cur["wr_src"] = cur0.get("wr_src")
    cur["prod_ref"] = cur0.get("prod_ref")
    cur["cap_ref"] = cur0.get("cap_ref")
    cur["partial"] = cur0.get("m") == datetime.now().strftime("%Y-%m")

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
            "al": [_fin(d.get("al")) for d in D],
            "ao": [_fin(d.get("ao")) for d in D],
            "spread": [_fin(d.get("spread")) for d in D],
            "cost": [_fin(d.get("cost")) for d in D],
            "profit": [_fin(d.get("profit")) for d in D],
            "price_yoy": [_fin(d.get("price_yoy")) for d in D],
            "wr": [_fin(d.get("wr")) for d in D],
            "wr_pct": [_fin(d.get("wr_pct")) for d in D],
            "prod_yoy": [_fin(d.get("prod_yoy")) for d in D],
            "nev_yoy": [_fin(d.get("nev_yoy")) for d in D],
            "pv_yoy": [_fin(d.get("pv_yoy")) for d in D],
            "auto_yoy": [_fin(d.get("auto_yoy")) for d in D],
            "cap": [_fin(d.get("cap")) for d in D],
        },
        "bands": _bands(D),
        "turns": [i for i, d in enumerate(D) if d.get("bottom_turn")],
        "cur": cur,
        "verdict": _verdict(D, cur0),
    }
