"""触摸屏长按拖动滚动：让所有可上下滚动的控件都支持「按住拖动」滚动。

Windows 触摸屏在 Tk 里被映射成普通鼠标事件，没有惯性滑动/滚轮；本模块在应用启动
时安装一次全局绑定，自动覆盖所有带 yview_scroll 的控件（Canvas / Text / Treeview /
Listbox）以及嵌在滚动 Canvas 里的子控件（按钮、标签、输入框等）：

- 按住并上下拖动即可滚动；短按（点击）照常触发按钮命令、选中行、光标定位；
- 只有真正拖动超过阈值才会屏蔽原生点击/拖拽，避免滚屏时误触卡片按钮；
- 可编辑的 Text 需要长按约 0.22 秒后再拖动，保留桌面端拖选文本的能力；
- install_global() 幂等，bind_touch_scroll() 可对单个控件显式补充滚轮支持。
"""
from __future__ import annotations

import tkinter as tk

_TAG = "TouchScrollDrag"
_active = None  # 当前唯一一次按住拖动的状态（Tk 触摸/鼠标不处理多指）

MOVE_THRESHOLD = 6      # 按下后移动超过该像素数才算拖动，短按仍是点击
PX_PER_UNIT = 12        # 每拖动 12 像素滚动一行
EDITABLE_HOLD_MS = 220  # 可编辑 Text 需长按后再拖动，避免破坏拖选文本


class _TclWidget:
    """包装 Tcl 侧动态创建的控件路径（如 ttk.Combobox 的下拉列表）。

    ttk.Combobox 弹出层由 Tcl 脚本创建，Tkinter 没有对应的 Python 控件对象，
    事件里的 event.widget 会是纯字符串路径，需要按路径调用 Tcl 命令。
    """

    def __init__(self, root, path):
        self._root = root
        self._path = str(path)

    def __str__(self):
        return self._path

    def __eq__(self, other):
        return str(other) == self._path

    def __hash__(self):
        return hash(self._path)

    def yview(self):
        return tuple(self._root.tk.call(self._path, "yview"))

    def yview_scroll(self, *args):
        return self._root.tk.call(self._path, "yview", "scroll", *args)

    def bindtags(self, tags=None):
        if tags is None:
            return tuple(self._root.tk.call("bindtags", self._path))
        self._root.tk.call("bindtags", self._path, tags)

    def winfo_parent(self):
        return self._root.tk.call("winfo", "parent", self._path)

    def winfo_toplevel(self):
        return _TclWidget(self._root, self._root.tk.call("winfo", "toplevel", self._path))

    def nametowidget(self, name):
        return _TclWidget(self._root, name)

    def after(self, *args):
        return self._root.after(*args)

    def after_cancel(self, *args):
        return self._root.after_cancel(*args)


def _as_widget(widget, root):
    """把字符串路径（Tcl 创建的控件）转成可统一操作的代理对象。"""
    if isinstance(widget, str):
        return _TclWidget(root, widget)
    return widget


def _can_scroll_y(widget):
    """判断控件当前是否真的有纵向滚动空间（避免影响悬浮球、圆角按钮等 Canvas）。"""
    try:
        top, bottom = widget.yview()
        return (bottom - top) < 0.999
    except Exception:
        return False


def _resolve_scroller(widget, root=None):
    """从事件控件向上找最近的可纵向滚动控件；找不到返回 None。"""
    w = _as_widget(widget, root or tk._default_root)
    if w is None:
        return None
    seen = set()
    while w is not None:
        wid = str(w)
        if wid in seen:
            break
        seen.add(wid)
        try:
            if callable(getattr(w, "yview_scroll", None)) and _can_scroll_y(w):
                return w
        except Exception:
            pass
        try:
            parent = w.winfo_parent()
            if not parent or parent == "." or parent == "":
                break
            w = w.nametowidget(parent)
        except Exception:
            break
    return None


def _ensure_tag(widget):
    """把自定义 bindtag 放到最前，拖动时的 motion/release 先于原生绑定执行。"""
    try:
        tags = list(widget.bindtags())
        if _TAG not in tags:
            tags.insert(0, _TAG)
            widget.bindtags(tuple(tags))
    except Exception:
        pass


