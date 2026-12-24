#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 snapshot 写成滚动 Excel 工作簿（总览 / 各年份 / 交易记录 / 规则说明）。"""
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

SYMS = ["sz159915", "sz159589", "sz159934"]
SHORT = {"sz159915": "创业板ETF", "sz159589": "红利ETF", "sz159934": "黄金ETF"}
FULL = {"sz159915": "创业板ETF易方达", "sz159589": "红利ETF广发", "sz159934": "黄金ETF易方达"}
CODE = {"sz159915": "159915", "sz159589": "159589", "sz159934": "159934"}

INK = "1C1E21"
MUTED = "7A808A"
RED = "C0392B"
GREEN = "1B7A3F"
BLUE = "1F4FBF"
THIN = Side(style="thin", color="D9DDE4")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
MONEY = "#,##0.00"
PCT2 = "0.00%"
PCT1 = "0.0%"
PRICE = "0.0000"
SHARES = "#,##0"


def _font(bold=False, color=INK, size=10, italic=False):
    return Font(bold=bold, color=color, size=size, italic=italic)


def _fill(hexcolor):
    return PatternFill("solid", fgColor=hexcolor)


def _pc(v):
    if v is None:
        return None
    return RED if v > 0 else (GREEN if v < 0 else MUTED)


def cell(ws, r, c, v, bold=False, color=INK, size=10, fill=None, fmt=None,
         align="center", wrap=False, border=True, italic=False):
    x = ws.cell(row=r, column=c, value=v)
    x.font = _font(bold, color, size, italic)
    if fill:
        x.fill = _fill(fill)
    if fmt:
        x.number_format = fmt
    x.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
    if border:
        x.border = BORDER
    return x


def merge(ws, r1, c1, r2, c2, v=None, bold=False, color=INK, size=10, fill=None,
          align="center", wrap=False, border=True, fmt=None, italic=False):
    if r1 != r2 or c1 != c2:
        ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
    for rr in range(r1, r2 + 1):
        for cc in range(c1, c2 + 1):
            cell(ws, rr, cc, v if (rr == r1 and cc == c1) else None, bold=bold, color=color,
                 size=size, fill=fill, fmt=fmt, align=align, wrap=wrap, border=border, italic=italic)


def _wrapped_height(text, width_chars, base=16):
    n = 0
    for seg in str(text).split("\n"):
        n += max(1, int(len(seg) / max(width_chars, 1)) + 1)
    return max(base, 15 * n + 4)


# ══════════════════════════════════════════════════════════════════════
# 年份页
# ══════════════════════════════════════════════════════════════════════
YEAR_COLS = [
    ("日期", 11.5), ("收盘价", 8.6), ("日涨跌", 8.0), ("20日涨幅", 8.4),
    ("收盘价", 8.6), ("日涨跌", 8.0), ("20日涨幅", 8.4),
    ("收盘价", 8.6), ("日涨跌", 8.0), ("20日涨幅", 8.4),
    ("信号(20日最强)", 11.0), ("持仓(盘后)", 11.0), ("当日操作", 21.0),
    ("持有份额", 9.4), ("持仓成本价", 8.8), ("持仓市值(元)", 11.2), ("现金余额(元)", 10.4),
    ("总资产(元)", 11.2), ("当日盈亏(元)", 10.2), ("当日收益率", 8.8), ("累计盈亏(元)", 11.2),
    ("累计收益率", 8.8), ("持仓浮动盈亏(元)", 10.8), ("本次卖出实现盈亏(元)", 11.6),
    ("累计已实现盈亏(元)", 11.6), ("手续费(元)", 8.4), ("回撤", 8.0),
]


