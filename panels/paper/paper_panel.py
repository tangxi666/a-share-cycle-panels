#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
造纸 · 周期顶底状态监控（PB 分位 × 造纸PPI 分位）

用途
  判断行业处在「底部区 / 中间区」的哪一段，以及是否具备顶部特征。
  不做"抄底/逃顶"的点位判断——造纸是弱弹性行业，2010 年以来任意一个月之后
  24 个月的无条件中位收益是 −3.0%（2020 年以来更差，−8.4%），底部的超额收益
  本来就有限。

为什么选造纸（在 10 个周期行业候选里筛出来的）
  PB 分位          24月 ρ ≈ −0.36
  造纸PPI 分位      24月 ρ ≈ −0.49  ← 第二维很强，和化工(≈−0.56)一个量级
  出清速度          11 个月         ← 高炉要 3-5 年，纸机可以停机，出清快
  地产绑定          弱             ← 文化纸看出版办公、包装纸看消费出口，不看新房

  符号约定：ρ = 分位与未来 24 月收益的 Spearman 秩相关，负号＝"分位越低、未来收益越高"。
  旧版把这里的负号写成了正号（+0.364 / +0.652），与五档表方向相反，已修正；
  图上现在是现算现印，不会再和表打架。

  对比被淘汰的候选（ρ 为绝对值，未复核，仅作横向量级参考）
    养殖业    PB ρ ≈ −0.17，但五档全为负 —— 长期跑输，PB 无效
    白色家电   PB ρ ≈ −0.26，五档乱
    电力      PB ρ ≈ −0.59（最强）但出清 44 个月，且本质是"煤电剪刀差"不是库存周期
    农产品加工 PB ρ ≈ −0.53 但第二维 PPI ρ 为负，组不成刻度尺
    乘用车/商用车/航运港口 —— 2021-12 起仅 61 个月，样本不足

区间判定（正式结论只用这一条）
  底部区：PB 分位 < 33% 且 PPI 分位 < 50%
  中间区：其余
  顶部区：PB 分位 ≥ 50% 且 PPI 分位 ≥ 67% —— 只做图上紫色标注，不参与结论。
          覆盖 6 段 / 4 段独立行情，其中已满 24 个月的只有 3 段；且 2016-04 那次
          提前 17 个月进入、之后还涨 11.3%。样本不足以支撑规则。

  底部区历史（2005-01~2026-12，含发布滞后对齐）
    8 段；满 24 月的 8 段里 1 段为负；段首 24 月中位 +7.9%；独立行情 4 段（均已满 24 月）。
  顶部区历史（仅标注用）
    6 段；满 24 月的 5 段里 4 段为负；段首 24 月中位 −29.8%；
    独立行情 4 段，其中已满 24 个月的只有 3 段 —— 这也是它只做标注的原因。

五档（PB 分位 → 未来 24 月）
  0-20%   +22.9%  n=53
  20-40%   +3.8%  n=37
  40-60%  -14.4%  n=54
  60-80%  -17.4%  n=31
  80-100%  -4.4%  n=30

  n 是"重叠观测月数"，不是独立样本：相邻样本共享 23 个月前瞻窗口，同一格往往只对应
  1-3 段行情。24 月分块 bootstrap 后，PB 分位的 ρ 区间是 [−0.70, −0.03]，勉强排除 0；
  这不是"很显著"，只是"方向还在"。

  80-100% 档只有 −4.4%，不代表 PB 认顶无效。把指数 ±12 月局部极值当拐点后：
    顶部分位均值 71%，底部分位均值 15%，差 +57% → PB 分位区分顶底是有效的刻度。
  弱的是"识别出顶部"到"顶部后 24 个月一定亏"这一跳：顶部之后常有反弹，
  绝对收益不稳。状态判断和收益预测是两件事，别混用。

口径
  PB：申万宏源 二级行业指数 801143（2005-01 起，264 个月）
  造纸PPI：国家统计局 V2.0，2007-01 起 239 个月
           ⚠ 2007-01~2013-12 用的行业名是「造纸及纸制品业」（及），
             2014 起才是「造纸和纸制品业」（和），两个分区不同 cid，必须分别匹配。
  纸浆期货：上海期货交易所 SP0 主力连续，新浪期货（2018-11 起），仅作成本端验证
  分位：滚动窗口 60 个月 + 当月（61 个点，至少 36 个点才出值）
  未来收益：造纸指数，按日历月 +24 定位（不是数组行号，断档时不会悄悄变成 25 个月）

  发布滞后对齐：统计局数据月 m 的数值在 m+1 月内才公布，而指数取月末值，所以
  月末观测时"当时确实拿得到"的最新数据月是 k-1。三个来源统一滞后 1 个月（LAG_*）。
  对齐 + 滚动分位已抽成 align_series() / rolling_pct() / aligned_pct()，
  所有月度来源走同一条路径——曾因漏掉滞后把分段锚点整体算早 1 个月。

面板④：底部必要条件（辅助展示，不参与结论）
  ① 库存见底      产成品存货同比 —— 分位低 且 不再累积
  ② 供给收缩确认   固定资产投资额累计增长 —— 分位低 且 连续 3 个"实际数据月"
  ③ 浆价止跌回升   SP0 纸浆期货 —— 3 月动量 > 0
  回测不支持：
    ① 满 24 月的 3 段里 2 段为负（−20.2% / −7.0% / +8.6%）
    ② 只有 2 段、且都没有 24 月前瞻，无法验证
    ③ 满 24 月的 13 段里 8 段为负，中位 −10.8%，比无条件的 −3.0% 还差

已排除的候选维度（跑过回测，别再重复试）
  ROE 分位（= PB/PE 反算，2005 起全历史）：单独无效（ρ=−0.12，区间跨 0），
  与 PB 组合反而更差（ρ 降到 −0.10），ROE 动量也不显著；顶底判别力仅 +7%。
  机制上 ROE 滞后股价拐点，且 PB=ROE×PE 是恒等式，提供不了独立第二维。
  详见 paper_roe_backtest.py。

维护注意
  每个统计局 cid 只装它自己声明的月份区间（见 PPI_SEGS）。统计局给新年份新开分区后，
  必须补一行 cid；否则数据会停在旧月份。
  缓存：按自然日失效（当天写过就复用，跨天重拉）；重拉时按 key 与旧缓存合并，
  "新数据变短不覆盖、缺的月份沿用旧值"，所以某一段请求失败不会让那几年从缓存里消失。
  新鲜度：任一来源落后超过 STALE_LIMITS 就告警并关闭结论位；指数另查"离当前月"，
  否则申万接口一挂住、指数冻结，统计局来源永远只落后 1 个月，守卫永不触发。

