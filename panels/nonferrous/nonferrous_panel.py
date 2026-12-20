#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
有色金属 · 三维底部判断面板（PB × 铜金比 × 冶炼PPI）

最终采用的维度（ρ ＝ Spearman(分位, 未来24月收益)；负号＝分位越低、收益越高）
  PB 分位          24月 ρ −0.712   ← 主维度
  铜/金 比价分位    24月 ρ −0.490   ← 第二维
  有色冶炼 PPI 分位 24月 ρ −0.392   ← 第三维
  样本：145 个月（2012-12 ~ 2024-12），ρ 一律为「分位 vs 未来24月收益」
  → 负号＝分位越低、收益越高，全文件统一用负号，不写绝对值

  三者相关性：PB↔铜金比 +0.203，铜金比↔PPI +0.355
  → 铜金比和 PPI 都能给 PB 之外的信息，所以底部和顶部各用一侧

为什么不用 PPI 而用铜金比做主第二维
  工业品总 PPI 对有色也有效，但铜金比更强、两段更稳
为什么不用铜价
  沪铜价格分位与未来收益的相关只有 0.03（几乎为零），完全无效——铜价与股价同步，是"当期信息"；
  铜金比剥离了货币因素，度量的是"风险偏好"，才有预测力

档位（三档，全文件统一一套阈值；tier_of() 是唯一入口）

  底部区    PB 分位 <30%  且  铜金比 <25%     （双确认：估值便宜 + 风险偏好低）
  顶部确认  PB 分位 ≥70%  且  冶炼PPI ≥50%    （双确认：估值贵 + 产品价格高，PPI 滞后 1 月）
  中间区    其余

  原先还有「减仓区 = PB≥67% 但未达顶部确认」，已删除：它只覆盖
  「PB 67~70% 窄缝」或「PB≥70% 但 PPI<50%」，全部历史只有 5 个月 / 5 段，
  每段 1~2 个月，样本太薄，不具备判定意义。

  按档位统计（可判定 169 月，能算满 24 月收益的 145 月 2012-12 ~ 2024-12）：
    底部区    n=27 月  中位 +89.3%  最差 +33.4%   7 段
    中间区    n=97 月  中位 +11.9%  最差 −35.4%  16 段
    顶部确认  n=21 月  中位 −27.2%  最差 −39.9%   8 段
  三档单调有序：+89.3% > +11.9% > −27.2%

  为什么底部要两个条件、顶部也要两个条件
    PB 单独就能覆盖 3/3 顶部和 3/3 底部，但只看 PB 会把「估值便宜但风险偏好仍高」
    和「估值贵但产品价格没见顶」混在一起。铜金比和冶炼PPI 各补一侧：
      底部：PB<30% 单独 66月/9段 +50.7%，加铜金比<25%(36月窗口) 后收窄到 31月 +89.3%
      顶部：PB≥70% 单独 35月/9段 −25.0%，加 PPI≥50% 后 31月（可回测 21月）−27.2%
    PPI≥67% 会漏掉一个顶部（3/3 降到 2/3），所以顶部用 50%。

  ⚠ 铜金比的已知缺陷与窗口选择
    用 120 月（10 年）窗口时，金价结构性大涨会把铜金比长期压在最低档：
    2024 年 10/12、2025 年 12/12、2026 年 11/12 个月都在 25% 以下；
    2026-02 指数见顶时铜金比分位只有 2%。此时底部区实际退化为只看 PB<30%，
    2018 年那种「PB<30% 却跌 27%」的假底部就挡不住了。
    改用 36 月窗口（最少 24 月）后：2012-2014、2018 的假底部照样挡住，
    底部区 7 段里有 6 段已满 24 月且全部为正，当前铜金比分位从 17% 回到 47%，过滤作用恢复。
    代价：36 是在 120/60/36 三个候选里挑出来的，有一定事后选择成分；
         若金价继续快速单边上涨，36 月窗口也可能再次失效。
    所以保留失效提示：「近 24 个月有 22 个月以上分位<25%」时打印（与底部条件同阈值）。

  分位口径（重要）
    一律在「完整原始序列」上算 as-of 分位（pf_at），不在截到 2010 年后的数组上算。
    铜金比原始序列 2008 起，若只在截取后的数组上算，60 个月窗口要等 60 个月才填满，
    p_cg 会被推迟到 2014-12，白丢 24 个月样本（169 → 145）。
    PPI 统一推后一个月（统计局次月 10 号才公布当月）。

口径
  PB：申万宏源研究所 一级行业指数 801050，月末收盘（2010-01 起 204 个月）
      校验：close/PB 隐含净资产 735 → 2737（2010→2026），年均约 +8%，平滑无跳变
  铜/金：沪铜主力(CU0) ÷ 沪金主力(AU0)，新浪期货日线取每月最后一个交易日
        原始序列 2008-01 起 228 个月（比面板的 2010 起点更早，分位计算要用到）
        注：分子分母单位不同（元/吨 ÷ 元/克），比值本身无经济含义，
            但单位系数恒定，滚动分位不受影响
  有色冶炼 PPI：国家统计局 V2.0，同比指数（上年同月=100）
                2014 年起叫「有色金属冶炼**和**压延加工业」
                2013 年及以前叫「有色金属冶炼**及**压延加工业」，是另一个 cid
                共 4 段拼接，2007-01 起 239 个月
                ⚠ 统一推后一个月使用（统计局次月 10 号左右才公布当月）
  美元指数：东方财富 100.UDI，仅作定价锚展示，不进公式（同期 ρ −0.29，但无领先性）
  分位：滚动窗口按「完整原始序列」算 as-of 分位（pf_at），不看未来数据
        PB 滚 60 月（最少 36），铜金比滚 36 月（最少 24），冶炼PPI 滚 60 月（最少 36，滞后 1 月）
        可判定样本 169 个月（2012-12 ~ 2026-12）
  未来收益：有色金属指数 24 个月（月末收盘对月末收盘）

辅助指标（面板④，不进公式）
  宏观侧：产能利用率 / 产成品存货同比 / 十种有色金属产量 / 精炼铜产量
          （国家统计局，fetch_aux，缓存 cache/nonferrous_aux.json）

  子行业侧：申万二级行业 PB —— 工业金属 / 贵金属 / 能源金属
          （申万研究所同一接口，index_type=二级行业）
          用途：有色一级指数混杂了铜铝、黄金、锂三种不同的周期。
                拆开看能判断「这轮涨跌主要是哪个子行业带起来的」。
          数据覆盖：工业金属 801055、贵金属 801053 自 2014-02 起 155 个月；
                    能源金属 801056 是新分类，2021-12 起只有 61 个月，分位窗口因此偏短。
          只做展示，不进入 tier_of 判定（避免引入新的事后选择）。
          缓存 cache/sw_sub_pb.json

用法
  ../cyb_div_ratio/.venv/bin/python nonferrous_panel.py
