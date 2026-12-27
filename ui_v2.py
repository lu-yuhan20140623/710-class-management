"""
教师端新风格主界面（ScheduleUIV2）

继承 ui.ScheduleUI 复用全部业务逻辑（tick、调课、插件、悬浮球、局域网、设置、
状态判断等），仅把界面层替换为 ui_tokens 的浅色/深色双主题自绘风格。

配套设计规范：.workbuddy/skills/timetable-ui-design/references/ui-design-spec.md
视觉基准：    .workbuddy/skills/timetable-ui-design/assets/reference-teacher-ui.png

main.py 通过 USE_NEW_UI 开关选择本类；原 ui.py 保持不变，可随时回退。
"""

from __future__ import annotations

import tkinter as tk
from datetime import datetime

import schedule_core as sch
import ui_tokens as T
from ui_tokens import (WindowShell, Theme, fnt, s, rounded_rect, drop_shadow,
                       gradient_rect, progress_bar, pill, detect_system_theme)
from ui import ScheduleUI
from ui_theme import enable_high_dpi, fit_geometry, enable_high_dpi as _ehd
from score_records import default_class, window_title


def load_group_scores() -> list[tuple[str, int]]:
    """本周小组积分前 3 名；优先真实数据。"""
    try:
        import score_records as sr
        students = sr.load_students()
        groups = sr.load_groups()
        rows = []
        for cls in dict.fromkeys(list(groups) + list(students)):
            for gname, _count, total in sr.points_group_rows(students, groups, cls):
                rows.append((gname, int(total)))
        if rows:
            rows.sort(key=lambda x: -x[1])
            return rows[:3]
    except Exception:
        pass
    return []


def load_hygiene_scores(limit: int = 3) -> list[tuple[str, int]]:
    """本周卫生扣分最多的前 N 个小组，分数为负值（如 -12），供只读页展示。"""
    try:
        import hygiene
        rows = []
        for cls in hygiene.class_names():
            for gname, total in hygiene.totals_by_group(cls):
                if int(total) > 0:
                    rows.append((gname, -int(total)))
        if rows:
            rows.sort(key=lambda item: item[1])
            return rows[:limit]
    except Exception:
        pass
    return []


def fmt_mmss(sec: int) -> str:
    return f"{max(0, int(sec)) // 60:02d}:{max(0, int(sec)) % 60:02d}"


def draw_rank_card(canvas, theme: Theme, k: float, x0, y0, x1, y1,
                   title: str, rows: list[tuple[str, int]], max_rows: int = 3):
    """圆角榜单卡片：名次徽章 + 名称 + 分数，供教师端/查看信息/报表共用。"""
    t = theme
    r = s(T.RADIUS["card"], k)
    drop_shadow(canvas, x0, y0, x1, y1, r, t, k)
    rounded_rect(canvas, x0, y0, x1, y1, r, fill=t["bg_panel"],
                 outline=t["border"], width=s(1, k))
    pad = s(16, k)
    canvas.create_text(x0 + pad, y0 + pad + s(4, k), text=title,
                       font=fnt("section", k, bold=True),
                       fill=t["text_secondary"], anchor="w")
    if not rows:
        canvas.create_text((x0 + x1) / 2, (y0 + y1) / 2 + s(10, k),
                           text="暂无记录", font=fnt("body", k),
                           fill=t["text_muted"], anchor="center")
        return
    top = y0 + pad + s(34, k)
    row_h = s(34, k)
    badge = s(20, k)
    for idx, (name, score) in enumerate(rows[:max_rows]):
        cy = top + idx * row_h + row_h / 2
        bx0 = x0 + pad
        rounded_rect(canvas, bx0, cy - badge / 2, bx0 + badge, cy + badge / 2,
                     badge / 2, fill=t["accent_soft"] if idx == 0 else t["bg_cell"])
        canvas.create_text(bx0 + badge / 2, cy, text=str(idx + 1),
                           font=fnt("caption", k, bold=True),
                           fill=t["accent"] if idx == 0 else t["text_secondary"],
                           anchor="center")
        canvas.create_text(bx0 + badge + s(12, k), cy, text=name,
                           font=fnt("body", k), fill=t["text_primary"], anchor="w")
        canvas.create_text(x1 - pad, cy, text=str(score),
                           font=fnt("body", k, bold=True),
                           fill=t["text_primary"], anchor="e")


