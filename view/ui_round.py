"""标准 Tk 控件的连续曲率圆角化层（统一 ui_tokens 的超椭圆圆角算法）。

问题：Tkinter 原生 tk.Button / tk.Frame 是直角矩形，无法直接设置圆角；
若逐个窗口手工替换控件，改动面大且易破坏原有布局与引用。

做法：提供与原生控件 API 兼容的 RoundedButton / RoundedFrame，
在 ui_theme 导入时一次性安装（install()），把 tk.Button / tk.Frame
替换为圆角版本。所有旧窗口无需改动即可获得与新界面一致的圆角，
圆角曲线统一使用 ui_tokens.squircle_polygon（弧率逐渐增加，非 1/4 圆弧）。

只影响外观，不改变任何业务逻辑、按键/密钥逻辑或布局方式。
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont

from view import ui_tokens as T

_ORIG_BUTTON = tk.Button
_ORIG_FRAME = tk.Frame
_INSTALLED = False

# tk.Button 常见选项（含别名归一）
_ALIAS = {
    "background": "bg", "foreground": "fg",
    "borderwidth": "bd",
}
_BUTTON_DEFAULTS = {
    "text": "", "textvariable": None, "command": None,
    "bg": "", "fg": "", "activebackground": "", "activeforeground": "",
    "disabledforeground": "", "font": (T.FONT_FAMILY, 10),
    "padx": 12, "pady": 5, "state": "normal", "cursor": "hand2",
    "width": None, "height": None, "anchor": "center", "justify": "center",
    "wraplength": 0, "image": None, "compound": "center",
    "relief": "flat", "bd": 0, "highlightthickness": 0,
    "takefocus": 0, "underline": -1, "default": "normal",
}


def _parent_bg(master):
    """取父容器背景色，作为圆角按钮 Canvas 的底色以无缝融合。"""
    try:
        return master.cget("bg")
    except Exception:
        try:
            return T.get_theme()["bg_window"]
        except Exception:
            return "#F3F7FD"


class RoundedButton(tk.Canvas):
    """与 tk.Button 兼容的连续曲率圆角按钮。

    支持 pack / grid / place / bind / winfo_* / config / configure / cget /
    invoke / flash 等常用接口，圆角半径随高度自适应，使用超椭圆曲线。
    """

    def __init__(self, master=None, cnf=None, **kw):
        d = dict(cnf or {})
        d.update(kw)
        for k in list(d):
            k2 = _ALIAS.get(k, k)
            if k2 is not d.get(k) and k2 != k:
                d[k2] = d.pop(k)
        opt = dict(_BUTTON_DEFAULTS)
        opt.update({k: v for k, v in d.items() if k in opt})
        # 其余未知/仅 Canvas 的选项忽略，避免 Tk 报错
        self._opt = opt
        self._hover = False
        self._pressed = False
        self._var_trace = None
        super().__init__(master, bd=0, highlightthickness=0,
                         takefocus=opt["takefocus"], bg=_parent_bg(master))
        self._bind_var()
        self._sync_size()
        self._bind_events()
        self._draw()

    # ---------- 变量名与事件 ----------
    def _bind_var(self):
        var = self._opt.get("textvariable")
        if var is not None:
            try:
                self._var_trace = var.trace_add("write", lambda *a: self._draw())
            except Exception:
                self._var_trace = None

    def _sync_cursor(self):
        try:
            cur = "" if self._opt["state"] == "disabled" else (self._opt["cursor"] or "")
            tk.Canvas.configure(self, cursor=cur)
        except Exception:
            pass

    def _bind_events(self):
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Return>", lambda e: self.invoke())
        self.bind("<KP_Enter>", lambda e: self.invoke())

    def _set_hover(self, flag):
        if self._opt["state"] == "disabled":
            return
        self._hover = flag
        self._draw()

    def _on_press(self, _event=None):
        if self._opt["state"] != "disabled":
            self._pressed = True
            self._draw()

    def _on_release(self, _event=None):
        was = self._pressed
        self._pressed = False
        self._draw()
        if was and self._opt["state"] != "disabled":
            self.invoke()

    def invoke(self):
        """与 tk.Button.invoke 一致：执行绑定命令。"""
        if self._opt["state"] == "disabled":
            return
        cmd = self._opt.get("command")
        if cmd:
            cmd()

    def flash(self):
        self._hover = not self._hover
        self._draw()
        self.after(80, lambda: (setattr(self, "_hover", not self._hover), self._draw()))

    # ---------- 尺寸与绘制 ----------
    def _text(self):
        var = self._opt.get("textvariable")
        if var is not None:
            try:
                return str(var.get())
            except Exception:
                pass
        return str(self._opt.get("text") or "")

    def _wrapped_lines(self, font, text: str, wrap_w: float) -> list[str]:
        """按可用像素宽度模拟换行，供 wraplength 生效时计算控件高度。"""
        result = []
        for para in (text.split("\n") or [""]):
            if not para:
                result.append("")
                continue
            cur = ""
            for ch in para:
                if cur and font.measure(cur + ch) > wrap_w:
                    result.append(cur)
                    cur = ch
                else:
                    cur += ch
            result.append(cur)
        return result or [""]

    def _sync_size(self):
        try:
            font = tkfont.Font(root=self, font=self._opt["font"])
        except Exception:
            font = tkfont.Font(root=self, family=T.FONT_FAMILY, size=10)
        text = self._text()
        try:
            wrap_w = float(self._opt.get("wraplength") or 0)
        except (TypeError, ValueError):
            wrap_w = 0.0
        if wrap_w > 0:
            lines = self._wrapped_lines(font, text, wrap_w)
        else:
            lines = text.split("\n") or [""]
        tw = max(font.measure(line) for line in lines)
        try:
            th = font.metrics("linespace") * len(lines)
        except Exception:
            base = max(12, int(self._opt["font"][1] * 1.4) if isinstance(self._opt["font"], tuple) else 14)
            th = base * len(lines)
        wopt = self._opt.get("width")
        if wopt:
            tw = max(tw, float(wopt) * max(1, font.measure("0")))
        px = int(tw + 2 * int(self._opt["padx"]) + 8)
        py = int(th + 2 * int(self._opt["pady"]) + 8)
        if self._opt.get("height"):
            py = max(py, int(self._opt["height"]))
        tk.Canvas.configure(self, width=max(24, px), height=max(20, py))

    def _colors(self):
        t = T.get_theme()
        o = self._opt
        bg = o["bg"] or t["bg_cell"]
        fg = o["fg"] or t["text_primary"]
        if o["state"] == "disabled":
            return T.blend(bg, t["bg_window"], 0.45), (o["disabledforeground"] or t["text_muted"])
        if self._hover or self._pressed:
            abg = o["activebackground"]
            if not abg:
                abg = T.blend(bg, "#FFFFFF", 0.10) if t.mode == "light" else T.blend(bg, "#000000", 0.14)
            afg = o["activeforeground"] or fg
            return abg, afg
        return bg, fg

    def _draw(self):
        if not self.winfo_exists():
            return
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 4:
            return
        fill, fg = self._colors()
        k = T.dpi_scale(self)
        r = min(T.s(12, k), h * 0.42, w * 0.42)
        self.delete("all")
        T.rounded_rect(self, 1, 1, w - 2, h - 2, r, fill=fill)
        text = self._text()
        if text:
            try:
                wrap_w = float(self._opt.get("wraplength") or 0)
            except (TypeError, ValueError):
                wrap_w = 0.0
            justify = self._opt.get("justify") or "center"
            if isinstance(justify, int):
                justify = {0: "left", 1: "right", 2: "center"}.get(justify, "center")
            self.create_text(w / 2, h / 2, text=text, font=self._opt["font"],
                             fill=fg, anchor="center", justify=justify,
                             width=(wrap_w if wrap_w > 0 else 0))

    # ---------- 兼容 config / configure / cget ----------
    def configure(self, cnf=None, **kw):
        if cnf is None and not kw:
            return self.cget("text")
        d = dict(cnf or {})
        d.update(kw)
        for key in list(d):
            key2 = _ALIAS.get(key, key)
            if key2 != key:
                d[key2] = d.pop(key)
        opt_changed = False
        for key, val in d.items():
            if key == "state":
                opt_changed = True
                self._opt[key] = val
            elif key in self._opt:
                opt_changed = True
                self._opt[key] = val
                if key == "textvariable":
                    self._bind_var()
            else:
                super().configure(**{key: val})
        if opt_changed:
            self._sync_cursor()
            self._sync_size()
            self._draw()
        return None

    config = configure

    def cget(self, key):
        key2 = _ALIAS.get(key, key)
        if key2 in self._opt:
            return self._opt[key2]
        return super().cget(key)

    def keys(self):
        return list(self._opt) + list(super().keys())


class RoundedFrame(tk.Frame):
    """与 tk.Frame 兼容的连续曲率圆角容器。

    仅在显式设置 bg/background 时，于子控件下层放置一张圆角背景 Canvas；
    几乎铺满父容器时自动退化为直角，避免窗口四角露出底色。
    """

    def __init__(self, master=None, cnf=None, **kw):
        d = dict(cnf or {})
        d.update(kw)
        has_bg = ("bg" in d or "background" in d)
        self._round_radius = d.pop("round_radius", None)
        self._round_bg_canvas = None
        # 把原生矩形描边交给圆角 Canvas 绘制，消除卡片四角的直角边线
        self._round_outline = ""
        try:
            ht = int(d.get("highlightthickness", 0) or 0)
            if ht > 0:
                self._round_outline = d.get("highlightbackground", "") or ""
                d["highlightthickness"] = 0
        except Exception:
            pass
        _ORIG_FRAME.__init__(self, master, d)
        if has_bg or self._round_outline:
            try:
                # Canvas 底色必须是父容器底色，这样圆角外的缺口才露出父底色；
                # 卡片色只画在超椭圆多边形内部，否则整个矩形 Canvas 会把圆角填平。
                cv = tk.Canvas(self, bd=0, highlightthickness=0,
                               takefocus=0, bg=_parent_bg(self.master))
                cv._ui_round_bg = True
                cv.place(x=0, y=0, relwidth=1, relheight=1)
                self._round_bg_canvas = cv
                self.bind("<Configure>", lambda e: self._draw_bg())
            except Exception:
                self._round_bg_canvas = None

    def _draw_bg(self):
        cv = self._round_bg_canvas
        if cv is None or not self.winfo_exists():
            return
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 4:
            return
        bg = self.cget("bg")
        cv.configure(bg=_parent_bg(self.master))
        cv.delete("all")
        # 完全铺满父容器（窗口根/布局容器）：不画圆角，避免窗口四角露出底色
        try:
            pw, ph = self.master.winfo_width(), self.master.winfo_height()
            if pw > 4 and ph > 4 and w >= pw - 4 and h >= ph - 4:
                cv.create_rectangle(0, 0, w, h, fill=bg, outline=self._round_outline)
                return
        except Exception:
            pass
        k = T.dpi_scale(self)
        r = self._round_radius
        if r is None:
            r = min(T.s(14, k), w * 0.22, h * 0.32)
        r = max(0.0, min(float(r), w / 2, h / 2))
        T.rounded_rect(cv, 0.5, 0.5, w - 1, h - 1, r, fill=bg,
                       outline=self._round_outline, width=1 if self._round_outline else 0)

    def winfo_children(self):
        """对外隐藏内部圆角背景 Canvas，避免影响调用方的子控件遍历。"""
        return [c for c in super().winfo_children()
                if not getattr(c, "_ui_round_bg", False)]

    def configure(self, cnf=None, **kw):
        res = _ORIG_FRAME.configure(self, cnf, **kw)
        if cnf is not None or kw:
            self._draw_bg()
        return res

    config = configure


class ChoiceChip(tk.Canvas):
    """选中高亮的圆角选项（单选胶囊 / 多选复选行）。

    - 单选（toggle=False）：variable.get() == value 时选中，点击写入 value；
    - 多选（toggle=True）：variable 为布尔变量，选中时高亮并显示「✔ 」，点击取反。
    选中态填充主色 + 白字；未选为淡蓝胶囊；禁用态整体灰化。
    """

    def __init__(self, master=None, text="", variable=None, value=True,
                 command=None, font=(T.FONT_FAMILY, 10), bg=None,
                 padx=12, pady=6, anchor="center", toggle=False, **kw):
        self._text = str(text)
        self._var = variable
        self._value = value
        self._cmd = command
        self._toggle = toggle
        self._state = tk.NORMAL
        self._hover = False
        self._anchor = anchor
        self._parent_bg = bg or _parent_bg(master)
        try:
            self._k = T.dpi_scale(master) if master is not None else 1.0
        except Exception:
            self._k = 1.0
        try:
            self._font = tkfont.Font(root=master, font=font)
        except Exception:
            self._font = tkfont.Font(root=master, family=T.FONT_FAMILY, size=10)
        try:
            self._sel_font = tkfont.Font(root=master, font=font)
        except Exception:
            self._sel_font = self._font
        self._pad_x = max(6, int(round(padx * self._k)))
        self._pad_y = max(3, int(round(pady * self._k)))
        tw = max(self._font.measure(self._text), self._sel_font.measure(self._text))
        if toggle:
            tw = max(tw, self._sel_font.measure("✔ " + self._text),
                     self._font.measure("✔ " + self._text))
        try:
            th = max(self._font.metrics("linespace"), self._sel_font.metrics("linespace"))
        except Exception:
            th = 20
        self._w_req = tw + 2 * self._pad_x
        self._h_req = th + 2 * self._pad_y
        super().__init__(master, width=self._w_req, height=self._h_req,
                         bg=self._parent_bg, highlightthickness=0, bd=0,
                         cursor="hand2", **kw)
        self._trace = None
        self._bind_var()
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", lambda e: self._on_click())
        self._draw()

    def _bind_var(self):
        var = self._var
        if var is None:
            return
        try:
            self._trace = var.trace_add("write", lambda *a: self._draw())
        except Exception:
            self._trace = None

    def _selected(self):
        var = self._var
        if var is None:
            return False
        try:
            cur = var.get()
        except Exception:
            return False
        if self._toggle:
            return bool(cur) == bool(self._value)
        return cur == self._value

    def _set_hover(self, flag):
        if self._state == tk.DISABLED:
            return
        self._hover = flag
        self._draw()

    def _on_click(self, _event=None):
        if self._state == tk.DISABLED or self._var is None:
            return
        try:
            if self._toggle:
                self._var.set(not self._selected())
            else:
                self._var.set(self._value)
        except Exception:
            return
        if self._cmd:
            self._cmd()

    def set_enabled(self, enabled: bool):
        self._state = tk.NORMAL if enabled else tk.DISABLED
        try:
            tk.Canvas.configure(self, cursor="hand2" if enabled else "")
        except Exception:
            pass
        self._draw()

    def _palette(self):
        """按选项所在面板的明暗取同一套 Token，避免切换主题设置时局部配色跳变。"""
        try:
            r, g, b = T.hex_to_rgb(self._parent_bg)
            light = (r * 299 + g * 587 + b * 114) / 1000 >= 128
        except Exception:
            light = True
        return T.LIGHT if light else T.DARK

    def _draw(self):
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        t = self._palette()
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 4 or h <= 4:
            w, h = self._w_req, self._h_req
        disabled = self._state == tk.DISABLED
        sel = self._selected()
        if disabled:
            if sel:
                fill = T.blend(self._parent_bg, t["accent"], 0.34)
                fg = t["text_muted"]
            else:
                fill = T.blend(self._parent_bg, t["bg_hover"], 0.55)
                fg = t["text_muted"]
        elif sel:
            fill = T.blend(t["accent"], "#FFFFFF", 0.08) if self._hover else t["accent"]
            fg = t["text_on_accent"]
        else:
            fill = t["bg_hover"] if self._hover else t["bg_cell"]
            fg = t["text_primary"]
        self.delete("all")
        r = min(h / 2.0, T.s(14, self._k))
        T.rounded_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, r, fill=fill)
        text = self._text
        if self._toggle and sel:
            text = "✔ " + text
        font = self._sel_font if sel else self._font
        if self._anchor == "w":
            self.create_text(self._pad_x, h / 2, text=text, font=font,
                             fill=fg, anchor="w")
        else:
            self.create_text(w / 2, h / 2, text=text, font=font,
                             fill=fg, anchor="center")


# 缓存 PhotoImage 引用，防止被 GC 回收导致 Tab 变空白
_TAB_IMAGES = {}
# 每次应用主题使用新的元素名，便于切换深浅色时替换圆角 Tab 贴图
_TAB_ELEMENT_SEQ = 0


def apply_rounded_tabs(style, root, theme=None):
    """把 ttk.Notebook 的 Tab 换成「半个圆角矩形」（顶部两角连续曲率圆角、底部直角）。

    用 PIL 按 ui_tokens.top_round_polygon 生成 9-slice 图片，注册为自定义 ttk 元素，
    横向可随标签文字拉伸而圆角不失真。设置、时间表编辑、成长档案等所有 Notebook 共用。
    """
    try:
        from PIL import Image, ImageDraw, ImageTk
    except ImportError:
        return False
    t = theme or T.get_theme()
    k = T.dpi_scale(root)
    try:
        base_ls = tkfont.Font(root=root, font=(T.FONT_FAMILY, 10)).metrics("linespace")
    except Exception:
        base_ls = int(20 * k)
    try:
        sel_ls = tkfont.Font(root=root, font=(T.FONT_FAMILY, 11, "bold")).metrics("linespace")
    except Exception:
        sel_ls = int(round(base_ls * 1.15))
    line_h = max(base_ls, sel_ls)
    pad_x = 14
    # 选中标签放大后仍要留够上下空间，避免文字贴边/裁切
    pad_y = max(4, int(round(line_h * 0.17)))
    h = line_h + 2 * pad_y + 2
    r = min(T.s(10, k), h * 0.42)
    # 内容区略微下移，抵消汉字字形在行盒中偏上的视觉差
    top_inset = max(2, int(round(line_h * 0.21)))
    # 9-slice 左右固定区只需容纳顶部圆角；中间平直区可横向拉伸，避免撑宽窗口
    margin = int(r + max(1, k))
    w = 2 * margin + int(24 * k)
    border_color = t["border"]
    states = {
        "normal": (t["bg_cell"], border_color),
        "selected": (t["bg_panel"], border_color),
        "active": (t["bg_hover"], border_color),
    }
    imgs = {}
    for name, (fill, outline) in states.items():
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        pts = T.top_round_polygon(0, 0, w - 1, h - 1, r, steps=max(24, int(24 * k)))
        flat = [(pts[i], pts[i + 1]) for i in range(0, len(pts), 2)]
        dr.polygon(flat, fill=fill)
        lw = max(1, int(round(k)))
        # 仅画顶边与左右两侧描边；底边保持干净，选中态与内容面板无缝衔接
        dr.line(flat, fill=outline, width=lw)
        if name == "selected":
            dr.line([(0, h - 1), (w - 1, h - 1)], fill=fill, width=lw + 1)
        else:
            dr.line([(0, h - 1), (w - 1, h - 1)], fill=outline, width=lw)
        imgs[name] = ImageTk.PhotoImage(im, master=root)
    _TAB_IMAGES[id(root)] = imgs

    try:
        global _TAB_ELEMENT_SEQ
        _TAB_ELEMENT_SEQ += 1
        el_name = f"RoundTop{_TAB_ELEMENT_SEQ}.Tab"
        style.configure("TNotebook", background=t["bg_window"], borderwidth=0,
                        tabmargins=(6, 4, 0, 0))
        style.configure("TNotebook.Tab", padding=(pad_x, pad_y),
                        font=(T.FONT_FAMILY, 10))
        style.element_create(
            el_name, "image",
            imgs["normal"],
            ("selected", imgs["selected"]),
            ("active", imgs["active"]),
            ("selected", "active", imgs["selected"]),
            border=(margin, top_inset, margin, 0), sticky="nsew",
        )
        style.layout("TNotebook.Tab", [
            (el_name, {"sticky": "nswe", "children": [
                ("Notebook.label", {"side": "top", "sticky": "nswe"})
            ]})
        ])
        style.map("TNotebook.Tab",
                  foreground=[("selected", t["accent"])],
                  font=[("selected", (T.FONT_FAMILY, 11, "bold"))])
        return True
    except Exception as exc:
        print(f"[ui_round] 圆角 Tab 应用失败，回退默认：{exc}")
        return False


def install():
    """一次性把 tk.Button / tk.Frame 替换为圆角版本（幂等）。"""
    global _INSTALLED
    if _INSTALLED:
        return
    tk.Button = RoundedButton
    tk.Frame = RoundedFrame
    _INSTALLED = True
