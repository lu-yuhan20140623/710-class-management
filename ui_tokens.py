"""
课程表 UI 设计 Token 与纯 Tkinter 自绘组件层（新风格）

配套设计规范：.workbuddy/skills/timetable-ui-design/references/ui-design-spec.md
视觉基准：    .workbuddy/skills/timetable-ui-design/assets/reference-teacher-ui.png

本模块为新增文件，不覆盖原有 ui.py / ui_theme.py / entry.py / hygiene.py。
提供：
  - 浅色 / 深色两套完整 Token 与 9 类科目色板
  - 启动时检测一次系统主题（Windows AppsUseLightTheme）
  - Canvas 自绘原语：圆角矩形、柔和阴影、渐变、胶囊、进度条
  - 标准 Windows 窗口外壳 WindowShell（普通标题栏、DPI 适配、关闭回调）
  - 独立按钮控件 RoundedButton

所有颜色/字号/圆角/间距均来自这里，业务界面禁止硬编码。
"""

from __future__ import annotations

import math
import os
import tkinter as tk
from tkinter import font as tkfont

# ========== 字体与尺度基准（96 DPI，实际按 dpi_scale 缩放） ==========
FONT_FAMILY = "Microsoft YaHei UI"
FONT_MONO = "Consolas"

FONT_SIZE = {
    "display": 40,       # 倒计时大号数字（收敛，避免过大压迫）
    "title": 18,         # 窗口标题
    "section": 15,       # 卡片标题
    "card_subject": 14,  # 科目名 / 倒计时主标题
    "clock": 15,         # 右侧时间
    "body": 12,          # 日期、副标题、榜单、按钮
    "caption": 10,       # 时间列、预备铃
    "micro": 9,          # 图例、提示
}

RADIUS = {
    "window": 20,
    "card": 18,
    "cell": 16,
    "button": 14,
    "pill": 999,
}

SPACING = {
    "pad_x": 24,
    "pad_y": 16,
    "card_gap": 14,
    "cell_gap": 7,
    "divider": 1,
}

# ========== 浅色 / 深色 Token（护眼柔和：低饱和莫兰迪 + 暖白底 + 柔和对比） ==========
LIGHT = {
    "bg_window": "#F4F3EF",       # 暖白底，替代冷白/纯白，长时间观看不刺眼
    "bg_panel": "#FCFBF8",        # 柔和卡片白
    "bg_cell": "#ECEAE4",         # 柔灰次级块
    "bg_hover": "#E2E0D8",
    "border": "#E6E3DB",          # 极淡暖灰描边
    "text_primary": "#444753",    # 柔和深灰，非纯黑
    "text_secondary": "#838793",
    "text_muted": "#A9ACB6",
    "text_on_accent": "#FCFBF8",
    "accent": "#6E8FBE",          # 柔和雾蓝，替代高饱和亮蓝
    "accent_soft": "#E6EDF6",
    "success": "#619B79",         # 柔和鼠尾草绿
    "success_soft": "#E4F0E8",
    "warn": "#C08B58",            # 柔和陶土橙
    "warn_soft": "#F6EDE0",
    "danger": "#C4706C",          # 柔和砖红
    "danger_soft": "#F7E9E7",
    "countdown_bg_top": "#5A6C88",     # 柔和雾蓝渐变，替代深蓝黑大色块
    "countdown_bg_bottom": "#6C7E9B",
    "countdown_text": "#FAF9F5",
    "countdown_text_dim": "#CFD7E4",
    "progress_from": "#93B4D8",
    "progress_to": "#8CC9AE",
    "progress_track": "#6E7E9B",
    "shadow": "#C8C5BC",          # 更淡更暖的阴影
    "traffic_red": "#E88982",
    "traffic_yellow": "#E8C27A",
    "traffic_green": "#8BC49B",
}

