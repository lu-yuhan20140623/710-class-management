"""插件中心：独立页面式插件管理（参考 Windows 10 开始菜单）。

为什么单独成页：插件装到几十个后，主界面下拉菜单会变成一条又长又难找的列表。
这里改为「搜索 + 分类磁贴」：输入关键字即时过滤，点击磁贴直接打开或启停，
后台能力型插件也在这里统一管理，不再和功能入口混在同一个菜单里。

对外入口：open_center(parent, host) —— 同一时间只保留一个窗口。
"""

from __future__ import annotations

import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

import ui

FONT = "Microsoft YaHei UI"
TILE_MIN_W = 286          # 单个磁贴最小宽度（96 DPI 基准）
FILTERS = [
    ("all", "全部"),
    ("openable", "可打开"),
    ("background", "后台能力"),
    ("disabled", "已禁用"),
]


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent.resolve()
    return Path(__file__).parent.resolve()


def open_center(parent, host=None) -> tk.Toplevel:
    """打开插件中心（已打开则直接置前）。"""
    root = parent.winfo_toplevel() if hasattr(parent, "winfo_toplevel") else parent
    win = getattr(root, "_plugin_center", None)
    if win is not None:
        try:
            if win.winfo_exists():
                win.deiconify()
                win.lift()
                win.focus_force()
                center = getattr(win, "_center", None)
                if center is not None:
                    center.refresh()
                return win
        except tk.TclError:
            pass
    center = PluginCenter(root, host)
    center.win._center = center
    try:
        root._plugin_center = center.win
    except Exception:
        pass
    return center.win


