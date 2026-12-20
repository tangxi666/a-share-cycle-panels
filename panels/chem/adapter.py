#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
基础化工 · 适配器：chem_panel.build() → 快照 JSON（供 export_snapshot.py 写入 web/）

只做形状转换，不改任何计算逻辑：
  · D 是月度列表 → 按 months 拆成对齐数组
  · tier 判定一律调用 chem_panel.tier_of()（唯一入口），这里只把同一档位的
    连续月份合并成区间（bands）给图表上底色，与 draw() ③ 的 axvspan 同口径
    （要求 PB 与 PPI 分位都非空，才上色）
  · 辅助指标原样取 chem_panel.cached("chem_aux", fetch_aux)
  · verdict 文案照面板 ⑤ 的表格 + 结论区文案生成，阈值不另设
"""

import math
import sys
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import chem_panel as P  # noqa: E402

META = {"id": "chem", "name": "基础化工", "code": "801030"}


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
    """把同一档位（bottom/top/reduce）的连续月份合并成区间。
    与 draw() ③ 一致：只有 PB 与 PPI 分位都有值才上色。"""
    out = []
    cur = None
    for i, d in enumerate(D):
        k = None
        if d.get("p_pb") is not None and d.get("p_ppi") is not None:
            key = P.tier_of(d["p_pb"], d["p_ppi"])[0]
            if key in ("bottom", "top", "reduce"):
                k = key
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


def _verdict(cur):
    pb_p, ppi_p = cur.get("p_pb"), cur.get("p_ppi")
    ky, kn = P.tier_of(pb_p, ppi_p)

    if ky == "bottom":
        full = (f"底部区：PB 分位 {_pct(pb_p)} < 30% 且 化工PPI 分位 {_pct(ppi_p)} < 50%"
                f"（估值与价格周期同时见底）")
    elif ky == "top":
        full = (f"顶部确认：PB 分位 {_pct(pb_p)} ≥ 67% 且 化工PPI 分位 {_pct(ppi_p)} ≥ 67%"
                f"（估值与景气双高）")
    elif ky == "reduce":
        full = (f"减仓区：PB 分位 {_pct(pb_p)}、化工PPI 分位 {_pct(ppi_p)}，任一 ≥ 67%"
                f"（分批减仓的区间提示，不是清仓信号）")
    elif ky == "mid":
        full = (f"中间区：PB 分位 {_pct(pb_p)}、化工PPI 分位 {_pct(ppi_p)}，"
                f"未触发任何档位阈值")
    else:
        if pb_p is None and ppi_p is None:
            full = "数据不足：PB 与化工PPI 分位均缺失（分位需滚动 60 个月、最少 36 个月历史）"
        else:
            full = f"{kn}（PB 分位 {_pct(pb_p)}，化工PPI 分位 {_pct(ppi_p)}）"

    warn = None
    if ky == "reduce" and pb_p is not None and ppi_p is not None \
            and pb_p < 0.30 and ppi_p >= 2 / 3:
        warn = "PB 低但 PPI 高 —— 盈利已崩造成的假便宜，不是周期底"

    lines = [
        f"指数 {_num(cur.get('close'), '.1f')}　PB {_num(cur.get('pb'), '.2f')}"
        f"（分位 {_pct(pb_p)}）",
        f"化工PPI 同比 {_num(cur.get('ppi_yoy'), '+.1f')}%"
        f"　分位 {_pct(ppi_p)}　截至 {cur.get('ppi_ref') or '—'}",
        "门槛：底部区 PB<30% 且 PPI<50%　｜　减仓区 任一 ≥67%　｜　顶部确认 两者 ≥67%",
        "分位口径：PB 滚动 60 个月、化工PPI 滚动 60 个月（均最少 36 个月）",
    ]
    if cur.get("oil") is not None:
        ch = cur.get("oil_yoy")
        lines.append(
            f"原油 {cur['oil']:.0f} {cur.get('oil_unit') or '美元'}"
            + (f"（12 月 {ch:+.0%}）" if ch is not None else "")
            + "　成本端参考，不进公式")

    now = f"{_pct(pb_p)} / {_pct(ppi_p)}"
    if ky == "bottom":
        trig = [f"PB 分位回到 ≥30% 或 化工PPI 分位回到 ≥50% → 退出底部区（当前 {now}）"]
    elif ky == "top":
        trig = [f"PB 分位或 化工PPI 分位回落 <67% → 退出顶部确认（当前 {now}）"]
    elif ky == "reduce":
        trig = [f"PB 与 化工PPI 同时 ≥67% → 升级为顶部确认；"
                f"两者都回落 <67% → 退出减仓区（当前 {now}）"]
    elif ky == "mid":
        trig = [f"PB 分位 <30% 且 化工PPI 分位 <50% → 进入底部区；"
                f"任一 ≥67% → 进入减仓区（当前 {now}）"]
    else:
        trig = ["等待缺失的 PB / 化工PPI 分位数据恢复后重判"]

    return {
        "tier": ky,
        "name": kn,
        "short": kn,
        "full": full,
        "warn": warn,
        "lines": lines,
        "triggers": trig,
        "thresholds": {"bottom_pb": 0.30, "bottom_ppi": 0.50,
                       "high": 2 / 3, "roll_w": 60, "roll_min": 36},
    }


def make_snapshot():
    D, oil_unit = P.build()
    if not D:
        return None

    ms = [d["m"] for d in D]
    cur0 = D[-1]

    # 原油 12 个月涨幅：与 draw() ③ 的 io[-1]-12 同口径（按月份索引）
    oil_idx = [i for i, d in enumerate(D) if d.get("oil") is not None]
    oil_yoy = None
    if oil_idx and oil_idx[-1] >= 12 and D[oil_idx[-1] - 12].get("oil"):
        oil_yoy = D[oil_idx[-1]]["oil"] / D[oil_idx[-1] - 12]["oil"] - 1

    aux = P.cached("chem_aux", P.fetch_aux) or []

    cur = {
        "m": cur0.get("m"),
        "close": _fin(cur0.get("close")),
        "pb": _fin(cur0.get("pb")),
        "p_pb": _fin(cur0.get("p_pb")),
        "ppi": _fin(cur0.get("ppi")),
        "ppi_yoy": _fin(cur0["ppi"] - 100) if cur0.get("ppi") is not None else None,
        "ppi_ref": cur0.get("ppi_ref"),
        "p_ppi": _fin(cur0.get("p_ppi")),
        "oil": _fin(cur0.get("oil")),
        "oil_unit": oil_unit,
        "oil_yoy": _fin(oil_yoy),
        "partial": cur0.get("m") == datetime.now().strftime("%Y-%m"),
    }

    snap = {
        "schema": 1,
        "index": META,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "months": ms,
        "series": {
            "close": [_fin(d.get("close")) for d in D],
            "pb": [_fin(d.get("pb")) for d in D],
            "oil": [_fin(d.get("oil")) for d in D],
            "ppi": [_fin(d.get("ppi")) for d in D],
            "p_pb": [_fin(d.get("p_pb")) for d in D],
            "p_ppi": [_fin(d.get("p_ppi")) for d in D],
        },
        "bands": _bands(D),
        "aux": aux,
        "cur": cur,
        "verdict": _verdict(cur),
    }
    return snap
