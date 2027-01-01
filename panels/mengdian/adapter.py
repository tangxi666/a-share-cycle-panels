#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
个股 · 华能蒙电（600863.SH，仅 A 股）· 电力收息规则面板 · 适配器

mengdian_panel.build() 已完成取数、指标计算、评分、三锚合成与快照组装（含 _clean），
适配器只负责调用并把快照交给 export_snapshot.py 内联进 template.html。
  · 全自动取数（年度常量在 fetch.STATIC_DISCLOSURES，年报/公告发布后更新）
  · 数据源失败时沿用旧缓存并在快照 asof.degraded 标注
  · 环境变量 MENGDIAN_REFRESH=1 可强制刷新全部数据源缓存
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import mengdian_panel as P  # noqa: E402

META = {"id": "mengdian", "name": "华能蒙电", "code": "600863"}


def make_snapshot():
    return P.build()


if __name__ == "__main__":
    import json
    s = make_snapshot()
    print("asof", s["asof"]["price_date"], "|", s["verdict"]["tier"],
          "| quality", s["verdict"]["quality"], "| buy_price", s["verdict"].get("buy_price"))
    print("json bytes", len(json.dumps(s, ensure_ascii=False, separators=(",", ":"))))