class TeacherPage(tk.Canvas):
    """教师端主页面：整页 Canvas 自绘，每秒由 _tick 触发 refresh 更新。"""

    def __init__(self, parent, ui, theme: Theme, k: float, **kw):
        super().__init__(parent, bg=theme["bg_window"], bd=0,
                         highlightthickness=0, **kw)
        self.ui = ui
        self.theme = theme
        self.k = k
        self._cell_rects = {}      # (day, period) -> (x0,y0,x1,y1)
        self._btn_rects = {}       # key -> (x0,y0,x1,y1)
        self.bind("<Configure>", lambda e: self.render())
        self.bind("<Button-1>", self._on_click)

    def _on_click(self, event):
        x, y = event.x, event.y
        for (day, period), (x0, y0, x1, y1) in self._cell_rects.items():
            if x0 <= x <= x1 and y0 <= y <= y1:
                self.ui._on_cell_click(event, day, period, None)
                return
        for key, (x0, y0, x1, y1) in self._btn_rects.items():
            if x0 <= x <= x1 and y0 <= y <= y1:
                handlers = {"score": self.ui._open_student_score,
                            "hygiene": self.ui._open_hygiene,
                            "settings": self.ui._open_settings}
                if key == "more":
                    # 以「⋯」按钮左上角（屏幕坐标）为锚点，菜单向上展开贴在按钮上方
                    self.ui._open_more_menu(anchor=(self.winfo_rootx() + x0,
                                                    self.winfo_rooty() + y0))
                else:
                    handlers.get(key, lambda: None)()
                return

    def render(self):
        self.delete("all")
        self._cell_rects.clear()
        self._btn_rects.clear()
        w, h = self.winfo_width(), self.winfo_height()
        if w < 100 or h < 100:
            return
        self._render_teacher(w, h)

    def _draw_schedule(self, x0, y0, x1, y1, info: dict):
        t, k = self.theme, self.k
        gap = s(T.SPACING["cell_gap"], k)
        blocks = sch.BLOCKS[:8]
        days = sch.WEEKDAY_NAMES[:5]
        c0_w = s(66, k)
        head_h = s(34, k)
        col_w = (x1 - x0 - c0_w - gap - 4 * gap) / 5
        for ci, label in enumerate(["时间"] + [d.replace("星期", "周") for d in days]):
            if ci == 0:
                cx0, cx1 = x0, x0 + c0_w
            else:
                cx0 = x0 + c0_w + gap + (ci - 1) * (col_w + gap)
                cx1 = cx0 + col_w
            self.create_text((cx0 + cx1) / 2, y0 + head_h / 2, text=label,
                             font=fnt("body", k, bold=True),
                             fill=t["text_secondary"], anchor="center")

        # 高亮当前或下一节课
        hi = None
        if info.get("day", -1) >= 0:
            if info.get("state") == "in_class" and isinstance(info.get("current_period"), int):
                hi = (info["day"], info["current_period"])
            elif info.get("state") in ("before_class", "between_class") and isinstance(info.get("next_period"), int):
                hi = (info["day"], info["next_period"])

        grid_y = y0 + head_h + s(4, k)
        cell_h = (y1 - grid_y - (len(blocks) - 1) * gap) / len(blocks)
        for ri, block in enumerate(blocks):
            cy0 = grid_y + ri * (cell_h + gap)
            cy1 = cy0 + cell_h
            self.create_text(x0 + c0_w / 2, cy0 + cell_h * 0.32,
                             text=f"{block['start']:%H:%M}",
                             font=fnt("caption", k), fill=t["text_secondary"], anchor="center")
            self.create_text(x0 + c0_w / 2, cy0 + cell_h * 0.68,
                             text=f"{block['end']:%H:%M}",
                             font=fnt("caption", k), fill=t["text_muted"], anchor="center")
            for di in range(5):
                cx0 = x0 + c0_w + gap + di * (col_w + gap)
                cx1 = cx0 + col_w
                subject = self.ui.backend.get_subject(di, block["id"])
                bg, fg = t.subject_colors(subject)
                is_hi = (di, block["id"]) == hi
                rounded_rect(self, cx0, cy0, cx1, cy1, s(T.RADIUS["cell"], k),
                             fill=bg, outline=t["accent"] if is_hi else "",
                             width=s(2, k) if is_hi else 0)
                self.create_text((cx0 + cx1) / 2, (cy0 + cy1) / 2,
                                 text=subject, font=fnt("card_subject", k, bold=True),
                                 fill=fg, anchor="center")
                if is_hi:
                    dr = s(3.5, k)
                    self.create_oval(cx1 - s(13, k) - dr, cy0 + s(11, k) - dr,
                                     cx1 - s(13, k) + dr, cy0 + s(11, k) + dr,
                                     fill=t["accent"], outline="")
                self._cell_rects[(di, block["id"])] = (cx0, cy0, cx1, cy1)

    def _draw_countdown(self, x0, y0, x1, y1, info: dict):
        t, k = self.theme, self.k
        r = s(T.RADIUS["card"], k)
        drop_shadow(self, x0, y0, x1, y1, r, t, k)
        gradient_rect(self, x0, y0, x1, y1,
                      t["countdown_bg_top"], t["countdown_bg_bottom"],
                      horizontal=False, r=r, steps=48)
        pad = s(18, k)
        day = info.get("day", -1)
        disabled = info.get("disabled", False)

        if disabled:
            head, warn, big, sub, prog = "程序已禁用", "暂停", "禁用中", info.get("disabled_note", ""), 0.0
        elif day < 0:
            head, warn, big, sub, prog = "周末 · 无课", "休息", "—", "好好休息！", 0.0
        elif info.get("state") == "in_class":
            head = f"距离「{info.get('current_subject', '')}」下课"
            warn = "上课中"
            s_t, e_t = info.get("current_start"), info.get("current_end")
            sub = f"{info.get('current_name', '')} · {s_t:%H:%M} – {e_t:%H:%M}" if s_t and e_t else ""
            if s_t and e_t:
                now = sch.now()
                total = (datetime.combine(now.date(), e_t) - datetime.combine(now.date(), s_t)).total_seconds()
                left = max(0, (datetime.combine(now.date(), e_t) - now).total_seconds())
                big = fmt_mmss(left)
                prog = 1 - left / total if total > 0 else 0
            else:
                big, prog = "上课中", 0.5
        elif info.get("state") in ("before_class", "between_class"):
            head = f"距离「{info.get('next_subject', '')}」上课"
            warn = "预备铃" if info.get("is_prebell") else ("倒计时" if info.get("is_counting") else "课间")
            s_t, e_t = info.get("next_start"), info.get("next_end")
            sub = f"{info.get('next_name', '')} · {s_t:%H:%M} – {e_t:%H:%M}" if s_t and e_t else ""
            if info.get("is_counting"):
                big = fmt_mmss(info.get("seconds_to_prebell", 0))
            elif info.get("is_prebell"):
                big = "预备铃已响"
            else:
                big = "—"
            prog = 0.62 if info.get("is_counting") or info.get("is_prebell") else 0.0
        else:  # after_school
            head, warn, big, sub, prog = "已放学", "今日结束", "—", "完成作业 · 早点休息", 1.0

        self.create_text(x0 + pad, y0 + pad + s(6, k), text=head,
                         font=fnt("caption", k), fill=t["countdown_text_dim"], anchor="w")
        pw, ph = s(66, k), s(22, k)
        pill(self, x1 - pad - pw, y0 + pad - s(2, k), x1 - pad, y0 + pad - s(2, k) + ph,
             warn, t["warn_soft"], t["warn"], fnt("caption", k, bold=True))
        # 只有 MM:SS 用等宽字体，文字状态（无课/上课中）用常规字体更协调
        self.create_text(x0 + pad, y0 + pad + s(38, k), text=big,
                         font=fnt("display", k, bold=True, mono=big[:1].isdigit()),
                         fill=t["countdown_text"], anchor="w")
        self.create_text(x0 + pad, y0 + pad + s(76, k), text=sub,
                         font=fnt("caption", k), fill=t["countdown_text_dim"], anchor="w")
        pb_y = y1 - s(20, k)
        progress_bar(self, x0 + pad, pb_y, x1 - pad, pb_y + s(5, k),
                     prog, t["progress_from"], t["progress_to"],
                     t["progress_track"], r=s(2.5, k))

    def _draw_rank_card(self, x0, y0, x1, y1, title, rows, max_rows=3):
        draw_rank_card(self, self.theme, self.k, x0, y0, x1, y1,
                       title, rows, max_rows=max_rows)

    def _render_teacher(self, w, h):
        t, k = self.theme, self.k
        info = self.ui.backend.get_state()
        pad = s(T.SPACING["pad_x"], k)
        top = s(10, k)
        split_x = int(w * 0.65)
        self.create_line(split_x, top, split_x, h - s(10, k),
                         fill=t["border"], width=s(1, k))
        self._draw_schedule(pad, top + s(8, k), split_x - pad, h - s(28, k), info)

        rx0, rx1 = split_x + pad, w - pad
        now = datetime.now()
        self.create_text(rx0, top + s(18, k), text=now.strftime("%Y-%m-%d"),
                         font=fnt("body", k), fill=t["text_secondary"], anchor="w")
        self.create_text(rx1, top + s(18, k), text=now.strftime("%H:%M"),
                         font=fnt("clock", k, bold=True), fill=t["text_primary"], anchor="e")
        cy0 = top + s(46, k)
        cd_h = s(168, k)
        self._draw_countdown(rx0, cy0, rx1, cy0 + cd_h, info)
        rank_y = cy0 + cd_h + s(T.SPACING["card_gap"], k)
        rank_h = s(150, k)
        self._draw_rank_card(rx0, rank_y, rx1, rank_y + rank_h,
                             "本周小组积分", load_group_scores())
        # 教师端右侧仅「积分 / 卫生 / 设置」三个入口
        btn_y = rank_y + rank_h + s(T.SPACING["card_gap"], k)
        btn_h = s(44, k)
        gap = s(10, k)
        bw = (rx1 - rx0 - 2 * gap) / 3
        specs = [("积分", "primary", "score"),
                 ("卫生", "secondary", "hygiene"),
                 ("设置", "secondary", "settings")]
        for i, (label, style, key) in enumerate(specs):
            bx0 = rx0 + i * (bw + gap)
            bx1 = bx0 + bw
            fill = t["accent"] if style == "primary" else t["bg_panel"]
            fg = t["text_on_accent"] if style == "primary" else t["text_primary"]
            rounded_rect(self, bx0, btn_y, bx1, btn_y + btn_h, s(T.RADIUS["button"], k),
                         fill=fill, outline="" if style == "primary" else t["border"],
                         width=s(1, k))
            self.create_text((bx0 + bx1) / 2, btn_y + btn_h / 2, text=label,
                             font=fnt("body", k, bold=True), fill=fg, anchor="center")
            self._btn_rects[key] = (bx0, btn_y, bx1, btn_y + btn_h)

        # 底部：后台服务状态胶囊 + 「⋯」更多功能入口（收拢值日生任命 / 插件 / 调试等）
        foot_y = btn_y + btn_h + s(14, k)
        pill(self, rx0, foot_y, rx0 + s(148, k), foot_y + s(26, k),
             "后台服务运行中", t["success_soft"], t["success"],
             fnt("caption", k, bold=True), dot=True, dot_color=t["success"])
        more_r = s(13, k)
        mx, my = rx1 - more_r, foot_y + s(13, k)
        self.create_oval(mx - more_r, my - more_r, mx + more_r, my + more_r,
                         fill=t["bg_cell"], outline=t["border"], width=s(1, k))
        self.create_text(mx, my - s(1, k), text="⋯",
                         font=fnt("body", k, bold=True),
                         fill=t["text_secondary"], anchor="center")
        self._btn_rects["more"] = (mx - more_r, my - more_r,
                                   mx + more_r, my + more_r)


