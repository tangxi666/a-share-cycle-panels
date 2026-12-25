#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
策略 · 可转债双低 · V2 精简 · 适配器：panel_v2.build() → 快照 JSON（供 export_snapshot.py 写入 web/）

只做形状转换与展示文案整理，不改任何取数/回测逻辑：
  · meta / overall / latest / years / temp / equity / closed / rank / sim_next / compare / checks 原样来自
    panel_v2.build()（已在生成前通过 11 项一致性自检，任一失败直接报错不出快照）
  · 页面端只做格式化与绘制，不做任何指标计算
  · 更新节奏：每个交易日（非周末）16:00 更新（GitHub Actions daily.yml + EdgeOne cron）
  · 环境变量：CB_OFFLINE=1 只用本地缓存；CB_WAIT_SECONDS=900 数据未齐时最多等待的秒数
"""

import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import panel_v2 as P  # noqa: E402

META = {"id": "cb_double_low", "name": "可转债双低 · V2 精简",
        "code": "公告口径退出 + 温度降仓 + 30 只 · 每周最后交易日调仓"}


def _notes(snap):
    """规则与口径说明（参数/数字取快照，保持与实际计算一致）。"""
    o, meta, u = snap["overall"], snap["meta"], snap["meta"]["universe"]
    n_chk = len(snap["checks"])
    return [
        f"池子：沪深交易所上市可转债（剔除北交所 .NQ、2019 前退市、未上市）；调仓日筛选：当日有真实成交、"
        f"上市满 {meta['min_list_days']} 个交易日、收盘价 < {meta['price_cap']:g} 元、"
        f"发行规模 ≥ {meta['min_issue']:g} 亿元、剔除公告口径退出窗口内的券",
        f"打分：双低值 = 收盘价 + 转股溢价率（百分点），取最低 {meta['n_hold']} 只等权；"
        f"每个交易周最后一个交易日收盘调仓（先卖后买、1 手 = {meta['lot']} 张、"
        f"双边佣金万 {meta['fee_rate'] * 10000:g}、利息税后入账、不足整手留现金）",
        "估值温度降仓：全市场有价转债每日中位价 ≥130 且 <110 元占比 <5% → 25% 仓；"
        "仅满足一项 → 50% 仓；都不满足 → 100% 仓（调仓日按目标仓位分配每只目标市值）",
        f"退出（公告口径，无未来函数）：到期(原因5)按最后交易日前 {meta['exit_before']} 个交易日剔除；"
        f"强赎(原因4)自公告日起按 {meta['exit_before']} 日窗口剔除；其他/未知退出沿用 {meta['exit_before']} 日窗口；"
        "最后交易日当天不买、持仓收盘强退（停牌按上一价）",
        f"数据：腾讯不复权日K（仅真实成交日）+ 东方财富可转债历史估值/列表 + 中证指数官网 000832 + "
        f"深交所交易日历；回测 {o['start']} ~ {o['asof']}（{o['days']} 个交易日），"
        f"{u['n_bonds']} 只 / {u['n_rows']:,} 条券日，腾讯与东财收盘交叉核对 {u['n_close_diff']} 差异",
        f"生成前自检 {n_chk} 项全部通过（现金非负、无僵尸持仓、盈亏恒等、仓位档位、公告口径、"
        f"月度复利、权重合计、数据质量、估值覆盖 ≥98%）；每个交易日（非周末）16:00 更新",
    ]


def make_snapshot():
    offline = os.environ.get("CB_OFFLINE") == "1"
    w = os.environ.get("CB_WAIT_SECONDS")
    wait_s = int(w) if w not in (None, "") else None
    snap = P.build(offline=offline, wait_seconds=wait_s)
    snap.pop("_elapsed", None)
    o, lt, meta = snap["overall"], snap["latest"], snap["meta"]
    tn = meta["temp_now"]
    label = f"{lt['n']} 只 · 目标仓位 {tn['exposure']:.0%}"
    latest_txt = (f"累计 {o['ret']:+.2%} · 年化 {o['annual']:+.2%} · "
                  f"最大回撤 {o['max_dd']:.2%} · {o['cur_year']} 年内 {o['cur_ret']:+.2%}")
    return {
        "schema": 1,
        "index": META,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "asof": meta["asof"],
        "verdict": {
            "tier": "backtest",
            "name": "最新持仓",
            "label": label,
            "short": latest_txt,
            "exposure": tn["exposure"],
            "n_hold": lt["n"],
            "last_rebal": meta["last_rebal"],
            "next_rebal": meta["next_rebal"],
        },
        "notes": _notes(snap),
        **snap,
    }


if __name__ == "__main__":
    import json
    s = make_snapshot()
    print("asof", s["asof"], "|", s["verdict"]["label"], "|", s["verdict"]["short"])
    print("years", [(y["year"], y["days"], y["complete"], round(y["ret"], 4)) for y in s["years"]])
    print("checks", len(s["checks"]), "| equity", len(s["equity"]),
          "| json bytes", len(json.dumps(s, ensure_ascii=False, separators=(",", ":"))))
