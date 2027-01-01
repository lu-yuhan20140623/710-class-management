"""时间表 / 课表编辑（开源插件）

- 时间表：任意增删时间块（早读、正课、午间、晚辅……），名称 / 开始 / 结束都能改
- 课表：按「星期 × 时间块」编辑科目，下拉框按最近使用时间排序，新科目保存后自动加入
- 预备铃：每个时间块单独设置是否响铃、提前多久、预备铃前多久开始倒计时
- 保存后写入 timetable_config.json，主界面、倒计时、悬浮球、手机端立即生效

源仓库：https://gitee.com/lu-yuhan20140623/710
"""

import tkinter as tk
from datetime import datetime, timedelta
from tkinter import messagebox, ttk

import ui as theme

PLUGIN = {
    "id": "time_table_editor",
    "name": "时间表 / 课表编辑",
    "version": "2.1.1",
    "api_version": 2,
    "min_app_version": "3.2.0",
    "description": "增删任意时间块、自定义名称、下拉选择科目，每个时间块单独设置预备铃与倒计时，保存后全端生效",
    "author": "710",
    "requires": [],
    "priority": 30,
    "category": "课表",
    "tags": ["时间表", "课表", "作息", "预备铃", "开源"],
    "open_source": "https://gitee.com/lu-yuhan20140623/710/blob/master/plugins/time_table_editor.py",
}

FONT = "Microsoft YaHei UI"

# 预设科目：用户自己填写的科目会并入下拉框，并按最近使用时间倒序排列
PRESET_SUBJECTS = [
    "语文", "数学", "英语", "物理", "化学", "生物", "历史", "地理", "道法",
    "政治", "体育", "音乐", "美术", "信息", "班会", "选修课", "劳动", "心理",
    "早读", "自习",
]

_WINDOW = None


def _version_tuple(text) -> tuple:
    parts = []
    for chunk in str(text or "0").split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts or [0])


def _host_version(ctx) -> str:
    value = str(getattr(ctx, "version", "") or "").strip()
    if value:
        return value
    try:
        import version
        return str(version.VERSION)
    except Exception:
        return "0.0.0"


def _check_app_version(ctx) -> bool:
    """新版时间表依赖「时间块」数据，旧主程序读不到会报错，这里提前拦住并提示更新。"""
    need = str(PLUGIN.get("min_app_version") or "").strip()
    current = _host_version(ctx)
    if not need or _version_tuple(current) >= _version_tuple(need):
        return True
    parent = getattr(ctx, "app", None)
    if not isinstance(parent, tk.Misc):
        parent = None
    messagebox.showwarning(
        "需要更新主程序",
        f"「时间表 / 课表编辑」需要主程序 v{need} 以上，"
        f"当前主程序是 v{current}。\n\n"
        "请先更新主程序，再使用本插件。",
        parent=parent)
    return False


def register(ctx):
    ctx.ui.add_main_menu("⏰  时间表 / 课表编辑", lambda: open_window(ctx), order=30)


def open_window(ctx):
    global _WINDOW
    if not _check_app_version(ctx):
        return None
    if _WINDOW is not None and _WINDOW.win.winfo_exists():
        _WINDOW.win.lift()
        _WINDOW.win.focus_set()
        return _WINDOW
    _WINDOW = TimetableEditor(ctx)
    return _WINDOW


