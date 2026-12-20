#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
快照导出器：cyb_panel.build() → web/data/cyb.json + web/index.html（数据内联版）

设计要点
  ① 不改动 cyb_panel.py 一行 —— 面板脚本随时可以替换成你本机的最新版。
  ② 零第三方依赖：导出路径不触发 matplotlib，Actions 上连 pip install 都省了。
  ③ 前端友好：所有月度序列都对齐到统一的 months 数组（缺月为 null），
     红利比的 15% / 30% 滚动阈值线由服务端算好直接下发，
     小程序 / H5 端零计算逻辑，纯展示。
  ④ NaN 防护：任何非有限浮点数一律转 null，保证输出是合法 JSON。
  ⑤ **自包含 index.html**：把快照 JSON 以 <script> 块形式直接注入到
     web/template.html 的 <!--SNAPSHOT_DATA--> 占位符处，生成 web/index.html。
     这是 EdgeOne Pages 默认域名预览（eo_tok 校验）下唯一能正常显示的方式——
     因为该模式下所有子资源请求（包括 fetch data/cyb.json）都可能被 401 拦截，
     唯一不被拦的是 index.html 本身（用户点击预览链接直接访问的那个页面）。
     自定义域名 / GitHub Pages / 本地场景下 fetch 也照常可用，两者互为冗余。

用法
  python export_snapshot.py            # 生成 web/data/cyb.json + web/index.html
"""

import json
import math
import os
import sys
from datetime import datetime

import cyb_panel as P

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "web", "data", "cyb.json")
TEMPLATE = os.path.join(HERE, "web", "template.html")
INDEX_OUT = os.path.join(HERE, "web", "index.html")
SNAPSHOT_MARKER = "<!--SNAPSHOT_DATA-->"


def _fin(v):
    """float 非有限值（NaN/Inf）→ None，其余原样返回。"""
    if v is None:
        return None
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def series_to_arr(vals, ms):
    """{月份: 值} → 按 ms 顺序对齐的数组（缺月为 None）。"""
    if not vals:
        return [None] * len(ms)
    return [_fin(vals.get(m)) for m in ms]


def render_index(snap):
    """把快照 JSON 注入 template.html → 生成自包含的 index.html。"""
    with open(TEMPLATE, "r", encoding="utf-8") as fh:
        html = fh.read()
    if SNAPSHOT_MARKER not in html:
        raise RuntimeError(f"template.html 缺少 {SNAPSHOT_MARKER} 占位符")
    payload = json.dumps(snap, ensure_ascii=False, separators=(",", ":"))
    # 防止数据里的 "</script>"（或 "<!--"）提前截断/干扰内联脚本块
    payload = payload.replace("</", "<\\/").replace("<!--", "<\\!--")
    data_script = f"<script>window.INLINE_SNAPSHOT={payload};</script>"
    html = html.replace(SNAPSHOT_MARKER, data_script)
    with open(INDEX_OUT, "w", encoding="utf-8") as fh:
        fh.write(html)
    kb = os.path.getsize(INDEX_OUT) / 1024
    print(f"自包含页面已写入 {INDEX_OUT}（{kb:.1f} KB，含内联快照）")


def export():
    D = P.build()
    if not D:
        print("!! 数据不足，导出中止（exit 1，Actions 会显示失败）")
        sys.exit(1)

    ms = D["ms"]
    cur, vd = D["cur"], D["verdict"]

    # 红利比 15% / 30% 滚动阈值线：逐月算好，前端只画不算
    ratio_full = D.get("ratio_full") or {}
    ratio_win = D.get("ratio") or {}
    q15 = {m: P.q_roll(ratio_full, m, 0.15, 120) for m in sorted(ratio_win)}
    q30 = {m: P.q_roll(ratio_full, m, 0.30, 120) for m in sorted(ratio_win)}

    macd = D.get("macd") or {}

    snap = {
        "schema": 1,
        "index": {"id": "cyb", "name": "创业板指", "code": "399006"},
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "months": ms,
        "series": {
            "close": series_to_arr(D.get("close"), ms),
            "pb": series_to_arr(D.get("pb"), ms),
            "star_pb": series_to_arr(D.get("star"), ms),
            "conc": series_to_arr(D.get("conc"), ms),
            "gap": series_to_arr(D.get("gap"), ms),
            "ma_dev": series_to_arr(D.get("ma_dev_series"), ms),
            "ratio": series_to_arr(ratio_win, ms),
            "ratio_q15": series_to_arr(q15, ms),
            "ratio_q30": series_to_arr(q30, ms),
            "macd_dif": series_to_arr({m: macd[m][0] for m in macd}, ms),
            "macd_dea": series_to_arr({m: macd[m][1] for m in macd}, ms),
            "macd_bar": series_to_arr({m: macd[m][2] for m in macd}, ms),
        },
        "marks": {
            "macd_gold": D.get("macd_gold", []),
            "macd_dead": D.get("macd_dead", []),
        },
        "cur": {k: _fin(v) for k, v in cur.items()},
        "verdict": vd,
    }

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(snap, fh, ensure_ascii=False, separators=(",", ":"))

    kb = os.path.getsize(OUT) / 1024
    print(f"快照已写入 {OUT}（{kb:.1f} KB，{len(ms)} 个月，"
          f"tier={vd.get('tier')}）")

    # 生成自包含 index.html（内联快照，不依赖任何子资源请求）
    render_index(snap)

    return snap


if __name__ == "__main__":
    export()
