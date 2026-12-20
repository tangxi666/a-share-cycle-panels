#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
沪深300 · 适配器：hs300_panel.build() → 快照 JSON（供 export_snapshot.py 写入 web/）

只做形状转换，不改任何计算逻辑：
  · {月份: 值} 按 months 对齐成数组（缺月为 None）
  · 股债比率 25% / 30% / 90% 扩张分位阈值线用 P.q_expand(..., 24) 预先算好
    （与面板 draw ④ 的调用完全同参数、同口径）
  · NaN/Inf → null，其余数值原样
  · verdict 原样透传（注意本面板 verdict 用 full 字段，不是 verdict 字段）
"""

import math
import sys
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import hs300_panel as P  # noqa: E402

META = {"id": "hs300", "name": "沪深300", "code": "000300"}


def _fin(v):
    if v is None:
        return None
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def series_to_arr(vals, ms):
    if not vals:
        return [None] * len(ms)
    return [_fin(vals.get(m)) for m in ms]


def make_snapshot():
    D = P.build()
    if not D:
        return None

    ms = D["ms"]
    cur, vd = D["cur"], D["verdict"]

    # 股债比率 25% / 30% / 90% 阈值线：逐月用扩张窗口算（同 draw ④）
    ratio_full = D.get("ratio_full") or {}
    ratio_win = D.get("ratio") or {}
    q25 = {m: P.q_expand(ratio_full, m, 0.25) for m in sorted(ratio_win)}
    q30 = {m: P.q_expand(ratio_full, m, 0.30) for m in sorted(ratio_win)}
    q90 = {m: P.q_expand(ratio_full, m, 0.90) for m in sorted(ratio_win)}

    macd = D.get("macd") or {}

    return {
        "schema": 1,
        "index": META,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "months": ms,
        "series": {
            "close": series_to_arr(D.get("close"), ms),
            "pb": series_to_arr(D.get("pb"), ms),
            "pe": series_to_arr(D.get("pe"), ms),
            "ma_dev": series_to_arr(D.get("ma_dev"), ms),
            "dd": series_to_arr(D.get("dd"), ms),
            "ratio": series_to_arr(ratio_win, ms),
            "ratio_q25": series_to_arr(q25, ms),
            "ratio_q30": series_to_arr(q30, ms),
            "ratio_q90": series_to_arr(q90, ms),
            "macd_dif": series_to_arr({m: macd[m][0] for m in macd}, ms),
            "macd_dea": series_to_arr({m: macd[m][1] for m in macd}, ms),
            "macd_bar": series_to_arr({m: macd[m][2] for m in macd}, ms),
        },
        "marks": {
            "macd_gold": D.get("macd_gold", []),
            "macd_dead": D.get("macd_dead", []),
        },
        "cur": {k: _fin(v) for k, v in cur.items()},
        "verdict": vd,
    }
