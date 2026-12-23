#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
美元美债走势 · 适配器：usd_ust_chart 的取数/缓存 → 快照 JSON（供 export_snapshot.py 写入 web/）

只做形状转换，不改任何取数/计算逻辑：
  · 数据直接调 usd_ust_chart.cached() / fetch_dxy() / fetch_ust()（缓存目录共用）
  · 最新值、年内最高、中美利差、月度变动相关与 usd_ust_chart.main() 同口径
    （月度相关只对相邻月份差分，缺月跳过）
  · 图表：① 美元指数月线 ② 美债/中债 10Y 日线 ③ 中美利差日线（三条共用同一日期轴）

更新节奏：宏观主题两个面板（macro / usdust）由 export_snapshot.py 控制在
GitHub Actions 中仅在周五（北京时间）导出，其余交易日保留上周五快照。
"""

import math
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import usd_ust_chart as P  # noqa: E402

META = {"id": "usdust", "name": "美元美债走势", "code": "美元指数 × 10Y美债"}


def _fin(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(float(v)) else None
    return None


def make_snapshot():
    dxy = P.cached("dxy_monthly", P.fetch_dxy)
    ust = P.cached("ust_yields", P.fetch_ust)
    us_all = (ust or {}).get("us10y") or {}
    cn_all = (ust or {}).get("cn10y") or {}

    dx = {k: float(v) for k, v in dxy.items() if k >= P.START}
    us = {k: float(v) for k, v in us_all.items() if k[:4] >= P.START}
    cn = {k: float(v) for k, v in cn_all.items() if k[:4] >= P.START}
    if not dx or not us:
        print("  ! 美元指数或美债 10Y 数据不足，跳过导出")
        return None

    # 美债 10Y 月频（月末值覆盖）→ 与美元指数做月度变动相关
    usm = {}
    for k, v in sorted(us.items()):
        usm[k[:7]] = v

    cur_d = dx[max(dx)]
    cur_u = us[max(us)]
    cur_c = cn[max(cn)] if cn else None
    last_year = max(us)[:4]
    y_peak = [k for k in us if k.startswith(last_year)]
    peak_k = max(y_peak, key=lambda k: us[k]) if y_peak else None

    ks = sorted(set(usm) & set(dx))
    rho, rho_n = None, 0
    if len(ks) > 24:
        du, dd = [], []
        for i in range(1, len(ks)):
            if P._month_idx(ks[i]) - P._month_idx(ks[i - 1]) != 1:
                continue
            du.append(usm[ks[i]] - usm[ks[i - 1]])
            dd.append(dx[ks[i]] / dx[ks[i - 1]] - 1)
        if du:
            mx = sum(du) / len(du)
            my = sum(dd) / len(dd)
            num = sum((a - mx) * (b - my) for a, b in zip(du, dd))
            den = (sum((a - mx) ** 2 for a in du)
                   * sum((b - my) ** 2 for b in dd)) ** 0.5
            rho = round(num / den, 4) if den else 0.0
            rho_n = len(du)

    # 共同日期轴（美债/中债日线并集；中债缺失日为 null）
    y_dates = sorted(set(us) | set(cn))
    us_vals = [round(us[d], 3) if d in us else None for d in y_dates]
    cn_vals = [round(cn[d], 3) if d in cn else None for d in y_dates]

    sp_dates = sorted(set(us) & set(cn))
    spread_map = {d: us[d] - cn[d] for d in sp_dates}
    spread_vals = ([round(spread_map[d], 4) if d in spread_map else None
                    for d in y_dates])
    lo_k = min(sp_dates, key=lambda d: spread_map[d]) if sp_dates else None

    dxy_months = sorted(dx)
    cur_spread = spread_map[max(sp_dates)] if sp_dates else None
    spread_d = max(sp_dates) if sp_dates else None

    summary = (f"美元 {cur_d:.2f} · 美债 10Y {cur_u:.2f}%"
               + (f" · 中美利差 {cur_spread:+.2f}pp"
                  if cur_spread is not None else ""))

    cur = {
        "dxy": {"m": max(dx), "v": round(cur_d, 2)},
        "us10y": {"d": max(us), "v": round(cur_u, 3)},
        "cn10y": ({"d": max(cn), "v": round(cur_c, 3)} if cur_c is not None else None),
        "spread": ({"d": spread_d, "v": round(cur_spread, 4)}
                   if cur_spread is not None else None),
        "peak": ({"year": last_year, "d": peak_k, "v": round(us[peak_k], 3)}
                 if peak_k else None),
        "rho": {"v": rho, "n": rho_n},
        "spread_min": ({"d": lo_k, "v": round(spread_map[lo_k], 4)}
                       if lo_k is not None else None),
    }

    charts = {
        "dxy": {
            "months": dxy_months,
            "values": [round(dx[m], 3) for m in dxy_months],
        },
        "yields": {
            "dates": y_dates,
            "us": us_vals,
            "cn": cn_vals,
        },
        "spread": {
            "dates": y_dates,
            "values": spread_vals,
        },
    }

    notes = [
        "组合读法：美元强 + 利率高 → 全球流动性收紧，大宗与新兴市场承压；"
        "美元弱 + 利率低 → 风险资产顺风；两者背离 → 多为通胀/财政担忧而非宽松",
        "美元指数：东方财富 100.UDI（2010 起，日线按月末收盘聚合为月线）；"
        "美债 10Y：东方财富数据中心 RPTA_WEB_TREASURYYIELD / EMG00001310（1990 起）；"
        "中债 10Y：同接口 EMM00166466（2002 起）；图内展示 2010 年后",
        "月度变动相关 = 美债 10Y 月度变动（pp）与美元指数月度涨跌幅的 Pearson 相关；"
        "只对相邻月份差分（缺月跳过）",
        "宏观主题面板每周五 16:00 更新一次（其余交易日保留上次快照）",
    ]

    return {
        "schema": 1,
        "index": META,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "asof": max([max(us)] + ([max(cn)] if cn else [])),
        "cur": cur,
        "charts": charts,
        "verdict": {
            "tier": "chart",
            "name": "宏观周更",
            "label": summary,
        },
        "notes": notes,
    }


if __name__ == "__main__":
    import json
    s = make_snapshot()
    if not s:
        print("None")
    else:
        print("asof", s["asof"], "|", s["verdict"]["label"])
        print("cur", json.dumps(s["cur"], ensure_ascii=False))
        print("chart lens", {k: {kk: len(vv) for kk, vv in v.items()}
                              for k, v in s["charts"].items()})
        print("json bytes", len(json.dumps(s, ensure_ascii=False, separators=(",", ":"))))