DARK = {
    "bg_window": "#24262E",       # 柔和深灰蓝，非纯黑
    "bg_panel": "#2D303A",
    "bg_cell": "#363A46",
    "bg_hover": "#414654",
    "border": "#3F4350",
    "text_primary": "#E3E3E9",    # 柔白，非纯白
    "text_secondary": "#A1A4B0",
    "text_muted": "#7B7E8B",
    "text_on_accent": "#24262E",
    "accent": "#8EACD6",          # 柔和雾蓝
    "accent_soft": "#34435D",
    "success": "#7AB795",
    "success_soft": "#2C4439",
    "warn": "#D2A06E",
    "warn_soft": "#4A3A2C",
    "danger": "#D58B87",
    "danger_soft": "#4A2E2E",
    "countdown_bg_top": "#2E3A50",     # 柔化深色渐变
    "countdown_bg_bottom": "#3A4863",
    "countdown_text": "#EFEEE9",
    "countdown_text_dim": "#B1BBCE",
    "progress_from": "#8EACD6",
    "progress_to": "#82C3A8",
    "progress_track": "#3F4C66",
    "shadow": "#111216",
    "traffic_red": "#E88982",
    "traffic_yellow": "#E8C27A",
    "traffic_green": "#8BC49B",
}

# 科目色板：低饱和莫兰迪，浅底柔字（护眼、密集排布也不刺眼）
# 格式：科目 -> (浅底, 浅字, 深底, 深字)
SUBJECTS = {
    "语文": ("#EFEAF3", "#8A76A6", "#3A3248", "#C7B4DC"),
    "数学": ("#E8EEF6", "#607FB0", "#2F3B50", "#A2BCE0"),
    "英语": ("#E7F1E9", "#5C9070", "#2C4335", "#96C9A8"),
    "生物": ("#EDF2E3", "#7A985A", "#37452C", "#B5CE8B"),
    "地理": ("#E4F0EF", "#5A928D", "#2B4442", "#96CBC5"),
    "历史": ("#F6ECE0", "#AE8356", "#47382A", "#DCB689"),
    "体育": ("#F6E8E3", "#B57864", "#48312B", "#DFA793"),
    "美术": ("#F3E8EE", "#A46E8A", "#44303C", "#D4A2BC"),
    "音乐": ("#F3E8EE", "#A46E8A", "#44303C", "#D4A2BC"),
    "道法": ("#E4F0EF", "#5A928D", "#2B4442", "#96CBC5"),
    "信息": ("#E8EEF6", "#607FB0", "#2F3B50", "#A2BCE0"),
    "物理": ("#E7EEF6", "#5D83AE", "#2D3B50", "#9BBBE0"),
    "化学": ("#F0E9F4", "#8B73A6", "#3A3048", "#C3AEDC"),
    "班会": ("#ECEAE4", "#7A7E8A", "#363A46", "#B9BDC8"),
    "选修课": ("#ECEAE4", "#7A7E8A", "#363A46", "#B9BDC8"),
    "劳动": ("#EDF2E3", "#7A985A", "#37452C", "#B5CE8B"),
}
SUBJECT_NEUTRAL = ("#ECEAE4", "#5A5E6B", "#363A46", "#D2D4DC")


class Theme:
    """当前主题：颜色字典 + 科目色查询。"""

    def __init__(self, mode: str):
        self.mode = mode
        self.c = dict(LIGHT if mode == "light" else DARK)

    def __getitem__(self, key: str) -> str:
        return self.c[key]

    def get(self, key: str, default: str = "") -> str:
        return self.c.get(key, default)

    def subject_colors(self, subject: str) -> tuple[str, str]:
        """返回 (底色, 文字色)；含斜杠的复合科目按第一段匹配，未命中回退 neutral。"""
        name = (subject or "").strip()
        first = name.split("/")[0]
        pair = SUBJECTS.get(name) or SUBJECTS.get(first) or SUBJECT_NEUTRAL
        return (pair[0], pair[1]) if self.mode == "light" else (pair[2], pair[3])


def detect_system_theme() -> str:
    """启动一次：读 Windows AppsUseLightTheme，返回 'light' 或 'dark'。"""
    if os.name == "nt":
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            )
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            winreg.CloseKey(key)
            return "dark" if int(value) == 0 else "light"
        except Exception:
            pass
    return "light"


def get_theme(mode: str | None = None) -> Theme:
    return Theme(mode or detect_system_theme())


# ========== DPI 与字体 ==========
# Tkinter 正数字号会再被 tk scaling 放大一次；记录当前 root 的 scaling，
# 让 fnt() 反算字号参数，使最终物理像素 = 基准字号 × k，与几何缩放 s() 严格同步。
_TK_SCALING = 1.0


