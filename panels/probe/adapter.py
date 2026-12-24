# -*- coding: utf-8 -*-
"""临时探针面板 v2：验证云端能否拿到 平均股价(同花顺830000/东财) 的月K。验证完即删。"""
import json
import time
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36")

EM_K = ("https://{host}/api/qt/stock/kline/get?secid={sid}"
        "&fields1=f1,f2,f3,f4,f5&fields2=f51,f52,f53,f54,f55,f56,f57"
        "&klt={klt}&fqt=0&beg=0&end=20500101&lmt=3000")


def _probe(url, ref=None, timeout=12, want_body=False):
    t0 = time.time()
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, **({"Referer": ref} if ref else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            b = r.read()
            out = {"status": r.status, "ms": round((time.time()-t0)*1000), "len": len(b),
                   "head": b[:120].decode("utf-8", "ignore")}
            if want_body:
                out["b64len"] = len(b)
                out["body"] = b[:4000].decode("utf-8", "ignore")
            return out
    except Exception as e:
        return {"err": f"{type(e).__name__}: {str(e)[:120]}",
                "ms": round((time.time()-t0)*1000)}


def _summ_em(res):
    """从探针返回的 head 判读东财 kline 是否有 data"""
    h = res.get("head") or ""
    if '"data":null' in h:
        return "data=null"
    if '"klines"' in h:
        return "has klines"
    return h[:100]


def make_snapshot():
    R = {}
    em_ref = "https://quote.eastmoney.com/"

    # --- 东财：平均股价 2.830000 及 800005 候选 ---
    for nm, host, sid in [
        ("em_push2his_2_830000_m", "push2his.eastmoney.com", "2.830000"),
        ("em_push2_2_830000_m", "push2.eastmoney.com", "2.830000"),
        ("em_push2_2_830000_d", "push2.eastmoney.com", "2.830000"),
        ("em_push2_1_800005_m", "push2.eastmoney.com", "1.800005"),
        ("em_push2_0_800005_m", "push2.eastmoney.com", "0.800005"),
        ("em_push2_90_800005_m", "push2.eastmoney.com", "90.800005"),
        ("em_push2_100_800005_m", "push2.eastmoney.com", "100.800005"),
        ("em_push2_2_800005_m", "push2.eastmoney.com", "2.800005"),
    ]:
        klt = 101 if nm.endswith("_d") else 103
        r = _probe(EM_K.format(host=host, sid=sid, klt=klt), em_ref)
        r["_summ"] = _summ_em(r)
        R[nm] = r
        time.sleep(0.6)

    # 东财快照/分时，确认 2.830000 是否真实存在
    R["em_push2_snap_2_830000"] = _probe(
        "https://push2.eastmoney.com/api/qt/stock/get?secid=2.830000&fields=f57,f58,f43,f60,f170",
        em_ref)
    time.sleep(0.6)
    R["em_push2_trends_2_830000"] = _probe(
        "https://push2.eastmoney.com/api/qt/stock/trends2/get?secid=2.830000"
        "&fields1=f1,f2,f3&fields2=f51,f53&ndays=1", em_ref)
    time.sleep(0.6)

    # --- 同花顺：880003 / 830000 ---
    ths_ref = "http://stockpage.10jqka.com.cn/"
    for nm, path in [
        ("ths_zs_880003_m", "zs_880003"),
        ("ths_48_880003_m", "48_880003"),
        ("ths_48_830000_d", "48_830000"),
    ]:
        kind = "21" if nm.endswith("_m") else "01"
        code = path.split("_", 1)[1]
        pre = path.split("_", 1)[0]
        u = f"https://d.10jqka.com.cn/v6/line/{pre}_{code}/{kind}/last.js"
        R[nm] = _probe(u, ths_ref)
        time.sleep(1.2)

    # --- 腾讯 / 新浪：880003 候选 ---
    for nm, u in [
        ("qq_880003_m", "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh880003,month,,,320,qfq"),
        ("qq_000001_m_ctrl", "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000001,month,,,5,qfq"),
        ("sina_880003_d", "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?symbol=sh880003&scale=240&ma=no&datalen=5"),
    ]:
        R[nm] = _probe(u, "https://finance.sina.com.cn/")
        time.sleep(0.6)

    print("PROBE2_RESULT " + json.dumps(R, ensure_ascii=False), flush=True)
    return {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "index": {"id": "probe", "name": "probe2"},
            "verdict": {"tier": "probe"}, "probe": R}
