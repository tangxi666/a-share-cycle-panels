#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
基础化工 · 双维底部判断面板（PB × 化工PPI）

最终采用的两个维度
  PB 分位          24月 ρ −0.722   ← 主维度（负号＝分位越低、未来收益越高）
  化工PPI 分位      24月 ρ −0.424   ← 第二维
                    口径＝化学原料和化学制品制造业，比总PPI更准
  样本：2012-12 ~ 2024-12 共 145 个月；ρ 为 Spearman(分位, 未来24月收益)

周期股的第一原则：不能用 PE
  PE 分位 24月 ρ = -0.023，几乎无效甚至反向。
  景气顶部盈利暴增→PE 极低→"看起来便宜"；景气底部亏损→PE 极高→"看起来贵"。
  PE 分位<20% 时买入，24 个月中位 -13.0% ~ -14.6%。

被剔除的维度（都测过，记在这里防止以后重复踩坑）
  ROE 代理分位    24月 ρ -0.303，单独看似有效，但与 PPI 相关 +0.61；
                  叠加后样本从 26 砍到 16、中位从 +58.7% 降到 +40.1%；
                  且「PB低 × PPI高」格子里 ROE<50% 的样本为 0，该格内无区分力 → 删除
  成交额占比分位   24月 ρ +0.379，但 PB<50%&PPI<50% 的样本里绝大多数都是低占比 → 近似常数，删除
  股息率分位      24月 ρ +0.531，与 PB 分位相关 -0.89 → 冗余
  换手率 / 工业增加值 / 固定资产投资  → 均无效（|ρ| < 0.05）

档位（全面板统一一套阈值，tier_of() 是唯一入口）

  底部区      PB 分位 <30%  且  PPI 分位 <50%
  减仓区      PB 分位 ≥67% 或 PPI 分位 ≥67%（任一偏高）
  顶部确认    PB 分位 ≥67% 且 PPI 分位 ≥67%（减仓区的子集，更强一档）
  中间区      其余

  按档位统计 24 个月收益（真实口径：2012-12 起 145 个月，PPI 已推后一个月）：
    底部区     n=41  中位 +65.8%  最差  +4.7%   共 7 段
    中间区     n=33  中位 +21.7%  最差 -25.4%   共 12 段
    减仓区     n=51  中位  -7.4%  最差 -37.1%   共 10 段
    顶部确认   n=20  中位 -29.6%  最差 -36.2%   共 5 段
  四档单调有序：越靠底部，后续收益越高。

  ⚠ 只看中位数会低估持仓体验
  底部区最差一段是 2023-10~2024-05：24 个月收益 +16.1%，
  但期间先跌了 20.9%。底部区不是「买了就涨」，要有承受回撤的准备。
  控制台会打印每段的「期间最大回撤」，看那个比看中位数更接近真实体验。

  ⚠ 为什么顶部确认不用 80%/80%
  2026 那次顶部：指数 2026-02 见顶（5211），PB 分位最高只到 75%，
  PPI 分位要到 2026-09 才破 80%（那时指数已跌到 4120）。
  两个指标同时 ≥80% 只出现在 2017、2021 那种强景气年份，
  按 80/80 设置会整体漏掉 2026 这一次（测试只覆盖 3 段里的 2 段）。
  改成 67/67 后覆盖 5 段，2017/2021/2026 三次顶部都能确认。
  代価：2021 那次提前到 2021-03，进入后又涨了 38%（80/80 那版是 2021-05、再涨 25%）。

  ⚠ 减仓区为什么只叫「减仓」不叫「顶部」
  它覆盖约 36% 的时间，首次触发是 2014-09（那之后 24 个月又涨了 43%）。
  11 段里有 3 段之后还在涨：2014-09(+43%)、2020-12(+11%)、2016-03(+4%)。
  其余 8 段方向都对。所以它只能当「开始分批减」的区间提示，不是清仓信号。
  （2014-2015 那段是全面杠杆牛，按此前定的前提可以当异常样本看。）

  ⚠ 周期股的「低 PB 陷阱」
  2026-10~12：PB 分位 21%~28%（看着很便宜），PPI 分位 92%~95%（景气在顶）。
  这种低 PB 是盈利已经崩了造成的，不是便宜。面板会在减仓区提示这一点。

