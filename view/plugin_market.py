"""插件市场：从官网拉取清单，下载、校验并安装插件包。

清单默认地址：https://20261120-class-management.top/plugins/market.json
- 插件包为 zip：单文件 <id>.py，或目录 <id>/plugin.py（也支持 .pyd / .pyc）
- 安装前校验 sha256，解压时拦截路径穿越，安装后热重载插件
- 网络不可用时回退本地缓存，并支持「离线安装」手动选择 zip
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core import html_view
from core import paths

APP_DIR = paths.app_root()

PLUGIN_DIR = APP_DIR / "plugins"
PLUGIN_DATA_DIR = APP_DIR / "plugins_data"
MARKET_CACHE = PLUGIN_DATA_DIR / "market_cache.json"
SETTINGS_FILE = APP_DIR / "settings.json"

MARKET_URL = "https://20261120-class-management.top/plugins/market.json"
FALLBACK_URLS = [
    "https://710-class-management.pages.dev/plugins/market.json",
    "https://gitee.com/lu-yuhan20140623/710/raw/master/"
    + urllib.parse.quote("官网/plugins/market.json"),
    "https://raw.githubusercontent.com/lu-yuhan20140623/710-class-management/"
    "main/" + urllib.parse.quote("官网/plugins/market.json"),
]
MARKET_PAGE = "https://20261120-class-management.top/plugins/"
UA = "ClassSchedulePluginMarket/1.0"

STATUS_INSTALLED = "已启用"
STATUS_UPDATE = "可更新"
STATUS_NEW = "未安装"
STATUS_DISABLED = "已禁用"


# ===================== 基础工具 =====================
def _log(msg: str):
    print(f"[插件市场] {msg}")


def _load_json(path: Path, default):
    try:
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except (OSError, ValueError):
        pass
    return default


def _save_json(path: Path, data) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except OSError as exc:
        _log(f"写入 {path.name} 失败：{exc}")
        return False


def market_urls() -> list:
    """清单地址：settings.json 可覆盖，随后是官网默认与镜像。"""
    urls = []
    custom = str((_load_json(SETTINGS_FILE, {}) or {}).get("plugin_market_url", "")).strip()
    if custom:
        urls.append(custom)
    if MARKET_URL not in urls:
        urls.append(MARKET_URL)
    urls += [u for u in FALLBACK_URLS if u not in urls]
    return urls


def _http_get(url: str, timeout: float = 8.0) -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Cache-Control": "no-cache",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def version_tuple(text: str) -> tuple:
    parts = []
    for chunk in str(text or "0").split("."):
        try:
            parts.append(int("".join(ch for ch in chunk if ch.isdigit()) or 0))
        except ValueError:
            parts.append(0)
    return tuple(parts or [0])


# ===================== 清单 =====================
def supports_windows(item: dict) -> bool:
    """清单可能含安卓端 / 网页端第三方插件，电脑端市场只展示支持 Windows 的条目。"""
    platforms = item.get("platforms")
    if isinstance(platforms, str):
        platforms = [platforms]
    if not platforms:
        return True
    names = {str(p).strip().lower() for p in platforms if p}
    return not names or bool(names & {"windows", "all"})


def fetch_market(timeout: float = 8.0) -> dict:
    """拉取清单；全部地址失败时回退本地缓存。"""
    last_error = ""
    for url in market_urls():
        try:
            data = _http_get(url, timeout=timeout)
            payload = json.loads(data.decode("utf-8"))
            if not isinstance(payload, dict) or not isinstance(payload.get("plugins"), list):
                raise ValueError("清单格式不正确")
            payload["_source"] = url
            payload["_fetched_at"] = int(time.time())
            _save_json(MARKET_CACHE, payload)
            _log(f"清单已更新：{url}（{len(payload['plugins'])} 个插件）")
            return payload
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError,
                TimeoutError, OSError, json.JSONDecodeError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            _log(f"清单获取失败 {url}：{last_error}")
    cached = _load_json(MARKET_CACHE, None)
    if isinstance(cached, dict) and isinstance(cached.get("plugins"), list):
        cached["_source"] = cached.get("_source", "")
        cached["_offline"] = True
        _log("使用本地缓存清单")
        return cached
    raise RuntimeError(f"无法获取插件清单：{last_error or '网络不可用'}")


# ===================== 安装 / 卸载 =====================
def _remove_installed(plugin_id: str, remove_dirs: bool = True):
    plugin_id = str(plugin_id or "").strip()
    if not plugin_id:
        return
    for suffix in (".py", ".pyd", ".pyc"):
        path = PLUGIN_DIR / f"{plugin_id}{suffix}"
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass
    directory = PLUGIN_DIR / plugin_id
    if remove_dirs and directory.is_dir():
        shutil.rmtree(directory, ignore_errors=True)


def _find_entry(root: Path, plugin_id: str) -> tuple:
    """定位插件入口，返回 (入口文件, 包目录或 None)。"""
    entries = [p for p in root.iterdir() if not p.name.startswith((".", "__MACOSX"))]
    if len(entries) == 1 and entries[0].is_dir():
        root = entries[0]
        entries = [p for p in root.iterdir() if not p.name.startswith((".", "__MACOSX"))]

    if plugin_id:
        for suffix in (".py", ".pyd", ".pyc"):
            candidate = root / f"{plugin_id}{suffix}"
            if candidate.is_file():
                return candidate, None

    for name in ("plugin.py", "plugin.pyd", "plugin.pyc"):
        candidate = root / name
        if candidate.is_file():
            return candidate, root

    sources = [p for p in entries
               if p.is_file() and p.suffix.lower() in (".py", ".pyd", ".pyc")]
    if len(sources) == 1:
        return sources[0], None
    raise ValueError("插件包结构不正确：缺少 <id>.py 或 plugin.py")


def _safe_extract(zf: zipfile.ZipFile, destination: Path):
    base = destination.resolve()
    for member in zf.infolist():
        target = (destination / member.filename).resolve()
        if target != base and base not in target.parents:
            raise ValueError(f"插件包含非法路径：{member.filename}")
    zf.extractall(destination)


def install_zip_bytes(data: bytes, item: dict | None = None,
                      hot_reload: bool = True) -> str:
    """安装 zip 插件包，返回插件 id。item 提供 id / sha256 时做校验。

    hot_reload=False 时只落盘，由主线程统一 reload（Tk 界面不能在子线程重建）。
    """
    item = item or {}
    expected = str(item.get("sha256", "")).strip().lower()
    if expected and sha256_bytes(data) != expected:
        raise ValueError("插件包校验失败（sha256 不一致），请刷新市场后重试")
    plugin_id = str(item.get("id", "")).strip()

    with tempfile.TemporaryDirectory(prefix="cs_plugin_") as tmp:
        root = Path(tmp) / "pkg"
        root.mkdir()
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                _safe_extract(zf, root)
        except zipfile.BadZipFile:
            raise ValueError("不是有效的 zip 插件包") from None

        entry, package = _find_entry(root, plugin_id)
        plugin_id = plugin_id or (package.name if package else entry.stem)

        PLUGIN_DIR.mkdir(parents=True, exist_ok=True)
        _remove_installed(plugin_id)
        if package is None:
            if entry.stem != plugin_id:
                _remove_installed(entry.stem)
            shutil.copy2(entry, PLUGIN_DIR / entry.name)
        else:
            shutil.copytree(package, PLUGIN_DIR / plugin_id)

    if hot_reload:
        from plug import plugin_api
        plugin_api.set_plugin_enabled(plugin_id, True)
        plugin_api.reload_plugins()
    _log(f"已安装插件 {plugin_id}")
    return plugin_id


def _package_url(item: dict, source: str) -> str:
    package = str(item.get("package", "")).strip()
    if not package:
        raise ValueError("清单缺少插件包地址")
    if package.startswith(("http://", "https://")):
        return package
    base = str(item.get("_base") or source or MARKET_URL)
    return urllib.parse.urljoin(base, package)


def install_from_market(item: dict, source: str = "",
                        hot_reload: bool = True) -> str:
    need = str(item.get("min_app_version") or "").strip()
    if need:
        try:
            from core.version import VERSION as app_version
        except Exception:
            app_version = "0.0.0"
        if version_tuple(app_version) < version_tuple(need):
            raise ValueError(
                f"该插件需要主程序 v{need} 以上，当前 v{app_version}，请先更新主程序")
    url = _package_url(item, source)
    _log(f"下载插件包：{url}")
    data = _http_get(url, timeout=30)
    return install_zip_bytes(data, item, hot_reload=hot_reload)


def uninstall(plugin_id: str, hot_reload: bool = True) -> bool:
    plugin_id = str(plugin_id or "").strip()
    if not plugin_id:
        return False
    from plug import plugin_api
    path = ""
    for info in plugin_api.plugin_infos():
        if info.get("id") == plugin_id:
            path = info.get("path", "")
            break
    # 只删除 plugins/ 下的市场安装副本，闭源开发目录不动
    if not path or Path(path).resolve().is_relative_to(PLUGIN_DIR.resolve()):
        _remove_installed(plugin_id)
    if hot_reload:
        plugin_api.set_plugin_enabled(plugin_id, False)
        plugin_api.reload_plugins()
    _log(f"已卸载插件 {plugin_id}")
    return True


def installed_map() -> dict:
    try:
        from plug import plugin_api
        return {info["id"]: info for info in plugin_api.plugin_infos()}
    except Exception:
        return {}


def item_status(item: dict, installed: dict) -> str:
    pid = str(item.get("id", ""))
    current = installed.get(pid)
    if not current:
        return STATUS_NEW
    if version_tuple(item.get("version")) > version_tuple(current.get("version", "0")):
        return STATUS_UPDATE
    if not current.get("enabled", True):
        return STATUS_DISABLED
    return STATUS_INSTALLED


# ===================== 市场窗口 =====================
def _pointer_over(widget) -> bool:
    """判断鼠标指针当前是否落在指定控件（含其子控件）范围内。"""
    try:
        x, y = widget.winfo_pointerxy()
        target = widget.winfo_containing(x, y)
    except tk.TclError:
        return False
    if target is None:
        return False
    return target is widget or str(target).startswith(str(widget) + ".")


def _bind_scroll_pane(widget, notch_lines: int = 3):
    """给只读文本区加上滚轮滚动 + 长按拖动滚动（类似手机端拖动）。

    滚轮事件按键盘焦点派发，所以绑在顶层窗口上，再用指针位置判断是否落在文本区。
    """
    top = widget.winfo_toplevel()

    def on_wheel(event):
        if not _pointer_over(widget):
            return None
        step = -1 if getattr(event, "delta", 0) > 0 else 1
        widget.yview_scroll(step * notch_lines, "units")
        return "break"

    def on_button4(_event):
        if not _pointer_over(widget):
            return None
        widget.yview_scroll(-notch_lines, "units")
        return "break"

    def on_button5(_event):
        if not _pointer_over(widget):
            return None
        widget.yview_scroll(notch_lines, "units")
        return "break"

    drag = {"y": 0, "acc": 0.0, "active": False}

    def press(event):
        drag["y"] = event.y_root
        drag["acc"] = 0.0
        drag["active"] = True
        try:
            widget.configure(cursor="fleur")
        except tk.TclError:
            pass
        return "break"

    def motion(event):
        if not drag["active"]:
            return "break"
        drag["acc"] += drag["y"] - event.y_root
        drag["y"] = event.y_root
        step = int(drag["acc"] / 12)      # 每拖动 12 像素滚动一行
        if step:
            widget.yview_scroll(step, "units")
            drag["acc"] -= step * 12
        return "break"

    def release(_event=None):
        drag["active"] = False
        try:
            widget.configure(cursor="arrow")
        except tk.TclError:
            pass
        return "break"

    top.bind("<MouseWheel>", on_wheel, add="+")
    top.bind("<Button-4>", on_button4, add="+")
    top.bind("<Button-5>", on_button5, add="+")
    widget.bind("<ButtonPress-1>", press)
    widget.bind("<B1-Motion>", motion)
    widget.bind("<ButtonRelease-1>", release)
    widget.bind("<Leave>", release)


class MarketWindow:
    def __init__(self, root, host=None):
        from view import ui_theme as theme

        self.root = root
        self.host = host
        self.win = tk.Toplevel(root)
        self.win.title("插件市场 · 课程表")
        self.win.configure(bg=theme.BG_MAIN)
        theme.center_window(self.win, root, 980, 760)
        self.win.minsize(820, 600)
        theme.make_free_window(self.win)
        try:
            self.win.transient(root)
        except Exception:
            pass

        self.items: list[dict] = []
        self.visible: list[dict] = []
        self.installed: dict = {}
        self.source = ""
        self.busy = False
        self.queue: queue.Queue = queue.Queue()

        self._build(theme)
        self._refresh_installed()
        self.reload(force=True)
        self.win.bind("<Escape>", lambda e: self.win.destroy())
        self.win.after(150, self._poll)

    # ---------- 界面 ----------
    def _build(self, theme):
        self.theme = theme
        font_family = getattr(theme, "FONT_NAME", "Microsoft YaHei UI")
        header = tk.Frame(self.win, bg=theme.BG_MAIN)
        header.pack(fill=tk.X, padx=18, pady=(16, 6))
        tk.Label(header, text="插件市场", font=(font_family, 18, "bold"),
                 bg=theme.BG_MAIN, fg=theme.FG_ACCENT).pack(side=tk.LEFT)
        tk.Label(header, text="官网在线清单 · 安装后立即生效",
                 font=(font_family, 9), bg=theme.BG_MAIN,
                 fg=theme.FG_DIM).pack(side=tk.LEFT, padx=10)

        self.status = tk.Label(header, text="正在获取清单…", font=(font_family, 9),
                               bg=theme.BG_MAIN, fg=theme.FG_DIM)
        self.status.pack(side=tk.RIGHT, padx=8)

        bar = tk.Frame(self.win, bg=theme.BG_MAIN)
        bar.pack(fill=tk.X, padx=18, pady=(0, 8))
        self.category = ttk.Combobox(bar, state="readonly", width=12,
                                     values=["全部", "已安装", "可更新"])
        self.category.current(0)
        self.category.bind("<<ComboboxSelected>>", lambda e: self._render())
        self.category.pack(side=tk.LEFT)
        self.search = tk.Entry(bar, width=20, font=(font_family, 10), fg=theme.FG_DIM)
        self.search.pack(side=tk.LEFT, padx=8)
        self.search.bind("<KeyRelease>", lambda e: self._render())
        self._search_ph = True
        self.search.insert(0, "搜索名称 / 关键词")

        def clear_ph(_event=None):
            if getattr(self, "_search_ph", False):
                self.search.delete(0, tk.END)
                self.search.configure(fg=theme.FG_TEXT)
                self._search_ph = False

        def restore_ph(_event=None):
            if not self.search.get().strip():
                self.search.configure(fg=theme.FG_DIM)
                self.search.insert(0, "搜索名称 / 关键词")
                self._search_ph = True

        self.search.bind("<FocusIn>", clear_ph, add="+")
        self.search.bind("<FocusOut>", restore_ph, add="+")
        self.refresh_btn = tk.Button(bar, text="刷新清单", command=lambda: self.reload(force=True),
                                     font=(font_family, 9), bg=theme.BG_CELL,
                                     fg=theme.FG_TEXT, relief=tk.FLAT, padx=10,
                                     cursor="hand2")
        self.refresh_btn.pack(side=tk.RIGHT)
        tk.Button(bar, text="离线安装…", command=self._offline_install,
                  font=(font_family, 9), bg=theme.BG_CELL, fg=theme.FG_TEXT,
                  relief=tk.FLAT, padx=10, cursor="hand2").pack(side=tk.RIGHT, padx=8)

        body = tk.Frame(self.win, bg=theme.BG_MAIN)
        body.pack(fill=tk.BOTH, expand=True, padx=18, pady=(0, 10))

        columns = ("name", "version", "category", "status", "usage", "author")
        self.tree = ttk.Treeview(body, columns=columns, show="headings", height=10)
        titles = {"name": "名称", "version": "版本", "category": "分类",
                  "status": "状态", "usage": "使用方式", "author": "作者"}
        widths = {"name": 230, "version": 70, "category": 80, "status": 80,
                  "usage": 90, "author": 90}
        for key in columns:
            self.tree.heading(key, text=titles[key])
            self.tree.column(key, width=widths[key], anchor=tk.W)
        # 列宽随窗口宽度按比例分配，插件名/作者较长时不会被固定宽度截断
        try:
            from view.ui_theme import fit_tree_columns
            fit_tree_columns(self.tree, tuple(widths.items()), min_width=60)
        except Exception:
            pass
        scroll = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.LEFT, fill=tk.Y)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._show_detail())
        self.tree.bind("<Double-1>", lambda e: self._activate_row())
        # 指针在简介区时，滚轮只滚动简介，不再同时滚动列表
        self.tree.bind("<MouseWheel>",
                       lambda e: "break" if _pointer_over(self.detail_text) else None)

        detail = tk.Frame(self.win, bg=theme.BG_PANEL,
                          highlightbackground=theme.BG_CELL, highlightthickness=1)
        # 详情面板随窗口一起长高（约占下半屏），简介多时不再被压成两行
        detail.pack(fill=tk.BOTH, expand=True, padx=18, pady=(0, 8))
        self.detail_title = tk.Label(detail, text="选择插件查看详情",
                                     font=(font_family, 12, "bold"),
                                     bg=theme.BG_PANEL, fg=theme.FG_TEXT,
                                     anchor=tk.W)
        self.detail_title.pack(fill=tk.X, padx=12, pady=(10, 4))
        desc_wrap = tk.Frame(detail, bg=theme.BG_PANEL)
        desc_wrap.pack(fill=tk.BOTH, expand=True, padx=12)
        self.detail_text = tk.Text(desc_wrap, height=6, wrap=tk.WORD, bd=0,
                                   relief=tk.FLAT, highlightthickness=0,
                                   bg=theme.BG_PANEL, fg=theme.FG_DIM,
                                   font=(font_family, 9), cursor="arrow",
                                   padx=0, pady=0, spacing1=2, spacing3=2,
                                   takefocus=0)
        self.detail_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.detail_scroll = ttk.Scrollbar(desc_wrap, orient=tk.VERTICAL,
                                           command=self.detail_text.yview)
        self.detail_text.configure(yscrollcommand=self.detail_scroll.set)
        self.detail_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.detail_text.configure(state=tk.DISABLED)
        _bind_scroll_pane(self.detail_text)
        links = tk.Frame(detail, bg=theme.BG_PANEL)
        links.pack(fill=tk.X, padx=12, pady=(2, 4))
        self.link_home = tk.Label(links, text="", font=(font_family, 9, "underline"),
                                  bg=theme.BG_PANEL, fg=theme.FG_ACCENT, cursor="hand2")
        self.link_source = tk.Label(links, text="", font=(font_family, 9, "underline"),
                                    bg=theme.BG_PANEL, fg=theme.FG_ACCENT, cursor="hand2")

        actions = tk.Frame(detail, bg=theme.BG_PANEL)
        actions.pack(fill=tk.X, padx=12, pady=(0, 10))
        self.install_btn = tk.Button(actions, text="安装", command=self._primary_action,
                                     font=(font_family, 10), bg=theme.BG_CELL,
                                     fg=theme.FG_TEXT, relief=tk.FLAT, padx=16,
                                     pady=4, cursor="hand2")
        self.install_btn.pack(side=tk.RIGHT)
        self.uninstall_btn = tk.Button(actions, text="卸载", command=self._uninstall,
                                       font=(font_family, 9), bg=theme.BG_CELL,
                                       fg=theme.FG_DANGER, relief=tk.FLAT, padx=12,
                                       cursor="hand2")
        self.uninstall_btn.pack(side=tk.RIGHT, padx=8)
        self.toggle_btn = tk.Button(actions, text="禁用", command=self._toggle_enabled,
                                    font=(font_family, 9), bg=theme.BG_CELL,
                                    fg=theme.FG_TEXT, relief=tk.FLAT, padx=12,
                                    cursor="hand2")
        self.toggle_btn.pack(side=tk.RIGHT, padx=8)
        self.open_btn = tk.Button(actions, text="打开", command=self._open_plugin,
                                  font=(font_family, 9), bg=theme.FG_ACCENT,
                                  fg=theme.FG_ON_PRIMARY, relief=tk.FLAT, padx=14,
                                  cursor="hand2")
        self.open_btn.pack(side=tk.RIGHT)
        tk.Button(actions, text="打开市场网页",
                  command=lambda: html_view.open_url(MARKET_PAGE, title_hint="插件市场"),
                  font=(font_family, 9), bg=theme.BG_CELL, fg=theme.FG_TEXT,
                  relief=tk.FLAT, padx=12, cursor="hand2").pack(side=tk.LEFT)

    # ---------- 数据 ----------
    def _refresh_installed(self):
        self.installed = installed_map()

    def _hot_reload(self, plugin_id: str, enable: bool = True):
        """在主线程重载插件，避免子线程操作 Tk 控件。"""
        try:
            from plug import plugin_api
            plugin_api.set_plugin_enabled(plugin_id, enable)
            plugin_api.reload_plugins()
        except Exception as exc:
            self.queue.put(("error", f"插件重载失败：{exc}"))

    def reload(self, force: bool = False):
        if self.busy:
            return
        self._set_busy(True, "正在获取官网清单…")

        def worker():
            try:
                data = fetch_market()
                self.queue.put(("market", data))
            except Exception as exc:
                self.queue.put(("error", str(exc)))

        threading.Thread(target=worker, name="plugin-market-fetch", daemon=True).start()

    def _poll(self):
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "market":
                    self.items = [i for i in payload.get("plugins", [])
                                  if isinstance(i, dict) and i.get("id")
                                  and supports_windows(i)]
                    self.source = payload.get("_source", "")
                    offline = payload.get("_offline")
                    self._refresh_installed()
                    self._render()
                    self._set_busy(False, "已使用本地缓存清单" if offline
                                   else f"清单已更新 · {len(self.items)} 个插件")
                elif kind == "installed":
                    plugin_id = payload
                    self._hot_reload(plugin_id, enable=True)
                    self._refresh_installed()
                    self._render()
                    self._set_busy(False, f"插件 {plugin_id} 已安装，可立即使用")
                elif kind == "uninstalled":
                    self._hot_reload(payload, enable=False)
                    self._refresh_installed()
                    self._render()
                    self._set_busy(False, f"插件 {payload} 已卸载")
                elif kind == "error":
                    self._set_busy(False, "操作失败")
                    messagebox.showerror("插件市场", payload, parent=self.win)
        except queue.Empty:
            pass
        try:
            if self.win.winfo_exists():
                self.win.after(150, self._poll)
        except tk.TclError:
            pass

    def _set_busy(self, busy: bool, text: str):
        self.busy = busy
        self.status.config(text=text, fg=self.theme.FG_WARN if busy else self.theme.FG_DIM)
        state = tk.DISABLED if busy else tk.NORMAL
        for widget in (self.refresh_btn, self.install_btn,
                       self.open_btn, self.toggle_btn):
            try:
                widget.config(state=state)
            except tk.TclError:
                pass
        if not busy:
            try:
                self._show_detail()
            except tk.TclError:
                pass

    # ---------- 渲染 ----------
    def _search_keyword(self) -> str:
        """搜索框内容；占位提示文字不当作关键词。"""
        if getattr(self, "_search_ph", False):
            return ""
        return self.search.get().strip().lower()

    def _filtered(self) -> list:
        keyword = self._search_keyword()
        mode = self.category.get()
        rows = []
        for item in self.items:
            status = item_status(item, self.installed)
            if mode == "已安装" and status == STATUS_NEW:
                continue
            if mode == "可更新" and status != STATUS_UPDATE:
                continue
            haystack = " ".join(str(item.get(k, "")) for k in
                                ("id", "name", "description", "author", "category"))
            if keyword and keyword not in haystack.lower():
                continue
            current = self.installed.get(str(item.get("id", ""))) or {}
            installed = bool(current)
            has_entry = bool(current.get("has_entry"))
            rows.append(dict(
                item, _status=status, _installed=installed,
                _enabled=bool(current.get("enabled", True)) if installed else False,
                _has_entry=has_entry,
                _usage=("点击进入" if has_entry else "启用 / 禁用") if installed else "—",
            ))
        rows.sort(key=lambda i: (i["_status"] == STATUS_NEW, str(i.get("name", ""))))
        return rows

    def _render(self):
        self.tree.delete(*self.tree.get_children())
        self.visible = self._filtered()
        for index, item in enumerate(self.visible):
            self.tree.insert("", tk.END, iid=str(index), values=(
                item.get("name", item.get("id", "")),
                item.get("version", ""),
                item.get("category", "其他"),
                item["_status"],
                item["_usage"],
                item.get("author", ""),
            ))
        if self.visible:
            self.tree.selection_set("0")
        else:
            self.detail_title.config(text="没有匹配的插件")
            self._set_detail_text("试试切换筛选条件或刷新清单。")
            self.link_home.config(text="")
            self.link_source.config(text="")
            self._update_action_buttons(None)

    def _selected(self):
        selection = self.tree.selection()
        if not selection:
            return None
        try:
            return self.visible[int(selection[0])]
        except (IndexError, ValueError):
            return None

    def _show_detail(self):
        item = self._selected()
        if not item:
            return
        self.detail_title.config(
            text=f"{item.get('name', '')}  v{item.get('version', '')}  ·  {item['_status']}")
        desc = str(item.get("description", "")).strip() or "（暂无简介）"
        tags = "、".join(str(t) for t in (item.get("tags") or []))
        lines = [desc]
        if item.get("min_app_version"):
            lines.append(f"需要程序版本：v{item['min_app_version']}")
        if tags:
            lines.append(f"关键词：{tags}")
        self._set_detail_text("\n".join(lines))
        homepage = str(item.get("homepage", "")).strip()
        source = str(item.get("open_source", "")).strip()
        self.link_home.config(text="项目主页 ↗" if homepage else "")
        self.link_source.config(text="开源仓库 ↗" if source else "")
        for label, url in ((self.link_home, homepage), (self.link_source, source)):
            label.pack_forget()
            if url:
                label.pack(side=tk.LEFT, padx=(0, 14))
                label.bind("<Button-1>", lambda e, u=url: html_view.open_url(u))
        self._update_action_buttons(item)

    def _set_detail_text(self, text: str):
        self.detail_text.configure(state=tk.NORMAL)
        self.detail_text.delete("1.0", tk.END)
        self.detail_text.insert("1.0", text)
        self.detail_text.configure(state=tk.DISABLED)
        self.detail_text.yview_moveto(0)

    def _update_action_buttons(self, item):
        """按插件的使用方式切换按钮：可打开的给「打开」，纯能力型给「启用 / 禁用」。"""
        state = tk.DISABLED if self.busy else tk.NORMAL
        if item is None:
            self.install_btn.config(text="安装", state=tk.DISABLED)
            self.open_btn.pack_forget()
            self.toggle_btn.pack_forget()
            self.uninstall_btn.pack_forget()
            return

        installed = item.get("_installed")
        enabled = item.get("_enabled")
        has_entry = item.get("_has_entry")
        status = item["_status"]

        if status == STATUS_UPDATE:
            self.install_btn.config(text="更新", state=state)
        elif not installed:
            self.install_btn.config(text="安装", state=state)
        else:
            self.install_btn.config(text="已安装", state=tk.DISABLED)

        self.open_btn.pack_forget()
        self.toggle_btn.pack_forget()
        self.uninstall_btn.pack_forget()
        if installed:
            if has_entry:
                self.open_btn.config(state=state if enabled else tk.DISABLED)
                self.open_btn.pack(side=tk.RIGHT)
            self.toggle_btn.config(text="禁用" if enabled else "启用", state=state)
            self.toggle_btn.pack(side=tk.RIGHT, padx=8)
            self.uninstall_btn.config(state=state)
            self.uninstall_btn.pack(side=tk.RIGHT, padx=8)

    def _activate_row(self):
        """双击行为：未安装 → 安装；可打开 → 进入；已禁用 → 启用。"""
        item = self._selected()
        if not item or self.busy:
            return
        if item["_status"] in (STATUS_NEW, STATUS_UPDATE):
            self._primary_action()
        elif not item.get("_enabled"):
            self._toggle_enabled()
        elif item.get("_has_entry"):
            self._open_plugin()
        else:
            self._toggle_enabled()

    def _open_plugin(self):
        item = self._selected()
        if not item or not item.get("_has_entry") or not item.get("_enabled"):
            return
        plugin_id = str(item.get("id", ""))
        try:
            from plug import plugin_api
            opened = plugin_api.open_plugin_entry(plugin_id)
        except Exception as exc:
            messagebox.showerror("插件市场", f"打开失败：{exc}", parent=self.win)
            return
        if not opened:
            messagebox.showinfo("插件市场", "该插件没有可打开的功能窗口，可在插件菜单中启停。",
                                parent=self.win)

    def _toggle_enabled(self):
        item = self._selected()
        if not item or not item.get("_installed") or self.busy:
            return
        plugin_id = str(item.get("id", ""))
        enable = not item.get("_enabled")
        try:
            from plug import plugin_api
            plugin_api.set_plugin_enabled(plugin_id, enable)
        except Exception as exc:
            messagebox.showerror("插件市场", f"操作失败：{exc}", parent=self.win)
            return
        self._refresh_installed()
        self._render()
        name = item.get("name", plugin_id)
        self.status.config(text=f"插件「{name}」已{'启用' if enable else '禁用'}",
                           fg=self.theme.FG_DIM)

    # ---------- 操作 ----------
    def _primary_action(self):
        item = self._selected()
        if not item or self.busy:
            return
        if item.get("_installed") and item["_status"] != STATUS_UPDATE:
            return
        self._set_busy(True, f"正在下载 {item.get('name', '')}…")

        def worker():
            try:
                plugin_id = install_from_market(item, self.source, hot_reload=False)
                self.queue.put(("installed", plugin_id))
            except Exception as exc:
                self.queue.put(("error", f"安装失败：{exc}"))

        threading.Thread(target=worker, name="plugin-market-install", daemon=True).start()

    def _uninstall(self):
        item = self._selected()
        if not item or not item.get("_installed"):
            return
        name = item.get("name", item.get("id", ""))
        if not messagebox.askyesno("卸载插件", f"确定卸载「{name}」吗？\n插件数据会保留。",
                                   parent=self.win):
            return
        self._set_busy(True, f"正在卸载 {name}…")

        def worker():
            try:
                uninstall(str(item.get("id", "")), hot_reload=False)
                self.queue.put(("uninstalled", item.get("id", "")))
            except Exception as exc:
                self.queue.put(("error", f"卸载失败：{exc}"))

        threading.Thread(target=worker, name="plugin-market-remove", daemon=True).start()

    def _offline_install(self):
        path = filedialog.askopenfilename(
            parent=self.win, title="选择插件包",
            filetypes=[("插件包", "*.zip"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            messagebox.showerror("离线安装", f"读取失败：{exc}", parent=self.win)
            return
        self._set_busy(True, "正在安装本地插件包…")

        def worker():
            try:
                plugin_id = install_zip_bytes(data, None, hot_reload=False)
                self.queue.put(("installed", plugin_id))
            except Exception as exc:
                self.queue.put(("error", f"离线安装失败：{exc}"))

        threading.Thread(target=worker, name="plugin-market-offline", daemon=True).start()


def open_market(root, host=None):
    return MarketWindow(root, host)
