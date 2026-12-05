"""课表编辑（开源插件）

- 按「星期 × 节次」直接编辑基础课表科目
- 支持一键清除临时调课、恢复出厂课表
- 保存后写入 timetable_config.json，主界面课程网格立即刷新

源仓库：https://gitee.com/lu-yuhan20140623/710
"""

import tkinter as tk
from tkinter import messagebox

import ui as theme

PLUGIN = {
    "id": "schedule_editor",
    "name": "课表编辑",
    "version": "1.0.0",
    "api_version": 2,
    "description": "按星期与节次编辑基础课表，支持清除临时调课与恢复默认",
    "author": "710",
    "requires": [],
    "priority": 31,
    "category": "课表",
    "tags": ["课表", "课程", "调课", "开源"],
    "open_source": "https://gitee.com/lu-yuhan20140623/710/blob/master/plugins/schedule_editor.py",
}

FONT = "Microsoft YaHei UI"
_WINDOW = None


def register(ctx):
    ctx.ui.add_main_menu("📅  课表编辑", lambda: open_window(ctx), order=31)


def open_window(ctx):
    global _WINDOW
    if _WINDOW is not None and _WINDOW.win.winfo_exists():
        _WINDOW.win.lift()
        return _WINDOW
    _WINDOW = ScheduleEditor(ctx)
    return _WINDOW


class ScheduleEditor:
    def __init__(self, ctx):
        self.ctx = ctx
        self.win = tk.Toplevel(getattr(ctx, "app", None) or tk._default_root)
        self.win.title("课表编辑 · 课程表")
        self.win.configure(bg=theme.BG_MAIN)
        self.win.geometry("900x560")
        self.win.minsize(760, 480)
        theme.make_free_window(self.win)
        self.cells = {}
        self._build()

    def _build(self):
        config = self.ctx.schedule.config()
        periods = sorted(config["periods"].keys(), key=int)
        weekdays = self.ctx.schedule.weekdays()

        tk.Label(self.win, text="课表编辑", font=(FONT, 17, "bold"),
                 bg=theme.BG_MAIN, fg=theme.FG_ACCENT).pack(pady=(14, 2))
        tk.Label(self.win, text="直接修改基础课表；留空表示该节没有课程",
                 font=(FONT, 9), bg=theme.BG_MAIN, fg=theme.FG_DIM).pack()

        grid = tk.Frame(self.win, bg=theme.BG_PANEL)
        grid.pack(fill=tk.BOTH, expand=True, padx=16, pady=10)

        tk.Label(grid, text="节次", font=(FONT, 9, "bold"), bg=theme.BG_PANEL,
                 fg=theme.FG_DIM).grid(row=0, column=0, padx=6, pady=6)
        for col, day in enumerate(weekdays, start=1):
            tk.Label(grid, text=day, font=(FONT, 10, "bold"), bg=theme.BG_PANEL,
                     fg=theme.FG_TEXT).grid(row=0, column=col, padx=4, pady=6,
                                            sticky="ew")
            grid.columnconfigure(col, weight=1)

        for row, period in enumerate(periods, start=1):
            start = config["periods"][period]["start"]
            tk.Label(grid, text=f"第{period}节\n{start}", font=(FONT, 9),
                     bg=theme.BG_PANEL, fg=theme.FG_DIM,
                     justify=tk.CENTER).grid(row=row, column=0, padx=6, pady=3)
            for col, day in enumerate(range(len(weekdays)), start=1):
                value = config["schedule"].get(str(day), {}).get(period, "")
                var = tk.StringVar(value=value)
                entry = tk.Entry(grid, textvariable=var, width=10, justify=tk.CENTER,
                                 font=(FONT, 10))
                entry.grid(row=row, column=col, padx=4, pady=3, sticky="ew")
                self.cells[(day, period)] = var

        self.hint = tk.Label(self.win, text=self._override_text(), font=(FONT, 9),
                             bg=theme.BG_MAIN, fg=theme.FG_DIM)
        self.hint.pack()

        actions = tk.Frame(self.win, bg=theme.BG_MAIN)
        actions.pack(fill=tk.X, padx=16, pady=(6, 14))
        self._button(actions, "保存并应用", self._save, primary=True).pack(side=tk.RIGHT)
        self._button(actions, "清除临时调课", self._clear_overrides).pack(side=tk.RIGHT, padx=8)
        self._button(actions, "恢复默认课表", self._reset).pack(side=tk.RIGHT)
        self._button(actions, "关闭", self.win.destroy).pack(side=tk.LEFT)

        self.win.bind("<Escape>", lambda e: self.win.destroy())

    def _override_text(self) -> str:
        overrides = self.ctx.schedule.overrides()
        if not overrides:
            return "当前没有临时调课"
        return f"当前有 {len(overrides)} 处临时调课，可在保存后点「清除临时调课」还原"

    def _button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, font=(FONT, 10),
                         bg=theme.FG_ACCENT if primary else theme.BG_CELL,
                         fg="#101018" if primary else theme.FG_TEXT,
                         activebackground=theme.BG_CELL_ALT,
                         activeforeground=theme.FG_TEXT, relief=tk.FLAT,
                         padx=14, pady=5, cursor="hand2")

    def _save(self):
        schedule = {}
        for (day, period), var in self.cells.items():
            schedule.setdefault(str(day), {})[str(period)] = var.get().strip()
        try:
            self.ctx.schedule.set_schedule(schedule)
        except ValueError as exc:
            messagebox.showwarning("课表编辑", str(exc), parent=self.win)
            return
        self.hint.config(text=self._override_text())
        messagebox.showinfo("课表编辑", "课表已保存，主界面已刷新。", parent=self.win)

    def _clear_overrides(self):
        if not self.ctx.schedule.overrides():
            messagebox.showinfo("课表编辑", "当前没有临时调课。", parent=self.win)
            return
        if not messagebox.askyesno("清除调课", "确定清除全部临时调课吗？", parent=self.win):
            return
        self.ctx.schedule.clear_overrides()
        self.hint.config(text=self._override_text())

    def _reset(self):
        if not messagebox.askyesno("恢复默认", "确定恢复出厂课表吗？时间表不会受影响。",
                                   parent=self.win):
            return
        self.ctx.schedule.reset_schedule()
        self.win.destroy()
        open_window(self.ctx)
