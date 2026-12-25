#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
可转债双低策略 · 回测引擎（策略主题 · 面板计算核心）

策略主口径（每周最后一个交易日收盘调仓，2019-01-02 收盘建仓）
  · 池子：沪深交易所上市可转债（剔除北交所退市债、2019 年前已退市、未上市新券）。
  · 筛选（调仓日收盘可得信息）：
      1) 当日有真实成交（腾讯日 K 有该日收盘）；
      2) 上市满 10 个交易日（第 10 个交易日起可买）；
      3) 收盘价 < 130 元；
      4) 发行规模 ≥ 2 亿元（发行规模近似剩余规模，页面规则页有说明）；
      5) 退出窗口：距最后交易日不足 10 个交易日剔除（V2 面板用公告口径，见 panel_v2.py）。
  · 打分：双低值 = 收盘价 + 转股溢价率（百分点）；取最低 N 只等权（原版 20 只；V2 面板 30 只）。
  · 成交：调仓日收盘价即成交价；1 手 = 10 张（面值 1,000 元），整手买卖；双边佣金万 1（无最低）；
          停牌券无法卖出则保留（停牌保留）；已结束交易的券在最后交易日收盘强制退出。
  · 利息：按票面利率在付息日（债权登记日为前一交易日）入账，扣 20% 个税。
  · 基准：中证转债指数 000832（收益按 2019-01-02 收盘 = 1.0 归一）与自建等权转债指数。

数据/口径注意事项（2026-12-25 复核）
  · 交易日与收盘价：腾讯日 K（真实成交日）；东财 RPTA_WEB_KZZ_LS 在停牌/退市后仍会补行并
    用旧价填列，只用于转股价值/溢价率，不能当交易日历。
  · 已结束交易：退市日 / 停止交易日 / 到期日 ≤ 数据截至日；或强赎(原因 4)/到期(5)执行日已过
    且之后无成交（东财对个别券未填退市日）。原因 7 等停牌承继（如 113681 镇洋转债）不算结束。
    对“已有强赎/到期日程但尚未到结束日”的券，按公告日程推算预计最后交易日（执行日前第 4 个
    交易日，与 2024 年以来实际最后交易日一致），使 10 日退出窗口在公告后即可生效且不产生
    最后交易日之后仍冻结的僵尸持仓。
  · 调仓日：每周最后一个交易日。V2 面板每日 16:00 更新时用交易所日历（含未来交易日）判断
    “本周是否还有交易日”，避免周四为本周最后交易日（周五休市）时漏调仓。
  · 年化按 250 交易日 / 年；年度最大回撤以年初资金为初始峰值。
