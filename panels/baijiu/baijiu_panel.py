#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
白酒 · 周期位置判断面板（估值PB × 价格PPI × 库存/回款）

核心锚是什么（机构口径）
  中信证券：批价是「产业链预期收敛的核心锚」，产业顺序是
            需求转弱 → 批价下行 → 渠道库存堆积 → 报表出清。
  招商证券：动销决定改善质量，库存决定复苏斜率，基数决定业绩转正时点。
  结论：批价 > 库存 > 回款 是叙事核心，但**只有估值与价格有足够长的公开序列**，
        所以面板的分档只用这两维，其余（批价/库存/回款）全部落到「拐点灯」面板里做确认。

最终采用的分档维度（ρ ＝ Spearman(分位, 未来24月收益)）

  ① PB 分位（扩张分位）   24月 ρ −0.21   ← 主维度，负号＝越便宜、后续收益越高
     口径：中证白酒 399997 的加权 PB（乐咕乐股 addPb，2005-01 起 264 个月）
     ⚠ 与申万白酒Ⅱ(801125) 的 PB 有 5%~10% 的系统差（2021-12~2026-12 实测，乐咕偏高），
       原因是成分股与净资产口径不同（中证 17 只 vs 申万含区域酒），不是数据错误；
       分位在同一序列内计算，不影响判档，但别拿面板的 4.66 去和申万的 4.36 直接对表。
     为什么用 PB 不用 PE：PE 在本行业是「分母陷阱」。
       区域酒亏损时 PE 直接失效；2026-12 该指数 PE 23.9x（本面板扩张分位 36%）、
       PB 4.66x（扩张分位 27%），而第三方按「近十年分位」口径给的 PB 分位只有 7%~15%——
       口径不同不可混用，本面板一律用扩张分位。PE 与 PB 的分位差（36% vs 27%）
       全部来自盈利塌陷，这也是不用 PE 判档的原因。
       实测 PE 扩张分位与未来 24 月收益 ρ＝+0.02（等于没有信息），PB 为 −0.21。

  ② 价格周期：酒、饮料和精制茶制造业 PPI 同比
     单独看几乎无预测力：ρ(PPI 水平, 24月收益) = −0.08，ρ(PPI<101 哑变量) = −0.05
     → 它只在「估值便宜」的条件下起作用（条件变量，不是连续因子）。
     口径：国家统计局分行业 PPI（上年同月=100），2014-01 起 155 个月
     为什么必须用分行业 PPI，不能用总 PPI：
       2026 年总 PPI 已转正，但酒饮料分项仍在 −5% 附近，两者背离。
       白酒的提价能力看的是「本行业出厂价」，总 PPI 反映的是上游成本。
     ⚠ 更重要的口径缺陷（写进代码，别再踩）：
       PPI 是**出厂价**，批价是**市场价**。2013-2014 那轮是「出厂价仍在提、批价先崩」
       （出厂价 819 元，批价 2014-11 跌到 810 元才见底），所以 PPI 对那一轮的顶部
       与底部都是钝的——这正是面板把批价单独放在拐点灯里的原因。

  分位口径：扩张分位（全历史、只用截至当月的数据，最少 60 个月），起点 2010-01。
    为什么不用滚动 60 个月分位：滚动窗口度量的是「相对最近 5 年」，本质上是动量。
      2019-08 的 PB 9.18 在滚动窗口里是 100%（窗口里只剩 2014-2018 的低估值），
      扩张分位只有 81%；2026-12 的 4.66 滚动分位 15%、扩张分位 27%。
      实测：滚动分位 ρ = +0.30（高分位反而后来涨得多＝追涨），扩张分位 ρ = −0.21。

