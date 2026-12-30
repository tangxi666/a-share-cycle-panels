#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
个股 · 中国移动（600941.SH / 00941.HK）· 收息规则面板 · 适配器

cmcc_panel.build() 已完成取数、指标计算、评分、否决、三锚与快照组装（含 _clean），
适配器只负责调用并把快照交给 export_snapshot.py 内联进 template.html。
  · 全自动取数（无人工确认字段）；数据源失败时沿用旧缓存并在快照 asof.degraded 标注
  · 更新节奏：每个交易日（非周末）16:00 更新
  · 环境变量 CMCC_REFRESH=1 可强制刷新全部数据源缓存
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import cmcc_panel as P  # noqa: E402

META = {"id": "cmcc", "name": "中国移动", "code": "600941", "code_h": "00941"}


def make_snapshot():
    return P.build()


if __name__ == "__main__":
    import json
    s = make_snapshot()
    print("asof", s["asof"]["price_date"], "|", s["verdict"]["tier"],
          "| quality", s["verdict"]["quality"], "| buy", s["hero"]["buy_price"])
    print("json bytes", len(json.dumps(s, ensure_ascii=False, separators=(",", ":"))))
