#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
快照导出器（多面板）

遍历 panels/<id>/（含 adapter.py 的目录）：
  1) 调 panels/<id>/adapter.py 的 make_snapshot() 得到该面板的统一快照 JSON
  2) 写 web/data/<id>.json
  3) 把快照内联进 panels/<id>/template.html 的 <!--SNAPSHOT_DATA--> 占位符 → web/<id>.html

为什么内联：EdgeOne Pages 默认域名的预览是 eo_token cookie 校验，子资源请求（fetch JSON）
会被拦（表现为「快照加载失败」）；自包含页面只发一次文档请求即可显示全部内容，彻底绕开。

新增一个面板：
  mkdir panels/<id>/  →  放 <panel>.py（原版计算脚本）+ adapter.py + template.html
  无需改本文件（按目录自动发现）。
"""

import importlib.util
import json
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
PANELS_DIR = os.path.join(HERE, "panels")
WEB_DIR = os.path.join(HERE, "web")
DATA_DIR = os.path.join(WEB_DIR, "data")
MARKER = "<!--SNAPSHOT_DATA-->"

# 导出顺序（未列出的按字母序排在后面）
PANEL_ORDER = ["cyb", "hs300", "chem", "nonferrous", "semi", "paper", "baijiu", "shipping", "aluminum", "dividend", "macro"]


def _load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod          # 保证模块级 import 能拿到同一对象
    spec.loader.exec_module(mod)
    return mod


def _render_page(tpl_path, snap):
    """把快照 JSON 注入模板 → 返回自包含 HTML 文本。"""
    with open(tpl_path, "r", encoding="utf-8") as fh:
        html = fh.read()
    if MARKER not in html:
        raise RuntimeError(f"{tpl_path} 缺少 {MARKER} 占位符")
    payload = json.dumps(snap, ensure_ascii=False, separators=(",", ":"))
    # 防数据里的 </script>（或 <!--）提前截断内联脚本块
    payload = payload.replace("</", "<\\/").replace("<!--", "<\\!--")
    data_script = f"<script>window.INLINE_SNAPSHOT={payload};</script>"
    return html.replace(MARKER, data_script)


def export_one(pid):
    pdir = os.path.join(PANELS_DIR, pid)
    adapter = _load_module(os.path.join(pdir, "adapter.py"), f"adapter_{pid}")
    snap = adapter.make_snapshot()
    if not snap:
        print(f"!! [{pid}] 数据不足，跳过（按失败处理）")
        return False

    os.makedirs(DATA_DIR, exist_ok=True)
    jpath = os.path.join(DATA_DIR, pid + ".json")
    with open(jpath, "w", encoding="utf-8") as fh:
        json.dump(snap, fh, ensure_ascii=False, separators=(",", ":"))

    html = _render_page(os.path.join(pdir, "template.html"), snap)
    hpath = os.path.join(WEB_DIR, pid + ".html")
    with open(hpath, "w", encoding="utf-8") as fh:
        fh.write(html)

    name = snap.get("index", {}).get("name", pid)
    tier = snap.get("verdict", {}).get("tier", "?")
    print(f"[{pid}] {name}: JSON {os.path.getsize(jpath)/1024:.1f}KB · "
          f"HTML {os.path.getsize(hpath)/1024:.1f}KB · tier={tier}")
    return True


def discover():
    ids = []
    if os.path.isdir(PANELS_DIR):
        for d in os.listdir(PANELS_DIR):
            if os.path.isfile(os.path.join(PANELS_DIR, d, "adapter.py")):
                ids.append(d)
    ids.sort(key=lambda x: (PANEL_ORDER.index(x) if x in PANEL_ORDER
                            else len(PANEL_ORDER), x))
    return ids


def export():
    ids = discover()
    if not ids:
        print("!! panels/ 下没有找到任何面板（缺 adapter.py）")
        sys.exit(1)
    ok = True
    for pid in ids:
        try:
            if not export_one(pid):
                ok = False
        except Exception as e:
            print(f"!! [{pid}] 导出失败: {type(e).__name__}: {e}")
            ok = False
    if not ok:
        print("!! 有面板导出失败，退出码 1（Actions 会标红，不提交半成品）")
        sys.exit(1)
    print(f"全部面板导出完成（{len(ids)} 个：{', '.join(ids)}）")


if __name__ == "__main__":
    export()
