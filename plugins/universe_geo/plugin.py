"""宇宙模拟器-地理（集成插件）

内置开源的「Relativity Sandbox」静态站点（site/ 目录），点击菜单直接在
应用窗口里打开：无地址栏、默认最大化，离线可用，不再跳转外部浏览器。

- 站点：https://relativity-sandbox.pages.dev/
- 源代码：https://github.com/lu-yuhan20140623/relativity-sandbox/
"""

from pathlib import Path

import html_view

SITE_URL = "https://relativity-sandbox.pages.dev/"
SOURCE_URL = "https://github.com/lu-yuhan20140623/relativity-sandbox/"

PLUGIN = {
    "id": "universe_geo",
    "name": "宇宙模拟器-地理",
    "version": "1.1.0",
    "api_version": 1,
    "description": "内置宇宙模拟器，在应用窗口里直接演示（离线可用）",
    "author": "710",
    "requires": [],
    "priority": 40,
    "category": "课堂",
    "tags": ["地理", "物理", "宇宙", "模拟器", "课堂演示"],
    "homepage": "https://relativity-sandbox.pages.dev/",
    "open_source": "https://github.com/lu-yuhan20140623/relativity-sandbox/",
}


def register(ctx):
    ctx.ui.add_main_menu("🌌  宇宙模拟器-地理", open_window, order=40)


def open_window():
    site = Path(__file__).resolve().parent / "site"
    if html_view.open_path(site):
        return None
    # 站点文件缺失时退回在线版本，仍然打开应用窗口
    return html_view.open_url(SITE_URL)