"""

import json
import math
import re
import os
import ssl
import time
import urllib.parse
import bisect
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
CACHE = os.path.join(HERE, "cache")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36")
CODE = "801050"
NAME = "有色金属"
HORIZON = 24
API = ("https://www.swsresearch.com/institute-sw/api/"
       "index_analysis/index_analysis_report/")


def _ctx():
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c


def get(url, referer=""):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Referer": referer or "https://finance.sina.com.cn/",
        "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read()


def _page(pg, ps=500):
    p = {"page": str(pg), "page_size": str(ps), "index_type": "一级行业",
         "start_date": "2010-01-01",
         "end_date": datetime.now().strftime("%Y-%m-%d"),
         "type": "DAY", "swindexcode": CODE}
    for _ in range(3):
        try:
            req = urllib.request.Request(
                API + "?" + urllib.parse.urlencode(p),
                headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60, context=_ctx()) as r:
                return json.loads(r.read())["data"]
        except Exception:
            time.sleep(3)
    return None


def fetch():
    d = _page(1)
    if not d:
        return []
    pages = math.ceil(d["count"] / 500)
    rows = list(d["results"])
    for pg in range(2, pages + 1):
        dd = _page(pg)
        time.sleep(1.2)
        if not dd:
            # 少一页就少约半年的日线，月份会断档，24 月收益会算错
            print(f"    !! 第 {pg}/{pages} 页抓取失败，本次不更新缓存")
            return []
        rows += dd["results"]

    def f(x):
        try:
            return float(x)
        except Exception:
            return None

    out = []
    for x in rows:
        try:
            out.append({"d": x["bargaindate"][:10],
                        "close": f(x["closeindex"]),
                        "pb": f(x["pb"])})
        except Exception:
            pass
    out.sort(key=lambda r: r["d"])
    return out


def fetch_cu_au():
    """铜金比 = 沪铜主力 ÷ 沪金主力（月度）"""
    def _f(sym):
        u = ("https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
             f"var%20_{sym}=/InnerFuturesNewService.getDailyKLine?symbol={sym}")
        txt = get(u, "https://finance.sina.com.cn/").decode("utf-8", "ignore")
        arr = json.loads(re.search(r"\((\[.*\])\)", txt, re.S).group(1))
        return {x["d"]: float(x["c"]) for x in arr}

    cu = _f("CU0")
    time.sleep(1.5)
    au = _f("AU0")
    cm, am = {}, {}
    for d, c in cu.items():
        cm[d[:7]] = c
    for d, c in au.items():
        am[d[:7]] = c
    return {m: cm[m] / am[m] for m in cm if m in am and am[m]}


NBS_BASE = "https://data.stats.gov.cn/dg/website/publicrelease/web/external"
NBS_ROOT = "fc982599aa684be7969d7b90b1bd0e84"
def _ny_ppi_segs():
    """有色冶炼 PPI 的四段 cid（按时间分片）。末段日期动态生成。
    2013 年及以前行业叫「有色金属冶炼**及**压延加工业」，是另一个 cid。"""
    return [
        ("8c707b6da5df4703abd7278835e8e668", "200701MM-201312MM"),
        ("8c1e3ad3a3a449559f9447918450e193", "201401MM-201712MM"),
        ("a9a6bab463334e6c8dc2c66cf114a25e", "201801MM-202512MM"),
        ("8bc27b5fd28e46df9b8fda8a5d336306",
         f"202601MM-{datetime.now():%Y%m}MM"),
    ]


def fetch_ny_ppi():
    """有色金属冶炼和压延加工业 PPI（同比），统计局 V2.0"""
    base_h = {"User-Agent": UA, "Referer": "https://data.stats.gov.cn/",
              "Accept": "application/json, text/plain, */*",
              "Origin": "https://data.stats.gov.cn", "Connection": "close"}
    out = {}
    for cid, dts in _ny_ppi_segs():
        try:
            req = urllib.request.Request(
                f"{NBS_BASE}/new/queryIndicatorsByCid?cid={cid}",
                headers={**base_h, "Content-Type": "text/plain"})
            with urllib.request.urlopen(req, timeout=35) as r:
                j = json.loads(r.read())
            d = j.get("data")
            lst = d if isinstance(d, list) else (d.get("list") or [])
            ind = None
            for x in lst:
                _nm = str(x.get("i_showname") or "")
                if "有色金属冶炼" in _nm and "压延加工业" in _nm:
                    ind = x.get("_id")
                    break
            if not ind:
                continue
            body = {"cid": cid, "indicatorIds": [ind],
                    "das": [{"text": "全国", "value": "000000000000"}],
                    "dts": [dts], "showType": "1", "rootId": NBS_ROOT}
            req2 = urllib.request.Request(
                NBS_BASE + "/stream/esData", data=json.dumps(body).encode(),
                headers={**base_h, "Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req2, timeout=45) as r:
                j2 = json.loads(r.read())
            for x in (j2.get("data") or []):
                vs = x.get("values") or []
                if vs and vs[0].get("value"):
                    try:
                        c6 = x["code"][:6]
                        out[f"{c6[:4]}-{c6[4:6]}"] = float(vs[0]["value"])
                    except Exception:
                        pass
            time.sleep(1.2)
        except Exception as e:
            print(f"    有色PPI 分段失败: {type(e).__name__}")
    return out


def fetch_dxy():
    """美元指数（东财 100.UDI，2010 起）"""
    U = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=100.UDI"
         "&fields1=f1,f2,f3&fields2=f51,f53&klt=101&fqt=0"
         "&beg=20100101&end=20500101&lmt=6000")
    for att in range(6):
        try:
            req = urllib.request.Request(
                U, headers={"User-Agent": UA,
                            "Referer": "https://quote.eastmoney.com/",
                            "Connection": "close"})
            with urllib.request.urlopen(req, timeout=40) as r:
                j = json.loads(r.read())
            out = {}
            for line in j["data"]["klines"]:
                q = line.split(",")
                out[q[0][:7]] = float(q[1])
            if out:
                return out
            raise ValueError("空")
        except Exception as e:
            print(f"    DXY 第{att + 1}次失败: {type(e).__name__}")
            time.sleep(8 * (att % 3 + 1))
    return {}


def cached(key, fn, days=1.0):
    """有效期按「自然日」算：跨过零点就算过期，不是隔 24 小时。
    days=1 → 只认当天写入的缓存。"""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, key + ".json")
    old = None
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as fh:
                old = json.load(fh)
        except Exception:
            old = None
        if days > 0 and old is not None:
            _age = (datetime.now().date()
                    - datetime.fromtimestamp(os.path.getmtime(p)).date()).days
            if _age <= int(days) - 1:
                return old
    try:
        obj = fn()
    except Exception:
        obj = None
    # 完全没抓到：直接沿用旧缓存，且不写盘（保留旧 mtime，下次运行会重试）
    if not obj and old is not None:
        print(f"  ! {key} 抓取失败/为空，沿用旧缓存（下次运行重试）")
        return old
    # 抓到部分数据时，逐子键合并，避免残缺数据覆盖好数据
    if isinstance(obj, dict) and isinstance(old, dict):
        if "__unit" in obj and "__unit" in old and obj["__unit"] != old["__unit"]:
            print(f"  ! {key} 单位 {old['__unit']} → {obj['__unit']}，整体替换旧缓存")
            old = None
    if isinstance(obj, dict) and isinstance(old, dict):
        merged = dict(old)
        fallback = []
        for k, v in obj.items():
            if v:
                merged[k] = v
            elif k in old:
                fallback.append(k)
        if fallback:
            print(f"  ! {key} 中 {', '.join(fallback)} 抓取失败，沿用旧缓存")
        obj = merged
    elif isinstance(obj, list) and isinstance(old, list):
        if len(obj) < len(old):
            print(f"  ! {key} 新数据 {len(obj)} 条少于旧的 {len(old)} 条，沿用旧缓存")
            obj = old
    if obj:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        return obj
    if old is not None:
        print(f"  ! {key} 抓取失败，沿用旧缓存")
        return old
    return obj if obj is not None else []


# ================= 三档判定（全文件唯一入口）=================
# 回测口径：可判定 169 月（2012-12 ~ 2026-12），能算满 24 月收益的 145 月
#
#   底部区    PB<30% 且 铜金比<25%
#   顶部确认  PB≥70% 且 PPI≥50%（PPI 滞后 1 月）
#   中间区    其余
#
# 原先还有「减仓区 = PB≥67% 但未达顶部确认」，已删除：
#   它只覆盖「PB 67~70% 窄缝」或「PB≥70% 但 PPI<50%」，全部历史只有 5 个月 / 5 段，
#   每段 1~2 个月，样本太薄，不具备判定意义。
TIER_NAMES = {"bottom": "底部区", "top": "顶部确认",
              "mid": "中间区", "na": "数据不足"}

# 全文件唯一的阈值定义。判定和提示文字都从这里取，避免两套数字。
TH_BOT_PB = 0.30     # 底部区：PB 分位上限
TH_BOT_CG = 0.25     # 底部区：铜金比上限
TH_TOP_PB = 0.70     # 顶部确认：PB 分位下限
TH_TOP_PPI = 0.50    # 顶部确认：冶炼PPI 下限
# 铜金比饱和预警：用「近 N 个月里有 M 个月低于底部阈值」判断，
# 而不是「连续 12 个月 <10%」。后者在分位回到 12~28% 后就不再触发，
# 但铜金比其实仍然一直满足 <25%，过滤作用并没有恢复。
CG_WIN = 24          # 观察窗口（月）
CG_WIN_MIN = 22      # 窗口内至少几个月低于底部阈值才提示

# 铜金比分位窗口：120 月（10 年）在金价结构性上涨后会把铜金比长期压在最低档，
# 底部条件「铜金比<25%」接近恒真、过滤失效。缩到 36 月能跟上金价的结构变化。
# 代价：36 是在 3 个候选（120/60/36）里选出来的，有一定事后选择成分；
#       若金价继续快速单边上涨，36 月窗口也可能再次失效，所以要保留失效提示。
CG_PCT_WIN = 36       # 铜金比分位窗口（月）
CG_PCT_MIN = 24       # 最少样本

# 数据过期阈值：源断了不能拿几个月前的老值当当期值用
CG_STALE = 2          # 铜金比：比当前月早超过 2 个月 → 按缺失处理
DXY_STALE = 2         # 美元指数：同上
PPI_STALE = 3         # 冶炼PPI：本身滞后 1 月，放宽到 3 个月


def tier_of(pb, cg, ppi=None):
    """返回 (key, 中文名)。只缺一个指标时给出能确定的部分。"""
    if pb is None:
        return "na", "PB 分位缺失"
    if pb < TH_BOT_PB:
        if cg is None:
            return "na", "PB 低但铜金比缺失，无法判断"
        if cg < TH_BOT_CG:
            return "bottom", TIER_NAMES["bottom"]
        return "mid", TIER_NAMES["mid"]        # 估值便宜，但风险偏好没到低位
    if pb >= TH_TOP_PB and ppi is not None and ppi >= TH_TOP_PPI:
        return "top", TIER_NAMES["top"]
    return "mid", TIER_NAMES["mid"]


def cg_warning(D):
    """铜金比是否被金价结构性压低、导致底部过滤失效。
    返回 (是否告警, 说明文字)。"""
    nz = [d for d in D if d.get("p_cg") is not None]
    if len(nz) < CG_WIN:
        return False, ""
    w = nz[-CG_WIN:]
    cnt = sum(1 for d in w if d["p_cg"] < TH_BOT_CG)
    if cnt >= CG_WIN_MIN:
        return True, (f"铜金比近 {CG_WIN} 个月有 {cnt} 个月分位 <{TH_BOT_CG:.0%}，"
                      f"过滤已失效，底部区实际只看 PB")
    return False, ""


def stale_notes(cur):
    """数据源过期时给出明确说明，避免「值显示 —」却不知道为什么。"""
    out = []
    m = cur.get("m") or ""

    def _lag(src):
        if not src or not m:
            return None
        return (int(m[:4]) - int(src[:4])) * 12 + int(m[5:7]) - int(src[5:7])

    for key, lab, lim in (("cg_ref", "铜金比", CG_STALE),
                          ("dxy_ref", "美元指数", DXY_STALE)):
        src = cur.get(key)
        if src:
            a = _lag(src)
            if a is not None and a > lim:
                out.append(f"{lab}数据停在 {src}（已 {a} 个月未更新），按缺失处理")
    src = cur.get("nppi_ref")
    if src:
        a = _lag(src)
        if a is not None and a > PPI_STALE:
            out.append(f"冶炼PPI 数据停在 {src}（已 {a} 个月未更新），按缺失处理")
    return out


def mid_reason(pb, cg, ppi):
    """中间区到底卡在哪一项。必须与 tier_of 的分支一一对应，不能有漏。"""
    if pb is None:
        return "PB 分位缺失"
    if pb < TH_BOT_PB:
        if cg is None:
            return "铜金比缺失，无法确认底部"
        return f"铜金比 {cg:.0%}（底部要 <{TH_BOT_CG:.0%}）"
    if pb < TH_TOP_PB:
        return (f"PB {pb:.0%}（底部要 <{TH_BOT_PB:.0%}，"
                f"顶部要 ≥{TH_TOP_PB:.0%}）")
    if ppi is None:
        return "PPI 缺失，无法确认顶部"
    return f"PPI {ppi:.0%}（顶部要 ≥{TH_TOP_PPI:.0%}）"


def _shift(mk, k):
    """YYYY-MM 前后推 k 个月"""
    y, mo = int(mk[:4]), int(mk[5:7]) + k
    y += (mo - 1) // 12
    mo = (mo - 1) % 12 + 1
    return f"{y:04d}-{mo:02d}"


def pf_at(series_map, month, w=60, minn=36, lag=0):
    """在完整月度序列上算 as-of 分位。

    series_map 是原始月序列（可以比面板更早，比如铜金比有 2008 年起的数据）。
    只看 <= month-lag 的数据，所以不会偷看未来。
    用完整序列而非截取后的数组，是为了让窗口在起点附近也能填满。
    """
    ks = sorted(k for k in series_map if not k.startswith("__"))
    if not ks:
        return None
    limit = _shift(month, -lag) if lag else month
    pos = bisect.bisect_right(ks, limit) - 1
    if pos < 0:
        return None
    win = [series_map[ks[j]] for j in range(max(0, pos - w + 1), pos + 1)]
    if len(win) < minn:
        return None
    v = series_map[ks[pos]]
    if v is None:
        return None
    return sum(1 for x in win if x is not None and x <= v) / len(win)


def build():
    rec = cached("sw_nonferrous_daily", fetch)
    cg_m = cached("cu_au_ratio", fetch_cu_au)
    ck = sorted(cg_m)
    dxy_m = cached("dxy_monthly", fetch_dxy)
    dk = sorted(dxy_m)
    nppi_m = cached("ny_ppi_yoy", fetch_ny_ppi)
    nck = sorted(nppi_m)
    m = {}
    for r in rec:
        m[r["d"][:7]] = r
    ms = sorted(m)
    R = [m[k] for k in ms]
    n = len(R)
    pb = [r["pb"] for r in R]
    close = [r["close"] for r in R]
    # 记录实际取到的是哪个月的数据，避免「用上月值顶替」却看不出来
    def _age(mk, src):
        if src is None:
            return None
        return (int(mk[:4]) - int(src[:4])) * 12 + int(mk[5:7]) - int(src[5:7])

    cg, cg_ref = [], []
    for k in ms:
        cand = [x for x in ck if x <= k]
        src = cand[-1] if cand else None
        cg_ref.append(src)
        cg.append(cg_m[src] if src and _age(k, src) <= CG_STALE else None)
    dxy, dxy_ref = [], []
    for k in ms:
        cand = [x for x in dk if x <= k]
        src = cand[-1] if cand else None
        dxy_ref.append(src)
        dxy.append(dxy_m[src] if src and _age(k, src) <= DXY_STALE else None)
    # 统计局在次月 10 号左右才公布当月 PPI，月末决策只能用上个月的。
    # 统一推后一个月，否则回测算偷看未来数据。
    def _prev(mk):
        y, mo = int(mk[:4]), int(mk[5:7]) - 1
        if mo == 0:
            y, mo = y - 1, 12
        return f"{y:04d}-{mo:02d}"

    nppi, nppi_ref = [], []
    for k in ms:
        cand = [x for x in nck if x <= _prev(k)]
        src = cand[-1] if cand else None
        nppi_ref.append(src)
        # 用 _prev(k) 算年龄，因为 PPI 本来就滞后一个月
        nppi.append(nppi_m[src]
                    if src and _age(_prev(k), src) <= PPI_STALE - 1 else None)
    # 分位一律在「完整原始序列」上算，而不是在截到 2010 年后的数组上算：
    #   铜金比原始序列 2008 起（228 月），截取后只剩 2010 后，窗口要 60 个才有效，
    #   结果 p_cg 被推迟到 2014-12，白丢 24 个月样本。
    #   冶炼PPI 同理（2007 起），且统一推后一个月。
    pb_map = {ms[i]: pb[i] for i in range(n)}
    # 未来收益按「日历月 +24」定位，而不是数组下标 +24。
    # 日线翻页若断档，数组下标会把 24 个月算成 22 个月甚至更短，且不报错。
    close_of = {ms[i]: close[i] for i in range(n)}
    D = []
    for i in range(n):
        D.append({"m": ms[i], "close": close[i], "pb": pb[i],
                  "cg": cg[i], "cg_ref": cg_ref[i],
                  "dxy": dxy[i], "dxy_ref": dxy_ref[i],
                  "nppi": nppi[i], "nppi_ref": nppi_ref[i],
                  "p_pb": pf_at(pb_map, ms[i], w=60, minn=36),
                  # 原始值因过期被置空时，分位也必须置空。
                  # 否则「值显示 —、分位却还在」，会拿几年前的老数据参与判定。
                  "p_cg": (pf_at(cg_m, ms[i], w=CG_PCT_WIN, minn=CG_PCT_MIN)
                           if cg[i] is not None else None),
                  "p_nppi": (pf_at(nppi_m, ms[i], w=60, minn=36, lag=1)
                             if nppi[i] is not None else None),
                  "fwd": (close_of[_shift(ms[i], HORIZON)] / close[i] - 1
                          if _shift(ms[i], HORIZON) in close_of
                          and close[i] else None)})
    return D


# ============ 辅助指标（国家统计局 V2.0，本文件自包含） ============
ROOT_Q = "a94b8b7365a94874968cabbe392cf679"          # 季度数据根节点
CID_CAPUTIL = "fb24f1182f8a4f3fa92a404581dc7dc5"     # 按行业分工业产能利用率
CID_INV = "173e2da983644148ba35f880d0494d90"         # 按行业分工业企业主要经济指标
KW_NY = "有色金属冶炼和压延加工业"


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
            with urllib.request.urlopen(req, timeout=35) as r:
                j = json.loads(r.read())
            d = j.get("data")
            return d if isinstance(d, list) else ((d or {}).get("list") or [])
        except Exception:
            time.sleep(2)
    return []


def nbs_pull(cid, ind, dts, root):
    body = {"cid": cid, "indicatorIds": [ind],
            "das": [{"text": "全国", "value": "000000000000"}],
            "dts": [dts], "showType": "1", "rootId": root}
    for _ in range(3):
        try:
            req = urllib.request.Request(
                NBS_BASE + "/stream/esData", data=json.dumps(body).encode(),
                headers={**_nbs_hdr(), "Content-Type": "application/json"},
                method="POST")
            with urllib.request.urlopen(req, timeout=45) as r:
                j = json.loads(r.read())
            out = {}
            for x in (j.get("data") or []):
                vs = x.get("values") or []
                if vs and vs[0].get("value"):
                    try:
                        out[x["code"]] = float(vs[0]["value"])
                    except Exception:
                        pass
            return out
        except Exception:
            time.sleep(2)
    return {}


def _rank(series):
    if not series:
        return None
    ks = sorted(series)
    v = [series[k] for k in ks]
    return v[-1], len(v), sum(1 for x in v if x <= v[-1]) / len(v), ks[-1]


def aux_caputil(keyword):
    ind = None
    for x in nbs_inds(CID_CAPUTIL):
        nm = str(x.get("i_showname") or "")
        if keyword in nm and "当季值" in nm:
            ind = x.get("_id")
            break
    if not ind:
        return None
    _y, _q = datetime.now().year, (datetime.now().month - 1) // 3 + 1
    r = _rank(nbs_pull(CID_CAPUTIL, ind, f"201601SS-{_y}{_q:02d}SS", ROOT_Q))
    if not r:
        return None
    cur, n, rk, code = r
    return {"name": "产能利用率", "value": f"{cur:.1f}%",
            "sub": f"{code[:4]}Q{code[5]} · 近 {n} 季分位 {rk:.0%}", "rank": rk}


def aux_inventory(keyword):
    ind = None
    for x in nbs_inds(CID_INV):
        nm = str(x.get("i_showname") or "")
        if keyword in nm and "产成品存货增减" in nm:
            ind = x.get("_id")
            break
    if not ind:
        return None
    r = _rank(nbs_pull(CID_INV, ind,
                       f"201801MM-{datetime.now():%Y%m}MM", NBS_ROOT))
    if not r:
        return None
    cur, n, rk, code = r
    return {"name": "产成品存货同比", "value": f"{cur:+.1f}%",
            "sub": f"{code[:4]}-{code[4:6]} · 近 {n} 月分位 {rk:.0%}", "rank": rk}


def aux_production(cid, label):
    ind = None
    for x in nbs_inds(cid):
        # 明确要「同比增长」，否则可能命中「累计增长」
        nm = str(x.get("i_showname") or "")
        if "产量同比增长" in nm:
            ind = x.get("_id")
            break
    if not ind:
        return None
    r = _rank(nbs_pull(cid, ind,
                       f"200701MM-{datetime.now():%Y%m}MM", NBS_ROOT))
    if not r:
        return None
    cur, n, rk, code = r
    return {"name": label, "value": f"{cur:+.1f}%",
            "sub": f"{code[:4]}-{code[4:6]} · 近 {n} 月分位 {rk:.0%}", "rank": rk}


# 申万二级行业（有色下五个，这里只用客户要求的三个）
SUB_IND = [
    ("801055", "工业金属"),
    ("801053", "贵金属"),
    ("801056", "能源金属"),
]


def fetch_sub_pb():
    """三个申万二级行业的日线（含 PB）。用于拆解「这轮涨跌是哪个子行业带起来的」。"""
    out = {}
    for code, name in SUB_IND:
        p1 = {"page": "1", "page_size": "500", "index_type": "二级行业",
              "start_date": "2010-01-01",
              "end_date": datetime.now().strftime("%Y-%m-%d"),
              "type": "DAY", "swindexcode": code}
        try:
            req = urllib.request.Request(
                API + "?" + urllib.parse.urlencode(p1, encoding="utf-8"),
                headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60, context=_ctx()) as r:
                d = json.loads(r.read()).get("data") or {}
        except Exception:
            print(f"    !! {name}({code}) 首页抓取失败")
            time.sleep(1.5)
            continue
        tot = d.get("count") or 0
        rows = list(d.get("results") or [])
        pages = math.ceil(tot / 500)
        ok = True
        for pg in range(2, pages + 1):
            time.sleep(0.8)
            try:
                pn = dict(p1, page=str(pg))
                req = urllib.request.Request(
                    API + "?" + urllib.parse.urlencode(pn, encoding="utf-8"),
                    headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=60, context=_ctx()) as r:
                    dd = json.loads(r.read()).get("data") or {}
                rows += dd.get("results") or []
            except Exception:
                ok = False
                break
        if not ok:
            print(f"    !! {name}({code}) 第 {pg} 页失败，本次不更新")
            continue
        # 按月取最后一个交易日
        m = {}
        for x in rows:
            try:
                m[x["bargaindate"][:7]] = {
                    "close": float(x["closeindex"]) if x.get("closeindex") else None,
                    "pb": float(x["pb"]) if x.get("pb") else None,
                }
            except Exception:
                pass
        out[code] = {"name": name, "m": m}
        print(f"    {name}({code}) {len(m)} 个月 "
              f"{min(m) if m else '—'} ~ {max(m) if m else '—'}")
    return out


def aux_sub_pb(sub):
    """把三个二级行业的 PB 折算成「当前值 + 自身历史分位」几行。"""
    rows = []
    for code, name in SUB_IND:
        rec = sub.get(code)
        if not rec:
            continue
        ms = sorted(rec["m"])
        pb = [rec["m"][k]["pb"] for k in ms]
        cur = pb[-1] if pb else None
        win = [v for v in pb[-60:] if v is not None]
        if cur is None or len(win) < 24:
            continue
        rk = sum(1 for v in win if v <= cur) / len(win)
        rows.append({"name": f"{name}PB", "value": f"{cur:.2f}",
                     "sub": f"{ms[-1]} · 分位 {rk:.0%} · 近 {len(win)} 月",
                     "rank": rk, "is_sub": True})
    return rows


def fetch_aux():
    """有色金属辅助指标（只保留最新值 + 自身历史分位）"""
    rows = []
    for fn in (lambda: aux_caputil(KW_NY),
               lambda: aux_inventory(KW_NY),
               lambda: aux_production("2315d2792e91403a8f74d132e61c68a9", "十种有色金属"),
               lambda: aux_production("dc1cd4ef14484af4a771c570075397a3", "精炼铜产量")):
        try:
            r = fn()
            if r:
                rows.append(r)
                print(f"    {r['name']:<12}{r['value']:>9}   {r['sub']}")
        except Exception as e:
            print(f"    辅助指标失败 {type(e).__name__}")
        time.sleep(1.2)
    # 二级行业 PB 单独抓，失败不影响上面几项
    try:
        sub = cached("sw_sub_pb", fetch_sub_pb)
        for r in aux_sub_pb(sub):
            rows.append(r)
            print(f"    {r['name']:<12}{r['value']:>9}   {r['sub']}")
    except Exception as e:
        print(f"    二级行业PB失败 {type(e).__name__}")
    return rows


def main():
    D = build()
    if not D:
        print("\n!! 日线数据为空（数据源不可用且无可用缓存），本次不生成面板")
        return
    print("\n辅助指标")
    aux = cached("nonferrous_aux", fetch_aux)
    cur = D[-1]

    def fn_(v, fmt):
        return format(v, fmt) if v is not None else "—"

    _today = f"{datetime.now():%Y-%m}"
    _pt = "（当月未走完，指标会随月内波动）" if cur["m"] == _today else "（已收盘）"
    print(f"{NAME}  月度 {len(D)} 期  {D[0]['m']} ~ {cur['m']}\n")
    print(f"当前 {cur['m']}{_pt}")
    print(f"  指数        {fn_(cur.get('close'), '>8.1f')}")
    print(f"  PB          {fn_(cur.get('pb'), '>8.2f')}   分位 {fn_(cur.get('p_pb'), '>5.0%')}")
    print(f"  铜金比    {fn_(cur.get('cg'), '>8.1f')}   无量纲比值，分位 {fn_(cur.get('p_cg'), '>5.0%')}"
          + (f"  数据月 {cur['cg_ref']}"
             if cur.get("cg_ref") and cur["cg_ref"] != cur["m"] else ""))
    print(f"  冶炼PPI  {fn_(cur.get('nppi'), '>8.1f')}"
          f"（同比 {fn_(cur['nppi'] - 100 if cur.get('nppi') is not None else None, '+.1f')}%）"
          f"  分位 {fn_(cur.get('p_nppi'), '>5.0%')}"
          f"  截至 {cur.get('nppi_ref') or '—'}")

    print(f"  当前档位    {tier_of(cur.get('p_pb'), cur.get('p_cg'), cur.get('p_nppi'))[1]}")
    for _n in stale_notes(cur):
        print(f"  ⚠ {_n}")
    _sat, _sat_msg = cg_warning(D)
    if _sat:
        print(f"  ⚠ {_sat_msg}")

    # ---- 按档位统计 ----
    def _mi(mk):
        return int(mk[:4]) * 12 + int(mk[5:7])

    idx_map = {d["m"]: i for i, d in enumerate(D)}

    def tier_segs(key):
        hits = [d for d in D
                if tier_of(d["p_pb"], d["p_cg"], d["p_nppi"])[0] == key]
        out = []
        for d in hits:
            if out and _mi(d["m"]) - _mi(out[-1][-1]["m"]) == 1:
                out[-1].append(d)
            else:
                out.append([d])
        return out

    def seg_perf(sg):
        """段首起算 24 个日历月的收益 + 期间最大回撤。
        用日历月定位终点，避免日线断档时数组下标把 24 月算短。"""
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
    for key in ("bottom", "mid", "top"):
        segs = tier_segs(key)
        nm = TIER_NAMES[key]
        vals = [d["fwd"] for sg in segs for d in sg if d["fwd"] is not None]
        if len(vals) < 4:
            print(f"  {nm:<8}样本不足（n={len(vals)}）")
            continue
        v = sorted(vals)
        print(f"  {nm:<8}n={len(v):<4} 中位 {v[len(v) // 2] * 100:>+7.1f}%  "
              f"最差 {min(v) * 100:>+7.1f}%   共 {len(segs)} 段")
        for sg in segs:
            ret, mdd, full = seg_perf(sg)
            if full and ret is not None:
                rt, head, md = f"{ret * 100:>+8.1f}%", "段首后24月", "期间"
            else:
                _span = (int(D[-1]["m"][:4]) - int(sg[0]["m"][:4])) * 12 + \
                        int(D[-1]["m"][5:7]) - int(sg[0]["m"][5:7])
                rt, head, md = f"未满(仅{_span}月)", "段首后收益", "至今"
            mdv = "—" if mdd is None else ("0.0%" if mdd >= -0.00005 else f"{mdd * 100:.1f}%")
            print(f"      {sg[0]['m']}~{sg[-1]['m']}  {len(sg):>3}月  "
                  f"{head} {rt}   {md}最大回撤 {mdv}")

    fn = f"nonferrous_panel_{datetime.now():%Y%m%d_%H%M%S}.png"
    draw(D, cur, os.path.join(OUT, fn), aux)


def draw(D, cur, path, aux=None):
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

    fig = plt.figure(figsize=(15, 15.8))
    # 辅助区现在有 8 行（4 宏观 + 分组标题 + 3 子行业），比原来 4 行要高
    outer = fig.add_gridspec(5, 1, height_ratios=[1.10, 0.84, 0.50, 0.64, 0.60],
                             hspace=0.24)
    ax3 = fig.add_subplot(outer[0])                  # 指数走势（置顶、全宽）
    ax1 = fig.add_subplot(outer[1], sharex=ax3)      # 三维分位
    ax4 = fig.add_subplot(outer[2], sharex=ax3)      # 宏观指标
    ax5 = fig.add_subplot(outer[3])       # ④ 辅助指标表
    ax2 = fig.add_subplot(outer[4])       # ⑤ 当前档位与结论
    fig.subplots_adjust(left=0.065, right=0.875, top=0.872, bottom=0.030)

    xs = list(range(len(D)))
    pb = [d["p_pb"] for d in D]
    pp = [d["p_cg"] for d in D]

    # 底色只对应 PB 的判定阈值（30/70），另两条线阈值不同，靠文字说明
    ax1.axhspan(0, TH_BOT_PB * 100, color="#1B7A3F", alpha=0.10, zorder=0)
    ax1.axhspan(TH_TOP_PB * 100, 100, color="#C0392B", alpha=0.08, zorder=0)
    ax1.axhline(50, color="#888", lw=1.0, ls="--", zorder=2)
    i1 = [i for i in xs if pb[i] is not None]
    i2 = [i for i in xs if pp[i] is not None]
    ax1.plot(i1, [pb[i] * 100 for i in i1], color="#C0392B", lw=2.1,
             label="PB 分位（越低越便宜）", zorder=6)
    ax1.plot(i2, [pp[i] * 100 for i in i2], color="#D68910", lw=2.0,
             label="铜/金 比价分位（越低＝风险偏好低）", zorder=5)
    pn = [d["p_nppi"] for d in D]
    i5 = [i for i in xs if pn[i] is not None]
    ax1.plot(i5, [pn[i] * 100 for i in i5], color="#7D3C98", lw=1.7, ls="-.",
             label="有色冶炼 PPI 分位（越低＝产品价格低位）", zorder=4)
    ax1.text(len(D) * 0.006, TH_BOT_PB * 50,
             f"底部区要求 PB<{TH_BOT_PB:.0%}", fontsize=8.2,
             color="#1B7A3F", va="center", fontweight="bold")
    ax1.text(len(D) * 0.006, (TH_TOP_PB + 1) * 50,
             f"顶部确认要求 PB≥{TH_TOP_PB:.0%} 且 PPI≥{TH_TOP_PPI:.0%}", fontsize=8.2,
             color="#C0392B", va="center", fontweight="bold")
    ax1.set_ylim(0, 104)
    ax1.set_ylabel("滚动分位（%）", fontsize=10.5)
    ax1.tick_params(labelsize=9)
    ax1.grid(alpha=0.13, ls=":")
    ax1.set_title("② 有色金属三维度：PB（估值）· 铜/金 比价（风险偏好）· 冶炼 PPI（产品价格）",
                  fontsize=12.5, loc="left", pad=8, fontweight="bold")
    _nppi_lab = (f"有色PPI {cur['nppi'] - 100:+.1f}%"
                 if cur.get("nppi") is not None else "有色PPI 缺失")
    _pblab = (f"PB {cur['pb']:.2f}" if cur.get("pb") is not None else "PB 缺失")
    _cglab = (f"铜金比 {cur['cg']:.0f}" if cur.get("cg") is not None else "铜金比 缺失")
    # 右侧标签按值排序后逐个避让，避免 47%/37% 这种靠得很近时叠在一起。
    # 数值小时 y 轴比例会被压扁，所以按值从大到小排，逐个保证至少 MIN_GAP 的间距。
    _labels = [(v * 100, col, lab)
               for col, lab, v in (("#C0392B", _pblab, cur.get("p_pb")),
                                   ("#D68910", _cglab, cur.get("p_cg")),
                                   ("#7D3C98", _nppi_lab, cur.get("p_nppi")))
               if v is not None]
    _labels.sort(key=lambda t: t[0])
    MIN_GAP = 11.0
    _pos = []
    for i, (yv, col, lab) in enumerate(_labels):
        ty = yv if not _pos else max(yv, _pos[-1] + MIN_GAP)
        _pos.append(min(ty, 100))
    # 若顶到 100 仍不够，整体下移
    for i in range(len(_pos) - 1, 0, -1):
        if _pos[i] - _pos[i - 1] < MIN_GAP:
            _pos[i - 1] = _pos[i] - MIN_GAP
    for (yv, col, lab), ty in zip(_labels, _pos):
        ax1.plot([len(D) - 1], [yv], marker="o", ms=9, mfc="white",
                 mec=col, mew=2.3, zorder=8)
        ax1.annotate(f"{lab}\n分位 {yv:.0f}%", xy=(len(D) - 1, yv),
                     xytext=(len(D) + 1, ty), textcoords="data",
                     fontsize=9.2, color=col, fontweight="bold", ha="left",
                     va="center", annotation_clip=False, clip_on=False,
                     arrowprops=dict(arrowstyle="-", color=col, lw=1.2,
                                     shrinkA=0, shrinkB=2))
    ax1.legend(loc="upper left", fontsize=9, framealpha=0.94)
    ticks, labs, seen = [], [], set()
    for i, d in enumerate(D):
        y = d["m"][:4]
        if y not in seen and int(y) % 2 == 0 and d["m"][5:7] <= "03":
            seen.add(y)
            ticks.append(i)
            labs.append(y)
    ax1.set_xlim(0, len(D) + 6)
    ax1.tick_params(labelbottom=False)

    def aux_table(ax, rows):
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.axis("off")
        ax.set_title("④ 辅助指标（仅最新值，不进公式，供交叉验证）",
                     fontsize=11, loc="left", pad=8, fontweight="bold")
        if not rows:
            ax.text(0.02, 0.5, "无数据", fontsize=9, color="#999999", va="center")
            return
        # 行数可变（宏观 4 项 + 分组标题 + 二级行业 3 项），行距自适应
        has_sub = any(r.get("is_sub") for r in rows)
        slots = len(rows) + (1 if has_sub else 0)
        step = min(0.20, 0.86 / max(slots, 1))
        y = 0.93
        header_done = not has_sub
        for r in rows:
            is_sub = r.get("is_sub")
            if is_sub and not header_done:
                # 分组说明单独占一个行位，避免压住上一行
                ax.text(0.02, y, "申万二级行业 PB（看这轮由哪个子行业带来）",
                        fontsize=8.8, color="#7D3C98", va="center",
                        fontweight="bold")
                header_done = True
                y -= step * 0.92
            ax.text(0.02, y, r["name"], fontsize=9.8,
                    color="#7D3C98" if is_sub else "#555555", va="center")
            rk = r.get("rank")
            vcol = ("#1B7A3F" if rk is not None and rk <= 0.25 else
                    "#C0392B" if rk is not None and rk >= 0.75 else "#111111")
            ax.text(0.30, y, r["value"], fontsize=10.0, color=vcol,
                    fontweight="bold", va="center")
            ax.text(0.46, y, r["sub"], fontsize=8.8, color="#888888", va="center")
            y -= step

    def conclusion(ax):
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.axis("off")
        def fv(v, fmt, alt="—"):
            return format(v, fmt) if v is not None else alt

        rows = [("h", "当前所处档位")]
        rows.append(("r", "PB 分位", fv(cur.get("p_pb"), ".0%"),
                     "底部区要 <30%｜顶部要 ≥70%"))
        rows.append(("r", "铜/金 比价分位", fv(cur.get("p_cg"), ".0%"),
                     "底部区要 <25%"))
        rows.append(("r", "有色冶炼 PPI 分位",
                     fv(cur.get("p_nppi"), ".0%") +
                     (f"（{cur['nppi_ref']}）" if cur.get("nppi_ref") else ""),
                     "顶部要 ≥50%"))
        # 行距收紧，给下面「结论 + 说明 + 失效提示」三行留出空间
        y = 0.97
        for row in rows:
            if row[0] == "h":
                ax.text(0.02, y, row[1], fontsize=11.5, fontweight="bold",
                        color="#333333", va="top")
                y -= 0.125
            else:
                ax.text(0.02, y, row[1], fontsize=10.2, color="#555555", va="top")
                ax.text(0.30, y, row[2], fontsize=10.2, fontweight="bold",
                        color="#111111", va="top")
                ax.text(0.46, y, row[3], fontsize=9.4, color="#777777", va="top")
                y -= 0.105
        # 三档判定（与 main 的统计同一函数）
        ky, kn = tier_of(cur.get("p_pb"), cur.get("p_cg"), cur.get("p_nppi"))
        col = {"bottom": "#1B7A3F", "top": "#8E44AD",
               "mid": "#666666", "na": "#999999"}[ky]
        # 提示写成「具体差多少」，而不是泛泛的措辞
        pbv, cgv, ppv = cur.get("p_pb"), cur.get("p_cg"), cur.get("p_nppi")
        if ky == "bottom":
            note = "PB 便宜且风险偏好低 · 双确认底部"
        elif ky == "top":
            note = "PB 已贵且产品价格在高位 · 双确认顶部"
        elif ky == "na":
            note = "PB 分位或铜金比分位缺失，无法定档"
        else:
            # 中间区：用 mid_reason 保证与 tier_of 分支一一对应
            note = "卡在 " + mid_reason(pbv, cgv, ppv)
            # 补一句中性事实，避免「只差几个点」被读成「快到底了」
            _extra = []
            if ppv is not None and ppv >= 0.67:
                _extra.append(f"PPI {ppv:.0%} 仍处高位")
            _hi = max((d["close"] for d in D if d.get("close")), default=None)
            if _hi and cur.get("close"):
                _dd = cur["close"] / _hi - 1
                if _dd < -0.10:
                    _extra.append(f"指数已自高点回落 {abs(_dd):.0%}")
            if _extra:
                note += "；" + "，".join(_extra)
        yc = y - 0.035
        ax.text(0.02, yc, "结论", fontsize=11, fontweight="bold",
                color="#444444", va="top")
        ax.text(0.02, yc - 0.115, kn, fontsize=17, fontweight="bold",
                color=col, va="top")
        ax.text(0.02, yc - 0.245, note, fontsize=9.2, color="#777777",
                va="top")
        # 铜金比失效提示也上图，不能只在控制台看
        # 子行业错位提示：纯描述，不参与 tier_of 判定
        _subs = [r for r in (aux or []) if r.get("is_sub")]
        if len(_subs) >= 2:
            _ord = sorted(_subs, key=lambda r: r["rank"])
            _txt = "、".join(
                f"{r['name'][:-2]} {r['rank']:.0%}" for r in _ord)
            _spread = _ord[-1]["rank"] - _ord[0]["rank"]
            _tail = "｜板块内部周期错位明显" if _spread >= 0.40 else ""
            ax.text(0.02, yc - 0.345, f"子行业 PB 分位：{_txt}{_tail}",
                    fontsize=9.0, color="#7D3C98", va="top", fontweight="bold")
            _ybase = yc - 0.435
        else:
            _ybase = yc - 0.345
        _extras = stale_notes(cur)
        _sat, _sat_msg = cg_warning(D)
        if _sat:
            _extras.append(_sat_msg)
        _yn = _ybase
        for _e in _extras[:2]:
            ax.text(0.02, _yn, "※ 注意：" + _e, fontsize=8.8,
                    color="#B22222", va="top", fontweight="bold")
            _yn -= 0.085
        ax.set_title("⑤ 当前档位与结论（底部区 / 中间区 / 顶部确认）",
                     fontsize=11, loc="left", pad=8, fontweight="bold")

    aux_table(ax5, aux or [])
    conclusion(ax2)

    # ③ 指数走势 + 历史触发窗口
    cl = [d["close"] for d in D]
    for i, d in enumerate(D):
        _k = tier_of(d["p_pb"], d["p_cg"], d["p_nppi"])[0]
        if _k == "bottom":
            ax3.axvspan(i - 0.5, i + 0.5, color="#1B7A3F", alpha=0.22,
                        lw=0, zorder=0)
        elif _k == "top":
            ax3.axvspan(i - 0.5, i + 0.5, color="#8E44AD", alpha=0.20,
                        lw=0, zorder=0)
    ax3.plot(xs, cl, color="#8E44AD", lw=2.0, zorder=5)
    ax3.set_yscale("log")
    ax3.yaxis.set_major_formatter(FuncFormatter(
        lambda v, _: f"{v/1000:.0f}k" if v >= 1000 else f"{v:.0f}"))
    ax3.set_ylabel("有色金属指数（对数）", fontsize=10.5, color="#8E44AD")
    ax3.tick_params(labelsize=8.5, colors="#8E44AD")
    ax3.grid(alpha=0.13, ls=":")
    ax3.tick_params(labelbottom=False)
    ax3.set_title("① 指数走势　｜　绿底=底部区　紫底=顶部确认",
                  fontsize=11, loc="left", pad=10, fontweight="bold")
    ax3.set_xlim(0, len(D) - 1)
    ax3.plot([xs[-1]], [cl[-1]], marker="o", ms=8, mfc="white", mec="#8E44AD",
             mew=2.2, zorder=7)

    # ---- ④ 美元指数 ----
    dx = [d["dxy"] for d in D]
    id_ = [i for i in xs if dx[i] is not None]
    if id_:
        ax4.plot(id_, [dx[i] for i in id_], color="#1F4FBF", lw=1.8, zorder=5)
        ax4.set_ylabel("美元指数", fontsize=10, color="#1F4FBF")
        ax4.tick_params(labelsize=9, colors="#1F4FBF")
        ax4.grid(alpha=0.13, ls=":")
        ax4.plot([id_[-1]], [dx[id_[-1]]], marker="o", ms=8, mfc="white",
                 mec="#1F4FBF", mew=2.2, zorder=7)
        recent = [i for i in id_ if i >= len(D) - 30]
        lo_i = min(recent, key=lambda i: dx[i]) if recent else id_[0]
        ax4.annotate(f"近两年低点 {dx[lo_i]:.1f}（{D[lo_i]['m']}）",
                     xy=(lo_i, dx[lo_i]), xytext=(lo_i - 6, dx[lo_i] - 11),
                     textcoords="data", fontsize=8.6, color="#1F4FBF",
                     fontweight="bold", ha="center",
                     arrowprops=dict(arrowstyle="->", color="#1F4FBF", lw=0.9))
        ch = (dx[id_[-1]] / dx[id_[-1] - 12] - 1) if id_[-1] >= 12 else None
        lab_d = (f"美元 {dx[id_[-1]]:.1f}" +
                 (f"（12月 {ch:+.0%}）" if ch is not None else ""))
        ax4.annotate(lab_d, xy=(id_[-1], dx[id_[-1]]),
                     xytext=(len(D) + 1, dx[id_[-1]]), textcoords="data",
                     fontsize=9, color="#1F4FBF", fontweight="bold",
                     ha="left", va="center", annotation_clip=False,
                     clip_on=False,
                     arrowprops=dict(arrowstyle="-", color="#1F4FBF", lw=1.1,
                                     shrinkA=0, shrinkB=2))
    ax4.set_xticks(ticks)
    ax4.set_xticklabels(labs, fontsize=9.5)
    ax4.set_xlim(0, len(D) + 6)
    ax4.set_title("③ 美元指数：有色的定价锚（与板块收益同月相关 −0.29，"
                  "但领先性仅 2 个交易日，属同步确认而非预警）",
                  fontsize=11.5, loc="left", pad=8, fontweight="bold")

    fig.text(0.5, 0.955, "有色金属 · 三维底部判断（PB + 铜金比 + 冶炼PPI）", ha="center",
             fontsize=19, fontweight="bold")
    # 标题直接显示当前档位的历史分段统计，不再用和判定不同口径的九宫格
    _ky = tier_of(cur.get("p_pb"), cur.get("p_cg"), cur.get("p_nppi"))[0]
    _kn = TIER_NAMES[_ky]
    _tv = sorted(d["fwd"] for d in D
                 if tier_of(d["p_pb"], d["p_cg"], d["p_nppi"])[0] == _ky
                 and d["fwd"] is not None)
    _hint = (f"{_kn} · 同类历史 {len(_tv)} 个月中位 {_tv[len(_tv) // 2] * 100:+.1f}%"
             if _tv else _kn)

    def _fv(v, fmt):
        return "—" if v is None else format(v, fmt)

    fig.text(0.5, 0.932,
             f"PB {_fv(cur.get('pb'), '.2f')}（分位 {_fv(cur.get('p_pb'), '.0%')}） × "
             f"铜金比 {_fv(cur.get('cg'), '.0f')}（分位 {_fv(cur.get('p_cg'), '.0%')}"
             + (f"　{cur['cg_ref']}" if cur.get("cg_ref") and cur["cg_ref"] != cur["m"] else "")
             + "） × "
             f"冶炼PPI（分位 {_fv(cur.get('p_nppi'), '.0%')}　{cur.get('nppi_ref') or '—'}）"
             f"　→　{_hint}",
             ha="center", fontsize=12, color="#B22222", fontweight="bold")
    fig.text(0.065, 0.012,
             "数据：申万宏源 801050 + 新浪期货 + 统计局 冶炼PPI（滞后1月）｜"
             "分位＝PB/冶炼PPI 滚 60 月、铜金比 滚 36 月｜"
             "铜=沪铜主力CU0，金=沪金主力AU0｜铜金比↔PPI 相关 +0.355｜"
             f"未来收益 {HORIZON} 个月｜生成 {datetime.now():%Y-%m-%d %H:%M}",
             fontsize=8, color="#999999")

    os.makedirs(OUT, exist_ok=True)
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)
    print(f"\n图已生成 {path}")


if __name__ == "__main__":
    main()
