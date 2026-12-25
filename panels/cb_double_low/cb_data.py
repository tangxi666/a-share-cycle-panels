#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可转债双低策略 · 数据采集与缓存（仅标准库，无第三方依赖）

数据源
  · 东方财富 RPT_BOND_CB_LIST   全量转债列表：上市/退市/到期/停止交易日、发行规模、评级、
                                票面利率说明、付息日、强赎/到期/回售等退出事件与公告日
  · 东方财富 RPTA_WEB_KZZ_LS    逐日历史表：转股价值 SWAPVALUE、转股溢价率 SWAPOR、收盘 FCLOSE
  · 腾讯行情 newfqkline          逐日不复权日 K：真实成交日 + 收盘价（转债与指数 000832）
  · 中证指数官网 index-perf      中证转债 000832 日线（补齐腾讯日K个别缺口，如 2023-11-02）
  · 深交所交易日历 monthList      当月/次月交易日（判断“本周最后一个交易日是否已到”）

口径说明
  · 交易日与收盘价以腾讯日 K 为准（真实成交日；东财历史表在停牌/退市后仍会补行且用旧价填列，
    不能直接当作交易日；新浪日线也会出现成交量 0 的停牌占位行）。
    2019-01-02 以来全部共同券日：腾讯收盘与东财 FCLOSE 逐日一致（0 差异）。
  · 转股溢价率 = (收盘价 ÷ 东财转股价值 − 1) × 100；转股价值缺失时退回东财 SWAPOR（缺失即不可买）。
  · 缓存全部落在本目录 cache/（不入库）。`refresh=True` 时增量更新（只拉最新行并与缓存合并），
    首次运行或无缓存时自动拉全量。
