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
    "底部区间规则引擎（月线级定位，不追求精确抄底）：P 价格出清（较250日最高收盘回撤≤-30% 或 20日跌幅≤-10%）、"
    "T 量能出清（20日均成交额÷此前250日均额≤0.70 或 单日额与5日均额同创250日新低）、"
    "L 杠杆/估值出清（两融余额较250日高点降幅≤-20% 或 PE 扩展历史分位≤20%，分位只统计 2011-06 起有效 PE 观测）；"
    "三支线任一成立即提示：L3=P&T&L（左侧强化）、R=当日或前2日内20日跌幅≤-10%且当日收阳、量≥前5日均额×1.2（右侧确认）、M=dd≤-20% 且 T&L 且无急跌（磨底）；"
    "汇金/国家队增持公告仅作独立政策标签（60 日窗口），不参与三支线 AND；"
    "连发合并后常规冷却 20 交易日，若上次触发处于下跌趋势（收盘<MA60 且 MA20<MA60）冷却延长至 60 交易日；"
    "量能采用沪市+深市长序列（2010 起），与面板全市场口径（含北交所）2022-04 后日相关 0.9999、平均相对差约 0.8%",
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


def _pct(v, nd=1):
    return f"{v * 100:+.{nd}f}%"


def bottom_view(st):
    """底部区间规则引擎：状态头 / 条件表 / 政策标签 / 回测脚注。"""
    b, bs, bp = st["bot"], st["bot_stats"], st["bot_policy"]

    def ok_txt(ok, a="✓ 达标", c="✗ 未达标"):
        return f'<span class="bok">{a}</span>' if ok else f'<span class="bno">{c}</span>'

    def yn(ok):
        return ok_txt(ok, "✓ 成立", "✗ 未成立")

    n_left = int(b["P"]) + int(b["T"]) + int(b["L"])
    asof = b["asof"][5:]
    if b["today_sig"]:
        tone, main = "sig", f"底部区间信号 · {b['cur_types']} 支线成立"
        sub = "规则最新交易日（两融日）触发，进入冷却期；底部区间提示，不是精确买点。"
    elif b["Z"] and b["cooling"]:
        tone, main = "cool", f"底部区间条件成立 · {b['cur_types']} 支线（冷却期内不重复提示）"
        last_down = b.get("last_down")
        sub = (f"上次提示 {b['last_sig']}（{b['last_type']}）当日处于"
               f"{'下跌趋势' if last_down else '非下跌趋势'}，按{'下跌趋势' if last_down else '常规'}"
               f"冷却（{b['cool_need']} 个交易日）；已过 {b['gap']} 日、剩余 {b['cool_remain']} 日，"
               f"冷却满后若条件仍成立将再次提示。")
    elif n_left >= 2:
        tone, main = "watch", f"左侧观察 {n_left}/3 · 三支线未触发"
        sub = "价格 / 量能 / 杠杆估值已有两项达标，尚未形成 L3、R 或 M 信号。"
    else:
        tone, main = "off", f"未进入底部区间（左侧 {n_left}/3）"
        sub = "价格 / 量能 / 杠杆估值达标不足两项。"

    head = (f'<div class="bot-head {tone}"><div class="bh-main">{_esc(main)}</div>'
            f'<div class="bh-sub">{_esc(sub)}</div></div>')

    rows = [
        ("P 价格出清", f"距250日高 {_pct(b['dd'])}；近20日 {_pct(b['ret20'])}",
         "≤ -30% 或 ≤ -10%", ok_txt(b["P"])),
        ("T 量能出清",
         f"缩量比 {b['shrink']:.3f}；地量新低 {'是' if b['new_low'] else '否'}",
         "≤ 0.70 或 地量新低", ok_txt(b["T"])),
        ("L 杠杆 / 估值出清",
         f"两融降幅 {_pct(b['mg_dd'])}；PE分位 {b['pe_pct']:.1f}%",
         "≤ -20% 或 ≤ 20%", ok_txt(b["L"])),
    ]
    tri = [
        ("L3 左侧强化", f"P{'✓' if b['P'] else '✗'} T{'✓' if b['T'] else '✗'} L{'✓' if b['L'] else '✗'}",
         "P ∧ T ∧ L", yn(b["L3"])),
        ("R 右侧确认", f"急跌{'✓' if b['r_pull'] else '✗'} · 放量阳线{'✓' if b['r_yang'] else '✗'}",
         "急跌后量≥前5日均量×1.2", yn(b["R"])),
        ("M 磨底支线",
         f"dd {_pct(b['dd'])} · T{'✓' if b['T'] else '✗'} L{'✓' if b['L'] else '✗'} · 20日 {_pct(b['ret20'])}",
         "dd≤-20% ∧ T ∧ L ∧ 非急跌", yn(b["M"])),
    ]
    body = []
    for name, val, thr, flag in rows + tri:
        body.append(f'<div class="brow"><div class="bn">{_esc(name)}</div>'
                    f'<div class="bv">{_esc(val)}</div>'
                    f'<div class="bt">{_esc(thr)}</div><div class="bf">{flag}</div></div>')
    table = ('<div class="btab"><div class="brow bhead"><div>条件 / 支线</div><div>当前读数</div>'
             '<div>阈值</div><div>状态</div></div>' + "".join(body) + "</div>")

    def pol_line(tag, p):
        if p["date"] is None:
            return f'<div class="prow"><span class="ptag">{tag}</span>暂无记录</div>'
        state = (f'<span class="pact">窗口内（{p["days"]} 天前）</span>' if p["active"]
                 else f'窗口已过（{p["days"]} 天前）')
        return (f'<div class="prow"><span class="ptag">{tag}</span>'
                f'最近 {p["date"]} · {_esc(p["text"])} · {state}'
                f'<span class="pmuted">（历史 {p["n"]} 次）</span></div>')

    policy = ('<div class="pbox"><div class="ptitle">政策标签（独立展示，不参与三支线 AND）</div>'
              + pol_line("汇金", bp["hj"])
              + pol_line("广义国家队", bp["wide"])
              + '</div>')

    lag = (datetime.strptime(st["asof"], "%Y-%m-%d")
           - datetime.strptime(b["asof"], "%Y-%m-%d")).days
    lag_txt = ("与面板价格日一致" if lag == 0
               else f"较面板价格日 {st['asof']} 滞后 {lag} 个自然日")
    miss = bs.get("miss", [])
    if not miss:
        miss_txt = f"月K 周期级大底（2012–2026，{bs['n_big']} 个样本点）全部覆盖"
    elif miss == ["2020-03-23"]:
        miss_txt = (f"月K 周期级大底（2012–2026，{bs['n_big']} 个样本点）覆盖 {bs['cov']}/{bs['n_big']}，"
                    f"未覆盖为 2020-03 外生冲击 V 型底（价格回撤仅 -14.9%、缩量比 1.73、两融 -4.7%，"
                    f"属出清型规则原理性盲区）")
    else:
        miss_txt = (f"月K 周期级大底（2012–2026，{bs['n_big']} 个样本点）覆盖 {bs['cov']}/{bs['n_big']}，"
                    f"未覆盖：{'、'.join(m[5:] for m in miss)}")
    note = (
        f"规则读数截至 {b['asof']}（受两融 T+1 发布限制，{lag_txt}；规则当日均用当日及以前数据）。"
        f"三支线任一成立即提示，连发合并；常规冷却 20 交易日，若上次触发处于下跌趋势"
        f"（收盘 &lt; MA60 且 MA20 &lt; MA60）冷却延长至 60 交易日。"
        f"2012 年以来共 {bs['n_sig']} 次提示（{bs['n_done']} 次已满 60 交易日）："
        f"60 日胜率 {bs['win60']}%、平均 {bs['avg60']:+.1f}%、合格率 {bs['good']}%"
        f"（60 日正收益且期间最大回撤 &gt; -10%），未来 60 日最大再跌中位 {bs['mae']:+.1f}%；"
        f"全样本任意交易日基准：胜率 {bs['base_win']}%、合格率 {bs['base_good']}%。"
        f"{miss_txt}。历史统计不代表未来，仅作月线级底部区间提示，不构成投资建议。"
    )

    if b["today_sig"]:
        brief = (f"{main}（规则最新交易日）；进入{'下跌趋势' if b['down'] else '常规'}"
                 f"冷却 {b['cool_need']} 个交易日。")
    elif b["last_sig"]:
        brief = (f"{main}；上次提示 {b['last_sig']}（{b['last_type']}）"
                 f"{'，冷却 ' + str(b['gap']) + '/' + str(b['cool_need']) + ' 日' if b['cooling'] else ''}。")
    else:
        brief = f"{main}；尚无历史提示。"
    return {"tone": tone, "main": main, "sub": sub, "head": head,
            "table": table, "policy": policy, "note": note, "brief": brief,
            "state_word": ("信号" if tone == "sig" else "条件成立·冷却中" if tone == "cool"
                           else "左侧观察" if tone == "watch" else "未触发")}


