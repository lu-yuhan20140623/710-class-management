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


def _patch_simpledialog_zh():
    """Tk 自带的 simpledialog 按钮写死为英文 OK/Cancel，统一替换为中文。"""
    try:
        from tkinter import simpledialog
    except Exception:
        return
    if getattr(simpledialog.Dialog, "_zh_buttonbox", False):
        return

    def buttonbox(self):
        box = tk.Frame(self)
        w = tk.Button(box, text="确定", width=10, command=self.ok, default=tk.ACTIVE)
        w.pack(side=tk.LEFT, padx=5, pady=5)
        w = tk.Button(box, text="取消", width=10, command=self.cancel)
        w.pack(side=tk.LEFT, padx=5, pady=5)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)
        box.pack()

    simpledialog.Dialog.buttonbox = buttonbox
    simpledialog.Dialog._zh_buttonbox = True


_patch_simpledialog_zh()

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
    """让表格列宽随控件宽度按比例分配，且任何列都不窄于表头文字。

    spec = [(列名, 相对宽度), ...]；最小宽度按 DPI 缩放，表头文字宽度（含内边距）作为硬下限，
    避免「小组专项」这类较长的表头被截断；其余宽度再按相对比例分配。
    """
    ratios = [(col, max(1.0, float(w))) for col, w in spec]
    total = sum(w for _, w in ratios) or 1.0
    try:
        k = dpi_scale(tree)
    except Exception:
        k = 1.0
    base_min = max(1, int(round(min_width * k)))
    head_min = {}
    try:
        style = ttk.Style(tree)
        st_name = str(tree.cget("style") or "Treeview")
        font_spec = (style.lookup(f"{st_name}.Heading", "font")
                     or style.lookup("Treeview.Heading", "font")
                     or "TkHeadingFont")
        hfont = tkfont.Font(root=tree, font=font_spec)
        pad = max(16, int(round(12 * k)))
        for col, _ in ratios:
            txt = str(tree.heading(col, "text") or "")
            head_min[col] = hfont.measure(txt) + pad
    except Exception:
        head_min = {}

    def apply(_event=None):
        try:
            avail = max(len(ratios) * base_min, tree.winfo_width() - 4)
        except tk.TclError:
            return
        needs = {col: max(base_min, head_min.get(col, 0)) for col, _ in ratios}
        need_total = sum(needs.values())
        extra = max(0, avail - need_total)
        for col, w in ratios:
            width = needs[col] + int(extra * w / total)
            tree.column(col, width=max(needs[col], width), stretch=True)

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


def center_window(win: tk.Toplevel, parent, width: int, height: int, auto: bool = True,
                  scale: bool = True):
    """把弹窗居中到父窗口，按 DPI 放大，并按内容实际需要的最小尺寸放大（避免高 DPI 下裁切）。

    width/height 传逻辑像素（96 DPI 基准）；scale=False 时视为已按 DPI 换算好的物理像素。
    """
    try:
        if scale:
            k = dpi_scale(win)
            width = int(round(width * k))
            height = int(round(height * k))
    except Exception:
        pass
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


# ===================== 运行时主题切换（全界面浅色 / 深色） =====================
_TOKEN_KEYS = {
    "BG_MAIN": "bg_window",
    "BG_PANEL": "bg_panel",
    "BG_CELL": "bg_cell",
    "BG_CELL_ALT": "bg_hover",
    "BG_IN_CLASS": "accent",
    "BG_ACTIVE": "accent_soft",
    "BG_COUNTING": "warn_soft",
    "BG_PREBELL": "warn_soft",
    "BG_DANGER": "danger",
    "BG_DANGER_SOFT": "danger_soft",
    "FG_TEXT": "text_primary",
    "FG_DIM": "text_secondary",
    "FG_ACCENT": "accent",
    "FG_WARN": "warn",
    "FG_PREBELL": "warn",
    "FG_DANGER": "danger",
    "FG_OK": "success",
    "FG_SUBJECT": "success",
    "FG_ON_PRIMARY": "text_on_accent",
    "BORDER": "border",
}