class ViewerPage(tk.Canvas):
    """查看信息只读页：课表 + 倒计时 + 小组积分，无任何按钮与交互入口。"""

    def __init__(self, parent, theme: Theme, k: float, **kw):
        super().__init__(parent, bg=theme["bg_window"], bd=0,
                         highlightthickness=0, **kw)
        self.theme = theme
        self.k = k
        self.bind("<Configure>", lambda e: self.render())

    def render(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 100 or h < 100:
            return
        t, k = self.theme, self.k
        pad = s(T.SPACING["pad_x"], k)
        top = s(10, k)
        split_x = int(w * 0.65)
        self.create_line(split_x, top, split_x, h - s(10, k),
                         fill=t["border"], width=s(1, k))
        # 只读课表：直接读 schedule_core，无点击交互
        self._draw_schedule(pad, top + s(8, k), split_x - pad, h - s(28, k))
        rx0, rx1 = split_x + pad, w - pad
        now = datetime.now()
        self.create_text(rx0, top + s(18, k), text=now.strftime("%Y-%m-%d"),
                         font=fnt("body", k), fill=t["text_secondary"], anchor="w")
        self.create_text(rx1, top + s(18, k), text=now.strftime("%H:%M"),
                         font=fnt("clock", k, bold=True), fill=t["text_primary"], anchor="e")
        cy0 = top + s(46, k)
        cd_h = s(168, k)
        self._draw_countdown(rx0, cy0, rx1, cy0 + cd_h)
        rank_y = cy0 + cd_h + s(T.SPACING["card_gap"], k)
        rank_h = s(150, k)
        draw_rank_card(self, t, k, rx0, rank_y, rx1, rank_y + rank_h,
                       "本周小组积分", load_group_scores())
        # 卫生扣分（只读展示）：积分榜下方补一张同款卡片
        hy_y = rank_y + rank_h + s(T.SPACING["card_gap"], k)
        hy_bottom = h - s(18, k)
        if hy_bottom - hy_y >= s(110, k):
            draw_rank_card(self, t, k, rx0, hy_y, rx1, hy_bottom,
                           "本周卫生扣分", load_hygiene_scores())

    def _draw_schedule(self, x0, y0, x1, y1):
        t, k = self.theme, self.k
        gap = s(T.SPACING["cell_gap"], k)
        blocks = sch.BLOCKS[:8]
        days = sch.WEEKDAY_NAMES[:5]
        c0_w = s(66, k)
        head_h = s(34, k)
        col_w = (x1 - x0 - c0_w - gap - 4 * gap) / 5
        for ci, label in enumerate(["时间"] + [d.replace("星期", "周") for d in days]):
            cx0, cx1 = (x0, x0 + c0_w) if ci == 0 else (
                x0 + c0_w + gap + (ci - 1) * (col_w + gap),
                x0 + c0_w + gap + (ci - 1) * (col_w + gap) + col_w)
            self.create_text((cx0 + cx1) / 2, y0 + head_h / 2, text=label,
                             font=fnt("body", k, bold=True),
                             fill=t["text_secondary"], anchor="center")
        grid_y = y0 + head_h + s(4, k)
        cell_h = (y1 - grid_y - (len(blocks) - 1) * gap) / len(blocks)
        for ri, block in enumerate(blocks):
            cy0 = grid_y + ri * (cell_h + gap)
            cy1 = cy0 + cell_h
            self.create_text(x0 + c0_w / 2, cy0 + cell_h * 0.32,
                             text=f"{block['start']:%H:%M}",
                             font=fnt("caption", k), fill=t["text_secondary"], anchor="center")
            self.create_text(x0 + c0_w / 2, cy0 + cell_h * 0.68,
                             text=f"{block['end']:%H:%M}",
                             font=fnt("caption", k), fill=t["text_muted"], anchor="center")
            for di in range(5):
                cx0 = x0 + c0_w + gap + di * (col_w + gap)
                cx1 = cx0 + col_w
                subject = sch.get_subject(di, block["id"])
                bg, fg = t.subject_colors(subject)
                rounded_rect(self, cx0, cy0, cx1, cy1, s(T.RADIUS["cell"], k), fill=bg)
                self.create_text((cx0 + cx1) / 2, (cy0 + cy1) / 2,
                                 text=subject, font=fnt("card_subject", k, bold=True),
                                 fill=fg, anchor="center")

    def _draw_countdown(self, x0, y0, x1, y1):
        t, k = self.theme, self.k
        r = s(T.RADIUS["card"], k)
        drop_shadow(self, x0, y0, x1, y1, r, t, k)
        gradient_rect(self, x0, y0, x1, y1,
                      t["countdown_bg_top"], t["countdown_bg_bottom"],
                      horizontal=False, r=r, steps=48)
        pad = s(18, k)
        info = sch.find_current_period()
        day = info.get("day", -1)
        if day < 0:
            head, big, sub, prog = "周末 · 无课", "—", "好好休息！", 0.0
        elif info.get("state") == "in_class":
            head = f"距离「{info.get('current_subject', '')}」下课"
            s_t, e_t = info.get("current_start"), info.get("current_end")
            sub = f"{info.get('current_name', '')} · {s_t:%H:%M} – {e_t:%H:%M}" if s_t and e_t else ""
            now = sch.now()
            if s_t and e_t:
                total = (datetime.combine(now.date(), e_t) - datetime.combine(now.date(), s_t)).total_seconds()
                left = max(0, (datetime.combine(now.date(), e_t) - now).total_seconds())
                big = fmt_mmss(left)
                prog = 1 - left / total if total > 0 else 0
            else:
                big, prog = "上课中", 0.5
        else:
            head = f"距离「{info.get('next_subject', '')}」上课"
            s_t, e_t = info.get("next_start"), info.get("next_end")
            sub = f"{info.get('next_name', '')} · {s_t:%H:%M} – {e_t:%H:%M}" if s_t and e_t else ""
            big = fmt_mmss(info.get("seconds_to_next", 0)) if info.get("is_counting") else "—"
            prog = 0.62 if info.get("is_counting") else 0.0
        self.create_text(x0 + pad, y0 + pad + s(6, k), text=head,
                         font=fnt("caption", k), fill=t["countdown_text_dim"], anchor="w")
        pw, ph = s(58, k), s(22, k)
        pill(self, x1 - pad - pw, y0 + pad - s(2, k), x1 - pad, y0 + pad - s(2, k) + ph,
             "只读", t["warn_soft"], t["warn"], fnt("caption", k, bold=True))
        self.create_text(x0 + pad, y0 + pad + s(38, k), text=big,
                         font=fnt("display", k, bold=True, mono=big[:1].isdigit()),
                         fill=t["countdown_text"], anchor="w")
        self.create_text(x0 + pad, y0 + pad + s(76, k), text=sub,
                         font=fnt("caption", k), fill=t["countdown_text_dim"], anchor="w")
        pb_y = y1 - s(20, k)
        progress_bar(self, x0 + pad, pb_y, x1 - pad, pb_y + s(5, k),
                     prog, t["progress_from"], t["progress_to"],
                     t["progress_track"], r=s(2.5, k))


def draw_report_canvas(canvas: tk.Canvas, theme: Theme, k: float,
                       points_rows: list[tuple[str, int]],
                       hygiene_rows: list[tuple[str, int]]):
    """在给定 Canvas 上绘制双卡开机报表（小组积分 + 卫生扣分），套用新风格。"""
    t = theme
    w, h = canvas.winfo_width(), canvas.winfo_height()
    if w < 100 or h < 100:
        return
    canvas.delete("all")
    canvas.configure(bg=t["bg_window"])
    pad, gap = s(24, k), s(20, k)
    half = (w - 2 * pad - gap) / 2
    top = s(24, k)
    card_h = h - 2 * top
    draw_rank_card(canvas, t, k, pad, top, pad + half, top + card_h,
                   "⭐ 小组积分", points_rows, max_rows=5)
    x2 = pad + half + gap
    draw_rank_card(canvas, t, k, x2, top, x2 + half, top + card_h,
                   "🧹 卫生扣分", hygiene_rows, max_rows=5)


class ScheduleUIV2(ScheduleUI):
    """复用 ScheduleUI 全部业务逻辑，只替换界面层为新风格。"""

    def __init__(self, root: tk.Tk, backend, on_close=None):
        self.root = root
        self.backend = backend
        self._class_name = default_class()
        root.title(window_title())
        fit_geometry(root, 1120, 700, 960, 600)
        T.sync_dpi(root)
        self.k = T.dpi_scale(root)
        self.theme_mode = detect_system_theme()
        self.theme = Theme(self.theme_mode)
        root.configure(bg=self.theme["bg_window"])

        self._cell_map = {}        # 兼容外部引用（旧网格已由 Canvas 绘制）
        self._debug_win = None
        self._menu_win = None
        self._menu_anchor = None   # 最近一次点击的入口位置（屏幕坐标），菜单据此弹出
        self._plugin_vars = {}
        self._plugin_top_buttons = []
        self._status_text = ""

        cls = self._class_name
        shell_title = "课程表" + (f" · {cls}" if cls not in ("", "课程表") else "")
        root.title(shell_title)
        self.shell = WindowShell(root, self.theme, self.k,
                                 title=shell_title, on_close=on_close)
        self.shell.build()
        self.page = TeacherPage(self.shell.content, self, self.theme, self.k)
        self.page.pack(fill=tk.BOTH, expand=True)

        # 插件：自动扫描 plugins/，单个出错不影响主程序（与 ScheduleUI 一致）
        self.plugins = None
        try:
            import plugin_api
            root._schedule_ui = self
            self.plugins = plugin_api.init(app=root)
            self.plugins.load_all()
            summary = plugin_api.plugin_summary()
            print("[插件]" + summary.replace("\n", "\n[插件]"))
        except Exception:
            import traceback
            traceback.print_exc()

        self._refresh_autostart_status()
        self._tick()

    # ---------- 外部依赖接口（保持签名不变） ----------
    def refresh_grid(self):
        if getattr(self, "page", None) is not None:
            self.page.render()

    def refresh_timetable(self):
        sch.reload_config()
        if getattr(self, "page", None) is not None:
            self.page.render()

    def _apply_current_colors(self):
        self.refresh_grid()

    def _apply_state(self, info: dict):
        """每秒刷新整页（倒计时、高亮、积分榜）；替代旧版控件逐项配置。"""
        self.refresh_grid()

    def _set_status(self, text: str):
        self._status_text = text

    def _refresh_autostart_status(self):
        import autostart
        self.autostart_label_text = ("✓ 已设置开机自启" if autostart.is_registered()
                                     else "未设置开机自启")

    def refresh_plugin_top_buttons(self, items):
        """插件注册的顶部按钮：收进插件菜单，不在主界面平铺。"""
        self._plugin_top_buttons = list(items or [])

    def _on_cell_click(self, event, day: int, period: int, cell):
        """左键点课程格 → 弹出调课菜单（沿用旧版交互逻辑，cell=None 时定位到屏幕中部）。"""
        self._dismiss_menu()
        menu = tk.Toplevel(self.root)
        self._menu_win = menu
        menu.title("操作")
        menu.configure(bg=self.theme["bg_panel"])
        menu.attributes("-topmost", True)
        menu.overrideredirect(True)
        menu.withdraw()

        subject = self.backend.get_subject(day, period)
        t, k = self.theme, self.k
        hd = tk.Frame(menu, bg=t["bg_panel"])
        hd.pack(fill=tk.X, pady=(10, 6))
        tk.Label(hd, text=f"{sch.WEEKDAY_NAMES[day]} 第{period}节",
                 font=fnt("body", k, bold=True), bg=t["bg_panel"],
                 fg=t["accent"]).pack(anchor=tk.W, padx=14)
        tk.Label(hd, text=f"当前：{subject}", font=fnt("body", k),
                 bg=t["bg_panel"], fg=t["text_primary"]).pack(anchor=tk.W, padx=14)

        def do_edit():
            self._dismiss_menu()
            from tkinter import simpledialog
            new_val = simpledialog.askstring(
                "临时调课",
                f"{sch.WEEKDAY_NAMES[day]} 第{period}节\n当前：{subject}\n输入新科目（留空=清除）：",
                parent=self.root, initialvalue=subject)
            if new_val is None:
                return
            self.backend.override(day, period, new_val.strip())
            self.refresh_grid()
            self._set_status(f"{sch.WEEKDAY_NAMES[day]} 第{period}节 已更新")

        def do_clear():
            self._dismiss_menu()
            from tkinter import messagebox
            if not messagebox.askyesno("确认", f"清除 {sch.WEEKDAY_NAMES[day]} 第{period}节的调课？",
                                       parent=self.root):
                return
            self.backend.override(day, period, "")
            self.refresh_grid()
            self._set_status("已清除调课")

        def do_close():
            self._dismiss_menu()

        for text, cmd, primary in (("✏ 修改本节科目", do_edit, True),
                                   ("🗑 清除临时调课", do_clear, False),
                                   ("✕ 关闭", do_close, False)):
            tk.Button(menu, text=text, command=cmd,
                      bg=t["bg_cell"] if primary else t["bg_panel"],
                      fg=t["text_primary"] if primary else t["text_secondary"],
                      activebackground=t["bg_hover"], relief=tk.FLAT,
                      font=fnt("body", k), anchor="w", padx=14, pady=8,
                      cursor="hand2").pack(fill=tk.X, padx=10, pady=3)

        menu.update_idletasks()
        mw, mh = max(s(280, k), menu.winfo_reqwidth()), menu.winfo_reqheight()
        from ui_theme import work_area
        wl, wt, wr, wb = work_area(self.root)
        # 菜单贴着点击位置弹出；下方放不下就翻到点击点上方
        ax = getattr(event, "x_root", None)
        ay = getattr(event, "y_root", None)
        if ax is None or ay is None:
            ax = self.root.winfo_rootx() + self.root.winfo_width() // 2
            ay = self.root.winfo_rooty() + self.root.winfo_height() // 3
        x, y = ax + s(8, k), ay + s(8, k)
        if y + mh > wb - 4:
            y = ay - mh - s(8, k)
        x = max(wl + 4, min(x, wr - mw - 4))
        y = max(wt + 4, min(y, wb - mh - 4))
        menu.geometry(f"{mw}x{mh}+{int(x)}+{int(y)}")
        menu.deiconify()
        menu.bind("<FocusOut>", lambda e: self._dismiss_menu())
        menu.focus_set()

    def _popup_menu(self, build_fn, anchor=None):
        """在指定屏幕坐标（菜单左上角）弹出下拉菜单，避免固定贴在窗口底部。

        anchor 为空时退回「⋯」按钮记录的位置；仍未记录则贴在窗口右下角。
        """
        menu = tk.Menu(self.root, tearoff=0, bg=self.theme["bg_panel"],
                       fg=self.theme["text_primary"],
                       activebackground=self.theme["bg_hover"],
                       activeforeground=self.theme["text_primary"],
                       bd=0, font=fnt("body", self.k))
        build_fn(menu)
        menu.update_idletasks()
        mw, mh = menu.winfo_reqwidth(), menu.winfo_reqheight()
        from ui_theme import work_area
        wl, wt, wr, wb = work_area(self.root)
        if anchor is None:
            anchor = self._menu_anchor
        if anchor is None:
            anchor = (self.root.winfo_rootx() + self.root.winfo_width() - s(200, self.k),
                      self.root.winfo_rooty() + self.root.winfo_height())
        ax, ay = anchor
        # 入口多在窗口右下，优先向上展开；上方放不下再向下
        x, y = ax, ay - mh - s(6, self.k)
        if y < wt + 4:
            y = ay + s(6, self.k)
        x = max(wl + 4, min(x, wr - mw - 4))
        y = max(wt + 4, min(y, wb - mh - 4))
        try:
            menu.tk_popup(int(x), int(y))
        finally:
            menu.grab_release()

    def _open_more_menu(self, anchor=None):
        if anchor is not None:
            self._menu_anchor = anchor

        def build(menu):
            menu.add_command(label="📋  值日生任命", command=self._open_duty_admin)
            menu.add_command(label="🧩  插件 / 悬浮球", command=self._open_plugin_menu)
            menu.add_command(label="⇄  局域网连接（手机）", command=self._open_lan)
            menu.add_separator()
            menu.add_command(label="⏱  测试倒计时窗口", command=self._toggle_overlay_manual)
            menu.add_command(label="⚙  调试工具", command=self._open_debug_tool)
            menu.add_command(label="ℹ  版本信息", command=self._show_version_info)
        self._popup_menu(build)

    def _open_plugin_menu(self):
        def build(menu):
            menu.add_command(label="◉  显示悬浮球", command=self._show_floating_ball)
            menu.add_command(label="🛒  插件市场（在线安装）", command=self._open_plugin_market)
            menu.add_separator()
            infos, entries = [], []
            try:
                import plugin_api
                infos = plugin_api.plugin_infos()
                entries = list(plugin_api.main_menu_items())
            except Exception as exc:
                print(f"[UI] 读取插件列表失败：{exc}")
            entries += list(self._plugin_top_buttons)
            if not infos:
                menu.add_command(label="（未发现插件）", state="disabled")
            switchable = [i for i in infos
                          if not (i["enabled"] and i["ok"] and i["has_entry"])]
            if switchable:
                menu.add_command(label="── 插件开关（启用 / 禁用）──", state="disabled")
            for info in switchable:
                pid = info["id"]
                var = self._plugin_vars.get(pid)
                if var is None:
                    var = tk.BooleanVar(value=info["enabled"])
                    self._plugin_vars[pid] = var
                else:
                    var.set(info["enabled"])
                state = "已禁用" if not info["enabled"] else ("加载失败" if not info["ok"] else "已启用")
                menu.add_checkbutton(
                    label=f"{info['name']}  v{info['version']}  ·  {state}",
                    variable=var,
                    command=lambda i=pid, v=var, n=info["name"]: self._toggle_plugin(i, v, n))
            if entries:
                menu.add_separator()
                menu.add_command(label="── 打开插件功能 ──", state="disabled")
                for label, callback in entries:
                    menu.add_command(label=label,
                                     command=lambda cb=callback: self._run_plugin_entry(cb))
        self._popup_menu(build)