用法
  ../cyb_div_ratio/.venv/bin/python paper_panel.py
"""

import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from collections import namedtuple
from datetime import date, datetime

CODE = "801143"
NAME = "造纸"
HORIZON = 24

# 三档阈值：只有这一份，终端表格与图上共用
E3 = [0.0, 1 / 3, 2 / 3, 1.0001]
B3 = ["低位", "中位", "高位"]

# 发布滞后（月）：指数取月末值，而统计局数据月 m 的数值在 m+1 月内才公布
# （造纸PPI 约 9 日、固投约 15 日、产成品存货随工业经济效益月报月末），
# 所以月末观测时"当时确实拿得到"的最新数据月是 k-1。滞后 0 会前视偏差。
# 若某次发布推迟，pick() 会自动落到更早的那个月，不需要额外处理。
LAG_PPI = 1        # 造纸PPI
LAG_INV = 1        # 产成品存货
LAG_CAP = 1        # 固定资产投资

# 数据过期容忍度（月）。必须分源设置：
#   指数    2 —— 相对"当前月"
#   造纸PPI 2 —— 全样本落后恒为 1，给 1 个月缓冲就够
#   存货/固投 3 —— 1-2 月合并发布、3 月下旬才公布，3 月中旬运行时最新只到上年
#                  12 月，相对当前月落后 3 个月。统一设 2 的话每年 3 月必然误报。
STALE_LIMITS = {"指数": 2, "造纸PPI": 2, "存货": 3, "固投": 3}

# 区间判定：底部区进入正式结论；顶部区只做图上标注，不进结论
# （独立行情 4 段，其中已走完 24 个月的只有 3 段，样本不足以支撑规则）
ZONE_BOTTOM = (1 / 3, 0.5)     # PB分位 < 33% 且 PPI分位 < 50%
ZONE_TOP = (0.5, 2 / 3)        # PB分位 >= 50% 且 PPI分位 >= 67%

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
CACHE = os.path.join(HERE, "cache")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36")

NBS_BASE = "https://data.stats.gov.cn/dg/website/publicrelease/web/external"
NBS_ROOT = "fc982599aa684be7969d7b90b1bd0e84"
# (分区 cid, 起始月, 结束月或 None=当前月)
# 注意：每个 cid 只装它自己声明的月份区间。统计局若为新年份新开分区，
# 必须在此补一行 cid；缺失时下面的新鲜度检查会直接拦下结论，不会静默沿用旧值。
KW_PAPER = "造纸和纸制品业"        # 2014 起的行业名用「和」
KW_PAPER_OLD = "造纸及纸制品业"    # 2007-2013 的分区用「及」，必须单独匹配
PPI_SEGS = [
    # (分区 cid, 起始月, 结束月或 None, 行业关键词)
    ("8c707b6da5df4703abd7278835e8e668", "2007-01", "2013-12", KW_PAPER_OLD),
    ("8c1e3ad3a3a449559f9447918450e193", "2014-01", "2017-12", KW_PAPER),
    ("a9a6bab463334e6c8dc2c66cf114a25e", "2018-01", "2025-12", KW_PAPER),
    ("8bc27b5fd28e46df9b8fda8a5d336306", "2026-01", None, KW_PAPER),
]
CID_CAPEX = "9002859582574437a91914e0fd50166b"        # 按行业分固定资产投资增速
IND_CAPEX = "faf689f8446340aa88d973f14ef84a75"        # 造纸及纸制品业固定资产投资额累计增长
CID_INV = "173e2da983644148ba35f880d0494d90"
IND_INV = "079aeaca824446058c1a41b7a2ad21e4"          # 造纸和纸制品业产成品存货增减


def ym_now():
    return datetime.now().strftime("%Y-%m")


def shift_ym(ym, k):
    """把 yyyy-mm 往前推 k 个月"""
    t = int(ym[:4]) * 12 + int(ym[5:7]) - 1 - k
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def dts(start_ym, end_ym=None):
    """拼统计局要的区间串，如 201801MM-202612MM"""
    return f"{start_ym.replace('-', '')}MM-{(end_ym or ym_now()).replace('-', '')}MM"


def f(x):
    try:
        return float(x)
    except Exception:
        return None


def fmt(v, spec, dash="—"):
    return format(v, spec) if v is not None else dash


def bd(v):
    """分位 → 三档下标；None / NaN 安全"""
    if v is None or v != v:      # v != v 用来挡 NaN
        return None
    if v < E3[0]:
        return 0
    for i in range(3):
        if E3[i] <= v < E3[i + 1]:
            return i
    return 2


# ---------------- 申万指数 ----------------
def fetch_sw():
    url = ("https://www.swsresearch.com/institute-sw/api/index_analysis/"
           "index_analysis_report/")
    out = []
    end = datetime.now().strftime("%Y-%m-%d")
    page = 1
    # 终止条件用"拿够了 count"或"这一页空了"，不用 count/500 算页数：
    # 接口若每页返回不足 page_size 行，算出来的页数会偏少、静默截断。
    while page <= 60:
        p = {"page": str(page), "page_size": "500", "index_type": "二级行业",
             "start_date": "2005-01-01", "end_date": end,
             "type": "DAY", "swindexcode": CODE}
        rows, cnt = [], None
        for _ in range(3):
            try:
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                req = urllib.request.Request(
                    url + "?" + urllib.parse.urlencode(p),
                    headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
                    j = json.loads(r.read())
                rows = j["data"]["results"]
                cnt = j["data"]["count"]
                break
            except Exception:
                time.sleep(3)
        for x in rows:
            try:
                out.append({"d": x["bargaindate"][:10],
                            "close": f(x["closeindex"]),
                            "pb": f(x["pb"])})
            except Exception:
                pass
        if cnt is None:      # 这一页彻底失败，别再无意义地往后翻
            print(f"!! 申万指数第 {page} 页拉取失败，已拿到 {len(out)} 行",
                  file=sys.stderr)
            break
        if not rows or len(out) >= cnt:
            break
        page += 1
        time.sleep(1.1)
    if cnt is not None and len(out) < cnt:
        print(f"!! 申万指数只拿到 {len(out)}/{cnt} 行（翻页上限 {page}），"
              f"后面月份的样本会缺失", file=sys.stderr)
    out.sort(key=lambda r: r["d"])
    return out


# ---------------- 统计局 V2.0 ----------------
def _hdr():
    return {"User-Agent": UA, "Referer": "https://data.stats.gov.cn/",
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://data.stats.gov.cn", "Connection": "close"}


def nbs_inds(cid):
    for _ in range(3):
        try:
            req = urllib.request.Request(
                f"{NBS_BASE}/new/queryIndicatorsByCid?cid={cid}",
                headers={**_hdr(), "Content-Type": "text/plain"})
            with urllib.request.urlopen(req, timeout=35) as r:
                j = json.loads(r.read())
            d = j.get("data")
            return d if isinstance(d, list) else ((d or {}).get("list") or [])
        except Exception:
            time.sleep(2)
    return []


def nbs_pull(cid, ind, rng, root):
    body = {"cid": cid, "indicatorIds": [ind],
            "das": [{"text": "全国", "value": "000000000000"}],
            "dts": [rng], "showType": "1", "rootId": root}
    for _ in range(3):
        try:
            req = urllib.request.Request(
                NBS_BASE + "/stream/esData", data=json.dumps(body).encode(),
                headers={**_hdr(), "Content-Type": "application/json"},
                method="POST")
            with urllib.request.urlopen(req, timeout=45) as r:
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
            return out
        except Exception:
            time.sleep(2)
    return {}


def fetch_paper_ppi():
    out = {}
    for cid, s, e, kw in PPI_SEGS:
        ind = None
        for x in nbs_inds(cid):
            if kw in str(x.get("i_showname") or ""):
                ind = x.get("_id")
                break
        if not ind:
            print(f"!! PPI 分区 {cid[:8]}… 里没找到「{kw}」的指标，这段数据会缺失",
                  file=sys.stderr)
            continue
        got = nbs_pull(cid, ind, dts(s, e), NBS_ROOT)
        if not got:
            print(f"!! PPI 分区 {cid[:8]}…（{s}~{e or '今'}）拉取为空", file=sys.stderr)
        out.update(got)
        time.sleep(1.1)
    return out


def fetch_paper_inv():
    """造纸业产成品存货同比"""
    return nbs_pull(CID_INV, IND_INV, dts("2018-01"), NBS_ROOT)


def fetch_paper_capex():
    """造纸及纸制品业固定资产投资额累计增长"""
    return nbs_pull(CID_CAPEX, IND_CAPEX, dts("2018-01"), NBS_ROOT)


# ---------------- 纸浆期货（成本端） ----------------
def fetch_pulp():
    url = ("https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
           "var%20_SP0=/InnerFuturesNewService.getDailyKLine?symbol=SP0")
    for host in ("stock2.finance.sina.com.cn", "stock.finance.sina.com.cn"):
        for _ in range(4):
            try:
                req = urllib.request.Request(
                    url.replace("stock2.finance.sina.com.cn", host),
                    headers={"User-Agent": UA,
                             "Referer": "https://finance.sina.com.cn/",
                             "Connection": "close"})
                with urllib.request.urlopen(req, timeout=40) as r:
                    txt = r.read().decode("utf-8", "ignore")
                m = re.search(r"\((\[.*\])\)", txt, re.S)
                if m:
                    arr = json.loads(m.group(1))
                    return {x["d"][:7]: float(x["c"]) for x in arr if x.get("c")}
            except Exception:
                pass
            time.sleep(3)
    return {}


# ---------------- 辅助指标 ----------------
def _load_json(p):
    """缓存文件可能被中途打断写坏，读失败一律当没有"""
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def _merge(old, new):
    """新数据只增不减。

    PPI 分 4 段请求、申万分页抓取，任何一段失败都会让本次结果变短。
    以前直接整份覆盖，会导致"某段失败 → 那几年从缓存里消失"，而新鲜度检查
    只看最新月份，永远发现不了。这里改成：字典取并集，列表变短就不覆盖。
    """
    if old is None:
        return new
    if isinstance(old, dict) and isinstance(new, dict):
        merged = dict(old)
        merged.update(new)          # 新值优先
        lost = [k for k in old if k not in new]
        if lost:
            print(f"!! 本次只取到 {len(new)} 个月（旧缓存 {len(old)} 个月），"
                  f"沿用旧的 {len(lost)} 个月：{lost[:8]}", file=sys.stderr)
        return merged
    if isinstance(old, list) and isinstance(new, list):
        if len(new) < len(old):
            print(f"!! 本次只取到 {len(new)} 行（旧缓存 {len(old)} 行），"
                  f"保留旧缓存不覆盖", file=sys.stderr)
            return old
        return new
    return new


def cached(key, fn, days=1):
    """按自然日判定缓存新鲜度：days=1 表示"当天写过就直接用，跨天就重拉"。

    重拉失败或只拿到部分数据时，与旧缓存合并后返回，绝不把可用序列丢掉。
    """
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, key + ".json")
    old = _load_json(p)
    age = None
    if os.path.exists(p):
        age = (date.today() - datetime.fromtimestamp(os.path.getmtime(p)).date()).days
    if isinstance(age, int) and old and days > 0 and age < days:
        return old
    new = fn()
    if new:
        merged = _merge(old, new)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(merged, fh, ensure_ascii=False)
        os.replace(tmp, p)      # 原子替换，避免中途中断留下半个文件
        return merged
    if old:
        print(f"!! {key} 拉取失败，回退到 {age} 天前的缓存（数据可能过期）",
              file=sys.stderr)
        return old
    return new


# ---------------- 公共口径：发布滞后对齐 + 滚动分位 ----------------
# 这两步以前在 build() 里内联，改一处容易忘另一处（曾因漏掉滞后把分段锚点整体算早 1 个月）。
# 现在所有月度来源都走同一条路径。
def align_series(src, months, lag):
    """把 {数据月: 值} 按发布滞后对齐到指数月份。

    返回 (值列表, 实际取用的数据月列表)，两者与 months 等长。
    指数月 k 只能看到 <= k-lag 的数据；发布推迟时自动落到更早的月份。
    """
    ks = sorted(src)
    vals, srcs = [], []
    for k in months:
        kk = shift_ym(k, lag)
        c = [x for x in ks if x <= kk]
        if c:
            vals.append(src[c[-1]])
            srcs.append(c[-1])
        else:
            vals.append(None)
            srcs.append(None)
    return vals, srcs


def rolling_pct(series, w=60, minn=36):
    """滚动分位（含当月，窗口 w+1 个点，至少 minn 个点才出值）"""
    out = []
    for i in range(len(series)):
        win = [v for v in series[max(0, i - w):i + 1] if v is not None]
        if series[i] is None or len(win) < minn:
            out.append(None)
        else:
            out.append(sum(1 for v in win if v <= series[i]) / len(win))
    return out


def aligned_pct(src, months, lag, w=60, minn=36):
    """一步到位：对齐 → 分位。返回 (值, 数据月, 分位)"""
    vals, srcs = align_series(src, months, lag)
    return vals, srcs, rolling_pct(vals, w, minn)


def pf(series, i, w=60, minn=36):
    """兼容旧调用：对已对齐好的序列取第 i 点的分位"""
    if i < 0 or i >= len(series) or series[i] is None:
        return None
    win = [v for v in series[max(0, i - w):i + 1] if v is not None]
    if len(win) < minn:
        return None
    return sum(1 for v in win if v <= series[i]) / len(win)


def month_gaps(months):
    """找出月份序列里的断档"""
    return [f"{a}→{b}" for a, b in zip(months, months[1:]) if shift_ym(a, -1) != b]


def build():
    rec = cached("sw_paper_daily", fetch_sw)
    ppi_m = cached("paper_ppi_yoy", fetch_paper_ppi)
    pulp_m = cached("pulp_sp0", fetch_pulp)
    inv_m = cached("paper_inv_yoy", fetch_paper_inv)
    cap_m = cached("paper_capex_yoy", fetch_paper_capex)

    m = {}
    for r in rec:
        m[r["d"][:7]] = r
    ms = sorted(m)
    if not ms:
        return []
    gaps = month_gaps(ms)
    if gaps:
        print(f"!! 指数月份有 {len(gaps)} 处断档，这些月份的 24 月未来收益会按日历月"
              f"找不到而置空：{gaps[:6]}", file=sys.stderr)

    R = [m[k] for k in ms]
    close = [r["close"] for r in R]
    pb = [r["pb"] for r in R]

    # 所有月度来源走同一条对齐路径：先扣发布滞后，再滚动分位
    ppi_v, src_ppi, p_ppi = aligned_pct(ppi_m, ms, LAG_PPI)
    pulp_v, src_pulp, _ = aligned_pct(pulp_m, ms, 0)      # 期货月末价，当月即知
    inv_v, src_inv, p_inv = aligned_pct(inv_m, ms, LAG_INV)
    cap_v, src_cap, p_cap = aligned_pct(cap_m, ms, LAG_CAP)
    p_pb = rolling_pct(pb)

    # 未来收益按"日历月 +24"定位，而不是数组行号 +24：
    # 一旦月份断档，行号偏移会悄悄变成 25、26 个月前瞻。
    pos = {k: i for i, k in enumerate(ms)}
    D = []
    for i, k in enumerate(ms):
        j = pos.get(shift_ym(k, -HORIZON))   # shift_ym 是往前推，未来 24 月要取负
        D.append({"m": k, "close": close[i], "pb": pb[i],
                  "ppi": ppi_v[i], "pulp": pulp_v[i],
                  "inv": inv_v[i], "cap": cap_v[i],
                  "src_ppi": src_ppi[i], "src_pulp": src_pulp[i],
                  "src_inv": src_inv[i], "src_cap": src_cap[i],
                  "p_pb": p_pb[i], "p_ppi": p_ppi[i],
                  "p_inv": p_inv[i], "p_cap": p_cap[i],
                  "fwd": (close[j] / close[i] - 1)
                  if (j is not None and close[i]) else None})
    # 每个来源的"新数据月"标记，供"连续低位月数"区分真实月与沿用月
    for field, sk in (("fresh_ppi", "src_ppi"), ("fresh_inv", "src_inv"),
                      ("fresh_cap", "src_cap")):
        prev = None
        for d in D:
            d[field] = d[sk] is not None and d[sk] != prev
            prev = d[sk]
    return D


def _rank(v):
    """秩（并列取平均秩），避免前向填充的重复值扭曲 Spearman"""
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
            j += 1
        avg = (i + j) / 2.0
        for k in range(i, j + 1):
            r[order[k]] = avg
        i = j + 1
    return r


def _pearson(x, y):
    nn = len(x)
    mx, my = sum(x) / nn, sum(y) / nn
    sx = sum((a - mx) ** 2 for a in x) ** 0.5
    sy = sum((b - my) ** 2 for b in y) ** 0.5
    if sx == 0 or sy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / (sx * sy)


def rho(D, key, minn=20):
    """分位与未来 24 月收益的 Spearman ρ（负值＝分位越低、未来收益越高）"""
    rows = [(d[key], d["fwd"]) for d in D
            if d[key] is not None and d["fwd"] is not None]
    if len(rows) < minn:
        return None
    return _pearson(_rank([r[0] for r in rows]), _rank([r[1] for r in rows]))


def freshness(D):
    """各来源落后多少个月：指数看「离当前月」，统计局来源看「离指数最新月」"""
    cur = D[-1]
    base = int(cur["m"][:4]) * 12 + int(cur["m"][5:7])
    now = int(ym_now()[:4]) * 12 + int(ym_now()[5:7])
    out = {"指数": now - base}
    for lab, sk in (("造纸PPI", "src_ppi"), ("存货", "src_inv"),
                    ("固投", "src_cap")):
        v = next((d[sk] for d in reversed(D) if d[sk]), None)
        out[lab] = None if v is None else base - (int(v[:4]) * 12 + int(v[5:7]))
    return out


def stale_sources(D):
    """返回超限的来源 {名称: 落后月数}"""
    return {k: v for k, v in freshness(D).items()
            if v is None or v > STALE_LIMITS.get(k, 3)}


Check = namedtuple("Check", "name value sub trend tcol ok improving")


def compute_conditions(D):
    """面板④的三项底部必要条件（辅助展示，不参与结论）。

    回测结论见 paper_roe_backtest.py 同目录的区间统计：
      ① 库存见底   满 24 月的 3 段里 2 段为负（-20.2% / -7.0% / +8.6%）
      ② 供给收缩   只有 2 段、且都没有 24 月前瞻，无法验证
      ③ 浆价止跌   满 24 月的 13 段里 8 段为负，中位 -10.8%，方向与"利好"相反
    improving 单独成字段 —— 以前靠颜色字符串统计"趋势已转好"，把 ② 的"已确认"
    状态也算了进去。
    """
    cur = D[-1]

    def pct_ago(key, back):
        i = len(D) - 1 - back
        return D[i][key] if i >= 0 else None

    checks = []

    # ① 库存见底：分位 <= 1/3，且不再累积（只看低位会把"低位仍在垒库"误判成见底）
    if cur["p_inv"] is not None:
        old = pct_ago("p_inv", 3)
        dv = None if old is None else (cur["p_inv"] - old) * 100
        if dv is None:
            trend, tcol = "无对比", "#888888"
        elif dv <= -3:
            trend, tcol = f"较3月前 {dv:+.0f}pct · 去化中", "#1B7A3F"
        elif dv >= 3:
            trend, tcol = f"较3月前 {dv:+.0f}pct · 仍在累积", "#C0392B"
        else:
            trend, tcol = f"较3月前 {dv:+.0f}pct · 横盘", "#888888"
        ok = cur["p_inv"] <= 1 / 3 and (dv is None or dv <= 0)
        checks.append(Check("① 库存见底", f"存货同比 {cur['inv']:+.1f}%",
                            f"分位 {cur['p_inv']:.0%}（{cur['src_inv']}）",
                            trend, tcol, ok, dv is not None and dv <= -3))

    # ② 供给收缩：分位 <= 1/3 且已连续低位 3 个月（和"确认"二字对齐）
    if cur["p_cap"] is not None:
        n_low = n_real = 0
        for i in range(len(D) - 1, -1, -1):
            v = D[i]["p_cap"]
            if v is None or v > 1 / 3:
                break
            n_low += 1
            if D[i]["fresh_cap"]:       # 只数真正拿到新数据的月份
                n_real += 1
        if n_low >= 3:
            trend, tcol = f"连续 {n_low} 月（实数据 {n_real} 月）· 已确认", "#1B7A3F"
        elif n_low >= 1:
            trend, tcol = f"刚进入低位 {n_low} 月 · 待确认", "#D68910"
        else:
            trend, tcol = "仍在扩张 · 未收缩", "#C0392B"
        # 用"实际拿到新数据的月数"判断确认，而不是日历月数：
        # 数据按 1-2 个月滞后沿用，3 个日历月可能只有 2 个真实读数
        ok = cur["p_cap"] <= 1 / 3 and n_real >= 3
        checks.append(Check("② 供给收缩确认", f"固投增速 {cur['cap']:+.1f}%",
                            f"分位 {cur['p_cap']:.0%}（{cur['src_cap']}）",
                            trend, tcol, ok,
                            False))   # 已确认是状态，不是趋势改善

    # ③ 浆价止跌回升：3 月动量 > 0
    # mom3 与 n_down 必须用同一套下标（都按"有浆价的月份"数），
    # 否则中间缺一个月就会一个按压缩序列比、一个按行号比
    pidx = [i for i, d in enumerate(D) if d["pulp"] is not None]
    if len(pidx) >= 4:
        cur_pulp = D[pidx[-1]]["pulp"]
        mom3 = cur_pulp / D[pidx[-4]]["pulp"] - 1
        ok = mom3 > 0
        n_down = 0
        for k in range(len(pidx) - 1, 2, -1):
            if D[pidx[k]]["pulp"] < D[pidx[k - 3]]["pulp"]:
                n_down += 1
            else:
                break
        if mom3 > 0 and n_down == 0:
            trend, tcol = "已转正 · 止跌回升", "#1B7A3F"
        elif mom3 > 0:
            trend, tcol = f"3月转正，此前跌 {n_down} 月", "#D68910"
        elif n_down:
            trend, tcol = f"跌势延续 {n_down} 月", "#C0392B"
        else:
            trend, tcol = f"3月动量 {mom3 * 100:+.1f}% · 未见回升", "#C0392B"
        checks.append(Check("③ 浆价止跌回升", f"浆价 {cur_pulp:.0f}",
                            f"3月 {mom3 * 100:+.1f}%（{cur['src_pulp']}）",
                            trend, tcol, ok, ok and n_down == 0))
    return checks


def verdict_of(checks, blocked):
    """④ 的说明文字（辅助展示，不再输出"齐备/扎实"这类结论）。"""
    n_ok = sum(1 for c in checks if c.ok)
    if len(checks) < 3:
        return f"仅 {len(checks)}/3 项有数据 · 无法判断", False
    if blocked:
        return "数据过期 · 不展示", False
    return f"满足 {n_ok}/3（仅供参考，不参与结论）", False


# ---------------- 区间判定 ----------------
def tier_of(p_pb, p_ppi):
    """正式区间：只有「底部区」和「中间区」。

    顶部区（PB>=50% 且 PPI>=67%）暂不做档位：6 段覆盖 4 段独立行情，其中已走完
    24 个月的只有 3 段；且 2016-04 那次提前 17 个月进入、之后还涨 11.3%。
    样本不足以支撑规则，只在图上标注。
    """
    if p_pb is None or p_ppi is None:
        return "无法判定"
    lo_pb, lo_ppi = ZONE_BOTTOM
    if p_pb < lo_pb and p_ppi < lo_ppi:
        return "底部区"
    return "中间区"


def in_top_zone(p_pb, p_ppi):
    hi_pb, hi_ppi = ZONE_TOP
    return (p_pb is not None and p_ppi is not None
            and p_pb >= hi_pb and p_ppi >= hi_ppi)


def zone_segments(D, pred):
    """把连续满足 pred 的月份合并成一段"""
    out, cur = [], None
    for i, d in enumerate(D):
        v = pred(d)
        if v is True:
            if cur is not None and cur[1] == i - 1:
                cur[1] = i
            else:
                cur = [i, i]
                out.append(cur)
        elif v is False:
            cur = None
    return out


def zone_stats(D, pred):
    """区间历史统计：段数、满 24 月的段数/负段数/中位、独立行情段数"""
    segs = zone_segments(D, pred)
    rows = []
    for a, b in segs:
        rows.append({"start": D[a]["m"], "end": D[b]["m"], "fwd": D[a]["fwd"]})
    full = [r for r in rows if r["fwd"] is not None]
    fwds = sorted(r["fwd"] for r in full)
    # 独立行情：段首至少相隔 24 个月的段才算一段。
    # episodes 含尚未走完 24 个月的那段，episodes_full 只数已满 24 个月的——
    # 两个数必须一起给，否则"约 4 段"和"3 段"会对不上。
    eps, eps_full, last = 0, 0, -10 ** 9
    for a, _ in segs:
        if a - last >= HORIZON:
            eps += 1
            last = a
            if D[a]["fwd"] is not None:
                eps_full += 1
    return {"segments": rows, "n_seg": len(rows), "n_full": len(full),
            "n_neg": sum(1 for r in full if r["fwd"] < 0),
            "median": fwds[len(fwds) // 2] if fwds else None,
            "episodes": eps, "episodes_full": eps_full}


def bottom_zone(d):
    lo_pb, lo_ppi = ZONE_BOTTOM
    return (d["p_pb"] is not None and d["p_ppi"] is not None
            and d["p_pb"] < lo_pb and d["p_ppi"] < lo_ppi)


def top_zone(d):
    return in_top_zone(d["p_pb"], d["p_ppi"])


def main():
    D = build()
    if not D:
        print("!! 申万指数没有取到任何数据，无法计算。请检查网络或 cache/sw_paper_daily.json")
        return
    cur = D[-1]

    # ---- 数据新鲜度：宁可不出结论，也不要拿过期数据照常出结论 ----
    fr = freshness(D)
    bad = stale_sources(D)
    if bad:
        print("!! 数据新鲜度告警：", file=sys.stderr)
        for k, v in fr.items():
            lim = STALE_LIMITS.get(k, 3)
            desc = "没有任何数据" if v is None else f"落后 {v} 个月（上限 {lim}）"
            print(f"     {k} {desc}" + ("  ← 超限" if k in bad else ""),
                  file=sys.stderr)
        # 只坏在存货/固投时不该牵连⑤的结果，⑤ 只依赖 PB 和 PPI
        core_bad = bool({"指数", "造纸PPI"} & set(bad))
        print("   → " + ("④⑤ 的结论位均已关闭" if core_bad else
                        "④ 的条件判断已关闭；⑤(PB×PPI) 不受影响，仍可用"),
              file=sys.stderr)
    core_bad = bool({"指数", "造纸PPI"} & set(bad))
    blocked = {"core": core_bad, "cond": bool(bad)}

    print(f"{NAME}  月度 {len(D)} 期  {D[0]['m']} ~ {cur['m']}\n")
    print(f"当前 {cur['m']}" + ("（月内快照，非完整月）"
                                if cur["m"] == ym_now() else ""))
    print(f"  指数        {fmt(cur['close'], '>8.1f')}")
    print(f"  PB          {fmt(cur['pb'], '>8.2f')}   分位 {fmt(cur['p_pb'], '>5.0%')}")
    if cur["ppi"] is not None:
        print(f"  造纸PPI     {cur['ppi']:>8.1f}（同比 {cur['ppi'] - 100:+.1f}%）"
              f"  分位 {fmt(cur['p_ppi'], '>5.0%')}  数据月 {cur['src_ppi']}")
    if cur["pulp"] is not None:
        print(f"  纸浆期货    {cur['pulp']:>8.0f} 元/吨")
    r_pb, r_ppi = rho(D, "p_pb"), rho(D, "p_ppi")
    print(f"  24月 ρ      PB {fmt(r_pb, '+.2f')}   造纸PPI {fmt(r_ppi, '+.2f')}"
          f"（Spearman，负值＝分位越低未来收益越高）")

    pbi = bd(cur["p_pb"])
    ppi3 = bd(cur["p_ppi"])
    if pbi is None:
        print("  所在格      PB 分位缺失")
    else:
        print(f"  所在格      PB{B3[pbi]}"
              + (f" × 造纸PPI{B3[ppi3]}" if ppi3 is not None else ""))

    print(f"\n【PB 分位 × 造纸PPI 分位（三档）→ 未来 {HORIZON} 个月】")
    print(f"  {'':16}" + "".join(f"{'PPI' + b:>16}" for b in B3))
    for a in range(3):
        line = f"  {'PB' + B3[a]:<16}"
        for b in range(3):
            seg = [d["fwd"] for d in D
                   if d["p_pb"] is not None and d["p_ppi"] is not None
                   and d["fwd"] is not None
                   and bd(d["p_pb"]) == a and bd(d["p_ppi"]) == b]
            if len(seg) < 5:
                line += f"{'样本不足':>16}"
                continue
            v = sorted(seg)
            star = "★" if (a, b) == (pbi, ppi3) else ""
            line += f"{v[len(v) // 2] * 100:>+8.1f}% n={len(v):<3}{star}"
        print(line)
    print("  注：n 是重叠观测月数，非独立样本；同一格通常只对应 1-3 段行情，"
          "看上表方向即可，别当胜率用。")

    print("\n【单维五档 → 未来 24 个月】")
    for lab, key in (("PB", "p_pb"), ("造纸PPI", "p_ppi")):
        print(f"  {lab}")
        for lo, hi, nm in ((0, .2, "0-20%"), (.2, .4, "20-40%"), (.4, .6, "40-60%"),
                           (.6, .8, "60-80%"), (.8, 1.01, "80-100%")):
            seg = [d["fwd"] for d in D if d[key] is not None and d["fwd"] is not None
                   and lo <= d[key] < hi]
            if len(seg) < 5:
                print(f"    {nm:<8}样本不足({len(seg)})")
                continue
            v = sorted(seg)
            print(f"    {nm:<8}n={len(v):<3} 中位 {v[len(v) // 2] * 100:>+7.1f}%"
                  f"  最差 {min(v) * 100:>+7.1f}%")

    # ---- 区间判定（正式结论）----
    tier = tier_of(cur["p_pb"], cur["p_ppi"])
    bs = zone_stats(D, bottom_zone)
    ts = zone_stats(D, top_zone)
    lo_pb, lo_ppi = ZONE_BOTTOM
    print("\n【区间判定】")
    print(f"  当前区间    {tier}"
          + ("　（数据过期，仅供参考）" if blocked["core"] else ""))
    print(f"  判定口径    底部区 = PB分位<{lo_pb:.0%} 且 PPI分位<{lo_ppi:.0%}")
    print(f"  底部区历史  {bs['n_seg']} 段 · 满24月 {bs['n_full']} 段，"
          f"为负 {bs['n_neg']} 段，段首中位 {fmt(bs['median'] and bs['median'] * 100, '+.1f')}%"
          f" · 独立行情 {bs['episodes']} 段（已满24月 {bs['episodes_full']} 段）")
    print(f"  顶部特征    PB分位≥{ZONE_TOP[0]:.0%} 且 PPI分位≥{ZONE_TOP[1]:.0%}"
          f" · 历史 {ts['n_seg']} 段，独立行情 {ts['episodes']} 段"
          f"（已满24月 {ts['episodes_full']} 段）· 仅图上标注，不参与结论")

    # ---- ④ 降级为辅助展示 ----
    checks = compute_conditions(D)
    vt, _ = verdict_of(checks, blocked["cond"])
    print("\n【④ 辅助观察：底部必要条件（回测不支持，仅陈列）】")
    for c in checks:
        print(f"  {c.name:<14}{c.value:<18}{c.sub:<26}{c.trend:<30}"
              f"{'✓ 满足' if c.ok else '✗ 未满足'}")
    print(f"  → {vt}")
    print("  回测：①满24月的3段中2段为负(−20%/−7%/+9%)；②仅2段、无前瞻→无法验证；"
          "③满24月13段中8段为负、中位−10.8%，与『利好』相反")

    fn = f"paper_panel_{datetime.now():%Y%m%d_%H%M}.png"
    draw(D, cur, os.path.join(OUT, fn), blocked, checks)


def draw(D, cur, path, blocked=None, checks=None):
    # 兼容老调用方式：传 bool 就当成两个维度一起开关
    if not isinstance(blocked, dict):
        blocked = {"core": bool(blocked), "cond": bool(blocked)}
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("!! 未安装 matplotlib")
        return

    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC",
                                       "Arial Unicode MS", "STHeiti", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False

    fig = plt.figure(figsize=(15, 15.8))
    outer = fig.add_gridspec(5, 1, height_ratios=[1.12, 0.86, 0.52, 0.50, 0.64],
                             hspace=0.36)
    ax3 = fig.add_subplot(outer[0])
    ax1 = fig.add_subplot(outer[1], sharex=ax3)
    ax4 = fig.add_subplot(outer[2], sharex=ax3)
    ax5 = fig.add_subplot(outer[3])
    ax2 = fig.add_subplot(outer[4])
    fig.subplots_adjust(left=0.065, right=0.875, top=0.872, bottom=0.036)

    xs = list(range(len(D)))
    pb = [d["p_pb"] for d in D]
    pp = [d["p_ppi"] for d in D]

    # ① 指数走势：底部区（正式）+ 顶部区（仅标注）
    for i in xs:
        if bottom_zone(D[i]):
            ax3.axvspan(i - 0.5, i + 0.5, color="#1B7A3F", alpha=0.22, lw=0)
        elif top_zone(D[i]):
            ax3.axvspan(i - 0.5, i + 0.5, color="#7B2D8E", alpha=0.20, lw=0)
    ax3.plot(xs, [d["close"] for d in D], color="#6A3D9A", lw=1.8, zorder=5)
    ax3.set_yscale("log")
    ax3.set_ylabel("造纸指数（对数）", fontsize=10.5)
    ax3.tick_params(labelsize=9, labelbottom=False)
    ax3.grid(alpha=0.13, ls=":")
    ax3.set_title(f"① 造纸指数走势　｜　绿底 = 底部区（PB<{ZONE_BOTTOM[0]:.0%} 且 "
                  f"PPI<{ZONE_BOTTOM[1]:.0%}）　｜　紫底 = 顶部区（PB≥{ZONE_TOP[0]:.0%} 且 "
                  f"PPI≥{ZONE_TOP[1]:.0%}，仅标注）",
                  fontsize=12.5, loc="left", pad=8, fontweight="bold")
    if cur["close"] is not None:
        ax3.plot([len(D) - 1], [cur["close"]], marker="o", ms=9, mfc="white",
                 mec="#6A3D9A", mew=2.3, zorder=7)
        ax3.annotate(f"{cur['close']:.0f}", xy=(len(D) - 1, cur["close"]),
                     xytext=(len(D) + 1, cur["close"]), textcoords="data",
                     fontsize=9.5, color="#6A3D9A", fontweight="bold", ha="left",
                     va="center", annotation_clip=False, clip_on=False)

    # ② 双维分位
    ax1.axhspan(0, 33.3, color="#1B7A3F", alpha=0.12, zorder=0)
    ax1.axhspan(66.7, 100, color="#C0392B", alpha=0.09, zorder=0)
    ax1.axhline(50, color="#888", lw=1.0, ls="--", zorder=2)
    i1 = [i for i in xs if pb[i] is not None]
    i2 = [i for i in xs if pp[i] is not None]
    ax1.plot(i1, [pb[i] * 100 for i in i1], color="#C0392B", lw=2.1,
             label="PB 分位（越低越便宜）", zorder=6)
    ax1.plot(i2, [pp[i] * 100 for i in i2], color="#B7791F", lw=2.0,
             label="造纸 PPI 分位（产品价格同比的滚动分位）", zorder=5)
    ax1.text(len(D) * 0.006, 14, "低位区", fontsize=8.4, color="#1B7A3F",
             va="center", fontweight="bold")
    ax1.text(len(D) * 0.006, 86, "高位区", fontsize=8.4, color="#C0392B",
             va="center", fontweight="bold")
    ax1.set_ylim(0, 104)
    ax1.set_ylabel("滚动分位（%）", fontsize=10.5)
    ax1.tick_params(labelsize=9, labelbottom=False)
    ax1.grid(alpha=0.13, ls=":")
    ax1.set_title("② 造纸双维度：PB（估值）+ 造纸PPI（产品价格周期）",
                  fontsize=12.5, loc="left", pad=8, fontweight="bold")
    for col, lab, v, has_src in (
            ("#C0392B", f"PB {fmt(cur['pb'], '.2f')}", cur["p_pb"],
             cur["pb"] is not None),
            ("#B7791F",
             f"PPI {cur['ppi'] - 100:+.1f}%" if cur["ppi"] is not None else "PPI",
             cur["p_ppi"], True)):
        if v is None or not has_src:
            continue
        ax1.plot([len(D) - 1], [v * 100], marker="o", ms=9, mfc="white",
                 mec=col, mew=2.3, zorder=8)
        ax1.annotate(f"{lab}\n分位 {v:.0%}", xy=(len(D) - 1, v * 100),
                     xytext=(len(D) + 1, v * 100), textcoords="data",
                     fontsize=9.2, color=col, fontweight="bold", ha="left",
                     va="center", annotation_clip=False, clip_on=False,
                     arrowprops=dict(arrowstyle="-", color=col, lw=1.2,
                                     shrinkA=0, shrinkB=2))
    ax1.legend(loc="upper left", fontsize=9, framealpha=0.94)

    # ③ 纸浆期货（成本端）
    pl = [d["pulp"] for d in D]
    i4 = [i for i in xs if pl[i] is not None]
    if i4:
        ax4.plot(i4, [pl[i] for i in i4], color="#1F6FB2", lw=1.7, zorder=5)
        ax4.set_ylabel("纸浆期货 SP0（元/吨）", fontsize=10.5)
        ax4.set_title("③ 纸浆期货价格（成本端，2018-11 起上市，仅作交叉验证）",
                      fontsize=12.5, loc="left", pad=8, fontweight="bold")
        if pl[-1] is not None:
            ax4.plot([len(D) - 1], [pl[-1]], marker="o", ms=9, mfc="white",
                     mec="#1F6FB2", mew=2.3, zorder=7)
            ax4.annotate(f"{pl[-1]:.0f} 元/吨", xy=(len(D) - 1, pl[-1]),
                         xytext=(len(D) + 1, pl[-1]), textcoords="data",
                         fontsize=9.2, color="#1F6FB2", fontweight="bold",
                         ha="left", va="center", annotation_clip=False,
                         clip_on=False)
        yv = [x for x in pl if x is not None]
        if yv:
            pad = (max(yv) - min(yv)) * 0.08
            ax4.set_ylim(min(yv) - pad, max(yv) + pad)
    ax4.tick_params(labelsize=9)
    ax4.grid(alpha=0.13, ls=":")
    ticks, labs, seen = [], [], set()
    for i, d in enumerate(D):
        y = d["m"][:4]
        if y not in seen:
            seen.add(y)
            ticks.append(i)
            labs.append(y)
    ax4.set_xticks(ticks)
    ax4.set_xticklabels(labs)
    ax4.set_xlim(0, len(D) + 6)

    # ④ 底部成立的三重必要条件（状态版）
    def conditions_table(ax, checks, blocked_cond):
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.axis("off")
        ax.set_title("④ 辅助观察：底部必要条件（回测不支持，仅陈列，不参与结论）",
                     fontsize=11, loc="left", pad=8, fontweight="bold")

        for i, c in enumerate(checks):
            y = 0.72 - i * 0.20
            ax.text(0.02, y, c.name, fontsize=9.8, color="#555555", va="center")
            ax.text(0.20, y, c.value, fontsize=9.8, color="#111111",
                    fontweight="bold", va="center")
            ax.text(0.37, y, c.sub, fontsize=9, color="#888888", va="center")
            ax.text(0.50, y, c.trend, fontsize=9, color=c.tcol, va="center")
            ax.text(0.82, y, "✓" if c.ok else "✗", fontsize=11,
                    fontweight="bold", va="center",
                    color="#1B7A3F" if c.ok else "#C0392B")

        n_imp = sum(1 for c in checks if c.improving)
        vt, _ = verdict_of(checks, blocked_cond)
        ax.text(0.02, 0.16, vt, fontsize=10.5, fontweight="bold",
                color="#666666", va="center")
        if n_imp:
            ax.text(0.52, 0.16, f"其中 {n_imp} 项趋势改善", fontsize=9.5,
                    color="#1B7A3F", va="center")
        ax.text(0.02, 0.04,
                "回测：①满24月3段中2段为负(−20%/−7%/+9%)　②仅2段、无前瞻→无法验证　"
                "③满24月13段中8段为负、中位−10.8%（与\"利好\"相反）",
                fontsize=8, color="#999999", va="center")

    conditions_table(ax5, checks if checks is not None else compute_conditions(D),
                     blocked["cond"])

    # ⑤ 区间判定
    def conclusion(ax, blocked_core):
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.axis("off")
        tier = tier_of(cur["p_pb"], cur["p_ppi"])
        bs = zone_stats(D, bottom_zone)
        ts = zone_stats(D, top_zone)
        col = {"底部区": "#1B7A3F", "中间区": "#666666"}.get(tier, "#C0392B")
        if blocked_core:
            col = "#C0392B"

        ax.text(0.02, 0.97, "当前区间", fontsize=10.5, color="#555555", va="top")
        ax.text(0.02, 0.87, tier, fontsize=19, fontweight="bold", color=col,
                va="top")
        if blocked_core:
            ax.text(0.30, 0.89, "数据过期 · 仅供参考", fontsize=10,
                    color="#C0392B", va="top")

        ax.text(0.02, 0.60, "PB 分位", fontsize=9.5, color="#555555", va="top")
        ax.text(0.16, 0.60, fmt(cur["p_pb"], ".0%"), fontsize=10.5,
                fontweight="bold", color="#111111", va="top")
        ax.text(0.40, 0.60, "PPI 分位", fontsize=9.5, color="#555555", va="top")
        ax.text(0.56, 0.60, fmt(cur["p_ppi"], ".0%"), fontsize=10.5,
                fontweight="bold", color="#111111", va="top")

        lo_pb, lo_ppi = ZONE_BOTTOM
        ax.text(0.02, 0.47,
                f"底部区 = PB<{lo_pb:.0%} 且 PPI<{lo_ppi:.0%}"
                f"　·　历史 {bs['n_seg']} 段，满24月 {bs['n_full']} 段中 "
                f"{bs['n_neg']} 段为负",
                fontsize=9, color="#666666", va="top")
        ax.text(0.02, 0.35,
                f"段首 24 月中位 "
                f"{fmt(None if bs['median'] is None else bs['median'] * 100, '+.1f')}%"
                f"　·　独立行情 {bs['episodes']} 段（已满24月 {bs['episodes_full']} 段）"
                f" —— 造纸底部偏弱，超额有限",
                fontsize=9, color="#333333", va="top")
        ax.text(0.02, 0.20,
                f"顶部特征 PB≥{ZONE_TOP[0]:.0%} 且 PPI≥{ZONE_TOP[1]:.0%}："
                f"历史 {ts['n_seg']} 段，独立行情 {ts['episodes']} 段"
                f"（已满24月 {ts['episodes_full']} 段）",
                fontsize=8.5, color="#7B2D8E", va="top")
        ax.text(0.02, 0.09,
                "该项只做图上紫色标注，不参与区间结论（样本不足以支撑规则）",
                fontsize=8.5, color="#999999", va="top")
        ax.set_title("⑤ 当前区间与历史统计", fontsize=11, loc="left",
                     pad=8, fontweight="bold")

    conclusion(ax2, blocked["core"])

    # 标题
    fig.text(0.5, 0.962, "造纸 · 周期顶底状态监控（PB 分位 × 造纸PPI 分位）",
             ha="center", fontsize=19, fontweight="bold")
    ppi_txt = (f"造纸PPI {cur['ppi'] - 100:+.1f}%（分位 {fmt(cur['p_ppi'], '.0%')}）"
               if cur["ppi"] is not None else "")
    fig.text(0.5, 0.930,
             f"当前 PB {fmt(cur['pb'], '.2f')}（分位 {fmt(cur['p_pb'], '.0%')}）"
             + (f"　×　{ppi_txt}" if ppi_txt else ""),
             ha="center", fontsize=12.5, color="#B22222", fontweight="bold")
    # ρ 现算现印，避免出现"文档里写了符号、表里是反的"这种自相矛盾
    r_pb, r_ppi = rho(D, "p_pb"), rho(D, "p_ppi")
    lags = {LAG_PPI, LAG_INV, LAG_CAP}
    lag_txt = (f"各来源统一滞后 {LAG_PPI} 月" if len(lags) == 1 else
               f"滞后 PPI{LAG_PPI}/存货{LAG_INV}/固投{LAG_CAP} 月")
    fig.text(0.5, 0.902,
             f"PB 分位 24月 ρ {fmt(r_pb, '+.2f')}｜造纸PPI 24月 ρ {fmt(r_ppi, '+.2f')}"
             "（Spearman，负值＝分位越低未来收益越高）｜出清约 11 个月"
             f"｜已按发布滞后对齐（{lag_txt}）",
             ha="center", fontsize=9.5, color="#666666")
    fig.text(0.065, 0.010,
             "数据：申万宏源 二级行业 801143 + 统计局 造纸和纸制品业PPI + 新浪 纸浆期货SP0"
             "｜分位：PB 滚动 60 月、造纸PPI 滚动 60 月｜未来收益 24 个月"
             f"｜生成 {datetime.now():%Y-%m-%d %H:%M}",
             fontsize=8, color="#999999")

    os.makedirs(OUT, exist_ok=True)
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)
    print(f"\n图已生成 {path}")


if __name__ == "__main__":
    main()