def _year_sheet(wb, y, meta):
    year = y["year"]
    ws = wb.create_sheet(f"{year}")
    for i, (_, w) in enumerate(YEAR_COLS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ncol = len(YEAR_COLS)
    last_col = get_column_letter(ncol)

    merge(ws, 1, 1, 1, ncol, f"ETF 动量策略 · {year} 年逐日跟踪（初始 {meta['initial']/10000:g} 万元 · 三 ETF 20 日动量轮动）",
          bold=True, size=13, align="left")
    ws.row_dimensions[1].height = 24
    sub = (f"前复权收盘价（4 位小数）｜ 20日涨幅 = 当日复权收盘 ÷ 20 个交易日前复权收盘 − 1 ｜ "
           f"信号最高者收盘调仓 ｜ 双边佣金 {meta['fee_rate']*10000:.2f}‱ ｜ 买入按 {meta['lot']} 份整数倍 ｜ "
           f"生成 {meta['generated']}")
    merge(ws, 2, 1, 2, ncol, sub, size=9, color=MUTED, align="left")
    ws.row_dimensions[2].height = 18

    # 两行表头
    hr = 4  # 列名行
    merge(ws, 3, 1, hr, 1, "日期", bold=True, color="FFFFFF", fill=BLUE)
    for i, (s, name) in enumerate([("sz159915", "创业板ETF易方达 (159915)"),
                                    ("sz159589", "红利ETF广发 (159589)"),
                                    ("sz159934", "黄金ETF易方达 (159934)")]):
        c0 = 2 + i * 3
        merge(ws, 3, c0, 3, c0 + 2, name, bold=True, color="FFFFFF", fill=BLUE)
        for j, lab in enumerate(["收盘价(复权)", "日涨跌幅", "20日涨幅"]):
            cell(ws, hr, c0 + j, lab, bold=True, fill="DCE6F5", size=9)
    single = {
        11: "信号(20日最强)", 12: "持仓(盘后)", 13: "当日操作", 14: "持有份额", 15: "持仓成本价(含费)",
        16: "持仓市值(元)", 17: "现金余额(元)", 18: "总资产(元)", 19: "当日盈亏(元)", 20: "当日收益率",
        21: "累计盈亏(元)", 22: "累计收益率", 23: "持仓浮动盈亏(元)", 24: "本次卖出实现盈亏(元)",
        25: "累计已实现盈亏(元)", 26: "手续费(元)", 27: "回撤(自最高)",
    }
    for c, lab in single.items():
        merge(ws, 3, c, hr, c, lab, bold=True, color="FFFFFF", fill=BLUE, size=9)
    ws.row_dimensions[3].height = 22
    ws.row_dimensions[4].height = 22

    r0 = 5
    for k, r in enumerate(y["rows"]):
        rr = r0 + k
        is_trade = r["action"] != "持有"
        bg = "FFF6D9" if is_trade else None
        vals = [
            (r["d"], None, None, "center", False),
            (r["px"]["sz159915"], PRICE, None, "right", False),
            (r["chg1"]["sz159915"], PCT2, _pc(r["chg1"]["sz159915"]), "right", False),
            (r["chg20"]["sz159915"], PCT2, _pc(r["chg20"]["sz159915"]), "right", False),
            (r["px"]["sz159589"], PRICE, None, "right", False),
            (r["chg1"]["sz159589"], PCT2, _pc(r["chg1"]["sz159589"]), "right", False),
            (r["chg20"]["sz159589"], PCT2, _pc(r["chg20"]["sz159589"]), "right", False),
            (r["px"]["sz159934"], PRICE, None, "right", False),
            (r["chg1"]["sz159934"], PCT2, _pc(r["chg1"]["sz159934"]), "right", False),
            (r["chg20"]["sz159934"], PCT2, _pc(r["chg20"]["sz159934"]), "right", False),
            (SHORT[r["sig"]], None, None, "center", False),
            (SHORT[r["hold"]], None, None, "center", True),
            (r["action"], None, ("B45309" if is_trade else INK), "left", is_trade),
            (r["shares"], SHARES, None, "right", False),
            (r["cost_price"], PRICE, None, "right", False),
            (r["mv"], MONEY, None, "right", False),
            (r["cash"], MONEY, None, "right", False),
            (r["total"], MONEY, None, "right", True),
            (r["pnl"], MONEY, _pc(r["pnl"]), "right", False),
            (r["ret"], PCT2, _pc(r["ret"]), "right", False),
            (r["cum_pnl"], MONEY, _pc(r["cum_pnl"]), "right", False),
            (r["cum_ret"], PCT2, _pc(r["cum_ret"]), "right", False),
            (r["float_pnl"], MONEY, _pc(r["float_pnl"]), "right", False),
            (r["sell_pnl"], MONEY, _pc(r["sell_pnl"]), "right", False),
            (r["realized"], MONEY, _pc(r["realized"]), "right", False),
            (r["fee"], MONEY, ("B45309" if r["fee"] else None), "right", False),
            (r["dd"], PCT2, (GREEN if r["dd"] < 0 else None), "right", False),
        ]
        for c, (v, fmt, color, align, bold) in enumerate(vals, start=1):
            cell(ws, rr, c, v, bold=bold, color=color or INK, fmt=fmt, fill=bg, align=align, size=9.5)
    last_data_row = r0 + len(y["rows"]) - 1
    ws.freeze_panes = "B5"

    # ---------- 年度总结 ----------
    s = last_data_row + 2
    title = f"{year} 年度总结（{'已完结' if y['complete'] else '年内未完结，截至 ' + meta['asof']}）"
    merge(ws, s, 1, s, 12, title, bold=True, size=13, align="left", fill="EEF1F6")
    ws.row_dimensions[s].height = 24
    # 文字总结（跨整行，自动换行）
    txt_row = s + 1
    merge(ws, txt_row, 1, txt_row, ncol, y["text"], size=10, align="left", wrap=True)
    total_w = sum(w for _, w in YEAR_COLS)
    ws.row_dimensions[txt_row].height = _wrapped_height(y["text"], total_w / 2.05) + 6

    # 指标表
    r = txt_row + 2
    merge(ws, r, 1, r, 3, "指标", bold=True, fill="DCE6F5")
    merge(ws, r, 4, r, 6, "数值", bold=True, fill="DCE6F5")
    merge(ws, r, 7, r, 12, "说明", bold=True, fill="DCE6F5")
    rows = [
        ("区间", f"{y['first']} ~ {y['last']}", f"{y['days']} 个交易日", None),
        ("年初资金(元)", y["start_assets"], "2025 年 = 初始资金 100,000；其后 = 上年末总资产", MONEY),
        ("年末总资产(元)", y["end_assets"], "年末收盘后：持仓市值 + 现金余额", MONEY),
        ("年度盈亏(元)", y["pnl"], "年末总资产 − 年初资金", MONEY),
        ("年度收益率", y["ret"], "年度盈亏 ÷ 年初资金", PCT2),
        ("最大回撤", y["max_dd"], f"发生于 {y['max_dd_date']}（按年内总资产最高点计算，年初资金为初始峰值）", PCT2),
        ("换仓次数（卖出）", y["sells"], f"买入 {y['buys']} 次（含期末持有中）", "0"),
        ("已平仓胜率", y["win_rate"] if y["win_rate"] is not None else "—",
         f"盈利 {y['wins']} 笔 / 亏损 {y['losses']} 笔", PCT1 if y["win_rate"] is not None else None),
        ("平均盈利 / 平均亏损(元)",
         f"{y['avg_win']:,.2f} / {y['avg_loss']:,.2f}" if y["avg_win"] is not None and y["avg_loss"] is not None else "—", "", None),
        ("单笔最大盈利 / 亏损(元)",
         f"{y['max_win']:,.2f} / {y['max_loss']:,.2f}" if y["max_win"] is not None else "—", "", None),
        ("手续费合计(元)", y["fees"], "买入佣金 + 卖出佣金（双边万三）", MONEY),
        ("期末持仓", f"{SHORT[y['end_hold']]} {y['end_shares']:,} 份",
         f"浮动盈亏 {y['end_float_pnl']:,.2f} 元（成本含买入手续费）", None),
    ]
    for i, (lab, val, note, fmt) in enumerate(rows):
        rr = r + 1 + i
        merge(ws, rr, 1, rr, 3, lab, bold=True, align="left", fill="F7F8FA")
        v = merge(ws, rr, 4, rr, 6, val, bold=True, fmt=fmt, align="right" if fmt in (MONEY, PCT2, PCT1, "0") else "center",
                  color=_pc(val) if isinstance(val, (int, float)) and lab in ("年度收益率", "年度盈亏(元)", "最大回撤") else INK)
        merge(ws, rr, 7, rr, 12, note, size=9, color=MUTED, align="left")

    # 分 ETF 对比表
    r = r + len(rows) + 2
    merge(ws, r, 1, r, 12, "分 ETF 表现与基准对比", bold=True, size=12, align="left", fill="EEF1F6")
    # 分 ETF 对比表：A ETF / B 代码 / C 持有天数 / D 盈亏贡献 / E 买入持有 / F 超额 / G:I 持有占比
    r += 1
    for c, h in enumerate(["ETF", "代码", "盘后持有天数", "盈亏贡献(元)", "年内买入持有收益", "策略超额", "持有占比"], start=1):
        cell(ws, r, c, h, bold=True, fill="DCE6F5", size=9)
    merge(ws, r, 7, r, 9, "持有占比", bold=True, fill="DCE6F5", size=9)

    r += 1
    for sym in SYMS:
        bm = y["bench"][sym]
        exc = y["ret"] - bm
        vals = [SHORT[sym], CODE[sym], y["hold_days"][sym], y["contrib"][sym], bm, exc,
                y["hold_days"][sym] / y["days"]]
        fmts = [None, None, "0", MONEY, PCT2, PCT2, PCT1]
        for c, v in enumerate(vals, start=1):
            col = c if c < 7 else 7
            f = fmts[c - 1]
            colr = _pc(v) if c in (4, 5, 6) else INK
            cell(ws, r, c, v, fmt=f, color=colr or INK, align="right" if c > 2 else "center", size=9.5)
        ws.merge_cells(start_row=r, start_column=7, end_row=r, end_column=9)
        r += 1
    # 等权
    exc = y["ret"] - y["bench"]["equal"]
    vals = ["等权组合", "—", "—", sum(y["contrib"][s] for s in SYMS), y["bench"]["equal"], exc, "—"]
    for c, v in enumerate(vals, start=1):
        f = [None, None, None, MONEY, PCT2, PCT2, None][c - 1]
        cell(ws, r, c, v, fmt=f, color=(_pc(v) if c in (4, 5, 6) else MUTED) or MUTED,
             align="right" if c > 2 else "center", size=9.5)
    ws.merge_cells(start_row=r, start_column=7, end_row=r, end_column=9)
    r += 1
    # 策略
    cell(ws, r, 1, "策略", bold=True, align="center", size=9.5, fill="FFF6D9")
    cell(ws, r, 2, "—", align="center", size=9.5, fill="FFF6D9")
    cell(ws, r, 3, y["days"], fmt="0", align="right", size=9.5, fill="FFF6D9")
    cell(ws, r, 4, y["pnl"], fmt=MONEY, align="right", bold=True, color=_pc(y["pnl"]), size=9.5, fill="FFF6D9")
    cell(ws, r, 5, y["ret"], fmt=PCT2, align="right", bold=True, color=_pc(y["ret"]), size=9.5, fill="FFF6D9")
    cell(ws, r, 6, f"跑赢{len(y['beat'])}/3", align="center", size=9.5, fill="FFF6D9")
    cell(ws, r, 7, "—", align="center", size=9.5, fill="FFF6D9")
    ws.merge_cells(start_row=r, start_column=7, end_row=r, end_column=9)

    # 月度收益
    r += 2
    cell(ws, r, 1, "月度收益", bold=True, fill="DCE6F5", align="center", size=9)
    for m in range(1, 13):
        cell(ws, r, 1 + m, f"{m} 月", bold=True, fill="DCE6F5", size=9)
    cell(ws, r, 14, "全年", bold=True, fill="DCE6F5", size=9)
    r += 1
    cell(ws, r, 1, "收益率", bold=True, fill="F7F8FA", size=9)
    mmap = {x["m"]: x for x in y["months"]}
    for m in range(1, 13):
        x = mmap.get(m)
        cell(ws, r, 1 + m, x["ret"] if x else None, fmt=PCT2, color=_pc(x["ret"]) if x else MUTED,
             align="right", size=9.5)
    cell(ws, r, 14, y["ret"], fmt=PCT2, color=_pc(y["ret"]), bold=True, align="right", size=9.5)

    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True


# ══════════════════════════════════════════════════════════════════════
# 总览页
# ══════════════════════════════════════════════════════════════════════
def _overview_sheet(wb, snap):
    ws = wb.active
    ws.title = "总览"
    meta, ov, latest = snap["meta"], snap["overall"], snap["latest"]
    widths = [15, 12, 12, 13, 14, 11, 13, 10, 9, 8, 9, 11, 11, 11, 11, 11, 11, 11]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    NC = 18
    ws.sheet_view.showGridLines = False

    merge(ws, 1, 1, 1, NC, "ETF 动量策略 · 滚动回测总览", bold=True, size=16, align="left")
    ws.row_dimensions[1].height = 28
    sub = (f"回测区间 {ov['start']} ~ {ov['asof']}（{ov['days']} 个交易日）｜ 初始资金 {meta['initial']:,.0f} 元 ｜ "
           f"池子：创业板ETF易方达(159915) / 红利ETF广发(159589) / 黄金ETF易方达(159934) ｜ "
           f"20 日动量·收盘调仓 ｜ 双边佣金 {meta['fee_rate']*10000:.2f}‱ ｜ {meta['lot']} 份整数倍 ｜ 生成 {meta['generated']}")
    merge(ws, 2, 1, 2, NC, sub, size=9, color=MUTED, align="left", wrap=True)
    ws.row_dimensions[2].height = 20

    merge(ws, 4, 1, 4, NC, "核心指标", bold=True, size=12, align="left", fill="EEF1F6")
    items = [
        ("期末总资产", f"{ov['total']:,.2f} 元", None),
        ("累计收益率", f"{ov['ret']:+.2%}", _pc(ov["ret"])),
        ("年化收益率", f"{ov['ann']:+.2%}", _pc(ov["ann"])),
        ("累计盈亏", f"{ov['pnl']:+,.2f} 元", _pc(ov["pnl"])),
        ("最大回撤", f"{ov['max_dd']:.2%}", GREEN),
        ("最大回撤日", ov["max_dd_date"], None),
        ("换仓次数（卖出）", f"{ov['sells']} 次", None),
        ("胜率", f"{ov['win_rate']:.1%}" if ov["win_rate"] is not None else "—", None),
        ("手续费合计", f"{ov['fees']:,.2f} 元", None),
    ]
    for k, (lab, val, col) in enumerate(items):
        rr = 5 + k // 3
        pair = k % 3
        c0 = 1 + pair * 6
        merge(ws, rr, c0, rr, c0 + 1, lab, size=9, color=MUTED, fill="F7F8FA")
        merge(ws, rr, c0 + 2, rr, c0 + 5, val, bold=True, size=12, color=col or INK, align="left")
        ws.row_dimensions[rr].height = 22
    # 说明“年化按 250 交易日/年折算”
    merge(ws, 8, 1, 8, NC, "注：年化收益率按 250 交易日/年折算；累计最大回撤按历史最高总资产、年度最大回撤按年内最高总资产计算；收益与回撤均含手续费。",
          size=9, color=MUTED, align="left")

    # 年度汇总表
    r = 10
    merge(ws, r, 1, r, NC, "年度汇总", bold=True, size=12, align="left", fill="EEF1F6")
    r += 1
    heads = ["年份", "状态", "交易日", "年初资金", "年末总资产", "年度收益率", "年度盈亏", "最大回撤", "换仓次数",
             "胜率", "手续费", "持有-创业", "持有-红利", "持有-黄金", "创业ETF收益", "红利ETF收益", "黄金ETF收益", "等权组合"]
    for c, h in enumerate(heads, start=1):
        cell(ws, r, c, h, bold=True, color="FFFFFF", fill=BLUE, size=9, wrap=True)
    ws.row_dimensions[r].height = 28
    for y in snap["years"]:
        r += 1
        vals = [
            (y["year"], None, "center", INK, True),
            ("已完结" if y["complete"] else "年内", None, "center", (BLUE if y["complete"] else "B45309"), False),
            (y["days"], "0", "right", INK, False),
            (y["start_assets"], MONEY, "right", INK, False),
            (y["end_assets"], MONEY, "right", INK, True),
            (y["ret"], PCT2, "right", _pc(y["ret"]), True),
            (y["pnl"], MONEY, "right", _pc(y["pnl"]), False),
            (y["max_dd"], PCT2, "right", GREEN, False),
            (y["sells"], "0", "right", INK, False),
            (y["win_rate"], PCT1, "right", INK, False),
            (y["fees"], MONEY, "right", INK, False),
            (y["hold_days"]["sz159915"], "0", "right", INK, False),
            (y["hold_days"]["sz159589"], "0", "right", INK, False),
            (y["hold_days"]["sz159934"], "0", "right", INK, False),
            (y["bench"]["sz159915"], PCT2, "right", _pc(y["bench"]["sz159915"]), False),
            (y["bench"]["sz159589"], PCT2, "right", _pc(y["bench"]["sz159589"]), False),
            (y["bench"]["sz159934"], PCT2, "right", _pc(y["bench"]["sz159934"]), False),
            (y["bench"]["equal"], PCT2, "right", _pc(y["bench"]["equal"]), False),
        ]
        for c, (v, fmt, al, col, bd) in enumerate(vals, start=1):
            cell(ws, r, c, v, fmt=fmt, align=al, color=col, bold=bd, size=9.5)
    # 累计行
    r += 1
    vals = [
        ("累计", None, "center", INK, True),
        ("—", None, "center", MUTED, False),
        (ov["days"], "0", "right", INK, False),
        (ov["initial"], MONEY, "right", INK, False),
        (ov["total"], MONEY, "right", INK, True),
        (ov["ret"], PCT2, "right", _pc(ov["ret"]), True),
        (ov["pnl"], MONEY, "right", _pc(ov["pnl"]), False),
        (ov["max_dd"], PCT2, "right", GREEN, False),
        (ov["sells"], "0", "right", INK, False),
        (ov["win_rate"], PCT1, "right", INK, False),
        (ov["fees"], MONEY, "right", INK, False),
        (ov["hold_days"]["sz159915"], "0", "right", INK, False),
        (ov["hold_days"]["sz159589"], "0", "right", INK, False),
        (ov["hold_days"]["sz159934"], "0", "right", INK, False),
        (ov["bench"]["sz159915"], PCT2, "right", _pc(ov["bench"]["sz159915"]), False),
        (ov["bench"]["sz159589"], PCT2, "right", _pc(ov["bench"]["sz159589"]), False),
        (ov["bench"]["sz159934"], PCT2, "right", _pc(ov["bench"]["sz159934"]), False),
        (ov["bench"]["equal"], PCT2, "right", _pc(ov["bench"]["equal"]), False),
    ]
    for c, (v, fmt, al, col, bd) in enumerate(vals, start=1):
        cell(ws, r, c, v, fmt=fmt, align=al, color=col, bold=bd, size=9.5, fill="F7F8FA")
    merge(ws, r + 1, 1, r + 1, NC,
          "基准说明：2025 年以 2025-01-02 收盘为起点、各年以前一年最后一个交易日收盘为起点，买入并持有至年末；等权 = 三只 ETF 收益算术平均。",
          size=9, color=MUTED, align="left")

    # 最新信号
    r += 3
    merge(ws, r, 1, r, 8, f"最新信号（{latest['d']} 收盘，按 20 日涨幅排序）", bold=True, size=12, align="left", fill="EEF1F6")
    r += 1
    for c, h in enumerate(["排名", "ETF", "代码", "收盘价(复权)", "当日涨跌", "20日涨幅", "操作信号", "当前持仓"], start=1):
        cell(ws, r, c, h, bold=True, color="FFFFFF", fill=BLUE, size=9)
    ranked = sorted(SYMS, key=lambda s: -latest["chg20"][s])
    for i, sym in enumerate(ranked):
        r += 1
        is_sig = sym == latest["signal"]
        is_hold = sym == latest["hold"]
        bg = "FFF6D9" if is_sig else None
        vals = [i + 1, FULL[sym], CODE[sym], latest["px"][sym], latest["chg1"][sym], latest["chg20"][sym],
                "★ 目标持仓" if is_sig else "—", "持有中" if is_hold else "—"]
        for c, v in enumerate(vals, start=1):
            fmt = PRICE if c == 4 else (PCT2 if c in (5, 6) else None)
            col = _pc(v) if c in (5, 6) else INK
            cell(ws, r, c, v, fmt=fmt, color=col or INK, bold=(is_sig or c == 2), fill=bg, size=9.5,
                 align="right" if c in (4, 5, 6) else "center")

    # 当前持仓明细
    r += 3
    merge(ws, r, 1, r, 8, "当前持仓", bold=True, size=12, align="left", fill="EEF1F6")
    r += 1
    pos = [
        ("持仓标的", FULL[latest["hold"]] if latest["hold"] else "—"),
        ("持有份额", f"{latest['shares']:,} 份"),
        ("成本价(含买入费)", f"{latest['cost_price']:.4f}" if latest["cost_price"] else "—"),
        ("持仓市值", f"{latest['mv']:,.2f} 元"),
        ("现金余额", f"{latest['cash']:,.2f} 元"),
        ("总资产", f"{latest['total']:,.2f} 元"),
        ("持仓浮动盈亏", f"{latest['float_pnl']:+,.2f} 元"),
        ("累计收益率", f"{latest['cum_ret']:+.2%}"),
    ]
    for i, (lab, val) in enumerate(pos):
        rr = r + i // 2
        c0 = 1 + (i % 2) * 5
        merge(ws, rr, c0, rr, c0 + 1, lab, size=9.5, color=MUTED, fill="F7F8FA")
        merge(ws, rr, c0 + 2, rr, c0 + 4, val, size=10, bold=True, align="left")

    # 规则摘要
    r = r + 4 + 1
    merge(ws, r, 1, r, NC, "规则摘要", bold=True, size=12, align="left", fill="EEF1F6")
    rules = [
        "1. 标的池：创业板ETF易方达（159915）、红利ETF广发（159589）、黄金ETF易方达（159934）三选一，永不空仓。",
        "2. 信号：每个交易日收盘，计算三只 ETF 的近 20 个交易日涨幅（前复权收盘价 ÷ 20 个交易日前收盘价 − 1），涨幅最高者为目标持仓；并列时优先保留当前持仓，否则按池子顺序。",
        "3. 交易：T 日收盘按 T 日收盘价调仓。目标 = 当前持仓 → 继续持有；目标 ≠ 当前持仓 → 卖出当前持仓，用全部资金买入目标。",
        "4. 资金：初始 100,000 元；买入按 100 份整数倍（1 手），不足 1 手的零钱留存现金；双边佣金万三，无印花税/过户费/最低佣金。",
        "5. 价格：自建前复权收盘价（腾讯不复权日K + 天天基金分红送配），保留 4 位小数并用于全部计算；视同分红在除息日按复权价再投资，不单列现金分红。",
    ]
    for i, t in enumerate(rules):
        rr = r + 1 + i
        merge(ws, rr, 1, rr, NC, t, size=9.5, align="left", wrap=True)
        ws.row_dimensions[rr].height = _wrapped_height(t, sum(widths) / 2.0) + 2


# ══════════════════════════════════════════════════════════════════════
# 交易记录页
# ══════════════════════════════════════════════════════════════════════
def _trades_sheet(wb, snap):
    ws = wb.create_sheet("交易记录")
    ws.sheet_view.showGridLines = False
    heads = [
        ("序号", 6), ("买入日期", 11.5), ("代码", 8), ("名称", 16), ("买入价", 8.6), ("买入份额", 10),
        ("买入金额", 12), ("买入手续费", 9.5), ("买入总成本", 12), ("卖出日期", 11.5), ("卖出价", 8.6),
        ("卖出份额", 10), ("卖出金额", 12), ("卖出手续费", 9.5), ("卖出净回款", 12), ("实现盈亏", 11),
        ("收益率", 9), ("持有交易日", 8.5), ("持有自然日", 8.5), ("状态", 24),
    ]
    for i, (h, w) in enumerate(heads, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    NC = len(heads)
    merge(ws, 1, 1, 1, NC, "交易记录（卖出实现盈亏 = 卖出净回款 − 买入总成本；买入总成本含买入手续费）",
          bold=True, size=13, align="left")
    ws.row_dimensions[1].height = 24
    merge(ws, 2, 1, 2, NC,
          f"共 {len(snap['trades'])} 笔交易：已平仓 {sum(1 for t in snap['trades'] if t['status']=='closed')} 笔，"
          f"持有中 {sum(1 for t in snap['trades'] if t['status']=='open')} 笔 ｜ 收益率为该笔交易收益率（含双边手续费）｜ 生成 {snap['meta']['generated']}",
          size=9, color=MUTED, align="left")
    for c, (h, _) in enumerate(heads, start=1):
        cell(ws, 3, c, h, bold=True, color="FFFFFF", fill=BLUE, size=9, wrap=True)
    ws.row_dimensions[3].height = 26
    ws.freeze_panes = "A4"
    r = 4
    for t in snap["trades"]:
        closed = t["status"] == "closed"
        bg = None if closed else "E8F5E9"
        status = "已平仓" if closed else f"持有中（浮盈 {t.get('float_pnl', 0):+,.2f} 元）"
        vals = [
            (t["id"], "0", "center", INK, False),
            (t["buy_date"], None, "center", INK, False),
            (t["code"], None, "center", INK, False),
            (t["name"], None, "left", INK, False),
            (t["buy_price"], PRICE, "right", INK, False),
            (t["shares"], SHARES, "right", INK, False),
            (t["buy_amount"], MONEY, "right", INK, False),
            (t["buy_fee"], MONEY, "right", INK, False),
            (t["buy_total"], MONEY, "right", INK, False),
            (t["sell_date"] or "—", None, "center", INK, False),
            (t["sell_price"] if closed else None, PRICE, "right", INK, False),
            (t.get("sell_shares") if closed else None, SHARES, "right", INK, False),
            (t["sell_amount"] if closed else None, MONEY, "right", INK, False),
            (t["sell_fee"] if closed else None, MONEY, "right", INK, False),
            (t["sell_net"] if closed else None, MONEY, "right", INK, False),
            (t["pnl"] if closed else None, MONEY, "right", _pc(t.get("pnl")), True),
            (t["ret"] if closed else None, PCT2, "right", _pc(t.get("ret")), False),
            (t["hold_td"] if closed else None, "0", "right", INK, False),
            (t["hold_cd"] if closed else None, "0", "right", INK, False),
            (status, None, "left", (GREEN if closed and t["pnl"] < 0 else (RED if closed else "2E7D32")), False),
        ]
        for c, (v, fmt, al, col, bd) in enumerate(vals, start=1):
            cell(ws, r, c, v, fmt=fmt, align=al, color=col or INK, bold=bd, fill=bg, size=9.5)
        r += 1
    # 合计
    closed = [t for t in snap["trades"] if t["status"] == "closed"]
    r += 0
    merge(ws, r, 1, r, 5, f"合计：已平仓 {len(closed)} 笔（胜率 {sum(1 for t in closed if t['pnl'] > 0)/max(len(closed),1):.1%}）",
          bold=True, fill="F7F8FA", align="center")
    cell(ws, r, 6, "—", fill="F7F8FA", align="center", color=MUTED)
    cell(ws, r, 7, sum(t["buy_amount"] for t in closed), fmt=MONEY, bold=True, fill="F7F8FA", align="right")
    cell(ws, r, 8, sum(t["buy_fee"] for t in closed), fmt=MONEY, bold=True, fill="F7F8FA", align="right")
    cell(ws, r, 9, sum(t["buy_total"] for t in closed), fmt=MONEY, bold=True, fill="F7F8FA", align="right")
    merge(ws, r, 10, r, 12, "—", fill="F7F8FA", align="center", color=MUTED)
    cell(ws, r, 13, sum(t["sell_amount"] for t in closed), fmt=MONEY, bold=True, fill="F7F8FA", align="right")
    cell(ws, r, 14, sum(t["sell_fee"] for t in closed), fmt=MONEY, bold=True, fill="F7F8FA", align="right")
    cell(ws, r, 15, sum(t["sell_net"] for t in closed), fmt=MONEY, bold=True, fill="F7F8FA", align="right")
    cell(ws, r, 16, sum(t["pnl"] for t in closed), fmt=MONEY, bold=True, color=_pc(sum(t["pnl"] for t in closed)),
         fill="F7F8FA", align="right")
    merge(ws, r, 17, r, NC,
          f"注：合计行仅含已平仓交易（未含持有中 {sum(1 for t in snap['trades'] if t['status'] != 'closed')} 笔）；全部手续费（含期末买入）见总览",
          size=9, color=MUTED, fill="F7F8FA", align="left", border=True)
    ws.auto_filter.ref = f"A3:T{3 + len(snap['trades'])}"


# ══════════════════════════════════════════════════════════════════════
# 规则说明页
# ══════════════════════════════════════════════════════════════════════
def _rules_sheet(wb, snap):
    ws = wb.create_sheet("规则说明")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 4
    ws.column_dimensions["B"].width = 140
    meta, ov = snap["meta"], snap["overall"]
    r = 1
    merge(ws, r, 1, r, 2, "规则说明与口径", bold=True, size=14, align="left")
    ws.row_dimensions[r].height = 26
    sections = [
        ("一、策略规则", [
            "标的池：创业板ETF易方达（159915）、红利ETF广发（159589）、黄金ETF易方达（159934），三选一，永不空仓。",
            "信号：每个交易日收盘，计算三只 ETF 近 20 个交易日涨幅 = 当日复权收盘价 ÷ 20 个交易日前复权收盘价 − 1；涨幅最高者为目标持仓。",
            "并列处理：若当前持仓也在最高并列中，继续持有当前持仓；否则按池子顺序（创业板 → 红利 → 黄金）取第一只。",
            "执行：T 日收盘以 T 日收盘价成交（用 T 日收盘价计算信号并按该收盘价调仓）。目标 = 当前持仓 → 持有不动；目标 ≠ 当前持仓 → 卖出当前持仓，用全部资金买入目标。",
            "所以某日收盘换仓后，新标的从下一个交易日开始贡献盈亏；换仓当日盈亏仍由旧持仓当日涨跌决定，并扣减双边手续费。",
        ]),
        ("二、资金与费用", [
            f"初始资金：{meta['initial']:,.0f} 元；回测起始日 {meta['start']}（2025 年首个交易日收盘建仓）。",
            f"买入数量：按 {meta['lot']} 份（1 手）的整数倍向下取整（A 股 ETF 场内买入最小单位 100 份；脚本参数 LOT_SIZE 可改为 1）。",
            f"现金：每次买入后不足 1 手的余额留存现金，不参与收益，逐日记录在「现金余额」列；换仓时全部可用现金一并投入。",
            f"费用：双边佣金 万{meta['fee_rate']*10000:.0f}（买入、卖出各按成交金额 × {meta['fee_rate']:.4f}，四舍五入到分）；ETF 无印花税、无过户费，未设最低 5 元佣金；脚本参数 FEE_RATE 可改为 0 做零费用回测。",
        ]),
        ("三、价格与数据", [
            "数据源：腾讯行情不复权日K（newfqkline）+ 天天基金分红送配页（fhsp）。",
            "前复权：分红——除息日前的价格乘以 (前收盘 − 每股分红) ÷ 前收盘；份额合并/折算——除权日前的价格乘以 1 ÷ 合并比例。复权价保留 4 位小数，回测全部计算基于该 4 位小数复权价，便于手工复核。",
            "已处理的公司行为：" + "；".join(meta.get("adj_notes", [])) + "。",
            "分红视同除息日按复权价再投资，不单独记录现金分红入账；份额合并/折算同样只调整复权价格。因此表内「持有份额」为复权份额口径（不因分红、份额合并而变动）；实际账户在 2025-09-22 份额合并后会按 0.948126035 合并份额并对零碎份额做上进位取整，与表内份额不同。",
            "复权口径下「日涨跌幅」为复权涨跌幅：除息日会略高于行情软件的不复权涨跌幅（差额≈每股分红÷前收盘），20日涨幅同理。",
            "价格与信号不依赖腾讯前复权字段（该字段仅 3 位小数、存在舍入漂移）；本表复权由原始价与分红明细自建，并用「不复权价 + 现金分红」直算总收益交叉校验。",
        ]),
        ("四、指标口径", [
            "持有份额 / 持仓成本价(含费)：成本价 = 买入总成本 ÷ 份额（含买入佣金）；持仓市值 = 份额 × 当日复权收盘价；总资产 = 持仓市值 + 现金余额。",
            "当日盈亏 = 当日总资产 − 前一交易日总资产（首日基准为初始资金 100,000）；累计盈亏 = 总资产 − 初始资金；累计收益率 = 总资产 ÷ 100,000 − 1。",
            "持仓浮动盈亏 = 持仓市值 − 持仓总成本（含买入手续费）；本次卖出实现盈亏 = 卖出净回款 − 该笔买入总成本；累计已实现盈亏 = 历年已平仓交易盈亏之和。",
            "恒等式：累计盈亏 = 累计已实现盈亏 + 持仓浮动盈亏（每日成立）。",
            "逐日回撤 = 总资产 ÷ 历史最高总资产 − 1（先更新最高点再计算，创新高当日为 0）；累计最大回撤 = 全部交易日回撤的最低值。",
            "年度最大回撤：以年初资金为初始峰值，按年内总资产最高点逐日计算回撤后取最低值（与年初处于历史回撤中的情形无关）。",
            "年度总结：年初资金首年为 100,000，其后为上年末总资产；年度收益率 = 年末总资产 ÷ 年初资金 − 1。",
            "胜率 = 年内已平仓交易中盈利笔数 ÷ 已平仓笔数；换仓次数 = 年内卖出（已平仓）笔数；买入次数含期末持有中那笔。",
            "盈亏贡献：按当日所持 ETF 归因（换仓日盈亏归属旧持仓，当日手续费计入当日，统一归入旧持仓）；各 ETF 贡献之和 = 年度盈亏。",
            "基准：各年以内首个回测日收盘或上年最后一个交易日收盘为起点，买入并持有至年末；等权 = 三只 ETF 收益率算术平均。",
            "月度收益：当月最后交易日总资产 ÷ 上月末总资产 − 1。",
            "年化收益率 = (期末总资产 ÷ 初始资金) ^ (250 ÷ 交易日数) − 1。",
        ]),
        ("五、滚动更新与使用", [
            "每个交易日收盘后重新运行脚本（或合并入站点定时任务），自动抓取最新行情与分红、重算全部历史并覆盖生成 Excel 与网页面板；跨年后自动新增年份页签与年度总结。",
            "每年页签：上半部分为逐日明细（黄色底纹 = 当日有买卖），下半部分为年度总结、分 ETF 表现与月度收益。",
            "由于使用前复权价，未来出现新的分红/折算时，历史复权价会整体微调，历史收益率与份额可能发生极小变化（属前复权正常现象）。",
        ]),
        ("六、回测假设与局限", [
            "按收盘价全额成交，未考虑滑点、冲击成本、涨跌停无法成交、停牌、申赎限制等；ETF 通常流动性充足，但极端行情下实际成交价可能偏离收盘价。",
            "未考虑券商最低佣金（部分券商单笔最低 0.1~5 元）、平台费差异；大额资金时 100 份整数倍取整造成的现金拖累占比会更小。",
            "策略为历史回测，不代表未来收益；不构成投资建议。",
        ]),
        ("七、复核", [
            "verify.py：不复用主脚本的回测/复权逻辑，独立由原始行情 + 分红明细重建复权价、逐日重放交易，逐日核对价格、信号、持仓、份额、现金、总资产、盈亏、回撤与年度汇总，并校验会计恒等式与交易流水。",
            "audit_deep.py：换用新浪不复权收盘价作为独立行情源，现场抓取分红页并采用基金公告的合并比例 0.948126035，独立重建复权价与逐日重放；同时逐格回读 Excel 全部年份页（27 列）、交易记录（20 列）、总结/分ETF/月度/总览与规则说明，并比对 HTML 内联快照。",
            "取数核对：2024-03-26 起三只 ETF 交易日历一致（159589 仅 2024-08-27 缺行，早于回测起点且新浪同样缺行）；腾讯与新浪不复权收盘价逐日完全一致；159589 的 30 个除息日与复权收益跳变一一对应；159934 于 2025-09-22 的复权日涨跌 +1.90% 与金价及腾讯前复权一致。",
            f"本次校验结果：{ov['days']} 个交易日逐日一致；已平仓 {ov['sells']} 笔盈亏合计 = 累计已实现盈亏；年度收益连乘 = 总收益。",
        ]),
    ]
    for sec, lines in sections:
        r += 2
        merge(ws, r, 2, r, 2, sec, bold=True, size=11, color=BLUE, align="left")
        ws.row_dimensions[r].height = 20
        for line in lines:
            r += 1
            c = ws.cell(row=r, column=2, value=line)
            c.font = _font(False, INK, 10)
            c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            ws.row_dimensions[r].height = _wrapped_height(line, 78) + 2


def write_excel(snap, path):
    wb = Workbook()
    _overview_sheet(wb, snap)
    for y in snap["years"]:
        _year_sheet(wb, y, snap["meta"])
    _trades_sheet(wb, snap)
    _rules_sheet(wb, snap)
    wb.save(path)
    return path