class TimetableEditor:
    def __init__(self, ctx):
        self.ctx = ctx
        self.win = tk.Toplevel(getattr(ctx, "app", None) or tk._default_root)
        self.win.title("时间表 / 课表编辑 · 课程表")
        self.win.configure(bg=theme.BG_MAIN)
        theme.make_free_window(self.win)

        self.config_data = self.ctx.schedule.config()
        self.block_rows = []       # 每行时间块：key/id/name/start/end/frame
        self.subject_vars = {}     # {(行 key, 星期): StringVar}
        self._tmp_key = 0

        self._build()
        self.win.bind("<Escape>", lambda e: self.win.destroy())

    # ===================== 界面 =====================
    def _build(self):
        tk.Label(self.win, text="时间表 / 课表编辑", font=(FONT, 17, "bold"),
                 bg=theme.BG_MAIN, fg=theme.FG_ACCENT).pack(pady=(14, 2))
        tk.Label(self.win, text="时间格式 HH:MM；保存后主界面、倒计时、悬浮球与手机端立即生效",
                 font=(FONT, 9), bg=theme.BG_MAIN, fg=theme.FG_DIM).pack()

        self.nb = ttk.Notebook(self.win)
        self.nb.pack(fill=tk.BOTH, expand=True, padx=16, pady=(10, 0))

        self._build_blocks_tab()
        self._build_schedule_tab()
        self._build_prebell_tab()

        actions = tk.Frame(self.win, bg=theme.BG_MAIN)
        actions.pack(fill=tk.X, padx=16, pady=10)
        self._button(actions, "保存并应用", self._save, primary=True).pack(side=tk.RIGHT)
        self._button(actions, "恢复默认", self._reset).pack(side=tk.RIGHT, padx=8)
        self._button(actions, "关闭", self.win.destroy).pack(side=tk.LEFT)

    # ---------- 时间表 ----------
    def _build_blocks_tab(self):
        tab = tk.Frame(self.nb, bg=theme.BG_PANEL)
        self.nb.add(tab, text="  时间表  ")

        tk.Label(tab, text="每行都是独立的提醒时间块，可自由增删、改名；不再区分正课 / 小练 / 晚辅",
                 font=(FONT, 9), bg=theme.BG_PANEL, fg=theme.FG_DIM,
                 anchor=tk.W).pack(fill=tk.X, padx=12, pady=(8, 4))

        header = tk.Frame(tab, bg=theme.BG_PANEL)
        header.pack(fill=tk.X, padx=12)
        header.columnconfigure(1, weight=1)
        tk.Label(header, text="", width=3, bg=theme.BG_PANEL).grid(row=0, column=0)
        tk.Label(header, text="名称", font=(FONT, 9, "bold"), bg=theme.BG_PANEL,
                 fg=theme.FG_DIM, anchor=tk.W).grid(row=0, column=1, sticky="ew", padx=4)
        tk.Label(header, text="开始", font=(FONT, 9, "bold"), bg=theme.BG_PANEL,
                 fg=theme.FG_DIM, width=8).grid(row=0, column=2, padx=4)
        tk.Label(header, text="", width=1, bg=theme.BG_PANEL).grid(row=0, column=3)
        tk.Label(header, text="结束", font=(FONT, 9, "bold"), bg=theme.BG_PANEL,
                 fg=theme.FG_DIM, width=8).grid(row=0, column=4, padx=4)
        tk.Label(header, text="操作", font=(FONT, 9, "bold"), bg=theme.BG_PANEL,
                 fg=theme.FG_DIM, width=6).grid(row=0, column=5, padx=(8, 12))

        outer = tk.Frame(tab, bg=theme.BG_PANEL)
        outer.pack(fill=tk.BOTH, expand=True, padx=12, pady=(2, 4))
        canvas = tk.Canvas(outer, bg=theme.BG_PANEL, highlightthickness=0, bd=0)
        bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)

        self.blocks_holder = tk.Frame(canvas, bg=theme.BG_PANEL)
        holder_id = canvas.create_window((0, 0), window=self.blocks_holder, anchor="nw")
        self.blocks_holder.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",
                    lambda e: canvas.itemconfigure(holder_id, width=e.width))
        canvas.bind("<MouseWheel>",
                    lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))

        for block in self.config_data["blocks"]:
            self._add_block_row(block)

        footer = tk.Frame(tab, bg=theme.BG_PANEL)
        footer.pack(fill=tk.X, padx=12, pady=(0, 8))
        self._button(footer, "＋ 添加时间块", self._add_block).pack(side=tk.LEFT)

    def _add_block_row(self, block):
        block_id = int(block.get("id", 0))
        if block_id > 0:
            key = block_id
        else:
            self._tmp_key -= 1
            key = self._tmp_key

        row = tk.Frame(self.blocks_holder, bg=theme.BG_CELL)
        row.pack(fill=tk.X, pady=3)
        row.columnconfigure(1, weight=1)

        name_var = tk.StringVar(value=str(block.get("name", "")))
        start_var = tk.StringVar(value=str(block.get("start", "08:00")))
        end_var = tk.StringVar(value=str(block.get("end", "08:45")))
        item = {"key": key, "id": block_id, "name": name_var,
                "start": start_var, "end": end_var, "frame": row,
                "prebell_enabled": tk.BooleanVar(
                    value=bool(block.get("prebell_enabled", True))),
                "prebell_ahead": tk.IntVar(
                    value=int(block.get("prebell_ahead_minutes", 2))),
                "prebell_lead": tk.IntVar(
                    value=int(block.get("countdown_lead_minutes", 2)))}
        self.block_rows.append(item)

        tk.Label(row, text="⋮⋮", width=3, bg=theme.BG_CELL, fg=theme.FG_DIM,
                 font=(FONT, 9)).grid(row=0, column=0)
        tk.Entry(row, textvariable=name_var, width=16, font=(FONT, 10))\
            .grid(row=0, column=1, sticky="ew", padx=4, pady=6)
        tk.Entry(row, textvariable=start_var, width=8, justify=tk.CENTER,
                 font=(FONT, 10)).grid(row=0, column=2, padx=4, pady=6)
        tk.Label(row, text="~", bg=theme.BG_CELL, fg=theme.FG_DIM)\
            .grid(row=0, column=3)
        tk.Entry(row, textvariable=end_var, width=8, justify=tk.CENTER,
                 font=(FONT, 10)).grid(row=0, column=4, padx=4, pady=6)
        tk.Button(row, text="删除", command=lambda: self._delete_block(item),
                  font=(FONT, 9), bg=theme.BG_DANGER, fg=theme.FG_DANGER,
                  activebackground=theme.BG_CELL_ALT, activeforeground=theme.FG_TEXT,
                  relief=tk.FLAT, padx=8, pady=2, cursor="hand2")\
            .grid(row=0, column=5, padx=(8, 8))
        return item

    def _add_block(self):
        last_end = self.block_rows[-1]["end"].get().strip() if self.block_rows else ""
        try:
            start_dt = datetime.strptime(last_end, "%H:%M") + timedelta(minutes=10)
        except ValueError:
            start_dt = datetime(2000, 1, 1, 8, 0)
        end_dt = start_dt + timedelta(minutes=45)
        self._add_block_row({
            "id": 0, "name": "新时间块",
            "start": start_dt.strftime("%H:%M"), "end": end_dt.strftime("%H:%M"),
        })
        self._rebuild_schedule_grid()
        self._rebuild_prebell_grid()

    def _delete_block(self, item):
        if len(self.block_rows) <= 1:
            messagebox.showwarning("时间表编辑", "至少需要保留一个时间块。",
                                   parent=self.win)
            return
        try:
            item["frame"].destroy()
        except tk.TclError:
            return
        self.block_rows.remove(item)
        for key in [k for k in self.subject_vars if k[0] == item["key"]]:
            self.subject_vars.pop(key, None)
        self._rebuild_schedule_grid()
        self._rebuild_prebell_grid()

    # ---------- 课表 ----------
    def _build_schedule_tab(self):
        tab = tk.Frame(self.nb, bg=theme.BG_PANEL)
        self.nb.add(tab, text="  课表  ")

        tk.Label(tab, text="下拉选择科目，也可以直接输入新科目；新科目保存后会自动加入下拉框",
                 font=(FONT, 9), bg=theme.BG_PANEL, fg=theme.FG_DIM,
                 anchor=tk.W).pack(fill=tk.X, padx=12, pady=(8, 4))

        self.schedule_grid = tk.Frame(tab, bg=theme.BG_PANEL)
        self.schedule_grid.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 8))

        # 用配置里的科目回填
        key_map = {item["id"]: item["key"] for item in self.block_rows if item["id"] > 0}
        for day_key, row in self.config_data["schedule"].items():
            try:
                day = int(day_key)
            except (TypeError, ValueError):
                continue
            for pid_text, subject in row.items():
                try:
                    pid = int(pid_text)
                except (TypeError, ValueError):
                    continue
                key = key_map.get(pid)
                if key is not None:
                    self.subject_vars[(key, day)] = tk.StringVar(value=subject)
        self._rebuild_schedule_grid()

    def _rebuild_schedule_grid(self):
        grid = self.schedule_grid
        for child in grid.winfo_children():
            child.destroy()

        weekdays = self.ctx.schedule.weekdays()
        values = self._subject_values()

        tk.Label(grid, text="时间块", font=(FONT, 9, "bold"), bg=theme.BG_PANEL,
                 fg=theme.FG_DIM, anchor=tk.W, width=12)\
            .grid(row=0, column=0, padx=4, pady=4, sticky="w")
        for col, day in enumerate(weekdays, start=1):
            tk.Label(grid, text=day, font=(FONT, 10, "bold"), bg=theme.BG_PANEL,
                     fg=theme.FG_TEXT).grid(row=0, column=col, padx=4, pady=4, sticky="ew")
            grid.columnconfigure(col, weight=1, uniform="day")

        for row, item in enumerate(self.block_rows, start=1):
            tk.Label(grid, textvariable=item["name"], font=(FONT, 10), width=12,
                     bg=theme.BG_PANEL, fg=theme.FG_TEXT, anchor=tk.W)\
                .grid(row=row, column=0, padx=4, pady=3, sticky="w")
            for col, day in enumerate(range(len(weekdays)), start=1):
                var = self.subject_vars.get((item["key"], day))
                if var is None:
                    var = tk.StringVar()
                    self.subject_vars[(item["key"], day)] = var
                box = ttk.Combobox(grid, textvariable=var, values=values, width=10,
                                   font=(FONT, 10), justify=tk.CENTER)
                box.grid(row=row, column=col, padx=4, pady=3, sticky="ew")
                box.bind("<FocusIn>",
                         lambda e, w=box: w.configure(values=self._subject_values()))
            grid.rowconfigure(row, weight=1)

    def _subject_values(self) -> list:
        usage = self.ctx.settings.get("subject_usage") or {}
        if not isinstance(usage, dict):
            usage = {}
        used = sorted((str(name) for name in usage),
                      key=lambda name: str(usage.get(name, "")), reverse=True)
        values = [name for name in used if name]
        for subject in PRESET_SUBJECTS:
            if subject not in values:
                values.append(subject)
        return values

    # ---------- 预备铃 ----------
    def _build_prebell_tab(self):
        tab = tk.Frame(self.nb, bg=theme.BG_PANEL)
        self.nb.add(tab, text="  预备铃  ")

        tk.Label(tab, text="每个时间块单独设置：关闭后该时段不响预备铃，倒计时直接到上课时间",
                 font=(FONT, 9), bg=theme.BG_PANEL, fg=theme.FG_DIM,
                 anchor=tk.W).pack(fill=tk.X, padx=12, pady=(8, 4))

        self.prebell_grid = tk.Frame(tab, bg=theme.BG_PANEL)
        self.prebell_grid.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 4))
        self._rebuild_prebell_grid()

        tk.Label(tab,
                 text=("预备铃提前 = 相对上课时间；倒计时提前 = 相对预备铃"
                       "（关闭预备铃时相对上课时间）。例如 2 + 2 = 上课前 4 分钟进入倒计时。"),
                 font=(FONT, 9), bg=theme.BG_PANEL, fg=theme.FG_DIM,
                 justify=tk.LEFT, anchor=tk.W, wraplength=760)\
            .pack(fill=tk.X, padx=12, pady=(0, 8))

    def _rebuild_prebell_grid(self):
        grid = self.prebell_grid
        for child in grid.winfo_children():
            child.destroy()

        for col, text in enumerate(("时间块", "预备铃", "提前（分钟）",
                                    "倒计时提前（分钟）")):
            tk.Label(grid, text=text, font=(FONT, 9, "bold"), bg=theme.BG_PANEL,
                     fg=theme.FG_DIM, anchor=tk.W)\
                .grid(row=0, column=col, padx=6, pady=4, sticky="w")
        grid.columnconfigure(0, weight=1)

        for row, item in enumerate(self.block_rows, start=1):
            tk.Label(grid, textvariable=item["name"], font=(FONT, 10),
                     bg=theme.BG_PANEL, fg=theme.FG_TEXT, anchor=tk.W)\
                .grid(row=row, column=0, padx=6, pady=3, sticky="w")
            tk.Checkbutton(grid, variable=item["prebell_enabled"],
                           font=(FONT, 10), bg=theme.BG_PANEL, fg=theme.FG_TEXT,
                           activebackground=theme.BG_PANEL,
                           activeforeground=theme.FG_ACCENT,
                           selectcolor=theme.BG_CELL)\
                .grid(row=row, column=1, padx=6, pady=3)
            for col, var in ((2, item["prebell_ahead"]), (3, item["prebell_lead"])):
                tk.Spinbox(grid, from_=0, to=30, textvariable=var, width=6,
                           justify=tk.CENTER, font=(FONT, 10),
                           bg=theme.BG_CELL, fg=theme.FG_TEXT,
                           buttonbackground=theme.BG_CELL, relief=tk.FLAT)\
                    .grid(row=row, column=col, padx=6, pady=3, sticky="w")

    # ===================== 操作 =====================
    def _button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, font=(FONT, 10),
                         bg=theme.FG_ACCENT if primary else theme.BG_CELL,
                         fg=theme.FG_ON_PRIMARY if primary else theme.FG_TEXT,
                         activebackground=theme.BG_CELL_ALT,
                         activeforeground=theme.FG_TEXT, relief=tk.FLAT,
                         padx=14, pady=5, cursor="hand2")

    def _save(self):
        try:
            blocks = []
            next_id = max([item["id"] for item in self.block_rows if item["id"] > 0],
                          default=0) + 1
            for item in self.block_rows:
                if item["id"] <= 0:
                    item["id"] = next_id
                    next_id += 1
                blocks.append({
                    "id": item["id"], "name": item["name"].get(),
                    "start": item["start"].get(), "end": item["end"].get(),
                    "prebell_enabled": bool(item["prebell_enabled"].get()),
                    "prebell_ahead_minutes": int(item["prebell_ahead"].get()),
                    "countdown_lead_minutes": int(item["prebell_lead"].get()),
                })

            week_count = len(self.ctx.schedule.weekdays())
            schedule = {}
            for day_key, row in self.config_data["schedule"].items():
                if int(day_key) >= week_count:
                    schedule[day_key] = dict(row)
            for item in self.block_rows:
                for day in range(week_count):
                    var = self.subject_vars.get((item["key"], day))
                    if var is None:
                        continue
                    text = var.get().strip()
                    if text:
                        schedule.setdefault(str(day), {})[str(item["id"])] = text

            self.ctx.schedule.save({"blocks": blocks, "schedule": schedule})
        except (ValueError, tk.TclError) as exc:
            messagebox.showwarning("时间表 / 课表编辑", str(exc), parent=self.win)
            return

        # 记录科目最近使用时间，下拉框按此排序
        usage = self.ctx.settings.get("subject_usage") or {}
        if not isinstance(usage, dict):
            usage = {}
        stamp = datetime.now().isoformat(timespec="seconds")
        for row in schedule.values():
            for subject in row.values():
                usage[str(subject)] = stamp
        self.ctx.settings.set("subject_usage", usage)

        messagebox.showinfo("时间表 / 课表编辑",
                            "已保存并应用，主界面、倒计时与手机端已同步更新。",
                            parent=self.win)
        self.win.destroy()
        open_window(self.ctx)

    def _reset(self):
        if not messagebox.askyesno(
                "恢复默认",
                "确定恢复出厂时间表、课表与预备铃设置吗？\n所有自定义科目与临时调课都会失效。",
                parent=self.win):
            return
        self.ctx.schedule.clear_overrides()
        self.ctx.schedule.reset()
        self.win.destroy()
        open_window(self.ctx)