档位（全文件唯一一套阈值，tier_of() 是唯一入口）

  底部区      PB 分位 <30%  且  PPI 同比 <101      ← 便宜 + 提价能力丧失
  顶部确认    PB 分位 ≥80%  且  PPI 同比 ≥101      ← 极贵 + 提价能力仍在
              **且连续 2 个月**（单月冲上顶部不算，见下方口径备注）
  减仓区      PB 分位 ≥80%  且  PPI <101 或缺失    ← 估值已贵，但价格已转弱（顶部破位后）
  中间区      其余

  按档位统计（可判定 156 个月：2014-02 ~ 2026-12 共 155 个月，另加 2010-11 单月
  因估值分位 ≥80% 被判为减仓区；其中能算满 24 月收益的 132 个月）：
    底部区    n=20 月  中位 +70.5%  最差 +35.6%   5 段（走满 24 月的 3 段全部为正）
    中间区    n=89 月  中位 +41.9%  最差 −48.2%   7 段
    减仓区    n=13 月  中位 −12.2%  最差 −39.7%   4 段
    顶部确认  n=10 月  中位 −17.1%  最差 −32.2%   1 段（2021-03~12）
  四档大致单调：+70.5% > +41.9% > −12.2% > −17.1%。
  中位数一律取「偶数个的平均」；早先直接取 v[n//2] 会拿到上中位，n 为偶数时偏高约 1 个点。
  顶部确认要求连续 2 个月后，2019-08 与 2021-02 两个单月被归入中间区（n=87→89）。
  底部区「走满 24 个月的 3 段全部为正」是这套规则最硬的证据（另 2 段在 2025 年，未满 24 月）；
  顶部两档的最差段都在 −30% 以上，但都不是最强的卖出信号
  （2021-03 起算的顶部段 24 月 +4.3%，属于「不走强」而非「大跌」）。
  减仓区有一段已知误报：2020-06~2021-01（8 个月，其后 +77.1%、零回撤），
  估值高位 + 出厂价未起，但行情由流动性推动 —— 保留规则，在 ① 图该段下方标注
  「已知误报」，不靠收紧阈值来修。

  已知盲区（不修，只说明）
    2010-2012 那一轮大顶只有 2010-11 一个月触发「减仓区」，其余月份 PB 分位在 60~80% 之间
    落在「中间区」。原因是扩张分位把 2007-2008 更高的 PB 一并算进历史，
    压低了 2010-2012 的相对位置。把阈值降到 70% 能覆盖 2010-2012，但会把 2019-06
    （PB 92% 分位、后续 24 个月 +146%）判成顶部 —— 两害相权，取 80%。

  为什么价格阈值取 101 而不是 100
    白酒长期有 2%~3% 的年提价能力，出厂价同比 <1% 就等于提价能力阶段性丧失。
    实测：<100 只覆盖 2015/2025 两轮（底部区中位 +107%，但漏掉 2014 那个大底）；
          <101 覆盖 2014-02~2016-02 与 2025-04~2026-12 共 5 段（中位 +71%，全部为正）；
          <101.5 与 <101 结果相同（2017-2023 出厂价同比都在 101 以上），所以取 101。
    ⚠ 这是三个候选阈值里挑出来的，有一定事后选择成分；改动前先重跑统计。

  为什么顶部阈值取 80%、底部取 30%
    顶部：PB≥80% 单独 25 个月、中位 −13.3%、最差 −39.7%；加 PPI≥101 后 12 个月、−16.0%。
          阈值若降到 70%，会把 2019-06/08/12 一并算成顶部，而它们后续 24 个月是
          +146%/+76%/+112%（那一年多估值分位到了 80~92%，但基本面还在往上走），
          所以取 80%。
    底部：PB<30% 单独 35 个月、中位 +57.3%、最差 −33.2%（2012-11）；
          加 PPI<101 后 20 个月、+73.5%、最差 +35.6%、胜率 100%。
          ⚠ 注意 PPI 条件的真实作用：样本内 PB<30% 的月份 PPI 全部 <101，
            所以它不是「筛掉了便宜的月份」，而是把 2012-11~2013-02 那 4 个月
            （PPI 数据缺失、后续 −33%~−16%）挡在判定之外。换句话说，
            PPI 维度在这段样本里没有提供独立信息，只提供了「可判定性」。
            这也是为什么 PPI 阈值只做两态（<101 / ≥101），没有再细分。

结论引擎（verdict()，面板⑥，**档位优先**，命中即返回，保证结论唯一不自相矛盾）
  R1 顶部确认   档位=顶部 且 连续 2 个月（估值定，不看拐点条件）
  R2 顶部未确认 档位=顶部 但只满足 1 个月 → 「顶部未确认」，统计上归入中间区
  R3 减仓区     档位=减仓区
  R4 底部确认   档位=底部区 且 拐点≥2 且 上一期也≥2（连续 2 期防抖）
  R5 底部待确认 档位=底部区 且 拐点≥2 但上一期不足
  R6 底部等确认 档位=底部区 且 拐点<2
  R7 其余       中间区（拐点项 <3 可评估时标注「拐点不可评估」）
  ⚠ 它是「把证据归并成标签」，不是预测器：拐点四条规则只有 2021 年后可同时评估，
    历史可验证 4~5 次，所以不做胜率、不加权重、不做机器学习。

口径备注（2026-12-15 第二批）
  顶部确认   必须连续 2 个月（当月与上月同时满足），且不把首月事后补上：
             实时监控时 2 月底并不知道 3 月会继续满足。2019-08 的单月误报因此被排除。
             统计口径 = 10 个月（2021-03~12），中位 −17.1%。
  减仓区     规则不动：PB≥80% 且 PPI<101（含缺失）。已知误报一段：
             2020-06~2021-01（8 个月），其后 24 个月 +77.1%、期间零回撤。
             原因：估值高位 + 出厂价还没起来，但行情由流动性推动，不是基本面证伪。
             把门槛收紧到 PPI<100 会把 2022 两段（各 −31%/−40%）一起清掉，得不偿失。
  批价止跌   三条同时满足才亮：不低于上一笔不同报价、比近 6 个不同观测的最低点高 1% 以上。
             参考点按「不同观测」滑动而非按月滑动，价格回升时门槛不会被自己抬高。

拐点灯（面板④⑤，不进分档公式，只做确认）
  批价      飞天茅台原箱/散瓶（bebuffett 白酒批价看板 JSON，原始口径「今日酒价」）
            2021-08 起双月锚点、2026-01 起逐日，月末取值后可算同比（2022-08 起）
            实测：2026-12 原箱 1700（同比 −2.9%），对合同价 1269 溢价 +34%
            ⚠ 仍覆盖不到 2014 那轮（批价 810 元才见底），所以只做「当前值+同比+溢价率」，
              不进分位、不进分档。备用源：酒业参考报日更页（只有当天，无历史）。
  库存      规模以上酒饮料制造业 产成品存货同比（统计局，2018-01 起，滞后 1 月）
            官方「增减(%)」已用「本月末/上年同期」两个绝对量逐月复算核对，0 差异
  回款      18 家白酒上市公司「合同负债」合计同比 + 销售收现/营业收入（季频）
            历史已回溯到 2013-06：2020 年前用「预收款项」、之后用「合同负债」，
            两者是不同科目，2020 处断开不拼接（图上留缺口 + 说明）
            ⚠ 本轮 −24.7% 的同比里含「主动取消压货」的政策成分（茅台合同负债从
              80.1 亿降到 20.8 亿），不能当纯需求崩塌读。
  报表      规上酒饮料制造业 营业收入 / 利润总额 累计同比（统计局，2018-01 起，滞后 1 月）
            cid 见 fetch_industry；这是机构说的「报表出清」最后一环
            2026-10：营收同比 −7.3%、利润总额同比 −16.4%（降幅仍在扩大）
  筹码      基金持股占白酒板块流通市值（东财「机构持股」RPT_MAIN_ORGHOLD，ORG_TYPE=基金，
            一只股票一次请求即拿全历史，18 只聚合、按流通市值加权）
            2026-09 为 4.94%，2016 年以来分位 14%；2021-2022 峰值 11.2%~11.6%
            ⚠ 口径差异：这是「基金持股 ÷ 板块流通市值」＝**股票被基金控盘的程度**；
              研报常说的「白酒重仓占比 0.82%/1.4%」分母是**基金股票投资市值**
              ＝**基金把多少仓位押在白酒**。两者方向相关但不是同一个数，不能互相换算。
              要拿到研报口径，需要逐只基金拉前十大（约 1 万+ 请求），本面板没做。
  估值溢价  股息率（申万白酒Ⅱ 801125 的 dp）− 10 年期国债，类债券定价的赔率参照
  产量      白酒（折65度，商品量）月度产量 + 同比（统计局「工业主要产品产量」，1990-01 起）
            cid=ede65454795f492e8e06550e92990b2a，由 /new/queryIndexTreeAsync?code=1
            逐层展开确认（月度数据 → 工业 → 工业主要产品产量 → 白酒）
            ⚠ 两点口径注意：① 1 月、2 月没有单独值（统计局合并披露）；
              ② 2016 年前后「规模以上」统计范围调整（峰值 1358 万千升 → 现在 259 万千升量级），
              水平值不可跨断点比，只有同比可连续看。
            实测 ρ(产量同比, 未来24月) = +0.01 → 只做方向灯，不进分档。

已知失效与风险（写进面板，不藏）
  1. 批价底 ≠ 股价底：2014-01-10 指数见底，批价 2014-11 才见底（810 元），
     估值底领先批价底约 10 个月。任何「批价见底→买入」的设计方向都是反的。
  2. 分档从 2014-02 起才可判定（PB 分位 2010-01 起可用，但要等 PPI 才能定档），
     所以 2007、2010-2012 那两个大顶都不在「顶部确认」里，只能在图上看到未判档的白底。
  3. PPI 只从 2014-01 开始（此前行业名不同、口径不可比），2014 年以前需要 PPI 的
     判定一律显示「价格缺失」。
  4. 指数成分 2021 年重分类（白酒Ⅱ 801125 从 2021-12 才有），本面板统一用
     中证白酒 399997（2004-12-31 基日），避免拼接口径。

数据源
  指数/收盘：中证指数官网 index-perf 接口（399997）
            该接口只回 2009-01 之后的行（更早的窗口返回空），所以指数与收益序列
            从 2009-01 起；PB 的扩张分位仍用得上 2005-01 起的完整估值序列
  PB/PE：    乐咕乐股 index-basic-pb / index-basic-pe（399997.SZ，2005-01 起）
  PPI：      国家统计局 V2.0 分行业 PPI（2014-01 起，三段 cid 拼接）
  存货：     国家统计局 V2.0 按行业分工业企业主要经济指标（酒饮料制造业）
  财表：     东方财富 F10 三大报表（18 家白酒公司，2006 年起）
  产量：     国家统计局「工业主要产品产量」目录下的白酒叶子节点（cid 见上）
  股息率：   申万研究所二级行业指数 801125 的 dp 字段（2021-12 起）
  10Y 国债： 乐咕乐股 china-10-year-bond-yield-data
  行业报表： 统计局「按行业分工业企业主要经济指标(2018-至今)」营业收入/利润总额
  基金持股： 东方财富「机构持股」RPT_MAIN_ORGHOLD（ORG_TYPE=01 基金）
  批价：     bebuffett.com 批价看板 JSON（主源，带 2021-08 起历史）+
             酒业参考报每日行情页（备用，只有当天）

用法
  ../cyb_div_ratio/.venv/bin/python baijiu_panel.py
"""
import json
import os
import re
import ssl
import time
import hashlib
import http.cookiejar
import urllib.parse
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
CACHE = os.path.join(HERE, "cache")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36")

CODE = "399997"
NAME = "中证白酒"
HORIZON = 24

# ---- 分档阈值（全文件唯一一套）----
TH_BOT_PB = 0.30     # 底部区：PB 分位上限
TH_TOP_PB = 0.80     # 顶部确认：PB 分位下限
TH_PPI = 101.0       # 价格周期：PPI 同比指数，<101 视为提价能力丧失
PB_WIN_MIN = 60      # 扩张分位最少样本（月）

# 数据过期阈值：源断了不能拿几个月前的老值当当期值
PPI_STALE = 3        # PPI 本身滞后 1 月，放宽到 3 个月
INV_STALE = 3
FUND_STALE = 3       # 季报：滞后 2 个月（4/30、8/31、10/31 披露），再放宽 1 个月

TIER_NAMES = {"bottom": "底部区", "top": "顶部确认",
              "reduce": "减仓区", "mid": "中间区", "na": "数据不足"}


# ================= 通用 =================
def _ctx():
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c


def get(url, ref="", timeout=60, opener=None):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Referer": ref or "https://finance.sina.com.cn/",
        "Accept": "*/*", "Connection": "close"})
    if opener is not None:
        with opener.open(req, timeout=timeout) as r:
            return r.read()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def cached(key, fn, days=1.0):
    """有效期按「自然日」算：跨过零点就算过期，不是隔 24 小时。
    days=1 → 只认当天写入的缓存。抓取失败时沿用旧缓存，不覆盖好数据。"""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, key + ".json")
    old = None
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as fh:
                old = json.load(fh)
        except Exception:
            old = None
        if days > 0 and old:
            _age = (datetime.now().date()
                    - datetime.fromtimestamp(os.path.getmtime(p)).date()).days
            if _age <= int(days) - 1:
                return old
    try:
        obj = fn()
    except Exception:
        obj = None
    if isinstance(obj, dict) and isinstance(old, dict):
        if "__unit" in obj and "__unit" in old and obj["__unit"] != old["__unit"]:
            print(f"  ! {key} 单位 {old['__unit']} → {obj['__unit']}，整体替换旧缓存")
            old = None
    if isinstance(obj, dict) and isinstance(old, dict):
        merged = dict(old)
        for k, v in obj.items():
            if v:
                merged[k] = v
        obj = merged
    elif isinstance(obj, list) and isinstance(old, list) and len(obj or []) < len(old):
        print(f"  ! {key} 新数据少于旧的，沿用旧缓存")
        obj = old
    if obj:
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False)
        return obj
    if old is not None:
        print(f"  ! {key} 抓取失败，沿用旧缓存")
        return old
    return obj if obj is not None else []


def _shift(mk, k):
    """YYYY-MM 前后推 k 个月"""
    y, mo = int(mk[:4]), int(mk[5:7]) + k
    y += (mo - 1) // 12
    mo = (mo - 1) % 12 + 1
    return f"{y:04d}-{mo:02d}"


def _mi(mk):
    return int(mk[:4]) * 12 + int(mk[5:7])


def exp_pct(series_map, month, minn=PB_WIN_MIN):
    """扩张分位：只用 <= month 的历史数据，算出当月值在历史中的位置。

    要求「当月必须有值」：否则数据源滞后时会拿上个月的值去算分位，
    界面上 PB 显示「—」、分位却还是个数字，属于静默错配。
    """
    if series_map.get(month) is None:
        return None
    ks = sorted(k for k in series_map if k <= month)
    if len(ks) < minn:
        return None
    v = series_map[month]
    hist = [series_map[k] for k in ks if series_map[k] is not None]
    if len(hist) < minn:
        return None
    return sum(1 for x in hist if x <= v) / len(hist)


# ================= 指数（中证白酒 399997） =================
def fetch_index():
    u = ("https://www.csindex.com.cn/csindex-home/perf/index-perf"
         f"?indexCode={CODE}&startDate=20040101&endDate=20501231")
    b = get(u, "https://www.csindex.com.cn/", timeout=90)
    rows = (json.loads(b).get("data") or [])
    out = {}
    for x in rows:
        d = str(x.get("tradeDate"))
        c = x.get("close")
        if d and c:
            mk, day = f"{d[:4]}-{d[4:6]}", d
            # 只保留当月最后一个交易日（按日期字符串比较，与响应顺序无关）
            if mk not in out or day > out[mk][0]:
                out[mk] = (day, float(c))
    return {k: v for k, (_d, v) in out.items()}


# ================= 估值（乐咕乐股） =================
def _lg_opener():
    tok = hashlib.md5(datetime.now().date().isoformat().encode()).hexdigest()
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    for pg in ("hs300-pb", "hs300-pe"):
        try:
            op.open(urllib.request.Request(
                f"https://legulegu.com/stockdata/{pg}",
                headers={"User-Agent": UA}), timeout=25).read()
        except Exception:
            pass
        time.sleep(0.6)
    return tok, op


def fetch_valuation():
    """中证白酒 PB / PE(TTM) 月度序列。addPb / addTtmPe 为加权口径。"""
    tok, op = _lg_opener()
    out = {}
    for kind, field in (("pb", "addPb"), ("pe", "addTtmPe")):
        u = (f"https://legulegu.com/api/stockdata/index-basic-{kind}"
             f"?token={tok}&indexCode={CODE}.SZ")
        got = {}
        for _ in range(4):
            try:
                raw = op.open(urllib.request.Request(u, headers={
                    "User-Agent": UA,
                    "Referer": "https://legulegu.com/stockdata/hs300-pb"}),
                    timeout=30).read()
                j = json.loads(raw)
                d = j.get("data") if isinstance(j, dict) else j
                got = {x["date"][:7]: x.get(field) for x in (d or [])
                       if x.get(field)}
                break
            except Exception:
                time.sleep(4)
        out[kind] = got
        time.sleep(1.0)
    return out


# ================= 统计局（PPI / 存货） =================
NBS_BASE = "https://data.stats.gov.cn/dg/website/publicrelease/web/external"
NBS_ROOT = "fc982599aa684be7969d7b90b1bd0e84"
CID_INV = "173e2da983644148ba35f880d0494d90"     # 按行业分工业企业主要经济指标


def _nbs_hdr():
    return {"User-Agent": UA, "Referer": "https://data.stats.gov.cn/",
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://data.stats.gov.cn", "Connection": "close"}


def nbs_inds(cid):
    for _ in range(3):
        try:
            req = urllib.request.Request(
                f"{NBS_BASE}/new/queryIndicatorsByCid?cid={cid}",
                headers={**_nbs_hdr(), "Content-Type": "text/plain"})
            with urllib.request.urlopen(req, timeout=40) as r:
                j = json.loads(r.read())
            d = j.get("data")
            return d if isinstance(d, list) else ((d or {}).get("list") or [])
        except Exception:
            time.sleep(2)
    return []


def nbs_pull(cid, ind, dts, root=NBS_ROOT):
    body = {"cid": cid, "indicatorIds": [ind],
            "das": [{"text": "全国", "value": "000000000000"}],
            "dts": [dts], "showType": "1", "rootId": root}
    for _ in range(3):
        try:
            req = urllib.request.Request(
                NBS_BASE + "/stream/esData", data=json.dumps(body).encode(),
                headers={**_nbs_hdr(), "Content-Type": "application/json"},
                method="POST")
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read())
            out = {}
            for x in (j.get("data") or []):
                vs = x.get("values") or []
                if vs and vs[0].get("value"):
                    try:
                        c6 = x["code"][:6]
                        out[f"{c6[:4]}-{c6[4:6]}"] = float(vs[0]["value"])
                    except Exception:
                        pass
            if out:
                return out
        except Exception:
            time.sleep(2)
    return {}


def fetch_ppi():
    """酒、饮料和精制茶制造业 PPI（同比，上年同月=100）。

    2014 年起的口径才是本行业；2013 年及以前统计局只有「饮料制造业」，
    是更宽的篮子（含非酒精饮料），拼进来会造成假的水平断点 → 不拼。
    """
    segs = [("8c1e3ad3a3a449559f9447918450e193", "201401MM-201712MM"),
            ("a9a6bab463334e6c8dc2c66cf114a25e", "201801MM-202512MM"),
            ("8bc27b5fd28e46df9b8fda8a5d336306",
             f"202601MM-{datetime.now():%Y%m}MM")]
    out = {}
    for cid, dts in segs:
        ind = None
        for x in nbs_inds(cid):
            nm = str(x.get("i_showname") or "")
            # 2018 年起叫「酒、饮料及精制茶制造业」，2014-2017 叫「和」，都命中
            if "酒" in nm and "饮料" in nm and "出厂价格" in nm:
                ind = x.get("_id")
                break
        if not ind:
            print(f"    白酒PPI 分段 {cid[:8]} 未找到指标")
            continue
        out.update(nbs_pull(cid, ind, dts))
        time.sleep(1.2)
    return out


def fetch_inv_yoy():
    """规模以上酒饮料制造业 产成品存货增减（%，统计局月度，2018-01 起）"""
    ind = "677498748eeb4bb2b85ed92d676b5da6"
    return nbs_pull(CID_INV, ind, f"201801MM-{datetime.now():%Y%m}MM")


# ================= 白酒产量（统计局「工业主要产品产量」） =================
# cid 来源：新发布库 /new/queryIndexTreeAsync?code=1 逐层展开
#   月度数据 → 工业 → 工业主要产品产量 → 白酒（折65度，商品量）
# 该 cid 下有 4 个指标：当期值/累计值/同比增长/累计增长
CID_PROD = "ede65454795f492e8e06550e92990b2a"
PROD_IDS = {"当期值": "67e7a501ba2f48c390c1467e731cfccf",
            "累计值": "54ea448a9457444389eec4c14a3b6113",
            "同比": "7358d1bcd6ad4708baa97e88614e4774"}


def fetch_production():
    """白酒（折65度，商品量）月度产量与同比，1990-01 起。

    ⚠ 口径断点：2016 年前后「规模以上」统计范围调整过（峰值 1358 万千升 →
      现在 259 万千升量级），所以水平值不能跨断点比；只有同比（%）可以连续看。
    """
    out = {"value": {}, "yoy": {}}
    body = {"cid": CID_PROD,
            "indicatorIds": [PROD_IDS["当期值"], PROD_IDS["同比"]],
            "das": [{"text": "全国", "value": "000000000000"}],
            "dts": ["199001MM-202612MM"], "showType": "1", "rootId": NBS_ROOT}
    req = urllib.request.Request(
        NBS_BASE + "/stream/esData", data=json.dumps(body).encode(),
        headers={**_nbs_hdr(), "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=90) as r:
        j = json.loads(r.read())
    for x in (j.get("data") or []):
        c6 = str(x.get("code") or "")[:6]
        if len(c6) < 6:
            continue
        mk = f"{c6[:4]}-{c6[4:6]}"
        for v in (x.get("values") or []):
            nm = str(v.get("i_showname") or "")
            val = v.get("value")
            if not val:
                continue
            try:
                fv = float(val)
            except Exception:
                continue
            if "当期值" in nm:
                out["value"][mk] = fv
            elif "同比增长" in nm:
                out["yoy"][mk] = fv
    return out


# ================= 行业营收/利润（报表出清） =================
# 统计局「按行业分工业企业主要经济指标 (2018-至今)」→ 营业收入 / 利润总额
# cid 由 /new/queryIndexTreeAsync?code=1 逐层确认：
#   月度数据 → 工业 → 按行业分工业企业主要经济指标(2018-至今) → 工业企业营业收入 / 工业企业利润总额
CID_REV = "95fa01deb3f64a7cbcecb9d888b16492"
IND_REV = "f2bf9c164c6d4170bc3af0b291110cdf"    # 酒饮料营收累计增长(%)
CID_PROFIT = "643feccdedb64e38a64c65a00c390646"
IND_PROFIT = "b5a65bea4cf541199ca2888e00f4e2f0"  # 酒饮料利润总额累计增长(%)


def fetch_industry():
    """规上酒饮料制造业 营业收入/利润总额 累计同比（%，2018-01 起）。

    这是机构说的「报表出清」那最后一环：营收/利润同比降幅收窄 = 报表见底。
    ⚠ 累计口径：m 月的值是「年初至 m 月」的同比，不是单月同比。
    """
    out = {"rev": {}, "profit": {}}
    for cid, ind, key in ((CID_REV, IND_REV, "rev"), (CID_PROFIT, IND_PROFIT, "profit")):
        body = {"cid": cid, "indicatorIds": [ind],
                "das": [{"text": "全国", "value": "000000000000"}],
                "dts": [f"201801MM-{datetime.now():%Y%m}MM"], "showType": "1",
                "rootId": NBS_ROOT}
        try:
            req = urllib.request.Request(
                NBS_BASE + "/stream/esData", data=json.dumps(body).encode(),
                headers={**_nbs_hdr(), "Content-Type": "application/json"},
                method="POST")
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read())
            for x in (j.get("data") or []):
                c6 = str(x.get("code") or "")[:6]
                vs = x.get("values") or []
                if len(c6) < 6 or not vs or not vs[0].get("value"):
                    continue
                try:
                    out[key][f"{c6[:4]}-{c6[4:6]}"] = float(vs[0]["value"])
                except Exception:
                    pass
        except Exception as e:
            print(f"    行业{key} 抓取失败 {type(e).__name__}")
        time.sleep(1.0)
    return out


# ================= 财表（18 家白酒公司） =================
BASKET = [
    ("600519.SH", "贵州茅台"), ("000858.SZ", "五粮液"), ("000568.SZ", "泸州老窖"),
    ("600809.SH", "山西汾酒"), ("002304.SZ", "洋河股份"), ("000596.SZ", "古井贡酒"),
    ("603198.SH", "迎驾贡酒"), ("603369.SH", "今世缘"), ("600702.SH", "舍得酒业"),
    ("600779.SH", "水井坊"), ("000799.SZ", "酒鬼酒"), ("603589.SH", "口子窖"),
    ("600559.SH", "老白干酒"), ("000860.SZ", "顺鑫农业"), ("600199.SH", "金种子酒"),
    ("600197.SH", "伊力特"), ("603919.SH", "金徽酒"), ("002646.SZ", "天佑德酒"),
]


def _em_pull(sec, report, size=80):
    u = ("https://datacenter.eastmoney.com/securities/api/data/v1/get?"
         f"reportName={report}&columns=ALL&filter="
         + urllib.parse.quote(f'(SECUCODE="{sec}")')
         + f"&pageNumber=1&pageSize={size}&sortTypes=-1&sortColumns=REPORT_DATE"
         "&source=WEB&client=WEB")
    for _ in range(3):
        try:
            j = json.loads(get(u, "https://emweb.securities.eastmoney.com/"))
            return (j.get("result") or {}).get("data") or []
        except Exception:
            time.sleep(2)
    return []


def fetch_fund():
    """18 家白酒公司分季度：合同负债 / 存货 / 营业收入(累计) / 销售收现(累计)"""
    out = {}
    for sec, nm in BASKET:
        q = {}
        for rep, fields in (("RPT_F10_FINANCE_GBALANCE", ("cl", "inv")),
                            ("RPT_F10_FINANCE_GINCOME", ("rev",)),
                            ("RPT_F10_FINANCE_GCASHFLOW", ("cash",))):
            for r in _em_pull(sec, rep):
                d = (r.get("REPORT_DATE") or "")[:10]
                if not d:
                    continue
                cur = q.setdefault(d, {})
                if "cl" in fields:
                    # 2020 年前后科目迁移：合同负债 CONTRACT_LIAB，此前为预收款项。
                    # 两者都缺失时必须存 None：存 0 会让「预收→合同负债」的迁移
                    # 变成 +1775% 这种假同比（2020-12 那次就是这么来的）。
                    cur["cl"] = (r.get("CONTRACT_LIAB")
                                 or r.get("ADVANCE_RECEIVABLES"))
                    cur["inv"] = r.get("INVENTORY")
                elif "rev" in fields:
                    cur["rev"] = r.get("TOTAL_OPERATE_INCOME")
                else:
                    cur["cash"] = r.get("SALES_SERVICES")
            time.sleep(0.2)
        out[sec] = {"name": nm, "q": q}
        print(f"    {nm:<6}{len(q):>4} 期")
    return out


# ================= 基金持股（筹码维度） =================
# 数据源：东财「机构持股」RPT_MAIN_ORGHOLD，ORG_TYPE=01（基金），一只股票一次请求
#         即可拿到全部季度。指标 = Σ基金持股市值 / Σ(该股市值) 即板块加权持股比例。
# ⚠ 口径差异（必须记住）：这里是「基金持股 ÷ 板块流通市值」，衡量**股票被基金控盘的程度**；
#   研报常说的「白酒重仓占比 0.82%/1.4%」分母是**基金股票投资市值**，衡量**基金把多少仓位押在白酒**。
#   两者方向相关但不是同一个数，本面板只做后者不可得时的替代，不混用。
def fetch_fund_hold():
    base = "https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_MAIN_ORGHOLD"
    agg = {}
    for sec, nm in BASKET:
        code = sec.split(".")[0]
        q = {"columns": "SECURITY_CODE,REPORT_DATE,ORG_TYPE,HOLD_VALUE,FREESHARES_RATIO",
             "pageNumber": "1", "pageSize": "200", "sortTypes": "-1",
             "sortColumns": "REPORT_DATE", "source": "WEB", "client": "WEB"}
        f = '(SECURITY_CODE="%s")(ORG_TYPE="01")' % code
        try:
            j = json.loads(get(base + "&" + urllib.parse.urlencode(q)
                               + "&filter=" + urllib.parse.quote(f),
                               "https://data.eastmoney.com/zlsj/", timeout=60))
            rs = (j.get("result") or {}).get("data") or []
        except Exception:
            time.sleep(1.0)
            continue
        for r in rs:
            d = (r.get("REPORT_DATE") or "")[:10]
            hv, fr = r.get("HOLD_VALUE"), r.get("FREESHARES_RATIO")
            if not d or not hv or not fr:
                continue
            a = agg.setdefault(d, {"hold": 0.0, "mcap": 0.0, "n": 0})
            a["hold"] += hv
            a["mcap"] += hv / (fr / 100.0)      # 由「持股市值 ÷ 占流通比」反推该股流通市值
            a["n"] += 1
        time.sleep(0.2)
    out = {}
    for d, a in agg.items():
        if a["n"] >= 15 and a["mcap"]:
            out[d] = {"pct": a["hold"] / a["mcap"] * 100,
                      "hold": a["hold"] / 1e8, "n": a["n"]}
    return out


# ================= 辅助：股息率 / 国债 / 批价 =================
SWS_API = ("https://www.swsresearch.com/institute-sw/api/"
           "index_analysis/index_analysis_report/")


def fetch_div_yield():
    """申万白酒Ⅱ 801125 的 dp（股息率，%）。该指数 2021-12 才有，只做近端参照。"""
    out = {}
    for pg in (1, 2, 3):
        p = {"page": str(pg), "page_size": "500", "index_type": "二级行业",
             "start_date": "2021-01-01",
             "end_date": datetime.now().strftime("%Y-%m-%d"),
             "type": "DAY", "swindexcode": "801125"}
        try:
            req = urllib.request.Request(
                SWS_API + "?" + urllib.parse.urlencode(p),
                headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=90, context=_ctx()) as r:
                d = (json.loads(r.read()).get("data") or {})
        except Exception:
            break
        for x in (d.get("results") or []):
            try:
                # 分页结果按日期倒序返回，直接 out[月份]= 会把「当月首日」留下；
                # 统一取当月最后一个交易日（字符串日期比较即可）
                day, v = x["bargaindate"][:10], float(x["dp"])
                mk = day[:7]
                if mk not in out or day > out[mk][0]:
                    out[mk] = (day, v)
            except Exception:
                pass
        time.sleep(1.2)
    return {k: v for k, (_d, v) in out.items()}


def fetch_bond10():
    """10 年期国债到期收益率（月度，%）"""
    tok, op = _lg_opener()
    for _ in range(4):
        try:
            raw = op.open(urllib.request.Request(
                "https://legulegu.com/stockdata/china-10-year-bond-yield-data",
                headers={"User-Agent": UA,
                         "Referer": "https://legulegu.com/stockdata/"
                                    "china-10-year-bond-yield"}), timeout=30).read()
            arr = json.loads(raw)
            return {x["date"][:7]: x["debtInterestRate"] for x in arr
                    if x.get("debtInterestRate")}
        except Exception:
            time.sleep(3)
    return {}


PRICE_URL = "https://www.jiucankao.com/hqbaijiu/"          # 备用：日更网页
PRICE_JSON = ("https://pub-3b243e11dd8e44ce9cf6199dab7ac803.r2.dev/"
              "maotai/prices-data.json")                      # 主源：结构化历史
PRICE_REF = "https://www.bebuffett.com/maotai/dashboard/"
PRICE_CONTRACT = 1269.0
PRICE_LOOKBACK = 6      # 批价止跌：参考「近 N 个不同观测」的最低值
PRICE_MIN_UP = 0.01     # 批价止跌：且要比该低点高出这么多才算亮   # 2026-03 起的飞天合同价（元/瓶），用于算溢价


def _parse_jiucankao():
    """备用源：酒业参考报每日行情页（只有当天，没有历史）"""
    out = {}
    try:
        html = get(PRICE_URL, "https://www.jiucankao.com/").decode("utf-8", "ignore")
        links = re.findall(r'href="(/hqbaijiu/\d+\.html)"', html)
        if not links:
            return {}
        art = get("https://www.jiucankao.com" + links[0],
                  "https://www.jiucankao.com/hqbaijiu/").decode("utf-8", "ignore")
    except Exception:
        return {}
    m = re.search(r"发布：(\d{4}-\d{2}-\d{2})", art)
    day = m.group(1) if m else f"{datetime.now():%Y-%m-%d}"
    txt = re.sub(r"<script.*?</script>", " ", art, flags=re.S)
    txt = re.sub(r"<[^>]+>", "\n", txt)
    lines = [x.strip() for x in txt.split("\n") if x.strip()]
    got = {}
    for i, ln in enumerate(lines):
        if "飞天" not in ln:
            continue
        tag = ("原箱" if "原箱" in ln else "散瓶" if "散瓶" in ln else None)
        if not tag or tag in got:
            continue
        nums = []
        for nx in lines[i + 1:i + 5]:
            if re.fullmatch(r"\d{3,5}", nx):
                nums.append(float(nx))
        # 表列固定为 品名 / 昨日 / 今日 / 涨跌，取第 2 个数才是「今日」
        if nums:
            got[tag] = nums[1] if len(nums) >= 2 else nums[0]
    return {day: got} if got else {}


def fetch_price():
    """飞天茅台批价（原箱/散瓶）历史。

    主源：bebuffett 的白酒批价看板 JSON（原始数据来自「今日酒价」微信公众号，
    2026 年起逐日、2021-08 起为双月锚点）。备用：酒业参考报当天行情页。
    """
    out = {}
    try:
        d = json.loads(get(PRICE_JSON, PRICE_REF, timeout=90))
        ser = d.get("series") or {}
        for tag, key in (("原箱", "飞天(原)"), ("散瓶", "飞天(散)")):
            v = ser.get(key) or {}
            out[tag] = {k: float(x) for k, x in v.items() if isinstance(x, (int, float))}
        if out:
            out["__src"] = "bebuffett/今日酒价"
            return out
    except Exception as e:
        print(f"    批价主源失败({type(e).__name__})，改用备用源")
    return _parse_jiucankao()


# ================= 分档判定 =================
def tier_of(p_pb, ppi):
    """返回 (key, 中文名)。全文件唯一的档位判定入口。

    只缺一个指标时给出能确定的部分：
      PPI 缺失（2014 年前）时仍可用 PB 判「减仓区」，但不能确认「底部区」
      （底部必须价格配合），所以 PB 便宜 + PPI 缺失 → 数据不足。
    """
    if p_pb is None:
        return "na", "PB 分位缺失"
    cheap = p_pb < TH_BOT_PB
    rich = p_pb >= TH_TOP_PB
    if ppi is None:
        if rich:
            return "reduce", TIER_NAMES["reduce"] + "（价格缺失，仅估值判断）"
        return "na", "价格数据缺失，无法判定"
    inflate = ppi >= TH_PPI
    if cheap and not inflate:
        return "bottom", TIER_NAMES["bottom"]
    if rich and inflate:
        return "top", TIER_NAMES["top"]
    if rich:
        return "reduce", TIER_NAMES["reduce"]
    return "mid", TIER_NAMES["mid"]


def inflection_flags(D, m=None):
    """四条拐点规则，返回 [(名称, 是否满足/None, 明细)]。

    阈值都留了缓冲，避免把 +0.1 的波动当成拐点：
      批价止跌   散瓶不低于「上一笔不同报价」，且比近 6 个不同观测的最低点高 ≥1%
      回款改善   合同负债同比 比上一份季报改善 ≥1pct
      出厂价企稳 PPI 同比 比 3 个月前高 ≥0.5 点
      报表收窄   规上酒饮茶营收累计同比 比 3 个月前改善 ≥1pct
    ⚠ 四项同时可评估只有 2021-08 之后（批价起点），历史可验证次数 4~5 次，
      因此这里只给条件清单，不给胜率、不进分档。
    """
    idx = {d["m"]: d for d in D}
    m = m or D[-1]["m"]

    def v(key, back=0):
        return (idx.get(_shift(m, -back)) or {}).get(key)

    out = []

    # 1) 批价止跌：满足三条才算亮
    #    ① 不低于「上一笔不同报价」（不能还在下跌）
    #    ② 高于「近 6 个不同观测」的最低值 1% 以上（避免贴着低点摩擦就报止跌）
    #    ③ 数据要能取到；2021-2025 是双月锚点，必须先去重再比
    cur = v("pj_s")
    hist, seen = [], set()
    for k in range(1, 20):
        x = v("pj_s", k)
        if x is None or x == cur or x in seen:
            continue
        seen.add(x)
        hist.append(x)
        if len(hist) >= PRICE_LOOKBACK:
            break
    if cur is not None and len(hist) >= 1:
        lo = min(hist)
        up = cur / lo - 1
        no_decline = cur >= hist[0]
        ok = no_decline and up >= PRICE_MIN_UP
        out.append(("批价止跌", ok,
                    f"散瓶 {cur:.0f}｜较近 {len(hist)} 个观测低点 {lo:.0f} {up:+.1%}"
                    f"（需 ≥{PRICE_MIN_UP:.0%}）"
                    + ("" if no_decline else f"｜低于上一笔 {hist[0]:.0f}")))
    elif cur is not None and not hist and v("pj_s", 6) is not None:
        out.append(("批价止跌", True, f"散瓶 {cur:.0f}，近半年无新低"))
    else:
        out.append(("批价止跌", None, "批价覆盖不到（2021-08 起）"))

    # 2) 回款改善（与上一份不同的季报比）
    cur = v("cl_yoy")
    prev = None
    if cur is not None:
        for k in range(1, 7):
            x = v("cl_yoy", k)
            if x is not None and abs(x - cur) > 1e-9:
                prev = x
                break
    if cur is not None and prev is not None:
        d = (cur - prev) * 100
        out.append(("回款改善", d >= 1.0,
                    f"{cur * 100:+.1f}% vs 上季 {prev * 100:+.1f}%（{d:+.1f}pct）"))
    else:
        out.append(("回款改善", None, "季报数据不足"))

    # 3) 出厂价企稳
    cur, prev = v("ppi"), v("ppi", 3)
    if cur is not None and prev is not None:
        d = cur - prev
        out.append(("出厂价企稳", d >= 0.5, f"PPI {cur:.1f} vs 3月前 {prev:.1f}（{d:+.1f}）"))
    else:
        out.append(("出厂价企稳", None, "PPI 数据不足"))

    # 4) 报表收窄
    cur, prev = v("rev_yoy"), v("rev_yoy", 3)
    if cur is not None and prev is not None:
        d = cur - prev
        out.append(("报表收窄", d >= 1.0, f"营收 {cur:+.1f}% vs 3月前 {prev:+.1f}%（{d:+.1f}pct）"))
    else:
        out.append(("报表收窄", None, "营收数据不足"))
    return out


def _median(v):
    """偶数个取中间两个的平均。

    原来直接用 v[len(v)//2]，n 为偶数时拿到的是「上中位」，
    10 个样本会偏高约 1 个百分点，与外部口径对不上。
    """
    v = sorted(v)
    n = len(v)
    if not n:
        return None
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def eff_tier(d):
    """统计/着色用的「有效档位」：顶部只算连续 2 个月确认过的那些月。

    单月冲上顶部（如 2019-08）不涂色、也不计入顶部档的统计，按中间区计。
    这样图上不会出现事后才知道没成立的顶部。
    """
    t = d.get("tier") or tier_of(d.get("p_pb"), d.get("ppi"))[0]
    if t == "top" and not d.get("top_conf"):
        return "mid"
    return t


def verdict(D, m=None):
    """结论引擎：把「档位 + 拐点计数 + 数据质量」按优先级归并成一个标签。

    这不是预测器，只是把证据按顺序归并，保证结论唯一、不自相矛盾。
    规则按顺序命中即返回（**档位优先**，拐点项只影响底部区能否升级）：

      R1 顶部确认   档位=顶部 且 连续 2 个月 → 「顶部确认」（由估值判定，不看拐点）
      R2 顶部未确认 档位=顶部 但只 1 个月   → 「顶部未确认」
      R3 减仓       档位=减仓区 → 「减仓区」
      R4 底部确认   档位=底部区 且 拐点≥2 且 上一期也≥2（连续 2 期防抖）
      R5 底部待确认 档位=底部区 且 拐点≥2 但上一期不足
      R6 底部等确认 档位=底部区 且 拐点<2（可评估项 <3 时标注「拐点不可评估」）
      R7 兜底       其余 → 「中间区」

    返回 (标签, 依据, 语气键)，语气键用于取色。
    """
    m = m or D[-1]["m"]
    row = next((x for x in D if x["m"] == m), None)
    if row is None:
        return "无数据", "该月份不在样本内", "na"
    ky, kn = tier_of(row.get("p_pb"), row.get("ppi"))

    fl = inflection_flags(D, m)
    ok = sum(1 for _n, f, _d in fl if f)
    av = sum(1 for _n, f, _d in fl if f is not None)

    prev = next((x for x in D if x["m"] == _shift(m, -1)), None)
    pok = None
    if prev is not None:
        pf = inflection_flags(D, prev["m"])
        if sum(1 for _n, f, _d in pf if f is not None) >= 3:
            pok = sum(1 for _n, f, _d in pf if f)

    cnt = f"拐点 {ok}/{av}"
    # 档位先判：它是「位置」的结论，不依赖拐点条件是否可评估
    if ky == "top" and not row.get("top_conf"):
        return "顶部未确认", f"{kn} · 只满足 1 个月，连续 2 个月才算确认 · {cnt}", "mid"
    if ky == "top":
        return "顶部确认", f"{kn} · {cnt}（顶部由估值判定，不依赖拐点条件）", "top"
    if ky == "reduce":
        return "减仓区", f"{kn} · {cnt}", "reduce"
    if ky == "bottom":
        if av < 3:
            return ("底部区（拐点不可评估）",
                    f"{kn} · 只有 {av}/4 条可评估（批价 2021-08 起、营收 2018 起）", "bottom")
        if ok >= 2 and (pok is None or pok >= 2):
            return "底部确认", f"底部区 + {cnt}，且上一期同样 ≥2（连续 2 期）", "bottom"
        if ok >= 2:
            return "底部区·待确认", f"{cnt}，但上一期只有 {pok} 条，需连续 2 期才升级", "bottom"
        return "底部区·等确认", f"{cnt}，底部区升级需 ≥2 条同时成立", "bottom"
    if av < 3:
        return "中间区（拐点不可评估）", f"{kn} · 只有 {av}/4 条可评估", "mid"
    return "中间区", f"{kn} · {cnt}", "mid"


def mid_reason(p_pb, ppi):
    """中间区 / 减仓区到底卡在哪一项。必须与 tier_of 的分支一一对应。"""
    if p_pb is None:
        return "PB 分位缺失"
    if p_pb < TH_BOT_PB:
        return (f"估值已便宜（分位 {p_pb:.0%}），但出厂价同比 {ppi:+.1f}%"
                f"仍在扩张，价格周期没出清")
    if p_pb < TH_TOP_PB:
        return f"估值分位 {p_pb:.0%}（底部要 <{TH_BOT_PB:.0%}，顶部要 ≥{TH_TOP_PB:.0%}）"
    return (f"估值已贵（分位 {p_pb:.0%}）但出厂价同比 {ppi:+.1f}%，"
            f"价格未确认上行 → 顶部破位后")


def _lag_of(m, src):
    if not src or not m:
        return None
    return (int(m[:4]) - int(src[:4])) * 12 + int(m[5:7]) - int(src[5:7])


def stale_notes(cur):
    out = []
    for key, lab, lim in (("ppi_ref", "白酒PPI", PPI_STALE),
                          ("inv_ref", "产成品存货", INV_STALE),
                          ("cl_ref", "合同负债", FUND_STALE),
                          ("ind_ref", "行业营收/利润", PPI_STALE),
                          ("prod_ref", "白酒产量", 4)):
        src = cur.get(key)
        if src:
            a = _lag_of(cur["m"], src[:7])
            if a is not None and a > lim:
                out.append(f"{lab}数据停在 {src}（已 {a} 个月未更新），按缺失处理")
    return out


# ================= 组装 =================
def build():
    idx = cached("baijiu_index", fetch_index)
    val = cached("baijiu_valuation", fetch_valuation)
    ppi_m = cached("baijiu_ppi", fetch_ppi)
    inv_m = cached("baijiu_inv_yoy", fetch_inv_yoy)
    fund = cached("baijiu_fund", fetch_fund, days=7)
    div_m = cached("baijiu_div_yield", fetch_div_yield)
    # 注意键名要带前缀：cache/bond10y.json 是 pe_ladder / erp_check 在用的
    # **list** 格式（[{"date":..,"debtInterestRate":..}]），本面板要的是
    # {YYYY-MM: 值}，共用同一个键会互相覆盖、格式不兼容
    bond_m = cached("baijiu_bond10y", fetch_bond10)
    price = cached("baijiu_price", fetch_price)
    prod = cached("baijiu_prod", fetch_production)
    fund_hold = cached("baijiu_fund_hold", fetch_fund_hold, days=7)
    indst = cached("baijiu_industry", fetch_industry)
    ind_rev = (indst or {}).get("rev") or {}
    ind_pro = (indst or {}).get("profit") or {}
    prod_v = (prod or {}).get("value") or {}
    prod_y = (prod or {}).get("yoy") or {}

    pb_m = {k: v for k, v in (val.get("pb") or {}).items() if v}
    pe_m = {k: v for k, v in (val.get("pe") or {}).items() if v}

    # ---- 季度财表聚合 ----
    qs = sorted({q for v in fund.values() for q in (v.get("q") or {})})

    def agg(q):
        cl = iv = rv = cs = 0.0
        for v in fund.values():
            r = (v.get("q") or {}).get(q) or {}
            cl += r.get("cl") or 0
            iv += r.get("inv") or 0
            rv += r.get("rev") or 0
            cs += r.get("cash") or 0
        return {"cl": cl, "inv": iv, "rev": rv, "cash": cs}

    aggq = {q: agg(q) for q in qs}

    def cl_cov(q):
        """有合同负债科目的公司集合（2020 年起才有这个科目）"""
        return frozenset(sec for sec, v in fund.items()
                         if ((v.get("q") or {}).get(q) or {}).get("cl"))

    def regime(q):
        """2020 年起执行新收入准则：预收款项 -> 合同负债"""
        return "new" if q >= "2020-03-31" else "old"

    cl_yoy = {}
    for q in qs:
        ly = str(int(q[:4]) - 1) + q[4:]
        # 科目切换前后不能首尾相比：2020 年前是预收款项，之后才是合同负债
        if regime(q) != regime(ly):
            continue
        if ly not in aggq or not aggq[ly]["cl"]:
            continue
        # 用「两期都有数据的公司」求同比：早年覆盖家数会变（14~18 家），
        # 直接比合计值会把覆盖变化算成同比变化
        if q < "2013-03-31":
            continue      # 2013 年以前多数公司还没这个科目，同比噪声太大
        common = cl_cov(q) & cl_cov(ly)
        if len(common) < 14:
            continue
        num = sum((fund[sec]["q"][q] or {}).get("cl") or 0 for sec in common)
        den = sum((fund[sec]["q"][ly] or {}).get("cl") or 0 for sec in common)
        if not den:
            continue
        cl_yoy[q] = num / den - 1

    def stock_ttm(sec, q, field):
        """单家公司的 TTM 值：去年年报 + 本年累计 − 去年同期累计。

        必须按「单家」算再求和：先用合计值做 TTM 会把不同季度覆盖的公司混在一起
        （早年不是 18 家都有数据），分子分母就不是同一批主体了。
        """
        qs_of = (fund.get(sec) or {}).get("q") or {}

        def g(k):
            return (qs_of.get(k) or {}).get(field)

        if q[5:7] == "12":
            return g(q)
        y = int(q[:4])
        # 去年同期必须用同样的月末日：Q1 是 03-31，写成 03-30 会取不到值，
        # 导致每个一季度都算不出 TTM（回款/收入因此少了约 1/4 的样本）
        a, b, c = g(f"{y - 1}-12-31"), g(q), g(f"{y - 1}{q[4:]}")
        if a is None or b is None or c is None:
            return None
        return a + b - c

    cash_rev = {}
    for q in qs:
        # 只统计「收入与收现都齐全」的公司，保证分子分母是同一批主体
        num = den = 0.0
        for sec in fund:
            rv = stock_ttm(sec, q, "rev")
            cv = stock_ttm(sec, q, "cash")
            if not rv or cv is None:
                continue
            num += cv
            den += rv
        if den > 0:
            cash_rev[q] = num / den

    ms = sorted(k for k in idx if k >= "2005-01")
    close_map = {m: idx[m] for m in ms}
    close_of = dict(close_map)

    def asof(series, month, lag=0):
        """取 <= 该月的最后一个观测。

        ⚠ 必须按「年-月」比较，不能直接比日期字符串：
        调用方常传入 "2026-09-31" 这类月末占位，_shift 会把日截掉变成 "2026-09"，
        而 "2026-09-30" <= "2026-09" 为假，会把当季的季报排除掉（约 1/3 的月份取到上一季）。
        """
        limit = _shift(month[:7], -lag)
        ks = sorted(k for k in series if k[:7] <= limit)
        return ks[-1] if ks else None

    # 批价：原箱/散瓶按月取「月末前最后一个观测」
    px = price if isinstance(price, dict) else {}
    px_o = {k: v for k, v in (px.get("原箱") or {}).items()}
    px_s = {k: v for k, v in (px.get("散瓶") or {}).items()}

    def px_at(series, month, back=0):
        limit = _shift(month, -back) + "-31"
        ks = sorted(k for k in series if k <= limit)
        return series[ks[-1]] if ks else None

    D = []
    for m in ms:
        r = {"m": m, "close": close_map.get(m),
             "pb": pb_m.get(m), "pe": pe_m.get(m)}
        # PPI：统计局次月 10 号左右公布，月末决策只能拿到上个月的
        sp = asof(ppi_m, m, 1)
        r["ppi_ref"] = sp
        r["ppi"] = (ppi_m.get(sp) if sp and _lag_of(_shift(m, -1), sp) <= PPI_STALE - 1
                    else None)
        si = asof(inv_m, m, 1)
        r["inv_ref"] = si
        r["inv"] = (inv_m.get(si) if si and _lag_of(_shift(m, -1), si) <= INV_STALE - 1
                    else None)
        # 季报一般滞后 2 个月（4/30、8/31、10/31 披露），取两个月前的报告期
        sq = asof(cl_yoy, _shift(m, -2) + "-31", 0)
        r["cl_ref"] = sq
        r["cl_yoy"] = (cl_yoy.get(sq)
                       if sq and _lag_of(m, sq[:7]) <= FUND_STALE else None)
        sq2 = asof(cash_rev, _shift(m, -2) + "-31", 0)
        r["cash_ref"] = sq2
        r["cash_rev"] = (cash_rev.get(sq2)
                         if sq2 and _lag_of(m, sq2[:7]) <= FUND_STALE else None)
        sr = asof(ind_rev, m, 1)
        r["ind_ref"] = sr
        # 与 PPI 同一套过期规则：停更就和数值一起置空，
        # 否则提示写「按缺失处理」、拐点规则却还在用旧值
        _fresh_ind = sr is not None and _lag_of(m, sr[:7]) <= PPI_STALE
        r["rev_yoy"] = ind_rev.get(sr) if _fresh_ind else None
        r["profit_yoy"] = ind_pro.get(sr) if _fresh_ind else None
        # 基金持股：季报披露滞后约 1 个月，取两个月前的报告期
        sf = asof(fund_hold, _shift(m, -2) + "-31", 0)
        r["fund_ref"] = sf
        # 与合同负债/回款同一套过期规则：季报再旧也不能当当期值（早年季度有缺口）
        _fresh = sf is not None and _lag_of(m, sf[:7]) <= FUND_STALE
        r["fund_pct"] = (fund_hold.get(sf) or {}).get("pct") if _fresh else None
        r["fund_hold"] = (fund_hold.get(sf) or {}).get("hold") if _fresh else None
        sp = asof(prod_v, m, 1)
        r["prod_ref"] = sp
        # 1、2 月统计局不单独出数，最多容忍 4 个月，再久按缺失处理
        # 过期判断与 stale_notes 用同一个基准（都从 m 起算），
        # 原来数值用 m-1、提示用 m，会差一个月：数值还在、提示却说「按缺失处理」
        _fresh_prod = sp is not None and _lag_of(m, sp[:7]) <= 4
        r["prod"] = prod_v.get(sp) if _fresh_prod else None
        r["prod_yoy"] = prod_y.get(sp) if _fresh_prod else None
        r["pj_o"] = px_at(px_o, m)
        r["pj_s"] = px_at(px_s, m)
        _prev_o = px_at(px_o, m, 12)
        r["pj_yoy"] = (r["pj_o"] / _prev_o - 1) if r["pj_o"] and _prev_o else None
        r["div"] = div_m.get(m)
        sb = asof(bond_m, m, 1)
        r["bond_ref"] = sb
        r["bond"] = bond_m.get(sb) if sb else None
        # 分位
        r["p_pb"] = exp_pct(pb_m, m)
        r["p_pe"] = exp_pct(pe_m, m)
        # 未来收益按日历月定位，避免日线断档时算成 23 个月
        tgt = _shift(m, HORIZON)
        r["fwd"] = (close_of[tgt] / r["close"] - 1
                    if tgt in close_of and r["close"] else None)
        D.append(r)
    # 顶部确认要求「当月与上月同时为顶部」，不把首月事后补成已确认
    _prev = None
    for _r in D:
        _t = tier_of(_r["p_pb"], _r["ppi"])[0]
        _r["tier"] = _t
        _r["top_conf"] = (_t == "top" and _prev == "top")
        _prev = _t

    return D, price


def main():
    D, price = build()
    if not D:
        print("\n!! 指数数据为空（数据源不可用且无可用缓存），本次不生成面板")
        return
    cur = D[-1]

    def fn_(v, fmt):
        return format(v, fmt) if v is not None else "—"

    _today = f"{datetime.now():%Y-%m}"
    _pt = "（当月未走完）" if cur["m"] == _today else "（已收盘）"
    print(f"{NAME}  月度 {len(D)} 期  {D[0]['m']} ~ {cur['m']}\n")
    print(f"当前 {cur['m']}{_pt}")
    print(f"  指数      {fn_(cur['close'], '>9.0f')}")
    print(f"  PB        {fn_(cur['pb'], '>9.2f')}   扩张分位 {fn_(cur['p_pb'], '>5.0%')}")
    print(f"  PE(TTM)   {fn_(cur['pe'], '>9.1f')}   扩张分位 {fn_(cur['p_pe'], '>5.0%')}"
          "   （PE 只作参照，不进分档）")
    print(f"  白酒PPI   {fn_(cur['ppi'], '>9.1f')}"
          f"（同比 {fn_(cur['ppi'] - 100 if cur['ppi'] is not None else None, '+.1f')}%）"
          f"  截至 {cur.get('ppi_ref') or '—'}")
    print(f"  存货同比  {fn_(cur['inv'], '>9.1f')}%   截至 {cur.get('inv_ref') or '—'}")
    print(f"  合同负债  {fn_(cur['cl_yoy'] * 100 if cur['cl_yoy'] is not None else None, '>+9.1f')}%"
          f"   截至 {cur.get('cl_ref') or '—'}")
    print(f"  回款/收入 {fn_(cur['cash_rev'] * 100 if cur['cash_rev'] is not None else None, '>9.1f')}%"
          f"   截至 {cur.get('cash_ref') or '—'}")
    print(f"  营收同比  {fn_(cur.get('rev_yoy'), '>+9.1f')}%   利润同比 "
          f"{fn_(cur.get('profit_yoy'), '>+9.1f')}%   截至 {cur.get('ind_ref') or '—'}"
          "   （规上酒饮料制造业，累计口径）")
    print(f"  基金持股  {fn_(cur.get('fund_pct'), '>9.2f')}%  （占板块流通市值）"
          f"  截至 {cur.get('fund_ref') or '—'}")
    print(f"  白酒产量  {fn_(cur.get('prod'), '>9.1f')} 万千升"
          f"（同比 {fn_(cur.get('prod_yoy'), '+.1f')}%）  截至 {cur.get('prod_ref') or '—'}")
    if cur.get("pj_o"):
        print(f"  飞天批价  原箱 {cur['pj_o']:.0f}  散瓶 {cur['pj_s']:.0f}"
              f"  同比 {fn_(cur['pj_yoy'] * 100 if cur['pj_yoy'] is not None else None, '+.1f')}%"
              f"  对合同价 {PRICE_CONTRACT:.0f} 溢价 {cur['pj_o'] / PRICE_CONTRACT - 1:+.0%}")
    if cur.get("pb") is None:
        print("  !! 当月 PB 缺失（乐咕可能未更新到本月），分位按缺失处理")
    ky, kn = tier_of(cur["p_pb"], cur["ppi"])
    print(f"  当前档位  {kn}")
    _fl = inflection_flags(D, cur["m"])
    _ok = sum(1 for _n, f, _d in _fl if f)
    _av = sum(1 for _n, f, _d in _fl if f is not None)
    print(f"  拐点确认  {_ok}/{_av} 项满足")
    _vl, _vd, _ = verdict(D, cur["m"])
    print(f"  引擎结论  {_vl}　（{_vd}）")
    for _n, f, _d in _fl:
        _mark = "✓" if f else ("✗" if f is False else "—")
        print(f"      {_mark} {_n:<6}{_d}")
    for _n in stale_notes(cur):
        print(f"  ⚠ {_n}")

    # ---- 按档位统计 ----
    idx_map = {d["m"]: i for i, d in enumerate(D)}

    def tier_segs(key):
        hits = [d for d in D if eff_tier(d) == key]
        out = []
        for d in hits:
            if out and _mi(d["m"]) - _mi(out[-1][-1]["m"]) == 1:
                out[-1].append(d)
            else:
                out.append([d])
        return out

    def seg_perf(sg):
        """段首起算 24 个日历月收益 + 进入后最大回撤"""
        i = idx_map[sg[0]["m"]]
        end_m = _shift(sg[0]["m"], HORIZON)
        full = end_m in idx_map
        j = idx_map[end_m] if full else len(D) - 1
        c0 = D[i]["close"]
        if not c0:
            return None, None, full
        return ((D[j]["close"] / c0 - 1) if full else None,
                min(D[k]["close"] for k in range(i, j + 1)) / c0 - 1, full)

    print("\n【按档位统计（未来 24 个月，仅作参考）】")
    for key in ("bottom", "mid", "reduce", "top"):
        segs = tier_segs(key)
        nm = TIER_NAMES[key]
        vals = [d["fwd"] for sg in segs for d in sg if d["fwd"] is not None]
        if len(vals) < 4:
            print(f"  {nm:<8}样本不足（n={len(vals)}）")
            continue
        v = sorted(vals)
        print(f"  {nm:<8}n={len(vals):<4} 中位 {_median(v) * 100:>+7.1f}%  "
              f"最差 {min(v) * 100:>+7.1f}%   共 {len(segs)} 段")
        for sg in segs:
            ret, mdd, full = seg_perf(sg)
            span = len(D) - 1 - idx_map[sg[0]["m"]]
            if full and ret is not None:
                rt, head = f"{ret * 100:>+8.1f}%", "段首后24月"
            else:
                rt, head = f"未满(仅{span}月)", "段首后收益"
            md = "—" if mdd is None else ("0.0%" if mdd >= -0.00005
                                          else f"{mdd * 100:.1f}%")
            print(f"      {sg[0]['m']}~{sg[-1]['m']}  {len(sg):>3}月  "
                  f"{head} {rt}   {'期间' if full else '至今'}最大回撤 {md}")

    fn = f"baijiu_panel_{datetime.now():%Y%m%d_%H%M%S}.png"
    draw(D, cur, os.path.join(OUT, fn), price)


def draw(D, cur, path, price=None):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.ticker import FuncFormatter
    except ImportError:
        print("\n!! 未安装 matplotlib")
        return
    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC",
                                       "Arial Unicode MS", "STHeiti", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False

    fig = plt.figure(figsize=(15, 19.6))
    outer = fig.add_gridspec(6, 1,
                             height_ratios=[1.05, 0.92, 0.62, 0.56, 0.46, 0.66],
                             hspace=0.33)
    ax3 = fig.add_subplot(outer[0])                  # ① 指数走势
    ax1 = fig.add_subplot(outer[1], sharex=ax3)      # ② 估值 × 价格
    ax6 = fig.add_subplot(outer[2])                  # ③ 飞天批价（单独横轴，2021 起）
    ax4 = fig.add_subplot(outer[3], sharex=ax3)      # ④ 库存 / 回款
    ax5 = fig.add_subplot(outer[4])                  # ⑤ 拐点灯与辅助
    ax2 = fig.add_subplot(outer[5])                  # ⑥ 档位与结论
    fig.subplots_adjust(left=0.072, right=0.845, top=0.900, bottom=0.032)

    xs = list(range(len(D)))
    ppb = [d["p_pb"] for d in D]

    # ---- ② 估值分位（左轴） + PPI 同比（右轴）----
    ax1.axhspan(0, TH_BOT_PB * 100, color="#1B7A3F", alpha=0.10, zorder=0)
    ax1.axhspan(TH_TOP_PB * 100, 100, color="#C0392B", alpha=0.08, zorder=0)
    ax1.axhline(50, color="#888", lw=1.0, ls="--", zorder=2)
    i1 = [i for i in xs if ppb[i] is not None]
    ax1.plot(i1, [ppb[i] * 100 for i in i1], color="#C0392B", lw=2.2,
             label="PB 扩张分位（越低＝越便宜）", zorder=6)
    ax1.set_ylim(0, 104)
    ax1.set_ylabel("PB 扩张分位（%）", fontsize=10.5, color="#C0392B")
    ax1.tick_params(axis="y", labelsize=9, colors="#C0392B")
    ax1.grid(alpha=0.13, ls=":")


    ax1.set_title(
        f"② 估值 × 价格：PB 扩张分位（左）· 白酒 PPI 同比（右）　｜　"
        f"底部区 PB<{TH_BOT_PB:.0%} & PPI<{TH_PPI:.0f}｜"
        f"顶部确认 PB≥{TH_TOP_PB:.0%} & PPI≥{TH_PPI:.0f}（且连续 2 月）",
        fontsize=11.6, loc="left", pad=8, fontweight="bold")

    ax1b = ax1.twinx()
    pl = [d["ppi"] for d in D]
    i2 = [i for i in xs if pl[i] is not None]
    ax1b.plot(i2, [pl[i] for i in i2], color="#D68910", lw=2.0, zorder=5,
              label="白酒 PPI 同比（上年同月=100）")
    ax1b.axhline(TH_PPI, color="#D68910", lw=1.1, ls="--", alpha=0.75, zorder=3)
    ax1b.set_ylabel("白酒 PPI（上年同月=100）", fontsize=10.2, color="#D68910")
    ax1b.tick_params(axis="y", labelsize=9, colors="#D68910")
    lo = min([x for x in pl if x is not None], default=95) - 1
    hi = max([x for x in pl if x is not None], default=103) + 1
    ax1b.set_ylim(min(lo, TH_PPI - 2), max(hi, TH_PPI + 2))

    # 不用 legend：两条线各自贴在线首，避免在图例区互相压住
    if i1:
        ax1.text(i1[0] + 0.8, ppb[i1[0]] * 100 + 5.5, "PB 扩张分位",
                 fontsize=8.4, color="#C0392B", fontweight="bold")
    if i2:
        ax1b.text(i2[0] + 0.8, pl[i2[0]] + 0.75, "白酒 PPI 同比",
                  fontsize=8.4, color="#D68910", fontweight="bold")

    # 右侧当前值标签（两条标签各自落在自己的轴上，左边标分位、右边标 PPI）
    if cur.get("p_pb") is not None:
        ax1.plot([len(D) - 1], [cur["p_pb"] * 100], marker="o", ms=9, mfc="white",
                 mec="#C0392B", mew=2.3, zorder=8)
    if cur.get("ppi") is not None:
        ax1b.plot([len(D) - 1], [cur["ppi"]], marker="o", ms=9, mfc="white",
                  mec="#D68910", mew=2.3, zorder=8)

    ticks, labs, seen = [], [], set()
    for i, d in enumerate(D):
        y = d["m"][:4]
        if y not in seen and int(y) % 2 == 0 and d["m"][5:7] <= "03":
            seen.add(y)
            ticks.append(i)
            labs.append(y)
    ax1.set_xlim(0, len(D) + 18)
    ax1.set_xticks(ticks)
    ax1.set_xticklabels(labs, fontsize=9)

    # ---- ③ 飞天茅台批价 ----
    po = [d.get("pj_o") for d in D]
    ps = [d.get("pj_s") for d in D]
    io_ = [i for i in xs if po[i] is not None]
    is_ = [i for i in xs if ps[i] is not None]
    if io_:
        ax6.plot(io_, [po[i] for i in io_], color="#C0392B", lw=1.9, zorder=6,
                 label="飞天原箱（散瓶见下）")
    if is_:
        ax6.plot(is_, [ps[i] for i in is_], color="#D68910", lw=1.6, zorder=5)
    if io_ or is_:
        ax6.axhline(PRICE_CONTRACT, color="#555", lw=1.0, ls="--", zorder=3)
        ax6.text(len(D) * 0.012, PRICE_CONTRACT + 60,
                 f"合同价 {PRICE_CONTRACT:.0f}（2026-03 起），线在下方即为倒挂",
                 fontsize=8.2, color="#555", va="bottom")
        ax6.set_ylabel("元/瓶", fontsize=10)
        ax6.tick_params(labelsize=9)
        ax6.grid(alpha=0.13, ls=":")
        for ser, col, nm in ((po, "#C0392B", "原箱"), (ps, "#D68910", "散瓶")):
            ii = [i for i in xs if ser[i] is not None]
            if not ii:
                continue
            ax6.plot([ii[-1]], [ser[ii[-1]]], marker="o", ms=8, mfc="white",
                     mec=col, mew=2.2, zorder=8)
            _dy = 70 if nm == "原箱" else -70
            ax6.annotate(f"{nm} {ser[ii[-1]]:.0f}",
                         xy=(ii[-1], ser[ii[-1]]),
                         xytext=(len(D) + 1.6, ser[ii[-1]] + _dy),
                         textcoords="data", fontsize=9, color=col,
                         fontweight="bold", ha="left", va="center",
                         annotation_clip=False, clip_on=False,
                         arrowprops=dict(arrowstyle="-", color=col, lw=1.0,
                                         shrinkA=0, shrinkB=2))
        _prem = (po[io_[-1]] / PRICE_CONTRACT - 1) if io_ else None
        _yoy = cur.get("pj_yoy")
        _t = "③ 飞天茅台批价（原箱/散瓶，元/瓶）"
        if _prem is not None:
            _t += f"　｜　对合同价溢价 {_prem:+.0%}"
        if _yoy is not None:
            _t += f"　同比 {_yoy:+.1%}"
        _t += "　（2021-08 起双月锚点、2026-01 起逐日；2014 那轮无覆盖）"
        ax6.set_title(_t, fontsize=11.4, loc="left", pad=8, fontweight="bold")
        # 批价只有 2021 年之后的数据，单独横轴，别让 2/3 的面板空着
        _start = min(io_[0] if io_ else len(D) - 60,
                     is_[0] if is_ else len(D) - 60) - 3
        ax6.set_xlim(_start, len(D) + 18)
        _tk, _lb, _seen = [], [], set()
        for i, d in enumerate(D):
            y = d["m"][:4]
            if i >= _start and y not in _seen and d["m"][5:7] <= "03":
                _seen.add(y)
                _tk.append(i)
                _lb.append(y)
        ax6.set_xticks(_tk)
        ax6.set_xticklabels(_lb, fontsize=9)
        ax6.tick_params(labelbottom=True)

    # ---- ④ 库存（左） / 回款（右）----
    ax4.axhline(0, color="#888", lw=1.0, ls="--", zorder=2)
    iv = [d["inv"] for d in D]
    ii = [i for i in xs if iv[i] is not None]
    if ii:
        ax4.plot(ii, [iv[i] for i in ii], color="#2E86C1", lw=1.9, zorder=5,
                 label="产成品存货同比（%）")
        ax4.set_ylabel("产成品存货同比（%）", fontsize=10, color="#2E86C1")
        ax4.tick_params(axis="y", labelsize=9, colors="#2E86C1")
        ax4.plot([ii[-1]], [iv[ii[-1]]], marker="o", ms=8, mfc="white",
                 mec="#2E86C1", mew=2.2, zorder=7)
    ax4.grid(alpha=0.13, ls=":")
    ax4b = ax4.twinx()
    cy = [d["cl_yoy"] for d in D]
    jj = [i for i in xs if cy[i] is not None]
    if jj:
        ax4b.plot(jj, [cy[i] * 100 for i in jj], color="#8E44AD", lw=1.9,
                  zorder=6, label="合同负债同比（%）")
        ax4b.axhline(0, color="#8E44AD", lw=0.9, ls=":", alpha=0.6)
        ax4b.set_ylabel("合同负债同比（%）", fontsize=10, color="#8E44AD",
                        labelpad=2)
        ax4b.yaxis.set_label_coords(1.045, 0.5)
        ax4b.tick_params(axis="y", labelsize=9, colors="#8E44AD")
        _cy = [v * 100 for v in cy if v is not None]
        ax4b.set_ylim(min(-10, min(_cy) - 8), max(30, max(_cy) + 12))
        ax4b.plot([jj[-1]], [cy[jj[-1]] * 100], marker="o", ms=8, mfc="white",
                  mec="#8E44AD", mew=2.2, zorder=7)
    h1, l1 = ax4.get_legend_handles_labels()
    h2, l2 = ax4b.get_legend_handles_labels()
    ax4.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=8.6, framealpha=0.94)
    ax4.set_title(
        "④ 库存与回款：产成品存货同比（左，行业口径）"
        + (f" 当前 {iv[ii[-1]]:+.1f}%" if ii else "")
        + "· 合同负债同比（右，渠道蓄水池）"
        + (f" 当前 {cy[jj[-1]] * 100:+.0f}%" if jj else ""),
        fontsize=11.6, loc="left", pad=8, fontweight="bold")
    ax4.tick_params(labelbottom=False)
    ax4.set_xlim(0, len(D) + 18)

    # ---- ⑤ 拐点灯 / 辅助指标 ----
    def aux_rows():
        rows = []
        # 批价
        if cur.get("pj_o"):
            yb, sb = cur["pj_o"], cur.get("pj_s")
            prem = yb / PRICE_CONTRACT - 1
            rows.append(("飞天批价（原箱）", f"{yb:.0f} 元",
                         f"对合同价 {PRICE_CONTRACT:.0f} 溢价 {prem:+.0%}"
                         + (f" · 同比 {cur['pj_yoy']:+.0%}" if cur.get("pj_yoy") is not None else ""),
                         "#1B7A3F" if prem > 0.2 else "#C0392B"))
            if sb:
                rows.append(("飞天批价（散瓶）", f"{sb:.0f} 元",
                             f"散瓶对原箱折价 {sb / yb - 1:+.1%}（历史上正常 50~100 元）",
                             "#333333"))
        # 行业营收/利润（报表出清）
        if cur.get("rev_yoy") is not None:
            _t = f"营收 {cur['rev_yoy']:+.1f}%"
            if cur.get("profit_yoy") is not None:
                _t += f" / 利润 {cur['profit_yoy']:+.1f}%"
            rows.append(("规上酒饮茶 营收/利润", _t,
                         f"{cur['ind_ref']} · 累计同比 · 降幅收窄＝报表出清",
                         "#1B7A3F" if cur["rev_yoy"] > 0 else "#C0392B"))
        # 基金持股（筹码）
        if cur.get("fund_pct") is not None:
            _ser = [d["fund_pct"] for d in D if d.get("fund_pct") is not None
                    and d["m"] >= "2016-01"]
            _pct = sum(1 for x in _ser if x <= cur["fund_pct"]) / len(_ser) if _ser else None
            _sub = f"{cur['fund_ref']}"
            if _pct is not None:
                _sub += f" · 2016 以来分位 {_pct:.0%}"
            rows.append(("基金持股占流通市值", f"{cur['fund_pct']:.2f}%", _sub,
                         "#1B7A3F" if (_pct is not None and _pct <= 0.30) else
                         "#C0392B" if (_pct is not None and _pct >= 0.70) else "#333333"))
        # 股息率与利差
        if cur.get("div") and cur.get("bond"):
            spread = cur["div"] - cur["bond"]
            rows.append(("股息率 − 10Y 国债", f"{cur['div']:.2f}% − {cur['bond']:.2f}%",
                         f"利差 {spread:+.2f}pct · 股息率取申万白酒Ⅱ(801125)、国债滞后1月",
                         "#1B7A3F" if spread > 1.5 else "#333333"))
        # 回款质量
        if cur.get("cash_rev"):
            rows.append(("销售收现 / 营业收入", f"{cur['cash_rev'] * 100:.0f}%",
                         f"TTM 口径 · 截至 {cur['cash_ref']} · <100% 说明收入靠赊销或压货",
                         "#1B7A3F" if cur["cash_rev"] >= 1.0 else "#C0392B"))
        # 产量：统计局「工业主要产品产量」目录（cid 见 fetch_production）
        if cur.get("prod") is not None:
            _py = cur.get("prod_yoy")
            rows.append(("白酒产量（折65度）", f"{cur['prod']:.1f} 万千升",
                         f"同比 {_py:+.1f}%（{cur['prod_ref']}）· 供给仍在收缩"
                         if _py is not None else f"{cur['prod_ref']} · 同比缺失",
                         "#1B7A3F" if (_py or 0) < 0 else "#C0392B"))
        else:
            rows.append(("白酒产量（折65度）", "—", "统计局接口未返回", "#999999"))
        # PE 背离
        if cur.get("p_pe") is not None and cur.get("p_pb") is not None:
            gap = cur["p_pe"] - cur["p_pb"]
            rows.append(("PE 分位 − PB 分位", f"{cur['p_pe']:.0%} − {cur['p_pb']:.0%}",
                         f"差 {gap * 100:+.0f}pct · 盈利塌陷时 PE 分位失真，"
                         "以 PB 为准", "#C0392B" if gap > 0.15 else "#333333"))
        return rows

    def aux_table(ax, rows):
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.axis("off")
        ax.set_title("⑤ 拐点灯与辅助指标（不进分档公式，只做确认）",
                     fontsize=11, loc="left", pad=8, fontweight="bold")
        if not rows:
            ax.text(0.02, 0.5, "无数据", fontsize=9, color="#999999", va="center")
            return
        step = min(0.19, 0.84 / max(len(rows), 1))
        y = 0.90
        for nm, val, sub, col in rows:
            ax.text(0.02, y, nm, fontsize=9.8, color="#555555", va="center")
            ax.text(0.275, y, val, fontsize=10.2, color=col, fontweight="bold",
                    va="center")
            ax.text(0.50, y, sub, fontsize=8.8, color="#888888", va="center")
            y -= step

    # ---- ⑤ 结论 ----
    def conclusion(ax):
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.axis("off")

        def fv(v, fmt, alt="—"):
            return format(v, fmt) if v is not None else alt

        rows = [("h", "当前所处档位"),
                ("r", "PB 扩张分位", fv(cur.get("p_pb"), ".0%"),
                 f"底部区要 <{TH_BOT_PB:.0%}｜顶部要 ≥{TH_TOP_PB:.0%}"),
                ("r", "白酒 PPI 同比",
                 (f"{cur['ppi'] - 100:+.1f}%" if cur.get("ppi") is not None else "—")
                 + (f"（{cur['ppi_ref']}）" if cur.get("ppi_ref") else ""),
                 f"口径：{TH_PPI:.0f} 以上＝提价能力仍在"),
                ("r", "产成品存货同比",
                 fv(cur.get("inv"), "+.1f") + "%", "2018 年起才有（统计局月度）"),
                ("r", "合同负债同比",
                 fv(cur.get("cl_yoy") * 100 if cur.get("cl_yoy") is not None else None,
                    "+.1f") + "%",
                 f"18 家公司合计 · {cur.get('cl_ref') or '—'}")]
        y = 0.97
        for row in rows:
            if row[0] == "h":
                ax.text(0.02, y, row[1], fontsize=11.5, fontweight="bold",
                        color="#333333", va="top")
                y -= 0.125
            else:
                ax.text(0.02, y, row[1], fontsize=10.2, color="#555555", va="top")
                ax.text(0.235, y, row[2], fontsize=10.2, fontweight="bold",
                        color="#111111", va="top")
                ax.text(0.36, y, row[3], fontsize=9.2, color="#777777", va="top")
                y -= 0.105

        _vl, _vd, _tk = verdict(D, cur["m"])
        col = {"bottom": "#1B7A3F", "top": "#8E44AD",
               "reduce": "#C0392B", "mid": "#666666", "na": "#999999"}[_tk]
        ax.text(0.02, y - 0.02, "结论（规则引擎，按优先级）", fontsize=11,
                fontweight="bold", color="#444444", va="top")
        ax.text(0.02, y - 0.13, _vl, fontsize=18.5, fontweight="bold", color=col,
                va="top")
        _seg = ""
        _kk = eff_tier(cur)
        _s0 = len(D) - 1
        while _s0 - 1 >= 0 and eff_tier(D[_s0 - 1]) == _kk:
            _s0 -= 1
        _e0 = D[_s0]["close"]
        if _e0 and cur.get("close"):
            _seg = (f"\n本段 {D[_s0]['m']} 进入：{cur['close'] / _e0 - 1:+.1%}"
                    f"（最深 {min(x['close'] for x in D[_s0:]) / _e0 - 1:+.1%}）")
        ax.text(0.02, y - 0.255, _vd + _seg, fontsize=9.0, color="#777777",
                va="top", linespacing=1.5)

        # 拐点确认计数器（四条规则，见 inflection_flags）
        _fl = inflection_flags(D, cur["m"])
        _ok = sum(1 for _n, f, _d in _fl if f)
        _av = sum(1 for _n, f, _d in _fl if f is not None)
        _col = "#1B7A3F" if _ok >= 2 else "#C0392B"
        ax.text(0.52, y - 0.02, "拐点确认", fontsize=10.5, fontweight="bold",
                color="#444444", va="top")
        ax.text(0.625, y - 0.045, f"{_ok}/{_av}", fontsize=21, fontweight="bold",
                color=_col, va="top")
        ax.text(0.725, y - 0.075, "条满足\n底部区需 ≥2", fontsize=8.6,
                color="#777777", va="top", linespacing=1.35)
        ly = y - 0.215
        for _n, _f, _d in _fl:
            _mk = "✓" if _f else ("✗" if _f is False else "—")
            _c = "#1B7A3F" if _f else ("#C0392B" if _f is False else "#999999")
            ax.text(0.52, ly, _mk, fontsize=9.6, color=_c, fontweight="bold", va="top")
            ax.text(0.545, ly, _n, fontsize=9.2, color="#555555", va="top")
            ax.text(0.625, ly, _d, fontsize=8.0, color="#888888", va="top")
            ly -= 0.072

        # 失效提示
        _extras = stale_notes(cur)
        _yn = ly - 0.02
        for _e in _extras[:2]:
            ax.text(0.02, _yn, "※ 注意：" + _e, fontsize=8.8, color="#B22222",
                    va="top", fontweight="bold")
            _yn -= 0.085
        ax.text(0.02, _yn, "※ 批价无公开长历史，只做当前值展示；估值底历史上领先批价底约 10 个月",
                fontsize=8.8, color="#B22222", va="top", fontweight="bold")
        ax.set_title("⑥ 当前档位与结论（底部区 / 中间区 / 减仓区 / 顶部确认）",
                     fontsize=11, loc="left", pad=8, fontweight="bold")

    aux_table(ax5, aux_rows())
    conclusion(ax2)

    # ---- ① 指数走势 + 档位底色 ----
    cl = [d["close"] for d in D]
    for i, d in enumerate(D):
        k = eff_tier(d)
        if k == "bottom":
            ax3.axvspan(i - 0.5, i + 0.5, color="#1B7A3F", alpha=0.24, lw=0, zorder=0)
        elif k == "top":
            ax3.axvspan(i - 0.5, i + 0.5, color="#8E44AD", alpha=0.22, lw=0, zorder=0)
        elif k == "reduce":
            ax3.axvspan(i - 0.5, i + 0.5, color="#C0392B", alpha=0.10, lw=0, zorder=0)
    # 减仓区已知误报：2020-06~2021-01（其后 +77%）—— 直接在图上标出来，
    # 不靠读者翻文档；这一段是「估值贵 + 出厂价未起，但流动性推着涨」的典型
    _fi = [i for i, d in enumerate(D) if d["m"] in ("2020-06", "2021-01")]
    if len(_fi) == 2 and cl:
        ax3.annotate("减仓区已知误报\n（其后 +77%）",
                     xy=((_fi[0] + _fi[1]) / 2, min(cl) * 1.08),
                     ha="center", va="bottom", fontsize=7.4, color="#C0392B",
                     zorder=6, bbox=dict(boxstyle="round,pad=0.25", fc="white",
                                         ec="#C0392B", alpha=0.9, lw=0.6))
    ax3.plot(xs, cl, color="#8E44AD", lw=2.0, zorder=5)
    ax3.set_yscale("log")
    ax3.yaxis.set_major_formatter(FuncFormatter(
        lambda v, _: f"{v/1000:.0f}k" if v >= 1000 else f"{v:.0f}"))
    ax3.set_ylabel("中证白酒指数（对数）", fontsize=10.5, color="#8E44AD")
    ax3.tick_params(labelsize=8.5, colors="#8E44AD")
    ax3.grid(alpha=0.13, ls=":")
    ax3.tick_params(labelbottom=False)
    ax3.set_title("① 中证白酒指数走势　｜　绿底=底部区　红底=减仓区　紫底=顶部确认"
                  "　（2014 年前无分行业 PPI，不判档 → 白底）",
                  fontsize=11, loc="left", pad=10, fontweight="bold")
    ax3.set_xlim(0, len(D) + 18)
    ax3.plot([xs[-1]], [cl[-1]], marker="o", ms=8, mfc="white", mec="#8E44AD",
             mew=2.2, zorder=7)
    _hi = max((c, i) for i, c in enumerate(cl) if c)
    ax3.annotate(f"历史高点 {_hi[0]:.0f}（{D[_hi[1]]['m']}）",
                 xy=(_hi[1], _hi[0]), xytext=(_hi[1] + 7, _hi[0] * 0.42),
                 textcoords="data", fontsize=8.4, color="#8E44AD",
                 fontweight="bold", ha="left",
                 arrowprops=dict(arrowstyle="->", color="#8E44AD", lw=0.9))

    # ---- 标题 ----
    fig.text(0.5, 0.963, "白酒 · 周期位置判断（PB 估值 × 白酒 PPI 价格周期）",
             ha="center", fontsize=19, fontweight="bold")

    def _f(v, fmt):
        return "—" if v is None else format(v, fmt)

    _ky, _kn = eff_tier(cur), TIER_NAMES[eff_tier(cur)]
    _tv = sorted(d["fwd"] for d in D
                 if eff_tier(d) == _ky and d["fwd"] is not None)
    _hint = (f"{_kn} · 同类历史 {len(_tv)} 个月中位 {_median(_tv) * 100:+.1f}%"
             if len(_tv) >= 4 else _kn)
    # 本段（当前档位连续区间）的浮盈与最深回撤：历史中位会被未走完的这段掩盖
    _si = len(D) - 1
    while _si - 1 >= 0 and eff_tier(D[_si - 1]) == _ky:
        _si -= 1
    _ent, _lowv = D[_si]["close"], min(x["close"] for x in D[_si:])
    if _ent and cur.get("close"):
        _hint += (f"　｜　本段 {D[_si]['m']} 进入 {cur['close'] / _ent - 1:+.1%}"
                  f"（最深 {_lowv / _ent - 1:+.1%}）")
    fig.text(0.5, 0.941,
             f"PB {_f(cur.get('pb'), '.2f')}（分位 {_f(cur.get('p_pb'), '.0%')}） × "
             f"白酒PPI {_f(cur.get('ppi'), '.1f')}"
             f"（同比 {_f(cur['ppi'] - 100 if cur.get('ppi') is not None else None, '+.1f')}%"
             f"，{cur.get('ppi_ref') or '—'}）　→　{_hint}",
             ha="center", fontsize=12, color="#B22222", fontweight="bold")
    fig.text(0.072, 0.010,
             "数据：中证指数 399997 + 乐咕乐股 PB + 统计局 酒饮料PPI（滞后1月）+ 东方财富 财表（18家）｜"
             "分位＝扩张分位（最少 60 月）｜PE 不参与分档（盈利塌陷时分位失真）｜"
             f"未来收益 {HORIZON} 个月｜生成 {datetime.now():%Y-%m-%d %H:%M}",
             fontsize=8, color="#999999")

    os.makedirs(OUT, exist_ok=True)
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)
    print(f"\n图已生成 {path}")


if __name__ == "__main__":
    main()
