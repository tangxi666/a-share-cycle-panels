#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
半导体 · 周期相位监控（PB × 电子设备 PPI，存货作否决项）

定位
  监控行业周期「顶部 / 底部」的区别，不是找大顶大底。
  输出的是相位（底部区 / 中间区 / 高位待确认 / 顶部确认），不是买卖点。

三个指标与方向（截至 2026-12，24 个月前瞻，Spearman）
  PB 分位          −0.772  ← 越便宜，之后涨得越多（负号，别写成正的）
  电子产成品存货    −0.712  ← 越轻，之后表现越好
  电子设备 PPI      −0.371  ← 价格端，方向同样为负

四档（含滞回，历史 24 个月前瞻）：
  底部区      PB分位 <33%（存货分位≥67% 时否决）  n=34 / 4 段 / 中位 +157.6% / 最差 +20.7%
  中间区      其余                                n=48 / 10 段 / 中位 +48.1%
  高位待确认  PB分位 ≥2/3 但 PPI ≤ 100           n=51 /  7 段 / 中位  +2.1% / 最差 -48.0%
  顶部确认    PB分位 ≥2/3 且 PPI > 100            n=12 /  2 段 / 中位 -37.1% / 最差 -47.4% / 最好 -22.4%
  只判 PB 贵（不加价格端）：n=59 / 8 段 / 中位仅 -5.5%

为什么顶部用 PPI 的绝对水平，而不是分位（第二版修正，重要）
  电子 PPI 长期通缩，年均 97~99。60 个月分位高，只说明「比过去 5 年跌得少」，
  不代表价格在涨。实测旧的分位口径命中的 18 个月里，有 10 个月 PPI 仍在 100 及以下：
  2020-05~2020-09 那一段是 PPI 99.0 在报「顶部」，2026-02/03 也是 98.4/99.1。
  把这批「仍在通缩」的月份单独拉出来看，其后 24 个月中位是 +7.2%——完全没有信号。
  改用绝对水平（同比转正）后：n=8 / 3 段 / 中位 -39.7% / 最好 -35.5%，每段都跌。
  代价是要放弃 2015 年——那年是杠杆牛，PPI 一路 98.5，价格端没有确认，
  按新规则当时会落在「高位待确认」，这个标签其实更准确。

为什么底部以 PB 为主，存货只在高位否决
  样本内没有任何一个月同时满足「PB<33% 且 存货分位≥67%」，这条否决从未触发；
  而旧规则要求「存货分位<33%」，把 2024-06~09 这 4 个月挡掉了——那 4 个月其后
  24 个月分别是 +330% / +164% / +216% / +135%，是全样本最好的一段。
  独立段数也从 1 段变成 4 段。存货仍然进面板（②和④），只是不再当底部闸门。

滞回（防止档位来回跳）
  2026-09~12 的 PB 分位是 85% / 61% / 69% / 67%，静态判定会给出
  顶部→中间→顶部→顶部。现在进入顶部后，PB 跌破 50% 或 PPI 不再 >100 才退出，
  同一轮周期不再断成两截。

发布滞后（关键口径）
  《按行业分工业企业主要经济指标》次月 27 日发布，分行业 PPI 次月 9 日发布。
  所以在 k 月月末，k 月的存货/PPI 客观上还不存在。历史统计一律按 lag=1 对齐，
  否则 24 月前瞻统计会偷看 1 个月（实测会把 (PB中位,存货高位) 格的中位
  从 -12.2% 算成 -22.4%）。数据断更超过 MAX_STALE 个月就当缺失，不再沿用。

其他已知口径
  统计局 1 月存货与 2 月合并公布，所以 1~2 月取到的是同一个值。
  PB 分位 2013 起可算、存货分位 2021 起可算，更早的月份不判档位。

层级
  ① 指数走势 + 相位底色（绿=底部区 橙=高位待确认 红=顶部确认）
  ② PB 分位 + 电子存货分位
  ③ 电子设备 PPI：绝对水平（100 = 顶部确认门槛）+ 滚动分位（参考）
  ④ 辅助指标表（不进公式）
  ⑤ 当前档位 / 结论 / 边界余量 / 最相似的历史月份

数据源
  半导体 PB      申万宏源 801081
  电子产成品存货   统计局 V2.0  按行业分工业企业主要经济指标
  电子设备 PPI    统计局 V2.0  分行业工业生产者出厂价格指数

用法
  ../cyb_div_ratio/.venv/bin/python semi_panel.py
