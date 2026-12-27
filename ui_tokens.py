"""
课程表 UI 设计 Token 与纯 Tkinter 自绘组件层（新风格）

配套设计规范：.workbuddy/skills/timetable-ui-design/references/ui-design-spec.md
视觉基准：    .workbuddy/skills/timetable-ui-design/assets/reference-teacher-ui.png

本模块为新增文件，不覆盖原有 ui.py / ui_theme.py / entry.py / hygiene.py。
提供：
  - 浅色 / 深色两套完整 Token 与 9 类科目色板
  - 启动时检测一次系统主题（Windows AppsUseLightTheme）
  - Canvas 自绘原语：圆角矩形、柔和阴影、渐变、胶囊、进度条
  - 无边框窗口外壳 WindowShell（三色圆点、拖动、八向缩放）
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
    "display": 44,       # 倒计时大号数字
    "title": 20,         # 窗口标题
    "section": 16,       # 卡片标题
    "card_subject": 15,  # 科目名 / 倒计时主标题
    "clock": 16,         # 右侧时间
    "body": 12,          # 日期、副标题、榜单、按钮
    "caption": 10,       # 时间列、预备铃
    "micro": 9,          # 图例、提示
}

RADIUS = {
    "window": 16,
    "card": 14,
    "cell": 12,
    "button": 10,
    "pill": 999,
}

SPACING = {
    "pad_x": 24,
    "pad_y": 16,
    "card_gap": 14,
    "cell_gap": 6,
    "divider": 1,
}

# ========== 浅色 / 深色 Token ==========
LIGHT = {
    "bg_window": "#F7F8FA",
    "bg_panel": "#FFFFFF",
    "bg_cell": "#F0F2F7",
    "bg_hover": "#E6E9F2",
    "border": "#E8EAF0",
    "text_primary": "#2B2F42",
    "text_secondary": "#7A8196",
    "text_muted": "#A2A8BA",
    "text_on_accent": "#FFFFFF",
    "accent": "#3B6EF5",
    "accent_soft": "#E8EFFE",
    "success": "#2E9E5B",
    "success_soft": "#E6F6EC",
    "warn": "#C97A2B",
    "warn_soft": "#FBECD9",
    "danger": "#D9534F",
    "countdown_bg_top": "#1E2A4A",
    "countdown_bg_bottom": "#2A3B6B",
    "countdown_text": "#FFFFFF",
    "countdown_text_dim": "#A9B8DC",
    "progress_from": "#4C8DFF",
    "progress_to": "#4DD0A0",
    "progress_track": "#3C4C78",
    "shadow": "#B9C0D4",
    "traffic_red": "#FF5F57",
    "traffic_yellow": "#FEBC2E",
    "traffic_green": "#28C840",
}

DARK = {
    "bg_window": "#1B1D2B",
    "bg_panel": "#25283A",
    "bg_cell": "#2E3146",
    "bg_hover": "#383C54",
    "border": "#3A3E56",
    "text_primary": "#ECEEF6",
    "text_secondary": "#9BA1B8",
    "text_muted": "#70778F",
    "text_on_accent": "#FFFFFF",
    "accent": "#5B8CFF",
    "accent_soft": "#2A3A66",
    "success": "#52C77F",
    "success_soft": "#1E3E30",
    "warn": "#F0A85B",
    "warn_soft": "#4E3824",
    "danger": "#FF7B72",
    "countdown_bg_top": "#11182C",
    "countdown_bg_bottom": "#1B2748",
    "countdown_text": "#FFFFFF",
    "countdown_text_dim": "#93A4CC",
    "progress_from": "#5B8CFF",
    "progress_to": "#52C77F",
    "progress_track": "#2C3A5C",
    "shadow": "#000000",
    "traffic_red": "#FF5F57",
    "traffic_yellow": "#FEBC2E",
    "traffic_green": "#28C840",
}

# 科目色板：科目 -> (浅底, 浅字, 深底, 深字)
SUBJECTS = {
    "语文": ("#EFE9FB", "#7A5CC0", "#3A2E5C", "#C9B6FF"),
    "数学": ("#E7EDFE", "#3D63C8", "#2B3B6B", "#9FBCFF"),
    "英语": ("#E4F4E9", "#2E8B57", "#254734", "#7FE0A4"),
    "生物": ("#EAF4DC", "#5B8C2A", "#344828", "#B4E07A"),
    "地理": ("#E0F3F2", "#2B8A85", "#244745", "#7BDAD3"),
    "历史": ("#FCECD9", "#C2762A", "#4E3824", "#F2B478"),
    "体育": ("#FDE9E2", "#C85A3C", "#4E2F28", "#F5A08A"),
    "美术": ("#FBE7EE", "#B84C78", "#4C2B3A", "#F2A0C0"),
    "音乐": ("#FBE7EE", "#B84C78", "#4C2B3A", "#F2A0C0"),
    "道法": ("#E0F3F2", "#2B8A85", "#244745", "#7BDAD3"),
    "信息": ("#E7EDFE", "#3D63C8", "#2B3B6B", "#9FBCFF"),
    "物理": ("#E3EEFA", "#3A72B5", "#263C58", "#9CC7F5"),
    "化学": ("#F3E8FB", "#8A4FB5", "#3C2A55", "#D2A6F5"),
    "班会": ("#F0F2F7", "#5B637B", "#33374D", "#C4C9DB"),
    "选修课": ("#F0F2F7", "#5B637B", "#33374D", "#C4C9DB"),
    "劳动": ("#EAF4DC", "#5B8C2A", "#344828", "#B4E07A"),
}
SUBJECT_NEUTRAL = ("#EEF0F5", "#2B2F42", "#33374D", "#ECEEF6")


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
def rounded_polygon(x0, y0, x1, y1, r, steps=8):
    """生成圆角矩形多边形顶点（每角采样 steps+1 点，描边连续、无平滑失真）。"""
    x0, y0, x1, y1 = float(x0), float(y0), float(x1), float(y1)
    r = max(0.0, min(float(r), (x1 - x0) / 2, (y1 - y0) / 2))
    if r <= 0:
        return [x0, y0, x1, y0, x1, y1, x0, y1]
    pts = []
    corners = [
        (x1 - r, y0 + r, -90),   # 右上
        (x1 - r, y1 - r, 0),     # 右下
        (x0 + r, y1 - r, 90),    # 左下
        (x0 + r, y0 + r, 180),   # 左上
    ]
    for cx, cy, a0 in corners:
        for i in range(steps + 1):
            a = math.radians(a0 + 90.0 * i / steps)
            pts.extend((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def rounded_rect(canvas: tk.Canvas, x0, y0, x1, y1, r,
                 fill: str = "", outline: str = "", width: int = 1,
                 tags=()):
    """绘制圆角矩形，返回 Canvas 对象 id。"""
    return canvas.create_polygon(
        rounded_polygon(x0, y0, x1, y1, r),
        fill=fill or "", outline=outline or "", width=width if outline else 0,
        smooth=False, tags=tags,
    )


def drop_shadow(canvas: tk.Canvas, x0, y0, x1, y1, r, theme: Theme, k: float,
                layers: int = 3):
    """多层半透明圆角叠加近似柔和外阴影（与窗口底色混合，无第三方依赖）。"""
    base = theme["bg_window"]
    shadow = theme["shadow"]
    max_ratio = 0.10 if theme.mode == "light" else 0.28
    for i in range(layers, 0, -1):
        spread = s(2 * i, k)
        ratio = max_ratio * (1 - (i - 1) / max(1, layers)) / layers * 2.2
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
            # 距上/下边缘小于 r 时按圆角收窄左右
            in_top = max(0.0, r - (ya - y0))
            in_bot = max(0.0, r - (y1 - yb))
            inset = max(in_top, in_bot)
            inset = r - math.sqrt(max(0.0, r * r - inset * inset)) if inset > 0 else 0
            canvas.create_rectangle(x0 + inset, ya, x1 - inset, yb,
                                    fill=blend(c1, c2, (t0 + t1) / 2), outline="")
    else:
        span = x1 - x0
        for i in range(steps):
            t0, t1 = i / steps, (i + 1) / steps
            xa, xb = x0 + span * t0, x0 + span * t1 + 1
            in_left = max(0.0, r - (xa - x0))
            in_right = max(0.0, r - (x1 - xb))
            inset = max(in_left, in_right)
            inset = r - math.sqrt(max(0.0, r * r - inset * inset)) if inset > 0 else 0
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
        self.content = None

    def apply_theme(self, theme: Theme):
        """切换主题时同步窗口与内容容器配色。"""
        self.theme = theme
        t = theme
        self.root.configure(bg=t["bg_window"])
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
        self.content = tk.Frame(outer, bg=t["bg_window"], bd=0, highlightthickness=0)
        self.content.pack(fill=tk.BOTH, expand=True)
        return self.content

    def close(self):
        if self.on_close:
            self.on_close()
        else:
            self.root.destroy()
