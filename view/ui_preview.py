"""
课程表新风格 UI 预览（独立文件，不覆盖原程序、不改启动流程）

运行：
    py ui_preview.py

可切换：教师端 / 查看信息 / 开机报表；浅色 / 深色 / 跟随系统。
课表数据直接读取 schedule_core；积分榜优先读真实数据，缺失时用示例数据展示效果。
预览窗口底部的控制条仅用于预览，不属于最终界面设计。
"""

from __future__ import annotations

import tkinter as tk
from datetime import datetime, timedelta

from store import schedule_core as sch
from view import ui_tokens as T
from view.ui_tokens import (WindowShell, Theme, fnt, s, rounded_rect, drop_shadow,
                       gradient_rect, countdown_bar, pill, detect_system_theme)


# ========== 数据（真实优先，缺失回退示例） ==========
def load_group_scores() -> list[tuple[str, int]]:
    try:
        from store import score_records as sr
        students = sr.load_students()
        groups = sr.load_groups()
        rows = []
        for cls in dict.fromkeys(list(groups) + list(students)):
            for gname, _count, total in sr.points_group_rows(students, groups, cls):
                rows.append((gname, int(total)))
        if rows:
            rows.sort(key=lambda x: -x[1])
            return rows[:5]
    except Exception:
        pass
    return [("钱思陈组", 128), ("陆思涵组", 116), ("郭锦程组", 104)]


def display_group_scores() -> tuple[list[tuple[str, int]], bool]:
    """预览展示前 3 名（与参考图一致）；真实全 0 时用示例分数便于观察排版。
    返回 (rows, is_sample)。"""
    rows = load_group_scores()
    if all(score == 0 for _, score in rows[:3]):
        return [("钱思陈组", 128), ("陆思涵组", 116), ("郭锦程组", 104)], True
    return rows[:3], False


def load_hygiene_items() -> list[tuple[str, int]]:
    return [("一组", -3), ("三组", -2), ("五组", -1)]


def countdown_info() -> dict:
    """尽量用真实的当前/下一节课；非上课时段给示例，保证预览能看到倒计时卡效果。"""
    try:
        info = sch.find_current_period()
        if info.get("state") == "in_class" and info.get("current_end"):
            now = sch.now()
            end = datetime.combine(now.date(), info["current_end"])
            sec = max(0, int((end - now).total_seconds()))
            return {"subject": info.get("current_subject", "数学"),
                    "period": info.get("current_name", "第2节"),
                    "range": f"{info['current_start']:%H:%M} – {info['current_end']:%H:%M}",
                    "seconds": sec, "prebell": False, "progress": 0.45}
    except Exception:
        pass
    return {"subject": "数学", "period": "第 2 节", "range": "09:00 – 09:45",
            "seconds": 218, "prebell": True, "progress": 0.62}


def fmt_mmss(sec: int) -> str:
    return f"{sec // 60:02d}:{sec % 60:02d}"


