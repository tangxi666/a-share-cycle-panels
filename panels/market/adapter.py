#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
市场宽度与资金温度 · 适配器：market_temp_panel.build() → 快照 JSON（供 export_snapshot.py 写入 web/）

只做形状转换与展示文案，不改任何取数/计算逻辑：
  · 图表数据 tv / mg / st / month 原样来自 market_temp_panel.build()
  · 结论卡、指标卡、行业榜表、各图注由 build_ui() 按 state_of(st) 生成（服务端定好文案与涨跌色），
    页面端只做占位符填充 + 画图，不做任何指标计算
  · 更新节奏：与其他日频面板一致，每个交易日 16:00 更新（非周末）
"""

import html
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import market_temp_panel as P  # noqa: E402

META = {"id": "market", "name": "市场宽度与资金温度", "code": "量能 × 杠杆 × 结构 × 行业涨幅"}

NOTES = [
    "量能：全市场成交额 = 沪市 + 深市 + 北交所全部股票日成交额（上证综指 + 深证综指 + 北证50 成交额合成），"
    "与同花顺 App 大盘页「总成交额」同口径（与同花顺全A(沪深京) 883957 逐日核对，近 722 个交易日平均差约 3 亿）；"
    "并展示 20日均 + 250日分位；换手率 = 全市场成交额 ÷ 流通市值（东财两融口径，对齐两融日），"
    "250日分位与 2022 年以来分位并列展示（合成序列自 2022-04 北证50 发布起）",
    "杠杆：两融余额 = 融资余额 + 融券余额（东财 RPTA_RZRQ_LSHJ，2010-03 起，T+1 发布）；"
    "占流通市值分位为 2010 年以来；融资买入占成交 = 融资买入额 ÷ 全市场成交额",
    "结构强弱：中证2000÷沪深300（小盘/大盘）、300成长÷300价值（成长/价值）、中证红利÷300成长（红利/成长）；"
    "全部中证官网指数，取五个指数共同最新交易日；60日变化 ±10% 为风格/大小盘强弱的对称阈值",
    "行业涨幅榜：申万三级（336 个）+ 二级（131 个）行业指数，区间涨跌幅 = 区间末收盘 ÷ N 个交易日前收盘 − 1；"
    "红涨绿跌；数据源为申万宏源 index_analysis_report",
    "长周期：中证全指 000985 月K（2005-01 起）替代同花顺「平均股价 830000」（无公开接口）；"
    "MA12 为年线，MA60 为五年线；当月未走完时标题标注 *（月末收官后按完整月计）",
    "中证序列会剔除节假日重复填充行（如周六与下一交易日完全同值）；"
    "结构比值、两融、换手率各自标注实际截至日（上游发布节奏不同）",
]


def _esc(s):
    return html.escape(str(s), quote=True)


def rank_table_html(rk):
    rows = []
    for i in range(5):
        cells = [f'<td class="rk">{i + 1}</td>']
        for key in ("w5", "w10", "w20"):
            it = rk[key][i]
            cls = "up" if it["ret"] >= 0 else "dn"
            cells.append(f'<td><div class="rn">{_esc(it["name"])}</div>'
                         f'<div class="rp {cls}">{it["ret"]:+.1f}%</div></td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return ('<table class="rank">'
            '<colgroup><col style="width:10%"><col style="width:30%">'
            '<col style="width:30%"><col style="width:30%"></colgroup>'
            '<thead><tr><th></th><th>5日</th><th>10日</th><th>20日</th></tr></thead>'
            '<tbody>' + "".join(rows) + '</tbody></table>')


def build_ui(st):
    """展示文案（与原型 build_html 的 rep 完全同口径），键名对应模板里的 data-ui / data-ui-html。"""
    S = P.state_of(st)
    asof = st["asof"]
    ms = "*" if st["m_partial"] else ""
    cards = [
        (f"全市场成交额（{st['tv_asof'][5:]}）", f"{st['tv_last']:,.0f} 亿", f"250日分位 {st['tv_pct250']:.1f}% · 20日均 {st['tv_ma20']:,.0f} 亿"),
        (f"换手率（成交额÷流通市值 · {st['to_date'][5:]}）", f"{st['to']:.2f}%", f"250日分位 {st['to_pct250']:.1f}% · 2022年以来 {st['to_pct']:.1f}%"),
        (f"两融余额（{st['mg_date'][5:]}）", f"{st['mg_bal']/10000:.2f} 万亿", f"占流通市值 {st['mg_ratio']:.2f}% · 2010年以来 {st['mg_ratio_pct']:.1f}% 分位"),
        ("小盘/大盘（60日）", f"{st['ratios']['s1']['chg60']:+.1f}%", f"截至 {st['st_asof'][5:]} · 比值250日分位 {st['ratios']['s1']['pct250']:.1f}%"),
        ("成长/价值（60日）", f"{st['ratios']['s2']['chg60']:+.1f}%", f"截至 {st['st_asof'][5:]} · 比值250日分位 {st['ratios']['s2']['pct250']:.1f}%"),
        ("红利/成长（60日）", f"{st['ratios']['s3']['chg60']:+.1f}%", f"截至 {st['st_asof'][5:]} · 比值250日分位 {st['ratios']['s3']['pct250']:.1f}%"),
    ]
    stat_html = "".join(
        f'<div class="stat"><div class="k">{_esc(k)}</div><div class="v">{_esc(v)}</div>'
        f'<div class="s">{_esc(s)}</div></div>' for k, v, s in cards)

    kv = [
        f"<b>① 量能</b>：{S['texts']['tv']}",
        f"<b>② 杠杆</b>：{S['texts']['mg']}",
        f"<b>③ 结构强弱</b>：{S['texts']['st']}",
        f"<b>④ 行业涨幅榜</b>：{S['texts']['rank']}",
    ]
    w5, w20 = st["rank"]["w5"], st["rank"]["w20"]
    verdict_text = (
        f"量能：{S['states']['tv']}（成交额 250日 {st['tv_pct250']:.1f}% 分位；"
        f"换手率 {st['to']:.2f}%，截至 {st['to_date'][5:]}）；"
        f"杠杆：{S['states']['mg']}；结构：{S['states']['st']} · {S['states']['size']}；"
        f"行业（申万三级）：5日领涨 {w5[0]['name']} {w5[0]['ret']:+.1f}%、"
        f"20日领涨 {w20[0]['name']} {w20[0]['ret']:+.1f}%。"
    )
    r_asof, r2_asof = st["rank"]["asof"], st["rank2"]["asof"]
    rank_asof_txt = r_asof[5:] if r_asof == r2_asof else f"三级 {r_asof[5:]} / 二级 {r2_asof[5:]}"
    m_partial_txt = f"本月（{st['m_last']}）未完结，收盘取最新交易日（{asof}）。" if st["m_partial"] else ""

    return {
        "ASOF": asof,
        "BADGE": _esc(S["badge"]),
        "SHORT": _esc(S["short"]),
        "VERDICT": _esc(verdict_text),
        "KV": "".join(f"<li>{x}</li>" for x in kv),
        "STATS": stat_html,
        "RANK_TABLE": rank_table_html(st["rank"]),
        "RANK2_TABLE": rank_table_html(st["rank2"]),
        "RANK_ASOF": rank_asof_txt,
        "RANK_N": str(st["rank"]["n"]),
        "RANK2_N": str(st["rank2"]["n"]),
        "TV_LAST": f"{st['tv_last']:,.0f}",
        "TV_MA20": f"{st['tv_ma20']:,.0f}",
        "TV_PCT250": f"{st['tv_pct250']:.1f}%",
        "TV_ASOF": st["tv_asof"][5:],
        "TO": f"{st['to']:.2f}%",
        "TO_DATE": st["to_date"][5:],
        "TO_PCT250": f"{st['to_pct250']:.1f}%",
        "TO_PCT": f"{st['to_pct']:.1f}%",
        "MG_BAL": f"{st['mg_bal']:,.0f}",
        "MG_RATIO": f"{st['mg_ratio']:.2f}%",
        "MG_RATIO_PCT": f"{st['mg_ratio_pct']:.1f}%",
        "MG_CHG20": f"{st['mg_chg20']:+.1f}%",
        "MG_CHG60": f"{st['mg_chg60']:+.1f}%",
        "ST_ASOF": st["st_asof"][5:],
        "ST_NOTE": (f"截至 {st['st_asof'][5:]}：小盘/大盘 20日 {st['ratios']['s1']['chg20']:+.1f}% / 60日 {st['ratios']['s1']['chg60']:+.1f}%；"
                    f"成长/价值 60日 {st['ratios']['s2']['chg60']:+.1f}%；"
                    f"红利/成长 60日 {st['ratios']['s3']['chg60']:+.1f}%（比值250日 {st['ratios']['s3']['pct250']:.1f}% 分位）。"),
        "M_TITLE": f"中证全指月K · {st['m_first']} ~ {st['m_last']}{ms}",
        "M_NOTE": (m_partial_txt +
                   f"月线历史分位 {st['m_pct']:.1f}%（2005-01 起 {st['m_n']} 个月）；"
                   f"距 {st['m_hi_date']} 最高收盘 {st['m_hi']:,.0f} 回撤 {st['m_dd']:+.1f}%；"
                   f"年线 MA12 {st['m_ma12']:,.0f}（{st['m_dev12']:+.1f}%）、"
                   f"五年线 MA60 {st['m_ma60']:,.0f}（{st['m_dev60']:+.1f}%）。"),
        "GENERATED": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }


def make_snapshot():
    res = P.load_all()
    st, snap = P.build(res)
    S = P.state_of(st)

    out = {
        "schema": 1,
        "index": META,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "asof": st["asof"],
        "verdict": {
            "tier": "state",
            "name": "市场状态",
            "label": S["badge"],
            "short": S["short"],
            "states": S["states"],
        },
        "notes": NOTES,
        "ui": build_ui(st),
    }
    # 图表数据与 meta：tv / mg / st / month / meta 原样并入顶层（模板 JS 直接读 S.tv 等）
    out.update(snap)
    return out


if __name__ == "__main__":
    import json
    snap = make_snapshot()
    print("asof", snap["asof"], "|", snap["verdict"]["label"])
    print("ui keys", len(snap["ui"]), "| charts lens",
          {k: {kk: len(vv) for kk, vv in snap[k].items() if isinstance(vv, list)}
           for k in ("tv", "mg", "st", "month")})
    print("json bytes", len(json.dumps(snap, ensure_ascii=False, separators=(",", ":"))))