口径
  PB：申万宏源研究所 一级行业指数 801030（2010-01 起，204 个月）
  化工PPI：国家统计局 V2.0 接口，同比指数（上年同月=100）
           2014 年起叫「化学原料**和**化学制品制造业」
           2013 年及以前叫「化学原料**及**化学制品制造业」，是另一个 cid
           共 4 段拼接，2007-01 起
           （末段日期按运行时动态生成，不会写死后抓不到新数据）
           **推后一个月使用**：统计局次月 10 号左右才公布当月 PPI，
           月末决策只能用上个月的，否则回测算偷看未来
  WTI 原油：新浪外盘，仅作成本端交叉验证，不进公式
  分位：PB 滚动 60 个月（最少 36），化工PPI 滚动 60 个月（最少 36）
  未来收益：基础化工指数 24 个月

辅助指标（面板④，不进公式）
  产能利用率 / 产成品存货同比 / 乙烯产量 / 纯碱产量
  本文件内直接抓取（fetch_aux），缓存为 cache/chem_aux.json

用法
  ../cyb_div_ratio/.venv/bin/python chem_panel.py
"""
import json
import math
import re
import os
import ssl
import time
import urllib.parse
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
CACHE = os.path.join(HERE, "cache")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36")
CODE = "801030"
NAME = "基础化工"
HORIZON = 24
API = ("https://www.swsresearch.com/institute-sw/api/"
       "index_analysis/index_analysis_report/")


def _ctx():
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c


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
            # 少一页会造成月份断层，后面按位置算收益会整体错位，这里直接判失败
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


NBS_BASE = "https://data.stats.gov.cn/dg/website/publicrelease/web/external"
NBS_ROOT = "fc982599aa684be7969d7b90b1bd0e84"


def _ppi_segs():
    """化工 PPI 的四段 cid（按时间分片，2013 年前用旧行业名）。末段日期动态生成。"""
    return [
        # 2013 年以前用旧行业名「化学原料及化学制品制造业」，单独一个 cid
        ("8c707b6da5df4703abd7278835e8e668", "200701MM-201312MM"),
        ("8c1e3ad3a3a449559f9447918450e193", "201401MM-201712MM"),
        ("a9a6bab463334e6c8dc2c66cf114a25e", "201801MM-202512MM"),
        ("8bc27b5fd28e46df9b8fda8a5d336306",
         f"202601MM-{datetime.now():%Y%m}MM"),
    ]


def fetch_chem_ppi():
    """化学原料和化学制品制造业 PPI（同比，上年同月=100），统计局 V2.0 接口"""
    base_h = {"User-Agent": UA, "Referer": "https://data.stats.gov.cn/",
              "Accept": "application/json, text/plain, */*",
              "Origin": "https://data.stats.gov.cn", "Connection": "close"}
    out = {}
    for cid, dts in _ppi_segs():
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
                # 2013 年以前叫「化学原料及化学制品制造业」，之后改「和」
                nm = str(x.get("i_showname") or "")
                if "化学原料" in nm and "化学制品制造业" in nm:
                    ind = x.get("_id")
                    break
            if not ind:
                continue
            body = {"cid": cid, "indicatorIds": [ind],
                    "das": [{"text": "全国", "value": "000000000000"}],
                    "dts": [dts], "showType": "1", "rootId": NBS_ROOT}
            req2 = urllib.request.Request(
                NBS_BASE + "/stream/esData",
                data=json.dumps(body).encode(),
                headers={**base_h, "Content-Type": "application/json"},
                method="POST")
            with urllib.request.urlopen(req2, timeout=45) as r:
                j2 = json.loads(r.read())
            for x in (j2.get("data") or []):
                vs = x.get("values") or []
                if vs and vs[0].get("value"):
                    try:
                        code = x["code"][:6]
                        out[f"{code[:4]}-{code[4:6]}"] = float(vs[0]["value"])
                    except Exception:
                        pass
            time.sleep(1.2)
        except Exception as e:
            print(f"    化工PPI 分段 {cid[:8]} 失败: {type(e).__name__}")
    return out


def fetch_wti():
    """WTI 原油主力连续（新浪外盘，1996 起）"""
    hosts = ("stock2.finance.sina.com.cn", "stock.finance.sina.com.cn")
    for att in range(6):
        host = hosts[att % 2]
        u = (f"https://{host}/futures/api/jsonp.php/var%20_CL=/"
             "GlobalFuturesService.getGlobalFuturesDailyKLine?symbol=CL")
        try:
            req = urllib.request.Request(
                u, headers={"User-Agent": UA,
                            "Referer": "https://finance.sina.com.cn/"})
            with urllib.request.urlopen(req, timeout=40) as r:
                txt = r.read().decode("utf-8", "ignore")
            m = re.search(r"\((\[.*\])\)", txt, re.S)
            if not m:
                raise ValueError("响应不是数据（可能限流）")
            arr = json.loads(m.group(1))
            if not arr:
                raise ValueError("空数组")
            return {"__unit": "美元", **{x["date"][:7]: float(x["close"])
                                         for x in arr}}
        except Exception as e:
            print(f"    WTI 第{att + 1}次失败: {type(e).__name__}")
            time.sleep(6 * (att % 3 + 1))
    # 备用：上海原油 SC0（2018 起，元/桶，跟踪布伦特）
    print("    改用备用源：上海原油 SC0（元/桶）")
    u = ("https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20_SC0=/"
         "InnerFuturesNewService.getDailyKLine?symbol=SC0")
    try:
        req = urllib.request.Request(
            u, headers={"User-Agent": UA,
                        "Referer": "https://finance.sina.com.cn/"})
        with urllib.request.urlopen(req, timeout=40) as r:
            txt = r.read().decode("utf-8", "ignore")
        arr = json.loads(re.search(r"\((\[.*\])\)", txt, re.S).group(1))
        return {"__unit": "元/桶", **{x["d"][:7]: float(x["c"]) for x in arr}}
    except Exception:
        return {}


def cached(key, fn, days=1.0):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, key + ".json")
    old = None
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as fh:
                old = json.load(fh)
        except Exception:
            old = None
        # 有效期按「自然日」算：跨过零点就算过期，不是隔 24 小时。
        # days=1 → 只认当天写入的缓存；days=2 → 昨天或今天写入的都算有效。
        _age = (datetime.now().date()
                - datetime.fromtimestamp(os.path.getmtime(p)).date()).days
        if days > 0 and _age <= int(days) - 1:
            if old:
                return old
    try:
        obj = fn()
    except Exception:
        obj = None
    # 抓取失败或无新增时保留旧缓存，避免残缺数据把你已有的好数据覆盖掉
    if isinstance(obj, dict) and isinstance(old, dict):
        # 单位变了（如 WTI 美元 → 上海原油 元/桶）时绝不能逐月合并，
        # 否则新旧两种报价会拼成一条线却只挂一个单位标签。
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
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False)
        return obj
    if old:
        print(f"  ! {key} 抓取失败，沿用旧缓存")
        return old
    return obj if obj is not None else []


def pf(series, i, w=60, minn=36):
    win = [v for v in series[max(0, i - w):i + 1] if v is not None]
    if series[i] is None or len(win) < minn:
        return None
    return sum(1 for v in win if v <= series[i]) / len(win)


def build():
    rec = cached("sw_chem_daily", fetch)
    ppi_m = cached("chem_ppi_yoy", fetch_chem_ppi)
    pk = sorted(ppi_m)
    wti_raw = cached("wti_monthly", fetch_wti) or {}
    oil_unit = wti_raw.get("__unit") or "美元"
    wti_m = {k: v for k, v in wti_raw.items() if not k.startswith("__")}
    wk = sorted(wti_m)
    m = {}
    for r in rec:
        m[r["d"][:7]] = r
    ms = sorted(m)
    R = [m[k] for k in ms]
    n = len(R)
    pb = [r["pb"] for r in R]
    close = [r["close"] for r in R]
    # 统计局在次月 10 号左右才公布当月 PPI，所以月末决策只能用上个月的 PPI。
    # 这里统一推后一个月，回测才不算偷看未来数据。
    def _prev(mk):
        y, mo = int(mk[:4]), int(mk[5:7]) - 1
        if mo == 0:
            y, mo = y - 1, 12
        return f"{y:04d}-{mo:02d}"

    ppi, ppi_ref = [], []
    for k in ms:
        cand = [x for x in pk if x <= _prev(k)]
        src = cand[-1] if cand else None
        ppi.append(ppi_m[src] if src else None)
        ppi_ref.append(src)
    oil = []
    for k in ms:
        cand = [x for x in wk if x <= k]
        oil.append(wti_m[cand[-1]] if cand else None)
    D = []
    for i in range(n):
        D.append({"m": ms[i], "close": close[i], "pb": pb[i],
                  "oil": oil[i],
                  "ppi": ppi[i], "ppi_ref": ppi_ref[i],
                  "p_pb": pf(pb, i),
                  "p_ppi": pf(ppi, i, w=60, minn=36),
                  "fwd": close[i + HORIZON] / close[i] - 1 if i + HORIZON < n else None})
    return D, oil_unit


# 统一分档：全面板只此一套阈值
#   底部区    PB<30% 且 PPI<50%
#   顶部确认  PB≥67% 且 PPI≥67%
#   减仓区    PB≥67% 或 PPI≥67%（任一偏高）
#   中间区    其余
TIER_NAMES = {"bottom": "底部区", "top": "顶部确认",
              "reduce": "减仓区", "mid": "中间区", "na": "数据不足"}


def tier_of(pb_pct, ppi_pct):
    """返回 (key, 中文名)。全文件唯一的档位判定入口。

    只缺一个指标时仍给出能确定的部分：例如 PPI 已 ≥67%、PB 缺失，
    也能确定「至少是减仓区」，不必整体判成数据不足。
    """
    if pb_pct is None and ppi_pct is None:
        return "na", TIER_NAMES["na"]
    if pb_pct is None or ppi_pct is None:
        known = pb_pct if ppi_pct is None else ppi_pct
        if known >= 2 / 3:
            # 任一指标已知偏高 → 至少减仓区（缺另一个无法确认是否到「顶部确认」）
            return "reduce", TIER_NAMES["reduce"] + "（单指标，部分判断）"
        if pb_pct is not None and pb_pct < 0.30:
            # PB 便宜但 PPI 未知：无法排除景气顶部的假便宜
            return "na", "PB 低但 PPI 缺失，无法判断"
        return "na", TIER_NAMES["na"]
    if pb_pct < 0.30 and ppi_pct < 0.50:
        return "bottom", TIER_NAMES["bottom"]
    if pb_pct >= 2 / 3 and ppi_pct >= 2 / 3:
        return "top", TIER_NAMES["top"]
    if pb_pct >= 2 / 3 or ppi_pct >= 2 / 3:
        return "reduce", TIER_NAMES["reduce"]
    return "mid", TIER_NAMES["mid"]


# ============ 辅助指标（国家统计局 V2.0，本文件自包含） ============
ROOT_Q = "a94b8b7365a94874968cabbe392cf679"          # 季度数据根节点
CID_CAPUTIL = "fb24f1182f8a4f3fa92a404581dc7dc5"     # 按行业分工业产能利用率
CID_INV = "173e2da983644148ba35f880d0494d90"         # 按行业分工业企业主要经济指标
KW_CHEM = "化学原料和化学制品制造业"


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
        if "增长" in str(x.get("i_showname") or ""):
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


def fetch_aux():
    """化工辅助指标（只保留最新值 + 自身历史分位）"""
    rows = []
    for fn in (lambda: aux_caputil(KW_CHEM),
               lambda: aux_inventory(KW_CHEM),
               lambda: aux_production("482557f463e94dbaba40290bd9dc73b6", "乙烯产量"),
               lambda: aux_production("f45b54bcf907448fafc61212efb096bb", "纯碱产量")):
        try:
            r = fn()
            if r:
                rows.append(r)
                print(f"    {r['name']:<12}{r['value']:>9}   {r['sub']}")
        except Exception as e:
            print(f"    辅助指标失败 {type(e).__name__}")
        time.sleep(1.2)
    return rows


def main():
    D, oil_unit = build()
    if not D:
        print("\n!! 日线数据为空（数据源不可用且无可用缓存），本次不生成面板")
        return
    print("\n辅助指标")
    aux = cached("chem_aux", fetch_aux)
    cur = D[-1]
    print(f"{NAME}  月度 {len(D)} 期  {D[0]['m']} ~ {cur['m']}\n")
    _today = f"{datetime.now():%Y-%m}"
    _pt = "（当月未走完，指标会随月内波动）" if cur["m"] == _today else "（已收盘）"
    print(f"当前 {cur['m']}{_pt}")

    def fnum(v, fmt):
        return format(v, fmt) if v is not None else "—"

    print(f"  指数        {fnum(cur['close'], '>8.1f')}")
    print(f"  PB          {fnum(cur['pb'], '>8.2f')}   分位 {fnum(cur['p_pb'], '>5.0%')}")
    print(f"  化工PPI      {fnum(cur['ppi'], '>8.1f')}"
          f"（同比 {fnum(cur['ppi'] - 100 if cur['ppi'] is not None else None, '+.1f')}%）"
          f"  分位 {fnum(cur['p_ppi'], '>5.0%')}"
          f"  截至 {cur.get('ppi_ref') or '—'}")
    ky, kn = tier_of(cur["p_pb"], cur["p_ppi"])
    print(f"  当前档位    {kn}")
    # ---- 按档位统计：先按月汇总，再按独立段落拆开 ----
    def _mi(mk):
        return int(mk[:4]) * 12 + int(mk[5:7])

    def tier_segs(key):
        hits = [d for d in D
                if d["p_pb"] is not None and d["p_ppi"] is not None
                and tier_of(d["p_pb"], d["p_ppi"])[0] == key]
        out = []
        for d in hits:
            if out and _mi(d["m"]) - _mi(out[-1][-1]["m"]) == 1:
                out[-1].append(d)
            else:
                out.append([d])
        return out

    def seg_perf(seg):
        """段首起算 24 个月收益 + 进入后最大回撤。

        不满 24 个月的段（比如 2026 年的段）不能拿最后一个月顶替，
        否则 +5.4% 这种数字会被误读成「24 个月已验证」。
        返回 (收益, 回撤, 是否满24月)。
        """
        i = idx_map[seg[0]["m"]]
        full = (i + HORIZON) < len(D)
        j = i + HORIZON if full else len(D) - 1
        c0 = D[i]["close"]
        if not c0:
            return None, None, full
        ret = (D[j]["close"] / c0 - 1) if full else None
        mdd = min(D[k]["close"] for k in range(i, j + 1)) / c0 - 1
        return ret, mdd, full

    idx_map = {d["m"]: i for i, d in enumerate(D)}
    print("\n【按档位统计（未来 24 个月，仅作参考）】")
    for key in ("bottom", "mid", "reduce", "top"):
        segs = tier_segs(key)
        nm = TIER_NAMES[key]
        vals = [d["fwd"] for sg in segs for d in sg if d["fwd"] is not None]
        if len(vals) < 4:
            print(f"  {nm:<8}样本不足（n={len(vals)}）")
            continue
        v = sorted(vals)
        print(f"  {nm:<8}n={len(v):<4} 中位 {v[len(v) // 2] * 100:>+7.1f}%  "
              f"最差 {min(v) * 100:>+7.1f}%   共 {len(segs)} 段")
        # 按段明细：看每段实际进场后的体验（含先跌多少）
        for sg in segs:
            ret, mdd, full = seg_perf(sg)
            span = len(D) - 1 - idx_map[sg[0]["m"]]
            if full and ret is not None:
                rt = f"{ret * 100:>+8.1f}%"
                head = "段首后24月"
            else:
                rt = f"未满(仅{span}月)"
                head = "段首后收益"
            md = "—" if mdd is None else (
                "0.0%" if mdd >= -0.00005 else f"{mdd * 100:.1f}%")
            print(f"      {sg[0]['m']}~{sg[-1]['m']}  {len(sg):>3}月  "
                  f"{head} {rt}   {'期间' if full else '至今'}最大回撤 {md}")

    fn = f"chem_panel_{datetime.now():%Y%m%d_%H%M}.png"
    draw(D, cur, os.path.join(OUT, fn), aux, oil_unit)


def draw(D, cur, path, aux=None, oil_unit="美元"):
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
    outer = fig.add_gridspec(5, 1, height_ratios=[1.18, 0.90, 0.58, 0.40, 0.62],
                             hspace=0.36)
    ax3 = fig.add_subplot(outer[0])                  # 指数走势（置顶、全宽）
    ax1 = fig.add_subplot(outer[1], sharex=ax3)      # 双维度分位
    ax4 = fig.add_subplot(outer[2], sharex=ax3)      # 宏观指标
    ax5 = fig.add_subplot(outer[3])       # ④ 辅助指标表
    ax2 = fig.add_subplot(outer[4])       # ⑤ 当前档位与结论
    fig.subplots_adjust(left=0.065, right=0.875, top=0.872, bottom=0.038)

    xs = list(range(len(D)))
    pb = [d["p_pb"] for d in D]
    pp = [d["p_ppi"] for d in D]

    ax1.axhspan(0, 30, color="#1B7A3F", alpha=0.10, zorder=0)
    ax1.axhspan(66.7, 100, color="#C0392B", alpha=0.08, zorder=0)
    ax1.axhline(50, color="#888", lw=1.0, ls="--", zorder=2)
    i1 = [i for i in xs if pb[i] is not None]
    i2 = [i for i in xs if pp[i] is not None]
    ax1.plot(i1, [pb[i] * 100 for i in i1], color="#C0392B", lw=2.1,
             label="PB 分位（越低越便宜）", zorder=6)
    ax1.plot(i2, [pp[i] * 100 for i in i2], color="#D68910", lw=2.0,
             label="化工PPI分位（化学原料制造业，越低越接近周期底）", zorder=5)
    ax1.text(len(D) * 0.006, 15, "底部区：PB<30%（且 PPI<50%）", fontsize=8.2,
             color="#1B7A3F", va="center", fontweight="bold")
    ax1.text(len(D) * 0.995, 70, "减仓区 / 顶部确认：任一 ≥67%", fontsize=8.2,
             color="#C0392B", va="center", ha="right", fontweight="bold")
    ax1.set_ylim(0, 104)
    ax1.set_ylabel("滚动分位（%）", fontsize=10.5)
    ax1.tick_params(labelsize=9)
    ax1.grid(alpha=0.13, ls=":")
    ax1.set_title("② 基础化工双维度：PB（估值）+ PPI（价格周期）",
                  fontsize=12.5, loc="left", pad=8, fontweight="bold")
    _pblab = (f"PB {cur['pb']:.2f}" if cur["pb"] is not None else "PB 缺失")
    _pplab = (f"化工PPI {cur['ppi'] - 100:+.1f}%"
              if cur["ppi"] is not None else "化工PPI 缺失")
    for ser, col, lab, v in ((pb, "#C0392B", _pblab, cur["p_pb"]),
                             (pp, "#D68910", _pplab, cur["p_ppi"])):
        if v is None:
            continue
        ax1.plot([len(D) - 1], [v * 100], marker="o", ms=9, mfc="white",
                 mec=col, mew=2.3, zorder=8)
        ax1.annotate(f"{lab}\n分位 {v:.0%}", xy=(len(D) - 1, v * 100),
                     xytext=(len(D) + 1, v * 100), textcoords="data",
                     fontsize=9.2, color=col, fontweight="bold", ha="left",
                     va="center", annotation_clip=False, clip_on=False,
                     arrowprops=dict(arrowstyle="-", color=col, lw=1.2,
                                     shrinkA=0, shrinkB=2))
    ax1.legend(loc="upper left", fontsize=8.4, framealpha=0.94)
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
        for i, r in enumerate(rows):
            y = 0.72 - i * 0.235
            ax.text(0.02, y, r["name"], fontsize=10, color="#555555", va="center")
            rk = r.get("rank")
            vcol = ("#1B7A3F" if rk is not None and rk <= 0.25 else
                    "#C0392B" if rk is not None and rk >= 0.75 else "#111111")
            ax.text(0.30, y, r["value"], fontsize=10.2, color=vcol,
                    fontweight="bold", va="center")
            ax.text(0.46, y, r["sub"], fontsize=9, color="#888888", va="center")

    def conclusion(ax):
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.axis("off")
        ky, kn = tier_of(cur["p_pb"], cur["p_ppi"])
        pbv = cur["p_pb"]
        ppv = cur["p_ppi"]
        rows = [("h", "当前档位（全文件统一阈值）")]
        rows.append(("r", "PB 分位", f"{pbv:.0%}" if pbv is not None else "—",
                     "底部区要求 <30%"))
        rows.append(("r", "化工 PPI 分位",
                     f"{ppv:.0%}" if ppv is not None else "—",
                     f"底部区要求 <50%　截至 {cur.get('ppi_ref') or '—'}"))
        y = 0.95
        for row in rows:
            if row[0] == "h":
                ax.text(0.02, y, row[1], fontsize=11.5, fontweight="bold",
                        color="#333333", va="top")
                y -= 0.13
            else:
                ax.text(0.02, y, row[1], fontsize=10.2, color="#555555", va="top")
                ax.text(0.30, y, row[2], fontsize=10.2, fontweight="bold",
                        color="#111111", va="top")
                ax.text(0.44, y, row[3], fontsize=9.2, color="#777777", va="top")
                y -= 0.10
        # 结论（用固定坐标，避免字号撑开后互相压住）
        ax.text(0.02, 0.55, "结论", fontsize=11.5, fontweight="bold",
                color="#333333", va="top")
        c1 = {"bottom": "#1B7A3F", "reduce": "#C0392B",
              "top": "#8E44AD", "mid": "#666666", "na": "#999999"}[ky]
        ax.text(0.02, 0.44, kn, fontsize=20, fontweight="bold", color=c1,
                va="top")
        if ky == "reduce" and pbv is not None and ppv is not None \
                and pbv < 0.30 and ppv >= 2 / 3:
            ax.text(0.02, 0.20,
                    "PB 低但 PPI 高 —— 盈利已崩造成的假便宜，不是周期底",
                    fontsize=8.8, color="#C0392B", va="top", fontweight="bold")
        ax.set_title("⑤ 当前档位与结论", fontsize=11, loc="left", pad=8,
                     fontweight="bold")

    aux_table(ax5, aux or [])
    conclusion(ax2)

    # ③ 指数走势 + 历史触发窗口
    cl = [d["close"] for d in D]
    for i, d in enumerate(D):
        if d["p_pb"] is None or d["p_ppi"] is None:
            continue
        _k = tier_of(d["p_pb"], d["p_ppi"])[0]
        if _k == "bottom":
            ax3.axvspan(i - 0.5, i + 0.5, color="#1B7A3F", alpha=0.22,
                        lw=0, zorder=0)
        elif _k == "top":
            ax3.axvspan(i - 0.5, i + 0.5, color="#8E44AD", alpha=0.20,
                        lw=0, zorder=0)
        elif _k == "reduce":
            ax3.axvspan(i - 0.5, i + 0.5, color="#C0392B", alpha=0.10,
                        lw=0, zorder=0)
    ax3.plot(xs, cl, color="#8E44AD", lw=2.0, zorder=5)
    ax3.set_yscale("log")
    ax3.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}"))
    ax3.set_ylabel("基础化工指数（对数）", fontsize=10.5, color="#8E44AD")
    ax3.tick_params(labelsize=8.5, colors="#8E44AD")
    ax3.grid(alpha=0.13, ls=":")
    ax3.tick_params(labelbottom=False)
    ax3.set_title("① 指数走势　｜　绿底=底部区　红底=减仓区　紫底=顶部确认",
                  fontsize=11, loc="left", pad=10, fontweight="bold")
    ax3.set_xlim(0, len(D) - 1)
    ax3.plot([xs[-1]], [cl[-1]], marker="o", ms=8, mfc="white", mec="#8E44AD",
             mew=2.2, zorder=7)

    # ---- ④ WTI 原油价格 ----
    oil = [d["oil"] for d in D]
    io = [i for i in xs if oil[i] is not None]
    if io:
        ax4.plot(io, [oil[i] for i in io], color="#2E4053", lw=1.8, zorder=5)
        ax4.set_ylabel(f"原油价格（{oil_unit}）", fontsize=10, color="#2E4053")
        ax4.tick_params(labelsize=9, colors="#2E4053")
        ax4.grid(alpha=0.13, ls=":")
        ax4.plot([io[-1]], [oil[io[-1]]], marker="o", ms=8, mfc="white",
                 mec="#2E4053", mew=2.2, zorder=7)
        ch = (oil[io[-1]] / oil[io[-1] - 12] - 1) if io[-1] >= 12 else None
        lab_oil = (f"原油 {oil[io[-1]]:.0f} {oil_unit}" +
                   (f"（12月 {ch:+.0%}）" if ch is not None else ""))
        ax4.annotate(lab_oil, xy=(io[-1], oil[io[-1]]),
                     xytext=(len(D) + 1, oil[io[-1]]), textcoords="data",
                     fontsize=9, color="#2E4053", fontweight="bold",
                     ha="left", va="center", annotation_clip=False,
                     clip_on=False,
                     arrowprops=dict(arrowstyle="-", color="#2E4053", lw=1.1,
                                     shrinkA=0, shrinkB=2))
    ax4.set_xticks(ticks)
    ax4.set_xticklabels(labs, fontsize=9.5)
    ax4.set_xlim(0, len(D) + 6)
    if not io:
        ax4.text(0.5, 0.5, "原油数据缺失（数据源均不可用）",
                 transform=ax4.transAxes, ha="center", va="center",
                 fontsize=11, color="#999999")
    ax4.set_title(f"③ 原油价格（{oil_unit}）：化工的原料成本端（12 月涨幅与 PPI 相关 0.78，"
                  "只作实时交叉验证，不进公式）",
                  fontsize=11.5, loc="left", pad=8, fontweight="bold")

    fig.text(0.5, 0.955, "基础化工 · 双维底部判断（PB + PPI）", ha="center",
             fontsize=19, fontweight="bold")
    def _f(v, fmt):
        return format(v, fmt) if v is not None else "—"

    _ky, _kn = tier_of(cur["p_pb"], cur["p_ppi"])
    _ptag = ("　" + cur["m"] + " 未走完"
             if cur["m"] == f"{datetime.now():%Y-%m}" else "")
    fig.text(0.5, 0.932,
             f"PB {_f(cur['pb'], '.2f')}（分位 {_f(cur['p_pb'], '.0%')}） × "
             f"化工PPI {_f(cur['ppi'] - 100 if cur['ppi'] is not None else None, '+.1f')}%"
             f"（分位 {_f(cur['p_ppi'], '.0%')}，截至 {cur.get('ppi_ref') or '—'}）"
             f"　→　{_kn}" + _ptag,
             ha="center", fontsize=12, color="#B22222", fontweight="bold")
    fig.text(0.065, 0.012,
             "数据：申万宏源 801030 + 统计局 化学原料PPI｜分位＝PB 滚动 60 月、化工PPI 滚动 60 月｜"
             "已剔除 ROE(与 PPI 相关 0.61，叠加后样本减半、收益反降) 与成交占比(纯冗余)｜"
             f"未来收益 {HORIZON} 个月｜生成 {datetime.now():%Y-%m-%d %H:%M}",
             fontsize=8, color="#999999")

    os.makedirs(OUT, exist_ok=True)
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)
    print(f"\n图已生成 {path}")


if __name__ == "__main__":
    main()