def _on_press(event):
    global _active
    if _active and _active.get("timer"):
        try:
            _active["widget"].after_cancel(_active["timer"])
        except Exception:
            pass
    _active = None
    root = tk._default_root
    widget = _as_widget(event.widget, root)
    try:
        scroller = _resolve_scroller(widget, root)
    except Exception:
        return
    if scroller is None:
        return
    # 可编辑文本框保留鼠标拖选：长按一小段时间后才进入拖动滚动
    editable = False
    try:
        if isinstance(scroller, tk.Text) and str(scroller.cget("state")) == "normal":
            editable = True
    except Exception:
        pass
    _ensure_tag(widget)
    _active = {
        "widget": widget,
        "toplevel": widget.winfo_toplevel(),
        "scroller": scroller,
        "start_y": event.y_root,
        "last_y": event.y_root,
        "acc": 0.0,
        "moved": False,
        "held": not editable,
        "timer": None,
    }
    if editable:
        state = _active

        def _allow():
            if _active is state:
                state["held"] = True

        try:
            state["timer"] = widget.after(EDITABLE_HOLD_MS, _allow)
        except Exception:
            state["held"] = True


def _on_motion(event):
    if _active is None:
        return None
    widget = _as_widget(event.widget, tk._default_root)
    try:
        top = widget.winfo_toplevel()
    except Exception:
        return None
    if str(top) != str(_active["toplevel"]):
        return None
    if not _active["held"]:
        return None
    if not _active["moved"] and abs(event.y_root - _active["start_y"]) < MOVE_THRESHOLD:
        return None
    _active["moved"] = True
    _active["acc"] += _active["last_y"] - event.y_root
    _active["last_y"] = event.y_root
    step = int(_active["acc"] / PX_PER_UNIT)
    if step:
        try:
            _active["scroller"].yview_scroll(step, "units")
        except Exception:
            pass
        _active["acc"] -= step * PX_PER_UNIT
    return "break"


def _on_release(_event=None):
    global _active
    if _active is None:
        return None
    if _active.get("timer"):
        try:
            _active["widget"].after_cancel(_active["timer"])
        except Exception:
            pass
    moved = _active["moved"]
    _active = None
    return "break" if moved else None


def _install_bindings(root):
    """在指定 Tk 解释器上注册一次全局事件绑定（同一解释器重复调用无副作用）。"""
    # 用 Tcl 全局变量做幂等标记：同一解释器里可能有多个入口
    # （主程序 / 悬浮球进程 / 插件框架）重复调用，只绑一次避免重复滚动。
    try:
        if root.tk.call("info", "exists", "::touch_scroll_installed"):
            return
        root.tk.call("set", "::touch_scroll_installed", "1")
    except Exception:
        return
    for seq, fn in (("<B1-Motion>", _on_motion), ("<ButtonRelease-1>", _on_release)):
        root.bind_class(_TAG, seq, fn, add="+")
    root.bind_all("<ButtonPress-1>", _on_press, add="+")
    root.bind_all("<B1-Motion>", _on_motion, add="+")
    root.bind_all("<ButtonRelease-1>", _on_release, add="+")


def install_global(root=None):
    """安装全局触摸拖动滚动，幂等；root 省略时自动取当前默认根窗口。

    绑定是 Tk 解释器级的，同进程内所有 Toplevel（含插件窗口）自动生效；
    独立进程（如悬浮球服务）各自调用一次即可。
    """
    if root is None:
        root = tk._default_root
    if root is None:
        return
    try:
        _install_bindings(root)
    except Exception:
        pass
    return root


def bind_touch_scroll(widget, scroller=None, notch_lines: int = 3):
    """对单个可滚动控件显式绑定滚轮 + 拖动滚动，返回原控件便于链式调用。

    scrollable Canvas 内嵌子控件时，直接把滚动 Canvas 作为 widget 传入即可；
    全局 install_global() 已覆盖拖动，这里主要补上缺失的 <MouseWheel> / Button-4/5。
    """
    target = scroller if scroller is not None else widget
    if not callable(getattr(target, "yview_scroll", None)):
        return widget

    def on_wheel(event):
        step = -1 if getattr(event, "delta", 0) > 0 else 1
        target.yview_scroll(step * notch_lines, "units")
        return "break"

    def on_button4(_event):
        target.yview_scroll(-notch_lines, "units")
        return "break"

    def on_button5(_event):
        target.yview_scroll(notch_lines, "units")
        return "break"

    if not widget.bind("<MouseWheel>"):
        widget.bind("<MouseWheel>", on_wheel, add="+")
    if not widget.bind("<Button-4>"):
        widget.bind("<Button-4>", on_button4, add="+")
    if not widget.bind("<Button-5>"):
        widget.bind("<Button-5>", on_button5, add="+")
    return widget
