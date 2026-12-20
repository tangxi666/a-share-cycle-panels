#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
515180 红利ETF · 建仓 / 加仓 / 卖出 判断面板（单文件自包含）
================================================================================

只回答一件事：**今天有没有买点？有没有卖点？**
不提供任何仓位建议 —— 仓位由使用者自行决定。

--------------------------------------------------------------------------------
用法
--------------------------------------------------------------------------------
    python3 dividend_515180.py              # 生成 out/panel.html
    python3 dividend_515180.py --serve      # 本地服务 http://127.0.0.1:8765
    python3 dividend_515180.py --force      # 强制刷新行情
    python3 check.py                        # 108 项校验（改动算法后必跑）

数据源
    日K/周K     新浪财经 money.finance.sina.com.cn
    分红数据    本地 ../nav_515180.csv（基金公告口径，周频累计净值）
    估值数据    ../erp_check/cache/（中证红利 PE / 10Y 国债）

--------------------------------------------------------------------------------
复权口径（本项目踩过坑，务必看这段）
--------------------------------------------------------------------------------
用【减法式前复权】：历史价 = 原始价 − 除息日之后累计分红金额。
已用 3 个日期 × 5 条周线均线 = 15 个点与行情软件对齐，误差 <0.1%：

    2026-12-15   MA5 1.366 / MA60 1.349 / MA90 1.322 / MA120 1.291
    2026-03-13   MA5 1.385 / MA60 1.283 / MA90 1.247 / MA120 1.217
    2025-04-11   MA5 1.222 / MA60 1.184 / MA90 1.146 / MA120 1.119
运行 check.py 可复验。

--------------------------------------------------------------------------------
买卖点规则（买点 8 条 + 卖点 3 条 + 提示 2 条）
--------------------------------------------------------------------------------
买点（8 条）—— 全部要求「短期在跌」= px 同时低于 5 日与 10 日均价
    周线跌破周MA60 / MA90 / MA120    px 收在周均线下方（状态，非事件）
    盘中探破周MA60 / MA90 / MA120    当日最低价跌破、收盘收回（下影线）
    短期急跌                         RSI6 ≤ 20 且 RSI24 ≤ 40
    缓慢阴跌                         ETF 自身 20日跌幅 ≥ 5%（四舍五入）

卖点（3 条）
    年线偏离首次 ≥ 10%（四舍五入）    【仅在首次上穿当天报卖】
                                     之后若仍在偏离区，只显示灰色状态提示
    快速拉升止盈                     20日涨幅 ≥ 10% 或 30日涨幅 ≥ 12%（四舍五入）
    短期快速拉升                     RSI6 ≥ 80 且 RSI24 ≥ 65 且 偏离 ≥ 8%

提示（2 条，不参与买卖判定）
    煤炭+银行 20日双涨 > 3%          板块过热，仅提示「别追高」
    震荡上沿：进入压力带             【先判震荡 ER120<0.10，再找压力带】
                                     纯提示，不压买点、不计卖点；进带首日提示，
                                     之后若仍在带内只显示灰色状态

【卖点优先】任一条卖点成立时，当天不再显示买点（卖出后本就该等更低位置再买）。
被压制的买点会在面板注明，不静默丢弃。

--------------------------------------------------------------------------------
关键设计说明
--------------------------------------------------------------------------------
1) 大部分信号不依赖"市场状态"判断。
   代码里有个 regime 标签（偏热/中性/偏冷），它只用于描述"当前价格位置"，
   不参与任何买卖判定。原因：复核发现用当期指标预测"未来是单边还是震荡"，
   7 个指标 × 4 个窗口的相关性全部在 ±0.22 以内，本质无法提前判断。
   **例外**：压力带提示（hint_range_band）用 ER120<0.10 先判定「震荡」，
   再在压力带内给出提示 —— 但它只是提示，不参与买卖判定。

2) 信号频率已天然适配市况，不需要额外判断：
      大涨市(单边) 买点 2.9 次/年                    → 买入少，持仓待涨
      小涨市(震荡) 买点 26.4 次/年                  → 买卖相对频繁
      跌市         买点 168.5 次/年                 → 越跌越买

3) 均线类买点为什么必须加「短期在跌」确认：
   周线 MA60 是 60 周（约 300 个交易日）均价，是滞后指标。急跌后价格反弹一个月，
   仍可能在其下方，导致「跌破」这个状态在上涨途中持续触发
   （2026 年 7 月曾出现 18 个信号日，全部是假信号）。
   加确认后：MA 类买点触发天数 194→104，后60日 +7.11%→+8.18%，
   2026 年 7 月信号 18 天→0 天，而 2024-09 / 2025-04 / 2026-06 等底部全部保留。

4) 卖1 为什么只在首次上穿当天报卖：
   年线偏离是状态指标，一旦进入 10% 上方可能连续 100+ 个交易日成立
   （2021-02-09~07-26 连续 110 天，2021 年 77% 的交易日都在偏离区内）。
   若每天都报卖，既无法执行，也会把统计稀释：
       上穿首日     35 天 → 后60日 -0.94%，20日内跌>3%概率 66%
       后续持续日  237 天 → 后60日 +3.59%，20日内跌>3%概率 60%
   （注意两个口径不同：这里的 66%/60% 是【20日内】的回撤概率，
     不是「60日内跌3%」。若按 60 日算，两者分别是 31% 和 24%。）

   附带好处：过去卖点每天都亮，会触发「卖点优先」把这些天的买点压掉。
   改为事件型后，偏离区里多显示出来 9 个买点（全部在 2021 年），
   其后 60 日平均 +4.06%——这些买点过去被无谓地压制了。

5) 所有"随时"指标在 t 日收盘后计算，T+1 体现，无未来函数。
   周线均线只使用【上一周已完结】的 bar，且窗口必须满 n 周才计算
   （min_periods=n，不用 60% 的宽松口径）。

6) 统计口径按【独立事件】而非"触发天数"。连续多日触发只算 1 次。
   例如均线类信号历史上触发天数远多于独立事件数，两者不同是正常的。

