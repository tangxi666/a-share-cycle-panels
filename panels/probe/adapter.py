# -*- coding: utf-8 -*-
"""临时探针面板：只为验证云端（GitHub Actions 网络）能否取到
同花顺 830000 / 东财 2.830000 平均股价。验证完即删。"""
import json
import time
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36")


def _probe(url, ref=None, timeout=15):
    t0 = time.time()
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        **({"Referer": ref} if ref else {}),
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            b = r.read()
            return {"status": r.status, "ms": round((time.time()-t0)*1000),
                    "len": len(b), "head": b[:160].decode("utf-8", "ignore")}
    except Exception as e:
        return {"err": f"{type(e).__name__}: {str(e)[:140]}",
                "ms": round((time.time()-t0)*1000)}


def make_snapshot():
    res = {}
    tests = {
        "ths_zs_1A0001_month": ("https://d.10jqka.com.cn/v6/line/zs_1A0001/21/last.js",
                                "http://stockpage.10jqka.com.cn/"),
        "ths_48_830000_month": ("https://d.10jqka.com.cn/v6/line/48_830000/21/last.js",
                                "http://stockpage.10jqka.com.cn/"),
        "ths_zs_830000_month": ("https://d.10jqka.com.cn/v6/line/zs_830000/21/last.js",
                                "http://stockpage.10jqka.com.cn/"),
        "ths_raw_830000_month": ("https://d.10jqka.com.cn/v6/line/830000/21/last.js",
                                 "http://stockpage.10jqka.com.cn/"),
        "em_2_830000_month": ("https://push2his.eastmoney.com/api/qt/stock/kline/get"
                              "?secid=2.830000&fields1=f1,f2,f3,f4,f5"
                              "&fields2=f51,f52,f53,f54,f55,f56,f57"
                              "&klt=103&fqt=0&beg=0&end=20500101&lmt=6000",
                              "https://quote.eastmoney.com/"),
        "em_2_830000_day": ("https://push2his.eastmoney.com/api/qt/stock/kline/get"
                            "?secid=2.830000&fields1=f1,f2,f3,f4,f5"
                            "&fields2=f51,f52,f53,f54,f55,f56,f57"
                            "&klt=101&fqt=0&beg=0&end=20500101&lmt=5",
                            "https://quote.eastmoney.com/"),
    }
    for k, (u, ref) in tests.items():
        res[k] = _probe(u, ref)

    # 对东财月 K 解析出条数/区间/最新值
    em = res.get("em_2_830000_month", {})
    if em.get("status") == 200:
        try:
            # 重新抓一遍做完整解析
            req = urllib.request.Request(tests["em_2_830000_month"][0], headers={
                "User-Agent": UA, "Referer": "https://quote.eastmoney.com/"})
            with urllib.request.urlopen(req, timeout=20) as r:
                j = json.loads(r.read())
            d = j.get("data") or {}
            kl = d.get("klines") or []
            res["em_parse"] = {
                "code": d.get("code"), "name": d.get("name"), "n": len(kl),
                "first": kl[0] if kl else None, "last": kl[-1] if kl else None,
                "last2": kl[-2] if len(kl) > 1 else None,
            }
        except Exception as e:
            res["em_parse"] = {"err": f"{type(e).__name__}: {str(e)[:140]}"}

    print("PROBE_RESULT " + json.dumps(res, ensure_ascii=False), flush=True)
    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "index": {"id": "probe", "name": "probe"},
        "verdict": {"tier": "probe"},
        "probe": res,
    }
