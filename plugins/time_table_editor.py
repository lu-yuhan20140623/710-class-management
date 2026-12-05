"""时间表编辑（开源插件）

- 编辑每天第 1~N 节课的开始 / 结束时间
- 编辑午间小练、晚辅的时间与名称（含周一至周五小练科目）
- 保存后写入 timetable_config.json，主界面、倒计时、悬浮球同步生效
- 可一键恢复出厂时间表

源仓库：https://gitee.com/lu-yuhan20140623/710
"""

import tkinter as tk
from tkinter import messagebox, ttk

import ui as theme

PLUGIN = {
    "id": "time_table_editor",
    "name": "时间表编辑",
    "version": "1.0.0",
    "api_version": 2,
    "description": "可视化修改每节课与午间小练、晚辅的时间，保存后全端生效",
    "author": "710",
    "requires": [],
    "priority": 30,
    "category": "课表",
    "tags": ["时间表", "作息", "课表", "开源"],
    "open_source": "https://gitee.com/lu-yuhan20140623/710/blob/master/plugins/time_table_editor.py",
}

FONT = "Microsoft YaHei UI"
_WINDOW = None


def register(ctx):
    ctx.ui.add_main_menu("⏰  时间表编辑", lambda: open_window(ctx), order=30)


def open_window(ctx):
    global _WINDOW
    if _WINDOW is not None and _WINDOW.win.winfo_exists():
        _WINDOW.win.lift()
        return _WINDOW
    _WINDOW = TimeTableEditor(ctx)
    return _WINDOW


