#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
红利ETF 515180 · 适配器：dividend_515180.build() → 快照 JSON（供 export_snapshot.py 写入 web/）

只做形状转换，不改任何计算逻辑：
  · 行情/复权/指标/信号/统计/估值全部直接调用 dividend_515180.py 的原有函数
    （build → evaluate → snapshot → latest → summary_table → svg_price）
  · DataFrame / numpy → JSON 可序列化的 dict / list（NaN/Inf → None）
  · evaluate() 的今日信号、被压制买点、持续状态、提示原样透传
  · 图表沿用原面板的 SVG（svg_price），模板只负责内联渲染
"""

import math
import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import dividend_515180 as P  # noqa: E402

META = {"id": "dividend", "name": "红利ETF 515180", "code": "515180"}


def _clean(obj):
    """递归清理：numpy 标量 → Python，NaN/Inf → None（JSON 不允许 NaN）。"""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if obj is pd.NaT:
        return None
    return obj


def _records(df):
    if df is None or len(df) == 0:
        return []
    return _clean(df.to_dict("records"))


def _few(stats):
    """独立事件 < SAMPLE_MIN 的信号（短名），模板用来生成「样本提醒」。"""
    if stats is None or len(stats) == 0:
        return []
    out = []
    for _, r in stats[stats["独立次数"] < P.SAMPLE_MIN].iterrows():
        nm = str(r["信号"]).split("（")[0].split("：")[0]
        out.append({"name": nm, "ev": int(r["独立次数"])})
    return out


def make_snapshot():
    _d, e = P.build()
    bt = e.loc[P.BT_START:]
    today, stats, hints, suppressed, ongoing = P.evaluate(bt)
    snap = P.snapshot(e)
    val = P.latest()
    valtab = P.summary_table()
    st = P.overall(today)          # 与面板 render 同口径（卖点优先已生效）
    svg = P.svg_price(e)

    state = st.get("state", "无信号")
    tier = {"有买点": "buy", "有卖点": "sell"}.get(state, "none")

    return _clean({
        "schema": 1,
        "index": META,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "cur": snap,
        "verdict": {
            "tier": tier,
            "state": state,
            "buy_n": len(st.get("buy") or []),
            "sell_n": len(st.get("sell") or []),
            "buy_w": st.get("buy_w"),
            "sell_w": st.get("sell_w"),
        },
        "today": today,
        "suppressed": suppressed,
        "ongoing": ongoing,
        "hints": hints,
        "stats": _records(stats),
        "few": _few(stats),
        "valuation": val,
        "valtab": _records(valtab),
        "svg": svg,
        "thresholds": {
            "rsi6_buy": P.RSI6_BUY, "rsi24_buy": P.RSI24_BUY,
            "rsi6_sell": P.RSI6_SELL, "rsi24_sell": P.RSI24_SELL,
            "bias_sell": P.BIAS_SELL, "bias_combo": P.BIAS_SELL_COMBO,
            "mom20_sell": P.MOM20_SELL, "mom30_sell": P.MOM30_SELL,
            "etf_drop": P.ETF_DROP, "er_range": P.ER_RANGE,
            "sect_mom": P.SECT_MOM, "sample_min": P.SAMPLE_MIN,
            "bt_start": P.BT_START,
            "pe_cheap": P.PE_CHEAP, "pe_rich": P.PE_RICH,
        },
    })


if __name__ == "__main__":
    import json
    s = make_snapshot()
    print(json.dumps({k: v for k, v in s.items() if k not in ("svg", "stats")},
                     ensure_ascii=False, indent=1)[:1200])
    print("stats rows:", len(s["stats"]), "today:", len(s["today"]))
