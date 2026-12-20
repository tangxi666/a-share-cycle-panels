#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
快照导出器：cyb_panel.build() → web/data/cyb.json

设计要点
  ① 不改动 cyb_panel.py 一行 —— 面板脚本随时可以替换成你本机的最新版。
  ② 零第三方依赖：导出路径不触发 matplotlib，Actions 上连 pip install 都省了。
  ③ 前端友好：所有月度序列都对齐到统一的 months 数组（缺月为 null），
     红利比的 15% / 30% 滚动阈值线由服务端算好直接下发，
     小程序 / H5 端零计算逻辑，纯展示。
  ④ NaN 防护：任何非有限浮点数一律转 null，保证输出是合法 JSON。

用法
  python export_snapshot.py            # 本地跑，写入 web/data/cyb.json
"""

import json
import math
import os
import sys
from datetime import datetime

import cyb_panel as P

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "web", "data", "cyb.json")


def _fin(v):
    """float 非有限值（NaN/Inf）→ None，其余原样返回。"""
    if v is None:
        return None
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def series_to_arr(vals, ms):
    """{月份: 值} → 按 ms 顺序对齐的数组（缺月为 None）。"""
    if not vals:
        return [None] * len(ms)
    return [_fin(vals.get(m)) for m in ms]


def export():
    D = P.build()
    if not D:
        print("!! 数据不足，导出中止（exit 1，Actions 会显示失败）")
        sys.exit(1)

    ms = D["ms"]
    cur, vd = D["cur"], D["verdict"]

    # 红利比 15% / 30% 滚动阈值线：逐月算好，前端只画不算
    ratio_full = D.get("ratio_full") or {}
    ratio_win = D.get("ratio") or {}
    q15 = {m: P.q_roll(ratio_full, m, 0.15, 120) for m in sorted(ratio_win)}
    q30 = {m: P.q_roll(ratio_full, m, 0.30, 120) for m in sorted(ratio_win)}

    macd = D.get("macd") or {}

    snap = {
        "schema": 1,
        "index": {"id": "cyb", "name": "创业板指", "code": "399006"},
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "months": ms,
        "series": {
            "close": series_to_arr(D.get("close"), ms),
            "pb": series_to_arr(D.get("pb"), ms),
            "star_pb": series_to_arr(D.get("star"), ms),
            "conc": series_to_arr(D.get("conc"), ms),
            "gap": series_to_arr(D.get("gap"), ms),
            "ma_dev": series_to_arr(D.get("ma_dev_series"), ms),
            "ratio": series_to_arr(ratio_win, ms),
            "ratio_q15": series_to_arr(q15, ms),
            "ratio_q30": series_to_arr(q30, ms),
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

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(snap, fh, ensure_ascii=False, separators=(",", ":"))

    kb = os.path.getsize(OUT) / 1024
    print(f"快照已写入 {OUT}（{kb:.1f} KB，{len(ms)} 个月，"
          f"tier={vd.get('tier')}）")
    return snap


if __name__ == "__main__":
    export()
