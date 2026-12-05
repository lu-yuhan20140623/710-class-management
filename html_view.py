"""应用内 HTML 视图：把本地网页/站点用 Edge 应用窗口打开。

界面效果等同内嵌浏览器：没有地址栏、没有标签页，默认最大化，可自由缩放。
本地站点会先在 127.0.0.1 起一个只读静态服务，避免 file:// 下的脚本/资源限制；
没有 Edge 时退回系统默认浏览器。

注意：Edge 的 --start-maximized 对 --app 窗口无效（会沿用上次关闭时的尺寸），
所以窗口创建后还要用 Win32 ShowWindow 真正最大化一次。
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import threading
import time
import webbrowser
from ctypes import wintypes
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_SERVERS: dict[str, str] = {}
_LOCK = threading.Lock()
_SW_MAXIMIZE = 3


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def _edge_path() -> str:
    for root in (os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("ProgramFiles"),
                 os.environ.get("LOCALAPPDATA")):
        if not root:
            continue
        candidate = Path(root) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if candidate.is_file():
            return str(candidate)
    return ""


def serve(directory) -> str:
    """后台起一个只读静态服务，返回 http://127.0.0.1:<port>/ 地址。"""
    directory = Path(directory).resolve()
    key = str(directory)
    with _LOCK:
        cached = _SERVERS.get(key)
        if cached:
            return cached
        handler = partial(_QuietHandler, directory=str(directory))
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, name="html-view",
                         daemon=True).start()
        url = f"http://127.0.0.1:{httpd.server_address[1]}/"
        _SERVERS[key] = url
        return url


def _html_title(directory: Path) -> str:
    try:
        text = (directory / "index.html").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    match = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    return match.group(1).strip() if match else ""


def _matching_windows(hint: str) -> list[int]:
    """找出标题包含 hint 的 Edge 窗口句柄。"""
    if os.name != "nt" or not hint:
        return []
    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if hint in buf.value:
            cls = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls, 64)
            if cls.value.startswith("Chrome_WidgetWin"):
                found.append(hwnd)
        return True

    user32.EnumWindows(callback, 0)
    return found


def _maximize_when_ready(hint: str, existing: set[int], timeout: float = 12.0):
    """等新窗口出现后真正最大化（Edge 会沿用上次窗口状态）。"""
    if os.name != "nt" or not hint:
        return
    user32 = ctypes.windll.user32
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for hwnd in _matching_windows(hint):
            if hwnd in existing:
                continue
            try:
                if not user32.IsZoomed(hwnd):
                    user32.ShowWindow(hwnd, _SW_MAXIMIZE)
                user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
            return
        time.sleep(0.2)


def _launch(url: str, title_hint: str = "") -> bool:
    existing = set(_matching_windows(title_hint)) if title_hint else set()
    edge = _edge_path()
    if edge:
        try:
            subprocess.Popen([edge, f"--app={url}", "--start-maximized",
                              "--no-first-run", "--no-default-browser-check"],
                             close_fds=True)
            if title_hint:
                threading.Thread(target=_maximize_when_ready,
                                 args=(title_hint, existing),
                                 name="html-maximize", daemon=True).start()
            return True
        except OSError:
            pass
    try:
        return webbrowser.open(url)
    except Exception:
        return False


def open_path(path) -> bool:
    """打开本地 HTML 文件或站点目录（目录需含 index.html）。"""
    target = Path(path)
    if target.is_dir():
        if not (target / "index.html").is_file():
            return False
        return _launch(serve(target), _html_title(target))
    if target.is_file():
        return _launch(serve(target.parent) + target.name,
                       _html_title(target.parent))
    return False


def open_url(url: str, title_hint: str = "") -> bool:
    """打开在线页面（同样用应用窗口，不弹普通浏览器标签页）。"""
    return _launch(url, title_hint)