def sync_dpi(root):
    """在启用 DPI 感知后调用一次，同步 tk scaling 供 fnt() 反算字号。"""
    global _TK_SCALING
    try:
        _TK_SCALING = max(1.0, float(root.tk.call("tk", "scaling")))
    except Exception:
        _TK_SCALING = 1.0


def dpi_scale(root) -> float:
    try:
        return max(1.0, root.winfo_fpixels("1i") / 96.0)
    except Exception:
        return 1.0


def s(value: float, k: float) -> int:
    """按 DPI 缩放尺寸。"""
    return max(1, int(round(value * k)))


def fnt(level: str, k: float, bold: bool = False, mono: bool = False,
        size: int | None = None) -> tuple:
    base = size if size is not None else FONT_SIZE[level]
    # 目标物理像素 = base * k；字号参数 = 目标 / _TK_SCALING
    px = max(1, int(round(base * k / _TK_SCALING)))
    family = FONT_MONO if mono else FONT_FAMILY
    return (family, px, "bold") if bold else (family, px)


# ========== 颜色工具 ==========
def hex_to_rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*[max(0, min(255, int(v))) for v in rgb])


def blend(c1: str, c2: str, ratio: float) -> str:
    """c1 向 c2 混合，ratio=0 取 c1，ratio=1 取 c2。"""
    a, b = hex_to_rgb(c1), hex_to_rgb(c2)
    return rgb_to_hex(tuple(a[i] * (1 - ratio) + b[i] * ratio for i in range(3)))


# ========== Canvas 绘制原语 ==========
# 连续曲率圆角（超椭圆 / squircle）指数 n：
#   n = 2 是标准 1/4 圆弧，曲率恒定、与直边相接处从 0 突变到 1/r（有折感）；
#   n > 2 时曲率从直边的 0 平滑增大、到角中部达到峰值、再平滑回落为 0（G2 连续），
#   即「弧率逐渐增加」，视觉上更柔和自然。n 取 4 兼顾圆润度与柔和过渡。
SQUIRCLE_EXP = 4.0


def squircle_polygon(x0, y0, x1, y1, r, steps=24, exponent=SQUIRCLE_EXP):
    """生成「连续曲率圆角」矩形顶点（非 1/4 圆弧拼接）。

    每个角取超椭圆（Lamé 曲线）的一个象限：
        u = r · |cos θ|^(2/n),  v = r · |sin θ|^(2/n),  θ ∈ [0, π/2]
    n>2 时角两端与直边相切且曲率为 0，向角内弧率逐渐增大再回落，
    无圆弧与直边之间的曲率突变。密采样多边形保证描边连续无失真。
    """
    x0, y0, x1, y1 = float(x0), float(y0), float(x1), float(y1)
    r = max(0.0, min(float(r), (x1 - x0) / 2, (y1 - y0) / 2))
    if r <= 0:
        return [x0, y0, x1, y0, x1, y1, x0, y1]
    p = 2.0 / exponent
    # (cx, cy, fx, fy, a0, a1)：角中心 + 符号 + 起止角，按顺时针闭合绕行
    corners = [
        (x0 + r, y0 + r, -1, -1, math.pi / 2, 0.0),       # 左上：顶边 → 左边
        (x0 + r, y1 - r, -1,  1, 0.0, math.pi / 2),       # 左下：左边 → 底边
        (x1 - r, y1 - r,  1,  1, math.pi / 2, 0.0),       # 右下：底边 → 右边
        (x1 - r, y0 + r,  1, -1, 0.0, math.pi / 2),       # 右上：右边 → 顶边
    ]
    pts = []
    for cx, cy, fx, fy, a0, a1 in corners:
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            u = r * (abs(math.cos(a)) ** p)
            v = r * (abs(math.sin(a)) ** p)
            pts.extend((cx + fx * u, cy + fy * v))
    return pts


# 兼容旧调用名：所有圆角绘制统一走连续曲率算法
rounded_polygon = squircle_polygon


def squircle_inset(d: float, r: float, exponent=SQUIRCLE_EXP) -> float:
    """距边缘 d 处，超椭圆圆角的水平/垂直内缩量（渐变带与圆角轮廓对齐）。"""
    if r <= 0 or d >= r:
        return 0.0
    t = (r - d) / r
    return r * (1.0 - (1.0 - t ** exponent) ** (1.0 / exponent))


