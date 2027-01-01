"""Tkinter 主题与 DPI 工具：配色常量、高 DPI 适配、窗口尺寸计算、ttk 主题。

配色不再单独维护：直接取教师端主界面（ui_tokens）的同一套 Token，
保证登录、积分、卫生、设置、悬浮球等所有窗口与主界面视觉一致。
"""
import os
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from view import ui_tokens as _tokens
from view import ui_round as _round

# 一次性启用标准 Tk 控件的连续曲率圆角（按钮、卡片容器）
_round.install()

_THEME = _tokens.get_theme()

# ---------- 颜色主题（与教师端主界面共用 ui_tokens 同一套配色） ----------
BG_MAIN      = _THEME["bg_window"]       # 页面底色
BG_PANEL     = _THEME["bg_panel"]        # 卡片 / 面板
BG_CELL      = _THEME["bg_cell"]         # 次级块 / 输入框
BG_CELL_ALT  = _THEME["bg_hover"]        # 悬停 / 次级按钮
BG_IN_CLASS  = _THEME["accent"]          # 主色：主按钮
BG_ACTIVE    = _THEME["accent_soft"]     # 主色浅底（上课中、选中标签页）
BG_COUNTING  = _THEME["warn_soft"]       # 倒计时卡片底
BG_PREBELL   = _THEME["warn_soft"]       # 预备铃卡片底
BG_DANGER    = _THEME["danger"]          # 危险操作按钮
BG_DANGER_SOFT = _THEME["danger_soft"]   # 危险提示浅底
FG_TEXT      = _THEME["text_primary"]
FG_DIM       = _THEME["text_secondary"]
FG_ACCENT    = _THEME["accent"]
FG_WARN      = _THEME["warn"]
FG_PREBELL   = _THEME["warn"]            # 预备铃提示文字
FG_DANGER    = _THEME["danger"]
FG_OK        = _THEME["success"]         # 成功/已自定义密码用
FG_SUBJECT   = _THEME["success"]         # 课程标题/上课中用
FG_ON_PRIMARY = _THEME["text_on_accent"] # 主按钮 / 危险按钮上的文字
BORDER       = _THEME["border"]          # 分隔线 / 卡片描边
BTN_PRIMARY_HOVER = _tokens.blend(_THEME["accent"], "#000000", 0.16)
BTN_DANGER_HOVER  = _tokens.blend(_THEME["danger"], "#000000", 0.16)


def enable_high_dpi(root: tk.Tk | None = None):
    """高 DPI 适配：否则 2K/4K 屏幕上字体和控件会被系统拉伸导致发虚。

    - 必须在创建任何窗口之前调用（进程级设置）
    - 传入 root 后再按实际 DPI 调整 tk 缩放比例
    """
    if os.name == "nt":
        try:
            import ctypes
            # 1 = SYSTEM_DPI_AWARE，对 tkinter 最稳妥（2 逐显示器模式会错乱布局）
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                import ctypes
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
    if root is not None:
        try:
            root.tk.call("tk", "scaling", root.winfo_fpixels("1i") / 72.0)
        except Exception:
            pass


def work_area(root):
    """屏幕可用区域（left, top, right, bottom），已排除任务栏。"""
    if os.name == "nt":
        try:
            import ctypes
            class _RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                            ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
            rect = _RECT()
            # SPI_GETWORKAREA = 0x0030
            if ctypes.windll.user32.SystemParametersInfoW(
                    0x0030, 0, ctypes.byref(rect), 0):
                if rect.right > rect.left and rect.bottom > rect.top:
                    return rect.left, rect.top, rect.right, rect.bottom
        except Exception:
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def dpi_scale(root) -> float:
    """当前 DPI 相对 96 的缩放比（高分屏下返回 1.25 / 1.5 / 2.0 等）。"""
    try:
        return max(1.0, root.winfo_fpixels("1i") / 96.0)
    except Exception:
        return 1.0


def fit_geometry(root, width, height, min_width=0, min_height=0):
    """按 DPI 放大窗口、钳制到可用区域，并居中显示（不再跑到屏幕外）。"""
    k = dpi_scale(root)
    wl, wt, wr, wb = work_area(root)
    aw, ah = wr - wl, wb - wt
    w = min(int(width * k), int(aw * 0.95))
    h = min(int(height * k), int(ah * 0.92))
    mw = min(int(min_width * k), w) if min_width else w
    mh = min(int(min_height * k), h) if min_height else h
    x = wl + (aw - w) // 2
    y = wt + (ah - h) // 2
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.minsize(mw, mh)


