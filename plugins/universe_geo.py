"""宇宙模拟器-地理（集成插件）

把开源地理 / 物理模拟站点「Relativity Sandbox」接进课程表：
点击菜单即可打开宇宙模拟器，适合地理、物理课堂演示。

- 站点：https://relativity-sandbox.pages.dev/
- 源代码：https://github.com/lu-yuhan20140623/relativity-sandbox/
"""

import tkinter as tk
import webbrowser
from tkinter import messagebox

import ui as theme

SITE_URL = "https://relativity-sandbox.pages.dev/"
SOURCE_URL = "https://github.com/lu-yuhan20140623/relativity-sandbox/"

PLUGIN = {
    "id": "universe_geo",
    "name": "宇宙模拟器-地理",
    "version": "1.0.0",
    "api_version": 1,
    "description": "一键打开宇宙模拟器，用于地理与物理课堂演示（含开源地址）",
    "author": "710",
    "requires": [],
    "priority": 40,
    "category": "课堂",
    "tags": ["地理", "物理", "宇宙", "模拟器", "课堂演示"],
    "homepage": "https://relativity-sandbox.pages.dev/",
    "open_source": "https://github.com/lu-yuhan20140623/relativity-sandbox/",
}

FONT = "Microsoft YaHei UI"
_WINDOW = None


def register(ctx):
    ctx.ui.add_main_menu("🌌  宇宙模拟器-地理", open_window, order=40)


def open_window():
    global _WINDOW
    root = tk._default_root
    if _WINDOW is not None and _WINDOW.winfo_exists():
        _WINDOW.lift()
        return _WINDOW
    if root is None:
        webbrowser.open(SITE_URL)
        return None

    win = tk.Toplevel(root)
    _WINDOW = win
    win.title("宇宙模拟器-地理 · 课程表")
    win.configure(bg=theme.BG_MAIN)
    win.geometry("560x360")
    win.resizable(False, False)

    tk.Label(win, text="🌌  宇宙模拟器-地理", font=(FONT, 17, "bold"),
             bg=theme.BG_MAIN, fg=theme.FG_ACCENT).pack(pady=(20, 6))
    tk.Label(win, text="在线运行的开源宇宙 / 相对论模拟器，适合地理、物理课堂演示。\n"
                       "点击下方按钮将在浏览器中打开，不影响当前课程表。",
             font=(FONT, 10), bg=theme.BG_MAIN, fg=theme.FG_DIM,
             justify=tk.CENTER).pack(padx=24)
    tk.Label(win, text=SITE_URL, font=(FONT, 9, "underline"),
             bg=theme.BG_MAIN, fg=theme.FG_ACCENT, cursor="hand2").pack(pady=(10, 2))
    tk.Label(win, text=f"源代码：{SOURCE_URL}", font=(FONT, 9, "underline"),
             bg=theme.BG_MAIN, fg=theme.FG_ACCENT,
             cursor="hand2").pack()

    for widget in win.winfo_children()[2:4]:
        url = SITE_URL if widget.cget("text") == SITE_URL else SOURCE_URL
        widget.bind("<Button-1>", lambda e, u=url: _open(u))

    actions = tk.Frame(win, bg=theme.BG_MAIN)
    actions.pack(pady=20)
    tk.Button(actions, text="打开宇宙模拟器", command=lambda: _open(SITE_URL),
              font=(FONT, 11), bg=theme.FG_ACCENT, fg="#101018", relief=tk.FLAT,
              padx=18, pady=6, cursor="hand2").pack(side=tk.LEFT, padx=6)
    tk.Button(actions, text="查看源代码", command=lambda: _open(SOURCE_URL),
              font=(FONT, 10), bg=theme.BG_CELL, fg=theme.FG_TEXT, relief=tk.FLAT,
              padx=14, pady=6, cursor="hand2").pack(side=tk.LEFT, padx=6)
    tk.Button(actions, text="关闭", command=win.destroy, font=(FONT, 10),
              bg=theme.BG_CELL, fg=theme.FG_TEXT, relief=tk.FLAT,
              padx=14, pady=6, cursor="hand2").pack(side=tk.LEFT, padx=6)
    win.bind("<Escape>", lambda e: win.destroy())
    return win


def _open(url: str):
    try:
        webbrowser.open(url)
    except Exception as exc:
        messagebox.showerror("宇宙模拟器-地理", f"打开失败：{exc}")