def rounded_rect(canvas: tk.Canvas, x0, y0, x1, y1, r,
                 fill: str = "", outline: str = "", width: int = 1,
                 tags=()):
    """绘制连续曲率圆角矩形，返回 Canvas 对象 id。"""
    return canvas.create_polygon(
        squircle_polygon(x0, y0, x1, y1, r),
        fill=fill or "", outline=outline or "", width=width if outline else 0,
        smooth=False, tags=tags,
    )


def drop_shadow(canvas: tk.Canvas, x0, y0, x1, y1, r, theme: Theme, k: float,
                layers: int = 5):
    """多层半透明圆角叠加近似柔和外阴影（更淡更散，边缘无硬边）。"""
    base = theme["bg_window"]
    shadow = theme["shadow"]
    max_ratio = 0.06 if theme.mode == "light" else 0.18
    for i in range(layers, 0, -1):
        spread = s(1.6 * i, k)
        ratio = max_ratio * (1 - (i - 1) / max(1, layers)) / layers * 2.0
        color = blend(base, shadow, ratio)
        rounded_rect(canvas, x0 - spread, y0 - spread + s(2, k),
                     x1 + spread, y1 + spread + s(3, k), r + spread,
                     fill=color)


def gradient_rect(canvas: tk.Canvas, x0, y0, x1, y1, c1: str, c2: str,
                  horizontal: bool = False, r: float = 0, steps: int = 48):
    """线性渐变圆角矩形：逐条细带按圆角轮廓收窄，四角与渐变端点对齐无色差。"""
    x0, y0, x1, y1 = float(x0), float(y0), float(x1), float(y1)
    r = max(0.0, min(float(r), (x1 - x0) / 2, (y1 - y0) / 2))
    rounded_rect(canvas, x0, y0, x1, y1, r, fill=c1)
    if not horizontal:
        span = y1 - y0
        for i in range(steps):
            t0, t1 = i / steps, (i + 1) / steps
            ya, yb = y0 + span * t0, y0 + span * t1 + 1
            # 距上/下边缘小于 r 时按连续曲率圆角收窄左右
            d_top = max(0.0, ya - y0)
            d_bot = max(0.0, y1 - yb)
            inset = max(squircle_inset(d_top, r), squircle_inset(d_bot, r))
            canvas.create_rectangle(x0 + inset, ya, x1 - inset, yb,
                                    fill=blend(c1, c2, (t0 + t1) / 2), outline="")
    else:
        span = x1 - x0
        for i in range(steps):
            t0, t1 = i / steps, (i + 1) / steps
            xa, xb = x0 + span * t0, x0 + span * t1 + 1
            d_left = max(0.0, xa - x0)
            d_right = max(0.0, x1 - xb)
            inset = max(squircle_inset(d_left, r), squircle_inset(d_right, r))
            canvas.create_rectangle(xa, y0 + inset, xb, y1 - inset,
                                    fill=blend(c1, c2, (t0 + t1) / 2), outline="")


def progress_bar(canvas: tk.Canvas, x0, y0, x1, y1, ratio: float,
                 c1: str, c2: str, track: str, r: float = 4):
    """圆角进度条：轨道 + 渐变填充。"""
    r = min(r, (y1 - y0) / 2)
    rounded_rect(canvas, x0, y0, x1, y1, r, fill=track)
    ratio = max(0.0, min(1.0, ratio))
    filled = x0 + (x1 - x0) * ratio
    if filled - x0 > 1:
        gradient_rect(canvas, x0, y0, filled, y1, c1, c2,
                      horizontal=True, r=r, steps=max(4, int((filled - x0) / 3)))


def pill(canvas: tk.Canvas, x0, y0, x1, y1, text: str, bg: str, fg: str,
         font_tuple: tuple, dot: bool = False, dot_color: str = "",
         outline: str = "", tags=()):
    """胶囊标签；dot=True 时在文字左侧画小圆点（如「● 后台服务运行中」）。"""
    h = y1 - y0
    rounded_rect(canvas, x0, y0, x1, y1, h / 2, fill=bg, outline=outline, tags=tags)
    cx = (x0 + x1) / 2
    cy = (y0 + y1) / 2
    if dot:
        dr = max(2, h * 0.12)
        dot_x = x0 + h * 0.42
        canvas.create_oval(dot_x - dr, cy - dr, dot_x + dr, cy + dr,
                           fill=dot_color or fg, outline="", tags=tags)
        canvas.create_text((dot_x + x1) / 2 + dr / 2, cy, text=text,
                           font=font_tuple, fill=fg, anchor="center", tags=tags)
    else:
        canvas.create_text(cx, cy, text=text, font=font_tuple, fill=fg,
                           anchor="center", tags=tags)


