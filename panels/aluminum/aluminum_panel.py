#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
电解铝（申万三级「铝」850551）· 周期位置面板（PB 估值 × 铝价 × 库存）

═══ 一、为什么电解铝值得单独做一块面板 ═══

  供给被政策锁死：2017 年 656 号文给全国电解铝定了 4500 万吨产能天花板，
  此后新增只能靠产能置换。2025 年产量年化约 4559 万吨、2026 年（8 个月年化）约 4683 万吨，
  已经贴着天花板。供给弹性≈0 的品种，周期主要由「需求 + 氧化铝成本」驱动，
  比铜（矿端 5-8 年周期）和锂（产能无序扩张）都更"可控"。

  所以这块面板的定位和白酒/锂不同：
    白酒：估值 + 价格 双确认（消费品的提价周期）
    锂：  估值 + 价格 + 仓单（成长品的供需错配）
    电解铝：估值 + 成本（氧化铝）+ 库存 + 政策（天花板）

═══ 二、档位（PB 分位，唯一入口 tier_of()）═══

  2026-12-17 审阅后补：PB 与利润高度同向（ρ(PB 分位, 价差)=+0.66，
  ρ(PB 分位, 铝价水平)=+0.66），所以 PB 只是"估值位置"，不是"周期位置"。
  面板 ⑥ 改成三段式：估值位置（PB，进档位）＋ 成本距离（铝价 vs 模型完全成本）＋
  库存边际（仓单 3 月变化）。后两项是产业验证，不进档位（样本太短/无回测）。

  规则引擎（2026-12-17 复核后完善）：
    · tier_of(p_pb)             位置：底部区 / 中间区 / 顶部确认（只用 PB 分位）
    · verdict_of(p_pb, prev_p)  结论状态机：连续 2 个月才算「确认」，首月只报「待确认」
        实测（2019-03 起、12 月前瞻）：
          顶部确认 n=5 中位 −18.8%（不含持续性 n=10、−13.5%）
          底部确认 n=13 中位 +20.9%（月度中位；该段仅 2019-06~2020-06 一段，段首 12 月收益 −11.1%；不含持续性 n=14、+19.2%）
          顶部待确认 n=5 中位 −8.6%（单月信号明显更弱）
        持续性把单月假信号筛掉；当前 2026-12 是首月 → 报「底部待确认」。
    · inflection_flags(d)       底部向 5 项拐点确认：估值低/价格止跌/库存去化/利润修复/需求正
      inflection_flags_top(d)   顶部向镜像 5 项
        实测（2019-03 起、12 月前瞻，需求正=汽车产量同比>0）：
          满足 0/1/2/3/4 项 → 中位 −13.3% / +8.3% / +10.4% / +13.0% / +24.0%
        ⚠ 需求 flag 原用新能源汽车产量同比（仅 2023-04 起），2023 前 49 个月被默认
          当 False，历史计数不可比；已改用汽车产量同比（2014-03 起，覆盖全样本）。
        ⚠ 单项检验：仓单去化(True +10.9% vs False +12.4%)与价格止跌(+11.9 vs +11.0)
          在样本上没有超额；只有 5 项合计计数是单调的。所以只做"确认"展示，不进档位。
    · 底部拐点（turn_flags_bottom）：4 项翻转（价格转正/库存转去化/毛利转正/需求转正）
        信号 = 本月翻转≥1 项 且 p_pb<50%，在 ① 图底部画小绿柱、⑥ 显示
        实测（12 月前瞻）：信号 n=11 中位 +27.1%（全样本 +11.5%）；11 次=8 段独立
        （2023-12~2024-02 连续 3 月、2025-05~2025-06 连续 2 月、其余 6 次单月）；样本小，只做提示、不进档位
        顶部向翻转没有信号（见 md 第十六节），未做「顶部拐点」
    · 拐点、成本、库存一律不进档位；档位仍只用 PB 分位。

  底部区    PB 扩张分位 <30%
  顶部确认  PB 扩张分位 ≥80%
  中间区    其余
  缺失      PB 缺失

  ⚠ 为什么没有用「铝价同比」做第二条件（原草案是"底部 PB<30% 且铝价同比<0"）：
    实测（2019-03 起，min24 扩张分位，12 月前瞻）——
      PB<30% 单独           n=14   中位 +20.9%
      PB<30% 且 铝价同比<0   n=10   中位 +11.5%   ← 条件把最好的那几个月筛掉了
      PB>=80% 单独          n=10   中位 −10.3%
      PB>=80% 且 铝价同比>0  n=10   中位 −10.3%   ← 顶部这侧条件无增量（顶部的同比本来就为正）
    ρ(铝价同比, 12月) = −0.11，本来就弱。所以铝价同比只作展示（② 图 + ⑥ 读数），
    不进档位。若以后样本变长、同比真的有用，再改回来。

  分位口径：**2017-04 起**的扩张分位，最少 24 个月（不是 2014 起）。
    2017-04 是产能天花板确立的制度断点，前后 PB/价格分位不可直接比。
    代价：分位从 2019-03 才开始，样本 94 个月（可回测 12 月前瞻 82 个月）。

  实测（PB 分位 vs 未来 12 月收益，2019-03~2026-12）：
    ρ(PB 分位, fwd12) = −0.44（n=82）
    ρ(仓单滚动60月分位, fwd12) = −0.47（n=110）；扩张分位 −0.52  ← 目前最强的第二个信号，仅展示、暂不进档位
    ρ(铝价分位, fwd12) = −0.06（n=143）  ← 商品价格"无效"，与有色面板里铜价 ρ≈0.03 一致
    ρ(氧化铝分位, fwd12) = +0.21（n=20） ← 期货 2023-06 才有，样本太短
    ρ(产能利用率, fwd12) = +0.17（n=17）  ← 季度数据实际从 2021Q4（2021-12）才有，样本太短

═══ 三、数据源（全部实测）═══

  ① 估值：申万宏源 三级行业 850551「铝」日线 close/PB/PE → 每月最后一个交易日
     https://www.swsresearch.com/institute-sw/api/index_analysis/index_analysis_report/
     ⚠ 返回按日期降序，必须先升序再取月末（同锂面板的坑）
  ② 价格：新浪期货 AL0（沪铝主连，2005 起）/ AO0（氧化铝主连，2023-06 起）日线 → 月收盘
  ③ 供给：统计局 原铝（电解铝）产量 cid=15465b9b175846818afa78afc202970a
     氧化铝产量 cid=8bd0f152afbf436e8ac37e49569f5584（备用）
     产能利用率（有色金属冶炼和压延加工业）cid=fb24f1182f8a4f3fa92a404581dc7dc5，
     indicator 1ecf27b37c974217860ae26af64be7e0，季度 dts 必须写 "YYYYQQSS"（如 202104SS）
  ④ 库存：
     · SHFE 仓单日报（日频，2014-12 至今连续）：
       - 2014-12 ~ 2025-11-17：`/data/tradedata/future/dailydata/{YYYYMMDD}dailystock.dat`
         ⚠ 2019 年前没有 VARID 字段，用 VARNAME 前缀 "铝$$" 匹配；之后用 VARID="al"
         ⚠ 文件里含「合计/小计/总计」行，**不能全加**（2025-11-17 朴素求和 271,564，
           官方「总计$$Total」= 69,484，差 3.9 倍）；优先取总计行
       - 2025-11-18 起：上期所改为网页版，`.dat` 404 →
         `/data/tradedata/future/stockdata/dailystock_{YYYYMMDD}/ZH/all.html`
         按品种分段，取「铝」段的「期货」列求和（无小计行）
       - 东财 RPT_FUTU_STOCKDATA（filter SECURITY_CODE="AL"）只保留最近约 3 个月，留作交叉校验
     · 「年度数据下载」的 zip **只有合约行情表，不含仓单**（已验证），别走那条路
  ⑤ 需求：新能源汽车产量 cid=8dedd34d41004a03ae790313a34cb27f；
     太阳能电池产量 cid=b26bbe4fca814e9197de24852d2011d5；
     汽车产量（拐点「需求正」flag 用）cid=508bcbda312b4b1d9a6aba48f6c5c7eb
  ⑥ 现货：生意社现期表 100ppi.com/sf/day-YYYY-MM-DD.html（铝现货 + 最近合约 + 基差），只有当下值

