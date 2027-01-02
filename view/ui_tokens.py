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

import colorsys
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

# ========== 浅色 / 深色 Token（明亮清新的教学风：干净蓝白底 + 明快色彩 + 柔和对比） ==========
# 保留大圆角、极淡描边、柔和阴影等「不刺眼」处理，但配色明快有活力，避免灰蒙蒙的沉闷感。
LIGHT = {
    "bg_window": "#F3F7FD",       # 清透浅蓝白底，干净明亮
    "bg_panel": "#FFFFFF",        # 洁净卡片白
    "bg_cell": "#E8F0FB",         # 淡蓝次级块
    "bg_hover": "#D9E6F8",
    "border": "#D8E3F2",          # 极淡蓝灰描边
    "text_primary": "#2C3A52",    # 清晰深蓝灰，非纯黑
    "text_secondary": "#5E6E88",
    "text_muted": "#94A2B8",
    "text_on_accent": "#FFFFFF",
    "accent": "#3F82E8",          # 明快湖蓝，教学感与活力兼具
    "accent_soft": "#E2EDFF",
    "success": "#22A96E",         # 明快翠绿
    "success_soft": "#DDF6EA",
    "warn": "#EE9A2E",            # 温暖琥珀橙
    "warn_soft": "#FFF0D8",
    "danger": "#EB5F62",          # 明快珊瑚红
    "danger_soft": "#FDE7E8",
    "countdown_bg_top": "#3D73CE",     # 清亮蓝渐变，替代灰暗色块
    "countdown_bg_bottom": "#6096E8",
    "countdown_text": "#FFFFFF",
    "countdown_text_dim": "#DCE9FF",
    "progress_from": "#62A6F5",
    "progress_to": "#3ACB96",
    "progress_track": "#A6C4EE",
    "shadow": "#9DB4D4",          # 淡蓝柔阴影
    "traffic_red": "#F2777A",
    "traffic_yellow": "#F5C05A",
    "traffic_green": "#52C88B",
}

DARK = {
    "bg_window": "#1D2638",       # 深蓝灰，带蓝调不死黑
    "bg_panel": "#263249",
    "bg_cell": "#31405B",
    "bg_hover": "#3C4D6B",
    "border": "#3A4A66",
    "text_primary": "#EEF3FB",    # 柔白，非纯白
    "text_secondary": "#AEBBD2",
    "text_muted": "#7F8FA9",
    "text_on_accent": "#FFFFFF",
    "accent": "#5B95F0",          # 明快亮蓝
    "accent_soft": "#2A4168",
    "success": "#38C98C",
    "success_soft": "#214A3D",
    "warn": "#F3AC4A",
    "warn_soft": "#4D3A22",
    "danger": "#F26F72",
    "danger_soft": "#4E2B2E",
    "countdown_bg_top": "#2C58AC",     # 清亮深蓝渐变
    "countdown_bg_bottom": "#3C72C6",
    "countdown_text": "#FFFFFF",
    "countdown_text_dim": "#CCDEFF",
    "progress_from": "#5B95F0",
    "progress_to": "#38C98C",
    "progress_track": "#3A5280",
    "shadow": "#0B101A",
    "traffic_red": "#F2777A",
    "traffic_yellow": "#F5C05A",
    "traffic_green": "#52C88B",
}