# ========== 独立圆角按钮控件 ==========
class RoundedButton(tk.Canvas):
    """可单独使用的圆角按钮；style: primary / secondary。"""

    def __init__(self, parent, theme: Theme, k: float, text: str,
                 command=None, style: str = "primary", width: int = 120,
                 height: int = 40, radius: int | None = None, **kw):
        w, h = s(width, k), s(height, k)
        r = s(radius if radius is not None else RADIUS["button"], k)
        super().__init__(parent, width=w, height=h, bd=0, highlightthickness=0,
                         bg=theme["bg_window"], cursor="hand2", **kw)
        self._theme, self._k, self._r = theme, k, r
        self._cmd = command
        self._style = style
        self._text = text
        self._hover = False
        self._disabled = False
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", lambda e: self._on_click())
        self._draw()

    def _colors(self):
        t = self._theme
        if self._style == "primary":
            fill = t["accent"] if not self._hover else blend(t["accent"], "#FFFFFF", 0.12)
            return fill, t["text_on_accent"]
        fill = t["bg_cell"] if not self._hover else t["bg_hover"]
        return fill, t["text_primary"]

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width() or int(self["width"]), self.winfo_height() or int(self["height"])
        fill, fg = self._colors()
        if self._disabled:
            fill, fg = blend(self._theme["bg_cell"], self._theme["bg_window"], 0.4), self._theme["text_muted"]
        rounded_rect(self, 1, 1, w - 2, h - 2, self._r, fill=fill)
        self.create_text(w / 2, h / 2, text=self._text,
                         font=fnt("body", self._k, bold=True), fill=fg, anchor="center")

    def _set_hover(self, flag: bool):
        if self._disabled:
            return
        self._hover = flag
        self._draw()

    def _on_click(self):
        if not self._disabled and self._cmd:
            self._cmd()

    def config_text(self, text: str):
        self._text = text
        self._draw()

    def set_enabled(self, enabled: bool):
        self._disabled = not enabled
        self.configure(cursor="" if self._disabled else "hand2")
        self._draw()


# ========== 标准窗口外壳 ==========
class WindowShell:
    """标准 Windows 窗口外壳：系统标题栏 + 自绘内容容器。

    使用系统原生标题栏（可拖动 / 缩放 / 最小化 / 最大化 / 关闭），
    仅内容区采用 ui_tokens 的双主题自绘风格。

    用法：
        shell = WindowShell(root, theme, k, title="课程表 · 七年级10班",
                            on_close=...)
        shell.build()
        content = shell.content  # 往里放页面内容
    """

    def __init__(self, root: tk.Tk | tk.Toplevel, theme: Theme, k: float,
                 title: str, on_close=None):
        self.root = root
        self.theme = theme
        self.k = k
        self.title = title
        self.on_close = on_close
        self.outer = None
        self.content = None

    def apply_theme(self, theme: Theme):
        """切换主题时同步窗口与内容容器配色。"""
        self.theme = theme
        t = theme
        self.root.configure(bg=t["bg_window"])
        if self.outer:
            self.outer.configure(bg=t["bg_window"])
        if self.content:
            self.content.configure(bg=t["bg_window"])

    def build(self):
        t = self.theme
        root = self.root
        root.title(self.title)
        root.configure(bg=t["bg_window"])
        if self.on_close:
            root.protocol("WM_DELETE_WINDOW", lambda: self.close())
        outer = tk.Frame(root, bg=t["bg_window"], bd=0, highlightthickness=0)
        outer.pack(fill=tk.BOTH, expand=True)
        self.outer = outer
        self.content = tk.Frame(outer, bg=t["bg_window"], bd=0, highlightthickness=0)
        self.content.pack(fill=tk.BOTH, expand=True)
        return self.content

    def close(self):
        if self.on_close:
            self.on_close()
        else:
            self.root.destroy()