"""

import json
import os
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
os.makedirs(CACHE, exist_ok=True)

DATA_START = "2018-12-01"      # 缓存/回测保留的最早日期（2019-01-02 起算 + 2018-12 供上市日与动量回看）

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36")

EM_LIST_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
EM_HIST_URL = "https://datacenter-web.eastmoney.com/api/data/get"
EM_HIST_TOKEN = "894050c76af8597a853f5b408b759f5d"
TX_KLINE_URL = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
CS_INDEX_URL = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
SZSE_CAL_URL = "https://www.szse.cn/api/report/exchange/onepersistenthour/monthList"

IDX_SYMS = {"000832": "sh000832"}

# 交易所休市日（仅工作日；周末一律休市）。用于深交所日历接口不可达时兜底计算
# 当月/次月未来交易日（来源：沪深交易所 2026、2027 年部分节假日休市安排通知）。
HOLIDAYS = {
    # 2026
    "2026-01-01", "2026-01-02",
    "2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19", "2026-02-20", "2026-02-23",
    "2026-04-06",
    "2026-05-01", "2026-05-04", "2026-05-05",
    "2026-06-19",
    "2026-09-25",
    "2026-10-01", "2026-10-02", "2026-10-05", "2026-10-06", "2026-10-07",
    # 2027
    "2027-01-01",
    "2027-02-05", "2027-02-08", "2027-02-09", "2027-02-10", "2027-02-11", "2027-02-12",
    "2027-04-05",
    "2027-05-03", "2027-05-04", "2027-05-05",
    "2027-06-09",
    "2027-09-15",
    "2027-10-01", "2027-10-04", "2027-10-05", "2027-10-06", "2027-10-07",
}


def is_trading_day(d):
    """工作日且不在休市日表内。d 为 date 对象。"""
    return d.weekday() < 5 and d.isoformat() not in HOLIDAYS


def _month_days_static(month):
    """按休市日表推算某月交易日（兜底：仅在交易所日历接口无数据时使用）。"""
    try:
        y, m = map(int, month.split("-"))
    except ValueError:
        return []
    out = []
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    d, end = date(y, m, 1), date(ny, nm, 1)
    while d < end:
        if is_trading_day(d):
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def cn_today():
    """北京时间当天日期。"""
    return datetime.now(timezone(timedelta(hours=8))).date()


def _read(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _write(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def _http_text(url, params=None, headers=None, timeout=20, tries=3):
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    hdr = {"User-Agent": UA, "Accept": "*/*"}
    hdr.update(headers or {})
    last = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers=hdr)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.8 + 1.2 * k)
    raise RuntimeError(f"GET 失败 {url.split('?')[0]}: {type(last).__name__}: {last}")


def _json(url, params=None, headers=None, timeout=20, tries=3):
    txt = _http_text(url, params=params, headers=headers, timeout=timeout, tries=tries)
    return json.loads(txt)


# ══════════════════════════════════════════════════════════════════════
# 转债列表（东方财富）
# ══════════════════════════════════════════════════════════════════════
def fetch_list(refresh=True):
    path = os.path.join(CACHE, "cb_list.json")
    if not refresh:
        cached = _read(path)
        if cached:
            return cached
    rows, page, pages = [], 1, 1
    while page <= pages:
        j = _json(EM_LIST_URL, {
            "reportName": "RPT_BOND_CB_LIST", "columns": "ALL",
            "pageNumber": page, "pageSize": 500,
            "sortColumns": "PUBLIC_START_DATE", "sortTypes": -1,
        }, timeout=25)
        res = j.get("result")
        if not res or not res.get("data"):
            raise RuntimeError(f"RPT_BOND_CB_LIST 返回空（page {page}）")
        rows += res["data"]
        pages = int(res.get("pages") or 1)
        page += 1
    _write(path, rows)
    return rows


def candidate_universe(rows, cap=None):
    """回测候选池：沪深交易所转债（剔除北交所 .NQ、2019 前已退市、cap 之后才上市的）。"""
    cap = cap or cn_today().isoformat()
    out = []
    for r in rows:
        code = r.get("SECURITY_CODE") or ""
        if not code or str(r.get("SECUCODE") or "").endswith(".NQ"):
            continue
        ld = str(r.get("LISTING_DATE") or "")[:10]
        if ld and ld > cap:
            continue
        dl = str(r.get("DELIST_DATE") or "")[:10]
        if dl and dl < "2019-01-01":
            continue
        out.append(r)
    out.sort(key=lambda r: r["SECURITY_CODE"])
    return out


def pick_exit(row):
    """从列表行提取最新一次退出事件（东财 SH/HS 两套字段取公告日/执行日较晚者）。

    返回 {"reason","notice","exec","ev"} 或 None。
    原因码（据 2019 年以来全量样本核对）：4=强赎、5=到期赎回（均为终止交易）；
    1/3/6=回售类、7=吸收合并等停牌承继（如 113681 镇洋转债 2026-12-04 起停牌、后续复牌，
    并非终止交易）；其余/未知按“其他”处理。
    """
    pairs = []
    for suf in ("SH", "HS"):
        n = str(row.get("NOTICE_DATE_" + suf) or "")[:10]
        es = str(row.get("EXECUTE_START_DATE" + suf) or "")[:10]
        rs = row.get("EXECUTE_REASON_" + suf)
        if n or es or rs is not None:
            pairs.append((max(n, es), es, n, str(rs) if rs is not None else "", suf))
    if not pairs:
        return None
    pairs.sort()
    ev, es, n, rs, _ = pairs[-1]
    return {"reason": rs, "notice": n, "exec": es, "ev": ev}


def _s(v):
    try:
        if v is None or v == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


# ══════════════════════════════════════════════════════════════════════
# 东财逐日估值（转股价值 / 溢价率 / 收盘）
# ══════════════════════════════════════════════════════════════════════
def _em_query(code, ps, sr, page=1):
    j = _json(EM_HIST_URL, {
        "type": "RPTA_WEB_KZZ_LS", "sty": "ALL", "token": EM_HIST_TOKEN,
        "st": "date", "sr": sr, "source": "WEB",
        "filter": f'(zcode="{code}")', "p": page, "ps": ps,
    }, timeout=25)
    res = j.get("result") or {}
    return res.get("data") or [], int(res.get("pages") or 0)


def _em_compact(data):
    out = {}
    for x in data:
        d = str(x.get("DATE") or "")[:10]
        if len(d) != 10 or d < DATA_START:
            continue
        out[d] = [d, _s(x.get("FCLOSE")), _s(x.get("SWAPVALUE")), _s(x.get("SWAPOR"))]
    return out


def _em_full(code):
    data, pages = _em_query(code, 5000, 1, 1)
    rows = _em_compact(data)
    for p in range(2, pages + 1):
        d2, _ = _em_query(code, 5000, 1, p)
        rows.update(_em_compact(d2))
    return rows


def cached_em(code):
    return _read(os.path.join(CACHE, f"em_{code}.json"), [])


def fetch_em(code, refresh=True):
    """返回 [[d, fclose, swapvalue, swapor], ...] 升序；增量拉取最新 60 行合并。"""
    path = os.path.join(CACHE, f"em_{code}.json")
    cached = _read(path, [])
    if not refresh and cached:
        return cached
    fresh_line = (cn_today() - timedelta(days=25)).isoformat()
    if not cached or cached[-1][0] < fresh_line:
        merged = _em_full(code)
    else:
        data, _ = _em_query(code, 60, -1, 1)
        new = _em_compact(data)
        if new and min(new) > cached[-1][0]:
            merged = _em_full(code)          # 缓存落后超过 60 行 → 全量重抓
        else:
            m = {r[0]: r for r in cached}
            m.update(new)
            merged = [m[k] for k in sorted(m)]
    if not merged and cached:
        return cached
    rows = [merged[k] for k in sorted(merged)]
    _write(path, rows)
    return rows


# ══════════════════════════════════════════════════════════════════════
# 腾讯日 K（真实交易日 + 收盘价；转债与指数）
# ══════════════════════════════════════════════════════════════════════
def _tx_query(symbol, count=640, end=None):
    param = f"{symbol},day,,{end or ''},{count},"
    url = TX_KLINE_URL + "?param=" + urllib.parse.quote(param, safe=",")
    j = _json(url, headers={"Referer": "https://gu.qq.com/"}, timeout=20)
    data = j.get("data")
    if not isinstance(data, dict):
        return []
    v = data.get(symbol)
    if not isinstance(v, dict):
        return []
    ks = v.get("day") or v.get("qfqday") or []
    out = []
    for x in ks:
        try:
            d, close = str(x[0])[:10], float(x[2])
        except (IndexError, TypeError, ValueError):
            continue
        if len(d) == 10 and d[:4].isdigit() and close > 0:
            out.append([d, close])
    return out


def _tx_full(symbol, min_date=DATA_START, max_loops=8):
    """自最新往前翻页，取到 min_date 为止（腾讯单次最多 640 根，count 上限约 2000）。"""
    got = {}
    end = None
    prev_min = None
    for _ in range(max_loops):
        bars = _tx_query(symbol, 640, end)
        if not bars:
            break
        for d, c in bars:
            if d >= DATA_START:
                got[d] = c
        mn = min(d for d, _ in bars)
        if mn <= min_date:
            break
        if prev_min is not None and mn >= prev_min:
            break
        prev_min = mn
        end = mn
    return [[d, got[d]] for d in sorted(got)]


def cached_tx(code):
    return _read(os.path.join(CACHE, f"tx_{code}.json"), [])


def fetch_tx(code, secucode, refresh=True):
    """返回 [[d, close], ...] 升序（仅真实成交日）。"""
    path = os.path.join(CACHE, f"tx_{code}.json")
    cached = _read(path, [])
    if not refresh and cached:
        return cached
    sym = ("sh" if str(secucode).upper().endswith(".SH") else "sz") + code
    fresh_line = (cn_today() - timedelta(days=25)).isoformat()
    if not cached or cached[-1][0] < fresh_line:
        rows = _tx_full(sym)
    else:
        bars = _tx_query(sym, 60, None)
        if not bars:
            return cached
        if min(d for d, _ in bars) > cached[-1][0]:
            rows = _tx_full(sym)             # 缓存落后超过 60 行（或中间缺口）→ 全量
        else:
            m = {r[0]: r[1] for r in cached}
            for d, c in bars:
                if d >= DATA_START:
                    m[d] = c
            rows = [[d, m[d]] for d in sorted(m)]
    if not rows and cached:
        return cached
    _write(path, rows)
    return rows


def _fetch_cs_index(code="000832"):
    """中证指数官网日线（补齐腾讯 000832 日K缺口：2023-11-02）。失败沿用缓存。

    与腾讯共同交易日逐日比对 0 差异；官网当日数据通常晚于收盘更新，所以以腾讯补当日。
    """
    path = os.path.join(CACHE, f"cs_idx_{code}.json")
    cached = _read(path, [])
    try:
        j = _json(CS_INDEX_URL, {
            "indexCode": code,
            "startDate": DATA_START.replace("-", ""),
            "endDate": cn_today().strftime("%Y%m%d"),
        }, headers={"Referer": "https://www.csindex.com.cn/"}, timeout=25, tries=2)
        m = {}
        for x in (j.get("data") or []):
            td = str(x.get("tradeDate") or "")
            if len(td) != 8 or not td.isdigit():
                continue
            d = f"{td[:4]}-{td[4:6]}-{td[6:]}"
            try:
                dd = date(int(td[:4]), int(td[4:6]), int(td[6:]))
                c = float(x.get("close"))
            except (TypeError, ValueError):
                continue
            if d >= DATA_START and is_trading_day(dd) and c > 0:
                m[d] = c
        rows = [[d, m[d]] for d in sorted(m)]
        if rows and len(rows) >= len(cached):
            _write(path, rows)
            return rows
        return cached or rows
    except Exception as e:  # noqa: BLE001
        print(f"[cb_data] 中证指数官网接口失败（沿用缓存）：{type(e).__name__}: {e}")
        return cached


def cached_index(code="000832"):
    """合并腾讯（当日最新）+ 中证官网（补腾讯缺口）后的指数日线，升序 [[d, close], ...]。"""
    m = {r[0]: r[1] for r in _read(os.path.join(CACHE, f"tx_idx_{code}.json"), [])}
    for r in _read(os.path.join(CACHE, f"cs_idx_{code}.json"), []):
        m.setdefault(r[0], r[1])
    return [[d, m[d]] for d in sorted(m)]


def fetch_index(code="000832", refresh=True, full=False):
    """指数日线（000832 中证转债）：腾讯增量 + 中证官网补缺。返回合并后升序 [[d, close], ...]。"""
    sym = IDX_SYMS.get(code)
    if not sym:
        return cached_index(code)
    path = os.path.join(CACHE, f"tx_idx_{code}.json")
    cached = _read(path, [])
    rows = cached
    if refresh or not cached:
        fresh_line = (cn_today() - timedelta(days=10)).isoformat()
        if full or not cached or cached[-1][0] < fresh_line:
            new_rows = _tx_full(sym)
        else:
            bars = _tx_query(sym, 30, None)
            if bars:
                m = {r[0]: r[1] for r in cached}
                for d, c in bars:
                    if d >= DATA_START:
                        m[d] = c
                new_rows = [[d, m[d]] for d in sorted(m)]
            else:
                new_rows = cached
        if new_rows and len(new_rows) >= len(cached):
            _write(path, new_rows)
            rows = new_rows
    _fetch_cs_index(code)
    return cached_index(code)


# ══════════════════════════════════════════════════════════════════════
# 交易日历（深交所，含当月与次月未来交易日）
# ══════════════════════════════════════════════════════════════════════
def fetch_calendar(month, refresh=True):
    """month = 'YYYY-MM'；返回该月交易日列表（升序）。失败返回缓存。"""
    path = os.path.join(CACHE, f"cal_{month}.json")
    cached = _read(path, None)
    cur_month = cn_today().strftime("%Y-%m")
    if cached is not None and (not refresh or month < cur_month):
        return cached
    try:
        j = _json(SZSE_CAL_URL, {"month": month, "random": f"{time.time():.6f}"},
                  headers={"Referer": "https://www.szse.cn/"}, timeout=15, tries=2)
        days = [str(x.get("jyrq")) for x in (j.get("data") or []) if str(x.get("jybz")) == "1"]
        if not days:
            raise RuntimeError("空日历")
        _write(path, days)
        return days
    except Exception:  # noqa: BLE001
        return cached or []


def _cal_months():
    """当前月与次月（YYYY-MM）。"""
    d = cn_today()
    nxt = (d.replace(day=28) + timedelta(days=5)).replace(day=1)
    return [d.strftime("%Y-%m"), nxt.strftime("%Y-%m")]


def fetch_calendars(refresh=True):
    """当前月 + 次月交易日（升序去重）。深交所接口失败且无缓存时，用休市日表兜底推算。"""
    days = set()
    for m in _cal_months():
        got = fetch_calendar(m, refresh=refresh)
        if got:
            days.update(got)
        else:
            days.update(_month_days_static(m))
    return sorted(days)


def cached_calendars():
    """离线：当前月 + 次月交易日（缓存；缓存缺失则用休市日表兜底）。"""
    days = set()
    for m in _cal_months():
        got = _read(os.path.join(CACHE, f"cal_{m}.json"), [])
        days.update(got if got else _month_days_static(m))
    return sorted(days)


# ══════════════════════════════════════════════════════════════════════
# 并发刷新（每日例行）
# ══════════════════════════════════════════════════════════════════════
def refresh_all(rows, refresh=True, workers=12, log=print):
    """增量刷新全部候选转债的估值 + 日 K、指数日 K、交易日历。

    跳过早已结束（退市/到期/停止交易日在 10 天前）且有缓存的转债（其历史不再变化）；
    其余（存续 + 近 10 天刚结束 + 新券）全部刷新。返回统计 dict；有 HTTP 失败会抛错（由上层重试）。
    """
    today = cn_today().isoformat()
    cut_recent = (cn_today() - timedelta(days=10)).isoformat()
    cand = candidate_universe(rows)
    tasks = []
    n_skip = 0
    for z in cand:
        code, sec = z["SECURITY_CODE"], z.get("SECUCODE") or ""
        end_dates = [str(z.get(k) or "")[:10] for k in ("DELIST_DATE", "CEASE_DATE", "EXPIRE_DATE")]
        ended_long = any(d and d < cut_recent for d in end_dates)
        ei = pick_exit(z) or {}
        ev = str(ei.get("ev") or "")
        # 强赎/到期执行日已过 10 天（东财未填退市日的券，如已强赎结束的转债）→ 历史不再变化
        event_long = str(ei.get("reason") or "") in ("4", "5") and bool(ev) and ev < cut_recent
        has_em = os.path.exists(os.path.join(CACHE, f"em_{code}.json"))
        has_tx = os.path.exists(os.path.join(CACHE, f"tx_{code}.json"))
        if refresh and (ended_long or event_long) and has_em and has_tx:
            n_skip += 1
            continue
        tasks.append(("em", code, sec))
        tasks.append(("tx", code, sec))

    if not refresh:
        return {"bonds": len(cand), "requests": 0, "skipped": len(cand), "errors": []}

    errors = []

    def run(kind, code, sec):
        if kind == "em":
            fetch_em(code, refresh=True)
        else:
            fetch_tx(code, sec, refresh=True)
        return kind, code

    t0 = time.time()
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(run, k, c, s): (k, c) for k, c, s in tasks}
        for f in as_completed(futs):
            k, c = futs[f]
            try:
                f.result()
            except Exception as e:  # noqa: BLE001
                errors.append((k, c, f"{type(e).__name__}: {e}"))
            done += 1
            if done % 200 == 0:
                log(f"  [cb_data] 刷新 {done}/{len(tasks)}（{time.time() - t0:.0f}s）")
    if errors:
        # 失败项再顺序重试一轮
        retry_fail = []
        for k, c, msg in errors:
            sec = next((z.get("SECUCODE") or "" for z in cand if z["SECURITY_CODE"] == c), "")
            try:
                run(k, c, sec)
            except Exception as e:  # noqa: BLE001
                retry_fail.append((k, c, f"{type(e).__name__}: {e}"))
        errors = retry_fail

    # 指数与交易日历
    for code in IDX_SYMS:
        try:
            fetch_index(code, refresh=True)
        except Exception as e:  # noqa: BLE001
            errors.append(("index", code, f"{type(e).__name__}: {e}"))
    try:
        fetch_calendars(refresh=True)
    except Exception as e:  # noqa: BLE001
        errors.append(("calendar", "-", f"{type(e).__name__}: {e}"))

    stats = {"bonds": len(cand), "requests": len(tasks), "skipped": n_skip,
             "errors": errors, "seconds": round(time.time() - t0, 1)}
    if errors:
        raise RuntimeError(f"数据刷新有 {len(errors)} 项失败（已重试）：{errors[:5]}")
    log(f"[cb_data] 刷新完成：候选 {len(cand)} 只，请求 {len(tasks)} 个（跳过已结束 {n_skip} 只），"
        f"用时 {stats['seconds']:.0f}s")
    return stats


if __name__ == "__main__":
    rows = fetch_list(refresh=True)
    print("list rows:", len(rows), "asof", cn_today())
    print(refresh_all(rows))
    print("index:", len(cached_index("000832")), cached_index("000832")[-1])
    print("cal:", cached_calendars()[-5:])