# ========== 整页绘制 ==========
class PageCanvas(tk.Canvas):
    """在一张 Canvas 上按参考图精确绘制页面，支持点击命中。"""

    def __init__(self, parent, theme: Theme, k: float, screen: str, **kw):
        super().__init__(parent, bg=theme["bg_window"], bd=0,
                         highlightthickness=0, **kw)
        self.theme = theme
        self.k = k
        self.screen = screen
        self.bind("<Configure>", lambda e: self.render())
        # 点击处理
        self.bind("<Button-1>", self._on_click)

    def _on_click(self, event):
        tags = self.gettags("current")
        if not tags:
            return
        if "btn_score" in tags:
            self._toast("学生积分（预览）")
        elif "btn_hygiene" in tags:
            self._toast("卫生管理（预览）")
        elif "btn_settings" in tags:
            self._toast("设置（预览）")
        elif "cell" in tags:
            self._toast("课程格点击 → 调课菜单（预览）")

    def _toast(self, text: str):
        if hasattr(self.master, "show_toast"):
            self.master.show_toast(text)

    def render(self):
        self.delete("all")
        self.configure(bg=self.theme["bg_window"])
        w, h = self.winfo_width(), self.winfo_height()
        if w < 100 or h < 100:
            return
        if self.screen == "teacher":
            self._render_teacher(w, h)
        elif self.screen == "viewer":
            self._render_viewer(w, h)
        elif self.screen == "report":
            self._render_report(w, h)

    # ---------- 课程表左栏（教师端 / 查看信息共用） ----------
    def _draw_schedule(self, x0, y0, x1, y1, interactive: bool):
        t, k = self.theme, self.k
        gap = s(T.SPACING["cell_gap"], k)
        blocks = sch.BLOCKS[:8]   # 参考图 8 行
        days = sch.WEEKDAY_NAMES[:5]
        c0_w = s(66, k)                      # 时间列宽
        head_h = s(34, k)                    # 表头行高
        header_labels = ["时间"] + [d.replace("星期", "周") for d in days]

        # 表头
        for ci, label in enumerate(header_labels):
            cx0 = x0 + (0 if ci == 0 else c0_w + gap + (ci - 1) * ((x1 - x0 - c0_w - gap - 4 * gap) / 5 + gap))
            if ci == 0:
                cx1 = x0 + c0_w
            else:
                col_w = (x1 - x0 - c0_w - gap - 4 * gap) / 5
                cx0 = x0 + c0_w + gap + (ci - 1) * (col_w + gap)
                cx1 = cx0 + col_w
            self.create_text((cx0 + cx1) / 2, y0 + head_h / 2, text=label,
                             font=fnt("body", k, bold=True),
                             fill=t["text_secondary"], anchor="center")

        # 高亮单元格（示例：周二第2节 数学；真实上课时按当前节次）
        hi = (1, 2)
        try:
            info = sch.find_current_period()
            if info.get("state") == "in_class" and info.get("current_period") is not None:
                hi = (info["day"], info["current_period"])
        except Exception:
            pass

        grid_y = y0 + head_h + s(4, k)
        rows = len(blocks)
        cell_h = (y1 - grid_y - (rows - 1) * gap) / rows
        col_w = (x1 - x0 - c0_w - gap - 4 * gap) / 5

        for ri, block in enumerate(blocks):
            cy0 = grid_y + ri * (cell_h + gap)
            cy1 = cy0 + cell_h
            # 时间列两行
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
                is_hi = (di, block["id"]) == hi
                tags = ("cell",) if interactive else ()
                r = s(T.RADIUS["cell"], k)
                rounded_rect(self, cx0, cy0, cx1, cy1, r, fill=bg,
                             outline=t["accent"] if is_hi else "",
                             width=max(1, s(1.5, k)) if is_hi else 0, tags=tags)
                self.create_text((cx0 + cx1) / 2, (cy0 + cy1) / 2,
                                 text=subject, font=fnt("card_subject", k),
                                 fill=fg, anchor="center", tags=tags)
                if is_hi:
                    dr = s(3, k)
                    self.create_oval(cx1 - s(13, k) - dr, cy0 + s(11, k) - dr,
                                     cx1 - s(13, k) + dr, cy0 + s(11, k) + dr,
                                     fill=t["accent"], outline="", tags=tags)

    # ---------- 倒计时卡 ----------
    def _draw_countdown(self, x0, y0, x1, y1):
        t, k = self.theme, self.k
        info = countdown_info()
        r = s(T.RADIUS["card"], k)
        drop_shadow(self, x0, y0, x1, y1, r, t, k)
        gradient_rect(self, x0, y0, x1, y1,
                      t["countdown_bg_top"], t["countdown_bg_bottom"],
                      horizontal=False, r=r, steps=48)
        pad = s(18, k)
        # 上行：距离「数学」上课 + 预备铃胶囊
        self.create_text(x0 + pad, y0 + pad + s(6, k),
                         text=f"距离「{info['subject']}」上课",
                         font=fnt("caption", k), fill=t["countdown_text_dim"], anchor="w")
        pw, ph = s(58, k), s(22, k)
        pill(self, x1 - pad - pw, y0 + pad - s(2, k), x1 - pad, y0 + pad - s(2, k) + ph,
             "预备铃" if info["prebell"] else "上课中",
             t["warn_soft"], t["warn"], fnt("caption", k, bold=True))
        # 大号倒计时
        self.create_text(x0 + pad, y0 + pad + s(38, k), text=fmt_mmss(info["seconds"]),
                         font=fnt("display", k, bold=True, mono=True),
                         fill=t["countdown_text"], anchor="w")
        # 节次
        self.create_text(x0 + pad, y0 + pad + s(76, k),
                         text=f"{info['period']} · {info['range']}",
                         font=fnt("caption", k), fill=t["countdown_text_dim"], anchor="w")
        # 真实倒计时条：已走过部分灰化，剩余部分彩色
        pb_y = y1 - s(20, k)
        countdown_bar(self, x0 + pad, pb_y, x1 - pad, pb_y + s(5, k),
                      1 - info["progress"], t["progress_from"], t["progress_to"],
                      t["progress_track"], r=s(2.5, k))

    # ---------- 榜单卡 ----------
    def _draw_rank_card(self, x0, y0, x1, y1, title: str,
                        rows: list[tuple[str, int]], suffix: str = "",
                        max_rows: int = 3):
        t, k = self.theme, self.k
        r = s(T.RADIUS["card"], k)
        drop_shadow(self, x0, y0, x1, y1, r, t, k)
        rounded_rect(self, x0, y0, x1, y1, r, fill=t["bg_panel"],
                     outline=t["border"], width=s(1, k))
        pad = s(16, k)
        self.create_text(x0 + pad, y0 + pad + s(4, k), text=title,
                         font=fnt("section", k, bold=True),
                         fill=t["text_secondary"], anchor="w")
        top = y0 + pad + s(34, k)
        row_h = s(34, k)
        badge = s(20, k)
        for idx, (name, score) in enumerate(rows[:max_rows]):
            cy = top + idx * row_h + row_h / 2
            bx0 = x0 + pad
            badge_bg = t["accent_soft"] if idx == 0 else t["bg_cell"]
            badge_fg = t["accent"] if idx == 0 else t["text_secondary"]
            rounded_rect(self, bx0, cy - badge / 2, bx0 + badge, cy + badge / 2,
                         badge / 2, fill=badge_bg)
            self.create_text(bx0 + badge / 2, cy, text=str(idx + 1),
                             font=fnt("caption", k, bold=True),
                             fill=badge_fg, anchor="center")
            self.create_text(bx0 + badge + s(12, k), cy, text=name,
                             font=fnt("body", k), fill=t["text_primary"], anchor="w")
            self.create_text(x1 - pad, cy, text=f"{score}{suffix}",
                             font=fnt("body", k, bold=True),
                             fill=t["text_primary"], anchor="e")

    # ---------- 教师端 ----------
    def _render_teacher(self, w, h):
        t, k = self.theme, self.k
        pad = s(T.SPACING["pad_x"], k)
        top = s(10, k)
        split_x = int(w * 0.65)
        # 分隔线
        self.create_line(split_x, top, split_x, h - s(10, k), fill=t["border"], width=s(1, k))
        # 左：课程表
        self._draw_schedule(pad, top + s(8, k), split_x - pad, h - s(28, k), interactive=True)
        # 右栏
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
        scores, sample = display_group_scores()
        self._draw_rank_card(rx0, rank_y, rx1, rank_y + rank_h,
                             "本周小组积分" + ("（示例）" if sample else ""), scores)
        # 三个入口按钮
        btn_y = rank_y + rank_h + s(T.SPACING["card_gap"], k)
        btn_h = s(44, k)
        gap = s(10, k)
        bw = (rx1 - rx0 - 2 * gap) / 3
        specs = [("积分", "primary", "btn_score"),
                 ("卫生", "secondary", "btn_hygiene"),
                 ("设置", "secondary", "btn_settings")]
        for i, (label, style, tag) in enumerate(specs):
            bx0 = rx0 + i * (bw + gap)
            bx1 = bx0 + bw
            fill = t["accent"] if style == "primary" else t["bg_panel"]
            fg = t["text_on_accent"] if style == "primary" else t["text_primary"]
            rounded_rect(self, bx0, btn_y, bx1, btn_y + btn_h, s(T.RADIUS["button"], k),
                         fill=fill, outline="" if style == "primary" else t["border"],
                         width=s(1, k), tags=(tag,))
            self.create_text((bx0 + bx1) / 2, btn_y + btn_h / 2, text=label,
                             font=fnt("body", k, bold=True), fill=fg,
                             anchor="center", tags=(tag,))
        foot_y = btn_y + btn_h + s(14, k)
        pill(self, rx0, foot_y, rx0 + s(148, k), foot_y + s(26, k),
             "后台服务运行中", t["success_soft"], t["success"],
             fnt("caption", k, bold=True), dot=True, dot_color=t["success"])

    # ---------- 查看信息（只读，无任何按钮 / 交互入口） ----------
    def _render_viewer(self, w, h):
        t, k = self.theme, self.k
        pad = s(T.SPACING["pad_x"], k)
        split_x = int(w * 0.65)
        self.create_line(split_x, s(10, k), split_x, h - s(10, k),
                         fill=t["border"], width=s(1, k))
        # 只读课表：interactive=False，无操作菜单
        self._draw_schedule(pad, s(18, k), split_x - pad, h - s(28, k), interactive=False)
        rx0, rx1 = split_x + pad, w - pad
        now = datetime.now()
        self.create_text(rx0, s(28, k), text=now.strftime("%Y-%m-%d"),
                         font=fnt("body", k), fill=t["text_secondary"], anchor="w")
        self.create_text(rx1, s(28, k), text=now.strftime("%H:%M"),
                         font=fnt("clock", k, bold=True), fill=t["text_primary"], anchor="e")
        cy0 = s(56, k)
        self._draw_countdown(rx0, cy0, rx1, cy0 + s(168, k))
        ry = cy0 + s(168, k) + s(T.SPACING["card_gap"], k)
        scores, sample = display_group_scores()
        self._draw_rank_card(rx0, ry, rx1, ry + s(150, k),
                             "本周小组积分" + ("（示例）" if sample else ""), scores)
        # 无任何按钮

    # ---------- 开机统计报表 ----------
    def _render_report(self, w, h):
        t, k = self.theme, self.k
        pad = s(24, k)
        gap = s(20, k)
        half = (w - 2 * pad - gap) / 2
        top = s(24, k)
        card_h = h - 2 * top
        scores, sample = display_group_scores()
        self._draw_rank_card(pad, top, pad + half, top + card_h,
                             "⭐ 小组积分" + ("（示例）" if sample else ""),
                             scores, max_rows=5)
        x2 = pad + half + gap
        # 卫生扣分卡（负数显示）
        rows = [(name, abs(score)) for name, score in load_hygiene_items()]
        self._draw_rank_card(x2, top, x2 + half, top + card_h,
                             "🧹 卫生扣分", rows, suffix=" 分", max_rows=5)


