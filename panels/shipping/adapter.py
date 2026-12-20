#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
航运（中远海控 601919）· 适配器：shipping_panel.build() → 快照 JSON

只做形状转换，不改任何计算逻辑：
  · build() 返回 (shown, ccfi, full)；页面用 shown（2018-01 起，与面板图一致），
    full 只用于分位/相关/贴线（与面板 main() 同口径）
  · 档位一律调 shipping_panel.tier_of()；贴线 flip / 窗口敏感性 / 段统计
    复刻 main() 内同名逻辑（调面板自己的 pf / tier_of / add_months / month_is_finished）
  · bands = bottom / top 连续月份（同 draw ① 的 axvspan）
  · 相关 _spearman 与 main() 同样本（两个分位都有数、满 12/24 个月）
"""

import math
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import shipping_panel as P  # noqa: E402

META = {"id": "shipping", "name": "航运", "code": "601919"}


def _fin(v):
    if v is None:
        return None
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def _pct(v):
    return "—" if v is None else f"{v:.0%}"


def _num(v, fmt):
    return "—" if v is None else format(v, fmt)


def _bands(D):
    """底部区（绿）/ 顶部确认（紫）连续月份 —— 同 draw ① 的 axvspan。"""
    out, cur = [], None
    for i, d in enumerate(D):
        k = P.tier_of(d.get("p_pb"), d.get("p_rev"))[0]
        if k not in ("bottom", "top"):
            if cur:
                out.append(cur)
                cur = None
            continue
        if cur and cur["tier"] == k and cur["to"] == i - 1:
            cur["to"] = i
        else:
            if cur:
                out.append(cur)
            cur = {"tier": k, "from": i, "to": i}
    if cur:
        out.append(cur)
    return out


def _flip(series, other, i_all, w=P.WIN):
    """当月值走到窗口里哪个价位才换档（与 main() 的 flip 同口径）。
    返回 (down, up)，元素为 (价位, 新档位 key) 或 None。"""
    cur_v = series[i_all]
    if cur_v is None or other is None:
        return None, None
    win = sorted({v for v in series[max(0, i_all - w + 1):i_all + 1]
                  if v is not None})
    base = P.tier_of(P.pf(series, i_all, w), other)[0]

    def at(x):
        s = list(series)
        s[i_all] = x
        return P.tier_of(P.pf(s, i_all, w), other)[0]

    down = up = None
    for v in reversed([x for x in win if x < cur_v - 1e-12]):
        t = at(v - 1e-9)
        if t != base:
            down = (v, t)
            break
    for v in [x for x in win if x > cur_v + 1e-12]:
        t = at(v + 1e-9)
        if t != base:
            up = (v, t)
            break
    return down, up


def _flip_obj(pair, cur_v, is_pb):
    """(价位, 档位) → 页面用的 dict（含相对当前的距离）。"""
    if not pair:
        return None
    v, t = pair
    return {
        "level": _fin(v),
        "to": t,
        "to_name": P.TIER_NAMES.get(t, t),
        "delta": _fin(v / cur_v - 1) if is_pb else _fin((v - cur_v) * 100),
    }


def _seg_perf(D, seg):
    """段首起算 24 个日历月收益 + 期间低点（与 main() 的 seg_perf 同口径）。"""
    by_m = {d["m"]: d for d in D}
    start = seg[0]["m"]
    end_m = P.add_months(start, P.HORIZON)
    full_ok = end_m in by_m and P.month_is_finished(end_m)
    if not seg[0]["close"]:
        return None, None, full_ok
    last_m = end_m if full_ok else D[-1]["m"]
    path = [d for d in D if start <= d["m"] <= last_m]
    ret = (by_m[end_m]["close"] / seg[0]["close"] - 1) if full_ok else None
    mdd = min(d["close"] for d in path) / seg[0]["close"] - 1
    return ret, mdd, full_ok


def _tier_segs(D, key):
    hits = [d for d in D if P.tier_of(d["p_pb"], d["p_rev"])[0] == key]
    out = []
    for d in hits:
        if out and P._mi(d["m"]) - P._mi(out[-1][-1]["m"]) == 1:
            out[-1].append(d)
        else:
            out.append([d])
    return out


def _stats(D):
    """按档位统计（重叠月 n / 中位 / 最差 / 段数 + 每段明细），口径同 main()。"""
    out = {}
    for key in ("bottom", "mid", "top"):
        segs = _tier_segs(D, key)
        vals = [d["fwd"] for sg in segs for d in sg if d["fwd"] is not None]
        v = sorted(vals)
        seg_list = []
        for sg in segs:
            ret, mdd, full = _seg_perf(D, sg)
            span = P._mi(D[-1]["m"]) - P._mi(sg[0]["m"])
            if not P.month_is_finished(D[-1]["m"]):
                span -= 1
            seg_list.append({
                "from": sg[0]["m"], "to": sg[-1]["m"], "months": len(sg),
                "ret": _fin(ret), "mdd": _fin(mdd), "full": bool(full),
                "span": span if not full else None,
            })
        out[key] = {
            "n": len(v), "segs": len(segs),
            "median": _fin(v[len(v) // 2]) if v else None,
            "worst": _fin(min(v)) if v else None,
            "seg_list": seg_list,
        }
    return out


def _rho(full):
    """分位 vs 未来收益 Spearman（12m / 24m）与两分位相关 —— 与 main() 同样本。"""
    by_m = {d["m"]: d for d in full}
    both = [d for d in full if d["p_pb"] is not None and d["p_rev"] is not None]

    out = {}
    xs_pb, xs_rev, ys12 = [], [], []
    for d in both:
        fut = P.add_months(d["m"], 12)
        hit = by_m.get(fut)
        if hit is None or not P.month_is_finished(fut):
            continue
        xs_pb.append(d["p_pb"])
        xs_rev.append(d["p_rev"])
        ys12.append(hit["close"] / d["close"] - 1)
    r1, n1 = P._spearman(xs_pb, ys12)
    r2, n2 = P._spearman(xs_rev, ys12)
    out["h12"] = {"pb": _fin(r1), "rev": _fin(r2), "n_pb": n1, "n_rev": n2}

    xs_pb = [d["p_pb"] for d in both]
    xs_rev = [d["p_rev"] for d in both]
    ys24 = [d["fwd"] for d in both]
    r1, n1 = P._spearman(xs_pb, ys24)
    r2, n2 = P._spearman(xs_rev, ys24)
    out["h24"] = {"pb": _fin(r1), "rev": _fin(r2), "n_pb": n1, "n_rev": n2}

    rr, nr = P._spearman(xs_pb, xs_rev)
    out["pb_rev"] = {"r": _fin(rr), "n": nr}
    return out


def _verdict(D, full, cur, cur0):
    pb_p, rev_p = cur.get("p_pb"), cur.get("p_rev")
    ky, kn = P.tier_of(pb_p, rev_p)
    pbs_all = [d["pb"] for d in full]
    rvs_all = [d["rev_yoy"] for d in full]
    i_all = len(full) - 1

    has_both = (cur.get("pb") is not None and pb_p is not None
                and rev_p is not None and cur.get("rev_yoy") is not None)
    if has_both:
        pb_d, pb_u = _flip(pbs_all, rev_p, i_all)
        rv_d, rv_u = _flip(rvs_all, pb_p, i_all)
    else:
        pb_d = pb_u = rv_d = rv_u = None

    sens = []
    for w in (36, 48, 60, 72, 84):
        a, b = P.pf(pbs_all, i_all, w), P.pf(rvs_all, i_all, w)
        sk, sn = P.tier_of(a, b)
        sens.append({"win": w, "p_pb": _fin(a), "p_rev": _fin(b),
                     "tier": sk, "name": sn})
    n_same = sum(1 for s in sens if s["tier"] == ky)

    # 贴线提示（与 main() 的 margin 文案同口径）
    if ky == "top" and pb_d is not None:
        margin = (f"市净率跌破 {pb_d[0]:.4f}（{pb_d[0] / cur['pb'] - 1:+.1%}）"
                  f"就离开顶部；5 种窗口里 {n_same} 个仍是顶部")
    elif ky == "bottom" and pb_u is not None:
        margin = (f"市净率涨破 {pb_u[0]:.4f}（{pb_u[0] / cur['pb'] - 1:+.1%}）"
                  f"就离开底部；5 种窗口里 {n_same} 个仍是底部")
    elif ky == "na":
        margin = "市净率或营收同比缺一个，不定档，也不做贴线判断"
    else:
        bits = []
        if pb_d is not None:
            bits.append(f"跌破 {pb_d[0]:.4f} → {P.TIER_NAMES[pb_d[1]]}")
        if pb_u is not None:
            bits.append(f"涨破 {pb_u[0]:.4f} → {P.TIER_NAMES[pb_u[1]]}")
        if bits:
            margin = "市净率" + "，".join(bits) + f"；5 种窗口里 {n_same} 个仍是{kn}"
        else:
            margin = f"5 种窗口里 {n_same} 个仍是{kn}"

    pbv, rvv = pb_p, rev_p
    if ky == "bottom":
        full_txt = (f"底部区：PB 分位 {_pct(pbv)} < {P.PB_LO:.0%} 且 单季营收同比分位 "
                    f"{_pct(rvv)} < {P.REV_LO:.0%}（估值便宜 + 营收已下滑）")
    elif ky == "top":
        full_txt = (f"顶部确认：PB 分位 {_pct(pbv)} ≥ {P.PB_HI:.0%} 且 单季营收同比分位 "
                    f"{_pct(rvv)} ≥ {P.REV_HI:.0%}（估值贵 + 营收高位）")
    elif ky == "mid":
        if pbv is not None and rvv is not None:
            if pbv < P.PB_LO:
                full_txt = (f"中间区：PB 分位 {_pct(pbv)} < {P.PB_LO:.0%} 已便宜，但营收同比分位 "
                            f"{_pct(rvv)} 未 <{P.REV_LO:.0%} —— 盈利还没跌完的假便宜"
                            f"（2022-03 即如此）")
            elif pbv >= P.PB_HI:
                full_txt = (f"中间区：PB 分位 {_pct(pbv)} ≥ {P.PB_HI:.0%} 已贵，但营收同比分位 "
                            f"{_pct(rvv)} 未 ≥{P.REV_HI:.0%}，未到顶部确认")
            else:
                full_txt = (f"中间区：PB 分位 {_pct(pbv)}（底部要 <{P.PB_LO:.0%}，顶部要 "
                            f"≥{P.PB_HI:.0%}）；营收同比分位 {_pct(rvv)}（底部要 <{P.REV_LO:.0%}，"
                            f"顶部要 ≥{P.REV_HI:.0%}）")
        else:
            full_txt = "中间区：关键分位缺失，未触发任何档位"
    else:
        full_txt = ("数据不足：市净率或单季营收同比分位缺失（两个分位都要有数才定档；"
                    "PB 2018 年才有月度序列、营收分位从更早累计）")

    judged = [d["fwd"] for d in full
              if d["p_pb"] is not None and d["p_rev"] is not None
              and d["fwd"] is not None]
    judged.sort()
    judged_info = ({"n": len(judged), "median": _fin(judged[len(judged) // 2])}
                   if judged else {"n": 0, "median": None})

    rho = _rho(full)

    lines = [
        f"报价 {_num(cur.get('quote'), '.2f')}（不复权，不参与涨跌幅）　"
        f"后复权 {_num(cur.get('close'), '.2f')}（含分红）",
        f"PB {_num(cur.get('pb'), '.2f')}（分位 {_pct(pbv)}）　"
        f"PE(TTM) {_num(cur.get('pe'), '.1f')}（不进公式）",
        f"单季营收同比 {_num(cur['rev_yoy'] * 100 if cur.get('rev_yoy') is not None else None, '+.1f')}%"
        f"　分位 {_pct(rvv)}　报告期 {cur.get('rev_ref') or '—'}",
        f"门槛：底部区 PB<{P.PB_LO:.0%} 且 营收分位<{P.REV_LO:.0%}　｜　"
        f"顶部确认 两者都 ≥{P.PB_HI:.0%}",
        f"样本：PB 月度 2018-01 起；两分位同有数 2020-12 起；满 24 个月仅 "
        f"{judged_info['n']} 个月（实质只覆盖 2021 这一轮，阈值不宜再抠）"
        + (f"，中位 {_num(judged_info['median'] * 100, '+.1f')}%" if judged_info["median"] is not None else ""),
        "分位：滚动 60 个月、最少 36 个月，同值用中位秩（小于 + 半个等于）；"
        "营收同比窗口用到 2018 年以前",
    ]

    now = f"{_pct(pbv)} / {_pct(rvv)}"
    if ky == "bottom":
        trig = [f"PB 分位回升 ≥{P.PB_LO:.0%} 或 营收同比分位回升 ≥{P.REV_LO:.0%} → "
                f"退出底部区（当前 {now}）"]
    elif ky == "top":
        trig = [f"PB 分位回落 <{P.PB_HI:.0%} 或 营收同比分位回落 <{P.REV_HI:.0%} → "
                f"退出顶部确认（当前 {now}）"]
    elif ky == "mid":
        trig = [f"PB 分位 <{P.PB_LO:.0%} 且 营收同比分位 <{P.REV_LO:.0%} → 底部区；"
                f"两者都 ≥{P.PB_HI:.0%} → 顶部确认（当前 {now}）"]
    else:
        trig = ["等待 PB 或 单季营收同比分位数据恢复后重判"]

    return {
        "tier": ky,
        "name": kn,
        "short": kn,
        "full": full_txt,
        "margin": margin,
        "flip": {
            "pb": {"cur": _fin(cur.get("pb")),
                   "down": _flip_obj(pb_d, cur["pb"], True) if has_both else None,
                   "up": _flip_obj(pb_u, cur["pb"], True) if has_both else None},
            "rev": {"cur": _fin(cur.get("rev_yoy")),
                    "down": _flip_obj(rv_d, cur["rev_yoy"], False) if has_both else None,
                    "up": _flip_obj(rv_u, cur["rev_yoy"], False) if has_both else None},
        },
        "sens": sens,
        "sens_same": n_same,
        "rho": rho,
        "judged": judged_info,
        "stats": _stats(D),
        "lines": lines,
        "triggers": trig,
        "notes": [
            "样本警告：市净率 2018 年才有月度序列，两个分位同时有数从 2020-12 起，"
            "满 24 个月的只有 48 个月，实质上只覆盖 2021 这一轮；阈值不能再往下抠",
            "剔除（都测过）：市盈率分位（周期股盈利暴增时最低，12 月 ρ 为正）、"
            "波罗的海干散货、油轮运价、换手率；CCFI 运价指数只展示不进公式",
            "后复权 = 新浪等比复权因子 × 不复权收盘（含分红）；报价仅显示，不参与涨跌幅；"
            "营收按法定披露截止月（一季报 4 月、半年报 8 月、三季报 10 月、年报次年 4 月）",
        ],
        "thresholds": {"pb_lo": P.PB_LO, "rev_lo": P.REV_LO,
                       "pb_hi": P.PB_HI, "rev_hi": P.REV_HI,
                       "win": P.WIN, "minn": P.MINN, "horizon": P.HORIZON},
    }


def make_snapshot():
    built = P.build()
    if not built or not built[0]:
        return None
    shown, ccfi, full = built[0], built[1], built[2]
    D = shown

    ms = [d["m"] for d in D]
    cur0 = D[-1]

    cur = {
        "m": cur0.get("m"),
        "close": _fin(cur0.get("close")),
        "quote": _fin(cur0.get("quote")),
        "pb": _fin(cur0.get("pb")),
        "pe": _fin(cur0.get("pe")),
        "rev_yoy": _fin(cur0.get("rev_yoy")),
        "rev_ref": cur0.get("rev_ref"),
        "p_pb": _fin(cur0.get("p_pb")),
        "p_rev": _fin(cur0.get("p_rev")),
        "partial": cur0.get("m") == datetime.now().strftime("%Y-%m"),
    }

    ccfi_list = [[d, _fin(ccfi[d])] for d in sorted(ccfi or {})]
    vd = _verdict(D, full, cur, cur0)
    vd["ccfi"] = ccfi_list[-8:]
    vd["ccfi_n"] = len(ccfi_list)

    return {
        "schema": 1,
        "index": META,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "months": ms,
        "series": {
            "close": [_fin(d.get("close")) for d in D],
            "quote": [_fin(d.get("quote")) for d in D],
            "pb": [_fin(d.get("pb")) for d in D],
            "pe": [_fin(d.get("pe")) for d in D],
            "rev_yoy": [_fin(d.get("rev_yoy")) for d in D],
            "p_pb": [_fin(d.get("p_pb")) for d in D],
            "p_rev": [_fin(d.get("p_rev")) for d in D],
        },
        "bands": _bands(D),
        "cur": cur,
        "verdict": vd,
    }