_COLOR_OPTS = (
    "bg", "fg", "activebackground", "activeforeground", "disabledforeground",
    "selectcolor", "selectbackground", "selectforeground", "highlightbackground",
    "highlightcolor", "insertbackground", "buttonbackground", "disabledbackground",
)


def _set_token_globals(theme):
    g = globals()
    for name, key in _TOKEN_KEYS.items():
        g[name] = theme[key]
    g["_THEME"] = theme
    g["BTN_PRIMARY_HOVER"] = _tokens.blend(theme["accent"], "#000000", 0.16)
    g["BTN_DANGER_HOVER"] = _tokens.blend(theme["danger"], "#000000", 0.16)


def _build_color_map(prev, new) -> dict:
    cmap = {}

    def add(a, b):
        if not isinstance(a, str) or not isinstance(b, str):
            return
        a, b = a.upper(), b.upper()
        if a != b:
            cmap[a] = b

    for key, old in prev.c.items():
        if key in new.c:
            add(old, new.c[key])
    # 由 Token 派生的混合色（按钮悬停、设置页禁用文字、开关轨道、卡片闪烁）也一并映射
    add(_tokens.blend(prev["accent"], "#000000", 0.16),
        _tokens.blend(new["accent"], "#000000", 0.16))
    add(_tokens.blend(prev["danger"], "#000000", 0.16),
        _tokens.blend(new["danger"], "#000000", 0.16))
    for ratio in (0.36, 0.58):
        add(_tokens.blend(prev["bg_panel"], prev["text_secondary"], ratio),
            _tokens.blend(new["bg_panel"], new["text_secondary"], ratio))
    add("#d4a017" if prev.mode == "dark" else "#FBE3B6",
        "#d4a017" if new.mode == "dark" else "#FBE3B6")
    return cmap


def _patch_modules(cmap: dict, theme):
    """把其他模块里按值保存的主题色常量同步成新主题，保证之后新建的窗口也是新配色。"""
    import sys
    skip = {id(sys.modules.get(__name__)), id(sys.modules.get("view.ui_tokens"))}
    for mod in list(sys.modules.values()):
        if mod is None or id(mod) in skip:
            continue
        try:
            d = vars(mod)
        except Exception:
            continue
        for key, val in list(d.items()):
            if not isinstance(val, str):
                continue
            nv = cmap.get(val.upper())
            if nv:
                try:
                    setattr(mod, key, nv)
                except Exception:
                    pass
    charts = sys.modules.get("view.charts")
    if charts is not None:
        try:
            charts.PALETTE = (charts._PALETTE_DARK if theme.mode == "dark"
                              else charts._PALETTE_LIGHT)
        except Exception:
            pass


def _map_color(value, cmap):
    if not isinstance(value, str) or not value.startswith("#"):
        return None
    return cmap.get(value.upper())


def _recolor_ttk_widget(w, cmap):
    try:
        style = ttk.Style(w)
        cls_name = w.winfo_class()
        st = str(w.cget("style") or cls_name)
    except Exception:
        return
    names = [st]
    if cls_name in ("Treeview", "Heading"):
        names.append(st + ".Heading")
    seen = set()
    opts = ("background", "foreground", "fieldbackground", "bordercolor",
            "lightcolor", "darkcolor", "arrowcolor", "troughcolor")
    for name in names:
        if not name or name in seen:
            continue
        seen.add(name)
        for opt in opts:
            try:
                cur = style.lookup(name, opt)
            except Exception:
                continue
            nv = _map_color(cur, cmap)
            if nv:
                try:
                    style.configure(name, **{opt: nv})
                except Exception:
                    pass
        try:
            mp = style.map(name) or {}
        except Exception:
            mp = {}
        for opt, states in mp.items():
            if opt not in opts:
                continue
            new_states = []
            changed = False
            for st_name, val in states:
                if isinstance(val, (list, tuple)):
                    vals = list(val)
                    any_m = False
                    for i, v in enumerate(vals):
                        nv = _map_color(v, cmap) if isinstance(v, str) else None
                        if nv:
                            vals[i] = nv
                            any_m = True
                    if any_m:
                        changed = True
                    new_states.append((st_name, tuple(vals)))
                else:
                    nv = _map_color(val, cmap) if isinstance(val, str) else None
                    if nv:
                        changed = True
                        new_states.append((st_name, nv))
                    else:
                        new_states.append((st_name, val))
            if changed:
                try:
                    style.map(name, **{opt: new_states})
                except Exception:
                    pass