# ========== 预览主程序 ==========
class PreviewApp:
    def __init__(self, root: tk.Tk):
        T_mod = T
        T_mod.detect_system_theme()
        from view.ui_theme import enable_high_dpi, fit_geometry
        enable_high_dpi()
        self.root = root
        enable_high_dpi(root)
        fit_geometry(root, 1120, 700, 960, 600)
        T.sync_dpi(root)
        self.k = T.dpi_scale(root)
        self.theme_mode = detect_system_theme()   # light / dark / system
        self.screen = "teacher"                   # teacher / viewer / report
        self.toast = None

        root.title("课程表 · 七年级10班")
        self.shell = WindowShell(root, self.theme(), self.k,
                                 title="课程表 · 七年级10班")
        self.shell.build()
        self.page = None
        self._build_page()
        self._build_controlbar()

    def theme(self) -> Theme:
        mode = detect_system_theme() if self.theme_mode == "system" else self.theme_mode
        return Theme(mode)

    def _build_page(self):
        if self.page:
            self.page.destroy()
        self.page = PageCanvas(self.shell.content, self.theme(), self.k,
                               self.screen)
        self.page.pack(fill=tk.BOTH, expand=True)

    def _rebuild(self):
        t = self.theme()
        self.shell.apply_theme(t)
        self._build_page()
        # 更新控制条配色
        self.ctrl.configure(bg=t["bg_cell"])
        for b in self.ctrl_btns:
            b.configure(bg=t["bg_panel"], fg=t["text_primary"],
                        activebackground=t["bg_hover"])
        for sep in self.ctrl_seps:
            sep.configure(bg=t["border"])
        self.ctrl_hint.configure(bg=t["bg_cell"], fg=t["text_muted"])

    def show_toast(self, text: str):
        if self.toast:
            self.toast.destroy()
        t = self.theme()
        self.toast = tk.Toplevel(self.root)
        self.toast.overrideredirect(True)
        self.toast.configure(bg=t["bg_panel"])
        tk.Label(self.toast, text=text, font=fnt("body", self.k),
                 bg=t["bg_panel"], fg=t["text_primary"], padx=16, pady=8)\
            .pack()
        self.toast.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - self.toast.winfo_width()) // 2
        y = self.root.winfo_rooty() + self.root.winfo_height() - s(90, self.k)
        self.toast.geometry(f"+{x}+{y}")
        self.toast.after(1200, self.toast.destroy)

    def _build_controlbar(self):
        t = self.theme()
        self.ctrl = tk.Frame(self.root, bg=t["bg_cell"], height=s(34, self.k))
        self.ctrl.pack(fill=tk.X, side=tk.BOTTOM)
        self.ctrl.pack_propagate(False)
        self.ctrl_btns = []
        self.ctrl_seps = []
        groups = [
            ("教师端", lambda: self._set_screen("teacher")),
            ("查看信息", lambda: self._set_screen("viewer")),
            ("开机报表", lambda: self._set_screen("report")),
            ("|", None),
            ("浅色", lambda: self._set_theme("light")),
            ("深色", lambda: self._set_theme("dark")),
            ("跟随系统", lambda: self._set_theme("system")),
        ]
        for label, cmd in groups:
            if cmd is None:
                sep = tk.Frame(self.ctrl, bg=t["border"], width=1)
                sep.pack(side=tk.LEFT, padx=6, pady=6)
                self.ctrl_seps.append(sep)
                continue
            b = tk.Button(self.ctrl, text=label, command=cmd,
                          bg=t["bg_panel"], fg=t["text_primary"],
                          activebackground=t["bg_hover"], relief=tk.FLAT,
                          font=fnt("micro", self.k), padx=10, pady=3, cursor="hand2")
            b.pack(side=tk.LEFT, padx=2)
            self.ctrl_btns.append(b)
        self.ctrl_hint = tk.Label(self.ctrl, text="预览控制条（非设计内容，Esc 退出）",
                                  bg=t["bg_cell"], fg=t["text_muted"],
                                  font=fnt("micro", self.k))
        self.ctrl_hint.pack(side=tk.RIGHT, padx=10)

    def _set_screen(self, screen: str):
        self.screen = screen
        self._build_page()

    def _set_theme(self, mode: str):
        self.theme_mode = mode
        self._rebuild()


def main():
    root = tk.Tk()
    PreviewApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