def build_ui(st):
    """展示文案（与原型 build_html 的 rep 完全同口径），键名对应模板里的 data-ui / data-ui-html。"""
    S = P.state_of(st)
    BV = bottom_view(st)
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
        f"<b>⑤ 底部区间规则</b>：{BV['brief']}",
    ]
    w5, w20 = st["rank"]["w5"], st["rank"]["w20"]
    verdict_text = (
        f"量能：{S['states']['tv']}（成交额 250日 {st['tv_pct250']:.1f}% 分位；"
        f"换手率 {st['to']:.2f}%，截至 {st['to_date'][5:]}）；"
        f"杠杆：{S['states']['mg']}；结构：{S['states']['st']} · {S['states']['size']}；"
        f"行业（申万三级）：5日领涨 {w5[0]['name']} {w5[0]['ret']:+.1f}%、"
        f"20日领涨 {w20[0]['name']} {w20[0]['ret']:+.1f}%。"
        f"底部区间：{BV['main']}。"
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
        "BOTTOM_HEAD": BV["head"],
        "BOTTOM_TABLE": BV["table"],
        "BOTTOM_POLICY": BV["policy"],
        "BOTTOM_NOTE": BV["note"],
        "BOTTOM_ASOF": st["bot"]["asof"],
        "GENERATED": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }


def make_snapshot():
    res = P.load_all()
    st, snap = P.build(res)
    S = P.state_of(st)
    S["states"]["bottom"] = bottom_view(st)["state_word"]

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