# 科目色板：明快区分度高的浅底柔字（色相鲜明、不刺眼，密集排布也清晰易辨）
# 格式：科目 -> (浅底, 浅字, 深底, 深字)
SUBJECTS = {
    "语文": ("#F1E9FB", "#8A56C6", "#3D2C52", "#D8B9F5"),
    "数学": ("#E1ECFF", "#2F6ED8", "#1E3352", "#9AC2FF"),
    "英语": ("#DDF5E8", "#1FA067", "#1B4032", "#8AE1B8"),
    "生物": ("#E8F6D9", "#5AA82A", "#2C4420", "#B8E58A"),
    "地理": ("#DAF4F0", "#149C90", "#184442", "#88DED5"),
    "历史": ("#FFEFD9", "#D78026", "#4C3620", "#F5C686"),
    "体育": ("#FFE7E0", "#E25F40", "#4C2B22", "#F7AD97"),
    "美术": ("#FCE5EF", "#CC498C", "#4A283C", "#F5A4CD"),
    "音乐": ("#FCE5EF", "#CC498C", "#4A283C", "#F5A4CD"),
    "道法": ("#DAF4F0", "#149C90", "#184442", "#88DED5"),
    "信息": ("#E1ECFF", "#2F6ED8", "#1E3352", "#9AC2FF"),
    "物理": ("#DFEBFF", "#2876DC", "#1E3454", "#9CC4FF"),
    "化学": ("#ECE4FC", "#7850CE", "#322952", "#C6ACF5"),
    "班会": ("#E8F0FC", "#4470AE", "#283850", "#A8C6F0"),
    "选修课": ("#E8F0FC", "#4470AE", "#283850", "#A8C6F0"),
    "劳动": ("#E8F6D9", "#5AA82A", "#2C4420", "#B8E58A"),
}
SUBJECT_NEUTRAL = ("#E8F0FC", "#4A668E", "#283850", "#B8CCE8")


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
    """获取主题；未显式指定时读取个性化设置（跟随系统 / 浅色 / 深色）。"""
    if mode is None:
        try:
            from core import prefs
            pref = prefs.load().get("theme", {})
            if pref.get("follow_system", True):
                mode = detect_system_theme()
            else:
                mode = "dark" if pref.get("mode") == "dark" else "light"
        except Exception:
            mode = detect_system_theme()
    return Theme(mode)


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
    return rgb_to_hex(tuple(int(round(a[i] * (1 - ratio) + b[i] * ratio)) for i in range(3)))


def desaturate(color: str, amount: float = 0.85) -> str:
    """降低饱和度（走过的 / 已逝去的时间）：amount=0 原色，amount=1 完全灰阶。

    在 HLS 空间按亮度加权去饱和，保持明度不变，灰化后与蓝色卡片仍有清晰对比。
    """
    r, g, b = (v / 255.0 for v in hex_to_rgb(color))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    s *= max(0.0, min(1.0, 1.0 - amount))
    rr, gg, bb = colorsys.hls_to_rgb(h, l, s)
    return rgb_to_hex((int(round(rr * 255)), int(round(gg * 255)), int(round(bb * 255))))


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


def top_round_polygon(x0, y0, x1, y1, r, steps=24, exponent=SQUIRCLE_EXP):
    """「半个圆角矩形」：顶部两角为连续曲率圆角、底部两角为直角（Tab 标签形状）。

    与 squircle_polygon 共用同一超椭圆公式与指数，保证弧率逐渐增加、风格一致。
    """
    x0, y0, x1, y1 = float(x0), float(y0), float(x1), float(y1)
    r = max(0.0, min(float(r), (x1 - x0) / 2, (y1 - y0)))
    if r <= 0:
        return [x0, y0, x1, y0, x1, y1, x0, y1]
    p = 2.0 / exponent
    pts = [x0, y1, x0, y0 + r]
    # 左上：左边缘 → 顶边缘
    cx, cy = x0 + r, y0 + r
    for i in range(steps + 1):
        a = (math.pi / 2) * i / steps
        pts.extend((cx - r * (abs(math.cos(a)) ** p),
                    cy - r * (abs(math.sin(a)) ** p)))
    # 右上：顶边缘 → 右边缘
    cx, cy = x1 - r, y0 + r
    for i in range(steps + 1):
        a = (math.pi / 2) * (1 - i / steps)
        pts.extend((cx + r * (abs(math.cos(a)) ** p),
                    cy - r * (abs(math.sin(a)) ** p)))
    pts.extend((x1, y1))
    return pts


def squircle_inset(d: float, r: float, exponent=SQUIRCLE_EXP) -> float:
    """距边缘 d 处，超椭圆圆角的水平/垂直内缩量（渐变带与圆角轮廓精确对齐）。

    d=0（贴边）时内缩 r，d>=r 时为 0。d<0 视为贴边，避免幂运算出现复数。
    """
    if r <= 0 or d >= r:
        return 0.0
    d = max(0.0, d)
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