"""

import bisect
import json
import os
import ssl
import statistics
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime

CODE = "801081"
NAME = "半导体"
HORIZON = 24
MIN_N = 5          # 少于这么多「月」不给统计结论（格与档位共用同一门槛）

# 发布滞后（月）：于 k 月月末，k-1 月的存货/PPI 才是已公开的最新值
INV_LAG = 1
PPI_LAG = 1
# 数据断更后最多沿用几个月。超过就当「没有」，让分位和档位一起变空，
# 而不是拿半年前的值继续算分位、图上却看不出来。
# 按「对齐月（已扣发布滞后）」计：正常时 PPI 差 0 个月、存货差 0~1 个月，
# 设 4 会让断更 5 个月的 PPI 还在支撑「顶部确认」，所以取 2。
# 代价：统计局若整月延迟（历史上出现过），当期值会变 None、面板显示「数据不足」——
# 这是有意的取舍，宁缺不错，别以为接口坏了。
MAX_STALE = 2

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
CACHE = os.path.join(HERE, "cache")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36")

NBS_BASE = "https://data.stats.gov.cn/dg/website/publicrelease/web/external"
NBS_ROOT = "fc982599aa684be7969d7b90b1bd0e84"
ROOT_Q = "a94b8b7365a94874968cabbe392cf679"          # 季度数据根节点
INV_CID = "173e2da983644148ba35f880d0494d90"         # 按行业分工业企业主要经济指标
CID_CAPUTIL = "fb24f1182f8a4f3fa92a404581dc7dc5"     # 按行业分工业产能利用率
CID_PROD = "decec4300f1249e89e409a64ac403ad8"        # 集成电路产量
KW_ELEC = "计算机、通信和其他电子设备制造业"

# 分行业 PPI：统计局按年份分段，末段截止月动态生成（原为硬编码 202611，会静默冻结）
PPI_SEGS = [
    ("8c1e3ad3a3a449559f9447918450e193", "201401MM-201712MM"),
    ("a9a6bab463334e6c8dc2c66cf114a25e", "201801MM-202512MM"),
    ("8bc27b5fd28e46df9b8fda8a5d336306", "202601MM-{end}"),
]


# ==================== 通用小工具 ====================

def _shift(mk, k):
    """YYYY-MM 前后推 k 个月"""
    y, mo = int(mk[:4]), int(mk[5:7]) + k
    y += (mo - 1) // 12
    mo = (mo - 1) % 12 + 1
    return f"{y:04d}-{mo:02d}"


def _mi(mk):
    """YYYY-MM → 连续月序号"""
    return int(mk[:4]) * 12 + int(mk[5:7])


def _mm_end(offset=2):
    """NBS 月度 dts 的截止月，如 202702MM（给未来月份无害，接口只返回已有的）"""
    t = datetime.now()
    y, m = t.year, t.month + offset
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f"{y:04d}{m:02d}MM"


def _ss_end(offset=2):
    """NBS 季度 dts 的截止季，如 202701SS"""
    t = datetime.now()
    y, m = t.year, t.month + offset
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f"{y:04d}{(m - 1) // 3 + 1:02d}SS"


def ym_of(key):
    """把统计局的原始 code 归一成 YYYY-MM（季度 code 原样返回）"""
    k = str(key)
    if "Q" in k:
        return k
    if k.endswith("MM"):
        k = k[:6]
    if len(k) == 6 and k.isdigit():
        return f"{k[:4]}-{k[4:6]}"
    return k


def stale_months(mk):
    """某个 YYYY-MM 距现在多少个月"""
    if not mk:
        return None
    return _mi(f"{datetime.now():%Y-%m}") - _mi(mk)


def _dw(s):
    """字符串的终端显示宽度（中日韩字符占 2 列）"""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in str(s))


def _pad(s, width, right=False):
    """按显示宽度补齐，中文表格才不会错位"""
    gap = max(0, width - _dw(s))
    return (" " * gap + str(s)) if right else (str(s) + " " * gap)


# ==================== 档位（全文件唯一入口） ====================

BAND = [0.0, 1 / 3, 2 / 3, 1.0001]
BAND_NAMES = ["低位", "中位", "高位"]

TOP_PPI = 100.0            # 价格端确认门槛 = PPI 同比转正（上年同月=100 之上）
TOP_EXIT_PB = 0.50         # 滞回：进入顶部后，PB 分位跌破 50% 或 PPI 不再 >100，任一满足即退出
BOTTOM_VETO_INV = 2 / 3    # 存货分位 ≥67% 时不给底部区（样本内从未触发，留作护栏）


def band(v):
    """分位值 → 0/1/2 档。None 返回 None。"""
    if v is None:
        return None
    for i in range(3):
        if BAND[i] <= v < BAND[i + 1]:
            return i
    return 2


TIER_NAMES = {"bottom": "底部区", "mid": "中间区", "pending": "高位待确认",
              "top": "顶部确认", "na": "数据不足"}
TIER_COLORS = {"bottom": "#1B7A3F", "pending": "#D68910",
               "top": "#C0392B", "mid": "#8C8C8C"}


def tier_of(p_pb, p_inv, ppi):
    """四档相位（静态判定，不含滞回）。返回 (key, 中文名, 说明)。

    顶部用 PPI 的【绝对水平】而不是分位 —— 这是第二版修正：
      电子 PPI 长期通缩（年均 97~99 之间），60 月分位高只说明「比过去 5 年跌得少」，
      不代表价格在涨。实测旧的分位规则命中的 18 个月里，有 10 个月 PPI 仍在 100 及以下，
      2020-05~2020-09 那一段甚至是 PPI 99.0 在报「顶部」。

    底部以 PB 为主，存货只在历史高位时否决：
      样本内没有任何一个月同时满足「PB<33% 且 存货分位≥67%」，这条否决从未触发；
      而旧规则的「存货分位<33%」把 2024-06~09 挡掉了，那 4 个月其后 24 月是 +135%~+330%。
      换句话说：存货那条腿在底部这一侧没有提供过任何信息。
    """
    if p_pb is None:
        return "na", TIER_NAMES["na"], "PB 分位缺失"
    if p_pb < BAND[1]:
        if p_inv is not None and p_inv >= BOTTOM_VETO_INV:
            return "mid", TIER_NAMES["mid"], f"估值便宜，但存货分位 {p_inv:.0%} 在历史高位"
        return "bottom", TIER_NAMES["bottom"], ""
    if p_pb >= BAND[2]:
        if ppi is None:
            return "na", TIER_NAMES["na"], "PB 已贵，但 PPI 缺失，无法判定顶部/待确认"
        if ppi > TOP_PPI:
            return "top", TIER_NAMES["top"], ""
        return ("pending", TIER_NAMES["pending"],
                f"PB 已贵，但 PPI {ppi:.1f} 未转正（价格端没确认）")
    return "mid", TIER_NAMES["mid"], ""


def tier_seq(D):
    """带滞回的档位序列。顶部一旦进入，PB 分位跌破 50% 或 PPI 不再 >100 即退出。

    不加滞回会来回跳档：2026-09~12 的 PB 分位是 85%/61%/69%/67%，静态判定给出
    顶部→中间→顶部→顶部。滞回把这个缺口补上，同一轮周期不会断成两截。
    """
    out, state = [], None
    for d in D:
        raw = tier_of(d["p_pb"], d["p_inv"], d["ppi"])[0]
        if raw == "top":
            state = "top"
        elif (state == "top" and d["p_pb"] is not None and d["p_pb"] >= TOP_EXIT_PB
              and d["ppi"] is not None and d["ppi"] > TOP_PPI):
            state = "top"
        else:
            state = raw
        out.append(state)
    return out


def tier_margin(p_pb, p_inv, ppi, state):
    """当前档位离「会改变档位的那条边界」还有多少。

    周期监控最怕的不是结论对不对，是结论贴着阈值。这里把余量直接摆出来。
    返回 [(指标名, 余量, 单位, 窄阈值, 说明), ...]
    余量已换算成可读单位：分位差 → 百分点(pp)，PPI → 指数点。
    """
    out = []
    if p_pb is None:
        return out
    if state == "top":
        if ppi is not None:
            out.append(("PPI", ppi - TOP_PPI, "", 1.0, "再跌这么多就退出顶部"))
        out.append(("PB 分位", (p_pb - TOP_EXIT_PB) * 100, "pp", 2.0,
                    "再跌这么多就退出顶部（滞回下沿，与 PPI 任一触发即退出）"))
    elif state == "pending":
        # 出口在「上」：PPI 转正就升档，所以余量 = 门槛 - 现值
        if ppi is not None:
            out.append(("PPI", TOP_PPI - ppi, "", 1.0, "再涨这么多就转正、升为顶部确认"))
        out.append(("PB 分位", (p_pb - BAND[2]) * 100, "pp", 2.0, "跌破则回到中间区"))
    elif state == "bottom":
        # 出口也在「上」
        out.append(("PB 分位", (BAND[1] - p_pb) * 100, "pp", 2.0, "再涨这么多就离开底部区"))
        if p_inv is not None:
            out.append(("存货分位", (BOTTOM_VETO_INV - p_inv) * 100, "pp", 2.0,
                        "再高这么多就否决底部区"))
    else:
        out.append(("PB 下沿", (p_pb - BAND[1]) * 100, "pp", 2.0, "跌破这么多进入底部区"))
        out.append(("PB 上沿", (BAND[2] - p_pb) * 100, "pp", 2.0,
                    "升破这么多进入高位侧（PPI 转正才是顶部）"))
    return out


def margin_parts(mg):
    """tier_margin 的显示文本：(余量文本, 是否贴边)"""
    txt = "边界余量\u3000" + " · ".join(f"{n} {g:+.1f}{u}" for n, g, u, _, _ in mg)
    narrow = [m for m in mg if abs(m[1]) < m[3]]
    if narrow:
        n0 = narrow[0]
        return (f"注意：{n0[0]}距门槛仅 {abs(n0[1]):.1f}{n0[2]}，下月可能翻档", True)
    return (txt, False)


def segments(months):
    """把命中月份按连续性归并成段 —— 24 月窗口重叠，段数才是有效样本量"""
    out = []
    for m in months:
        if out and _mi(m) - _mi(out[-1][-1]) == 1:
            out[-1].append(m)
        else:
            out.append([m])
    return out


# ==================== 缓存（自然日 TTL + 失败回退） ====================

def cached(key, fn, days=1.0):
    """有效期按「自然日」算：跨过零点就算过期，不是隔 24 小时。
    days=1 → 只认当天写入的缓存。抓取失败时沿用旧缓存，绝不返回空把好数据冲掉。"""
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
            age = (datetime.now().date()
                   - datetime.fromtimestamp(os.path.getmtime(p)).date()).days
            if age <= int(days) - 1:
                return old
    try:
        obj = fn()
    except Exception as e:
        print(f"  ! {key} 抓取异常 {type(e).__name__}: {e}")
        obj = None
    # 一条都没抓到：沿用旧缓存，且不写盘（保留旧 mtime，下次运行会重试）
    if not obj and old is not None:
        print(f"  ! {key} 抓取为空，沿用旧缓存（下次运行重试）")
        return old
    # 抓到部分数据时逐子键合并，避免残缺数据覆盖好数据
    if isinstance(obj, dict) and isinstance(old, dict):
        merged = dict(old)
        missing = []
        for k, v in obj.items():
            if v is not None:
                merged[k] = v
            elif k in old:
                missing.append(k)
        if missing:
            print(f"  ! {key} 中 {len(missing)} 个月为空，沿用旧缓存")
        obj = merged
    elif isinstance(obj, list) and isinstance(old, list):
        if len(obj) < len(old):
            print(f"  ! {key} 新数据 {len(obj)} 条少于旧的 {len(old)} 条，沿用旧缓存")
            obj = old
    if obj:
        try:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False)
        except Exception as e:
            print(f"  ! {key} 写缓存失败 {type(e).__name__}")
        return obj
    if old is not None:
        return old
    return obj if obj is not None else []


# ==================== 统计局取数 ====================

def _nbs_headers():
    return {"User-Agent": UA, "Referer": "https://data.stats.gov.cn/",
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://data.stats.gov.cn", "Connection": "close"}


_IND_CACHE = {}


def nbs_inds(cid):
    """按 cid 取指标清单（进程内缓存，避免同一 cid 反复请求）"""
    if cid in _IND_CACHE:
        return _IND_CACHE[cid]
    out = []
    for _ in range(3):
        try:
            req = urllib.request.Request(
                f"{NBS_BASE}/new/queryIndicatorsByCid?cid={cid}",
                headers={**_nbs_headers(), "Content-Type": "text/plain"})
            with urllib.request.urlopen(req, timeout=35) as r:
                j = json.loads(r.read())
            d = j.get("data")
            out = d if isinstance(d, list) else ((d or {}).get("list") or [])
            break
        except Exception:
            time.sleep(2)
    _IND_CACHE[cid] = out
    return out


def pick_ind(cid, *must):
    """按关键词精确挑选指标（"增长"这类词太泛，NBS 一排重就会静默选错）"""
    for x in nbs_inds(cid):
        nm = str(x.get("i_showname") or "")
        if all(k in nm for k in must):
            return x.get("_id")
    return None


def nbs_pull(cid, ind, dts, root, retries=3):
    """取一个指标的月度/季度序列，返回 {原始code: 数值}"""
    body = {"cid": cid, "indicatorIds": [ind],
            "das": [{"text": "全国", "value": "000000000000"}],
            "dts": [dts], "showType": "1", "rootId": root}
    for _ in range(retries):
        try:
            req = urllib.request.Request(
                NBS_BASE + "/stream/esData", data=json.dumps(body).encode(),
                headers={**_nbs_headers(), "Content-Type": "application/json"},
                method="POST")
            with urllib.request.urlopen(req, timeout=45) as r:
                j = json.loads(r.read())
            out = {}
            for x in (j.get("data") or []):
                vs = x.get("values") or []
                # 注意：不能写成 if vs[0].get("value")，0.0/"0" 会被误扔
                if not vs or vs[0].get("value") in (None, "", "-"):
                    continue
                try:
                    out[x["code"]] = float(vs[0]["value"])
                except Exception:
                    pass
            return out
        except Exception:
            time.sleep(2)
    return {}


def _rank(series):
    """最新值 + 观测数 + 它在自身历史里的分位 + 最新一期 key"""
    if not series:
        return None
    ks = sorted(series)
    v = [series[k] for k in ks]
    cur = v[-1]
    return cur, len(v), sum(1 for x in v if x < cur) / max(1, len(v) - 1), ks[-1]


# ==================== 行情 ====================

def fetch_sw():
    """申万行业指数日线"""
    url = ("https://www.swsresearch.com/institute-sw/api/index_analysis/"
           "index_analysis_report/")
    PAGE = 500
    end_date = f"{datetime.now().year + 1}-12-31"
    out = []
    for pg in range(1, 30):
        p = {"page": str(pg), "page_size": str(PAGE), "index_type": "二级行业",
             "start_date": "2010-01-01", "end_date": end_date,
             "type": "DAY", "swindexcode": CODE}
        rows = None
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
                break
            except Exception:
                rows = None
                time.sleep(3)
        if not rows:
            # 不能把残缺数据交出去：冷缓存时它会被直接写盘，
            # 之后几个月都会拿着一段被截短的历史算分位。
            print(f"  ! 申万第 {pg} 页取不到，本次行情作废（已取 {len(out)} 行）")
            return []
        for x in rows:
            try:
                out.append({"d": x["bargaindate"][:10],
                            "close": float(x["closeindex"]),
                            "pb": float(x["pb"]) if x.get("pb") not in
                            (None, "", "-") else None})
            except Exception:
                pass
        # 按「本页是否满」判断是否还有下一页；不能拿 len(out) 和 count 比，
        # 解析失败的行会让那个条件永远不成立，白白多跑几页。
        if len(rows) < PAGE:
            break
        time.sleep(1.2)
    out.sort(key=lambda r: r["d"])
    return out


def fetch_elec_inv():
    """电子行业产成品存货同比（%）"""
    ind = pick_ind(INV_CID, KW_ELEC, "产成品存货增减")
    if not ind:
        return {}
    raw = nbs_pull(INV_CID, ind, f"201801MM-{_mm_end()}", NBS_ROOT)
    return drop_future({ym_of(k): v for k, v in raw.items()})


def fetch_elec_ppi():
    """计算机、通信和其他电子设备制造业 PPI（上年同月=100）"""
    out = {}
    for cid, dts in PPI_SEGS:
        ind = pick_ind(cid, KW_ELEC)
        if not ind:
            continue
        out.update(nbs_pull(cid, ind, dts.format(end=_mm_end()), NBS_ROOT))
        time.sleep(1.2)
    return drop_future({ym_of(k): v for k, v in out.items()})


# ==================== 主数据 ====================

def pf(series, i, w=60, minn=36):
    """按数组下标算滚动分位（含当期本身，纯后视，不偷看未来）"""
    win = [v for v in series[max(0, i - w):i + 1] if v is not None]
    if series[i] is None or len(win) < minn:
        return None
    return sum(1 for v in win if v <= series[i]) / len(win)


def align_map(series_map, month, lag=0, max_stale=MAX_STALE):
    """取 <= month-lag 的最新一期，返回 (值, 该值的所属月份)。

    max_stale 是「最多沿用几个月」：数据断更后如果一直往前沿用，
    分位会继续用半年前的值算，图上却看不出任何异常。超过就返回 None。
    """
    if not series_map:
        return None, None
    ks = sorted(series_map)
    limit = _shift(month, -lag) if lag else month
    # 不允许越过「现在」：缓存里若混进未来月份的脏数据，会污染整条对齐
    now_m = f"{datetime.now():%Y-%m}"
    if limit > now_m:
        limit = now_m
    pos = bisect.bisect_right(ks, limit) - 1
    if pos < 0:
        return None, None
    src = ks[pos]
    if max_stale is not None and _mi(limit) - _mi(src) > max_stale:
        return None, src          # 值置空，但保留 src 以便报「最新到哪一期」
    return series_map[src], src


def drop_future(series_map):
    """丢掉晚于当前月的 key（脏缓存 / 接口占位行）"""
    now_m = f"{datetime.now():%Y-%m}"
    return {k: v for k, v in series_map.items() if k <= now_m}


def build():
    rec = cached("sw_semi_daily", fetch_sw)
    # 缓存文件万一被写坏（类型不对），这里直接当空处理，不要在下面 r["d"] 上炸
    if not isinstance(rec, list) or not rec:
        return []          # 行情拿不到就别再去打统计局接口了
    inv_m = cached("elec_inv_yoy", fetch_elec_inv)
    ppi_m = cached("elec_ppi_yoy", fetch_elec_ppi)

    m = {}
    for r in rec:
        m[r["d"][:7]] = r
    ms = sorted(m)
    R = [m[k] for k in ms]
    n = len(R)
    pb = [r["pb"] for r in R]
    close = [r["close"] for r in R]

    inv, inv_src, ppi, ppi_src = [], [], [], []
    for k in ms:
        v, s = align_map(inv_m, k, INV_LAG)
        inv.append(v)
        inv_src.append(s)
        v, s = align_map(ppi_m, k, PPI_LAG)
        ppi.append(v)
        ppi_src.append(s)

    # 前瞻收益按「日历月」定位，不按数组下标：中间少一个月时，
    # 按下标会悄悄变成 23 个月而不报错。
    pos_of = {mk: i for i, mk in enumerate(ms)}
    D = []
    for i in range(n):
        j = pos_of.get(_shift(ms[i], HORIZON))
        D.append({"m": ms[i], "close": close[i], "pb": pb[i],
                  "inv": inv[i], "inv_src": inv_src[i],
                  "ppi": ppi[i], "ppi_src": ppi_src[i],
                  "p_pb": pf(pb, i), "p_inv": pf(inv, i), "p_ppi": pf(ppi, i),
                  "fwd": (close[j] / close[i] - 1) if j is not None else None})
    return D


# ==================== 辅助指标（不进公式，供交叉验证） ====================

def aux_caputil():
    ind = pick_ind(CID_CAPUTIL, KW_ELEC, "当季值")
    if not ind:
        return None
    r = _rank(nbs_pull(CID_CAPUTIL, ind, f"201601SS-{_ss_end()}", ROOT_Q))
    if not r:
        return None
    cur, n, rk, code = r
    q = f"{str(code)[:4]}Q{int(str(code)[4:6])}" if str(code)[4:6].isdigit() else code
    return {"name": "产能利用率", "value": f"{cur:.1f}%",
            "sub": f"{q} · 窗口仅 {n} 季 · 分位 {rk:.0%}", "rank": rk,
            "note": "统计局该表只有 2021 起的季度"}


def aux_inventory(inv_m):
    """直接复用主指标已抓到的序列，不再重复请求一次相同的数据"""
    if not inv_m:
        return None
    r = _rank(inv_m)
    if not r:
        return None
    cur, n, rk, code = r
    return {"name": "产成品存货同比", "value": f"{cur:+.1f}%",
            "sub": f"{code} · 近 {n} 月 · 分位 {rk:.0%}", "rank": rk,
            "note": ""}


def aux_production(keyword, label):
    ind = pick_ind(CID_PROD, keyword)
    if not ind:
        return None
    r = _rank(nbs_pull(CID_PROD, ind, f"200701MM-{_mm_end()}", NBS_ROOT))
    if not r:
        return None
    cur, n, rk, code = r
    return {"name": label, "value": f"{cur:+.1f}%",
            "sub": f"{ym_of(code)} · 近 {n} 月 · 分位 {rk:.0%}", "rank": rk,
            "note": ""}


def fetch_aux():
    inv_m = cached("elec_inv_yoy", fetch_elec_inv)   # 应用进程内已写盘，此处命中缓存
    rows = []
    for fn in (aux_caputil,
               lambda: aux_inventory(inv_m),
               lambda: aux_production("产量同比增长", "集成电路产量")):
        try:
            r = fn()
            if r:
                rows.append(r)
        except Exception as e:
            print(f"    辅助指标失败 {type(e).__name__}: {e}")
        time.sleep(1.2)
    return rows


# ==================== 统计 ====================

def cell_hits(D, a, b, key="p_inv"):
    return [d for d in D
            if d["p_pb"] is not None and d[key] is not None
            and band(d["p_pb"]) == a and band(d[key]) == b]


def cell_stat(D, a, b, key="p_inv", minn=MIN_N):
    """单个三分位格的历史 24 月收益。样本不足返回 None。"""
    hits = cell_hits(D, a, b, key)
    v = [d["fwd"] for d in hits if d["fwd"] is not None]
    if len(v) < minn:
        return None
    return {"n": len(v), "med": statistics.median(v), "worst": min(v),
            "best": max(v), "segs": len(segments([d["m"] for d in hits]))}


def tier_stat(D, key, seq=None, minn=MIN_N):
    """某档位的历史表现。同时给段数——24 月窗口重叠，段数才是有效样本量。
    seq 必须与 ① 底色 / ⑤ 结论用同一条序列（带滞回），否则统计和显示对不上。"""
    if seq is None:
        seq = tier_seq(D)
    hits = [d for i, d in enumerate(D) if seq[i] == key]
    v = [d["fwd"] for d in hits if d["fwd"] is not None]
    return {"months": [d["m"] for d in hits], "n": len(v),
            "med": statistics.median(v) if len(v) >= minn else None,
            "worst": min(v) if v else None, "best": max(v) if v else None,
            "segs": segments([d["m"] for d in hits])}


def rule_row(D, name, sel, minn=MIN_N):
    """给一条判定规则算 n / 段 / 中位 / 最差 / 最好，用于规则稳健性对比。"""
    hits = [d for d in D if sel(d)]
    v = [d["fwd"] for d in hits if d["fwd"] is not None]
    sg = segments([d["m"] for d in hits])
    LABEL_W = 46
    if len(v) < minn:
        return f"    {_pad(name, LABEL_W)}样本不足（n={len(v)}）"
    return (f"    {_pad(name, LABEL_W)}n={len(v):<3} 段={len(sg):<2} "
            f"中位 {statistics.median(v) * 100:>+7.1f}%  "
            f"最差 {min(v) * 100:>+7.1f}%  最好 {max(v) * 100:>+7.1f}%")


def analogs(D, cur, k=5):
    """二维分位最近邻：历史上什么时候最像现在"""
    cp, ci = cur["p_pb"], cur["p_inv"]
    if cp is None or ci is None:
        return []
    cand = []
    for d in D:
        if d["fwd"] is None or d["p_pb"] is None or d["p_inv"] is None:
            continue
        cand.append((abs(d["p_pb"] - cp) + abs(d["p_inv"] - ci), d))
    cand.sort(key=lambda t: t[0])
    return cand[:k]


# ==================== 控制台 ====================

def main():
    D = build()
    if not D:
        print("\n!! 行情数据为空（接口不可用且无可用缓存），本次不生成面板")
        return

    print("\n辅助指标")
    aux = cached("semi_aux", fetch_aux)
    if not isinstance(aux, list):      # 同上：坏缓存不该把面板带崩
        aux = []
    # 打印放在缓存之外：否则缓存命中时终端一片空白，看起来像没取到数
    for r in (aux or []):
        print(f"    {r['name']:<12}{r['value']:>9}   {r['sub']}")
    cur = D[-1]

    def fn_(v, fmt):
        return format(v, fmt) if v is not None else "—"

    _today = f"{datetime.now():%Y-%m}"
    _pt = "（当月未走完，指标会随月内波动）" if cur["m"] == _today else "（已收盘）"
    def pct(v, fmt="+.1f"):
        return format(v, fmt) + "%" if v is not None else "—"

    print(f"\n{NAME}  月度 {len(D)} 期  {D[0]['m']} ~ {cur['m']}")
    print(f"当前 {cur['m']}{_pt}")
    def show(label, val, unit="", tail=""):
        print(f"  {_pad(label, 10)}{_pad(val + unit, 11, True)}{tail}")

    show("指数", fn_(cur["close"], '.1f'))
    show("PB", fn_(cur["pb"], '.2f'), tail=f"  分位 {fn_(cur['p_pb'], '>5.0%')}")
    show("电子存货", pct(cur["inv"], '+.1f'), tail=f"  ({cur['inv_src'] or '—'})"
         f"  分位 {fn_(cur['p_inv'], '>5.0%')}")
    show("电子PPI", fn_(cur["ppi"], '.1f'), tail=f"  ({cur['ppi_src'] or '—'})"
         f"  分位 {fn_(cur['p_ppi'], '>5.0%')}"
         f"  同比 {pct(cur['ppi'] - 100 if cur['ppi'] is not None else None, '+.1f')}")

    # 数据是否过期
    for nm, mk, lim in (("存货", cur["inv_src"], 2), ("PPI", cur["ppi_src"], 2)):
        a = stale_months(mk)
        if a is not None and a > lim:
            print(f"  !! {nm}数据已滞后 {a} 个月（最新 {mk}），检查统计局接口或 PPI 分段 cid")

    pbi, ivi = band(cur["p_pb"]), band(cur["p_inv"])
    if pbi is not None and ivi is not None:
        show("所在格", f"PB{BAND_NAMES[pbi]} × 存货{BAND_NAMES[ivi]}")
    seq = tier_seq(D)
    tkey = seq[-1]
    _, tname, tnote = tier_of(cur["p_pb"], cur["p_inv"], cur["ppi"])
    show("当前档位", tname, tail=(f"　（{tnote}）" if tnote else ""))

    # 结论贴着阈值是会翻档的，把余量摆出来
    for nm, gap, unit, narrow_lt, why in tier_margin(cur["p_pb"], cur["p_inv"],
                                                     cur["ppi"], tkey):
        flag = "  ← 贴着边界，下月可能翻档" if abs(gap) < narrow_lt else ""
        print(f"    {_pad(nm, 10)}余量 {gap:>+7.1f}{unit:<2}  {why}{flag}")

    print(f"\n【参考：PB × 电子存货 三分位分格 → 未来 {HORIZON} 个月】")
    print(f"  （存货按发布滞后 {INV_LAG} 个月对齐；n 与「段」同时给出——"
          f"24 月窗口重叠，段数才是有效样本量）")
    CELL_W = 22
    print("  " + " " * 16 + "".join(_pad("存货" + b, CELL_W, True) for b in BAND_NAMES))
    for a in range(3):
        line = "  " + _pad("PB" + BAND_NAMES[a], 16)
        for b in range(3):
            s = cell_stat(D, a, b)
            if not s:
                line += _pad("样本不足", CELL_W, True)
            else:
                cell = (f"{s['med'] * 100:+.1f}% n={s['n']} 段={s['segs']}"
                        + ("★" if (pbi, ivi) == (a, b) else ""))
                line += _pad(cell, CELL_W, True)
        print(line)

    print("\n【按档位统计（未来 24 个月）】")
    for k in ("bottom", "mid", "pending", "top"):
        st_ = tier_stat(D, k, seq)
        nm = TIER_NAMES[k]
        if st_["med"] is None:
            print(f"  {nm:<8}样本不足（n={st_['n']}）")
            continue
        warn = "  ← 段数不足，不足以支撑档位命名" if len(st_["segs"]) < 3 else ""
        print(f"  {_pad(nm, 12)}n={st_['n']:<4}段={len(st_['segs']):<3}"
              f"中位 {st_['med'] * 100:>+7.1f}%  "
              f"最差 {st_['worst'] * 100:>+7.1f}%  "
              f"最好 {st_['best'] * 100:>+7.1f}%{warn}")
        for sg in st_["segs"]:
            print(f"      {sg[0]}~{sg[-1]}  {len(sg):>3} 月")

    cur_cell = cell_stat(D, pbi, ivi) if pbi is not None and ivi is not None else None
    if cur_cell:
        print(f"\n当前格：n={cur_cell['n']} 段={cur_cell['segs']} "
              f"中位 {cur_cell['med'] * 100:+.1f}% 最差 {cur_cell['worst'] * 100:+.1f}%")

    # ---------------- 规则稳健性 ----------------
    # 阈值是样本内挑的，必须让人看见它是不是刀刃上的结果
    print("\n【规则稳健性】")
    # 价格端这一腿：分位（旧）vs 绝对水平（新）。这两个口径在同一份数据上差别很大，
    # 留着是为了以后有人再想改回去时，能直接看到代价。
    print("  顶部第二腿：分位口径 vs 绝对水平（都要求 PB≥67%）")
    for nm, sel in (
        ("旧：PPI 分位≥50%", lambda d: d["p_ppi"] is not None and d["p_ppi"] >= 0.50),
        ("旧：PPI 分位≥50% 且 PPI<100（明证是假信号）",
         lambda d: d["p_ppi"] is not None and d["p_ppi"] >= 0.50
         and d["ppi"] is not None and d["ppi"] <= 100),
        ("新：PPI>100（同比转正）", lambda d: d["ppi"] is not None and d["ppi"] > 100),
        ("参考：PPI≥99.5", lambda d: d["ppi"] is not None and d["ppi"] >= 99.5),
    ):
        print(rule_row(D, "PB≥67% 且 " + nm,
                       lambda d, sel=sel: d["p_pb"] is not None
                       and d["p_pb"] >= BAND[2] and sel(d)))

    idx_of = {d["m"]: i for i, d in enumerate(D)}

    def inv_falling(d):
        i = idx_of[d["m"]]
        return (i > 0 and d["inv"] is not None
                and D[i - 1]["inv"] is not None and d["inv"] < D[i - 1]["inv"])

    print("  底部：旧口径（两腿）vs 新口径（PB 主导）")
    for nm, sel in (
        ("旧：PB<33% 且 存货分位<33%（只有 1 段）",
         lambda d: None not in (d["p_pb"], d["p_inv"])
         and d["p_pb"] < BAND[1] and d["p_inv"] < BAND[1]),
        ("新：PB<33%，存货≥67% 否决（现行）",
         lambda d: d["p_pb"] is not None and d["p_pb"] < BAND[1]
         and not (d["p_inv"] is not None and d["p_inv"] >= BOTTOM_VETO_INV)),
        ("PB<33% 且 存货同比环比回落",
         lambda d: d["p_pb"] is not None
         and d["p_pb"] < BAND[1] and inv_falling(d)),
    ):
        print(rule_row(D, nm, sel))

    ag = analogs(D, cur)
    if ag:
        print("\n【最相似的历史月份（PB 分位 + 存货分位的二维距离）】")
        for dist, d in ag:
            pp_txt = f"PPI{d['p_ppi']:>4.0%}" if d["p_ppi"] is not None else "PPI   —"
            v_txt = (f"{d['ppi']:>6.1f}" if d["ppi"] is not None else "     —")
            print(f"  {d['m']}  PB{d['p_pb']:>4.0%} 存货{d['p_inv']:>4.0%} "
                  f"{pp_txt} {v_txt}  距离 {dist:.2f}  "
                  f"其后 24 个月 {d['fwd'] * 100:>+7.1f}%")

    fn = f"semi_panel_{datetime.now():%Y%m%d_%H%M}.png"
    draw(D, cur, os.path.join(OUT, fn), aux, tkey, cur_cell, ag)


# ==================== 出图 ====================

def draw(D, cur, path, aux=None, cur_tier="na", cur_cell=None, ag=None):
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

    fig = plt.figure(figsize=(15, 16.2))
    outer = fig.add_gridspec(5, 1, height_ratios=[1.15, 0.92, 0.62, 0.44, 0.62],
                             hspace=0.36)
    ax3 = fig.add_subplot(outer[0])
    ax1 = fig.add_subplot(outer[1], sharex=ax3)
    ax4 = fig.add_subplot(outer[2], sharex=ax3)
    ax5 = fig.add_subplot(outer[3])
    ax2 = fig.add_subplot(outer[4])
    fig.subplots_adjust(left=0.065, right=0.875, top=0.868, bottom=0.036)

    xs = list(range(len(D)))
    pb = [d["p_pb"] for d in D]
    iv = [d["p_inv"] for d in D]
    pp = [d["ppi"] for d in D]
    ppq = [d["p_ppi"] for d in D]
    last = len(D) - 1

    # ---------- ① 指数走势 + 相位底色 ----------
    seq = tier_seq(D)
    runs = []
    for i, d in enumerate(D):
        k = seq[i]
        if runs and runs[-1][2] == k:
            runs[-1][1] = i
        else:
            runs.append([i, i, k])
    for a, b, k in runs:
        if k in ("bottom", "pending", "top"):
            ax3.axvspan(a - 0.5, b + 0.5, color=TIER_COLORS[k],
                        alpha=0.20, lw=0, zorder=1)
    ax3.plot(xs, [d["close"] for d in D], color="#6A3D9A", lw=1.9, zorder=5)
    ax3.set_yscale("log")
    ax3.set_ylabel("半导体指数（对数）", fontsize=10.5)
    ax3.tick_params(labelsize=9, labelbottom=False)
    ax3.grid(alpha=0.13, ls=":")
    ax3.set_title("① 指数走势　｜　绿底 = 底部区（PB<33%，存货≥67% 时否决）　"
                  "橙底 = 高位待确认（PB≥67%、PPI≤100）　红底 = 顶部确认（PB≥67% 且 PPI>100）",
                  fontsize=11.5, loc="left", pad=8, fontweight="bold")
    ax3.plot([last], [cur["close"]], marker="o", ms=9, mfc="white",
             mec="#6A3D9A", mew=2.3, zorder=7)
    ax3.annotate(f"{cur['close']:.0f}", xy=(last, cur["close"]),
                 xytext=(last + 1, cur["close"]), textcoords="data",
                 fontsize=9.5, color="#6A3D9A", fontweight="bold", ha="left",
                 va="center", annotation_clip=False, clip_on=False)

    # ---------- ② 双维度分位 ----------
    ax1.axhspan(BAND[0] * 100, BAND[1] * 100, color="#1B7A3F", alpha=0.12, zorder=0)
    ax1.axhspan(BAND[2] * 100, 100, color="#C0392B", alpha=0.09, zorder=0)
    ax1.axhline(50, color="#888", lw=1.0, ls="--", zorder=2)
    i1 = [i for i in xs if pb[i] is not None]
    i2 = [i for i in xs if iv[i] is not None]
    ax1.plot(i1, [pb[i] * 100 for i in i1], color="#C0392B", lw=2.1,
             label="PB 分位（越低越便宜）", zorder=6)
    ax1.plot(i2, [iv[i] * 100 for i in i2], color="#1F6FB2", lw=2.0,
             label="电子行业产成品存货分位（越低＝库存越轻）", zorder=5)
    ax1.text(len(D) * 0.006, 14, "低位区 33%", fontsize=8.4, color="#1B7A3F",
             va="center", fontweight="bold")
    ax1.text(len(D) * 0.006, 86, "高位区 67%", fontsize=8.4, color="#C0392B",
             va="center", fontweight="bold")
    ax1.set_ylim(0, 104)
    ax1.set_ylabel("滚动分位（%）", fontsize=10.5)
    ax1.tick_params(labelsize=9, labelbottom=False)
    ax1.grid(alpha=0.13, ls=":")
    ax1.set_title("② 半导体双维度：PB（估值）+ 电子行业产成品存货（库存周期）",
                  fontsize=12.5, loc="left", pad=8, fontweight="bold")
    for lab, col, v in (
            (f"PB {cur['pb']:.2f}" if cur["pb"] is not None else "PB", "#C0392B",
             cur["p_pb"]),
            (f"存货 {cur['inv']:+.1f}%" if cur["inv"] is not None else "存货",
             "#1F6FB2", cur["p_inv"])):
        if v is None:
            continue
        ax1.plot([last], [v * 100], marker="o", ms=9, mfc="white",
                 mec=col, mew=2.3, zorder=8)
        ax1.annotate(f"{lab}\n分位 {v:.0%}", xy=(last, v * 100),
                     xytext=(last + 1, v * 100), textcoords="data",
                     fontsize=9.2, color=col, fontweight="bold", ha="left",
                     va="center", annotation_clip=False, clip_on=False,
                     arrowprops=dict(arrowstyle="-", color=col, lw=1.2,
                                     shrinkA=0, shrinkB=2))
    ax1.legend(loc="upper left", fontsize=9, framealpha=0.94)

    # ---------- ③ 电子设备 PPI：绝对水平 + 自身分位 ----------
    i4 = [i for i in xs if pp[i] is not None]
    ax4.plot(i4, [pp[i] for i in i4], color="#D68910", lw=1.8, zorder=5,
             label="PPI（上年同月=100）")
    ax4.axhline(100, color="#888", lw=1.0, ls="--", zorder=2)
    ax4.set_ylabel("电子设备 PPI（上年同月=100）", fontsize=10)
    ax4.tick_params(labelsize=9)
    ax4.grid(alpha=0.13, ls=":")
    ax4b = ax4.twinx()
    i5 = [i for i in xs if ppq[i] is not None]
    ax4b.plot(i5, [ppq[i] * 100 for i in i5], color="#B22222", lw=1.4,
              ls="--", alpha=0.75, zorder=4, label="PPI 分位")

    ax4b.set_ylim(0, 104)
    ax4b.set_ylabel("PPI 滚动分位（%）", fontsize=10, color="#B22222")
    ax4b.tick_params(labelsize=8.5, colors="#B22222")
    ax4.set_title("③ 计算机、通信和其他电子设备制造业 PPI（价格端）"
                  "　｜　灰虚线 100 = 顶部确认门槛（同比转正）　红虚线 = 滚动分位（右轴，仅参考）",
                  fontsize=12.5, loc="left", pad=8, fontweight="bold")
    if pp[last] is not None:
        ax4.plot([last], [pp[last]], marker="o", ms=9, mfc="white",
                 mec="#D68910", mew=2.3, zorder=7)
        msg = (f"当前 PPI {pp[last]:.1f}（同比 {pp[last] - 100:+.1f}%）　"
               + ("已转正 → 价格端确认" if pp[last] > TOP_PPI
                  else "未转正 → 价格端未确认"))
        ax4.text(0.012, 0.90, msg, transform=ax4.transAxes, fontsize=9.2,
                 color="#D68910", fontweight="bold", ha="left", va="top",
                 zorder=9)
    ticks, labs, seen = [], [], set()
    for i, d in enumerate(D):
        y = d["m"][:4]
        if y not in seen:
            seen.add(y)
            ticks.append(i)
            labs.append(y)
    ax4.set_xticks(ticks)
    ax4.set_xticklabels(labs)
    ax4.set_xlim(0, len(D) + 8)

    # ---------- ④ 辅助指标 ----------
    def aux_table(ax, rows):
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.axis("off")
        ax.set_title("④ 辅助指标（仅最新值，不进公式，供交叉验证）",
                     fontsize=11, loc="left", pad=8, fontweight="bold")
        if not rows:
            ax.text(0.02, 0.5, "无数据", fontsize=9, color="#999999", va="center")
            return
        for i, r in enumerate(rows):
            y = 0.66 - i * 0.235
            ax.text(0.02, y, r["name"], fontsize=10, color="#555555", va="center")
            rk = r.get("rank")
            vcol = ("#1B7A3F" if rk is not None and rk <= 0.25 else
                    "#C0392B" if rk is not None and rk >= 0.75 else "#111111")
            ax.text(0.30, y, r["value"], fontsize=10.2, color=vcol,
                    fontweight="bold", va="center")
            ax.text(0.46, y, r["sub"], fontsize=9, color="#888888", va="center")
            if r.get("note"):
                ax.text(0.46, y - 0.095, r["note"], fontsize=8,
                        color="#AAAAAA", va="center")

    aux_table(ax5, aux or [])

    # ---------- ⑤ 档位 / 结论 / 相似月份 ----------
    def conclusion(ax):
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.axis("off")
        tc = TIER_COLORS.get(cur_tier, "#666666")
        ax.set_title(f"⑤ 当前档位与结论（底部区 / 中间区 / 高位待确认 / 顶部确认，已加滞回）"
                     f"　｜　相似历史月份",
                     fontsize=11, loc="left", pad=8, fontweight="bold")

        ax.text(0.02, 0.92, TIER_NAMES.get(cur_tier, "数据不足"),
                fontsize=21, fontweight="bold", color=tc, va="top")
        mg = tier_margin(cur["p_pb"], cur["p_inv"], cur["ppi"], cur_tier)
        if mg:
            mtxt, is_narrow = margin_parts(mg)
            ax.text(0.02, 0.755, mtxt, fontsize=8.4,
                    color="#B22222" if is_narrow else "#888888", va="top")

        y = 0.60
        pbi, ivi = band(cur["p_pb"]), band(cur["p_inv"])
        tkey, tname, tnote = tier_of(cur["p_pb"], cur["p_inv"], cur["ppi"])
        # ✓ 的含义是「这条腿在支持当前档位的判定」，不是「这个指标本身极端」。
        # 早先写成 PB 只要在两端就打 ✓，会把「PB 便宜但库存高」的中间区也标成符合条件。
        ok_inv_lo = ivi is not None and ivi == 0
        ok_ppi_hi = cur["ppi"] is not None and cur["ppi"] > TOP_PPI
        m_pb, m_iv, m_pp = {
            "bottom": (pbi == 0, ok_inv_lo, False),
            "top": (pbi == 2, False, ok_ppi_hi),
            "pending": (pbi == 2, False, False),
        }.get(cur_tier, (False, False, False))
        lines = []
        if pbi is not None:
            lines.append((f"PB 分位 {cur['p_pb']:.0%}", BAND_NAMES[pbi], "#C0392B", m_pb))
        if ivi is not None:
            lines.append((f"存货分位 {cur['p_inv']:.0%}", BAND_NAMES[ivi], "#1F6FB2", m_iv))
        if cur["ppi"] is not None:
            lines.append((f"PPI {cur['ppi']:.1f}",
                          "已转正" if ok_ppi_hi else "未转正",
                          "#D68910", m_pp))
        for a, b, c, mark in lines:
            ax.text(0.02, y, a, fontsize=10, color="#555555", va="top")
            ax.text(0.20, y, b, fontsize=10, fontweight="bold", color="#111111",
                    va="top")
            if mark:
                ax.text(0.30, y, "✓", fontsize=11, fontweight="bold", color=c,
                        va="top")
            y -= 0.135

        if tnote:
            ax.text(0.02, y - 0.02, tnote, fontsize=8.6, color="#888888", va="top")

        # 该档位的历史样本（口径同控制台）
        st_ = tier_stat(D, tkey)
        if st_["med"] is not None:
            txt = (f"历史同档：n={st_['n']} 段={len(st_['segs'])}　"
                   f"24月中位 {st_['med'] * 100:+.1f}%　"
                   f"最差 {st_['worst'] * 100:+.1f}%　最好 {st_['best'] * 100:+.1f}%")
            if len(st_["segs"]) < 3:
                txt += "　（段数不足，只作参考）"
            if cur_cell:
                txt += (f"　｜　同格 n={cur_cell['n']} 段={cur_cell['segs']}"
                        f" 中位 {cur_cell['med'] * 100:+.1f}%")
            ax.text(0.02, 0.10, txt, fontsize=8.6, color="#666666", va="bottom")

        # 右侧：相似历史月份
        rx = 0.56
        ax.text(rx, 0.92, "最相似的历史月份", fontsize=10.5, fontweight="bold",
                color="#333333", va="top")
        if not ag:
            ax.text(rx, 0.80, "（分位缺失，无法匹配）", fontsize=9,
                    color="#999999", va="top")
        else:
            yy = 0.80
            for dist, d in ag:
                ax.text(rx, yy, d["m"], fontsize=9.2, color="#555555", va="top")
                twin = (f"PB{d['p_pb']:.0%} 存货{d['p_inv']:.0%}"
                        + (f" PPI{d['p_ppi']:.0%}" if d["p_ppi"] is not None else ""))
                ax.text(rx + 0.10, yy, twin, fontsize=8.6,
                        color="#888888", va="top")
                ax.text(rx + 0.29, yy, f"其后 24 月 {d['fwd'] * 100:+.1f}%",
                        fontsize=9.2, color="#B22222" if d["fwd"] < 0 else "#1B7A3F",
                        fontweight="bold", va="top")
                yy -= 0.135

    conclusion(ax2)

    # ---------- 标题 ----------
    fig.text(0.5, 0.962, "半导体 · 周期相位监控（PB × 电子存货 × 电子PPI）",
             ha="center", fontsize=19, fontweight="bold")
    tkey = seq[-1]
    _, tname, _ = tier_of(cur["p_pb"], cur["p_inv"], cur["ppi"])
    _pb = f"{cur['p_pb']:.0%}" if cur["p_pb"] is not None else "—"
    _iv = f"{cur['p_inv']:.0%}" if cur["p_inv"] is not None else "—"
    _pp = f"　×　PPI {cur['ppi']:.1f}" if cur["ppi"] is not None else ""
    fig.text(0.5, 0.930,
             f"当前档位　{tname}　　PB {_pb}　×　存货 {_iv}{_pp}",
             ha="center", fontsize=13, color=TIER_COLORS.get(tkey, "#B22222"),
             fontweight="bold")
    # 这几句以前是写死的数字，数据一变就会说谎；现在从 D 现算
    _b, _t = tier_stat(D, "bottom"), tier_stat(D, "top")
    _pbhi = [d["fwd"] for d in D if d["p_pb"] is not None
             and d["p_pb"] >= BAND[2] and d["fwd"] is not None]

    def _seg_txt(st_):
        s = f"n={st_['n']} / {len(st_['segs'])} 段"
        if st_["med"] is not None:
            s += f" / 中位 {st_['med'] * 100:+.1f}%"
        return s

    _peak_i = max(range(len(D)), key=lambda i: D[i]["close"])
    _peak = D[_peak_i]
    _dd = cur["close"] / _peak["close"] - 1
    _cap = (f"底部：PB<33%（存货≥67% 否决）（{_seg_txt(_b)}）　｜　"
            f"顶部：PB≥67% 且 PPI>100（{_seg_txt(_t)}）　｜　"
            f"指数距 {_peak['m']} 高点 {_peak['close']:.0f} 已回落 {_dd:.0%}"
            "（档位是相位，不是买卖点）")
    if len(_pbhi) >= MIN_N:
        _cap += f"　｜　只判 PB 贵：中位 {statistics.median(_pbhi) * 100:+.1f}%"
    fig.text(0.5, 0.902, _cap, ha="center", fontsize=9.5, color="#666666")
    fig.text(0.065, 0.019,
             "数据：申万宏源 二级行业 801081｜统计局 V2.0 按行业分工业企业主要经济指标 / 分行业PPI"
             f"｜存货、PPI 按发布滞后 {INV_LAG} 个月对齐｜分位滚动 60 月｜前瞻 24 个月",
             fontsize=8, color="#999999")
    fig.text(0.065, 0.006,
             f"存货最新 {cur['inv_src'] or '—'}　PPI 最新 {cur['ppi_src'] or '—'}"
             "｜可算窗口：PB 分位 2013 起 / 存货分位 2021 起，更早不判档"
             "｜统计局 1 月存货与 2 月合并公布，故 1~2 月同值"
             f"｜生成 {datetime.now():%Y-%m-%d %H:%M}",
             fontsize=8, color="#999999")

    os.makedirs(OUT, exist_ok=True)
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)
    print(f"\n图已生成 {path}")


if __name__ == "__main__":
    main()