def _recolor_tree(w, cmap):
    try:
        if not w.winfo_exists():
            return
    except Exception:
        return
    if isinstance(w, ttk.Widget):
        _recolor_ttk_widget(w, cmap)
    else:
        for opt in _COLOR_OPTS:
            try:
                cur = w.cget(opt)
            except Exception:
                continue
            nv = _map_color(cur, cmap)
            if nv:
                try:
                    w.configure(**{opt: nv})
                except Exception:
                    try:
                        tk.Widget.configure(w, **{opt: nv})
                    except Exception:
                        pass
    if isinstance(w, tk.Canvas):
        try:
            for item in w.find_all():
                for opt in ("fill", "outline"):
                    try:
                        cur = w.itemcget(item, opt)
                    except Exception:
                        continue
                    nv = _map_color(cur, cmap)
                    if nv:
                        try:
                            w.itemconfig(item, **{opt: nv})
                        except Exception:
                            pass
        except Exception:
            pass
    if hasattr(w, "_parent_bg"):
        nv = _map_color(getattr(w, "_parent_bg", None), cmap)
        if nv:
            try:
                w._parent_bg = nv
            except Exception:
                pass
    opt_dict = getattr(w, "_opt", None)
    if isinstance(opt_dict, dict):
        for key in ("bg", "fg", "activebackground", "activeforeground",
                    "disabledforeground"):
            nv = _map_color(opt_dict.get(key), cmap)
            if nv:
                opt_dict[key] = nv
    cname = type(w).__name__
    try:
        if cname == "RoundedButton":
            # 圆角按钮 Canvas 的底色应等于父容器底色（cget("bg") 返回的是按钮填充色）
            try:
                pbg = w.master.cget("bg")
            except Exception:
                pbg = _tokens.get_theme()["bg_window"]
            try:
                tk.Widget.configure(w, bg=pbg)
            except Exception:
                pass
            w._draw()
        elif cname in ("ChoiceChip", "ToggleSwitch"):
            w._draw()
        elif cname == "RoundedFrame":
            w._draw_bg()
    except Exception:
        pass
    try:
        children = w.winfo_children()
    except Exception:
        children = []
    for child in children:
        _recolor_tree(child, cmap)


def apply_theme(theme=None):
    """切换整个应用的主题（浅色 / 深色）。

    1. 更新 ui_theme 的配色常量；
    2. 同步已导入模块中的主题色常量（新建窗口直接使用新配色）；
    3. 重建 ttk 主题与圆角 Tab；
    4. 遍历所有已打开的 Tk 窗口，把控件与 Canvas 颜色映射成新主题色。
    """
    new = theme or _tokens.get_theme()
    prev = _THEME
    if prev.c == new.c:
        _set_token_globals(new)
        return new
    cmap = _build_color_map(prev, new)
    _set_token_globals(new)
    _patch_modules(cmap, new)
    roots = []
    try:
        r = tk._default_root
        if r is not None and r.winfo_exists():
            roots.append(r)
    except Exception:
        pass
    for r in roots:
        try:
            _apply_ttk_theme(r)
        except Exception as exc:
            print(f"[主题] ttk 样式刷新失败：{exc}")
    for r in roots:
        try:
            _recolor_tree(r, cmap)
        except Exception as exc:
            print(f"[主题] 控件配色刷新失败：{exc}")
    return new