def _gradient_band_poly(a0, a1, u0, u1, v0, v1, r_start, r_end, horizontal, samples=3):
    """返回渐变细带的多边形顶点，两侧边精确贴合超椭圆圆角轮廓（无角部露底）。

    u0/u1 为渐变方向边界，v0/v1 为垂直方向边界；圆角内缩沿渐变方向取距，
    从两端的圆角半径 r_start / r_end 分别算起。
    """
    def _inset(u):
        return max(squircle_inset(u - u0, r_start), squircle_inset(u1 - u, r_end))
    pts = []
    for j in range(samples + 1):
        u = a0 + (a1 - a0) * j / samples
        ins = _inset(u)
        pts.extend((u, v0 + ins) if horizontal else (v0 + ins, u))
    for j in range(samples, -1, -1):
        u = a0 + (a1 - a0) * j / samples
        ins = _inset(u)
        pts.extend((u, v1 - ins) if horizontal else (v1 - ins, u))
    return pts


def gradient_rect(canvas: tk.Canvas, x0, y0, x1, y1, c1: str, c2: str,
                  horizontal: bool = False, r: float = 0, steps: int = 48,
                  r_start: float | None = None, r_end: float | None = None,
                  base: bool = True):
    """线性渐变圆角矩形：逐条细带按连续曲率轮廓裁剪，四角与渐变端点精确对齐。

    r_start / r_end 可分别指定起止端圆角（如倒计时剩余段左端直角、右端圆角）。
    """
    x0, y0, x1, y1 = float(x0), float(y0), float(x1), float(y1)
    rmax = min((x1 - x0) / 2, (y1 - y0) / 2)
    r = max(0.0, min(float(r), rmax))
    rs = r if r_start is None else max(0.0, min(float(r_start), rmax))
    re = r if r_end is None else max(0.0, min(float(r_end), rmax))
    if base:
        # 底色取渐变中值，即便细缝也不露出与邻色反差大的深色
        rounded_rect(canvas, x0, y0, x1, y1, r, fill=blend(c1, c2, 0.5))
    u0, u1 = (x0, x1) if horizontal else (y0, y1)
    v0, v1 = (y0, y1) if horizontal else (x0, x1)
    span = u1 - u0
    for i in range(steps):
        t0, t1 = i / steps, (i + 1) / steps
        a0 = u0 + span * t0
        a1 = min(u1, u0 + span * t1 + 0.6)  # 微重叠消除细缝
        poly = _gradient_band_poly(a0, a1, u0, u1, v0, v1, rs, re, horizontal)
        canvas.create_polygon(poly, fill=blend(c1, c2, (t0 + t1) / 2), outline="")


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


def countdown_bar(canvas: tk.Canvas, x0, y0, x1, y1, left_ratio: float,
                  c1: str, c2: str, track: str, r: float = 4,
                  desat: float = 0.85, marker: bool = True):
    """倒计时条：已走过的时间降饱和度变灰，剩余时间保持彩色并随倒计时收缩。

    left_ratio = 剩余时间 / 全程（0~1）：越接近 0 彩色段越短，全部走完则整条为灰。
    """
    r = min(r, (y1 - y0) / 2)
    rounded_rect(canvas, x0, y0, x1, y1, r, fill=track)
    left_ratio = max(0.0, min(1.0, left_ratio))
    steps = max(8, int((x1 - x0) / 3))
    gradient_rect(canvas, x0, y0, x1, y1, desaturate(c1, desat),
                  desaturate(c2, desat), horizontal=True, r=r, steps=steps)
    if left_ratio <= 0.002:
        return
    now_x = x1 - (x1 - x0) * left_ratio
    if now_x - x0 < 1:
        return
    # 剩余段延续整条渐变的色相位，仅恢复饱和度；左端直角与灰色段无缝相接
    c_start = blend(c1, c2, 1 - left_ratio)
    gradient_rect(canvas, now_x, y0, x1, y1, c_start, c2,
                  horizontal=True, r=r, r_start=0, r_end=r, base=False,
                  steps=max(4, int((x1 - now_x) / 3)))
    if marker and now_x > x0 + 1 and now_x < x1 - 1:
        canvas.create_line(now_x, y0 - 1, now_x, y1 + 1,
                           fill=blend(c2, "#FFFFFF", 0.55), width=1)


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