def fit_tree_columns(tree, spec, min_width: int = 48):
    """让表格列宽随控件宽度按比例分配，避免固定列宽把长名字/长理由截断。

    spec = [(列名, 相对宽度), ...]；窗口缩放时自动重算，最小宽度由 min_width 兜住。
    """
    ratios = [(col, max(1.0, float(w))) for col, w in spec]
    total = sum(w for _, w in ratios) or 1.0

    def apply(_event=None):
        try:
            avail = max(len(ratios) * min_width, tree.winfo_width() - 4)
        except tk.TclError:
            return
        for col, w in ratios:
            tree.column(col, width=max(min_width, int(avail * w / total)), stretch=True)

    tree.bind("<Configure>", apply, add="+")
    apply()
    return apply


def make_free_window(win, maximize: bool = True):
    """把窗口改为自由窗口（可拖动缩放），默认最大化。"""
    try:
        win.resizable(True, True)
    except tk.TclError:
        return
    if not maximize:
        return
    try:
        win.state("zoomed")
    except tk.TclError:
        try:
            wl, wt, wr, wb = work_area(win)
            win.geometry(f"{wr - wl}x{wb - wt}+{wl}+{wt}")
        except Exception:
            pass


def center_window(win: tk.Toplevel, parent, width: int, height: int, auto: bool = True):
    """把弹窗居中到父窗口，并按内容实际需要的最小尺寸放大（避免高 DPI 下裁切）。"""
    try:
        win.update_idletasks()
        if auto:
            width = max(width, win.winfo_reqwidth())
            height = max(height, win.winfo_reqheight())
    except Exception:
        pass
    # 尺寸也不能超过可用区域，否则小屏上按钮照样会被裁掉
    wl, wt, wr, wb = work_area(win)
    width = min(width, int((wr - wl) * 0.98))
    height = min(height, int((wb - wt) * 0.96))
    try:
        parent.update_idletasks()
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        x = px + (pw - width) // 2
        y = py + (ph - height) // 2
    except Exception:
        x = (win.winfo_screenwidth() - width) // 2
        y = (win.winfo_screenheight() - height) // 2
    # 钳制到可用区域，避免主窗口贴边时弹窗跑到屏幕外
    x = max(wl, min(x, wr - width))
    y = max(wt, min(y, wb - height))
    win.geometry(f"{width}x{height}+{x}+{y}")


# ttk 主题适配（跟随主界面同一套 Token，浅色/深色自动一致）
def _apply_ttk_theme(root):
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    # Tab 标签：半个圆角矩形（顶部连续曲率圆角、底部直角），所有 Notebook 共用
    _round.apply_rounded_tabs(style, root, _THEME)
    # 表格行高按实际字体高度算，高分屏下文字不会被上下裁掉
    try:
        _line = tkfont.Font(root=root, family="Microsoft YaHei UI",
                            size=10).metrics("linespace")
    except Exception:
        _line = 20
    style.configure("Treeview",
                    background=BG_PANEL, foreground=FG_TEXT,
                    fieldbackground=BG_PANEL, rowheight=_line + 8,
                    font=("Microsoft YaHei UI", 10))
    style.configure("Treeview.Heading",
                    background=BG_CELL, foreground=FG_DIM,
                    font=("Microsoft YaHei UI", 9, "bold"))
    style.map("Treeview", background=[("selected", BG_ACTIVE)],
              foreground=[("selected", FG_ACCENT)])
    style.map("Treeview.Heading",
              background=[("active", BG_CELL_ALT)],
              foreground=[("active", FG_ACCENT)])
    # 下拉框 / 滚动条适配（学生积分模块使用）
    style.configure("TCombobox",
                    fieldbackground=BG_PANEL, background=BG_CELL,
                    foreground=FG_TEXT, arrowcolor=FG_DIM,
                    bordercolor=BORDER, lightcolor=BG_PANEL, darkcolor=BG_PANEL,
                    insertcolor=FG_TEXT)
    style.map("TCombobox",
              fieldbackground=[("readonly", BG_PANEL)],
              foreground=[("readonly", FG_TEXT)],
              background=[("readonly", BG_CELL), ("active", BG_CELL_ALT)],
              selectbackground=[("readonly", BG_PANEL)],
              selectforeground=[("readonly", FG_TEXT)])
    style.configure("Vertical.TScrollbar",
                    background=BG_CELL, troughcolor=BG_MAIN,
                    bordercolor=BG_MAIN, arrowcolor=FG_DIM)
    root.option_add("*TCombobox*Listbox.background", BG_PANEL)
    root.option_add("*TCombobox*Listbox.foreground", FG_TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", BG_ACTIVE)
    root.option_add("*TCombobox*Listbox.selectForeground", FG_ACCENT)
