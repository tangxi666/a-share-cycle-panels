#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
个股 · 青岛啤酒（600600.SH，仅 A 股）· 消费收息规则面板 · 适配器

tsingtao_panel.build() 已完成取数、指标计算、评分、闸门、模型 A/B 与快照组装（含 _clean），
适配器只负责调用并把快照交给 export_snapshot.py 内联进 template.html。
  · 全自动取数（年度常量在 fetch.STATIC_DISCLOSURES，年报/统计局发布后更新）
  · 数据源失败时沿用旧缓存并在快照 asof.degraded 标注
  · 环境变量 TSINGTAO_REFRESH=1 可强制刷新全部数据源缓存
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import tsingtao_panel as P  # noqa: E402

META = {"id": "tsingtao", "name": "青岛啤酒", "code": "600600"}


def make_snapshot():
    return P.build()


if __name__ == "__main__":
    import json
    s = make_snapshot()
    print("asof", s["asof"]["price_date"], "|", s["verdict"]["tier"],
          "| quality", s["verdict"]["quality"], "| terminated", s["verdict"].get("terminated"))
    print("json bytes", len(json.dumps(s, ensure_ascii=False, separators=(",", ":"))))