═══ 四、已知缺口（写进面板底部）═══

  · 社会库存（铝锭/铝棒）：SMM/百川/钢联付费，免费端只有标题方向 → 不做连续序列
  · 仓单：2014-12 至今连续（旧 .dat + 2025-11-18 起新版网页），已无缺口
  · 运行产能/建成产能：第三方付费 → 用「产量年化 ÷ 4500 万吨」做代理，注意口径
  · 分省电价/区域成本：无免费结构化 → 价差用 铝价 − 1.93×氧化铝 近似，不扣电力
  · LME 库存：官网 JS 渲染 → 放弃，用 SMM 快讯方向
  · 铝材出口（HS 7604/7606）：海关总署可补，这次没接
"""

import json
import math
import os
import re
import shutil
import ssl
import statistics
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(ROOT, "cache")
OUT = os.path.join(ROOT, "out")
os.makedirs(CACHE, exist_ok=True)
os.makedirs(OUT, exist_ok=True)

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36")

# ==================== 参数 ====================
CODE = "850551"
NAME = "铝（申万三级）"
HORIZON = 12              # 前瞻月数（12 为主；24 仅文字参照）
TH_BOT_PB = 0.30          # 底部区：PB 扩张分位 <30%
TH_TOP_PB = 0.80          # 顶部确认：PB 扩张分位 >=80%
TURN_PB_MAX = 0.50        # 底部拐点信号的估值条件：PB 扩张分位 <50%
PB_MIN = 24               # 分位最少样本（2017-04 起算）
PB_START = "2017-04"      # 分位起算月 = 产能天花板设立月（制度断点）
REGIME_START = "2017-04"
WR_WIN = 60               # 仓单滚动分位窗口（月）
WR_MIN = 24
STALE = 3                 # 统计局月度数据的最长容忍滞后
CAP_STALE = 4             # 季度产能利用率的最长容忍滞后（月）

TIER_NAMES = {"bottom": "底部区", "top": "顶部区",
              "mid": "中间区", "na": "数据缺失"}
# 结论状态机：位置（tier）× 持续性（连续 2 个月才算「确认」）
# 依据：2019-03 起 12 月前瞻 —— 顶部确认 n=5 中位 −18.8%（不含持续性 n=10、−13.5%）；
# 底部确认 n=13 中位 +20.9%（月度中位；段首 −11.1%）。持续性把单月假信号筛掉了。
VERDICT_NAMES = {
    "bottom_c": "底部确认", "bottom_w": "底部待确认",
    "top_c": "顶部确认", "top_w": "顶部待确认",
    "mid": "中间区", "na": "数据缺失",
}
VCOL = {"bottom_c": "#1B7A3F", "bottom_w": "#6FA287",
        "top_c": "#8E44AD", "top_w": "#A47FBF",
        "mid": "#666666", "na": "#999999"}

# 政策事件（① 图竖线；月）
POLICY = [  # (日期, 全称, 颜色, 图上的短标签)
    ("2017-04", "656号文：4500万吨产能天花板", "#1B7A3F", "产能天花板"),
    ("2021-08", "阶梯电价（发改价格〔2021〕1239号）", "#D68910", "阶梯电价"),
    ("2024-09", "铝冶炼纳入全国碳市场", "#8E44AD", "碳市场"),
    ("2024-11", "取消铝材出口退税（12-01 起）", "#C0392B", "取消退税"),
    ("2025-03", "铝产业高质量发展实施方案（2025-2027）", "#2E86C1", "高质量发展方案"),
    ("2026-09", "2026年度铝冶炼碳配额方案", "#8E44AD", "碳配额"),
]

SPOT_URL = "https://www.100ppi.com/sf/day-{d}.html"

# 成本模型（元/吨）：氧化铝 1.93× + 电耗 13500 kWh×电价 + 阳极 0.45 吨×价 + 其他
# ⚠ 电价/阳极/其他是**假设值**（免费端拿不到分省电价与阳极价），只做产业验证，不进档位
COST_KWH = 13500
COST_ELEC = 0.45
COST_ANODE_T = 0.45
COST_ANODE = 4500
COST_OTHER = 1000
# 公开研报口径的完全成本区间（含税，2026）；只做参照锚，带日期，不能当硬约束
COST_ANCHOR = (16177.0, 16243.0)


# ==================== 基础工具 ====================

def _ctx():
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c


def http_get(url, referer="", timeout=45):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "*/*",
        "Referer": referer or "https://finance.sina.com.cn/"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
        return r.read()


def http_post_json(url, body, referer="", timeout=60):
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST",
        headers={"User-Agent": UA, "Accept": "*/*", "Content-Type": "application/json",
                 "Referer": referer or "https://data.stats.gov.cn/"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
        return json.loads(r.read())


FORCE_REFRESH = "--refresh" in sys.argv


def cached(key, fn, days=7):
    """自然日 TTL 缓存：抓取当天算 day 0，跨 days 天失效；抓取失败回退旧缓存。

    ⚠ 2026-12-17 修复：原来写的是 "ts"、读的是 "_ts"，导致缓存永不命中、
      每次运行都全量重抓（16-18 秒）。现在两边统一为 "ts"，并按自然日比较。"""
    path = os.path.join(CACHE, key + ".json")
    obj = {}
    if os.path.exists(path):
        try:
            obj = json.load(open(path, encoding="utf-8"))
        except Exception:
            obj = {}
    ts = obj.get("ts") if isinstance(obj, dict) else None
    if (not FORCE_REFRESH) and ts:
        age = (datetime.now().date() - datetime.fromtimestamp(ts).date()).days
        if age < days:
            return obj.get("data")
    try:
        data = fn()
        if data:
            json.dump({"ts": time.time(), "data": data},
                      open(path, "w", encoding="utf-8"), ensure_ascii=False)
            return data
        raise ValueError("空结果")
    except Exception as e:
        print(f"    !! {key} 抓取失败: {type(e).__name__} {e}，用旧缓存")
        return obj.get("data") if obj else None


def _shift(mk, k):
    y, mo = int(mk[:4]), int(mk[5:7]) + k
    y += (mo - 1) // 12
    mo = (mo - 1) % 12 + 1
    return f"{y:04d}-{mo:02d}"


def _mi(mk):
    return int(mk[:4]) * 12 + int(mk[5:7])


def _median(v):
    v = sorted(v)
    n = len(v)
    if not n:
        return None
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def _lag_of(m, src):
    if not src or not m:
        return None
    return (int(m[:4]) - int(src[:4])) * 12 + int(m[5:7]) - int(src[5:7])


def asof(series, m, lag=1):
    """取 <= (m - lag) 的最后一个观测（按 年-月 比较）。"""
    limit = _shift(m, -lag)
    ks = sorted(k for k in series if k[:7] <= limit)
    return ks[-1] if ks else None


def exp_pct(series, key, minn=PB_MIN, start=PB_START):
    """扩张分位：只用 start 之后的样本，最少 minn 个。"""
    ks = [k for k in sorted(series) if start <= k <= key]
    if len(ks) < minn or series.get(key) is None:
        return None
    v = series[key]
    hist = [series[k] for k in ks if series.get(k) is not None]
    return sum(1 for x in hist if x <= v) / len(hist)


def roll_pct(series, key, win=WR_WIN, minn=WR_MIN):
    ks = [k for k in sorted(series) if k <= key]
    if len(ks) < minn or series.get(key) is None:
        return None
    hist = [series[k] for k in ks[-win:]]
    v = series[key]
    return sum(1 for x in hist if x <= v) / len(hist)


def tier_of(p_pb):
    """位置（只用 PB 扩张分位定档）。"""
    if p_pb is None:
        return "na", TIER_NAMES["na"]
    if p_pb < TH_BOT_PB:
        return "bottom", TIER_NAMES["bottom"]
    if p_pb >= TH_TOP_PB:
        return "top", TIER_NAMES["top"]
    return "mid", TIER_NAMES["mid"]


def verdict_of(p_pb, prev_p_pb):
    """结论状态机：位置 + 持续性（连续 2 个月才算确认，首月只报「待确认」）。"""
    if p_pb is None:
        return "na", VERDICT_NAMES["na"]
    if p_pb < TH_BOT_PB:
        ok = prev_p_pb is not None and prev_p_pb < TH_BOT_PB
        return ("bottom_c" if ok else "bottom_w"), VERDICT_NAMES[
            "bottom_c" if ok else "bottom_w"]
    if p_pb >= TH_TOP_PB:
        ok = prev_p_pb is not None and prev_p_pb >= TH_TOP_PB
        return ("top_c" if ok else "top_w"), VERDICT_NAMES[
            "top_c" if ok else "top_w"]
    return "mid", VERDICT_NAMES["mid"]


def inflection_flags(d):
    """底部向拐点确认（5 项，只做确认，不进档位）。
    实测（2019-03 起，12 月前瞻）：满足 0/1/2/3/4 项 → 中位 −13.3% / +8.3% / +10.4% / +13.0% / +24.0%。
    注意：单项里「仓单去化」与「价格止跌」在样本上没有超额，但 5 项合计计数是单调的。
    ⚠ 需求 flag 用汽车产量同比（2014-03 起）；原用新能源汽车产量同比（仅 2023-04 起），
      会让 2023 前 49 个月默认 False，历史计数不可比。2023-04 后子样本（n=33）不单调，
      说明该计数目前只能作「条件清单/描述」，不能当验证过的信号。"""
    f = {
        "估值低": d.get("p_pb") is not None and d["p_pb"] < TH_BOT_PB,
        "价格止跌": d.get("al_chg3") is not None and d["al_chg3"] > 0,
        "库存去化": d.get("wr_chg3") is not None and d["wr_chg3"] < 0,
        "利润修复": d.get("profit_chg3") is not None and d["profit_chg3"] > 0,
        # 需求正：汽车产量同比>0（2014-03 起有数，覆盖全样本）。
        # 原用新能源汽车产量同比（仅 2023-04 起），会让 2023 前 49 个月默认 False，历史计数不可比。
        "需求正": (d.get("auto_yoy") or 0) > 0,
    }
    return f, sum(1 for v in f.values() if v)


def turn_flags_bottom(d, prev):
    """底部拐点（方向翻转）：本月「由不满足 → 满足」的 4 项。
      价格转正 (al_chg3 由≤0 转>0)
      库存转去化 (wr_chg3 由≥0 转<0)
      毛利转正 (profit_chg3 由≤0 转>0)
      需求转正 (auto_yoy 由≤0 转>0)
    信号 = 本月翻转≥1 项 且 p_pb<50%。
    实测（2019-03 起、12 月前瞻）：信号 n=11 中位 +27.1%（全样本 +11.5%）；
      单独看：库存转去化 n=10 +23.3%、需求转正 n=7 +16.8%、价格转正 n=13 +15.6%（总 15 次、
               另有 2 次无完整 12 月收益）、毛利转正 n=3 +24.0%（总 5 次、3 次有 fwd；
               这 3 次 PB 分位 50.0%/56.4%/70.3% 都 ≥50%，历史上从未进过 11 次信号）。
      11 次信号只有 8 段独立（2023-12~2024-02 连续 3 月、2025-05~2025-06 连续 2 月、其余 6 次单月）。
    ⚠ 样本很小（信号只有 11 次），只做提示、不进档位。顶部向翻转没有信号，故不做。
    """
    f = {}
    for k, name in (("al_chg3", "价格转正"), ("wr_chg3", "库存转去化"),
                    ("profit_chg3", "毛利转正"), ("auto_yoy", "需求转正")):
        a = d.get(k)
        b = prev.get(k) if prev else None
        if a is None or b is None:
            f[name] = False
            continue
        f[name] = (a < 0 and b >= 0) if k == "wr_chg3" else (a > 0 and b <= 0)
    return f, sum(1 for v in f.values() if v)


def inflection_flags_top(d):
    """顶部向拐点确认（镜像 5 项）。"""
    f = {
        "估值高": d.get("p_pb") is not None and d["p_pb"] >= TH_TOP_PB,
        "价格转跌": d.get("al_chg3") is not None and d["al_chg3"] < 0,
        "库存累积": d.get("wr_chg3") is not None and d["wr_chg3"] > 0,
        "利润恶化": d.get("profit_chg3") is not None and d["profit_chg3"] < 0,
        # 需求弱：汽车产量同比<0（与底部「需求正」同一序列；原来用新能源车，
        # 仅 2023-04 起，且 2019-03 以来有 24 个月"缺数据+汽车为负"被算成不成立）
        "需求弱": (d.get("auto_yoy") or 0) < 0,
    }
    return f, sum(1 for v in f.values() if v)


# ==================== ① 申万三级 铝（850551） ====================
SW_API = ("https://www.swsresearch.com/institute-sw/api/"
          "index_analysis/index_analysis_report/")


def _sw_page(pg, ps=500):
    p = {"page": str(pg), "page_size": str(ps), "index_type": "三级行业",
         "start_date": "2005-01-01", "end_date": datetime.now().strftime("%Y-%m-%d"),
         "type": "DAY", "swindexcode": CODE}
    req = urllib.request.Request(SW_API + "?" + urllib.parse.urlencode(p, encoding="utf-8"),
                                 headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=90, context=_ctx()) as r:
        return json.loads(r.read())["data"]


def fetch_sw():
    """申万三级 850551 日线 → 月频（每月最后一个交易日）。"""
    d = _sw_page(1)
    if not d:
        return {}
    pages = math.ceil(d["count"] / 500)
    rows = list(d["results"])
    for pg in range(2, pages + 1):
        time.sleep(1.0)
        dd = _sw_page(pg)
        if not dd:
            print(f"    !! 申万第 {pg}/{pages} 页失败，本次不更新")
            return {}
        rows += dd["results"]
    out = {}
    # 接口按日期降序返回，必须先升序，保证最后写入的是月末
    for x in sorted(rows, key=lambda r: r.get("bargaindate") or ""):
        try:
            mk = (x.get("bargaindate") or "")[:7]
            out[mk] = {
                "close": float(x.get("closeindex")),
                "pb": float(x.get("pb")) if x.get("pb") else None,
                "pe": float(x.get("pe")) if x.get("pe") else None,
            }
        except Exception:
            pass
    return out


# ==================== ② 期货价（新浪） ====================

def fetch_futures(sym):
    """新浪期货主力连续日线 → 月收盘。sym: AL0 / AO0"""
    u = ("https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20_"
         + sym + "=/InnerFuturesNewService.getDailyKLine?symbol=" + sym)
    txt = http_get(u, "https://finance.sina.com.cn/").decode("utf-8", "ignore")
    arr = json.loads(re.search(r"\((\[.*\])\)", txt, re.S).group(1))
    out = {}
    for x in arr:
        try:
            out[x["d"][:7]] = float(x["c"])
        except Exception:
            pass
    return out


# ==================== ③④⑤ 统计局 ====================
NBS_BASE = "https://data.stats.gov.cn/dg/website/publicrelease/web/external"
NBS_ROOT = "fc982599aa684be7969d7b90b1bd0e84"
NBS_REF = "https://data.stats.gov.cn/dg/website/page.html"

CID_AL = "15465b9b175846818afa78afc202970a"
IND_AL_V = "285020b0f5f04357842f9f0d14d52eb1"     # 原铝产量 当期值
IND_AL_Y = "59ac237622fb42f9a1317045812ff801"     # 原铝产量 同比增长
CID_AO = "8bd0f152afbf436e8ac37e49569f5584"
IND_AO_V = "807b33f5b7024ba49dee8522ece12304"
IND_AO_Y = "5e3fdcd3ec524f658a53a5ec5f1768e2"
CID_CAP = "fb24f1182f8a4f3fa92a404581dc7dc5"
IND_CAP = "1ecf27b37c974217860ae26af64be7e0"      # 有色冶炼 产能利用率 当季值
CID_NEV = "8dedd34d41004a03ae790313a34cb27f"
IND_NEV_V = "69dea360563d42f39881a070de56dbee"
IND_NEV_Y = "bbb7c09f8de148b0a7887aea97ec9a34"
CID_PV = "b26bbe4fca814e9197de24852d2011d5"
IND_PV_V = "97951619231f4be6bee905d904d30bc2"
IND_PV_Y = "851109fcaaf348cd8b2989bbc8dba2f6"
# 汽车产量（同比）——2014-03 起有数据，作「需求正」flag 比新能源车（仅 2023-04 起）可靠
CID_AUTO = "508bcbda312b4b1d9a6aba48f6c5c7eb"
IND_AUTO_Y = "7cee2fa00ab44628a8da9118642f8170"


def nbs_rows(cid, inds, dts):
    body = {"cid": cid, "indicatorIds": inds,
            "das": [{"text": "全国", "value": "000000000000"}],
            "dts": [dts], "showType": "1", "rootId": NBS_ROOT}
    j = http_post_json(NBS_BASE + "/stream/esData", body, NBS_REF)
    return j.get("data") or []


def _parse_monthly(rows, n_ind):
    out = [dict() for _ in range(n_ind)]
    for r in rows:
        c6 = str(r.get("code") or "")[:6]
        if len(c6) < 6:
            continue
        mk = f"{c6[:4]}-{c6[4:6]}"
        vals = r.get("values") or []
        for i in range(min(n_ind, len(vals))):
            v = vals[i].get("value")
            if v in (None, ""):
                continue
            try:
                out[i][mk] = float(v)
            except Exception:
                pass
    return out


def fetch_prod():
    """原铝（电解铝）月度产量 + 同比；顺带取氧化铝产量。"""
    rows = nbs_rows(CID_AL, [IND_AL_V, IND_AL_Y], "201401MM-202612MM")
    v, y = _parse_monthly(rows, 2)
    rows2 = nbs_rows(CID_AO, [IND_AO_V, IND_AO_Y], "201401MM-202612MM")
    v2, y2 = _parse_monthly(rows2, 2)
    return {"al": v, "al_yoy": y, "ao": v2, "ao_yoy": y2}


def fetch_cap():
    """有色冶炼 产能利用率（当季值，季度）。dts 必须 YYYYQQSS。"""
    now = datetime.now()
    q = (now.month - 1) // 3 + 1
    # 请求从 2021Q1 开始，但统计局实际只返回 2021Q4（2021-12）之后
    dts = f"202104SS-{now.year}0{q}SS"
    rows = nbs_rows(CID_CAP, [IND_CAP], dts)
    out = {}
    for r in rows:
        c = str(r.get("code") or "")
        if len(c) < 6:
            continue
        try:
            y, qq = int(c[:4]), int(c[4:6])
            v = (r.get("values") or [{}])[0].get("value")
            if v in (None, ""):
                continue
            out[f"{y}-{qq * 3:02d}"] = float(v)
        except Exception:
            pass
    return out


def fetch_demand():
    """新能源汽车 / 太阳能电池 产量 当期值 + 同比。"""
    rows = nbs_rows(CID_NEV, [IND_NEV_V, IND_NEV_Y], "201401MM-202612MM")
    nv, ny = _parse_monthly(rows, 2)
    rows = nbs_rows(CID_PV, [IND_PV_V, IND_PV_Y], "201401MM-202612MM")
    pv, py = _parse_monthly(rows, 2)
    rows = nbs_rows(CID_AUTO, [IND_AUTO_Y], "201401MM-202612MM")
    ay = _parse_monthly(rows, 1)[0]
    return {"nev": nv, "nev_yoy": ny, "pv": pv, "pv_yoy": py, "auto_yoy": ay}


# ==================== ④ 仓单（SHFE 长序列 + 东财近端） ====================
SHFE_WR = ("https://www.shfe.com.cn/data/tradedata/future/dailydata/"
           "{d}dailystock.dat")
SHFE_WR_HTML = ("https://www.shfe.com.cn/data/tradedata/future/stockdata/"
                "dailystock_{d}/ZH/all.html")
WR_START = "2014-12"
SUBTOTAL_KEYS = ("合计", "小计", "总计")


def _shfe_day(ds):
    """某交易日 铝 仓单（吨）。返回 None 表示当日无数据。

    ⚠ 旧 .dat 里含「合计/小计/总计」行，**不能全加**：
      2025-11-17 朴素求和 271,564，官方「总计$$Total」= 69,484（差 3.9 倍）。
      优先取「总计」行；没有就排除小计行再求和。
    ⚠ 2025-11-18 起上期所把仓单日报改成网页版（.dat 404），改抓
      /data/tradedata/future/stockdata/dailystock_{date}/ZH/all.html 的「铝」段。
    """
    try:
        b = http_get(SHFE_WR.format(d=ds), "https://www.shfe.com.cn/", timeout=25)
        j = json.loads(b)
        rows = j.get("o_cursor") or []
        al = [r for r in rows
              if str(r.get("VARID") or "").lower() == "al"
              or str(r.get("VARNAME") or "").startswith("铝$$")]
        if not al:
            return None
        tot = [r for r in al if str(r.get("WHABBRNAME") or "").startswith("总计")]
        if tot:
            return int(float(tot[0].get("WRTWGHTS") or 0))
        return sum(int(float(r.get("WRTWGHTS") or 0)) for r in al
                   if not any(k in str(r.get("WHABBRNAME") or "")
                              for k in SUBTOTAL_KEYS))
    except Exception:
        return _shfe_html_day(ds)


def _shfe_html_day(ds):
    """新版网页仓单（2025-11-18 起）：按品种分段的表格，取「铝」段的「期货」列求和。"""
    try:
        h = http_get(SHFE_WR_HTML.format(d=ds), "https://www.shfe.com.cn/",
                     timeout=25).decode("utf-8", "ignore")
    except Exception:
        return None
    for part in re.split(r'<tr class="el-table__row special_row_type">', h)[1:]:
        m = re.search(r'<div class="cell">([^<]+)</div>', part)
        if not m or m.group(1).strip() != "铝":
            continue
        seg = part.split("special_row_type")[0]
        rows = re.findall(r'<tr class="el-table__row tdBorder">(.*?)</tr>', seg, re.S)
        total = 0.0
        for r in rows:
            tds = [re.sub(r"<[^>]+>", "", x).strip()
                   for x in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
            tds = [x for x in tds if x]
            if len(tds) < 3:
                continue
            try:
                total += float(tds[-2])
            except Exception:
                pass
        return total if rows else None
    return None


def fetch_shfe_wr():
    """SHFE 仓单：按月采月末（向前回退 10 天找交易日）。"""
    path = os.path.join(CACHE, "al_shfe_wr.json")
    old = {}
    if os.path.exists(path):
        try:
            old = json.load(open(path, encoding="utf-8"))
        except Exception:
            old = {}
    # 先把已有缓存搬进统一容器（首个版本可能直接存了 dict）
    if old and "data" not in old:
        old = {"ts": time.time(), "data": old}
    data = dict(old.get("data") or {})
    backup = dict(data)
    if FORCE_REFRESH:
        data = {}          # --refresh：整段重抓（约 85s），失败时用 backup 兜底
    end_m = datetime.now().strftime("%Y-%m")
    # 当月/上月可能未走完（或缓存的是月中值）→ 每次强制重抓
    _prev_m = (datetime.now().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    for _k in (end_m, _prev_m):
        data.pop(_k, None)
    y, m = int(WR_START[:4]), int(WR_START[5:7])
    while True:
        mk = f"{y:04d}-{m:02d}"
        if mk > end_m:
            break
        if mk not in data:
            nxt = datetime(y + (m // 12), m % 12 + 1, 1)
            me = nxt - timedelta(days=1)
            if me.date() > datetime.now().date():
                me = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            got = None
            for back in range(0, 14):
                ds = (me - timedelta(days=back)).strftime("%Y%m%d")
                v = _shfe_day(ds)
                if v is not None:
                    got = v
                    break
            if got is not None:
                data[mk] = got
            time.sleep(0.05)
        m += 1
        if m > 12:
            y, m = y + 1, 1
    # 全量重抓若缺月，用旧缓存兜底（不写残）
    for _k, _v in backup.items():
        data.setdefault(_k, _v)
    json.dump({"ts": time.time(), "data": data}, open(path, "w", encoding="utf-8"))
    return data


def fetch_em_wr():
    """东财 期货库存（只保留最近约 3 个月），仓单 吨。"""
    q = urllib.parse.urlencode({
        "reportName": "RPT_FUTU_STOCKDATA",
        "columns": "SECURITY_CODE,TRADE_DATE,ON_WARRANT_NUM,ADDCHANGE",
        "filter": '(SECURITY_CODE="AL")',
        "pageNumber": "1", "pageSize": "500",
        "sortTypes": "-1", "sortColumns": "TRADE_DATE",
        "source": "WEB", "client": "WEB"})
    j = json.loads(http_get("https://datacenter-web.eastmoney.com/api/data/v1/get?" + q,
                            "https://data.eastmoney.com/"))
    out = {}
    for r in (j.get("result") or {}).get("data") or []:
        d = (r.get("TRADE_DATE") or "")[:10]
        v = r.get("ON_WARRANT_NUM")
        if d and v is not None:
            out[d] = float(v)
    return out


# ==================== ⑥ 现货 / 基差（生意社） ====================

def fetch_spot():
    """生意社现期表：铝 现货价 / 最近合约 / 基差。只有当下值。"""
    for back in range(0, 8):
        d = (datetime.now() - timedelta(days=back)).strftime("%Y-%m-%d")
        try:
            t = http_get(SPOT_URL.format(d=d), "https://www.100ppi.com/").decode(
                "utf-8", "ignore")
        except Exception:
            continue
        for r in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S):
            c = [re.sub(r"<[^>]+>", "", x).replace("&nbsp;", "").strip()
                 for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S)]
            c = [x for x in c if x]
            if c and c[0] == "铝" and len(c) >= 5:
                try:
                    return {"date": d, "spot": float(c[1]),
                            "near_contract": c[2], "near": float(c[3]),
                            "basis": float(c[4]),
                            "basis_pct": float(c[5].rstrip("%"))}
                except Exception:
                    pass
    return {}


# ==================== 组装 ====================

def build():
    sw = cached("al_sw", fetch_sw, 1) or {}
    al = cached("al_price_al0", lambda: fetch_futures("AL0"), 1) or {}
    ao = cached("al_price_ao0", lambda: fetch_futures("AO0"), 1) or {}
    prod = cached("al_prod", fetch_prod, 7) or {}
    cap = cached("al_cap", fetch_cap, 7) or {}
    # 1 天：外层 cached 到期才会调用 fetch_shfe_wr（内层重抓当月/上月），
    # 若用 7 天，当月读数和跨月补月末都要等 7 天 → 之前「当月每次重抓」落空的原因
    wr = cached("al_shfe_wr", fetch_shfe_wr, 1) or {}
    wr_em = cached("al_em_wr", fetch_em_wr, 1) or {}
    dem = cached("al_demand", fetch_demand, 7) or {}
    spot = cached("al_spot", fetch_spot, 1) or {}

    if not sw:
        print("!! 申万 850551 抓取失败，无法继续")
        return [], {}

    pb_series = {m: v.get("pb") for m, v in sw.items() if v.get("pb")}
    # 仓单：SHFE 月度 + 东财近端（转成月度；最近月取东财最新交易日）
    wr_all = dict(wr)
    em_months = {}
    # 东财是日频，按月取「当月最后一个交易日」的值（不是月内最大值）
    for _d in sorted(wr_em or {}):
        em_months[_d[:7]] = wr_em[_d]
    for mk, v in em_months.items():
        wr_all.setdefault(mk, v)

    prod_al = (prod.get("al") or {})
    prod_al_y = (prod.get("al_yoy") or {})
    dem_nev_y = (dem.get("nev_yoy") or {})
    dem_pv_y = (dem.get("pv_yoy") or {})
    dem_auto_y = (dem.get("auto_yoy") or {})

    months = sorted(sw)
    D = []
    for m in months:
        r = {"m": m,
             "close": sw[m].get("close"),
             "pb": sw[m].get("pb"),
             "pe": sw[m].get("pe")}
        r["p_pb"] = exp_pct(pb_series, m)
        r["al"] = al.get(m)
        r["ao"] = ao.get(m)
        prev12 = al.get(_shift(m, -12))
        r["price_yoy"] = (r["al"] / prev12 - 1) if (r["al"] and prev12) else None
        r["spread"] = (r["al"] - 1.93 * r["ao"]) if (r["al"] and r["ao"]) else None
        # 模型完全成本（电价/阳极/其他为假设值）与利润代理
        r["cost"] = (1.93 * r["ao"] + COST_KWH * COST_ELEC
                     + COST_ANODE_T * COST_ANODE + COST_OTHER) if r["ao"] else None
        r["profit"] = (r["al"] - r["cost"]) if (r["al"] and r["cost"]) else None
        # 仓单（当月值；SHFE 缺口时用东财）
        r["wr"] = wr_all.get(m)
        r["wr_src"] = ("shfe" if m in wr else ("em" if m in em_months else None))
        r["wr_pct"] = roll_pct(wr_all, m)
        # 仓单 3 个月变化（方向灯）
        p3 = wr_all.get(_shift(m, -3))
        r["wr_chg3"] = (wr_all[m] / p3 - 1) if (wr_all.get(m) and p3) else None

        # 统计局月度：滞后 1 个月
        sp = asof(prod_al, m, 1)
        r["prod"] = prod_al.get(sp) if sp and _lag_of(m, sp) <= STALE else None
        r["prod_yoy"] = prod_al_y.get(sp) if sp and _lag_of(m, sp) <= STALE else None
        r["prod_ref"] = sp
        sp = asof(dem_nev_y, m, 1)
        r["nev_yoy"] = dem_nev_y.get(sp) if sp and _lag_of(m, sp) <= STALE else None
        sp = asof(dem_pv_y, m, 1)
        r["pv_yoy"] = dem_pv_y.get(sp) if sp and _lag_of(m, sp) <= STALE else None
        # 产能利用率（季度，滞后 1 个月就已公布；这里给 2 个月余量）
        sp = asof(cap, m, 2)
        r["cap"] = cap.get(sp) if sp and _lag_of(m, sp) <= CAP_STALE else None
        r["cap_ref"] = sp
        sp = asof(dem_auto_y, m, 1)
        r["auto_yoy"] = dem_auto_y.get(sp) if sp and _lag_of(m, sp) <= STALE else None

        ky, kn = tier_of(r["p_pb"])
        r["tier"] = ky
        D.append(r)

    # 前瞻收益 + 3 月变化 + 结论状态机
    idx = {d["m"]: i for i, d in enumerate(D)}
    for d in D:
        t = _shift(d["m"], HORIZON)
        j = idx.get(t)
        d["fwd"] = ((D[j]["close"] / d["close"] - 1)
                    if (j is not None and d.get("close")) else None)
        p3 = idx.get(_shift(d["m"], -3))
        for k in ("al", "profit"):
            b = D[p3].get(k) if p3 is not None else None
            d[k + "_chg3"] = (d[k] / b - 1) if (d.get(k) and b) else None
        pm = idx.get(_shift(d["m"], -1))
        prev_p = D[pm].get("p_pb") if pm is not None else None
        d["verdict"], d["verdict_name"] = verdict_of(d.get("p_pb"), prev_p)
        # 底部拐点（翻转）+ 信号
        _prev_d = D[pm] if pm is not None else None
        d["turn_flags"], d["turn_count"] = turn_flags_bottom(d, _prev_d)
        d["bottom_turn"] = bool(d["turn_count"] >= 1
                                and d.get("p_pb") is not None
                                and d["p_pb"] < TURN_PB_MAX)

    cur = dict(D[-1])
    cur["spot"] = spot
    return D, cur


# ==================== 统计 ====================

def verdict_segs(D, key):
    hits = [d for d in D if d.get("verdict") == key]
    out = []
    for d in hits:
        if out and _mi(d["m"]) - _mi(out[-1][-1]["m"]) == 1:
            out[-1].append(d)
        else:
            out.append([d])
    return out


def seg_perf(D, idx_map, sg):
    i = idx_map[sg[0]["m"]]
    end_m = _shift(sg[0]["m"], HORIZON)
    full = end_m in idx_map
    j = idx_map[end_m] if full else len(D) - 1
    c0 = D[i]["close"]
    if not c0:
        return None, None, full
    return ((D[j]["close"] / c0 - 1) if full else None,
            min(D[k]["close"] for k in range(i, j + 1)) / c0 - 1, full)


# ==================== 绘图 ====================

def draw(D, cur, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter

    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC",
                                       "Arial Unicode MS", "STHeiti", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False

    fig = plt.figure(figsize=(15, 19.6))
    outer = fig.add_gridspec(6, 1,
                             height_ratios=[1.05, 0.92, 0.66, 0.58, 0.52, 0.70],
                             hspace=0.33)
    ax0 = fig.add_subplot(outer[0])                  # ① 指数 + 档位 + 政策
    ax1 = fig.add_subplot(outer[1], sharex=ax0)      # ② 估值 × 价格
    ax2 = fig.add_subplot(outer[2], sharex=ax0)      # ③ 成本与利润
    ax3 = fig.add_subplot(outer[3], sharex=ax0)      # ④ 库存
    ax4 = fig.add_subplot(outer[4], sharex=ax0)      # ⑤ 供给与需求
    ax5 = fig.add_subplot(outer[5])                  # ⑥ 结论
    fig.subplots_adjust(left=0.072, right=0.845, top=0.900, bottom=0.032)

    xs = list(range(len(D)))
    labs = [d["m"] for d in D]

    # ---- ① 指数 + 档位底色 + 政策竖线 ----
    cl = [d.get("close") for d in D]
    for i, d in enumerate(D):
        v = d.get("verdict") or "na"
        if v in ("bottom_c", "bottom_w"):
            ax0.axvspan(i - 0.5, i + 0.5, color="#1B7A3F",
                        alpha=0.24 if v == "bottom_c" else 0.10, lw=0, zorder=0)
        elif v in ("top_c", "top_w"):
            ax0.axvspan(i - 0.5, i + 0.5, color="#8E44AD",
                        alpha=0.22 if v == "top_c" else 0.10, lw=0, zorder=0)
        elif v == "mid":
            ax0.axvspan(i - 0.5, i + 0.5, color="#B0B0B0", alpha=0.05, lw=0, zorder=0)
    # 旧体制区间（2017-04 之前）
    if labs and labs[0] < REGIME_START:
        pre = [i for i, m in enumerate(labs) if m < REGIME_START]
        if pre:
            ax0.axvspan(pre[0] - 0.5, pre[-1] + 0.5, color="#777777", alpha=0.10,
                        lw=0, zorder=1)
            ax0.text(pre[0] + 0.5, 0.97, "旧体制（2017-04 前）\n分位不可直接比",
                     fontsize=7.6, color="#666666", va="top", transform=ax0.get_xaxis_transform())
    # 政策竖线
    for (pm, lab, col, short) in POLICY:
        if pm in labs:
            i = labs.index(pm)
            ax0.axvline(i, color=col, lw=1.1, ls=":", alpha=0.85, zorder=3)
            ax0.text(i - 0.6, 0.985, short, rotation=90, fontsize=6.8, color=col,
                     va="top", ha="right", transform=ax0.get_xaxis_transform(),
                     zorder=6)
    for i, d in enumerate(D):
        if d.get("bottom_turn"):
            ax0.axvline(i, ymin=0.0, ymax=0.055, color="#1B7A3F", lw=2.4,
                        alpha=0.95, zorder=6)
    ax0.plot(xs, cl, color="#2E86C1", lw=1.9, zorder=5)
    ax0.set_yscale("log")
    ax0.yaxis.set_major_formatter(FuncFormatter(
        lambda v, _: f"{v/1000:.0f}k" if v >= 1000 else f"{v:.0f}"))
    ax0.set_ylabel("申万三级 850551（对数）", fontsize=10, color="#2E86C1")
    ax0.set_title("① 申万三级「铝」指数走势　｜　绿=底部（深确认/浅待确认）紫=顶部（同）灰=旧体制　｜　底部小绿柱=拐点信号",
                  fontsize=11.4, loc="left", pad=8, fontweight="bold")
    ax0.tick_params(labelbottom=False)

    # ---- ② PB 分位（左） + 铝价同比（右）----
    ax1.axhspan(0, TH_BOT_PB * 100, color="#1B7A3F", alpha=0.10, zorder=0)
    ax1.axhspan(TH_TOP_PB * 100, 100, color="#C0392B", alpha=0.08, zorder=0)
    ax1.axhline(50, color="#888", lw=1.0, ls="--", zorder=2)
    ip = [i for i in xs if D[i].get("p_pb") is not None]
    ax1.plot(ip, [D[i]["p_pb"] * 100 for i in ip], color="#C0392B", lw=2.1,
             label="PB 扩张分位（越低＝越便宜）", zorder=6)
    ax1.set_ylim(-2, 102)
    ax1.set_ylabel("PB 分位（%）", fontsize=10, color="#C0392B")
    ax1b = ax1.twinx()
    iy = [i for i in xs if D[i].get("price_yoy") is not None]
    ax1b.plot(iy, [D[i]["price_yoy"] * 100 for i in iy], color="#D68910", lw=1.6,
              label="铝价同比（%）", zorder=5)
    ax1b.axhline(0, color="#D68910", lw=0.8, ls="--", alpha=0.6)
    ax1b.set_ylabel("铝价同比（%）", fontsize=10, color="#D68910")
    ax1.set_title(
        f"② 估值 × 价格：PB 分位（左，{PB_START} 起）· 铝价同比（右）　｜　"
        f"底部区 PB<{TH_BOT_PB:.0%}｜顶部确认 PB≥{TH_TOP_PB:.0%}",
        fontsize=11.2, loc="left", pad=8, fontweight="bold")
    ax1.tick_params(labelbottom=False)

    # ---- ③ 成本与利润：铝价 / 氧化铝 / 价差 ----
    ia = [i for i in xs if D[i].get("al") is not None]
    ax2.plot(ia, [D[i]["al"] for i in ia], color="#2E86C1", lw=1.8, label="沪铝主力（元/吨）")
    io_ = [i for i in xs if D[i].get("ao") is not None]
    if io_:
        ax2.plot(io_, [D[i]["ao"] for i in io_], color="#8E44AD", lw=1.6,
                 label="氧化铝主力（元/吨，2023-06 起）")
    isp = [i for i in xs if D[i].get("spread") is not None]
    if isp:
        ax2.plot(isp, [D[i]["spread"] for i in isp], color="#1B7A3F", lw=1.5,
                 ls="--", label="价差 = 铝价 − 1.93×氧化铝（未扣电力）")
    # 模型完全成本（电价/阳极为假设值）与研报口径区间
    ic = [i for i in xs if D[i].get("cost") is not None]
    if ic:
        ax2.plot(ic, [D[i]["cost"] for i in ic], color="#7D3C98", lw=1.6,
                 label="模型完全成本（电0.45/阳极4500/其他1000）")
        _i0 = next((i for i, m in enumerate(labs) if m >= "2025-01"), None)
        if _i0 is not None:
            for _v in COST_ANCHOR:
                ax2.plot([_i0, len(D) - 1], [_v, _v], color="#7D3C98", lw=0.9,
                         ls=":", alpha=0.8)
            ax2.text(_i0, COST_ANCHOR[1] + 450,
                     "研报含税完全成本 16,177–16,243（2026）",
                     fontsize=7.2, color="#7D3C98", zorder=8,
                     bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none",
                               alpha=0.85))
    ax2.legend(loc="upper left", fontsize=7.8, framealpha=0.92, ncol=2)
    ax2.set_ylabel("元/吨", fontsize=10)
    ax2.set_title("③ 成本与利润：铝价 / 氧化铝 / 价差 / 模型完全成本（成本为验证项，不进档位）",
                  fontsize=11.2, loc="left", pad=8, fontweight="bold")
    ax2.tick_params(labelbottom=False)

    # ---- ④ 库存：仓单 ----
    iw = [i for i in xs if D[i].get("wr") is not None]
    if iw:
        ax3.plot(iw, [D[i]["wr"] / 1000 for i in iw], color="#C0392B", lw=1.6,
                 label="SHFE 铝仓单（千吨）")
    ax3.set_ylabel("千吨", fontsize=10, color="#C0392B")
    ax3b = ax3.twinx()
    ipw = [i for i in xs if D[i].get("wr_pct") is not None]
    if ipw:
        ax3b.plot(ipw, [D[i]["wr_pct"] * 100 for i in ipw], color="#1B7A3F",
                  lw=1.4, ls="--", label="仓单滚动 60 月分位（%）")
    ax3b.set_ylabel("分位（%）", fontsize=10, color="#1B7A3F")
    h1, l1 = ax3.get_legend_handles_labels()
    h2, l2 = ax3b.get_legend_handles_labels()
    ax3.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=8.2, framealpha=0.92)
    # 方向灯：近 3 个月仓单变化
    _chg = next((D[i].get("wr_chg3") for i in reversed(xs)
                 if D[i].get("wr_chg3") is not None), None)
    if _chg is not None:
        _lab = "去库加速" if _chg <= -0.20 else ("去库放缓" if _chg < 0 else "累库")
        _c = "#1B7A3F" if _chg < 0 else "#C0392B"
        ax3.text(0.985, 0.94, f"仓单近 3 月 {_chg:+.1%}（{_lab}）",
                 transform=ax3.transAxes, ha="right", va="top", fontsize=9.2,
                 color=_c, fontweight="bold")
    ax3.set_title("④ 库存：交易所仓单（SHFE 2014-12 至今；2025-11-18 起为网页版，已无缺口）",
                  fontsize=11.2, loc="left", pad=8, fontweight="bold")
    ax3.tick_params(labelbottom=False)

    # ---- ⑤ 供给与需求 ----
    ipd = [i for i in xs if D[i].get("prod_yoy") is not None]
    ax4.plot(ipd, [D[i]["prod_yoy"] for i in ipd], color="#2E86C1", lw=1.6,
             label="原铝产量同比（%）")
    ine = [i for i in xs if D[i].get("nev_yoy") is not None]
    ax4.plot(ine, [D[i]["nev_yoy"] for i in ine], color="#D68910", lw=1.3,
             label="新能源汽车产量同比（%）")
    ipv = [i for i in xs if D[i].get("pv_yoy") is not None]
    ax4.plot(ipv, [D[i]["pv_yoy"] for i in ipv], color="#1B7A3F", lw=1.3,
             label="太阳能电池产量同比（%）")
    iauto = [i for i in xs if D[i].get("auto_yoy") is not None]
    ax4.plot(iauto, [D[i]["auto_yoy"] for i in iauto], color="#7D3C98", lw=1.1,
             ls=":", label="汽车产量同比（%，需求 flag）")
    ax4.axhline(0, color="#888", lw=0.8)
    ax4.set_ylabel("同比（%）", fontsize=10)
    ax4b = ax4.twinx()
    icap = [i for i in xs if D[i].get("cap") is not None]
    if icap:
        ax4b.plot(icap, [D[i]["cap"] for i in icap], color="#C0392B", lw=1.5,
                  marker="o", ms=2.6, label="有色冶炼产能利用率（%，季度）")
    ax4b.set_ylabel("产能利用率（%）", fontsize=10, color="#C0392B")
    h1, l1 = ax4.get_legend_handles_labels()
    h2, l2 = ax4b.get_legend_handles_labels()
    ax4.legend(h1 + h2, l1 + l2, loc="lower left", fontsize=8.0, framealpha=0.92,
               ncol=2)
    ax4.set_title("⑤ 供给与需求：产量 / 汽车 / 新能源车 / 光伏 / 产能利用率（2021Q4 起）",
                  fontsize=11.2, loc="left", pad=8, fontweight="bold")
    ax4.tick_params(labelbottom=False)
    # ---- x 轴年份刻度：① 与 ⑤ 显示，中间三张共用轴不重复标 ----
    _yticks = [i for i, m in enumerate(labs) if m[5:7] == "01"]
    if _yticks:
        ax0.set_xticks(_yticks)
        ax0.set_xticklabels([labs[i][:4] for i in _yticks])
        ax0.tick_params(axis="x", labelbottom=True, labelsize=8.6, pad=2)
        ax4.tick_params(axis="x", labelbottom=True, labelsize=8.6, pad=2)

    # ---- ⑥ 结论 ----
    ax5.set_xlim(0, 1)
    ax5.set_ylim(0, 1)
    ax5.axis("off")
    kv = cur.get("verdict") or "na"
    kn = VERDICT_NAMES.get(kv, "数据缺失")
    col = VCOL.get(kv, "#999999")

    def fv(v, fmt, alt="—"):
        return format(v, fmt) if v is not None else alt

    ax5.set_title("⑥ 当前档位与结论（底部区 / 中间区 / 顶部确认）",
                  fontsize=11, loc="left", pad=8, fontweight="bold")
    y = 0.97
    _wr_chg = next((D[i].get("wr_chg3") for i in reversed(xs)
                    if D[i].get("wr_chg3") is not None), None)
    _wr_lab = ("去库加速" if (_wr_chg is not None and _wr_chg <= -0.20) else
               "去库放缓" if (_wr_chg is not None and _wr_chg < 0) else
               "累库" if _wr_chg is not None else "—")
    _spot = cur.get("spot") or {}
    _basis = _spot.get("basis")
    _wr_chg_s = ("%+.1f%%" % (_wr_chg * 100)) if _wr_chg is not None else "—"
    _wr_pct_s = (fv(cur.get("wr_pct") * 100 if cur.get("wr_pct") is not None else None, ".0f") + "%")
    _basis_s = (f"　｜　基差 {_basis:+.0f}（{_spot.get('basis_pct')}%）"
                if _basis is not None else "")
    _fb, _fc = inflection_flags(cur)
    _fbt, _fct = inflection_flags_top(cur)
    _fb_s = " ".join(("✓" + k) for k, v in _fb.items() if v) or "（无）"
    _ft_s = " ".join(("✓" + k) for k, v in _fbt.items() if v) or "（无）"
    if kv.endswith("_w"):
        _kw = "（首月，需连续 2 月确认）"
    elif kv.endswith("_c"):
        _kw = "（已连续 2 月）"
    else:
        _kw = ""
    _now_d = datetime.now()
    _partial = (labs[-1] == _now_d.strftime("%Y-%m")) if labs else False
    _part_s = (f"　｜　{labs[-1]} 为月内数据（截至 {_now_d:%m-%d}），非月末"
               if _partial else "")
    _prev_d = D[-2] if len(D) >= 2 else None
    _prev_s = ("　｜　上月已收：%s（PB 分位 %s）" % (
        VERDICT_NAMES.get(_prev_d.get("verdict") or "", "数据缺失"),
        fv(_prev_d.get("p_pb"), ".1%")) if (_partial and _prev_d) else "")
    _tf = cur.get("turn_flags") or {}
    _tnames = "、".join(k for k, v in _tf.items() if v)
    _turn_body = (("%s（本期翻转 %d 项%s）"
                   % ("有信号" if cur.get("bottom_turn") else "无信号",
                      cur.get("turn_count") or 0,
                      ("：" + _tnames) if _tnames else ""))
                  + "　｜　口径：翻转≥1项且 p_pb<50%；历史 n=11 中位 +27.1%（样本小，仅提示）"
                  + ("；月内值可能回摆" if _partial else ""))
    blocks = [
        ("估值位置（进档位）",
         f"PB 分位 {fv(cur.get('p_pb'), '.1%')}　→　{kn}{_kw}{_prev_s}"),
        ("成本距离（验证）",
         f"铝价 {fv(cur.get('al'), ',.0f')} vs 模型成本 {fv(cur.get('cost'), ',.0f')}"
         f"　｜　毛利 {fv(cur.get('profit'), '+.0f')}（未含折旧/费用）　｜　价差 {fv(cur.get('spread'), ',.0f')}"),
        ("库存边际（验证）",
         f"仓单 {fv(cur.get('wr'), ',.0f')} 吨，近 3 月 {_wr_chg_s}（{_wr_lab}）"
         f"　｜　分位 {_wr_pct_s}{_basis_s}"),
        ("拐点确认（验证）",
         f"底部向 {_fc}/5：{_fb_s}　｜　顶部向 {_fct}/5：{_ft_s}"),
        ("底部拐点（提示）",
         _turn_body),
    ]
    for _head, _body in blocks:
        ax5.text(0.02, y, _head, fontsize=9.4, fontweight="bold", color="#444444", va="top")
        ax5.text(0.255, y, _body, fontsize=10.2, color="#111111", va="top")
        y -= 0.10
    ax5.axhline(y + 0.03, color="#DDDDDD", lw=0.8)
    ax5.text(0.02, y - 0.02, "结论", fontsize=10.2, fontweight="bold",
             color="#444444", va="top")
    ax5.text(0.02, y - 0.09, kn, fontsize=22, fontweight="bold", color=col, va="top")
    ax5.text(0.26, y - 0.12,
             "档位只用 PB 分位（可回测）；成本、库存、拐点做产业验证，不进档位。",
             fontsize=9.0, color="#777777", va="top")
    ax5.text(0.02, y - 0.24,
             "已知缺口：社会库存（周度需抓文章）、运行产能/开工率（周度需抓文章）、分省电价。",
             fontsize=8.4, color="#B22222", va="top")
    ax5.text(0.02, y - 0.31,
             "政策竖线见 ① 图：2017-04 天花板 / 2021-08 电价 / 2024-11 退税 / 2025-03 方案。",
             fontsize=8.4, color="#777777", va="top")
    ax5.text(0.02, y - 0.38,
             "成本模型 = 1.93×氧化铝 + 13500kWh×0.45 + 0.45t×4500 + 其他1000（假设值），未含折旧/期间费用；"
             "研报含税完全成本 16,177–16,243（2026）。",
             fontsize=8.0, color="#999999", va="top")
    ax5.text(0.02, y - 0.45,
             "仓单：SHFE 2014-12 至今（2025-11-18 起网页版）；"
             "拐点 5 项＝估值低/价格止跌/库存去化/利润修复/需求正（汽车产量同比>0）；"
             "顶部镜像＝估值高/价格转跌/库存累积/利润恶化/需求弱（汽车同比<0）。",
             fontsize=8.0, color="#999999", va="top")

    # ---- 标题 ----
    fig.text(0.5, 0.963, "电解铝 · 周期位置判断（PB 估值 × 铝价 × 库存）",
             ha="center", fontsize=19, fontweight="bold")
    fig.text(0.5, 0.941,
             f"PB {fv(cur.get('pb'), '.2f')}（分位 {fv(cur.get('p_pb'), '.1%')}） × "
             f"铝价 {fv(cur.get('al'), ',.0f')}（同比 "
             f"{fv(cur.get('price_yoy') * 100 if cur.get('price_yoy') is not None else None, '+.1f')}%）"
             f"　→　{kn}　｜　PB 定估值位置，成本/库存做验证{_part_s}",
             ha="center", fontsize=11.4, color="#B22222", fontweight="bold")
    fig.text(0.072, 0.010,
             "数据：申万三级 850551 + 新浪期货 AL0/AO0 + 统计局 原铝产量/产能利用率/新能源车/光伏 + "
             "SHFE 仓单（2014-12 至今）+ 生意社现货　｜　"
             f"分位=2017-04 起扩张分位（最少 {PB_MIN} 月）　｜　前瞻 {HORIZON} 个月　｜　"
             f"生成 {datetime.now():%Y-%m-%d %H:%M}",
             fontsize=8, color="#999999")

    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


# ==================== main ====================

def main():
    print("━━━ 电解铝 周期面板 ━━━")
    t0 = time.time()
    D, cur = build()
    if not D:
        return
    print(f"申万三级 850551 月度 {len(D)} 期  {D[0]['m']} ~ {D[-1]['m']}"
          f"（抓取 {time.time() - t0:.0f}s）")
    _now_m = datetime.now().strftime("%Y-%m")
    if D[-1]["m"] < _now_m:
        print(f"  !! 数据最新月份 {D[-1]['m']} 落后于当前 {_now_m}（源未更新或抓取失败）")
    if D[-1].get("p_pb") is None:
        print("  !! 最新月 PB 分位缺失 → 结论报「数据缺失」")
    print(f"\n当前 {cur['m']}")
    print(f"  PB            {cur.get('pb')}   扩张分位 {cur.get('p_pb'):.1%}" if cur.get("p_pb") is not None
          else "  PB            缺失")
    print(f"  铝价          {cur.get('al')} 元/吨   同比 "
          f"{(cur.get('price_yoy') * 100 if cur.get('price_yoy') is not None else float('nan')):+.1f}%")
    print(f"  氧化铝        {cur.get('ao')}   价差 {cur.get('spread')}")
    print(f"  模型完全成本  {cur.get('cost')}   利润代理 {cur.get('profit')} 元/吨")
    print(f"  仓单 3 月变化 {cur.get('wr_chg3')}")
    print(f"  仓单          {cur.get('wr')} 吨（{cur.get('wr_src')}）"
          f"  滚动分位 {cur.get('wr_pct')}")
    print(f"  原铝产量      {cur.get('prod')} 万吨 同比 {cur.get('prod_yoy')}% （截至 {cur.get('prod_ref')}）")
    print(f"  产能利用率    {cur.get('cap')}%（截至 {cur.get('cap_ref')}）")
    print(f"  新能源汽车产量同比 {cur.get('nev_yoy')}%　光伏电池 {cur.get('pv_yoy')}%")
    print(f"\n当前结论  {cur.get('verdict_name') or '数据缺失'}"
          f"（位置={TIER_NAMES.get(cur.get('tier') or 'na')}）")
    _fb, _fc = inflection_flags(cur)
    print("底部向拐点 %d/5：" % _fc + " ".join(("%s%s" % ("✓" if v else "✗", k))
                                          for k, v in _fb.items()))
    _fbt, _fct = inflection_flags_top(cur)
    print("顶部向拐点 %d/5：" % _fct + " ".join(("%s%s" % ("✓" if v else "✗", k))
                                           for k, v in _fbt.items()))
    _tfn = "、".join(k for k, v in (cur.get("turn_flags") or {}).items() if v)
    print("底部拐点信号（提示）：%s（本期翻转 %d 项%s）"
          % ("有信号" if cur.get("bottom_turn") else "无信号",
             cur.get("turn_count") or 0, ("：" + _tfn) if _tfn else ""))

    idx_map = {d["m"]: i for i, d in enumerate(D)}
    print(f"\n【按档位统计（未来 {HORIZON} 个月，仅作参考；n 为月度数，段首收益见下方）】")
    for key in ("bottom_c", "bottom_w", "mid", "top_w", "top_c"):
        segs = verdict_segs(D, key)
        vals = [d["fwd"] for sg in segs for d in sg if d["fwd"] is not None]
        if len(vals) < 4:
            print(f"  {VERDICT_NAMES[key]:<6} 样本不足（n={len(vals)}）")
            continue
        v = sorted(vals)
        print(f"  {VERDICT_NAMES[key]:<6} n={len(v):<4} 中位 {_median(v) * 100:>+7.1f}%  "
              f"最差 {min(v) * 100:>+7.1f}%   共 {len(segs)} 段")
        for sg in segs:
            ret, mdd, full = seg_perf(D, idx_map, sg)
            span = len(D) - 1 - idx_map[sg[0]["m"]]
            if full and ret is not None:
                print(f"      {sg[0]['m']}~{sg[-1]['m']}  {len(sg):2}月  段首后{HORIZON}月 "
                      f"{ret * 100:>+8.1f}%   期间最大回撤 {mdd * 100:>+6.1f}%")
            else:
                print(f"      {sg[0]['m']}~{sg[-1]['m']}  {len(sg):2}月  未满(仅{span}月)  "
                      f"至今最大回撤 {mdd * 100:>+6.1f}%")
    # ④ 仓单覆盖提示
    miss = [d["m"] for d in D if d.get("wr") is None and "2014-12" <= d["m"] <= "2026-12"]
    if miss:
        print(f"\n  仓单缺口: {len(miss)} 个月（{miss[0]} ~ {miss[-1]}），图上留白")

    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "al_panel_%s.png" % datetime.now().strftime("%Y%m%d_%H%M%S"))
    draw(D, cur, path)
    # 固定文件名 alias（历史版本留时间戳存档，避免"到底是哪张"）
    latest = os.path.join(OUT, "al_panel_latest.png")
    shutil.copyfile(path, latest)
    print(f"\n图已生成 {latest}（历史版本：{os.path.basename(path)}）")


if __name__ == "__main__":
    main()