class TimeTableEditor:
    def __init__(self, ctx):
        self.ctx = ctx
        self.win = tk.Toplevel(getattr(ctx, "app", None) or tk._default_root)
        self.win.title("时间表编辑 · 课程表")
        self.win.configure(bg=theme.BG_MAIN)
        self.win.geometry("560x680")
        self.win.minsize(520, 560)
        theme.make_free_window(self.win)
        self.period_rows = {}
        self.practice_subject_rows = {}
        self._build()

    def _build(self):
        config = self.ctx.schedule.config()

        tk.Label(self.win, text="时间表编辑", font=(FONT, 17, "bold"),
                 bg=theme.BG_MAIN, fg=theme.FG_ACCENT).pack(pady=(14, 2))
        tk.Label(self.win, text="时间格式 HH:MM，保存后主界面与倒计时立即生效",
                 font=(FONT, 9), bg=theme.BG_MAIN, fg=theme.FG_DIM).pack()

        body = tk.Frame(self.win, bg=theme.BG_MAIN)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=10)

        # ---- 正课 ----
        self._section(body, "正课时间")
        grid = tk.Frame(body, bg=theme.BG_PANEL)
        grid.pack(fill=tk.X, pady=(0, 8))
        for col, text in enumerate(("节次", "开始", "结束")):
            tk.Label(grid, text=text, font=(FONT, 9, "bold"), bg=theme.BG_PANEL,
                     fg=theme.FG_DIM).grid(row=0, column=col, padx=8, pady=6)
        for row, (period, value) in enumerate(sorted(config["periods"].items(),
                                                     key=lambda kv: int(kv[0])), start=1):
            tk.Label(grid, text=f"第 {period} 节", font=(FONT, 10), bg=theme.BG_PANEL,
                     fg=theme.FG_TEXT).grid(row=row, column=0, padx=8, pady=3, sticky="w")
            start_var = tk.StringVar(value=value["start"])
            end_var = tk.StringVar(value=value["end"])
            tk.Entry(grid, textvariable=start_var, width=8, justify=tk.CENTER,
                     font=(FONT, 10)).grid(row=row, column=1, padx=8, pady=3)
            tk.Entry(grid, textvariable=end_var, width=8, justify=tk.CENTER,
                     font=(FONT, 10)).grid(row=row, column=2, padx=8, pady=3)
            self.period_rows[period] = (start_var, end_var)

        # ---- 午间小练 ----
        self._section(body, "午间小练")
        practice = config["practice"]
        practice_box = tk.Frame(body, bg=theme.BG_PANEL)
        practice_box.pack(fill=tk.X, pady=(0, 8))
        self.practice_name = tk.StringVar(value=practice["name"])
        self.practice_start = tk.StringVar(value=practice["start"])
        self.practice_end = tk.StringVar(value=practice["end"])
        line = tk.Frame(practice_box, bg=theme.BG_PANEL)
        line.pack(fill=tk.X, padx=8, pady=(8, 4))
        tk.Label(line, text="名称", font=(FONT, 9), bg=theme.BG_PANEL,
                 fg=theme.FG_DIM).pack(side=tk.LEFT)
        tk.Entry(line, textvariable=self.practice_name, width=10,
                 font=(FONT, 10)).pack(side=tk.LEFT, padx=(6, 14))
        tk.Entry(line, textvariable=self.practice_start, width=7, justify=tk.CENTER,
                 font=(FONT, 10)).pack(side=tk.LEFT)
        tk.Label(line, text="~", bg=theme.BG_PANEL, fg=theme.FG_DIM).pack(side=tk.LEFT, padx=4)
        tk.Entry(line, textvariable=self.practice_end, width=7, justify=tk.CENTER,
                 font=(FONT, 10)).pack(side=tk.LEFT)
        subjects = tk.Frame(practice_box, bg=theme.BG_PANEL)
        subjects.pack(fill=tk.X, padx=8, pady=(0, 8))
        weekdays = self.ctx.schedule.weekdays()
        for index, day in enumerate(weekdays):
            tk.Label(subjects, text=day[1:], font=(FONT, 9), bg=theme.BG_PANEL,
                     fg=theme.FG_DIM).grid(row=0, column=index, padx=4)
            var = tk.StringVar(value=practice["subjects"].get(str(index), ""))
            tk.Entry(subjects, textvariable=var, width=6, justify=tk.CENTER,
                     font=(FONT, 9)).grid(row=1, column=index, padx=4)
            self.practice_subject_rows[index] = var

        # ---- 晚辅 ----
        self._section(body, "晚辅")
        evening = config["evening"]
        evening_box = tk.Frame(body, bg=theme.BG_PANEL)
        evening_box.pack(fill=tk.X, pady=(0, 8))
        self.evening_name = tk.StringVar(value=evening["name"])
        self.evening_start = tk.StringVar(value=evening["start"])
        self.evening_end = tk.StringVar(value=evening["end"])
        line = tk.Frame(evening_box, bg=theme.BG_PANEL)
        line.pack(fill=tk.X, padx=8, pady=8)
        tk.Label(line, text="名称", font=(FONT, 9), bg=theme.BG_PANEL,
                 fg=theme.FG_DIM).pack(side=tk.LEFT)
        tk.Entry(line, textvariable=self.evening_name, width=10,
                 font=(FONT, 10)).pack(side=tk.LEFT, padx=(6, 14))
        tk.Entry(line, textvariable=self.evening_start, width=7, justify=tk.CENTER,
                 font=(FONT, 10)).pack(side=tk.LEFT)
        tk.Label(line, text="~", bg=theme.BG_PANEL, fg=theme.FG_DIM).pack(side=tk.LEFT, padx=4)
        tk.Entry(line, textvariable=self.evening_end, width=7, justify=tk.CENTER,
                 font=(FONT, 10)).pack(side=tk.LEFT)

        # ---- 按钮 ----
        actions = tk.Frame(self.win, bg=theme.BG_MAIN)
        actions.pack(fill=tk.X, padx=16, pady=(0, 14))
        self._button(actions, "保存并应用", self._save, primary=True).pack(side=tk.RIGHT)
        self._button(actions, "恢复默认", self._reset).pack(side=tk.RIGHT, padx=8)
        self._button(actions, "关闭", self.win.destroy).pack(side=tk.LEFT)

        self.win.bind("<Escape>", lambda e: self.win.destroy())

    def _section(self, parent, text):
        tk.Label(parent, text=text, font=(FONT, 11, "bold"), bg=theme.BG_MAIN,
                 fg=theme.FG_TEXT, anchor=tk.W).pack(fill=tk.X, pady=(4, 2))

    def _button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, font=(FONT, 10),
                         bg=theme.FG_ACCENT if primary else theme.BG_CELL,
                         fg="#101018" if primary else theme.FG_TEXT,
                         activebackground=theme.BG_CELL_ALT,
                         activeforeground=theme.FG_TEXT, relief=tk.FLAT,
                         padx=14, pady=5, cursor="hand2")

    def _save(self):
        periods = {period: {"start": start.get(), "end": end.get()}
                   for period, (start, end) in self.period_rows.items()}
        try:
            self.ctx.schedule.set_periods(periods)
            self.ctx.schedule.set_practice(
                self.practice_start.get(), self.practice_end.get(),
                self.practice_name.get(),
                {str(day): var.get() for day, var in self.practice_subject_rows.items()})
            self.ctx.schedule.set_evening(
                self.evening_start.get(), self.evening_end.get(), self.evening_name.get())
        except ValueError as exc:
            messagebox.showwarning("时间表编辑", str(exc), parent=self.win)
            return
        messagebox.showinfo("时间表编辑", "已保存并应用，倒计时与提醒已同步更新。",
                            parent=self.win)

    def _reset(self):
        if not messagebox.askyesno("恢复默认", "确定恢复出厂时间表吗？课表科目不会受影响。",
                                   parent=self.win):
            return
        self.ctx.schedule.reset_timetable()
        self.win.destroy()
        open_window(self.ctx)
