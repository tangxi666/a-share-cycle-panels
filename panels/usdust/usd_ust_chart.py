#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
美元指数 × 10 年期美债收益率

两条线的经济含义
  美元指数    = 全球美元流动性 / 相对利差 / 避险需求
  美债 10Y    = 全球资产定价的锚（无风险利率）

组合读法
  美元强 + 美债高  → 全球流动性收紧，新兴市场与大宗商品承压
  美元弱 + 美债低  → 流动性宽松，风险资产顺风
  两者背离（如美元弱但美债高） → 往往对应"通胀/财政担忧"而非"宽松"

数据源
  美元指数   东方财富 100.UDI（2010 起）
  美债 10Y   东方财富数据中心 RPTA_WEB_TREASURYYIELD 字段 EMG00001310（1990 起）
             同一接口还提供中债 10Y（EMM00166466），已一并缓存

用法
  ../cyb_div_ratio/.venv/bin/python usd_ust_chart.py
"""

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
CACHE = os.path.join(HERE, "cache")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36")
START = "2010"


def _get(url, referer, timeout=40):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Referer": referer, "Connection": "close"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch_dxy():
    """美元指数月线 {YYYY-MM: close}"""
    u = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=100.UDI"
         "&fields1=f1,f2,f3&fields2=f51,f53&klt=101&fqt=0"
         "&beg=20100101&end=20500101&lmt=6000")
    for host in ("push2his", "push2"):
        for _ in range(3):
            try:
                j = json.loads(_get(u.replace("push2his", host),
                                    "https://quote.eastmoney.com/", 45))
                kl = (j.get("data") or {}).get("klines") or []
                if kl:
                    return {x.split(",")[0][:7]: float(x.split(",")[1])
                            for x in kl}
            except Exception:
                pass
            time.sleep(8)
    return {}


def fetch_ust():
    """{美债10Y: {YYYY-MM-DD: %}, 中债10Y: {...}}"""
    base = "https://datacenter.eastmoney.com/api/data/get"
    tok = "894050c76af8597a853f5b408b759f5d"

    def page(pg, tries=3):
        q = {"type": "RPTA_WEB_TREASURYYIELD", "sty": "ALL", "st": "SOLAR_DATE",
             "sr": "-1", "token": tok, "p": str(pg), "ps": "500",
             "pageNo": str(pg), "pageNum": str(pg)}
        last = None
        for i in range(tries):
            try:
                j = json.loads(_get(base + "?" + urllib.parse.urlencode(q),
                                    "https://data.eastmoney.com/", 40))
                res = j.get("result") or {}
                if not res.get("data"):
                    raise RuntimeError("empty result")
                return res
            except Exception as e:
                last = e
                if i < tries - 1:
                    time.sleep(2 * (i + 1))
        raise last

    try:
        first = page(1)
    except Exception as e:
        print(f"  ! 美债接口第 1 页抓取失败：{e}")
        return {}
    rows = list(first["data"])
    pages = int(first.get("pages") or 1)
    for pg in range(2, pages + 1):
        try:
            rows += page(pg)["data"]
        except Exception as e:
            # 任何一页失败都不返回残缺数据（否则会被缓存成"完整"历史）
            print(f"  ! 美债接口第 {pg}/{pages} 页抓取失败：{e}，本轮放弃")
            return {}
        time.sleep(1.2)
    us, cn = {}, {}
    for x in rows:
        d = x["SOLAR_DATE"][:10]
        if x.get("EMG00001310") is not None:
            us[d] = float(x["EMG00001310"])
        if x.get("EMM00166466") is not None:
            cn[d] = float(x["EMM00166466"])
    if not us:
        return {}
    return {"us10y": us, "cn10y": cn}


def cached(key, fn, days=1.0):
    """按自然日判断新鲜度；抓取失败/为空时沿用旧缓存（不把旧数据删掉/弃用）。"""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, key + ".json")
    old = None
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                old = json.load(f)
        except Exception:
            old = None
        if days > 0 and old:
            age_days = (datetime.now().date()
                        - datetime.fromtimestamp(os.path.getmtime(p)).date()).days
            if age_days < days:
                return old
    try:
        obj = fn()
    except Exception as e:
        print(f"  ! {key} 抓取异常：{e}")
        obj = None
    if obj:
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        os.replace(tmp, p)
        return obj
    if old:
        print(f"  ! {key} 抓取失败/为空，沿用旧缓存")
        return old
    return {}


def _month_idx(k):
    return int(k[:4]) * 12 + int(k[5:7])


def main():
    dxy = cached("dxy_monthly", fetch_dxy)
    ust = cached("ust_yields", fetch_ust)
    us = (ust or {}).get("us10y") or {}
    cn = (ust or {}).get("cn10y") or {}
    dx = {k: v for k, v in dxy.items() if k >= START}
    if not dx or not us:
        print("数据缺失，请检查网络后重试")
        return

    usm = {}
    for k, v in sorted(us.items()):
        if k[:4] >= START:
            usm[k[:7]] = v        # 月末值覆盖 → 月频

    cur_d = dx[max(dx)]
    cur_u = us[max(us)]
    cur_c = cn[max(cn)] if cn else None
    last_year = max(us)[:4]
    y_peak = [k for k in us if k.startswith(last_year)]
    peak = max(y_peak, key=lambda k: us[k]) if y_peak else None

    print(f"美元指数    {max(dx)}  {cur_d:.2f}")
    print(f"美债 10Y    {max(us)}  {cur_u:.2f}%")
    if peak:
        print(f"           {last_year} 年内最高 {us[peak]:.2f}% @ {peak}")
    if cur_c:
        print(f"中债 10Y    {max(cn)}  {cur_c:.2f}%")

    # 月度变动相关性（只对相邻月份做差分；缺月不跨月比较）
    ks = sorted(set(usm) & set(dx))
    if len(ks) > 24:
        du, dd = [], []
        for i in range(1, len(ks)):
            if _month_idx(ks[i]) - _month_idx(ks[i - 1]) != 1:
                continue
            du.append(usm[ks[i]] - usm[ks[i - 1]])
            dd.append(dx[ks[i]] / dx[ks[i - 1]] - 1)
        if du:
            mx = sum(du) / len(du)
            my = sum(dd) / len(dd)
            num = sum((a - mx) * (b - my) for a, b in zip(du, dd))
            den = (sum((a - mx) ** 2 for a in du)
                   * sum((b - my) ** 2 for b in dd)) ** 0.5
            rho = num / den if den else 0
            print(f"两者月度变动相关 {rho:+.2f}  n={len(du)}")

    draw(dx, us, cn, usm, cur_d, cur_u, peak,
         os.path.join(OUT, f"usd_ust_{datetime.now():%Y%m%d_%H%M}.png"))


def draw(dx, us, cn, usm, cur_d, cur_u, peak, path):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.dates as mdates
    except ImportError:
        print("!! 未安装 matplotlib")
        return
    from datetime import date

    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC",
                                       "Arial Unicode MS", "STHeiti", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False

    us = {k: v for k, v in us.items() if k[:4] >= START}

    fig = plt.figure(figsize=(15, 13.2))
    gs = fig.add_gridspec(3, 1, height_ratios=[0.92, 1.05, 0.78], hspace=0.18)
    ax1 = fig.add_subplot(gs[0])
    ax2 = fig.add_subplot(gs[1], sharex=ax1)
    ax3 = fig.add_subplot(gs[2], sharex=ax1)
    fig.subplots_adjust(left=0.075, right=0.875, top=0.878, bottom=0.062)

    def d2(k):
        return date(int(k[:4]), int(k[5:7]), 1)

    def d3(k):
        return date(int(k[:4]), int(k[5:7]), int(k[8:10]))

    xs = [d2(k) for k in sorted(dx)]
    ys = [dx[k] for k in sorted(dx)]
    ax1.plot(xs, ys, color="#1F4FBF", lw=2.0, zorder=5)
    ax1.set_ylabel("美元指数", fontsize=11, color="#1F4FBF")
    ax1.tick_params(labelsize=9.5, colors="#1F4FBF", labelbottom=False)
    ax1.grid(alpha=0.15, ls=":")
    ax1.set_title("① 美元指数（月线）", fontsize=13, loc="left", pad=8,
                  fontweight="bold")
    ax1.plot([xs[-1]], [ys[-1]], marker="o", ms=9, mfc="white", mec="#1F4FBF",
             mew=2.3, zorder=7)
    ax1.annotate(f"{cur_d:.2f}", xy=(xs[-1], ys[-1]),
                 xytext=(12, 0), textcoords="offset points",
                 fontsize=10.5, color="#1F4FBF", fontweight="bold", ha="left",
                 va="center", annotation_clip=False, clip_on=False)

    uk = sorted(us)
    ux = [d3(k) for k in uk]
    uy = [us[k] for k in uk]
    ax2.plot(ux, uy, color="#C0392B", lw=1.4, zorder=5, label="美国 10Y")
    if cn:
        ck = sorted(k for k in cn if k[:4] >= START)
        if ck:
            cx = [d3(k) for k in ck]
            cy = [cn[k] for k in ck]
            ax2.plot(cx, cy, color="#2E9E4F", lw=1.5, ls="--", zorder=4,
                     label="中国 10Y")
            cur_cn = cn[ck[-1]]
            ax2.annotate(f"{cur_cn:.2f}%", xy=(cx[-1], cy[-1]),
                         xytext=(12, -12), textcoords="offset points",
                         fontsize=9.5, color="#2E9E4F", fontweight="bold",
                         ha="left", va="center", annotation_clip=False,
                         clip_on=False)
            ax2.legend(loc="upper left", fontsize=9.5, framealpha=0.93)
    ax2.set_ylabel("10 年期国债收益率（%）", fontsize=11)
    ax2.tick_params(labelsize=9.5)
    ax2.grid(alpha=0.15, ls=":")
    ax2.set_title("② 10 年期国债收益率：美国 vs 中国（日线）", fontsize=13,
                  loc="left", pad=8, fontweight="bold")
    ax2.tick_params(labelbottom=False)
    ax2.plot([ux[-1]], [uy[-1]], marker="o", ms=9, mfc="white", mec="#C0392B",
             mew=2.3, zorder=7)
    ax2.annotate(f"{cur_u:.2f}%", xy=(ux[-1], uy[-1]),
                 xytext=(12, 12), textcoords="offset points",
                 fontsize=9.5, color="#C0392B", fontweight="bold", ha="left",
                 va="center", annotation_clip=False, clip_on=False)
    if peak:
        pk = d3(peak)
        ax2.annotate(f"{peak[:4]} 年内最高 {us[peak]:.2f}%（{peak}）",
                     xy=(pk, us[peak]), xytext=(-8, 42),
                     textcoords="offset points", fontsize=8.8, color="#C0392B",
                     ha="right", va="bottom",
                     arrowprops=dict(arrowstyle="->", color="#C0392B", lw=0.9,
                                     shrinkB=6))

    spread = {}
    if cn:
        for k in set(us) & set(cn):
            if k[:4] >= START:
                spread[k] = us[k] - cn[k]
    if spread:
        sk = sorted(spread)
        sx = [d3(k) for k in sk]
        sy = [spread[k] for k in sk]
        ax3.fill_between(sx, sy, 0, where=[v >= 0 for v in sy],
                         color="#C0392B", alpha=0.30, lw=0,
                         interpolate=True, zorder=2)
        ax3.fill_between(sx, sy, 0, where=[v < 0 for v in sy],
                         color="#2E9E4F", alpha=0.30, lw=0,
                         interpolate=True, zorder=2)
        ax3.plot(sx, sy, color="#333333", lw=1.3, zorder=5)
        ax3.axhline(0, color="#555555", lw=1.0, ls="-", zorder=4)
        ax3.set_ylabel("中美利差（pp）", fontsize=11)
        ax3.tick_params(labelsize=9.5)
        ax3.grid(alpha=0.15, ls=":")
        ax3.set_title("③ 中美利差 = 美债 10Y − 中债 10Y　"
                      "（正值＝美债更贵，人民币资产承压）",
                      fontsize=13, loc="left", pad=8, fontweight="bold")
        cur_s = sy[-1]
        ax3.plot([sx[-1]], [cur_s], marker="o", ms=8, mfc="white",
                 mec="#333333", mew=2.2, zorder=7)
        ax3.annotate(f"{cur_s:+.2f}pp", xy=(sx[-1], cur_s),
                     xytext=(12, 0), textcoords="offset points",
                     fontsize=10, color="#333333", fontweight="bold", ha="left",
                     va="center", annotation_clip=False, clip_on=False)
        lo_k = min(sk, key=lambda k: spread[k])
        ax3.annotate(f"最低 {spread[lo_k]:+.2f}pp（{lo_k}）",
                     xy=(d3(lo_k), spread[lo_k]),
                     xytext=(30, -6), textcoords="offset points", fontsize=9,
                     color="#2E9E4F", fontweight="bold",
                     arrowprops=dict(arrowstyle="->", color="#2E9E4F", lw=0.9))

    ax3.xaxis.set_major_locator(mdates.YearLocator(2))
    ax3.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    last_pts = [max(d2(k) for k in dx)]
    if us:
        last_pts.append(d3(max(us)))
    if cn:
        last_pts.append(d3(max(cn)))
    right_edge = max(last_pts) + timedelta(days=60)
    ax3.set_xlim(date(int(START), 1, 1), right_edge)

    fig.text(0.5, 0.968, "美元指数 × 10 年期美债收益率", ha="center",
             fontsize=19, fontweight="bold")
    fig.text(0.5, 0.932,
             f"美元 {cur_d:.2f}　·　美债 10Y {cur_u:.2f}%"
             + (f"　·　中美利差 {cur_s:+.2f}pp" if spread else ""),
             ha="center", fontsize=12.5, color="#B22222", fontweight="bold")
    fig.text(0.5, 0.903,
             "美元强 + 利率高 → 全球流动性收紧，大宗与新兴市场承压；"
             "美元弱 + 利率低 → 风险资产顺风；两者背离 → 多为通胀/财政担忧而非宽松",
             ha="center", fontsize=9.5, color="#666666")
    fig.text(0.075, 0.012,
             "数据：美元指数 东方财富 100.UDI（2010 起）｜"
             "美债 10Y 东方财富数据中心 RPTA_WEB_TREASURYYIELD / EMG00001310（1990 起，"
             "图内展示 2010 年后）｜"
             f"生成 {datetime.now():%Y-%m-%d %H:%M}",
             fontsize=8, color="#999999")

    os.makedirs(OUT, exist_ok=True)
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)
    print(f"\n图已生成 {path}")


if __name__ == "__main__":
    main()