"""

import bisect
import json
import os
import re
import time
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

import cb_data as D

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = D.CACHE
OUT = os.path.join(HERE, "out")
os.makedirs(CACHE, exist_ok=True)

# ══════════════════════════════════════════════════════════════════════
# 策略参数
# ══════════════════════════════════════════════════════════════════════
START_DATE = "2019-01-02"
INITIAL_CAPITAL = 100000.0
INITIAL = Decimal("100000.00")
HOLD_N = 20
LOT = 10                       # 1 手 = 10 张（面值 1,000 元）；沪深可转债买入最小单位均为 10 张
FEE_RATE = Decimal("0.0001")   # 单边佣金万 1，无最低 5 元
PRICE_CAP = Decimal("130")     # 收盘价 < 130 元
MIN_ISSUE = Decimal("2.0")     # 发行规模 ≥ 2 亿元
MIN_LIST_DAYS = 10             # 上市满 10 个交易日（第 10 个交易日起可买）
EXIT_BEFORE = 10               # 距最后交易日 ≤ 10 个交易日：剔除
INTEREST_TAX = Decimal("0.20") # 利息个税 20%（个人投资者）
Q2 = Decimal("0.01")
Q6 = Decimal("0.000001")

CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

# 信用评级序（债券列表 RATING 为发行时评级，部分带 sti 后缀，如 AA+sti → AA+）
_RATING_ORDER = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-",
                 "BB+", "BB", "B+", "B", "B-", "CCC", "CC", "C"]


def rating_rank(r):
    """评级越高数值越大；未知/缺失返回 -1。"""
    x = (r or "").strip().upper()
    if x.endswith("STI"):
        x = x[:-3]
    try:
        return len(_RATING_ORDER) - 1 - _RATING_ORDER.index(x)
    except ValueError:
        return -1


def q2(x):
    return Decimal(x).quantize(Q2, rounding=ROUND_HALF_UP)


def q6(x):
    return Decimal(x).quantize(Q6, rounding=ROUND_HALF_UP)


# ══════════════════════════════════════════════════════════════════════
# 票面利率解析
# ══════════════════════════════════════════════════════════════════════
def parse_rates(text):
    """解析票面利率文本 → [第1年, 第2年, ...]（小数，如 0.002）。"""
    text = text or ""
    # 兼容“第二0.6%”“第六3.50%”这类漏写“年”字的文本（如 113035 福莱、113553 金牌）
    pairs = re.findall(r"第([一二三四五六七八九十]+)年?\s*(?:为|票面利率为|票面利率)?\s*[:：]?\s*([0-9]+(?:\.[0-9]+)?)\s*%", text)
    if len(pairs) >= 2:
        d = {}
        for lab, val in pairs:
            k = CN_NUM.get(lab)
            if k:
                d.setdefault(k, float(val) / 100.0)
        if d:
            mx = max(d)
            arr = []
            last = None
            for k in range(1, mx + 1):
                if k in d:
                    last = d[k]
                arr.append(last if last is not None else 0.0)
            return arr
    # 特殊格式：“第一年到第六年的利率分别为:0.5%、0.7%、...”
    m = re.search(r"分别为[:：]?\s*(.+)", text)
    if m:
        vals = re.findall(r"([0-9]+(?:\.[0-9]+)?)\s*%", m.group(1))
        if len(vals) >= 2:
            return [float(v) / 100.0 for v in vals]
    return []


# ══════════════════════════════════════════════════════════════════════
# 面板数据构建（本地缓存 → 紧凑面板）
# ══════════════════════════════════════════════════════════════════════
def build_panel(rows, cap=None, write=True):
    """由缓存构建 panel：债券逐日 [日期, 收盘, 溢价率%]、指数日线、统计。离线（不联网）。

    stats 含数据质量计数：
      n_miss_prem  缺转股价值/溢价率的券日（该日不可买）；n_close_diff  腾讯收盘与东财 FCLOSE 不一致的券日
      traded_last / prem_ok_last  最新交易日有成交只数 / 其中溢价率可得的只数
    """
    cap = cap or D.cn_today().isoformat()
    cand = D.candidate_universe(rows, cap)
    bonds, skipped, n_miss_prem, n_rows, n_no_rates, n_close_diff = [], [], 0, 0, 0, 0
    for z in cand:
        code = z["SECURITY_CODE"]
        tx = D.cached_tx(code)
        if not tx:
            skipped.append(code)
            continue
        em = {r[0]: r for r in D.cached_em(code)}
        out_rows = []
        for d, c in tx:
            if d < D.DATA_START or d > cap:
                continue
            x = em.get(d)
            prem = None
            if x:
                if x[1] is not None and abs(x[1] - c) > 1e-6:
                    n_close_diff += 1
                sv, so = x[2], x[3]
                if sv and sv > 0:
                    prem = round((c / sv - 1.0) * 100.0, 6)
                elif so is not None:
                    prem = round(float(so), 6)
            if prem is None:
                n_miss_prem += 1
            out_rows.append([d, c, prem])
            n_rows += 1
        if not out_rows:
            skipped.append(code)
            continue
        rates = parse_rates(z.get("INTEREST_RATE_EXPLAIN"))
        if not rates:
            n_no_rates += 1
        vd = str(z.get("VALUE_DATE") or "")[:10]
        bonds.append({
            "code": code, "name": z.get("SECURITY_NAME_ABBR", ""),
            "issue": float(z.get("ACTUAL_ISSUE_SCALE") or 0),
            "rating": z.get("RATING") or "", "stock": z.get("CONVERT_STOCK_CODE") or "",
            "list_date": str(z.get("LISTING_DATE") or "")[:10],
            "delist_date": str(z.get("DELIST_DATE") or "")[:10],
            "cease_date": str(z.get("CEASE_DATE") or "")[:10],
            "expire_date": str(z.get("EXPIRE_DATE") or "")[:10],
            "value_date": vd, "pay_md": z.get("PAY_INTEREST_DAY") or (vd[5:] if vd else ""),
            "first": out_rows[0][0], "last": out_rows[-1][0],
            "rates": [round(r, 6) for r in rates],
            "rows": out_rows,
        })
    idx = {}
    for code in D.IDX_SYMS:
        idx[code] = [[d, float(c)] for d, c in D.cached_index(code) if D.DATA_START <= d <= cap]
    asof = max((b["last"] for b in bonds), default=cap)
    traded_last = prem_ok_last = 0
    for b in bonds:
        if b["rows"] and b["rows"][-1][0] == asof:
            traded_last += 1
            if b["rows"][-1][2] is not None:
                prem_ok_last += 1
    panel = {"asof": asof, "bonds": bonds, "index": idx,
             "stats": {"n_bonds": len(bonds), "n_rows": n_rows, "n_miss_prem": n_miss_prem,
                       "n_close_diff": n_close_diff, "n_skipped_no_tx": len(skipped),
                       "n_no_rates": n_no_rates, "asof": asof,
                       "traded_last": traded_last, "prem_ok_last": prem_ok_last,
                       "built": datetime.now().isoformat(timespec="seconds"),
                       "source": "tencent-kline+em-rpta"}}
    if write:
        with open(os.path.join(CACHE, "panel.json"), "w", encoding="utf-8") as f:
            json.dump(panel, f, ensure_ascii=False, separators=(",", ":"))
    return panel


def _em_row_ok(code, day):
    """东财估值表是否已落该日行（有收盘价即可；转股价值缺失是另一回事）。"""
    for r in D.cached_em(code):
        if r[0] == day:
            return r[1] is not None
    return False


def load_panel(offline=False, wait_seconds=None):
    """联网：刷新列表+行情+估值→建面板；offline=True：直接读 cache/panel.json。

    数据就绪保护（16:00 定时任务）：若当天是交易日但东财估值表尚未落全（>1% 的当日有成交转债
    缺当日行），先等待重试（CB_WAIT_SECONDS；本地默认 0，GitHub Actions 默认 900 秒）；
    仍不齐则回退用上一交易日生成快照（stats.fallback_from 记录），不把缺溢价的当日当可交易日。
    """
    path = os.path.join(CACHE, "panel.json")
    if offline:
        if not os.path.exists(path):
            raise RuntimeError("--offline 但没有 cache/panel.json")
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    if wait_seconds is None:
        raw = os.environ.get("CB_WAIT_SECONDS")
        if raw not in (None, ""):
            wait_seconds = int(raw)
        else:
            # GitHub Actions 定时任务默认等 15 分钟（本地默认不等待；可用 CB_WAIT_SECONDS 覆盖）
            wait_seconds = 900 if os.environ.get("GITHUB_ACTIONS") == "true" else 0
    today_s = D.cn_today().isoformat()
    cal = set(D.fetch_calendars(refresh=True))
    trading_today = today_s in cal
    deadline = time.time() + wait_seconds
    if trading_today and wait_seconds > 0:
        # 先等腾讯指数当日行情（通常 15:05 前已有）
        while True:
            try:
                bars = D._tx_query("sh000832", 3, None)
            except Exception:  # noqa: BLE001
                bars = []
            if bars and bars[-1][0] >= today_s:
                break
            if time.time() >= deadline:
                break
            print(f"[cb_panel] 等待腾讯指数 {today_s} 行情… 剩余 {int(deadline - time.time())}s", flush=True)
            time.sleep(20)
    rows = D.fetch_list(refresh=True)
    D.refresh_all(rows, refresh=True)
    panel = build_panel(rows, write=False)
    td, traded, prem_ok = panel["asof"], panel["stats"]["traded_last"], panel["stats"]["prem_ok_last"]
    no_em = []
    if trading_today and td == today_s and traded:
        for b in panel["bonds"]:
            if b["rows"] and b["rows"][-1][0] == td and not _em_row_ok(b["code"], td):
                no_em.append(b["code"])
    if no_em and len(no_em) > traded * 0.01:
        missing = list(no_em)
        while missing and time.time() < deadline:
            print(f"[cb_panel] 东财估值未齐：{len(missing)}/{traded} 只缺 {td} 估值，等待重试…", flush=True)
            for c in missing[:60]:
                try:
                    D.fetch_em(c, refresh=True)
                except Exception:  # noqa: BLE001
                    pass
            time.sleep(25)
            missing = [c for c in missing if not _em_row_ok(c, td)]
        if len(missing) > traded * 0.01:
            # 回退到上一交易日：估值不完整时不生成当日调仓快照
            idx_days = [d for d, _ in D.cached_index("000832") if d <= td]
            prev = idx_days[-2] if len(idx_days) >= 2 else td
            full_panel = panel
            panel = build_panel(rows, cap=prev, write=False)
            panel["stats"]["fallback_from"] = td
            panel["stats"]["fallback_reason"] = f"东财估值缺 {len(missing)}/{traded} 只"
            print(f"[cb_panel] !! {td} 东财估值缺 {len(missing)}/{traded} 只，回退至 {prev} 生成快照", flush=True)
            del full_panel
    with open(path, "w", encoding="utf-8") as f:
        json.dump(panel, f, ensure_ascii=False, separators=(",", ":"))
    return panel


# ══════════════════════════════════════════════════════════════════════
# 数据集（价格、溢价率、日历、基准）
# ══════════════════════════════════════════════════════════════════════
def prepare(panel, fut_days=None):
    """构造回测数据集。

    截至日 asof 取“债券最后成交日”与“基准指数最后日”的较早者，保证日历/基准/个券三者对齐
    （避免 16:00 更新时指数未出当日数据而个券已有 → 越界）。
    交易日历 cal 取“指数交易日 ∪ 债券实际成交日”（不依赖单一指数源；个别指数缺口日也保留），
    基准缺失日沿用上一收盘。fut_days：交易所日历给出的未来交易日（含截至日之后，升序），
    用于判断本周最后一个交易日及推算公告退出日程。
    """
    bond_last = max(b["last"] for b in panel["bonds"])
    idx_map = {d: float(c) for d, c in panel["index"]["000832"]}
    idx_last = max(idx_map)
    asof = min(bond_last, idx_last)
    chk = set()
    for b in panel["bonds"]:
        for r in b["rows"]:
            if r[0] <= asof:
                chk.add(r[0])
    cal = sorted(d for d in (set(idx_map) | chk) if START_DATE <= d <= asof)
    if not cal:
        raise RuntimeError("交易日历为空")
    base_d = cal[0]
    bench, last_c = {}, None
    for d in cal:
        if d in idx_map:
            last_c = idx_map[d]
        if last_c is not None:
            bench[d] = last_c / idx_map[base_d]
    # 等权转债指数（自建）：全市场可转债等权日收益链式，基期 2019-01-02 = 1.0
    bond_days = {}
    for b in panel["bonds"]:
        m = {}
        for d, c, prem in b["rows"]:
            if d <= asof and (d in idx_map or d >= START_DATE):
                m[d] = c
        bond_days[b["code"]] = m
    eqw = {base_d: 1.0}
    v = 1.0
    prev = {b["code"]: bond_days[b["code"]].get(base_d) for b in panel["bonds"]}
    for d in cal[1:]:
        rs = []
        cur = {}
        for b in panel["bonds"]:
            c = b["code"]
            p0 = prev.get(c)
            p1 = bond_days[c].get(d)
            if p1 is not None:
                cur[c] = p1
                if p0:
                    rs.append(p1 / p0 - 1.0)
        if rs:
            v *= 1.0 + sum(rs) / len(rs)
        eqw[d] = v
        # 停牌券沿用上一价格参与下一日收益比较
        for c, p0 in prev.items():
            if p0 is not None and c not in cur:
                cur[c] = p0
        prev = cur
    fut = sorted(d for d in set(fut_days or []) if d > asof)
    return {"asof": asof, "cal": cal, "bench": bench, "eqw": eqw, "base_d": base_d,
            "bond_last": bond_last, "idx_last": idx_last, "fut_days": fut}


def _iso_week(d):
    return date(*map(int, d.split("-"))).isocalendar()[:2]


def _year_complete(year, asof, fut_days=None):
    y_asof = int(asof[:4])
    if year < y_asof:
        return True
    if year > y_asof:
        return False
    if fut_days:
        return not any(d[:4] == str(year) and d > asof for d in fut_days)
    d = datetime.strptime(asof, "%Y-%m-%d").date()
    cur = d + timedelta(days=1)
    end = date(year, 12, 31)
    while cur <= end:
        if cur.weekday() < 5:
            return False
        cur += timedelta(days=1)
    return True


def rebalance_dates(cal, asof, fut_days=None):
    """每周最后一个交易日。

    若数据截至日在周中：有交易所日历时看本周是否还有未来交易日（无 → 截至日即本周最后
    交易日，照常调仓；如周四为本周最后交易日 / 周五休市）；无日历信息时沿用旧规则
    （周一~周四的截至日不算，等待周五数据）。
    """
    last = {}
    for x in cal:
        last[_iso_week(x)] = x
    asof_d = date(*map(int, asof.split("-")))
    iso = asof_d.isocalendar()[:2]
    out = set(last.values())
    if last.get(iso) == asof:
        if fut_days:
            if any(d > asof and _iso_week(d) == iso for d in fut_days):
                out.discard(asof)
        elif asof_d.weekday() < 4:
            out.discard(asof)
    return out


def next_rebalance_date(cal, asof, fut_days=None):
    """asof 收盘之后的下一个调仓日（本周最后交易日若未到，否则下周最后交易日）。"""
    asof_d = date(*map(int, asof.split("-")))
    iso = asof_d.isocalendar()[:2]
    if fut_days:
        wl = {}
        for d in list(cal) + list(fut_days):
            w = _iso_week(d)
            if d > wl.get(w, ""):
                wl[w] = d
        if asof in wl.values():
            nxt = sorted(w for w in wl if w > iso)
            if nxt:
                return wl[nxt[0]]
        elif wl.get(iso) and wl[iso] > asof:
            return wl[iso]
    # 兜底：按周五近似
    if asof_d.weekday() < 4:
        return (asof_d + timedelta(days=4 - asof_d.weekday())).isoformat()
    return (asof_d + timedelta(days=7)).isoformat()


# ══════════════════════════════════════════════════════════════════════
# 回测引擎（Decimal 记账）
# ══════════════════════════════════════════════════════════════════════
def run_backtest(panel, ds, cfg=None):
    cfg = cfg or {}
    n_hold = cfg.get("n_hold", HOLD_N)
    price_cap = Decimal(str(cfg.get("price_cap", PRICE_CAP)))
    min_issue = Decimal(str(cfg.get("min_issue", MIN_ISSUE)))
    min_list_days = cfg.get("min_list_days", MIN_LIST_DAYS)
    exit_before = cfg.get("exit_before", EXIT_BEFORE)
    fee_rate = Decimal(str(cfg.get("fee_rate", FEE_RATE)))
    initial = Decimal(str(cfg.get("initial", INITIAL_CAPITAL)))
    lot = cfg.get("lot", LOT)
    rebal_freq = cfg.get("rebal", "W")
    use_coupon = cfg.get("coupon", True)
    # ── 可选过滤（默认关闭，保持原版行为不变；V2 面板用 exposure_map + 公告口径）──
    min_rating = cfg.get("min_rating")               # 如 "AA-"：发行时评级低于该值剔除
    min_rating_rank = rating_rank(min_rating) if min_rating else None
    price_floor = Decimal(str(cfg.get("price_floor", 0)))  # 收盘价低于该值剔除（如 95）
    max_remain_days = cfg.get("max_remain_days")     # 距到期日不足该天数剔除（如 365）
    max_drop = cfg.get("max_drop")                   # 过去 N 日跌幅超过该比例剔除（如 0.15）
    drop_window = cfg.get("drop_window", 20)
    exit_mode = cfg.get("exit_mode", "future")       # future=原版（已知最后交易日）；announcement=强赎公告后才可知
    exit_info = cfg.get("exit_info") or {}           # code -> {"reason": "4"/"5", "notice": "YYYY-MM-DD", ...}
    exposure_map = cfg.get("exposure_map") or {}     # date -> 目标仓位比例（0~1），缺省 1.0
    exclude_codes = set(cfg.get("exclude_codes") or [])  # 额外剔除的转债代码

    cal = ds["cal"]
    day_dates = [date.fromisoformat(x) for x in cal]
    asof = ds["asof"]
    pos_idx = {d: i for i, d in enumerate(cal)}
    n_cal = len(cal)

    # 扩展日历：截至日之后的交易所日历交易日（fut_days）+ 补齐到最晚退出执行日的工作日。
    # 仅用于给“已有强赎/到期日程但尚未到结束日”的券推算最后交易日索引（公告口径退出窗口）。
    ext_cal = list(cal) + [d for d in (ds.get("fut_days") or []) if d > cal[-1]]
    max_exec = ""
    for b in panel["bonds"]:
        ei0 = exit_info.get(b["code"]) or {}
        if str(ei0.get("reason") or "") in ("4", "5"):
            max_exec = max(max_exec, str(ei0.get("exec") or ""),
                           str(b.get("cease_date") or ""), str(b.get("delist_date") or ""))
    if max_exec and max_exec > ext_cal[-1]:
        d0 = date.fromisoformat(ext_cal[-1]) + timedelta(days=1)
        d1 = date.fromisoformat(max_exec[:10])
        if (d1 - d0).days <= 400:
            while d0 <= d1:
                if d0.weekday() < 5:
                    ext_cal.append(d0.isoformat())
                d0 += timedelta(days=1)
    ext_cal = sorted(set(ext_cal))

    def _proj_last_i(ed):
        """预计最后交易日索引：执行日前第 4 个交易日（2024 年以来强赎/到期的实际规律）。"""
        if not ed or ed > ext_cal[-1]:
            return None
        j = bisect.bisect_left(ext_cal, ed) - 4
        return j if j >= 0 else None

    # 债券静态信息与每日字典
    meta = {}
    first_i, last_i = {}, {}
    for b in panel["bonds"]:
        c = b["code"]
        days = {}
        prem_by_d = {}
        for d, cl, prem in b["rows"]:
            if d < START_DATE or d > asof:
                continue
            days[d] = cl
            prem_by_d[d] = prem
        mom = {}
        if max_drop is not None:
            ser = [(d, cl) for d, cl, _ in b["rows"] if D.DATA_START <= d <= asof]
            for j in range(drop_window, len(ser)):
                p0 = ser[j - drop_window][1]
                if p0:
                    mom[ser[j][0]] = ser[j][1] / p0 - 1.0
        meta[c] = {
            "code": c, "name": b["name"], "issue": Decimal(str(b["issue"])),
            "rating": b.get("rating", ""), "rating_rank": rating_rank(b.get("rating", "")),
            "stock": b.get("stock", ""),
            "list_date": b.get("list_date", ""), "delist_date": b.get("delist_date", ""),
            "cease_date": b.get("cease_date", ""), "expire_date": b.get("expire_date", ""),
            "days": days, "prem": prem_by_d, "rates": b.get("rates") or [],
            "value_date": b.get("value_date", ""), "pay_md": b.get("pay_md", ""),
            "first": b["first"], "last": b["last"],
            "exit_info": exit_info.get(c) or {}, "mom": mom,
        }
        if b["first"] < START_DATE:
            first_i[c] = -10**6
        else:
            first_i[c] = pos_idx.get(b["first"], -10**6)
        # 已结束交易：退市日、停止交易日或到期日 ≤ 数据截至日；或强赎(4)/到期(5)执行日已过
        # 且之后无成交（东财对个别券未填退市日）。注意原因 1/3/6 为回售类、7 为停牌承继
        # （如 113681 镇洋转债 2026-12-04 起停牌、后续复牌），均不视为结束。
        ei = exit_info.get(c) or {}
        rs = str(ei.get("reason") or "")
        dl = b.get("delist_date") or ""
        ended = bool((dl and dl <= asof)
                     or (b.get("cease_date") and b["cease_date"] <= asof)
                     or (b.get("expire_date") and b["expire_date"] <= asof))
        if not ended and rs in ("4", "5"):
            ev = max(str(ei.get("notice") or ""), str(ei.get("exec") or ""))
            if ev and ev <= asof and b["last"] < ev:
                ended = True
        if ended:
            li = pos_idx.get(b["last"])
            if li is None:
                # 最后成交日不在基准日历内（极少）：退回到 ≤ last 的最后一个交易日
                j = bisect.bisect_right(cal, b["last"]) - 1
                li = j if j >= 0 else 10**6
            last_i[c] = li
        elif rs in ("4", "5"):
            # 尚未结束但已有强赎/到期日程：按公告日程推算预计最后交易日，使退出窗口在
            # 公告后即可生效（不等退市日回溯），并保证最后交易日收盘强制退出。
            ed = str(ei.get("exec") or b.get("cease_date") or b.get("delist_date") or "")
            pi = _proj_last_i(ed)
            last_i[c] = pi if pi is not None else 10**6
        else:
            last_i[c] = 10**6

    # 付息日表：code -> {date: 税后每手利息}
    coupons = {}
    if use_coupon:
        for c, m in meta.items():
            rates = m["rates"]
            vd = m["value_date"]
            if not rates or not vd:
                continue
            y0 = int(vd[:4])
            md = m["pay_md"] or vd[5:10]
            sched = {}
            for k in range(1, len(rates) + 1):
                target = f"{y0 + k:04d}-{md}"
                if target < cal[0]:
                    continue          # 回测区间之前的付息日不计
                # 付息日如遇非交易日顺延至下一交易日
                j = None
                for x in cal:
                    if x >= target:
                        j = x
                        break
                if j is None:
                    continue
                per_lot = q2(Decimal(str(rates[k - 1])) * Decimal("1000") * (Decimal("1") - INTEREST_TAX))
                sched[j] = per_lot
            if sched:
                coupons[c] = sched

    # 调仓日
    if rebal_freq == "M":
        lastm = {}
        for x in cal:
            lastm[x[:7]] = x
        rb = set(lastm.values())
        asof_d = date(*map(int, asof.split("-")))
        if asof_d.weekday() < 4 and lastm.get(asof[:7]) == asof:
            rb.discard(asof)
        rb.add(cal[0])
    else:
        rb = rebalance_dates(cal, asof, ds.get("fut_days"))
        rb.add(cal[0])
        rb = {x for x in rb if x >= START_DATE}
    rb = sorted(rb)

    # ── 状态 ─────────────────────────────────────────────
    cash = initial
    pos = {}           # code -> 持仓/轮次记录
    orders = []
    closed = []
    rebal_details = []
    rows = []
    prev_total = initial
    peak = initial
    cum_fee = Decimal("0")
    cum_realized = Decimal("0")
    last_px = {}
    last_dbl = {}
    rb_set = set(rb)
    reb_seq = 0

    def px_of(c, d):
        return meta[c]["days"].get(d)

    def sell(c, k, price, d, i, reason):
        nonlocal cash, cum_fee, cum_realized
        p = pos[c]
        lots0 = p["lots"]
        k = min(k, lots0)
        if k <= 0:
            return None
        amount = q2(price * Decimal(lot) * k)
        fee = q2(amount * fee_rate)
        proceeds = amount - fee
        cost_out = p["cost"] if k == lots0 else q2(p["cost"] * Decimal(k) / Decimal(lots0))
        pnl = proceeds - cost_out
        cash += proceeds
        cum_fee += fee
        cum_realized += pnl
        p["lots"] -= k
        p["cost"] -= cost_out
        p["rb_sell"] += amount
        p["rb_sell_fee"] += fee
        p["rb_pnl"] += pnl
        p["n_sell"] += 1
        orders.append({
            "d": d, "code": c, "name": meta[c]["name"], "side": "sell", "lots": k,
            "price": float(price), "amount": float(amount), "fee": float(fee),
            "pnl": float(pnl), "reason": reason, "after": p["lots"],
        })
        if p["lots"] == 0:
            total_buy = p["rb_buy"] + p["rb_buy_fee"]
            total_sell = p["rb_sell"] - p["rb_sell_fee"]
            rpnl = total_sell - total_buy
            closed.append({
                "code": c, "name": meta[c]["name"], "buy_date": p["open"], "sell_date": d,
                "days": i - p["open_i"], "buy_amt": float(p["rb_buy"]), "buy_fee": float(p["rb_buy_fee"]),
                "sell_amt": float(p["rb_sell"]), "sell_fee": float(p["rb_sell_fee"]),
                "pnl": float(rpnl), "ret": float(rpnl / total_buy) if total_buy else 0.0,
                "n_buy": p["n_buy"], "n_sell": p["n_sell"], "reason": reason,
            })
            del pos[c]
        return pnl

    def buy(c, k, price, d, i, reason):
        nonlocal cash, cum_fee
        if k <= 0:
            return
        amount = q2(price * Decimal(lot) * k)
        fee = q2(amount * fee_rate)
        need = amount + fee
        assert cash >= need, f"cash {cash} < need {need} on {d} {c}"
        cash -= need
        cum_fee += fee
        last_px[c] = float(price)
        if c in pos:
            p = pos[c]
            p["lots"] += k
            p["cost"] += need
            p["rb_buy"] += amount
            p["rb_buy_fee"] += fee
            p["n_buy"] += 1
        else:
            pos[c] = {
                "lots": k, "cost": need, "open": d, "open_i": i,
                "rb_buy": amount, "rb_buy_fee": fee, "rb_sell": Decimal("0"),
                "rb_sell_fee": Decimal("0"), "rb_pnl": Decimal("0"), "n_buy": 1, "n_sell": 0,
            }
        orders.append({
            "d": d, "code": c, "name": meta[c]["name"], "side": "buy", "lots": k,
            "price": float(price), "amount": float(amount), "fee": float(fee),
            "pnl": None, "reason": reason, "after": pos[c]["lots"],
        })

    def eligible(i, d, for_buy=True):
        out = []
        d_date = day_dates[i]
        for c, m in meta.items():
            if exclude_codes and c in exclude_codes:
                continue
            cl = m["days"].get(d)
            if cl is None:
                continue
            prem = m["prem"].get(d)
            if prem is None:
                continue
            if cl >= float(price_cap):
                continue
            if price_floor and cl < float(price_floor):
                continue
            if m["issue"] < min_issue:
                continue
            if min_rating_rank is not None and m["rating_rank"] < min_rating_rank:
                continue
            if max_remain_days:
                exp = m.get("expire_date") or ""
                if exp and exp <= (d_date + timedelta(days=max_remain_days)).isoformat():
                    continue
            if max_drop is not None:
                md = m["mom"].get(d)
                if md is not None and md <= -float(max_drop):
                    continue
            if i - first_i[c] < min_list_days - 1:
                continue
            if for_buy and last_i[c] - i <= exit_before:
                if exit_mode == "future":
                    continue
                # announcement 模式：到期日发行时已知（原因=5 始终剔除）；强赎（原因=4）须公告后才
                # “知道”最后交易日；其他/未知退出沿用 10 日窗口；最后交易日当天一律不买（防僵尸持仓）
                ei = m.get("exit_info") or {}
                r = str(ei.get("reason") or "")
                nd = ei.get("notice") or ""
                if last_i[c] <= i:
                    continue
                if r == "5":
                    continue
                if r == "4":
                    if not nd or d >= nd:
                        continue
                elif r not in ("4", "5"):
                    continue
            p = Decimal(str(prem))
            dbl = Decimal(str(cl)) + q6(p)
            out.append((q6(dbl), Decimal(str(cl)), c, p))
        out.sort(key=lambda x: (x[0], x[1], x[2]))
        return out

    for i, d in enumerate(cal):
        # 1) 付息：债权登记日为前一交易日 → 开盘前按昨日持仓计息
        coupon_today = Decimal("0")
        for c in list(pos):
            sched = coupons.get(c)
            if sched and d in sched:
                amt = sched[d] * Decimal(pos[c]["lots"])
                coupon_today += amt
                cash += amt
        coupon_today = q2(coupon_today)

        # 2) 估值（调仓前，用于确定可用资金）
        def mark_value(code):
            cl = px_of(code, d)
            if cl is not None:
                last_px[code] = cl
                pr = meta[code]["prem"].get(d)
                if pr is not None:
                    last_dbl[code] = Decimal(str(cl)) + q6(Decimal(str(pr)))
            else:
                cl = last_px.get(code, 0.0)
            return cl

        for c in list(pos):
            mark_value(c)

        is_rb = d in rb_set
        day_orders_start = len(orders)
        notes = []

        # 3) 持仓券到达最后交易日（含按公告日程推算的预计最后交易日）：收盘强制退出。
        #    若当日已无成交（提前停牌）则按最后可得收盘价退出，杜绝“退市后仍冻结持仓”。
        for c in list(pos):
            if last_i[c] <= i:
                cl = px_of(c, d)
                if cl is None:
                    cl = last_px.get(c)
                if cl is not None:
                    k = pos[c]["lots"]
                    sell(c, k, Decimal(str(cl)), d, i, "强赎/到期退出")
                    notes.append(f"退出 {c}")
        # 4) 调仓
        if is_rb:
            reb_seq += 1
            # 调仓前总资产（按当日收盘/最近价）
            mv_pre = sum((Decimal(pos[c]["lots"]) * lot * Decimal(str(last_px[c])) for c in pos), Decimal("0"))
            total_pre = cash + mv_pre
            # 停牌无法交易的持仓
            suspended = [c for c in pos if px_of(c, d) is None]
            susp_val = sum((Decimal(pos[c]["lots"]) * lot * Decimal(str(last_px[c])) for c in suspended), Decimal("0"))
            cands = eligible(i, d, for_buy=True)
            target = [x[2] for x in cands[:n_hold]]
            tset = set(target)
            dbl_map = {x[2]: x[0] for x in cands}
            ex = float(exposure_map.get(d, 1.0)) if exposure_map else 1.0
            per = (total_pre - susp_val) * Decimal(str(ex)) / Decimal(n_hold) if n_hold else Decimal("0")
            prev_lots = {c: pos[c]["lots"] for c in pos}

            # 4a) 调出
            sold_names = []
            for c in list(pos):
                if c in tset or c in suspended:
                    continue
                cl = px_of(c, d)
                if cl is None:
                    continue
                k = pos[c]["lots"]
                sell(c, k, Decimal(str(cl)), d, i, "调出")
                sold_names.append(c)

            # 4b) 目标券：先算目标手数，减仓/加仓
            target_lots = {}
            for c in target:
                cl = Decimal(str(px_of(c, d)))
                unit = cl * lot
                target_lots[c] = int(per // unit) if unit > 0 else 0

            for c in target:
                if c not in pos or c in suspended:
                    continue
                cl = Decimal(str(px_of(c, d)))
                t = target_lots.get(c, 0)
                cur = pos[c]["lots"]
                if t < cur:
                    sell(c, cur - t, cl, d, i, "减仓")
                elif t > cur:
                    k = t - cur
                    amt = q2(cl * lot * k)
                    f = q2(amt * fee_rate)
                    if cash >= amt + f:
                        buy(c, k, cl, d, i, "加仓")

            # 4c) 新进：按目标市值从大到小买，钱不够就少买 1 手直到买得起
            new_names = [c for c in target if c not in pos and c not in suspended]
            new_names.sort(key=lambda c: (-target_lots.get(c, 0), c))
            bought_new = []
            for c in new_names:
                cl = Decimal(str(px_of(c, d)))
                k = target_lots.get(c, 0)
                while k > 0:
                    amt = q2(cl * lot * k)
                    f = q2(amt * fee_rate)
                    if cash >= amt + f:
                        buy(c, k, cl, d, i, "建仓" if i == 0 else "新进")
                        bought_new.append(c)
                        break
                    k -= 1

            # 记录调仓后持仓明细
            holdings = []
            mv_after = Decimal("0")
            for c in sorted(pos, key=lambda x: -pos[x]["lots"] * last_px.get(x, 0)):
                cl = last_px[c]
                lots = pos[c]["lots"]
                val = q2(Decimal(lots) * lot * Decimal(str(cl)))
                mv_after += val
                holdings.append({
                    "code": c, "name": meta[c]["name"], "lots": lots, "price": cl,
                    "prem": meta[c]["prem"].get(d) if meta[c]["prem"].get(d) is not None else None,
                    "dbl": float(dbl_map.get(c, last_dbl.get(c, Decimal("0")))),
                    "value": float(val), "weight": None,
                    "status": "新进" if c in bought_new else ("停牌保留" if c in suspended else "持有"),
                })
            total_after = cash + mv_after
            for h in holdings:
                h["weight"] = float(Decimal(str(h["value"])) / total_after) if total_after else 0.0
            rebal_details.append({
                "d": d, "seq": reb_seq, "total_pre": float(total_pre), "per": float(per),
                "exposure": ex,
                "cash_after": float(cash), "n_buy": sum(1 for o in orders[day_orders_start:] if o["side"] == "buy"),
                "n_sell": sum(1 for o in orders[day_orders_start:] if o["side"] == "sell"),
                "sold": sold_names, "bought": bought_new, "suspended": suspended, "holdings": holdings,
            })
            if i == 0:
                notes.append(f"建仓 {len(pos)} 只")
            elif sold_names or bought_new:
                notes.append(f"调仓：卖 {len(sold_names)} 只 / 买 {len(bought_new)} 只")
            else:
                notes.append("调仓日：持仓不变")
        elif len(orders) > day_orders_start:
            notes.append("强赎/到期退出")

        # 5) 收盘估值
        mv = Decimal("0")
        for c in pos:
            cl = px_of(c, d)
            if cl is not None:
                last_px[c] = cl
                pr = meta[c]["prem"].get(d)
                if pr is not None:
                    last_dbl[c] = Decimal(str(cl)) + q6(Decimal(str(pr)))
            else:
                cl = last_px.get(c, 0.0)
            mv += Decimal(pos[c]["lots"]) * lot * Decimal(str(cl))
        mv = q2(mv)
        total = q2(cash + mv)
        if total > peak:
            peak = total
        pnl = total - prev_total
        ret = (pnl / prev_total) if prev_total else Decimal("0")
        dd = total / peak - 1 if peak else Decimal("0")
        cum_pnl = total - initial
        cum_ret = total / initial - 1
        day_fee = sum((Decimal(str(o["fee"])) for o in orders[day_orders_start:]), Decimal("0"))
        # 持仓平均双低
        if pos:
            vals = [last_dbl.get(c) for c in pos if last_dbl.get(c) is not None]
            avg_dbl = float(q2(sum(vals) / len(vals))) if vals else None
        else:
            avg_dbl = None
        rows.append({
            "d": d, "total": float(total), "cash": float(cash), "mv": float(mv),
            "pnl": float(q2(pnl)), "ret": float(round(ret, 6)),
            "cum_pnl": float(cum_pnl), "cum_ret": float(round(cum_ret, 6)),
            "dd": float(round(dd, 6)), "n": len(pos), "dbl": avg_dbl,
            "op": "；".join(notes) if notes else "", "rb": bool(is_rb),
            "fee": float(q2(day_fee)), "coupon": float(coupon_today),
        })
        prev_total = total

    return {
        "rows": rows, "orders": orders, "closed": closed, "rebal_details": rebal_details,
        "final": float(prev_total), "peak": float(peak), "cum_fee": float(cum_fee),
        "cum_realized": float(cum_realized), "rb": rb, "meta": meta, "pos": pos,
        "last_px": last_px, "last_dbl": last_dbl, "eligible": eligible,
        "pos_idx": pos_idx, "first_i": first_i, "last_i": last_i,
        "params": {"n_hold": n_hold, "price_cap": float(price_cap), "min_issue": float(min_issue),
                   "min_list_days": min_list_days, "exit_before": exit_before,
                   "fee_rate": float(fee_rate), "initial": float(initial), "lot": lot,
                   "rebal": rebal_freq, "coupon": use_coupon,
                   "min_rating": min_rating, "price_floor": float(price_floor),
                   "max_remain_days": max_remain_days, "max_drop": max_drop,
                   "drop_window": drop_window, "exit_mode": exit_mode,
                   "has_exposure": bool(exposure_map)},
    }


# ══════════════════════════════════════════════════════════════════════
# 统计汇总
# ══════════════════════════════════════════════════════════════════════
def _monthly(yr, start_assets):
    out = []
    prev = start_assets
    for m in range(1, 13):
        tag = f"{yr[0]['d'][:4]}-{m:02d}"
        mr = [r for r in yr if r["d"][:7] == tag]
        if not mr:
            continue
        end = mr[-1]["total"]
        out.append({"m": m, "ret": round(end / prev - 1, 6), "pnl": round(end - prev, 2), "end": round(end, 2)})
        prev = end
    return out


def summarize(panel, ds, res):
    rows = res["rows"]
    orders = res["orders"]
    closed = res["closed"]
    cal = ds["cal"]
    asof = ds["asof"]
    meta = res["meta"]
    initial = res["params"]["initial"]
    fut = ds.get("fut_days")
    years = []
    start_assets = initial
    for y in range(int(rows[0]["d"][:4]), int(asof[:4]) + 1):
        ys = str(y)
        yr = [r for r in rows if r["d"][:4] == ys]
        if not yr:
            continue
        first_d, last_d = yr[0]["d"], yr[-1]["d"]
        end_assets = yr[-1]["total"]
        ypnl = end_assets - start_assets
        yret = end_assets / start_assets - 1
        # 年内最大回撤：以年初资金为初始峰值，按年内总资产最高点逐日计算
        pk, mdd, mdd_date = start_assets, 0.0, first_d
        for r in yr:
            if r["total"] > pk:
                pk = r["total"]
            v = r["total"] / pk - 1
            if v < mdd:
                mdd, mdd_date = v, r["d"]
        yorders = [o for o in orders if o["d"][:4] == ys]
        yclosed = [t for t in closed if t["sell_date"][:4] == ys]
        wins = [t for t in yclosed if t["pnl"] > 0]
        losses = [t for t in yclosed if t["pnl"] <= 0]
        fees = sum(o["fee"] for o in yorders)
        buy_amt = sum(o["amount"] for o in yorders if o["side"] == "buy")
        sell_amt = sum(o["amount"] for o in yorders if o["side"] == "sell")
        avg_assets = sum(r["total"] for r in yr) / len(yr)
        turnover = (buy_amt + sell_amt) / 2 / avg_assets if avg_assets else 0.0
        # 基准
        prev_ds = [r["d"] for r in rows if r["d"] < first_d]
        ref_d = prev_ds[-1] if prev_ds else first_d
        if y == int(rows[0]["d"][:4]):
            ref_d = first_d   # 与策略首日收盘建仓对齐：基准起点 = 首个回测日收盘
        bench_ret = ds["bench"][last_d] / ds["bench"][ref_d] - 1
        eqw_ret = ds["eqw"][last_d] / ds["eqw"][ref_d] - 1
        nrb = sum(1 for r in yr if r["rb"])
        months = _monthly(yr, start_assets)
        best = max(yr, key=lambda r: r["ret"])
        worst = min(yr, key=lambda r: r["ret"])
        complete = _year_complete(y, asof, fut)
        wr = len(wins) / len(yclosed) if yclosed else None
        st = {
            "year": y, "complete": complete, "first": first_d, "last": last_d, "days": len(yr),
            "start_assets": round(start_assets, 2), "end_assets": round(end_assets, 2),
            "pnl": round(ypnl, 2), "ret": round(yret, 6),
            "max_dd": round(mdd, 6), "max_dd_date": mdd_date,
            "n_rebal": nrb, "n_buy": sum(1 for o in yorders if o["side"] == "buy"),
            "n_sell": sum(1 for o in yorders if o["side"] == "sell"),
            "closed": len(yclosed), "wins": len(wins), "losses": len(losses),
            "win_rate": round(wr, 6) if wr is not None else None,
            "avg_win": round(sum(t["pnl"] for t in wins) / len(wins), 2) if wins else None,
            "avg_loss": round(sum(t["pnl"] for t in losses) / len(losses), 2) if losses else None,
            "avg_days": round(sum(t["days"] for t in yclosed) / len(yclosed), 1) if yclosed else None,
            "max_win": round(max((t["pnl"] for t in yclosed), default=0.0), 2) if yclosed else None,
            "max_loss": round(min((t["pnl"] for t in yclosed), default=0.0), 2) if yclosed else None,
            "fees": round(fees, 2), "turnover": round(turnover, 4),
            "bench_ret": round(bench_ret, 6), "eqw_ret": round(eqw_ret, 6),
            "excess": round(yret - bench_ret, 6),
            "months": months,
            "best_day": {"d": best["d"], "ret": best["ret"]},
            "worst_day": {"d": worst["d"], "ret": worst["ret"]},
            "rows": yr,
        }
        comp = "全年" if complete else f"年内（截至 {asof}）"
        wr_txt = f"{wr:.1%}" if wr is not None else "—"
        st["text"] = (
            f"{y} 年{comp}：策略收益 {yret:+.2%}（盈亏 {ypnl:+,.2f} 元），最大回撤 {mdd:.2%}（{mdd_date}）；"
            f"同期中证转债 {bench_ret:+.2%}、等权转债 {eqw_ret:+.2%}，超额 {(yret - bench_ret) * 100:+.2f} 个百分点。"
            f"调仓 {nrb} 次，已平仓 {len(yclosed)} 轮（胜率 {wr_txt}），"
            f"手续费 {fees:,.2f} 元，双边换手 {turnover:.1%}。"
        )
        years.append(st)
        start_assets = end_assets

    # 累计
    final = rows[-1]["total"]
    days = len(rows)
    ret = final / initial - 1
    annual = (final / initial) ** (250.0 / days) - 1 if days else 0.0
    # 日收益序列
    rets = [0.0] + [rows[k]["ret"] for k in range(1, len(rows))]
    mean = sum(rets) / len(rets)
    var = sum((x - mean) ** 2 for x in rets) / max(1, len(rets) - 1)
    vol = var ** 0.5 * (250 ** 0.5)
    sharpe = (mean * 250) / vol if vol else 0.0
    pk, mdd, mdd_date = initial, 0.0, rows[0]["d"]
    for r in rows:
        if r["total"] > pk:
            pk = r["total"]
        v = r["total"] / pk - 1
        if v < mdd:
            mdd, mdd_date = v, r["d"]
    total_fees = sum(o["fee"] for o in orders)
    total_coupon = sum(r["coupon"] for r in rows)
    wins = [t for t in closed if t["pnl"] > 0]
    losses = [t for t in closed if t["pnl"] <= 0]
    avg_cash = sum(r["cash"] for r in rows) / len(rows) / (sum(r["total"] for r in rows) / len(rows))
    cur_year = int(asof[:4])
    overall = {
        "asof": asof, "cur_year": cur_year, "start": rows[0]["d"], "days": days,
        "initial": initial, "total": round(final, 2), "ret": round(ret, 6),
        "pnl": round(final - initial, 2), "annual": round(annual, 6),
        "max_dd": round(mdd, 6), "max_dd_date": mdd_date,
        "vol": round(vol, 6), "sharpe": round(sharpe, 3),
        "calmar": round(annual / abs(mdd), 3) if mdd else None,
        "fees": round(total_fees, 2), "coupon": round(total_coupon, 2),
        "orders": len(orders), "closed": len(closed), "wins": len(wins), "losses": len(losses),
        "win_rate": round(len(wins) / len(closed), 6) if closed else None,
        "avg_cash_ratio": round(avg_cash, 4),
        "avg_hold_days": round(sum(t["days"] for t in closed) / len(closed), 1) if closed else None,
        "turnover": round(sum(o["amount"] for o in orders) / 2 / (sum(r["total"] for r in rows) / len(rows)), 4),
        "bench_ret": round(ds["bench"][rows[-1]["d"]] - 1, 6),
        "eqw_ret": round(ds["eqw"][rows[-1]["d"]] - 1, 6),
    }

    # 净值曲线（策略 / 中证转债 / 等权）
    equity = [[r["d"], round(r["total"] / initial, 6), round(ds["bench"][r["d"]], 6), round(ds["eqw"][r["d"]], 6)] for r in rows]

    # 最新持仓、候选
    latest_d = rows[-1]["d"]
    last_rb = max((x for x in res["rebal_details"] if x["d"] <= latest_d), key=lambda x: x["d"])
    holdings = []
    for h in last_rb["holdings"]:
        c = h["code"]
        # 若之后有强赎退出，则不在最新持仓里
        if c not in res["pos"]:
            continue
        p = res["pos"][c]
        cl = res["last_px"].get(c, h["price"])
        val = p["lots"] * res["params"]["lot"] * cl
        prem_now = meta[c]["prem"].get(latest_d)
        dbl_now = (Decimal(str(cl)) + Decimal(str(prem_now))) if prem_now is not None else None
        holdings.append({
            "code": c, "name": meta[c]["name"], "lots": p["lots"], "price": cl,
            "prem": prem_now, "dbl": float(dbl_now) if dbl_now is not None else None,
            "value": round(val, 2), "cost": round(float(p["cost"]), 2),
            "float_pnl": round(val - float(p["cost"]), 2),
            "float_ret": round(val / float(p["cost"]) - 1, 6) if p["cost"] else None,
            "open": p["open"], "weight": None,
            "status": next((x["status"] for x in last_rb["holdings"] if x["code"] == c), "持有"),
        })
    tot_now = rows[-1]["total"]
    for h in holdings:
        h["weight"] = round(h["value"] / tot_now, 6) if tot_now else 0
    holdings.sort(key=lambda x: -x["value"])
    # 当前双低前 2N（按最新收盘、同一筛选）
    i_now = len(cal) - 1
    cand_now = res["eligible"](i_now, latest_d, for_buy=True)[:res["params"]["n_hold"] * 2]
    rank_now = []
    for rk, (dbl, cl, c, prem) in enumerate(cand_now, start=1):
        rank_now.append({"rank": rk, "code": c, "name": meta[c]["name"], "price": float(cl),
                         "prem": float(prem), "dbl": float(dbl)})
    nxt_rb = next_rebalance_date(cal, asof, fut)
    latest = {
        "date": latest_d, "total": rows[-1]["total"], "cash": rows[-1]["cash"],
        "cash_ratio": round(rows[-1]["cash"] / rows[-1]["total"], 4), "n": len(holdings),
        "avg_dbl": rows[-1]["dbl"], "last_rebal": last_rb["d"], "next_rebal": nxt_rb,
        "holdings": holdings, "rank": rank_now,
        "rebal_buys": last_rb["bought"], "rebal_sells": last_rb["sold"],
    }
    notes = [
        f"回测区间 {rows[0]['d']} ~ {asof}，共 {days} 个交易日；初始 {initial:,.0f} 元 → 期末 {final:,.2f} 元"
        f"（累计 {ret:+.2%}，年化 {annual:+.2%}，最大回撤 {mdd:.2%} @ {mdd_date}）。",
    ]
    return {"overall": overall, "years": years, "equity": equity, "latest": latest,
            "notes": notes}


if __name__ == "__main__":
    # 便于独立调试：用离线缓存打印原始口径（20 只、已知最后交易日）结果
    import time
    t0 = time.time()
    panel = load_panel(offline=True)
    ds = prepare(panel)
    res = run_backtest(panel, ds)
    sm = summarize(panel, ds, res)
    o = sm["overall"]
    print(f"[engine] asof {o['asof']} days {o['days']} total {o['total']:,.2f} ret {o['ret']*100:+.2f}% "
          f"annual {o['annual']*100:+.2f}% maxdd {o['max_dd']*100:.2f}% ({o['max_dd_date']}) "
          f"orders {o['orders']} closed {o['closed']} [{time.time()-t0:.1f}s]")