--------------------------------------------------------------------------------
免责
--------------------------------------------------------------------------------
本工具仅为量化研究，不构成投资建议。
"""

import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, "data")
OUT_DIR = os.path.join(HERE, "out")
CACHE_DIR = os.path.join(HERE, "cache")
for _d in (DATA_DIR, OUT_DIR, CACHE_DIR):
    os.makedirs(_d, exist_ok=True)

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36")


# ══════════════════════════════════════════════════════════════════════════
# 第一部分：数据采集与复权
# ══════════════════════════════════════════════════════════════════════════

# 标的定义： key -> (新浪代码, 中文名, 类别)
SYMBOLS = {
    "515180":     ("sh515180", "红利ETF(515180)", "etf"),
    "000922":     ("sh000922", "中证红利指数",     "index"),
    "399998":     ("sz399998", "中证煤炭指数",     "index"),
    "000928":     ("sh000928", "中证能源指数",     "index"),
    "399986":     ("sz399986", "中证银行指数",     "index"),
    "000001":     ("sh000001", "上证指数",         "index"),
    "JM0":        ("JM0",      "焦煤主连",         "futures"),
}


def _get(url, timeout=25, retries=3):
    last = None
    for k in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Referer": "https://finance.sina.com.cn"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:            # 网络抖动重试
            last = e
            time.sleep(1.2 * (k + 1))
    raise last


def _cache_path(key):
    return os.path.join(DATA_DIR, f"{key}.csv")


def _cached(key, max_age_min, force):
    p = _cache_path(key)
    if force or not os.path.exists(p):
        return None
    age = (time.time() - os.path.getmtime(p)) / 60.0
    if age > max_age_min:
        return None
    return _norm(pd.read_csv(p, parse_dates=["date"]))


def _save(key, df):
    df.reset_index().rename(columns={"index": "date"}).to_csv(_cache_path(key), index=False)
    return df


def _norm(df):
    """统一索引规范：DatetimeIndex，便于后续按日期对齐"""
    df = df.sort_values("date").drop_duplicates("date")
    return df.set_index("date").sort_index()


def fetch_stock_kline(sina_code, n=3000):
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           f"CN_MarketData.getKLineData?symbol={sina_code}&scale=240&ma=no&datalen={n}")
    raw = _get(url).decode("utf-8", "ignore")
    data = json.loads(raw)
    rows = []
    for r in data:
        try:
            rows.append({
                "date": pd.to_datetime(r["day"]),
                "open": float(r["open"]), "high": float(r["high"]),
                "low": float(r["low"]), "close": float(r["close"]),
                "volume": float(r.get("volume") or 0),
            })
        except (KeyError, ValueError, TypeError):
            continue
    return _norm(pd.DataFrame(rows))


def fetch_futures_kline(symbol, n=4000):
    url = ("https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
           f"var%20_{symbol}=/InnerFuturesNewService.getDailyKLine?symbol={symbol}")
    raw = _get(url).decode("gbk", "ignore")
    i, j = raw.find("("), raw.rfind(")")
    data = json.loads(raw[i + 1:j])[-n:]
    rows = []
    for r in data:
        try:
            rows.append({
                "date": pd.to_datetime(r["d"]),
                "open": float(r["o"]), "high": float(r["h"]),
                "low": float(r["l"]), "close": float(r["c"]),
                "volume": float(r.get("v") or 0),
            })
        except (KeyError, ValueError, TypeError):
            continue
    return _norm(pd.DataFrame(rows))


def load_nav():
    """基金净值（工作区已有 nav_515180.csv，源自基金公告口径，周频累计净值）"""
    for cand in (os.path.join(HERE, "..", "nav_515180.csv"),
                 os.path.join(HERE, "data", "nav_515180.csv")):
        if os.path.exists(cand):
            df = pd.read_csv(cand, parse_dates=["date"])
            return df.sort_values("date").reset_index(drop=True)
    return None


def adjust_for_dividend(df, nav):
    """
    前复权（减法式除息复权）：历史价 = 原始价 − 除息日之后累计分红金额。

    【三次修正记录】本函数曾连续出错，最终以行情软件实测对齐后确定为"减法式"：
      1. 最初用"净值涨幅 vs 价格涨幅之差"去【猜】除息日 → 误检出 24 个伪分红点（真实 7 次）。
      2. 之后用"比例式前复权" close×(1−分红/前收) → 与行情软件差 1~2%。
      3. 最终实测：行情软件用的是【减法式】—— 每个历史价格减去其后所有分红之和。
         验证（3 个日期 × 5 条均线，全部吻合 <0.1%）：
           2026-12-15  MA5 1.366 / MA60 1.349 / MA90 1.322 / MA120 1.291
           2026-03-13  MA5 1.385 / MA60 1.283 / MA90 1.247 / MA120 1.217
           2025-04-11  MA5 1.222 / MA60 1.184 / MA90 1.146 / MA120 1.119
         运行 check_adjust.py 可复验。

    分红明细（来自净值表 div 列）：共 7 次，每年 10 月，0.044~0.063 元。
    """
    df = df.copy()
    if nav is None or df.empty:
        df["factor"] = 1.0
        df["adj_close"] = df["close"]
        return df, 0

    nav = nav.dropna(subset=["div"]).copy()
    nav["date"] = pd.to_datetime(nav["date"])
    divs = nav[nav["div"] > 1e-6][["date", "div"]].sort_values("date")
    if divs.empty:
        df["factor"] = 1.0
        df["adj_close"] = df["close"]
        return df, 0

    close = df["close"]
    cum = pd.Series(0.0, index=close.index)
    n_applied = 0
    for _, row in divs.iterrows():
        d, amt = pd.Timestamp(row["date"]), float(row["div"])
        # 除息日之前（不含当日）的价格，减去这笔分红
        mask = close.index < d
        if mask.any():
            cum.loc[mask] += amt
            n_applied += 1

    df["adj_close"] = close - cum
    # factor 仅用于把 high/low 一并换算（减法：high/low 同样减 cum）
    df["cum_div"] = cum.values
    df["factor"] = 1.0
    return df, n_applied


def _build_plus(out, etf_adj):
    """
    指数序列拼接。
    新浪 getKLineData 单次最多返回 3000 根，中证红利 3000 根截止在 2019-01-30，
    这里用「自建总收益指数」补齐更早的 2022 年之前样本：
      以 515180 每日收益近似红利指数收益（分红日缺口由净值因子补回），
      从 2022 起向历史倒推，锚定中证红利 2022 的指数点位。
    拼接后仅在 2022-09 之前使用（早于 ETF 本身也有分红数据），用于扩充压力测试样本。
    """
    try:
        idx = out["000922"]
        etf = out.get("515180")
        if etf is None or "adj_close" not in etf.columns:
            return
        idx = idx if isinstance(idx.index, pd.DatetimeIndex) else idx.set_index(pd.to_datetime(idx["date"]))
        etf = etf if isinstance(etf.index, pd.DatetimeIndex) else etf.set_index(pd.to_datetime(etf["date"]))
        anchor = idx[idx.index <= pd.Timestamp("2022-09-30")]
        if anchor.empty:
            anchor = idx.iloc[-500:]
        a_date = anchor.index[-1]
        a_val = float(anchor["close"].iloc[-1])
        e = etf[(etf.index <= pd.Timestamp("2022-09-30")) & (etf.index >= pd.Timestamp("2020-01-01"))]
        if len(e) < 60:
            return
        base = float(e["adj_close"].iloc[-1])
        prox = pd.Series((a_val * e["adj_close"] / base).values, index=e.index)
        tail = idx["close"][idx.index > a_date]
        plus = pd.concat([prox, tail]) if len(tail) else prox
        plus = plus[~plus.index.duplicated()].sort_index()
        out["000922_plus"] = plus
    except Exception as ex:      # 拼接失败不影响主流程
        print("[warn] 指数拼接失败:", ex)


STALE_DAYS = 10      # 数据超过这么多自然日未更新 → 警告


def load_all(force=False, max_age_min=180):
    """
    返回 {key: DataFrame(...), "_meta": {...}}

    "_meta" 记录每个序列的最后交易日与是否使用了过期缓存，
    供面板显示数据新鲜度 —— 避免网络故障时静默展示旧数据。
    """
    etf_adj = {}
    out = {}
    meta = {"stale": [], "last_date": {}, "source": {}}
    for key, (code, name, kind) in SYMBOLS.items():
        df = _cached(key, max_age_min, force)
        src = "cache"
        if df is None:
            try:
                df = (fetch_futures_kline(code) if kind == "futures"
                      else fetch_stock_kline(code))
                df = _save(key, df)
                src = "network"
            except Exception as e:
                # 网络失败时退回旧缓存（哪怕过期），保证面板还能跑。
                # 注意必须走 _norm，保持与正常路径一致的 DatetimeIndex，
                # 否则后续按日期对齐会静默失效。
                if os.path.exists(_cache_path(key)):
                    df = _norm(pd.read_csv(_cache_path(key), parse_dates=["date"]))
                    src = "stale-cache"
                    meta["stale"].append(key)
                    print(f"[warn] {key} 抓取失败({e})，使用旧缓存（最后日期 "
                          f"{df.index[-1].date()}）")
                else:
                    raise
        out[key] = df.copy()
        meta["source"][key] = src
        meta["last_date"][key] = df.index[-1]

    nav = load_nav()
    if "515180" in out:
        adj, nfix = adjust_for_dividend(out["515180"], nav)
        out["515180"] = adj
        out["_nav_fix_points"] = nfix
        meta["last_date"]["515180"] = adj.index[-1]
    _build_plus(out, etf_adj)

    # 新鲜度检查：主标的数据过旧要显著提示
    main_last = meta["last_date"].get("515180")
    if main_last is not None:
        lag = (pd.Timestamp.today().normalize() - main_last).days
        meta["lag_days"] = int(lag)
        meta["is_stale"] = lag > STALE_DAYS
    else:
        meta["lag_days"] = None
        meta["is_stale"] = True

    out["_meta"] = meta
    return out


# ══════════════════════════════════════════════════════════════════════════
# 第二部分：指标计算
# ══════════════════════════════════════════════════════════════════════════


# ---------------------------------------------------------------
# 基础指标
# ---------------------------------------------------------------
def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """
    标准 Wilder RSI（与通达信/同花顺/行情软件一致）。

    【修正记录 2026-12】
      原实现用 ewm(alpha=1/n, adjust=False) 直接从第 1 个数据点递推，
      而标准 Wilder RSI 必须先用【前 n 期的简单平均】初始化平滑均值，
      之后才进入递推（smoothed = (prev*(n-1) + cur) / n）。

      两者在序列开头差异很大，实测前 231 个交易日最大差达 32.98，
      并导致 RSI≤30 信号多报 3 次（2019-12-23 / 2020-01-06 / 2020-01-23）、
      漏报 1 次（2020-02-03）。约 200 个交易日后才收敛一致。

    前 n 期返回 NaN（不硬填 50），由调用方决定如何处理。
    """
    v = close.to_numpy(dtype=float)
    out = np.full(len(v), np.nan)
    if len(v) <= n:
        return pd.Series(out, index=close.index)

    gain = 0.0
    loss = 0.0
    # 第 n 期：用前 n 期涨跌幅的简单平均初始化
    for k in range(1, n + 1):
        ch = v[k] - v[k - 1]
        gain += max(ch, 0.0)
        loss += max(-ch, 0.0)
    gain /= n
    loss /= n
    out[n] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    # 之后 Wilder 平滑递推
    for k in range(n + 1, len(v)):
        ch = v[k] - v[k - 1]
        gain = (gain * (n - 1) + max(ch, 0.0)) / n
        loss = (loss * (n - 1) + max(-ch, 0.0)) / n
        out[k] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    return pd.Series(out, index=close.index)


def _as_dti(df: pd.DataFrame) -> pd.DataFrame:
    """确保索引为 DatetimeIndex（兼容传入带 date 列的 DataFrame）"""
    if isinstance(df.index, pd.DatetimeIndex):
        return df
    return df.set_index(pd.to_datetime(df["date"]))


def _weekly_bar(df: pd.DataFrame, col: str, how="last") -> pd.Series:
    """
    周线序列，索引 = 该周最后一个【已完成】交易日的周标签。

    实现：按 W-FRI 分组，索引用周五(周标签)而不是"该周实际最后一个交易日"。
    这样在日频对齐时，本周未完结的 bar 落在标签日(周五)，周内更早日期的
    ffill 会自然取到【上一周】的已完结 bar —— 避免周内交易日用到本周
    尚未发生的收盘价（那是未来函数）。
    """
    dti = _as_dti(df)
    g = dti[col].resample("W-FRI")
    vals = getattr(g, how)()
    lastdays = g.apply(lambda s: s.index[-1] if len(s) else pd.NaT)
    # 索引用周标签(周五)，但只有该周确实有数据时才保留
    out = pd.Series(vals.values, index=vals.index)
    out = out[lastdays.notna().values]
    return out.sort_index()


def weekly_close(df: pd.DataFrame, col="close") -> pd.Series:
    return _weekly_bar(df, col, "last")


def weekly_series(df: pd.DataFrame, col: str, n: int) -> pd.Series:
    """
    第 t 周（已完成）的 n 周均线，映射回每个交易日：
    在该周最后一个交易日收盘后才生效，次日交易可用。
    """
    wc = weekly_close(df, col)
    # 【窗口必须满】早期 version 用 min_periods=max(4, n*0.6)，导致"MA60"在第 36 周
    # 就开始输出，名称与实际不符（真正的 60 周要到 2021-02-12）。虽实测那段
    # 时间价格始终高出均线 7.95% 以上、未因此多出买点，但口径必须严格。
    ma = wc.rolling(n, min_periods=n).mean()
    # 索引是周标签(周五)。本周尚未走完时，日频日期 < 本周五标签，
    # ffill 会取到上一周的 MA —— 无未来函数。
    return ma.reindex(_as_dti(df).index).ffill()


def pct_rank(s: pd.Series, n: int, min_p: int) -> pd.Series:
    """滚动分位（0-100）。用于板块『阶段性高位』判断。"""
    return s.rolling(n, min_periods=min_p).apply(
        lambda a: (a[:-1] < a[-1]).mean() * 100 if len(a) > 5 else np.nan, raw=True)


# ---------------------------------------------------------------
# 指标总表
# ---------------------------------------------------------------
def build_features(etf: pd.DataFrame, idx: pd.DataFrame | None = None,
                   sect: dict | None = None) -> pd.DataFrame:
    """
    etf : 515180 日线，必须含 date/open/high/low/close/adj_close
    idx : 中证红利指数（可选，用于估值代理与长历史）
    sect: {"energy": df, "bank": df, "jm": df}
    """
    df = etf.copy()
    if not isinstance(df.index, pd.DatetimeIndex):
        df = df.set_index("date").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    px = df["adj_close"] if "adj_close" in df else df["close"]
    df["px"] = px

    # ---- 趋势 ----
    # 只计算年线 MA250：bias_year、regime、面板图表都用它。
    # 其余周期(20/60/90/120/200)当前无任何消费方，故不再计算。
    df["ma250"] = px.rolling(250, min_periods=250).mean()
    df["bias_year"] = (px / df["ma250"] - 1) * 100      # 年线偏离（百分点）
    # ── 卖1 的「状态」与「首日」分离 ──────────────────────────────────
    # 年线偏离是【状态】指标：一旦进入 10% 上方，可能连续 100+ 个交易日成立
    # （2021-02-09~07-26 连续 110 天）。若每天都报「卖点」，会把整个 2021 年
    # 77% 的交易日都刷成卖点，且用后续日去统计会把信号本身的收益稀释掉：
    #   上穿首日     35 天 → 后60日 -0.94%，20日内跌>3%概率 66%
    #   后续持续日  237 天 → 后60日 +3.59%，20日内跌>3%概率 60%
    #   （66%/60% 是【20日内】回撤概率；按 60 日算则分别是 31% / 24%）
    # 因此：卖点只在【首次上穿】当天成立；后续日子仅作为灰色「仍在偏离区」提示。
    _bs = pd.Series(round_cn(df["bias_year"].values), index=df.index) >= BIAS_SELL
    _bs = _bs.fillna(False).astype(bool)
    df["bias_sell_state"] = _bs
    df["bias_sell_new"] = _bs & (~_bs.shift(1, fill_value=False).astype(bool))

    # ---- 周线均线（复权）----
    # low/high 必须与 px 同口径（复权）。cum_div 是减法式复权的累计分红，
    # 缺失时【直接报错】而不是静默按 0 处理 —— 否则早期历史的最低价会少减
    # 最多 0.393 元，导致"盘中探破"判定系统性偏松。
    if "cum_div" not in df.columns:
        raise ValueError(
            "build_features 需要 cum_div 列（减法式复权累计分红）。"
            "请先经 data_loader.adjust_for_dividend 处理，不要直接传入未复权数据。")
    low_adj = df["low"] - df["cum_div"]
    df["low_adj"] = low_adj      # 盘中探破与面板展示用

    # 周线计算只需要复权收盘价一列（high/low 在周线口径里未使用）
    wdf = pd.DataFrame({"adjc": px})
    for n in (60, 90, 120):
        df[f"wma{n}"] = weekly_series(wdf, "adjc", n)
        df[f"w_below{n}"] = px < df[f"wma{n}"]
        # 盘中探破：当日最低价（复权）跌破周MA —— 收盘可能收回
        df[f"w_touch{n}"] = low_adj < df[f"wma{n}"]
    # 周线 MA20：判断是否在周级别上升趋势中
    df["wma20"] = weekly_series(wdf, "adjc", 20)   # 面板展示当前周线位置

    # ---- 动能 ----
    # 只保留三个周期：
    #   RSI6  ── 买点「短期急跌」的短线超卖 / 卖点「急涨共振」的短线超买
    #   RSI24 ── 买点「短期急跌」的中长线超卖 / 卖点「急涨共振」的中长线超买
    #   RSI14 ── 【不参与任何买卖判定】，仅用于面板展示与 CSV 导出
    #            （曾作为买点「日RSI≤30」使用，2026-12 起已由 RSI6+RSI24 双周期取代）
    # 已删除 RSI12：曾用于卖2，改用 RSI24 后无人使用。
    df["rsi6"] = rsi(px, 6)
    df["rsi14"] = rsi(px, 14)
    df["rsi24"] = rsi(px, 24)

    # 200 日自适应趋势带（KAMA 式效率比）—— 区分单边/震荡
    n = 200
    change = (px - px.shift(n)).abs()
    vol = px.diff().abs().rolling(n).sum()
    df["er"] = (change / vol.replace(0, np.nan)).fillna(0)          # 0~1，越大越单边

    # ── 震荡市识别用的 120 日效率比 ────────────────────────────────────
    # 行业标准阈值（ADX<20 / CHOP>61.8 / ER<0.30）在 515180 上不适配：
    #   ER 中位仅 0.05，若照搬 <0.30 会把 73% 的交易日都判成震荡。
    # 拉长到 120 日（半年尺度）后才有区分力：
    #   ER120 中位 2022=0.022、2026=0.026（震荡年） vs 2024=0.058、2025=0.070
    # 取 ER120 < 0.10 作为「震荡」判定（覆盖约 75% 的交易日）。
    df["er120"] = ((px - px.shift(120)).abs()
                   / px.diff().abs().rolling(120).sum().replace(0, np.nan)).fillna(0)

    # ── 压力带（震荡上沿卖点用）────────────────────────────────────────
    # 算法：历史分形高点(±5日) → 按价格聚类(2%容差, ≥2次触及) → 取「当前价上方
    # 最近的那个簇」的 [最低峰, 最高峰] 作为压力带。只用已确认的分形
    # (j+k <= t-1)，不含未来数据。
    _p = px.to_numpy(dtype=float)
    _h_adj = (df["high"] - df["cum_div"]).to_numpy(dtype=float)
    _blo, _bhi, _bn = _resistance_bands(_p, _h_adj)
    df["band_lo"], df["band_hi"], df["band_n"] = _blo, _bhi, _bn
    _inband = np.isfinite(_blo) & (_p >= _blo) & (_p <= _bhi)
    df["band_in"] = _inband
    # 事件定义与「震荡」口径对齐：震荡期且进入带内的【首日】。
    # 若不与震荡取交集，会出现「进带当天不在震荡→不报卖，之后转震荡却显示
    # 已提示卖点」的自相矛盾状态。
    _state = _inband & (df["er120"] < ER_RANGE).to_numpy()
    df["band_enter"] = _state & ~np.r_[False, _state[:-1]]

    # ---- 短期下跌确认（均线类买点专用）------------------------------------
    # 均线类信号原本是【状态】判定：只要价格在周MA下方就一直触发。
    # 但周MA是滞后指标——急跌后价格反弹一个月，仍可能在其下方，导致在上涨途中
    # 反复发出买点（2026年7月曾出现 18 个信号日，全是假信号）。
    # 加一道"正在下跌"的确认：价格同时低于 5 日与 10 日均价。
    #   回测：MA类买点触发天数 194→104，后60日 +7.11%→+8.18%，
    #         2026年7月信号 18天→0天；2024-09/2025-04/2026-06 等底部全部保留。
    _ma5 = px.rolling(5).mean()
    _ma10 = px.rolling(10).mean()
    df["dn_short"] = ((px < _ma5) & (px < _ma10)).fillna(False)

    # ---- ETF 自身 20 日动量（买点用：跌超 4% 视为超跌）----
    df["etf_mom20"] = px.pct_change(20) * 100
    df["etf_mom30"] = px.pct_change(30) * 100

    # ---- 市场状态（regime，全部用 t 日及之前信息）----
    # 年线斜率（60日变化，%）：仅用于 regime 描述，不单独成列持久化
    slope60 = df["ma250"].pct_change(60) * 100
    # 3 类：趋势上行 / 震荡 / 趋势下行
    # ---------------------------------------------------------------
    # 市场状态标签（仅用于「描述当前位置」，不用于预测未来）
    #
    # 【复核结论 · 2026-12】原规则存在严重缺陷，已修正：
    #   旧规则: 年线斜率60>+1% 且 偏离>0 → "单边上行"
    #     - 年线斜率在红利ETF这种慢牛上 70.5% 的时间 >1%，"单边上行"成了默认标签
    #     - 斜率<-1% 仅占 0.0% → "单边下行"从未触发（0天）
    #     - 平坦期频繁穿越阈值 → 65段状态，32% 只持续 1~2 天（噪音）
    #     - 它实际抓的是"涨多了/位置偏高"，不是"趋势正在走"
    #   实证: 被判"单边上行"时未来60日 +1.19%，其余 +8.04%（方向与标签含义相反）
    #
    # 更重要的事实（见 reports 复核章节）:
    #   用 7 个当期指标去预测"未来20/40/60/120日的趋势强度(效率比)"，
    #   相关系数全部在 ±0.22 以内 → 未来是单边还是震荡，本质【无法提前判断】。
    #   因此本标签降级为"描述性"，不参与买卖点判定。
    # ---------------------------------------------------------------
    def _regime(r):
        """
        描述性标签（不参与买卖点判定）。

        校准依据（2026-12 复核）：
          - ER 中位数仅 0.048，'趋势强度'在红利ETF上本就极低，不能照搬股票阈值
          - 年线斜率<0 仅占 2.2%，'下行'极难出现
        因此改用【位置 + 斜率方向】二维描述，阈值按实际分位定（ER 用 75 分位 0.084）。
        """
        sl = r["_slope60"]
        b = r["bias_year"]
        er_ = r["er"]
        if sl != sl or b != b:
            return "数据不足"
        if b >= 8:                      # 高于年线8%以上：偏热
            return "偏热区"
        if b <= -3:                     # 低于年线3%以下：偏冷
            return "偏冷区"
        if sl > 1.0 and er_ > 0.084:    # 有斜率 + 路径效率高
            return "上行推进"
        return "中性震荡"
    _rec = df.to_dict("records")
    _sv = slope60.tolist()
    for i, r in enumerate(_rec):
        r["_slope60"] = _sv[i]
    df["regime"] = [_regime(r) for r in _rec]

    # ---- 板块状态（只保留信号与面板实际用到的：250日分位 + 20日动量）----
    if sect:
        for name, sdf in sect.items():
            if sdf is None or len(sdf) < 100:
                continue
            s = sdf["close"]
            if not isinstance(s.index, pd.DatetimeIndex):
                s = pd.Series(s.values, index=pd.to_datetime(sdf["date"].values))
            s = s.dropna()
            s = s[~s.index.duplicated(keep="last")].sort_index()
            hi250 = pct_rank(s, 250, 120)
            mom20 = s.pct_change(20) * 100
            t = pd.DataFrame({"hi250": hi250, "mom20": mom20})
            t = t.reindex(df.index).ffill()
            df[f"{name}_hi250"] = t["hi250"].values
            df[f"{name}_mom20"] = t["mom20"].values

    return df


# ── 信号阈值（唯一来源，信号名称与判定都用它，避免写死后失配）────────────
# 买点（快跌）：双周期同时超卖，与卖2 的 80/65 对称
#   回测：21 次独立事件，60日上涨率 100%，后60日 +10.57%，
#   且 2020~2026 每一年都有触发（原 RSI14≤30 漏掉 2020 年）。
RSI6_BUY = 20.0
RSI24_BUY = 40.0
# 曾用「日RSI≥72」作为第 3 个卖点，2026-12 删除：
#   纳入卖2 的双周期体系后，它独有的 9 次事件质量明显偏弱（20日均回撤 -3.18%），
#   且与卖2 有 9/18 重合，保留只会增加噪声。此处常量仅供面板展示参考。
SECT_MOM = 3.0        # 板块 20 日动量阈值(%) —— 现仅用于「板块过热」提示
# 卖点（涨幅型）：短期快速拉升后止盈
#   【四舍五入比较】round(20日涨幅)≥10 或 round(30日涨幅)≥12
#   等价于 20日≥9.5% 或 30日≥11.5%。用取整是为了避免"差 0.4 个百分点就不触发"
#   （2026-07-30 实际最高 +9.52%，精确比较刚好够不着）。
#   回测：141天/24次，卖出后20日均最大回撤 -5.01%，62% 出现3%以上回撤
MOM20_SELL = 10.0
MOM30_SELL = 12.0

ETF_DROP = 5.0        # 买点（慢跌）：515180 自身 20 日跌幅阈值(%)
#   【四舍五入比较】round(跌幅)≥5 等价于跌幅≥4.5%，与卖点的取整口径对称。
#   回测：113天/40次，后60日 +6.24%，上涨率 92%（精确5.0%时是 98天/38次/+6.78%/95%）

# ══════════════════════════════════════════════════════════════════════════
# 两个卖点对应【两种不同的上涨形态】，用不同阈值，避免互相重复
# ══════════════════════════════════════════════════════════════════════════
#
# 卖1 ── 温和上涨、慢慢累积：偏离年线达到阈值即止盈
#   阈值经"四舍五入"后比较（偏离 9.5% 以上即算 10%）。
#   回测（2020-03起，20日维度）：35 次事件，卖出后 20 日均最大回撤 -4.16%，
#   其中 66% 出现 3% 以上的回撤（可低位接回）。
BIAS_SELL = 10.0

# 卖2 ── 短期快速拉升：RSI 双周期确认 + 偏离辅助
#   RSI6 抓短线、RSI24 抓中长线（两者相关性 0.796，周期差足够）。
#   【不要用 RSI12/RSI14 配对】：二者相关性 0.997，几乎是同一个指标。
#
#   偏离下限为什么是 8%：
#     卖1 实际等价于"偏离 ≥ 9.5%"，因此卖2 的偏离若设 9%/10%，触发日会被
#     卖1 完全覆盖（新增 0 天），两个信号彻底重复。
#     设 8% 时才真正独立：有 5 天是卖1 抓不到的。
#     回测：18 次事件，20日均最大回撤 -4.76%，78% 出现 3% 以上回撤
#     （优于卖1 的 66%，也优于"不限偏离"的 67%）。
#     注：6%/7% 与"不限偏离"完全等价 —— RSI 双周期成立时偏离最低就是 7.14%。
RSI6_SELL = 80.0      # 短线超买
RSI24_SELL = 65.0     # 中长线超买
BIAS_SELL_COMBO = 8.0 # 卖2 附加的年线偏离下限(%)

# 压力带提示（hint_range_band）—— 先判震荡，再在压力带内给提示
#   【纯提示】不计入卖点、不参与卖点优先、不会压掉买点。
#   ER120 < 0.10 判定为「震荡」。选 120 日而非行业常用的 14~20 日：
#   20 日效率比在顶部必然飙高（价格刚冲上去），无法识别"半年尺度的震荡"。
ER_RANGE = 0.10


def _resistance_bands(px, high_adj, W: int = 150, k: int = 5,
                      tol: float = 0.02, min_touch: int = 2,
                      width_max: float = 0.06):
    """
    压力带（震荡市上沿）：分形高点 → 价格聚类 → 取当前价上方最近的那个簇。

    参数
        W         回看窗口（交易日），150 ≈ 7 个月
        k         分形半径：j 处高点须为 j-k..j+k 的最高
        tol       聚类容差：簇内最高峰 ≤ 基准峰 ×(1+tol)
        min_touch 簇内至少几个峰（同价位被反复触及才算压力位）
        width_max 簇的 [最低,最高] 宽度上限

    返回 (lo, hi, cnt) 三个 numpy 数组，与 px 对齐；无压力带处为 NaN/0。
    仅使用 t 之前的数据（已确认分形 j+k <= t-1），无未来函数。
    """
    p = np.asarray(px, dtype=float)
    h = np.asarray(high_adj, dtype=float)
    n = len(p)
    lo = np.full(n, np.nan)
    hi = np.full(n, np.nan)
    cnt = np.zeros(n, dtype=int)
    for t in range(W, n):
        w0 = max(0, t - W)
        ph = [j for j in range(w0 + k, t - k)
              if h[j] == h[j - k:j + k + 1].max()]
        if len(ph) < min_touch:
            continue
        ph.sort(key=lambda j: h[j])
        used, bands = set(), []
        for a in range(len(ph)):
            if a in used:
                continue
            grp = [ph[a]]
            for c in range(a + 1, len(ph)):
                if c in used:
                    continue
                if h[ph[c]] <= h[ph[a]] * (1 + tol):
                    grp.append(ph[c])
                    used.add(c)
            used.add(a)
            if len(grp) >= min_touch:
                vs = [h[j] for j in grp]
                if max(vs) / min(vs) - 1 <= width_max:
                    bands.append((min(vs), max(vs), len(grp)))
        if not bands:
            continue
        # 优先取「收盘价真正落在其中的那条带」；否则取上方最近的那条。
        # （旧写法用 z[0] >= p*0.95 选下沿最低的一条，会在「价格已进入上面那条带」
        #   时仍选到下面那条已跌破的带 —— 2025-11-18 收盘 1.345 落在 1.344~1.352，
        #   旧代码却选了 1.312~1.332。）
        inside = [z for z in bands if z[0] <= p[t] <= z[1]]
        if inside:
            z = inside[0]
        else:
            above = [z for z in bands if z[0] > p[t]]
            if not above:
                continue
            z = min(above, key=lambda x: x[0])
        lo[t], hi[t], cnt[t] = z[0], z[1], z[2]
    return lo, hi, cnt


def _max_drawdown_fwd(px: pd.Series, h: int = 20) -> pd.Series:
    """
    t 日之后 h 个交易日内（t+1 .. t+h）的最低价相对 t 日收盘的跌幅（负值）。

    用于回答"在这个点卖出后，能不能用更低的价接回来"。
    只作事后统计，不参与任何信号判定，因此不含未来函数问题。
    """
    v = px.to_numpy(dtype=float)
    n = len(v)
    out = np.full(n, np.nan)
    for i in range(n - h):
        out[i] = v[i + 1:i + 1 + h].min() / v[i] - 1
    return pd.Series(out, index=px.index)


def round_cn(x):
    """四舍五入（round half up）。Python 内置 round 是银行家舍入，不符合中文习惯。"""
    return np.floor(np.asarray(x, dtype=float) + 0.5)


def enrich_flags(df: pd.DataFrame, cfg: dict | None = None) -> pd.DataFrame:
    """
    生成买卖点需要的派生字段。

    产出
        buy_lv     0/1/2/3   周线跌破周MA60/90/120 的档位（取最深）
        buy_rsi    0/1       日 RSI 低位
        sect_both_up   板块 20 日双涨（仅用于"板块过热"提示）
    """
    d = df.copy()

    # 周线破位分级（取最深的一档）
    lvl = np.where(d["w_below120"].fillna(False), 3,
                   np.where(d["w_below90"].fillna(False), 2,
                            np.where(d["w_below60"].fillna(False), 1, 0)))
    d["buy_lv"] = lvl.astype(int)

    # 板块同步（回测：双跌是有效买点，双涨是偏弱信号）
    if "coal_mom20" in d.columns and "bank_mom20" in d.columns:
        cd, bk = d["coal_mom20"], d["bank_mom20"]
        d["sect_both_up"] = ((cd > SECT_MOM) & (bk > SECT_MOM)).astype(int)
    else:
        d["sect_both_up"] = 0

    return d



# ══════════════════════════════════════════════════════════════════════════
# 第三部分：买卖点定义
# ══════════════════════════════════════════════════════════════════════════


# 回测区间（用于统计历史胜率）
BT_START = "2020-03-01"

# ---------------------------------------------------------------
# 信号定义表
# ---------------------------------------------------------------
# (id, 名称, 方向, 强度, 触发函数, 说明)
SIGNALS = [
    # ---------------- 买点 ----------------
    ("buy_wma60", "周线跌破周MA60（且短期在跌）", "buy", "弱",
     lambda r: (r["buy_lv"] == 1) and bool(r["dn_short"]),
     "收在60周均线下方<b>且</b>价格同时低于5日/10日均价（确保正在下跌而非反弹途中）"),
    ("buy_wma90", "周线跌破周MA90（且短期在跌）", "buy", "中",
     lambda r: (r["buy_lv"] == 2) and bool(r["dn_short"]),
     "跌破90周均线，中期超跌"),
    ("buy_wma120", "周线跌破周MA120（且短期在跌）", "buy", "中",
     lambda r: (r["buy_lv"] == 3) and bool(r["dn_short"]),
     "跌破120周均线（两年半线），历史级低位"),

    # ---- 盘中探破（当日最低价跌破周MA，但收盘收回）----
    # 用户要求：红利ETF周线破位机会稀少，盘中探破也算买点
    ("buy_wick60", "盘中探破周MA60（且短期在跌）", "buy", "弱",
     lambda r: bool(r["w_touch60"]) and not bool(r["w_below60"]) and bool(r["dn_short"]),
     "当日最低价跌破60周均线、收盘收回（下影线形态）"),
    ("buy_wick90", "盘中探破周MA90（且短期在跌）", "buy", "中",
     lambda r: bool(r["w_touch90"]) and not bool(r["w_below90"]) and bool(r["dn_short"]),
     "当日最低价跌破90周均线、收盘收回"),
    ("buy_wick120", "盘中探破周MA120（且短期在跌）", "buy", "中",
     lambda r: bool(r["w_touch120"]) and not bool(r["w_below120"]) and bool(r["dn_short"]),
     "当日最低价跌破120周均线、收盘收回"),
    ("buy_rsi_low",
     f"短期急跌：RSI6≤{RSI6_BUY:.0f} 且 RSI24≤{RSI24_BUY:.0f}",
     "buy", "中",
     lambda r: (r["rsi6"] <= RSI6_BUY) and (r["rsi24"] <= RSI24_BUY),
     "短期与中长周期同时超卖。对应『快速下跌』场景，与『ETF跌幅』的缓慢阴跌互补"
     "（卖点也用 RSI6+RSI24 双周期，形成对称结构）"),
    ("buy_etf_drop", f"515180 自身 20日跌幅 ≥ {ETF_DROP:.0f}%（四舍五入）", "buy", "弱",
     # 对【跌幅绝对值】取整后比较（等价于跌幅≥4.5%），与卖点的取整口径保持对称。
     # 注意不能写成 round_cn(mom20) <= -5：负数的 floor(x+0.5) 会往 0 舍，-4.5 会变成 -4。
     lambda r: (round_cn(-r["etf_mom20"]) >= ETF_DROP) and bool(r["dn_short"]),
     f"515180 复权价近 20 个交易日累计跌超 {ETF_DROP:.0f}%，<b>且</b>价格同时低于5日/10日均价"
     f"（确保正在下跌，不是反弹途中）。对应『缓慢阴跌』场景"
     f"（20日累计跌但最近几日跌幅不大）。"
     f"属 20 日滚动状态：只要前 20 天累计跌幅仍 >{ETF_DROP:.0f}%，条件会持续成立，"
     f"单日反弹不影响判定。（原「煤炭+银行双跌」已废弃：实测它并不比直接看 ETF "
     f"自身跌幅更早预警，且需要多依赖两个外部指数）"),

    # ---------------- 卖点 ----------------
    ("sell_bias_high", f"年线偏离首次 ≥ {BIAS_SELL:.0f}%（四舍五入）", "sell", "中",
     lambda r: bool(r["bias_sell_new"]),
     "温和上涨累积到足够涨幅，可开始分批止盈（锁定收益，不预测顶部）。"
     "<b>只在首次上穿当天报卖</b>；之后若仍在偏离区，仅显示灰色提示，不重复叫卖"
     "（回测：首日 35 次事件，后60日 -0.94%、<b>20日内</b>跌>3%概率 66%；"
     "若每天都算，会被后续上涨日稀释成 +3.01%）"),
    ("sell_mom",
     f"快速拉升止盈：20日涨幅≥{MOM20_SELL:.0f}% 或 30日涨幅≥{MOM30_SELL:.0f}%（四舍五入）",
     "sell", "中",
     lambda r: (round_cn(r["etf_mom20"]) >= MOM20_SELL)
               or (round_cn(r["etf_mom30"]) >= MOM30_SELL),
     "短期涨得太快/太多，落袋为安。涨幅按<b>四舍五入取整</b>后比较"
     "（即 20日≥9.5% 或 30日≥11.5% 即触发），属短线择时型卖点（60日维度趋于走平）"),
    ("sell_rsi_combo",
     f"短期快速拉升：RSI6≥{RSI6_SELL:.0f} 且 RSI24≥{RSI24_SELL:.0f} 且 偏离≥{BIAS_SELL_COMBO:.0f}%",
     "sell", "中",
     lambda r: (r["rsi6"] >= RSI6_SELL) and (r["rsi24"] >= RSI24_SELL)
               and (r["bias_year"] >= BIAS_SELL_COMBO),
     "短期与中长周期同时超买（RSI6 抓快涨、RSI24 抓趋势），且已积累一定偏离。"
     "对应『短期快速拉升』场景，与卖1的『温和累积』互补"),
]

DIR_CN = {"buy": "买点", "sell": "卖点"}

# ── 板块过热「提示」────────────────────────────────────────────────────
# 原为卖点，2026-12 复核后降级为纯提示：
#   双涨>3% 触发后 5/10/20 日均值 -0.65%/-1.06%/-1.06%（低于基准 +0.28%/+0.57%/+1.21%），
#   60 日回到 +0.72%，无卖出价值；且一年触发 49 次、常连续几十天，无可执行性。
#   （加阈值到 15% 才有 -2.84% 的效果，但 7 年只触发 3 次，不实用。）
# 结论：保留观察价值（"别追高"），不计入买卖点。
HINTS = [
    ("hint_sect_up", "煤炭+银行 20日双涨（板块过热提示）", "hint", "—",
     lambda r: r["sect_both_up"] == 1,
     "两权重板块同步冲高，短线偏弱（20日-1.06%），提示别追高，非卖出信号"),
    ("hint_range_band",
     f"震荡上沿：进入压力带（ER120<{ER_RANGE:.2f}）",
     "hint", "—",
     lambda r: bool(r["band_enter"]) and (r["er120"] < ER_RANGE),
     "**纯提示，不参与买卖判定**（不会压掉买点，也不计入卖点）。"
     "先判震荡（120日效率比 <0.10），再找压力带：历史分形高点聚类成区间，"
     "价格进入该区间的首日给出提示。区间由多个高点构成而非一条线。"
     "统计：117 次事件，之后 20 日均最大回撤 -3.27%（震荡期基准 -2.70%），"
     "其中 47% 出现 3% 以上回撤（基准 34.7%）。"
     "注意：只在震荡期提示；趋势期价格不断创新高，不会进入旧压力带。"),
]
SAMPLE_MIN = 10          # 独立事件数低于此值 → 标注"样本少"（按事件数而非天数）
STR_W = {"弱": 1, "中": 2, "强": 3}


# ── 触发时补充「实际数值」，让用户能直接核对口径 ─────────────────────
# key = 信号 id，value = fn(最后一行) -> HTML 片段
DETAIL_FN = {
    "buy_etf_drop": lambda r: (
        (f'当前实际：515180 近 20 日 <b>{r["etf_mom20"]:+.2f}%</b>→跌幅取整 '
         f'<b>{int(round_cn(-r["etf_mom20"])):.0f}%</b>（需 ≥{ETF_DROP:.0f}%，且短期在跌）')
        if r["etf_mom20"] < 0 else
        f'当前实际：515180 近 20 日 <b>{r["etf_mom20"]:+.2f}%</b>，为上涨，不构成超跌'),
    "hint_sect_up": lambda r: (
        f'当前实际：煤炭 20日 <b>{r["coal_mom20"]:+.2f}%</b>　'
        f'银行 20日 <b>{r["bank_mom20"]:+.2f}%</b>'),
    "buy_rsi_low": lambda r: (
        f'当前实际：RSI6 = <b>{r["rsi6"]:.1f}</b>　RSI24 = <b>{r["rsi24"]:.1f}</b>'
        f'（需 ≤{RSI6_BUY:.0f} / ≤{RSI24_BUY:.0f}）'),
    "sell_mom": lambda r: (
        f'当前实际：20日 <b>{r["etf_mom20"]:+.2f}%</b>→取整 '
        f'<b>{int(round_cn(r["etf_mom20"])):+d}%</b>（需≥{MOM20_SELL:.0f}%）　'
        f'30日 <b>{r["etf_mom30"]:+.2f}%</b>→取整 '
        f'<b>{int(round_cn(r["etf_mom30"])):+d}%</b>（需≥{MOM30_SELL:.0f}%）'),
    "sell_bias_high": lambda r: (
        f'当前实际：年线偏离 <b>{r["bias_year"]:+.2f}%</b>→取整 '
        f'<b>{int(round_cn(r["bias_year"])):+d}%</b>（需≥{BIAS_SELL:.0f}%）'
        f'　本次为首次上穿'),
    "sell_rsi_combo": lambda r: (
        f'当前实际：RSI6 = <b>{r["rsi6"]:.1f}</b>　RSI24 = <b>{r["rsi24"]:.1f}</b>　'
        f'年线偏离 <b>{r["bias_year"]:+.2f}%</b>（三条同时满足才触发）'),
    "hint_range_band": lambda r: (
        f'当前实际：ER120 = <b>{r["er120"]:.3f}</b>（<{ER_RANGE:.2f} 为震荡）　'
        f'压力带 <b>{r["band_lo"]:.3f} ~ {r["band_hi"]:.3f}</b>'
        + (f'（{int(r["band_n"])} 次触及）' if r.get("band_n") else "")
        + f'　现价 <b>{r["px"]:.3f}</b>'),
}


def _detail(sid, row):
    fn = DETAIL_FN.get(sid)
    if fn is None:
        return ""
    try:
        return fn(row)
    except Exception:
        return ""


def evaluate(df: pd.DataFrame, bt_start: str = BT_START):
    """
    返回 (今日买卖点, 各信号历史统计表, 今日提示)

    今日买卖点: [{id,name,dir,strength,desc,hist60,hist_win,hist_n}]
    历史统计表: DataFrame(信号,方向,强度,样本数,独立次数,后续20/60/120日收益,60日胜率)
    今日提示  : 同上结构，但 dir="hint"，不计入买卖判定
    """
    px = df["px"]
    last = df.iloc[-1]

    # 严格校验：缺列时立刻报错，避免"静默无信号"的假象
    required = {"buy_lv","rsi6","rsi14","rsi24","bias_year",
                "w_below60","w_below90","w_below120",
                "w_touch60","w_touch90","w_touch120",
                "sect_both_up","etf_mom20","etf_mom30","dn_short",
                "bias_sell_state","bias_sell_new","px",
                "band_enter","band_lo","band_hi","er120"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"signals.evaluate 缺少必要列: {sorted(missing)}")
    fwd = {n: (px.shift(-n) / px - 1) for n in (20, 60, 120)}
    # 卖出后 20 日内的最大回撤：卖出后最低点相对卖出价的跌幅。
    # 这是判断"止盈后能否低位接回"的关键指标，比"60日均值"更贴合实际用法。
    # 纯统计用途，不参与信号判定。
    dd20 = _max_drawdown_fwd(px, 20)

    rows, today = [], []
    for sid, name, d, strength, fn, desc in SIGNALS:
        m = fn(last)
        try:
            m = bool(m)
        except Exception:
            m = False

        # 历史统计
        mask = df.apply(fn, axis=1).fillna(False).astype(bool)
        n = int(mask.sum())
        # 独立事件数：连续触发算 1 次。
        # 注意必须把 dtype 显式转回 bool —— shift+fillna 会让 Series 变成 object，
        # 此时 ~ 与 & 是按位运算而非逻辑运算，会得到错误结果（曾导致事件数虚高）。
        prev = mask.shift(1, fill_value=False).astype(bool)
        ev = int((mask & ~prev).sum())
        rec = {"id": sid, "信号": name, "方向": DIR_CN[d], "强度": strength,
               "样本数": n, "独立次数": ev}
        for k, nn in zip(("20", "60", "120"), (20, 60, 120)):
            r = fwd[nn][mask].dropna()
            rec[f"后续{k}日%"] = round(r.mean() * 100, 2) if len(r) else np.nan
        r60 = fwd[60][mask].dropna()
        rec["60日胜率%"] = round((r60 > 0).mean() * 100, 1) if len(r60) else np.nan
        rd = dd20[mask].dropna()
        rec["20日均回撤%"] = round(rd.mean() * 100, 2) if len(rd) else np.nan
        rec["20日跌超3%概率"] = round(float((rd <= -0.03).mean() * 100), 1) if len(rd) else np.nan
        rows.append(rec)

        if m:
            # 样本量提示动态生成，避免描述里写死的数字随数据更新而过期
            sparse_note = ""
            if ev < SAMPLE_MIN:
                sparse_note = f"（⚠历史仅 {ev} 次独立事件，样本很少）"
            today.append({
                "id": sid, "name": name, "dir": d, "strength": strength,
                "desc": desc + sparse_note,
                "hist60": rec["后续60日%"], "hist_win": rec["60日胜率%"],
                "hist_n": n, "hist_ev": ev,
                "detail": _detail(sid, last),
            })

    # ── 提示（不参与买卖判定）──
    hints = []
    for sid, name, d, strength, fn, desc in HINTS:
        try:
            if not bool(fn(last)):
                continue
        except Exception:
            continue
        mask = df.apply(fn, axis=1).fillna(False).astype(bool)
        prev = mask.shift(1, fill_value=False).astype(bool)
        ev = int((mask & ~prev).sum())
        r20 = fwd[20][mask].dropna()
        r60 = fwd[60][mask].dropna()
        hints.append({
            "id": sid, "name": name, "dir": "hint", "desc": desc,
            "hist20": round(r20.mean() * 100, 2) if len(r20) else np.nan,
            "hist60": round(r60.mean() * 100, 2) if len(r60) else np.nan,
            "hist_ev": ev,
            "detail": _detail(sid, last),
        })

    order = {"buy": 0, "sell": 1}
    for x in today:
        x["sparse"] = x["hist_ev"] < SAMPLE_MIN
    today.sort(key=lambda x: (order[x["dir"]], -STR_W[x["strength"]]))

    # ── 卖点优先 ──────────────────────────────────────────────────────
    # 若今日有卖点成立，则不再给出买点。
    # 理由：卖出后本来就是等待更低的位置再买；同一天既说买又说卖，无法执行。
    # 被压制的买点记在 suppressed 里，面板上注明"因卖点优先未显示"，不静默丢弃。
    sells_hit = [x for x in today if x["dir"] == "sell"]
    suppressed = []
    if sells_hit:
        suppressed = [x for x in today if x["dir"] == "buy"]
        today = [x for x in today if x["dir"] == "sell"]

    # ── 仍在偏离区（灰色提示，非卖点）────────────────────────────────
    # 卖1 只在首次上穿当天报卖。之后若仍处于偏离区，用灰色文字说明状态，
    # 避免"某天没看到报卖"被误解成信号消失。
    ongoing = []
    try:
        if bool(last.get("bias_sell_state")) and not bool(last.get("bias_sell_new")):
            # 连续处于偏离区的交易日数。
            # 用 groupby(分段键).cumsum()：每个 True 累加 1，组内末值即连续长度。
            # 【不能用 cumcount()】：组首是上一次的 False 日，cumcount 已等于长度，
            # 再加 1 会多算一天（曾把 56 天算成 57 天）。
            _s = df["bias_sell_state"].astype(bool)
            n_days = int(_s.groupby((~_s).cumsum()).cumsum().iloc[-1])
            ongoing.append({
                "id": "bias_ongoing",
                "bias": float(last["bias_year"]),
                "days": n_days,
            })
    except Exception:
        pass
    # ── 仍在压力带内（灰色状态提示，非买卖点）──────────────────────────
    # 压力带提示只在【首次进入】当天出现。之后若仍在带内，用灰色文字说明，
    # 避免"某天没看到提示"被误解成信号消失。
    try:
        if (bool(last.get("band_in")) and not bool(last.get("band_enter"))
                and float(last.get("er120", 1.0)) < ER_RANGE):
            _b = df["band_in"].astype(bool) & (df["er120"] < ER_RANGE)
            n_days = int(_b.groupby((~_b).cumsum()).cumsum().iloc[-1])
            ongoing.append({
                "id": "band_ongoing",
                "lo": float(last["band_lo"]), "hi": float(last["band_hi"]),
                "n": int(last.get("band_n", 0) or 0), "days": n_days,
            })
    except Exception:
        pass
    return today, pd.DataFrame(rows), hints, suppressed, ongoing


def overall(today) -> dict:
    """汇总：今日最强的买点 / 卖点，以及是否冲突"""
    buys = [x for x in today if x["dir"] == "buy"]
    sells = [x for x in today if x["dir"] == "sell"]
    bw = max((STR_W[x["strength"]] for x in buys), default=0)
    sw = max((STR_W[x["strength"]] for x in sells), default=0)
    if bw and sw:
        state = "买点与卖点同时触发"
    elif bw:
        state = "有买点"
    elif sw:
        state = "有卖点"
    else:
        state = "无信号"
    return {"buy": buys, "sell": sells, "buy_w": bw, "sell_w": sw, "state": state}



# ══════════════════════════════════════════════════════════════════════════
# 第四部分：估值背景
# ══════════════════════════════════════════════════════════════════════════


CSV = os.path.join(DATA_DIR, "valuation_monthly.csv")

# 阈值（由回测校准）
PE_CHEAP = 8.5      # 低于此：便宜区
PE_RICH = 9.5       # 高于此：偏贵区


def load():
    if not os.path.exists(CSV):
        return None
    df = pd.read_csv(CSV, parse_dates=["date"]).set_index("date").sort_index()
    return df


def latest(df=None):
    df = df if df is not None else load()
    if df is None or df.empty:
        return None
    v = df.dropna(subset=["pe"])
    if v.empty:
        return None
    r = v.iloc[-1]
    pe = float(r["pe"])
    if pe < PE_CHEAP:
        zone, side, note = "便宜区", "buy", (
            f"PE {pe:.2f} < {PE_CHEAP}，历史上该区间未来12月 +14.5%、胜率78%")
    elif pe >= PE_RICH:
        zone, side, note = "偏贵区", "sell", (
            f"PE {pe:.2f} ≥ {PE_RICH}，历史上该区间未来12月 -6.9%、胜率34%")
    else:
        zone, side, note = "中性区", None, (
            f"PE {pe:.2f} 处在 {PE_CHEAP}~{PE_RICH} 之间，估值不构成方向性理由")
    hist = v["pe"]
    return {
        "date": v.index[-1].strftime("%Y-%m"),
        "pe": round(pe, 2),
        "pe_hist_pct": round(float((hist < pe).mean() * 100), 1),
        "pe_min": round(float(hist.min()), 2),
        "pe_median": round(float(hist.median()), 2),
        "pe_max": round(float(hist.max()), 2),
        "spread": round(float(r["spread"]), 2),
        "bond10": round(float(r["bond10"]), 2),
        "ey": round(float(r["ey"]), 2),
        "crowd": round(float(r["crowd"]), 2),
        "zone": zone, "side": side, "note": note,
        "n_months": int(len(hist)),
    }


def summary_table():
    """给面板用的分档统计表"""
    df = load()
    if df is None:
        return pd.DataFrame()
    v = df.dropna(subset=["pe"]).copy()
    c = v["close"]
    f12 = (c.shift(-12) / c - 1) * 100
    rows = []
    bands = [
        ("PE < 8.5（便宜）", v["pe"] < 8.5),
        ("8.5 ≤ PE < 9.5（中性）", (v["pe"] >= 8.5) & (v["pe"] < 9.5)),
        ("PE ≥ 9.5（偏贵）", v["pe"] >= 9.5),
        ("PE ≥ 10.5（很贵）", v["pe"] >= 10.5),
    ]
    for name, m in bands:
        r = f12[m].dropna()
        rows.append({
            "PE 区间": name, "月份数": int(m.sum()),
            "未来12月%": round(r.mean(), 2) if len(r) else np.nan,
            "12月胜率%": round((r > 0).mean() * 100, 0) if len(r) else np.nan,
        })
    base = f12.dropna()
    rows.append({"PE 区间": f"（同期基准）", "月份数": int(len(base)),
                 "未来12月%": round(base.mean(), 2),
                 "12月胜率%": round((base > 0).mean() * 100, 0)})
    return pd.DataFrame(rows)


# ══════════════════════════════════════════════════════════════════════════
# 第五部分：面板渲染与服务
# ══════════════════════════════════════════════════════════════════════════


# 单文件版：所有模块已合并，这里不再需要 import
OUT = OUT_DIR


# ===============================================================
# 1. 数据
# ===============================================================
def build(force=False):
    d = load_all(force=force)
    f = build_features(d["515180"],
                       idx=d.get("000001"),
                       sect={"coal": d.get("399998"), "bank": d.get("399986"),
                             "energy": d.get("000928")})
    e = enrich_flags(f)
    e.attrs["_meta"] = d.get("_meta", {})
    return d, e


# ===============================================================
# 2. 快照
# ===============================================================
def snapshot(e: pd.DataFrame):
    r = e.iloc[-1]
    def g(k, nd=None):
        v = r.get(k)
        try:
            fv = float(v)
            return None if fv != fv else (round(fv, nd) if nd is not None else fv)
        except (TypeError, ValueError):
            return None
    meta = e.attrs.get("_meta") or {}
    return {
        "asof": e.index[-1].strftime("%Y-%m-%d"),
        "lag_days": meta.get("lag_days"),
        "is_stale": meta.get("is_stale", False),
        "stale_keys": meta.get("stale", []),
        "px": g("close", 4), "adj_px": g("px", 4),
        "rsi": g("rsi14", 1),
        "rsi6": g("rsi6", 1), "rsi24": g("rsi24", 1),
        "bias": g("bias_year", 1),
        "ma250": g("ma250", 4),
        "wma60": g("wma60", 4) or "—",
        "wma90": g("wma90", 4) or "—",
        "wma120": g("wma120", 4) or "—",
        "wma60_ok": bool(pd.notna(r.get("wma60"))),
        "wma90_ok": bool(pd.notna(r.get("wma90"))),
        "wma120_ok": bool(pd.notna(r.get("wma120"))),
        "low_adj": round(float(r["low_adj"]), 4),
        "touch60": bool(r.get("w_touch60")), "touch90": bool(r.get("w_touch90")),
        "touch120": bool(r.get("w_touch120")),
        "wma20": g("wma20", 4),
        "coal_hi": g("coal_hi250", 0), "bank_hi": g("bank_hi250", 0),
        "coal_mom": g("coal_mom20", 1), "bank_mom": g("bank_mom20", 1),
        "regime": r.get("regime", "—"),
        "er": g("er", 2),
    }


# ===============================================================
# 3. 图表
# ===============================================================
def _poly(series, w, h, lo, hi, t0, t1, color, width=1.6, fill=None):
    if len(series) < 2 or hi <= lo:
        return ""
    span = (t1 - t0) or 1
    pts = []
    for dt, v in series.items():
        if v != v:
            continue
        x = (dt - t0) / span * w
        y = h - (v - lo) / (hi - lo) * h
        pts.append(f"{x:.1f},{y:.1f}")
    if not pts:
        return ""
    poly = " ".join(pts)
    s = f'<polyline points="{poly}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round"/>'
    if fill:
        s += f'<polygon points="0,{h} {poly} {w},{h}" fill="{fill}" opacity="0.5"/>'
    return s


def svg_price(e: pd.DataFrame, W=1100, H=360):
    sub = e.loc["2022-01-01":]
    t0, t1 = sub.index[0], sub.index[-1]
    cols = ["px", "wma60", "wma120", "ma250"]
    hi = float(np.nanmax(sub[cols].values)) * 1.02
    lo = float(np.nanmin(sub[cols].values)) * 0.98
    s = [f'<svg viewBox="0 0 {W} {H}" class="chart">']
    for k in range(5):
        y = H * k / 4
        s.append(f'<line x1="0" y1="{y:.0f}" x2="{W}" y2="{y:.0f}" stroke="#eef1f5"/>')
    for sid, name, d, strength, fn, desc in SIGNALS:
        if d != "buy":
            continue
        m = sub.apply(fn, axis=1).fillna(False).astype(bool)
        m = m & ~m.shift(1).fillna(False).astype(bool)
        for dt in sub.index[m]:
            x = (dt - t0) / (t1 - t0) * W
            y = H - (sub.loc[dt, "px"] - lo) / (hi - lo) * H
            s.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.8" fill="#e53935" opacity="0.7"/>')
    s.append(_poly(sub["ma250"], W, H, lo, hi, t0, t1, "#9aa5b1", 1.2))
    s.append(_poly(sub["wma120"], W, H, lo, hi, t0, t1, "#7e57c2", 1.2))
    s.append(_poly(sub["wma60"], W, H, lo, hi, t0, t1, "#42a5f5", 1.2))
    s.append(_poly(sub["px"], W, H, lo, hi, t0, t1, "#1a1a1a", 1.8, "#e8f0fe"))
    s.append(f'<text x="8" y="16" font-size="12" fill="#666">复权价 {lo:.3f}–{hi:.3f}　'
             f'红点=买点触发　灰=年线　紫=周MA120　蓝=周MA60</text>')
    s.append("</svg>")
    return "".join(s)


# ===============================================================
# 4. HTML
# ===============================================================
CSS = """
*{box-sizing:border-box}
body{margin:0;font:14px/1.6 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
     background:#f5f7fa;color:#1a1a1a}
.wrap{max-width:1180px;margin:0 auto;padding:22px}
h1{font-size:22px;margin:0 0 4px}
h2{font-size:16px;margin:26px 0 10px;padding-left:9px;border-left:4px solid #1e88e5}
.sub{color:#78909c;font-size:12px;margin-bottom:16px}
.card{background:#fff;border-radius:10px;padding:16px 18px;margin-bottom:14px;
      box-shadow:0 1px 3px rgba(0,0,0,.07)}
.hero{display:flex;gap:14px;flex-wrap:wrap;margin-bottom:14px}
.stat{flex:1 1 128px;background:#fff;border-radius:10px;padding:12px 14px;
      box-shadow:0 1px 3px rgba(0,0,0,.07)}
.stat .k{font-size:12px;color:#78909c}
.stat .v{font-size:19px;font-weight:600;margin-top:2px}
.buy{color:#e53935}.sell{color:#2e7d32}.neu{color:#455a64}
.sig{border-left:4px solid #ccc;padding:10px 13px;margin:8px 0;background:#fafbfc;
     border-radius:0 6px 6px 0}
.sig.b{border-color:#e53935;background:#fdf4f4}
.sig.s{border-color:#2e7d32;background:#f3f8f3}
.sig .t{font-weight:600;font-size:14.5px}
.sig .d{font-size:12.5px;color:#607d8b}
.sig .h{font-size:12px;color:#455a64;margin-top:5px;background:#fff;
        display:inline-block;padding:2px 9px;border-radius:10px;border:1px solid #e0e6ec}
.none{background:#f7f9fb;border-left:4px solid #b0bec5;padding:11px 13px;
      border-radius:0 6px 6px 0;color:#546e7a}
.badge{display:inline-block;font-size:11px;padding:1px 7px;border-radius:9px;
       margin-left:7px;vertical-align:2px}
.b1{background:#eceff1;color:#546e7a}
.b2{background:#fff3e0;color:#e65100}
.b3{background:#ffebee;color:#c62828}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{padding:7px 9px;text-align:right;border-bottom:1px solid #eceff1}
th:first-child,td:first-child{text-align:left}
th{background:#f7f9fb;color:#546e7a;font-weight:600}
tr.buyrow td:first-child{color:#c62828}
tr.sellrow td:first-child{color:#2e7d32}
.good{color:#2e7d32;font-weight:600}
.bad{color:#c62828;font-weight:600}
.chart{width:100%;height:auto;display:block}
.legend{font-size:12px;color:#78909c;margin-top:6px}
code{background:#eceff1;padding:1px 5px;border-radius:3px;font-size:12px}
.note{font-size:12px;color:#78868f;margin-top:8px;line-height:1.7}
footer{color:#90a4ae;font-size:11.5px;text-align:center;padding:18px 0}
"""


def _fmt(v, unit="%"):
    if v is None or (isinstance(v, float) and v != v):
        return "—"
    return f"{v:+.2f}%" if unit == "%" else f"{v}"


def _dd(v):
    """回撤显示：越负越好（卖出后能接回更低）"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"{v:+.2f}%"


def _pct(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"{v:.0f}%"


def _sig_card(x):
    cls = "b" if x["dir"] == "buy" else "s"
    arrow = "▲" if x["dir"] == "buy" else "▼"
    color = "buy" if x["dir"] == "buy" else "sell"
    lvl = {"弱": 1, "中": 2, "强": 3}[x["strength"]]
    badge = f'<span class="badge b{lvl}">{x["strength"]}信号</span>'
    h = (f'历史参考：独立触发过 {x["hist_ev"]} 次，'
         f'后续60日均值 <b>{_fmt(x["hist60"])}</b>，胜率 <b>{x["hist_win"]:.0f}%</b>')
    if x.get("sparse"):
        h += '　<b style="color:#c62828">⚠ 样本少，仅供参考</b>'
    det = x.get("detail") or ""
    det_html = (f'<div class="det" style="margin-top:6px;padding:6px 9px;background:#fff8e1;'
                f'border-left:3px solid #f9a825;border-radius:0 4px 4px 0;'
                f'font-size:12.5px;color:#5d4037">{det}</div>') if det else ""
    return (f'<div class="sig {cls}"><div class="t {color}">{arrow} {DIR_CN[x["dir"]]}：'
            f'{x["name"]}{badge}</div>'
            f'<div class="d">{x["desc"]}</div>'
            f'{det_html}'
            f'<div class="h">{h}</div></div>')


def _stale_banner(snap):
    """数据新鲜度提示：用旧数据时必须显著告警，不能静默"""
    if not snap.get("is_stale"):
        return ""
    lag = snap.get("lag_days")
    keys = "、".join(snap.get("stale_keys") or [])
    extra = f"（连接失败改用缓存：{keys}）" if keys else ""
    return (f'<div style="background:#fff3e0;border-left:4px solid #fb8c00;padding:10px 13px;'
            f'border-radius:0 6px 6px 0;margin-bottom:14px;font-size:13px">'
            f'⚠ <b>数据可能不是最新的</b>：最后交易日 {snap["asof"]}，'
            f'距今天 {lag} 天。{extra} 请检查网络后重跑 <code>python3 dividend_515180.py --force</code></div>')


def _val_block(val, valtab):
    """估值卡片：PE / 利差 / 拥挤度 + 分档统计"""
    if not val:
        return ""
    zone = val["zone"]
    cls = {"便宜区": "buy", "偏贵区": "sell"}.get(zone, "neu")
    rows = ""
    if valtab is not None and len(valtab):
        rows = "<table style='margin-top:10px'><thead><tr>" + \
               "".join(f"<th>{c}</th>" for c in valtab.columns) + "</tr></thead><tbody>"
        for _, r in valtab.iterrows():
            hl = " class='hl'" if zone in str(r["PE 区间"]) else ""
            rows += f"<tr{hl}>" + "".join(
                f"<td>{('' if pd.isna(v) else v)}</td>" for v in r.values) + "</tr>"
        rows += "</tbody></table>"
    return f"""
<h2>估值背景（月频 · 中证红利 PE）</h2>
<div class="card">
  <div style="display:flex;gap:22px;flex-wrap:wrap;align-items:baseline">
    <div><span style="font-size:12px;color:#78909c">PE(TTM)</span>
      <div style="font-size:22px;font-weight:600" class="{cls}">{val["pe"]}</div>
      <div style="font-size:11px;color:#90a4ae">{val["date"]}　历史分位 {val["pe_hist_pct"]}%</div></div>
    <div><span style="font-size:12px;color:#78909c">盈利收益率利差</span>
      <div style="font-size:17px;font-weight:600">{val["spread"]}%</div>
      <div style="font-size:11px;color:#90a4ae">1/PE {val["ey"]}% − 10Y国债 {val["bond10"]}%</div></div>
    <div><span style="font-size:12px;color:#78909c">成交额占全指</span>
      <div style="font-size:17px;font-weight:600">{val["crowd"]}%</div>
      <div style="font-size:11px;color:#90a4ae">拥挤度（回测不稳定，仅参考）</div></div>
    <div style="flex:1;min-width:240px"><span style="font-size:12px;color:#78909c">判定</span>
      <div style="font-size:15px;font-weight:600" class="{cls}">{zone}</div>
      <div style="font-size:12px;color:#607d8b">{val["note"]}</div></div>
  </div>
  {rows}
  <div class="note">统计区间 {val["n_months"]} 个月（2011-07 起，中证红利 PE 数据的起点）。
  中证红利 PE 历史区间 {val["pe_min"]}~{val["pe_max"]}，中位 {val["pe_median"]}。</div>
</div>"""


def _ongoing_block(ongoing):
    """灰色状态提示：仍在偏离区 / 仍在压力带内（明确不是卖点）"""
    if not ongoing:
        return ""
    parts = []
    for o in ongoing:
        if o.get("id") == "band_ongoing":
            parts.append(
                f'<div style="margin-top:8px;padding:9px 12px;background:#f4f5f6;'
                f'border-left:3px solid #b0bec5;border-radius:0 4px 4px 0;'
                f'font-size:12.5px;color:#78909c">'
                f'<b>仍在压力带内</b>：当下价格位于压力带 '
                f'<b>{o["lo"]:.3f} ~ {o["hi"]:.3f}</b>（{o["n"]} 次触及）内，已连续 '
                f'<b>{o["days"]}</b> 个交易日。进入压力带当天已给出提示，'
                f'今日<b>不重复提示</b>——这里仅陈述状态。</div>')
        else:
            parts.append(
                f'<div style="margin-top:8px;padding:9px 12px;background:#f4f5f6;'
                f'border-left:3px solid #b0bec5;border-radius:0 4px 4px 0;'
                f'font-size:12.5px;color:#78909c">'
                f'<b>仍在偏离区</b>：年线偏离 <b>{o["bias"]:+.2f}%</b>，已连续 '
                f'<b>{o["days"]}</b> 个交易日处于 {BIAS_SELL:.0f}% 上方。'
                f'卖点只在首次上穿当天计入，今日<b>不重复报卖</b>——'
                f'此前已提示的那次卖点仍有效。这里仅陈述状态。</div>')
    return "".join(parts)


def _sup_block(suppressed):
    """卖点优先：当天被压制未显示的买点，明确告知而不是静默丢弃"""
    if not suppressed:
        return ""
    names = "、".join(x["name"] for x in suppressed)
    return (f'<div style="margin-top:8px;padding:9px 12px;background:#f3f6f8;'
            f'border-left:3px solid #90a4ae;border-radius:0 4px 4px 0;font-size:12.5px;color:#546e7a">'
            f'<b>卖点优先</b>：今日另有 {len(suppressed)} 个买点条件成立（{names}），'
            f'因卖出优先原则未予显示。卖出后等待更低位置再考虑买入。</div>')


def _hint_block(hints):
    """板块过热等提示：单独展示，不计入买卖点"""
    if not hints:
        return ""
    items = ""
    for h in hints:
        items += (
            f'<div class="sig h" style="border-color:#b0bec5;background:#f7f9fb">'
            f'<div class="t neu" style="font-weight:600">ℹ {h["name"]}</div>'
            f'<div class="d">{h["desc"]}</div>'
            + (f'<div style="margin-top:6px;padding:6px 9px;background:#fff8e1;'
               f'border-left:3px solid #f9a825;border-radius:0 4px 4px 0;'
               f'font-size:12.5px;color:#5d4037">{h["detail"]}</div>'
               if h.get("detail") else "")
            + f'<div class="h" style="font-size:12px;color:#546e7a">历史：触发 {h["hist_ev"]} 次，'
            f'后续20日均值 <b>{h["hist20"]:+.2f}%</b>，60日均值 <b>{h["hist60"]:+.2f}%</b></div>'
            f'</div>')
    return (f'<div style="font-size:12.5px;color:#78909c;margin:14px 0 4px">'
            f'— 提示（不计入买卖点）—</div>{items}')


def render(snap, today, stats, e, val=None, valtab=None, hints=None,
           suppressed=None, ongoing=None):
    buys = [x for x in today if x["dir"] == "buy"]
    sells = [x for x in today if x["dir"] == "sell"]

    def block(items, side):
        if not items:
            label = "买点" if side == "buy" else "卖点"
            return f'<div class="none">今日<b>无{label}</b>触发</div>'
        return "".join(_sig_card(x) for x in items)

    st = overall(today)

    # 样本提醒：按实际独立事件数动态生成，避免写死后与代码脱节
    try:
        _few = stats[stats["独立次数"] < SAMPLE_MIN] if len(stats) else None
        if _few is not None and len(_few):
            _items = "、".join(
                f'{str(r["信号"]).split("（")[0].split("：")[0]} 仅 {int(r["独立次数"])} 次'
                for _, r in _few.iterrows())
            few_note = f'<b>样本提醒</b>：{_items}，样本很少，胜率 100% 不代表必然。'
        else:
            few_note = '<b>样本提醒</b>：所有信号独立事件均 ≥ 10 次。'
    except Exception as _e:
        few_note = f'<b>样本提醒</b>：统计生成失败（{_e}）'   # 不再静默吞掉

    # 统计表
    tb = "<table><thead><tr><th>信号</th><th>方向</th><th>强度</th><th>独立事件</th>" \
         "<th>后续20日</th><th>后续60日</th><th>后续120日</th><th>60日上涨率</th>" \
         "<th>20日均回撤</th><th>20日跌&gt;3%</th></tr></thead><tbody>"
    for _, r in stats.iterrows():
        cls = "buyrow" if r["方向"] == "买点" else "sellrow"
        d60 = _fmt(r["后续60日%"])
        # 买点：正为好事；卖点：负为好事（说明卖了避险有效）
        good = False
        if pd.notna(r["后续60日%"]):
            good = (r["后续60日%"] > 0) if r["方向"] == "买点" else (r["后续60日%"] < 0)
        c = "good" if good else "bad"
        wr = r["60日胜率%"]
        wr_s = "—" if pd.isna(wr) else f"{wr:.0f}%"
        # 上涨率对买点是"越高越好"，对卖点是"越低越好"
        wr_good = False
        if pd.notna(wr):
            wr_good = (wr >= 60) if r["方向"] == "买点" else (wr <= 40)
        cw = "good" if wr_good else "bad"
        sparse = " ⚠" if r["独立次数"] < SAMPLE_MIN else ""
        n_ev = r["独立次数"]
        tb += (f'<tr class="{cls}"><td>{r["信号"]}</td><td>{r["方向"]}</td>'
               f'<td>{r["强度"]}</td><td>{n_ev}{sparse}</td>'
               f'<td>{_fmt(r["后续20日%"])}</td>'
               f'<td class="{c}">{d60}</td>'
               f'<td>{_fmt(r["后续120日%"])}</td>'
               f'<td class="{cw}">{wr_s}</td>'
               f'<td>{_dd(r.get("20日均回撤%"))}</td>'
               f'<td>{_pct(r.get("20日跌超3%概率"))}</td></tr>')
    tb += "</tbody></table>"

    state_cls = {"有买点": "buy", "有卖点": "sell"}.get(st["state"], "neu")

    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>515180 买点 / 卖点</title><style>{CSS}</style></head><body><div class="wrap">

<h1>515180 红利ETF · 买点 / 卖点</h1>
<div class="sub">数据截至 <b>{snap["asof"]}</b>　收盘 {snap["px"]}（复权 {snap["adj_px"]}）　
生成于 {datetime.now():%Y-%m-%d %H:%M}　本条只判信号，不涉及仓位</div>
{_stale_banner(snap)}

<div class="hero">
  <div class="stat"><div class="k">RSI6 / RSI24（买≤{RSI6_BUY:.0f}/≤{RSI24_BUY:.0f}，卖≥{RSI6_SELL:.0f}/≥{RSI24_SELL:.0f}）</div>
    <div class="v {'sell' if snap['rsi6'] and snap['rsi6']>=RSI6_SELL else ('buy' if snap['rsi6'] and snap['rsi6']<=RSI6_BUY else 'neu')}">{snap["rsi6"]}<span style="font-size:15px;color:#78909c"> / </span>{snap["rsi24"]}</div></div>
  <div class="stat"><div class="k">年线偏离</div>
    <div class="v {'buy' if (snap['bias'] or 0)<0 else ('sell' if (snap['bias'] or 0)>=15 else 'neu')}">{_fmt(snap["bias"])}</div></div>
  <div class="stat"><div class="k">周线位置</div>
    <div class="v neu" style="font-size:14px">{("周MA60 上方" if snap["adj_px"]>snap["wma60"] else "周MA60 下方") if snap["wma60_ok"] else "周MA60 数据不足"}</div>
    <div class="k">MA60 {snap["wma60"]} / MA90 {snap["wma90"]} / MA120 {snap["wma120"]}{"" if snap["wma120_ok"] else "（周线窗口未满）"}</div>
    <div class="k">最低 {snap["low_adj"]}　探破60/90/120：{int(snap["touch60"])}/{int(snap["touch90"])}/{int(snap["touch120"])}</div></div>
  <div class="stat"><div class="k">位置状态</div>
    <div class="v neu">{snap["regime"]}</div><div class="k">ER {snap["er"]}（仅描述位置，不预测）</div></div>
  <div class="stat"><div class="k">煤炭/银行 250日分位</div>
    <div class="v neu">{snap["coal_hi"]:.0f} / {snap["bank_hi"]:.0f}</div>
    <div class="k">20日动量 {_fmt(snap["coal_mom"])}/{_fmt(snap["bank_mom"])}</div></div>
</div>

{_val_block(val, valtab)}

<h2>今日信号</h2>
<div class="card">
  <div style="font-size:15px;margin-bottom:10px">结论：<b class="{state_cls}">{st["state"]}</b></div>
  <div style="font-size:12.5px;color:#78909c;margin-bottom:4px">— 买点 —</div>
  {block(buys, "buy")}
  {_sup_block(suppressed)}
  <div style="font-size:12.5px;color:#78909c;margin:14px 0 4px">— 卖点 —</div>
  {block(sells, "sell")}
  {_ongoing_block(ongoing)}
  {_hint_block(hints)}
  <div class="note">「强度」只描述该信号自身的历史可靠性（弱/中/强），<b>不是仓位建议</b>。
  仓位由您自行决定。</div>
</div>

<h2>价格与买点分布</h2>
<div class="card">{svg_price(e)}
<div class="legend">复权口径（已用净值修正分红缺口）。红点为历史买点触发位置，可直观看到它们大多落在阶段低位。</div></div>

<h2>各信号历史表现</h2>
<div class="card">{tb}</div>
<div class="note">
· 统计区间：2020-03 ~ {snap["asof"]}，复权价计算，60日≈3个月、120日≈半年。<br>
· 「独立事件」= 该信号被独立触发的次数（连续多日触发只算 1 次）。
  这是判断样本是否足够的<b>唯一正确口径</b>——按"触发天数"计数会把一次事件放大多倍。<br>
· 买点看后续收益为正、卖点看后续收益为负，才算"有效"，表中绿色标出。<br>
· {few_note}<br>
· <b>关于"市场状态"</b>：复核显示用当期指标预测"未来是单边还是震荡"基本做不到（7 个指标 × 4 个窗口，相关系数全部在 ±0.22 内）。
  因此该标签只用于描述<b>当前位置</b>（偏热/偏冷/中性），<b>不作为买卖依据</b>。
</div>

<footer>本面板仅为量化研究工具，不构成投资建议　|　<code>python3 dividend_515180.py --serve</code> 可启动本地服务</footer>
</div></body></html>"""


# ===============================================================
# 5. 主流程
# ===============================================================
def generate(force=False):
    d, e = build(force)
    bt = e.loc[BT_START:]
    today, stats, hints, suppressed, ongoing = evaluate(bt)
    snap = snapshot(e)
    val = latest()
    valtab = summary_table()
    html = render(snap, today, stats, bt, val, valtab, hints, suppressed, ongoing)
    p = os.path.join(OUT, "panel.html")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(html)
    stats.to_csv(os.path.join(OUT, "signal_stats.csv"), index=False)
    bt[["px", "rsi14", "bias_year", "buy_lv", "coal_hi250", "bank_hi250",
        "sect_both_up", "etf_mom20", "regime"]].reset_index().to_csv(
        os.path.join(OUT, "signals.csv"), index=False)
    return p, snap, today, stats


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path.startswith("/api"):
            d, e = build("force" in q)
            bt = e.loc[BT_START:]
            today, stats, hints, suppressed, ongoing = evaluate(bt)
            body = json.dumps({"today": today, "hints": hints, "suppressed": suppressed,
                               "ongoing": ongoing,
                               "snapshot": snapshot(e),
                               "stats": stats.to_dict("records")},
                              ensure_ascii=False, default=str).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        p = os.path.join(OUT, "panel.html")
        if not os.path.exists(p):
            generate("force" in q)
        with open(p, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", nargs="?", const=8765, type=int)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.serve:
        generate(a.force)
        print(f"面板： http://127.0.0.1:{a.serve}/   (Ctrl+C 退出)")
        HTTPServer(("127.0.0.1", a.serve), Handler).serve_forever()
    else:
        p, snap, today, stats = generate(a.force)
        print(f"已生成：{p}")
        print(f"数据截至 {snap['asof']}  RSI {snap['rsi']}  年线偏离 {snap['bias']:+}%  "
              f"状态 {snap['regime']}")
        if today:
            for x in today:
                print(f"  [{DIR_CN[x['dir']]}/{x['strength']}] {x['name']}  "
                      f"（历史60日 {x['hist60']:+}%，胜率 {x['hist_win']:.0f}%）")
        else:
            print("  今日无信号")
        print()
        print(stats.to_string(index=False))


if __name__ == "__main__":
    main()
