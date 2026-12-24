#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
策略 · ETF动量策略 · 适配器：etf_momentum_panel.build() → 快照 JSON（供 export_snapshot.py 写入 web/）

只做形状转换与展示文案整理，不改任何取数/回测逻辑：
  · meta / overall / years / trades / equity / latest 原样来自 etf_momentum_panel.build()
  · 页面端只做格式化与绘制，不做任何指标计算
  · 更新节奏：每个交易日（非周末）16:00 更新
"""

import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import etf_momentum_panel as P  # noqa: E402

META = {"id": "etf_momentum", "name": "ETF动量策略",
        "code": "159915 / 159589 / 159934 · 20日动量轮动"}


def _notes(snap):
    """规则与口径说明（参数取脚本常量，保持与实际计算一致）。"""
    meta, ov = snap["meta"], snap["overall"]
    pool_txt = " / ".join(f"{p['name']} {p['code']}" for p in meta["pool"])
    fee_txt = (f"双边佣金万{P.FEE_RATE * 10000:g}（{P.FEE_RATE * 100:g}%/边；无印花税/过户费/最低佣金）"
               if P.FEE_RATE > 0 else "不计佣金")
    lot_txt = "100 份（1 手）整数倍" if P.LOT_SIZE == 100 else f"{P.LOT_SIZE} 份整数倍"
    return [
        f"池子：{pool_txt}；三选一、永不空仓",
        f"信号：每个交易日收盘，近 {P.LOOKBACK} 日涨幅 = 当日复权收盘 ÷ {P.LOOKBACK} 个交易日前复权收盘 − 1，"
        f"最高者为目标持仓；并列时优先保留当前持仓，否则按池子顺序",
        f"交易：T 日收盘计算信号并按 T 日收盘价成交（无滑点）；目标 ≠ 当前持仓 → 卖出旧持仓、"
        f"全仓买入新标的；初始 {meta['initial']:,.0f} 元，买入按 {lot_txt}，"
        f"不足一手的零钱留存现金逐日统计；{fee_txt}",
        "价格：腾讯不复权日K + 天天基金分红送配页（fhsp）→ 自建前复权，保留 4 位小数并用于全部计算；"
        + "；".join(meta.get("adj_notes") or []),
        "分红/份额合并只调整复权价格（视同再投资，不单列现金分红），表内份额为复权份额口径；"
        "实际账户在份额合并日会对零碎份额上进位取整，与表内略有差异",
        "口径：逐日回撤 = 总资产 ÷ 历史最高总资产 − 1（先更新峰值）；年度最大回撤以年初资金为初始峰值、"
        "按年内总资产最高点逐日计算；年化按 250 交易日 / 年折算；"
        "基准为各年起点（首年首个回测日、其后上年末）收盘价买入持有；等权 = 三只 ETF 收益算术平均",
        f"回测区间 {ov['start']} ~ {ov['asof']}（{ov['days']} 个交易日），初始 "
        f"{ov['initial']:,.0f} → 期末 {ov['total']:,.2f} 元（{ov['ret']:+.2%}，年化 {ov['ann']:+.2%}）",
    ]


def make_snapshot():
    snap = P.build()
    ov, lt, meta = snap["overall"], snap["latest"], snap["meta"]
    short = {p["sym"]: p["short"] for p in meta["pool"]}
    hold = lt.get("hold")
    sig = lt.get("signal")
    label = f"持有{short[hold]}" if hold else "空仓"
    latest_txt = (f"累计 {ov['ret']:+.2%} · 最新信号 {short[sig]}"
                  f"（{meta['lookback']}日 {lt['chg20'][sig]:+.2%}）")
    return {
        "schema": 1,
        "index": META,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "asof": snap["meta"]["asof"],
        "verdict": {
            "tier": "backtest",
            "name": "最新持仓",
            "label": label,
            "short": latest_txt,
            "signal": short.get(sig),
            "hold": short.get(hold),
            "hold_days": ov["hold_days"],
        },
        "notes": _notes(snap),
        **snap,
    }


if __name__ == "__main__":
    import json
    s = make_snapshot()
    print("asof", s["asof"], "|", s["verdict"]["label"], "|", s["verdict"]["short"])
    print("years", [(y["year"], y["days"], round(y["ret"], 4)) for y in s["years"]])
    print("trades", len(s["trades"]), "| equity", len(s["equity"]),
          "| json bytes", len(json.dumps(s, ensure_ascii=False, separators=(",", ":"))))