class PluginCenter:
    def __init__(self, root, host=None):
        self.root = root
        self.host = host
        self.k = ui.dpi_scale(root)
        self.query = ""
        self.filter = "all"
        self._all: list[dict] = []
        self._entries: dict[str, list] = {}
        self._tiles: list[list[tk.Widget]] = []
        self._search_var = tk.StringVar()

        self.win = tk.Toplevel(root)
        self.win.title("插件中心 · 课程表")
        self.win.configure(bg=ui.BG_MAIN)
        ui.fit_geometry(self.win, 1080, 720, 860, 560)
        self.win.bind("<Escape>", self._on_escape)

        self._build_header()
        self._build_body()
        self.refresh()

    # ---------- 界面 ----------
    def _build_header(self):
        head = tk.Frame(self.win, bg=ui.BG_MAIN)
        head.pack(fill=tk.X, padx=22, pady=(18, 4))

        title_box = tk.Frame(head, bg=ui.BG_MAIN)
        title_box.pack(side=tk.LEFT)
        tk.Label(title_box, text="插件中心", font=(FONT, 20, "bold"),
                 bg=ui.BG_MAIN, fg=ui.FG_TEXT).pack(anchor="w")
        self.count_label = tk.Label(title_box, text="正在读取插件…", font=(FONT, 9),
                                    bg=ui.BG_MAIN, fg=ui.FG_DIM)
        self.count_label.pack(anchor="w", pady=(2, 0))

        search_box = tk.Frame(head, bg=ui.BG_PANEL, highlightbackground=ui.BORDER,
                              highlightthickness=1)
        search_box.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(28, 0), pady=6)
        tk.Label(search_box, text="🔍", font=(FONT, 11), bg=ui.BG_PANEL,
                 fg=ui.FG_DIM).pack(side=tk.LEFT, padx=(10, 2))
        entry = tk.Entry(search_box, textvariable=self._search_var, bd=0,
                         bg=ui.BG_PANEL, fg=ui.FG_TEXT, insertbackground=ui.FG_TEXT,
                         font=(FONT, 11))
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 10), ipady=6)
        entry.bind("<KeyRelease>", self._on_search)
        entry.bind("<Return>", lambda e: self._activate_first())
        self._search_entry = entry

        bar = tk.Frame(self.win, bg=ui.BG_MAIN)
        bar.pack(fill=tk.X, padx=22, pady=(8, 6))
        chips = tk.Frame(bar, bg=ui.BG_MAIN)
        chips.pack(side=tk.LEFT)
        self._chips = {}
        for key, label in FILTERS:
            chip = tk.Button(chips, text=label, font=(FONT, 9), padx=14, pady=5,
                             bg=ui.BG_CELL, fg=ui.FG_TEXT, activebackground=ui.BG_CELL_ALT,
                             activeforeground=ui.FG_TEXT, relief=tk.FLAT, bd=0,
                             cursor="hand2", command=lambda k=key: self._set_filter(k))
            chip.pack(side=tk.LEFT, padx=(0, 8))
            self._chips[key] = chip
        self._sync_chips()

        btn_row = tk.Frame(bar, bg=ui.BG_MAIN)
        btn_row.pack(side=tk.RIGHT)
        self._small_btn(btn_row, "刷新", self.refresh).pack(side=tk.RIGHT)
        self._small_btn(btn_row, "🛒 插件市场", self._open_market).pack(side=tk.RIGHT, padx=8)
        self._small_btn(btn_row, "◉ 显示悬浮球", self._show_ball).pack(side=tk.RIGHT)
        self._small_btn(btn_row, "打开插件目录", self._open_dir).pack(side=tk.RIGHT, padx=8)

    def _small_btn(self, parent, text, command):
        return tk.Button(parent, text=text, command=command, font=(FONT, 9),
                         bg=ui.BG_CELL, fg=ui.FG_TEXT, activebackground=ui.BG_CELL_ALT,
                         activeforeground=ui.FG_TEXT, relief=tk.FLAT, padx=12, pady=4,
                         cursor="hand2", bd=0)

    def _build_body(self):
        body = tk.Frame(self.win, bg=ui.BG_MAIN)
        body.pack(fill=tk.BOTH, expand=True, padx=22, pady=(0, 8))
        self.canvas = tk.Canvas(body, bg=ui.BG_MAIN, highlightthickness=0, bd=0)
        sb = tk.Scrollbar(body, orient="vertical", command=self.canvas.yview,
                          bg=ui.BG_CELL, troughcolor=ui.BG_MAIN, relief=tk.FLAT,
                          bd=0, highlightthickness=0)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.inner = tk.Frame(self.canvas, bg=ui.BG_MAIN)
        self._inner_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)
        # 关闭时解除全局滚轮绑定，避免影响主界面
        self.win.bind("<Destroy>", lambda e: self.canvas.unbind_all("<MouseWheel>")
                      if e.widget is self.win else None)

        self.status = tk.Label(self.win, text="", font=(FONT, 8), anchor="w",
                               bg=ui.BG_MAIN, fg=ui.FG_DIM)
        self.status.pack(fill=tk.X, padx=24, pady=(0, 10))

    # ---------- 事件 ----------
    def _on_inner_configure(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self._inner_id, width=event.width)
        # 列数随窗口宽度变化：重建磁贴布局（不重新读取数据）
        if getattr(self, "_last_width", 0) != event.width:
            self._last_width = event.width
            self._relayout()

    def _on_wheel(self, event):
        try:
            if self.win.winfo_exists():
                self.canvas.yview_scroll(int(-event.delta / 120), "units")
        except tk.TclError:
            pass

    def _on_search(self, _event=None):
        self.query = self._search_var.get().strip().lower()
        self._render()

    def _on_escape(self, _event=None):
        if self._search_var.get():
            self._search_var.set("")
            self.query = ""
            self._render()
            return
        self.win.destroy()

    def _set_filter(self, key):
        self.filter = key
        self._sync_chips()
        self._render()

    def _sync_chips(self):
        for key, chip in getattr(self, "_chips", {}).items():
            on = key == self.filter
            chip.config(bg=ui.BG_IN_CLASS if on else ui.BG_CELL,
                        fg=ui.FG_ON_PRIMARY if on else ui.FG_TEXT)

    # ---------- 数据与渲染 ----------
    def refresh(self):
        """重新读取插件列表（市场安装 / 启停后调用）。"""
        self._all = []
        self._entries = {}
        try:
            import plugin_api
            self._all = list(plugin_api.plugin_infos())
            for info in self._all:
                try:
                    self._entries[info["id"]] = list(plugin_api.plugin_entries(info["id"]))
                except Exception:
                    self._entries[info["id"]] = []
        except Exception as exc:
            print(f"[插件中心] 读取插件列表失败：{exc}")
        self._render()

    def _visible(self) -> list[dict]:
        rows = self._all
        if self.filter == "openable":
            rows = [i for i in rows if i["enabled"] and i["ok"] and i["has_entry"]]
        elif self.filter == "background":
            rows = [i for i in rows if i["enabled"] and i["ok"] and not i["has_entry"]]
        elif self.filter == "disabled":
            rows = [i for i in rows if not i["enabled"]]
        if self.query:
            rows = [i for i in rows
                    if self.query in str(i.get("name", "")).lower()
                    or self.query in str(i.get("description", "")).lower()
                    or self.query in str(i.get("id", "")).lower()]
        return rows

    def _render(self):
        for child in self.inner.winfo_children():
            child.destroy()
        self._tiles.clear()
        rows = self._visible()
        total = len(self._all)
        openable = sum(1 for i in self._all if i["enabled"] and i["ok"] and i["has_entry"])
        background = sum(1 for i in self._all if i["enabled"] and i["ok"] and not i["has_entry"])
        disabled = sum(1 for i in self._all if not i["enabled"])
        failed = sum(1 for i in self._all if i["enabled"] and not i["ok"])
        self.count_label.config(
            text=f"已安装 {total} 个 · 可打开 {openable} · 后台 {background} · "
                 f"已禁用 {disabled}" + (f" · 加载失败 {failed}" if failed else ""))

        if not rows:
            text = "没有匹配的插件" if self.query else "暂未安装任何插件"
            tk.Label(self.inner, text=text, font=(FONT, 11), bg=ui.BG_MAIN,
                     fg=ui.FG_DIM).pack(pady=60)
            self.status.config(text="")
            self._on_inner_configure()
            return

        groups = self._group_rows(rows)
        for title, items in groups:
            if not items:
                continue
            head = tk.Frame(self.inner, bg=ui.BG_MAIN)
            head.pack(fill=tk.X, pady=(14, 6))
            tk.Label(head, text=title, font=(FONT, 10, "bold"), bg=ui.BG_MAIN,
                     fg=ui.FG_DIM).pack(side=tk.LEFT)
            tk.Label(head, text=f"{len(items)} 个", font=(FONT, 8), bg=ui.BG_MAIN,
                     fg=ui.FG_DIM).pack(side=tk.LEFT, padx=8)
            grid = tk.Frame(self.inner, bg=ui.BG_MAIN)
            grid.pack(fill=tk.X)
            self._fill_grid(grid, items)

        hint = "点击磁贴打开插件；后台能力型插件点击可启停。"
        if self.query:
            hint = f"搜索「{self.query}」：{len(rows)} 个结果 · 回车打开第一项 · Esc 清空"
        self.status.config(text=hint)
        self._on_inner_configure()

    def _group_rows(self, rows):
        if self.query:
            return [("搜索结果", rows)]
        return [
            ("可打开", [i for i in rows if i["enabled"] and i["ok"] and i["has_entry"]]),
            ("后台能力（无独立界面）", [i for i in rows if i["enabled"] and i["ok"] and not i["has_entry"]]),
            ("已禁用", [i for i in rows if not i["enabled"]]),
            ("加载失败", [i for i in rows if i["enabled"] and not i["ok"]]),
        ]

    def _columns(self, width=None) -> int:
        width = width or self.canvas.winfo_width() or int(900 * self.k)
        return max(1, int(width / (TILE_MIN_W * self.k)))

    def _fill_grid(self, grid, items):
        cols = self._columns()
        for c in range(cols):
            grid.grid_columnconfigure(c, weight=1, uniform="tile")
        for idx, info in enumerate(items):
            tile = self._make_tile(grid, info, (grid.winfo_width() or self.canvas.winfo_width()) / cols)
            tile.grid(row=idx // cols, column=idx % cols, sticky="nsew",
                      padx=5, pady=5)

    def _relayout(self):
        """窗口宽度变化时只重排磁贴列数，避免重新读盘。"""
        rows = self._visible()
        for child in self.inner.winfo_children():
            child.destroy()
        self._tiles.clear()
        if not rows:
            self._on_inner_configure()
            return
        for title, items in self._group_rows(rows):
            if not items:
                continue
            head = tk.Frame(self.inner, bg=ui.BG_MAIN)
            head.pack(fill=tk.X, pady=(14, 6))
            tk.Label(head, text=title, font=(FONT, 10, "bold"), bg=ui.BG_MAIN,
                     fg=ui.FG_DIM).pack(side=tk.LEFT)
            tk.Label(head, text=f"{len(items)} 个", font=(FONT, 8), bg=ui.BG_MAIN,
                     fg=ui.FG_DIM).pack(side=tk.LEFT, padx=8)
            grid = tk.Frame(self.inner, bg=ui.BG_MAIN)
            grid.pack(fill=tk.X)
            self._fill_grid(grid, items)
        self._on_inner_configure()

    # ---------- 磁贴 ----------
    def _make_tile(self, parent, info: dict, col_width: float):
        wrap = max(int(160 * self.k), int(col_width - 44 * self.k))
        tile = tk.Frame(parent, bg=ui.BG_PANEL, highlightbackground=ui.BORDER,
                        highlightthickness=1, cursor="hand2")
        top = tk.Frame(tile, bg=ui.BG_PANEL)
        top.pack(fill=tk.X, padx=12, pady=(11, 0))
        initial = (info.get("name") or info.get("id") or "?")[:1].upper()
        icon = tk.Label(top, text=initial, font=(FONT, 13, "bold"),
                        bg=ui.BG_ACTIVE, fg=ui.FG_ACCENT, width=2, height=1)
        icon.pack(side=tk.LEFT)
        name = tk.Label(top, text=info.get("name") or info.get("id"),
                        font=(FONT, 11, "bold"), bg=ui.BG_PANEL, fg=ui.FG_TEXT,
                        anchor="w", justify="left")
        name.pack(side=tk.LEFT, padx=9, fill=tk.X, expand=True)
        ver = tk.Label(top, text=f"v{info.get('version', '')}", font=(FONT, 8),
                       bg=ui.BG_PANEL, fg=ui.FG_DIM)
        ver.pack(side=tk.RIGHT)

        desc = info.get("description") or "（无描述）"
        desc_lbl = tk.Label(tile, text=desc, font=(FONT, 9), bg=ui.BG_PANEL,
                            fg=ui.FG_DIM, anchor="w", justify="left",
                            wraplength=wrap)
        desc_lbl.pack(fill=tk.X, padx=12, pady=(6, 2))

        hint, color = self._hint_for(info)
        hint_lbl = tk.Label(tile, text=hint, font=(FONT, 8, "bold"), bg=ui.BG_PANEL,
                            fg=color, anchor="w")
        hint_lbl.pack(fill=tk.X, padx=12, pady=(0, 10))

        parts = [tile, top, icon, name, ver, desc_lbl, hint_lbl]
        for widget in parts:
            widget.bind("<Button-1>", lambda e, i=info: self._activate(i))
            widget.bind("<Enter>", lambda e, p=parts: self._hover(p, True))
            widget.bind("<Leave>", lambda e, p=parts: self._hover(p, False))
        self._tiles.append(parts)
        return tile

    def _hint_for(self, info: dict):
        if not info.get("enabled"):
            return "已禁用 · 点击启用", ui.FG_DIM
        if not info.get("ok"):
            return "加载失败 · 点击停用", ui.FG_DANGER
        count = len(self._entries.get(info.get("id"), []))
        if count > 1:
            return f"{count} 个功能 · 点击选择 ›", ui.FG_ACCENT
        if info.get("has_entry"):
            return "点击打开 ›", ui.FG_ACCENT
        return "后台能力 · 已启用（点击停用）", ui.FG_OK

    def _hover(self, parts, on: bool):
        color = ui.BG_ACTIVE if on else ui.BG_PANEL
        for widget in parts:
            try:
                widget.configure(bg=color)
            except tk.TclError:
                pass

    # ---------- 动作 ----------
    def _activate(self, info: dict):
        if not info.get("enabled"):
            self._set_enabled(info, True)
            return
        entries = self._entries.get(info.get("id"), [])
        if len(entries) > 1:
            self._open_entries_menu(entries)
            return
        if len(entries) == 1:
            self._run_entry(entries[0][1])
            return
        if info.get("ok") and info.get("has_entry"):
            try:
                import plugin_api
                if plugin_api.open_plugin_entry(info["id"]):
                    return
            except Exception as exc:
                print(f"[插件中心] 打开插件失败：{exc}")
            messagebox.showinfo("插件中心",
                                f"「{info.get('name')}」暂时打不开，可先停用后重试。",
                                parent=self.win)
            return
        self._set_enabled(info, False)

    def _run_entry(self, callback):
        try:
            callback()
        except Exception as exc:
            import traceback
            traceback.print_exc()
            messagebox.showerror("插件中心", f"插件功能出错：{exc}", parent=self.win)

    def _open_entries_menu(self, entries):
        menu = tk.Menu(self.win, tearoff=0, bg=ui.BG_PANEL, fg=ui.FG_TEXT,
                       activebackground=ui.BG_CELL_ALT, activeforeground=ui.FG_TEXT,
                       bd=0, font=(FONT, 10))
        for label, callback in entries:
            menu.add_command(label=label, command=lambda cb=callback: self._run_entry(cb))
        try:
            menu.tk_popup(*self.win.winfo_pointerxy())
        finally:
            menu.grab_release()

    def _set_enabled(self, info: dict, enabled: bool):
        try:
            import plugin_api
            plugin_api.set_plugin_enabled(info["id"], enabled)
        except Exception as exc:
            messagebox.showerror("插件中心", f"操作失败：{exc}", parent=self.win)
            return
        name = info.get("name") or info.get("id")
        print(f"[插件中心] 已{'启用' if enabled else '停用'}插件 {info['id']}")
        setter = getattr(self.host, "_set_status", None)
        if callable(setter):
            try:
                setter(f"插件「{name}」已{'启用' if enabled else '禁用'}")
            except Exception:
                pass
        self.refresh()

    def _activate_first(self):
        rows = self._visible()
        for info in rows:
            if info.get("enabled") and info.get("ok"):
                entries = self._entries.get(info.get("id"), [])
                if entries:
                    self._run_entry(entries[0][1])
                    return
        if rows:
            self._activate(rows[0])

    def _open_market(self):
        opener = getattr(self.host, "_open_plugin_market", None)
        if callable(opener):
            try:
                opener()
                self.win.after(600, self.refresh)
                return
            except Exception as exc:
                print(f"[插件中心] 打开插件市场失败：{exc}")
        try:
            import plugin_market
            plugin_market.open_market(self.root, self.host)
            self.win.after(600, self.refresh)
        except Exception as exc:
            messagebox.showerror("插件中心", f"插件市场打开失败：{exc}", parent=self.win)

    def _show_ball(self):
        shower = getattr(self.host, "_show_floating_ball", None)
        if callable(shower):
            try:
                shower()
                return
            except Exception as exc:
                print(f"[插件中心] 显示悬浮球失败：{exc}")
        messagebox.showinfo("插件中心", "请在教师端主界面点「显示悬浮球」。",
                            parent=self.win)

    def _open_dir(self):
        path = _app_dir() / "plugins"
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        try:
            os.startfile(str(path))  # noqa: S606  仅打开资源管理器
        except Exception as exc:
            messagebox.showerror("插件中心", f"打开插件目录失败：{exc}", parent=self.win)
